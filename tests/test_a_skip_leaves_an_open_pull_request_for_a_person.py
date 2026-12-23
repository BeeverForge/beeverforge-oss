"""A job skipped while its pull request is open leaves its card waiting for a person, whoever
writes the card first (#938).

TWO HANDS SETTLE A SKIPPED CARD. The catalogue's `skip` row moves it through its door as the person
decides; the job, signalled, then settles it too (`JobWorkflow._skip` → `settle_ticket`). A skip
answered as the OPTION of a decision reaches the job alone. So each case here runs both ways, with
the REAL workflow on Temporal's time-skipping server, the REAL `settle_ticket`, the REAL catalogue
row and the REAL local board and card record. Only the box and the forge are faked.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts import JobState, RunResult
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import JobParams, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import test_a_job_whose_pull_request_was_merged_outside_it_ends as outside
from tests.a_pull_request_awaiting_review_on_each_row import ROWS

pytestmark = pytest.mark.owns_its_engine

ROOM, PR = "acme", outside.PR
HELD = "a check only a person can settle"
BY = Actor(id="rob", display="Rob", via="panel", admin=True)
QUIET = [a for a in outside.QUIET if a is not outside.spy_settle]


@pytest.fixture(autouse=True)
def _fresh():
    outside.FORGE.clear()
    outside.RUNS.clear()


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.fixture
def board(tmp_path, monkeypatch, env):
    """The project, its real local board and its record — and the catalogue's client on `env`."""
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    registry = ProjectRegistry()
    registry.add(Project(name=ROOM, repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo=ROOM, options={})))
    project = registry.get(ROOM)
    LocalBoardSetup().create(project=project, owner="", title=ROOM, token=None)

    async def connected():
        return env.client, None

    monkeypatch.setattr(catalog, "_connected", connected)
    return _Board(project, build_tracker(project))


class _Board:
    def __init__(self, project, tracker) -> None:
        self.project, self.tracker = project, tracker
        self.card = tracker.create_ticket(title="Export the report",
                                          body="## Objective\n\nExport it\n").lstrip("#")
        assert tracker.set_state(self.card, JobState.ON_HOLD) is True

    def column(self) -> str:
        from beeverforge.adapters.board import build_board

        board = build_board(self.project)
        return board.stage_key((board.columns() or {})[self.card])

    def comments(self) -> list[str]:
        return [c.body for c in self.tracker.comments(self.card) or []]


@activity.defn(name="run_job")
async def holds_with_its_pr(inp: RunJobInput) -> RunResult:
    return outside._hold(inp, HELD, pr=PR)


@activity.defn(name="run_job")
async def holds_without_a_pr(inp: RunJobInput) -> RunResult:
    return outside._hold(inp, HELD)


async def _run(env, board, box, *, how: str, parks: tuple[str, ...] = (HELD,)) -> None:
    """The job through its `parks`, resumed between them, then the skip by `how` — and its end."""
    async with Worker(env.client, task_queue=outside.TQ, workflows=[JobWorkflow],
                      activities=[box, acts.settle_ticket, *QUIET]):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project=ROOM, issue=board.card, promote=False),
            id=tv.job_id(ROOM, board.card), task_queue=outside.TQ)
        for n, note in enumerate(parks):
            if n:
                await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
            await outside._parked_on(h, env, note)
        if how == "the skip row":
            out = await catalog._skip(project=ROOM, issue=board.card, by=BY)
            assert out.ok, out.message
        else:
            await h.signal(JobWorkflow.act_on_impediment, args=["skip"])
        result = await h.result()
    assert result.state == JobState.SKIPPED, (result.state, result.note)


WAYS = ["the skip row", "an option of the park"]


@pytest.mark.parametrize("how", WAYS)
async def test_a_skip_with_an_open_pull_request_leaves_the_card_in_review(env, board, how):
    await _run(env, board, holds_with_its_pr, how=how)

    assert board.column() == "needs_review"
    [said] = board.comments()
    assert f"{PR} is left open for a person" in said and "backlog" not in said.lower(), said


@pytest.mark.parametrize("how", WAYS)
async def test_a_skip_with_no_pull_request_sends_the_card_to_the_backlog(env, board, how):
    await _run(env, board, holds_without_a_pr, how=how)

    assert board.column() == "backlog"
    [said] = board.comments()
    assert "backlog" in said and "pull request" not in said, said


@pytest.mark.parametrize("how", WAYS)
async def test_a_park_that_names_no_pull_request_still_leaves_the_one_the_job_opened(
        env, board, how):
    """The first pass names its pull request, the second parks on a gate and names none."""
    await _run(env, board, outside.conflict_naming_its_pr_then_a_gate, how=how,
               parks=("cannot be auto-rebased", outside.GATE))

    assert board.column() == "needs_review"
    [said] = board.comments()
    assert f"{PR} is left open for a person" in said, said


async def test_a_pull_request_closed_outside_the_job_is_not_one_left_open(env, board):
    """The job ends as skipped here too, with the pull request it names CLOSED (#766)."""
    outside.FORGE.update(status="closed")
    async with Worker(env.client, task_queue=outside.TQ, workflows=[JobWorkflow],
                      activities=[outside.a_pull_request_opened, acts.settle_ticket, *QUIET]):
        result = await env.client.execute_workflow(
            JobWorkflow.run, JobParams(project=ROOM, issue=board.card, promote=False),
            id=tv.job_id(ROOM, board.card), task_queue=outside.TQ)

    assert result.state == JobState.SKIPPED, (result.state, result.note)
    assert board.column() == "backlog"
    [said] = board.comments()
    assert f"{PR} was closed without merging" in said and "left open" not in said, said


@pytest.mark.parametrize("named, earlier, ended, unfiled, left", [
    (PR, "", "", False, PR),
    ("", PR, "", False, PR),
    ("", "", "", False, ""),
    (PR, PR, "closed", False, ""),
    (PR, PR, "merged", False, ""),
    (PR, PR, "", True, ""),     # merged, and its documents were not filed: parked after the merge
], ids=["named by the park", "opened by an earlier pass", "none", "seen closed", "seen merged",
        "merged and its documents not filed"])
def test_only_a_pull_request_not_seen_to_end_is_left_open(named, earlier, ended, unfiled, left):
    job = JobWorkflow()
    job._job_pr, job._pr_end = earlier, ended
    park = RunResult(ticket_id="1", state=JobState.ON_HOLD, pr_url=named or None,
                     documents_unfiled=unfiled)

    assert job._pr_left_open(park) == left


async def test_a_skip_given_once_the_pull_request_was_seen_closed_leaves_none_open(monkeypatch):
    """A person's skip and the pull request's closing can reach the job together: the park names the
    pull request and the job has seen it end, so the settle is told none is left open."""
    from beeverforge.runtime.temporal import workflow as wf

    job = JobWorkflow()
    job._job_pr, job._pr_end = PR, "closed"
    settled: list[dict] = []

    async def settle(params, state, note, **kw):
        settled.append({"state": state, "note": note, **kw})

    monkeypatch.setattr(job, "_settle", settle)
    monkeypatch.setattr(wf.workflow, "patched", lambda _id: True)
    monkeypatch.setattr(wf.workflow, "info", lambda: SimpleNamespace(run_id="run-1"))
    monkeypatch.setattr(wf.workflow, "now", lambda: datetime(2026, 1, 1, tzinfo=UTC))
    park = RunResult(ticket_id="1", state=JobState.ON_HOLD, pr_url=PR)

    job._params = JobParams(project=ROOM, issue="1", promote=False)
    await job._skip(job._params, park, HELD, by_a_person=True)

    [said] = settled
    assert said["state"] == JobState.SKIPPED and said["open_pr"] == "", said
    assert "left open" not in said["note"] and "backlog" in said["note"], said["note"]


async def test_a_second_press_of_skip_is_answered_and_writes_nothing_again(env, board, monkeypatch):
    """Two presses before the job hears the first: the second is answered from the card's record."""
    async def sent(*_a, **_k):
        presses.append("sent")

    async def leaves(project, issue):
        return {"pr_url": PR, "event_id": "skipped-run-1"}

    presses: list[str] = []
    monkeypatch.setattr(tv, "act_job", sent)
    monkeypatch.setattr(catalog, "_what_a_skip_leaves", leaves)

    first = await catalog._skip(project=ROOM, issue=board.card, by=BY)
    second = await catalog._skip(project=ROOM, issue=board.card, by=BY)

    assert first.ok and second.ok, (first.message, second.message)
    assert presses == ["sent"] and "already taken" in second.message, second.message
    assert len(board.comments()) == 1 and board.column() == "needs_review"


# ── each tracker that maps `SKIPPED`, moved by the door's own table, executor and port ──────────

#: A tracker's row, and what its board calls the backlog.
TRACKERS = {"local tracker": "Backlog", "GitHub Projects": "OPT_BACKLOG", "Jira tracker": "Backlog",
            "Azure Boards tracker": "To Do"}


def _the_door_writes_the_column(facts: dict):
    from beeverforge.lifecycle import CardEvent, executor, record
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.lifecycle.table import Column, consequences

    column = tuple(e for e in consequences(CardEvent.SKIPPED, facts) if isinstance(e, Column))

    def move(tracker, ref: str) -> None:
        row = record.Row(card=ref, seq=1, event_id="skipped-run-1", event="skipped", by="rob",
                         why="", before="", after="", effects=("column",), facts=facts)
        [(_, came_to)] = executor.apply(
            Ports(SimpleNamespace(name=ROOM), tracker=tracker, board=None), row, column)
        assert came_to == "moved"

    return move


@pytest.mark.parametrize("row", list(TRACKERS))
def test_every_tracker_keeps_a_card_with_an_open_pull_request_in_its_review_column(
        row, tmp_path, monkeypatch):
    where = ROWS[row](True, tmp_path, monkeypatch,
                      move=_the_door_writes_the_column({"pr_left_open": True, "pr_url": PR}))

    assert where.landed == where.review


@pytest.mark.parametrize("row", list(TRACKERS))
def test_every_tracker_sends_a_card_with_no_pull_request_to_its_backlog(
        row, tmp_path, monkeypatch):
    where = ROWS[row](True, tmp_path, monkeypatch, move=_the_door_writes_the_column({}))

    assert where.landed == TRACKERS[row]


@pytest.mark.parametrize("language, open_, gone", [
    ("en", "its pull request is still open", "backlog"),
    ("pt-BR", "o pull request dele continua aberto", "backlog")])
def test_its_requester_is_told_the_pull_request_is_open_and_not_that_the_card_went_back(
        language, open_, gone):
    from beeverforge.lifecycle import CardEvent
    from beeverforge.lifecycle.table import Tell, consequences
    from beeverforge.product import voice

    [told] = [e for e in consequences(CardEvent.SKIPPED, {"pr_left_open": True})
              if isinstance(e, Tell)]
    said = voice.card_moved(told.notice, ref="7", title="Export", language=language)

    assert open_ in said and gone not in said, said
