"""`start` and `carry_on` say what is still true of the cause the stop recorded, and the page says
to remove the cause first.

WHAT WAS WRONG. A card whose correction was refused was queued unchanged, the tool answering as if
the stop were over: the card stopped again for the same cause.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from pathlib import Path

from tests.a_techlead_session import floor, git_bed  # noqa: F401

STOP = {"code": "needs-a-file", "what": "a file the card needs is nowhere", "data": {"file": "t.sql"}}


def _parked(floor):
    card = floor.a_card()
    floor.parked(card)
    floor.jobs[0]["action"].update({"stop": STOP, "parked_at": "2000-01-01T00:00:00+00:00"})
    return card


def test_carry_on_says_that_the_cause_still_stands_when_nothing_removed_it(floor):
    card = _parked(floor)

    text, refused = floor.call("carry_on", number=card, why="try")

    assert not refused, text
    assert "needs-a-file" in text and "remove the cause first" in text


def test_start_says_it_too(floor):
    card = _parked(floor)

    text, refused = floor.call("start", cards=[card], why="try")

    assert not refused, text
    assert "needs-a-file" in text and "no act that removes it" in text


def test_an_act_that_removes_the_cause_is_named_instead(floor):
    card = _parked(floor)
    floor.call("look", number=card)
    floor.call("correct_card", number=card, why="the criterion", criteria=[
        {"must": "collecting a month with 3 lines returns 3 lines", "proof": "test"}])

    text, refused = floor.call("carry_on", floor.desk("t2"), number=card, why="mended")

    assert not refused, text
    assert "Since it stopped you made: correct_card" in text


def test_a_card_whose_job_records_no_cause_is_queued_as_before(floor):
    card = floor.a_card()
    floor.parked(card)

    text, refused = floor.call("carry_on", number=card, why="try")

    assert not refused and "cause on record" not in text


def test_the_page_says_to_remove_the_cause_first():
    page = (Path(__file__).parents[1] / "beeverforge/roles/instructions/techlead.md").read_text()

    assert "Remove the cause before you start the card again" in page


def test_a_start_or_a_carry_on_made_since_is_not_an_act_that_removes_the_cause(floor):
    card = _parked(floor)
    floor.call("carry_on", number=card, why="try")

    text, refused = floor.call("start", floor.desk("t2"), cards=[card], why="try again")

    assert not refused, text
    assert "no act that removes it" in text
