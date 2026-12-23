"""Correcting a card never removes, and never rewords, a criterion that stands on the requirement
the card cites: that is a promise to a client, and a question for a person (`ask_person`). What the
requirement does not name may be reworded, split or added. How it is decided: a criterion of the card
stands on the requirement when it is, as the platform compares criteria, one of the requirement's
`must be true`; such a criterion must still be there as it was, and a doubt is a refusal.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from tests.a_techlead_session import Floor, floor, git_bed  # noqa: F401

PROMISED = {"must": "the seed holds", "proof": "test"}
OWN = {"must": "a month with 3 lines returns 3 lines", "proof": "test"}


def _a_card_of_the_requirement(floor: Floor) -> str:
    text, refused = floor.session.call(
        floor.session.desk(turn="req", person="ana"), "write_cards",
        cards=[{"title": "Seed: hold", "objective": "The product keeps what the seed says.",
                "criteria": [PROMISED, OWN]}], requirement_number=1)
    assert not refused, text
    return str(max(int(t.number) for t in floor.session.board()))


def _body(floor: Floor, card: str) -> str:
    return next(t for t in floor.session.board() if str(t.number) == card).body


def test_a_criterion_the_requirement_promises_cannot_be_taken_away(floor):
    card = _a_card_of_the_requirement(floor)
    before = _body(floor, card)

    floor.call("look", number=card)
    text, refused = floor.call("correct_card", number=card, why="the card asks too much",
                               criteria=[OWN])

    assert refused and "the seed holds" in text and "REQ-0001" in text and "ask_person" in text
    assert _body(floor, card) == before


def test_a_criterion_the_requirement_promises_cannot_be_reworded_either(floor):
    card = _a_card_of_the_requirement(floor)
    before = _body(floor, card)

    floor.call("look", number=card)
    text, refused = floor.call("correct_card", number=card, why="clearer words",
                               criteria=[{"must": "everything the seed says holds", "proof": "test"},
                                         OWN])

    assert refused and "ask_person" in text and _body(floor, card) == before


def test_what_the_requirement_does_not_name_may_be_reworded_and_added_to(floor):
    card = _a_card_of_the_requirement(floor)

    floor.call("look", number=card)
    text, refused = floor.call("correct_card", number=card, why="state the example exactly",
                               criteria=[PROMISED,
                                         {"must": "a month with 3 lines returns exactly 3 lines "
                                                  "in date order", "proof": "test"},
                                         {"must": "an empty month returns no lines",
                                          "proof": "test"}])

    assert not refused, text
    assert "in date order" in _body(floor, card) and "an empty month" in _body(floor, card)
    assert "the seed holds" in _body(floor, card)


def test_a_card_that_cites_a_requirement_that_cannot_be_read_is_not_corrected_in_doubt(
        floor, monkeypatch):
    card = _a_card_of_the_requirement(floor)
    monkeypatch.setattr(type(floor.session.desk().module().context().corpus), "by_number",
                        lambda self, n: None)
    before = _body(floor, card)

    floor.call("look", number=card)
    text, refused = floor.call("correct_card", number=card, why="x", criteria=[OWN])

    assert refused and "could not be read" in text and _body(floor, card) == before


def test_a_card_a_builder_is_working_on_is_not_corrected(floor):
    card = _a_card_of_the_requirement(floor)
    floor.worked_on(card)
    text, refused = floor.call("correct_card", number=card, why="x", title="Another title here")
    assert refused and "being worked on right now" in text


def test_a_correction_is_written_on_the_card_in_the_projects_language(floor):
    card = _a_card_of_the_requirement(floor)
    floor.call("look", number=card)
    text, refused = floor.call("correct_card", number=card, why="the title hid the part",
                               title="Seed: hold what it says")
    assert not refused, text
    said = floor.session.desk().module()._tracker().comments(card, limit=20)
    assert any(c.body.startswith("**Tech Lead:** I corrected this card. the title hid the part")
               for c in said)
