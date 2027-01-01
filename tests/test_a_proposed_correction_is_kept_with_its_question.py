"""A proposed correction of a card is kept with its question, so that a plain yes writes that wording
on the card and not the word "yes".

The real registry of conversations, the real card writer and the real open questions; the tracker,
the model and the product module stand in.
"""
# ruff: noqa: F811 — `world` and `module` are fixtures, imported by name

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from beeverforge.contracts.project import ADJUST_INSTRUCTION_CHARS
from beeverforge.product import action_sessions as sessions
from beeverforge.product import shared
from beeverforge.product.key import product_key
from beeverforge.product.voice import tl_answer_said
from beeverforge.roles import open_questions
from tests.test_a_needs_action_is_a_conversation import ANA, _lines, module, world  # noqa: F401

WORDING = "Each line is taxed at the rate the rates document gives its region."


def _of_length(n: int) -> str:
    return ("word " * n)[:n - 1] + "."


def _open(world, proposed: str) -> str:
    return sessions.open_session(world.project, ticket=world.ticket, to_person=["Which rates?"],
                                 group="gate", requester="mara", proposed=proposed)


def _say_yes(world, module, thread: str, text: str = "yes"):
    return sessions.give_answer(world.project, module, {"thread": thread, "text": text}, by=ANA)


def test_a_plain_yes_writes_the_proposed_wording_on_the_card(world, module):
    thread = _open(world, WORDING)

    assert shared.get(product_key(world.project), thread).about["proposed"] == WORDING
    assert _say_yes(world, module, thread).ok
    assert WORDING in world.tracker.bodies[-1]


def test_a_long_proposed_wording_is_written_whole(world, module):
    wording = _of_length(1500)
    thread = _open(world, wording)

    assert _say_yes(world, module, thread).ok
    assert wording in world.tracker.bodies[-1]


@pytest.mark.parametrize("said", ["yes", "sim", ""])
@pytest.mark.parametrize("past", [1, 2 * ADJUST_INSTRUCTION_CHARS])
def test_a_wording_past_the_bound_of_a_next_run_is_refused_and_nothing_is_written(
        world, module, said, past):
    thread = _open(world, _of_length(ADJUST_INSTRUCTION_CHARS + past))

    given = _say_yes(world, module, thread, said)

    assert not given.ok
    assert str(ADJUST_INSTRUCTION_CHARS) in given.detail
    assert world.tracker.bodies == [] and module.calls == []
    assert sessions.is_open(world.project, thread)


def test_a_wording_past_the_bound_is_refused_when_the_character_after_the_bound_is_a_space(
        world, module):
    """The registry's copy then ends in that space, and tidied it is exactly the bound."""
    thread = _open(world, "a" * ADJUST_INSTRUCTION_CHARS + " and the rest of it.")

    given = _say_yes(world, module, thread)

    assert not given.ok
    assert world.tracker.bodies == [] and module.calls == []
    assert sessions.is_open(world.project, thread)


@pytest.mark.parametrize("language, other", [("en", "pt-BR"), ("pt-BR", "en")])
def test_the_refusal_of_a_longer_wording_is_said_in_the_projects_language(
        world, module, language, other):
    world.project.__dict__["language"] = language
    thread = _open(world, _of_length(ADJUST_INSTRUCTION_CHARS + 1))

    given = _say_yes(world, module, thread)

    bound = str(ADJUST_INSTRUCTION_CHARS)
    assert given.detail == tl_answer_said("proposal_too_long", language=language, limit=bound)
    assert given.detail != tl_answer_said("proposal_too_long", language=other, limit=bound)


def _shown_in(world, thread: str) -> str:
    return json.dumps(_lines(world, thread), ensure_ascii=False, default=str)


def test_a_wording_longer_than_the_conversation_shows_ends_in_a_mark(world):
    wording = _of_length(1500)
    shown = _shown_in(world, _open(world, wording))

    assert wording not in shown
    assert wording[:sessions.MAX_ANSWER * 2].rstrip() + "…" in shown


def test_a_wording_the_conversation_shows_whole_carries_no_mark(world):
    wording = _of_length(1000)
    shown = _shown_in(world, _open(world, wording))

    assert wording in shown and wording + "…" not in shown


def test_the_registry_keeps_no_more_of_a_longer_wording_than_refuses_it(world):
    thread = _open(world, _of_length(3 * ADJUST_INSTRUCTION_CHARS))

    kept = shared.get(product_key(world.project), thread).about["proposed"]

    assert len(kept) == ADJUST_INSTRUCTION_CHARS + 1


def test_a_wording_at_the_bound_of_a_next_run_is_written_whole(world, module):
    wording = _of_length(ADJUST_INSTRUCTION_CHARS)
    thread = _open(world, wording)

    assert _say_yes(world, module, thread).ok
    assert wording in world.tracker.bodies[-1]


def test_an_entry_kept_without_a_proposed_wording_still_loads_and_takes_an_answer(world, module):
    thread = _open(world, "")
    path = shared._file(product_key(world.project))
    assert "proposed" not in json.loads(path.read_text(encoding="utf-8"))["shared"][thread]["about"]

    assert shared.get(product_key(world.project), thread).about["card"]
    assert _say_yes(world, module, thread, "Use the rates of 2025.").ok
    assert "Use the rates of 2025." in world.tracker.bodies[-1]


def test_the_open_questions_of_the_person_asked_carry_the_proposed_wording(world):
    thread = _open(world, WORDING)
    desk = SimpleNamespace(project=world.project, person=ANA, conversation=thread)

    [question] = open_questions._techlead(desk)

    assert WORDING in question.line()


def test_a_long_question_does_not_take_the_wording_from_what_the_role_is_told(world):
    thread = sessions.open_session(
        world.project, ticket=world.ticket, to_person=["Which rates? " + "It matters. " * 60],
        group="gate", requester="mara", proposed=WORDING)
    desk = SimpleNamespace(project=world.project, person=ANA, conversation=thread)

    [question] = open_questions._techlead(desk)

    assert WORDING in question.line()


def test_a_longer_wording_is_told_to_the_role_as_a_beginning_and_said_to_be_one(world):
    wording = _of_length(1500)
    desk = SimpleNamespace(project=world.project, person=ANA, conversation=_open(world, wording))

    [question] = open_questions._techlead(desk)

    told = question.line()
    assert wording not in told and wording[:open_questions.SHOWN].rstrip() + "…" in told
    assert "begins" in told
