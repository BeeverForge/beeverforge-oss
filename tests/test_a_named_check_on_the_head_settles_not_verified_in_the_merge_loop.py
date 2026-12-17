"""#1200 — through the durable CI merge loop: a change the factory's own review could not verify
merges under `merge_policy: auto` when the check its manifest names (`merge_verified_by`) passes on
the pull request's HEAD commit, and only then.

REAL: the workflow, the merge loop, and every merge-watch activity (`read_ci_checks`,
`check_pr_status`, `pr_mergeable_state`, `settle_by_the_named_check`, `force_merge_pr`) with the
manifest they read. FAKED, by contract: the forge — `_Forge` below answers `pr_head_check` and the
rest the way `GitHubForge` does, and `test_the_fake_forge_answers_as_the_github_row_does` runs the
same scenarios through both.

Platform actions this relies on, and how each failure is handled:

    read the head commit's statuses / check runs   `pr_head_check`: a failure is `unreadable`, which
                                                   settles nothing — the job keeps waiting
    merge the pull request                         `force_merge`: a refusal is read back as "not
                                                   merged" and the next poll tries again, bounded
                                                   by the merge deadline
"""

from __future__ import annotations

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
from beeverforge.runtime.temporal.io import CiRepairInput, JobParams, RunJobInput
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
OLD, HEAD = "a" * 40, "b" * 40
#: the other required check, always green
LINT = "lint"


class _Forge:
    """A forge whose head commit moves and whose statuses are per commit.

    `frames` is what the forge says on each successive read of the pull request's state; the last
    frame repeats. A frame is `(head, {sha: {check: state}})`."""

    checks_are_typed = True

    def __init__(self, frames):
        self.frames, self.reads, self.merges, self.merged = list(frames), 0, 0, False

    @property
    def frame(self):
        return self.frames[min(self.reads, len(self.frames)) - 1] if self.reads else self.frames[0]

    def _states(self):
        head, by_sha = self.frame
        return head, by_sha

    def pr_status(self, *, pr, repo=""):
        self.reads += 1
        return "merged" if self.merged else "open"

    def pr_head_check(self, *, pr, check):
        head, by_sha = self._states()
        return {"success": "success", "pending": "pending", "failure": "failure"}.get(
            by_sha.get(head, {}).get(check, ""), "absent")

    def pr_checks(self, *, pr):
        head, by_sha = self._states()
        on_head = by_sha.get(head, {})
        rows = [{"name": LINT, "bucket": "pass", "state": "SUCCESS", "blocking": True,
                 "kind": "code"}]
        state = on_head.get(NAMED)
        # a required check nobody reported on this commit is still PENDING to the forge
        bucket = {"success": "pass", "failure": "fail"}.get(state, "pending")
        rows.append({"name": NAMED, "bucket": bucket, "state": state or "EXPECTED",
                     "blocking": True, "kind": "code"})
        return rows

    def failed_ci_logs(self, *, pr):
        # a red check is repaired only on evidence (`contracts/checks.py`): the review's own log
        return "FAILED semantic review: the change does not do what the issue asks" \
            if self.pr_head_check(pr=pr, check=NAMED) == "failure" else ""

    def mergeable_state(self, *, pr):
        return "clean" if self.pr_head_check(pr=pr, check=NAMED) == "success" else "blocked"

    def force_merge(self, *, pr):
        self.merges += 1
        self.merged = True


def _not_verified() -> ReviewResult:
    return settle(
        ReviewResult(decision="approved_with_findings", score=80, summary="read only",
                     acceptance=[AcceptanceCheck(criterion="it works", status="unknown",
                                                 evidence="nothing ran it")]),
        [ValidationResult(name="test", command="t", exit_code=0, passed=True)])


_REPAIRS: list[CiRepairInput] = []


@activity.defn(name="run_job")
async def _opens_a_pull_request_nobody_verified(inp: RunJobInput) -> RunResult:
    return RunResult(
        ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR, branch="beeverforge/9",
        auto_merge=False, review=_not_verified(),
        validations=[ValidationResult(name="test", command="t", exit_code=0, passed=True)])


@activity.defn(name="repair_ci")
async def _repair_stops(inp: CiRepairInput) -> RunResult:
    _REPAIRS.append(inp)
    return RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD, pr_url=inp.pr_url,
                     note="repair agent stopped")


@activity.defn(name="fetch_ticket_title")
async def _title(inp) -> str:
    return "a ticket"


def _mocks():
    return [_opens_a_pull_request_nobody_verified, _repair_stops, _title, mock_stop_job,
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


async def _run(env, *, days=1):
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_mocks_with_real_ones()):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=days),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        return await h.result()


async def _parked(env, **kw):
    """The park a failing check ends in: the job waits for a person, so it is read where it
    waits (`awaiting_action`) and then stopped."""
    from tests.a_job_workflow_on_a_test_queue import _wait_parked

    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=_mocks_with_real_ones() + _quiet_notifiers()):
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


def _mocks_with_real_ones():
    return _mocks() + [acts.check_pr_status, acts.read_ci_checks, acts.pr_mergeable_state,
                       acts.force_merge_pr, acts.settle_by_the_named_check]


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


async def test_a_job_parked_on_not_verified_before_this_merges_on_its_next_poll(env, on_the_worker):
    """UPGRADE OVER EXISTING DATA: the job's result is the one recorded before the field existed
    (a human-path pull request, no marker, no migration). The first poll that sees the named check
    passing on the head merges it."""
    forge = on_the_worker(_Forge(_frames(
        (HEAD, {HEAD: {NAMED: "pending"}}),
        (HEAD, {HEAD: {NAMED: "success"}}))), merge_verified_by=NAMED)
    got = await _run(env)
    assert got.state == JobState.MERGED and forge.merges == 1


async def test_a_protected_path_goes_to_a_person_whatever_the_check_says(env, on_the_worker,
                                                                         monkeypatch):
    forge = on_the_worker(_Forge(_frames((HEAD, {HEAD: {NAMED: "success"}}))),
                          merge_verified_by=NAMED)

    @activity.defn(name="run_job")
    async def touched(inp: RunJobInput) -> RunResult:
        return (await _opens_a_pull_request_nobody_verified(inp)).model_copy(
            update={"protected_hits": [".beeverforge/project.yaml"]})

    global _opens_a_pull_request_nobody_verified
    saved = _opens_a_pull_request_nobody_verified
    _opens_a_pull_request_nobody_verified = touched
    try:
        got = await _run(env)
    finally:
        _opens_a_pull_request_nobody_verified = saved
    assert got.state != JobState.MERGED and forge.merges == 0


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

