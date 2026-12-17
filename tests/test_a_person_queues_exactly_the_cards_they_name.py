"""A person queues exactly the cards they name, where they say, and nothing else in the queue moves.

WHAT HAPPENED. A person asked, six times in twelve hours, for ONE card to go in the queue right after
another. Each time the platform answered with a queue of its own: five other cards a model had chosen,
in a new order, without the card asked for — and the role's sentence that named it was dropped. The
last time they refused it in words ("run one operation, on this card alone") and were told it could
not be done.

THE RULES.
  1. The cards named are what is proposed and what the yes does. No model is asked to plan it, and a
     reply that names cards and then only asks to "start the work" is written again with their marker.
  2. The cards already queued keep their order: a card joins the end wherever the board drops a card
     that changes column, and one already queued moves only when a place is asked for it.
  3. A selection said in words is resolved by the platform, from the board, to exact cards, listed one
     by one before the yes; the ones that cannot go are named with their reason.
  4. Several places in one reply are one proposal. Past the bound of one yes, what this yes queues and
     what comes after it are both named, and the rest is asked next.
  5. The reply says the queue once, as the board has it, whole.
"""
# ruff: noqa: F811 — `deployment` and friends are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import queueing, staging
from beeverforge.product.board import forget_board
from beeverforge.product.module import ProductModule
from beeverforge.product.role import BATCH_LIMIT, read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    _board,
    _column,
    _tracker,
    deployment,
)
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import (  # noqa: F401
    BACKLOG,
    KEY,
    QUEUE,
    ROOM,
    _column_order,
    _nothing_staged,
    _refs,
    _Role,
    _staged,
    _yes,
    cards,
    ready,
)
from tests.the_chat_turn import chat_turn

READY = "## Objective\n\nAn analysis\n\n## Acceptance criteria\n\n- every rule is listed\n"


def _card(project, title: str, *, body: str = READY, waits: str = "", column: str = "") -> str:
    fence = f"---\ndepends_on: [{waits}]\n---\n" if waits else ""
    ref = _tracker(project).create_ticket(title=title, body=fence + body).lstrip("#")
    if column:
        assert _board(project).set_column(issue=ref, issue_url="", name=column)
    forget_board()
    return ref


class _NoPlan(_Role):
    """The real module, whose own proposal of what should start must never be asked for here."""

    def propose_queue(self, **_kw):
        raise AssertionError("the platform planned a queue over the cards the person named")


def _said(project, text: str, says, *, module=None) -> str:
    return str(chat_turn(project, text=text, user=ADMIN, thread=ROOM,
                         module=module or _NoPlan(project, says)))


# ── 1. the conversation ────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("asked, marker", [
    ("Put #{a} in To Do right after #{b}, and keep the order of the cards already approved",
     "[[FILA: {a}; depois de {b}]]"),
    ("Coloca o #{a} em To Do logo depois do #{b}, sem mexer nos outros",
     "[[FILA: #{a}; depois do #{b}]]"),
], ids=["en", "pt"])
def test_THE_CONVERSATION_one_card_after_another_asked_again_and_again_is_that_one_act(
        deployment, cards, ready, asked, marker):
    queued, one = cards
    text, says = (x.format(a=one, b=queued[1]) for x in (asked, marker))

    for _again in range(3):
        said = _said(deployment, text, f"#{one} goes right after #{queued[1]}.\n{says}")
        entry = _staged(deployment)
        assert (entry["numbers"], entry["place"], entry["anchor"]) == ([one], "after", queued[1])
        assert not any(f"#{other}" in said for other in (queued[0], *queued[2:])), said

    reply = _yes(deployment)

    assert _column_order(deployment, QUEUE) == [queued[0], queued[1], one, *queued[2:]]
    assert [r["card"] for r in reply.performed] == [f"#{one}"], reply.performed


def test_a_reply_that_names_a_card_and_only_asks_to_start_the_work_is_written_again(
        deployment, cards, ready):
    """TODAY'S RUN: the sentence named the card, the marker named none, and the sentence was dropped
    for a plan of five others. The role is asked once more, with the cards it named."""
    queued, one = cards
    replies = iter([f"I will put #{one} right after #{queued[1]}.\n[[FILA]]",
                    f"#{one} right after #{queued[1]}.\n[[FILA: {one}; depois de {queued[1]}]]"])
    notes: list[str] = []

    class _Twice(_NoPlan):
        def answer(self, question, *, conversation="", elsewhere="", **_):
            notes.append(f"{conversation}\n{elsewhere}")
            return read_answer(next(replies))

    _said(deployment, f"put #{one} after #{queued[1]}", "", module=_Twice(deployment, ""))

    entry = _staged(deployment)
    assert entry["numbers"] == [one] and entry["anchor"] == queued[1], entry
    assert len(notes) == 2 and f"#{one}" in notes[1] and "[[FILA:" in notes[1], notes[-1:]


# ── 2. nothing else moves ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def drops_at_the_top(cards):
    """A BOARD THAT KEEPS A CARD'S RANK when it changes column, as hosted boards do: the card joins
    its new column wherever that rank puts it — here, above every card already there. The board
    file's own rule is replaced under its own name, so every writer of the board obeys it."""
    import os

    from beeverforge.adapters import board_db

    name = "a_moved_card_joins_the_bottom_of_its_column"
    rule = next(t for t in board_db._TRIGGERS if name in t)
    with board_db.connect(os.environ["BEEVERFORGE_BOARD_DB"], write=True) as conn:
        conn.execute(f"DROP TRIGGER {name}")
        conn.execute(rule.replace("MAX(position), 0) + 1", "MIN(position), 0) - 1"))


@pytest.mark.parametrize("place", ["", "; no fim"], ids=["no-place", "at-the-end"])
def test_a_card_joins_the_end_wherever_the_board_drops_it(deployment, cards, ready,
                                                          drops_at_the_top, place):
    queued, one = cards
    before = _column_order(deployment, QUEUE)
    _said(deployment, "queue it", f"Ok.\n[[FILA: {one}{place}]]")

    reply = _yes(deployment)

    assert _column_order(deployment, QUEUE) == [*before, one], reply
    assert "not where you asked" not in reply, reply


def test_a_card_that_waits_and_was_dropped_at_the_top_still_joins_the_end(deployment, cards, ready,
                                                                          drops_at_the_top):
    """Its wait puts it last in the order the cards START in, while the board holds it first: the
    day its wait ends it would go ahead of every card already authorised."""
    queued, _one = cards
    before = _column_order(deployment, QUEUE)
    late = _card(deployment, "After the last", waits=f"'#{before[-1]}'")
    _said(deployment, "queue it", f"Ok.\n[[FILA: {late}; no fim]]")

    _yes(deployment)

    assert _column_order(deployment, QUEUE) == [*before, late]


def test_a_card_already_queued_is_not_moved_unless_a_place_is_asked(deployment, cards, ready):
    queued, one = cards

    said = _said(deployment, "queue both", f"Ok.\n[[FILA: {queued[0]}, {one}]]")
    assert _staged(deployment)["numbers"] == [one]
    assert f"#{queued[0]} is already in the queue, and keeps its place" in said, said
    _yes(deployment)

    assert _column_order(deployment, QUEUE) == [*queued, one]


def test_a_card_already_queued_and_nothing_else_asked_stages_nothing(deployment, cards, ready):
    queued, _one = cards

    said = _said(deployment, "queue it", f"[[FILA: {queued[0]}]]")

    assert _staged(deployment) is None, said
    assert "already in the queue, and keeps its place" in said, said


# ── 3. a selection said in words ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("marker, expected", [
    ("[[FILA: todos; esperas entregues; no fim]]",
     {"select": "ready", "waits": "delivered", "place": "last"}),
    ("[[FILA: all; waits delivered; at the end]]",
     {"select": "ready", "waits": "delivered", "place": "last"}),
    ("[[FILA: prontos; REQ-0007, REQ-12; primeiro]]",
     {"select": "ready", "requirements": "7, 12", "place": "first"}),
    ("[[FILA: todos; exceto #12, DAR-3; depois de 26]]",
     {"select": "ready", "except": "12, DAR-3", "place": "after", "anchor": "26"}),
    ("[[FILA: todos]]", {"select": "ready", "place": "add"}),
])
def test_a_selection_is_read_whole(marker, expected):
    answer = read_answer(f"Ok.\n{marker}")

    assert answer.gesture == "queue" and answer.lost_acts == []
    assert {k: v for k, v in answer.gesture_args.items() if v} == expected


def test_a_selection_with_a_condition_nobody_can_read_is_an_act_not_done():
    answer = read_answer("Ok.\n[[FILA: todos; os mais urgentes]]")

    assert answer.gesture == "" and answer.lost_acts == ["queue"]


def test_a_selection_is_resolved_to_exact_cards_and_each_is_listed_before_the_yes(
        deployment, cards, ready):
    queued, vague = cards                                        # its body states nothing testable
    free = _card(deployment, "Free to start")
    after_open = _card(deployment, "Needs an open one", waits=f"'#{queued[0]}'")
    done = _card(deployment, "Delivered already")
    after_done = _card(deployment, "Needs a delivered one", waits=f"'#{done}'")
    unclear = _card(deployment, "Waits in words", waits="'the list of the third card'")
    _tracker(deployment).close_ticket(done, "done", delivered=True)
    _board(deployment).set_column(issue=done, issue_url="", name="Done")
    forget_board()

    said = _said(deployment, "every approved card whose waits are delivered, at the end",
                 "These.\n[[FILA: todos; esperas entregues; no fim]]")

    assert _staged(deployment)["numbers"] == [free, after_done], said
    assert f"#{free} — Free to start" in said and f"#{after_done} — Needs a delivered one" in said
    assert f"#{after_open} waits for #{queued[0]}" in said, said
    assert f"#{unclear}" in said and "could not be read" in said, said
    assert f"#{vague}" in said and "testable" in said, said
    assert all(_column(deployment, r) == "backlog" for r in (free, after_done)), "moved before"

    reply = _yes(deployment)

    assert _column_order(deployment, QUEUE) == [*queued, free, after_done], reply


def test_without_the_condition_a_card_that_waits_goes_and_is_said_to_wait(deployment, cards, ready):
    queued, _vague = cards
    waits = _card(deployment, "Needs an open one", waits=f"'#{queued[0]}'")

    said = _said(deployment, "queue all of them", "Ok.\n[[FILA: todos]]")

    assert _staged(deployment)["numbers"] == [waits]
    assert f"#{waits} waits in the queue for #{queued[0]}" in said, said


def test_a_selection_by_requirement_takes_that_requirements_cards_alone(deployment, cards, ready):
    of_seven = _card(deployment, "Seven", body=READY + "\n## Source\n\nREQ-0007\n")
    _card(deployment, "Eight", body=READY + "\n## Source\n\nREQ-0008\n")

    _said(deployment, "the cards of requirement 7", "Ok.\n[[FILA: todos; REQ-0007]]")

    assert _staged(deployment)["numbers"] == [of_seven]


def test_a_selection_no_card_fits_is_said_with_why_and_stages_nothing(deployment, cards, ready):
    _queued, vague = cards

    said = _said(deployment, "queue all", "Ok.\n[[FILA: todos]]")

    assert _staged(deployment) is None
    assert "no card" in said.lower() and f"#{vague}" in said, said


def test_a_board_that_cannot_be_read_is_never_an_empty_selection(deployment, cards, ready,
                                                                 monkeypatch):
    monkeypatch.setattr(ProductModule, "_read_board", lambda self, **_kw: ([], "429"))

    said = _said(deployment, "queue all", "[[FILA: todos]]")

    assert _staged(deployment) is None
    assert "could not read the board" in said and "no card" not in said.lower(), said


# ── 4. several places, and more than one yes holds ─────────────────────────────────────────────

def test_two_places_in_one_reply_are_one_proposal_and_neither_card_is_lost(deployment, cards,
                                                                           ready):
    queued, one = cards
    two = _card(deployment, "Two")

    said = _said(deployment, "one first, two last",
                 f"Ok.\n[[FILA: {one}; primeiro]]\n[[FILA: {two}; no fim]]")
    assert f"#{one}" in said and f"#{two}" in said and said.count("spends money") == 1, said
    reply = _yes(deployment)

    assert _column_order(deployment, QUEUE) == [one, *queued, two]
    assert reply.count("The queue now") == 1, reply


def test_a_list_past_the_bound_says_what_this_yes_does_and_asks_for_the_rest(deployment, cards,
                                                                            ready):
    queued, _one = cards
    asked = [_card(deployment, f"Card {n}") for n in range(BATCH_LIMIT + 5)]

    said = _said(deployment, "all of these", f"Ok.\n[[FILA: {', '.join(asked)}; no fim]]")

    entry = _staged(deployment)
    assert entry["numbers"] == asked[:BATCH_LIMIT] and entry["more"] == asked[BATCH_LIMIT:]
    assert str(len(asked)) in said and all(f"#{n}" in said for n in asked), said

    first = _yes(deployment)
    assert _column_order(deployment, QUEUE) == [*queued, *asked[:BATCH_LIMIT]]
    assert all(f"#{n}" in first for n in asked[BATCH_LIMIT:]), first
    assert _staged(deployment)["numbers"] == asked[BATCH_LIMIT:], "the rest was not asked"

    _yes(deployment)
    assert _column_order(deployment, QUEUE) == [*queued, *asked]


def test_a_list_past_the_bound_keeps_its_place_across_the_two_yeses(deployment, cards, ready):
    queued, _one = cards
    asked = [_card(deployment, f"Card {n}") for n in range(BATCH_LIMIT + 2)]
    _said(deployment, "first", f"Ok.\n[[FILA: {', '.join(asked)}; primeiro]]")

    _yes(deployment)
    _yes(deployment)

    assert _column_order(deployment, QUEUE) == [*asked, *queued]


def test_the_button_of_one_page_never_approves_another():
    one = {"kind": "queue", "named": True, "numbers": ["33"], "place": "last", "anchor": ""}
    assert len({staging.proposal_token(KEY, {**one, **more}) for more in (
        {}, {"more": ["34"]}, {"moves": [{"numbers": ["33"], "place": "first", "anchor": ""}]})
                }) == 3


# ── 5. the queue, once and whole ───────────────────────────────────────────────────────────────

def test_the_reply_names_every_card_of_a_long_queue(deployment, cards, ready):
    queued, one = cards
    more = [_card(deployment, f"Queued {n}", column=QUEUE) for n in range(15)]
    _said(deployment, "queue it", f"Ok.\n[[FILA: {one}; no fim]]")

    reply = _yes(deployment)

    assert _refs(*queued, *more, one) in reply, reply


def test_the_boards_order_is_said_apart_from_the_order_the_cards_start_in(deployment, cards, ready):
    """A card asked first that waits stands first on the board and starts later: both are said."""
    queued, _one = cards
    late = _card(deployment, "After the last", waits=f"'#{queued[3]}'")
    _said(deployment, "first", f"Ok.\n[[FILA: {late}; antes de {queued[0]}]]")

    reply = _yes(deployment)

    if _column_order(deployment, QUEUE)[0] == late:
        assert f"On the board the queue stands in this order: {_refs(late, *queued)}" in reply, reply
    else:
        assert f"waits for #{queued[3]}" in reply, reply


def test_the_questions_and_reasons_are_said_in_every_language_of_the_table():
    said = queueing._SAID
    assert set(said["en"]) == set(said["pt-BR"])


def test_a_module_with_no_board_read_stages_what_was_named(deployment):
    """An add-on's module written before the read: the cards named are staged as they were said."""
    plain = SimpleNamespace(project=deployment)
    moves, said = queueing.prepare(plain, [{"numbers": "33", "place": "first"}], "en")

    assert moves == [{"numbers": ["33"], "place": "first", "anchor": ""}] and said == []
    entry = queueing.staged(moves, channel="", limit=20)
    assert queueing.ask_to_queue_text(entry, plain, "en").startswith(
        "I will put #33 in the queue, in first place.")
