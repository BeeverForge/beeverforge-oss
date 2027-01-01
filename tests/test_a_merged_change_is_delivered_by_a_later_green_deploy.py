"""A merged change is delivered when a later green deploy contains it — the platform checks, never
the person (T3).

SEEN ON A DEPLOYMENT: a card's change merged; the deploy run that followed failed; the card stayed
in Needs Action for days saying "once the deploy is green, moving this card to Done is what
delivers it". A later run of the same pipeline went green. Asked about the card, the product owner
role told a business requester to "check in DEV that the record is there". Six cards of one
project went this way, three closed by hand by an operator.

THE RULE, held here:
  * at each later green run of the watched pipeline on the default branch, the platform asks the
    forge whether that run's commit contains the card's merge commit — ancestry; if it does, the
    card is delivered (Done, the requester told) with the evidence on the card and its record: the
    run, its commit, "contains the merge of this card" (`later_deploy.look`, `recheck_held`, the
    Tech Lead's hourly round, and `recheck` on demand);
  * a green run that does NOT contain the merge delivers nothing, and neither does a forge that
    could not tell — the card waits, said;
  * the card never asks a person to verify a deployment: it says the change is merged and the
    deploy is being looked at; the operators are told once with the failing stage, its link and
    the end of its log, and the card's record keeps which run failed and at which stage;
  * the forge port answers it on GitHub, on Azure DevOps and on the local forge.
"""
# ruff: noqa: F811 — `deployment`, `tracker`, `board` and `told` are fixtures, imported by name

from __future__ import annotations

import asyncio
import subprocess
from types import SimpleNamespace

import pytest

from beeverforge import after_merge
from beeverforge.memory.ledger import DELIVERY, open_loop
from beeverforge.product import followup
from beeverforge.runtime import later_deploy
from tests import the_git_bed
from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (  # noqa: F401
    AGENT,
    DEPLOY,
    KEY,
    LANG,
    ROOM,
    TITLE,
    _asked_for,
    _history,
    _merged_and_held,
    _said_on,
    _where,
    board,
    deployment,
    told,
    tracker,
)

git_bed = the_git_bed.git_bed

MERGE = "a1" * 20


def _delivery(ref: str) -> str:
    """The delivery's own sentence, as it is announced when the role could not write it."""
    loop = open_loop(DELIVERY, f"cartao-{ref}", owner="product", ts="t",
                     context={"issues": ref, "ticket": "1", "title": TITLE})
    return (followup.delivered_text(loop, agent_name=AGENT, language=LANG)
            + followup.acceptance_question(loop, agent_name=AGENT, language=LANG))


class _Forge:
    """A forge whose deploy pipeline ran `runs` (newest first) and whose history says which commit
    contains which: `contains[(sha, commit)]`, None for "could not tell"."""

    def __init__(self, runs, contains=None, failure=None):
        self.runs, self.contained = runs, dict(contains or {})
        self.failure = failure
        self.asked: list[tuple[str, str]] = []

    def deploy_runs(self, *, workflow, branch, limit=20):
        assert workflow == DEPLOY.workflow and branch == "main"
        return list(self.runs)

    def contains(self, *, sha, commit):
        self.asked.append((sha, commit))
        return self.contained.get((sha, commit))

    def deploy_failure(self, *, run):
        return self.failure

    def pr_for_head(self, branch):
        return "https://forge.example/acme/pull/9"

    def merge_commit_sha(self, *, pr):
        return MERGE


def _run(n, sha, status):
    return {"id": str(n), "sha": sha, "status": status, "url": f"https://ci.example/runs/{n}",
            "at": f"2026-12-0{n}T10:00:00Z"}


# ── the look itself ───────────────────────────────────────────────────────────────────────────

def test_a_later_green_run_that_contains_the_merge_is_the_proof():
    forge = _Forge([_run(5, "f5", "failure"), _run(4, "c4", "success"), _run(3, MERGE, "failure")],
                   contains={(MERGE, "c4"): True})
    found = later_deploy.look(forge, merge_sha=MERGE, workflow="deploy.yml", branch="main")
    assert found.proof is not None and found.proof.run == "4" and found.proof.sha == "c4"
    assert found.proof.merge == MERGE
    note = later_deploy.delivered_note(found.proof, env="dev", language="en")
    assert "run 4 went green on commit c4" in note and "contains the merge of this card" in note
    assert forge.asked == [(MERGE, "c4")], "a failed run is never asked about"


def test_a_green_run_that_does_not_contain_the_merge_ends_the_look():
    forge = _Forge([_run(4, "c4", "success"), _run(3, "c3", "success")],
                   contains={(MERGE, "c4"): False, (MERGE, "c3"): True})
    found = later_deploy.look(forge, merge_sha=MERGE, workflow="deploy.yml", branch="main")
    assert found.proof is None and forge.asked == [(MERGE, "c4")]


def test_a_forge_that_cannot_tell_delivers_nothing_and_says_why():
    forge = _Forge([_run(4, "c4", "success")], contains={})
    found = later_deploy.look(forge, merge_sha=MERGE, workflow="deploy.yml", branch="main")
    assert found.proof is None and "could not tell" in found.why
    unlisted = later_deploy.look(SimpleNamespace(), merge_sha=MERGE, workflow="deploy.yml",
                                 branch="main")
    assert unlisted.proof is None and "could not list" in unlisted.why


def test_the_newest_failing_run_is_read_for_its_stage_link_and_log():
    forge = _Forge([_run(5, "f5", "failure")],
                   failure={"stage": "Deploy / az webapp deploy", "url": "https://ci/5/log",
                            "excerpt": "ERROR: the slot is locked"})
    found = later_deploy.look(forge, merge_sha=MERGE, workflow="deploy.yml", branch="main")
    assert found.failing["stage"] == "Deploy / az webapp deploy"
    told_ops = later_deploy.for_operators("acme", "12", env="dev", failing=found.failing)
    assert "at Deploy / az webapp deploy" in told_ops and "https://ci/5/log" in told_ops
    assert "ERROR: the slot is locked" in told_ops


# ── nobody is asked to verify a deployment ─────────────────────────────────────────────────────

@pytest.mark.parametrize("status", ["failure", "timeout"])
def test_the_card_says_merged_and_being_looked_at_and_asks_nobody_to_check(status):
    note = after_merge.not_deployed("dev", status, 30, project="acme", issue="12")
    said = note.split(after_merge.OPERATOR)[0]
    assert said.startswith("The change is merged.")
    assert "nobody needs to verify anything" in said
    for asked in ("check it", "moving this card", "move the card", "card_move", "verify that"):
        assert asked not in said, said


def test_whoever_runs_the_factory_is_told_the_act_that_delivers_a_card_live_by_another_route():
    """#979, KEPT: a change can go live by a route no pipeline run of the factory's will show (a
    deploy by hand, a trigger that never fired), so no later green run will ever contain it. The
    note keeps, for whoever runs the factory only, the act that delivers exactly this card."""
    note = after_merge.not_deployed("dev", "failure", 30, project="acme", issue="12")
    _said, _, operator = note.partition(after_merge.OPERATOR)
    assert "`beeverforge act card_move -p acme -i 12 -P column=done`" in operator, note


def test_a_deploy_never_seen_to_finish_is_never_said_to_have_failed():
    note = after_merge.not_deployed("staging", "timeout", 5, project="acme", issue="12")
    assert "was not seen to finish within 5 minutes" in note and "fail" not in note, note
    told = later_deploy.for_operators("acme", "12", env="staging", failing=None, seen="timeout")
    assert "was not seen to finish" in told and "fail" not in told, told


def test_a_watch_that_never_saw_its_deploy_finish_records_no_failure(monkeypatch):
    """The watch timed out and the forge could not be read: the card's record says what the watch
    saw — a deploy never seen to finish — and the operators are told so, never "failed"."""
    from temporalio.testing import ActivityEnvironment

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import DeployFailureInput

    def unreadable(project):
        raise RuntimeError("the forge is away")

    told: list[str] = []
    monkeypatch.setattr(acts, "_forge_for", unreadable)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: SimpleNamespace(
        name=name, language="en"))
    import beeverforge.factory as factory

    monkeypatch.setattr(factory, "notifier_for_project", lambda project: SimpleNamespace(
        notify=lambda *, message, level: told.append(message)))
    out = asyncio.run(ActivityEnvironment().run(acts.deploy_failure_detail, DeployFailureInput(
        project="acme", issue="12", pr_url="https://forge/pr/9", workflow="deploy.yml",
        env="staging", watched="timeout")))
    assert out["status"] == "timeout", out
    assert told == [], "the record's reader tells nobody: the watch's own notice does"
    from beeverforge.runtime.temporal.io import DeployNotifyInput

    asyncio.run(ActivityEnvironment().run(acts.notify_deploy, DeployNotifyInput(
        project="acme", issue="12", status="timeout", env="staging", delivers=True)))
    [message] = told
    assert "was not seen to finish" in message and "fail" not in message, message


# ── the card is delivered, with its proof, by the platform ─────────────────────────────────────

@pytest.fixture
def held(deployment, tracker, board, told, monkeypatch):
    """A card merged and held by its failed watched deploy, on the local row; the forge is the
    double above, and the manifest declares the watch on `main`."""
    from beeverforge.actions import catalog

    ref = _asked_for(deployment, tracker, board)
    _merged_and_held(ref, "failure")
    state = SimpleNamespace(forge=None)

    def forge_and_manifest(name):
        return deployment, SimpleNamespace(post_merge_deploy=DEPLOY, base_branch="main",
                                           environments=None), state.forge

    monkeypatch.setattr(catalog, "_forge_and_manifest", forge_and_manifest)
    return SimpleNamespace(ref=ref, tracker=tracker, state=state, told=told)


def _act(name, **params):
    from beeverforge import actions

    by = actions.Actor(id="op", display="op", via="cli", admin=True, scopes=None)
    return asyncio.run(actions.perform(name, by=by, project=ROOM, **params))


def test_the_round_delivers_a_held_card_a_later_green_run_contains(held):
    held.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): True})
    told_before = list(held.told)   # the merge's own telling is already in it

    out = _act("recheck_held")

    assert out.ok and out.data["delivered"] == [held.ref], out.message
    assert _where(held.ref)[0] == "closed", "the card is Done and closed as delivered"
    said = " ".join(_said_on(held.tracker, held.ref))
    assert "contains the merge of this card" in said and "https://ci.example/runs/4" in said
    latest = _history(held.ref).latest_move
    assert latest.event == "delivered" and latest.by.startswith("the platform")
    assert latest.facts["deploy"]["run"] == "4" and latest.facts["deploy"]["merge_sha"] == MERGE
    # THE DELIVERY ITSELF IS TOLD, exactly once: what the round added is the delivery's own
    # sentence (the merge's telling, said before, would satisfy any looser line)
    assert held.told[len(told_before):] == [(KEY, _delivery(held.ref))], held.told

    again = _act("recheck_held")
    assert again.ok and again.data["delivered"] == [], "a delivered card is held no more"
    assert held.told[len(told_before):] == [(KEY, _delivery(held.ref))], "told again"


def test_the_session_that_tells_a_delivery_is_told_to_ask_whether_it_works(held, monkeypatch):
    from beeverforge.roles import news

    asked = []

    def write(_project, *, facts, **_kw):
        asked.append(facts.needs)
        return ""

    monkeypatch.setattr(news, "write", write)
    held.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): True})

    _act("recheck_held")

    assert len(asked) == 1, asked
    assert "Ask them that" in asked[0] and "do not ask" not in asked[0]


def test_a_held_card_no_green_run_contains_stays_and_says_why(held):
    held.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): False})
    out = _act("recheck_held")
    assert out.ok and out.data["delivered"] == []
    assert "still waits for a green deploy that contains it" in out.message
    assert _where(held.ref)[0] == "open"


def test_recheck_on_demand_delivers_it_with_the_proof(held):
    held.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): True})
    held.state.forge.pr_merged = lambda *, pr: True
    out = _act("recheck", issue=held.ref)
    assert out.ok and out.data.get("delivered") is True, out.message
    assert "contains the merge of this card" in out.message


def test_the_park_a_failed_deploy_leaves_keeps_which_run_failed_and_where(deployment, tracker,
                                                                          board, told):
    from temporalio.testing import ActivityEnvironment

    from beeverforge.contracts import JobState
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    ref = _asked_for(deployment, tracker, board)
    asyncio.run(ActivityEnvironment().run(acts.settle_ticket, HoldSyncInput(
        project=ROOM, issue=ref, state=JobState.MERGED.value, note="merged")))
    asyncio.run(ActivityEnvironment().run(acts.settle_ticket, HoldSyncInput(
        project=ROOM, issue=ref, state=JobState.ON_HOLD.value, note="not deployed",
        deploy={"status": "failure", "run": "7", "run_url": "https://ci/7",
                "stage": "Deploy", "excerpt": "ERROR: the slot is locked", "whose": "pipeline",
                "log": "the whole raw log"})))
    facts = _history(ref).latest_move.facts
    assert facts["deploy"] == {"status": "failure", "run": "7", "run_url": "https://ci/7",
                               "stage": "Deploy", "excerpt": "ERROR: the slot is locked",
                               "whose": "pipeline"}, "the telling lines reach the record, never "\
                                                     "the raw log"


# ── the forge port, on each row ───────────────────────────────────────────────────────────────

def _done(stdout: str, code: int = 0):
    return subprocess.CompletedProcess(args=[], returncode=code, stdout=stdout, stderr="")


def test_github_lists_the_runs_and_answers_ancestry_by_compare(monkeypatch):
    import json

    from beeverforge.adapters.forge.github import GitHubForge

    forge = GitHubForge.__new__(GitHubForge)
    forge.repo = "acme/app"
    calls: list[list[str]] = []

    def gh(args, timeout=120, *, stdin=None):
        calls.append(list(args))
        if args[:2] == ["run", "list"]:
            return _done(json.dumps([
                {"databaseId": 4, "headSha": "c4", "status": "completed",
                 "conclusion": "success", "url": "u4", "createdAt": "t4"},
                {"databaseId": 3, "headSha": "c3", "status": "in_progress",
                 "conclusion": "", "url": "u3", "createdAt": "t3"}]))
        if args[0] == "api":
            return _done("ahead\n" if "c4" in args[1] else "diverged\n")
        if "--log-failed" in args:
            return _done("line 1\nERROR here\n")
        return _done(json.dumps({"url": "u9", "jobs": [
            {"name": "deploy", "conclusion": "failure", "url": "j9",
             "steps": [{"name": "az webapp deploy", "conclusion": "failure"}]}]}))

    monkeypatch.setattr(forge, "_gh", gh, raising=False)
    runs = forge.deploy_runs(workflow="deploy.yml", branch="main")
    assert [(r["id"], r["sha"], r["status"]) for r in runs] == [("4", "c4", "success"),
                                                                ("3", "c3", "pending")]
    assert ["--branch", "main"] == calls[0][calls[0].index("--branch"):][:2]
    assert forge.contains(sha=MERGE, commit="c4") is True
    assert forge.contains(sha=MERGE, commit="c5") is False
    failed = forge.deploy_failure(run="9")
    assert failed["stage"] == "deploy / az webapp deploy" and "ERROR here" in failed["excerpt"]


def test_azure_devops_lists_the_builds_and_answers_ancestry_by_the_commit_diff(monkeypatch):
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    forge = AzureReposForge.__new__(AzureReposForge)
    forge.repo, forge.organization, forge.project = "app", "acme", "Acme"
    forge._repo_guid = ""

    class _Client:
        def call(self, method, path, *, params=None, **_kw):
            if path == "git/repositories/app":
                return {"id": "repo-guid"}
            if path.endswith("diffs/commits"):
                return ({"behindCount": 0, "aheadCount": 3, "commonCommit": MERGE}
                        if params["targetVersion"] == "c4" else
                        {"behindCount": 2, "aheadCount": 1, "commonCommit": "zz"})
            assert path == "build/builds/41/timeline", path
            return {"records": [
                {"id": "s", "name": "Deploy", "type": "Stage", "result": "failed"},
                {"id": "t", "parentId": "s", "name": "AzureWebApp", "type": "Task",
                 "result": "failed", "log": {"id": 12, "url": "https://ado/log/12"}}]}

        def values(self, path, *, params=None, **_kw):
            if path == "build/definitions":
                assert params["name"] == "deploy"
                return [{"id": 7}]
            if path == "build/builds":
                assert params["definitions"] == "7"
                return [{"id": 41, "sourceVersion": "c4", "status": "completed",
                         "result": "succeeded", "queueTime": "t",
                         "_links": {"web": {"href": "https://ado/b/41"}}}]
            assert path == "build/builds/41/logs/12", path
            return ["a", "ERROR the slot is locked"]

    monkeypatch.setattr(forge, "_client", lambda: _Client(), raising=False)
    assert forge.deploy_runs(workflow="deploy", branch="main") == [
        {"id": "41", "sha": "c4", "status": "success", "url": "https://ado/b/41", "at": "t"}]
    assert forge.contains(sha=MERGE, commit="c4") is True
    assert forge.contains(sha=MERGE, commit="c5") is False
    failed = forge.deploy_failure(run="41")
    assert failed["stage"] == "Deploy / AzureWebApp" and "slot is locked" in failed["excerpt"]


def test_the_local_forge_answers_ancestry_from_git_and_runs_nothing(tmp_path, git_bed):
    from beeverforge.adapters.forge.local import LocalForge

    repo = the_git_bed.an_unborn_repository(git_bed, tmp_path / "repo")

    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                              text=True, check=True).stdout.strip()

    git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "one")
    first = git("rev-parse", "HEAD")
    git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "two")
    second = git("rev-parse", "HEAD")
    forge = LocalForge("acme", str(repo))
    assert forge.contains(sha=first, commit=second) is True
    assert forge.contains(sha=second, commit=first) is False
    assert forge.contains(sha="0" * 40, commit=second) is None
    assert forge.deploy_runs(workflow="deploy", branch="main") == []


def test_a_forge_without_the_capability_is_could_not_tell():
    from beeverforge.adapters.forge.base import contains_of, deploy_runs_of, run_id_of

    assert deploy_runs_of(object(), workflow="w", branch="main") is None
    assert contains_of(object(), sha="a", commit="b") is None
    assert contains_of(object(), sha="a", commit="a") is True
    assert run_id_of("https://github.com/acme/app/actions/runs/123") == "123"
    assert run_id_of("https://dev.azure.com/acme/_build/results?buildId=45") == "45"


def test_the_watch_tells_the_operators_once_with_the_stage_link_and_log(monkeypatch):
    """The activity the failing watch runs: the operators are told with the failing stage, its
    link and the end of its log; the card's record gets the run, its link and the stage only."""
    from temporalio.testing import ActivityEnvironment

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import DeployFailureInput

    class _Failing:
        def merge_commit_sha(self, *, pr):
            return MERGE

        def deploy_run_status(self, *, sha, workflow):
            return "failure", "https://github.com/acme/app/actions/runs/77"

        def deploy_failure(self, *, run):
            assert run == "77"
            return {"stage": "deploy / az webapp deploy", "url": "https://ci/77/job",
                    "excerpt": "ERROR: the slot is locked"}

    told: list[tuple[str, str]] = []
    monkeypatch.setattr(acts, "_forge_for", lambda project: _Failing())
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: SimpleNamespace(
        name=name, language="en"))
    import beeverforge.factory as factory

    monkeypatch.setattr(factory, "notifier_for_project", lambda project: SimpleNamespace(
        notify=lambda *, message, level: told.append((message, level))))
    out = asyncio.run(ActivityEnvironment().run(acts.deploy_failure_detail, DeployFailureInput(
        project="acme", issue="12", pr_url="https://forge/pr/9", workflow="deploy.yml",
        env="dev")))
    assert out == {"status": "failure", "run": "77",
                   "run_url": "https://github.com/acme/app/actions/runs/77",
                   "stage": "deploy / az webapp deploy",
                   "excerpt": "ERROR: the slot is locked", "whose": "pipeline"}
    assert told == [], "a second telling of one failed deploy"
    from beeverforge.runtime.temporal.io import DeployNotifyInput

    asyncio.run(ActivityEnvironment().run(acts.notify_deploy, DeployNotifyInput(
        project="acme", issue="12", status="failure", env="dev", delivers=True,
        run_url="https://github.com/acme/app/actions/runs/77")))
    [(message, level)] = told
    assert level == "error" and "acme#12" in message
    assert "deploy / az webapp deploy" in message and "https://ci/77/job" in message
    assert "ERROR: the slot is locked" in message


def test_the_roles_read_the_held_cards_again_when_they_are_asked(held, monkeypatch):
    """The product owner role and the Tech Lead read a project's held cards again before they
    answer — at most once per `READ_AGAIN_EVERY` — so "was #N delivered?" is answered after the
    platform looked."""
    held.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): True})
    monkeypatch.setattr(later_deploy, "_READ_AT", {})
    from beeverforge.registry import ProjectRegistry

    later_deploy.read_again(ProjectRegistry().get(ROOM))
    assert _where(held.ref)[0] == "closed"
    held.state.forge = None
    later_deploy.read_again(ProjectRegistry().get(ROOM))  # within the bound: not read again


@pytest.mark.parametrize("host, url, run", [
    (None, "https://github.com/acme/app/actions/runs/123/job/4", "123"),
    (None, "https://other.example.test/acme/app/actions/runs/123", ""),
    (None, "https://github.com.example.test/acme/app/actions/runs/123", ""),
    ("github.example.test", "https://github.example.test/acme/app/actions/runs/9", "9"),
    ("github.example.test", "https://github.com/acme/app/actions/runs/9", ""),
    (None, "https://acme.visualstudio.com/p/_build/results?buildId=45", "45"),
    (None, "https://other.example.test/p/_build/results?buildId=45", ""),
    (None, "https://[not-an-address?buildId=45", ""),
])
def test_a_run_id_is_read_from_a_link_of_the_forges_own_host_alone(monkeypatch, host, url, run):
    from beeverforge.adapters.forge.base import run_id_of

    for name in ("GH_HOST", "GITHUB_HOST"):
        monkeypatch.delenv(name, raising=False)
    if host:
        monkeypatch.setenv("GH_HOST", host)

    assert run_id_of(url) == run
