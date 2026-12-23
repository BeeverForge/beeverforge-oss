"""The merge watch looks often again when something makes the pull request move soon.

Observed on a deployment: a person asked for one more pass at the merge gate, hours after the pull
request opened. The pass pushed, the re-review approved and the policy ordered the merge. The look a
second later said "blocked", because the required build had just started; the pull request completed
four and a half minutes after the order, and the next look was a quarter of an hour away. The
project's only lane was held by a card already merged. The quick looks were counted from when the
gate OPENED, so a pull request that had waited for a person was past them for good, whatever
happened to it afterwards.

Runs the REAL `JobWorkflow` on Temporal's time-skipping test server. THE LOOKS ARE ALONE HERE: the
question asked on its own whether the pull request ended (`the_pr_ending`) is not registered, as on
a worker that does not know it, so what is measured is the watch and nothing beside it. Every time
below is the ENGINE's clock.
"""
# ruff: noqa: F811 — the engine and the world are fixtures, imported by name

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself as ended
from gate_answers import SEAL_CHECK, answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker
from test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself import (  # noqa: F401
    PR,
    W,
    _hours,
    _start,
    _until,
    env,
    world,
)

from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.checks import REPAIR, WAIT, CiDecision
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    CiRepairInput,
    MergeCheckInput,
    ReReviewSaidInput,
    ReviewPassInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

#: how long after the order the forge completed the pull request, the day this was seen
THE_BUILD = timedelta(minutes=4, seconds=35)
#: the quick look, and what the engine takes to act on one
A_LOOK = timedelta(minutes=2, seconds=15)
QUIET, RED = CiDecision(verdict="pending", action=WAIT), CiDecision(
    verdict="failure", action=REPAIR, checks=["build"])


class Watch:
    """What the looks did, and what moved the pull request, by the engine's clock."""

    def __init__(self) -> None:
        self.looks: list[datetime] = []
        self.moved: list[datetime] = []
        self.policy_merges = False
        self.auto = False
        self.completes = False
        self.base_keeps_moving = False
        #: an order the forge takes and lands later, every so long: the machine's own merge
        self.clean_again_after: timedelta | None = None
        self.clean_from: datetime | None = None

    def move(self) -> None:
        self.moved.append(activity.info().scheduled_time)

    def between(self, since: timedelta, until: timedelta, *, of: datetime) -> int:
        """How many looks from `since` to `until` after `of`."""
        return sum(1 for at in self.looks if of + since < at <= of + until)


N = Watch()


@pytest.fixture(autouse=True)
def watch(world):
    N.__init__()
    W.ci = QUIET
    return N


@activity.defn(name="run_job")
async def ran(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR, auto_merge=N.auto,
                     review=ReviewResult(decision="approved", score=90, summary="read"))


@activity.defn(name="read_ci_checks")
async def checks(inp: MergeCheckInput) -> CiDecision:
    N.looks.append(activity.info().scheduled_time)
    return W.ci


@activity.defn(name="pr_mergeable_state")
async def mergeable(inp: MergeCheckInput) -> str:
    if N.clean_again_after is not None:
        now = activity.info().scheduled_time
        if now < N.clean_from:
            return "blocked"
        return ("clean" if not N.moved or now - N.moved[-1] >= N.clean_again_after else "blocked")
    return W.mergeable


@activity.defn(name="adjust_pr")
async def adjusts(inp: AdjustInput) -> RunResult:
    N.move()
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR, code_changed=True)


@activity.defn(name="repair_ci")
async def repairs(inp: CiRepairInput) -> RunResult:
    N.move()
    W.ci = QUIET
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR, code_changed=True)


@activity.defn(name="review_pr")
async def reviews(inp: ReviewPassInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR, code_changed=False,
                     review=ReviewResult(decision="approved", score=95, summary="read again"),
                     auto_merge=N.policy_merges)


def _ordered() -> None:
    N.move()
    if N.completes:
        W.forge.says = [(activity.info().scheduled_time + THE_BUILD, "merged")]


@activity.defn(name="merge_pr_saying_why")
async def merges(inp: MergeCheckInput) -> str:
    _ordered()
    return ""


@activity.defn(name="force_merge_pr")
async def forces(inp: MergeCheckInput) -> bool:
    _ordered()
    return True


@activity.defn(name="update_pr_branch")
async def updates(inp: MergeCheckInput) -> bool:
    N.move()
    if not N.base_keeps_moving:
        W.mergeable = "blocked"
    return True


@activity.defn(name="say_the_re_review")
async def said(inp: ReReviewSaidInput) -> bool:
    return True


@activity.defn(name="card_adjusted")
async def adjusted(inp) -> str:
    return "told"


OURS = [ran, checks, mergeable, adjusts, repairs, reviews, merges, forces, updates, said, adjusted,
        SEAL_CHECK]


def _name(fn) -> str:
    return getattr(fn, "__temporal_activity_definition").name


MOCKS = [*(m for m in ended.MOCKS
           if _name(m) not in {"the_pr_ending", *(_name(o) for o in OURS)}), *OURS]


def _worker(env: WorkflowEnvironment, **kw):
    return Worker(env.client, task_queue=ended.TQ, workflows=ended.FLOWS, activities=MOCKS, **kw)


async def _at_the_gate(h) -> None:
    async def open_() -> bool:
        seen = await h.query(JobWorkflow.awaiting_merge) or {}
        return bool(seen.get("gate_live")) and not seen.get("working")
    await _until(open_, "the gate is open")


async def _hours_at_the_gate(env, h, hours: int = 3) -> None:
    """The pull request has waited for a person for `hours`, and its looks are slow."""
    await _at_the_gate(h)
    opened = N.looks[0]
    await _hours(env, hours)
    slow = N.between(timedelta(hours=1, minutes=15), timedelta(hours=hours), of=opened)
    assert 0 < slow <= 4 * (hours - 1), f"{slow} looks: the watch never slowed, so this proves none"


# ── the stop, as it was seen ────────────────────────────────────────────────────────────────────

async def test_a_merge_ordered_after_a_late_pass_is_seen_soon_after_it_completes(env):
    """Push, approval, the order, a build of four and a half minutes: the job learns of the merge at
    its next quick look, not a quarter of an hour after the order. The order is the person's: the
    policy's own went with the rule that a pass leaves the merge to one."""
    N.policy_merges = N.completes = True
    async with _worker(env):
        h = await _start(env)
        await _hours_at_the_gate(env, h)
        await answer_merge_gate(h, "adjust", "add the other document", "ana")
        await _until(lambda: bool(N.moved), "the pass")
        await _at_the_gate(h)
        await answer_merge_gate(h, "merge", "", "ana")
        result = await h.result()
    assert result.state == JobState.MERGED
    pushed, ordered = N.moved
    assert pushed <= ordered
    completed, [told] = ordered + THE_BUILD, W.told
    assert timedelta(0) <= told - completed <= A_LOOK, told - completed


# ── everything that makes it move soon, and the bound ───────────────────────────────────────────

async def _a_pass(h) -> None:
    await answer_merge_gate(h, "adjust", "add the other document", "ana")


async def _a_persons_order(h) -> None:
    await answer_merge_gate(h, "merge", "", "ana")


async def _a_red_check(h) -> None:
    W.ci = RED


async def _a_base_that_moved(h) -> None:
    W.mergeable = "behind"


@pytest.mark.parametrize("what", [_a_pass, _a_persons_order, _a_red_check, _a_base_that_moved],
                         ids=lambda f: f.__name__.strip("_"))
async def test_the_looks_are_quick_for_an_hour_after_it_moves_and_slow_again_after(env, what):
    """A pass pushed a new head, a merge was ordered, a repair pushed, the branch was updated. The
    hour is an hour: a pull request nobody touches afterwards goes back to the slow looks."""
    async with _worker(env):
        h = await _start(env)
        await _hours_at_the_gate(env, h)
        await what(h)
        await _hours(env, 4)
        await h.terminate()
    assert len(N.moved) == 1, N.moved
    [moved] = N.moved
    quick = N.between(timedelta(0), timedelta(hours=1), of=moved)
    assert quick >= 25, f"{quick} looks in the hour after it moved"
    after = N.between(timedelta(hours=1, minutes=15), timedelta(hours=3), of=moved)
    assert 0 < after <= 8, f"{after} looks long after it moved: the quick hour did not end"


async def test_a_person_who_cleared_a_conflict_updated_the_branch(env):
    """The one update the job is told of rather than makes: the answer to "cannot be merged as it
    stands" that says it was cleared."""
    async with _worker(env):
        h = await _start(env)
        await _hours_at_the_gate(env, h)
        W.mergeable = "dirty"
        await _hours(env, 1)
        await _until(lambda: bool(W.marked), "the question about the conflict")
        W.mergeable = "blocked"
        cleared = await env.get_current_time()
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _hours(env, 1)
        await h.terminate()
    assert N.between(timedelta(0), timedelta(hours=1), of=cleared) >= 25


async def test_a_person_who_orders_the_merge_of_a_base_that_never_settles(env):
    """The question after the last update the watch makes by itself, answered hours later with
    "merge it now": an order like any other."""
    async with _worker(env):
        h = await _start(env)
        await _hours_at_the_gate(env, h)
        N.base_keeps_moving, W.mergeable = True, "behind"
        await _hours(env, 3)
        await _until(lambda: bool(W.marked), "the question about the base")
        assert len(N.moved) == wf._REBASE_MAX
        W.mergeable = "blocked"
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", "merge"])
        await _until(lambda: len(N.moved) > wf._REBASE_MAX, "the order")
        await _hours(env, 1)
        await h.terminate()
    assert N.between(timedelta(0), timedelta(hours=1), of=N.moved[-1]) >= 25


async def test_the_machine_s_own_order_opens_one_quick_hour_and_never_the_next(env):
    """The machine merges what the forge calls clean, at every look that finds it so. A forge that
    takes each order and lands none would keep the watch quick for fourteen days, which is more
    history than the engine keeps: the same head opens the hour once."""
    N.auto, N.clean_again_after = True, timedelta(minutes=10)
    N.clean_from = (await env.get_current_time()) + timedelta(hours=3)
    async with _worker(env):
        h = await _start(env)
        await _hours(env, 8)
        await h.terminate()
    assert len(N.moved) > 4, "the forge was not asked again, so this proves nothing"
    first = N.between(timedelta(0), timedelta(hours=1), of=N.moved[0])
    assert first >= 20, f"{first} looks in the hour after the machine ordered the merge"
    late = N.between(timedelta(hours=3), timedelta(hours=4), of=N.moved[0])
    assert 0 < late <= 10, f"{late} looks in the fourth hour"


# ── jobs already running ────────────────────────────────────────────────────────────────────────

def _before(monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    monkeypatch.setattr(tw, "patched", lambda name: False
                        if name.startswith(wf._IT_MOVES_SOON) else real(name))


async def _replays(history) -> None:
    await Replayer(workflows=ended.FLOWS,
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_a_job_already_in_the_watch_replays_and_is_quick_at_its_next_move(env, monkeypatch):
    """It recorded a pass, and the slow looks after it, before this was installed: those replay as
    they were, and the merge a person orders next is followed closely."""
    with monkeypatch.context() as m:
        _before(m)
        async with _worker(env, max_cached_workflows=0):
            h = await _start(env)
            await _hours_at_the_gate(env, h)
            await _a_pass(h)
            await _until(lambda: bool(N.moved), "the pass")
            await _hours(env, 2)
        before = await h.fetch_history()
    old = N.between(timedelta(minutes=1), timedelta(hours=1), of=N.moved[0])
    assert old <= 5, f"{old} looks: the recording is not of a job from before"
    await _replays(before)

    N.completes = True
    async with _worker(env):            # a worker that never saw the job: it replays it whole
        await _at_the_gate(h)
        await _a_persons_order(h)
        result = await h.result()
        after = await h.fetch_history()
    assert result.state == JobState.MERGED
    completed = N.moved[-1] + THE_BUILD
    assert timedelta(0) <= W.told[0] - completed <= A_LOOK, W.told[0] - completed
    await _replays(after)
