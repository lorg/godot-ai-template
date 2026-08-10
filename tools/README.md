# tools/

Checks on the project's own infrastructure. All three run without Godot and
without a network, via:

```bash
./run_tests.sh --self-test
```

| Script | What it holds the line on |
| --- | --- |
| `test_report_parsing.py` | The runner's failure reporting. When the thing that tells you what broke is wrong, you chase the wrong bug — one version of `parse_issues` stopped at the first parallel worker's Run Summary, so a real failure in worker 2 of 4 was counted in the totals and reported as "No errors or warnings found". That reads exactly like an unreproducible flake. Add a case here whenever the runner's output format changes. |
| `test_state_backup.py` | That the saved-game backup copies the files the game actually writes. A `STATE_FILES` entry nothing writes makes the backup copy nothing — and copying nothing succeeds, restores nothing, and never errors, so the guard reads as covered while doing nothing at all. Cross-checks the list against the `user://` literals in `scripts/`, both directions. |
| `test_itch_workflow.py` | The release workflow, as far as it can be checked without pushing a tag: valid YAML, the Godot version matching `project.godot`, the export preset existing and excluding what must not ship, the secrets checked in the first step, and every pinned action on a supported Node. |

This is also where project-specific build tooling belongs — asset pipelines,
data generators, content validators. Anything that writes into `data/` or
`assets/` should be runnable from a clean checkout and should say what it wrote.
