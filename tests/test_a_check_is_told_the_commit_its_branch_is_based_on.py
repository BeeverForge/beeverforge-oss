"""Every check of a job is told, by `BEEVERFORGE_BASE_COMMIT`, the commit its branch is based on.

WHAT WENT WRONG. The base advanced by one commit while a job ran, the job was rebased onto it, and
its test command, which picks the tests from the change (`git merge-base HEAD origin/main`), ran
every suite and reached its 90-minute limit; the first run had taken 9 minutes. The base comes into
the workspace without a ref being written, so `origin/main` there named the OLD base, and the base's
own new commits read as part of the card's change.

Driven through the real `JobRunner` over real git and a forge the box reaches by URL, on both boxes:
the worktree box, and the container box with a `docker` that runs its commands in the host clone and
passes them only what the box passes (`a_box_without_a_daemon`). The builder is the only fake.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.sandbox import WorktreeSandbox, container
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import AgentRunResult, Manifest, RunResult
from beeverforge.observability import NullEventSink
from beeverforge.onboarding import firstrun
from beeverforge.orchestrator import (
    JobRunner,
    after_main,
    check_base,
    merge_conflict,
)
from beeverforge.orchestrator.machine import _Brief
from tests import test_onboarding_firstrun as onboarding
from tests import test_walking_skeleton as skeleton
from tests import the_git_bed
from tests.a_box_without_a_daemon import BOX_NAME, a_docker_that_runs_here

git_bed = the_git_bed.git_bed

BRANCH = "beeverforge/41"
FIRST = "ALPHA = 1\nBETA = 2\n"


def _git(where: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=A Person", "-c",
         "user.email=a@example.invalid", "-C", str(where), *args],
        capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip()


def _commit(where: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        (where / name).write_text(text)
    _git(where, "add", "-A")
    _git(where, "commit", "-qm", message)
    return _git(where, "rev-parse", "HEAD")


class World(SimpleNamespace):
    """`repo` (the project's clone), the bare `origin` it is a clone of, a `person` who merges to
    its `main`, the `log` a check writes to and the `box` under test."""

    def the_base_moves(self, files: dict[str, str] | None = None) -> str:
        tip = _commit(self.person, files or {"others.py": "OTHERS = 1\n"}, "another card's")
        _git(self.person, "push", "-q", "origin", "main")
        return tip

    def check(self, name: str = "test") -> str:
        """A command that writes what it was told, and the change it measures from there."""
        said = '"${BEEVERFORGE_BASE_COMMIT-unset}"'
        return (f"printf '{name} %s %s\\n' {said} \"$(git diff --name-only "
                f"\"${{BEEVERFORGE_BASE_COMMIT:-HEAD}}\" | tr '\\n' ' ')\" >> {self.log}")

    def told(self, name: str = "test") -> list[tuple[str, list[str]]]:
        """`(the commit it was told, the files of the change)`, per run of the check `name`."""
        lines = [ln.split() for ln in self.log.read_text().splitlines()]
        return [(said, files) for who, said, *files in lines if who == name]

    def prepare(self, **more) -> Workspace:
        return self.box.prepare(**{"repo_path": self.repo, "base_branch": "main",
                                   "branch": BRANCH, "remote_url": str(self.origin), **more})


@pytest.fixture(params=["worktree", "container"])
def world(request, tmp_path, monkeypatch, git_bed):
    seed = the_git_bed.a_repository_with_files(
        git_bed, tmp_path / "seed", {"README.md": "# app\n", "shared.py": FIRST})
    origin, repo, person = (tmp_path / n for n in ("origin.git", "repo", "person"))
    _git(tmp_path, "clone", "-q", "--bare", str(seed), str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(repo))
    _git(tmp_path, "clone", "-q", str(origin), str(person))
    log = tmp_path / "told.log"
    log.write_text("")
    made = World(repo=repo, origin=origin, person=person, log=log, first=_git(repo, "rev-parse",
                                                                             "main"))
    if request.param == "worktree":
        made.box = WorktreeSandbox(root=tmp_path / "boxes")
        yield made
        return
    clone = tmp_path / "host-clone"

    def mkdtemp(prefix, dir=None):  # noqa: A002 — the name `tempfile` gives it
        clone.mkdir()
        return str(clone)

    monkeypatch.setattr(container, "_container_name", lambda project, branch: BOX_NAME)
    monkeypatch.setattr(container, "tempfile", SimpleNamespace(mkdtemp=mkdtemp))
    made.box = container.ContainerSandbox(image="unused")
    with a_docker_that_runs_here(tmp_path, clone):
        yield made


class Forge(skeleton.FakeForge):
    """A hosted forge: the box is handed its URL, and `opened` runs as a pull request opens."""

    def __init__(self, world: World, opened=lambda: None) -> None:
        super().__init__()
        self.url, self.meanwhile = str(world.origin), opened

    def push_remote(self) -> str | None:
        return self.url

    def open_pr(self, **asked) -> str:
        url = super().open_pr(**asked)
        self.meanwhile()
        return url


class Builder:
    """Changes `ALPHA`, and resolves a conflict there; runs `command` in the box on each pass."""

    def __init__(self, command: str = "true") -> None:
        self.command, self.repairs = command, 0

    def _runs(self, sandbox, ws) -> None:
        rc, out = sandbox.run(workspace=ws, command=self.command, timeout=60)
        assert rc == 0, out

    def execute(self, *, sandbox, workspace, context):
        (workspace.host_path / "shared.py").write_text(FIRST.replace("ALPHA = 1", "ALPHA = 10"))
        self._runs(sandbox, workspace)
        return AgentRunResult(ok=True, summary="changed ALPHA", cost_usd=0.01, num_turns=1)

    def repair(self, *, sandbox, workspace, context, failure_log):
        self.repairs += 1
        (workspace.host_path / "shared.py").write_text(FIRST.replace("ALPHA = 1", "ALPHA = 110"))
        self._runs(sandbox, workspace)
        return AgentRunResult(ok=True, summary="resolved it", cost_usd=0.01, num_turns=1)


def _runner(world: World, *, forge=None, builder=None, **manifest) -> JobRunner:
    return JobRunner(
        tracker=skeleton.FakeTracker(skeleton._sizing_ticket_id("#41")),
        forge=forge or Forge(world), agent=builder or Builder(), sandbox=world.box,
        repo_path=world.repo, events=NullEventSink(),
        manifest=Manifest(**{"merge_policy": "auto", "validate": {"test": world.check()},
                             **manifest}))


def _told(world: World, ws: Workspace) -> str:
    """What a command run as a check is told now, "" when it is told nothing."""
    with check_base.told(world.box, ws):
        rc, out = world.box.run(workspace=ws, timeout=60,
                                command=f'echo "${{{check_base.VARIABLE}-}}"')
    assert rc == 0, out
    return out.strip()


# ── a base that advances while the job runs ─────────────────────────────────────────────────────

def test_a_check_after_a_rebase_is_told_the_new_base_and_measures_the_card_alone(world):
    moved: list[str] = []
    refs: list[str] = []

    def another_card_merges():
        moved.append(world.the_base_moves())
        refs.append(_git(world.repo, "for-each-ref", "refs/heads/main", "refs/remotes"))

    result = _runner(world, forge=Forge(world, another_card_merges)).run("#41")

    assert result.pr_url, result.note
    assert world.told() == [(world.first, ["shared.py"]), (moved[0], ["shared.py"])]
    assert _git(world.origin, "merge-base", "main", BRANCH) == moved[0], "it was not rebased"
    # the person's clone, and what its `origin/main` names, stayed where they were
    assert [_git(world.repo, "for-each-ref", "refs/heads/main", "refs/remotes")] == refs


def test_the_workspaces_own_ref_of_the_base_stays_where_it_was(world):
    ws = world.prepare()
    where = ws.host_path
    _commit(where, {"shared.py": "ALPHA = 10\n"}, "the card's")
    before = _git(where, "for-each-ref", "refs/remotes")
    new = world.the_base_moves()

    status = check_base.rebase(world.box, ws, base="main", remote_url=str(world.origin))

    assert status == "rebased"
    with check_base.told(world.box, ws):
        assert world.box.run(workspace=ws, command=world.check(), timeout=60)[0] == 0
    assert world.told() == [(new, ["shared.py"])]
    assert _git(where, "for-each-ref", "refs/remotes") == before
    assert _git(where, "rev-parse", "origin/main") == world.first


def test_a_conflict_pass_and_the_checks_after_it_are_told_the_base_that_came_in(world):
    moved: list[str] = []
    builder = Builder(world.check("builder"))
    forge = Forge(world, lambda: moved.append(world.the_base_moves(
        {"shared.py": FIRST.replace("ALPHA = 1", "ALPHA = 100"), "others.py": "OTHERS = 1\n"})))

    result = _runner(world, forge=forge, builder=builder).run("#41")

    assert builder.repairs == 1, result.note
    assert world.told() == [(world.first, ["shared.py"]), (moved[0], ["shared.py"])], result.note
    # the builder runs the same command, so it is told the same: while the merge is not yet made too
    assert world.told("builder") == world.told()


def test_a_reopened_pull_request_is_measured_from_where_it_left_the_base(world):
    ws = world.prepare()
    _commit(ws.host_path, {"shared.py": "ALPHA = 10\n"}, "the card's")
    world.box.publish_branch(workspace=ws, remote_url=str(world.origin))
    world.box.cleanup(workspace=ws)
    world.the_base_moves()

    result = _runner(world).repair_ci("#41", "say 110 instead", "https://forge/pr/1", human=True)

    assert world.told() == [(world.first, ["shared.py"])], result.note


def test_a_merge_that_is_put_back_leaves_the_base_the_branch_stands_on(world):
    ws = world.prepare()
    tip = _commit(ws.host_path, {"shared.py": "ALPHA = 10\n"}, "the card's")
    new = world.the_base_moves()
    bot = "GIT_COMMITTER_NAME=b GIT_COMMITTER_EMAIL=b@x GIT_AUTHOR_NAME=b GIT_AUTHOR_EMAIL=b@x "
    started = merge_conflict.start(world.box, ws, base="main", remote_url=str(world.origin),
                                   as_the_bot=bot)
    assert started.ok and started.base_sha == new
    assert _told(world, ws) == new

    assert merge_conflict.put_back(world.box, ws, tip)

    assert _told(world, ws) == world.first


# ── a repository that is its own forge ──────────────────────────────────────────────────────────

def test_a_job_on_a_repository_that_is_its_own_forge_is_told_its_base(world):
    ws = world.prepare(remote_url=str(world.repo))
    _commit(ws.host_path, {"shared.py": "ALPHA = 10\n"}, "the card's")
    _commit(world.repo, {"others.py": "OTHERS = 1\n"}, "another card's")

    assert _told(world, ws) == world.first


# ── the other places a job runs a check, or a builder ───────────────────────────────────────────

def test_a_secret_scan_before_a_push_and_before_a_repair_is_told(world, tmp_path):
    scan = tmp_path / "gitleaks"
    scan.write_text(f"#!/bin/sh\n{world.check('scan')}\n")
    scan.chmod(0o755)
    runner = _runner(world, validate={"secrets": f"{scan} git"})
    ws = world.prepare()

    assert runner._a_secret_in_what_is_pushed(runner.tracker.ticket, ws, BRANCH) == ""

    assert [said for said, _ in world.told("scan")] == [world.first]

    runner.forge.failed_steps = lambda *, pr: ["Secrets"]
    runner._no_repair_cures(runner.tracker.ticket, ws, "main", "gitleaks: leaks found: 1", "pr/1")

    assert [said for said, _ in world.told("scan")] == [world.first] * 2


def test_a_builder_that_is_sent_back_to_finish_is_told(world):
    class Finishes(Builder):
        def recover(self, *, sandbox, workspace, context, brief):
            return self.repair(sandbox=sandbox, workspace=workspace, context=context,
                               failure_log=brief)

    runner = _runner(world, builder=Finishes(world.check("builder")))
    runner._hand("recover", world.prepare(), None, _Brief(instruction="finish", words=""))

    assert world.told("builder") == [(world.first, ["shared.py"])]


def test_todays_base_taken_in_to_read_a_red_build_is_told(world, tmp_path):
    ws = world.prepare()
    _commit(ws.host_path, {"mine.py": "MINE = 1\n"}, "the card's")
    new = world.the_base_moves()

    assert after_main.take_it_in(_runner(world), ws, "main") == ("rebased", new)
    assert _told(world, ws) == new

    world.box = SaysNothing(root=tmp_path / "an-add-ons")
    ws = world.prepare(branch="beeverforge/42")
    _commit(ws.host_path, {"mine.py": "MINE = 1\n"}, "the card's")
    world.the_base_moves({"more.py": "MORE = 1\n"})
    after_main.take_it_in(_runner(world), ws, "main")
    assert _told(world, ws) == ""


def test_the_first_rounds_checks_are_told_as_a_jobs_are(world):
    """The whole round, which names no forge to its box and takes the clone's remotes away. It runs
    in a box that clones; the worktree box is refused before anything is prepared in it."""
    clones = not isinstance(world.box, WorktreeSandbox)
    probes, _ = onboarding._probes(box=world.box, agent=Builder(), kind="container" if clones
                                   else "worktree", manifest=Manifest(validate={
                                       "test": world.check()}))
    probes.repo_path = lambda: world.repo

    done = firstrun.rehearse(probes, consent=onboarding.APPROVED)

    assert world.told() == ([(world.first, ["shared.py"])] if clones else []), done.stages


# ── who is not told, and when nothing is said ───────────────────────────────────────────────────

def test_the_setup_and_the_test_inventory_are_not_told(world):
    _runner(world, setup=[world.check("setup")],
            test_inventory=f"{world.check('inventory')}; echo tests/test_a.py::test_a").run("#41")

    for name in ("setup", "inventory"):
        assert {said for said, _ in world.told(name)} == {"unset"}, name


def test_a_failed_check_run_again_on_the_base_is_not_told(world):
    """On the base there is no change: a selection by it would run nothing, and call it green."""
    red = (f"{world.check()}; echo stood $(git rev-parse HEAD) >> {world.log}; "
           "echo 'it is broken'; exit 1")

    result = _runner(world, validate={"test": red}).run("#41")

    (card, *_), (base, *_) = world.told("stood")
    assert card != world.first and base == world.first, result.note
    assert world.told() == [(world.first, ["shared.py"]), ("unset", [])]


class SaysNothing(WorktreeSandbox):
    """A box of an add-on: it rebases, and does not say onto which commit."""

    def rebase_onto_base(self, *, workspace, base, remote_url=None) -> str:
        known = workspace.bases
        status = super().rebase_onto_base(workspace=workspace, base=base, remote_url=remote_url)
        workspace.bases = known
        return status


def test_a_rebase_onto_a_base_the_box_does_not_name_tells_nothing(world, tmp_path):
    world.box = SaysNothing(root=tmp_path / "an-add-ons")
    _runner(world, forge=Forge(world, lambda: world.the_base_moves())).run("#41")

    assert [said for said, _ in world.told()] == [world.first, "unset"]


def test_a_branch_that_does_not_hold_the_base_it_was_cut_from_is_told_nothing(world):
    ws = world.prepare()
    _git(ws.host_path, "checkout", "-q", "--orphan", "elsewhere")
    _commit(ws.host_path, {"shared.py": "ALPHA = 10\n"}, "a history of its own")

    assert _told(world, ws) == ""


def test_a_box_whose_base_is_not_known_runs_the_command_it_always_ran():
    ran: list[str] = []
    box = SimpleNamespace(prologue="export A=b; ", run=lambda **kw: ran.append(kw["command"]))

    with check_base.told(box, Workspace(path=Path("/w"), branch="b", base_branch="main")):
        assert box.prologue == "export A=b; "

    assert ran == []


def test_the_variable_is_gone_when_the_check_ends_and_what_the_box_ran_before_it_stays(world):
    ws = world.prepare()
    world.box.prologue = "export KEPT=1; "

    with pytest.raises(RuntimeError), check_base.told(world.box, ws):
        assert world.box.run(workspace=ws, timeout=60, command=f'echo "$KEPT ${check_base.VARIABLE}"'
                             ) == (0, f"1 {world.first}\n")
        raise RuntimeError("the check broke")

    assert world.box.prologue == "export KEPT=1; "


def test_what_a_check_is_recorded_as_does_not_carry_the_variable(world):
    """The recorded command keys the red set a box proof keeps, and is what a person reads."""
    result: RunResult = _runner(world).run("#41")

    assert [v.command for v in result.validations if v.name == "test"] == [world.check()]


# ── the example a project copies ────────────────────────────────────────────────────────────────

def _only_documents(repo: Path) -> None:
    _commit(repo, {"docs/guide.md": "# guide, again\n"}, "the card's")


def _a_move_into_docs(repo: Path) -> None:
    _git(repo, "mv", "src/a.py", "docs/a.py")
    _git(repo, "commit", "-qm", "the card's")


def _a_new_file_not_added(repo: Path) -> None:
    _only_documents(repo)
    (repo / "src/new.py").write_text("NEW = 1\n")


@pytest.mark.parametrize("change, base_known, tests_run", [
    (_only_documents, True, False),
    (_a_move_into_docs, True, True),
    (_a_new_file_not_added, True, True),
    (_only_documents, False, True),
])
def test_the_documented_example_skips_the_tests_for_documents_alone(
        tmp_path, git_bed, change, base_known, tests_run):
    page = (Path(__file__).parents[1] / "docs/reference/configuration.md").read_text()
    (example,) = [block.split("```")[0] for block in page.split("```sh\n")[1:]
                  if block.startswith("# scripts/test-the-change")]
    repo = the_git_bed.a_repository_with_files(
        git_bed, tmp_path / "repo", {"src/a.py": FIRST, "docs/guide.md": "# guide\n"})
    base = _git(repo, "rev-parse", "HEAD")
    change(repo)
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "pytest").write_text("#!/bin/sh\necho the tests ran\n")
    (tools / "pytest").chmod(0o755)
    env = {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path),
           "GIT_CONFIG_NOSYSTEM": "1", **({check_base.VARIABLE: base} if base_known else {})}

    done = subprocess.run(["sh", "-c", example], cwd=repo, env=env, capture_output=True,
                          text=True, timeout=60)

    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout == ("the tests ran\n" if tests_run else "")
