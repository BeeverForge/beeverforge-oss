"""The rest of what the classic role does, through the same verbs: the order of the cards, a check a
person does by hand, a change tried and right, a delivery reopened, a card's checks run, and what only
the operators or somebody outside can do (#1276, ADR-0061).
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.roles import open_questions
from tests.a_product_session import ADMIN, OUTSIDER, ROOM, Session, git_bed, session  # noqa: F401
from tests.test_an_act_that_spends_is_done_on_an_order_or_on_a_yes_to_what_was_shown import _cards
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _later_kind(session: Session, kind: str, **where) -> list[open_questions.Open]:
    found = open_questions.open_now(session.desk(**where), later=True)
    return [x for x in found.items if x.kind == kind]


# ── the order ───────────────────────────────────────────────────────────────────────────────────

def test_cards_are_put_in_the_order_they_gave_and_the_others_keep_theirs(session):
    a, b, c = _cards(session, "One", "Two", "Three")
    session.wrote(f"put #{c} first, then #{a}")
    desk = session.desk(turn="orders")
    text, refused = session.call(desk, "order_cards", cards=[c, a])
    assert not refused, text
    from beeverforge.product import queueing

    assert queueing.backlog_now(desk.module(fresh=True))[:2] == [c, a]
    assert [(x.act, x.written) for x in desk.acts()] == [("reorder", True), ("reorder", True)]




def test_an_order_of_a_card_not_on_the_board_is_refused(session):
    session.wrote("put #99 first")
    text, refused = session.call(session.desk(), "order_cards", cards=["99"])
    assert refused and "Not on it: #99" in text




# ── a check by hand ─────────────────────────────────────────────────────────────────────────────

def _checked_by_hand(session: Session) -> str:
    card = {**CARD, "title": "Pack: printed as the paper form",
            "criteria": [{"must": "the printed pack matches the paper form",
                          "proof": "manual-verify"}]}
    text, refused = session.call(session.desk(turn="card"), "write_cards", cards=[card],
                                 fault=True, requirement_number=AGREED)
    assert not refused, text
    return next(str(t.number) for t in _board(session) if t.title == card["title"])




# ── a change tried, a card stopped, what is outside ─────────────────────────────────────────────

def _jobs(monkeypatch, *rows):
    from beeverforge.product import parked

    monkeypatch.setattr(parked, "_jobs", lambda: [
        {"project": "acme", "status": parked.LIVE, "workflow_id": f"w-{r['issue']}", **r}
        for r in rows])




def test_a_stopped_card_is_told_to_who_may_send_it_on_and_their_words_send_it(session,
                                                                               monkeypatch):
    from beeverforge.product import parked
    from beeverforge.roles import product_act_tools

    [ref] = _cards(session, "One")
    monkeypatch.setattr(parked, "read", lambda project, **k: {ref: parked.Parked(ref=ref,
                                                                                 title="One")})
    [one] = _later_kind(session, "stopped")
    assert _later_kind(session, "stopped", person=OUTSIDER) == []
    sent = []
    monkeypatch.setattr(product_act_tools, "send_card_on", lambda desk, n, words: sent.append(
        (n, words)) or product_act_tools.Done("sent"))
    session.wrote("use the cached rates")
    text, refused = session.call(session.desk(), "answer_open_question", id=one.id,
                                 answer="use the cached rates")
    assert not refused and sent == [(ref, "use the cached rates")]




def test_what_is_outside_is_told_only_to_who_may_say_it_is_done(session):
    from beeverforge.product import outside

    outside.needed(session.project, what="Open the firewall to the rates service", by=ADMIN,
                   conversation=session.desk().conversation)
    assert len(_later_kind(session, "outside")) == 1
    assert _later_kind(session, "outside", person=OUTSIDER) == []




# ── a delivery reopened, others told ────────────────────────────────────────────────────────────

def _closed_as_working(session) -> None:
    """The delivery of requirement 1, answered "it works" here."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, close_by_observation, open_loop
    from beeverforge.product.followup import OWNER

    row = open_loop(ACCEPTANCE, "1", owner=OWNER, ts="2026-12-18T10:00:00+00:00", about=ROOM,
                    context={"asked_by": ADMIN, "conversation": ROOM})
    closed = close_by_observation([row], {(ACCEPTANCE, "1", ROOM): "worked"})
    assert loop_store.write(session.project.name, [row, *closed])




def test_the_operators_are_told_and_what_is_outside_is_written_down(session, monkeypatch):
    from beeverforge.ops import notice

    told = []
    monkeypatch.setattr(notice, "notify", lambda project, **k: told.append(k) or SimpleNamespace(
        id="N-1", added=None, said="I told the people who run the factory."))
    [ref] = _cards(session, "One")
    session.wrote("the card shows the old wait, and the rates service does not answer")
    text, refused = session.call(session.desk(), "ask_others", who="operators", card=ref,
                                 what="the card shows a wait the engine does not follow")
    assert not refused and "N-1" in text and told[0]["card"] == ref
    text, refused = session.call(session.desk(turn="o"), "ask_others", who="outside",
                                 what="Open the firewall to the rates service", where="network")
    assert not refused and "Written down" in text
    text, refused = session.call(session.desk(turn="x"), "ask_others", who="nobody", what="x")
    assert refused and "operators or outside" in text


# ── a card's checks ─────────────────────────────────────────────────────────────────────────────

