"""A change is let in only after the Tech Lead read the diff of the commit it stands at.

WHAT WAS WRONG. `look` (the head and the checks, no diff) counted as reading the change: a merge went
on to the project's own rule with a change nobody had read. Only `read_change` counts, for `merge`
and for a `carry_on` that lets a change in.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from tests.a_techlead_session import HEAD, floor, git_bed  # noqa: F401

CHECKED = ["read the diff against the criteria"]


def _merge(floor, card):
    return floor.call("merge", floor.desk("m1"), number=card, why="green", checked=CHECKED)


def test_looking_at_a_card_is_not_reading_its_change(floor):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    floor.call("look", number=card)

    text, refused = _merge(floor, card)

    assert refused and "read_change" in text and "not `look`" in text and not floor.acts("merge")


def test_reading_the_change_lets_the_merge_go_on(floor):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    floor.call("read_change", number=card)

    text, refused = _merge(floor, card)

    assert not refused, text


def test_a_change_that_moved_since_the_reading_is_read_again(floor):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    floor.call("read_change", number=card)
    floor.forge.head = "c" * 40

    text, refused = _merge(floor, card)

    assert refused and "read_change" in text and not floor.acts("merge")


def test_carry_on_at_a_merge_wants_the_change_read_first(floor):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    floor.call("look", number=card)

    text, refused = floor.call("carry_on", floor.desk("c1"), number=card, why="it is fine")

    assert refused and "read_change" in text and not floor.acts("resume")

    floor.call("read_change", number=card)
    text, refused = floor.call("carry_on", floor.desk("c2"), number=card, why="it is fine")
    assert not refused, text
    assert floor.acts("resume")


def test_carry_on_from_a_park_asks_no_reading(floor):
    card = floor.a_card()
    floor.parked(card)

    text, refused = floor.call("carry_on", number=card, why="the service is back")

    assert not refused, text


def test_carry_on_at_a_merge_wants_the_change_read_again_when_it_moved(floor):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    floor.call("read_change", number=card)
    floor.forge.head = "c" * 40

    text, refused = floor.call("carry_on", floor.desk("c1"), number=card, why="fine")

    assert refused and "moved since you read it" in text and not floor.acts("resume")
