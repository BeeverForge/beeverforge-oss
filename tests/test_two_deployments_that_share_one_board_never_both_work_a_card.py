"""Two deployments that share one board never both work a card: each job claims its card before it
moves or writes anything, and the job that finds it claimed elsewhere ends `claimed_elsewhere`
(#749).

THE DEFECT. Two deployments, each with its own engine namespace, may register one project and its
board to add capacity. The only guard against a second start was the job's workflow id, which holds
inside one namespace only; the card leaves the pickup column only at the job's first state; and a
board move that fails leaves it there, so the other deployment re-picked it on every tick and both
jobs pushed the same branch.

The workflow rows run the REAL `JobWorkflow` on Temporal's time-skipping test server, with the REAL
`claim_card` activity reaching one GitHub repository both deployments share (the fake `gh` of
`test_a_card_is_claimed_once_on_every_forge.py`'s shape, here as `SharedRepository`), and every other
activity mocked and recording which job called it. The pickup rows run the shipped `scan_todo` over
a real local board and its real local forge, whose claim is a unique insert in `board.db`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import threading
from collections import defaultdict

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.adapters.forge.base import Holder
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.contracts import JobState, RunResult
from beeverforge.runtime.temporal import activities as act
from beeverforge.runtime.temporal.io import (
    ClaimInput,
    CoordinatorSayInput,
    HoldSyncInput,
    JobMetricsInput,
    JobParams,
    PreflightInput,
    PreflightVerdict,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

TQ = "test-two-deployments-share-one-board"

#: Every activity a job ran, per workflow id, in order.
CALLS: dict[str, list[str]] = defaultdict(list)
#: The states each job's journal recorded as its ending, per workflow id.
ENDINGS: dict[str, list[str]] = defaultdict(list)


@pytest.fixture(autouse=True)
def _fresh():
    CALLS.clear()
    ENDINGS.clear()


def _cp(stdout: str = "", returncode: int = 0, stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["gh"], returncode=returncode, stdout=stdout,
                                       stderr=stderr)


class SharedRepository:
    """`acme/app` on GitHub, as both deployments see it: its claim refs and tag objects, created
    atomically. Every `gh` call either deployment makes is counted."""

    def __init__(self) -> None:
        self.refs: dict[str, str] = {}
        self.tags: dict[str, str] = {}
        self.calls: list[list[str]] = []
        self.lock = threading.Lock()

    def gh(self, args: list[str], timeout: int = 120, *, stdin: str | None = None):
        self.calls.append(list(args))
        fields = dict(a.split("=", 1) for a in args if "=" in a and not a.startswith("repos/"))
        if "graphql" in args:
            # a claim released (#750): `updateRefs`, deleting the ref only while it is `before`
            with self.lock:
                if self.refs.get(fields["name"]) != fields["before"]:
                    return _cp(json.dumps({"errors": [{"message": "cannot be updated"}]}), 1,
                               "gh: Reference cannot be updated\n")
                del self.refs[fields["name"]]
            return _cp(json.dumps({"data": {"updateRefs": {"clientMutationId": None}}}))
        path = next(a for a in args if a.startswith("repos/"))
        with self.lock:
            if path == "repos/acme/app":
                return _cp("R_acme_app\n")
            if path.endswith("/commits/HEAD"):
                return _cp("c0ffee\n")
            if path.endswith("/git/tags") and "--method" in args:
                sha = f"tag{len(self.tags) + 1}"
                self.tags[sha] = fields["message"]
                return _cp(sha + "\n")
            if path.endswith("/git/refs") and "--method" in args:
                if fields["ref"] in self.refs:
                    return _cp(json.dumps({"message": "Reference already exists"}), 1,
                               "gh: Reference already exists (HTTP 422)\n")
                self.refs[fields["ref"]] = fields["sha"]
                return _cp("{}")
            if "/git/ref/" in path:
                ref = "refs/" + path.split("/git/ref/", 1)[1]
                if ref not in self.refs:
                    return _cp("", 1, "gh: Not Found (HTTP 404)\n")
                return _cp(json.dumps({"object": {"sha": self.refs[ref], "type": "tag"}}))
            if "/git/tags/" in path:
                return _cp(self.tags[path.rsplit("/", 1)[-1]])
            # the claims listed (#750)
            if "/git/matching-refs/" in path:
                prefix = "refs/" + path.split("/git/matching-refs/", 1)[1]
                return _cp(json.dumps([{"ref": r, "object": {"sha": s, "type": "tag"}}
                                       for r, s in sorted(self.refs.items())
                                       if r.startswith(prefix)]))
        pytest.fail(f"an unrouted gh call: gh {' '.join(args)}")

    def forge(self, project) -> GitHubForge:
        forge = GitHubForge("acme/app", token="t")
        forge._gh = self.gh  # type: ignore[method-assign]
        return forge


@pytest.fixture
def shared(monkeypatch):
    """`p` registered with `shared_board` on, its forge the repository both deployments share."""
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().add(Project(name="p", repo_path="/tmp/p", shared_board=True,
                                  tracker=ProviderRef(kind="github", repo="acme/app")))
    repo = SharedRepository()
    monkeypatch.setattr(act, "_forge_for", repo.forge)
    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "deploy-a")  # restored after the test
    return repo


def _seen(name: str) -> None:
    CALLS[activity.info().workflow_id].append(name)


#: THE WORKER'S OWN ENVIRONMENT, per job: both deployments' workers run in this one process, so a
#: job's worker is named by its workflow id's prefix (`a-…` is deploy-a's, `b-…` deploy-b's, any
#: other deploy-a's). The claim reads `BEEVERFORGE_DEPLOYMENT` where it runs — the worker.
WORKERS = {"a-": "deploy-a", "b-": "deploy-b"}


def _worker_of(workflow_id: str) -> str:
    return next((d for p, d in WORKERS.items() if workflow_id.startswith(p)), "deploy-a")


@activity.defn(name="claim_card")
async def claim_card(inp: ClaimInput) -> str:
    """The REAL claim, run as the worker of the job that asked, with that job recorded first. The
    environment is set and the activity entered with no await between, so two jobs' claims on this
    one event loop each read their own worker's name."""
    import os

    _seen("claim_card")
    os.environ["BEEVERFORGE_DEPLOYMENT"] = _worker_of(activity.info().workflow_id)
    return await act.claim_card(inp)


@activity.defn(name="release_claim")
async def release_claim(inp: ClaimInput) -> str:
    """The REAL release at the job's exit (#750), run as the worker of the job that asked."""
    import os

    _seen("release_claim")
    os.environ["BEEVERFORGE_DEPLOYMENT"] = _worker_of(activity.info().workflow_id)
    return await act.release_claim(inp)


@activity.defn(name="run_job")
async def run_job(inp: RunJobInput) -> RunResult:
    _seen("run_job")
    return RunResult(ticket_id=inp.issue, state=JobState.DONE, note="delivered")


@activity.defn(name="preflight_check")
async def preflight_check(inp: PreflightInput) -> PreflightVerdict:
    _seen("preflight_check")
    return PreflightVerdict(verdict="fit")


@activity.defn(name="notify_coordinator_say")
async def notify_coordinator_say(inp: CoordinatorSayInput) -> None:
    _seen("notify_coordinator_say")


@activity.defn(name="fetch_ticket_title")
async def fetch_ticket_title(inp) -> str:
    _seen("fetch_ticket_title")
    return "the card"


@activity.defn(name="settle_ticket")
async def settle_ticket(inp: HoldSyncInput) -> str:
    _seen("settle_ticket")
    return inp.state


@activity.defn(name="mark_needs_action")
async def mark_needs_action(inp: HoldSyncInput) -> str:
    _seen("mark_needs_action")
    return ""


@activity.defn(name="record_outcome")
async def record_outcome(inp: HoldSyncInput) -> str:
    _seen("record_outcome")
    ENDINGS[activity.info().workflow_id].append(inp.state)
    return "ok"


@activity.defn(name="record_job_metrics")
async def record_job_metrics(inp: JobMetricsInput) -> None:
    _seen("record_job_metrics")


@activity.defn(name="stop_job")
async def stop_job(inp: RunJobInput) -> int:
    _seen("stop_job")
    return 0


ACTIVITIES = [claim_card, release_claim, run_job, preflight_check, notify_coordinator_say,
              fetch_ticket_title, settle_ticket, mark_needs_action, record_outcome,
              record_job_metrics, stop_job]


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _job(env, wf_id: str, shared_board: bool = True, params: JobParams | None = None):
    return await env.client.start_workflow(
        JobWorkflow.run, params or JobParams(project="p", issue="10", shared_board=shared_board),
        id=wf_id, task_queue=TQ)


async def test_two_deployments_started_on_one_card_run_it_once(env, shared, caplog):
    """Both deployments start the card at once. Exactly one works it; the other ends
    `claimed_elsewhere`, having moved, said and written nothing — and frees its slot by ending."""
    caplog.set_level(logging.INFO)
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=ACTIVITIES):
        a, b = await asyncio.gather(_job(env, "a-beeverforge-p-10"),
                                    _job(env, "b-beeverforge-p-10"))
        ends = {h.id: await h.result() for h in (a, b)}

    assert sorted(r.state.value for r in ends.values()) == ["claimed_elsewhere", "done"], ends
    ran = next(wid for wid, r in ends.items() if r.state == JobState.DONE)
    lost = next(wid for wid, r in ends.items() if r.state == JobState.CLAIMED_ELSEWHERE)

    assert CALLS[ran].count("run_job") == 1 and "run_job" not in CALLS[lost]
    # THE CLAIM IS THE JOB'S FIRST STEP, before the narration, the title and the pass that moves
    # the card to spec validation
    assert CALLS[ran][0] == "claim_card"
    # THE LOSER MOVED NOTHING, SAID NOTHING, WROTE NOTHING BUT ITS ONE JOURNAL LINE
    assert CALLS[lost] == ["claim_card", "record_outcome"]
    assert ENDINGS[lost] == ["claimed_elsewhere"]
    winner = "deploy-a" if ran.startswith("a-") else "deploy-b"
    assert winner in (ends[lost].note or "")
    said = [r.getMessage() for r in caplog.records
            if "BEEVERFORGE_CLAIMED_ELSEWHERE" in r.getMessage()]
    assert len(said) == 1 and said[0].startswith(f"BEEVERFORGE_CLAIMED_ELSEWHERE p#10 {winner}")
    # ONE CLAIM WAS MADE, the winner's, and its job released it at its end (#750)
    made = [c for c in shared.calls if "--method" in c and c[-1].startswith("sha=tag")]
    assert len(made) == 2, "both claimed; one create won"
    assert CALLS[ran].count("release_claim") == 1 and shared.refs == {}


async def test_a_job_whose_deployment_already_holds_the_claim_works_the_card(env, shared):
    """Its own claim, from a run before (a resume, a card started again): `Claimed`, not held."""
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=ACTIVITIES):
        first = await (await _job(env, "beeverforge-p-10")).result()
        again = await (await _job(env, "beeverforge-p-10")).result()

    assert first.state == again.state == JobState.DONE
    assert CALLS["beeverforge-p-10"].count("run_job") == 2


async def test_a_claim_that_cannot_be_decided_ends_the_job_without_working_the_card(env, shared,
                                                                                  monkeypatch):
    """A refusal that is not "already exists" is never a win: the job ends failed, and the card
    is not worked."""
    real = shared.gh

    def refusing(args, timeout=120, *, stdin=None):
        if any(a.endswith("/git/refs") for a in args):
            return _cp("", 1, "gh: Resource not accessible by integration (HTTP 403)\n")
        return real(args, timeout, stdin=stdin)

    shared.gh = refusing  # type: ignore[method-assign]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=ACTIVITIES):
        handle = await _job(env, "beeverforge-p-10")
        with pytest.raises(Exception):  # noqa: B017 — the workflow fails; its cause is below
            await handle.result()

    assert "run_job" not in CALLS["beeverforge-p-10"]
    assert ENDINGS["beeverforge-p-10"] == ["failed"]


async def test_a_job_of_a_board_nobody_shares_claims_nothing(env, shared):
    """`shared_board` off: the job's input says so, and the job makes no claim call —
    the forge sees exactly the calls it saw before the setting existed, which is none here."""
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=ACTIVITIES):
        done = await (await _job(env, "beeverforge-p-10", shared_board=False)).result()

    assert done.state == JobState.DONE
    assert "claim_card" not in CALLS["beeverforge-p-10"]
    assert shared.calls == []


async def test_a_claim_github_did_not_answer_is_asked_again_and_the_card_worked(env, shared):
    """A 5xx on the ref create, with nothing made, is GitHub not answering: the engine asks the
    claim again, and the job works the card once it is claimed — never failed on the first try."""
    real = shared.gh
    refused: list[str] = []

    def once_unanswered(args, timeout=120, *, stdin=None):
        if any(a.endswith("/git/refs") for a in args) and not refused:
            refused.append("502")
            return _cp("", 1, "gh: HTTP 502: Bad Gateway\n")
        return real(args, timeout, stdin=stdin)

    shared.gh = once_unanswered  # type: ignore[method-assign]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=ACTIVITIES):
        done = await (await _job(env, "beeverforge-p-10")).result()

    assert done.state == JobState.DONE
    assert CALLS["beeverforge-p-10"].count("claim_card") == 2
    assert CALLS["beeverforge-p-10"].count("run_job") == 1
    assert shared.refs == {}, "claimed on the second ask, and released at the job's end (#750)"


class _NoJobRuns:
    """The engine a start by name asks for its project's lane (ADR-0007): nothing runs, so the
    lane and the floor are free and the start reaches the claim this file is about."""

    async def list_workflows(self, query: str):
        return
        yield  # an async generator that lists nothing


async def test_the_deployment_is_decided_by_the_worker_not_by_whoever_started_the_job(
        env, shared, monkeypatch):
    """The panel that starts a card may run with another environment than the worker that runs
    it. The job claims as the WORKER: a card that worker already holds (its scan's job, a run
    before) is worked, not lost to a name only the panel used — which no release frees."""
    from beeverforge import factory
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import view as tv

    # THE WORKER, deploy-a, already holds the card
    shared.forge(None).claim("10", Holder(deployment="deploy-a", run="r0"))

    # THE PANEL, in its own environment, starts the card by name
    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "the-panels-own-name")
    started: list[JobParams] = []

    async def connected():
        return _NoJobRuns(), None

    async def start_job(client, params):
        started.append(params)
        return "beeverforge-p-10"

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(tv, "start_job", start_job)
    monkeypatch.setattr(factory, "resolve_box_image", lambda project, sandbox: "img")
    outcome = await catalog._start_durable(
        ProjectRegistry().get("p"), "10", by=Actor(id="rob", display="Rob", via="panel"),
        sandbox="container", promote=False)
    assert outcome.ok, outcome.message
    assert "the-panels-own-name" not in started[0].model_dump_json(), "no name crosses processes"

    # THE WORKER RUNS WHAT THE PANEL STARTED
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=ACTIVITIES):
        done = await (await _job(env, "beeverforge-p-10", params=started[0])).result()

    assert done.state == JobState.DONE, done.note
    assert CALLS["beeverforge-p-10"][0] == "claim_card"
    assert CALLS["beeverforge-p-10"].count("run_job") == 1
    assert CALLS["beeverforge-p-10"].count("release_claim") == 1
    assert shared.refs == {}, "the worker's claim, released at the job's end (#750)"


async def test_the_live_worker_answers_the_id_it_claims_as(env, monkeypatch):
    """Doctor's question, asked through the engine and answered by the REAL activity on the worker,
    in the worker's environment: the id its claims name, and whether it is configured."""
    from beeverforge.runtime.temporal import TASK_QUEUE
    from beeverforge.runtime.temporal import view as tv
    from beeverforge.runtime.temporal.workflow import DeploymentProbeWorkflow

    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "eu-west")
    async with Worker(env.client, task_queue=TASK_QUEUE, workflows=[DeploymentProbeWorkflow],
                      activities=[act.the_claim_id]):
        assert await tv.worker_claim_id(env.client) == ("eu-west", True)

        monkeypatch.delenv("BEEVERFORGE_DEPLOYMENT")
        monkeypatch.setenv("TEMPORAL_NAMESPACE", "default")
        assert await tv.worker_claim_id(env.client) == ("default/beeverforge-jobs", False)


def test_the_deployment_probe_is_registered_on_the_worker():
    from beeverforge.runtime.temporal.worker import WORKER_ACTIVITIES

    assert act.the_claim_id in WORKER_ACTIVITIES


def test_the_real_worker_registers_the_deployment_probe_workflow(monkeypatch):
    """`worker.main()` booted with the engine faked: the worker on this deployment's queue runs
    `DeploymentProbeWorkflow`. Without it no worker answers doctor's question, and the panel's
    doctor refuses every shared board, the ones set up correctly included."""
    from beeverforge.runtime.temporal import TASK_QUEUE, schedule
    from beeverforge.runtime.temporal.workflow import DeploymentProbeWorkflow
    from tests.test_an_openfactory_0_7_deployments_temporal_work_is_picked_up import (
        _boot_faked,
        _decided_upgrade,
        _Worker,
    )

    worker = _boot_faked(monkeypatch)
    monkeypatch.setattr(schedule, "decide_former", _decided_upgrade, raising=False)
    asyncio.run(asyncio.wait_for(worker.main(), timeout=10))

    ours = [w for w in _Worker.built if w.kwargs.get("task_queue") == TASK_QUEUE]
    assert ours, "no worker was built on this deployment's queue"
    assert DeploymentProbeWorkflow in ours[0].kwargs["workflows"]
    assert act.the_claim_id in ours[0].kwargs["activities"]


# ── what starts a job stamps whether it claims ────────────────────────────────────────

class _Starter:
    def __init__(self) -> None:
        self.params: list[JobParams] = []

    async def start_workflow(self, name, params, **kw):
        self.params.append(params)


@pytest.mark.parametrize("on", [True, False])
def test_the_poller_stamps_whether_the_board_is_shared(monkeypatch, on):
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal.io import StartJobsInput

    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "eu-west")
    monkeypatch.setenv("BEEVERFORGE_OWN_WORK", "1")  # the worktree box may run a durable job
    ProjectRegistry().add(Project(name="p", repo_path="/tmp/p", shared_board=on,
                                  tracker=ProviderRef(kind="github", repo="acme/app")))
    engine = _Starter()
    monkeypatch.setattr(act, "engine_client", lambda: engine)
    monkeypatch.setattr(act, "_resolved_image", lambda project, sandbox: "img")

    asyncio.run(act.start_jobs(StartJobsInput(project="p", issues=["10"], sandbox="worktree")))

    assert [p.shared_board for p in engine.params] == [on]
    assert "eu-west" not in engine.params[0].model_dump_json(), "the worker names itself"


# ── the scan leaves a card another deployment claimed in the column ─────────────────────────────

QUEUE = "TO-DO"


def _a_board_with_three_cards(monkeypatch, tmp_path, *, shared_board: bool):
    """`shop` on the local row — its board, tracker and forge — with #1–#3 in TO-DO."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")  # nothing to prove (ADR-0037 D5)
    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "deploy-a")
    monkeypatch.delenv("BEEVERFORGE_JOBS_PER_PROJECT", raising=False)
    registry = ProjectRegistry()
    registry.add(Project(name="shop", repo_path=str(tmp_path), language="en",
                         shared_board=shared_board,
                         tracker=ProviderRef(kind="local", repo="shop", options={})))
    project = registry.get("shop")
    LocalBoardSetup().create(project=project, owner="", title="shop", token=None)
    tracker = build_tracker(project)
    assert [tracker.create_ticket(title=t, body="x") for t in "abc"] == ["#1", "#2", "#3"]
    board = build_board(project)
    for n in ("1", "2", "3"):
        assert board.set_column(issue=n, issue_url="", name=QUEUE) is True
    return project


def _scan(monkeypatch, free: int) -> list[str]:
    from beeverforge.runtime.temporal.io import ScanInput

    async def floor_free():
        return free

    async def nobody_running(project_name, admitted, **_):
        return admitted

    monkeypatch.setattr(act, "_floor_free", floor_free)
    monkeypatch.setattr(act, "_within_the_projects_lane", nobody_running)
    return asyncio.run(act.scan_todo(ScanInput(project="shop", board_owner="", board_number="",
                                               pickup_status=QUEUE)))


def _claimed(project, card: str, deployment: str) -> None:
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.runtime import claims

    claims.claim(project, card, Holder(deployment=deployment, run="r"),
                 forge=build_forge(project))


def test_a_card_another_deployment_claimed_is_not_started_nor_counted(monkeypatch, tmp_path):
    """#1 is claimed by `deploy-b`, #2 by this deployment, #3 by nobody. With one slot free, #2
    takes it: the held #1 does not count against the floor."""
    project = _a_board_with_three_cards(monkeypatch, tmp_path, shared_board=True)
    _claimed(project, "1", "deploy-b")
    _claimed(project, "2", "deploy-a")

    assert _scan(monkeypatch, free=1) == ["2"]
    assert _scan(monkeypatch, free=3) == ["2", "3"]


def test_with_shared_board_off_the_scan_makes_no_call_for_claims(monkeypatch, tmp_path):
    """Off, a card claimed elsewhere is still picked up (nothing reads the claim), and the scan
    builds no forge at all — the count the pickup made before the setting existed."""
    project = _a_board_with_three_cards(monkeypatch, tmp_path, shared_board=False)
    _claimed(project, "1", "deploy-b")
    built: list[object] = []
    real = act._forge_for
    monkeypatch.setattr(act, "_forge_for", lambda p: built.append(p) or real(p))

    assert _scan(monkeypatch, free=3) == ["1", "2", "3"]
    assert built == []


def test_a_shared_board_on_a_forge_that_cannot_claim_starts_nothing(monkeypatch, tmp_path, caplog):
    class NoAtomicCreate:
        display_name = "Gitea"

    _a_board_with_three_cards(monkeypatch, tmp_path, shared_board=True)
    monkeypatch.setattr(act, "_forge_for", lambda p: NoAtomicCreate())
    caplog.set_level(logging.WARNING)

    assert _scan(monkeypatch, free=3) == []
    assert any("BEEVERFORGE_SHARED_BOARD_REFUSED" in r.getMessage()
               and "Gitea reports claims: unsupported" in r.getMessage() for r in caplog.records)


def test_a_claim_that_cannot_be_read_leaves_the_card_to_its_jobs_own_claim(monkeypatch, tmp_path):
    class Unreadable:
        def claim(self, card, holder, *, repo=""):
            raise AssertionError("a scan never claims")

        def claim_holder(self, card, *, repo=""):
            raise RuntimeError("the forge did not answer")

    _a_board_with_three_cards(monkeypatch, tmp_path, shared_board=True)
    monkeypatch.setattr(act, "_forge_for", lambda p: Unreadable())

    assert _scan(monkeypatch, free=3) == ["1", "2", "3"]


def test_the_claim_activity_is_registered_on_the_worker():
    """A workflow that calls an activity the worker does not know fails at the moment it asks."""
    from beeverforge.runtime.temporal.worker import WORKER_ACTIVITIES

    assert act.claim_card in WORKER_ACTIVITIES



@pytest.mark.parametrize("on", [True, False])
def test_a_card_started_by_name_claims_like_the_pollers(monkeypatch, on):
    """The panel's and the CLI's durable `start` is a door too: its job claims like the poller's."""
    from beeverforge import factory
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import view as tv

    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "eu-west")
    ProjectRegistry().add(Project(name="p", repo_path="/tmp/p", shared_board=on,
                                  tracker=ProviderRef(kind="github", repo="acme/app")))
    started: list[JobParams] = []

    async def connected():
        return _NoJobRuns(), None

    async def start_job(client, params):
        started.append(params)
        return "beeverforge-p-10"

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(tv, "start_job", start_job)
    monkeypatch.setattr(factory, "resolve_box_image", lambda project, sandbox: "img")

    outcome = asyncio.run(catalog._start_durable(
        ProjectRegistry().get("p"), "10", by=Actor(id="rob", display="Rob", via="panel"),
        sandbox="container", promote=False))

    assert outcome.ok, outcome.message
    assert [p.shared_board for p in started] == [on]
    assert "eu-west" not in started[0].model_dump_json(), "the worker names itself, not the panel"


# ── a job that does not run on the engine is refused on a shared board ──────────────────────────
#
# THE CLAIM IS THE DURABLE JOB'S FIRST STEP. A card started without the engine — the panel's
# `start` with `durable` off, `beeverforge run`, `beeverforge poll` — would be worked by a process
# that claims nothing, so a shared board refuses it in one sentence naming `shared_board` and the
# remedy, before anything is spawned or worked.

def _a_shared_project(on: bool) -> None:
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().add(Project(name="p", repo_path="/tmp/p", shared_board=on,
                                  tracker=ProviderRef(kind="github", repo="acme/app")))


@pytest.mark.parametrize("on", [True, False])
def test_a_card_started_without_the_engine_is_refused_on_a_shared_board(monkeypatch, tmp_path, on):
    import subprocess as sp

    from beeverforge import factory, paths
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor
    from beeverforge.runtime import start_scope

    _a_shared_project(on)
    spawned: list[list[str]] = []
    monkeypatch.setattr(factory, "resolve_box_image", lambda project, sandbox: "img")
    monkeypatch.setattr(paths, "project_log_dir", lambda project: tmp_path)
    monkeypatch.setattr(start_scope, "refusal", lambda project, ref: "")
    monkeypatch.setattr(sp, "Popen", lambda argv, **kw: spawned.append(argv))

    outcome = asyncio.run(catalog._start(project="p", issue="10", sandbox="worktree",
                                         by=Actor(id="rob", display="Rob", via="panel")))

    if on:
        assert not outcome.ok and spawned == []
        assert "shared_board" in outcome.message and "durabl" in outcome.message
    else:
        assert outcome.ok and len(spawned) == 1


@pytest.mark.parametrize("verb", [["run", "p", "10"], ["poll", "p"]])
def test_the_attended_verbs_refuse_a_shared_board(monkeypatch, verb):
    from typer.testing import CliRunner

    from beeverforge import cli

    _a_shared_project(True)
    monkeypatch.setattr(cli, "_drive_one", lambda *a, **kw: pytest.fail("a card was worked"))
    monkeypatch.setattr("beeverforge.adapters.board.build_board",
                        lambda *a, **kw: pytest.fail("the board was read"))

    out = CliRunner().invoke(cli.app, verb)

    assert out.exit_code == 1, out.output
    assert "shared_board" in out.output and "durabl" in out.output
