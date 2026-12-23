"""Every tool of the Tech Lead looks the card up on the board first and goes on with the board's
own spelling: `12-2`, `012` and `#12` are card 12 or no card, never a second card with counts and a
test record of its own."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import pytest

from beeverforge.roles import limits
from tests.a_techlead_session import floor, git_bed  # noqa: F401


@pytest.mark.parametrize("spelling", ["1-2", "1-1", "abc", "9", "1 2"])
def test_a_spelling_the_board_does_not_know_is_no_card_and_nothing_is_counted(floor, spelling):
    card = floor.a_card()
    floor.parked(card)
    text, refused = floor.call("run_checks_again", number=spelling, why="flaky")
    assert refused and "no card" in text.lower() and "floor" in text
    assert limits.rows(floor.desk("again")) == [] and floor.forge.calls == []


@pytest.mark.parametrize("spelling", ["#1", " 1 ", "01"])
def test_another_way_to_write_the_number_is_counted_under_the_boards_spelling(floor, spelling):
    card = floor.a_card()
    assert card == "1"
    floor.parked(card)
    for turn in ("t1", "t2"):
        text, refused = floor.call("run_checks_again", floor.desk(turn), number=spelling, why="x")
        assert not refused, text
    assert {r["card"] for r in limits.rows(floor.desk("t3"))} == {"1"}
    text, refused = floor.call("run_checks_again", floor.desk("t3"), number="1", why="x")
    assert refused and "already made 2 times" in text
