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

import subprocess
import uuid
from types import SimpleNamespace

import pytest
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.forge.local import LocalForge
from beeverforge.runtime.temporal import view
from beeverforge.runtime.temporal.io import JobParams, MergeCheckInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.test_the_ado_forge import CONNECTION_DATA, PR_MERGED, forge
from tests.test_the_merge_gate_is_heard_on_every_path import (  # noqa: F401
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


def test_github_is_told_the_commit_to_merge_when_it_arms_the_merge(monkeypatch):
    ran = _github(monkeypatch)

    GitHubForge("acme/app", token="t").merge_pr(pr="7", head=HEAD)

    assert ran == [["pr", "merge", "7", "--repo", "acme/app", "--squash", "--auto",
                    "--match-head-commit", HEAD]]


def test_github_is_told_the_commit_to_merge_when_it_merges_at_once(monkeypatch):
    ran = _github(monkeypatch, armed=False)

    GitHubForge("acme/app", token="t").merge_pr(pr="7", head=HEAD)

    assert len(ran) == 2 and "--auto" not in ran[1]
    assert ran[1][-2:] == ["--match-head-commit", HEAD]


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

    assert len(waited) == 1 and len(ran) == 3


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


# ── the local forge: the branch itself ──────────────────────────────────────────────────────────

def _git(*args: str, cwd) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def proposal(tmp_path):
    """`(forge, pull request, repository)`: one change proposed against `main` on a bare one."""
    bare, work = tmp_path / "shop.git", tmp_path / "work"
    _git("init", "-q", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", "-q", str(bare), str(work), cwd=tmp_path)
    _git("checkout", "-q", "-b", "main", cwd=work)
    for branch, name in (("main", "README.md"), ("card", "card.txt")):
        if branch != "main":
            _git("checkout", "-q", "-b", branch, cwd=work)
        (work / name).write_text("x\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-qm", name, cwd=work)
        _git("push", "-q", "origin", branch, cwd=work)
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


async def test_an_input_recorded_before_the_commit_existed_merges_as_it_did(monkeypatch):
    assert await _merge_activity(monkeypatch) == [{"pr": "https://forge.example/pr/7"}]
    old = MergeCheckInput.model_validate({"project": "p", "pr_url": "https://forge.example/pr/7"})
    assert old.head == ""


# ── the engine: the catalogue's act, the gate's answer, the workflow, the activity ──────────────

_HEADS: list[str] = []


@activity.defn(name="merge_pr_saying_why")
async def _recording_merge(inp: MergeCheckInput) -> str:
    _HEADS.append(inp.head)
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


async def test_an_answer_recorded_before_the_commit_existed_still_merges(env):
    _HEADS.clear()
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=_MOCKS):
        h = await _at_the_gate(env)
        await answer_merge_gate(h, "merge", "", "a-person")      # four arguments, as before
        await h.result()

    assert _HEADS == [""]
