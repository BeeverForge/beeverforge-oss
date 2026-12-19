"""A merge conflict at the merge gets ONE builder pass before a person is called.

WHAT A DEPLOYMENT SAW. On a line that runs one card at a time, two cards changed the same file; the
second one's rebase onto the base conflicted, the job parked "needs a human rebase", and six cards
waited behind it. A model given the card, the change and the base resolves such a conflict in under
a minute, so the job now asks for that pass first: the base is merged into the branch in the box
with the conflicts marked, the builder resolves them, and the PLATFORM reads what is left (no file
unmerged, no marker line) before it commits the merge, runs the gates, pushes and merges.

Everything here is driven through the real `JobRunner._auto_merge` and the real worktree box, over
real git (a bare origin whose base moves while the card is built); the builder is the only fake.

AND OVER A GIT THAT KNOWS NOBODY, as a job's box is. These cases passed on a machine whose git had a
name and an e-mail, and on a deployment every one of them was refused at the merge.

THE RULE, SEVEN CASES:
  1. a conflict the pass resolves: the branch ends in the merge of the base, published, merged,
     one pass accounted, nobody held;
  2. a conflict the pass does not resolve (markers left, or a file left unmerged): nothing pushed,
     tree put back, held with the files named;
  3. a conflict resolved but the gates then fail: nothing pushed, tree put back, the gate named;
  4. a rebase that validated red gets one repair pass: published when it heals, held as before
     (with the gate named) when it does not;
  5. a job at its pass limit makes no extra pass and says so;
  6. a clean rebase makes exactly the calls it always made;
  7. a stop between the conflict and the pass: no pass runs.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.adapters.sandbox.stopping import JobStopped, Stop
from beeverforge.contracts import AgentRunResult, JobState, Manifest
from beeverforge.observability import NullEventSink
from beeverforge.orchestrator import JobRunner
from tests import test_walking_skeleton as skeleton
from tests import the_git_bed

git_bed = the_git_bed.git_bed

FIRST = "ALPHA = 1\nBETA = 2\nGAMMA = 3\n"
THE_CARDS = "ALPHA = 10\nBETA = 2\nGAMMA = 3\n"
THE_BASES = "ALPHA = 100\nBETA = 2\nGAMMA = 30\n"
BOTH = "ALPHA = 110\nBETA = 2\nGAMMA = 30\n"
MARKED = "<<<<<<< HEAD\nALPHA = 10\n=======\nALPHA = 100\n>>>>>>> FETCH_HEAD\n"


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, check=True,
                          capture_output=True, text=True, timeout=60).stdout.strip()


@pytest.fixture
def world(tmp_path, git_bed):
    """`repo` (a clone of `origin`, the project's checkout) and the bare `origin` the job pushes to."""
    seed = the_git_bed.a_repository_with_files(
        git_bed, tmp_path / "seed", {"README.md": "# app\n", "shared.py": FIRST})
    origin = tmp_path / "origin.git"
    _git("clone", "-q", "--bare", str(seed), str(origin), cwd=tmp_path)
    repo = tmp_path / "repo"
    _git("clone", "-q", str(origin), str(repo), cwd=tmp_path)
    return repo, origin


@pytest.fixture(autouse=True)
def _a_git_that_knows_nobody(world, tmp_path, monkeypatch):
    """No name and no e-mail anywhere git reads one, and it may not guess one from the machine."""
    config = tmp_path / "the-box.gitconfig"
    config.write_text("[user]\n\tuseConfigOnly = true\n[init]\n\tdefaultBranch = main\n"
                      "[commit]\n\tgpgsign = false\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME",
                 "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(name, raising=False)
    refused = subprocess.run(["git", "commit", "--allow-empty", "-qm", "x"], cwd=world[0],
                             capture_output=True, text=True)
    assert refused.returncode == 128, "this git knows somebody, and would hide what a box refuses"


def _base_moves(origin: Path, tmp_path: Path, files: dict[str, str],
                message: str = "the base moves") -> None:
    """A person merges to `main` while the card is built."""
    other = tmp_path / "other"
    _git("clone", "-q", str(origin), str(other), cwd=tmp_path)
    for name, text in files.items():
        (other / name).parent.mkdir(parents=True, exist_ok=True)
        (other / name).write_text(text)
    _git("add", "-A", cwd=other)
    _git("-c", "user.name=A Person", "-c", "user.email=a@example.invalid", "commit", "-qm",
         message, cwd=other)
    _git("push", "-q", "origin", "main", cwd=other)


class Box(WorktreeSandbox):
    """The real worktree box. The base moves just before the rebase; every call that matters to
    the merge is recorded, and the workspace is read as it is when the job lets it go."""

    #: the base's commit message
    message = "the base moves"

    def __init__(self, *, root: Path, origin: Path, base_files: dict[str, str] | None,
                 stop: Stop | None = None) -> None:
        super().__init__(root=root)
        self.origin, self.base_files, self.the_stop = origin, base_files, stop
        self.calls: list[str] = []
        self.pushed_tips: list[str] = []
        self.at_the_end: dict[str, str] = {}
        self.tip_before_the_merge = ""
        self.rebasing = False

    def rebase_onto_base(self, *, workspace, base, remote_url=None) -> str:
        self.calls.append("rebase_onto_base")
        if self.base_files is not None:
            _base_moves(self.origin, workspace.path.parent, self.base_files, self.message)
        self.tip_before_the_merge = _git("rev-parse", "HEAD", cwd=workspace.path)
        self.rebasing = True
        said = super().rebase_onto_base(workspace=workspace, base=base, remote_url=remote_url)
        self.rebasing = False
        # the job can write this file, and a box may leave none: nothing after here may read it
        Path(_git("rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD",
                  cwd=workspace.path)).write_text(f"{self.tip_before_the_merge}\t\tnobody's\n")
        if self.the_stop is not None and said == "conflict":
            self.the_stop.request("a person stopped it")
        return said

    def run(self, *, workspace, command, timeout, **kw):
        if "rebase_onto_base" in self.calls and not self.rebasing:  # what it runs is its own
            self.calls.append(command.split("&&")[-1].strip()[:60] if "git commit" in command
                              else command[:60])
        return super().run(workspace=workspace, command=command, timeout=timeout, **kw)

    def publish_branch(self, *, workspace, remote_url=None) -> None:
        self.calls.append("publish_branch")
        self.pushed_tips.append(_git("rev-parse", "HEAD", cwd=workspace.path))
        super().publish_branch(workspace=workspace, remote_url=remote_url)

    def cleanup(self, *, workspace) -> None:
        self.at_the_end = {
            "status": _git("status", "--porcelain", "--untracked-files=no", cwd=workspace.path),
            "head": _git("rev-parse", "HEAD", cwd=workspace.path),
            "merging": subprocess.run(
                ["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=workspace.path,
                capture_output=True, text=True).stdout.strip()}
        super().cleanup(workspace=workspace)


class Builder:
    """The executor changes `ALPHA`; its repair passes are `repairs`, one callable per pass, handed
    the workspace and the brief, and each of them records the brief it was handed."""

    def __init__(self, repairs=(), *, turns: int = 5) -> None:
        self.repairs = list(repairs)
        self.briefs: list[str] = []
        self.turns = turns

    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "shared.py").write_text(THE_CARDS)
        return AgentRunResult(ok=True, summary="changed ALPHA", cost_usd=0.01, num_turns=self.turns)

    def repair(self, *, sandbox, workspace, context, failure_log):
        self.briefs.append(failure_log)
        how = self.repairs.pop(0) if self.repairs else (lambda ws, box: None)
        how(workspace, sandbox)
        return AgentRunResult(ok=True, summary="resolved it", cost_usd=0.02, num_turns=3)


def resolves(ws, box):
    (ws.path / "shared.py").write_text(BOTH)
    _git("add", "shared.py", cwd=ws.path)


def leaves_markers(ws, box):
    (ws.path / "shared.py").write_text(MARKED)


def stages_the_markers(ws, box):
    (ws.path / "shared.py").write_text(MARKED)
    _git("add", "shared.py", cwd=ws.path)


def stages_nothing(ws, box):
    (ws.path / "shared.py").write_text(BOTH)  # resolved in the file, never `git add`ed


def gives_the_merge_up(ws, box):
    _git("merge", "--abort", cwd=ws.path)  # no file unmerged, no marker, and no merge either


def mends_the_gate(ws, box):
    (ws.path / "poison.txt").unlink()


def the_job(tmp_path, world, *, base_files, builder, validate=None, stop=None, **manifest):
    repo, origin = world
    box = Box(root=tmp_path / "wt", origin=origin, base_files=base_files, stop=stop)
    forge = skeleton.FakeForge()
    tracker = skeleton.FakeTracker(skeleton._sizing_ticket_id("#41"))
    runner = JobRunner(
        tracker=tracker, forge=forge, agent=builder, sandbox=box, repo_path=repo,
        manifest=Manifest(merge_policy="auto", validate=validate or {"test": "true"}, **manifest),
        events=NullEventSink())
    if stop is not None:
        runner.stop = stop
    return runner, box, forge, tracker, origin


def _branch_tip(origin: Path) -> str:
    return _git("rev-parse", "refs/heads/beeverforge/41", cwd=origin)


def _held(result) -> bool:
    return result.state is JobState.ON_HOLD


# ── 1. a conflict the pass resolves ────────────────────────────────────────────────────────────

def test_a_conflict_the_builder_resolves_is_merged_published_and_merged_by_the_platform(
        tmp_path, world):
    builder = Builder([resolves])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=builder)

    result = runner.run("#41")

    assert result.state is JobState.DONE and forge.merged, result.note
    assert not any("on hold" in c for c in tracker.comments), tracker.comments
    # the branch on the forge ends in the merge of the base, with both sides' lines and no marker
    tip = _branch_tip(origin)
    assert len(_git("rev-list", "--parents", "-n", "1", tip, cwd=origin).split()) == 3
    assert _git("show", f"{tip}:shared.py", cwd=origin) == BOTH.strip()
    assert _git("rev-parse", f"{tip}^1", cwd=origin) == box.tip_before_the_merge
    assert _git("rev-parse", f"{tip}^2", cwd=origin) == _git("rev-parse", "main", cwd=origin)
    # the builder was told what conflicted, what to keep, and that the base's change stays
    assert len(builder.briefs) == 1
    assert "shared.py" in builder.briefs[0] and "main" in builder.briefs[0]
    assert "BOTH" in builder.briefs[0] and "never drop the base's change" in builder.briefs[0]
    # ONE pass, accounted like any other: its row, its role in the telemetry, its cost in the total
    assert [p.kind for p in result.agent_passes] == ["conflict repair"]
    assert result.agent_passes[0].head == tip
    assert [m.role for m in result.agent_runs].count("conflict_repair") == 1
    assert result.total_cost_usd == pytest.approx(0.01 + 0.02)
    # published twice: the pull request's tip, then the merge, and the gates ran in between
    assert box.pushed_tips[0] == box.tip_before_the_merge and box.pushed_tips[1] == tip
    assert any(c == "true" for c in box.calls)


# ── 2. a conflict the pass does not resolve ────────────────────────────────────────────────────

@pytest.mark.parametrize(("how", "says"), [
    (leaves_markers, ["still unmerged: `shared.py`", "conflict markers still in: `shared.py`"]),
    (stages_the_markers, ["conflict markers still in: `shared.py`"]),
    (stages_nothing, ["still unmerged: `shared.py`"]),
    (lambda ws, box: None, ["still unmerged: `shared.py`"]),
    (gives_the_merge_up, ["the branch does not end in the merge of the latest `main`"]),
], ids=["markers left", "markers staged", "nothing staged", "pass did nothing", "merge given up"])
def test_a_conflict_the_builder_does_not_resolve_pushes_nothing_and_holds_naming_the_files(
        tmp_path, world, how, says):
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=Builder([how]))

    result = runner.run("#41")

    assert _held(result) and not forge.merged
    assert result.note.startswith("PR https://forge/pr/1 conflicts with main and cannot be "
                                  "auto-rebased — needs a human rebase")
    assert "for a builder pass" in result.note
    for sentence in says:
        assert sentence in result.note, result.note
    assert result.pr_url == "https://forge/pr/1"
    # nothing half merged was pushed, and the workspace was put back where it was
    assert box.pushed_tips == [box.tip_before_the_merge]
    assert _branch_tip(origin) == box.tip_before_the_merge
    assert box.at_the_end == {"status": "", "head": box.tip_before_the_merge, "merging": ""}


# ── 3. resolved, and the gates then fail ───────────────────────────────────────────────────────

def test_a_conflict_resolved_but_red_pushes_nothing_and_holds_naming_the_gate(tmp_path, world):
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=Builder([resolves]),
        validate={"test": "! grep -q 'ALPHA = 110' shared.py"})

    result = runner.run("#41")

    assert _held(result) and not forge.merged
    assert "the conflict was resolved and merged, and the gates then failed" in result.note
    assert "`test` exited 1" in result.note and "grep -q" in result.note, result.note
    assert box.pushed_tips == [box.tip_before_the_merge]
    assert _branch_tip(origin) == box.tip_before_the_merge
    assert box.at_the_end == {"status": "", "head": box.tip_before_the_merge, "merging": ""}


# ── 4. a rebase that validated red ─────────────────────────────────────────────────────────────

POISONED = {"poison.txt": "BAD\n"}
NO_POISON = {"test": "! test -f poison.txt"}


def test_a_rebase_that_validated_red_gets_one_repair_pass_and_merges_when_it_heals(
        tmp_path, world):
    builder = Builder([mends_the_gate])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files=POISONED, builder=builder, validate=NO_POISON)

    result = runner.run("#41")

    assert result.state is JobState.DONE and forge.merged, result.note
    assert len(builder.briefs) == 1 and "poison" in builder.briefs[0]
    assert [p.kind for p in result.agent_passes] == ["gate repair 1"]
    assert result.repair_attempts == 1
    assert [m.role for m in result.agent_runs].count("repair") == 1
    assert len(box.pushed_tips) == 2 and box.pushed_tips[1] != box.pushed_tips[0]


def test_a_rebase_that_validated_red_and_is_not_repaired_holds_as_before_naming_the_gate(
        tmp_path, world):
    builder = Builder()
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files=POISONED, builder=builder, validate=NO_POISON)

    result = runner.run("#41")

    assert _held(result) and not forge.merged and len(builder.briefs) == 1
    assert result.note.startswith(
        "PR https://forge/pr/1 rebased onto main but validations then failed — needs a human")
    assert "one repair pass was made and the gates still fail" in result.note
    assert "`test` exited 1" in result.note and "test -f poison.txt" in result.note
    assert result.pr_url == "https://forge/pr/1"
    assert len(box.pushed_tips) == 1  # the repaired tree was never published


def test_a_rebase_that_validated_red_uses_the_builds_own_repair_bound(tmp_path, world):
    builder = Builder([mends_the_gate])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files=POISONED, builder=builder, validate=NO_POISON,
        repair_max_attempts=0)

    result = runner.run("#41")

    assert _held(result) and builder.briefs == []
    assert "no repair pass was made: the job is at its pass limit (its 0 repair attempt(s) are " \
        "used)" in result.note
    assert "`test` exited 1" in result.note


def test_a_rebase_red_on_tests_the_new_base_fails_too_gets_no_repair_pass(tmp_path, world):
    """The base brought the red test: no change of this card's owes it a repair (#1143)."""
    builder = Builder([mends_the_gate])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, builder=builder,
        base_files={"tests/test_a.py": "def test_a():\n    assert False, 'red'\n"},
        validate={"test": f"! test -d tests || {sys.executable} -m pytest -q "
                          "-p no:cacheprovider tests"})

    result = runner.run("#41")

    assert _held(result) and not forge.merged and builder.briefs == [], result.note
    assert "no repair pass was made: these tests fail on `main` too" in result.note
    assert "tests/test_a.py" in result.note


# ── 5. a job at its pass limit ─────────────────────────────────────────────────────────────────

def test_a_job_at_its_pass_limit_makes_no_conflict_pass_and_says_so(tmp_path, world):
    builder = Builder([resolves], turns=60)
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=builder,
        effort_budget_turns=50)

    result = runner.run("#41")

    assert _held(result) and builder.briefs == []
    assert "no pass was made: the job is at its pass limit (effort budget exhausted, 60/50 turns)" \
        in result.note
    assert "Files in conflict: `shared.py`" in result.note
    assert box.pushed_tips == [box.tip_before_the_merge]
    assert box.at_the_end == {"status": "", "head": box.tip_before_the_merge, "merging": ""}


# ── 6. a clean rebase ──────────────────────────────────────────────────────────────────────────

def test_a_clean_rebase_makes_the_calls_it_always_made(tmp_path, world):
    builder = Builder()
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"other.txt": "elsewhere\n"}, builder=builder)

    result = runner.run("#41")

    assert result.state is JobState.DONE and forge.merged and builder.briefs == []
    assert result.agent_passes == [] and result.repair_attempts == 0
    # THE SEQUENCE RECORDED ON THE TREE BEFORE THIS CHANGE: the rebase, the project's gate, the
    # secret scan the gates end with, and the re-publish. No merge, no reset, no read of the
    # fetched base, no extra commit.
    after = box.calls[box.calls.index("rebase_onto_base"):]
    assert [c[:14] for c in after] == ["rebase_onto_ba", "true", "raw=$(git grep", "publish_branch"]
    assert forge.merge_calls == 1


# ── 7. a stop between the conflict and the pass ────────────────────────────────────────────────

def test_a_stop_between_the_conflict_and_the_pass_runs_no_pass(tmp_path, world):
    stop = Stop()
    builder = Builder([resolves])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=builder, stop=stop)

    with pytest.raises(JobStopped):
        runner.run("#41")

    assert builder.briefs == [] and not forge.merged
    assert len(box.pushed_tips) == 1 and _branch_tip(origin) == box.tip_before_the_merge
    assert not any(c.startswith("git merge") for c in box.calls)
