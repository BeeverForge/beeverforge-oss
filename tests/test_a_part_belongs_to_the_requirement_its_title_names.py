"""A part that cards wait on by its title belongs to the requirement the title names.

SEEN ON A DEPLOYMENT: four open cards of one requirement waited on a title that began with another
one's number, and that other requirement's breakdown had it down as not filed. The part was read as
belonging to the cards that wait: the screen offered to break down the wrong requirement, the right
one's breakdown was not told that anybody waits, and once it filed the part only its own cards were
given the number, so the four went on waiting for a title for ever.

Pinned through the real `file_issues`, the card's own door and the repair command, with two
requirements and the waiting cards in the other one.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product.triage import Ticket as BoardCard
from tests.test_a_breakdown_ends_with_every_card_on_the_board import (  # noqa: F401 — fixtures
    EXPORT,
    SHORT,
    SHOW,
    STORE,
    _a_door_of_this_tests,
    _break_down,
    _card,
    _front,
    _Live,
    repair,
    stuck,
)
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)

#: The other requirement, whose cards wait on a part of requirement 66.
OTHER = 70


def _of_the_other(body: str) -> str:
    return body.replace("REQ-0066** in", f"REQ-{OTHER:04d}** in").replace(
        "requirements/0066.md", f"requirements/{OTHER:04d}.md")


@pytest.fixture
def elsewhere(stuck):  # noqa: F811
    """A board where two cards of requirement 70 wait on a part whose title names 66."""
    live = _Live(*(BoardCard(number=n, title=title, column="Backlog",
                             body=_of_the_other(_card(stuck, SHOW).raw))
                   for n, title in (("301", "Review the records"), ("302", "Sign the records"))))
    assert all(_card(live, t.title).waits_unread == [STORE] for t in live.cards.values())
    return live


def test_the_part_is_the_requirements_its_title_names_and_so_are_its_matches(elsewhere):
    from beeverforge.product.unfiled_waits import parts_awaited

    body = _card(elsewhere, "Review the records").raw.split("\n\n## Waiting on")[0]
    elsewhere.cards["303"] = BoardCard(number="303", title=STORE, body=body, column="Backlog")
    elsewhere.cards["304"] = BoardCard(number="304", title=SHORT, column="Backlog",
                                       body=body.replace(f"REQ-{OTHER:04d}** in", "REQ-0066** in"))
    [part] = parts_awaited(elsewhere.cards.values())

    assert part.requirement == 66 and part.waiting == ("#301", "#302")
    assert part.matches == (), "a card of the requirement that waits was read as the part"
    assert part.candidates == (("#304", SHORT),)


@pytest.mark.parametrize("title, number", [
    ("REQ-0066: Common records", 66), ("REQ-66 Common records", 66), ("req 66 — records", 66),
    ("Common records, as REQ-0066 asks", OTHER), ("Common records", OTHER),
    ("REQ-0099: Common records", OTHER)])
def test_a_title_that_names_no_requirement_of_the_product_is_the_waiting_cards(
        elsewhere, title, number):
    """The number at the head of the title, when the product has that requirement; a requirement
    mentioned in passing owns nothing."""
    from beeverforge.product.unfiled_waits import parts_awaited

    card = elsewhere.cards["301"]
    card = card.model_copy(update={"body": card.body.replace(STORE, title)})
    [part] = parts_awaited([card], known=lambda n: n in (66, OTHER))

    assert part.requirement == number and part.title == title


def test_the_breakdown_of_that_requirement_is_told_of_the_part_and_of_who_waits(
        elsewhere, tmp_path, monkeypatch):
    from beeverforge.product import board

    monkeypatch.setattr(board, "_LIMIT", 1)      # the role is shown the newest card alone
    _, asked, _ = _break_down(tmp_path, monkeypatch, elsewhere, [_front(SHORT)])

    [(title, _why, waiting)] = asked["missing"]
    assert (title, waiting) == (STORE, ("#301", "#302"))


def test_a_requirement_the_product_does_not_have_leaves_the_part_with_the_cards_that_wait(
        elsewhere):
    """The same question asked of a breakdown: 99 is nobody's, so the part is 70's."""
    from beeverforge.product.module import _parts_missing

    board = [t.model_copy(update={"body": t.body.replace(STORE, "REQ-0099: Records")})
             for t in elsewhere.cards.values()]
    held = {70: SimpleNamespace(is_live=True), 99: SimpleNamespace(is_live=False)}
    module = SimpleNamespace(project=SimpleNamespace(name="acme"), context=lambda: SimpleNamespace(
        corpus=SimpleNamespace(by_number=held.get)))

    assert _parts_missing(module, 70, board) == [
        ("REQ-0099: Records", "", ("#301", "#302"))]
    assert _parts_missing(module, 99, board) == []


def test_filing_the_part_gives_its_number_to_the_cards_of_every_requirement(
        elsewhere, stuck, tmp_path, monkeypatch):  # noqa: F811
    for title in (SHOW, EXPORT):
        card = stuck.cards[stuck.titled(title)]
        elsewhere.cards[card.number] = card
    results, _, _ = _break_down(tmp_path, monkeypatch, elsewhere,
                                [_front(SHORT, completes=STORE)])

    ref = results[0].ref
    for title in ("Review the records", "Sign the records", SHOW, EXPORT):
        card = _card(elsewhere, title)
        assert ref in card.depends_on and card.waits_unread == [], title
        assert len(elsewhere.comments_on[elsewhere.titled(title)]) == 1


def test_another_requirements_card_that_waits_on_a_part_of_its_own_is_left_alone(
        elsewhere, tmp_path, monkeypatch):
    """Two requirements may each lack a part of one name: the number of this one's is written on
    the cards that wait for this one's alone."""
    for number in ("301", "302"):
        card = elsewhere.cards[number]
        elsewhere.cards[number] = card.model_copy(update={"body": card.body.replace(STORE, SHORT)})
    results, asked, _ = _break_down(tmp_path, monkeypatch, elsewhere, [_front(SHORT)])

    assert results[0].ok and SHORT not in [title for title, _why, _cards in asked["missing"]]
    assert elsewhere.writes == []


def test_the_repair_looks_for_the_part_among_the_cards_of_the_requirement_it_names(
        stuck, repair):  # noqa: F811
    for n, title in (("301", "Review the records"), ("302", "Sign the records")):
        stuck.cards[n] = BoardCard(number=n, title=title, column="Backlog",
                                   body=_of_the_other(_card(stuck, SHOW).raw))
    body = _card(stuck, SHOW).raw.split("\n\n## Waiting on")[0]
    stuck.cards["234"] = BoardCard(number="234", title=STORE, body=body, column="Backlog")
    found = repair("--apply")

    assert found.exit_code == 0, found.output
    assert "(REQ-0066)" in found.output and f"REQ-{OTHER:04d}" not in found.output
    for number in (stuck.titled(SHOW), stuck.titled(EXPORT), "301", "302"):
        assert "#234" in stuck.get_ticket(number).depends_on, number


def test_the_repair_and_the_role_ask_which_requirements_the_product_has(
        elsewhere, stuck, repair, monkeypatch):  # noqa: F811
    from beeverforge.product.role import Breakdowns, ProductRole
    from beeverforge.techlead import sight

    stuck.cards = dict(elsewhere.cards)
    corpus = SimpleNamespace(promises=lambda: [SimpleNamespace(number=OTHER)],
                             by_number=lambda n: SimpleNamespace(is_live=n == OTHER))
    monkeypatch.setattr(sight, "_product_context",
                        lambda p: SimpleNamespace(available=True, corpus=corpus, reason=""))
    assert f"(REQ-{OTHER:04d})" in repair().output

    role = ProductRole(SimpleNamespace(), cards=list(elsewhere.cards.values()), corpus=corpus,
                       breakdowns=Breakdowns(running=frozenset()))
    assert f"INCOMPLETE, no card yet for “{STORE}”" in role._breakdown_column()[OTHER]


def test_the_list_of_what_holds_the_product_offers_the_breakdown_of_the_parts_requirement(
        deployment):  # noqa: F811
    from tests.test_every_blocker_of_a_product_is_one_list import _acts, _of
    from tests.test_every_blocker_of_a_product_is_one_list import _card as _filed

    waits = [_filed(deployment, f"Screen {n}", on_title="REQ-0005: Price table", requirement=7)
             for n in range(2)]
    [item] = _of(deployment).items

    assert item.key == "unfiled:5" and sorted(item.holds) == waits
    assert _acts(item)["product_break_down"]["params"]["number"] == 5


def test_the_role_reads_the_part_under_its_own_requirement_alone(elsewhere):
    from beeverforge.product.role import Breakdowns, ProductRole

    corpus = SimpleNamespace(
        promises=lambda: [SimpleNamespace(number=66), SimpleNamespace(number=OTHER)],
        by_number=lambda n: SimpleNamespace(is_live=n in (66, OTHER)))
    role = ProductRole(SimpleNamespace(), cards=list(elsewhere.cards.values()),
                       breakdowns=Breakdowns(running=frozenset()), corpus=corpus)
    said = role._breakdown_column()

    assert f"INCOMPLETE, no card yet for “{STORE}”" in said[66]
    assert "INCOMPLETE" not in said[OTHER]


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_the_board_never_says_the_part_is_of_the_cards_own_requirement(elsewhere, language):
    from beeverforge.product.voice import waits_on_no_card

    said = waits_on_no_card(STORE, language=language)
    assert STORE in said and "same requirement" not in said and "mesmo requisito" not in said
