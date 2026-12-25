"""With more than one lane, a repository's changes merge one at a time, each on the base the one
before it left (#1324, ADR-0064).

WHAT HAPPENED WITHOUT IT. Two jobs could each rebase, run their gates and merge on their own. A
merge that landed between another job's rebase and its merge left that job on a base nothing had
validated it against, which ADR-0003 says never happens.

Four halves: the line and the jobs in it (the real workflows, on a server that skips time, with
the ordered and the interleaved cases driven by fakes that never wait on a clock), the pass of a job
that has the turn (the real runner on real git), who waits at all (the lane), and the two-lane
project of `testing/local_flow.py`, with nothing faked between the poller and the base.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import asyncio
import subprocess
from datetime import timedelta
from types import SimpleNamespace

import pytest
import test_a_person_gated_pull_request_hears_an_adjust as people
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import (
    ConflictPassInput,
    JobParams,
    MergeCheckInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.merge_turn import (
    MergeTurnWorkflow,
    Turn,
    TurnInput,
    the_job_still_runs,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow, KnowledgeRefreshWorkflow
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    FIRST,
    THE_BASES,
    Box,
    Builder,
    _a_git_that_knows_nobody,
    _base_moves,
    _branch_tip,
    _git,
    git_bed,
    the_job,
    world,
)
from tests.test_the_merge_watch_gives_a_conflict_a_pass import (
    PR,
    Armed,
    _cannot_be_ended,
    _the_end,
)
from tests.test_what_a_pass_writes_at_the_merge_is_read_before_it_merges import Reader, _verdict

pytestmark = pytest.mark.owns_its_engine

LINE = "beeverforge-merge-turn-acme/app"


# ── the line, and the jobs in it ───────────────────────────────────────────────────────────────

@pytest.fixture
async def env(monkeypatch):
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    monkeypatch.setattr(acts, "engine_client", lambda: e.client)
    try:
        yield e
    finally:
        await e.shutdown()


def _pr(issue: str) -> str:
    return f"https://forge/pr/{issue}"


class Floor:
    """What the fakes below did, in order, and how each is told to answer."""

    def __init__(self) -> None:
        self.did: list[tuple[str, str]] = []
        self.runs: list[RunJobInput] = []
        self.merged: set[str] = set()
        self.refuses_asks = 0
        self.asking = asyncio.Lock()        # see `mock_ask`
        self.in_turn = True
        self.passes = lambda inp: None        # an answer of its own for one pass, else it merges
        self.withdraws = lambda inp: None
        self.forces = lambda inp: True         # whether a pinned force merge lands
        self.checks: dict[str, CiDecision] = {}    # what the checks of a pull request say
        self.holds: dict[str, asyncio.Event] = {}  # a pass waits here between rebase and merge
        self.stopped: set[str] = set()              # a pass a terminated job never got back
        self.look: asyncio.Event | None = None      # hold the line's first look until it is due
        self.passes_seen: list[ConflictPassInput] = []
        self.forced_heads: list[str] = []
        self.base: set[str] = set()
        self.validated: dict[str, list[frozenset[str]]] = {}
        self.run_job = lambda inp, turn: RunResult(
            ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=_pr(inp.issue),
            branch=f"beeverforge/{inp.issue}", auto_merge=True, merges_in_turn=turn)
        self._changed = asyncio.Event()

    def note(self, what: str, who: str) -> None:
        self.did.append((what, who))
        changed, self._changed = self._changed, asyncio.Event()
        changed.set()

    async def until(self, what: str, predicate, *, timeout: float = 30.0) -> None:
        async def wait() -> None:
            while not predicate():
                changed = self._changed
                if predicate():
                    return
                await changed.wait()
        try:
            await asyncio.wait_for(wait(), timeout)
        except TimeoutError:
            raise AssertionError(f"{what} never happened: {self.did}") from None


FLOOR = Floor()


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    FLOOR.runs.append(inp)
    turn = FLOOR.in_turn and inp.merges_in_turn
    if not turn:
        FLOOR.merged.add(_pr(inp.issue))
    return FLOOR.run_job(inp, turn)


@activity.defn(name="settle_conflict")
async def mock_settle(inp: ConflictPassInput) -> RunResult:
    FLOOR.note("begins", inp.issue)
    FLOOR.passes_seen.append(inp)
    assert inp.in_turn
    if (held := FLOOR.holds.get(inp.issue)) is not None:
        await held.wait()
    if inp.issue in FLOOR.stopped:
        FLOOR.note("cancels", inp.issue)
        raise asyncio.CancelledError
    said = FLOOR.passes(inp)
    if asyncio.iscoroutine(said):
        said = await said
    if said is not None:
        FLOOR.note("stops", inp.issue)
        return said
    FLOOR.merged.add(inp.pr_url)
    FLOOR.note("merges", inp.issue)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False, auto_merge=True)


@activity.defn(name="check_pr_status")
async def mock_status(inp: MergeCheckInput) -> str:
    return "merged" if inp.pr_url in FLOOR.merged else "open"


@activity.defn(name="ask_for_the_merge_turn")
async def mock_ask(inp: TurnInput) -> str:
    """The real ask, with the project's registry left out."""
    if FLOOR.refuses_asks:
        FLOOR.refuses_asks -= 1
        raise ApplicationError("the engine is not answering")
    FLOOR.note("asks", inp.issue)
    # One ask at a time: the test server's signal-with-start is not atomic, as the engine's is.
    # Two that find no line yet both start it, one raises WorkflowAlreadyStartedError, which is
    # reported by nobody and is asked again only when the activity's minute of REAL time is over.
    async with FLOOR.asking:
        await activity.client().start_workflow(
            "MergeTurnWorkflow", id=LINE, task_queue=gate.TQ, args=[[]],
            start_signal="ask", start_signal_args=[inp.turn])
    return LINE


@activity.defn(name="withdraw_the_merge")
async def mock_withdraw(inp: MergeCheckInput) -> None:
    FLOOR.note("withdraws", inp.pr_url.rsplit("/", 1)[-1])
    FLOOR.withdraws(inp)


@activity.defn(name="read_ci_checks")
async def mock_checks(inp: MergeCheckInput) -> CiDecision:
    return FLOOR.checks.get(inp.pr_url, gate._CI[0])


STILL_RUNS = the_job_still_runs


@activity.defn(name="the_job_still_runs")
async def mock_still_runs(turn: Turn) -> bool:
    if FLOOR.look is not None:
        await FLOOR.look.wait()
    return await STILL_RUNS(turn)


@activity.defn(name="force_merge_pr")
async def mock_force_merge(inp: MergeCheckInput) -> bool:
    FLOOR.forced_heads.append(inp.head)
    landed = FLOOR.forces(inp)
    if landed:
        FLOOR.merged.add(inp.pr_url)
    FLOOR.note("forces", inp.pr_url.rsplit("/", 1)[-1])
    return landed


_OURS = [mock_run_job, mock_settle, mock_status, mock_ask, mock_withdraw, mock_checks,
         mock_force_merge, mock_still_runs]


def _named(one) -> str:
    return getattr(one, "__temporal_activity_definition").name


MOCKS = [*(m for m in people.MOCKS if _named(m) not in {_named(o) for o in _OURS}), *_OURS]


@pytest.fixture(autouse=True)
def _fresh():
    people._fresh.__wrapped__()
    gate._CI[0], gate._MSTATE[0] = people.QUIET, "blocked"
    FLOOR.__init__()


def _worker(env, *, unsandboxed: bool = False):
    return Worker(env.client, task_queue=gate.TQ, activities=MOCKS,
                  workflows=[JobWorkflow, MergeTurnWorkflow, KnowledgeRefreshWorkflow],
                  **({"workflow_runner": UnsandboxedWorkflowRunner(),
                      "max_cached_workflows": 0} if unsandboxed else {}))


async def _job(env, issue: str):
    return await env.client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue=issue, promote=False,
                                   merge_deadline_days=3650, impediment_deadline_days=1),
        id=f"wf-{issue}", task_queue=gate.TQ)


async def _seen(what: tuple[str, str]) -> None:
    await FLOOR.until(f"{what} never happened", lambda: what in FLOOR.did)


async def _stopped(h, env, *, step: timedelta = timedelta(seconds=1)) -> dict:
    """The job parked, and what it says."""
    for _ in range(200):
        if parked := await h.query(JobWorkflow.awaiting_action):
            return parked
        await env.sleep(step)
    raise AssertionError(f"it never parked: {FLOOR.did}")


def _did(*words: str) -> list[tuple[str, str]]:
    return [(what, who) for what, who in FLOOR.did if what in words]


async def test_each_change_is_put_on_the_base_and_merged_before_the_next_one_begins(env):
    for issue in ("11", "12", "13"):
        FLOOR.holds[issue] = asyncio.Event()
    async with _worker(env):
        jobs = [await _job(env, n) for n in ("11", "12", "13")]
        await FLOOR.until("all three jobs asked for the turn", lambda: sum(
            what == "asks" for what, _ in FLOOR.did) == 3)
        # every workflow has acted on the line; the first pass is held open between rebase and
        # merge, and no other job's pass has begun beside it
        await env.sleep(timedelta(seconds=1))
        started = _did("begins", "merges")
        assert [what for what, _ in started] == ["begins"], FLOOR.did
        for _ in range(3):
            await FLOOR.until("a turn's pass to begin", lambda: any(
                what == "begins" and ("merges", who) not in FLOOR.did
                for what, who in FLOOR.did))
            pending = [who for what, who in FLOOR.did
                       if what == "begins" and ("merges", who) not in FLOOR.did]
            assert len(pending) == 1, FLOOR.did
            FLOOR.holds[pending[0]].set()
            await FLOOR.until(f"#{pending[0]} merged",
                              lambda who=pending[0]: ("merges", who) in FLOOR.did)
        ended = [await _the_end(h) for h in jobs]

    assert {r.state for r in ended} <= {JobState.MERGED, JobState.DONE}
    did = _did("begins", "merges")
    assert len(did) == 6, did
    for begins, merges in zip(did[::2], did[1::2], strict=True):
        assert (begins[0], merges[0]) == ("begins", "merges") and begins[1] == merges[1], did


async def test_a_merge_that_lands_between_the_turn_rebase_and_merge_is_validated_again(env):
    """The fake pass stands in for the real merge step: it validates on the base it rebased
    onto, a merge then lands between that rebase and its merge, and it validates again on the
    base the merge left. The other job waits for the turn and sees the base both left."""
    FLOOR.base = {"base.txt"}
    FLOOR.holds["11"] = asyncio.Event()

    def passes(inp):
        if inp.issue == "11":
            FLOOR.validated["11"] = [frozenset(FLOOR.base)]
            FLOOR.base = FLOOR.base | {"outside.txt"}
            FLOOR.validated["11"].append(frozenset(FLOOR.base))
        else:
            FLOOR.validated[inp.issue] = [frozenset(FLOOR.base)]
        return None
    FLOOR.passes = passes
    async with _worker(env):
        first = await _job(env, "11")
        await _seen(("begins", "11"))
        second = await _job(env, "12")
        await _seen(("asks", "12"))
        assert ("begins", "12") not in FLOOR.did
        FLOOR.holds["11"].set()
        ended = [await _the_end(h) for h in (first, second)]

    assert {r.state for r in ended} <= {JobState.MERGED, JobState.DONE}
    assert FLOOR.validated == {
        "11": [frozenset({"base.txt"}), frozenset({"base.txt", "outside.txt"})],
        "12": [frozenset({"base.txt", "outside.txt"})]}
    assert _did("merges") == [("merges", "11"), ("merges", "12")]


async def test_a_job_stopped_while_its_turn_pass_runs_gives_its_turn_to_the_next(env, monkeypatch):
    """Terminated while the in-turn settle pass is still running: the pass returns nothing, and
    after the line looks at its first job it finds the run over and the next job merges."""
    from beeverforge.runtime.temporal import merge_turn

    monkeypatch.setattr(merge_turn, "_LOOKS_EVERY", timedelta(0))
    FLOOR.holds["11"] = asyncio.Event()
    FLOOR.look = asyncio.Event()
    async with _worker(env, unsandboxed=True):
        first = await _job(env, "11")
        await _seen(("begins", "11"))
        second = await _job(env, "12")
        await _seen(("asks", "12"))
        assert ("begins", "12") not in FLOOR.did
        await first.terminate("the engine stopped it while its pass ran")
        FLOOR.stopped.add("11")
        FLOOR.look.set()
        FLOOR.holds["11"].set()
        await _seen(("cancels", "11"))
        assert (await _the_end(second)).state in (JobState.MERGED, JobState.DONE)

    assert _did("merges") == [("merges", "12")]


async def test_a_job_stopped_halfway_gives_its_turn_to_the_next(env):
    """Between its rebase and its merge, which waits for its checks: it says nothing, and the line
    finds its run over."""
    FLOOR.passes = lambda inp: _armed(inp) if inp.issue == "11" else None
    async with _worker(env):
        first = await _job(env, "11")
        await _seen(("stops", "11"))
        second = await _job(env, "12")
        await _seen(("asks", "12"))
        assert ("begins", "12") not in FLOOR.did
        await first.terminate("the engine stopped it")
        assert (await _the_end(second)).state in (JobState.MERGED, JobState.DONE)

    assert _did("merges") == [("merges", "12")]


async def test_a_named_check_settles_the_change_in_its_turn_after_the_pass_puts_it_on_the_base(
        env):
    """A change the factory's own review did not verify, held by a named check alone, is put on
    the latest base by a turn pass that does not merge, then lands by the forge's force at the
    head the named check passed on, while the job still holds its turn."""
    from tests.test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop import (
        _not_verified,
    )

    head = "b" * 40
    FLOOR.run_job = lambda inp, turn: RunResult(
        ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=_pr(inp.issue),
        branch=f"beeverforge/{inp.issue}", auto_merge=False, merges_in_turn=turn,
        review=_not_verified())
    FLOOR.checks[_pr("11")] = CiDecision(verdict="success")
    gate._MSTATE[0] = f"settled@{head}"

    def passes(inp):
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True, auto_merge=False)
    FLOOR.passes = passes
    async with _worker(env):
        result = await _the_end(await _job(env, "11"))

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert [(p.auto, p.in_turn, p.unread) for p in FLOOR.passes_seen] == [(False, True, False)]
    assert FLOOR.forced_heads == [head]
    assert [what for what, _ in FLOOR.did] == ["asks", "begins", "stops", "forces"], FLOOR.did


async def test_a_named_check_with_no_armed_merge_leaves_its_turn_without_a_withdraw(env):
    """Its turn pass ran with `auto=False`, so no automatic merge is armed; when the line asks it
    to let others pass, it leaves without withdrawing a merge that is not there, even if the
    forge would refuse that order."""
    from tests.test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop import (
        _not_verified,
    )

    head = "b" * 40

    def runs(inp, turn):
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=_pr(inp.issue),
                         branch=f"beeverforge/{inp.issue}", auto_merge=inp.issue != "11",
                         merges_in_turn=turn,
                         review=_not_verified() if inp.issue == "11" else None)
    FLOOR.run_job = runs
    FLOOR.checks[_pr("11")] = CiDecision(verdict="success")
    FLOOR.forces = lambda inp: False
    gate._MSTATE[0] = f"settled@{head}"
    FLOOR.passes = lambda inp: (
        RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                  code_changed=True, auto_merge=False) if inp.issue == "11" else None)

    def withdraws(inp):
        raise ApplicationError("the forge refused", non_retryable=True)
    FLOOR.withdraws = withdraws
    async with _worker(env):
        first = await _job(env, "11")
        await _seen(("stops", "11"))
        second = await _job(env, "12")
        await _seen(("asks", "12"))
        for _ in range(40):
            await env.sleep(timedelta(minutes=10))
            if ("merges", "12") in FLOOR.did:
                break
        merged = ("merges", "12") in FLOOR.did
        if merged:
            assert (await _the_end(second)).state in (JobState.MERGED, JobState.DONE)
        await first.terminate("the test is over")

    assert ("withdraws", "11") not in FLOOR.did, FLOOR.did
    assert merged, FLOOR.did


async def test_a_job_that_cannot_take_its_place_does_not_merge_and_says_why(env):
    FLOOR.refuses_asks = 6
    async with _worker(env):
        h = await _job(env, "11")
        note = (await _stopped(h, env, step=timedelta(minutes=1)))["note"]
        assert _did("begins", "merges") == []
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", None])
        assert (await _the_end(h)).state in (JobState.MERGED, JobState.DONE)

    assert "could not put it in its repository's line to merge" in note
    assert "the engine is not answering" in note and "then resume" in note
    assert "\n" not in note and len(FLOOR.runs) == 1, "a resume built the card again"
    assert _did("asks", "merges") == [("asks", "11"), ("merges", "11")]


async def test_a_re_ask_that_fails_gives_up_the_jobs_place_in_the_line(env):
    """A job already waiting behind another whose 15-minute re-ask fails parks without its place:
    the line drops it, and the next job goes on after the first one leaves."""
    FLOOR.passes = lambda inp: _armed(inp) if inp.issue == "11" else None
    async with _worker(env):
        first = await _job(env, "11")
        await _seen(("stops", "11"))
        second = await _job(env, "12")
        await _seen(("asks", "12"))
        FLOOR.refuses_asks = 6
        note = (await _stopped(second, env, step=timedelta(minutes=1)))["note"]
        line = await env.client.get_workflow_handle(LINE).query("line")
        assert line == ["11"], line
        third = await _job(env, "13")
        await _seen(("asks", "13"))
        FLOOR.merged.add(_pr("11"))
        assert (await _the_end(first)).state in (JobState.MERGED, JobState.DONE)
        for _ in range(200):
            if ("merges", "13") in FLOOR.did:
                break
            await env.sleep(timedelta(seconds=1))
        merges = _did("merges")
        await second.terminate("the test is over")
        if ("merges", "13") not in FLOOR.did:
            await third.terminate("the test is over")

    assert "could not put it in its repository's line to merge" in note
    assert ("merges", "13") in merges, FLOOR.did


async def test_an_ask_that_fails_once_is_made_again(env):
    FLOOR.refuses_asks = 2
    async with _worker(env):
        assert (await _the_end(await _job(env, "11"))).state in (JobState.MERGED, JobState.DONE)
    assert _did("asks", "merges") == [("asks", "11"), ("merges", "11")]


def _loses_its_worker(inp):
    raise ApplicationError("Worker is shutting down", type="WorkerShutdown", non_retryable=True)


async def test_a_pass_whose_worker_went_is_made_again_in_the_same_turn_and_reads_first(env):
    """An install in the middle of a turn is no question for a person (#1125), and what the pass
    may have pushed before it went has been read by nobody."""
    asked = []

    def passes(inp):
        asked.append((inp.auto, inp.unread, inp.attempt))
        return _loses_its_worker(inp) if len(asked) == 1 else None
    FLOOR.passes = passes
    async with _worker(env):
        assert (await _the_end(await _job(env, "11"))).state in (JobState.MERGED, JobState.DONE)

    assert asked == [(True, False, 1), (True, True, 2)]
    assert _did("asks") == [("asks", "11")], "the job left the line"


def _held(inp):
    return RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD, pr_url=inp.pr_url,
                     note="the gates failed", merge_refused=True, code_changed=False)


async def test_a_job_that_waits_for_a_person_lets_the_next_one_merge(env):
    FLOOR.passes = lambda inp: _held(inp) if inp.issue == "11" else None
    async with _worker(env):
        first = await _job(env, "11")
        await _stopped(first, env)
        await _job(env, "12")
        # BY STEPS, never by waiting for the second job's end: that lets the server skip to the
        # next timer, and the only one left can be the limit of the first job's wait for a person
        for _ in range(200):
            if ("merges", "12") in FLOOR.did:
                break
            await env.sleep(timedelta(seconds=1))
        FLOOR.passes = lambda inp: None
        await first.signal(JobWorkflow.act_on_impediment, args=["resume", None])
        assert (await _the_end(first)).state in (JobState.MERGED, JobState.DONE)

    assert _did("merges") == [("merges", "12"), ("merges", "11")]
    assert _did("asks") == [("asks", "11"), ("asks", "12"), ("asks", "11")]


async def test_a_job_that_asks_a_person_about_a_check_lets_the_next_one_merge(env):
    """Its merge is armed, and a check only a person settles keeps it from landing. That question
    is asked inside the merge watch, which is no place to keep the repository's turn: the merge it
    armed is withdrawn, and the next job merges at once, not when the line is asked to let go."""
    FLOOR.passes = lambda inp: _armed(inp) if inp.issue == "11" else None
    FLOOR.checks[_pr("11")] = CiDecision(
        verdict="failure", action="ask", checks=["review"], why="process",
        note="the review check is settled by a person")
    async with _worker(env):
        first = await _job(env, "11")
        parked = await _stopped(first, env)
        await _job(env, "12")
        # BY STEPS, as above: the line is asked to let go only after hours
        for _ in range(200):
            if ("merges", "12") in FLOOR.did:
                break
            await env.sleep(timedelta(seconds=1))
        await first.terminate("the test is over")

    assert "review" in str(parked), parked
    assert _did("withdraws", "merges") == [("withdraws", "11"), ("merges", "12")], FLOOR.did


def _armed(inp):
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False, auto_merge=True)


async def test_a_skip_after_an_armed_merge_withdraws_it_before_the_job_ends(env):
    """A person discards the pull request after the turn pass left its merge armed: the turn is
    cleared and the armed merge withdrawn before the job ends, never released beside it."""
    from gate_answers import answer_merge_gate

    FLOOR.passes = lambda inp: _armed(inp) if inp.issue == "11" else None
    async with _worker(env):
        h = await _job(env, "11")
        await _seen(("stops", "11"))
        await answer_merge_gate(h, "discard", "", "ana")
        result = await _the_end(h)

    assert result.state is JobState.SKIPPED, result.note
    assert ("withdraws", "11") in FLOOR.did, FLOOR.did
    assert [what for what, _ in FLOOR.did if what in ("withdraws", "merges")] == ["withdraws"]


@pytest.mark.parametrize("withdrawn", [True, False])
async def test_a_merge_that_hangs_lets_the_next_one_pass_unless_it_may_still_land(env, withdrawn):
    """Its checks never report. After two hours it is asked to let the others pass: its automatic
    merge is withdrawn first, and one that could not be keeps the turn."""
    FLOOR.passes = lambda inp: _armed(inp) if inp.issue == "11" else None

    def withdraws(inp):
        if not withdrawn:
            raise ApplicationError("the forge refused", non_retryable=True)
    FLOOR.withdraws = withdraws
    async with _worker(env):
        first = await _job(env, "11")
        await _seen(("stops", "11"))
        second = await _job(env, "12")
        await _seen(("asks", "12"))
        for _ in range(40):
            await env.sleep(timedelta(minutes=10))
            if ("merges", "12") in FLOOR.did:
                break
        assert (("merges", "12") in FLOOR.did) is withdrawn, FLOOR.did
        assert ("withdraws", "11") in FLOOR.did
        FLOOR.merged.add(_pr("11"))
        for h in (first, second):
            assert (await _the_end(h)).state in (JobState.MERGED, JobState.DONE)


async def test_a_turn_given_to_a_place_the_job_left_is_not_taken():
    from beeverforge.runtime.temporal.workflow import JobWorkflow as Job

    job = SimpleNamespace(_turn=Turn(workflow_id="w", run_id="r", card="11", number=2),
                          _my_turn=False)
    Job.merge_turn(job, 1)
    assert job._my_turn is False
    Job.merge_turn(job, 2)
    assert job._my_turn is True


# ── who waits: the lane, and a job begun before this ───────────────────────────────────────────

@pytest.mark.parametrize(("lane", "asked", "waits"), [(1, True, False), (2, True, True),
                                                      (2, False, False)],
                         ids=["one lane", "two lanes", "a job begun before"])
def test_only_a_job_of_two_lanes_that_can_wait_leaves_its_merge(lane, asked, waits):
    project = SimpleNamespace(lane=lane)
    inp = RunJobInput(project="p", issue="11", merges_in_turn=asked)
    assert acts._in_its_turn(project, inp) is waits
    assert bool(acts._the_turn_env(acts._in_its_turn(project, inp))) is waits


@pytest.mark.parametrize("unread", [True, False])
def test_a_box_hands_its_job_the_turn_and_whether_the_branch_was_read(monkeypatch, unread):
    from beeverforge.runtime import boxed_job

    asked: dict = {}
    runner = SimpleNamespace(
        settle_a_conflict=lambda issue, pr, **more: asked.update(more, issue=issue, pr=pr))
    monkeypatch.setattr("beeverforge.factory.build_runner", lambda *a, **k: runner)
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *a, **k: None)
    monkeypatch.setattr(boxed_job, "_register", lambda cfg, workdir, token: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *a: None)
    for name, value in {"BEEVERFORGE_PR": PR, "BEEVERFORGE_CONFLICT": "auto",
                        "BEEVERFORGE_UNREAD": "1" if unread else ""}.items():
        monkeypatch.setenv(name, value)
    boxed_job.run_conflict_pass(
        boxed_job.BoxConfig(project="p", issue="41", repo="acme/app", merges_in_turn=True),
        workdir=None, token=None)

    assert asked == {"issue": "41", "pr": PR, "auto": True, "decided_from": None,
                     "may_start_over": False, "in_turn": True, "unread": unread}


async def test_with_one_lane_the_run_merges_and_no_line_is_asked_for(env):
    FLOOR.in_turn = False                # as the run answers for a lane of one
    async with _worker(env):
        assert (await _the_end(await _job(env, "11"))).state in (JobState.MERGED, JobState.DONE)
    assert FLOOR.did == []


async def test_a_job_begun_before_this_merges_in_its_run(env, monkeypatch):
    from temporalio import workflow as tw

    from beeverforge.runtime.temporal.workflow import _MERGES_IN_ITS_TURN

    before = tw.patched
    monkeypatch.setattr(tw, "patched", lambda name: name != _MERGES_IN_ITS_TURN and before(name))
    async with _worker(env):
        assert (await _the_end(await _job(env, "11"))).state in (JobState.MERGED, JobState.DONE)
    assert [r.merges_in_turn for r in FLOOR.runs] == [False] and FLOOR.did == []


# ── the pass of the job that has the turn, on real git ─────────────────────────────────────────

class MovesAgain(Box):
    """Somebody merges while the gates run: after the first rebase, `later` lands on the base."""

    later: tuple[dict[str, str], ...] = ()

    def rebase_onto_base(self, *, workspace, base, remote_url=None) -> str:
        said = super().rebase_onto_base(workspace=workspace, base=base, remote_url=remote_url)
        self.said = [*getattr(self, "said", []), said]
        if self.later:
            files, self.later = self.later[0], self.later[1:]
            other = workspace.path.parent / f"person-{len(self.later)}"
            other.mkdir()
            _base_moves(self.origin, other, files)
        return said


@pytest.fixture
def its_turn(tmp_path, world):
    """`its_turn(moved, *later)`: the card's run leaves its merge to its turn, the base then moves
    by `moved`, and once more after each rebase of the turn's pass by one of `later`. `left` is what
    a pass that never came back wrote on the branch."""
    def run(moved, *later, left=None, verdict=None, builder=None):
        first, _, _, _, origin = the_job(tmp_path, world, base_files=None, builder=Builder())
        first.forge, first.reviewer = forge, _ = Armed(), Reader(_verdict())
        one = first.run("#41", merges_in_turn=True)
        assert one.state is JobState.PR_OPEN and one.auto_merge and one.merges_in_turn, one.note
        assert forge.asked == [], "the run asked for its merge before its turn"
        if moved:
            _base_moves(origin, tmp_path, moved)
        if left:
            lost = tmp_path / "lost"
            _git("clone", "-q", "-b", "beeverforge/41", str(origin), str(lost), cwd=tmp_path)
            for name, text in left.items():
                (lost / name).write_text(text)
            _git("add", "-A", cwd=lost)
            _git("-c", "user.name=A Pass", "-c", "user.email=a@example.invalid", "commit", "-qm",
                 "what it wrote", cwd=lost)
            _git("push", "-q", "origin", "HEAD", cwd=lost)
        runner, _, _, _, _ = the_job(tmp_path, world, base_files=None,
                                     builder=builder or Builder())
        runner.sandbox = box = MovesAgain(root=tmp_path / "wt", origin=origin, base_files=None)
        box.later, runner.forge, runner.reviewer = later, forge, Reader(verdict or _verdict())
        gates: list[list[str]] = []
        validate = runner._validate

        def validated(ws, ticket, **more):
            if not more.get("only_read"):
                gates.append(sorted(f.name for f in ws.path.glob("?.txt")))
            return validate(ws, ticket, **more)
        runner._validate = validated
        result = runner.settle_a_conflict("#41", PR, auto=True, in_turn=True, unread=bool(left),
                                          decided_from=one.decision_inputs())
        return result, box, forge, gates, origin
    return run


def test_a_change_whose_base_did_not_move_merges_in_its_turn_with_no_gate_run_again(its_turn):
    result, box, forge, gates, _ = its_turn(None)

    assert result.state is JobState.PR_OPEN and result.auto_merge, result.note
    assert box.said == ["up_to_date"] and gates == []
    assert forge.asked == ["merge"]


@pytest.mark.parametrize(("left", "merges"), [
    ({"more.py": "MORE = 1\n"}, True), ({"more.py": "import os  # noqa: F401\n"}, False)],
    ids=["what it wrote is sound", "it added a suppression"])
def test_what_a_pass_that_never_came_back_pushed_is_read_before_it_merges(its_turn, left, merges):
    result, box, forge, _, _ = its_turn(None, left=left)

    assert box.said == ["up_to_date"]
    assert result.review is not None, "it merged on the verdict of the code before"
    assert (forge.asked == ["merge"]) is merges and (result.state is JobState.ON_HOLD) is not merges
    assert merges or "noqa" in result.note, result.note


def test_a_merge_that_lands_after_the_rebase_sends_the_job_back_to_rebase_and_validate(its_turn):
    result, box, forge, gates, origin = its_turn({"a.txt": "1\n"}, {"b.txt": "2\n"})

    assert result.auto_merge and result.code_changed, result.note
    assert box.said == ["rebased", "rebased", "up_to_date"]
    tip = _branch_tip(origin)
    assert gates == [["a.txt"], ["a.txt", "b.txt"]], "the gates did not run on each of the bases"
    assert _git("show", f"{tip}:b.txt", cwd=origin) == "2"
    _git("merge-base", "--is-ancestor", "main", tip, cwd=origin)
    assert forge.asked[-1] == "merge" and forge.asked.count("merge") == 1


def test_a_base_that_never_stands_still_is_not_merged_into(its_turn):
    result, _, forge, _, _ = its_turn(
        {"a.txt": "1\n"}, {"b.txt": "2\n"}, {"c.txt": "3\n"}, {"d.txt": "4\n"})

    assert result.state is JobState.ON_HOLD and "moved 3 times" in result.note
    assert "merge" not in forge.asked


def test_a_turn_pass_that_pushed_before_an_agent_outlived_goes_back_to_the_watch(its_turn):
    """It pushed one base's head and then a later rebase's builder could not be ended: the hold
    still says the merge was refused, so a resume goes back to the watch and not the builder."""
    result, box, forge, _, _ = its_turn(
        {"a.txt": "1\n"}, {"shared.py": THE_BASES}, builder=Builder([_cannot_be_ended]))

    assert result.state is JobState.ON_HOLD and "could not be ended" in result.note, result.note
    assert result.code_changed is True and box.pushed_tips
    assert result.merge_refused is True
    assert "merge" not in forge.asked


def test_every_shipped_forge_takes_the_withdraw_of_an_auto_merge_that_was_never_armed(monkeypatch):
    from beeverforge.adapters.forge.azure_devops import AzureReposForge
    from beeverforge.adapters.forge.github import GitHubForge
    from beeverforge.adapters.forge.local import LocalForge
    from beeverforge.adapters.forge.registry import FORGES

    seen = set()
    LocalForge.__new__(LocalForge).disable_auto_merge(pr=PR)
    seen.add("local")

    called: list[list[str]] = []

    def gh(self, args, **kw):
        called.append(args)
        return subprocess.CompletedProcess(args, 1, "", "no auto-merge to disable")
    monkeypatch.setattr(GitHubForge, "_gh", gh)
    GitHubForge("acme/app", token="t").disable_auto_merge(pr=PR)
    assert called and "--disable-auto" in called[0]
    seen.add("github")

    class Client:
        calls: list[tuple[str, str, dict | None]] = []

        def call(self, method, path, body=None, **kw):
            self.calls.append((method, path, body))
            if method == "GET" and path == "git/pullrequests/1":
                return {"pullRequestId": 1,
                        "repository": {"name": "fx-ado", "project": {"name": "factory"}}}
            assert (method, path) == ("PATCH", "git/repositories/fx-ado/pullrequests/1")
            return {}

    client = Client()
    azure = AzureReposForge("fx-ado", organization="acme-ai", project="factory", token="tok")
    azure._client = lambda: client
    azure.disable_auto_merge(pr="1")
    assert client.calls[-1] == ("PATCH", "git/repositories/fx-ado/pullrequests/1",
                                {"autoCompleteSetBy": {
                                    "id": "00000000-0000-0000-0000-000000000000"}})
    seen.add("azure_devops")

    assert seen == set(FORGES), "a shipped forge was not proved to accept this on an unarmed PR"


# ── the real thing: two lanes, from TO-DO to the base ──────────────────────────────────────────

async def test_two_disjoint_cards_merge_and_the_second_is_validated_on_what_the_first_left():
    from beeverforge.testing.local_flow import run_lanes

    run = await run_lanes(cards=[("An endpoint", "api/one.txt"), ("A page", "web/two.txt")])

    assert len(run.started) == 2, "the poller did not start both cards in one tick"
    assert set(run.ended.values()) <= {JobState.MERGED, JobState.DONE}, run.ended
    both = {"api/one.txt", "web/two.txt"}
    assert run.base == both
    # each run validated its own change, and the second to merge once more with both in the tree
    assert [g for g in run.gates if g != both] in (
        [{"api/one.txt"}, {"web/two.txt"}], [{"web/two.txt"}, {"api/one.txt"}]), run.gates
    assert run.gates[-1] == both and run.gates.count(both) == 1
