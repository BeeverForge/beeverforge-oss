"""A card's start is on its record, whatever the card delivers.

WHAT HAPPENED. A card that delivered a design record ran, was read by the review and was filed; its
story said "started: not recorded". Another card's story dated its start at the moment its pull
request opened, seven minutes after its job had begun.

WHY. The card's door had no row for a start: `picked_up` was named and undecided, so the story
inferred the start from the first trace a run leaves — a pull request, a park, a question, a
refusal. A card of documents opens no pull request and, when all goes well, leaves none of the
others: its first trace is its delivery, and nothing said it had begun.

THE RULE. A job that begins on a card records `picked_up` on the card's record, once per run, from
every place a job begins: the worker's activity (a box of its own or a remote one) and the attended
driver. It moves nothing — where the card is stays the box's progress marks' to write — and it costs
the run nothing: a record that cannot be written is said in the log and the run goes on. The story
reads the start from it, and from the older traces only where a record holds no start.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.lifecycle import CardEvent, record, transition
from beeverforge.lifecycle import story as stories
from beeverforge.lifecycle.record import History, Row
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    _board,
    _column,
    _queued,
    _tracker,
    deployment,
)
from tests.test_a_needs_action_settles_when_what_it_blocked_moved_on import _the_job_runs


def _rows(project, ref: str) -> list:
    return list(record.read(record.keyed_sink(), project.name, ref).rows)


def _starts(project, ref: str) -> list:
    return [r for r in _rows(project, ref) if r.event == "picked_up"]


def _run(acts, ref: str, *, sandbox: str = "worktree"):
    from beeverforge.runtime.temporal.io import RunJobInput

    return acts._do_run_job(RunJobInput(project="p", issue=ref, sandbox=sandbox))  # noqa: SLF001


def test_a_document_card_with_no_pull_request_has_its_start_in_its_story(deployment, monkeypatch):
    ref = _queued(deployment)
    ran: list = []
    acts = _the_job_runs(monkeypatch, deployment, ran=ran)
    _run(acts, ref)
    # what the filing of its documents settles the card as: delivered, with no merge before it
    transition(deployment, ref, CardEvent.DELIVERED, by="the workflow",
               facts={"note": "filed", "deploy": {"status": "success", "run_sha": "a" * 40,
                                                  "merge_sha": "b" * 40}},
               tracker=_tracker(deployment), board=_board(deployment))

    told = stories.story(record.read(record.keyed_sink(), deployment.name, ref), card=ref)

    assert ran == [ref]
    assert told.started is not None and told.started.by == "the factory", told
    assert "started" not in told.missing and told.pull_request is None
    assert told.delivered is not None and told.started.at <= told.delivered.at
    assert [r["kind"] for r in stories.rows(told) if r["kind"] == "started"] == ["started"]


def test_a_start_moves_nothing_and_says_nothing_on_the_card(deployment, monkeypatch):
    ref = _queued(deployment)
    before = record.read(record.keyed_sink(), deployment.name, ref).latest_move
    said = len(_tracker(deployment).comments(ref) or [])

    _run(_the_job_runs(monkeypatch, deployment, ran=[]), ref)

    [start] = _starts(deployment, ref)
    assert start.effects == (), start
    assert record.read(record.keyed_sink(), deployment.name, ref).latest_move == before
    assert _column(deployment, ref) == "todo", "the start moved the card"
    assert len(_tracker(deployment).comments(ref) or []) == said, "the start commented on the card"


def test_a_run_tried_again_by_the_engine_is_one_start_and_a_second_run_another(deployment,
                                                                               monkeypatch):
    import beeverforge.runtime.temporal.activities as activities

    ref = _queued(deployment)
    acts = _the_job_runs(monkeypatch, deployment, ran=[])
    for attempt in ("picked_up-run1-7", "picked_up-run1-7", "picked_up-run1-21"):
        monkeypatch.setattr(activities, "_this_activitys_event", lambda _e, said=attempt: said)
        _run(acts, ref)

    assert [r.event_id for r in _starts(deployment, ref)] == ["picked_up-run1-7",
                                                              "picked_up-run1-21"]


def test_a_remote_box_records_the_start_on_the_worker(deployment, monkeypatch):
    ref = _queued(deployment)
    acts = _the_job_runs(monkeypatch, deployment, ran=[])
    monkeypatch.setattr(acts, "installed_box_traits", lambda _s: SimpleNamespace(remote=True))
    monkeypatch.setattr(acts, "_run_remote", lambda inp, run_id: "remote")

    assert _run(acts, ref, sandbox="far") == "remote"
    assert len(_starts(deployment, ref)) == 1


def test_the_attended_driver_records_the_start(deployment, monkeypatch):
    from beeverforge import cli
    from beeverforge.contracts import JobState, RunResult

    ref = _queued(deployment)
    seen: list = []

    def run(issue, **_kw):
        seen.append(len(_starts(deployment, ref)))
        return RunResult(ticket_id=issue, state=JobState.ON_HOLD)

    monkeypatch.setattr(cli, "build_runner", lambda *a, **k: SimpleNamespace(
        run=run, tracker=_tracker(deployment)))

    cli._drive_one(deployment, ref, sandbox="worktree", image="", review=False)  # noqa: SLF001

    assert seen == [1], "the start was not on the record when the run began"


def test_a_start_that_cannot_be_recorded_is_said_and_the_run_goes_on(deployment, monkeypatch,
                                                                     caplog):
    ran: list = []
    acts = _the_job_runs(monkeypatch, deployment, ran=ran)
    ref = _queued(deployment)
    monkeypatch.setattr("beeverforge.adapters.tracker.local.LocalTracker.get_ticket",
                        lambda self, ref: (_ for _ in ()).throw(RuntimeError("429")))

    with caplog.at_level("WARNING"):
        _run(acts, ref)

    assert ran == [ref], "a start nobody could record stopped the run"
    assert "BEEVERFORGE_CARD_START_UNRECORDED" in caplog.text and f"card={ref}" in caplog.text


def test_what_was_said_on_the_card_still_reaches_the_run_that_just_started(deployment,
                                                                          monkeypatch):
    """THE START IS WRITTEN A MOMENT BEFORE THE RUN READS THE THREAD: it must not become the cut of
    what people said, or every run would be handed nothing."""
    from beeverforge.runtime import endings

    ref = _queued(deployment)
    _tracker(deployment).comment(ref, "the spreadsheet is in the shared drive")
    with_start: list = []
    acts = _the_job_runs(monkeypatch, deployment, ran=[])
    before = endings.instruction_for(deployment, ref, tracker=_tracker(deployment))
    _run(acts, ref)
    with_start = endings.instruction_for(deployment, ref, tracker=_tracker(deployment))

    assert len(_starts(deployment, ref)) == 1
    assert with_start == before


# ── the story ──────────────────────────────────────────────────────────────────────────────────

def _row(seq: int, event: str, at: str, **facts) -> Row:
    return Row(card="7", seq=seq, event_id=f"e{seq}", event=event, by="x", facts=facts, ts=at)


@pytest.mark.parametrize("rows, started", [
    # refused before any lane, then picked up: the start is the pick-up
    ([_row(1, "refused", "T1"), _row(2, "picked_up", "T2"), _row(3, "pr_opened", "T3")], "T2"),
    # its pull request opened minutes after the job began
    ([_row(1, "picked_up", "T1"), _row(2, "pr_opened", "T2")], "T1"),
    # a record from before starts were written: the first trace its run left, as always
    ([_row(1, "filed", "T1"), _row(2, "pr_opened", "T2")], "T2"),
    # run twice: the first of them
    ([_row(1, "picked_up", "T1"), _row(2, "skipped", "T2"), _row(3, "picked_up", "T3")], "T1"),
], ids=["refused-first", "before-its-pull-request", "an-older-record", "twice"])
def test_the_story_reads_the_start_from_the_start(rows, started):
    assert stories.story(History(rows=tuple(rows)), card="7").started.at == started


def test_a_card_nobody_started_still_says_so():
    told = stories.story(History(rows=(_row(1, "filed", "T1"),)), card="7")

    assert told.started is None and "started" in told.missing
