"""A claim never outlives its job: a card claimed by a job is released when the job ends, a
deployment releases at boot the claims it holds with no job running, doctor lists such claims, and
an operator can release one by hand (#750).

THE DEFECT. #749 claims a card before its job works it, and nothing released the claim: a card
whose job ended stayed held by its deployment, so every other deployment sharing the board left it
in the column for ever — and no clock decides ownership here, so nothing ever would.

The job rows run the REAL `JobWorkflow` on Temporal's time-skipping test server, with the REAL
`claim_card` and `release_claim` activities reaching one GitHub repository both deployments share
(`SharedReleasing`, the fake `gh` of #749's test with a ref's delete and listing added). A row that
measures one ENDING replaces the lifecycle with one that claims, then ends that way: the ending is
`run`'s, at the job's one exit, whatever the lifecycle in between did. The boot rows use the same
test server as the engine, with jobs started on a queue no worker polls, so they stay running.
"""

from __future__ import annotations

import asyncio
import logging

import pytest
from temporalio import activity, workflow
from temporalio.exceptions import ApplicationError
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.adapters.forge.base import Holder
from beeverforge.contracts import JobState, RunResult
from beeverforge.runtime.temporal import activities as act
from beeverforge.runtime.temporal.io import JobParams, RunJobInput
from beeverforge.runtime.temporal.workflow import ClaimReleaseWorkflow, JobWorkflow
from tests.test_two_deployments_that_share_one_board_never_both_work_a_card import (
    ACTIVITIES,
    CALLS,
    ENDINGS,
    TQ,
    SharedRepository,
    _a_board_with_three_cards,
    _cp,
    _seen,
)

pytestmark = pytest.mark.owns_its_engine

CLAIM = "refs/beeverforge/claims/10"


@pytest.fixture(autouse=True)
def _fresh():
    CALLS.clear()
    ENDINGS.clear()


@pytest.fixture
async def env():
    """Temporal's time-skipping test server, as the #749 rows use it."""
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment

    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


class SharedReleasing(SharedRepository):
    """`SharedRepository` (which answers a claim's delete and the listing since #750), read back."""

    def holder(self, card: str = "10") -> Holder | None:
        return self.forge(None).claim_holder(card)


@pytest.fixture
def shared(monkeypatch, tmp_path):
    """`p` registered with `shared_board` on, its forge the repository both deployments share, its
    journals under `tmp_path`."""
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().add(Project(name="p", repo_path="/tmp/p", shared_board=True,
                                  tracker=ProviderRef(kind="github", repo="acme/app")))
    repo = SharedReleasing()
    monkeypatch.setattr(act, "_forge_for", repo.forge)
    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "deploy-a")
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    return repo


def _activities(*, run_job=None, journal: bool = False) -> list:
    """#749's fakes; `journal` puts the REAL `record_outcome` in, which writes the job's ending
    into its card's journal — the record a park is read back from after the engine forgot it."""
    out = [a for a in ACTIVITIES if not (run_job and a.__name__ == "run_job")
           and not (journal and a.__name__ == "record_outcome")]
    return [*out, *([run_job] if run_job else []), *([act.record_outcome] if journal else [])]


async def _job(env, wf_id: str = "beeverforge-p-10", *, shared_board: bool = True):
    return await env.client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue="10", shared_board=shared_board),
        id=wf_id, task_queue=TQ)


# ── every terminal ending releases the job's own claim ────────────────────────────────────────

async def test_a_job_that_is_done_releases_its_claim(env, shared, caplog):
    """The real lifecycle, end to end: claimed first, worked, released at its one exit."""
    caplog.set_level(logging.INFO)
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_activities()):
        done = await (await _job(env)).result()

    assert done.state == JobState.DONE
    assert CALLS["beeverforge-p-10"][0] == "claim_card"
    assert CALLS["beeverforge-p-10"].count("release_claim") == 1
    assert shared.refs == {}, "a job that ended left its card claimed"
    said = [r.getMessage() for r in caplog.records
            if "BEEVERFORGE_CLAIM_RELEASED" in r.getMessage()]
    assert len(said) == 1 and said[0].startswith("BEEVERFORGE_CLAIM_RELEASED p#10"), said


#: Each ending a job reaches, as `run` sees it: the state its lifecycle returned.
ENDS = {
    "skipped": JobState.SKIPPED,       # an operator's skip at a park, a pause or a gate
    "discarded": JobState.SKIPPED,     # the merge gate's discard ends through `_skip`
    "pr-closed": JobState.SKIPPED,     # its pull request closed outside it (#766)
    "pr-merged": JobState.MERGED,      # its pull request merged
    "merged-and-done": JobState.DONE,  # merged and its chain finished
    "split": JobState.SPLIT,           # split into smaller cards
}
#: The parks a person answers: the job keeps the card while somebody is on it.
PARKS = {"on-hold": JobState.ON_HOLD, "needs-refinement": JobState.NEEDS_REFINEMENT,
         "blocked": JobState.BLOCKED}


def _ending(how: str):
    """A lifecycle that claims the card as every job of a shared board does, then ends `how`."""

    async def lifecycle(self, params: JobParams) -> RunResult:
        elsewhere = await self._claimed_elsewhere(params)
        if elsewhere is not None:
            return elsewhere
        if how == "failed":
            raise ApplicationError("the job failed after its retries", non_retryable=True)
        if how == "stopped":
            await workflow.wait_condition(lambda: False)
        state = ENDS.get(how) or PARKS[how]
        return RunResult(ticket_id=params.issue, state=state, note=how)

    return lifecycle


async def _until_it_waits(handle) -> None:
    """Return once the job has taken its claim AND its workflow has gone back to waiting — read
    off the engine's history, so the cancel never races the claim's own answer. A cancel that
    lands while an activity's answer is in flight is the engine's race, not this ending's."""
    from temporalio.api.enums.v1 import EventType

    while True:
        kinds = [e.event_type async for e in handle.fetch_history_events()]
        if EventType.EVENT_TYPE_ACTIVITY_TASK_COMPLETED in kinds:
            done = kinds.index(EventType.EVENT_TYPE_ACTIVITY_TASK_COMPLETED)
            if EventType.EVENT_TYPE_WORKFLOW_TASK_COMPLETED in kinds[done:]:
                return


async def _ended(env, monkeypatch, how: str, *, journal: bool = False):
    """Run one job whose lifecycle ends `how`; its handle."""
    monkeypatch.setattr(JobWorkflow, "_lifecycle", _ending(how))
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_activities(journal=journal),
                      workflow_runner=UnsandboxedWorkflowRunner()):
        handle = await _job(env)
        if how == "stopped":
            await _until_it_waits(handle)
            await handle.cancel()
        if how in ("failed", "stopped"):
            with pytest.raises(Exception):  # noqa: B017 — the workflow ends failed or cancelled
                await handle.result()
        else:
            await handle.result()
    return handle


@pytest.mark.parametrize("how", [*ENDS, "failed", "stopped"])
async def test_every_ending_of_a_job_releases_its_claim(env, shared, monkeypatch, how):
    await _ended(env, monkeypatch, how)

    assert CALLS["beeverforge-p-10"][0] == "claim_card"
    assert "release_claim" in CALLS["beeverforge-p-10"], f"a {how} job did not release its claim"
    assert shared.refs == {}, f"a {how} job left its card claimed"


@pytest.mark.parametrize("how", list(PARKS))
async def test_a_job_that_ends_parked_on_a_person_keeps_its_claim(env, shared, monkeypatch, how):
    """A person is answering the card: no other deployment may take it in the meantime."""
    await _ended(env, monkeypatch, how)

    assert "release_claim" not in CALLS["beeverforge-p-10"]
    assert shared.holder().deployment == "deploy-a"


async def test_a_job_that_lost_its_card_to_another_deployment_releases_nothing(env, shared):
    shared.forge(None).claim("10", Holder(deployment="deploy-b", run="rb"))

    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_activities()):
        lost = await (await _job(env)).result()

    assert lost.state == JobState.CLAIMED_ELSEWHERE
    assert "release_claim" not in CALLS["beeverforge-p-10"]
    assert shared.holder() == Holder(deployment="deploy-b", run="rb")


async def test_a_job_releases_only_its_own_claim(env, shared):
    """While the job ran, its claim was released by an operator and another deployment took the
    card: the job ends, and the other deployment's claim is untouched."""

    @activity.defn(name="run_job")
    async def taken_meanwhile(inp: RunJobInput) -> RunResult:
        _seen("run_job")
        shared.refs.clear()
        shared.forge(None).claim("10", Holder(deployment="deploy-b", run="rb"))
        return RunResult(ticket_id=inp.issue, state=JobState.DONE, note="delivered")

    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_activities(run_job=taken_meanwhile)):
        done = await (await _job(env)).result()

    assert done.state == JobState.DONE
    assert "release_claim" in CALLS["beeverforge-p-10"]
    assert shared.holder() == Holder(deployment="deploy-b", run="rb")


async def test_a_job_of_a_board_nobody_shares_releases_nothing(env, shared):
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_activities()):
        await (await _job(env, shared_board=False)).result()

    assert "release_claim" not in CALLS["beeverforge-p-10"]
    assert shared.calls == []


def _refuse_the_release(shared) -> None:
    """GitHub refuses the release's delete — the GraphQL `updateRefs` it takes (and a REST delete,
    should one ever come back) — while every read and the claim itself go through."""
    real = shared.gh

    def refusing(args, timeout=120, *, stdin=None):
        if "graphql" in args or "DELETE" in args:
            return _cp("", 1, "gh: Resource not accessible by integration (HTTP 403)\n")
        return real(args, timeout, stdin=stdin)

    shared.gh = refusing  # type: ignore[method-assign]


async def test_a_release_that_fails_never_changes_how_the_job_ended(env, shared):
    _refuse_the_release(shared)
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_activities()):
        done = await (await _job(env)).result()

    assert "release_claim" in CALLS["beeverforge-p-10"], "the release was never asked"
    assert shared.holder() is not None, "the release did not fail, so this case proves nothing"
    assert done.state == JobState.DONE
    assert ENDINGS["beeverforge-p-10"] == ["done"]


async def test_a_cancelled_job_whose_release_failed_is_released_at_the_next_boot(
        env, shared, monkeypatch):
    """A CANCEL JOURNALS `on_hold`, and is no park: nobody is answering a job that was cancelled.
    Its exit's release failed (GitHub refused it), so the claim stays — and the next boot, which
    reads the journal, must still see a job that is gone: doctor names it, and the boot frees it."""
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import claims

    _refuse_the_release(shared)
    await _ended(env, monkeypatch, "stopped", journal=True)
    held = shared.holder()
    assert held is not None, "the release did not fail, so this case proves nothing"
    shared.gh = SharedReleasing.gh.__get__(shared)  # GitHub answers again

    assert [card for card, _ in await claims.orphans(
        ProjectRegistry().get("p"), "deploy-a", forge=shared.forge(None),
        client=env.client)] == ["10"], "doctor would not name the cancelled job's claim"
    assert await claims.release_orphans(env.client) == ["p#10"]
    assert shared.holder() is None


# ── a card a person moves back to the pickup column ───────────────────────────────────────────

async def test_a_card_sent_back_to_the_queue_has_its_old_claim_released_and_claimed_again(
        env, shared, caplog):
    """The card's earlier job ended parked and kept its claim; a person moved the card back to
    the pickup column, and the poller started it again with a fresh run. The holder releases its
    old claim, and the new job claims the card in its own name."""
    caplog.set_level(logging.INFO)
    shared.forge(None).claim("10", Holder(deployment="deploy-a", run="the-parked-run"))
    seen: list[Holder | None] = []

    @activity.defn(name="run_job")
    async def look(inp: RunJobInput) -> RunResult:
        _seen("run_job")
        seen.append(shared.holder())
        return RunResult(ticket_id=inp.issue, state=JobState.DONE, note="delivered")

    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_activities(run_job=look)):
        handle = await _job(env)
        await handle.result()

    run = (await handle.describe()).run_id
    assert seen == [Holder(deployment="deploy-a", run=run)], "the new job holds the card"
    assert any("BEEVERFORGE_CLAIM_RELEASED p#10" in r.getMessage()
               and "the-parked-run" in r.getMessage() for r in caplog.records)


# ── a stop, which terminates the job, releases through the worker ───────────────────────────

async def test_the_worker_releases_its_own_claim_of_a_job_that_was_stopped(env, shared):
    """A terminated workflow runs no code, so the stop asks the WORKER to release the card's claim
    (`ClaimReleaseWorkflow`), naming the run it stopped: the worker releases its own claim of THAT
    run — never another deployment's, and never one a live job of its own took."""
    from beeverforge.runtime.temporal import TASK_QUEUE
    from beeverforge.runtime.temporal import view as tv

    forge = shared.forge(None)
    forge.claim("10", Holder(deployment="deploy-a", run="the-stopped-run"))
    forge.claim("11", Holder(deployment="deploy-b", run="the-stopped-run"))
    forge.claim("12", Holder(deployment="deploy-a", run="a-live-run"))
    async with Worker(env.client, task_queue=TASK_QUEUE, workflows=[ClaimReleaseWorkflow],
                      activities=[act.release_claim]):
        assert await tv.release_claim_on_worker(env.client, "p", "10",
                                                run="the-stopped-run") == ""
        elsewhere = await tv.release_claim_on_worker(env.client, "p", "11", run="the-stopped-run")
        live = await tv.release_claim_on_worker(env.client, "p", "12", run="the-stopped-run")

    assert shared.holder("10") is None
    assert shared.holder("11") == Holder(deployment="deploy-b", run="the-stopped-run")
    assert "deploy-b" in elsewhere
    assert shared.holder("12") == Holder(deployment="deploy-a", run="a-live-run"), (
        "a stop released the claim a live job of the same deployment holds")
    assert "a-live-run" in live


def _a_stop(monkeypatch, *, shared_board: bool):
    from types import SimpleNamespace

    from beeverforge.actions import catalog
    from beeverforge.runtime.temporal import view as tv
    from tests.test_a_person_can_always_end_a_job import _Board, _Tracker, _world

    engine, _ = _world(monkeypatch, "running", "in_progress")

    async def described(self):
        """The job the stop ends: its chain began with `the-stopped-run`, the run its claim names."""
        info = SimpleNamespace(first_run_id="the-stopped-run")
        return SimpleNamespace(status=tv.WorkflowExecutionStatus.RUNNING, run_id="its-latest-run",
                               raw_description=SimpleNamespace(workflow_execution_info=info))

    from tests.test_a_person_can_always_end_a_job import _Handle

    monkeypatch.setattr(_Handle, "describe", described)
    proj = SimpleNamespace(name="p", language="en", shared_board=shared_board)
    tracker = _Tracker("in_progress")
    monkeypatch.setattr(catalog, "_board_pair",
                        lambda name: (proj, tracker, _Board("in_progress", tracker), None))
    monkeypatch.setattr(catalog, "_journal_the_stop", lambda project, issue, **_k: None)
    asked: list[tuple] = []

    async def on_the_worker(client, project, issue, *, run):
        asked.append((client, project, issue, run, [w for w, _ in engine.told]))
        return ""

    monkeypatch.setattr(tv, "release_claim_on_worker", on_the_worker)
    return engine, asked


@pytest.mark.parametrize("on", [True, False])
def test_a_stopped_job_has_its_claim_released_after_the_terminate(monkeypatch, on):
    from tests.test_a_person_can_always_end_a_job import _do

    engine, asked = _a_stop(monkeypatch, shared_board=on)

    out = _do("stop")

    assert out.ok, out.message
    if on:
        assert [(c, p, i, r) for c, p, i, r, _ in asked] == [(engine, "p", "87", "the-stopped-run")]
        assert asked[0][4] == ["terminate"], "released only once the job is gone"
    else:
        assert asked == []


def test_a_stopped_job_whose_claim_could_not_be_released_says_so(monkeypatch):
    from beeverforge.runtime.temporal import view as tv
    from tests.test_a_person_can_always_end_a_job import _do

    _a_stop(monkeypatch, shared_board=True)

    async def unanswered(client, project, issue, *, run):
        raise RuntimeError("no worker answered within 10 s")

    monkeypatch.setattr(tv, "release_claim_on_worker", unanswered)
    out = _do("stop")

    assert out.ok, out.message
    assert "claim" in out.message and "claim_release" in out.message, out.message


# ── a card closed by a person ─────────────────────────────────────────────────────────────────

def _a_close(monkeypatch, tmp_path, *, claimed_by: Holder | None):
    """`shop`#2 closed by an operator, no job on it; its claim `claimed_by`. What the worker was
    asked to release, and the answer."""
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.runtime import claims
    from beeverforge.runtime.temporal import view as tv

    project = _a_board_with_three_cards(monkeypatch, tmp_path, shared_board=True)
    if claimed_by is not None:
        claims.claim(project, "2", claimed_by, forge=build_forge(project))

    async def no_job(project, issue):
        return catalog._JobOnTheCard()

    async def connected():
        return "the engine", None

    asked: list[tuple] = []

    async def on_the_worker(client, project, issue, *, run):
        asked.append((client, project, issue, run))
        return ""

    monkeypatch.setattr(catalog, "_job_on_the_card", no_job)
    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(tv, "release_claim_on_worker", on_the_worker)

    out = asyncio.run(catalog._card_close(project="shop", issue="2", reason="a duplicate",
                                          by=Actor(id="rob", display="Rob", via="panel",
                                                   admin=True)))

    assert out.ok, out.message
    return asked


def test_a_closed_card_has_its_claim_released_naming_the_run_that_holds_it(monkeypatch, tmp_path):
    """No job is on a card the close accepts, so the run its claim names is not running: the
    worker is asked to release THAT run's claim, and only its own deployment's."""
    asked = _a_close(monkeypatch, tmp_path,
                     claimed_by=Holder(deployment="deploy-a", run="the-parked-run"))

    assert asked == [("the engine", "shop", "2", "the-parked-run")], asked


def test_a_closed_card_with_no_claim_asks_the_worker_nothing(monkeypatch, tmp_path):
    assert _a_close(monkeypatch, tmp_path, claimed_by=None) == []


# ── at boot, the claims this deployment holds with no job running ────────────────────────────

async def test_at_boot_a_deployment_releases_the_claims_it_holds_with_no_job_running(
        env, shared, caplog):
    """#10 has its job running (waiting on a person), #11 has none, #12 is another deployment's:
    only #11 is released, one line said for it. The jobs run on a queue no worker polls, so they
    stay running without a wait."""
    from beeverforge.runtime import claims

    caplog.set_level(logging.INFO)
    forge = shared.forge(None)
    running = await env.client.start_workflow("JobWorkflow", JobParams(project="p", issue="10"),
                                              id="beeverforge-p-10",
                                              task_queue="nobody-polls-this")
    forge.claim("10", Holder(deployment="deploy-a", run=running.first_execution_run_id or ""))
    for card, who in (("11", "deploy-a"), ("12", "deploy-b")):
        forge.claim(card, Holder(deployment=who, run=f"r{card}"))

    released = await claims.release_orphans(env.client)

    assert released == ["p#11"]
    assert sorted(shared.refs) == [CLAIM, "refs/beeverforge/claims/12"]
    said = [r.getMessage() for r in caplog.records
            if "BEEVERFORGE_CLAIM_RELEASED_AT_BOOT" in r.getMessage()]
    assert len(said) == 1 and "p#11" in said[0], said


async def test_at_boot_a_claim_whose_job_cannot_be_read_is_kept(env, shared, monkeypatch):
    from beeverforge.runtime import claims

    shared.forge(None).claim("11", Holder(deployment="deploy-a", run="r11"))

    async def unreadable(client, project, card, holder):
        return None

    monkeypatch.setattr(claims, "claim_kept", unreadable)

    assert await claims.release_orphans(env.client) == []
    assert shared.holder("11") is not None


async def test_at_boot_a_claim_of_a_running_card_naming_an_older_run_is_released(env, shared):
    """Only the card's latest run can be running: a claim naming an older run of the same card is
    a job that is gone, released naming that run — the running job claims in its own name."""
    from beeverforge.runtime import claims

    await env.client.start_workflow("JobWorkflow", JobParams(project="p", issue="10"),
                                    id="beeverforge-p-10", task_queue="nobody-polls-this")
    shared.forge(None).claim("10", Holder(deployment="deploy-a", run="an-older-run"))

    assert await claims.release_orphans(env.client) == ["p#10"]
    assert shared.holder("10") is None


@pytest.mark.parametrize("how", list(PARKS))
async def test_a_job_that_ended_parked_keeps_its_claim_across_a_worker_restart(
        env, shared, monkeypatch, how):
    """THE CRITERION, ACROSS A RESTART: the job ended parked on a person and kept its claim; the
    worker that starts next reads the park from the card's journal — written by the job's own exit
    — and keeps the claim, and doctor does not list it."""
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import claims

    await _ended(env, monkeypatch, how, journal=True)
    held = shared.holder()
    assert held is not None and held.deployment == "deploy-a"

    assert await claims.release_orphans(env.client) == []
    assert shared.holder() == held, f"a {how} job's claim was released at the next boot"
    assert await claims.orphans(ProjectRegistry().get("p"), "deploy-a",
                                forge=shared.forge(None), client=env.client) == [], (
        f"doctor would list the claim of a {how} job as one with no job")


async def test_a_parked_claim_is_kept_after_the_engine_forgot_its_job(env, shared):
    """Past the engine's retention the job is gone from it: the journal still says the card is
    parked on a person, so the claim stays."""
    from beeverforge.observability.job_record import record_ending
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import claims

    record_ending(ProjectRegistry().get("p"), "10", JobState.ON_HOLD.value, by="the workflow")
    shared.forge(None).claim("10", Holder(deployment="deploy-a", run="a-forgotten-run"))

    assert await claims.release_orphans(env.client) == []
    assert shared.holder("10") is not None


async def test_a_claim_whose_job_ended_not_parked_is_released_at_boot(env, shared, monkeypatch):
    """The job ended (skipped) and its own release did not happen: the journal's ending is not a
    park, so the next boot releases the claim, naming the run that took it."""
    from beeverforge.runtime import claims

    handle = await _ended(env, monkeypatch, "skipped", journal=True)
    run = handle.first_execution_run_id or handle.result_run_id or ""
    shared.forge(None).claim("10", Holder(deployment="deploy-a", run=run))

    assert await claims.release_orphans(env.client) == ["p#10"]
    assert shared.holder("10") is None


async def test_at_boot_a_claim_retaken_after_the_listing_is_never_released(env, shared,
                                                                          monkeypatch):
    """A job of this deployment claimed the card again between the boot's listing and its release:
    the release names the run it listed, so the new claim — the live job's — stays."""
    from beeverforge.runtime import claims

    forge = shared.forge(None)
    forge.claim("11", Holder(deployment="deploy-a", run="the-gone-run"))
    listed = forge.claims_held

    def then_retaken(*, repo=""):
        out = listed(repo=repo)
        shared.refs.pop("refs/beeverforge/claims/11")
        forge.claim("11", Holder(deployment="deploy-a", run="the-new-run"))
        return out

    forge.claims_held = then_retaken  # type: ignore[method-assign]
    monkeypatch.setattr(act, "_forge_for", lambda project: forge)

    assert await claims.release_orphans(env.client) == []
    assert shared.holder("11") == Holder(deployment="deploy-a", run="the-new-run")


async def test_at_boot_a_board_nobody_shares_is_not_read(env, monkeypatch):
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import claims

    ProjectRegistry().add(Project(name="p", repo_path="/tmp/p",
                                  tracker=ProviderRef(kind="github", repo="acme/app")))
    monkeypatch.setattr(act, "_forge_for", lambda p: pytest.fail("a forge was built"))

    assert await claims.release_orphans(env.client) == []


def test_the_worker_releases_its_orphaned_claims_at_boot(monkeypatch):
    from beeverforge.runtime import claims
    from beeverforge.runtime.temporal import schedule
    from tests.test_an_openfactory_0_7_deployments_temporal_work_is_picked_up import (
        _boot_faked,
        _decided_upgrade,
    )

    worker = _boot_faked(monkeypatch)
    monkeypatch.setattr(schedule, "decide_former", _decided_upgrade, raising=False)
    asked: list[object] = []

    async def released(client):
        asked.append(client)
        return []

    monkeypatch.setattr(claims, "release_orphans", released)
    asyncio.run(asyncio.wait_for(worker.main(), timeout=10))

    assert asked == ["the client"]


def test_the_release_activity_and_workflow_are_registered_on_the_worker():
    from beeverforge.runtime.temporal.worker import WORKER_ACTIVITIES

    assert act.release_claim in WORKER_ACTIVITIES


def test_the_real_worker_runs_the_claim_release_workflow(monkeypatch):
    from beeverforge.runtime.temporal import TASK_QUEUE, schedule
    from tests.test_an_openfactory_0_7_deployments_temporal_work_is_picked_up import (
        _boot_faked,
        _decided_upgrade,
        _Worker,
    )

    worker = _boot_faked(monkeypatch)
    monkeypatch.setattr(schedule, "decide_former", _decided_upgrade, raising=False)
    asyncio.run(asyncio.wait_for(worker.main(), timeout=10))

    ours = [w for w in _Worker.built if w.kwargs.get("task_queue") == TASK_QUEUE]
    assert ClaimReleaseWorkflow in ours[0].kwargs["workflows"]


# ── doctor lists the claims a deployment holds with no job running ───────────────────────────

def _doctor(held, shared_board=(True, "atomic", "GitHub")):
    from beeverforge.doctor import diagnose
    from tests.pinned_probes import a_fully_pinned_probe_set

    asked = held if callable(held) else (lambda: held)
    report = diagnose(a_fully_pinned_probe_set(shared_board=lambda: shared_board,
                                               held_claims=asked))
    return {f.check: f for f in report.findings}


def test_doctor_lists_the_claims_held_with_no_job_running(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_ROLE", "worker")
    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "eu-west")

    found = _doctor(["11", "14"])["claims"]

    assert not found.ok
    assert "#11" in found.message and "#14" in found.message
    assert "claim_release" in found.remedy and "restart" in found.remedy


def test_doctor_passes_when_every_claim_has_its_job(monkeypatch):
    found = _doctor([])["claims"]

    assert found.ok


def test_doctor_says_when_the_claims_could_not_be_read():
    found = _doctor(None)["claims"]

    assert "could not" in found.message


def test_doctor_does_not_read_claims_of_a_board_nobody_shares():
    found = _doctor(lambda: pytest.fail("read"), shared_board=(False, "", ""))["claims"]

    assert found.ok and "off" in found.message


def test_the_doctor_probe_lists_this_workers_claims_with_no_job(monkeypatch, tmp_path):
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.doctor import probes_for
    from beeverforge.runtime import claims
    from beeverforge.runtime.temporal import view as tv

    project = _a_board_with_three_cards(monkeypatch, tmp_path, shared_board=True)
    monkeypatch.setenv("BEEVERFORGE_ROLE", "worker")
    forge = build_forge(project)
    for card, who in (("1", "deploy-a"), ("2", "deploy-a"), ("3", "deploy-b")):
        claims.claim(project, card, Holder(deployment=who, run="r"), forge=forge)

    async def connect():
        return "the engine"

    async def kept(client, name, card, holder):
        return card == "1"

    monkeypatch.setattr(tv, "connect", connect)
    monkeypatch.setattr(claims, "claim_kept", kept)

    assert probes_for(project).held_claims() == ["2"]


# ── an operator releases a claim by hand ─────────────────────────────────────────────────────

def _held_elsewhere(monkeypatch, tmp_path):
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.runtime import claims

    project = _a_board_with_three_cards(monkeypatch, tmp_path, shared_board=True)
    claims.claim(project, "2", Holder(deployment="deploy-b", run="rb"),
                 forge=build_forge(project))
    return project


def _holder(project, card="2"):
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.runtime import claims

    return claims.holder_of(project, card, forge=build_forge(project))


def _release(by, **params):
    from beeverforge import actions

    return asyncio.run(actions.perform("claim_release", by=by, **params))


def _operator():
    from beeverforge.actions.base import Actor

    return Actor(id="rob", display="Rob", via="panel", admin=True)


def test_an_operator_releases_a_claim_another_deployment_holds_and_it_is_audited(
        monkeypatch, tmp_path, caplog):
    project = _held_elsewhere(monkeypatch, tmp_path)
    caplog.set_level(logging.INFO)

    out = _release(_operator(), project="shop", card="2")

    assert out.ok, out.message
    assert "deploy-b" in out.message
    assert out.data["previous"] == "deploy-b (run rb)"
    assert _holder(project) is None
    audit = [r.getMessage() for r in caplog.records if r.getMessage().startswith(
        "action=claim_release")]
    assert len(audit) == 1 and "Rob" in audit[0] and "deploy-b (run rb)" in audit[0], audit


def test_a_person_who_is_not_an_operator_cannot_release_a_claim(monkeypatch, tmp_path):
    from beeverforge.actions.base import PRODUCT, Actor

    project = _held_elsewhere(monkeypatch, tmp_path)

    plain = _release(Actor(id="ann", via="panel", admin=False), project="shop", card="2")
    product = _release(Actor(id="ba", via="panel", admin=True, scopes=frozenset({PRODUCT})),
                       project="shop", card="2")

    assert not plain.ok and not product.ok
    assert _holder(project) == Holder(deployment="deploy-b", run="rb")


def test_a_card_with_no_claim_is_refused_naming_it(monkeypatch, tmp_path):
    _held_elsewhere(monkeypatch, tmp_path)

    out = _release(_operator(), project="shop", card="3")

    assert not out.ok and out.code == "not_found"
    assert "3" in out.message and "no claim" in out.message


def test_a_project_whose_forge_cannot_claim_refuses_by_name(monkeypatch, tmp_path):
    class NoAtomicCreate:
        display_name = "Gitea"

    _held_elsewhere(monkeypatch, tmp_path)
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                        lambda project, **_k: NoAtomicCreate())

    out = _release(_operator(), project="shop", card="2")

    assert not out.ok and "Gitea reports claims: unsupported" in out.message


def test_the_cli_reaches_claim_release(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from beeverforge import cli

    project = _held_elsewhere(monkeypatch, tmp_path)

    out = CliRunner().invoke(cli.app, ["act", "claim_release", "-p", "shop", "-P", "card=2"])

    assert out.exit_code == 0, out.output
    assert _holder(project) is None


def test_the_api_reaches_claim_release(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    project = _held_elsewhere(monkeypatch, tmp_path)
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)

    r = TestClient(app).post("/api/act/claim_release",
                             json={"params": {"project": "shop", "card": "2"}})

    assert r.status_code == 200, r.text
    assert r.json()["data"]["previous"] == "deploy-b (run rb)"
    assert _holder(project) is None
