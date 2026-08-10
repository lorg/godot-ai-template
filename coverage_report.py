#!/usr/bin/env python3
"""Script-level code coverage analysis for a Godot project.

Reports which game scripts (`scripts/**/*.gd`) are referenced by test files
(`tests/**/test_*.gd`). GDScript and GUT have no line-level coverage, so this is
file-level: it answers "is anything testing this file at all", which is the
question that actually finds the untested corners of a codebase.

Scripts are grouped by their directory under `scripts/`, so the report's shape
follows the project's own layout rather than a hardcoded list of names. Nothing
here needs editing when a script is added.

Usage:
    python3 coverage_report.py           # Full report
    python3 coverage_report.py --summary # Summary only
    ./run_tests.sh --coverage            # Via test runner
"""

import argparse
import os
import re
import sys


SCRIPTS_DIR = "scripts"
TESTS_DIR = "tests"

# Names that are not game logic: editor throwaways, backups, generated files.
EXCLUDE_PATTERNS = ("_backup", "autoplay_")


def find_game_scripts(scripts_dir=SCRIPTS_DIR):
    """Every .gd under scripts/, as a path relative to scripts_dir.

    Recursive on purpose. A flat listdir() reports nothing at all for a project
    that organises scripts into `core/`, `ui/`, `services/` and so on -- and
    "0 scripts, 0% covered" reads like a broken project rather than a broken
    report.
    """
    scripts = []
    for root, dirs, files in os.walk(scripts_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if not name.endswith(".gd"):
                continue
            if any(pat in name for pat in EXCLUDE_PATTERNS):
                continue
            scripts.append(os.path.relpath(os.path.join(root, name), scripts_dir))
    return scripts


def find_test_files(tests_dir=TESTS_DIR):
    """Find all test files recursively."""
    test_files = []
    for root, dirs, files in os.walk(tests_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for f in sorted(files):
            if f.endswith(".gd") and f.startswith("test_"):
                test_files.append(os.path.join(root, f))
    return test_files


def read_file_content(path):
    """Read file content, return empty string on error."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except Exception:
        return ""


def build_coverage_map(game_scripts, test_files):
    """Build a map of which game scripts are referenced by which test files.

    Returns dict: script -> {"direct": [test_files], "indirect": [test_files]}.
    Direct = the test names the script or its same-named scene. Indirect = the
    test mentions the bare name, which usually means it exercises the script
    through a parent scene or an autoload.
    """
    test_contents = {tf: read_file_content(tf) for tf in test_files}

    coverage = {}
    for script in game_scripts:
        basename = os.path.basename(script)[: -len(".gd")]
        script_path = f"{SCRIPTS_DIR}/{script}".replace(os.sep, "/")
        res_path = f"res://{script_path}"
        scene_name = basename + ".tscn"

        direct_tests = []
        indirect_tests = []
        for tf, content in test_contents.items():
            if (
                script_path in content
                or res_path in content
                or f'"{scene_name}"' in content
                or f"/{scene_name}" in content
                or f'"{os.path.basename(script)}"' in content
                or f"/{os.path.basename(script)}" in content
                or re.search(rf'["/]{re.escape(basename)}[."\s]', content)
            ):
                direct_tests.append(tf)
            elif basename in content:
                indirect_tests.append(tf)

        coverage[script] = {"direct": direct_tests, "indirect": indirect_tests}

    return coverage


def categorize_scripts(game_scripts):
    """Group scripts by their directory under scripts/.

    The project's own layout is the categorisation. A hardcoded table of script
    names goes stale the first time somebody adds a file and does not think to
    come back here -- and a stale table quietly files new work under "Other".
    """
    categories = {}
    for script in game_scripts:
        parent = os.path.dirname(script)
        label = f"{SCRIPTS_DIR}/{parent}".replace(os.sep, "/") if parent else SCRIPTS_DIR
        categories.setdefault(label, []).append(script)
    return {k: categories[k] for k in sorted(categories)}


def project_name():
    """The name in project.godot, for the report's header."""
    try:
        with open("project.godot", encoding="utf-8") as handle:
            match = re.search(r'^config/name="(.*)"$', handle.read(), re.M)
    except OSError:
        return ""
    return match.group(1) if match else ""


def print_report(coverage, game_scripts, summary_only=False):
    """Print the coverage report."""
    direct_covered = [s for s, info in coverage.items() if info["direct"]]
    indirect_only = [s for s, info in coverage.items() if not info["direct"] and info["indirect"]]
    uncovered = [s for s, info in coverage.items() if not info["direct"] and not info["indirect"]]
    total = len(game_scripts)
    covered_count = len(direct_covered) + len(indirect_only)
    pct = (covered_count / total * 100) if total > 0 else 0
    direct_pct = (len(direct_covered) / total * 100) if total > 0 else 0

    title = project_name() or "Godot Project"
    print()
    print("=" * 60)
    print(f"  {title} - Script-Level Code Coverage Report")
    print("=" * 60)
    print()
    print(f"  Game scripts:        {total}")
    print(f"  Directly covered:    {len(direct_covered)} ({direct_pct:.0f}%)")
    print(f"  Indirectly covered:  {len(indirect_only)} (tested via parent scenes/classes)")
    print(f"  Not covered:         {len(uncovered)}")
    print()

    if total == 0:
        print(f"  No .gd files under {SCRIPTS_DIR}/ — nothing to report yet.")
        print()
        return

    # Coverage bar
    bar_width = 40
    filled = int(direct_pct / 100 * bar_width)
    indirect_fill = int((pct - direct_pct) / 100 * bar_width)
    bar = "#" * filled + "~" * indirect_fill + "-" * (bar_width - filled - indirect_fill)
    print(f"  [{bar}] {direct_pct:.0f}% direct, {pct:.0f}% total")
    print("  Legend: # = directly tested, ~ = indirectly tested, - = not tested")
    print()

    if summary_only:
        if indirect_only:
            print("  Indirectly covered scripts (tested via parent scenes):")
            for s in sorted(indirect_only):
                print(f"    ~ {SCRIPTS_DIR}/{s}")
        if uncovered:
            print("  Uncovered scripts:")
            for s in sorted(uncovered):
                print(f"    - {SCRIPTS_DIR}/{s}")
        print()
        return

    # Detailed report by directory
    for cat_name, scripts in categorize_scripts(game_scripts).items():
        cat_covered = sum(1 for s in scripts if coverage.get(s, {}).get("direct"))
        cat_indirect = sum(
            1 for s in scripts
            if not coverage.get(s, {}).get("direct") and coverage.get(s, {}).get("indirect")
        )
        cat_total = len(scripts)
        cat_pct = ((cat_covered + cat_indirect) / cat_total * 100) if cat_total > 0 else 0

        print(f"  {cat_name} ({cat_covered}+{cat_indirect}/{cat_total} = {cat_pct:.0f}%)")
        print("  " + "-" * 56)

        for script in sorted(scripts):
            info = coverage.get(script, {"direct": [], "indirect": []})
            if info["direct"]:
                print(f"    [+] {SCRIPTS_DIR}/{script}")
                for t in sorted(info["direct"]):
                    print(f"         -> {t}")
            elif info["indirect"]:
                print(f"    [~] {SCRIPTS_DIR}/{script}  (indirectly tested)")
                for t in sorted(info["indirect"]):
                    print(f"         ~> {t}")
            else:
                print(f"    [-] {SCRIPTS_DIR}/{script}")
        print()

    if uncovered:
        print("  " + "=" * 56)
        print("  UNCOVERED SCRIPTS (no test references found):")
        print("  " + "=" * 56)
        for s in sorted(uncovered):
            print(f"    - {SCRIPTS_DIR}/{s}")
        print()

    print("  NOTE: This is file-level coverage (which scripts are referenced")
    print("  by tests). GDScript/GUT does not support line-level coverage.")
    print("  A script marked 'COVERED' has tests that load it, but may not")
    print("  have every function tested.")
    print()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Script-level code coverage for a Godot project")
    parser.add_argument("--summary", action="store_true", help="Show summary only")
    args = parser.parse_args(argv)

    if not os.path.isdir(TESTS_DIR):
        print(f"Error: no {TESTS_DIR}/ directory — run this from the project root.",
              file=sys.stderr)
        return 1
    if not os.path.isdir(SCRIPTS_DIR):
        print(f"Error: no {SCRIPTS_DIR}/ directory — run this from the project root.",
              file=sys.stderr)
        return 1

    game_scripts = find_game_scripts()
    test_files = find_test_files()
    coverage = build_coverage_map(game_scripts, test_files)
    print_report(coverage, game_scripts, summary_only=args.summary)

    return 0


if __name__ == "__main__":
    sys.exit(main())
