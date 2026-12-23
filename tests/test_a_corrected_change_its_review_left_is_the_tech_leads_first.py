"""Where the factory corrected a change and the new review does not let it in, and the project's Tech
Lead is a session, the session looks at that merge before any person (#1294, #1303): the gate, the
card and the operators say so, and say that it is theirs once the session gives it up. What the
project's own rule leaves to its people is theirs at once.

The harness is `test_a_corrected_change_goes_in_when_a_new_review_approves_it`'s, on the real
`JobWorkflow` in a time-skipping engine."""
# ruff: noqa: F811 — fixtures, imported by name
from __future__ import annotations

import asyncio

import pytest
import test_a_corrected_change_goes_in_when_a_new_review_approves_it as corrected
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from test_a_corrected_change_goes_in_when_a_new_review_approves_it import (  # noqa: F401
    _a_red_build_the_factory_repairs,
)
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh  # noqa: F401
from test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once import (  # noqa: F401
    _ours,
    env,
)
from test_the_watch_merges_the_commit_that_was_read import (  # noqa: F401
    _a_green_card_the_factory_merges,
    _commits,
    _looks_go_on,
    _note,
    _notices,
    _when,
)

from beeverforge.contracts.run import LeftToAPerson, MergeHold
from beeverforge.review import left as what_is_left
from beeverforge.runtime.temporal.vocabulary import GIVES_UP
from beeverforge.runtime.temporal.workflow import JobWorkflow
from beeverforge.techlead.voice import NARRATION

pytestmark = pytest.mark.owns_its_engine

A_TEST = LeftToAPerson(why="pass-tests", what=["tests/test_rates.py"])
_WOKEN: list[str] = []


@activity.defn(name="wake_tech_lead")
async def mock_wake(project: str) -> str:
    _WOKEN.append(project)
    return ""


def _worker(env: WorkflowEnvironment):
    return corrected._worker(env, [*(m for m in corrected.MOCKS if getattr(
        m, "__temporal_activity_definition").name != "wake_tech_lead"), mock_wake])


def _says(key: str, language: str, left) -> str:
    return NARRATION[key][language].format(why=what_is_left.said(left, language))


async def _has_it(h) -> bool:
    return bool((await after._gate(h) or {}).get("acting")) and bool(_WOKEN)


@pytest.mark.parametrize("language", ["en", "pt-BR"])
async def test_the_session_looks_first_and_the_gate_says_whose_it_is_at_each_moment(
        env: WorkflowEnvironment, language):
    _WOKEN.clear()
    corrected._ANSWERS[:] = [{"left_to_a_person": [A_TEST]}]
    corrected._HOLD.append(asyncio.Event())
    async with _worker(env):
        h = await after._start_with(env, language=language, lead_is_a_session=True)
        await corrected._begins("the new review", corrected._BEGAN)
        assert NARRATION["gate.corrected.reading.lead"][language] in await _note(h)
        corrected._HOLD[0].set()
        for _ in range(200):
            if await _has_it(h):
                break
            await env.sleep(30)

        gate = await after._gate(h)
        assert gate["lead"] == "has_it" and _notices() == [] and after._TOLD == []
        [said] = head._SAID
        assert said.left == [A_TEST] and said.lead_next and not said.merges
        # N (0b19ad2): what the new reading LEFT is the reason, never the pass's ("…pushed to it
        # after that review, or may have"), which this reading does not speak of
        assert said.after_a_pass == ""
        assert _says("gate.corrected.lead", language, [A_TEST]) in gate["note"]

        await h.signal(JobWorkflow.the_lead_says, args=[GIVES_UP, gate["lead_since"], "I tried."])
        await _when(env, lambda: _notices() and after._TOLD)
        await _looks_go_on(env)
        gate = await after._gate(h)
        assert gate["lead"] == "gave_up" and gate["lead_tried"] == "I tried."
        assert _says("gate.corrected.yours", language, [A_TEST]) in gate["note"]
        assert len(after._TOLD) == 1 and _commits() == []
        await h.terminate("done")


async def test_what_the_projects_own_rule_leaves_to_its_people_is_theirs_at_once(
        env: WorkflowEnvironment):
    _WOKEN.clear()
    by_hand = [LeftToAPerson(why="by-hand", what=["2"])]
    corrected._ANSWERS[:] = [{"left_to_a_person": by_hand,
                              "held_by": MergeHold(kind="by-hand", what=["2"])}]
    async with _worker(env):
        h = await after._start_with(env, lead_is_a_session=True)
        await _when(env, lambda: _notices() and after._TOLD)
        await _looks_go_on(env)
        [said] = head._SAID
        assert said.left == by_hand and not said.lead_next and _WOKEN == []
        gate = await after._gate(h)
        assert gate["lead"] == "theirs" and _says("gate.corrected.yours", "en", by_hand) in gate["note"]
        await h.terminate("done")
