# ruff: noqa: F811,F401
"""person.md V1, delta reading 8 of 40ff4805c, on the REAL `techlead_writes_cards` activity with a
scripted Tech Lead: a change on a requirement whose cards exist already is acted on only as the
board and the queue are READ. An unread queue is never "not in the queue"; every open card of the
requirement is in the news, the one left as it was too; a card that was there before the change is
never counted as written by it (a take-back removes none, a build queues none the person took out);
and correcting another card of the requirement needs the right to change the product (ana may,
bruno may not). Nothing here reads what a person wrote.

A change on a requirement whose cards exist already, written by the REAL
`techlead_writes_cards` activity with a scripted Tech Lead."""
import pytest

from beeverforge.product import queueing
from beeverforge.product.board import forget_board
from beeverforge.product.module import ProductModule
from beeverforge.roles import news, outbox, prepared
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    ADMIN,
    AGREED,
    ORDER,
    ROOM,
    _run_order,
    _the_start_check_is_ready,
    call,
    card,
    git_bed,
    handed,
    session,
    world,
)

ORD = {**ORDER, "fault": False, "requirement": AGREED, "card": "", "said": "3 suggestions, not 5"}


@pytest.fixture
def w(handed, monkeypatch):
    handed.facts = []
    monkeypatch.setattr(news, "write", lambda p, *, conversation, event_id, facts: (
        handed.facts.append(" | ".join([*facts.cards, facts.needs])), "")[1])
    real = prepared.as_a_fact
    monkeypatch.setattr(prepared, "as_a_fact", lambda p, **k: (
        handed.facts.append(k["text"]), real(p, **k))[1])
    return handed


def cards(w, *titles, req=AGREED, queued=True):
    refs = []
    for t in titles:
        made = ProductModule(w.project, via="api").file_ticket(
            title=t, described="x", reported_by=ADMIN,
            card=f"## Source\n\nREQ-{req:04d}\n\n## Objective\n\nlast 5\n\n## Acceptance criteria"
                 f"\n\n- [ ] shows the last 5\n")
        refs.append(str(made.ref).lstrip("#"))
    forget_board()
    if queued:
        w.session.wrote("queue them")
        assert not call(w, w.session.desk(turn=f"q{refs[0]}"), "start_work", cards=refs)[1]
    return refs


def board(w):
    forget_board()
    return {str(t.number): (t.column, t.state, "3" in (t.body or "")) for t in w.session.board()}


def tl(*steps):
    def plan(_t, c):
        for name, given in steps:
            c(name, **given)
        return "Done."
    return plan


def test_a_card_left_as_it_was_is_in_the_news_with_what_it_still_says(w):
    a, b = cards(w, "Suggestions: list", "Suggestions: page")
    _run_order(w, tl(("look", {"do": "card", "number": a}), ("correct_card", {"card": a, "objective": "last 3"})), order=ORD)
    assert board(w)[a][2] and not board(w)[b][2]
    said = " ".join(w.facts)
    assert f"#{a} was corrected" in said
    assert f"#{b} [in the queue]" in said and "still saying what they said" in said


def test_a_queue_that_cannot_be_read_is_never_said_to_hold_nothing(w, monkeypatch):
    [a] = cards(w, "Suggestions: list")
    monkeypatch.setattr(queueing, "where", lambda module, refs, *k, **kk: None)
    with pytest.raises(Exception, match="wrote nothing"):
        _run_order(w, tl(("not_corrected", {"card": a, "because": "too big to correct"})),
                   order=ORD)
    assert board(w)[a][0] != "Backlog" and "not in the queue" not in " ".join(w.facts)
    assert "taken out of the queue" not in " ".join(w.facts)


def test_a_card_there_before_the_change_is_not_removed_by_a_take_back_during_the_turn(w):
    [a] = cards(w, "Suggestions: list")

    def plan(_t, c):
        c("look", do="card", number=a)
        c("correct_card", card=a, objective="last 3")
        outbox.let_go(w.project, "o1", "they took it back")     # "leave it", said meanwhile
        return "Done."
    outbox.begin_anew(w.project, {"kind": outbox.HANDED, "id": "o1", "order": {**ORD, "id": "o1"}})
    _run_order(w, plan, order=ORD)
    assert a in board(w) and board(w)[a][1] == "open"


def test_a_card_the_person_took_out_of_the_queue_is_not_queued_again_by_a_build(w):
    [a] = cards(w, "Suggestions: list")
    w.session.wrote("take it out")
    call(w, w.session.desk(turn="u"), "unqueue", cards=[a])
    _run_order(w, tl(("look", {"do": "card", "number": a}), ("correct_card", {"card": a, "objective": "last 3"})),
               order={**ORD, "build": True})
    assert board(w)[a][0] == "Backlog"


def test_somebody_without_the_right_has_no_card_of_the_requirement_corrected(w):
    [a] = cards(w, "Suggestions: list")
    bruno = {**ORD, "fault": True, "by": "bruno", "actor": "bruno"}
    answers = []

    def plan(_t, c):
        answers.append(c("correct_card", card=a, objective="last 3"))
        answers.append(c("not_corrected", card=a, because="x"))
        return "Done."
    _run_order(w, plan, order=bruno, actor="bruno")
    assert board(w)[a] == ("TO-DO", "open", False), "not corrected, still queued"
    assert "may not" in answers[0][0]
