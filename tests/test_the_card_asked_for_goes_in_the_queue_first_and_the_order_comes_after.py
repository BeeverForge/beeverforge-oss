"""A card a person asks to put first in the queue goes in the queue first, and the order comes after.

WHAT HAPPENED, twice in one afternoon. A person asked the product owner role to put one card in the
queue, in first place. The role staged a backlog ORDER — that card, still in the backlog, and four
cards already queued — and the yes wrote it: the card stayed in the backlog, at its top; the board
refused each of the four ("26 is not in 'Backlog'"), since a place is an order among the cards of one
column; the reply opened "Order recorded on the board: #33" and said in the same breath that four
cards did not go into it; and each refusal opened a problem card for the operators, for a capability
that works. The first time, the proposal did not even hold the card the person had asked for: the
role had asked for the agreed work to be started, and a second model left the card out.

THE RULES.
  1. The role is told which act queues and which orders: `[[FILA: 33; primeiro]]` puts NAMED cards
     in the queue, where the person said; `[[ORDEM: …]]` orders cards.
  2. A named card is always in what is proposed, and its yes goes through the ask to the Tech Lead,
     with its start check, and then to its place.
  3. Cards are ordered only among the cards of their column; one that is asked ahead of a queued
     card is queued first, and only when the yes was to a proposal that said so.
  4. The reply says the order once, as the board holds it after the write; a card that was not
     placed is named with its reason; "recorded" is never said of an order that was not.
  5. A board that refuses a place is not "the product cannot write": no problem card.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import acts, staging
from beeverforge.product import confirm as confirm_module
from beeverforge.product.board import forget_board
from beeverforge.product.module import ProductModule
from beeverforge.product.role import read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    _board,
    _column,
    _tracker,
    deployment,
)
from tests.the_chat_turn import chat_turn

ROOM = "the-room"
#: where what this person is asked waits, as a turn stages it
KEY = staging.key_for(ROOM, ADMIN)
QUEUE, BACKLOG = "TO-DO", "Backlog"


@pytest.fixture
def ready(monkeypatch):
    """THE START CHECK ANSWERS WHAT A TEST SAYS — the one part stood in for here, with its own
    tests: None for a card it finds ready, else the refusal. Which cards it was asked about."""
    asked: list[str] = []
    refuses: dict[str, str] = {}

    def verdict(self, card):
        from beeverforge.techlead.sight import NotReady

        ref = str(card.id).lstrip("#")
        asked.append(ref)
        if ref in refuses:
            return NotReady(ref=ref, title="", reason=refuses[ref], kinds=("not_ready",),
                            about=((),))
        return None

    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", verdict)
    return SimpleNamespace(asked=asked, refuses=refuses)


@pytest.fixture
def cards(deployment):
    """Four cards queued, in this order, and one in the backlog: `(the queued refs, the other)`."""
    refs = [_tracker(deployment).create_ticket(title=t, body="x", requester=ASKER).lstrip("#")
            for t in ("Invoices", "Reports", "Exports", "Imports", "Clean up the old records")]
    for ref in refs[:4]:
        assert _board(deployment).set_column(issue=ref, issue_url="", name=QUEUE)
    forget_board()
    return refs[:4], refs[4]


@pytest.fixture(autouse=True)
def _nothing_staged():
    staging.forget(KEY)
    yield
    staging.forget(KEY)


@pytest.fixture
def impediments(monkeypatch) -> list[str]:
    """Every capability reported broken to the operators, and every problem card opened."""
    seen: list[str] = []
    from beeverforge.ops import impediment

    real = impediment.report
    monkeypatch.setattr(impediment, "report", lambda project, cause, detail="", **kw: (
        seen.append(cause), real(project, cause, detail, **kw))[1])
    return seen


class _Role(ProductModule):
    """The real module, whose role answers with the words a test writes — read by the role's own
    parser, so a marker is read the way the model's is."""

    def __init__(self, project, says: str):
        super().__init__(project, token="t")
        self.says = says

    def context(self):
        return SimpleNamespace(available=True, reason="", corpus=None)

    def answer(self, question, *, context="", conversation="", **_):
        return read_answer(self.says)


def _column_order(project, name: str) -> list[str]:
    return _board(project).items_in_status(name)


def _asked(project, text: str, says: str) -> str:
    return str(chat_turn(project, text=text, user=ADMIN, thread=ROOM, module=_Role(project, says)))


def _staged(project) -> dict | None:
    return staging.pending_for(KEY, project=project)


def _yes(project, *, module=None) -> str:
    entry = _staged(project)
    assert entry is not None, "nothing was staged"
    return confirm_module.confirm(project, key=KEY, entry=entry, user=ADMIN,
                                  module=module or ProductModule(project, token="t"),
                                  lang=project.language)


def _refs(*numbers) -> str:
    return ", ".join(f"#{n}" for n in numbers)


# ── 1. which act queues, and which orders ──────────────────────────────────────────────────────

def test_the_role_is_told_that_naming_a_card_for_the_queue_is_the_queues_act_and_not_the_orders():
    queue, order = acts.procedure("queue"), acts.procedure("order")

    assert "[[FILA: 33; primeiro]]" in queue and "NAMED" in queue
    assert "[[ORDEM: 7, 3, 9]]" in order and "[[FILA" in order, (
        "the order's file does not send a card asked into the queue to the queue's act")
    line = next(x for x in acts.grammar("facts").splitlines() if "`queue`" in x)
    assert "[[FILA: 33; primeiro]]" in line and "[[FILA]]" in line


@pytest.mark.parametrize("marker, numbers, place, anchor", [
    ("[[FILA: 33; primeiro]]", "33", "first", ""),
    ("[[FILA: #33; first]]", "33", "first", ""),
    ("[[FILA: 33, 35; em primeiro lugar]]", "33, 35", "first", ""),
    ("[[FILA: DAR-7; antes de DAR-3]]", "DAR-7", "before", "DAR-3"),
    ("[[FILA: 33; before #26]]", "33", "before", "26"),
    ("[[FILA: 33; depois do #26]]", "33", "after", "26"),
    # NO PLACE SAID IS THE END, and a card already queued keeps the place it has (the rule: a
    # queued card moves only when a place is asked) — `last` is the end ASKED for
    ("[[FILA: 33]]", "33", "add", ""),
    ("[[FILA: 33; ]]", "33", "add", ""),
    ("[[FILA: 33; no fim]]", "33", "last", ""),
])
def test_the_marker_names_the_cards_and_their_place(marker, numbers, place, anchor):
    answer = read_answer(f"Ponho o cartão na fila.\n{marker}")

    assert answer.gesture == "queue" and not answer.is_reorder
    assert answer.gesture_args == {"numbers": numbers, "place": place, "anchor": anchor}
    assert "FILA" not in answer.text and answer.lost_acts == []


def test_the_bare_marker_still_asks_to_start_the_agreed_work():
    answer = read_answer("Vamos a isso.\n[[FILA]]")

    assert answer.gesture == "queue" and answer.gesture_args == {} and answer.lost_acts == []


def test_a_place_nobody_can_read_is_an_act_not_done_and_never_a_guess():
    answer = read_answer("Ponho na fila.\n[[FILA: 33; quando der]]")

    assert answer.gesture == "" and answer.lost_acts == ["queue"]


# ── 2. the card asked for is proposed, queued through the Tech Lead, and first ──────────────────

def test_the_card_asked_for_first_is_what_is_proposed_and_the_yes_puts_it_first(
        deployment, cards, ready, impediments):
    queued, asked = cards

    said = _asked(deployment, f"Put #{asked} in the queue, in first place",
                  f"Right away.\n[[FILA: {asked}; primeiro]]")
    entry = _staged(deployment)
    assert entry["kind"] == "queue" and entry["numbers"] == [asked], entry
    assert f"#{asked}" in said and "first" in said and "spends" in said, said
    assert _column(deployment, asked) == "backlog", "something moved before the yes"

    reply = _yes(deployment)

    assert ready.asked == [asked], "the card was queued without its start check"
    assert _column_order(deployment, QUEUE) == [asked, *queued]
    assert _refs(asked, *queued) in reply, reply
    assert reply.performed == [{"act": "queue", "card": f"#{asked}", "written": True,
                                "unchanged": False, "said": str(reply), "by": ADMIN}]
    assert impediments == []


def test_several_cards_go_in_first_in_the_order_they_were_said(deployment, cards, ready):
    queued, one = cards
    two = _tracker(deployment).create_ticket(title="Archive", body="x").lstrip("#")
    _asked(deployment, "both first", f"Ok.\n[[FILA: {two}, {one}; primeiro]]")

    _yes(deployment)

    assert _column_order(deployment, QUEUE) == [two, one, *queued]


def test_several_cards_go_in_after_another_in_the_order_they_were_said(deployment, cards, ready):
    queued, one = cards
    two = _tracker(deployment).create_ticket(title="Archive", body="x").lstrip("#")
    _asked(deployment, "both after it", f"Ok.\n[[FILA: {two}, {one}; depois de {queued[0]}]]")

    _yes(deployment)

    assert _column_order(deployment, QUEUE) == [queued[0], two, one, *queued[1:]]


def test_a_first_place_the_queue_could_not_be_read_for_is_said_and_never_passed_over(
        deployment, cards, ready, monkeypatch):
    """THE CARD IS QUEUED AND ITS PLACE IS NOT KNOWN: which card is first could not be read, so the
    card was put before none. It is named as not where it was asked."""
    from beeverforge.techlead import sight

    _queued, asked = cards
    _asked(deployment, "first", f"Ok.\n[[FILA: {asked}; primeiro]]")
    real = sight.queue

    def _until_it_is_in(*args, **kwargs):
        if asked in _column_order(deployment, QUEUE):
            raise RuntimeError("429")
        return real(*args, **kwargs)

    monkeypatch.setattr(sight, "queue", _until_it_is_in)

    reply = _yes(deployment)

    assert asked in _column_order(deployment, QUEUE)
    # THE WRITE WAS DONE, so the Tech Lead's "I changed nothing" would be false of it
    assert "did not go in the queue" not in reply and "changed nothing" not in reply, reply
    assert f"#{asked} is in the queue, and not where you asked: the queue could not be read" \
        in reply, reply


def test_a_place_given_and_not_read_back_is_never_said_to_be_refused(deployment, cards, ready,
                                                                      monkeypatch):
    from beeverforge.techlead import sight

    queued, asked = cards
    _asked(deployment, "before it", f"Ok.\n[[FILA: {asked}; antes de {queued[1]}]]")
    wanted = [queued[0], asked, *queued[1:]]
    real = sight.queue

    def _until_it_is_placed(*args, **kwargs):
        if _column_order(deployment, QUEUE) == wanted:
            raise RuntimeError("429")
        return real(*args, **kwargs)

    monkeypatch.setattr(sight, "queue", _until_it_is_placed)

    reply = _yes(deployment)

    assert _column_order(deployment, QUEUE) == wanted
    assert "not where you asked" not in reply and "changed nothing" not in reply, reply
    assert f"The board took #{asked}." in reply and "could not read the board again" in reply, reply


@pytest.mark.parametrize("place, where", [("antes de {a}", 1), ("depois de {a}", 2), ("", 4)],
                         ids=["before", "after", "at-the-end"])
def test_a_card_goes_where_the_person_said(deployment, cards, ready, place, where):
    queued, asked = cards
    _asked(deployment, "queue it", f"Ok.\n[[FILA: {asked}; {place.format(a=queued[1])}]]")

    reply = _yes(deployment)

    expected = [*queued[:where], asked, *queued[where:]]
    assert _column_order(deployment, QUEUE) == expected, reply
    assert _refs(*expected) in reply


def test_a_card_already_in_the_queue_is_only_moved(deployment, cards, ready):
    queued, _other = cards
    _asked(deployment, "first", f"Ok.\n[[FILA: {queued[3]}; primeiro]]")

    reply = _yes(deployment)

    assert ready.asked == [], "a card already queued was checked again"
    assert _column_order(deployment, QUEUE) == [queued[3], *queued[:3]]
    assert reply.performed[0]["written"] is True, "its move in the queue is a write"


def test_a_card_the_start_check_refuses_stays_where_it_is_and_is_named_with_the_reason(
        deployment, cards, ready):
    queued, asked = cards
    ready.refuses[asked] = "no check can prove its second criterion"
    _asked(deployment, "first", f"Ok.\n[[FILA: {asked}; primeiro]]")

    reply = _yes(deployment)

    assert isinstance(reply, confirm_module.Refused), type(reply)
    assert "no check can prove its second criterion" in reply and f"#{asked}" in reply, reply
    assert _column(deployment, asked) == "backlog"
    assert _column_order(deployment, QUEUE) == queued
    assert [r["written"] for r in reply.performed] == [False]


def test_one_card_queued_and_one_refused_are_each_said_as_they_are(deployment, cards, ready):
    queued, one = cards
    two = _tracker(deployment).create_ticket(title="Archive", body="x").lstrip("#")
    ready.refuses[two] = "it asks for a file nobody can open"
    _asked(deployment, "both", f"Ok.\n[[FILA: {one}, {two}; primeiro]]")

    reply = _yes(deployment)

    assert _refs(one, *queued) in reply and "it asks for a file nobody can open" in reply, reply
    assert {r["card"]: r["written"] for r in reply.performed} == {f"#{one}": True,
                                                                  f"#{two}": False}


def test_a_card_that_waits_for_another_is_queued_and_the_reply_says_why_it_is_not_first(
        deployment, cards, ready):
    queued, asked = cards
    _tracker(deployment).update_body(asked, f"---\ndepends_on: ['#{queued[0]}']\n---\nx")
    forget_board()
    _asked(deployment, "first", f"Ok.\n[[FILA: {asked}; primeiro]]")

    reply = _yes(deployment)

    assert _column(deployment, asked) == "todo"
    said = reply.partition(_refs(*queued[:1]))
    assert said[1], f"the first card named is not the one that starts: {reply}"
    assert f"waits for #{queued[0]}" in reply, reply


def test_a_person_who_may_not_start_work_queues_nothing(deployment, cards, ready):
    queued, asked = cards
    staging.remember(KEY, {"kind": "queue", "named": True, "numbers": [asked], "place": "first",
                           "anchor": ""}, project=deployment, person="stranger-9")
    entry = _staged(deployment)

    said = confirm_module.confirm(deployment, key=KEY, entry=entry, user="stranger-9",
                                  module=ProductModule(deployment, token="t"), lang="en")

    assert _column(deployment, asked) == "backlog" and ready.asked == [], said
    assert _column_order(deployment, QUEUE) == queued


# ── 3. an order is among the cards of one column; the move comes first ─────────────────────────

def test_an_order_that_puts_a_backlog_card_ahead_of_the_queue_says_it_is_queued_first(
        deployment, cards, ready, impediments):
    """THE AFTERNOON'S CASE, as the role staged it: an order of one backlog card and four queued."""
    queued, asked = cards
    swapped = [asked, queued[0], queued[2], queued[1], queued[3]]

    said = _asked(deployment, "that one first", f"Ok.\n[[ORDEM: {', '.join(swapped)}]]")

    entry = _staged(deployment)
    assert entry["kind"] == "reorder" and entry["to_queue"] == [asked], entry
    assert "nothing starts now" not in said and "spends" in said, said
    assert f"#{asked}" in said and _refs(*swapped) in said, said

    reply = _yes(deployment)

    assert ready.asked == [asked]
    assert _column_order(deployment, QUEUE) == swapped
    assert _refs(*swapped) in reply and "did not go" not in reply, reply
    assert impediments == []


def test_an_order_of_queued_cards_is_written_in_the_queue_and_queues_nothing(deployment, cards,
                                                                             ready):
    queued, _other = cards
    wanted = [queued[2], queued[0], queued[3], queued[1]]
    said = _asked(deployment, "this order", f"Ok.\n[[ORDEM: {', '.join(wanted)}]]")
    assert _staged(deployment)["to_queue"] == [] and "nothing starts now" in said, said

    reply = _yes(deployment)

    assert _column_order(deployment, QUEUE) == wanted and ready.asked == []
    assert _refs(*wanted) in reply, reply


def test_a_backlog_card_said_last_stays_in_the_backlog_and_both_orders_are_said(deployment, cards,
                                                                                ready):
    queued, other = cards
    _asked(deployment, "that one last", f"Ok.\n[[ORDEM: {queued[1]}, {queued[0]}, {other}]]")
    assert _staged(deployment)["to_queue"] == []

    reply = _yes(deployment)

    assert _column(deployment, other) == "backlog" and ready.asked == []
    assert _column_order(deployment, QUEUE)[:2] == [queued[1], queued[0]]
    assert _refs(queued[1], queued[0]) in reply and f"#{other}" in reply, reply


def test_an_order_staged_before_this_rule_queues_nothing_it_did_not_say(deployment, cards, ready,
                                                                        impediments):
    """A YES SPENDS ONLY ON WHAT THE PERSON READ: an entry of the previous release says nothing of
    the queue, so its backlog card is named with why it is not ahead, and stays where it is."""
    queued, asked = cards
    staging.remember(KEY, {"kind": "reorder", "numbers": [asked, queued[1], queued[0]]},
                     project=deployment, person=ADMIN)

    reply = _yes(deployment)

    assert _column(deployment, asked) == "backlog" and ready.asked == []
    assert _column_order(deployment, QUEUE)[:2] == [queued[1], queued[0]]
    assert f"#{asked}" in reply and "same column" in reply, reply
    assert "recorded" not in reply.lower(), reply
    assert impediments == []


def test_a_card_nobody_is_waiting_to_start_is_named_and_the_rest_are_ordered(deployment, cards,
                                                                             ready):
    queued, _other = cards
    assert _board(deployment).set_column(issue=queued[0], issue_url="", name="In progress")
    forget_board()
    staging.remember(KEY, {"kind": "reorder", "numbers": [queued[0], queued[2], queued[1]]},
                     project=deployment, person=ADMIN)

    reply = _yes(deployment)

    assert _column_order(deployment, QUEUE) == [queued[2], queued[1], queued[3]]
    assert f"#{queued[0]}" in reply and "In progress" in reply, reply


# ── 4. the reply says the board, read back ─────────────────────────────────────────────────────

def test_a_place_the_board_refused_is_named_and_the_order_said_is_the_one_it_holds(
        deployment, cards, ready, impediments, monkeypatch):
    from beeverforge.adapters.board.local import LocalBoard

    queued, _other = cards
    real = LocalBoard.place_after
    refused = queued[2]
    monkeypatch.setattr(LocalBoard, "place_after", lambda self, *, issue, **kw: (
        False if str(issue) == refused else real(self, issue=issue, **kw)))
    wanted = [queued[3], queued[2], queued[0], queued[1]]
    staging.remember(KEY, {"kind": "reorder", "numbers": wanted, "to_queue": []},
                     project=deployment, person=ADMIN)

    reply = _yes(deployment)

    held = _column_order(deployment, QUEUE)
    assert held != wanted and _refs(*held) in reply, (held, reply)
    assert reply.count(_refs(*held)) == 1 and _refs(*wanted) not in reply, reply
    assert f"#{refused}" in reply and "the board refused" in reply, reply
    assert "recorded" not in reply.lower(), reply
    assert impediments == [], "a refused place was told as a broken capability"


def test_an_order_the_board_took_and_does_not_hold_is_never_said_to_be_there(
        deployment, cards, ready, monkeypatch):
    """A BOARD THAT SAID YES AND KEPT ITS OWN ORDER: what is said is what is read."""
    from beeverforge.adapters.board.local import LocalBoard

    queued, _other = cards
    monkeypatch.setattr(LocalBoard, "place_after", lambda self, **_kw: True)
    staging.remember(KEY, {"kind": "reorder", "numbers": list(reversed(queued)), "to_queue": []},
                     project=deployment, person=ADMIN)

    reply = _yes(deployment)

    assert _refs(*queued) in reply and _refs(*reversed(queued)) not in reply, reply
    assert "recorded" not in reply.lower(), reply


def test_a_board_that_cannot_be_read_back_is_said_and_no_order_is_claimed(
        deployment, cards, ready, monkeypatch):
    queued, _other = cards
    monkeypatch.setattr("beeverforge.techlead.sight.queue",
                        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("429")))
    staging.remember(KEY, {"kind": "reorder", "numbers": list(reversed(queued)), "to_queue": []},
                     project=deployment, person=ADMIN)

    reply = _yes(deployment)

    assert _column_order(deployment, QUEUE) == list(reversed(queued))
    assert "could not read the board again" in reply and "recorded" not in reply.lower(), reply


def test_a_backlog_that_cannot_be_read_back_is_said_too(deployment, ready, monkeypatch):
    refs = [_tracker(deployment).create_ticket(title=t, body="x").lstrip("#") for t in ("A", "B")]
    module = ProductModule(deployment, token="t")
    monkeypatch.setattr(type(module), "backlog_order", lambda self: None)
    staging.remember(KEY, {"kind": "reorder", "numbers": refs[::-1], "to_queue": []},
                     project=deployment, person=ADMIN)

    reply = _yes(deployment, module=module)

    assert "could not read the board again" in reply and "recorded" not in reply.lower(), reply


def test_an_order_of_backlog_cards_the_board_holds_is_said_to_be_recorded(deployment, ready):
    refs = [_tracker(deployment).create_ticket(title=t, body="x").lstrip("#") for t in "ABC"]
    staging.remember(KEY, {"kind": "reorder", "numbers": refs[::-1], "to_queue": []},
                     project=deployment, person=ADMIN)

    reply = _yes(deployment)

    assert _column_order(deployment, BACKLOG) == refs[::-1]
    assert f"Order recorded on the board: {_refs(*refs[::-1])}" in reply, reply


def test_an_order_the_board_did_not_take_whole_is_never_said_to_be_recorded(deployment, cards,
                                                                            ready):
    """The cards it took are at the top of the backlog, as they were said — and one of those asked
    for is not in the order: what is said is the backlog as it is, and the card left out."""
    queued, other = cards
    more = _tracker(deployment).create_ticket(title="Archive", body="x").lstrip("#")
    assert _board(deployment).set_column(issue=queued[0], issue_url="", name="In progress")
    forget_board()
    staging.remember(KEY, {"kind": "reorder", "numbers": [more, other, queued[0]]},
                     project=deployment, person=ADMIN)

    reply = _yes(deployment)

    assert _column_order(deployment, BACKLOG) == [more, other]
    assert f"The backlog now, top first: {_refs(more, other)}" in reply, reply
    assert "recorded" not in reply.lower() and f"#{queued[0]}" in reply, reply


def test_a_module_that_cannot_say_what_the_board_holds_claims_no_order(deployment):
    """An add-on's module written before this one: its board took the cards, and nobody read what
    it holds. "Recorded" is said of an order that was read, and of nothing else."""
    module = SimpleNamespace(
        reorder=lambda numbers, **_: [SimpleNamespace(ok=True, ref=f"#{n}", detail="", refusal="")
                                      for n in numbers])

    reply = confirm_module._confirm_reorder(  # noqa: SLF001
        deployment, {"numbers": ["7", "3"]}, module=module, user=ADMIN, lang="en")

    assert "The board took #7, #3." in reply and "could not read the board again" in reply, reply
    assert "recorded" not in reply.lower(), reply


@pytest.mark.parametrize("language, told", [("en", "The queue now"), ("pt-BR", "A fila agora"),
                                            ("pt-PT", "A fila agora")])
def test_the_order_is_said_in_the_conversations_language(deployment, cards, ready, language, told):
    queued, _other = cards
    project = deployment.model_copy(update={"language": language})
    staging.remember(KEY, {"kind": "reorder", "numbers": list(reversed(queued)), "to_queue": []},
                     project=project, person=ADMIN)

    reply = _yes(project)

    assert reply.startswith(f"Nina: {told}"), reply
    assert _refs(*reversed(queued)) in reply


# ── 5. a refused place is not a broken capability; a failed one is ─────────────────────────────

def test_a_place_the_board_refuses_is_not_told_as_a_write_that_failed(deployment, cards,
                                                                      impediments):
    queued, other = cards
    module = ProductModule(deployment, token="t")
    ref = _tracker(deployment).find_ticket(title="never filed")
    assert ref is None

    assert module._board().place_after(issue=queued[0], issue_url="", after=other,  # noqa: SLF001
                                       column=BACKLOG) is False

    assert impediments == []


def test_a_placement_that_broke_is_still_told(deployment, cards, impediments, monkeypatch):
    from beeverforge.adapters.board.local import LocalBoard

    queued, _other = cards
    monkeypatch.setattr(LocalBoard, "place_after",
                        lambda self, **_kw: (_ for _ in ()).throw(RuntimeError("HTTP 503")))
    module = ProductModule(deployment, token="t")

    with pytest.raises(RuntimeError):
        module._board().place_after(issue=queued[0], issue_url="", after=None,  # noqa: SLF001
                                    column=QUEUE)

    assert impediments == ["product-cannot-write"]


def test_a_refusal_of_several_cards_names_each(deployment, cards, ready, monkeypatch):
    from beeverforge.adapters.board.local import LocalBoard

    queued, _other = cards
    monkeypatch.setattr(LocalBoard, "place_after", lambda self, **_kw: False)
    staging.remember(KEY, {"kind": "reorder", "numbers": queued, "to_queue": []},
                     project=deployment, person=ADMIN)

    reply = _yes(deployment)

    assert isinstance(reply, confirm_module.Refused)
    assert all(f"#{ref}" in reply for ref in queued), reply


def test_two_places_for_one_card_are_two_proposals():
    """A BUTTON POSTED FOR ONE MUST NOT DO THE OTHER: the proposal's token reads where."""
    one = {"kind": "queue", "named": True, "numbers": ["33"], "place": "first", "anchor": ""}
    tokens = {staging.proposal_token(KEY, {**one, **more}) for more in (
        {}, {"place": "last"}, {"place": "before", "anchor": "26"},
        {"place": "before", "anchor": "27"})}
    orders = {staging.proposal_token(KEY, {"kind": "reorder", "numbers": ["33", "26"],
                                           "to_queue": q}) for q in ([], ["33"])}

    assert len(tokens) == 4 and len(orders) == 2


# ── the start of the agreed work, when the person named a card ─────────────────────────────────

def test_the_queue_proposal_is_told_the_cards_the_person_named_and_says_the_ones_it_left_out(
        deployment, cards, ready, monkeypatch):
    queued, asked = cards
    _tracker(deployment).update_body(asked, "## Acceptance criteria\n\n- The old records are gone\n")
    forget_board()
    prompts: list[str] = []

    class _Model:
        def ask_json(self, *, prompt, **_kw):
            prompts.append(prompt)
            return {"items": [{"ticket": queued[0], "why": "it is owed"}], "held_back": [],
                    "note": ""}

    monkeypatch.setattr(_Role, "_role", lambda self: _Model(), raising=False)
    monkeypatch.setattr(_Role, "_workspace", lambda self: (None, None), raising=False)

    said = _asked(deployment, f"go ahead, with #{asked} first", "Ok.\n[[FILA]]")

    assert prompts and f"The person named: #{asked}" in prompts[0], prompts
    assert f"#{asked}" in said and "is not in this proposal" in said, said


@pytest.mark.parametrize("text, shortcut", [
    # (a question about the queue left the shortcut on 2026-12-14: it is answered, not proposed)
    ("monta a fila", True), ("propose the next queue", True),
    ("prioriza o #33 na fila", False), ("what's next: #33 in the queue", False),
    ("próximo da fila é o DAR-7", False)])
def test_a_sentence_that_names_a_card_goes_to_the_role_and_never_to_the_shortcut(text, shortcut):
    from beeverforge.product.intents import match_intent

    assert (match_intent(text) == ("queue", {})) is shortcut, text
