# Godot AI Template

A starting point for a Godot 4 project built with an AI coding agent: the
testing infrastructure, the release pipeline, and the working agreements that
keep both honest. No game in it — the game is what you add.

## What is here

| Piece | What it is |
| --- | --- |
| `CLAUDE.md` | The working agreement: test-first, screenshots as proof, one issue at a time, and the specific failure modes each rule exists to prevent |
| `run_tests.py` / `run_tests.sh` | GUT test runner: parallel workers, a hang watchdog, a failure roster that names what broke, and a backup that keeps the suite off the player's saved game |
| `tools/test_report_parsing.py` | Tests for the runner's own reporting — because when the thing that tells you what broke is wrong, you chase the wrong bug |
| `tools/test_state_backup.py` | Tests that the saved-game backup actually copies the files the game writes |
| `tools/test_itch_workflow.py` | Checks on the release workflow that can be made without pushing a tag |
| `tests/helpers.gd` | `TestHelpers`: simulation stepping, condition waits, cleanup, screenshot capture with GUT's own panel hidden |
| `tests/unit/test_determinism_guards.gd` | Guards that read the source and fail when it drifts (configure the constants at the top) |
| `coverage_report.py` | File-level coverage: which scripts no test references at all |
| `setup.sh` | Installs GUT and warms the Godot import cache |
| `.github/workflows/itch.yml` | Tag a `v*`, get a Web build on itch.io, with a size ceiling on the pck |
| `export_presets.cfg` | A Web preset whose `exclude_filter` keeps screenshots and tests out of the build |

## Setup

```bash
./setup.sh          # installs the GUT test framework + prepares the import cache
```

`addons/` is not committed; the script fetches the latest
[GUT](https://github.com/bitwes/Gut) release into `addons/gut`
(`--version vX.Y.Z` pins a tag, `--force` reinstalls).

## Tests

```bash
./run_tests.sh --mute            # full suite
./run_tests.sh --mute <pattern>  # scripts matching a pattern
./run_tests.sh --mute --visual   # with rendering + feature screenshots
./run_tests.sh --self-test       # check the runner itself (no Godot needed)
./run_tests.sh --coverage        # file-level coverage report
```

See `tests/README.md` for the rules that keep the suite parallel-safe.

## Making it yours

1. `project.godot` — set `config/name` (the Godot user data directory follows it,
   and `run_tests.py` reads it), `config/version`, and `run/main_scene`.
2. `run_tests.py` — fill in `STATE_FILES` with every `user://` file the game
   writes. A name nothing writes makes the backup copy nothing, and a backup that
   copies nothing also restores nothing and never errors.
3. `tests/unit/test_determinism_guards.gd` — fill in the four constants at the
   top. Each guard reports `pending` rather than passing while its constant is
   empty, so an unconfigured guard says so instead of reading green.
4. `.github/workflows/itch.yml` — set `ARTIFACT_SLUG`, and add the
   `BUTLER_API_KEY` secret plus `ITCH_USER` / `ITCH_GAME` variables in the repo
   settings. Keep `GODOT_VERSION` in step with `project.godot`'s
   `config/features`; `--self-test` checks that they agree.
5. `CLAUDE.md` — replace the Project Overview, and either fill in or delete the
   Determinism section depending on whether your game needs reproducible runs.
6. Write `requirements.md` (what the game is) and `design.md` (how it is built),
   or delete the Specification Management section of `CLAUDE.md`.
7. `LICENSE` — put your own name and year on it, or replace it. What you build on
   top of this template is yours to license however you like.

## License

MIT — see [LICENSE](LICENSE). Use it, change it, ship it; the notice has to come
along.

[GUT](https://github.com/bitwes/Gut), which `./setup.sh` fetches into `addons/`,
is MIT as well and carries its own licence in that directory. `addons/` is
gitignored here, so this repository does not redistribute it — if you commit it,
its licence file needs to travel with it.

Assets you add are a separate question from code, and fonts especially: some
require their notice to be displayed in the game itself. Keep a
`THIRD-PARTY-NOTICES.txt` once you have any, and make sure whatever it demands
actually happens.
