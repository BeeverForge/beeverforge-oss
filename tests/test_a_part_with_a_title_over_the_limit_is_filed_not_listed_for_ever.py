"""A part whose title is over the tracker's limit is filed under a shortened title, and the whole
title is what the rest of the platform finds it by.

SEEN ON A DEPLOYMENT: a part whose title was over the limit was refused at every breakdown, however
many times the writer rewrote it, so it was listed as not filed for a person for weeks and nothing
the person did could change that: they cannot write the card's title for the breakdown.

What these pin: the card is filed with a title that fits, cut at a word, and the whole title as the
first thing in its body; every reader that asks which card carries a part by its title finds it by
the whole one (the list of what is stopped, the breakdown's own count of what lacks a card, the
cards that wait for the part by its title); and a title that fits is left alone.
"""

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.contracts import waiting
from beeverforge.product import cards, unfiled_waits
from beeverforge.product.authoring import issue_body
from beeverforge.product.role import IssueDraft
from beeverforge.product.triage import Ticket as BoardCard

WHOLE = ("Review queue where every delivered version of the monthly settlement report waits for "
         "the person who signs it off")


def _draft(**kw) -> IssueDraft:
    return IssueDraft(title=cards.shortened(WHOLE), title_whole=WHOLE, objective="Sign it off.",
                      acceptance_criteria=["A version waits until somebody signs it"],
                      proves_with=["test"], cites=9, **kw)


def _body(**kw) -> str:
    return issue_body(_draft(**kw), requirement_path="requirements/0009.md", docs_repo="a/docs")


def test_the_whole_title_is_the_first_thing_the_card_says():
    body = _body()

    after_the_front_matter = body.split("---", 2)[-1].lstrip()
    assert after_the_front_matter.startswith(f"## Full title\n\n{WHOLE}\n")
    assert "shortened" in after_the_front_matter.split("## Objective")[0]
    assert waiting.whole_title_in(body) == WHOLE


def test_a_title_that_fits_carries_no_section():
    body = issue_body(IssueDraft(title="Sign it off", objective="o", cites=9,
                                 acceptance_criteria=["c"], proves_with=["test"]),
                      requirement_path="requirements/0009.md", docs_repo="a/docs")

    assert "## Full title" not in body and waiting.whole_title_in(body) == ""


def test_the_title_is_shortened_at_a_word_and_fits():
    short = cards.shortened(WHOLE)

    assert len(short) <= cards.TITLE_LIMIT and short.endswith("…")
    assert WHOLE.startswith(short[:-1]) and WHOLE[len(short) - 1] == " "


def _filed() -> BoardCard:
    return BoardCard(number="31", title=cards.shortened(WHOLE), body=_body(), column="Backlog")


def test_the_breakdown_finds_the_part_by_its_whole_title():
    from beeverforge.product.lacking import cards_of

    found = cards_of([_filed()], 9, "requirements/0009.md")

    assert found.get(waiting.as_titled(WHOLE)) == "#31"


def test_the_cards_that_wait_for_the_part_by_its_whole_title_find_its_card():
    waits = BoardCard(
        number="40", title="Show the queue", column="Backlog",
        body=("---\ndepends_on: ['#30']\ndepends_on_decided_by: tech-lead\n---\n"
              "## Objective\n\nShow it.\n\n## Source\n\nREQ-0009\n" + waiting.section(WHOLE)))

    [part] = unfiled_waits.parts_awaited([waits, _filed()])

    assert part.title == WHOLE and part.requirement == 9 and part.matches == ("#31",)


def test_the_list_does_not_ask_for_a_part_that_has_its_card_under_a_shortened_title():
    from beeverforge.product import blockers

    facts = blockers.Facts(SimpleNamespace(name="acme", language="en"), jobs=[], language="en",
                           by=None)
    facts.__dict__["_board"] = ([_filed()], "")

    assert facts.a_card(WHOLE) and not facts.a_card(WHOLE + " and then some")


def test_the_ellipsis_counts_in_the_limit():
    """Words that fill the limit exactly leave no room for the mark that says it was cut."""
    title = "a" * 40 + " " + "b" * 39 + " tail"

    assert cards.shortened(title) == "a" * 40 + "…"
    assert len(cards.shortened("w" * 200)) == cards.TITLE_LIMIT
