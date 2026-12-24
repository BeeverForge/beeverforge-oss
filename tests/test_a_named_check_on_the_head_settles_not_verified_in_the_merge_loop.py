"""#1200 — through the durable CI merge loop: a change the factory's own review could not verify
merges under `merge_policy: auto` when the check its manifest names (`merge_verified_by`) passes on
the pull request's HEAD commit, and only then.

REAL: the workflow, the merge loop, and every merge-watch activity (`read_ci_checks`,
`check_pr_status`, `pr_mergeable_state` — which answers whether the named check settles —
and `force_merge_pr`) with the
manifest they read. FAKED, by contract: the forge — `_Forge` below answers `pr_head_check` and the
rest the way `GitHubForge` does, and `test_the_fake_forge_answers_as_the_github_row_does` runs the
same scenarios through both.

The platform actions the loop makes through the forge here, and how each failure is handled:

    read the pull request's mergeability          `mergeable_state`: anything but `clean`
                                                   settles nothing — the job keeps waiting
    read the head commit                          `pr_head_sha`: a failed read is no head, which
                                                   settles nothing
    read the head commit's statuses / check runs  `pr_head_check`, of that commit: a failure is
                                                   `unreadable`, which settles nothing
    merge the pull request at that head           `force_merge_pinned`: a refusal (a push moved
                                                   the head) is read back as "not merged" and the
                                                   next poll reads the new head, bounded by the
                                                   merge deadline
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import uuid
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.contracts import JobState, Manifest, ReviewResult, RunResult, ValidationResult
from beeverforge.contracts.review import AcceptanceCheck
from beeverforge.review.evidence import settle
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import CiRepairInput, JobParams, MergeCheckInput, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.a_job_workflow_on_a_test_queue import (
    TQ,
    mock_promote_staging,
    mock_refresh_knowledge,
    mock_release_prod,
    mock_stop_job,
)

pytestmark = pytest.mark.owns_its_engine

NAMED = "opus/semantic-review"
PR = "https://github.com/acme/app/pull/7"
OLD, HEAD, NEWER = "a" * 40, "b" * 40, "c" * 40
#: the other required check, always green
LINT = "lint"
#: a check the branch does not require
OPTIONAL = "coverage"


class _Forge:
    """A forge whose head commit moves and whose statuses are per commit.

    `frames` is what the forge says on each successive read of the pull request's state; the last
    frame repeats. A frame is `(head, {sha: {check: state}})`."""

    checks_are_typed = True

    def __init__(self, frames, *, other="pass", mergeable=None, optional=None, pushes=None):
        self.frames, self.reads, self.merges, self.merged = list(frames), 0, 0, False
        #: a head pushed between the read of the check and the merge, or None
        self.pushes = pushes
        #: merges made with no head named; heads a pinned merge was refused at; heads merged at
        self.unpinned, self.refused, self.merged_at = 0, [], []
        #: a check the branch does NOT require (`pass` | `fail` | `pending`), or None for none:
        #: GitHub calls a pull request whose required checks passed and whose optional one has not
        #: `UNSTABLE`, not `CLEAN`
        self.optional = optional
        #: pin what the forge says of mergeability (GitHub's `mergeStateStatus`, lowercased); by
        #: default it follows the checks, as GitHub's does for required ones
        self.mergeable = mergeable
        #: how the OTHER required check stands on the head: `pass` | `fail` | `pending`
        self.other = other

    @property
    def frame(self):
        return self.frames[min(self.reads, len(self.frames)) - 1] if self.reads else self.frames[0]

    def _states(self):
        head, by_sha = self.frame
        return head, by_sha

    def pr_status(self, *, pr, repo=""):
        self.reads += 1
        return "merged" if self.merged else "open"

    def pr_head_sha(self, *, pr):
        return self._states()[0]

    def pr_head_check(self, *, pr, check, head=""):
        now, by_sha = self._states()
        return {"success": "success", "pending": "pending", "failure": "failure"}.get(
            by_sha.get(head or now, {}).get(check, ""), "absent")

    def pr_checks(self, *, pr):
        head, by_sha = self._states()
        on_head = by_sha.get(head, {})
        # checks of the repository's own Actions workflow: GitHub's row carries the workflow, so `code`
        rows = [{"name": LINT, "bucket": self.other,
                 "state": {"pass": "SUCCESS", "fail": "FAILURE", "pending": "PENDING"}[self.other],
                 "blocking": True,
                 "kind": "code", "url": ""}]
        state = on_head.get(NAMED)
        # a required check nobody reported on this commit is still PENDING to the forge
        bucket = {"success": "pass", "failure": "fail"}.get(state, "pending")
        rows.append({"name": NAMED, "bucket": bucket, "state": state.upper() if state else "EXPECTED",
                     "blocking": True, "kind": "code", "url": ""})
        if self.optional is not None:
            rows.append({"name": OPTIONAL, "bucket": self.optional,
                         "state": {"pass": "SUCCESS", "fail": "FAILURE",
                                   "pending": "PENDING"}[self.optional],
                         "blocking": False, "kind": "code", "url": ""})
        return rows

    def failed_ci_logs(self, *, pr):
        # a red check is repaired only on evidence (`contracts/checks.py`): the review's own log
        if self.other == "fail":
            return "FAILED lint: unused import"
        return "FAILED semantic review: the change does not do what the issue asks" \
            if self.pr_head_check(pr=pr, check=NAMED) == "failure" else ""

    def mergeable_state(self, *, pr):
        if self.mergeable is not None:
            return self.mergeable
        named = self.pr_head_check(pr=pr, check=NAMED) == "success"
        if not (named and self.other == "pass"):
            return "blocked"
        return "clean" if self.optional in (None, "pass") else "unstable"

    def mergeable_state_at(self, *, pr):
        state = self.mergeable_state(pr=pr)
        return f"{state}@{self._states()[0]}" if state in ("clean", "unstable") else state

    def force_merge(self, *, pr):
        self._a_push_lands()
        self.unpinned += 1
        self.merges += 1
        self.merged = True

    def force_merge_pinned(self, *, pr, head):
        """`gh pr merge --admin --match-head-commit <head>`: GitHub refuses it when the pull
        request's head is no longer `head`."""
        self._a_push_lands()
        if head != self._states()[0]:
            self.refused.append(head)
            raise RuntimeError(f"gh pr merge --admin failed: head is not {head}")
        self.merged_at.append(head)
        self.merges += 1
        self.merged = True

    def _a_push_lands(self):
        """A push that lands after the check was read and before the merge (`pushes`): the head
        moves to it, and the named check passes there too, later."""
        if self.pushes:
            new, self.pushes = self.pushes, None
            self.frames, self.reads = [(new, {new: {NAMED: "success"}})], 0


def _not_verified() -> ReviewResult:
    return settle(
        ReviewResult(decision="approved_with_findings", score=80, summary="read only",
                     acceptance=[AcceptanceCheck(criterion="it works", status="unknown",
                                                 evidence="nothing ran it")]),
        [ValidationResult(name="test", command="t", exit_code=0, passed=True)])


_REPAIRS: list[CiRepairInput] = []


def _run_job_that_opens_a_pull_request_nobody_verified(**update):
    """The `run_job` mock every test shares: a pull request the factory's own review marks NOT
    VERIFIED, with `update` laid over the result (a protected hit, say). No module state is
    rebound: each test hands its own to the worker."""
    @activity.defn(name="run_job")
    async def run_job(inp: RunJobInput) -> RunResult:
        return RunResult(**{
            "ticket_id": inp.issue, "state": JobState.PR_OPEN, "pr_url": PR,
            "branch": "beeverforge/9", "auto_merge": False, "review": _not_verified(),
            "validations": [ValidationResult(name="test", command="t", exit_code=0, passed=True)],
            **update})
    return run_job


@activity.defn(name="repair_ci")
async def _repair_stops(inp: CiRepairInput) -> RunResult:
    _REPAIRS.append(inp)
    return RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD, pr_url=inp.pr_url,
                     note="repair agent stopped")


@activity.defn(name="fetch_ticket_title")
async def _title(inp) -> str:
    return "a ticket"


def _mocks(run_job=None):
    return [run_job or _run_job_that_opens_a_pull_request_nobody_verified(), _repair_stops, _title,
            mock_stop_job,
            mock_refresh_knowledge, mock_promote_staging, mock_release_prod,
            _seal()]


def _seal():
    from gate_answers import SEAL_CHECK
    return SEAL_CHECK


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.fixture
def on_the_worker(monkeypatch):
    project = SimpleNamespace(name="p", tracker=SimpleNamespace(options={}, kind="github"),
                              forge=None)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    _REPAIRS.clear()

    def use(forge, **manifest):
        monkeypatch.setattr(acts, "_forge_for", lambda _p: forge)
        monkeypatch.setattr("beeverforge.loader.load_manifest",
                            lambda _p, **_k: Manifest(merge_policy="auto", review_mode="blocking",
                                                      **manifest))
        return forge
    return use


async def _run(env, *, days=1, run_job=None):
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_mocks_with_real_ones(run_job)):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=days),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        return await h.result()


async def _parked(env, run_job=None):
    """The park a failing check ends in: the job waits for a person, so it is read where it
    waits (`awaiting_action`) and then stopped."""
    from tests.a_job_workflow_on_a_test_queue import _wait_parked

    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_mocks_with_real_ones(run_job) + _quiet_notifiers()):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=30),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        await _wait_parked(h)
        act = await h.query(JobWorkflow.awaiting_action)
        await h.terminate("done")
        return act


def _quiet_notifiers():
    @activity.defn(name="notify_coordinator")
    async def a(item) -> None:
        return None

    @activity.defn(name="notify_coordinator_say")
    async def b(inp) -> None:
        return None

    @activity.defn(name="mark_needs_action")
    async def c(inp) -> str:
        return "ok"

    @activity.defn(name="diagnose_impediment")
    async def d(inp) -> bool:
        return False

    return [a, b, c, d]


def _mocks_with_real_ones(run_job=None):
    return _mocks(run_job) + [acts.check_pr_status, acts.read_ci_checks, acts.pr_mergeable_state,
                       acts.force_merge_pr, acts.merge_cannot_be_pinned]


def _frames(*steps):
    return [(h, {sha: dict(s) for sha, s in by.items()}) for h, by in steps]


async def test_pending_then_success_on_the_head_merges_a_not_verified_change(env, on_the_worker):
    forge = on_the_worker(_Forge(_frames(
        (HEAD, {HEAD: {NAMED: "pending"}}),
        (HEAD, {HEAD: {NAMED: "pending"}}),
        (HEAD, {HEAD: {NAMED: "success"}}))), merge_verified_by=NAMED)
    got = await _run(env)
    assert got.state == JobState.MERGED
    assert forge.merges == 1, "the named check passed on the head and the change was not merged"


async def test_a_pass_on_an_older_commit_only_does_not_merge(env, on_the_worker):
    forge = on_the_worker(_Forge(_frames(
        (HEAD, {OLD: {NAMED: "success"}, HEAD: {}}))), merge_verified_by=NAMED)
    got = await _run(env)
    assert got.state != JobState.MERGED and forge.merges == 0


async def test_a_check_absent_from_the_head_counts_as_not_passed(env, on_the_worker):
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {}}))), merge_verified_by=NAMED)
    got = await _run(env)
    assert got.state != JobState.MERGED and forge.merges == 0


async def test_a_clean_pull_request_with_the_pass_on_an_older_commit_only_does_not_merge(
        env, on_the_worker):
    """The forge says `clean` (GitHub does, when the named check is not required there) while the
    named check passed on an OLDER commit only: the head is what counts."""
    forge = on_the_worker(_Forge(_frames((HEAD, {OLD: {NAMED: "success"}, HEAD: {}})),
                                 mergeable="clean"), merge_verified_by=NAMED)
    got = await _run(env)
    assert got.state != JobState.MERGED and forge.merges == 0


async def test_a_clean_pull_request_with_the_check_absent_from_the_head_does_not_merge(
        env, on_the_worker):
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {}})), mergeable="clean"),
                          merge_verified_by=NAMED)
    got = await _run(env)
    assert got.state != JobState.MERGED and forge.merges == 0


async def test_with_no_check_named_not_verified_still_goes_to_a_person(env, on_the_worker):
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))))
    got = await _run(env)
    assert got.state != JobState.MERGED and forge.merges == 0, (
        "a project that names no verifying check had NOT VERIFIED settled by a passing check")


async def test_a_failing_named_check_is_repaired_like_any_red_check(env, on_the_worker):
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "failure"}}))),
                          merge_verified_by=NAMED)
    got = await _parked(env)
    assert got["state"] != "merged" and forge.merges == 0, got
    assert _REPAIRS, "a failing required check was not handed to the CI-repair path (#1135)"


async def test_a_job_parked_on_not_verified_merges_on_its_next_poll_once_the_check_is_named(
        env, on_the_worker, monkeypatch):
    """UPGRADE OVER EXISTING DATA: a job already waiting on NOT VERIFIED (no marker, no migration)
    is parked first — the project names no check, the head's check passed, nothing merges — and
    then resumed by naming it: its next poll merges it."""
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))))
    named = Manifest(merge_policy="auto", review_mode="blocking", merge_verified_by=NAMED)
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_mocks_with_real_ones()):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        for _ in range(200):  # real time: the first poll has read the pull request and waits
            if forge.reads:
                break
            await asyncio.sleep(0.05)
        assert forge.reads and forge.merges == 0, "the job never reached its wait"
        monkeypatch.setattr("beeverforge.loader.load_manifest", lambda _p, **_k: named)
        got = await h.result()  # time skips to the next poll
    assert got.state == JobState.MERGED and forge.merges == 1


def _the_mergeable_state_as_it_was_before(forge):
    """`pr_mergeable_state` as it ran before #1200: the forge's word, with no named check asked."""
    @activity.defn(name="pr_mergeable_state")
    async def before(inp: MergeCheckInput) -> str:
        return forge.mergeable_state(pr=inp.pr_url)
    return before


def _before(forge):
    """The worker's activities with the one that changed answered as it used to."""
    return [*(a for a in _mocks_with_real_ones() if a is not acts.pr_mergeable_state),
            _the_mergeable_state_as_it_was_before(forge)]


async def test_a_history_recorded_before_the_change_replays(env, on_the_worker):
    """A job that waited on NOT VERIFIED before this change recorded the old reading of every poll.
    The decision is carried in an activity result, never a `patched` marker, so that history must
    replay on the new code with no nondeterminism."""
    from temporalio.worker import Replayer

    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))),
                          merge_verified_by=NAMED)
    got = await _run_recording(env, _before(forge))
    assert forge.merges == 0 and got["state"] != "merged"
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(got["history"])


async def test_a_run_parked_before_the_change_merges_on_the_new_code_without_a_new_marker(
        env, on_the_worker):
    """THE SAME RUN, CONTINUED. The old code polled a clean pull request and recorded `clean`; the
    new worker replays that history and its next live poll must be able to merge. A `patched()`
    gate would answer False on replay and keep answering it (memoised per id)."""
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))),
                          merge_verified_by=NAMED)
    # no cached workflows, so no sticky queue: the next worker is handed the task, not the dead one
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_before(forge), max_cached_workflows=0):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        for _ in range(200):  # real time: the old code has read a clean pull request and waits
            if forge.reads:
                break
            await asyncio.sleep(0.05)
        assert forge.reads and forge.merges == 0, "the old code merged, or never reached its wait"
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_mocks_with_real_ones()):
        got = await h.result()  # a fresh worker: the whole history is replayed, then time skips
    assert got.state == JobState.MERGED and forge.merges == 1


#: What a poll of a pull request cost the history before #1200: the project and the pull request,
#: and two small fields. The job's result, serialized, is several times this (`_a_result_s_size`).
A_SMALL_POLL = 300


def _poll_sizes(history) -> list[int]:
    """The size, in bytes, of every `pr_mergeable_state` input the history SCHEDULED: what the
    engine keeps of each poll for as long as the job waits."""
    return [sum(len(p.data) for p in e.activity_task_scheduled_event_attributes.input.payloads)
            for e in history.events
            if e.HasField("activity_task_scheduled_event_attributes")
            and e.activity_task_scheduled_event_attributes.activity_type.name
            == "pr_mergeable_state"]


def _a_result_s_size() -> int:
    from temporalio.contrib.pydantic import pydantic_data_converter as conv

    result = RunResult(ticket_id="9", state=JobState.PR_OPEN, pr_url=PR, review=_not_verified(),
                       validations=[ValidationResult(name="test", command="t", exit_code=0,
                                                     passed=True)])
    return len(conv.payload_converter.to_payloads([result])[0].data)


def test_a_result_is_more_than_a_small_poll():
    """The control for the two below: a poll that carried the result could not pass as small."""
    assert _a_result_s_size() > A_SMALL_POLL


async def test_a_project_that_names_no_check_adds_nothing_to_the_history_of_a_poll(
        env, on_the_worker):
    """A pull request that waits on a person is read every poll for up to the merge deadline. On a
    project that names no check, nothing can settle it, so no poll carries the job's result: each
    is the small input it always was."""
    on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))))
    got = await _run_recording(env)
    sizes = _poll_sizes(got["history"])
    assert len(sizes) > 10, sizes
    assert max(sizes) < A_SMALL_POLL, f"a poll carried the job's result: {sorted(set(sizes))}"


async def test_a_project_that_names_a_check_carries_the_result_only_to_settle_it(
        env, on_the_worker):
    """On a project that names a check, the result rides on one ask: the one made after the forge
    called the pull request clean and the check passed on its head. Every poll before it, while
    the check was pending, is small."""
    forge = on_the_worker(_Forge(_frames(
        *[(HEAD, {HEAD: {NAMED: "pending"}})] * 20,
        (HEAD, {HEAD: {NAMED: "success"}}))), merge_verified_by=NAMED)
    got = await _run_recording(env)
    assert got["state"] == "merged" and forge.merges == 1
    sizes = _poll_sizes(got["history"])
    big = [n for n in sizes if n >= A_SMALL_POLL]
    assert len(sizes) > 10 and len(big) == 1, sorted(sizes)


def _verified() -> ReviewResult:
    return ReviewResult(decision="approved", score=95, summary="ran it", acceptance=[
        AcceptanceCheck(criterion="it works", status="passed", executed_by="test")])


async def test_a_result_held_by_what_no_check_settles_is_asked_with_once(env, on_the_worker):
    """NOT VERIFIED and a protected path: the check passed, the result is asked with once, the
    answer is `held`, and no later poll carries it."""
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))),
                          merge_verified_by=NAMED)
    got = await _run_recording(env, run_job=_run_job_that_opens_a_pull_request_nobody_verified(
        protected_hits=[".beeverforge/project.yaml"]))
    sizes = _poll_sizes(got["history"])
    assert got["state"] != "merged" and forge.merges == 0
    assert len(sizes) > 10 and len([n for n in sizes if n >= A_SMALL_POLL]) == 1, sorted(sizes)


@pytest.mark.parametrize("what,update", [
    ("a change the review verified, held for a protected path",
     {"review": _verified(), "protected_hits": [".beeverforge/project.yaml"]}),
    ("a change the machine merges itself", {"auto_merge": True}),
])
async def test_a_result_no_check_may_settle_is_never_carried(env, on_the_worker, what, update):
    on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))), merge_verified_by=NAMED)
    got = await _run_recording(
        env, run_job=_run_job_that_opens_a_pull_request_nobody_verified(**update))
    sizes = _poll_sizes(got["history"])
    assert sizes and max(sizes) < A_SMALL_POLL, (what, sorted(set(sizes)))


async def _run_recording(env, activities=None, run_job=None):
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=activities or _mocks_with_real_ones(run_job)):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        res = await h.result()
        return {"state": str(res.state.value), "history": await h.fetch_history()}


async def test_a_protected_path_goes_to_a_person_whatever_the_check_says(env, on_the_worker):
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))),
                          merge_verified_by=NAMED)
    touched = _run_job_that_opens_a_pull_request_nobody_verified(
        protected_hits=[".beeverforge/project.yaml"])
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_mocks_with_real_ones(touched) + _quiet_notifiers()):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=30),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        waiting = None
        for _ in range(200):  # real time: the first poll reads the pull request and waits
            waiting = await h.query(JobWorkflow.awaiting_merge)
            if waiting and forge.reads:
                break
            await asyncio.sleep(0.05)
        await h.terminate("done")
    assert waiting and waiting["auto"] is False, f"the job did not park for a person: {waiting}"
    assert forge.merges == 0


@pytest.mark.parametrize("other", ["fail", "pending"])
async def test_a_named_pass_does_not_merge_while_another_required_check_is_not_green(
        env, on_the_worker, other):
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}})), other=other),
                          merge_verified_by=NAMED)
    got = await _run(env)
    assert got.state != JobState.MERGED and forge.merges == 0


async def test_an_unstable_pull_request_with_a_check_not_required_still_pending_does_not_merge(
        env, on_the_worker):
    """GitHub calls a pull request `UNSTABLE` when its required checks passed and one it does not
    require has not: mergeable, and not every check green. The named check settles a change only
    on the forge's `clean`, where every check on the head passed, never on `unstable`."""
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}})), optional="pending"),
                          merge_verified_by=NAMED)
    got = await _run(env)
    assert forge.mergeable_state(pr=PR) == "unstable", "the premise: GitHub's UNSTABLE"
    assert got.state != JobState.MERGED and forge.merges == 0, (
        "a pull request with a check still pending was merged on the named check's pass")


async def test_the_same_pull_request_merges_once_the_check_not_required_passed(env, on_the_worker):
    """The control for the test above: the same pull request, its optional check green — clean."""
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}})), optional="pass"),
                          merge_verified_by=NAMED)
    got = await _run(env)
    assert got.state == JobState.MERGED and forge.merges == 1


async def test_the_merge_is_pinned_to_the_head_the_named_check_passed_on(env, on_the_worker):
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))),
                          merge_verified_by=NAMED)
    got = await _run(env)
    assert got.state == JobState.MERGED
    assert forge.merged_at == [HEAD] and forge.unpinned == 0, (forge.merged_at, forge.unpinned)


async def test_a_head_pushed_after_the_check_was_read_is_not_merged_on_that_read(
        env, on_the_worker):
    """The check passed on HEAD; before the merge, NEWER was pushed. The merge pinned to HEAD is
    refused, nothing lands unchecked, and the next poll reads the check on NEWER and merges that."""
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}})), pushes=NEWER),
                          merge_verified_by=NAMED)
    got = await _run(env)
    assert forge.unpinned == 0, "a merge was made with no head named"
    assert forge.refused == [HEAD], forge.refused
    assert got.state == JobState.MERGED and forge.merged_at == [NEWER], forge.merged_at


async def test_a_merge_with_no_head_on_a_forge_that_cannot_pin_it_is_refused(on_the_worker):
    """`force_merge_pr` with a head merges at that head or not at all."""
    class Unpinned:
        merged = False

        def force_merge(self, *, pr):
            self.merged = True

    forge = on_the_worker(Unpinned(), merge_verified_by=NAMED)
    ok = await acts.force_merge_pr(MergeCheckInput(project="p", pr_url=PR, head=HEAD))
    assert ok is False and not forge.merged


# ── the fake forge is the GitHub row, on the questions this feature asks ─────────────────────────

_SCENARIOS = [
    pytest.param({HEAD: {NAMED: "success"}}, "success", id="passed on the head"),
    pytest.param({OLD: {NAMED: "success"}}, "absent", id="passed on an older commit only"),
    pytest.param({HEAD: {NAMED: "pending"}}, "pending", id="pending on the head"),
    pytest.param({HEAD: {NAMED: "failure"}}, "failure", id="failed on the head"),
    pytest.param({HEAD: {"other": "success"}}, "absent", id="not reported on the head"),
]


@pytest.mark.parametrize("by_sha,expected", _SCENARIOS)
def test_the_fake_forge_answers_as_the_github_row_does(by_sha, expected):
    fake = _Forge(_frames((HEAD, by_sha)))
    assert fake.pr_head_check(pr=PR, check=NAMED) == expected

    class _Gh(GitHubForge):
        def _gh(self, args, timeout=120, *, stdin=None):
            def done(out):
                return subprocess.CompletedProcess([], 0, stdout=out, stderr="")
            if args[:2] == ["pr", "view"]:
                return done(HEAD)
            sha = next(a for a in args if "/commits/" in a).split("/commits/")[1].split("/")[0]
            if "/statuses" in " ".join(args):
                return done(json.dumps([{"context": k, "state": v}
                                        for k, v in by_sha.get(sha, {}).items()]))
            return done(json.dumps({"check_runs": []}))

    assert _Gh("acme/app", token="t").pr_head_check(pr=PR, check=NAMED) == expected



# ── the fake forge's other two answers are the GitHub row too: mergeability and the checks ───────

def _github_saying(*, state, rows, required):
    """`GitHubForge` with `gh` answering what GitHub does: `mergeStateStatus`, the rows of
    `gh pr checks`, and the names it says are required."""
    class _Gh(GitHubForge):
        def _gh(self, args, timeout=120, *, stdin=None):
            def done(out):
                return subprocess.CompletedProcess([], 0, stdout=out, stderr="")
            if args[:2] == ["pr", "view"]:
                return done(json.dumps({"mergeStateStatus": state}))
            if "--required" in args:
                return done(json.dumps([{"name": r["name"]} for r in rows if r["required"]]))
            return done(json.dumps([{k: v for k, v in r.items() if k != "required"}
                                    for r in rows]))
    return _Gh("acme/app", token="t")


#: (what is on the head, GitHub's rows for it, and what GitHub calls the pull request)
_CHECK_SCENARIOS = [
    pytest.param({HEAD: {NAMED: "success"}}, "pass", "SUCCESS", "CLEAN", id="named passed"),
    pytest.param({HEAD: {NAMED: "failure"}}, "fail", "FAILURE", "BLOCKED", id="named failed"),
    pytest.param({OLD: {NAMED: "success"}, HEAD: {}}, "pending", "EXPECTED", "BLOCKED",
                 id="named passed on an older commit only"),
]


@pytest.mark.parametrize("by_sha,bucket,state,merge_state", _CHECK_SCENARIOS)
def test_the_fake_forge_says_the_checks_and_the_mergeability_as_the_github_row_does(
        by_sha, bucket, state, merge_state):
    rows = [{"name": LINT, "bucket": "pass", "state": "SUCCESS", "link": "", "workflow": "ci",
             "required": True},
            {"name": NAMED, "bucket": bucket, "state": state, "link": "", "workflow": "ci",
             "required": True}]
    github = _github_saying(state=merge_state, rows=rows, required=True)
    fake = _Forge(_frames((HEAD, by_sha)))
    assert fake.pr_checks(pr=PR) == github.pr_checks(pr=PR)
    assert fake.mergeable_state(pr=PR) == github.mergeable_state(pr=PR)


def test_a_check_not_required_and_pending_is_what_github_calls_unstable():
    rows = [{"name": LINT, "bucket": "pass", "state": "SUCCESS", "link": "", "workflow": "ci",
             "required": True},
            {"name": NAMED, "bucket": "pass", "state": "SUCCESS", "link": "", "workflow": "ci",
             "required": True},
            {"name": OPTIONAL, "bucket": "pending", "state": "PENDING", "link": "",
             "workflow": "ci", "required": False}]
    github = _github_saying(state="UNSTABLE", rows=rows, required=True)
    fake = _Forge(_frames((HEAD, {HEAD: {NAMED: "success"}})), optional="pending")
    assert fake.pr_checks(pr=PR) == github.pr_checks(pr=PR)
    assert fake.mergeable_state(pr=PR) == github.mergeable_state(pr=PR) == "unstable"


def test_a_pinned_mergeability_is_what_github_says_of_a_clean_pull_request():
    github = _github_saying(state="CLEAN", rows=[], required=True)
    assert _Forge(_frames((HEAD, {})), mergeable="clean").mergeable_state(pr=PR) \
        == github.mergeable_state(pr=PR) == "clean"


# ── the activity says `settled` for a pass on the head, and for nothing else ─────────────────────

@pytest.mark.parametrize("state,said", [
    ("success", f"settled@{HEAD}"), ("pending", "pending"), ("failure", "failure"),
    ("", "absent")])
def test_only_a_pass_on_the_head_is_settled(on_the_worker, state, said):
    on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: state} if state else {}}))),
                  merge_verified_by=NAMED)
    ask = RunResult(
        ticket_id="#9", state=JobState.PR_OPEN, pr_url=PR, review=_not_verified(),
        validations=[ValidationResult(name="test", command="t", exit_code=0, passed=True)])
    assert acts._settled_by_the_named_check("p", PR, ask) == said


async def test_a_failed_ask_of_the_named_check_leaves_the_forges_own_word(on_the_worker, monkeypatch):
    """The poll never fails because the named check could not be asked: it answers what the forge
    said, and the job keeps waiting."""
    on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))), merge_verified_by=NAMED)

    def broken(*_a):
        raise RuntimeError("the forge went away")

    monkeypatch.setattr(acts, "_settled_by_the_named_check", broken)
    monkeypatch.setattr(acts, "_the_named_check_passed", broken)
    result = RunResult(ticket_id="#9", state=JobState.PR_OPEN, pr_url=PR, review=_not_verified())
    for ask in (MergeCheckInput(project="p", pr_url=PR, may_settle=True),
                MergeCheckInput(project="p", pr_url=PR, may_settle=True, result=result)):
        assert await acts.pr_mergeable_state(ask) == "clean", ask


def test_the_first_ask_says_passed_only_under_auto_for_a_named_check_on_the_head(
        on_the_worker, monkeypatch):
    on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))), merge_verified_by=NAMED)
    assert acts._the_named_check_passed("p", PR) is True
    for state in ("pending", "failure", ""):
        on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: state} if state else {}}))),
                      merge_verified_by=NAMED)
        assert acts._the_named_check_passed("p", PR) is False, state
    on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))), merge_verified_by=NAMED)
    monkeypatch.setattr("beeverforge.loader.load_manifest",
                        lambda _p, **_k: Manifest(merge_policy="human", merge_verified_by=NAMED))
    assert acts._the_named_check_passed("p", PR) is False, "a person merges under `human`"

    def unreadable(_p, **_k):
        raise ValueError("the manifest is not YAML")

    monkeypatch.setattr("beeverforge.loader.load_manifest", unreadable)
    assert acts._the_named_check_passed("p", PR) is False


async def test_a_poll_the_watch_says_cannot_settle_is_the_forges_word(on_the_worker):
    on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))), merge_verified_by=NAMED)
    result = RunResult(ticket_id="#9", state=JobState.PR_OPEN, pr_url=PR, review=_not_verified(),
                       validations=[ValidationResult(name="test", command="t", exit_code=0,
                                                     passed=True)])
    for ask in (MergeCheckInput(project="p", pr_url=PR),
                MergeCheckInput(project="p", pr_url=PR, result=result)):
        assert await acts.pr_mergeable_state(ask) == "clean", ask
    assert await acts.pr_mergeable_state(
        MergeCheckInput(project="p", pr_url=PR, may_settle=True)) == "passed"
    assert await acts.pr_mergeable_state(MergeCheckInput(
        project="p", pr_url=PR, may_settle=True, result=result)) == f"settled@{HEAD}"


class _HeadReadAs(_Forge):
    """A forge whose head read answers `head` while its frame's head is another commit."""

    def __init__(self, frames, head):
        super().__init__(frames)
        self.head = head

    def pr_head_sha(self, *, pr):
        return self.head


def _a_not_verified_result():
    return RunResult(ticket_id="#9", state=JobState.PR_OPEN, pr_url=PR, review=_not_verified(),
                     validations=[ValidationResult(name="test", command="t", exit_code=0,
                                                   passed=True)])


def test_the_check_is_asked_of_the_head_that_was_read(on_the_worker):
    """Read once, asked of that commit: the SHA the merge is pinned to is the one the check
    passed on, whatever the forge says of its head a moment later."""
    on_the_worker(_HeadReadAs(_frames((HEAD, {OLD: {NAMED: "success"}})), head=OLD),
                  merge_verified_by=NAMED)
    assert acts._settled_by_the_named_check("p", PR, _a_not_verified_result()) == f"settled@{OLD}"


def test_a_head_that_could_not_be_read_settles_nothing(on_the_worker):
    on_the_worker(_HeadReadAs(_frames((HEAD, {HEAD: {NAMED: "success"}})), head=""),
                  merge_verified_by=NAMED)
    assert acts._settled_by_the_named_check("p", PR, _a_not_verified_result()) == "unreadable"
