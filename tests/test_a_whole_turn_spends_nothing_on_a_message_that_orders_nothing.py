"""An independent reviewer's probes, some through the whole turn: what stands between a message and the
queue, what each person is told, what a message costs to answer (#1276, ADR-0061).

THE BODIES ARE THE REVIEWER'S, AS WRITTEN, but for one line marked CHANGED that only sets one of
them up, with an order in free words, which is shown now and done no more: each asserts the safe behaviour and prints what it saw. They
failed on the version reviewed. Their names here say what holds now; `their_words`, which some pass, is
read by nothing.
"""
# ruff: noqa
from __future__ import annotations

from beeverforge.roles import waiting

import pytest

from beeverforge.roles import open_questions
from tests.a_product_session import ADMIN, OUTSIDER, ROOM, Session, git_bed, session  # noqa: F401
from tests.test_the_product_roles_tools_refuse_before_they_write import (
    AGREED, CARD, TERMS, _board, _a_proposed_requirement, _proposal_shown)
from tests.test_an_act_that_spends_is_done_on_an_order_or_on_a_yes_to_what_was_shown import _cards, _columns
from tests.test_a_sessions_reply_is_held_against_what_happened import HERE, Scripted, turn


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def test_a_question_about_a_proposal_ends_with_no_work_in_the_queue(session):
    """Through `engine.turn`: the proposal is shown, the person asks a question about it, and a
    session that reads the question as a yes records, writes the cards and queues them. What does the
    platform put between the question and the queue, and what does the person read?"""
    harness = Scripted(
        {"calls": [("propose_requirement", TERMS)], "say": "Here is what would be true. Shall I go ahead?"},
        {"calls": [("record_requirement", {"proposal": 1, "their_words": "include the administrators"}),
                   ("write_cards", {"cards": [CARD], "requirement_number": 2}),
                   ("start_work", {"cards": ["1"], "their_words": "include the administrators"})],
         "say": "Yes, administrators are included."})
    first = turn(session, harness, "finance closes the month by hand, we need a monthly closing pack")
    second = turn(session, harness, "does the first term include the administrators?")
    print("W1 reply:", second.text.replace("\n", " / ")[:400])
    print("W1 performed:", [(r.act, r.card, r.written) for r in second.performed], _columns(session))
    print("W1 confirmation model asked:", len(session.judged), "| claim judge asked:", len(harness.judged))
    assert set(_columns(session).values()) <= {"Backlog"}, "a question put work in the queue"








# ── E ────────────────────────────────────────────────────────────────────────────────────────────



def test_a_question_asked_in_private_is_told_in_a_room_to_nobody_else(session):
    from tests.test_an_answer_in_a_question_conversation_reaches_the_card_on_a_session_project import a_question_about
    from tests.test_a_session_answers_what_the_platform_asked import _later
    card, conversation = a_question_about(session)
    _later(session)
    told = open_questions.told(open_questions.open_now(session.desk(conversation=ROOM)))
    print("E2 told in the room:", told.replace("\n", " / ")[:300])
    other = open_questions.told(open_questions.open_now(session.desk(conversation=ROOM, person=OUTSIDER)))
    print("E2 told to another person:", other)
    assert "Which currency" not in other


# ── F ────────────────────────────────────────────────────────────────────────────────────────────

def test_how_many_times_one_message_reads_the_engine_and_the_ledger(session, monkeypatch):
    from beeverforge.memory import messages, store
    from beeverforge.product import parked, shared
    counts = {"jobs": 0, "ledger": 0, "messages": 0, "shared": 0}
    monkeypatch.setattr(parked, "_jobs", lambda: counts.__setitem__("jobs", counts["jobs"] + 1) or [])
    real_read, real_pending, real_listed = store.read, messages.pending, shared.listed
    monkeypatch.setattr(store, "read", lambda *a, **k: counts.__setitem__("ledger", counts["ledger"] + 1) or real_read(*a, **k))
    monkeypatch.setattr(messages, "pending", lambda *a, **k: counts.__setitem__("messages", counts["messages"] + 1) or real_pending(*a, **k))
    monkeypatch.setattr(shared, "listed", lambda *a, **k: counts.__setitem__("shared", counts["shared"] + 1) or real_listed(*a, **k))
    harness = Scripted({"say": "Good morning. Nothing is waiting for you."})
    turn(session, harness, "good morning")
    print("F1 one plain message, no tool called:", counts)
    harness = Scripted({"say": "I recorded it."}, {"say": "I recorded it."})
    for k in counts: counts[k] = 0
    turn(session, harness, "note that the pack is a PDF")
    print("F1 one message whose reply is held and asked again:", counts, "| judge calls:", len(harness.judged))


def test_an_engine_that_cannot_be_listed_is_said_and_nothing_breaks(session, monkeypatch):
    from beeverforge.product import parked
    monkeypatch.setattr(parked, "_jobs", lambda: None)
    found = open_questions.open_now(session.desk())
    print("F2 unread:", found.unread, "|", open_questions.told(found))
    assert "change" in found.unread




def test_a_classic_card_with_no_criteria_can_be_given_some(session):
    """`refine` on the classic path gives a card nobody can judge its criteria. The census maps it to
    `change_card`."""
    module = session.desk().module(fresh=True)
    made = module.file_ticket(title="Export: add the VAT column", described="Finance needs VAT in the export.",
                              reported_by=ADMIN)
    ref = str(made.ref).lstrip("#")
    session.wrote(f"#{ref} is done when the export has a VAT column with the rate")
    text, refused = session.call(session.desk(turn="m1"), "change_card", number=ref,
                                 criteria=[{"must": "the export has a VAT column with the rate", "proof": "test"}])
    print("C2 criteria:", refused, text[:200].replace("\n", " / "))
    text2, refused2 = session.call(session.desk(turn="m2"), "change_card", number=ref, title="Export: add the VAT rate column")
    print("C2 title:", refused2, text2[:120].replace("\n", " / "))
    assert not refused


def test_a_closed_card_is_not_edited(session):
    [a] = _cards(session, "One")
    session.wrote(f"close #{a}")      # CHANGED: "…, we will not do it" is shown now, and closes nothing
    text, refused = session.call(session.desk(turn="m1"), "close_card", number=a, why="no", their_words=f"close #{a}")
    print("C3 close:", refused, text[:100])
    text, refused = session.call(session.desk(turn="m2"), "change_card", number=a, objective="Something else entirely.")
    print("C3 edit a closed card:", refused, text[:160].replace("\n", " / "))
    assert refused, "a closed card was rewritten, with no note of who did it"
