"""A realignment posts only the questions the card does not already carry (PBI 76552).

THE DEFECT. Every realignment of a card posted "What I could not determine:" with the same five
questions as the comment before it. A question already written on the card, in an earlier comment
or in its open-questions section, and still open, is said as "N earlier questions are still open,
above" and not listed again; the questions that are new are the only ones listed.
"""

from __future__ import annotations

import json

from beeverforge.adapters.tracker.base import TicketComment
from tests.test_card_maintenance import ADMIN, _card_body
from tests.test_card_maintenance import world as world  # noqa: F401 — the fixture, reused


class _Thread(list):
    """The tracker's comments as the port reads them: the fake's list, callable."""

    def __call__(self, ref, *, limit=0):
        return [TicketComment(author="Nina", body=b) for r, b in self if r == ref]


def _realign(world, number, questions):
    world.tracker.comments = world.tracker.comments if callable(
        world.tracker.comments) else _Thread(world.tracker.comments)
    mod, _ = world(json.dumps({"criteria": ["o aviso diz o que fazer"], "out_of_scope": [],
                               "questions": questions}))
    assert mod.align_card(number, requirement=6, actor=ADMIN).ok
    return world.tracker.comments[-1][1]


def _card(world, number=701):
    world.board._add(number, "Frente", _card_body(objective="x", cites=4, criteria=["y"]))


def test_a_question_already_asked_is_not_posted_again(world):
    _card(world)

    first = _realign(world, 701, ["Quem assina o aviso?", "Qual o prazo?", "Há limite de itens?"])
    second = _realign(world, 701, ["Quem assina o aviso?", "Qual o prazo?", "Há limite de itens?"])

    assert "Quem assina o aviso?" in first and "What I could not determine" in first
    assert "Quem assina" not in second and "What I could not determine" not in second
    assert "3 earlier questions are still open, above" in second


def test_three_realignments_list_each_question_once_and_count_what_remains(world):
    _card(world)

    first = _realign(world, 701, ["Quem assina o aviso?", "Qual o prazo?", "Há limite de itens?"])
    # one answered, one new; the others come back worded a little differently
    second = _realign(world, 701, ["  quem assina o aviso  ", "Qual o prazo?!",
                                   "O aviso vai por e-mail?"])
    third = _realign(world, 701, ["Quem assina o aviso?", "O aviso vai por e-mail?"])

    assert first.count("- ") == 3
    assert second.count("- ") == 1 and "O aviso vai por e-mail?" in second
    assert "2 earlier questions are still open, above" in second
    assert "- " not in third and "2 earlier questions are still open, above" in third


def test_a_question_in_the_cards_open_questions_section_is_not_posted_again(world):
    body = _card_body(objective="x", cites=4, criteria=["y"]) + (
        "\n## Open questions\n\n- Quem assina o aviso?\n")
    world.board._add(702, "Frente", body)

    note = _realign(world, 702, ["Quem assina o aviso?", "Qual o prazo?"])

    assert "Quem assina" not in note and "- Qual o prazo?" in note
    assert "1 earlier question is still open, above" in note


def test_a_card_with_no_earlier_questions_lists_them_all(world):
    _card(world)

    note = _realign(world, 701, ["Quem assina o aviso?"])

    assert "- Quem assina o aviso?" in note and "still open" not in note


def test_a_thread_that_cannot_be_read_still_gets_its_note_with_every_question(world):
    _card(world)

    def unreadable(ref, *, limit=0):
        raise RuntimeError("the forge would not list the comments")

    class _Broken(_Thread):
        __call__ = unreadable

    world.tracker.comments = _Broken()
    mod, _ = world(json.dumps({"criteria": ["o aviso diz o que fazer"], "out_of_scope": [],
                               "questions": ["Quem assina o aviso?"]}))

    assert mod.align_card(701, requirement=6, actor=ADMIN).ok

    assert "- Quem assina o aviso?" in world.tracker.comments[-1][1]


def test_a_question_only_quoted_in_an_earlier_comment_is_still_asked(world):
    _card(world)
    world.tracker.comments = _Thread([("#701", "> Qual o prazo?\n\nO prazo é de cinco dias.")])

    note = _realign(world, 701, ["Qual o prazo?"])

    assert "- Qual o prazo?" in note and "still open" not in note
