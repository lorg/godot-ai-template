# Automated Tests

This directory holds the project's automated tests, built with [GUT](https://gut.readthedocs.io/en/latest/index.html) (`addons/gut/`, installed by `./setup.sh`).

## Test Structure

```
tests/
├── README.md          # This file
├── helpers.gd         # TestHelpers: shared utilities (simulation, cleanup, screenshots)
├── test_example.gd    # Minimal example test
├── unit/              # Unit tests for individual components
└── integration/       # Integration tests for component interactions and scenes
```

`tests/unit/test_determinism_guards.gd` reads the project's own source and fails when it drifts — banned APIs in the deterministic modules, `class_name` collisions with engine classes, two test scripts racing over one `user://` path, a test aimed at the player's real save. Its constants need filling in per project; each guard reports `pending` rather than passing while its constant is empty.

## Running Tests

Always use the test runner script, never Godot headless directly:

```bash
./run_tests.sh --mute                # Full suite (parallel by default)
./run_tests.sh --mute <pattern>      # Run test scripts matching a pattern
./run_tests.sh --mute --method <name>  # Run a specific test method
./run_tests.sh --mute -n 5           # Run tests 5 times (flaky test debugging)
./run_tests.sh --mute --visual       # Run with rendering enabled (screenshots work)
./run_tests.sh --coverage            # Script-level coverage report
./run_tests.sh --self-test           # Check the runner's own reporting (no Godot needed)
```

`run_tests.sh` is a thin wrapper around `run_tests.py`, which locates Godot automatically and drives GUT via `addons/gut/gut_cmdln.gd`. Exit codes: 0 = success, 1 = failure (CI/CD compatible).

Pass `--mute` unless you are specifically testing sound: a full run otherwise plays every sound effect the game makes. `--mute` swaps in Godot's `Dummy` audio driver, so the sound stops at the device and the game's audio code behaves exactly as in a real run.

## Writing Tests

Tests extend `GutTest`:

```gdscript
extends GutTest

func test_my_feature():
	var scene = TestHelpers.load_scene_safe("res://scenes/my_scene.tscn")
	var instance = autofree(scene.instantiate())
	add_child_autofree(instance)

	assert_eq(instance.some_value, 42, "Value should be initialized")
```

### Memory Management Rules
- Wrap ALL instantiated nodes with `autofree()`
- Use `add_child_autofree()` instead of `add_child()`
- Tests must produce zero orphans, RID leaks, or resource leaks

### `user://` paths
Every `user://` filename belongs to exactly one test script (`user://test_<what_it_is>.json`), removed in `after_each`. The parallel workers are separate processes sharing one Godot user data directory, so two scripts on one filename delete underneath each other about one run in six — which looks exactly like a flaky test.

### Keep scripts short enough to parallelise
One script is one worker, so the longest script is the floor on the whole suite's wall time. Split a script that grows past a minute into self-contained siblings — each with its own save paths, its own `after_each`, its own instantiation helper. A shared base class would hide the `user://` literals from the guard above.

### Screenshots
Use `TestHelpers.take_feature_screenshot("feature_name")` to save timestamped screenshots to `feature_screenshots/`. Screenshots only work with `./run_tests.sh --mute --visual`; in headless mode they return `false` gracefully.

See CLAUDE.md for the full testing guidelines and workflows.
