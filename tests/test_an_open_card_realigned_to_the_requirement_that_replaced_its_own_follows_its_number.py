"""A card realigned to the requirement that replaced its own carries the new number in its title
(#996).

THE DEFECT. A card titled "REQ-0004: Reassign a request" was realigned to REQ-0009, which replaced
REQ-0004, and kept its title: the PO then asked the person, in a comment, whether the title should
cite REQ-0009. The realignment knows the answer, so it renames the card and says so once.

What these tests pin: an open card's title follows the new requirement and the comment says it in
one sentence; a closed card keeps its title; a title with no such prefix is left as it is.
"""

from __future__ import annotations

from tests.test_card_maintenance import ADMIN, _card_body
from tests.test_card_maintenance import world as world  # noqa: F401 — the fixture, reused

ANSWER = '{"criteria": ["todo aviso diz o que fazer a seguir"], "out_of_scope": [], "questions": []}'
REASSIGN = "Reassign a Submitted/Triage request to another EA with justification"


def _card(world, number, title, *, state="open"):
    world.board._add(number, title, _card_body(objective="x", cites=4, criteria=["y"]),
                     state=state)


def test_an_open_card_takes_the_number_of_the_requirement_it_is_realigned_to(world):
    _card(world, 701, f"REQ-0004: {REASSIGN}")
    mod, _ = world(ANSWER)

    assert mod.align_card(701, requirement=6, actor=ADMIN).ok

    assert world.tracker.titles == [("#701", f"REQ-0006: {REASSIGN}")]


def test_the_comment_says_the_title_changed_once_and_asks_nothing(world):
    _card(world, 701, f"REQ-0004: {REASSIGN}")
    mod, _ = world(ANSWER)

    mod.align_card(701, requirement=6, actor=ADMIN)

    [(_, note)] = world.tracker.comments
    assert note.count("REQ-0004") == 1 and "REQ-0006" in note.split("REQ-0004")[1], note
    assert "?" not in note, note


def test_a_closed_card_keeps_its_title(world):
    _card(world, 701, f"REQ-0004: {REASSIGN}", state="closed")
    mod, _ = world(ANSWER)

    mod.align_card(701, requirement=6, actor=ADMIN)

    assert world.tracker.titles == []
    assert "REQ-0004" not in "".join(n for _, n in world.tracker.comments)


def test_a_title_without_a_requirement_prefix_is_left_as_it_is(world):
    _card(world, 701, REASSIGN)
    mod, _ = world(ANSWER)

    mod.align_card(701, requirement=6, actor=ADMIN)

    assert world.tracker.titles == []
    [(_, note)] = world.tracker.comments
    assert "REQ-0004" not in note


def test_a_card_already_on_the_new_number_is_not_renamed_and_the_note_says_nothing_of_it(world):
    _card(world, 701, f"REQ-0006: {REASSIGN}")
    mod, _ = world(ANSWER)

    mod.align_card(701, requirement=6, actor=ADMIN)

    assert world.tracker.titles == []
    [(_, note)] = world.tracker.comments
    assert "REQ-0006" not in note and "title" not in note, note


def test_a_title_the_tracker_refuses_to_change_is_not_said_to_have_changed(world):
    _card(world, 701, f"REQ-0004: {REASSIGN}")
    mod, _ = world(ANSWER, breaks="rename")

    assert mod.align_card(701, requirement=6, actor=ADMIN).ok

    assert world.tracker.titles == []
    [(_, note)] = world.tracker.comments
    assert "REQ-0004" not in note and "REQ-0006" not in note, note


def test_the_note_says_the_change_in_the_persons_language():
    from beeverforge.product.voice import align_note

    note = align_note(requirement=6, language="pt-BR", retitled=("REQ-0004", "REQ-0006"))

    assert "Troquei no título REQ-0004 por REQ-0006" in note, note


def test_a_title_citing_the_number_unpadded_is_not_renamed_nor_announced(world):
    _card(world, 701, f"REQ-6: {REASSIGN}")
    mod, _ = world(ANSWER)

    mod.align_card(701, requirement=6, actor=ADMIN)

    assert world.tracker.titles == []
    [(_, note)] = world.tracker.comments
    assert "REQ-6" not in note and "title" not in note, note
