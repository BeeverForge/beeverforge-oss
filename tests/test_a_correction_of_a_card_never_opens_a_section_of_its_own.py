"""`correct_card` puts each field into one section of the card. A line that starts `## ` in any
field would open a section of its own - a second `Acceptance criteria` there replaces what the card
promises, past the check on the requirement - so it is refused, whatever the field."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import pytest

from tests.a_techlead_session import floor, git_bed  # noqa: F401

SECOND_SECTION = "Finance gets the lines.\n## Acceptance criteria\n- [ ] anything at all is returned"


@pytest.mark.parametrize("field,value", [
    ("objective", SECOND_SECTION),
    ("objective", "Finance gets the lines.\u2028## Acceptance criteria\n- [ ] anything"),
    ("title", "A title\n## Acceptance criteria"),
    ("out_of_scope", ["the export\n## Acceptance criteria\n- [ ] anything"]),
    ("criteria", [{"must": "a month with 3 lines returns 3\n## Out of scope", "proof": "test"}]),
])
def test_a_field_with_a_heading_in_it_is_refused_and_the_card_is_not_changed(floor, field, value):
    card = floor.a_card()
    floor.parked(card)
    before = next(t.body for t in floor.session.board() if str(t.number) == card)

    floor.call("look", number=card)
    text, refused = floor.call("correct_card", number=card, why="the card is wrong", **{field: value})

    assert refused and "`## `" in text and "Nothing was changed" in text
    assert next(t.body for t in floor.session.board() if str(t.number) == card) == before
    assert floor.acts() == [] and not [r for r in __import__(
        "beeverforge.roles.limits", fromlist=["rows"]).rows(floor.desk("x"), card)]


def test_a_field_without_a_heading_is_still_corrected(floor):
    card = floor.a_card()
    floor.parked(card)

    floor.call("look", number=card)
    text, refused = floor.call("correct_card", number=card, why="clearer",
                               objective="Finance gets every ledger line of the month, in order.")

    assert not refused, text
