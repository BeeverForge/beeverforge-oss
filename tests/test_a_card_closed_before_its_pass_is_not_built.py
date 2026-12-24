"""A card closed while its job gathers what the plan needs is built by nobody (#1574): a gather can
take many minutes, and the card is read again after it. The looks before it are in
`test_a_card_is_rehearsed_before_the_lane.py`."""

from __future__ import annotations

import asyncio

import pytest
import the_git_bed
from temporalio import activity
from temporalio.testing import ActivityEnvironment

from beeverforge.contracts.run import JobState
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import GatherInput, GatherVerdict, PreflightVerdict
from tests import test_a_job_goes_on_when_its_worker_goes as job
from tests.test_a_card_is_rehearsed_before_the_lane import _tracker, queued, world  # noqa: F401
from tests.test_a_job_goes_on_when_its_worker_goes import env  # noqa: F401

git_bed = the_git_bed.git_bed


def _closed(w, ref: str) -> None:
    _tracker(w).close_ticket(ref, "not wanted any more", delivered=False)


@pytest.mark.parametrize("meanwhile", ["closed", "nothing", "unread"])
def test_the_card_is_read_again_after_the_gather(world, monkeypatch, meanwhile):  # noqa: F811
    ref = queued(world)

    def gather(inp):
        if meanwhile == "closed":
            _closed(world, ref)
        if meanwhile == "unread":
            monkeypatch.setattr(acts, "_tracker_for", lambda _p: None)
        return GatherVerdict(note="nothing was dark")

    monkeypatch.setattr(acts, "_do_gather", gather)

    got = asyncio.run(ActivityEnvironment().run(
        acts.gather_context, GatherInput(project="acme", issue=ref, touches=["src"])))

    assert got.verdict == ("closed" if meanwhile == "closed" else "proceed")
    assert ("is closed" in got.note) is (meanwhile == "closed")


@pytest.mark.parametrize("closed", [True, False])
def test_a_gather_that_raised_still_reads_the_card(world, monkeypatch, closed):  # noqa: F811
    ref = queued(world)

    def gather(inp):
        if closed:
            _closed(world, ref)
        raise RuntimeError("the clone did not answer")

    monkeypatch.setattr(acts, "_do_gather", gather)
    asked = ActivityEnvironment().run(
        acts.gather_context, GatherInput(project="acme", issue=ref, touches=["src"]))

    if closed:
        assert asyncio.run(asked).verdict == "closed"
    else:
        with pytest.raises(RuntimeError, match="did not answer"):
            asyncio.run(asked)


@pytest.mark.parametrize(("gathered", "state", "passes"), [
    ("closed", JobState.SKIPPED, 0), ("proceed", JobState.MERGED, 1)])
@pytest.mark.owns_its_engine
async def test_a_job_whose_card_was_closed_during_the_gather_runs_no_pass(
        env, monkeypatch, gathered, state, passes):  # noqa: F811
    @activity.defn(name="preflight_check")
    async def preflight(inp) -> PreflightVerdict:
        return PreflightVerdict(verdict="fit", touches=["src"])

    @activity.defn(name="gather_context")
    async def gather(inp) -> GatherVerdict:
        return GatherVerdict(verdict=gathered, note="#87 was closed before its job began.")

    ours = {"preflight_check": preflight, "gather_context": gather}
    monkeypatch.setattr(job, "QUIET", [
        ours.get(activity._Definition.must_from_callable(known).name, known)
        for known in job.QUIET])
    async with job._worker(env):
        result = await job._ends(await job._start(env, "done"))

    assert result.state is state, result
    assert len(job.RUNS) == passes
    assert passes or "was closed" in result.note
