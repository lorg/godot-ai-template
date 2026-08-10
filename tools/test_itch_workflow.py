#!/usr/bin/env python3
"""Checks on the itch.io publish workflow. No Godot, no network.

A workflow cannot be run locally, and the one thing worse than no release pipeline
is one that looks fine and fails six minutes in. So the parts that can be checked
without GitHub are checked here, and this runs as part of
`./run_tests.sh --self-test` beside the runner's own two checks.

What is asserted, and why each one has a reason rather than a preference:

* It is valid YAML with the jobs and steps the release needs. A typo in a workflow
  is only discovered by pushing a tag.
* Its Godot version matches `project.godot`'s `config/features`. A mismatch fails
  in the middle of an export with a message about the PROJECT, which sends you
  looking in the wrong place.
* The export preset excludes `feature_screenshots/`. Godot's exporter does not read
  `.gitignore`, so without it the pck carries every screenshot in the repository —
  which in practice means a pck two orders of magnitude larger than the game.
* `export_presets.cfg` is committed and has the preset the workflow names. Without
  it a CI checkout has no preset at all.
* The secret and variables are checked in the FIRST step, so a misconfigured
  release stops before it builds.
* The build says which build it is, in its own name, and the version is read out
  of `project.godot` rather than typed twice.
* Every action it pins runs on a Node the runners still support. A release that
  works still prints a deprecation warning for every action left on Node 20, and
  the day the runners stop forcing those onto Node 24 the warning becomes a
  failure.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "itch.yml")
PRESETS = os.path.join(ROOT, "export_presets.cfg")
PROJECT = os.path.join(ROOT, "project.godot")

# The first major of each action whose `action.yml` runs on Node 24.
# A TABLE, not a "must be the newest" rule: the latter would fail the morning
# after any of these cut a release, and a guard that cries wolf gets deleted.
# An action that is not listed here fails the check by name, which is the point —
# adding one is a decision about its runtime, not a line to paste in.
NODE24_MAJOR = {
    "actions/checkout": 5,
    "actions/upload-artifact": 5,
}

failures = []


def check(condition, message):
    if condition:
        print("  ok   %s" % message)
    else:
        print("  FAIL %s" % message)
        failures.append(message)


def main():
    print("itch.io publish workflow")

    check(os.path.exists(WORKFLOW), "the workflow exists at .github/workflows/itch.yml")
    if not os.path.exists(WORKFLOW):
        return 1
    text = open(WORKFLOW, encoding="utf-8").read()

    try:
        import yaml  # PyYAML is not guaranteed; the text checks below are not
        data = yaml.safe_load(text)
    except ImportError:
        data = None
        print("  note PyYAML not installed — structure checked as text")
    except Exception as exc:  # a real syntax error in the workflow
        check(False, "the workflow is valid YAML (%s)" % exc)
        return 1

    if data is not None:
        check(isinstance(data.get("jobs"), dict) and len(data["jobs"]) >= 1,
              "it declares at least one job")
        job = list(data["jobs"].values())[0]
        steps = job.get("steps", [])
        check(len(steps) >= 5, "with the steps a release needs (got %d)" % len(steps))
        first = steps[0] if steps else {}
        check("BUTLER_API_KEY" in str(first),
              "and the FIRST step is the one that checks the release is configured")
        # `on` is parsed by YAML 1.1 as the boolean True — a classic trap that makes
        # a trigger check silently pass.
        triggers = data.get("on", data.get(True, {}))
        check("workflow_dispatch" in triggers, "it can be run by hand")
        check("push" in triggers and "v*" in str(triggers["push"]),
              "and fires on a v* tag")

    check("butler push" in text, "it pushes with butler")
    check("html5" in text, "to a channel itch serves HTML5 from")
    check("export_templates" in text,
          "and it installs the EXPORT TEMPLATES, not just the engine")
    check("--export-release" in text, "exporting a release build")
    check("index.pck" in text, "and asserting the export actually produced one")

    # The engine version has to match the project's.
    match = re.search(r"GODOT_VERSION:\s*([0-9.]+)", text)
    check(match is not None, "the workflow pins a Godot version")
    project = open(PROJECT, encoding="utf-8").read()
    features = re.search(r'config/features=PackedStringArray\("([0-9.]+)"', project)
    if match and features:
        wanted = features.group(1)
        check(match.group(1).startswith(wanted),
              "which matches project.godot's %s (workflow has %s)"
              % (wanted, match.group(1)))

    # The preset the workflow names must exist, and must not ship the screenshots.
    check(os.path.exists(PRESETS), "export_presets.cfg is committed, not local-only")
    if os.path.exists(PRESETS):
        presets = open(PRESETS, encoding="utf-8").read()
        preset = re.search(r"EXPORT_PRESET:\s*(\S+)", text)
        if preset:
            check('name="%s"' % preset.group(1) in presets,
                  "and it has the '%s' preset the workflow exports"
                  % preset.group(1))
        excludes = re.findall(r'exclude_filter="([^"]*)"', presets)
        check(any("feature_screenshots" in value for value in excludes),
              "and excludes feature_screenshots (Godot's exporter ignores .gitignore)")
        check(any("tests" in value for value in excludes),
              "and excludes tests/ (a shipped pck has no business carrying them)")

    # The pck has a size ceiling in the workflow, because Godot's exporter
    # ignoring .gitignore is a failure with no error message: the release works,
    # it is just enormous. A ceiling turns that into a red build.
    check("MAX_PCK_MB" in text, "the workflow caps the size of the shipped pck")
    check("index.pck" in text and "MAX_PCK_MB" in text,
          "and measures the pck itself, not the export directory")

    # The build says which build it is, in its own name. The version is READ from
    # project.godot rather than typed here, because a number kept in two places is
    # a number that ends up disagreeing with itself.
    check("config/version=" in project,
          "project.godot declares application/config/version")
    version = re.search(r'config/version="([^"]+)"', project)
    check(version is not None, "and it is a readable value")
    check("project.godot" in text and "config/version" in text,
          "the workflow reads the version OUT of project.godot, not a literal")
    # Both halves, in both places the name shows up: the itch build version and
    # the uploaded artifact (GitHub serves an artifact as <name>.zip).
    check("upload-artifact" in text,
          "the run uploads the build, so there is a zip to name at all")
    stamped = re.search(r"STAMP=.*date -u", text)
    check(stamped is not None, "it stamps a UTC date")
    check("${VERSION}-${STAMP}" in text,
          "the itch userversion carries version AND date")
    # The artifact name is a workflow expression, not shell, so it reads
    # `${{ steps.name.outputs.VERSION }}`. What matters is that both halves are
    # in it -- that string IS the downloaded zip's filename.
    artifact = re.search(r"name:\s*(\$\{\{\s*env\.ARTIFACT_SLUG.+)", text)
    check(artifact is not None,
          "the artifact is named from ARTIFACT_SLUG, so renaming the game is one edit")
    if artifact:
        label = artifact.group(1)
        check("outputs.VERSION" in label and "outputs.STAMP" in label,
              "and the zip's name carries the version AND the date (got %s)" % label)

    # Every pinned action on a Node the runners still support.
    for ref in re.findall(r"^\s*-?\s*uses:\s*(\S+)", text, re.MULTILINE):
        action, _, version = ref.partition("@")
        if action not in NODE24_MAJOR:
            check(False, "'%s' is pinned but not in NODE24_MAJOR — say which "
                         "major of it runs on Node 24" % action)
            continue
        major = re.match(r"v(\d+)", version)
        check(major is not None and int(major.group(1)) >= NODE24_MAJOR[action],
              "%s is at v%d or later, off Node 20 (pinned: %s)"
              % (action, NODE24_MAJOR[action], ref))

    print()
    if failures:
        print("%d check(s) failed" % len(failures))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
