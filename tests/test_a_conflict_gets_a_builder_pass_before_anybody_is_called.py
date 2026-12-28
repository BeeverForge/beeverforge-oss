"""A merge conflict at the merge gets ONE builder pass before a person is called.

WHAT A DEPLOYMENT SAW. On a line that runs one card at a time, two cards changed the same file; the
second one's rebase onto the base conflicted, the job parked "needs a human rebase", and six cards
waited behind it. A model given the card, the change and the base resolves such a conflict in under
a minute, so the job now asks for that pass first: the base is merged into the branch in the box
with the conflicts marked, the builder resolves them, and the PLATFORM reads what is left (no file
unmerged, no marker line) before it commits the merge, runs the gates and pushes. What counts as
resolved has its own file (`test_a_conflict_the_pass_resolved_is_read_from_the_file`). IT ARMS NO MERGE:
what a pass wrote after the review is read first (`test_a_pass_at_the_merge_arms_nothing`).

Everything here is driven through the real `JobRunner._auto_merge` and the real worktree box, over
real git (a bare origin whose base moves while the card is built); the builder is the only fake.

AND OVER A GIT THAT KNOWS NOBODY, as a job's box is. These cases passed on a machine whose git had a
name and an e-mail, and on a deployment every one of them was refused at the merge.

THE RULE, SEVEN CASES:
  1. a conflict the pass resolves: the branch ends in the merge of the base, published, one pass
     accounted, nobody held, and no merge asked for;
  2. a conflict the pass does not resolve (markers left, staged or not): nothing pushed, tree put
     back, held with the files named;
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
from beeverforge.adapters.sandbox.timeouts import timeout_result
from beeverforge.contracts import AgentRunResult, JobState, Manifest
from beeverforge.observability import NullEventSink
from beeverforge.orchestrator import JobRunner, merge_conflict
from beeverforge.techlead.classify import CODE, PROJECT, unanswered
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


def _base_moves(origin: Path, tmp_path: Path, files: dict[str, str | None],
                message: str = "the base moves") -> None:
    """A person merges to `main` while the card is built (None: a file they delete)."""
    other = tmp_path / "other"
    _git("clone", "-q", str(origin), str(other), cwd=tmp_path)
    for name, text in files.items():
        (other / name).parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            (other / name).unlink()
        else:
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


def keeps_both_blocks(ws, box):
    """What #12's resolution was: the two blocks as written, and the markers gone."""
    shared = ws.path / "shared.py"
    shared.write_text("".join(
        line for line in shared.read_text().splitlines(keepends=True)
        if not line.startswith(("<<<<<<<", "=======", ">>>>>>>"))))
    _git("add", "shared.py", cwd=ws.path)


def leaves_markers(ws, box):
    (ws.path / "shared.py").write_text(MARKED)


def stages_the_markers(ws, box):
    (ws.path / "shared.py").write_text(MARKED)
    _git("add", "shared.py", cwd=ws.path)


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
        manifest=Manifest(**{"merge_policy": "auto", "validate": validate or {"test": "true"},
                             **manifest}),
        events=NullEventSink())
    if stop is not None:
        runner.stop = stop
    return runner, box, forge, tracker, origin


def _branch_tip(origin: Path) -> str:
    return _git("rev-parse", "refs/heads/beeverforge/41", cwd=origin)


def _held(result) -> bool:
    return result.state is JobState.ON_HOLD


MINE, THEIRS = "\n\ndef probe_b():\n    return 2\n", "\n\ndef probe_a():\n    return 1\n"

def test_two_blocks_added_at_the_same_place_are_both_merged_with_nobody_called(tmp_path, world):
    """The shape of #12: two cards that each add their own block at the end of one file."""
    class AddsItsBlock(Builder):
        def execute(self, *, sandbox, workspace, context):
            (workspace.path / "shared.py").write_text(FIRST + MINE)
            return AgentRunResult(ok=True, summary="added a probe", cost_usd=0.01, num_turns=5)

    builder = AddsItsBlock([keeps_both_blocks])
    runner, _, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": FIRST + THEIRS}, builder=builder)

    result = runner.run("#41")

    assert result.state is JobState.PR_OPEN and result.pushed_after_review, result.note
    assert len(builder.briefs) == 1 and not any("on hold" in c for c in tracker.comments)
    landed = _git("show", f"{_branch_tip(origin)}:shared.py", cwd=origin)
    assert all(block.strip() in landed for block in (FIRST, MINE, THEIRS)), landed
    assert landed.count("def probe_") == 2 and "<<<<" not in landed


# ── 1. a conflict the pass resolves ────────────────────────────────────────────────────────────

def test_a_conflict_the_builder_resolves_is_merged_into_the_branch_and_published(
        tmp_path, world):
    builder = Builder([resolves])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=builder)

    result = runner.run("#41")

    # published, and no merge asked for: the new head is read first (it said DONE and merged
    # until a pass at the merge stopped arming what nobody had read)
    assert result.state is JobState.PR_OPEN and result.pushed_after_review, result.note
    assert forge.merge_calls == 0 and not forge.merged
    assert not any("On hold" in c for c in tracker.comments), tracker.comments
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
    (lambda ws, box: None, ["still unmerged: `shared.py`"]),
    (gives_the_merge_up, ["the branch does not end in the merge of the latest `main`"]),
], ids=["markers left", "markers staged", "pass did nothing", "merge given up"])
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


def test_a_conflict_resolved_and_a_failing_gate_beside_one_that_could_not_run_names_its_tests(
        tmp_path, world):
    class WithAScanner(Builder):
        def execute(self, *, sandbox, workspace, context):
            out = super().execute(sandbox=sandbox, workspace=workspace, context=context)
            tool = workspace.path / "scanner"
            tool.write_text("#!/bin/sh\nexit 0\n")
            tool.chmod(0o755)
            return out

    def resolves_and_removes_the_scanner(ws, box):
        resolves(ws, box)
        (ws.path / "scanner").unlink(missing_ok=True)

    red_test = ("! grep -q 'ALPHA = 110' shared.py || { "
                "printf 'FAILED tests/test_x.py::test_y - assert 1 == 2\\n"
                "1 failed in 0.01s\\n'; exit 1; }")
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES},
        builder=WithAScanner([resolves_and_removes_the_scanner]),
        validate={"test": red_test, "security": "./scanner"})

    result = runner.run("#41")

    assert _held(result) and not forge.merged
    assert "the conflict was resolved and merged, and the gates then failed" in result.note
    assert "a gate could not run" in result.note, result.note
    assert "`test` exited 1" in result.note, result.note
    assert "tests/test_x.py::test_y" in result.note, result.note
    assert result.hold_cause == PROJECT
    assert box.pushed_tips == [box.tip_before_the_merge]
    assert _branch_tip(origin) == box.tip_before_the_merge


def test_a_conflict_resolved_and_a_gate_that_could_not_run_is_the_projects_cause(tmp_path, world):
    class WithAScanner(Builder):
        def execute(self, *, sandbox, workspace, context):
            out = super().execute(sandbox=sandbox, workspace=workspace, context=context)
            tool = workspace.path / "scanner"
            tool.write_text("#!/bin/sh\nexit 0\n")
            tool.chmod(0o755)
            return out

    def resolves_and_removes_the_scanner(ws, box):
        resolves(ws, box)
        (ws.path / "scanner").unlink(missing_ok=True)

    runner, box, forge, _, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES},
        builder=WithAScanner([resolves_and_removes_the_scanner]), validate={"test": "./scanner"})

    result = runner.run("#41")

    assert _held(result) and not forge.merged
    assert "the conflict was resolved and merged, and the gates then failed" in result.note
    assert "a gate could not run" in result.note and "`test`" in result.note, result.note
    assert result.hold_cause == PROJECT
    assert box.pushed_tips == [box.tip_before_the_merge]
    assert _branch_tip(origin) == box.tip_before_the_merge


# ── 4. a rebase that validated red ─────────────────────────────────────────────────────────────

POISONED = {"poison.txt": "BAD\n"}
#: red where the two meet, and not on the base alone, whose red would be the main line's
NO_POISON = {"test": skeleton.of_the_card("! test -f poison.txt")}

def test_a_rebase_that_validated_red_gets_one_repair_pass_and_is_published_when_it_heals(
        tmp_path, world):
    builder = Builder([mends_the_gate])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files=POISONED, builder=builder, validate=NO_POISON)

    result = runner.run("#41")

    # published, and no merge asked for, as after the conflict's pass
    assert result.state is JobState.PR_OPEN and result.pushed_after_review, result.note
    assert forge.merge_calls == 0 and not forge.merged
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


@pytest.mark.parametrize("passes", [0, 1])
def test_a_rebase_whose_gate_only_ran_out_of_time_gets_no_repair_and_no_second_build(
        tmp_path, world, passes):
    """At once, or after the pass that a failure it did name was given: what is short is its time,
    and neither a pass nor another build of the card gives it any."""
    builder = Builder([lambda ws, box: (ws.path / "tried.txt").write_text("x\n")])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files=POISONED, builder=builder, validate=NO_POISON)
    runner._may_start_over = True
    run = box.run

    def out_of_time(**asked):
        got = run(**asked)
        late = NO_POISON["test"] in asked["command"] and got[0]
        return (timeout_result(asked["command"], asked["timeout"], "")
                if late and len(builder.briefs) == passes else got)

    box.run = out_of_time

    result = runner.run("#41")

    assert _held(result) and not forge.merged and len(builder.briefs) == passes, result.note
    assert result.stop.code == "gate-out-of-time" and result.hold_cause == PROJECT
    assert "`timeouts.gate_minutes`" in result.note and not result.starts_over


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
    assert "no repair pass was made: `main` is red on" in result.note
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
    # THE REBASE MOVED THE HEAD THE GATES RAN ON: its result records the new commit, not the old
    assert result.validated_head == _branch_tip(origin) != box.tip_before_the_merge
    # THE SEQUENCE RECORDED ON THE TREE: the rebase, the project's gate, the secret scan the
    # gates end with, the re-publish, and the read of the commit those gates ran on. No merge, no
    # reset, no read of the fetched base, no extra commit.
    after = box.calls[box.calls.index("rebase_onto_base"):]
    assert [c[:14] for c in after] == [
        "rebase_onto_ba", "true", "raw=$(git grep", "publish_branch", "git rev-parse "]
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

# ── on both roads ──────────────────────────────────────────────────────────────────────────────

REFUSED = "echo 'psql: connection refused, 503 Service Unavailable'; exit 1"

@pytest.mark.parametrize(("base", "mine", "gate", "how"), [
    ({"shared.py": THE_BASES}, "shared.py", f"! grep -q 'ALPHA = 110' shared.py || {{ {REFUSED}; }}",
     resolves),
    (POISONED, "shared.py", f"! test -f poison.txt || {{ {REFUSED}; }}", lambda ws, box: None),
    ({"rate_limit.py": THE_BASES}, "rate_limit.py", "true", lambda ws, box: None),
], ids=["the gate after a conflict", "the gate after a rebase", "the name of a file in conflict"])
def test_what_the_project_printed_or_named_never_makes_the_hold_a_service_to_wait_for(
        tmp_path, world, base, mine, gate, how):
    """Run as its job runs it, one that tries a service that did not answer again by itself."""
    class Writes(Builder):
        def execute(self, *, sandbox, workspace, context):
            (workspace.path / mine).write_text(THE_CARDS)
            return AgentRunResult(ok=True, summary="wrote it", cost_usd=0.01, num_turns=5)

    runner, _, forge, tracker, _ = the_job(
        tmp_path, world, base_files=base, builder=Writes([how]), validate={"test": gate})

    result = runner.run("#41", tried_again=0)

    assert _held(result) and not forge.merged
    assert "connection refused" in result.note or "rate_limit.py" in result.note, result.note
    assert result.hold_cause == CODE and unanswered(result.note, cause=result.hold_cause) is None
    assert any("on hold" in c for c in tracker.comments), "nobody was called"


def test_a_base_that_could_not_be_fetched_is_still_a_service_to_wait_for(tmp_path, world):
    class Unreachable(Box):
        def bring_the_base(self, **_):
            raise RuntimeError("fatal: unable to access the forge: Could not resolve host: forge")

    runner, box, _, _, _ = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=Builder([resolves]))
    box.__class__ = Unreachable

    result = runner.run("#41", tried_again=0)

    assert _held(result) and unanswered(result.note, cause=result.hold_cause) is not None


def test_a_merge_the_forge_will_not_take_holds_naming_the_pull_request(tmp_path, world):
    """The merge commit carries the base's workflows, and the bot may not write those."""
    class Refused(Box):
        def publish_branch(self, **kw):
            if "rebase_onto_base" in self.calls:
                raise RuntimeError("push failed: refusing to allow a GitHub App to update a workflow")
            super().publish_branch(**kw)

    runner, box, forge, _, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=Builder([resolves]))
    box.__class__ = Refused

    result = runner.run("#41")

    assert _held(result) and not forge.merged and result.pr_url == "https://forge/pr/1"
    assert "could not be updated after main was brought in: push failed" in result.note
    assert _branch_tip(origin) == box.tip_before_the_merge


class Limited(Builder):
    """A repair that writes half of something and meets the usage limit."""

    def repair(self, *, sandbox, workspace, context, failure_log):
        (workspace.path / "shared.py").write_text("half of it\n")
        return AgentRunResult(ok=False, pause_reason="rate_limit", resume_handle="a-session")


class WritesANewFileAndPauses(Builder):
    """A repair that writes a file of its own and meets the usage limit."""

    def repair(self, *, sandbox, workspace, context, failure_log):
        (workspace.path / "extra.py").write_text("NEW = 1\n")
        return AgentRunResult(ok=False, pause_reason="rate_limit", resume_handle="a-session")


def test_a_paused_conflict_pass_that_wrote_a_new_file_pushes_nothing(tmp_path, world, monkeypatch):
    """A pass on a conflict that met its usage limit is unfinished work over an open pull request:
    nothing is committed or pushed, so the branch stays at the commit that was read and no later
    keep has an untracked file of its own to drop."""
    stop = Stop()
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES},
        builder=WritesANewFileAndPauses())
    runner.hears(stop)
    put_back = merge_conflict.put_back
    armed = []

    def time_out(sandbox, ws, tip):
        ok = put_back(sandbox, ws, tip)
        if ok:
            armed.append(True)
        return ok

    monkeypatch.setattr(merge_conflict, "put_back", time_out)

    result = runner.run("#41")

    assert armed, "the pause never put the tree back"
    assert result.state is JobState.PAUSED and result.resume_handle == "a-session"
    assert not forge.merged
    assert set(box.pushed_tips) == {box.tip_before_the_merge}
    assert _branch_tip(origin) == box.tip_before_the_merge
    assert "extra.py" not in _git("ls-tree", "--name-only", _branch_tip(origin), cwd=origin)
    assert any("Nothing was pushed" in c for c in tracker.comments), tracker.comments


@pytest.mark.parametrize(("base", "gate"), [({"shared.py": THE_BASES}, {"test": "true"}),
                                            (POISONED, NO_POISON)], ids=["a conflict", "a red rebase"])
@pytest.mark.parametrize("git_answers", [True, False], ids=["", "the tree could not be put back"])
def test_a_pass_stopped_by_its_limit_leaves_the_pull_request_at_the_commit_that_was_read(
        tmp_path, world, monkeypatch, base, gate, git_answers):
    """A pause pushes what the workspace holds, and here that went to an approved pull request."""
    if not git_answers:
        monkeypatch.setattr(merge_conflict, "put_back", lambda *_a: False)
    runner, box, forge, _, origin = the_job(
        tmp_path, world, base_files=base, builder=Limited(), validate=gate)

    result = runner.run("#41")

    assert result.state is JobState.PAUSED and result.pr_url == "https://forge/pr/1"
    assert result.resume_handle == "a-session" and not forge.merged
    assert set(box.pushed_tips) == {box.tip_before_the_merge}
    assert _branch_tip(origin) == box.tip_before_the_merge


# ── an attempt that runs past its time limit during the pass ───────────────────────────────────

def _out_of_time(stop: Stop):
    stop.request("this attempt ran past its time limit", keep=True)
    raise JobStopped("this attempt ran past its time limit")


def _a_job_cut_in_its_pass(tmp_path, world, how):
    stop = Stop()

    def cut(ws, box):
        how(ws, box)
        _out_of_time(stop)

    made = the_job(tmp_path, world, base_files={"shared.py": THE_BASES}, builder=Builder([cut]))
    made[0].hears(stop)
    return made


@pytest.mark.parametrize("how", [leaves_markers, stages_the_markers, resolves],
                         ids=["markers left", "markers staged", "resolved, not checked"])
def test_an_attempt_that_runs_out_of_time_in_the_pass_pushes_no_half_merge(tmp_path, world, how):
    """Its keep commits what the workspace holds and pushes it (#259): here that was the merge, its
    marker lines in the files, over the pull request's approved branch."""
    runner, box, forge, tracker, origin = _a_job_cut_in_its_pass(tmp_path, world, how)

    with pytest.raises(JobStopped):
        runner.run("#41")

    assert not forge.merged
    assert _branch_tip(origin) == box.tip_before_the_merge
    assert box.at_the_end == {"status": "", "head": box.tip_before_the_merge, "merging": ""}


def test_an_attempt_that_runs_out_of_time_in_the_pass_pushes_no_half_merge_that_cannot_be_undone(
        tmp_path, world, monkeypatch):
    runner, box, forge, tracker, origin = _a_job_cut_in_its_pass(tmp_path, world, leaves_markers)
    monkeypatch.setattr(merge_conflict, "put_back", lambda *_a: False)

    with pytest.raises(JobStopped):
        runner.run("#41")

    assert len(box.pushed_tips) == 1 and _branch_tip(origin) == box.tip_before_the_merge
