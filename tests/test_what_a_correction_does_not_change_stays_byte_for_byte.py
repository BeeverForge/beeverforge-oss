"""What a correction of a card does not change is written back byte for byte.

SEEN ON A LIVE CHECK: correcting how a card was split — only what it waits for — wrote the card back
with a newline it did not end with. Every writer of one part of a card ended the whole text its own
way: the section surgery (`module._with_section`) stripped the card's end and wrote one newline,
an added section got a blank line nobody wrote, taking a section out squeezed every run of blank
lines anywhere in the card (`_without_section`), and writing what a card waits for turned every
Windows line ending of the card into a Unix one (`authoring.with_depends_on`). A person who wrote
the card sees a change on every line they did not touch, and a byte comparison of the card (its
digest is whitespace-blind; a tracker's history is not) reads as an edit.

THE RULE, held here: a writer changes the part it writes and the seam beside it, never the bytes
before or after — the card's own ending included.
"""
# ruff: noqa: F811 — imported fixtures are used as arguments

from __future__ import annotations

import pytest

from beeverforge.product import module
from beeverforge.product.authoring import with_depends_on
from tests.test_a_cards_dependencies_hold_it_and_its_split_can_be_corrected import (  # noqa: F401
    ADMIN,
    split,
)
from tests.test_card_maintenance import _isolate, world  # noqa: F401 — fixtures
from tests.test_the_product_role_lives_outside_slack import (  # noqa: F401 — fixtures
    resolvable_product,
)

HEAD = "## Objective\n\nExport the invoices.\n\n"
BAR = "## Acceptance criteria\n\n- [x] the export is a CSV\n- [ ] one row per line\n"
TAIL = "\n## Notes\n\nkeep   this spacing\n\n\n\nand this line"
ENDINGS = ["", "\n", "\n\n", "  \n"]


@pytest.mark.parametrize("end", ENDINGS)
def test_a_bar_written_as_it_was_is_the_card_as_it_was(end):
    body = HEAD + BAR + TAIL + end
    assert module._with_the_listed_bar(body, ["the export is a CSV", "one row per line"]) == body


@pytest.mark.parametrize("end", ENDINGS)
def test_a_changed_bar_keeps_every_byte_before_and_after_it(end):
    body = HEAD + BAR + TAIL + end
    out = module._with_the_listed_bar(body, ["the export is a CSV", "one row per line",
                                             "totals match"])
    assert out.startswith(HEAD + "## Acceptance criteria\n")
    assert out.endswith(TAIL + end), repr(out[-40:])
    assert "- [ ] totals match\n" in out


@pytest.mark.parametrize("end", ENDINGS)
def test_the_last_section_rewritten_keeps_the_cards_ending(end):
    body = HEAD + BAR.rstrip("\n") + end
    out = module._with_the_listed_bar(body, ["the export is a CSV"])
    assert out == HEAD + "## Acceptance criteria\n\n- [x] the export is a CSV" + end


@pytest.mark.parametrize("end", ENDINGS)
def test_an_added_section_keeps_the_card_and_its_ending(end):
    body = HEAD + BAR + TAIL + end
    out = module._with_the_verification(body, {"the export is a CSV": "a test reads the file"})
    assert out == (HEAD + BAR + TAIL + "\n\n## Verified by\n\n"
                   "- the export is a CSV — a test reads the file" + end), repr(out)


def test_a_section_taken_out_leaves_the_rest_as_it_was():
    body = HEAD + "## Instruction for the next attempt\n\ngo\n\n" + BAR + TAIL
    out = module._without_section(body, "Instruction for the next attempt")
    assert out == HEAD + BAR + TAIL, repr(out)
    last = HEAD + BAR + "\n## Instruction for the next attempt\n\ngo\n"
    assert module._without_section(last, "Instruction for the next attempt") == HEAD + BAR


@pytest.mark.parametrize("end", ["", "\r\n"])
def test_what_a_card_waits_for_is_written_without_touching_its_line_endings(end):
    body = (HEAD + BAR + TAIL).replace("\n", "\r\n") + end
    out = with_depends_on(body, ["#3"], by="ana", at="2026-12-15T09:00:00Z")
    fence, rest = out.split("---", 2)[1:]
    assert "depends_on" in fence
    assert rest == "\r\n" + body or rest == "\n" + body, repr(rest[:30])
    fenced = "---\ndepends_on: []\nrequester: '@ana'\n---\r\n" + body
    again = with_depends_on(fenced, ["#3"], by="ana")
    assert again.split("---", 2)[2] == "\r\n" + body, "the bytes after the fence moved"


def test_correcting_a_split_writes_the_rest_of_the_card_back_byte_for_byte(split):
    """The live check's own case: a criterion moved onto a card, every other byte as it was."""
    from tests.test_a_cards_dependencies_hold_it_and_its_split_can_be_corrected import B, C

    mod, _ = split()
    card = split.board.tickets[701]
    notes = "\n## Notes\n\nkeep   this\n\n\n\nand this"
    card.body = card.body.rstrip("\n") + "\n" + notes
    head = card.body[:card.body.index("## Acceptance criteria")]

    res = mod.correct_split(701, actor=ADMIN, criteria=[C, B])

    assert res.ok, res
    after = split.board.tickets[701].body
    assert after.startswith(head) and after.endswith(notes), repr(after[-60:])
    assert f"- [ ] {B}" in after


def test_correcting_only_what_a_card_waits_for_writes_the_rest_back_byte_for_byte(split):
    mod, _ = split()
    card = split.board.tickets[701]
    card.body = (card.body.rstrip("\n") + "\n\n## Notes\n\nkeep   this\n\n\n\nand this").replace(
        "\n", "\r\n")
    before = card.body

    res = mod.correct_split(701, actor=ADMIN, depends_on=["#700"])

    assert res.ok, res
    after = split.board.tickets[701].body
    assert after.endswith(before), repr(after[-60:])
