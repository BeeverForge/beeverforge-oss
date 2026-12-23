"""The passes the factory sends by itself at a merge (the Tech Lead's for an unmet criterion, the
conflict's) are counted apart from the ones a person may ask for: the person keeps all of theirs.

Observed: two corrections by the Tech Lead used the project's two passes, and the person who then
tried the change found "send it back" refused. What is held: the gate says the person's count only
(`adjusts_left`) and says apart what the factory made (`factory_passes`); every pass has its own
attempt number; a job that began under the old count keeps it for its whole life, and its history
replays.

Runs the REAL `JobWorkflow` on Temporal's time-skipping test server.
"""
# ruff: noqa: F811 — the engine and the world are fixtures, imported by name

from __future__ import annotations

import pytest
import test_the_tech_lead_sends_one_pass_before_a_person_is_asked as tl
from gate_answers import answer_merge_gate
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer
from test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself import (  # noqa: F401
    _hours,
    _until,
    world,
)
from test_the_tech_lead_sends_one_pass_before_a_person_is_asked import gate  # noqa: F401

from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def test_the_person_keeps_both_of_theirs_after_the_factorys_two(env):
    tl.G.after = tl._review()          # still unmet after the Tech Lead's two
    async with tl._worker(env):
        h = await tl._start(env)
        gate = await tl._the_gate(h)
        assert (gate["adjusts_left"], gate["factory_passes"]) == (2, 2)
        for n, words in enumerate(["first words", "second words"], start=1):
            await answer_merge_gate(h, "adjust", words, "ana")
            await _until(lambda n=n: len(tl.G.asked) == 2 + n, "the person's pass")
            gate = await tl._the_gate(h)
            assert gate["adjusts_left"] == 2 - n and gate["factory_passes"] == 2
        assert "a person decides now" in gate["note"] and "made 2 corrections" in gate["note"]
        await answer_merge_gate(h, "adjust", "a third", "ana")        # past the person's two
        await _hours(env, 1)
        await h.terminate()
    assert [a.by for a in tl.G.asked] == [wf.THE_TECH_LEAD] * 2 + ["ana"] * 2
    assert len({a.attempt for a in tl.G.asked}) == 4, "two passes shared an attempt number"


async def test_one_pass_for_the_person_does_not_shorten_the_factorys_two(env):
    tl.G.after = tl._review()
    async with tl._worker(env):
        h = await tl._start(env, adjust_passes=1)
        gate = await tl._the_gate(h)
        await h.terminate()
    assert len(tl.G.asked) == 2 and (gate["adjusts_left"], gate["factory_passes"]) == (1, 2)


async def test_a_job_under_the_old_count_sends_one_pass_where_the_person_has_one(env, monkeypatch):
    from temporalio import workflow as tw

    tl.G.after = tl._review()
    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False
                  if name == wf._THE_FACTORYS_PASSES_ARE_APART else real(name))
        async with tl._worker(env):
            h = await tl._start(env, adjust_passes=1)
            gate = await tl._the_gate(h)
            await _hours(env, 1)
            await h.terminate()
    assert len(tl.G.asked) == 1, "a job under the old count was sent a second pass"
    assert gate["acting"]["tries"] == 1, "a second pass was tried and refused"


async def test_a_pass_that_pushed_nothing_is_given_back_to_the_person(env):
    tl.G.first, tl.G.after = tl._run(tl._review("passed")), tl._review("passed")
    tl.G.not_pushed = "somebody set it to merge by itself, so nothing was pushed."
    async with tl._worker(env):
        h = await tl._start(env)
        await tl._the_gate(h)
        await answer_merge_gate(h, "adjust", "say it in the header", "ana")
        await _until(lambda: len(tl.G.asked) == 1, "the person's pass")
        gate = await tl._the_gate(h)
        await h.terminate()
    assert gate["adjusts_left"] == 2, "a pass that pushed nothing was kept against the person"


async def test_a_job_that_began_under_the_old_count_keeps_it_and_replays(env, monkeypatch):
    from temporalio import workflow as tw

    tl.G.after = tl._review()
    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False
                  if name == wf._THE_FACTORYS_PASSES_ARE_APART else real(name))
        async with tl._worker(env, max_cached_workflows=0):
            h = await tl._start(env)
            gate = await tl._the_gate(h)
            await _hours(env, 1)
            recorded = await h.fetch_history()
    assert gate["adjusts_left"] == 0 and "factory_passes" not in gate, "the old count changed"
    await Replayer(workflows=tl.ended.FLOWS, data_converter=pydantic_data_converter
                   ).replay_workflow(recorded)
    async with tl._worker(env):
        await _hours(env, 1)
        after = await h.query(JobWorkflow.awaiting_merge)
        await h.terminate()
    assert after["adjusts_left"] == 0 and "factory_passes" not in after
    assert len(tl.G.asked) == 2


def test_the_words_people_read_say_the_factorys_apart_and_only_when_there_were_any():
    from beeverforge.product.voice import adjust_controls, adjust_said

    assert "1 correção" in adjust_controls(left=2, passes=2, language="pt-BR", factory=1)["note"]
    assert "2 corrections on its own" in adjust_controls(left=2, passes=2, factory=2)["note"]
    spent = adjust_said("spent", ref="7", passes=2, factory=2)
    assert "2 corrections on its own" in spent
    assert adjust_controls(left=2, passes=2) == adjust_controls(left=2, passes=2, factory=0)
    assert "on its own" not in adjust_said("spent", ref="7", passes=2)
