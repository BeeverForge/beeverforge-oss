"""A comment by a person who may decide what a card waits for writes it, as the product owner's yes
does.

SEEN ON A LIVE CHECK: a card was held for refinement because its "waits for" named no card. An admin
commented "#12 waits for #7". The Tech Lead understood it and answered that only the product owner
can write that wait, so the hold stayed; the same sentence in the product owner's chat was proposed,
confirmed, written, and lifted the hold. A comment lifted a hold only when read as an order to
start, and no path of a comment wrote a card's waits.

THE RULE, held here:
  * an explicit "#N" (or a list), or an explicit "no card", said of THIS card by a person who may
    decide it, is written through the act the product owner writes waits by, as said by that person,
    with their words as the reason; by a person who may not, nothing is written and the reply names
    who may;
  * nothing is guessed: a question, a condition, a negated card, another card's waits, the card
    itself, or words with no number is no decision;
  * the words of a wait that match exactly one card are settled by the Tech Lead itself, recorded
    as its decision with that reason, and only then.
"""
# ruff: noqa: F811 — `deployment` and `held` are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state, waits
from beeverforge.techlead import comments, waits_said
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    deployment,
)
from tests.test_a_wait_is_a_decision_never_a_mention import (  # noqa: F401
    ADMIN as WRITER,
)
from tests.test_a_wait_is_a_decision_never_a_mention import _parsed, held  # noqa: F401
from tests.test_card_maintenance import world  # noqa: F401

SAYS = [
    ("O #12 espera pelo #7.", "12", ["#7"]),
    ("#12 waits for #7", "12", ["#7"]),
    ("Sim, ele espera pelo #7 e pelo #8.", "12", ["#7", "#8"]),
    ("It waits for #7, #8 and #9.", "12", ["#7", "#8", "#9"]),
    ("O #12 não espera por nenhum cartão.", "12", []),
    ("#12 waits for no card.", "12", []),
    ("It waits for nothing.", "12", []),
]
SAYS_NOTHING = [
    ("O #12 espera pelo #7?", "12"),                        # a question
    ("If #12 waits for #7, tell me.", "12"),                # a condition
    ("Se o #12 espera pelo #7, avise.", "12"),              # a condition
    ("O #13 espera pelo #7.", "12"),                        # another card's waits
    ("O #12 não espera pelo #7.", "12"),                    # a negated card
    ("#12 waits for #12.", "12"),                            # itself
    ("Ele espera pelos totais.", "12"),                      # words, no number
    ("Look at #7 when you can.", "12"),                     # a mention
    ("#12 waits for #7. No wait, #12 waits for #8.", "12"),  # two things
]


@pytest.mark.parametrize("body,card,refs", SAYS)
def test_an_explicit_card_or_no_card_is_read_as_what_the_card_waits_for(body, card, refs):
    assert waits_said.read(body, card) == refs


@pytest.mark.parametrize("body,card", SAYS_NOTHING)
def test_nothing_else_is_read_as_a_decision(body, card):
    assert waits_said.read(body, card) is None


class _World:
    def __init__(self, *, refused: str = "", ok: bool = True, kind=card_state.AWAITING_REFINEMENT,
                 settles: list[str] | None = None):
        self.asked: list[tuple] = []
        self.written: list[tuple] = []
        self.refused, self.ok, self.kind, self.settles = refused, ok, kind, settles or []

    def world(self) -> comments.World:
        def may(pending, act):
            self.asked.append((act, pending.author))
            return self.refused

        def set_waits(pending, refs):
            self.written.append((pending.author, refs))
            return self.ok, "Recorded: it waits." if self.ok else "The door refused."

        def settle(pending, language):
            return (self.settles, "I settled it.") if self.settles else ([], "")

        return comments.World(
            state_of=lambda card: SimpleNamespace(kind=self.kind, column="Backlog"),
            lifted=lambda card, p: False,
            reply=lambda prompt, can: ("A free answer.", ""),
            may=may, set_waits=set_waits, settle_the_words=settle)


def _pending(body: str, card: str = "12") -> comments.Pending:
    return comments.Pending(card=card, id="c1", author="admin-1", body=body, at="")


_PROJECT = SimpleNamespace(name="acme", language="en")


def test_a_person_who_may_writes_the_wait_through_the_one_door_as_themselves():
    seen = _World()
    said = comments.reply_to(_PROJECT, seen.world(), _pending("#12 waits for #7"))

    assert seen.asked == [(comments.WAITS, "admin-1")]
    assert seen.written == [("admin-1", ["#7"])]
    assert said.outcome == "waits_written" and "Recorded: it waits." in said.text


def test_no_card_is_written_as_an_empty_list():
    seen = _World()
    comments.reply_to(_PROJECT, seen.world(), _pending("It waits for no card."))

    assert seen.written == [("admin-1", [])]


def test_a_person_who_may_not_changes_nothing_and_is_told_who_may():
    seen = _World(refused="Ask the product admins.")
    said = comments.reply_to(_PROJECT, seen.world(), _pending("#12 waits for #7"))

    assert seen.written == [] and said.outcome == "waits_not_written"
    assert "Ask the product admins." in said.text


def test_a_door_that_refuses_is_said_and_never_claimed():
    seen = _World(ok=False)
    said = comments.reply_to(_PROJECT, seen.world(), _pending("#12 waits for #7"))

    assert said.outcome == "waits_not_written" and "The door refused." in said.text
    assert "Recorded" not in said.text


def test_a_comment_that_says_no_decision_is_answered_as_any_other():
    seen = _World()
    said = comments.reply_to(_PROJECT, seen.world(), _pending("#12 waits for #7?"))

    assert seen.written == [] and seen.asked == [] and said.outcome == "answered"


def test_a_card_a_job_holds_is_not_written_over_by_a_comment():
    seen = _World(kind=card_state.PARKED)
    seen_world = seen.world()
    comments.reply_to(_PROJECT, seen_world, _pending("#12 waits for #7"))

    assert seen.written == []


def test_the_words_that_match_one_card_are_settled_by_the_tech_lead():
    seen = _World(settles=["#7"])
    said = comments.reply_to(_PROJECT, seen.world(), _pending("Any news on this?"))

    assert said.outcome == "waits_settled" and "I settled it." in said.text
    assert seen.written == []


def test_the_words_are_settled_only_where_a_hold_can_be_lifted():
    seen = _World(settles=["#7"], kind=card_state.MERGED)
    said = comments.reply_to(_PROJECT, seen.world(), _pending("Any news on this?"))

    assert said.outcome == "answered"


# ── which card the words of a wait mean ──────────────────────────────────────────────────────────

def _words(*entries, cards):
    return waits.Unread(entries=tuple(entries), cards=tuple(
        waits.Meant(ref, title, is_open) for ref, title, is_open in cards))


CARDS = [("#7", "Show the totals of the month", True), ("#8", "Show the invoice list", True),
         ("#9", "Export the totals", True)]


def test_words_that_match_exactly_one_card_name_it():
    found = waits.the_cards_its_words_name(_words("card 2 — the list", cards=CARDS))

    assert [c.ref for c in found] == ["#8"]


def test_words_that_match_several_cards_name_none():
    assert waits.the_cards_its_words_name(_words("card 2 — the totals", cards=CARDS)) is None


def test_words_that_match_no_card_or_say_nothing_name_none():
    assert waits.the_cards_its_words_name(_words("the payroll", cards=CARDS)) is None
    assert waits.the_cards_its_words_name(_words("card 2", cards=CARDS)) is None
    assert waits.the_cards_its_words_name(waits.Unread()) is None


def test_a_card_already_delivered_is_never_the_one():
    cards = [("#8", "Show the invoice list", False), *CARDS[:1]]

    assert waits.the_cards_its_words_name(_words("the invoice list", cards=cards)) is None


def test_words_a_person_wrote_and_a_board_that_could_not_be_read_settle_nothing():
    mine = waits.Unread(entries=("the invoice list",), cards=(waits.Meant("#8", "Invoice list"),),
                        theirs=True)
    unread = waits.Unread(entries=("the invoice list",), board="timeout",
                          cards=(waits.Meant("#8", "Invoice list"),))

    assert waits.the_cards_its_words_name(mine) is None
    assert waits.the_cards_its_words_name(unread) is None


def test_every_entry_must_match_one_card_and_the_cards_are_listed_once():
    found = waits.the_cards_its_words_name(_words("the invoice list", "list of invoices",
                                                  cards=CARDS))
    assert [c.ref for c in found] == ["#8"]
    assert waits.the_cards_its_words_name(_words("the invoice list", "the payroll",
                                                 cards=CARDS)) is None


# ── the live world writes it through the product's own door ─────────────────────────────────────

def _live(held, monkeypatch, *, author: str, read_back=None):
    from beeverforge.product import module as product_module

    mod, _ = held()
    project = mod.project
    project.people = {"admin-login": WRITER, "bystander-login": "bea-bystander"}
    tracker = SimpleNamespace(signs_with_a_display_name=False, comments=lambda card: [])
    monkeypatch.setattr(product_module, "ProductModule", lambda *a, **k: mod)
    # the fixture's board is read back as the card holds it
    monkeypatch.setattr(mod, "waits_held", lambda number: (
        _parsed(held, int(number)).depends_on if read_back is None else read_back))
    pending = comments.Pending(card="135", id="c1", author=author, body="O #135 espera pelo #134.",
                               at="")
    return comments.live_world(project, tracker), pending


def test_the_live_world_writes_the_wait_as_the_person_who_said_it(held, monkeypatch):
    world_, pending = _live(held, monkeypatch, author="admin-login")

    assert world_.may(pending, comments.WAITS) == ""
    ok, said = world_.act(pending, comments.WAITS, ["#134"])[:2]

    assert ok, said
    parsed = _parsed(held, 135)
    assert parsed.depends_on == ["#134"] and parsed.waits_decided.by == WRITER
    assert parsed.waits_decided.because == "O #135 espera pelo #134."
    assert "#134" in said


@pytest.mark.parametrize("author", ["stranger", "bystander-login"])
def test_the_live_world_refuses_a_person_who_may_not_decide_it_and_names_who_may(
        held, monkeypatch, author):
    world_, pending = _live(held, monkeypatch, author=author)

    assert world_.may(pending, comments.WAITS) != ""
    done = world_.act(pending, comments.WAITS, ["#134"])

    assert done.refused and _parsed(held, 135).waits_decided is None


def test_a_wait_the_card_does_not_hold_when_read_back_is_not_said_recorded(held, monkeypatch):
    world_, pending = _live(held, monkeypatch, author="admin-login", read_back=[])

    ok, said = world_.act(pending, comments.WAITS, ["#134"])[:2]

    assert not ok and "Recorded" not in said and "Registrado" not in said
