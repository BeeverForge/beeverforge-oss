"""A job ended by `skip`, `stop` or `discard` under a card already delivered leaves the card in Done.

The actions end such a job in the engine alone and say its card "was left there" (#766). The
workflow's own end then settles the card as `skipped` (`JobWorkflow._skip` → `settle_ticket`),
which on a card still under a job sends it back to the backlog. Here the REAL `settle_ticket`
runs, as the worker runs it, against the REAL local board, on a card its pull request's merge
delivered: the card's door refuses the skip there, and nothing moves it out of Done.
"""

from __future__ import annotations

import asyncio

import pytest
from temporalio.testing import ActivityEnvironment

from beeverforge.contracts import JobState
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import HoldSyncInput

ROOM = "acme"


@pytest.fixture
def project(tmp_path, monkeypatch):
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    registry = ProjectRegistry()
    registry.add(Project(name=ROOM, repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo=ROOM, options={})))
    found = registry.get(ROOM)
    LocalBoardSetup().create(project=found, owner="", title=ROOM, token=None)
    return found


@pytest.fixture
def tracker(project):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(project)


def _settle(card: str, state: JobState, note: str) -> str:
    return asyncio.run(ActivityEnvironment().run(
        acts.settle_ticket,
        HoldSyncInput(project=ROOM, issue=card, state=state.value, note=note)))


def _where(project, card: str) -> tuple[str, str]:
    from beeverforge.adapters.board_db import connect

    with connect() as conn:
        row = conn.execute("SELECT state, column_key FROM cards WHERE project = ? AND ref = ?",
                           (project.name, int(card))).fetchone()
    return row["state"], row["column_key"]


def test_a_skip_settled_on_a_delivered_card_leaves_it_in_done(project, tracker):
    ref = tracker.create_ticket(title="Export the report", body="## Objective\n\nExport it\n")
    card = ref.lstrip("#")
    assert tracker.set_state(card, JobState.PR_OPEN) is True
    # the pull request merged outside the job: the card is delivered (the merged note's settle)
    assert _settle(card, JobState.DONE, "merged by hermes") == "done"
    assert _where(project, card) == ("closed", "done")

    # the job is skipped afterwards, and its own end settles what a skip settles
    said = _settle(card, JobState.SKIPPED, "Skipped from the operator's surface")

    assert said == "already-settled", said
    assert _where(project, card) == ("closed", "done"), "a skipped job moved a delivered card"


def test_a_skip_settled_on_a_card_under_its_job_sends_it_to_the_backlog(project, tracker):
    """The other side, so the test above cannot pass on a settle that moves nothing at all."""
    ref = tracker.create_ticket(title="Export the report", body="## Objective\n\nExport it\n")
    card = ref.lstrip("#")
    assert tracker.set_state(card, JobState.ON_HOLD) is True

    assert _settle(card, JobState.SKIPPED, "Skipped from the operator's surface") == "skipped"
    assert _where(project, card) == ("open", "backlog")
