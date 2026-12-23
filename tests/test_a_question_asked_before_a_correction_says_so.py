# ruff: noqa: F811,F401
"""A question asked about a card before it was corrected says that it was.

WHAT HAPPENED (the eleventh hard conversation, 2026-12-23). A person decided that reception does not
see a reminder. The start check, reading the card written before that, stopped it with a question
about that very decision; a minute later the Tech Lead put the card right. The question stood as it
was: asked eight times what was missing, the product owner asked for the decision again eight times,
and said in three that the card still showed the reminder to reception.

THE QUESTION IS NOT ENDED FOR IT. Two versions ended it, and each lost one that nobody had answered:
a question that had stopped the card, the Tech Lead's own to somebody else, one of the start check
that is put once (`asks.ask_first`, `once`). Nobody here can tell that a new text answers it."""

import os

import pytest

from beeverforge.product import action_sessions, shared
from beeverforge.product.blockers_said import SAID
from beeverforge.product.key import product_key
from beeverforge.product.module import ProductModule
from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import (
    ADMIN,
    AGREED,
    CHANGE,
    _run_order,
    _the_start_check_is_ready,
    call,
    existing,
    git_bed,
    session,
    world,
)

ASKED = "Should the card say 3, or is that decision withdrawn?"
LISTED = SAID["en"]["asked"]["changed"]
TOLD = action_sessions.TEXT_CHANGED


def _asked(world, ref: str, *, marker: str = "m1", group: str = action_sessions.GATE,
           trigger: str = "refinement", to: str = ADMIN, question: str = ASKED) -> str:
    card = ProductModule(world.project, via="api")._tracker().get_ticket(ref)
    return action_sessions.open_session(
        world.project, ticket=card, to_person=[question], trigger=trigger, group=group,
        requester=to, marker=marker)


def _open(world) -> list[str]:
    return sorted(i.about["card"] for i in shared.listed(product_key(world.project))
                  if i.kind == shared.KIND_ACTION and not i.about.get("settled_at"))


def _corrects(ref, **parts):
    def plan(_turn, call):
        call("look", do="card", number=ref)
        said, refused = call("correct_card", card=ref, **parts)
        assert not refused, said
        return "Done."
    return plan


def _calls(world, tool: str, **given) -> str:
    world.session.wrote("what is missing?")
    return world.session.call(world.session.desk(turn=f"o{len(str(given))}"), tool, **given)[0]


def _line_of(text: str, ref: str) -> str:
    [line] = [x for x in text.splitlines() if f"(#{ref})" in x and "waits for an answer" in x]
    return line


def test_whoever_reads_the_question_hears_that_the_card_was_corrected_since(world):
    one, other = existing(world, queued=False)
    _asked(world, one)
    _asked(world, other)
    before = _calls(world, "overview")
    assert ASKED in before and LISTED not in before and TOLD not in before

    _run_order(world, _corrects(one, objective="Show the last 3 titles.", criteria=[
        {"must": "3 suggestions are shown", "proof": "test"}]), order=CHANGE)

    listed = _calls(world, "overview")
    assert f"{LISTED} {ASKED}" in _line_of(listed, one), listed
    assert LISTED not in _line_of(listed, other), "said of a card that nobody corrected"


def test_in_its_own_conversation_and_at_the_queue_it_says_so_too(world):
    from beeverforge.roles import open_questions

    [ref] = existing(world, queued=False, n=1)
    thread = _asked(world, ref)
    desk = world.session.desk(turn="q1", conversation=thread)
    assert TOLD not in open_questions.held_by_a_question(desk, ref)
    _run_order(world, _corrects(ref, objective="Show the last 3 titles."), order=CHANGE)
    held = open_questions.held_by_a_question(desk, ref)
    assert f"{TOLD} {ASKED}" in held, held
    [mine] = [x for x in open_questions._asked_by_the_techlead(desk)]
    assert f"{TOLD} {ASKED}" in mine.asked and mine.about == (thread, ASKED), mine


@pytest.mark.parametrize("group,trigger", [
    (action_sessions.GATE, "refinement"), (action_sessions.GATE, "techlead"),
    (action_sessions.GATE, action_sessions.AT_THE_MERGE), (action_sessions.NOW, "material")])
def test_no_question_ends_without_an_answer_and_it_goes_on_holding_the_card(world, group, trigger):
    [ref] = existing(world, queued=False, n=1)
    _asked(world, ref, group=group, trigger=trigger, to="bruno")
    _run_order(world, _corrects(ref, objective="Show the last 3 titles."), order=CHANGE)
    assert _open(world) == [ref]
    said, refused = world.session.call(world.session.desk(turn="s"), "start_work", cards=[ref])
    assert refused and "waits for the answer" in said, said


def test_a_correction_that_changes_nothing_says_nothing(world):
    [ref] = existing(world, queued=False, n=1)
    _asked(world, ref)
    _run_order(world, _corrects(ref, objective="Show the last 5 titles."), order=CHANGE)
    assert LISTED not in _calls(world, "overview")


def _older(world, ref: str) -> None:
    path = action_sessions._corrected(world.project, ref)
    os.utime(path, (path.stat().st_mtime - action_sessions.LATELY - 5,) * 2)


def test_a_question_asked_of_the_new_text_does_not_say_it(world):
    [ref] = existing(world, queued=False, n=1)
    _asked(world, ref)
    _run_order(world, _corrects(ref, objective="Show the last 3 titles."), order=CHANGE)
    assert LISTED in _calls(world, "overview")
    _older(world, ref)
    _asked(world, ref, marker="m2")
    assert _open(world) == [ref] and LISTED not in _calls(world, "overview")


@pytest.mark.parametrize("trigger,says", [("refinement", True), ("techlead", False)])
def test_one_that_a_check_was_thinking_of_while_the_card_was_corrected_says_it(
        world, trigger, says):
    """The start check read the old text, the card was put right, and only then was the question
    asked. The Tech Lead's own question comes after what it wrote, and says nothing."""
    [ref] = existing(world, queued=False, n=1)
    _run_order(world, _corrects(ref, objective="Show the last 3 titles."), order=CHANGE)
    _asked(world, ref, trigger=trigger)
    assert (LISTED in _calls(world, "overview")) is says


def test_a_long_question_says_it_wherever_its_end_is_cut(world):
    from beeverforge.actions.base import PRODUCT, Actor
    from beeverforge.product import blockers, blockers_told
    from beeverforge.roles import open_questions

    [ref] = existing(world, queued=False, n=1)
    thread = _asked(world, ref, question="What the start check found, part by part. " * 14)
    _run_order(world, _corrects(ref, objective="Show the last 3 titles."), order=CHANGE)

    [mine] = open_questions._asked_by_the_techlead(world.session.desk(turn="q1",
                                                                     conversation=thread))
    assert TOLD in mine.line() and mine.line().count("…") == 1, mine.line()
    found = blockers.now(world.project, language="en", repositories={}, by=Actor(
        id=ADMIN, via="panel", scopes=frozenset({PRODUCT})))
    [item] = [x for x in found.items if x.source == "asked"]
    assert blockers_told._short(item.why).startswith(LISTED), item.why


def test_a_register_that_cannot_be_read_leaves_the_card_corrected(world, monkeypatch, caplog):
    [ref] = existing(world, queued=False, n=1)
    monkeypatch.setattr(action_sessions.shared, "update_action",
                        lambda *_a, **_k: (_ for _ in ()).throw(OSError("no room")))
    _asked(world, ref)
    _run_order(world, _corrects(ref, objective="Show the last 3 titles."), order=CHANGE)
    card = ProductModule(world.project, via="api")._tracker().get_ticket(ref)
    assert "Show the last 3 titles." in str(getattr(card, "raw", "") or card.body)
    assert "NEEDS_ACTION_NOT_MARKED" in caplog.text
