"""The workflow files at the merge: no pass may change one, and the merge of the base must not lose
the ones the base changed. Driven through the real `JobRunner.run`, the real worktree box and real
git; the builder and the forge are the fakes. What else a pass writes there is read again before it
may merge (ADR-0003).
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

from beeverforge.contracts import (
    AcceptanceCheck,
    JobState,
    ReviewResult,
)
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    BOTH,
    THE_BASES,
    Box,
    Builder,
    _a_git_that_knows_nobody,
    _git,
    _held,
    git_bed,
    mends_the_gate,
    resolves,
    the_job,
    world,
)

WORKFLOW = ".github/workflows/ci.yml"


def _verdict(decision: str = "approved", **more) -> ReviewResult:
    return ReviewResult(
        decision=decision, score=90, summary=more.pop("summary", "it does what the card asks"),
        acceptance=[AcceptanceCheck(criterion="feature.py exists", status="passed",
                                    evidence="gate:test — the suite ran it")], **more)


class Reader:
    """Answers each reading in turn (an exception is raised), and keeps the diff it was handed."""

    def __init__(self, *says) -> None:
        self.says, self.diffs = list(says), []

    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        self.diffs.append(review_input.diff)
        said = self.says[min(len(self.diffs), len(self.says)) - 1]
        if isinstance(said, Exception):
            raise said
        return said


# ── the workflow files ─────────────────────────────────────────────────────────────────────────

def _with_workflows(world, files: dict[str, str]) -> None:
    """The project's `main` already holds these, before the card starts."""
    repo, _ = world
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _git("add", "-A", cwd=repo)
    _git("-c", "user.name=A Person", "-c", "user.email=a@example.invalid", "commit", "-qm", "ci",
         cwd=repo)
    _git("push", "-q", "origin", "main", cwd=repo)


def test_the_merge_keeps_the_workflows_the_base_changed_and_none_of_the_passes(tmp_path, world):
    _with_workflows(world, {WORKFLOW: "on: push\n", ".github/workflows/old.yml": "on: push\n"})

    def edits_them(ws, box):
        resolves(ws, box)
        (ws.path / WORKFLOW).write_text("on: never\n")
        (ws.path / ".github/workflows/mine.yml").write_text("on: push\n")
        _git("add", "-A", cwd=ws.path)

    runner, box, forge, _, origin = the_job(
        tmp_path, world, builder=Builder([edits_them]),
        base_files={"shared.py": THE_BASES, WORKFLOW: "on: pull_request\n"})

    result = runner.run("#41")

    assert result.state is JobState.PR_OPEN and result.pushed_after_review, result.note
    tip = box.pushed_tips[-1]
    assert _git("show", f"{tip}:{WORKFLOW}", cwd=origin) == "on: pull_request"
    assert _git("show", f"{tip}:shared.py", cwd=origin) == BOTH.strip()
    assert _git("ls-tree", "-r", "--name-only", tip, ".github", cwd=origin).split() == [
        WORKFLOW, ".github/workflows/old.yml"]
    # what the pass did there is put to a person with its diff, measured from the base's files
    body = forge.opened["body"]
    assert "a human must apply them separately" in body
    assert f"- `{WORKFLOW}`" in body and "- `.github/workflows/mine.yml`" in body
    assert "-on: pull_request\n+on: never" in body and "on: push\n+" not in body


def test_a_workflow_the_base_changed_is_nobodys_dropped_work(tmp_path, world):
    _with_workflows(world, {WORKFLOW: "on: push\n"})
    runner, _, forge, _, _ = the_job(
        tmp_path, world, builder=Builder([resolves]),
        base_files={"shared.py": THE_BASES, WORKFLOW: "on: pull_request\n"})

    assert runner.run("#41").state is JobState.PR_OPEN
    assert WORKFLOW not in forge.opened["body"] and "must apply" not in forge.opened["body"]


def test_a_workflow_file_in_conflict_gets_no_pass(tmp_path, world):
    _with_workflows(world, {WORKFLOW: "on: push\n"})

    class CommitsOne(Builder):
        def execute(self, *, sandbox, workspace, context):
            (workspace.path / WORKFLOW).write_text("on: workflow_dispatch\n")
            _git("-c", "user.name=b", "-c", "user.email=b@example.invalid", "commit", "-qam",
                 "its own commit", cwd=workspace.path)
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

    builder = CommitsOne([resolves])
    runner, box, forge, _, _ = the_job(
        tmp_path, world, builder=builder, base_files={WORKFLOW: "on: pull_request\n"})

    result = runner.run("#41")

    assert _held(result) and not forge.merged and builder.briefs == []
    assert "a workflow file is in conflict, and only a person may change one" in result.note
    assert box.at_the_end["status"] == "" and len(box.pushed_tips) == 1


def test_a_workflow_change_a_pass_staged_is_dropped_like_any_other(tmp_path, world):
    """`git checkout` restores from the index, so a change the pass had `git add`ed was committed,
    and the pull request said it had been dropped."""
    _with_workflows(world, {WORKFLOW: "on: push\n"})

    class Stages(Builder):
        def execute(self, *, sandbox, workspace, context):
            (workspace.path / WORKFLOW).write_text("on: never\n")
            (workspace.path / ".github/workflows/mine.yml").write_text("on: push\n")
            _git("add", "-A", cwd=workspace.path)
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

    runner, box, forge, _, origin = the_job(tmp_path, world, base_files=None, builder=Stages())

    runner.run("#41")

    tip = box.pushed_tips[-1]
    assert _git("show", f"{tip}:{WORKFLOW}", cwd=origin) == "on: push"
    assert _git("ls-tree", "-r", "--name-only", tip, ".github", cwd=origin) == WORKFLOW
