# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

<!-- REPLACE THIS with what the game is, in two or three sentences. An agent
     reads this first and it frames everything after it. -->

This is a Godot 4 game project. It uses the GL Compatibility rendering method for
broader device support.

## Using the Project Index

**ALWAYS consult `project-index.md` FIRST** before searching the codebase or asking about file locations. The index is optimized for fast navigation and finding relevant code.

### Maintaining the Index

**IMPORTANT**: Keep `project-index.md` up to date as the codebase evolves. Keep it short.

**Update the index when:**
- Adding new files (scripts, scenes, systems)
- Adding new game content types
- Changing key constants or their line numbers
- Refactoring code that moves functionality between files
- Adding new managers or core systems
- Changing architecture patterns (e.g., new base classes)

**What to update:**
- File paths and line numbers for constants
- New sections for new systems or features

**When NOT to update:**
- Minor bug fixes that don't change constants or file structure
- Changes to implementation details within existing functions

**Update strategy:**
- Make incremental updates as you go (don't let it get stale)
- Keep the format consistent with existing sections
- Prioritize information that helps with fast navigation
- Remove outdated entries when files are deleted or refactored

## Development Environment

### Godot Version
- Engine: **Godot 4.7** — `project.godot`'s `config/features` and
  `.github/workflows/itch.yml`'s `GODOT_VERSION` must agree, and
  `./run_tests.sh --self-test` checks that they do. A mismatch fails in the middle
  of an export with a message about the PROJECT, which sends you looking in
  entirely the wrong place.
- Rendering: GL Compatibility mode

### Common Development Tasks

#### File Types and Structure
- `.tscn` - Godot scene files (visual composition of game objects)
- `.gd` - GDScript files (game logic and scripts)
- `.tres` - Godot resource files (reusable data like materials, themes)
- `.import` - Auto-generated import configuration files (do not edit manually)

#### Important Directories
- `.godot/` - Engine cache directory (never commit, already in .gitignore)
- When created, organize as:
  - `scenes/` - Game scenes and UI
  - `scripts/` - GDScript files
  - `assets/` - Sprites, sounds, and other media
  - `resources/` - Shared resources (.tres files)
- `tmp/` - Temporary files directory, always use this directory for temporary files instead of /tmp/

## Architecture Notes

### Godot-Specific Patterns
- Scenes are composed of nodes in a tree structure
- Scripts extend node classes (e.g., `extends Node2D`, `extends CharacterBody2D`)
- Use signals for decoupled communication between nodes
- Resources (.tres) are used for shared data and configurations

### Performance Considerations
- GL Compatibility renderer chosen for maximum device compatibility
- Consider using object pooling for frequently spawned objects
- Use Godot's built-in physics engine for collision detection

## Development Guidelines

### Adding New Features
- Create scenes (.tscn) in the Godot editor, not manually
- Attach scripts (.gd) to nodes for behavior
- Use Godot's node system for composition over inheritance
- Follow GDScript style guide: snake_case for variables/functions, PascalCase for classes
- Make sure to write automated tests for the new feature before implementing the feature, the tests should initially fail (because the feature is not implemented yet). If running the tests suite does not fail, this indicates that the tests are not being run, or are not written correctly.
- Some changes do not require tests. For example, changing the size of the menu buttons and text. In this case, you can skip the test writing part, however existing tests should still pass and anything that changes appearance should be verified with a screenshot.
- Implementing the feature should make the tests pass
- Tests must always include taking screenshots in key points. You MUST always review the screenshots and verify that the feature looks as intended. See "Taking Screenshots in Tests" section below for how to do this.
- All new game features MUST include an easy way to test them with the debug console. This must be verified with a test.
- When the feature is complete, generate a screenshot and put it in feature_screenshots/ with an appropriate name: feature_screenshots/[feature-name]_[YYYY-MM-DD]_[HH-MM-SS].png . You must TRY HARD to prove the feature works with a screenshot, examples:
  - for a debug command show a screenshot of the command documentation, run the command and show a screenshot of the debug console history.
  - For a new game object show a screenshot of the object in the game.
  - For a gameplay mechanic show the mechanic actually in action.
- You are NEVER allowed to delete screenshots from the feature_screenshots/ directory. Only the user is allowed to do that.
- When completing a feature, all tests MUST pass. There is no such thing as "pre-existing failures" - it just means you should have fixed it earlier.

### Bug Fixing Workflow
When fixing bugs, ALWAYS follow this test-first approach:
1. **Write a failing test first** that reproduces the bug
2. **Run the test** to confirm it fails in the expected way (this validates the test is correct)
3. **Fix the bug** in the actual code
4. **Run the test again** to confirm it now passes
5. **Run the full test suite** to ensure no regressions

This workflow ensures:
- The bug is properly understood before fixing
- The fix actually addresses the issue
- The bug won't reoccur (regression protection)
- The test suite remains comprehensive

### Testing
#### Automated Tests
- Run full test suite: `./run_tests.sh --mute` (`python3 run_tests.py --mute` on Windows)
- Test files located in `tests/` directory
- CI/CD compatible with exit codes (0 = success, 1 = failure)
- We are using the Gut library for testing. You can find more information about it here: https://gut.readthedocs.io/en/latest/index.html
- When loading scenes in tests, use the autofree function to automatically free the scene when the test is done.
- When instantiating nodes in tests, use the autoqfree function to automatically free the node when the test is done.
- Try to reuse tests instead of always adding new tests. If an existing test can verify the new functionality that you're adding - that's great.

#### Before Committing Code
- Make sure the code has automated tests written
- Make sure that the tests are actually running and passing
- Always run the automated test suite to ensure no regressions:
```bash
./run_tests.sh --mute
```

#### Running Tests
- ALWAYS use `./run_tests.sh --mute` to run tests
- NEVER run Godot headless directly with `--script` as it often fails with mutex errors
- NEVER run Godot headless with single script files (e.g., `Godot --headless --script debug_test.gd`) - it doesn't work
- The test script handles proper test execution and cleanup

#### Test Filtering (Recommended)
When you need the output of just a few tests, instead of running all tests and grepping output, use the built-in filtering:

**Script Filtering** (run all tests in scripts matching a pattern):
```bash
./run_tests.sh --mute <pattern>     # Run all test scripts matching the pattern
```

**Method Filtering** (run specific test methods):
```bash
./run_tests.sh --mute --method <test_method_name>
```

**Run All Tests** (for final verification):
```bash
./run_tests.sh --mute               # Run complete test suite (parallel by default)
./run_tests.sh --mute --serial      # Force serial execution
./run_tests.sh --mute -j2           # Run with 2 parallel workers
```

#### Always pass `--mute`
**Pass `--mute` on every test run** unless you are specifically testing
sound. A test run plays every sound effect the game makes, which is
maddening for anyone in the room. `--mute` hands Godot its `Dummy` audio
driver, so the sound stops at the device and nothing in the game changes:
the game's own `play()` calls and player pool behave exactly as in a real
run, and any test that asserts on audio logic still tests what it meant to.

**Multiple Test Runs** (for debugging intermittent issues):
```bash
./run_tests.sh --mute -n 5              # Run all tests 5 times
./run_tests.sh --mute <pattern> -n 10   # Run matching tests 10 times
./run_tests.sh --mute -n 7 --verbose    # Run all tests 7 times with verbose output
```

The `-n` parameter is especially useful for:
- **Debugging intermittent memory leaks**: Run tests multiple times to see if warnings appear consistently
- **Identifying flaky tests**: Detect tests that pass/fail randomly
- **Verifying fixes**: Confirm that intermittent issues are truly resolved
- **Making issues deterministic**: Helps follow the "make it deterministic first" approach when fixing memory leaks

**Why use filtering instead of grep:**
- Faster execution (only runs relevant tests)
- Cleaner output (no irrelevant test noise)
- Better for debugging specific features
- Avoids running tests that might interfere with the ones you're debugging

**Code Coverage Report** (script-level, no tests run):
```bash
./run_tests.sh --coverage              # Full detailed report
python3 coverage_report.py --summary   # Summary only
```

#### Reading a failed run

The runner **always names what failed**. After the summary it prints a
`Failing tests (N)` roster — the script, the test, the assertion, the line, and
a ready `--method` command to re-run just that test. Read the roster; do not go
hunting through the raw output.

If the totals count failures but the roster says **NOT ATTRIBUTED**, that is a
bug in the reporter, not a flaky test. Fix `collect_failures()` in
`run_tests.py` so the next one gets named.

```bash
./run_tests.sh --self-test    # check the runner's own reporting (no Godot needed)
```

`tools/test_report_parsing.py` holds those checks; add a case whenever the
runner's output format changes. It exists because `parse_issues` once stopped at
the first parallel worker's Run Summary, while the four workers' outputs are
concatenated — so a genuine failure in worker 2 of 4 was counted in the totals
and reported as "No errors or warnings found". It read as an unreproducible
flake and cost a day.

**A `Pending:` line in the summary is a test saying it did not run** — usually a
guard whose constants have not been filled in for this project. It is not a pass.
Run with `--serial` to see the `[Pending]` messages, each of which says what to
set. A green run with pending tests in it is a run where part of the safety net is
not attached.

#### A long script is not a hung one

The runner kills a Godot process that stops making progress. "Progress" is any
line GUT emits as it works: a new **script** or a new **test**. Keying it on
script-start lines only makes it a script-DURATION timer wearing a hang
detector's name: a big script that is reporting a test every few hundred
milliseconds gets killed for being big, and the suite fails with `HANG DETECTED`
about a process that was manifestly working — pointing nowhere near the cause.

The residual blind spot is a script that is ONE long test: there are no test
lines to reset on, so "no progress" and "a long test" look identical. That is
what `SWEEP_ENV_VARS` in `run_tests.py` is for — set one of those and the budget
goes up, while the normal suite keeps its 60 seconds. A blanket raise would leave
a real hang sitting there for half an hour.

**Keep test scripts short enough to parallelise.** One script is one worker, so
the longest script is the floor on the whole suite's wall time. Split a script
that grows past a minute into siblings, and make each one **self-contained** —
its own save paths, its own `after_each`, its own instantiation helper. A shared
base class would hide the `user://` literals from the guard below and let three
scripts race over one path.

#### The suite must never touch the player's saved game

A test suite will happily wipe the run someone had in progress. `run_tests.py`
backs up everything in `STATE_FILES` once in `main()` — before any worker spawns
— and restores it in a `finally`, discarding any save a test created where the
player had none. The workers share one user data directory, so that pair must
stay in the parent; a per-worker backup would snapshot another worker's damage.

**`STATE_FILES` must name every `user://` file the game actually writes**, each
with its `.bak` generation and the `.tmp` that exists mid-rename. A name nothing
writes makes the backup copy nothing — and a backup that copies nothing also
restores nothing and never errors, so the guard reads as covered while doing
absolutely nothing. `tools/test_state_backup.py` cross-checks the list against
the `user://` literals in `scripts/`, in both directions.

That backup is a net, not a floor. **A test must redirect EVERY save path before
instantiating the game**, not just the one it was thinking about. Setting one and
forgetting another is the whole failure mode — redirect the meta save, leave the
run save at its default, and a hundred tests write the player's real run. The
guards in `tests/unit/test_determinism_guards.gd` enforce every half at once;
list the properties in `REQUIRED_REDIRECTS`.

```bash
./run_tests.sh --self-test    # includes tools/test_state_backup.py
```

#### Every `user://` path belongs to exactly one test script

The parallel workers are separate **processes** sharing one Godot user data
directory. Two test scripts writing the same `user://` filename save and delete
underneath each other, and a save that does temp-then-rename fails about one run
in six — which looks exactly like a flaky test.

Give each script its own path (`user://test_<what_it_is>.json`) and remove it in
`after_each`. `test_no_two_test_scripts_share_a_user_path` in
`tests/unit/test_determinism_guards.gd` enforces this and names both offenders.

#### There is no such thing as a flaky test until you have named it

An intermittent failure is a real defect — usually shared state between parallel
workers, or a test that only asserts when a random chance happens to fire. Before
calling anything flaky, get its **name** out of the roster, then reproduce it
with `-n 10` and compare against `--serial`. "It did not happen again" is not a
diagnosis, and reporting it as a known intermittent when it has never been named
is worse than saying nothing.

#### Taking Screenshots in Tests
Screenshots can only be captured when running tests with rendering enabled. The standard `./run_tests.sh --mute` runs in headless mode and **cannot capture screenshots**.

**Use the --visual flag for screenshots:**
```bash
./run_tests.sh --mute --visual              # Run all tests with screenshots enabled
./run_tests.sh --mute --visual my_feature   # Run specific tests with screenshots
./run_tests.sh --mute --screenshots my_feature  # Same as --visual (alias)
```

**How to take screenshots in test code:**
```gdscript
# 1. Load actual game scenes (screenshots of empty viewports are useless)
var scene_instance = my_scene.instantiate()
add_child_autofree(scene_instance)

# 2. Wait for rendering to complete (IMPORTANT - multiple frames recommended)
await get_tree().process_frame
await get_tree().process_frame

# 3. Take the screenshot using the helper function
TestHelpers.take_feature_screenshot("my_feature_name")
# This saves to: feature_screenshots/my_feature_name_YYYY-MM-DD_HH-MM-SS.png
```

**Available helper functions in `tests/helpers.gd`:**
- `TestHelpers.take_feature_screenshot("name")` - Takes timestamped screenshot to feature_screenshots/
- `TestHelpers.is_screenshot_available()` - Returns true if rendering is available (not headless)
- `TestHelpers.take_screenshot_to_path("path.png")` - Takes screenshot to custom path

**Important notes:**
- Always load actual game scenes before taking screenshots
- Use `await get_tree().process_frame` to ensure rendering is complete
- In headless mode, screenshot functions return `false` gracefully (tests still pass)
- GUT's own runner panel is hidden for the capture and restored straight after, so
  the shot is of the game and nothing else — it draws over the top-right of the
  canvas, which is exactly where a HUD or sidebar tends to live
- ALWAYS take a look at the actual screenshot and verify that the feature looks as intended.

`tests/integration/test_screenshot_example.gd` is a worked example and a check on
the capture path itself: it builds something with a known appearance, captures it,
and asserts the file has real image data in it. A capture that "succeeds" and
writes a blank buffer is the failure it exists to catch.

#### Test Verification Requirements
- **MANDATORY**: When writing new tests, ALWAYS verify they actually run as part of the test runner
- **MANDATORY**: Run `./run_tests.sh --mute` to confirm the new tests execute and appear in output
- **FORBIDDEN**: Never remove existing tests or make them not run without explicit permission
- **FORBIDDEN**: Never comment out or skip existing test files in the test runner
- **VERIFICATION CHECKLIST**: For every test implementation:
  1. Create the test file in `tests/` (or `tests/unit/` / `tests/integration/`) extending `GutTest` - GUT auto-discovers it
  2. Run `./run_tests.sh --mute` and confirm your test appears in output
  3. Verify test can both pass and fail appropriately

#### Memory Management Requirements
- **CRITICAL**: All tests MUST pass without memory leaks, orphans, or RID leaks, or warnings of any kind
- **MANDATORY**: Use `autofree()` for ALL instantiated nodes and scenes in tests
- **MANDATORY**: Use `add_child_autofree()` for ALL child nodes added during tests
- **FORBIDDEN**: Never create nodes with `new()` without `autofree()` wrapper
- **FORBIDDEN**: Never use `add_child()` in tests - always use `add_child_autofree()`
- **FORBIDDEN**: Any test that produces "Orphans", "RID allocations leaked", or "resources still in use" messages is unacceptable and MUST be fixed immediately
- **VERIFICATION**: After writing tests, run `./run_tests.sh --mute` and verify the final output shows:
  - No orphan warnings
  - No RID leak errors
  - No resource leak errors
- **EXAMPLE CORRECT USAGE**:
  ```gdscript
  # CORRECT - Using autofree for all objects
  var instance = autofree(my_scene.instantiate())
  add_child_autofree(instance)
  var mock_node = autofree(Node2D.new())
  add_child_autofree(mock_node)

  # INCORRECT - Will cause memory leaks
  var instance = my_scene.instantiate()  # Missing autofree!
  var mock_node = Node2D.new()  # Missing autofree!
  parent.add_child(sprite)  # Should be add_child_autofree!
  ```

#### Fixing Memory Leaks in Existing Tests
When fixing memory leaks in tests, follow this systematic approach:

1. **First, make the leak deterministic**:
   - Identify what game behavior causes the leak (e.g., randomly spawned objects)
   - Modify the game behavior to make it consistent (e.g., set random chances to 100%)
   - Verify the warning appears reliably with your changes
   - This proves you've identified the true source of the leak

2. **Search for problematic patterns**:
   - Look for `Node.new()`, `Node2D.new()`, etc. without `autofree()`
   - Look for `.instantiate()` without `autofree()`
   - Look for `add_child()` instead of `add_child_autofree()`
   - Identify nodes created by game systems during test execution that aren't cleaned up

3. **Fix the root cause**:
   - For nodes created during test setup: wrap with `autofree()` and use `add_child_autofree()`
   - For nodes created by game systems during test execution: clean them up after the test action, e.g.:
     ```gdscript
     # Clean up any nodes spawned by game systems during the test
     for child in get_children():
         if child is RigidBody2D or child is Area2D:
             remove_child(child)
             child.queue_free()
     ```

4. **Handle special cases**:
   - If a node might be freed during test execution (e.g., after `await`), check validity with `is_instance_valid()` before accessing

5. **Verify the fix**:
   - Run the test multiple times to ensure the warning never appears
   - Restore original game behavior (remove forced determinism) and verify it still works
   - Run full suite to ensure no regressions

### Export and Build
- **Releases are built in CI**: a `v*` tag runs `.github/workflows/itch.yml`, which
  exports the Web preset and pushes it to itch with butler. It needs the
  `BUTLER_API_KEY` secret and the `ITCH_USER` / `ITCH_GAME` variables. Build the
  release THERE, not from whatever happens to be in a developer's `dist/`.
- `export_presets.cfg` is committed, and its `exclude_filter` matters: **Godot's
  exporter ignores `.gitignore`**, so without it the pck carries every screenshot
  in `feature_screenshots/`, the docs and the tests. The workflow caps the pck
  size (`MAX_PCK_MB`) because that failure has no error message — the release
  works, it is just two orders of magnitude too big to download.
- **The version lives in exactly one place**: `project.godot`'s `config/version`.
  The workflow reads it; the title screen should too. A number kept in two places
  is a number that ends up disagreeing with itself.
- **Think hard before gitignoring an asset directory the game loads at runtime.**
  A CI checkout will not have it, the game will run fine without it, and the
  release ships broken with nothing failing. If a build step is the reason, that
  step has to still work months later on a clean machine.
- Configure export presets in Project Settings > Export
- Different presets needed for each platform (Windows, Linux, macOS, Android, iOS, Web)
- Export templates must be downloaded for target platforms

## Specification Management

The project is specified by two documents. Keep both current — a change that lands in code but not in these files is incomplete.

### `requirements.md` — WHAT the game is
Game rules, mechanics, catalogs of content, scoring, economy, and balance numbers. Update it whenever:
- New features or content are added
- Existing mechanics are modified
- Requirements change
- Balance numbers are tuned

### `design.md` — HOW the game is built
Architecture, module layout, the command/event protocol, determinism rules, the services, the AI player, the headless simulator, and the balance gates. Update it whenever:
- A module is added, split, or removed
- The command or event catalog changes
- Determinism rules change (a new RNG domain, a newly banned API)
- The AI or simulation harness changes
- A design decision is made that a future reader would otherwise have to reverse-engineer

### Which one to update
A new enemy type is a `requirements.md` change; the fact that it needs a new field on a shared resource is a `design.md` change. Most content work touches only the former. If a change alters both what the game does and how it is structured, update both in the same commit.

Keep a section in `design.md` for **deliberate deviations** from this file — the places where the project knowingly does something other than the Godot-idiomatic default, and why. Read it before "fixing" one of them.

### Data files
All tunable numbers live in `data/*.json`, never in code. Tuning must never require a code change: the moment a balance number is a constant in a script, nobody but a programmer can turn it, and an automated balance sweep cannot turn it at all.

## Determinism

<!-- DELETE THIS SECTION if the game does not need reproducible runs. If it does
     — replays, seeded runs, bug reports that reproduce, automated balance sweeps
     — keep it, and set SCANNED_DIRS in tests/unit/test_determinism_guards.gd to
     the directories it applies to. -->

A run is fully determined by its seed plus its command list. This is what makes replays, bug reports, and balance runs work, and it is easy to break silently — the game keeps working, it just stops being reproducible, and you find out when a bug report will not reproduce. In the deterministic modules (`scripts/core/`, `scripts/services/`) the following are BANNED, and `tests/unit/test_determinism_guards.gd` greps for them:
- `randi()`, `randf()`, `randomize()`, and `RandomNumberGenerator` — use seeded streams derived from the run's seed, one per domain, so consuming a number in one place cannot shift another
- `Time.*`, `OS.get_ticks_*`, frame counts, or anything depending on `_process` ordering
- Floating point in any value that reaches a score, a threshold, or a decision — keep those integer-only, with multipliers scaled by a fixed factor (100, say)
- `hash()` on anything persisted or seeded — it is not stable across Godot versions, so an engine upgrade silently changes what a saved value means
- Iterating a `Dictionary` where iteration order affects RNG consumption or the order operations are applied — iterate a sorted `Array` of keys

**Where order matters, write the order down and assert it.** Integer arithmetic is not associative under floor division, so applying the same multipliers in a different order gives a different answer. Pick the order, state it in `requirements.md`, and keep a worked example in a test — a specific input with its expected output — so a reordering fails a test instead of quietly changing every score in the game.

## Git Commit Guidelines
- NEVER include references to Claude, Claude Code, or AI assistance in commit messages
- Write commit messages that focus on what changed and why
- Use conventional commit format when appropriate (feat:, fix:, refactor:, etc.)
- Keep commit messages professional and focused on the technical changes

## Working on GitHub Issues

The issue is the record. Someone reading it later — including you, months
from now — must be able to see what was decided, what was built, and where
the code landed, without digging through the git log.

For every issue you work on:

1. **Post the implementation plan as a comment before you start.** What you
   intend to change, which files, and the reasoning behind any decision that
   could reasonably have gone another way. If the plan changes while you
   work, say so in the summary rather than silently diverging.
2. **Post a summary of the result as a comment when you finish.** What
   actually shipped, what it was measured against (test counts, balance
   sweep numbers, screenshots), and anything deliberately left out.
3. **Link the two directions.** The closing comment links to the commit or
   PR, and the commit message references the issue (`Closes #12`) so GitHub
   closes it and the link works from either end.

```bash
gh issue comment 12 --body-file plan.md      # before
gh issue comment 12 --body-file result.md    # after, with the commit link
```

Keep `tmp/` for those bodies — they are scratch, not deliverables.

### One issue at a time, all the way through

**Finish each ticket completely before starting the next one.** A ticket is
finished when it has been committed, pushed, merged, and commented — not when
its code compiles.

Given a batch of issues, the loop is per issue, not per phase:

```
for each issue:
    plan comment  →  implement  →  test  →  commit  →  push/merge  →  result comment
```

Do **not** open PRs unless explicitly asked to. Instead, merge directly to main, 
and start the next issue on top of the last one.

Do **not** implement all of them, then push everything, then write all the
comments at the end. Batching the tail end costs more than it saves:

- **Unpushed work is invisible.** Anyone looking at the repository — or at the
  issue — sees nothing until the batch lands, so nobody can react to the first
  fix while the fifth is still being written.
- **A later issue can break an earlier one**, and if neither has landed there
  is no green commit to bisect back to. Pushing each one means every issue has
  a point where it demonstrably worked.
- **The result comment is written while the work is fresh.** Written five
  issues later it degrades into a summary of the diff, which is what the git
  log is already for.
- **A batch is all-or-nothing.** If something goes wrong on the last issue,
  four finished fixes are still sitting on a branch nobody has.

Run the full test suite before each push, not once at the end. If a later
issue turns out to depend on an earlier one, say so in its plan comment and
keep the order explicit.

### Worktree isolation for issue work

**Use a separate worktree for each issue.** Each issue should:
- Have its own dedicated worktree (do not share worktrees between issues)
- Be committed and merged to main separately and independently from other issues
- Be pushed and fully merged to main before starting work on the next issue

This isolation ensures:
- Changes from one issue cannot accidentally interfere with another
- Each issue has a clean state and can be independently verified
- Git history remains clear with each issue's work grouped together
- Reverting an issue is safe — it won't undo changes from other issues
