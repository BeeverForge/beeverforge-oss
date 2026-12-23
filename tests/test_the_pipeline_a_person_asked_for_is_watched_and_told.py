"""The project's pipeline a person asked to run for a card's tests is asked for once, watched, and
what it came to is told on the card and where it was asked — on a real engine
(`runtime/temporal/card_tests.py`). What the evidence says is held in
`test_the_evidence_that_a_cards_tests_pass_is_given_with_its_run.py`.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from datetime import timedelta

import pytest

from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    _tracker,
    deployment,
)
from tests.test_the_evidence_that_a_cards_tests_pass_is_given_with_its_run import (  # noqa: F401
    REVOKED,
    Forge,
    _run,
    given,
)

pytestmark = pytest.mark.owns_its_engine


async def test_the_run_asked_for_is_watched_and_told_once_on_the_card_and_where_it_was_asked(
        deployment, given, monkeypatch):
    from temporalio.client import WorkflowExecutionStatus
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    from beeverforge.product import door
    from beeverforge.runtime import test_evidence
    from beeverforge.runtime.temporal import TASK_QUEUE, card_tests
    from beeverforge.runtime.temporal.io import CardTestsRun

    heard: list[tuple[str, str]] = []
    monkeypatch.setattr(door, "announce_now", lambda project, *, id, conversation, text, **_k:
                        heard.append((conversation, text)) or True)
    old, going = {"id": "77", "status": "completed"}, {"id": "78", "status": "in_progress"}
    forge = Forge({"78": _run("78", branch="main", tests=[
        ("tests.test_revocation.test_a_live_connection_is_cut", "passed")])},
        latest=[old, old, going, going, {"id": "78", "status": "completed"}])
    card = given(forge)
    # every look is at the forge of the repository the card's change is in
    of_the_card, asked_of = test_evidence._the_forge, []
    monkeypatch.setattr(test_evidence, "_the_forge", lambda project, card: (
        asked_of.append(card), of_the_card(project, card))[1])
    inp = CardTestsRun(project="acme", card=card, pipeline="checks", branch="main", by=ADMIN,
                       conversation="person:ana", language="en")
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        async with Worker(env.client, task_queue=TASK_QUEUE,
                          workflows=[card_tests.CardTestsWorkflow],
                          activities=card_tests.CARD_TEST_ACTIVITIES):
            assert await card_tests.start(env.client, inp) is True
            assert await card_tests.start(env.client, inp) is False, "two runs for one yes"
            handle = env.client.get_workflow_handle(card_tests.workflow_id("acme", card))
            for _ in range(500):
                if (await handle.describe()).status is not WorkflowExecutionStatus.RUNNING:
                    break
                await env.sleep(timedelta(seconds=20))
            text = await handle.result()
    finally:
        await env.shutdown()
    assert forge.dispatched == [("checks", "main")] and set(asked_of) == {card}
    assert forge.latest == [{"id": "78", "status": "completed"}], "told before the run ended"
    assert f"asked for by {ADMIN} for #{card} ended." in text and "run 78" in text
    assert f"- `{REVOKED}`: passed" in text, text
    assert heard == [("person:ana", text)]
    [note] = [c.body for c in _tracker(deployment).comments(card)]
    assert note.startswith(text)
