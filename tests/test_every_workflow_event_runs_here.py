"""Every event a workflow here triggers on is one GitHub runs in this repository (#1207).

THIS REPOSITORY IS PUBLIC, AND HAS NO ACTIONS EVENT POLICY. Since 2026-12-02 GitHub blocks
`pull_request_target` by default in every public repository unless such a policy allows it, and a
run it blocks ends in `startup_failure` before any job exists: no log, no annotation, and a file
`actionlint` finds nothing wrong with. The trigger #982 added to `nightly-release.yml` for a merge
into `main` never ran once, so a merged fix carrying `HOTFIX_LABEL` started no hotfix, and the
draft made ready that `opus-semantic-review.yml` listened for was never reviewed.

A merge into `main` is a `push` to `main`; a draft made ready is a `ci` run, which the review
follows through `workflow_run`. Neither needs the privileged trigger, so none may name it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.y*ml"))

#: Events GitHub does not run in a public repository unless an Actions event policy allows them.
BLOCKED_IN_A_PUBLIC_REPOSITORY = frozenset({"pull_request_target"})


def events(text: str) -> set[str]:
    """The events a workflow file triggers on, in each form `on:` may take: one name, a list of
    names, or a mapping. YAML 1.1 reads the bare key `on` as True."""
    loaded = yaml.safe_load(text) or {}
    on = loaded.get("on", loaded.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return {str(one) for one in on}
    if isinstance(on, dict):
        return {str(one) for one in on}
    return set()


def test_every_form_of_on_is_read():
    """The check below sees the trigger whichever way a file writes it."""
    assert events("on: pull_request_target\njobs: {}\n") == {"pull_request_target"}
    assert events("on: [push, pull_request_target]\njobs: {}\n") == {"push", "pull_request_target"}
    assert events("on:\n  pull_request_target:\n    types: [closed]\n  schedule:\n"
                  "    - cron: '0 1 * * *'\njobs: {}\n") == {"pull_request_target", "schedule"}
    assert events("on:\n  push:\n    branches: [main]\njobs: {}\n") == {"push"}


def blocked(text: str) -> set[str]:
    """The events a workflow file triggers on that GitHub blocks here."""
    return events(text) & BLOCKED_IN_A_PUBLIC_REPOSITORY


def test_the_trigger_of_982_is_one_the_check_refuses():
    """The case of #1207, so that the check below is known to see it."""
    merge = "on:\n  pull_request_target:\n    types: [closed]\n    branches: [main]\njobs: {}\n"
    assert blocked(merge) == {"pull_request_target"}
    assert blocked("on:\n  push:\n    branches: [main]\njobs: {}\n") == set()


def test_there_are_workflows_to_check():
    assert WORKFLOWS and {path.name for path in WORKFLOWS} >= {"ci.yml", "nightly-release.yml"}


@pytest.mark.parametrize("path", WORKFLOWS, ids=[path.name for path in WORKFLOWS])
def test_no_workflow_triggers_on_an_event_github_blocks_here(path):
    found = blocked(path.read_text(encoding="utf-8"))
    assert not found, (
        f"{path.name} triggers on {sorted(found)}, which GitHub blocks in a public repository "
        f"without an Actions event policy: every such run ends in `startup_failure` (#1207)")
