"""A release moves its card through columns the board has, and leaves no state label behind.

The promotion marked the card with a state that no column map named. The move was refused, the
GitHub row wrote its fallback `beeverforge:<state>` label, and nothing ever took it off: a
delivered card in Done went on saying that it was being released. The states asked about here are
the ones the code declares a job writes, so a new one without a column fails here.
"""

from __future__ import annotations

import json
import logging
import subprocess

import pytest

from beeverforge.adapters.tracker.base import column_keys
from beeverforge.adapters.tracker.github import GitHubIssuesTracker
from beeverforge.adapters.tracker.github_project import STATUS_MAP, GitHubProjectBoard
from beeverforge.contracts import JobState
from beeverforge.contracts.manifest import Environment, Manifest
from beeverforge.contracts.state import MARKS_WITHOUT_A_COLUMN, PROGRESS_MARKS
from beeverforge.lifecycle.handed_back import OUTCOMES
from tests.a_pull_request_awaiting_review_on_each_row import ROWS

#: The marks a job writes on the card itself, and the outcomes written for it through the door.
_WRITTEN = sorted((PROGRESS_MARKS | set(OUTCOMES)) - MARKS_WITHOUT_A_COLUMN)


@pytest.mark.parametrize("state", _WRITTEN, ids=lambda s: s.value)
def test_every_state_a_job_writes_has_a_column_key(state):
    """The one table every board resolves its column from."""
    assert column_keys(state), f"{state.value} has no column on any board"


@pytest.mark.parametrize("state", _WRITTEN, ids=lambda s: s.value)
def test_every_state_a_job_writes_is_on_the_github_map(state):
    assert state in STATUS_MAP


_STEPS = [JobState.PROD_RELEASING, JobState.ROLLING_BACK]


@pytest.mark.parametrize("row", [name for name in ROWS if name.endswith(("tracker", "Projects"))])
@pytest.mark.parametrize("state", _STEPS, ids=lambda s: s.value)
def test_a_release_step_moves_the_card_on_each_tracker(row, state, tmp_path, monkeypatch):
    moved = []

    def move(tracker, ref):
        moved.append(tracker.set_state(ref, state))

    ROWS[row](False, tmp_path, monkeypatch, move=move)

    assert moved == [True], f"{row}: the board refused {state.value}"


class _GitHub:
    """`gh` answered for one issue on a Projects board: its labels, and the column it is in."""

    OPTIONS = ("Backlog", "TO-DO", "In progress", "In review", "Needs Action", "Done")

    def __init__(self, *labels: str) -> None:
        self.labels = set(labels)
        self.column = "TO-DO"
        self.refuses_moves = False
        #: which label call is refused: "read", "removal" or neither
        self.refuses_label = None
        self.closed_as = None

    def __call__(self, argv, **kw):
        joined, code, out = " ".join(argv), 0, ""
        if "projectV2(number: " in joined and "options" in joined:
            out = json.dumps({"data": {"organization": {"projectV2": {"id": "PID", "field": {
                "id": "FID", "options": [{"name": n, "id": n} for n in self.OPTIONS]}}}}})
        elif "repository(owner:" in joined:
            out = json.dumps({"data": {"repository": {"issue": {"id": "NODE7"}}}})
        elif "addProjectV2ItemById" in joined:
            out = json.dumps({"data": {"addProjectV2ItemById": {"item": {"id": "ITEM7"}}}})
        elif "updateProjectV2ItemFieldValue" in joined:
            if self.refuses_moves:
                code = 1
            else:
                self.column = next(a for a in argv if a.startswith("option=")).split("=", 1)[1]
                out = json.dumps({"data": {"updateProjectV2ItemFieldValue": {
                    "projectV2Item": {"id": "ITEM7"}}}})
        elif "/labels" in joined and self.refuses_label == "read":
            code = 1
        elif argv[1:3] == ["issue", "edit"] and (
                self.refuses_label == "removal" and "--remove-label" in argv):
            code = 1
        elif argv[1:3] == ["issue", "close"]:
            self.closed_as = argv[argv.index("--reason") + 1]
        elif "/labels" in joined:
            out = json.dumps([{"name": n} for n in sorted(self.labels)])
        elif argv[1:3] == ["issue", "view"] and "labels" in argv:
            out = json.dumps({"labels": [{"name": n} for n in sorted(self.labels)]})
        elif argv[1:3] == ["issue", "view"]:
            out = "OPEN\n"
        elif argv[1:3] == ["issue", "edit"]:
            for flag, name in zip(argv, argv[1:], strict=False):
                if flag == "--add-label":
                    self.labels.add(name)
                elif flag == "--remove-label":
                    self.labels.discard(name)
        return subprocess.CompletedProcess(argv, code, stdout=out, stderr="refused" if code else "")


def _tracker(monkeypatch, github: _GitHub) -> GitHubIssuesTracker:
    monkeypatch.setattr(subprocess, "run", github)
    tracker = GitHubIssuesTracker("o/r", token="t")
    tracker.board = GitHubProjectBoard("org", "6", token="t")
    return tracker


class _Observer:
    def deploy_status(self, *, env, ref):
        return "success"

    def health(self, *, url):
        return True


class _Forge:
    def create_tag(self, *, tag, ref):
        pass


class _Notifier:
    def notify(self, *, message, level="info"):
        return True


def test_a_release_moves_the_card_to_done_with_no_refused_move_and_no_label(monkeypatch, caplog):
    from beeverforge.orchestrator.promotion import PromotionRunner

    github = _GitHub("bug")
    tracker = _tracker(monkeypatch, github)
    runner = PromotionRunner(
        tracker=tracker, forge=_Forge(), observer=_Observer(), notifier=_Notifier(),
        manifest=Manifest(environments={"prod": Environment(deploy_ref="prod")}))

    result = runner.release_prod("7", version="1.0.0", approver="Sam")
    # the delivery is handed back, and the worker writes it through the card's door
    tracker.set_state("7", result.state)

    assert github.column == "Done"
    assert github.labels == {"bug"}
    assert "BEEVERFORGE_BOARD_MOVE_FAILED" not in caplog.text


@pytest.mark.parametrize("later", [JobState.REVIEWING, JobState.DONE], ids=lambda s: s.value)
def test_a_move_the_board_takes_removes_the_label_an_earlier_refusal_left(monkeypatch, later):
    github = _GitHub("bug")
    tracker = _tracker(monkeypatch, github)
    github.refuses_moves = True
    tracker.set_state("7", JobState.IMPLEMENTING)
    assert github.labels == {"bug", "beeverforge:implementing"}

    github.refuses_moves = False
    tracker.set_state("7", later)

    assert github.labels == {"bug"}


def test_a_label_of_the_deployments_own_that_begins_the_same_way_stays(monkeypatch):
    github = _GitHub("beeverforge:pilot", "beeverforge:on_hold")

    _tracker(monkeypatch, github).set_state("7", JobState.REVIEWING)

    assert github.labels == {"beeverforge:pilot"}


def test_closing_a_card_removes_the_label_an_earlier_refusal_left(monkeypatch):
    github = _GitHub("bug", "beeverforge:on_hold")

    _tracker(monkeypatch, github).close_ticket("7", "", delivered=True)

    assert github.column == "Done"
    assert github.labels == {"bug"}


@pytest.mark.parametrize("refused", ["read", "removal"])
def test_a_refused_label_call_is_logged_and_the_move_and_the_close_stand(
        monkeypatch, caplog, refused):
    github = _GitHub("bug", "beeverforge:on_hold")
    github.refuses_label = refused

    assert _tracker(monkeypatch, github).set_state("7", JobState.DONE) is True

    assert github.column == "Done"
    assert github.closed_as == "completed"
    assert github.labels == {"bug", "beeverforge:on_hold"}
    assert any(r.levelno == logging.WARNING and "state label" in r.getMessage()
               and "o/r#7" in r.getMessage() for r in caplog.records)
