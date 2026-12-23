"""A pull request that moves a protected file (the pipeline, the manifest) away is a change to that
file, and the Tech Lead's merge must see it: GitHub lists a rename under the new name with the old
one beside it, and the forge row lists the old name as removed, as Azure DevOps does.

The fake `gh` runs the real `--jq` filter the adapter sends over what the REST endpoint holds, so
the test reads the request the adapter makes."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from beeverforge.adapters.forge import base as forges
from beeverforge.adapters.forge.github import GitHubForge
from tests.a_techlead_session import floor, git_bed  # noqa: F401

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="the jq filter needs jq")

PULL = "https://github.com/acme/shop/pull/92"
FILES = [{"filename": "src/app.py", "status": "modified", "previous_filename": None},
         {"filename": "docs/ci.yml", "status": "renamed",
          "previous_filename": ".github/workflows/ci.yml"},
         {"filename": "docs/project.yaml", "status": "renamed",
          "previous_filename": ".beeverforge/project.yaml"},
         {"filename": "docs/new.md", "status": "added"}]


def _forge(monkeypatch) -> GitHubForge:
    forge = GitHubForge.__new__(GitHubForge)
    forge.repo = "acme/shop"

    def gh(args, timeout=120, *, stdin=None):
        expression = args[args.index("--jq") + 1]
        ran = subprocess.run(["jq", "-r", expression], input=json.dumps(FILES), text=True,
                             capture_output=True)
        return subprocess.CompletedProcess(args, ran.returncode, ran.stdout, ran.stderr)

    monkeypatch.setattr(forge, "_gh", gh, raising=False)
    return forge


def test_a_renamed_file_is_listed_under_its_new_name_and_its_old_one_as_removed(monkeypatch):
    found = forges.changed_files_of(_forge(monkeypatch), pr=PULL)

    assert [(f.path, f.how) for f in found] == [
        ("src/app.py", "changed"), ("docs/ci.yml", "added"),
        (".github/workflows/ci.yml", "removed"), ("docs/project.yaml", "added"),
        (".beeverforge/project.yaml", "removed"), ("docs/new.md", "added")]


def test_the_merge_of_a_change_that_moved_the_pipeline_and_the_manifest_away_is_refused(
        floor, monkeypatch):
    forge = _forge(monkeypatch)
    floor.forge.changed_files = lambda *, pr: forges.changed_files_of(forge, pr=PULL)
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    floor.call("read_change", number=card)

    text, refused = floor.call("merge", number=card, why="green", checked=["read the change"])

    assert refused and ".github/workflows/ci.yml" in text and ".beeverforge/project.yaml" in text
    assert not floor.acts("merge")
