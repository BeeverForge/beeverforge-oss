"""A card set aside at a conflict or at a red check starts once the forge says that is gone.

Somebody merges the other change and the conflict is over; a check is run again on the same commit
and is green. Neither leaves a commit on the card's branch, and the card was turned away as
unchanged.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from temporalio import workflow

from beeverforge import actions
from beeverforge.contracts import JobState
from beeverforge.contracts import stop as stops
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.lifecycle.record import History, Row
from beeverforge.runtime import endings, job_branch, ready
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import JobParams
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (
    _history,
    _ParkedEngine,
    _queued,
    _tracker,
    deployment,  # noqa: F401 — the fixture
)
from tests.test_the_action_layer import _AsyncReturns

ENDED_AT = "2026-12-08T10:00:00+00:00"
PROJECT = SimpleNamespace(name="acme")


def card() -> Ticket:
    return Ticket(id="67", title="Price a quote", repo="acme", objective="A price for a quote",
                  acceptance_criteria=[AcceptanceCriterion(text="a quote has a price")],
                  raw="## Objective\n\nA price for a quote\n")


def set_aside(code: str, *, on_the_ending: bool = False) -> History:
    """Parked at `code`, then set aside by a person: the stop is on the park's row, or on the
    ending itself when no park was written (the Tech Lead had it first)."""
    stamp = endings.stamp(endings.SKIPPED, "set aside", endings.digest(card()), at=ENDED_AT,
                          **({"stop": code} if on_the_ending else {}))
    park = {} if on_the_ending else {"stop": stops.kept(stops.of(code))}
    return History(rows=(
        Row(card="67", seq=1, event_id="e1", event="parked", by="w", facts=park, ts=ENDED_AT),
        Row(card="67", seq=2, event_id="e2", event="skipped", by="a",
            facts={endings.ENDED: stamp}, ts=ENDED_AT)))


class Forge:
    def __init__(self, *, mergeable="dirty", checks="failure", status="open", url="pr/1",
                 never_runs=False, raises=False):
        self.mergeable, self.checks, self.status, self.url = mergeable, checks, status, url
        self.checks_never_run, self.raises, self.asked = never_runs, raises, []

    def pr_for_head(self, branch, **_):
        self.asked.append("pr_for_head")
        return self.url

    def pr_status(self, *, pr, repo=""):
        return self.status

    def mergeable_state(self, *, pr):
        self.asked.append("mergeable_state")
        if self.raises:
            raise RuntimeError("the forge is down")
        return self.mergeable

    def pr_ci_status(self, *, pr):
        self.asked.append("pr_ci_status")
        return self.checks


@pytest.fixture
def door(monkeypatch):
    """The start door (`held_for`) over a forge double and a branch with nothing new on it."""
    monkeypatch.setattr(ready, "branch_tip_time", lambda project, ticket: ENDED_AT)

    def ask(history, forge):
        monkeypatch.setattr(job_branch, "_forge_of", lambda project: forge)
        return endings.held_for(PROJECT, card(), history=history,
                                tracker=SimpleNamespace(comments=lambda ref: []))

    return ask


@pytest.mark.parametrize("code", [stops.CONFLICT, stops.FORGE_WILL_NOT_MERGE,
                                  stops.CONFLICT_WHILE_IT_WAITED])
def test_a_conflict_somebody_elses_merge_removed_starts_the_card(door, code):
    assert door(set_aside(code), Forge(mergeable="clean")) is None
    assert door(set_aside(code), Forge(mergeable="dirty")) is not None


@pytest.mark.parametrize("on_the_ending", [False, True])
def test_a_red_check_run_again_and_green_starts_the_card(door, on_the_ending):
    history = set_aside(stops.CHECKS_RED, on_the_ending=on_the_ending)
    assert door(history, Forge(checks="success")) is None
    for still in ("failure", "pending", "none", "advisory"):
        assert door(history, Forge(checks=still)) is not None


def test_an_answer_that_cannot_be_read_changes_nothing_and_is_logged(door, caplog):
    caplog.set_level("INFO", logger="beeverforge.endings")
    for forge in (Forge(url=None), Forge(mergeable="unknown"), Forge(raises=True),
                  Forge(mergeable="clean", status="")):
        caplog.clear()
        assert door(set_aside(stops.CONFLICT), forge) is not None
        assert endings.CAUSE_UNREAD in caplog.text


def test_no_pull_request_a_closed_one_and_a_forge_with_no_checks_change_nothing(door):
    assert door(set_aside(stops.CONFLICT), Forge(url="", mergeable="clean")) is not None
    assert door(set_aside(stops.CONFLICT),
                Forge(status="closed", mergeable="clean")) is not None
    silent = Forge(never_runs=True, checks="success")
    assert door(set_aside(stops.CHECKS_RED), silent) is not None and silent.asked == []


def test_a_card_that_stopped_for_something_else_is_not_asked_of_the_forge(door):
    forge = Forge(mergeable="clean", checks="success")
    assert door(set_aside(stops.GATES_RED), forge) is not None
    assert forge.asked == []


def test_a_repair_that_found_no_failing_log_holds_no_card_whose_change_is_ready(door):
    history = set_aside(stops.NO_LOG_TO_ACT_ON)
    opened = History(rows=(Row(card="67", seq=0, event_id="e0", event="pr_opened", by="w",
                               facts={}, ts=ENDED_AT), *history.rows))
    assert door(opened, Forge(mergeable="clean", checks="success")) is None
    assert door(opened, Forge(mergeable="clean", checks="failure")) is not None


def test_the_sentence_says_a_conflict_or_a_red_check_gone_counts():
    held = endings.judge("67", set_aside(stops.CONFLICT), card(), thread=[])
    assert "no longer conflicts or that check is green" in endings.said(held, language="en")
    assert "já não tiver conflito ou esse check" in endings.said(held, language="pt-BR")


# ── what a skip writes, through the two hands that set a card aside ─────────────────────────────

def _skipped_ending(project, ref):
    [row] = [r for r in _history(project, ref).rows if r.event == "skipped"]
    return row.facts[endings.ENDED]


def test_a_persons_skip_of_a_parked_job_records_the_stop_it_was_at(deployment, monkeypatch):  # noqa: F811
    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.ON_HOLD)
    parked = _ParkedEngine(ref)
    parked.parked.update(state="on_hold", stop=stops.told(stops.of(stops.CHECKS_RED)))
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(parked))

    out = asyncio.run(actions.perform("skip", by=actions.Actor(id="rob", via="panel", admin=True),
                                      project="acme", issue=ref))

    assert out.ok, out.message
    assert _skipped_ending(deployment, ref)["stop"] == stops.CHECKS_RED


def test_the_jobs_own_skip_records_the_stop_it_was_at(deployment, monkeypatch):  # noqa: F811
    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.ON_HOLD)
    sent = []

    async def run(_activity, inp, **_kw):
        sent.append(inp)

    monkeypatch.setattr(workflow, "execute_activity", run)
    job = JobWorkflow()
    job._merged_note = ""
    asyncio.run(job._settle(JobParams(project="acme", issue=ref), JobState.SKIPPED, "set aside",
                            stop=stops.of(stops.CONFLICT)))
    asyncio.run(acts.settle_ticket(sent[0]))

    assert _skipped_ending(deployment, ref)["stop"] == stops.CONFLICT
