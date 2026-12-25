# ruff: noqa: F811,F401
"""person.md V1 (seventh demanding-person run, d85dfe5): a person who may queue changed "5
suggestions" to 3 for TWO CARDS ALREADY IN THE QUEUE. The hand-over was by requirement, and the
Tech Lead's step could only write NEW cards: it changed nothing, left no note on the cards, and the
news told the person nothing would be built with the 5. The two cards stayed queued saying 5.

Now the step acts on EACH card the requirement has (`product/existing_cards.py`), with a receipt per
card, and the news says what the receipts say:
  - queued, nobody started: corrected, text and criteria, through the card's own door
  - cannot be corrected: taken OUT of the queue, said on the card and in the receipt
  - being built: said on the card and in the receipt, the change follows as its own card
and a person who may not change it hears the action's refusal: the role says it, in its words.

The first case runs the REAL `TechLeadCardsWorkflow` and its real activity on Temporal's test server.
Nothing here reads what a person wrote.
"""
import asyncio
import uuid

import pytest
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.product.module import ProductModule
from beeverforge.roles import news
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import TechLeadCardsInput
from beeverforge.runtime.temporal.workflow import TechLeadCardsWorkflow
from tests.a_product_session import OUTSIDER
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    ADMIN,
    AGREED,
    ORDER,
    ROOM,
    _run_order,
    _the_start_check_is_ready,
    call,
    card,
    git_bed,
    hand,
    handed,
    session,
    world,
    writes,
)

CHANGE = {**ORDER, "fault": False, "requirement": AGREED, "card": "", "said": "3, not 5",
          "found": "REQ-0001 now says 3 suggestions"}
OLD = "## Source\n\nREQ-0001\n\n## Objective\n\nShow the last 5 titles.\n\n" \
      "## Acceptance criteria\n\n- [ ] 5 suggestions are shown\n"


def existing(world, *, queued: bool = True, n: int = 2) -> list[str]:
    refs = []
    for i in range(n):
        made = ProductModule(world.project, via="api").file_ticket(
            title=f"Suggest titles {i}", described="x", reported_by=ADMIN, card=OLD)
        refs.append(str(made.ref).lstrip("#"))
    if queued:
        world.session.wrote("queue them")
        _, refused = call(world, world.session.desk(turn="q"), "start_work", cards=refs)
        assert not refused
    return refs


def column_of(world, ref):
    from beeverforge.product.board import forget_board

    forget_board()
    return next(t.column for t in world.session.board() if str(t.number) == ref)


def body_of(world, ref):
    return next(t.body for t in world.session.board() if str(t.number) == ref)


def notes_on(world, ref) -> str:
    got = ProductModule(world.project, via="api")._tracker().comments(ref) or []
    return "\n".join(str(getattr(c, "body", "")) for c in got)


@pytest.fixture
def facts(monkeypatch):
    """What the news is handed (the role's own words are not what is proved)."""
    given = []
    monkeypatch.setattr(news, "write", lambda project, *, conversation, event_id, facts: (
        given.append(f"{facts.asked} {facts.needs}"), "told.")[1])
    return given


def corrects(*refs):
    def plan(_turn, call):
        for ref in refs:
            call("look", do="card", number=ref)
            text, refused = call("correct_card", card=ref, objective="Show the last 3 titles.",
                                 criteria=[{"must": "3 suggestions are shown", "proof": "test"}])
            assert not refused, text
        return "Done."
    return plan


@pytest.mark.owns_its_engine
async def test_two_queued_cards_are_corrected_by_the_real_workflow_with_a_receipt_each(
        world, facts):
    first, second = existing(world)
    assert column_of(world, first) == column_of(world, second) != "Backlog"
    world.lead.plans.append(corrects(first, second))
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        async with Worker(env.client, task_queue="v1", workflows=[TechLeadCardsWorkflow],
                          activities=[activities.techlead_writes_cards],
                          workflow_runner=UnsandboxedWorkflowRunner(), max_cached_workflows=0):
            await asyncio.wait_for(env.client.execute_workflow(
                TechLeadCardsWorkflow.run,
                TechLeadCardsInput(project="acme", order={"id": "o1", "actor": ADMIN, **CHANGE},
                                   conversation=ROOM, room=ROOM, requester=ADMIN, actor=ADMIN,
                                   language="en"),
                id=str(uuid.uuid4()), task_queue="v1"), timeout=120)
    finally:
        await env.shutdown()
    for ref in (first, second):
        assert "last 3 titles" in body_of(world, ref) and "3 suggestions are shown" in body_of(
            world, ref) and "5 suggestions" not in body_of(world, ref)
        assert column_of(world, ref) != "Backlog", "corrected in its place, still queued"
        assert f"Corrected at the request of {ADMIN}." in notes_on(world, ref)
    assert "Receipt: #" + first + " was corrected." in facts[0]
    assert "Receipt: #" + second + " was corrected." in facts[0]
    assert "taken out" not in facts[0]


def test_a_card_that_cannot_be_corrected_is_taken_out_of_the_queue_and_said(world, facts):
    first, second = existing(world)

    def plan(_turn, call):
        call("look", do="card", number=first)
        assert not call("correct_card", card=first, objective="Show the last 3 titles.")[1]
        text, refused = call("not_corrected", card=second, because="it splits the work in a way "
                                                                     "3 suggestions breaks")
        assert not refused, text
        return "Done."

    world.lead.plans.append(plan)
    _run_order(world, order=CHANGE)
    assert column_of(world, first) != "Backlog" and column_of(world, second) == "Backlog"
    assert "Show the last 5 titles" in body_of(world, second), "never claimed corrected"
    assert "taken out of the queue" in notes_on(world, second)
    assert "it splits the work" in notes_on(world, second)
    assert "Receipt: #" + first + " was corrected." in facts[0]
    assert f"#{second} could not be corrected, so it was taken out of the queue" in facts[0]


def test_a_card_being_built_is_said_and_never_called_corrected(world, facts):
    (building,) = existing(world, n=1)
    from beeverforge.adapters.board import build_board

    assert build_board(world.project).set_column(issue=building, issue_url="", name="In progress")

    def plan(_turn, call):
        text, refused = call("not_corrected", card=building, because="the factory is on it")
        assert not refused, text
        return writes(card("Suggest titles: only 3"))(_turn, call)

    world.lead.plans.append(plan)
    _run_order(world, order=CHANGE)
    assert column_of(world, building) == "In progress"
    assert "follows as its own card" in notes_on(world, building)
    assert f"#{building} is being built, so it is not changed" in facts[0]
    assert f"#{building} was corrected" not in facts[0]


def test_a_card_that_cannot_be_taken_out_is_said_to_be_still_queued(world, facts):
    """The person who asked may not queue: the step cannot take it out, and says so — never "out"."""
    (first,) = existing(world, n=1)

    def plan(_turn, call):
        text, refused = call("not_corrected", card=first, because="cannot be corrected")
        assert not refused, text
        return "Done."

    world.lead.plans.append(plan)
    _run_order(world, order={**CHANGE, "actor": OUTSIDER, "by": OUTSIDER})
    assert column_of(world, first) != "Backlog"
    assert f"#{first} could NOT be taken out of the queue" in facts[0]
    assert "taken out of the queue:" not in facts[0]


def test_a_card_of_another_requirement_is_not_the_steps_to_change(world, facts):
    (mine,) = existing(world, n=1)
    other = ProductModule(world.project, via="api").file_ticket(
        title="Other", described="x", reported_by=ADMIN,
        card=OLD.replace("REQ-0001", "REQ-0002"))
    ref = str(other.ref).lstrip("#")
    world.session.wrote("queue it")
    assert not call(world, world.session.desk(turn="q2"), "start_work", cards=[ref])[1]
    answers = []

    def plan(_turn, call):
        answers.append(call("correct_card", card=ref, objective="x"))
        answers.append(call("not_corrected", card=ref, because="x"))
        return writes(card("Suggest titles: only 3"))(_turn, call)

    world.lead.plans.append(plan)
    _run_order(world, order=CHANGE)
    assert all(refused for _text, refused in answers)
    assert all("is not an open card" in text for text, _refused in answers)
    assert "last 5" in body_of(world, ref) and column_of(world, ref) != "Backlog"


def test_the_handed_correction_refuses_a_repository_the_product_does_not_declare(world, facts):
    (ref,) = existing(world, n=1)
    answers = []

    def plan(_turn, call):
        call("look", do="card", number=ref)
        answers.append(call("correct_card", card=ref, repository="acme/elsewhere"))
        return writes(card("Suggest titles: only 3"))(_turn, call)

    world.lead.plans.append(plan)
    _run_order(world, order=CHANGE)
    [(text, refused)] = answers
    assert refused and "acme/elsewhere" in text, text
    assert "last 5" in body_of(world, ref)


def test_the_turn_is_told_which_cards_exist_and_where_they_stand(world, facts):
    first, second = existing(world)
    world.lead.plans.append(writes(card("Suggest titles: only 3")))
    _run_order(world, order=CHANGE)
    message = world.lead.runs[0].message
    assert f"#{first} [in the queue]" in message and f"#{second} [in the queue]" in message
    assert {"correct_card", "not_corrected"} <= set(world.lead.runs[0].tools)


def test_the_hand_over_answers_truly_what_will_be_done_to_each_existing_card(handed):
    first, second = existing(handed)
    desk, text, refused = hand(handed, "3, not 5", requirement_number=AGREED)
    assert not refused, text
    assert f"#{first} [in the queue]" in text and f"#{second} [in the queue]" in text
    assert "still say what they said" in text and "corrected, or, when it cannot be" in text


def test_a_person_who_may_not_is_refused_in_so_many_words_and_told_in_their_language(handed):
    existing(handed)
    handed.session.wrote("3, not 5", person=OUTSIDER)
    desk = handed.session.desk(turn="no", person=OUTSIDER)
    text, refused = call(handed, desk, "hand_to_the_tech_lead", what_they_said="3, not 5",
                         requirement_number=AGREED)
    assert refused and "NO PERMISSION" in text
    from beeverforge.roles import door_says
    from beeverforge.roles.tool import Act

    act = Act("refused", "", False, why=text)
    assert "Sem permissão" in door_says.did(act, "pt-BR")
    assert not handed.orders


def test_what_is_looked_at_says_plainly_that_this_person_may_not(handed):
    from beeverforge.roles import product_tools

    handed.session.wrote("hi", person=OUTSIDER)
    said = product_tools.overview(handed.session.desk(turn="ov", person=OUTSIDER))
    assert "NOT allowed to change what the product promises" in said
    handed.session.wrote("hi")
    assert "NOT allowed" not in product_tools.overview(handed.session.desk(turn="ov2"))
