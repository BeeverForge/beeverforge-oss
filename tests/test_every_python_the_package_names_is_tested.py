"""Every Python the package says it supports runs the whole suite before a release (#1204).

`pyproject.toml` listed Python 3.13 and every workflow pinned 3.12, so a release could ship code
that works on 3.12 alone, and one fix nearly did: 3.13's `Path.resolve()` no longer raises on a
symlink that points at itself.

THE NIGHTLY RELEASE RUNS NO SUITE OF ITS OWN: it starts from a commit of `main` whose `ci` run is
green (`scripts/nightly_release.py ci`). So the versions the night tests are the ones `ci.yml` runs
on a push to `main`, and this file reads them there, as GitHub would for that event. Its version
pull request is built from `main` at the go, which may hold a fix merged after the plan's commit
was checked, so it runs the whole suite on each too: a failure there turns it red before the tag.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"

#: The whole suite, as CI cuts it: `make test-ran-once`, in the job `test`, proves that the two runs
#: hold every test once.
SUITE = ("make test-unit", "make test-integration")

#: The one expression a matrix's list of versions may be: one list for a push and a release's
#: `version/` pull request, one for the rest.
BY_EVENT = re.compile(
    r"\$\{\{ fromJSON\(\(github\.event_name == 'push' \|\| "
    r"startsWith\(github\.head_ref, 'version/'\)\) && '(\[[^']+\])' \|\| '(\[[^']+\])'\) \}\}"
)


def _listed(pyproject: str) -> list[str]:
    """The versions the package's classifiers name."""
    named = (re.fullmatch(r"Programming Language :: Python :: (\d+\.\d+)", one)
             for one in tomllib.loads(pyproject)["project"]["classifiers"])
    return [one.group(1) for one in named if one]


def _jobs() -> dict:
    return yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["jobs"]


def _pythons(job: dict, event: str, head_ref: str = "") -> list[str]:
    """The Pythons a job runs on for `event` and a pull request's `head_ref`. Anything this cannot
    read is refused, not guessed."""
    setups = [step for step in job["steps"]
              if str(step.get("uses", "")).startswith("actions/setup-python@")]
    assert len(setups) == 1, setups
    version = setups[0]["with"]["python-version"]
    if version != "${{ matrix.python }}":
        assert re.fullmatch(r"\d+\.\d+", version), version
        return [version]
    matrix = job["strategy"]["matrix"]
    assert not {"include", "exclude"} & set(matrix), f"a version is added or left out: {matrix}"
    if isinstance(matrix["python"], list):
        return matrix["python"]
    cut = BY_EVENT.fullmatch(matrix["python"])
    assert cut, matrix["python"]
    whole = event == "push" or (event == "pull_request" and head_ref.startswith("version/"))
    return json.loads(cut.group(1 if whole else 2))


def _untested(versions: list[str], jobs: dict, event: str, head_ref: str = "") -> list[str]:
    """Each run of the suite that a version does not get when CI runs for `event`."""
    ran = {(command, version) for job in jobs.values() for step in job["steps"]
           if (command := step.get("run")) in SUITE for version in _pythons(job, event, head_ref)}
    return [f"{command} on Python {version}" for version in versions for command in SUITE
            if (command, version) not in ran]


def test_the_night_releases_from_a_commit_every_listed_python_passed_on():
    versions = _listed((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "3.12" in versions, versions
    assert _untested(versions, _jobs(), "push") == []

    night = yaml.safe_load((WORKFLOWS / "nightly-release.yml").read_text(encoding="utf-8"))
    [waits] = [step["run"] for step in night["jobs"]["plan"]["steps"] if step.get("id") == "ci"]
    asked = [line.strip() for line in waits.splitlines() if "nightly_release.py" in line]
    # with one rerun of the failed jobs for the night, and none for any other kind
    assert asked == ['url=$(python3 scripts/nightly_release.py ci "$SHA" --retry)',
                     'url=$(python3 scripts/nightly_release.py ci "$SHA")'], (
        "the night no longer waits for this run")


def test_a_version_the_classifiers_gain_is_missed_until_ci_runs_it():
    """The guard's own proof: it names the version and each run the version does not get."""
    gained = _listed('[project]\nclassifiers = ["Programming Language :: Python :: 3 :: Only",\n'
                     '"Programming Language :: Python :: 3.12", '
                     '"Programming Language :: Python :: 3.99"]\n')
    assert gained == ["3.12", "3.99"]
    assert _untested(gained, _jobs(), "push") == [f"{command} on Python 3.99" for command in SUITE]


def test_a_pull_request_runs_the_whole_suite_on_3_12_and_the_unit_tests_on_every_version():
    versions = _listed((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    missed = _untested(versions, _jobs(), "pull_request", "feature/a-fix")
    assert not [one for one in missed if one.startswith("make test-unit ")], missed
    assert not [one for one in missed if one.endswith(" 3.12")], missed


def test_a_version_pull_request_runs_the_whole_suite_on_every_version():
    """It is built from `main` at the go: a fix merged after the plan's commit was checked may
    break a listed Python, and must turn this pull request red before anything is tagged."""
    versions = _listed((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert _untested(versions, _jobs(), "pull_request", "version/0.3.1") == []


@pytest.mark.parametrize("name", ["unit", "integration"])
def test_a_version_that_fails_or_has_no_runner_is_red_and_is_named(name):
    """GitHub names a matrix's job after its values, so `unit (3.13, 2)` says the version. A Python
    that `actions/setup-python` cannot install fails that step, and nothing may forgive it."""
    job = _jobs()[name]
    assert list(job["strategy"]["matrix"])[0] == "python", "the job's name starts with its Python"
    assert "name" not in job, "a name of its own hides the version"
    # one version's failure cancels no other, so the version that failed is the only one red
    assert job["strategy"]["fail-fast"] is False
    assert "if" not in job and "continue-on-error" not in job, job
    for step in job["steps"]:
        assert "continue-on-error" not in step, step
        # `!cancelled()` skips nothing: it runs a step also when one before it failed
        assert step.get("if", "${{ !cancelled() }}") == "${{ !cancelled() }}" \
            or step.get("uses", "").startswith("actions/upload-artifact@"), step
