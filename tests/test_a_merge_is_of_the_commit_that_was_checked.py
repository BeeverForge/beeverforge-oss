"""A merge made after a check is of the COMMIT that was checked, on every road it takes (the Tech
Lead's `merge` tool -> the catalogue's `merge` -> the gate's answer -> the job's activity -> the
forge), and a forge that merges "the branch as it stands" is never asked to for a commit it was
told of.

Each forge's row reads the request the adapter really makes: the GitHub row the `gh` command line
it runs, the Azure DevOps row the body it sends. The engine rows run the real workflow on the
time-skipping engine; an answer recorded BEFORE the head existed (four signal arguments) replays
and merges as it did.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import asyncio
import subprocess
import time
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
from beeverforge.contracts import AgentRunResult, JobState, Manifest, RunResult
from beeverforge.contracts.checks import REPAIR, WAIT, CiDecision
from beeverforge.contracts.run import PassAccount
from beeverforge.runtime.temporal import view
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    CiRepairInput,
    JobParams,
    MergeAskedInput,
    MergeCheckInput,
    RunJobInput,
)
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
    mock_run_job,
)
from tests.the_tree_read_once import parsed

#: THE TWO ENGINE ROWS START THEIR OWN ENGINE (`conftest.OWNS_ITS_ENGINE`)
pytestmark = pytest.mark.owns_its_engine

HEAD = "c" * 40


@pytest.fixture
async def env():
    async with await WorkflowEnvironment.start_time_skipping() as started:
        yield started


@activity.defn(name="merge_cannot_be_pinned")
async def _pinnable_merge(inp) -> str:
    """The watch's question: this forge can pin a merge, so it has nothing to hold on."""
    return ""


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


def test_the_local_forge_reads_the_head_and_its_mergeability_at_that_commit(proposal):
    local, pr, bare = proposal
    checked = _git("rev-parse", "card", cwd=bare)

    assert local.pr_head_sha(pr=pr) == checked
    assert local.mergeable_state_at(pr=pr) == f"clean@{checked}"


def test_the_local_forge_reads_the_head_commit_of_its_pull_request(proposal):
    local, pr, bare = proposal

    assert local.pr_head_sha(pr=pr) == _git("rev-parse", "card", cwd=bare)


def test_the_local_forge_pins_a_force_merge_to_the_checked_commit(proposal):
    local, pr, bare = proposal
    checked = _git("rev-parse", "card", cwd=bare)

    local.force_merge_pinned(pr=pr, head=checked)

    assert local.pr_status(pr=pr) == "merged"
    assert _git("rev-parse", "main", cwd=bare) == checked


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


def test_azure_devops_hands_its_own_merge_to_the_watch_pinned_to_the_checked_commit():
    """It cannot arm a pinned merge, so the machine does not arm auto-complete there: the watch
    waits until the forge reads the pull request clean and completes the checked commit pinned."""
    f = forge({})

    assert f.pins_its_merge_at_once is True
    assert getattr(f, "arms_a_named_head", False) is False


def test_azure_devops_reads_the_mergeability_and_the_head_at_that_commit():
    f = forge({"GET git/pullrequests/1": PR_MERGED,
               "GET policy/evaluations": {"value": []}})
    source = PR_MERGED["lastMergeSourceCommit"]["commitId"]

    assert f.mergeable_state_at(pr="1") == f"clean@{source}"


def test_azure_devops_reads_the_head_commit_of_the_pull_request():
    f = forge({"GET git/pullrequests/1": PR_MERGED})

    assert f.pr_head_sha(pr="1") == PR_MERGED["lastMergeSourceCommit"]["commitId"]


def test_azure_devops_pins_a_force_merge_to_the_checked_commit():
    f = forge({"GET git/pullrequests/1": PR_MERGED,
               "PATCH git/repositories/fx-ado/pullrequests/1": {}})

    f.force_merge_pinned(pr="1", head=HEAD)

    body = f.fake.body_for("PATCH", "git/repositories/fx-ado/pullrequests/1")
    assert body["status"] == "completed"
    assert body["lastMergeSourceCommit"] == {"commitId": HEAD}
    assert body["completionOptions"]["bypassPolicy"] is True
    assert body["completionOptions"]["bypassReason"]


def test_azure_devops_records_the_merge_watch_s_reason_and_the_operator_s_for_a_person():
    """The self-heal's pinned merge and a person's merge are both recorded past the policies, each
    with its own true reason: the watch's checks passed on that commit, or a person said so."""
    watch = forge({"GET git/pullrequests/1": PR_MERGED,
                   "PATCH git/repositories/fx-ado/pullrequests/1": {}})
    watch.force_merge_pinned(pr="1", head=HEAD)
    person = forge({"GET git/pullrequests/1": PR_MERGED,
                    "PATCH git/repositories/fx-ado/pullrequests/1": {}})
    person.force_merge(pr="1")

    watched = watch.fake.body_for(
        "PATCH", "git/repositories/fx-ado/pullrequests/1")["completionOptions"]
    theirs = person.fake.body_for(
        "PATCH", "git/repositories/fx-ado/pullrequests/1")["completionOptions"]
    assert watched["bypassPolicy"] is True and theirs["bypassPolicy"] is True
    assert "merge watch" in watched["bypassReason"]
    assert "every required check passed on this commit" in watched["bypassReason"]
    assert theirs["bypassReason"] == (
        "merged by the delivery platform on an operator's explicit instruction")
    assert watched["bypassReason"] != theirs["bypassReason"]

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


def test_a_job_with_no_durable_watch_merges_the_checked_commit_in_hand(repo, tmp_path):
    """The attended driver has no workflow to land a merge GitHub cannot arm pinned: it asks the
    forge in hand for the commit it checked, so the pull request is not left open with nothing
    armed."""
    asked: list[str] = []

    class Forge(skeleton.FakeForge):
        arms_a_named_head = False
        pins_its_merge_at_once = True

        def merge_pr(self, *, pr, head="", **more):
            pushed = _git("rev-parse", self.opened["head"], cwd=repo.parent / "origin.git")
            asked.append(head)
            assert head == pushed
            super().merge_pr(pr=pr)

    runner = skeleton._runner(
        repo, skeleton.FakeTracker(skeleton._sizing_ticket_id("#30")),
        Manifest(merge_policy="auto", validate={"test": "true", "security": "true"}), tmp_path,
        forge=Forge())
    runner.merge_watch = False

    got = runner.run("#30")

    assert got.state is JobState.DONE
    assert len(asked) == 1 and len(asked[0]) == 40


def test_a_merge_completing_asynchronously_is_read_again_until_it_lands(repo, tmp_path, monkeypatch):
    """Azure DevOps completes asynchronously: the attended driver reads `pr_merged` again over a
    bounded time and ends merged when it turns True, not held on a single early read."""
    reads, slept, asked = [], [], []

    class Forge(skeleton.FakeForge):
        arms_a_named_head = False
        pins_its_merge_at_once = True

        def merge_pr(self, *, pr, head="", **more):
            asked.append(head)

        def pr_merged(self, *, pr):
            reads.append("read")
            return len(reads) >= 3

    from beeverforge.orchestrator import machine as orchestrator_machine

    monkeypatch.setattr(orchestrator_machine, "time",
                        SimpleNamespace(sleep=slept.append, monotonic=time.monotonic))
    runner = skeleton._runner(
        repo, skeleton.FakeTracker(skeleton._sizing_ticket_id("#30")),
        Manifest(merge_policy="auto", validate={"test": "true", "security": "true"}), tmp_path,
        forge=Forge())
    runner.merge_watch = False

    got = runner.run("#30")

    assert got.state is JobState.DONE
    assert len(asked) == 1 and len(asked[0]) == 40
    assert len(reads) >= 3
    assert slept, "the job read the async completion without waiting between reads"


def test_a_pinned_merge_still_completing_ends_pr_open_and_asks_nobody(repo, tmp_path, monkeypatch):
    """Still not merged after the bounded reads and not refused: the completion request stands,
    the job ends PR_OPEN as before a pinned merge existed, never ON_HOLD and asking nobody."""
    reads, slept, asked = [], [], []

    class Forge(skeleton.FakeForge):
        arms_a_named_head = False
        pins_its_merge_at_once = True

        def merge_pr(self, *, pr, head="", **more):
            asked.append(head)

        def pr_merged(self, *, pr):
            reads.append("read")
            return False

    from beeverforge.orchestrator import machine as orchestrator_machine

    monkeypatch.setattr(orchestrator_machine, "time",
                        SimpleNamespace(sleep=slept.append, monotonic=time.monotonic))
    tracker = skeleton.FakeTracker(skeleton._sizing_ticket_id("#30"))
    runner = skeleton._runner(
        repo, tracker,
        Manifest(merge_policy="auto", validate={"test": "true", "security": "true"}), tmp_path,
        forge=Forge())
    runner.merge_watch = False

    got = runner.run("#30")

    assert got.state is JobState.PR_OPEN and got.auto_merge is True
    assert got.state is not JobState.ON_HOLD
    assert len(asked) == 1 and len(asked[0]) == 40
    assert len(reads) > 3 and sum(slept) <= 60
    assert tracker.comments == [] and tracker.assign_history == [], "the job asked somebody"


@pytest.mark.parametrize("human", [False, True], ids=["ci repair", "a person's adjust"])
def test_a_real_repair_pass_records_the_head_it_pushed_on_its_pass_account(repo, tmp_path, human):
    """`JobRunner.repair_ci` writes `PassAccount.head` for a CI repair and for an adjust pass
    (`human=True`): the head the pass pushed, read from the branch, not a mocked account."""
    _git("checkout", "-q", "-b", "beeverforge/9", cwd=repo)
    (repo / "broken.py").write_text("x\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-qm", "wip", cwd=repo)
    _git("push", "-qu", "origin", "beeverforge/9", cwd=repo)
    _git("checkout", "-q", "main", cwd=repo)
    _git("branch", "-D", "beeverforge/9", cwd=repo)

    class _Agent:
        def execute(self, *, sandbox, workspace, context):
            raise AssertionError("a repair pass called execute")

        def repair(self, *, sandbox, workspace, context, failure_log):
            (workspace.path / "fixed.py").write_text("FIXED = True\n")
            return AgentRunResult(ok=True, summary="fixed", cost_usd=0.01, actions=[])

    runner = skeleton._runner(
        repo, skeleton.FakeTracker(skeleton._sizing_ticket_id("#9")),
        Manifest(validate={"test": "true"}), tmp_path, agent=_Agent())
    got = runner.repair_ci(
        "#9", "make the button blue" if human else "CI failed: test_x broke",
        pr_url="https://forge/pr/1", human=human)

    pushed = _git("rev-parse", "beeverforge/9", cwd=repo.parent / "origin.git")
    assert got.state is JobState.PR_OPEN, got.note
    assert [p.kind for p in got.agent_passes] == ["adjust" if human else "CI repair"]
    assert [p.head for p in got.agent_passes] == [pushed]


@pytest.mark.whole_tree
def test_every_production_runner_has_a_merge_watch_except_the_attended_driver():
    """A runner on a forge that cannot arm a pinned merge needs either a durable watch or a merge
    in hand. Every production runner built in `beeverforge` goes through `build_runner` (whose
    one `JobRunner` call forwards `merge_watch`): only the attended driver turns the watch off
    with `merge_watch=False`. The offline test harness under `beeverforge/testing/` builds its
    own runner to substitute doubles, and may not turn the watch off either."""
    import ast
    import pathlib

    calls: dict[str, int] = {}
    off: list[str] = []
    direct: list[str] = []
    harness: list[str] = []
    forwarded = False
    for path in sorted(pathlib.Path("beeverforge").rglob("*.py")):
        for node in ast.walk(parsed(path)):
            if not isinstance(node, ast.Call):
                continue
            named = (node.func.id if isinstance(node.func, ast.Name)
                     else node.func.attr if isinstance(node.func, ast.Attribute) else "")
            if named not in ("build_runner", "JobRunner"):
                continue
            kws = {kw.arg: kw.value for kw in node.keywords}
            calls[str(path)] = calls.get(str(path), 0) + 1
            if isinstance(kws.get("merge_watch"), ast.Constant) \
                    and kws["merge_watch"].value is False:
                off.append(str(path))
            if named == "JobRunner":
                if str(path).startswith("beeverforge/testing/"):
                    harness.append(str(path))
                    continue
                direct.append(str(path))
                if str(path) == "beeverforge/factory.py":
                    mw = kws.get("merge_watch")
                    forwarded = isinstance(mw, ast.Name) and mw.id == "merge_watch"
    assert calls, "no runner construction was read"
    assert sorted(off) == ["beeverforge/cli.py"], (
        "the attended driver must be the only runner that turns the durable merge watch off")
    assert direct == ["beeverforge/factory.py"], direct
    assert harness == ["beeverforge/testing/local_flow.py"], harness
    assert forwarded, "the factory must forward merge_watch to JobRunner"
    assert "beeverforge/runtime/temporal/activities.py" in calls
    assert "beeverforge/runtime/boxed_job.py" in calls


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

    def merge_pr(self, *, pr, repo="", head=""):
        self.asked.append({"pr": pr, **({"head": head} if head else {})})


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


async def _at_the_gate(env, *, repaired: bool = True):
    if not repaired:
        _CI[0] = CiDecision(verdict="pending", action=WAIT)
    h = await env.client.start_workflow(
        JobWorkflow.run,
        JobParams(project="p", issue="12", promote=False, merge_deadline_days=3650,
                  impediment_deadline_days=1),
        id=view.job_id("p", "12") + f"-{uuid.uuid4().hex[:6]}", task_queue=TQ)
    from tests.test_the_merge_gate_is_heard_on_every_path import _napping_after_a_repair, _until

    if repaired:
        await _napping_after_a_repair(h)
        return h

    async def open_():
        return (await h.query(JobWorkflow.awaiting_merge) or {}).get("gate_live")
    await _until("the gate open", open_)
    return h


_COMPLETED: list[str] = []


@activity.defn(name="run_job")
async def _read_at_the_commit(inp: RunJobInput) -> RunResult:
    return (await mock_run_job(inp)).model_copy(update={"read_at": HEAD})


@activity.defn(name="what_holds_the_merge")
async def _nothing_holds_it(inp: MergeAskedInput) -> None:
    return None


@activity.defn(name="complete_the_commit")
async def _recording_completion(inp: MergeCheckInput) -> str:
    _COMPLETED.append(inp.head)
    _MERGED.append(inp.pr_url)
    return ""


#: …and what the Tech Lead's own merge asks besides: what the review read, and the policy
_LEADS = [*(m for m in _MOCKS if m is not mock_run_job), _read_at_the_commit, _nothing_holds_it,
          _recording_completion]


@pytest.mark.parametrize("who,asked,completed", [
    ({"id": "techlead", "display": "the Tech Lead", "via": "techlead"}, [], [HEAD]),
    ({"id": "ana", "display": "Ana", "via": "panel"}, [HEAD], [])],
    ids=["the tech lead", "a person"])
async def test_a_merge_asked_with_a_commit_reaches_the_forges_activity_with_it(
        env, monkeypatch, who, asked, completed):
    """By the road of each: a person's order is the gate's, the Tech Lead's own is asked of the forge
    at that commit and arms nothing."""
    from beeverforge.actions import catalog

    _HEADS.clear(), _COMPLETED.clear()
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=_LEADS):
        # a repair is a push no review of this bed reads, and the Tech Lead merges none of those
        h = await _at_the_gate(env, repaired=bool(asked))
        monkeypatch.setattr(catalog, "_project", lambda name: (SimpleNamespace(name="p"), None))

        async def connected():
            return env.client, None

        monkeypatch.setattr(catalog, "_connected", connected)
        monkeypatch.setattr(view, "job_handle", lambda client, project, issue: h)
        from beeverforge.actions.base import FLOOR, Actor

        by = Actor(**who, admin=True, scopes=frozenset({FLOOR}))
        out = await catalog._merge(project="p", issue="12", by=by, comment="green", head=HEAD)
        assert out.ok, out.message
        await h.result()

    assert (_HEADS, _COMPLETED) == (asked, completed)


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

    @activity.defn(name="pr_head_sha")
    async def head(inp) -> str:
        return pushed

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, force, head,
                  describe, _pinnable_merge, *loop._quiet_notifiers()]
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
    assert got.branch == "beeverforge/9", "the hold lost the branch a resume needs"


async def test_a_passing_error_on_the_pinned_self_heal_is_tried_again_and_lands(env):
    """A 502 or a rate limit on the pinned merge is not a moved branch: while the head is still
    the checked commit, the next poll tries again instead of holding."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    forced: list[MergeCheckInput] = []
    landed = [False]
    heads: list[str] = []

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        return "merged" if landed[0] else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="success")

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return f"clean@{HEAD}"

    @activity.defn(name="pr_head_sha")
    async def head(inp) -> str:
        heads.append("head")
        return HEAD

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        if len(forced) == 1:
            return False
        landed[0] = True
        return True

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, force, head,
                  describe, _pinnable_merge, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()

    assert got.state is JobState.MERGED
    assert [ask.head for ask in forced] == [HEAD, HEAD]
    assert heads, "the refusal was held without reading whether the branch moved"


async def test_a_resumed_hold_after_a_refused_pinned_self_heal_returns_to_the_merge(env):
    """A refused pinned self-heal holds with the fields a resume needs: continuing the card goes
    back to the merge watch with the live result, not through the agent again."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop
    from tests.a_job_workflow_on_a_test_queue import _wait_parked

    runs: list[object] = []
    forced: list[MergeCheckInput] = []
    landed = [False]
    moved = "d" * 40

    @activity.defn(name="run_job")
    async def run(inp: RunJobInput) -> RunResult:
        runs.append(inp)
        if len(runs) > 1:
            return RunResult(ticket_id=inp.issue, state=JobState.MERGED,
                             pr_url="https://x/pr/2")
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url="https://x/pr/1",
                         branch="beeverforge/9", auto_merge=True, merge_head=HEAD)

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        return "merged" if landed[0] else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="success")

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return f"clean@{HEAD}"

    @activity.defn(name="pr_head_sha")
    async def head(inp) -> str:
        return moved

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        if len(forced) == 1:
            return False
        landed[0] = True
        return True

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(run), status, read, mergeable, force, head, describe,
                  _pinnable_merge, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=14),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        await _wait_parked(h)
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        got = await h.result()

    assert got.state is JobState.MERGED
    assert len(runs) == 1, "continuing the card ran the agent again over an open pull request"
    assert got.branch == "beeverforge/9"
    assert [ask.head for ask in forced] == [HEAD, HEAD]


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

    @activity.defn(name="pr_head_sha")
    async def head(inp) -> str:
        return "d" * 40

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, force, head,
                  describe, _pinnable_merge, *loop._quiet_notifiers()]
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


@pytest.fixture
def a_pass_leaves_the_merge_armed(monkeypatch):
    """The job began before a pass took the merge back (`A_PASS_ARMS_NOTHING`): the watch still
    merges by itself what a pass of its own pushed."""
    from temporalio import workflow as tw

    from beeverforge.runtime.temporal import workflow as wfmod

    real = tw.patched
    monkeypatch.setattr(tw, "patched", lambda name: False
                        if name.startswith(wfmod.A_PASS_ARMS_NOTHING) else real(name))


async def test_the_update_branch_activity_returns_the_head_it_left(monkeypatch):
    from beeverforge.runtime.temporal import activities

    before, left = "d" * 40, "e" * 40
    reads = iter([before, before, left])

    class Forge:
        push_shows_seconds = (0, 0)

        def update_branch(self, *, pr) -> bool:
            return True

        def pr_head_sha(self, *, pr) -> str:
            return next(reads)

    monkeypatch.setattr(activities, "_forge_for", lambda project: Forge())
    monkeypatch.setattr(activities, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: n))

    got = await activities.update_pr_branch(
        MergeCheckInput(project="p", pr_url="https://forge.example/pr/7"))

    assert got == left, "a read before GitHub shows the new head was pinned as the update's"


async def test_the_self_heal_pins_the_head_the_factory_updated_with_the_branch_and_refuses_a_later_push(env):
    """`update_pr_branch` makes a new commit P and the activity returns it; someone then pushes L
    before the clean read. The self-heal pins P, the forge refuses the merge of P at L, and the
    unread L is never merged."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    pushed, later = "e" * 40, "d" * 40
    forced: list[MergeCheckInput] = []
    statuses: list[str] = []
    states = iter(["behind", f"clean@{later}"])

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        statuses.append("status")
        return "merged" if len(statuses) > 20 else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="success")

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return next(states)

    @activity.defn(name="update_pr_branch")
    async def update(inp) -> str:
        return pushed

    @activity.defn(name="pr_head_sha")
    async def head(inp) -> str:
        return later

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return False

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, update, force,
                  head, describe, _pinnable_merge, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=14),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()

    assert got.state is JobState.ON_HOLD
    assert "moved after the check" in (got.note or "")
    assert [ask.head for ask in forced] == [pushed], "the unread later push was merged"


async def test_the_self_heal_pins_the_head_a_person_s_adjust_pushed_and_refuses_a_later_push(
        env, a_pass_leaves_the_merge_armed):
    """A person's adjust pushed P; someone then pushes L before the clean read. The self-heal
    pins P, refuses at L, and the unread L is never merged."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    pushed, later = "a" * 40, "b" * 40
    forced: list[MergeCheckInput] = []
    statuses: list[str] = []
    states = iter(["blocked", f"clean@{later}"])

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        statuses.append("status")
        return "merged" if len(statuses) > 20 else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="pending", action=WAIT)

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return next(states)

    @activity.defn(name="adjust_pr")
    async def adjust(inp: AdjustInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True,
                         agent_passes=[PassAccount(kind="adjust", words="changed", head=pushed)])

    @activity.defn(name="card_adjusted")
    async def adjusted(inp) -> str:
        return "told"

    @activity.defn(name="pr_head_sha")
    async def head(inp) -> str:
        return later

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return False

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, adjust,
                  adjusted, force, head, describe, _pinnable_merge, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=14),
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

    assert got.state is JobState.ON_HOLD
    assert "moved after the check" in (got.note or "")
    assert [ask.head for ask in forced] == [pushed], "the unread later push was merged"


async def test_the_self_heal_pins_the_head_a_ci_repair_pushed_and_refuses_a_later_push(
        env, a_pass_leaves_the_merge_armed):
    """A CI repair pushes P; someone then pushes L before the clean read. The self-heal pins P,
    refuses at L, and the unread L is never merged."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    pushed, later = "f" * 40, "e" * 40
    forced: list[MergeCheckInput] = []
    statuses: list[str] = []
    decisions = iter([CiDecision(verdict="failure", action=REPAIR),
                      CiDecision(verdict="success")])

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        statuses.append("status")
        return "merged" if len(statuses) > 20 else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return next(decisions)

    @activity.defn(name="repair_ci")
    async def repair(inp: CiRepairInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True,
                         agent_passes=[PassAccount(kind="CI repair", words="fixed", head=pushed)])

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return f"clean@{later}"

    @activity.defn(name="pr_head_sha")
    async def head(inp) -> str:
        return later

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return False

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    mocks = [m for m in loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                 auto_merge=True, merge_head=HEAD)) if m is not loop._repair_stops]
    activities = [*mocks, status, read, repair, mergeable, force, head, describe,
                  _pinnable_merge, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=14),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()

    assert got.state is JobState.ON_HOLD
    assert "moved after the check" in (got.note or "")
    assert [ask.head for ask in forced] == [pushed], "the unread later push was merged"


async def test_the_self_heal_follows_the_next_clean_read_when_an_older_pass_names_no_head(
        env, a_pass_leaves_the_merge_armed):
    """An older box names no head on its pass: the next clean read's head replaces the checked one,
    as it did before passes could name the commit they pushed."""
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    later = "d" * 40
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
                         code_changed=True,
                         agent_passes=[PassAccount(kind="CI repair", words="fixed", head="")])

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return f"clean@{later}"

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
    assert [ask.head for ask in forced] == [later]


# ── finding: a forge that cannot pin a merge, and the history before the commit was named ───────

async def test_a_forge_that_cannot_pin_a_merge_is_held_and_told_so_instead_of_polling(env, monkeypatch):
    """A forge without `pinned_merge` never merges and is never left polling in silence: the watch
    holds naming the capability's own sentence, and does not read the head after the refusal."""
    from beeverforge.contracts.forge_capabilities import cannot
    from beeverforge.runtime.temporal import activities as acts
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    class Forge:
        display_name = "Acme Forge"
        capabilities = frozenset({"changed_files"})

        def merge_pr(self, *, pr, repo="", head=""):
            raise AssertionError("a merge was attempted on a forge that cannot pin one")

    fake = Forge()
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: n))
    monkeypatch.setattr(acts, "_forge_for", lambda _project: fake)

    forced: list[MergeCheckInput] = []
    heads: list[str] = []
    statuses: list[str] = []

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        statuses.append("status")
        return "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return CiDecision(verdict="success")

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return f"clean@{HEAD}"

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return False

    @activity.defn(name="pr_head_sha")
    async def head(inp) -> str:
        heads.append("head")
        return "d" * 40

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    activities = [*loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                      auto_merge=True, merge_head=HEAD)), status, read, mergeable, force, head,
                  describe, acts.merge_cannot_be_pinned, *loop._quiet_notifiers()]
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=activities):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=14),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()

    assert got.state is JobState.ON_HOLD
    assert cannot(fake, "pinned_merge") in (got.note or ""), got.note
    assert "nothing was merged" in (got.note or "")
    assert len(forced) == 1, "the unpinnable forge was retried instead of held"
    assert heads == [], "the head was read after a refusal no pin could explain"
    assert got.merge_refused is True and got.branch == "beeverforge/9"


def _patched_as(monkeypatch, marker: str, answer: bool):
    from temporalio import workflow as tw

    real = tw.patched
    monkeypatch.setattr(tw, "patched", lambda name: answer if name == marker else real(name))


async def test_a_history_with_a_pushed_repair_and_nothing_ran_replays_deterministically(
        env, monkeypatch, a_pass_leaves_the_merge_armed):
    """A history recorded before the commit was named carries a repair pass's head and `none`
    checks: it replays without opening the self-heal that `merge_head` would open today."""
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.worker import Replayer

    from beeverforge.runtime.temporal import workflow as wfmod
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    marker = wfmod._A_MERGE_NAMES_THE_COMMIT
    forced: list[MergeCheckInput] = []
    pushed = "e" * 40
    decisions = [CiDecision(verdict="failure", action=REPAIR),
                 CiDecision(verdict="none", action=WAIT)]
    reads = [0]

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        return "merged" if forced else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        picks = min(reads[0], len(decisions) - 1)
        reads[0] += 1
        return decisions[picks]

    @activity.defn(name="repair_ci")
    async def repair(inp: CiRepairInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True,
                         agent_passes=[PassAccount(kind="CI repair", words="fixed", head=pushed)])

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return "clean"

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return True

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    mocks = [m for m in loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                 auto_merge=True)) if m is not loop._repair_stops]
    activities = [*mocks, status, read, repair, mergeable, force, describe,
                  *loop._quiet_notifiers()]
    with monkeypatch.context() as m:
        _patched_as(m, marker, False)
        async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                          activities=activities):
            h = await env.client.start_workflow(
                JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                           merge_deadline_days=1),
                id=f"wf-{uuid.uuid4()}", task_queue=TQ)
            got = await h.result()
        history = await h.fetch_history()
    assert got.state != JobState.MERGED and forced == [], "the old arm merged a head it did not name"
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
    with monkeypatch.context() as m:
        _patched_as(m, marker, True)
        with pytest.raises(Exception) as caught:
            await Replayer(workflows=[JobWorkflow],
                           data_converter=pydantic_data_converter).replay_workflow(history)
        assert "determinis" in str(caught.value).lower() or "TMPRL1100" in str(caught.value), (
            f"the ungated replay failed for another reason: {caught.value!r}")


async def test_a_history_of_a_refused_self_heal_replays_before_the_commit_was_named(
        env, monkeypatch, a_pass_leaves_the_merge_armed):
    """A history recorded before the commit was named, with a repair pass's head and a refused
    self-heal, carries neither `check_pr_status` nor `pr_head_sha` after the refusal; it replays."""
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.worker import Replayer

    from beeverforge.runtime.temporal import workflow as wfmod
    from tests import test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop as loop

    marker = wfmod._A_MERGE_NAMES_THE_COMMIT
    forced: list[MergeCheckInput] = []
    pushed = "f" * 40
    heads: list[str] = []
    decisions = [CiDecision(verdict="failure", action=REPAIR), CiDecision(verdict="success")]
    reads = [0]

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        return "merged" if len(forced) > 1 else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        picks = min(reads[0], len(decisions) - 1)
        reads[0] += 1
        return decisions[picks]

    @activity.defn(name="repair_ci")
    async def repair(inp: CiRepairInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True,
                         agent_passes=[PassAccount(kind="CI repair", words="fixed", head=pushed)])

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return "clean"

    @activity.defn(name="pr_head_sha")
    async def head(inp) -> str:
        heads.append("head")
        return pushed

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        forced.append(inp)
        return len(forced) > 1

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        return True

    mocks = [m for m in loop._mocks(loop._run_job_that_opens_a_pull_request_nobody_verified(
                 auto_merge=True)) if m is not loop._repair_stops]
    activities = [*mocks, status, read, repair, mergeable, force, head, describe,
                  _pinnable_merge, *loop._quiet_notifiers()]
    with monkeypatch.context() as m:
        _patched_as(m, marker, False)
        async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                          activities=activities):
            h = await env.client.start_workflow(
                JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                           merge_deadline_days=1),
                id=f"wf-{uuid.uuid4()}", task_queue=TQ)
            got = await h.result()
        history = await h.fetch_history()
    assert got.state == JobState.MERGED and heads == [], (
        "the old arm read the pull request's head after the refusal")
    assert [ask.head for ask in forced] == ["", ""], (
        "the old arm pinned a pass head it never named")
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
    with monkeypatch.context() as m:
        _patched_as(m, marker, True)
        with pytest.raises(Exception) as caught:
            await Replayer(workflows=[JobWorkflow],
                           data_converter=pydantic_data_converter).replay_workflow(history)
        assert "determinis" in str(caught.value).lower() or "TMPRL1100" in str(caught.value), (
            f"the ungated replay failed for another reason: {caught.value!r}")


async def test_a_forge_that_cannot_take_a_commit_is_refused_before_the_gate_is_answered(monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import CONFLICT, FLOOR, Actor

    class Legacy:
        def merge_pr(self, *, pr, repo=""):
            raise AssertionError("a merge was attempted on a row that takes no commit")

    async def never_connected():
        raise AssertionError("a legacy forge reached the engine")

    monkeypatch.setattr(catalog, "_project", lambda name: (SimpleNamespace(name="p"), None))
    monkeypatch.setattr(catalog, "_forge_and_manifest",
                        lambda name: (None, None, Legacy()))
    monkeypatch.setattr(catalog, "_connected", never_connected)
    by = Actor(id="techlead", display="the Tech Lead", via="techlead", admin=True,
               scopes=frozenset({FLOOR}))

    out = await catalog._merge(project="p", issue="12", by=by, head=HEAD)

    assert out.ok is False and out.code == CONFLICT
    assert "takes no `head` keyword" in out.message and "nothing was merged" in out.message
    assert "TypeError" not in out.message


async def test_the_merge_activity_refuses_a_forge_that_takes_no_commit_by_name(monkeypatch):
    from beeverforge.runtime.temporal import activities

    class Legacy:
        def merge_pr(self, *, pr, repo=""):
            raise AssertionError("a merge was attempted on a row that takes no commit")

    monkeypatch.setattr(activities, "_forge_for", lambda project: Legacy())
    monkeypatch.setattr(activities, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: n))
    ask = MergeCheckInput(project="p", pr_url="https://forge.example/pr/7", head=HEAD)

    said = await activities.merge_pr_saying_why(ask)

    assert "takes no `head` keyword" in said and "nothing was merged" in said
    assert "TypeError" not in said
    assert await activities.merge_pr_now(ask) is False


def test_every_shipped_forge_merge_pr_takes_a_head():
    import importlib
    import inspect
    import re

    from beeverforge.adapters.forge.base import merge_pr_names_the_commit
    from beeverforge.adapters.forge.registry import FORGES

    seen = []
    for kind, builder in FORGES.items():
        found = re.search(r"from (beeverforge\.adapters\.forge\.\w+) import (\w+)",
                          inspect.getsource(builder))
        assert found, f"the {kind} row's adapter cannot be read from its builder"
        adapter = getattr(importlib.import_module(found.group(1)), found.group(2))
        assert merge_pr_names_the_commit(adapter), (
            f"the {kind} forge's merge_pr does not take `head`")
        seen.append(adapter)
    assert len(seen) == len(FORGES) and len(seen) >= 3


def test_a_merge_can_be_pinned_only_when_the_forge_offers_every_act_it_names():
    from beeverforge.adapters.forge.base import can_pin_a_merge

    class OneAct:
        def force_merge_pinned(self, *, pr, head):
            return None

    class Whole:
        capabilities = frozenset({"pinned_merge"})

        def mergeable_state_at(self, *, pr):
            return "clean"

        def pr_head_sha(self, *, pr):
            return HEAD

        def force_merge_pinned(self, *, pr, head):
            return None

    assert not can_pin_a_merge(OneAct())
    assert can_pin_a_merge(Whole())
