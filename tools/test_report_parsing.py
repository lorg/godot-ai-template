#!/usr/bin/env python3
"""Tests for run_tests.py's failure reporting.

The runner is the thing that tells you what broke, so when IT is wrong you
chase the wrong bug. This is the case that cost a day: in parallel mode the
workers' outputs are concatenated, each ending with its own Run Summary, and
`parse_issues` stopped at the first one. A real failure in worker 2 of 4 was
counted in the totals and then reported as "No errors or warnings found" --
which reads exactly like an unreproducible flake.

Run it directly, or via `./run_tests.sh --self-test`.
"""

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

spec = importlib.util.spec_from_file_location("rt", os.path.join(ROOT, "run_tests.py"))
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)


# GUT colours its output; every fixture here keeps the real escape codes so the
# patterns are tested against what the runner actually receives.
R = "\x1b[31m"
Z = "\x1b[0m"
U = "\x1b[4m"

PASSING_WORKER = f"""{U}
tests/unit/test_scoring.gd
{Z}* test_a_word_scores_its_letters
* test_length_multiplies

= Run Summary
Scripts               1
Tests                 2
Passing Tests         2
Failing Tests      none
INFO Exiting
"""

FAILING_WORKER = f"""{U}
tests/integration/test_game_ui.gd
{Z}* test_the_deck_browser_fills_the_room_at_a_readable_size
{R}    [Failed]:  {Z}[684.0] expected to be > than [1280.0]:  the card takes most of the room
      at line 3755

= Run Summary
Scripts               1
Tests                 2
Passing Tests         1
Failing Tests         1
INFO Exiting
"""

PENDING_WORKER = f"""{U}
tests/unit/test_determinism_guards.gd
{Z}* test_deterministic_dirs_avoid_banned_apis
    [Pending]:  SCANNED_DIRS name no .gd files yet
* test_no_class_name_shadows_godot_builtin

= Run Summary
Scripts               1
Tests                 2
Passing Tests         1
Failing Tests      none
Risky/Pending         1
INFO Exiting
"""

FAILURES = []


def check(label, condition, detail=""):
    if condition:
        print(f"  ok   {label}")
    else:
        FAILURES.append(label)
        print(f"  FAIL {label}")
        if detail:
            for line in str(detail).splitlines():
                print(f"         {line}")


def test_a_failure_in_a_later_worker_is_still_found():
    """The regression this file exists for."""
    combined = PASSING_WORKER + FAILING_WORKER
    failures = rt.collect_failures(combined)
    check("a failure in the second worker is collected", len(failures) == 1, failures)
    if not failures:
        return
    f = failures[0]
    check("attributed to its script",
          f["script"] == "tests/integration/test_game_ui.gd", f["script"])
    check("attributed to its test",
          f["test"] == "test_the_deck_browser_fills_the_room_at_a_readable_size", f["test"])
    check("carries the assertion message",
          "expected to be > than" in f["detail"][0], f["detail"])
    check("carries the line number",
          any("at line 3755" in d for d in f["detail"]), f["detail"])

    # And the issue text -- which used to stop at the first worker's summary.
    has_errors, _, text = rt.parse_issues(combined)
    check("parse_issues reports errors past the first worker", has_errors, text)
    check("and names the failing script",
          "tests/integration/test_game_ui.gd" in text, text)


def test_the_roster_is_printed_and_names_the_test():
    combined = PASSING_WORKER + FAILING_WORKER
    roster = rt.format_failures(rt.collect_failures(combined), 1)
    check("roster names the test",
          "test_the_deck_browser_fills_the_room_at_a_readable_size" in roster, roster)
    check("roster names the script",
          "tests/integration/test_game_ui.gd" in roster, roster)
    check("roster offers a re-run command",
          "--method test_the_deck_browser_fills_the_room_at_a_readable_size" in roster,
          roster)


def test_a_count_with_no_detail_is_reported_as_a_reporter_gap():
    """The failure mode must never be silence again."""
    roster = rt.format_failures([], 1)
    check("an unattributed failure is announced", "NOT ATTRIBUTED" in roster, roster)
    check("and blamed on the reporter, not on flakiness",
          "gap in this reporter" in roster, roster)
    check("nothing is printed when nothing failed", rt.format_failures([], 0) == "")


def test_many_workers_and_many_failures():
    combined = (PASSING_WORKER + FAILING_WORKER + PASSING_WORKER
                + FAILING_WORKER.replace("test_the_deck_browser_fills_the_room_at_a_readable_size",
                                         "test_something_else"))
    failures = rt.collect_failures(combined)
    check("every worker is read", len(failures) == 2, failures)
    names = sorted(f["test"] for f in failures)
    check("and each failure keeps its own name",
          names == ["test_something_else",
                    "test_the_deck_browser_fills_the_room_at_a_readable_size"], names)


def test_a_clean_run_reports_nothing():
    combined = PASSING_WORKER + PASSING_WORKER
    check("no failures in a clean run", rt.collect_failures(combined) == [])
    has_errors, has_warnings, text = rt.parse_issues(combined)
    check("and no issues either", not has_errors and not has_warnings, text)
    check("with the reassuring line", "No errors or warnings" in text, text)


def test_summary_lines_are_not_attributed_to_the_last_script():
    """A Run Summary names no script; its counts must not land on one."""
    failures = rt.collect_failures(PASSING_WORKER + "\n[Failed]:  stray line\n")
    check("a failure after a summary is not blamed on the last script",
          failures and failures[0]["script"] == "(unknown script)", failures)


def test_a_long_but_working_script_is_not_a_hang():
    """The regression that made the suite fail with a message pointing nowhere.

    The watchdog measured the gap between SCRIPT-start lines, so a script big
    enough to run past the timeout was killed for being big and reported as a
    hang. Progress is any line GUT emits as it works.
    """
    check("a script-start line counts as progress",
          rt._TEST_SCRIPT_LINE_RE.match("tests/integration/test_game_ui.gd") is not None)
    check("and so does each test starting",
          rt._TEST_CASE_LINE_RE.match("* test_title_screen_first") is not None)
    check("even with GUT's colour codes on it",
          rt._TEST_CASE_LINE_RE.match(
              rt.strip_ansi(f"{Z}* test_title_screen_first").strip()) is not None)
    check("a summary line is not progress",
          rt._TEST_CASE_LINE_RE.match("Passing Tests       143") is None)
    check("nor is an assertion failure",
          rt._TEST_CASE_LINE_RE.match("    [Failed]:  expected 1 to equal 2") is None)


def test_the_watchdog_keys_on_progress_not_on_script_starts():
    """Read from the source, because the bug was WHICH line reset the timer."""
    src = open(os.path.join(ROOT, "run_tests.py")).read()
    body = src[src.index("def _stream_godot_output"):src.index("def register_proc")]
    check("the timer is reset by a test line as well as a script line",
          "_TEST_CASE_LINE_RE" in body, body)
    check("and the escape codes are taken off first",
          "strip_ansi" in body, body)
    check("a test line does NOT emit a progress dot",
          body.count("_emit_progress_dot()") == 1, body)


def test_a_sweep_gets_a_longer_leash_than_the_normal_suite():
    """A single-test script has no test lines to reset the watchdog on.

    An opt-in sweep -- a balance or simulation test that plays thousands of runs
    inside ONE test and says nothing until it is done -- looks identical to a
    hang from the outside, and at 60s it gets killed mid-measurement with a
    message about hanging. So it gets a longer leash. The normal suite must keep
    its 60s, which is the half that matters: a blanket 1800s would leave a real
    hang sitting there for half an hour.
    """
    src = open(os.path.join(ROOT, "run_tests.py")).read()
    head = src[:src.index("def _stream_godot_output")]
    check("the timeout is conditional on the sweep env vars",
          "SWEEP_ENV_VARS" in head and "HANG_TIMEOUT_SECONDS = 1800 if any(" in head,
          head)
    check("and the normal suite keeps its 60 seconds", "else 60" in head, head)
    check("SWEEP_ENV_VARS is a tuple of env var names",
          isinstance(rt.SWEEP_ENV_VARS, tuple)
          and all(isinstance(n, str) for n in rt.SWEEP_ENV_VARS),
          rt.SWEEP_ENV_VARS)

    # And the value the module actually computed, in this process, with nothing
    # set: reading the source is not the same as reading the answer.
    check("with no sweep set the module resolves to 60",
          rt.HANG_TIMEOUT_SECONDS == 60 or any(
              os.environ.get(name) for name in rt.SWEEP_ENV_VARS),
          rt.HANG_TIMEOUT_SECONDS)


def test_an_error_a_test_asserted_on_is_not_a_failure():
    """A recovery path is only testable if asserting on the error it logs does
    not itself fail the run. GUT marks such an error [ExpectedError]; a runner
    that counts the ERROR: line anyway makes every fallback uncoverable, because
    proving a fallback works means provoking the error it recovers from."""
    declared = [
        "tests/unit/test_settings_save.gd",
        "* test_a_corrupt_file_falls_back_to_the_backup",
        "ERROR: SettingsStore: user://test_settings_store.json is corrupt, trying backup",
        "   at: push_error (core/variant/variant_utility.cpp:1023)",
        "[ExpectedError]Expected push_error error containing 'is corrupt'.  and it says so",
    ]
    check("an asserted-for error is not an issue",
          rt.check_file_for_issues(declared) == "none",
          rt.check_file_for_issues(declared))

    undeclared = declared[:-1]
    check("but an error nobody asked for still is",
          rt.check_file_for_issues(undeclared) == "errors",
          rt.check_file_for_issues(undeclared))

    # The exclusion is by text, not blanket: one declared error must not
    # silence a different one in the same script.
    both = declared + [
        "ERROR: something else went wrong entirely",
    ]
    check("and a declared error does not cover an undeclared one",
          rt.check_file_for_issues(both) == "errors",
          rt.check_file_for_issues(both))


def test_every_test_is_accounted_for_in_the_counts():
    """A summary that drops the pending count does not add up.

    "8 tests, 5 passing, 0 failing" leaves three tests unexplained, and the
    reader has to go find out whether something went wrong. Pending is a
    deliberate signal -- a guard that has not been configured, a check that does
    not apply here -- so it has to be reported, not silently dropped.
    """
    scripts, tests, passing, failing, pending = rt.parse_gut_counts(PENDING_WORKER)
    check("the pending count is read", pending == 1, pending)
    check("alongside the others", (scripts, tests, passing, failing) == (1, 2, 1, 0),
          (scripts, tests, passing, failing))
    check("and the four categories add up to the total",
          passing + failing + pending == tests,
          (passing, failing, pending, tests))

    clean = rt.parse_gut_counts(PASSING_WORKER)
    check("a run with nothing pending reports zero", clean[4] == 0, clean)

    # The line is printed only when it is non-zero: a permanent "Pending: 0"
    # trains the eye to skip it, which is the opposite of what it is for.
    src = open(os.path.join(ROOT, "run_tests.py")).read()
    check("and the summary only prints the line when there is something to say",
          "if total_pending:" in src, "unconditional Pending line")


def main():
    print("run_tests.py failure reporting")
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    print()
    if FAILURES:
        print(f"❌ {len(FAILURES)} check(s) failed")
        return 1
    print("✅ all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
