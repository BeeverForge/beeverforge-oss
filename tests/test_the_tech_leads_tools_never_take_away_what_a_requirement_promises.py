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


def test_the_build_steps_of_a_stopped_card_are_corrected(floor):
    """The builder follows `## How to build it`: a step that is wrong there is the card's fault, and
    the tool that corrects a card reaches it."""
    card = _a_card_of_the_requirement(floor)
    floor.call("look", number=card)
    text, refused = floor.call("correct_card", number=card, why="x",
                               how_to_build=["ok\n## Acceptance criteria\n- nothing"])
    assert refused and "would open a section of its own" in text
    text, refused = floor.call("correct_card", number=card, why="no migration is needed",
                               how_to_build=["Failing tests first"])
    assert not refused, text
    assert "## How to build it\n\n- Failing tests first" in _body(floor, card)
    floor.call("look", later := floor.desk("t2"), number=card)
    text, refused = floor.call("correct_card", later, number=card,
                               why="the steps are the builder's",
                               how_to_build=[])
    assert not refused and "How to build it" not in _body(floor, card), text
    notes = [c.body for c in floor.session.desk().module()._tracker().comments(card, limit=20)]
    assert any("It says now:" in n and "- Failing tests first" in n for n in notes)
    assert any("It said before:" in n and "- Failing tests first" in n for n in notes)


def _written(floor: Floor, **card) -> tuple[str, bool]:
    return floor.session.call(
        floor.session.desk(turn="req", person="ana"), "write_cards",
        cards=[{"title": "Seed: hold", "objective": "The product keeps what the seed says.",
                **card}], requirement_number=1)


def test_a_new_card_is_filed_with_its_build_steps_under_their_own_heading(floor):
    """Given as such, or written among the criteria: both reach the builder, and neither is a
    criterion."""
    text, refused = _written(
        floor, how_to_build=["Keep the seed's reader in its own module"],
        criteria=[PROMISED, {"must": "Failing tests first, in their own commit", "proof": "test"}])
    assert not refused, text
    body = _body(floor, str(max(int(t.number) for t in floor.session.board())))
    assert ("## How to build it\n\n- Keep the seed's reader in its own module\n"
            "- Failing tests first, in their own commit\n") in body
    criteria = body.split("## Acceptance criteria")[1].split("## ")[0]
    assert "the seed holds" in criteria and "- [ ]" in criteria
    assert "Failing tests" not in criteria and "own module" not in criteria


def test_a_new_card_of_build_steps_alone_is_refused_by_name(floor):
    before = len(floor.session.board())
    text, refused = _written(floor, criteria=[
        {"must": "Failing tests first, in their own commit", "proof": "test"}])
    assert refused and "Failing tests first, in their own commit" in text, text
    assert "`how_to_build`" in text and len(floor.session.board()) == before


# ── a promised criterion written on the wrong card moves to the card that builds it ─────────────

PAGE = {"must": "the page lists the pack", "proof": "test"}


def _an_api_card_and_a_page_card(floor: Floor) -> tuple[str, str]:
    api = _a_card_of_the_requirement(floor)
    text, refused = floor.session.call(
        floor.session.desk(turn="page", person="ana"), "write_cards",
        cards=[{"title": "Seed: the page", "objective": "A person sees what the seed says.",
                "criteria": [PAGE]}], requirement_number=1)
    assert not refused, text
    page = str(max(int(t.number) for t in floor.session.board()))
    assert page != api
    return api, page


def _corrected_to(floor: Floor, card: str, *criteria) -> tuple[str, bool]:
    floor.call("look", number=card)
    return floor.call("correct_card", number=card, why="it belongs to the other card",
                      criteria=list(criteria))


def test_a_promised_criterion_leaves_a_card_once_another_card_carries_it(floor):
    api, page = _an_api_card_and_a_page_card(floor)
    before = _body(floor, api)

    text, refused = _corrected_to(floor, api, OWN)
    assert refused and "first write it there" in text and _body(floor, api) == before

    text, refused = _corrected_to(floor, page, PAGE, PROMISED)
    assert not refused, text
    text, refused = _corrected_to(floor, api, OWN)
    assert not refused, text
    assert "the seed holds" not in _body(floor, api) and "the seed holds" in _body(floor, page)

    # and now the page card is the only one that carries it
    before = _body(floor, page)
    text, refused = _corrected_to(floor, page, PAGE)
    assert refused and "the seed holds" in text and _body(floor, page) == before


def test_a_card_closed_without_delivery_carries_nothing(floor):
    from beeverforge.product.board import forget_board

    api, page = _an_api_card_and_a_page_card(floor)
    text, refused = _corrected_to(floor, page, PAGE, PROMISED)
    assert not refused, text
    floor.session.desk().module()._tracker().close_ticket(page, "not needed", delivered=False)
    forget_board()
    before = _body(floor, api)

    text, refused = _corrected_to(floor, api, OWN)

    assert refused and "ask_person" in text and _body(floor, api) == before


def test_a_delivered_card_still_carries_the_criterion(floor):
    from beeverforge.product.board import forget_board

    api, page = _an_api_card_and_a_page_card(floor)
    text, refused = _corrected_to(floor, page, PAGE, PROMISED)
    assert not refused, text
    floor.session.desk().module()._tracker().close_ticket(page, "shipped", delivered=True)
    forget_board()

    text, refused = _corrected_to(floor, api, OWN)

    assert not refused, text
    assert "the seed holds" not in _body(floor, api)


def test_nothing_moves_while_the_board_cannot_be_read(floor, monkeypatch):
    from beeverforge.product.module import ProductModule

    api, page = _an_api_card_and_a_page_card(floor)
    text, refused = _corrected_to(floor, page, PAGE, PROMISED)
    assert not refused, text
    before = _body(floor, api)
    floor.call("look", number=api)

    with monkeypatch.context() as down:
        down.setattr(ProductModule, "_read_board", lambda self, **_k: ([], "the board is down"))
        text, refused = floor.call("correct_card", number=api, why="x", criteria=[OWN])

    assert refused and "could not be read" in text and _body(floor, api) == before
