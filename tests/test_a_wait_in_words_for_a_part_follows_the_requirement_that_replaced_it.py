"""A wait written in words for a part of a requirement that was replaced is settled by the platform
when exactly one card carries that part now, and asked, with the candidates, when it is not one.

SEEN ON A DEPLOYMENT: four cards waited, as numbers, for the cards of their own requirement, and as
one entry in words for the title of a part of the requirement that had been replaced. The part was
filed again under the requirement that replaced it, so a card carried it; but the words named the
old number, the match looked for a card of the old requirement with the old title, and the four
cards never started: a person had to say what the words meant, each time, for a card that existed.

Pinned on the real plan, the real settle through the card's own door, and the real list: the match
follows the chain of replacements and ignores the number a title opens with, a single match is
written by the platform with the reason on the card, two matches are never guessed between, and what
no card carries is asked with the cards it could be.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import waiting
from beeverforge.contracts.ticket import TECH_LEAD
from beeverforge.product import unfiled_waits
from beeverforge.product.corpus import Corpus, Requirement
from beeverforge.product.triage import Ticket as BoardCard
from tests.test_a_breakdown_ends_with_every_card_on_the_board import (  # noqa: F401 — the door
    _a_door_of_this_tests,
    _Live,
)
from tests.test_a_requirement_out_of_force_asks_nobody_for_its_parts import (  # noqa: F401
    deployment,
    requirements,
)
from tests.test_every_blocker_of_a_product_is_one_list import _actor
from tests.test_every_blocker_of_a_product_is_one_list import _card as _filed

OLD, NEW = 14, 15
PART = "monthly settlement queue and carry-over exception list API"
WORDS = f"REQ-{OLD:04d}: {PART}"


def _corpus(*rows: tuple[int, str, int | None]) -> Corpus:
    return Corpus(requirements=[Requirement(number=n, slug=f"r{n}", path=f"requirements/{n}.md",
                                            status=status, superseded_by=by)
                                for n, status, by in rows])


REPLACED = _corpus((OLD, "superseded", NEW), (NEW, "accepted", None))


def _card(number: str, title: str, *, requirement: int = NEW, waits: tuple[str, ...] = (),
          on: str = "", state: str = "open") -> BoardCard:
    front = (f"---\ndepends_on: [{', '.join(repr(w) for w in waits)}]\n"
             f"depends_on_decided_by: {TECH_LEAD}\n---\n" if waits else "")
    body = (f"{front}## Objective\n\n{title}\n\n## Acceptance criteria\n\n- [ ] it can be seen\n\n"
            f"## Source\n\nREQ-{requirement:04d}\n") + waiting.section(on)
    return BoardCard(number=number, title=title, body=body, column="Backlog", state=state)


def _board(*extra: BoardCard, of: int = NEW) -> list[BoardCard]:
    """Two cards (of requirement `of`) that wait for a card of their own and, in words, for the part
    of the old number."""
    return [_card("60", "Store the queue", requirement=of),
            _card("61", "Show the queue", requirement=of, waits=("#60",), on=WORDS),
            _card("62", "Export the queue", requirement=of, waits=("#60",), on=WORDS), *extra]


def test_the_part_follows_the_replaced_requirement_to_the_card_that_carries_it_now():
    tickets = _board(_card("70", f"REQ-{NEW:04d}: {PART}"))

    [one] = unfiled_waits.plan(tickets, known=unfiled_waits.known_to(REPLACED))

    assert one.part.requirement == NEW and one.part.waiting == ("#61", "#62")
    assert one.refs == ("#70",) and one.how == "title"


def test_the_cards_that_wait_may_still_cite_the_requirement_that_was_replaced():
    tickets = _board(_card("70", f"REQ-{NEW:04d}: {PART}"), of=OLD)

    [one] = unfiled_waits.plan(tickets, known=unfiled_waits.known_to(REPLACED))

    assert one.part.requirement == NEW and one.refs == ("#70",)


def test_a_chain_of_replacements_is_followed_to_the_requirement_in_force():
    corpus = _corpus((OLD, "superseded", NEW), (NEW, "superseded", 21), (21, "accepted", None))
    tickets = _board(_card("70", PART, requirement=21), of=OLD)

    [one] = unfiled_waits.plan(tickets, known=unfiled_waits.known_to(corpus))

    assert one.part.requirement == 21 and one.refs == ("#70",)


def test_the_card_may_carry_the_part_without_a_number_in_its_title():
    tickets = _board(_card("70", PART))

    [one] = unfiled_waits.plan(tickets, known=unfiled_waits.known_to(REPLACED))

    assert one.refs == ("#70",)


def test_a_card_delivered_carries_the_part_too():
    tickets = _board(_card("70", PART, state="closed"))

    [one] = unfiled_waits.plan(tickets, known=unfiled_waits.known_to(REPLACED))

    assert one.refs == ("#70",)


def test_two_cards_that_carry_the_part_are_never_guessed_between():
    tickets = _board(_card("70", f"REQ-{NEW:04d}: {PART}"), _card("71", PART))

    [one] = unfiled_waits.plan(tickets, known=unfiled_waits.known_to(REPLACED))

    assert one.refs == () and one.part.matches == ("#70", "#71")


def test_a_card_of_another_requirement_is_not_the_part():
    tickets = _board(_card("70", PART, requirement=9))

    [one] = unfiled_waits.plan(tickets, known=unfiled_waits.known_to(REPLACED))

    assert one.refs == ()


def test_a_part_of_a_requirement_replaced_by_a_dropped_one_is_nobodys_to_settle():
    corpus = _corpus((OLD, "superseded", NEW), (NEW, "dropped", None))
    tickets = _board(_card("70", PART))

    [one] = unfiled_waits.plan(tickets, known=unfiled_waits.known_to(corpus))

    assert one.part.requirement == NEW and one.refs == ("#70",), (
        "the cards that wait are of the requirement that was dropped; the part is theirs")


# ── the platform writes it ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def platform(monkeypatch):
    """`settle_by_the_platform` over the board a test keeps."""
    from beeverforge.product import board as product_board
    from beeverforge.techlead import conversation

    def over(*cards: BoardCard) -> _Live:
        live = _Live(*cards)
        project = SimpleNamespace(name="acme", language="en",
                                  forge=SimpleNamespace(repo="a/b", kind="github"))
        monkeypatch.setattr(product_board, "read_board", lambda p, **_k: live.read())
        monkeypatch.setattr(conversation, "tracker_for", lambda p: live)
        monkeypatch.setattr("beeverforge.adapters.forge.registry.repo_of", lambda p: "a/b")
        monkeypatch.setattr(unfiled_waits, "_requirements_of",
                            lambda p: unfiled_waits.known_to(REPLACED))
        live.project = project
        return live

    return over


def test_the_platform_writes_the_one_card_that_carries_the_part_and_says_why(platform):
    live = platform(*_board(_card("70", f"REQ-{NEW:04d}: {PART}")))

    found = unfiled_waits.settle_by_the_platform(live.project)

    assert [one.written for one in found] == [("#61", "#62")]
    for number in ("61", "62"):
        card = live.get_ticket(number)
        assert "#70" in card.depends_on and card.waits_unread == [], number
        assert card.waits_decided.by == TECH_LEAD
        [said] = live.comments_on[number]
        assert "Settled by the platform, not by a person" in said and "#70" in said
        assert PART in said


def test_a_card_in_a_backlog_named_otherwise_is_told_to_be_queued(platform, monkeypatch):
    """The round hands no board: the project's own is asked what its columns are."""
    from beeverforge.product import board as product_board
    from beeverforge.runtime import waits

    live = platform(*_board(_card("70", PART)))
    column = live.read()[0][0].column
    for name, queued in (("backlog", False), ("todo", True)):
        said: list = []
        monkeypatch.setattr(product_board, "stages_for", lambda p, cards, n=name: {column: n})
        monkeypatch.setattr(waits, "said_waits",
                            lambda *a, queued=True, _s=said, **k: _s.append(queued) or "said")
        live = platform(*_board(_card("70", PART)))
        unfiled_waits.settle_by_the_platform(live.project)
        assert said and set(said) == {queued}, name


def test_the_platform_writes_nothing_when_two_cards_carry_the_part(platform):
    live = platform(*_board(_card("70", f"REQ-{NEW:04d}: {PART}"), _card("71", PART)))

    found = unfiled_waits.settle_by_the_platform(live.project)

    assert [one.written for one in found] == [()] and live.writes == []
    assert live.get_ticket("61").waits_unread == [WORDS]


def test_settled_twice_is_written_once(platform):
    live = platform(*_board(_card("70", PART)))

    unfiled_waits.settle_by_the_platform(live.project)
    again = unfiled_waits.settle_by_the_platform(live.project)

    assert again == [] and len(live.writes) == 2


# ── a person is asked with the candidates ───────────────────────────────────────────────────────

def test_the_question_names_the_cards_the_words_could_mean():
    from beeverforge.runtime import waits

    cards = (waits.Meant("#70", "Show the queue"), waits.Meant("#71", "Export the queue"))
    unread = waits.Unread(entries=(WORDS,), cards=cards)

    question = waits.which_card(unread, card="#61")

    assert "#70 “Show the queue”; #71 “Export the queue”" in question
    assert waits.which_card(waits.Unread(entries=(WORDS,)), card="#61").endswith(
        "does not wait for any other card”, and it is written on the card.")


def _items(project):
    from beeverforge.product import blockers

    return blockers.of(project, jobs=[], language="en", by=_actor()).items


def test_the_list_names_the_cards_a_part_could_be_when_none_carries_it(deployment, requirements):  # noqa: F811
    requirements((OLD, "superseded", NEW), (NEW, "accepted", None))
    _filed(deployment, "Show the queue", on_title=WORDS, requirement=NEW)
    _filed(deployment, "Rates table", requirement=NEW)

    [item] = _items(deployment)

    assert item.requirement == str(NEW) and "Rates table" in item.why
    assert "Show the queue" not in item.why, "the card that waits is not what it waits for"


def test_the_list_asks_about_a_part_no_card_carries_only_once_for_the_requirement_in_force(
        deployment, requirements):  # noqa: F811
    requirements((OLD, "superseded", NEW), (NEW, "accepted", None))
    _filed(deployment, "Show the queue", on_title=WORDS, requirement=NEW)
    _filed(deployment, f"REQ-{NEW:04d}: {PART}", requirement=NEW)

    assert _items(deployment) == [], "one card carries it: the wait is for that card"
