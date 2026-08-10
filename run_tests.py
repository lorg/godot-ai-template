#!/usr/bin/env python3
"""Automated test runner for a Godot project driven by GUT.

Automatically backs up and restores the files the game writes under `user://`
(see STATE_FILES below) so a test run never corrupts the player's save data.

Usage: ./run_tests.sh [options] [pattern]
       python3 run_tests.py [options] [pattern]

Options:
  --visual, --screenshots    Run with visual rendering (enables screenshots)
  --verbose, -v              Show all test output (not just errors)
  --method PATTERN           Filter by test method name instead of script name
  -n COUNT                   Run the test suite multiple times
  -j WORKERS                 Number of parallel workers (default: auto-detect CPU cores)
  --serial                   Force serial execution (disable parallelism)
  --single                    Run each test script in its own process and report leaks per file
  --flaky                    Run each test script 10 times individually to detect flaky tests
  --show-leaks               Show memory leak warnings (hidden by default)
  --coverage                 Show script-level code coverage report (no tests run)
"""

import argparse
import filecmp
import glob
import multiprocessing
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time


# The project root: this file sits in it, and every path below is relative to it
# so the runner works from any working directory.
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


# Global registry of running Godot subprocesses and a flag that gets set on
# SIGINT. When the user presses Ctrl+C, install_interrupt_handler() sends
# SIGTERM to every registered process so they exit quickly, then lets the
# normal try/finally cleanup paths (parallel worker dirs, game state restore)
# run to completion.
_active_procs: "list[subprocess.Popen]" = []
_active_procs_lock = threading.Lock()
_interrupted = False

# Lock serializing live progress-dot writes from parallel workers so dots
# don't interleave mid-character on stdout.
_progress_lock = threading.Lock()
_TEST_SCRIPT_LINE_RE = re.compile(r"^tests/.*\.gd$")
# GUT prints one of these as each test STARTS, so they are the finest-grained
# proof that the process is alive. The watchdog keys on them; the progress dots
# stay per-script, which is what makes the dot row readable.
_TEST_CASE_LINE_RE = re.compile(r"^\*\s+test_\w+")


def _emit_progress_dot() -> None:
    with _progress_lock:
        sys.stdout.write(".")
        sys.stdout.flush()


# Maximum wall-clock time we will wait WITHOUT ANY PROGRESS before declaring the
# Godot process hung and killing it.
#
# Do NOT measure the time between successive "tests/...gd" script-start lines.
# That makes it a script-DURATION timer wearing a hang detector's name: a long
# script that is reporting a test every few hundred milliseconds gets killed for
# being big, and the report says "HANG DETECTED" about a process that was
# manifestly working -- pointing nowhere near the cause.
#
# Progress is ANY line GUT emits as it works -- a new script or a new test --
# so a script may take as long as it takes, while a process that has genuinely
# stopped is still caught within the timeout.
#
# The residual blind spot is a script that is ONE test: there are no test lines
# to reset on, so "no progress" and "a long test" look identical. That is exactly
# what an opt-in sweep looks like -- a balance or simulation test that plays
# thousands of runs inside a single test and says nothing until it is done. Such
# a test outgrows 60s and gets killed mid-measurement with a message about
# hanging, which points nowhere near the cause.
#
# So when a sweep is switched on, the budget goes up: those runs are minutes long
# BY DESIGN, and the normal suite -- which is what the 60s is protecting -- never
# sets these. Add your project's long-sweep env vars here; the guard in
# tools/test_report_parsing.py asserts the raised budget stays CONDITIONAL on
# one of them being set, so the hang detector keeps its teeth in a normal run.
SWEEP_ENV_VARS = ()
HANG_TIMEOUT_SECONDS = 1800 if any(
    os.environ.get(name) for name in SWEEP_ENV_VARS) else 60
HANG_MARKER_PREFIX = "!!! HANG DETECTED:"


def _stream_godot_output(proc, echo=False):
    """Read proc.stdout line-by-line with live progress dots and hang detection.

    If no new test-script-start line appears for HANG_TIMEOUT_SECONDS the
    process is killed. Returns (output_lines, hung_script_or_None). When a
    hang is detected a synthetic HANG_MARKER line is appended to output_lines
    so downstream reporting (extract_issues) can surface it.
    """
    last_progress_ts = [time.monotonic()]
    last_script = [None]
    hung = [False]
    done = threading.Event()

    def watchdog():
        while not done.is_set():
            if time.monotonic() - last_progress_ts[0] > HANG_TIMEOUT_SECONDS:
                hung[0] = True
                try:
                    proc.kill()
                except Exception:
                    pass
                return
            done.wait(1.0)

    wd = threading.Thread(target=watchdog, daemon=True)
    wd.start()

    output_lines = []
    try:
        for line in proc.stdout:
            stripped = line.rstrip("\n")
            output_lines.append(stripped)
            if echo:
                print(stripped)
            # GUT colours its output, so the escape codes come off before
            # either pattern is tried.
            clean = strip_ansi(stripped).strip()
            if _TEST_SCRIPT_LINE_RE.match(clean):
                last_progress_ts[0] = time.monotonic()
                last_script[0] = clean
                _emit_progress_dot()
            elif _TEST_CASE_LINE_RE.match(clean):
                # Alive, just busy. No dot: the row is one per script.
                last_progress_ts[0] = time.monotonic()
    finally:
        done.set()

    hung_script = last_script[0] if hung[0] else None
    if hung_script:
        output_lines.append(
            f"{HANG_MARKER_PREFIX} {hung_script} exceeded {HANG_TIMEOUT_SECONDS}s and was killed"
        )
    return output_lines, hung_script


def register_proc(proc: "subprocess.Popen") -> None:
    with _active_procs_lock:
        _active_procs.append(proc)


def unregister_proc(proc: "subprocess.Popen") -> None:
    with _active_procs_lock:
        try:
            _active_procs.remove(proc)
        except ValueError:
            pass


def was_interrupted() -> bool:
    return _interrupted


def install_interrupt_handler() -> None:
    """Install SIGINT handler that terminates tracked subprocesses cleanly.

    The first Ctrl+C sends SIGTERM to every tracked Godot process and sets
    the interrupted flag. The `finally` blocks that already exist in the
    parallel/serial runners will then clean up temp dirs, and main()'s outer
    finally will restore the game state backup. A second Ctrl+C escalates to
    SIGKILL in case a Godot process refuses to exit.
    """
    def handler(signum, _frame):
        global _interrupted
        if _interrupted:
            # Second Ctrl+C — escalate.
            print("\n⚠️  Second interrupt — sending SIGKILL to Godot...", flush=True)
            with _active_procs_lock:
                for p in _active_procs:
                    try:
                        p.kill()
                    except Exception:
                        pass
            return
        _interrupted = True
        print(
            "\n⚠️  Interrupted — terminating Godot and running cleanup...",
            flush=True,
        )
        with _active_procs_lock:
            for p in _active_procs:
                try:
                    p.terminate()
                except Exception:
                    pass

    signal.signal(signal.SIGINT, handler)


def get_project_name():
    """Read `config/name` out of project.godot.

    Read, not hardcoded: the user data directory Godot picks is named after this
    field, so a project that gets renamed and a constant here that does not would
    make the state backup below silently copy nothing -- and a backup that copies
    nothing also restores nothing and never errors, so the first symptom is a
    player's lost save.
    """
    path = os.path.join(SCRIPT_DIR, "project.godot")
    try:
        with open(path, encoding="utf-8") as handle:
            match = re.search(r'^config/name="(.*)"$', handle.read(), re.M)
    except OSError:
        return ""
    return match.group(1) if match else ""


# What the headers call this run. Read from project.godot so renaming the
# project renames the output too, with a neutral fallback for a project that has
# not been named yet.
PROJECT_LABEL = get_project_name() or "Godot Project"


def get_godot_user_data_dir():
    """Find the Godot user data directory for this project."""
    project_name = get_project_name()
    if not project_name:
        return ""
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support/Godot/app_userdata")
    elif sys.platform == "win32":
        base = os.path.join(os.environ.get("APPDATA", ""), "Godot", "app_userdata")
    else:  # Linux and others
        base = os.path.join(
            os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")),
            "godot", "app_userdata",
        )
    return os.path.join(base, project_name)


# The player's persistent state, which a test run must never be able to change.
#
# LIST EVERY FILE THE GAME ACTUALLY WRITES under `user://`, each with the `.bak`
# generation and the `.tmp` that exists mid-rename if the save uses a
# temp-then-rename. Names that nothing in the project writes make the backup
# silently copy nothing, which is exactly how a suite ends up wiping the run
# somebody left in progress -- and the symptom is invisible, because a backup
# that copies nothing also restores nothing and never errors.
#
# Keep tools/test_state_backup.py's REQUIRED_FILES in step with this list; it is
# the check that says out loud when a save is added here and forgotten there.
STATE_FILES = [
    "settings.json", "settings.json.bak", "settings.json.tmp",
]
BACKUP_SUFFIX = ".test_backup"


def backup_game_state(user_dir=None):
    """Snapshot the player's saved game before the suite runs.

    Records ABSENCE as well as contents: a test that starts a run where the
    player had none must not leave that run behind, so restore has to know the
    file was not there. Returns a state object for `restore_game_state`.

    Called exactly once, from main(), before any worker is spawned. The parallel
    workers are separate processes sharing one Godot user data directory, so a
    per-worker backup would snapshot whatever an earlier worker had already
    written.
    """
    if user_dir is None:
        user_dir = get_godot_user_data_dir()
    if not os.path.isdir(user_dir):
        return None

    # name -> backup path, or None when the file did not exist
    files = {}
    saved = 0
    for filename in STATE_FILES:
        original = os.path.join(user_dir, filename)
        if os.path.isfile(original):
            backup = original + BACKUP_SUFFIX
            shutil.copy2(original, backup)
            files[filename] = backup
            saved += 1
        else:
            files[filename] = None

    if saved:
        print(f"💾 Backed up {saved} saved-game file(s)")
    return {"user_dir": user_dir, "files": files}


def restore_game_state(state):
    """Put the player's saved game back exactly as it was.

    Idempotent: the interrupt handler and the `finally:` in main() may both
    reach it. A file that was present is copied back only while its backup
    still exists; a file that was absent is deleted however many times we ask.
    """
    if not state:
        return
    user_dir = state["user_dir"]
    touched = []
    for filename, backup in state["files"].items():
        original = os.path.join(user_dir, filename)
        if backup is None:
            # It did not exist before the run. Anything here now is a test's.
            if os.path.isfile(original):
                os.remove(original)
                touched.append(f"{filename} (created by a test, discarded)")
        elif os.path.isfile(backup):
            changed = not (os.path.isfile(original)
                           and filecmp.cmp(backup, original, shallow=False))
            shutil.copy2(backup, original)
            os.remove(backup)
            if changed:
                touched.append(f"{filename} (restored)")

    # Only files a test actually changed are named. Silence here means the suite
    # never went near the player's save, which is the state to aim for -- the
    # backup is a net under the redirects in tests/, not a substitute for them.
    if touched:
        print(f"💾 Saved game: {', '.join(sorted(touched))}")


def find_godot():
    """Find the Godot executable."""
    # Check PATH first
    godot_in_path = shutil.which("godot")
    if godot_in_path:
        return godot_in_path

    home = os.path.expanduser("~")
    common_paths = [
        # macOS
        "/Applications/Godot.app/Contents/MacOS/Godot",
        "/Applications/Godot_v4.4.1-stable_macos.universal.app/Contents/MacOS/Godot",
        "/Applications/Godot_mono.app/Contents/MacOS/Godot",
        # macOS Homebrew
        "/opt/homebrew/bin/godot",
        "/usr/local/bin/godot",
        # Linux
        "/usr/bin/godot",
        "/usr/local/bin/godot",
        "/snap/bin/godot",
        os.path.join(home, ".local/bin/godot"),
        # Flatpak
        "/var/lib/flatpak/exports/bin/org.godotengine.Godot",
        os.path.join(home, ".local/share/flatpak/exports/bin/org.godotengine.Godot"),
        # Downloaded binary in common locations
        os.path.join(home, "godot"),
        os.path.join(home, "bin/godot"),
        os.path.join(home, "Downloads/godot"),
        "./godot",
    ]

    for path in common_paths:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path

    return None


def audio_args(mute):
    """Godot flags that silence the run.

    The Dummy driver is used rather than muting the game's own audio autoload:
    it stops the sound at the device, so the game's play() calls and player pool
    still behave exactly as they do in a real run and any test that asserts on
    audio logic keeps testing what it meant to.
    """
    return ["--audio-driver", "Dummy"] if mute else []


def build_godot_args(visual_mode, test_dir, test_pattern, method_mode, mute=False):
    """Build the Godot command line arguments for GUT."""
    args = []
    if not visual_mode:
        args.append("--headless")
    args.extend(audio_args(mute))
    args.extend([
        "-d", "-s", "--path", os.getcwd(),
        "addons/gut/gut_cmdln.gd",
        "-gdir", test_dir,
        "-ginclude_subdirs",
        "-gexit",
        "-glog", "1",
        "-ghide_orphans",
    ])
    if test_pattern:
        if method_mode:
            args.extend(["-gunit_test_name", test_pattern])
        else:
            args.extend(["-gselect", test_pattern])
    return args


# GUT colours its output, and every pattern below has to match through that.
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# A worker's output ends with its own Run Summary; in parallel mode several are
# concatenated, so these mark a boundary rather than the end of the output.
WORKER_END_RE = re.compile(r"(= Run Summary|^INFO.*Exiting)")

SCRIPT_LINE_RE = re.compile(r"^(tests/.*\.gd)\s*$")
TEST_LINE_RE = re.compile(r"^\s*[*\-]\s*(test_\w+)")
FAILED_LINE_RE = re.compile(r"\[Failed\]:")


def strip_ansi(text):
    """GUT's colour codes, removed, so line patterns can anchor to ^."""
    return ANSI_RE.sub("", text)


def collect_failures(output):
    """Every failing assertion in the output, as a list of dicts.

    Each entry is {script, test, detail} where detail is the [Failed] line and
    the indented lines under it (GUT puts "at line N" there).

    This walks the WHOLE output. In parallel mode the workers' outputs are
    concatenated and each one ends with its own Run Summary, so anything that
    stops at the first summary sees only the first worker's share -- which is
    exactly how a real failure could be counted in the totals and then reported
    as "no errors found" (a failure in worker 2 of 4 was simply never read).
    """
    failures = []
    seen = set()
    script = None
    test = None
    collecting = None
    for raw in output.splitlines():
        line = strip_ansi(raw).rstrip()
        if WORKER_END_RE.search(line):
            # A summary block names no scripts, so stop attributing lines to
            # the last one -- but keep reading: another worker may follow.
            collecting = None
            script = None
            test = None
            continue
        m = SCRIPT_LINE_RE.match(line)
        if m:
            script = m.group(1)
            test = None
            collecting = None
            continue
        m = TEST_LINE_RE.match(line)
        if m:
            test = m.group(1)
            collecting = None
            continue
        if FAILED_LINE_RE.search(line):
            entry = {
                "script": script or "(unknown script)",
                "test": test or "(unknown test)",
                "detail": [line.strip()],
            }
            # GUT prints each failure twice -- once under the script as it runs,
            # once again in the Run Summary's recap. Same test, same message,
            # one failure; two DIFFERENT messages in one test stay two.
            key = (entry["script"], entry["test"], entry["detail"][0])
            if key in seen:
                collecting = None
                continue
            seen.add(key)
            collecting = entry
            failures.append(entry)
            continue
        # The "at line N" that follows a failure, and anything else indented
        # under it, belongs to that failure.
        if collecting is not None:
            if line.strip() and line.startswith((" ", "\t")):
                collecting["detail"].append(line.strip())
            else:
                collecting = None
    return failures


def format_failures(failures, reported_failing=0):
    """The roster printed whenever anything failed. Never returns nothing.

    If the totals say tests failed and none could be attributed to a script,
    that is itself reported: a silent disagreement between the count and the
    detail is what sent someone chasing a "flaky test" that was really a
    reporting gap.
    """
    lines = []
    if failures:
        # Counted in TESTS, to agree with the summary above: one test can fail
        # several assertions, and all of them are listed under it.
        distinct = len({(f["script"], f["test"]) for f in failures})
        lines.append("")
        lines.append("==================================")
        lines.append("Failing tests (%d)" % distinct)
        lines.append("==================================")
        by_script = {}
        for f in failures:
            by_script.setdefault(f["script"], []).append(f)
        for script in sorted(by_script):
            lines.append(script)
            for f in by_script[script]:
                lines.append("  * %s" % f["test"])
                for detail in f["detail"]:
                    lines.append("      %s" % detail)
        lines.append("")
        lines.append("Re-run just these with:")
        for name in sorted({f["test"] for f in failures}):
            lines.append("  ./run_tests.sh --mute --method %s" % name)
    elif reported_failing:
        lines.append("")
        lines.append("==================================")
        lines.append("Failing tests (%d) — NOT ATTRIBUTED" % reported_failing)
        lines.append("==================================")
        lines.append("The summary counts %d failing test(s), but no [Failed] line"
                     % reported_failing)
        lines.append("could be tied to a script. That is a gap in this reporter,")
        lines.append("not a flaky test. Re-run with --serial to see raw output,")
        lines.append("and fix collect_failures() so the next one is named.")
    return "\n".join(lines)


# GUT prints one of these for every error a test asserted on with
# assert_push_error / assert_engine_error, quoting the fragment the test asked
# for. Without this the runner counted the asserted-for error as a failure, so
# no test could ever exercise a recovery path -- a save store's corrupt-file
# fallback, say, was untestable, because proving it recovers means provoking the
# error it recovers from.
EXPECTED_ERROR_RE = re.compile(r"\[ExpectedError\].*?containing '([^']*)'")


def strip_expected_errors(lines):
    """Drop ERROR: lines a test explicitly declared it expected."""
    fragments = [f for line in lines for f in EXPECTED_ERROR_RE.findall(line) if f]
    if not fragments:
        return lines
    kept = []
    for line in lines:
        if "ERROR:" in line and any(f in line for f in fragments):
            continue
        kept.append(line)
    return kept


def check_file_for_issues(lines):
    """Check a file's output lines for issues. Returns 'errors', 'warnings', or 'none'."""
    text = "\n".join(strip_expected_errors(lines))
    has_errors = bool(re.search(r"(ERROR:|Failed|\[Orphans\]:|RID.*leaked|ObjectDB.*leaked)", text))
    has_warnings = bool(re.search(r"(WARNING:|WARN:|\[WARNING\]:|resources still in use)", text))
    if has_errors:
        return "errors"
    elif has_warnings:
        return "warnings"
    return "none"


def extract_summary(output):
    """Extract the GUT run summary from output."""
    lines = output.splitlines()
    in_summary = False
    summary_lines = []
    for line in lines:
        if "= Run Summary" in line:
            in_summary = True
        if in_summary:
            summary_lines.append(line)
            if "Exiting" in line and "INFO" in line:
                break
    return "\n".join(summary_lines) if summary_lines else None


def parse_gut_counts(output):
    """Parse GUT summary to extract test counts.

    Pending is read as well as passing and failing, because a summary that says
    "8 tests, 5 passing, 0 failing" and stops there leaves three tests
    unaccounted for -- and pending is how a test says "I did not run"
    (an unconfigured guard, a skipped platform). Silently dropping the count
    turns a deliberate signal into a discrepancy the reader has to chase.
    """
    scripts = tests = passing = failing = pending = 0
    for line in output.splitlines():
        m = re.match(r"^Scripts\s+(\d+)", line)
        if m:
            scripts = int(m.group(1))
        m = re.match(r"^Tests\s+(\d+)", line)
        if m:
            tests = int(m.group(1))
        # GUT 9.7+ labels these "Passing Tests" / "Failing Tests"; the
        # suffix is optional to keep older GUT output parseable.
        m = re.match(r"^\s*Passing(?:\s+Tests)?\s+(\d+)", line)
        if m:
            passing = int(m.group(1))
        m = re.match(r"^\s*Failing(?:\s+Tests)?\s+(\d+)", line)
        if m:
            failing = int(m.group(1))
        m = re.match(r"^\s*(?:Risky/Pending|Pending)\s+(\d+)", line)
        if m:
            pending = int(m.group(1))
    return scripts, tests, passing, failing, pending


def parse_issues(output):
    """Parse output to find per-file issues. Returns (has_errors, has_warnings, issue_text)."""
    lines = output.splitlines()
    current_file = None
    current_lines = []
    has_any_issues = False
    has_errors = False
    has_warnings = False
    issue_text_parts = []
    emitted = set()

    def flush_file():
        nonlocal has_any_issues, has_errors, has_warnings
        if current_file and current_lines:
            # GUT's Run Summary recaps the failing scripts it has already
            # printed, so the same block arrives twice. Report it once.
            block = (current_file, "\n".join(l.strip() for l in current_lines if l.strip()))
            if block in emitted:
                return
            emitted.add(block)
            issue_type = check_file_for_issues(current_lines)
            if issue_type == "errors":
                issue_text_parts.append(f"❌ Errors in: {current_file}")
                issue_text_parts.append("----------------------------------")
                issue_text_parts.extend(current_lines)
                issue_text_parts.append("")
                has_any_issues = True
                has_errors = True
            elif issue_type == "warnings":
                issue_text_parts.append(f"⚠️  Warnings in: {current_file}")
                issue_text_parts.append("----------------------------------")
                issue_text_parts.extend(current_lines)
                issue_text_parts.append("")
                has_any_issues = True
                has_warnings = True

    in_summary = False
    for raw in lines:
        line = strip_ansi(raw)
        # A summary closes the file being read. It does NOT end the output: in
        # parallel mode each worker contributes its own summary, and stopping at
        # the first one hid every issue the other workers found -- a failure in
        # worker 2 of 4 was counted in the totals and reported as "no errors".
        if any(marker in line for marker in ["= Run Summary", "ObjectDB", "RID allocations"]):
            flush_file()
            current_file = None
            current_lines = []
            in_summary = True
            continue
        # ...and the worker's exit line ends the summary, so the next worker's
        # scripts are read normally again.
        if re.match(r"^INFO", line) and "Exiting" in line:
            flush_file()
            current_file = None
            current_lines = []
            in_summary = False
            continue
        # A summary only recaps scripts already printed above, so reading it
        # would report every failure twice. collect_failures() still reads it,
        # deduplicated, so nothing that appears ONLY here is lost.
        if in_summary:
            continue

        # New test file
        if re.match(r"^tests/.*\.gd\s*$", line):
            flush_file()
            current_file = line.strip()
            current_lines = [line]
        elif current_file is not None:
            current_lines.append(line)
    flush_file()  # the last file, when the output ends without a summary

    if not has_any_issues:
        issue_text_parts.append("✅ No errors or warnings found in test output.")

    return has_errors, has_warnings, "\n".join(issue_text_parts)


def check_critical_failures(output, show_leaks):
    """Check for critical failures in test output. Returns (is_critical, messages)."""
    critical = False
    messages = []

    # Hang detection
    if HANG_MARKER_PREFIX in output:
        messages.append("")
        messages.append("🚨 CRITICAL FAILURE: Hanging test script detected!")
        for line in output.splitlines():
            if line.startswith(HANG_MARKER_PREFIX):
                messages.append(f"  {line}")
        messages.append("The Godot process was killed after exceeding the per-script timeout.")
        critical = True

    # Debugger breaks
    if "debug>" in output:
        messages.append("")
        messages.append("🚨 CRITICAL FAILURE: Debugger break detected!")
        messages.append("The test run was interrupted by a debugger break.")
        messages.append("This indicates a serious runtime error that must be fixed.")
        messages.append("")
        messages.append("Full debugger break context:")
        messages.append("==================================")
        # Extract context around debug>
        lines = output.splitlines()
        current_file = None
        for i, line in enumerate(lines):
            if re.match(r"^tests/.*\.gd$", line):
                current_file = line
            if "debug>" in line:
                if current_file:
                    messages.append(f"Script: {current_file}")
                    messages.append("==================================")
                start = max(0, i - 20)
                for ctx_line in lines[start:i + 1]:
                    messages.append(ctx_line)
                break
        messages.append("==================================")
        messages.append("")
        critical = True

    # Parse errors
    if "Parse Error" in output:
        messages.append("")
        messages.append("🚨 CRITICAL FAILURE: Parse error detected!")
        messages.append("There are syntax errors in the code that prevent tests from running.")
        critical = True

    # Assertion failures
    if re.search(r"\[Failed\]:", output):
        messages.append("")
        messages.append("🚨 CRITICAL FAILURE: Test assertions failed!")
        messages.append("One or more tests have failing assertions.")
        critical = True

    # Script errors (excluding memory leak warnings)
    if re.search(r"ERROR:.*(?:Parse|syntax|cannot|Script)", output):
        messages.append("")
        messages.append("🚨 CRITICAL FAILURE: Script errors detected!")
        messages.append("There are script or parse errors that prevent proper test execution.")
        critical = True

    # Area2D RID leaks - check max per process, not sum
    # Threshold set to 100 to accommodate Godot headless baseline (~1-2 Area2D per player instantiation)
    area2d_values = [int(m.group(1)) for m in re.finditer(r"(\d+) RID allocations of type 'P11GodotArea2D'", output)]
    area2d_max = max(area2d_values) if area2d_values else 0
    if area2d_max > 100:
        messages.append("")
        messages.append("🚨 CRITICAL FAILURE: Significant Area2D memory leaks detected!")
        messages.append(f"Tests leaked {area2d_max} Area2D objects (max per process) that must be fixed.")
        messages.append("This indicates enemies, power-ups, or bullets are not being cleaned up.")
        for line in output.splitlines():
            if "RID allocations" in line and "were leaked" in line:
                messages.append(f"  {line}")
        critical = True
    elif show_leaks and re.search(r"RID allocations.*were leaked at exit", output):
        messages.append("")
        messages.append("⚠️  WARNING: RID allocations leaked at exit (may be baseline noise in headless mode):")
        for line in output.splitlines():
            if "RID allocations" in line and "were leaked" in line:
                messages.append(f"  {line}")

    # CanvasItem RID leaks - check max per process
    # Threshold set to 350 to accommodate Godot headless baseline (~3-7 CanvasItem per player instantiation)
    canvas_values = [int(m.group(1)) for m in re.finditer(r'(\d+) RIDs of type "CanvasItem"', output)]
    canvas_max = max(canvas_values) if canvas_values else 0
    if canvas_max > 350:
        messages.append("")
        messages.append("🚨 CRITICAL FAILURE: Significant CanvasItem memory leaks detected!")
        messages.append(f"Tests leaked {canvas_max} CanvasItem RIDs (max per process) that must be fixed.")
        for line in output.splitlines():
            if "RIDs of type" in line and "were leaked" in line:
                messages.append(f"  {line}")
        critical = True
    elif show_leaks and re.search(r'RIDs of type.*were leaked', output):
        messages.append("")
        messages.append("⚠️  WARNING: RIDs leaked (may be baseline noise in headless mode):")
        for line in output.splitlines():
            if "RIDs of type" in line and "were leaked" in line:
                messages.append(f"  {line}")

    # Resource leaks - check max per process
    resource_values = [int(m.group(1)) for m in re.finditer(r"(\d+) resources still in use", output)]
    resource_max = max(resource_values) if resource_values else 0
    if resource_max > 100:
        messages.append("")
        messages.append("🚨 CRITICAL FAILURE: Significant resource leaks detected!")
        messages.append(f"Tests leaked {resource_max} resources (max per process).")
        for line in output.splitlines():
            if "resources still in use" in line:
                messages.append(f"  {line}")
        critical = True
    elif show_leaks and re.search(r"resources still in use at exit", output):
        messages.append("")
        messages.append("⚠️  WARNING: Resources still in use (expected in headless mode):")
        for line in output.splitlines():
            if "resources still in use" in line:
                messages.append(f"  {line}")

    # ObjectDB leaks
    if show_leaks and re.search(r"ObjectDB instances leaked", output):
        messages.append("")
        messages.append("⚠️  WARNING: ObjectDB instances leaked (may be expected from autoloads).")

    # Physics query state errors
    if "Can't change this state while flushing queries" in output:
        messages.append("")
        messages.append("🚨 CRITICAL FAILURE: Physics engine errors detected!")
        messages.append("Tests are improperly modifying monitoring state during physics queries.")
        messages.append("Use call_deferred() or set_deferred() to change monitoring state.")
        critical = True

    # Empty test summary (only check if not parallel - parallel has multiple summaries)
    if "= Run Summary" not in output and not re.search(r"Scripts.*Tests.*Passing.*Failing", output):
        messages.append("")
        messages.append("🚨 CRITICAL FAILURE: No valid test summary found!")
        messages.append("The test run may have crashed or failed to execute properly.")
        critical = True

    return critical, messages


def run_single(godot_path, args, verbose):
    """Run Godot once and return (exit_code, output_text)."""
    proc = subprocess.Popen(
        [godot_path] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    register_proc(proc)
    try:
        output_lines, _hung = _stream_godot_output(proc, echo=verbose)
        proc.wait()
        return proc.returncode, "\n".join(output_lines)
    finally:
        unregister_proc(proc)


def discover_test_scripts(test_dir, pattern=""):
    """Discover all test scripts in the test directory."""
    scripts = []
    for root, dirs, files in os.walk(test_dir):
        for f in sorted(files):
            if f.startswith("test_") and f.endswith(".gd"):
                full_path = os.path.join(root, f)
                if not pattern or pattern in f:
                    scripts.append(full_path)
    return scripts


def run_worker(worker_id, godot_path, args, script_names):
    """Run a single parallel worker. Returns (worker_id, exit_code, output, script_count)."""
    proc = subprocess.Popen(
        [godot_path] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    register_proc(proc)
    try:
        output_lines, _hung = _stream_godot_output(proc, echo=False)
        proc.wait()
        return worker_id, proc.returncode, "\n".join(output_lines), len(script_names)
    finally:
        unregister_proc(proc)


def run_parallel_mode(godot_path, visual_mode, show_leaks, num_workers, mute=False):
    """Run tests in parallel across multiple Godot processes."""
    tests_dir = os.path.join(os.getcwd(), "tests")
    all_scripts = discover_test_scripts(tests_dir)

    if not all_scripts:
        print("❌ No test scripts found!")
        return 1

    # Distribute scripts across workers using round-robin for balance
    # Sort by file size (proxy for test complexity) to balance load
    all_scripts.sort(key=lambda s: os.path.getsize(s), reverse=True)
    worker_scripts = [[] for _ in range(num_workers)]
    for i, script in enumerate(all_scripts):
        worker_scripts[i % num_workers].append(script)

    # Remove empty worker groups
    worker_scripts = [ws for ws in worker_scripts if ws]
    actual_workers = len(worker_scripts)

    print(f"⚡ Running {len(all_scripts)} test scripts across {actual_workers} parallel workers...")
    print()

    # Create temp directories with symlinks for each worker
    temp_dirs = []
    try:
        for worker_id, scripts in enumerate(worker_scripts):
            temp_dir = os.path.join(tests_dir, f".parallel_worker_{worker_id}")
            os.makedirs(temp_dir, exist_ok=True)
            temp_dirs.append(temp_dir)

            # Clean any old symlinks
            for f in os.listdir(temp_dir):
                fp = os.path.join(temp_dir, f)
                if os.path.islink(fp):
                    os.unlink(fp)

            # Create symlinks for this worker's scripts
            for script_path in scripts:
                link_name = os.path.join(temp_dir, os.path.basename(script_path))
                if os.path.exists(link_name):
                    os.unlink(link_name)
                os.symlink(script_path, link_name)

        # Launch all workers in parallel
        print("Running tests: ", end="", flush=True)
        threads = []
        results = [None] * actual_workers

        def worker_thread(wid, temp_dir, scripts):
            # Use res:// relative path for the temp dir
            rel_dir = os.path.relpath(temp_dir, os.getcwd())
            args = build_godot_args(visual_mode, rel_dir + "/", None, False, mute)
            results[wid] = run_worker(wid, godot_path, args, scripts)

        start_time = time.time()
        for wid in range(actual_workers):
            t = threading.Thread(
                target=worker_thread,
                args=(wid, temp_dirs[wid], worker_scripts[wid]),
            )
            threads.append(t)
            t.start()

        # Wait for all workers, but poll with a timeout so SIGINT can fire
        # on the main thread between join attempts (Python only delivers
        # signals to the main thread between bytecode ops).
        while any(t.is_alive() for t in threads):
            for t in threads:
                t.join(timeout=0.1)
        elapsed = time.time() - start_time

        # Progress dots were streamed live by each worker as tests completed.
        print()
        print(f"  Completed in {elapsed:.1f}s using {actual_workers} workers")

        # Merge results
        all_output = []
        total_scripts = total_tests = total_passing = total_failing = 0
        total_pending = 0
        any_exit_failure = False

        for r in results:
            if r is None:
                continue
            wid, exit_code, output, _ = r
            all_output.append(output)
            if exit_code != 0:
                any_exit_failure = True
            s, t, p, f, pend = parse_gut_counts(output)
            total_scripts += s
            total_tests += t
            total_passing += p
            total_failing += f
            total_pending += pend

        combined_output = "\n".join(all_output)
        # Build mapping from basename to original path for path normalization
        script_path_map = {}
        for scripts in worker_scripts:
            for script_path in scripts:
                basename = os.path.basename(script_path)
                rel_path = os.path.relpath(script_path, os.getcwd())
                script_path_map[basename] = rel_path
        # Replace temp directory paths with real test paths
        def fix_path(m):
            basename = m.group(1)
            return script_path_map.get(basename, m.group(0))
        combined_output = re.sub(
            r'tests/\.parallel_worker_\d+/(test_[^\s:]+\.gd)',
            fix_path,
            combined_output,
        )

        # Show summary
        print()
        print("==================================")
        print("Test Summary")
        print("==================================")
        print(f"  Scripts:  {total_scripts}")
        print(f"  Tests:    {total_tests}")
        print(f"  Passing:  {total_passing}")
        print(f"  Failing:  {total_failing}")
        # Only when there are any: a permanent "Pending: 0" trains the eye to
        # skip the line, which is the opposite of what it is for.
        if total_pending:
            print(f"  Pending:  {total_pending}  (did not run — see [Pending] "
                  f"lines with --serial)")

        # Issues
        print()
        print("==================================")
        print("Issues Found")
        print("==================================")

        has_errors, has_warnings, issue_text = parse_issues(combined_output)
        print(issue_text)

        # What failed, always, by name. The totals above are aggregated across
        # workers; this says which test in which script produced them.
        roster = format_failures(collect_failures(combined_output), total_failing)
        if roster:
            print(roster)

        print()
        print("💡 Run with --verbose or --serial to see complete test output")

        # Critical failures
        critical, critical_msgs = check_critical_failures(combined_output, show_leaks)
        for msg in critical_msgs:
            print(msg)

        # Final result
        if critical:
            print()
            print("❌ TESTS FAILED - Critical issues detected!")
            print("Do not trust any 'passing' results when critical failures are present.")
            print("Fix the critical issues above before proceeding.")
            return 1
        elif has_errors or any_exit_failure:
            print()
            print("❌ Tests had errors!")
            print("Tests may have passed but errors occurred during execution.")
            print("Please check the output above for details.")
            return 1
        else:
            print()
            if has_warnings:
                print("⚠️  All tests passed with warnings!")
                print("Review the issues above before considering the game ready.")
            else:
                print("✅ All tests passed!")
                print("The game is ready for use.")
            return 0

    finally:
        # Clean up temp directories
        for temp_dir in temp_dirs:
            if os.path.exists(temp_dir):
                shutil.rmtree(temp_dir, ignore_errors=True)

    print("==================================")
    print("Test run completed.")


def run_normal_mode(godot_path, args, verbose, visual_mode, show_leaks, run_count):
    """Run the normal test mode (single or multi-run)."""
    overall_exit_code = 0
    failed_runs = 0
    had_any_errors = False
    had_any_warnings = False

    for run_num in range(1, run_count + 1):
        if was_interrupted():
            break
        if run_count > 1:
            print(f"🧪 Executing test suite (Run {run_num}/{run_count})...")
        else:
            print("🧪 Executing test suite...")

        if not verbose:
            print("Running tests: ", end="", flush=True)

        exit_code, output = run_single(godot_path, args, verbose)

        if not verbose:
            # Progress dots were streamed live by run_single as tests completed.
            print()

        # Show summary
        print()
        print("==================================")
        print("Test Summary")
        print("==================================")

        summary = extract_summary(output)
        if summary:
            print(summary)
        else:
            print("Extracting test results from output...")
            found = False
            for line in output.splitlines():
                if re.search(r"(Scripts|Tests|Passing|Failing|Asserts|Time)", line):
                    print(line)
                    found = True
            if not found:
                print("Test summary not found")

        # Issues (non-verbose only)
        has_errors = False
        has_warnings = False
        if not verbose:
            print()
            print("==================================")
            print("Issues Found")
            print("==================================")

            has_errors, has_warnings, issue_text = parse_issues(output)
            print(issue_text)
            print()
            print("💡 Run with --verbose to see complete test output")

        # What failed, always, by name -- in verbose mode too, where it is the
        # one short thing worth reading in several thousand lines.
        roster = format_failures(collect_failures(output), parse_gut_counts(output)[3])
        if roster:
            print(roster)

        # Critical failures
        critical, critical_msgs = check_critical_failures(output, show_leaks)
        for msg in critical_msgs:
            print(msg)

        # Final result for this run
        if critical:
            print()
            print("❌ TESTS FAILED - Critical issues detected!")
            print("Do not trust any 'passing' results when critical failures are present.")
            print("Fix the critical issues above before proceeding.")
            exit_code = 1
        elif has_errors:
            print()
            print(f"❌ Run {run_num} had errors (see issues above)")
            print("Tests may have passed but errors occurred during execution.")
            failed_runs += 1
            exit_code = 1
        elif exit_code == 0:
            print()
            if has_warnings:
                print(f"⚠️  Run {run_num} passed with warnings (see issues above)")
            else:
                print(f"✅ Run {run_num} passed!")
        else:
            print()
            print(f"❌ Run {run_num} failed!")
            failed_runs += 1

        if has_errors:
            had_any_errors = True
        if has_warnings:
            had_any_warnings = True
        if exit_code != 0:
            overall_exit_code = 1

        if run_num < run_count:
            print()
            print("==================================")
            print()

    # Final summary
    if run_count > 1:
        print()
        print("==================================")
        print("Multiple Run Summary")
        print("==================================")
        print(f"Total runs: {run_count}")
        print(f"Successful runs: {run_count - failed_runs}")
        print(f"Failed runs: {failed_runs}")
        print()

        if overall_exit_code == 0:
            if had_any_warnings:
                print(f"⚠️  All {run_count} test runs passed with warnings!")
                print("Review the issues above before considering the game ready.")
            else:
                print(f"✅ All {run_count} test runs passed!")
                print("The game is ready for use.")
            if visual_mode:
                print("Screenshots (if any) saved to: feature_screenshots/")
        else:
            if had_any_errors:
                print(f"❌ {failed_runs} out of {run_count} test runs had errors!")
                print("Tests may have passed but errors occurred during execution.")
            else:
                print(f"❌ {failed_runs} out of {run_count} test runs failed!")
            print("Please check the output above for details.")
    else:
        if overall_exit_code == 0:
            if had_any_warnings:
                print("⚠️  All tests passed with warnings!")
                print("Review the issues above before considering the game ready.")
            else:
                print("✅ All tests passed!")
                print("The game is ready for use.")
            if visual_mode:
                print("Screenshots (if any) saved to: feature_screenshots/")
        else:
            if had_any_errors:
                print("❌ Tests had errors!")
                print("Tests may have passed but errors occurred during execution.")
            else:
                print("❌ Some tests failed!")
            print("Please check the output above for details.")

    print("==================================")
    print("Test run completed.")
    return overall_exit_code


def run_single_mode(godot_path, test_pattern, mute=False):
    """Run each test script in its own Godot process and report leaks per file."""
    tests_dir = os.path.join(os.getcwd(), "tests")
    all_scripts = discover_test_scripts(tests_dir, test_pattern)

    if not all_scripts:
        print("❌ No test scripts found!")
        return 1

    print(f"🔬 Running {len(all_scripts)} test scripts individually...")
    print()

    leaking = []
    clean = []
    failed = []

    for script in all_scripts:
        if was_interrupted():
            break
        script_name = os.path.splitext(os.path.basename(script))[0]
        print(f"  {script_name}: ", end="", flush=True)

        godot_args = [
            "--headless", *audio_args(mute), "-d", "-s", "--path", os.getcwd(),
            "addons/gut/gut_cmdln.gd",
            "-gdir", "tests/",
            "-ginclude_subdirs",
            "-gexit",
            "-glog", "1",
            "-ghide_orphans",
            "-gselect", script_name,
        ]

        proc = subprocess.Popen(
            [godot_path] + godot_args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        register_proc(proc)
        try:
            stdout, stderr = proc.communicate()
        finally:
            unregister_proc(proc)
        combined = (stdout or "") + (stderr or "")

        # Check for test failures
        gut_failed = bool(re.search(r"\[Failed\]:|Parse Error|debug>", combined))

        # Check for leaks (Area2D, CanvasItem, Shape2D)
        area2d = re.findall(r"(\d+) RID allocations of type 'P11GodotArea2D'", combined)
        canvas = re.findall(r"(\d+) RIDs of type \"CanvasItem\"", combined)
        shape2d = re.findall(r"(\d+) RID allocations of type 'P12GodotShape2D'", combined)
        area2d_total = sum(int(x) for x in area2d)
        canvas_total = sum(int(x) for x in canvas)
        shape2d_total = sum(int(x) for x in shape2d)

        has_leaks = area2d_total > 0 or canvas_total > 0 or shape2d_total > 0

        if gut_failed:
            parts = []
            if area2d_total:
                parts.append(f"{area2d_total} Area2D")
            if canvas_total:
                parts.append(f"{canvas_total} CanvasItem")
            if shape2d_total:
                parts.append(f"{shape2d_total} Shape2D")
            leak_str = f" + leaks: {', '.join(parts)}" if parts else ""
            print(f"❌ FAILED{leak_str}")
            failed.append((script_name, area2d_total, canvas_total, shape2d_total))
        elif has_leaks:
            parts = []
            if area2d_total:
                parts.append(f"{area2d_total} Area2D")
            if canvas_total:
                parts.append(f"{canvas_total} CanvasItem")
            if shape2d_total:
                parts.append(f"{shape2d_total} Shape2D")
            print(f"⚠️  LEAKS: {', '.join(parts)}")
            leaking.append((script_name, area2d_total, canvas_total, shape2d_total))
        else:
            print("✅")
            clean.append(script_name)

    # Summary
    print()
    print("==================================")
    print("Single-Process Leak Report")
    print("==================================")
    print(f"  Clean:   {len(clean)}")
    print(f"  Leaking: {len(leaking)}")
    print(f"  Failed:  {len(failed)}")

    if leaking:
        print()
        print("Leaking tests:")
        for name, a, c, s in sorted(leaking, key=lambda x: x[1] + x[2] + x[3], reverse=True):
            parts = []
            if a:
                parts.append(f"{a} Area2D")
            if c:
                parts.append(f"{c} CanvasItem")
            if s:
                parts.append(f"{s} Shape2D")
            print(f"  ⚠️  {name}: {', '.join(parts)}")

    if failed:
        print()
        print("Failed tests:")
        for name, a, c, s in failed:
            parts = []
            if a:
                parts.append(f"{a} Area2D")
            if c:
                parts.append(f"{c} CanvasItem")
            if s:
                parts.append(f"{s} Shape2D")
            leak_str = f" (leaks: {', '.join(parts)})" if parts else ""
            print(f"  ❌ {name}{leak_str}")

    if leaking or failed:
        print()
        print(f"❌ {len(leaking)} test(s) have memory leaks, {len(failed)} test(s) failed")
        return 1
    else:
        print()
        print("✅ All tests clean — no memory leaks detected!")
        return 0


def run_flaky_mode(godot_path, test_pattern, mute=False):
    """Run flaky test detection mode."""
    flaky_runs = 10
    print(f"🔍 Flaky Test Detection Mode ({flaky_runs} runs per test)")
    print("==================================")

    # Discover test scripts
    tests_dir = os.path.join(os.getcwd(), "tests")
    if test_pattern:
        print(f"📋 Finding test scripts matching: {test_pattern}")
        test_scripts = sorted(glob.glob(os.path.join(tests_dir, "**", f"*{test_pattern}*.gd"), recursive=True))
    else:
        print("📋 Finding all test scripts...")
        test_scripts = sorted(glob.glob(os.path.join(tests_dir, "**", "test_*.gd"), recursive=True))

    if not test_scripts:
        print("❌ No test scripts found!")
        return 1

    print(f"Found {len(test_scripts)} test script(s)")
    print()

    # Track results: list of (script_name, fail_count)
    results = []
    flaky_found = False

    for script in test_scripts:
        if was_interrupted():
            break
        script_name = os.path.splitext(os.path.basename(script))[0]
        fail_count = 0

        print(f"  Testing {script_name}: ", end="", flush=True)

        godot_args = [
            "--headless", *audio_args(mute), "-d", "-s", "--path", os.getcwd(),
            "addons/gut/gut_cmdln.gd",
            "-gdir", "tests/",
            "-ginclude_subdirs",
            "-gexit",
            "-glog", "1",
            "-ghide_orphans",
            "-gselect", script_name,
        ]

        for i in range(flaky_runs):
            if was_interrupted():
                break
            proc = subprocess.Popen(
                [godot_path] + godot_args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            register_proc(proc)
            try:
                stdout, stderr = proc.communicate()
            finally:
                unregister_proc(proc)
            combined = (stdout or "") + (stderr or "")
            # Check for actual test failures in GUT output, not just process exit code
            # (Godot often exits non-zero due to RID/resource leaks even when tests pass)
            gut_failed = bool(re.search(r"\[Failed\]:|Parse Error|debug>", combined))
            gut_exit_match = re.search(r"Exiting with code (\d+)", combined)
            gut_exit_code = int(gut_exit_match.group(1)) if gut_exit_match else proc.returncode
            no_summary = "= Run Summary" not in combined
            has_failure = gut_failed or gut_exit_code != 0 or no_summary

            if has_failure:
                print("X", end="", flush=True)
                fail_count += 1
            else:
                print(".", end="", flush=True)

        if fail_count == 0:
            print(f" ✅ ({flaky_runs}/{flaky_runs} passed)")
        elif fail_count == flaky_runs:
            print(f" ❌ BROKEN ({fail_count}/{flaky_runs} failed)")
            flaky_found = True
        else:
            print(f" ⚠️  FLAKY ({fail_count}/{flaky_runs} failed)")
            flaky_found = True

        results.append((script_name, fail_count))

    # Summary
    print()
    print("==================================")
    print("Flaky Test Summary")
    print("==================================")

    stable = sum(1 for _, fc in results if fc == 0)
    flaky = sum(1 for _, fc in results if 0 < fc < flaky_runs)
    broken = sum(1 for _, fc in results if fc == flaky_runs)

    print(f"Stable:  {stable}")
    print(f"Flaky:   {flaky}")
    print(f"Broken:  {broken}")

    if flaky_found:
        print()
        print("Problem tests:")
        for name, fc in sorted(results, key=lambda x: x[0]):
            if 0 < fc < flaky_runs:
                print(f"  ⚠️  {name} — failed {fc}/{flaky_runs} runs (FLAKY)")
            elif fc == flaky_runs:
                print(f"  ❌ {name} — failed {fc}/{flaky_runs} runs (BROKEN)")
        print()
        print("❌ Flaky or broken tests detected!")
        return 1
    else:
        print()
        print(f"✅ All tests are stable across {flaky_runs} runs!")
        return 0


def main():
    parser = argparse.ArgumentParser(
        description="Automated test runner for a Godot project driven by GUT",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("pattern", nargs="?", default="", help="Test script or method pattern to filter")
    parser.add_argument("--method", dest="method_pattern", metavar="PATTERN",
                        help="Filter by test method name instead of script name")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show all test output")
    parser.add_argument("--visual", "--screenshots", action="store_true", help="Run with visual rendering")
    parser.add_argument("--show-leaks", action="store_true", help="Show memory leak warnings")
    parser.add_argument("--flaky", action="store_true", help="Run each test 10 times to detect flaky tests")
    parser.add_argument("-n", type=int, default=1, metavar="COUNT", help="Run the test suite multiple times")
    parser.add_argument("-j", type=int, default=0, metavar="WORKERS",
                        help="Number of parallel workers (0=auto, default)")
    parser.add_argument("--serial", action="store_true", help="Force serial (non-parallel) execution")
    parser.add_argument("--single", action="store_true",
                        help="Run each test script in its own process and report leaks per file")
    parser.add_argument("--coverage", action="store_true", help="Show script-level code coverage report")
    parser.add_argument("--self-test", dest="self_test", action="store_true",
                        help="Check this runner's own failure reporting (no Godot needed)")
    parser.add_argument("--mute", action="store_true",
                        help="Silence the game's audio (uses Godot's Dummy audio driver). "
                             "Game logic is untouched, so sound-related tests still run.")

    args = parser.parse_args()

    # Coverage mode — no Godot needed
    if args.coverage:
        import coverage_report
        return coverage_report.main([])

    # The runner reporting on itself — also no Godot needed. If this is broken,
    # nothing it says about the game can be trusted.
    if args.self_test:
        worst = 0
        for module in ("test_report_parsing.py", "test_state_backup.py",
                       "test_itch_workflow.py"):
            print()
            worst = max(worst, subprocess.call(
                [sys.executable, os.path.join(SCRIPT_DIR, "tools", module)]))
        return worst

    # Determine test pattern — --method takes priority
    test_pattern = args.method_pattern if args.method_pattern else args.pattern
    method_mode = args.method_pattern is not None

    # Find Godot
    godot_path = find_godot()
    if not godot_path:
        print("❌ Error: Godot not found!")
        print()
        print("Please either:")
        print("1. Add Godot to your PATH, or")
        print("2. Place the Godot executable in one of these locations:")
        print("   - /Applications/Godot.app/Contents/MacOS/Godot (macOS)")
        print("   - /usr/local/bin/godot (Linux/macOS)")
        print(f"   - {os.path.expanduser('~')}/bin/godot")
        print("   - ./godot (in project directory)")
        print()
        print("You can download Godot from: https://godotengine.org/download/")
        return 1

    print(f"📍 Found Godot at: {godot_path}")

    # Install Ctrl+C handler that terminates Godot subprocesses and lets the
    # normal cleanup paths (parallel worker dirs, game state restore) run.
    install_interrupt_handler()

    # Back up game state before running any tests
    backups = backup_game_state()
    try:
        exit_code = _run_tests(args, godot_path, test_pattern, method_mode)
    finally:
        restore_game_state(backups)

    if was_interrupted():
        print()
        print("🛑 Test run interrupted — cleanup completed.")
        return 130  # 128 + SIGINT
    return exit_code


def _run_tests(args, godot_path, test_pattern, method_mode):
    """Run the actual test suite (called within state backup/restore wrapper)."""
    # Single-process mode
    if args.single:
        return run_single_mode(godot_path, test_pattern, args.mute)

    # Flaky mode
    if args.flaky:
        return run_flaky_mode(godot_path, test_pattern, args.mute)

    # Determine if we should use parallel mode
    use_parallel = (
        not args.serial
        and not args.verbose
        and not args.visual
        and not test_pattern
        and not method_mode
        and args.n == 1
    )

    if use_parallel:
        num_workers = args.j if args.j > 0 else min(multiprocessing.cpu_count(), 4)
        header = f"🚀 Running {PROJECT_LABEL} Tests (parallel, {num_workers} workers)"
        print(f"{header}...")
        print("==================================")
        return run_parallel_mode(godot_path, args.visual, args.show_leaks, num_workers,
                                 args.mute)

    # Build header for serial mode
    if args.visual:
        header = f"🖼️ Running {PROJECT_LABEL} Tests (Visual Mode - Screenshots Enabled)"
    else:
        header = f"🚀 Running {PROJECT_LABEL} Tests"
    if args.n > 1:
        header += f" ({args.n} times)"

    if args.verbose:
        print(f"{header} (verbose mode)...")
    elif test_pattern:
        mode = "method" if method_mode else "script"
        print(f"{header} ({mode} filter: {test_pattern})...")
    else:
        print(f"{header} (serial)...")
    print("==================================")

    # Build Godot args
    godot_args = build_godot_args(args.visual, "tests/", test_pattern, method_mode, args.mute)

    return run_normal_mode(godot_path, godot_args, args.verbose, args.visual, args.show_leaks, args.n)


if __name__ == "__main__":
    sys.exit(main())
