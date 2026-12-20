"""A merge made after a check is of the COMMIT that was checked, on both roads: the job's own merge,
and the catalogue's `merge` (-> the gate's answer -> the job's activity -> the forge). A forge that
merges "the branch as it stands" is never asked to for a commit it was told of.

Each forge's row reads the request the adapter really makes: the GitHub row the `gh` command line
it runs, the Azure DevOps row the body it sends. The engine rows run the real workflow on the
time-skipping engine; an answer recorded BEFORE the head existed (four signal arguments) replays
and merges as it did.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import asyncio
import subprocess
import uuid
from types import SimpleNamespace

import pytest
from gate_answers import answer_merge_gate, seal_checks_done
from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge import gate_seal
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.forge.local import LocalForge
from beeverforge.contracts import JobState, Manifest, RunResult
from beeverforge.contracts.checks import REPAIR, WAIT, CiDecision
from beeverforge.runtime.temporal import view
from beeverforge.runtime.temporal.io import AdjustInput, CiRepairInput, JobParams, MergeCheckInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import test_walking_skeleton as skeleton
from tests import the_git_bed
from tests.test_the_ado_forge import CONNECTION_DATA, PR_MERGED, forge
from tests.test_the_merge_gate_is_heard_on_every_path import (  # noqa: F401
    _CI,
    _MERGED,
    MOCKS,
    TQ,
    _fresh,
    mock_merge,
)

#: THE TWO ENGINE ROWS START THEIR OWN ENGINE (`conftest.OWNS_ITS_ENGINE`)
pytestmark = pytest.mark.owns_its_engine

HEAD = "c" * 40


@pytest.fixture
async def env():
    async with await WorkflowEnvironment.start_time_skipping() as started:
        yield started


# ── GitHub: the command line of the merge ───────────────────────────────────────────────────────

def _github(monkeypatch, *, armed: bool = True) -> list[list[str]]:
    ran: list[list[str]] = []

    def gh(self, args, timeout=120, *, stdin=None):
        ran.append(list(args))
        refuses = (not armed) and "--auto" in args
        return subprocess.CompletedProcess(args, 1 if refuses else 0, "", "auto-merge is off"
                                           if refuses else "")

    monkeypatch.setattr(GitHubForge, "_gh", gh)
    return ran


def test_github_merges_the_commit_at_once_and_never_arms_a_merge_it_cannot_pin(monkeypatch):
    """`--match-head-commit` with `--auto` is only checked when GitHub is asked to enable
    auto-merge: a writer's later push leaves it armed, so a named commit is never armed."""
    ran = _github(monkeypatch)

    GitHubForge("acme/app", token="t").merge_pr(pr="7", head=HEAD)

    assert ran == [["pr", "merge", "7", "--repo", "acme/app", "--squash",
                    "--match-head-commit", HEAD]]
    assert all("--auto" not in args for args in ran)
    assert GitHubForge.arms_a_named_head is False


def test_github_merges_the_branch_as_it_stands_when_no_commit_was_given(monkeypatch):
    ran = _github(monkeypatch)

    GitHubForge("acme/app", token="t").merge_pr(pr="7")

    assert "--match-head-commit" not in ran[0]


def test_github_asks_again_while_the_push_does_not_show_on_the_pull_request(monkeypatch):
    """The job merges right after it pushes, and GitHub can still show the commit before."""
    shows, waited = ["b" * 40, HEAD], []
    ran: list[list[str]] = []

    def gh(self, args, timeout=120, *, stdin=None):
        ran.append(list(args))
        refused = len(waited) < 1
        return subprocess.CompletedProcess(args, int(refused), "", "Head branch was modified"
                                           if refused else "")

    monkeypatch.setattr(GitHubForge, "_gh", gh)
    monkeypatch.setattr(GitHubForge, "pr_head_sha", lambda self, *, pr: shows.pop(0))
    monkeypatch.setattr("beeverforge.adapters.forge.github.time.sleep", waited.append)

    GitHubForge("acme/app", token="t").merge_pr(pr="7", head=HEAD)

    assert len(waited) == 1 and len(ran) == 2


@pytest.mark.parametrize(("shows", "waits"), [(HEAD, 0), ("b" * 40, 2)],
                         ids=["it shows the commit: refused for another reason", "it moved on"])
def test_a_merge_github_keeps_refusing_is_raised(monkeypatch, shows, waits):
    waited: list[int] = []
    monkeypatch.setattr(GitHubForge, "_gh", lambda self, args, timeout=120, *, stdin=None:
                        subprocess.CompletedProcess(args, 1, "", "not mergeable"))
    monkeypatch.setattr(GitHubForge, "pr_head_sha", lambda self, *, pr: shows)
    monkeypatch.setattr("beeverforge.adapters.forge.github.time.sleep", waited.append)

    with pytest.raises(Exception, match="not mergeable"):
        GitHubForge("acme/app", token="t").merge_pr(pr="7", head=HEAD)

    assert len(waited) == waits


def test_github_reads_the_mergeability_and_the_head_it_was_read_on_in_one_query(monkeypatch):
    asked: list[list[str]] = []

    def gh(self, args, timeout=120, *, stdin=None):
        asked.append(list(args))
        return subprocess.CompletedProcess(
            args, 0, '{"mergeStateStatus":"CLEAN","headRefOid":"' + HEAD + '"}', "")

    monkeypatch.setattr(GitHubForge, "_gh", gh)

    forge = GitHubForge("acme/app", token="t")

    assert forge.mergeable_state_at(pr="7") == f"clean@{HEAD}"
    assert forge.mergeable_state(pr="7") == "clean"
    assert all("mergeStateStatus,headRefOid" in args for args in asked)


# ── the local forge: the branch itself ──────────────────────────────────────────────────────────

def _git(*args: str, cwd) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


git_bed = the_git_bed.git_bed


@pytest.fixture
def proposal(tmp_path, git_bed):
    """`(forge, pull request, repository)`: one change proposed against `main` on a bare one."""
    bare, work = tmp_path / "shop.git", tmp_path / "work"
    the_git_bed.a_repository_with_files(git_bed, work, {"README.md": "x\n"})
    _git("clone", "-q", "--bare", str(work), str(bare), cwd=tmp_path)
    _git("checkout", "-q", "-b", "card", cwd=work)
    (work / "card.txt").write_text("x\n")
    _git("add", "-A", cwd=work)
    _git("commit", "-qm", "card.txt", cwd=work)
    _git("push", "-q", str(bare), "card", cwd=work)
    local = LocalForge("shop", str(bare), db_path=tmp_path / "board.db")
    return local, local.open_pr(head="card", base="main", title="a card", body=""), bare


def test_the_local_forge_merges_the_commit_that_was_checked(proposal):
    local, pr, bare = proposal

    local.merge_pr(pr=pr, head=_git("rev-parse", "card", cwd=bare))

    assert local.pr_status(pr=pr) == "merged"


@pytest.mark.parametrize("checked", [
    lambda card, main: main,
    lambda card, main: card[:7],
], ids=["the branch moved past it", "a short name, which can match another commit"])
def test_the_local_forge_refuses_any_other_commit(proposal, checked):
    local, pr, bare = proposal
    card, main = (_git("rev-parse", b, cwd=bare) for b in ("card", "main"))

    with pytest.raises(RuntimeError, match="nothing was merged"):
        local.merge_pr(pr=pr, head=checked(card, main))

    assert _git("rev-parse", "main", cwd=bare) == main and local.pr_status(pr=pr) == "open"


def test_the_local_forge_refuses_a_base_that_moved_instead_of_merging_a_rebased_copy(proposal):
    """On a bare repository the base moving used to rebase the branch and merge the new commit,
    which nothing checked. A named commit is merged or nothing is."""
    local, pr, bare = proposal
    work = bare.parent / "work"
    checked = _git("rev-parse", "card", cwd=bare)
    _git("checkout", "-q", "main", cwd=work)
    (work / "base.txt").write_text("y\n")
    _git("add", "-A", cwd=work)
    _git("commit", "-qm", "base moved", cwd=work)
    _git("push", "-q", str(bare), "main", cwd=work)
    moved = _git("rev-parse", "main", cwd=bare)

    with pytest.raises(RuntimeError, match="nothing was merged"):
        local.merge_pr(pr=pr, head=checked)

    assert _git("rev-parse", "main", cwd=bare) == moved
    assert _git("rev-parse", "card", cwd=bare) == checked
    assert local.pr_status(pr=pr) == "open"


# ── Azure DevOps: the body of the completion ────────────────────────────────────────────────────

def test_azure_devops_completes_the_commit_that_was_checked_and_arms_nothing():
    f = forge({"GET git/pullrequests/1": PR_MERGED, "GET connectionData": CONNECTION_DATA,
               "PATCH git/repositories/fx-ado/pullrequests/1": {}})

    f.merge_pr(pr="1", head=HEAD)

    body = f.fake.body_for("PATCH", "git/repositories/fx-ado/pullrequests/1")
    assert body["status"] == "completed"
    assert body["lastMergeSourceCommit"] == {"commitId": HEAD}
    assert "autoCompleteSetBy" not in body
    assert body["completionOptions"]["bypassPolicy"] is False


def test_azure_devops_arms_auto_complete_as_before_when_no_commit_was_given():
    f = forge({"GET git/pullrequests/1": PR_MERGED, "GET connectionData": CONNECTION_DATA,
               "PATCH git/repositories/fx-ado/pullrequests/1": {}})

    f.merge_pr(pr="1")

    body = f.fake.body_for("PATCH", "git/repositories/fx-ado/pullrequests/1")
    assert "autoCompleteSetBy" in body and "status" not in body


# ── the job's own merge ─────────────────────────────────────────────────────────────────────────

repo = skeleton.repo


@pytest.mark.parametrize("arms", [True, False])
def test_the_jobs_own_merge_names_the_commit_it_checked_where_the_forge_can_hold_it(
        repo, tmp_path, arms):
    asked: list[tuple[dict, str]] = []

    class Forge(skeleton.FakeForge):
        arms_a_named_head = arms

        def merge_pr(self, *, pr, **more):
            pushed = _git("rev-parse", self.opened["head"], cwd=repo.parent / "origin.git")
            asked.append((more, pushed))
            super().merge_pr(pr=pr)

    runner = skeleton._runner(
        repo, skeleton.FakeTracker(skeleton._sizing_ticket_id("#30")),
        Manifest(merge_policy="auto", validate={"test": "true", "security": "true"}), tmp_path,
        forge=Forge())

    assert runner.run("#30").state is JobState.DONE
    (said, pushed), = asked
    assert said == ({"head": pushed} if arms else {})


def test_the_jobs_own_merge_on_a_forge_that_cannot_arm_a_pin_hands_the_watch_the_checked_head(
        repo, tmp_path):
    """GitHub cannot hold an armed merge to a commit: the machine asks no arm and gives the watch
    the head it checked, which merges that commit at once when clean."""
    asked: list[tuple[dict, str]] = []

    class Forge(skeleton.FakeForge):
        arms_a_named_head = False
        pins_its_merge_at_once = True

        def merge_pr(self, *, pr, **more):
            asked.append((more, ""))
            super().merge_pr(pr=pr)

    from beeverforge.observability import InMemoryEventSink

    events = InMemoryEventSink()
    runner = skeleton._runner(
        repo, skeleton.FakeTracker(skeleton._sizing_ticket_id("#30")),
        Manifest(merge_policy="auto", validate={"test": "true", "security": "true"}), tmp_path,
        forge=Forge(), events=events)

    got = runner.run("#30")

    assert got.state is JobState.PR_OPEN and got.auto_merge is True
    assert asked == []
    assert got.merge_head and len(got.merge_head) == 40
    said = [e.message for e in events.events]
    assert not any("armed" in m for m in said), said
    assert any("merge handed to the watch" in m for m in said), said


def test_the_jobs_own_merge_holds_when_the_checked_commit_could_not_be_read(repo, tmp_path):
    asked: list[dict] = []

    class Forge(skeleton.FakeForge):
        arms_a_named_head = True

        def merge_pr(self, *, pr, **more):
            asked.append(more)
            super().merge_pr(pr=pr)

    runner = skeleton._runner(
        repo, skeleton.FakeTracker(skeleton._sizing_ticket_id("#30")),
        Manifest(merge_policy="auto", validate={"test": "true", "security": "true"}), tmp_path,
        forge=Forge())
    runner._head = lambda ws: ""

    got = runner.run("#30")

    assert asked == []
    assert got.state is JobState.ON_HOLD
    assert "commit" in (got.note or "") and "nothing was merged" in (got.note or "")


@pytest.mark.parametrize("bad", ["c" * 7, "not-a-sha", "g" * 40, "c" * 39, "c" * 41,
                                 "c" * 63, "c" * 65],
                         ids=["short", "words", "not hex", "too short", "41 characters",
                              "63 characters", "too long"])
async def test_a_malformed_commit_is_refused_before_the_seal_is_spent(monkeypatch, bad):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import FLOOR, INVALID, Actor

    async def never_connected():
        raise AssertionError("a malformed commit reached the engine")

    monkeypatch.setattr(catalog, "_project", lambda name: (SimpleNamespace(name="p"), None))
    monkeypatch.setattr(catalog, "_connected", never_connected)
    by = Actor(id="techlead", display="the Tech Lead", via="techlead", admin=True,
               scopes=frozenset({FLOOR}))

    out = await catalog._merge(project="p", issue="12", by=by, head=bad)

    assert out.ok is False and out.code == INVALID
    assert "full name" in out.message and "nothing was merged" in out.message


# ── the activity hands the forge the commit only when there is one ──────────────────────────────

class _Forge:
    def __init__(self) -> None:
        self.asked: list[dict] = []

    def merge_pr(self, *, pr, repo="", **more):
        self.asked.append({"pr": pr, **more})


async def _merge_activity(monkeypatch, **input_more) -> list[dict]:
    from beeverforge.runtime.temporal import activities

    fake = _Forge()
    monkeypatch.setattr(activities, "_forge_for", lambda project: fake)
    monkeypatch.setattr(activities, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: n))
    refusal = await activities.merge_pr_saying_why(
        MergeCheckInput(project="p", pr_url="https://forge.example/pr/7", **input_more))
    assert refusal == ""
    return fake.asked


async def test_the_merge_activity_passes_the_commit_it_was_given(monkeypatch):
    assert await _merge_activity(monkeypatch, head=HEAD) == [
        {"pr": "https://forge.example/pr/7", "head": HEAD}]


async def test_the_mergeability_read_carries_the_head_it_was_read_on(monkeypatch):
    from beeverforge.runtime.temporal import activities

    class Forge:
        def mergeable_state(self, *, pr):
            return "clean"

        def pr_head_sha(self, *, pr):
            return HEAD

    monkeypatch.setattr(activities, "_forge_for", lambda project: Forge())
    monkeypatch.setattr(activities, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: n))

    got = await activities.pr_mergeable_state(
        MergeCheckInput(project="p", pr_url="https://forge.example/pr/7", with_head=True))

    assert got == f"clean@{HEAD}"


async def test_an_input_recorded_before_the_commit_existed_merges_as_it_did(monkeypatch):
    assert await _merge_activity(monkeypatch) == [{"pr": "https://forge.example/pr/7"}]
    old = MergeCheckInput.model_validate({"project": "p", "pr_url": "https://forge.example/pr/7"})
    assert old.head == ""


# ── the engine: the catalogue's act, the gate's answer, the workflow, the activity ──────────────

_HEADS: list[str] = []


@activity.defn(name="merge_pr_saying_why")
async def _recording_merge(inp: MergeCheckInput) -> str:
    _HEADS.append(inp.head)
    _MERGED.append(inp.pr_url)
    return ""


_MOCKS = [m for m in MOCKS if m is not mock_merge] + [_recording_merge]


async def _at_the_gate(env):
    h = await env.client.start_workflow(
        JobWorkflow.run,
        JobParams(project="p", issue="12", promote=False, merge_deadline_days=3650,
                  impediment_deadline_days=1),
        id=view.job_id("p", "12") + f"-{uuid.uuid4().hex[:6]}", task_queue=TQ)
    from tests.test_the_merge_gate_is_heard_on_every_path import _napping_after_a_repair

    await _napping_after_a_repair(h)
    return h


async def test_a_merge_asked_with_a_commit_reaches_the_forges_activity_with_it(env, monkeypatch):
    from beeverforge.actions import catalog

    _HEADS.clear()
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=_MOCKS):
        h = await _at_the_gate(env)
        monkeypatch.setattr(catalog, "_project", lambda name: (SimpleNamespace(name="p"), None))

        async def connected():
            return env.client, None

        monkeypatch.setattr(catalog, "_connected", connected)
        monkeypatch.setattr(view, "job_handle", lambda client, project, issue: h)
        from beeverforge.actions.base import FLOOR, Actor

        by = Actor(id="techlead", display="the Tech Lead", via="techlead", admin=True,
                   scopes=frozenset({FLOOR}))
        out = await catalog._merge(project="p", issue="12", by=by, comment="green", head=HEAD)
        assert out.ok, out.message
        await h.result()

    assert _HEADS == [HEAD]


async def test_a_merge_whose_commit_is_not_the_one_that_was_sealed_is_dropped(env):
    """The seal covers what the job acts on (`gate_seal`), and it acts on the commit."""
    _HEADS.clear()
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=_MOCKS):
        h = await _at_the_gate(env)
        # each dropped answer wakes the watch once, and a red check would spend a repair on each:
        # the job would end `CI still failing` before the answer that is the person's own
        _CI[0] = CiDecision(verdict="pending", action=WAIT)
        for checks, sent in enumerate((["d" * 40], []), start=1):     # another commit, and none
            seal = gate_seal.seal(gate_seal.MERGE_GATE, h.id, "merge", "", "a-person", HEAD)
            await h.signal(JobWorkflow.human_merge_gate, args=["merge", "", "a-person", seal, *sent])
            while await seal_checks_done(h) < checks:
                await env.sleep(1)
        assert _HEADS == []
        await answer_merge_gate(h, "merge", "", "a-person")
        await h.result()

    assert _HEADS == [""]


async def test_an_answer_recorded_before_the_commit_existed_still_merges(env):
    _HEADS.clear()
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=_MOCKS):
        h = await _at_the_gate(env)
        await answer_merge_gate(h, "merge", "", "a-person")      # four arguments, as before
        await h.result()

    assert _HEADS == [""]


async def test_the_self_heal_passes_the_head_the_clean_read_was_made_on(env):
    """The self-heal merges the commit the clean read was made on, not whatever the branch holds."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    forced: list[MergeCheckInput] = []

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        return "merged" if forced else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="success")

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return f"clean@{HEAD}"

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return True

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True)), status, read, mergeable, force, describe,
                  *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()

    assert got.state == JobState.MERGED
    assert [ask.head for ask in forced] == [HEAD]


async def test_a_refused_pinned_self_heal_holds_instead_of_polling_to_the_deadline(env):
    """The job's own merge checked HEAD; a push moved the head; the pinned merge is refused, and
    the job holds naming the refusal instead of re-polling to the deadline."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    pushed = "d" * 40
    forced: list[MergeCheckInput] = []
    statuses: list[str] = []

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        statuses.append("status")
        return "merged" if len(statuses) > 2 else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="success")

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return f"clean@{pushed}"

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return False

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, force,
                  describe, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=14),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()

    assert got.state is JobState.ON_HOLD
    assert "mergeable but not landing" in (got.note or "")
    assert "nothing was merged" in (got.note or "")
    assert [ask.head for ask in forced] == [HEAD], "the checked commit wins over the pushed head"
    assert len(statuses) == 2, "a refused pinned merge was re-polled instead of holding"


async def test_a_pinned_self_heal_refused_because_the_pull_request_already_merged_is_merged(env):
    """A refusal after somebody merged the pull request meanwhile is not held on: the forge's
    read says merged, and the top of the loop settles the job as merged."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    forced: list[MergeCheckInput] = []
    statuses: list[str] = []

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        statuses.append("status")
        return "merged" if len(statuses) > 1 else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="success")

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return f"clean@{'d' * 40}"

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return False

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, force,
                  describe, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=14),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()

    assert got.state is JobState.MERGED
    assert "mergeable but not landing" not in (got.note or "")
    assert [ask.head for ask in forced] == [HEAD]


async def test_a_github_pull_request_with_no_checks_still_lands_on_its_checked_commit(env):
    """Nothing ran (`none`) is not a green check, but on GitHub the job's own merge was deferred
    to the watch after the gates and the review passed; a clean pull request with no checks it
    requires still lands at the commit that was checked."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    forced: list[MergeCheckInput] = []
    polls: list[str] = []

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        if forced:
            return "merged"
        polls.append("status")
        return "open" if len(polls) == 1 else "closed"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="none", action=WAIT)

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return f"clean@{HEAD}"

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return True

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, force,
                  describe, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()

    assert got.state is JobState.MERGED
    assert [ask.head for ask in forced] == [HEAD]


async def test_the_self_heal_follows_a_head_the_factory_updated_with_the_branch(env):
    """`update_pr_branch` makes a new commit on GitHub: the self-heal pins to THAT head, not the
    job's old merge_head, which the branch no longer has."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    newer = "e" * 40
    forced: list[MergeCheckInput] = []
    states = iter(["behind", f"clean@{newer}"])

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        return "merged" if forced else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="success")

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return next(states)

    @activity.defn(name="update_pr_branch")
    async def update(inp) -> bool:
        return True

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return True

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, update, force,
                  describe, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()

    assert got.state is JobState.MERGED
    assert [ask.head for ask in forced] == [newer]


async def test_the_self_heal_follows_a_head_a_person_s_adjust_pushed(env):
    """A person's adjust pushed a new head while the machine merge was deferred: the self-heal
    pins to the head the adjust pushed, not the one the job checked before it."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    newer = "a" * 40
    forced: list[MergeCheckInput] = []
    states = iter(["blocked", f"clean@{newer}"])

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        return "merged" if forced else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="pending", action=WAIT)

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return next(states)

    @activity.defn(name="adjust_pr")
    async def adjust(inp: AdjustInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True)

    @activity.defn(name="card_adjusted")
    async def adjusted(inp) -> str:
        return "told"

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return True

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, adjust,
                  adjusted, force, describe, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        for _ in range(200):
            gate = await h.query(JobWorkflow.awaiting_merge)
            if gate and gate.get("gate_live") and not gate.get("working"):
                break
            await asyncio.sleep(0.05)
        else:
            await h.terminate("the gate never opened")
            raise AssertionError("the merge gate never opened")
        await answer_merge_gate(h, "adjust", "fix the button", "ana")
        got = await h.result()

    assert got.state is JobState.MERGED
    assert [ask.head for ask in forced] == [newer]


async def test_the_self_heal_follows_a_head_a_ci_repair_pushed(env):
    """A CI repair pushes a new head: the self-heal pins to that head, not the stale one."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    newer = "f" * 40
    forced: list[MergeCheckInput] = []
    decisions = iter([CiDecision(verdict="failure", action=REPAIR),
                      CiDecision(verdict="success")])

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        return "merged" if forced else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return next(decisions)

    @activity.defn(name="repair_ci")
    async def repair(inp: CiRepairInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True)

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return f"clean@{newer}"

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return True

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    mocks = [m for m in loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                 auto_merge=True, merge_head=HEAD)) if m is not loop._repair_stops]
    activities = [*mocks, status, read, repair, mergeable, force, describe,
                  *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()

    assert got.state is JobState.MERGED
    assert [ask.head for ask in forced] == [newer]
