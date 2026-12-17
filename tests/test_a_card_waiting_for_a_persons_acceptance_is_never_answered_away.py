"""A card stopped because a criterion is verified by hand and nobody accepted that stays held until
a person accepts — the platform's answer from the record never lifts it.

SEEN ON A LIVE CHECK: a card with `manual_verify: true`, a criterion proven with `manual-verify` and
no `manual_verify_accepted_by` was refused at the start ("a person must accept verifying this by
hand"). Then the platform answered the refinement ITSELF from the requirement's text ("established
from the code and the product's context"), which wrote that answer on the card. The card's text had
changed, so the start door stopped holding it; its state said "ended"; no item of the list of what
holds the product asked anybody for the acceptance; queued again, the same start check refused it
again, and nobody was asked.

THE RULE, held here: acceptance is a person's act, recorded as `manual_verify_accepted_by` — its
requester's or a product admin's. The record answers no question about a card that waits for it,
the door and the card's state keep reading it as held while it waits, and the list of what holds the
product carries it, "you" for whoever may accept, with the act that accepts it.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import AcceptanceCriterion
from beeverforge.knowledge import ask
from beeverforge.product import blockers, contract, readiness
from beeverforge.runtime import card_state, endings, startable
from beeverforge.runtime.temporal import asks
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    _board,
    _tracker,
    deployment,
)
from tests.test_the_tech_lead_asks_the_po_first import (
    QUESTION,
    _answer_from_the_record,
    _Role,
    _ticket,
    _World,
)

BY_HAND = "a person sees the export on screen"
BODY = ("---\nmanual_verify: true\nproves_with: [\"manual-verify\"]\n---\n## Objective\n\nShow the export\n\n"
        f"## Acceptance criteria\n\n- {BY_HAND}\n")
REFUSAL = "a person must accept verifying this by hand"


def _by_hand_ticket(**over):
    return _ticket(manual_verify=True, acceptance_criteria=[
        AcceptanceCriterion(text=BY_HAND, verified_by="manual-verify")], **over)


# ── the record never answers it ─────────────────────────────────────────────────────────────────

def test_THE_CHECK_the_record_does_not_answer_a_card_that_waits_for_an_acceptance(monkeypatch):
    w = _World(monkeypatch, ticket=_by_hand_ticket(), role=_Role(_answer_from_the_record()))

    put = w.ask([QUESTION])

    assert w.role.asked == [], "the product role is not even asked: acceptance is a person's"
    assert put.outcome == asks.ASKED and put.answered == 0, put
    assert w.tracker.bodies == [], "nothing is written on the card as an answer"
    assert not any("established from" in said for _ref, said in w.tracker.said), w.tracker.said


def test_a_question_about_another_card_is_still_answered_from_the_record(monkeypatch):
    w = _World(monkeypatch, role=_Role(_answer_from_the_record()))

    put = w.ask([QUESTION])

    assert put.outcome == asks.ANSWERED and w.role.asked, "other refinement stops are as before"


def test_an_accepted_card_is_answered_from_the_record_as_before(monkeypatch):
    accepted = _by_hand_ticket(manual_verify_accepted_by="ana")
    w = _World(monkeypatch, ticket=accepted, role=_Role(_answer_from_the_record()))

    assert w.ask([QUESTION]).outcome == asks.ANSWERED


# ── the door and the card's state hold it ───────────────────────────────────────────────────────

def _refused(project):
    """A card the start check refused for the acceptance, back in the backlog awaiting refinement."""
    ref = _tracker(project).create_ticket(title="Show the export", body=BODY, requester=ASKER)
    ref = ref.lstrip("#")
    _board(project).set_column(issue=ref, issue_url="", name="TO-DO")
    endings.refinement_end(project, ref, reason=REFUSAL, tracker=_tracker(project),
                           event_id="refused-1", box_said=False, found_by=endings.START_CHECK)
    return ref


def _readings(project, ref: str) -> dict:
    tracker = _tracker(project)
    ticket = tracker.get_ticket(ref)
    return {"state": card_state.of(project, ref).kind,
            "turned away": bool(startable.turned_away(project, {ref: ticket})),
            "held at the door": endings.held_for(project, ticket, tracker=tracker) is not None}


@pytest.fixture
def refused(deployment, monkeypatch):
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    return _refused(deployment)


def test_the_card_says_it_awaits_a_persons_acceptance(deployment, refused):
    state = card_state.of(deployment, refused)

    assert state.kind == card_state.AWAITING_ACCEPTANCE
    assert "accept verifying it by hand" in card_state.said(state, language="en")
    assert "aceitar verificá-lo à mão" in card_state.said(state, language="pt-BR")


def test_a_question_waiting_on_the_card_does_not_hide_the_acceptance(deployment, monkeypatch):
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    ref = _tracker(deployment).create_ticket(title="Show the export", body=BODY).lstrip("#")
    assert card_state.of(deployment, ref).kind == card_state.AWAITING_ACCEPTANCE
    monkeypatch.setattr(card_state, "_asked", lambda _project, _ref: True)

    assert card_state.of(deployment, ref).kind == card_state.AWAITING_ACCEPTANCE


def test_the_platforms_answer_on_the_card_lifts_nothing(deployment, refused, monkeypatch):
    """The live defect, whole: the record answers the refinement, and the card is still held."""
    tracker = _tracker(deployment)
    w = _World(monkeypatch, role=_Role(_answer_from_the_record()))

    put = asks.ask_first(deployment, tracker, tracker.get_ticket(refused), [QUESTION],
                         trigger=ask.REFINEMENT, lang="en", repo="acme", role_factory=w.role,
                         now=lambda: next(w.tick), poster="beeverforge-bot", once=True,
                         park=False, group="gate")

    assert w.role.asked == [] and put.outcome != asks.ANSWERED, put
    assert _readings(deployment, refused) == {
        "state": card_state.AWAITING_ACCEPTANCE, "turned away": True, "held at the door": True}


def test_a_refusal_for_the_acceptance_holds_whatever_the_text_became(deployment, refused):
    """Even a text that changed: only the acceptance lifts it, never another line on the card."""
    tracker = _tracker(deployment)
    tracker.update_body(refused, BODY + "\n> established: the export is a CSV\n")

    assert _readings(deployment, refused)["turned away"] is True
    assert card_state.of(deployment, refused).kind == card_state.AWAITING_ACCEPTANCE


def test_the_reading_of_a_recorded_refusal_for_the_acceptance(deployment):
    card = _by_hand_ticket()
    refusal = SimpleNamespace(ready=False, shadow=False, kind="refused", digest="an-older-text",
                              at="2026-12-08T10:00:00+00:00", said="", missing=(contract.Missing(
                                  needed=REFUSAL, kind=readiness.MANUAL_UNACCEPTED,
                                  who=contract.REQUESTER).as_dict(),))
    held = startable.judge("41", startable.Reading(
        cards={"41": card}, refusals={"41": refusal}, awaiting={}, questions={}))
    assert [w.kind for w in held.whys] == [startable.REFUSED]
    accepted = card.model_copy(update={"manual_verify_accepted_by": "ana"})
    lifted = startable.judge("41", startable.Reading(
        cards={"41": accepted}, refusals={"41": refusal}, awaiting={}, questions={}))
    assert lifted.whys == (), "accepted, and the text is not the one refused: nothing holds it"


def test_accepting_it_lifts_it(deployment, refused):
    tracker = _tracker(deployment)
    body = str(tracker.get_ticket(refused).raw)

    tracker.update_body(refused, readiness.accept_manual_verify(body, ASKER, at=""))

    assert card_state.of(deployment, refused).kind != card_state.AWAITING_ACCEPTANCE
    assert not startable.turned_away(deployment, {refused: tracker.get_ticket(refused)})


# ── the list of what holds the product asks for it ──────────────────────────────────────────────

def _actor(who: str, *, admin: bool):
    from beeverforge.actions.base import PRODUCT, Actor

    return Actor(id=who, display=who, via="panel", admin=admin, scopes=frozenset({PRODUCT}))


def _listed(project, who: str = ADMIN, *, admin: bool = True, language: str = "en"):
    return blockers.of(project, jobs=[], language=language,
                       by=_actor(who, admin=admin)).items


def test_it_is_an_item_for_its_requester_or_an_admin_with_the_act_that_accepts_it(
        deployment, refused):
    [item] = _listed(deployment)
    assert (item.key, item.group, item.card, item.source) == (
        f"card:{refused}", blockers.YOU, refused, "by_hand")
    assert BY_HAND in item.why and "cannot start until a person accepts" in item.what
    [act] = item.acts
    assert act["act"] == "product_say" and act["may"] is True
    assert refused in act["params"]["message"] or "Show the export" in act["params"]["message"]
    assert act["confirm"] and act["label"] == "Accept verifying it by hand"

    [theirs] = _listed(deployment, ASKER, admin=False)
    assert theirs.group == blockers.YOU and theirs.acts[0]["may"] is True, "the requester's own"
    [strangers] = _listed(deployment, "somebody-else", admin=False)
    assert strangers.group == blockers.OTHERS and strangers.acts[0]["may"] is False
    assert strangers.acts[0]["who_may"] == ASKER


def test_it_is_said_in_portuguese_and_leaves_the_list_when_accepted(deployment, refused):
    [item] = _listed(deployment, language="pt-BR")
    assert "aceitar verificá-lo à mão" in item.what and BY_HAND in item.why
    assert item.acts[0]["label"] == "Aceitar verificar à mão"

    tracker = _tracker(deployment)
    tracker.update_body(refused, readiness.accept_manual_verify(
        str(tracker.get_ticket(refused).raw), ASKER, at=""))
    from beeverforge.product.board import forget_board

    forget_board()
    assert _listed(deployment) == []


def test_the_act_is_the_one_row_of_the_conversation():
    from beeverforge.actions.catalog import CATALOG

    spec = CATALOG["product_say"]
    assert "message" in spec.optional and "project" in spec.required
    assert ask.MATERIAL  # the module under test is the one the Tech Lead's queue asks through
