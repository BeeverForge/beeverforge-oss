""""It is done" sends on a card held at ANY gate, by one definition of what holds a card.

SEEN ON A DEPLOYMENT: something outside the factory held a card that stood at its merge gate, and
when a person said it was done, the answer was that the card was "not stopped waiting on a person",
and nothing went on. Two lists of what holds a card disagreed: the card's state counted the merge
and the production gates as held, the list a resume answers counted only the two parked states.
The act read the first, handed the card to the second, and the second said no.

THE RULE, held here:
  * ONE DEFINITION of a live job held on a person, and of what holds it (`briefing.held_at`): the
    card's state and the parked list a resume answers both read it, so they cannot disagree;
  * "it is done" sends the card on by what holds it — a park is resumed with what was done; a merge
    gate has its merge decided again on the pull request as it now stands (the gate's `review`);
    a production approval, a question with options and a job nothing can advance are said with
    who answers them — never "not stopped".
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.product import briefing, parked
from beeverforge.runtime import card_state
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)
from tests.test_every_blocker_of_a_product_is_one_list import _actor, _card, _job

WHAT = "register the service connection of the release pipeline"
NOT_STOPPED = "not stopped"


def _act(row: str, by=None, **params):
    return asyncio.run(actions.perform(row, by=by or _actor(), project="acme", **params))


def _written(card: str) -> str:
    out = _act("product_outside", what=WHAT, where="the release pipeline",
               who="the platform team", card=card)
    assert out.ok, out.message
    return out.data["id"]


@pytest.fixture
def engine(monkeypatch):
    """The engine's live jobs, as the test sets them; no forge says any merge happened."""
    rows: list[dict] = []
    monkeypatch.setattr(parked, "_jobs", lambda: list(rows))
    monkeypatch.setattr(card_state, "pull_request_status", lambda *_a: "open")
    monkeypatch.setattr(card_state, "pull_request_of", lambda *_a: ("open", "https://pr/1"))
    return rows


@pytest.fixture
def gate(monkeypatch):
    """Every answer given to a merge gate, and what the gate answered."""
    given: list[dict] = []

    async def answer(**kw):
        given.append(kw)
        return {"pr_url": "https://pr/1"}, None

    monkeypatch.setattr(catalog, "_answer_gate", answer)
    return given


# ── one definition ─────────────────────────────────────────────────────────────────────────────

ROWS = [
    pytest.param("on_hold", "impediment", id="parked"),
    pytest.param("needs_refinement", "impediment", id="sent to refinement"),
    pytest.param("failed", "impediment", id="failed and waiting"),
    pytest.param("paused", "rate_limit", id="paused on a rate limit"),
    pytest.param("needs_workflow_change", "impediment", id="a workflow patch to apply"),
    pytest.param("awaiting_your_merge", "merge", id="at its merge"),
    pytest.param("awaiting_prod_approval", "approval", id="at its production approval"),
]


@pytest.mark.parametrize(("state", "kind"), ROWS)
def test_the_cards_state_and_the_parked_list_read_one_definition(state, kind):
    row = _job("7", state=state, kind="rate_limit" if kind == "rate_limit" else "impediment")
    if kind == "merge":
        row["action"] = {"kind": "merge_wait", "auto": False, "pr_url": "https://pr/1"}

    held = briefing.held_at(row)

    assert held == kind
    assert card_state._parked(row) is True
    listed = "7" in parked.parked_of([row], "acme")
    assert listed is (held in parked.ANSWERED_BY_A_RESUME), (
        f"a job {state} is held at `{held}`, and the parked list "
        f"{'lists' if listed else 'leaves out'} it")


@pytest.mark.parametrize("state", ["running", "merging", "repairing"])
def test_a_job_at_work_is_held_by_neither(state):
    row = _job("7", state=state)
    assert briefing.held_at(row) == "" and card_state._parked(row) is False
    assert parked.parked_of([row], "acme") == {}


# ── "it is done", by what holds the card ───────────────────────────────────────────────────────

def test_THE_DEFECT_a_card_at_its_merge_has_its_merge_decided_again(deployment, engine, gate):
    card = _card(deployment, "Deploy the report")
    engine.append({**_job(card, state="awaiting_your_merge"),
                   "action": {"kind": "merge_wait", "auto": False, "pr_url": "https://pr/1"}})

    out = _act("product_outside_done", id=_written(card))

    assert out.ok, out.message
    assert NOT_STOPPED not in out.message, out.message
    assert [g["answer"] for g in gate] == ["review"], "the merge gate was never answered"
    assert gate[0]["issue"] == card and out.data["resumed"] is True
    assert "pull request" in out.message


def test_a_parked_card_goes_back_to_work_with_what_was_done(deployment, engine, monkeypatch):
    card, sent = _card(deployment, "Deploy the report"), []
    engine.append(_job(card, state="failed"))

    async def back(**kw):
        from beeverforge.actions.base import done

        sent.append(kw)
        return done("it went back to work")

    monkeypatch.setattr(catalog, "_product_resume_parked", back)
    out = _act("product_outside_done", id=_written(card))

    assert out.ok and out.data["resumed"] is True, out.message
    assert sent[0]["number"] == card and WHAT in sent[0]["instruction"]


@pytest.mark.parametrize(("state", "words"), [
    pytest.param("awaiting_prod_approval", "production", id="a production approval"),
])
def test_a_gate_only_a_person_answers_is_said_with_who_answers_it(deployment, engine, gate,
                                                                   monkeypatch, state, words):
    async def back(**_kw):
        raise AssertionError("a gate a person answers is not resumed")

    monkeypatch.setattr(catalog, "_product_resume_parked", back)
    card = _card(deployment, "Deploy the report")
    engine.append(_job(card, state=state))

    out = _act("product_outside_done", id=_written(card))

    assert out.ok and out.data["resumed"] is False, out.message
    assert NOT_STOPPED not in out.message and words in out.message, out.message
    assert gate == []


def test_the_park_a_resume_answers_is_the_one_the_cards_state_names(deployment, engine):
    """The module's own refusal reads the same list: a job failed and waiting is resumable."""
    from beeverforge.product.module import ProductModule

    card = _card(deployment, "Deploy the report")
    engine.append(_job(card, state="failed"))

    assert ProductModule(deployment)._the_park_refused(card) is None
