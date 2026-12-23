"""A run's ceiling counts its whole pipeline, and one attempt of a job works at a time (#872).

`run_job`'s ceiling was the agent's wall plus half an hour, and the same activity runs `setup:`,
every gate, and a repair and every gate again for each repair. The attempt the engine then gave up
kept its thread, and the resumed job's new attempt removed the box from under it.

Real threads, held by events: no wait here is for a clock.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_the_merge_gate_is_heard_on_every_path as gate
import yaml
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment, WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge.adapters.gitworktrees import JOB_MARKER_MAX_AGE
from beeverforge.adapters.sandbox import timeouts
from beeverforge.adapters.sandbox.stopping import Stop
from beeverforge.contracts import Manifest
from beeverforge.contracts.manifest import Timeouts
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import CiRepairInput, RunJobInput
from tests.test_the_cloud_is_a_directory_delete import (  # noqa: F401 — fixtures
    nomad,
    project,
)

HOUR = 60 * 60


# ── the ceiling ──────────────────────────────────────────────────────────────────────────────────

def test_the_ceiling_is_the_sum_of_the_walls_the_run_really_gives_its_steps():
    """Each number is held to the place it copies: a wall or a default that moves there without
    moving the ceiling fails here."""
    gates = yaml.safe_load((Path(__file__).parents[1] / ".beeverforge/project.yaml").read_text())
    repairs = Manifest(validate={"test": "true"}).repair_max_attempts
    timed = Timeouts()
    one_validation = len(gates["validate"]) * timed.gate_minutes * 60

    assert timeouts.pipeline_seconds() == (
        timed.setup_minutes * 60 + timeouts.AGENT_TIMEOUT + (1 + repairs) * one_validation
        + repairs * timeouts.AGENT_TIMEOUT)
    assert timeouts.pipeline_seconds() < timeouts.LAUNCHER_TIMEOUT < timeouts.ACTIVITY_CEILING
    assert timeouts.pipeline_seconds(agent=HOUR) < timeouts.pipeline_seconds(agent=2 * HOUR)


def test_the_run_the_issue_measured_fits_and_a_crashed_job_still_holds_a_day():
    measured = [1 * HOUR + 49 * 60, 49 * 60, 47 * 60, 49 * 60]  # the pass, and its three gate runs
    assert sum(measured) + 2 * timeouts.AGENT_TIMEOUT < timeouts.ACTIVITY_CEILING
    assert JOB_MARKER_MAX_AGE == max(24 * HOUR,
                                    timeouts.ACTIVITY_CEILING + timeouts.JOB_MARKER_MARGIN)


def test_the_configuration_page_scopes_the_kept_run_to_a_local_box():
    """A remote box's runner is not this worker's and keeps nothing this way
    (`workflow._an_attempt_past_its_limit` returns None for it), so the page says so."""
    page = (Path(__file__).parents[1] / "docs" / "configuration.md").read_text(encoding="utf-8")
    paragraph = next(p for p in page.split("\n\n") if p.startswith("**A whole run has a limit"))
    flat = " ".join(paragraph.split())
    assert "A run on a local box that goes past it" in flat
    assert "an attempt on a remote box is not kept this way" in flat
    stopping = next(p for p in page.split("\n\n") if p.startswith("**Stopping a job"))
    stopped = " ".join(stopping.split())
    assert "A CI repair on a local box that ran past its time limit" in stopped
    assert "nothing is pushed if it cannot be withdrawn" in stopped
    assert "An attempt on a remote box that runs past its time limit is not kept this way" in stopped


@pytest.mark.owns_its_engine
async def test_a_job_in_flight_at_the_upgrade_replays_under_the_new_ceiling(monkeypatch,
                                                                            _gate_fresh):
    """Its history recorded the old ceiling on each activity; a limit is no command."""
    old = 4 * HOUR + 30 * 60
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        with monkeypatch.context() as before:
            before.setattr(timeouts, "ACTIVITY_CEILING", old)
            before.setattr(wf, "ACTIVITY_CEILING", old)
            async with Worker(env.client, task_queue=gate.TQ, workflows=[wf.JobWorkflow],
                              activities=head.MOCKS):
                h = await gate._start(env.client)
                await head._at_the_gate(h)
                await head._one_more_pass(h)
                await head._at_the_gate(h, after=1, of=head._READS)
                await head._discard(h)
            history = await h.fetch_history()
    finally:
        await env.shutdown()

    limits = {}
    for event in history.events:
        if event.HasField("activity_task_scheduled_event_attributes"):
            asked = event.activity_task_scheduled_event_attributes
            limits[asked.activity_type.name] = asked.start_to_close_timeout.seconds
    assert limits["run_job"] == limits["adjust_pr"] == old, "not a history from before"
    assert timeouts.ACTIVITY_CEILING != old
    await Replayer(workflows=[wf.JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


_gate_fresh = head._fresh


# ── one attempt at a time ────────────────────────────────────────────────────────────────────────

RUN = RunJobInput(project="p", issue="#1", sandbox="worktree")
REMOTE = RunJobInput(project="demo", issue="1", sandbox="nomad")


class _Earlier:
    """An attempt at work on a real thread, which ends when it is told to — or only when `let_go`
    is set, for one that does not hear."""

    def __init__(self, inp, *, deaf: bool = False, ask=None) -> None:
        self.stop, self.deaf = Stop(), deaf
        self.stop.ask = ask
        self.up, self.let_go, self.ended = (threading.Event() for _ in range(3))
        self.kept: bool | None = None
        self.thread = threading.Thread(target=acts._at_work(inp, self.stop, self._work),
                                       daemon=True)
        self.thread.start()
        assert self.up.wait(60)

    def _work(self) -> None:
        self.up.set()
        (self.let_go if self.deaf else self.stop._event).wait(60)
        with self.stop.keeping() as keep:
            self.kept = keep
        self.ended.set()

    def over(self) -> None:
        self.let_go.set()
        self.stop.request("the test is over")
        self.thread.join(60)


@pytest.fixture
def earlier():
    made: list[_Earlier] = []
    yield lambda *a, **kw: made.append(_Earlier(*a, **kw)) or made[-1]
    for one in made:
        one.over()
    assert acts._AT_WORK == {}, "an attempt that ended is still said to be at work"


async def _a_new_attempt(inp, before: _Earlier, *, ends_at_look: int = 0) -> bool:
    """Run one, and say whether the earlier one had ended by the time its work began. A deaf one
    ends at the given look of the wait, so a start that did not wait finds it at work."""
    looks: list[str] = []

    def beat(*said) -> None:
        if "waiting for the earlier attempt" in said[0]:
            looks.append(said[0])
            if len(looks) == ends_at_look:
                before.let_go.set()

    env = ActivityEnvironment()
    env.on_heartbeat = beat
    return await env.run(_begin, inp, before.ended.is_set)


async def _begin(inp, work):
    return await acts._heartbeat_while(work, "p#1", stop=Stop(), box=inp)


@pytest.mark.parametrize("inp", [
    RUN, CiRepairInput(project="p", issue="1", pr_url="https://x/pr/1", sandbox="worktree")],
    ids=["its run", "a repair, naming the card without its mark"])
async def test_an_earlier_attempt_ends_and_keeps_its_work_before_a_new_one_starts(earlier, inp):
    before = earlier(RUN)

    assert await _a_new_attempt(inp, before), "two attempts of one job worked at once"
    assert before.kept, "the earlier attempt's work was not kept"


async def test_an_attempt_already_told_is_waited_for_and_not_told_again(earlier, monkeypatch):
    """A second request that keeps nothing would close the window it is keeping its work in."""
    monkeypatch.setattr(acts, "_LOOKS_FOR_THE_EARLIER", 6000)
    monkeypatch.setattr(acts, "_A_LOOK", 0.01)
    before = earlier(RUN, deaf=True)
    before.stop.request("ran past its limit", keep=True)
    told: list[str] = []
    before.stop.request = lambda why="", **kw: told.append(why)

    assert await _a_new_attempt(RUN, before, ends_at_look=3), "it was told, and had not ended"
    del before.stop.request
    assert told == [] and before.kept


async def test_a_stopped_jobs_attempt_keeps_nothing_when_the_card_starts_again(earlier):
    before = earlier(RUN, ask=lambda: "its workflow was terminated")

    assert await _a_new_attempt(RUN, before)
    assert before.kept is False, "what a person stopped was kept"


async def test_an_attempt_that_will_not_end_refuses_the_new_one_by_name(earlier, monkeypatch):
    monkeypatch.setattr(acts, "_LOOKS_FOR_THE_EARLIER", 2)
    monkeypatch.setattr(acts, "_A_LOOK", 0.01)
    before, ran = earlier(RUN, deaf=True), []

    with pytest.raises(ApplicationError, match="still at work on this worker") as refused:
        await ActivityEnvironment().run(_begin, RUN, lambda: ran.append(1))
    assert ran == [] and refused.value.non_retryable

    before.over()
    assert await _a_new_attempt(RUN, before), "a Resume after it ended was refused too"


async def test_this_file_sees_the_loops_own_work():
    """The tests above put the earlier attempt to work themselves: the heartbeat loop does too."""
    seen: list[bool] = []
    await ActivityEnvironment().run(
        _begin, RUN, lambda: seen.append(acts._the_job_of(RUN) in acts._AT_WORK))
    assert seen == [True] and acts._AT_WORK == {}


async def test_another_card_waits_for_nobody(earlier):
    before = earlier(RUN, deaf=True)
    other = RunJobInput(project="p", issue="#2", sandbox="worktree")
    assert await _a_new_attempt(other, before) is False
    assert not before.stop.requested


async def test_a_remote_retry_takes_up_the_task_and_a_stopped_jobs_is_waited_for(
        earlier, nomad, project):  # noqa: F811 — the fixtures
    """The launcher re-attaches a retry to the task the earlier attempt is still following."""
    followed = earlier(REMOTE, deaf=True)
    assert await _a_new_attempt(REMOTE, followed) is False
    assert not followed.stop.requested, "the running task's follower was told to stop"
    followed.over()

    stopped = earlier(REMOTE, deaf=True, ask=lambda: "its workflow was terminated")
    assert await _a_new_attempt(REMOTE, stopped, ends_at_look=1), (
        "its stop could still end the new job's task")
