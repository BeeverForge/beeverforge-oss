"""A secret is found before the first push, where its commit can still be rewritten.

WHAT IT COST. A pull request failed a secret scan on the box's own package store, which the commit
had swept in. The repair deleted the files: the scan reads the history, the commit that brought them
was still there, and the pass changed nothing that mattered.

So a secret scan the project declares as a gate runs over the branch's commits before anything is
pushed; a repair of it is committed WITH the commits it repairs, as one, so the secret is in none;
and what the forge already holds is never rewritten: that secret is rotated, by a person. The box's
own stores and caches are in no commit at all.

Every repository, push and box here is real. The scanner is a program named `gitleaks`, first on
PATH, that greps the branch's history as the real one does.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import test_walking_skeleton as spine

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import AcceptanceCriterion, AgentRunResult, JobState, Manifest, Ticket
from beeverforge.orchestrator import unpushed
from beeverforge.orchestrator.machine import left_out_stores, untracked_files
from tests import test_a_failure_already_red_on_base_does_not_park_a_card as base
from tests.test_an_audit_red_on_the_base_spends_no_repair_on_the_card import AUDIT, NPM, OLD

repo = base.repo
git = base._git  # noqa: SLF001

#: A CARD OF ITS OWN FOR EVERY WORKER. The base is checked out in one folder per project, card, branch
#: and commit; every repository here holds the same commit when two workers make it in one second, so
#: under one card id they shared the folder and read each other's files.
N = str(os.getpid())
CARD = f"#{N}"

SECRET = "tok_LIVE_0123456789"
SCAN = "gitleaks git ."
GITLEAKS = f"""#!/bin/sh
if git log -p HEAD | grep -q '^+.*{SECRET}'; then echo 'leaks found: 1'; exit 1; fi
echo 'no leaks found'
"""


@pytest.fixture(autouse=True)
def scanner(tmp_path, monkeypatch) -> Path:
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "gitleaks").write_text(GITLEAKS)
    (tools / "gitleaks").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    return tools


class _Agent:
    """Each pass is a function of the workspace; a repair past the last one repeats it."""

    def __init__(self, execute, *repairs, pause=None):
        self.passes, self.repairs, self.pause = [execute], list(repairs), pause
        self.briefs: list[str] = []

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        self.passes[0](workspace.path)
        return AgentRunResult(ok=self.pause is None, pause_reason=self.pause, cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log, **_) -> AgentRunResult:
        self.briefs.append(failure_log)
        if self.repairs:
            self.repairs[min(len(self.briefs), len(self.repairs)) - 1](workspace.path)
        return AgentRunResult(ok=True, cost_usd=0.01)


def _leak(where: Path) -> None:
    (where / "feature.py").write_text("x = 1\n")
    (where / "settings.txt").write_text(f"{SECRET}\n")


def _clean(where: Path) -> None:
    (where / "settings.txt").unlink(missing_ok=True)


def _ticket(**over) -> Ticket:
    return Ticket(**{"id": CARD, "title": "feature", "objective": "add x", "repo": "o/app",
                     "acceptance_criteria": [AcceptanceCriterion(text="x is defined")], **over})


def _runner(repo, tmp_path, agent, *, gates=None, forge=None, **manifest):
    return spine._runner(  # noqa: SLF001
        repo, spine.FakeTracker(_ticket()),
        Manifest(validate=gates or {"test": "true", "secrets": SCAN},
                 **{"repair_max_attempts": 1, **manifest}), tmp_path, agent=agent, forge=forge)


def _on_the_forge(repo: Path) -> str:
    """Everything the remote holds of the card's branch, its history whole."""
    branches = git(["ls-remote", "--heads", "origin"], repo)
    if f"/{N}" not in branches:
        return ""
    git(["fetch", "-q", "origin", "+refs/heads/*:refs/seen/*"], repo)
    ref = next(r for r in git(["for-each-ref", "--format=%(refname)", "refs/seen"], repo).split()
               if r.endswith(f"/{N}"))
    return git(["log", "-p", f"main..{ref}"], repo)


# ═══ before the first push ══════════════════════════════════════════════════════════════════════

def test_a_secret_the_card_committed_is_in_no_commit_that_is_pushed(repo, tmp_path):
    agent = _Agent(_leak, _clean)
    result = _runner(repo, tmp_path, agent).run(CARD)
    assert result.state is JobState.PR_OPEN and len(agent.briefs) == 1
    pushed = _on_the_forge(repo)
    assert "feature.py" in pushed and SECRET not in pushed
    assert pushed.count("\ncommit ") == 0, "the commits were not written again as one"


def test_a_secret_no_repair_takes_out_is_not_pushed_by_the_park_either(repo, tmp_path):
    result = _runner(repo, tmp_path, _Agent(_leak)).run(CARD)
    assert result.state is JobState.ON_HOLD and _on_the_forge(repo) == ""
    assert "secret scan `secrets` finds a secret" in result.note
    assert "on the local branch" in result.note and str(repo) in result.note


def test_a_box_that_keeps_nothing_says_the_work_is_gone(repo, tmp_path):
    """As the container box does: the person is not sent to a branch that no longer exists."""
    class _KeepsNothing(WorktreeSandbox):
        def kept_after_cleanup(self, *, workspace):
            return None

    runner = _runner(repo, tmp_path, _Agent(_leak))
    runner.sandbox = _KeepsNothing(root=tmp_path / "wt")
    note = runner.run(CARD).note
    assert "goes with its box, and a Resume starts from the base" in note
    assert "local branch" not in note


def test_a_pause_does_not_push_a_secret_no_gate_has_seen(repo, tmp_path):
    result = _runner(repo, tmp_path, _Agent(_leak, pause="rate_limit")).run(CARD)
    assert result.resume_handle is None and _on_the_forge(repo) == ""


def test_the_scan_that_could_not_run_is_said_and_the_work_is_kept(repo, tmp_path, scanner):
    (scanner / "gitleaks").unlink()
    events = []

    class _Sink(type(spine.NullEventSink())):
        def emit(self, event):
            events.append(event.message)

    runner = _runner(repo, tmp_path, _Agent(_leak, pause="rate_limit"))
    runner.events = _Sink()
    runner.run(CARD)
    assert "feature.py" in _on_the_forge(repo)
    assert any("could not run before the push" in m for m in events), events


@pytest.mark.parametrize("gates", [
    {"test": "true"}, {"test": "true", "secrets": {"command": SCAN, "advisory": True}}])
def test_a_project_that_declares_no_blocking_scan_pushes_as_it_always_did(repo, tmp_path, gates):
    result = _runner(repo, tmp_path, _Agent(_leak), gates=gates).run(CARD)
    assert result.state is JobState.PR_OPEN and SECRET in _on_the_forge(repo)


def test_a_gate_that_does_more_than_scan_never_calls_its_failure_a_secret(repo, tmp_path):
    """A style error in such a gate would keep the work off the forge, with a sentence about a
    secret nobody has."""
    agent = _Agent(lambda p: (p / "feature.py").write_text("x = 1\n"), pause="rate_limit")
    _runner(repo, tmp_path, agent, gates={
        "test": "true", "secrets": f"test ! -f feature.py && {SCAN}"}).run(CARD)
    assert "feature.py" in _on_the_forge(repo)


def test_a_head_the_gates_passed_is_not_scanned_again_at_the_push(repo, tmp_path, scanner):
    count = tmp_path / "count"
    (scanner / "gitleaks").write_text(f"#!/bin/sh\necho x >> {count}\n")
    _runner(repo, tmp_path, _Agent(lambda p: (p / "feature.py").write_text("x = 1\n"))).run(CARD)
    assert count.read_text().split() == ["x"]


# ═══ what may be rewritten ══════════════════════════════════════════════════════════════════════

@pytest.fixture
def a_branch(repo, tmp_path):
    """A box on a fresh branch with two commits of the card's own."""
    box = WorktreeSandbox(root=tmp_path / "box")
    remote = str(tmp_path / "origin.git")
    ws = box.prepare(repo_path=repo, base_branch="main", branch="job/1", remote_url=remote)
    for n in (1, 2):
        (ws.path / f"{n}.txt").write_text(f"{n}\n")
        git(["add", "-A"], ws.path)
        git(["commit", "-qm", f"c{n}"], ws.path)
    yield box, ws, remote
    box.cleanup(workspace=ws)


def _log(ws) -> list[str]:
    return git(["log", "--format=%s", "-5"], ws.path).split()


def test_the_card_s_own_unpushed_commits_are_taken_back_and_the_files_stay(a_branch):
    box, ws, _ = a_branch
    assert unpushed.take_back(box, ws) is True
    assert "c1" not in _log(ws) and (ws.path / "2.txt").read_text() == "2\n"


def test_what_the_forge_holds_is_not_rewritten(a_branch):
    box, ws, remote = a_branch
    box.publish_branch(workspace=ws, remote_url=remote)
    tip = git(["rev-parse", "HEAD"], ws.path)
    assert unpushed.take_back(box, ws) is False, "a pushed commit was taken back"
    (ws.path / "3.txt").write_text("3\n")
    git(["add", "-A"], ws.path)
    git(["commit", "-qm", "c3"], ws.path)
    assert unpushed.take_back(box, ws) is True
    assert git(["rev-parse", "HEAD"], ws.path) == tip, "more than the unpushed commit was taken"


@pytest.mark.parametrize("lease", [None, "not-a-commit", "f" * 40])
def test_commits_nobody_can_place_are_left_as_they_are(a_branch, lease):
    box, ws, _ = a_branch
    ws.lease = lease
    assert unpushed.take_back(box, ws) is False and _log(ws)[:2] == ["c2", "c1"]


def test_commits_that_no_longer_stand_on_what_was_pushed_are_left_as_they_are(a_branch):
    """As after a rebase: the tip the forge holds is not under this branch any more, so going back
    to it would commit the base's own changes as the card's."""
    box, ws, remote = a_branch
    box.publish_branch(workspace=ws, remote_url=remote)
    git(["commit", "-q", "--amend", "-m", "rewritten"], ws.path)
    tip = git(["rev-parse", "HEAD"], ws.path)
    assert unpushed.take_back(box, ws) is False
    assert git(["rev-parse", "HEAD"], ws.path) == tip


def test_a_range_that_holds_a_merge_is_left_as_it_is(a_branch, repo):
    box, ws, _ = a_branch
    git(["checkout", "-q", "-b", "other", "main"], repo)
    (repo / "other.txt").write_text("o\n")
    git(["add", "-A"], repo)
    git(["commit", "-qm", "other"], repo)
    git(["merge", "-q", "--no-ff", "-m", "merged", "other"], ws.path)
    assert unpushed.take_back(box, ws) is False and _log(ws)[0] == "merged"


# ═══ after a push it is a person's ══════════════════════════════════════════════════════════════

def _pushed_leak(repo: Path) -> None:
    """The card's branch on the forge: a commit that holds the secret, and one that removes it."""
    branch = _runner(repo, repo.parent, _Agent(_leak))._job_branch(_ticket())  # noqa: SLF001
    git(["checkout", "-q", "-b", branch], repo)
    _leak(repo)
    git(["add", "-A"], repo)
    git(["commit", "-qm", "work"], repo)
    _clean(repo)
    git(["add", "-A"], repo)
    git(["commit", "-qm", "removed"], repo)
    git(["push", "-q", "origin", branch], repo)
    git(["checkout", "-q", "main"], repo)
    git(["branch", "-qD", branch], repo)


def test_a_resumed_card_whose_secret_is_on_the_forge_goes_to_a_person_and_no_repair(
        repo, tmp_path):
    _pushed_leak(repo)
    before = _on_the_forge(repo)
    agent = _Agent(lambda p: (p / "more.py").write_text("y = 1\n"), _clean)
    result = _runner(repo, tmp_path, agent).run(CARD, resume_handle="x")
    assert agent.briefs == [] and result.state is JobState.ON_HOLD
    assert "already on the forge" in result.note and "rotates the secret" in result.note
    assert _on_the_forge(repo) == before


class _Forge(spine.FakeForge):
    def __init__(self, steps):
        super().__init__()
        self._steps = steps

    def failed_steps(self, *, pr):
        return self._steps


def _repair(repo, tmp_path, log, steps, *, gates=None, agent=None):
    agent = agent or _Agent(_leak, lambda p: (p / "touched.py").write_text("z = 1\n"))
    runner = _runner(repo, tmp_path, agent, gates=gates, forge=_Forge(steps))
    return agent, runner.repair_ci(CARD, log, pr_url="https://forge/pull/7")


def test_a_forge_build_red_on_a_secret_that_was_pushed_pays_no_agent(repo, tmp_path):
    _pushed_leak(repo)
    agent, got = _repair(repo, tmp_path, "### scan\ngitleaks: leaks found: 1", ["scan"])
    assert agent.briefs == [] and got.state is JobState.ON_HOLD and got.merge_refused
    assert "rotates the secret" in got.note and got.code_changed is False


@pytest.mark.parametrize("log,steps,gates", [
    ("gitleaks: leaks found: 1\nFAILED test_a", ["scan", "tests"], None),   # two steps failed
    ("gitleaks: leaks found: 1", None, None),                               # nobody could say which
    ("FAILED tests/test_a.py", ["tests"], None),                            # another failure
    ("gitleaks: leaks found: 1", ["scan"], {"test": "true"})])              # no scan declared here
def test_any_other_red_build_is_repaired_as_it_always_was(repo, tmp_path, log, steps, gates):
    _pushed_leak(repo)
    agent, _ = _repair(repo, tmp_path, log, steps, gates=gates)
    assert len(agent.briefs) == 1


def test_a_project_that_declares_neither_gate_is_asked_nothing_new(repo, tmp_path):
    """Not one more call to the forge than it always cost."""
    _pushed_leak(repo)
    agent = _Agent(_leak, lambda p: (p / "touched.py").write_text("z = 1\n"))
    forge = _Forge(["scan"])
    forge.failed_steps = lambda *, pr: pytest.fail("the forge was asked which step failed")
    runner = _runner(repo, tmp_path, agent, gates={"test": "true"}, forge=forge)
    runner.repair_ci(CARD, f"gitleaks: leaks found: 1\n{OLD}", pr_url="https://forge/pull/7")
    assert len(agent.briefs) == 1


@pytest.fixture
def an_audit(repo, scanner, tmp_path):
    """The base and the card's branch hold a package an advisory was published on."""
    known = tmp_path / "advisories.txt"
    known.write_text(f"old {OLD}\n")
    (scanner / "npm").write_text(NPM.format(known=known, noise=0))
    (scanner / "npm").chmod(0o755)
    (repo / "package-lock.json").write_text('{"old": 1}\n')
    base._base_with(repo, {"ok": base._GREEN})  # noqa: SLF001
    branch = _runner(repo, repo.parent, _Agent(_leak))._job_branch(_ticket())  # noqa: SLF001
    git(["push", "-q", "origin", f"main:refs/heads/{branch}"], repo)
    return known


def test_a_forge_build_red_on_the_base_s_own_advisory_pays_no_agent(repo, tmp_path, an_audit):
    """Published between the box's audit and the forge's: the box was green, and the base is red."""
    agent, got = _repair(repo, tmp_path, f"### audit\n{OLD}", ["audit"], gates={"audit": AUDIT})
    assert agent.briefs == [] and got.state is JobState.ON_HOLD and got.merge_refused
    assert OLD in got.note and "`main`" in got.note


def test_an_advisory_the_base_has_not_is_repaired(repo, tmp_path, an_audit):
    an_audit.write_text("")
    agent, _ = _repair(repo, tmp_path, f"### audit\n{OLD}", ["audit"], gates={"audit": AUDIT})
    assert len(agent.briefs) == 1


# ═══ the box's own stores ═══════════════════════════════════════════════════════════════════════

def _left(box, ws, ticket) -> list[str]:
    return left_out_stores(box, ws, ticket, untracked_files(box, ws))


def _with_stores(where: Path) -> None:
    for name in (".pnpm-store/v3/files/00/a", "web/node_modules/left/index.js", "src/app.py",
                 "web/__pycache__/x.pyc"):
        (where / name).parent.mkdir(parents=True, exist_ok=True)
        (where / name).write_text(f"{SECRET}\n" if "store" in name else "x\n")


def test_the_box_s_own_stores_and_caches_are_in_no_commit(repo, tmp_path):
    events = []

    class _Sink(type(spine.NullEventSink())):
        def emit(self, event):
            events.append(event.message)

    runner = _runner(repo, tmp_path, _Agent(_with_stores))
    runner.events = _Sink()
    result = runner.run(CARD)
    said = [m for m in events if "package store" in m]
    assert len(said) == 1 and ".pnpm-store, web/__pycache__, web/node_modules" in said[0], events
    pushed = _on_the_forge(repo)
    assert result.state is JobState.PR_OPEN and "src/app.py" in pushed
    assert ".pnpm-store" not in pushed and "node_modules" not in pushed and ".pyc" not in pushed


def test_a_store_the_repository_tracks_or_the_card_names_is_committed(repo, tmp_path):
    (repo / "web" / "node_modules").mkdir(parents=True)
    (repo / "web" / "node_modules" / "kept.js").write_text("k\n")
    git(["add", "-Af"], repo)
    git(["commit", "-qm", "a tracked one"], repo)
    _with_stores(repo)
    box = WorktreeSandbox(root=tmp_path / "wt")

    ws = box.prepare(repo_path=repo, base_branch="main", branch="job/2")
    _with_stores(ws.path)
    assert _left(box, ws, _ticket()) == [".pnpm-store", "web/__pycache__"]
    named = _ticket(objective="commit the .pnpm-store of this project")
    assert _left(box, ws, named) == ["web/__pycache__"]
    box.cleanup(workspace=ws)


def test_a_card_with_no_store_is_asked_of_the_box_nothing_new(repo, tmp_path):
    """One listing of the untracked files a commit, as there always was, read for both."""
    commands = []

    class _Box(WorktreeSandbox):
        def run(self, *, workspace, command, timeout):
            commands.append(command)
            return super().run(workspace=workspace, command=command, timeout=timeout)

    runner = _runner(repo, tmp_path, _Agent(lambda p: (p / "feature.py").write_text("x = 1\n")),
                     gates={"test": "true"})
    runner.sandbox = _Box(root=tmp_path / "wt")
    runner.run(CARD)
    listed = [c for c in commands if c.startswith("git ls-files")]
    commits = [c for c in commands if "git commit -m" in c]
    assert listed == ["git ls-files -z --others --exclude-standard"] * len(commits)


def test_a_folder_that_holds_configuration_is_no_store(repo, tmp_path):
    box = WorktreeSandbox(root=tmp_path / "wt")
    ws = box.prepare(repo_path=repo, base_branch="main", branch="job/2")
    for name in (".nuget/NuGet.Config", ".m2/settings.xml", "a/.nuget/packages/x/1.0/x.dll",
                 "my.cache/kept.txt"):
        (ws.path / name).parent.mkdir(parents=True, exist_ok=True)
        (ws.path / name).write_text("x\n")
    assert _left(box, ws, _ticket()) == ["a/.nuget/packages"]
    box.cleanup(workspace=ws)


@pytest.mark.parametrize("fails", ["--others", "ls-files -z -- "])
def test_a_listing_that_fails_leaves_nothing_out(repo, tmp_path, fails):
    """Not knowing whether the repository tracks a store is no reason to drop it from the commit."""
    class _Box(WorktreeSandbox):
        def run(self, *, workspace, command, timeout):
            return (128, "fatal") if fails in command else super().run(
                workspace=workspace, command=command, timeout=timeout)

    box = _Box(root=tmp_path / "wt")
    ws = box.prepare(repo_path=repo, base_branch="main", branch="job/2")
    _with_stores(ws.path)
    assert _left(box, ws, _ticket()) == []
    box.cleanup(workspace=ws)


def test_a_store_git_already_ignores_does_not_stop_the_commit(repo, tmp_path):
    """Git refuses an exclude for a path `.gitignore` already covers, so none is written for it."""
    (repo / ".gitignore").write_text(".pnpm-store/\nnode_modules/\n")
    git(["add", "-A"], repo)
    git(["commit", "-qm", "ignores"], repo)
    git(["push", "-q", "origin", "main"], repo)
    assert _runner(repo, tmp_path, _Agent(_with_stores)).run(CARD).state is JobState.PR_OPEN


# ═══ which step of the forge's build failed ═════════════════════════════════════════════════════

def test_each_forge_names_the_steps_that_failed(monkeypatch):
    from types import SimpleNamespace

    from beeverforge.adapters.forge.base import failed_steps_of
    from tests import (
        test_a_red_build_on_azure_devops_that_names_no_changed_file_is_rerun_first as a,
    )
    from tests.test_the_forge_can_read_a_foreign_repository import gh_forge

    _, azure, _ = a._service(a.CHANCE)  # noqa: SLF001
    assert failed_steps_of(azure, "https://dev.azure.com" + "/acme/p/_git/r/pullrequest/7") == [
        "Tests on SQL"]
    github = gh_forge({"--log-failed": SimpleNamespace(
        returncode=0, stderr="", stdout="ci\tAudit\t2026 x\nci\tAudit\t2026 y\nci\tTests\tz\n")})
    monkeypatch.setattr(github, "pr_checks", lambda *, pr: [{
        "name": "ci", "bucket": "fail", "blocking": True, "kind": "code",
        "url": "https://github.com/AcmeCorp/beeverforge/actions/runs/5/job/1"}])
    pr = "https://github.com/AcmeCorp/beeverforge/pull/3"
    assert failed_steps_of(github, pr) == ["Audit", "Tests"]
    github._gh.routes = {"--log-failed": SimpleNamespace(returncode=1, stderr="gone", stdout="")}  # noqa: SLF001
    assert failed_steps_of(github, pr) is None and failed_steps_of(object(), pr) is None
