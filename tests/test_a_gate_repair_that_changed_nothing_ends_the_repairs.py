"""A gate repair that leaves the tree as it found it is the last one: no tree is repaired twice.

WHAT A DEPLOYMENT SAW. A card's gates were red and could not be made green by any edit the repair
was allowed. Every repair pass ended in a minute saying it changed nothing, and after each one the
whole gates ran again on the same tree and another repair was paid for, for the better part of half
an hour a time, with the project's lane held.

THE RULE. The gates run once more after such a pass, because the red may have been where they run
and not in the tree. Green, the job goes on; still red, it stops there.

The real `JobRunner` on real git and the real box. The project is a Go service whose gates are its
tests, a build and a lint, and the red one is the build; each run of the build on the card's branch
leaves a line in a file outside the tree, and each pass of the builder is one act of a script.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)
from beeverforge.contracts import stop as stops
from tests import test_walking_skeleton as spine

repo = spine.repo

WHY = "I changed nothing: the card forbids editing the tests that fail, and they cannot pass."
PR = "https://forge/pr/1"


def _write(root: Path, name: str, text: str = "package orders\n") -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text)


def _does(*names: str, drop: str = "", commits: bool = False, **result):
    """One pass: write `names`, delete `drop`, and answer `WHY` unless told otherwise."""
    def act(workspace: Path) -> AgentRunResult:
        for name in names:
            _write(workspace, name)
        if drop:
            (workspace / drop).unlink()
        if commits:
            for args in (["add", "-A"], ["commit", "-qm", "the builder's own commit"]):
                subprocess.run(["git", "-c", "user.name=b", "-c", "user.email=b@example.invalid",
                                *args], cwd=workspace, check=True, capture_output=True)
        return AgentRunResult(**{"ok": True, "summary": WHY, "cost_usd": 0.01,
                                 "resume_handle": "session-1", **result})
    return act


NOTHING = _does()
HANDLER, FIXED = "internal/orders/handler.go", "internal/orders/fixed.go"


class _Builder:
    """Each pass does the next act; one past the script's end changes nothing."""

    def __init__(self, first, *repairs) -> None:
        self.first, self.script, self.repairs = first, list(repairs), 0

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        return self.first(workspace.path)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        self.repairs += 1
        return (self.script.pop(0) if self.script else NOTHING)(workspace.path)


class _Service:
    """The Go service and its job."""

    def __init__(self, repo: Path, tmp_path: Path, *passes, red: str = f"test -f {FIXED}",
                 forge=None, **manifest) -> None:
        self.runs = tmp_path / "builds"
        self.agent = _Builder(*passes)
        self.forge = forge or spine.FakeForge()
        self.tracker = spine.FakeTracker(
            Ticket(id="#1", title="list the orders", objective="list the orders", repo="o/orders",
                   acceptance_criteria=[AcceptanceCriterion(text="the orders are listed")]),
            assignees=["someone"])
        build = spine.of_the_card(f"echo 'go build ./...' >> {self.runs}; {red}")
        self.runner = spine._runner(
            repo, self.tracker,
            Manifest(validate={"test": "true", "build": build, "lint": "true"},
                     **{"repair_max_attempts": 5, **manifest}),
            tmp_path, agent=self.agent, forge=self.forge)

    def builds(self) -> int:
        return len(self.runs.read_text().splitlines()) if self.runs.exists() else 0


def test_after_a_repair_that_changes_nothing_the_gates_run_once_and_no_other_repair_is_made(
        repo: Path, tmp_path: Path):
    service = _Service(repo, tmp_path, _does(HANDLER))

    result = service.runner.run("#1")

    assert (service.builds(), service.agent.repairs) == (2, 1)
    assert result.state is JobState.ON_HOLD and service.forge.opened is None
    assert result.repair_attempts == 1
    assert result.stop.code == stops.GATES_RED and result.stop.tried == {"repair": 1}


def test_the_hold_names_the_red_gate_and_quotes_the_builder_and_keeps_the_work(
        repo: Path, tmp_path: Path):
    service = _Service(repo, tmp_path, _does(HANDLER))

    result = service.runner.run("#1")

    first = result.note.splitlines()[0]
    assert "`build`" in result.note and WHY in result.note and WHY not in first
    assert "changed nothing" in result.note
    assert any(WHY in comment for comment in service.tracker.comments)
    assert result.resume_handle == "session-1"
    kept = subprocess.run(["git", "-C", str(tmp_path / "origin.git"), "cat-file", "-e",
                           f"refs/heads/{result.branch}:{HANDLER}"], capture_output=True)
    assert kept.returncode == 0


def test_a_credential_in_the_builders_words_is_withheld_from_the_hold(repo: Path, tmp_path: Path):
    token = "ghp_" + "Z9" * 18  # built at run time: no credential-shaped literal in the tree
    service = _Service(repo, tmp_path, _does(HANDLER),
                       _does(summary=f"I changed nothing, the token {token} is refused."))

    result = service.runner.run("#1")

    assert "I changed nothing, the token" in result.note
    assert token not in result.note and not any(token in c for c in service.tracker.comments)


def test_a_value_of_the_gates_environment_with_no_shape_is_withheld_from_the_hold(
        repo: Path, tmp_path: Path, monkeypatch):
    """A name the box reads as a credential's and no scrub by shape or name does."""
    plain = "plain-words-nobody-would-guess-4821"
    monkeypatch.setenv("ORDERS_ADO_PAT", plain)
    service = _Service(repo, tmp_path, _does(HANDLER),
                       _does(summary=f"I changed nothing, {plain} is refused."))

    result = service.runner.run("#1")

    assert "I changed nothing, " in result.note and "is refused." in result.note
    assert plain not in result.note and not any(plain in c for c in service.tracker.comments)


def test_the_hold_quotes_what_the_builder_said_was_missing(repo: Path, tmp_path: Path):
    needed = "the order of the columns, which no document gives"
    block = json.dumps({"missing_material": {"needed": needed}})
    service = _Service(repo, tmp_path, _does(HANDLER),
                       _does(summary=f"I looked around first.\n\n```json\n{block}\n```"))

    result = service.runner.run("#1")

    assert needed in result.note
    assert "I looked around first." not in result.note and "missing_material" not in result.note


def test_the_hold_says_it_where_the_unchanged_repair_was_the_last_one_allowed(
        repo: Path, tmp_path: Path):
    service = _Service(repo, tmp_path, _does(HANDLER), repair_max_attempts=1)

    result = service.runner.run("#1")

    assert (service.builds(), service.agent.repairs) == (2, 1)
    assert result.state is JobState.ON_HOLD
    assert "changed nothing" in result.note and WHY in result.note


def test_an_adjusts_hold_says_it_too_where_that_repair_was_the_last_one_allowed(
        repo: Path, tmp_path: Path):
    service = _Service(repo, tmp_path, _does(HANDLER, FIXED), _does(drop=FIXED),
                       repair_max_attempts=1)
    assert service.runner.run("#1").state is JobState.PR_OPEN
    service.runs.unlink()

    result = service.runner.repair_ci("#1", "drop the fixed file", pr_url=PR, human=True)

    assert (service.builds(), service.agent.repairs) == (2, 2)
    assert result.state is JobState.ON_HOLD
    assert "changed nothing" in result.note and WHY in result.note


def test_a_red_that_was_not_the_trees_passes_when_the_gates_run_again(
        repo: Path, tmp_path: Path):
    """A service that was not up the first time: the repair had nothing to change."""
    up = tmp_path / "database-is-up"
    service = _Service(repo, tmp_path, _does(HANDLER), red=f"test -f {up} || {{ touch {up}; false; }}")

    result = service.runner.run("#1")

    assert (service.builds(), service.agent.repairs) == (2, 1)
    assert result.state is JobState.PR_OPEN, result.note


def test_a_repair_that_changes_something_is_followed_by_another_and_one_that_does_not_is_the_last(
        repo: Path, tmp_path: Path):
    service = _Service(repo, tmp_path, _does(HANDLER), _does("internal/orders/query.go"))

    result = service.runner.run("#1")

    assert (service.builds(), service.agent.repairs) == (3, 2)
    assert result.state is JobState.ON_HOLD and result.stop.tried == {"repair": 2}


@pytest.mark.parametrize("commits", [False, True], ids=["left to the job", "the builder's own"])
def test_a_repair_that_mends_the_build_has_its_gates_run_once_and_the_job_goes_on(
        repo: Path, tmp_path: Path, commits):
    service = _Service(repo, tmp_path, _does(HANDLER), _does(FIXED, commits=commits))

    result = service.runner.run("#1")

    assert (service.builds(), service.agent.repairs) == (2, 1)
    assert result.state is JobState.PR_OPEN, result.note


def test_a_paused_repair_that_changed_nothing_stays_a_pause(repo: Path, tmp_path: Path):
    service = _Service(repo, tmp_path, _does(HANDLER),
                       _does(ok=False, pause_reason="rate_limit",
                             retry_at="2026-12-20T01:00:00Z"))

    result = service.runner.run("#1")

    assert result.state is JobState.PAUSED and service.builds() == 1


def test_a_repair_that_did_not_finish_is_followed_by_the_gates_as_before(
        repo: Path, tmp_path: Path):
    unfinished = _does(ok=False)
    service = _Service(repo, tmp_path, _does(HANDLER), unfinished, unfinished,
                       repair_max_attempts=2)

    result = service.runner.run("#1")

    assert (service.builds(), service.agent.repairs) == (3, 2)
    assert WHY not in result.note and result.stop.code == stops.GATES_RED


def test_a_repair_that_reaches_the_cost_ceiling_ends_as_it_did(repo: Path, tmp_path: Path):
    service = _Service(repo, tmp_path, _does(HANDLER), _does(cost_usd=5.0), max_cost_usd=1.0)

    result = service.runner.run("#1")

    assert result.stop.code == stops.COST_CEILING and service.builds() == 2


def test_a_repair_that_writes_only_a_workflow_the_commit_drops_is_still_handed_over(
        repo: Path, tmp_path: Path):
    """The tree is as it was, and the failing test reads the file the pass wrote: a person's."""
    _write(repo, "tests/test_pipeline.py",
           "def test_shape():\n    assert 'vet' in open('.github/workflows/ci.yml').read()\n")
    spine._git(["add", "-A"], repo)
    spine._git(["commit", "-qm", "a test that reads the pipeline"], repo)
    spine._git(["push", "-q", "origin", "main"], repo)
    service = _Service(repo, tmp_path, _does(HANDLER), _does(".github/workflows/ci.yml"),
                       red="echo 'FAILED tests/test_pipeline.py::test_shape - vet'; echo '1 failed'; false")

    result = service.runner.run("#1")

    assert result.state is JobState.NEEDS_WORKFLOW_CHANGE, result.note
    assert (service.builds(), service.agent.repairs) == (2, 1)


def test_an_adjusts_repair_that_changes_nothing_is_its_last_and_nothing_is_pushed(
        repo: Path, tmp_path: Path):
    service = _Service(repo, tmp_path, _does(HANDLER, FIXED), _does(drop=FIXED))
    assert service.runner.run("#1").state is JobState.PR_OPEN
    service.runs.unlink()

    result = service.runner.repair_ci("#1", "drop the fixed file", pr_url=PR, human=True)

    assert (service.builds(), service.agent.repairs) == (2, 2)  # the adjust, then one repair
    assert result.state is JobState.ON_HOLD and result.code_changed is False
    assert result.stop.code == stops.CORRECTION_RED and result.stop.tried == {"repair": 1}
    assert WHY in result.note and "changed nothing" in result.note
