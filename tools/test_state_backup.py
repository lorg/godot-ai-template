#!/usr/bin/env python3
"""Tests for run_tests.py's protection of the player's saved game.

The failure this exists to prevent: running the suite wipes the run in progress.
The runner already wraps every run in backup/restore -- but `STATE_FILES` can
easily name files the game has never written, in which case the backup copies
nothing and the restore restores nothing. The guard exists and is empty, which is
worse than no guard, because it reads as covered. There is no error message,
because copying zero files succeeds.

So the checks come in two halves:

  * `STATE_FILES` names the files the game ACTUALLY writes -- cross-checked
    against the `user://` literals in `scripts/`, in both directions, so a save
    added to the game and forgotten here is named out loud.
  * backup/restore does the right thing in the three cases that matter:
      - a test OVERWRITES the save   -> the player's bytes must come back
      - a test DELETES the save      -> the file must come back
      - a test CREATES a save where the player had none -> it must be removed,
        or the player is handed a run they never played

Run directly, or via `./run_tests.sh --self-test`.
"""

import importlib.util
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

spec = importlib.util.spec_from_file_location("rt", os.path.join(ROOT, "run_tests.py"))
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)

FAILURES = []

# `user://` files a save store legitimately writes alongside the save itself:
# the previous generation, and the temp file that exists mid-rename.
SIBLING_SUFFIXES = (".bak", ".tmp")


def check(label, condition, detail=""):
    if condition:
        print(f"  ok   {label}")
    else:
        FAILURES.append(label)
        print(f"  FAIL {label}")
        if detail:
            for line in str(detail).splitlines():
                print(f"         {line}")


def write(path, text):
    with open(path, "w") as fh:
        fh.write(text)


def read(path):
    with open(path) as fh:
        return fh.read()


def guarded_save():
    """A file the runner claims to guard, to exercise backup/restore with."""
    for name in rt.STATE_FILES:
        if not name.endswith(SIBLING_SUFFIXES):
            return name
    return rt.STATE_FILES[0] if rt.STATE_FILES else "save.json"


def user_paths_in_scripts():
    """Every `user://` filename the game's own scripts name.

    Comment lines are dropped first: a comment explaining which files are saved
    is not the same as code that saves them.
    """
    found = set()
    scripts_dir = os.path.join(ROOT, "scripts")
    if not os.path.isdir(scripts_dir):
        return found
    literal = re.compile(r'"user://([^"]+)"')
    for root, dirs, files in os.walk(scripts_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            if not name.endswith(".gd"):
                continue
            try:
                with open(os.path.join(root, name), encoding="utf-8") as fh:
                    source = fh.read()
            except OSError:
                continue
            source = "\n".join(
                line.split("#", 1)[0] for line in source.splitlines())
            for match in literal.findall(source):
                found.add(match.split("/")[-1])
    return found


def base_names(names):
    """Collapse `x.json`, `x.json.bak` and `x.json.tmp` to one name."""
    bases = set()
    for name in names:
        for suffix in SIBLING_SUFFIXES:
            if name.endswith(suffix):
                name = name[: -len(suffix)]
        bases.add(name)
    return bases


def test_the_guarded_files_are_the_ones_the_game_writes():
    """The original bug: the list named files that do not exist."""
    check("STATE_FILES is not empty", bool(rt.STATE_FILES), rt.STATE_FILES)

    guarded = base_names(rt.STATE_FILES)
    for name in sorted(guarded):
        siblings = [name + suffix for suffix in SIBLING_SUFFIXES]
        check(f"{name}: the .bak and .tmp generations are guarded too",
              all(s in rt.STATE_FILES for s in siblings), rt.STATE_FILES)

    written = base_names(user_paths_in_scripts())
    if not written:
        print("  --   scripts/ names no user:// files yet; "
              "nothing to cross-check STATE_FILES against")
        return

    # Both directions, because each is a different bug. A guarded file the game
    # never writes is a backup that copies nothing; a written file that is not
    # guarded is a save the suite can destroy.
    phantom = sorted(guarded - written)
    check("every guarded file is one the game actually writes", not phantom,
          "guarded but never written by scripts/: %s" % ", ".join(phantom))

    unguarded = sorted(written - guarded)
    check("every file the game writes is guarded", not unguarded,
          "written by scripts/ but not in STATE_FILES: %s" % ", ".join(unguarded))


def test_an_overwritten_save_is_restored():
    with tempfile.TemporaryDirectory() as user_dir:
        save = os.path.join(user_dir, guarded_save())
        write(save, '{"seed": 42, "commands": ["real run"]}')

        state = rt.backup_game_state(user_dir)
        write(save, '{"seed": 1, "commands": ["a test run"]}')  # a test clobbers it
        rt.restore_game_state(state)

        check("the player's bytes come back",
              read(save) == '{"seed": 42, "commands": ["real run"]}', read(save))
        check("and the backup file is not left behind",
              not os.path.exists(save + rt.BACKUP_SUFFIX), os.listdir(user_dir))


def test_a_deleted_save_is_restored():
    with tempfile.TemporaryDirectory() as user_dir:
        save = os.path.join(user_dir, guarded_save())
        write(save, "abandoned by a test")

        state = rt.backup_game_state(user_dir)
        os.remove(save)  # e.g. an abandon-run test that clears the save
        rt.restore_game_state(state)

        check("the file exists again", os.path.isfile(save))
        check("with its contents", os.path.isfile(save) and read(save) == "abandoned by a test")


def test_a_save_created_by_a_test_is_removed():
    """The bug pointing the other way: no run before, a fake run after."""
    with tempfile.TemporaryDirectory() as user_dir:
        save = os.path.join(user_dir, guarded_save())

        state = rt.backup_game_state(user_dir)
        write(save, '{"seed": 1, "commands": ["a test run"]}')
        rt.restore_game_state(state)

        check("a run the player never played is not left behind",
              not os.path.exists(save), os.listdir(user_dir))


def test_files_the_runner_does_not_guard_are_left_alone():
    with tempfile.TemporaryDirectory() as user_dir:
        other = os.path.join(user_dir, "test_probe_scratch.json")
        state = rt.backup_game_state(user_dir)
        write(other, "a test's own scratch file")
        rt.restore_game_state(state)
        check("a test's own user:// file survives", os.path.isfile(other))


def test_a_missing_user_directory_is_not_an_error():
    missing = os.path.join(tempfile.gettempdir(), "godot_template_no_such_dir")
    if os.path.isdir(missing):
        shutil.rmtree(missing)
    state = rt.backup_game_state(missing)
    rt.restore_game_state(state)  # must not raise
    check("a fresh machine with no user dir is handled", True)


def test_restore_is_safe_to_call_twice():
    """The finally: block can run after an interrupt handler already restored."""
    with tempfile.TemporaryDirectory() as user_dir:
        save = os.path.join(user_dir, guarded_save())
        write(save, "the real run")
        state = rt.backup_game_state(user_dir)
        write(save, "clobbered")
        rt.restore_game_state(state)
        rt.restore_game_state(state)
        check("a second restore does not undo the first", read(save) == "the real run", read(save))


def test_backup_and_restore_bracket_the_whole_run_not_each_worker():
    """Parallel workers share one user dir, so a per-worker backup would
    snapshot the previous worker's damage. The pair must sit in main()."""
    source = read(os.path.join(ROOT, "run_tests.py"))
    body = source[source.index("def main("):]
    check("backup is taken in main()", "backup_game_state(" in body, "not found in main()")
    check("restore is in a finally block", "finally:" in body and
          body.index("finally:") < body.index("restore_game_state(", body.index("finally:") - 200)
          if "finally:" in body else False)
    worker = source[source.index("def run_parallel"):source.index("def main(")] \
        if "def run_parallel" in source else ""
    check("no worker takes its own backup",
          "backup_game_state(" not in worker,
          "a worker backs up state; it would capture another worker's writes")


def test_the_user_directory_is_named_after_the_project():
    """Godot names the user data dir after project.godot's config/name.

    A constant here that disagrees with that field points the backup at a
    directory nothing writes -- the empty-guard bug wearing a different hat.
    """
    name = rt.get_project_name()
    check("project.godot has a config/name", bool(name), name)
    if not name:
        return
    check("the user data dir is that name",
          rt.get_godot_user_data_dir().endswith(name), rt.get_godot_user_data_dir())


def main():
    print("run_tests.py saved-game protection")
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
