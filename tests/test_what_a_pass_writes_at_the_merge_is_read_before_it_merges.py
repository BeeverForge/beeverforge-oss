"""What an agent writes after the review approved a change is read again before it may merge.

Both passes of the merge step (a conflict, a rebase the gates refused) write code AFTER the verdict.
A `noqa`, a rule on the ignore list, an edit of the gates' own files, or a change a reviewer would
refuse must not go in on an approval of something else (ADR-0003). Driven through the real
`JobRunner.run`, the real worktree box and real git; the builder, the reviewer and the forge are the
fakes, and BOTH ROADS take every case. AND THE WORKFLOW FILES: no pass may change one, and the merge
of the base must not lose the ones the base changed.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import pytest

from beeverforge.contracts import (
    AcceptanceCheck,
    Finding,
    JobState,
    ReviewResult,
)
from beeverforge.orchestrator import JobRunner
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

PR = "https://forge/pr/1"
LINT = "[tool.ruff.lint]\nselect = [\"E\"]\n"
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


#: What a person merged meanwhile, the gates' own files among it: none of it is the card's change.
MEANWHILE = {"pyproject.toml": LINT, ".beeverforge/notes.yaml": "a: 1\n"}

#: each road's base change, its gate, and what the pass must do for the gates to be green
ROADS = {
    "a conflict": ({"shared.py": THE_BASES, **MEANWHILE}, {"test": "true"}, resolves),
    "a red rebase": ({"poison.txt": "BAD\n", **MEANWHILE},
                     {"test": "! test -f poison.txt"}, mends_the_gate),
}


@pytest.fixture(params=list(ROADS))
def road(request, tmp_path, world):
    """`road(also, *verdicts, **manifest)`: the job run down this road, its pass doing `also` too."""
    files, gate, needed = ROADS[request.param]

    def run(also, *verdicts, **manifest):
        def the_pass(ws, box):
            needed(ws, box)
            also(ws)

        runner, box, forge, tracker, origin = the_job(
            tmp_path, world, base_files=files, builder=Builder([the_pass]), validate=gate,
            **manifest)
        runner.reviewer = Reader(*(verdicts or (_verdict(),)))
        return runner.run("#41"), runner.reviewer, forge, box

    return run


def _nothing(ws) -> None:
    """The pass does only what the road needs of it."""


def _suppresses(ws) -> None:
    (ws.path / "quiet.py").write_text("import os  # noqa: F401\n")


def _loosens(ws) -> None:
    (ws.path / "pyproject.toml").write_text(LINT + "ignore = [\"E501\"]\n")


def _moves_the_ruler(ws) -> None:
    (ws.path / ".beeverforge" / "notes.yaml").write_text("validate: {}\n")


@pytest.mark.parametrize(("also", "named"), [
    (_suppresses, "gate-suppression(s) [noqa]"),
    (_loosens, "This change loosens the project's own checks"),
    (_moves_the_ruler, "this change edits the verifier's own inputs (`.beeverforge/notes.yaml`)"),
], ids=["a suppression", "a check loosened", "a protected path"])
def test_what_the_guards_refuse_in_any_other_pass_is_refused_here(road, also, named):
    result, reader, forge, box = road(also)  # the new review approves it, as the old one did

    assert _held(result) and not forge.merged, result.note
    assert result.pr_url == PR and "needs human review" in result.note
    assert named in result.note, result.note
    assert len(reader.diffs) == 2
    # the pull request a person opens holds the pass's commit, and its body says the same
    assert len(box.pushed_tips) == 2


def test_a_change_the_new_review_rejects_does_not_merge_on_the_old_approval(road):
    no = _verdict("rejected", summary="it drops the limit the card asked for",
                  findings=[Finding(severity="high", description="the limit is gone")])

    result, reader, forge, _ = road(_nothing, _verdict(), no, review_mode="blocking")

    assert _held(result) and not forge.merged
    assert result.review.decision == "rejected" and "the limit is gone" in result.note
    assert [r["event"] for r in forge.reviews][-1] == "request-changes"
    assert "the limit is gone" in forge.opened["body"]


@pytest.mark.parametrize("says", [
    RuntimeError("the reviewer's box is gone"),
    ReviewResult(decision="rejected", score=0, did_not_complete=True,
                 summary="the review did not complete: the reviewer gave no verdict"),
], ids=["it raised", "it gave no verdict"])
def test_a_review_that_could_not_run_again_holds_the_job(road, says):
    result, reader, forge, _ = road(_nothing, _verdict(), says)

    assert _held(result) and not forge.merged and len(reader.diffs) == 2
    assert result.pr_url == PR
    assert "review could not run" in result.note or "review did not complete" in result.note
    assert "no pull request was opened" not in result.note  # it is open


def test_a_change_git_cannot_show_again_holds_without_the_old_approval(road, monkeypatch):
    asked: list[str] = []
    runs = Box.run

    def run(self, *, workspace, command, timeout, **kw):
        if "publish_branch" in self.calls[2:] and command.startswith("git diff ") \
                and command.endswith("..HEAD") and "--name-only" not in command:
            asked.append(command)
            return 128, "fatal: bad object"
        return runs(self, workspace=workspace, command=command, timeout=timeout, **kw)

    monkeypatch.setattr(Box, "run", run)

    result, reader, forge, _ = road(_nothing)

    assert asked and _held(result) and not forge.merged and len(reader.diffs) == 1
    assert "the change could not be read in the box" in result.note and result.review is None


def test_a_review_that_reached_its_limit_pauses_with_the_pull_request_named(road):
    limit = ReviewResult(decision="rejected", score=0, pause_reason="rate_limit",
                         summary="the limit was reached")

    result, _, forge, _ = road(_nothing, _verdict(), limit)

    assert result.state is JobState.PAUSED and not forge.merged and result.pr_url == PR


def test_a_limit_in_the_review_after_a_merge_pass_pushes_nothing_more(road):
    limit = ReviewResult(decision="rejected", score=0, pause_reason="rate_limit",
                         summary="the limit was reached")

    _, _, _, box = road(_nothing, _verdict(), limit)

    assert len(box.pushed_tips) == 2, "the review that reached its limit pushed the branch again"


@pytest.mark.parametrize("handle", ["", "forge"], ids=["run again", "resumed from the branch"])
def test_a_job_resumed_after_that_limit_merges_nothing_on_the_old_approval(
        road, monkeypatch, handle):
    """The pull request is open, so the run hands it to the merge watch with no verdict and no
    merge of its own: a person merges it, or a new reading does (`review_pr`)."""
    limit = ReviewResult(decision="rejected", score=0, pause_reason="rate_limit",
                         summary="the limit was reached")
    jobs = []
    starts = JobRunner.run
    monkeypatch.setattr(JobRunner, "run", lambda self, *a, **kw: (
        jobs.append(self), starts(self, *a, **kw))[1])
    paused, reader, forge, box = road(_nothing, _verdict(), limit)
    assert paused.state is JobState.PAUSED
    forge.pr_for_head = lambda branch: PR      # what every shipped forge answers

    result = jobs[0].run("#41", resume_handle=handle)

    assert result.state is JobState.PR_OPEN and result.pr_url == PR
    assert result.review is None and result.auto_merge is False and not forge.merged
    assert len(reader.diffs) == 2 and len(set(box.pushed_tips)) == 2      # nothing ran again


def test_a_change_approved_again_merges_and_only_the_cards_own_change_was_read(road):
    result, reader, forge, _ = road(_nothing)

    assert result.state is JobState.DONE and forge.merged, result.note
    assert len(reader.diffs) == 2 and "shared.py" in reader.diffs[1]
    # measured from the base it now stands on: what the base brought is not the card's change
    assert not any(name in reader.diffs[1] for name in MEANWHILE)
    assert result.protected_hits == []
    assert len(forge.reviews) == 2
    assert forge.opened["body"].count("Cost:") == 1


def test_the_tests_the_card_added_are_still_there_after_the_pass(tmp_path, world):
    """The base brings a test of its own, so the count alone does not fall."""
    class Tester(Builder):
        def execute(self, *, sandbox, workspace, context):
            (workspace.path / "test_card.txt").write_text("test_of_the_card\n")
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

    def drops_it(ws, box):
        resolves(ws, box)
        (ws.path / "test_card.txt").unlink()

    runner, _, forge, _, _ = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES, "test_base.txt": "test_of_the_base\n"},
        builder=Tester([drops_it]), test_inventory="cat test_*.txt 2>/dev/null || true")

    result = runner.run("#41")

    assert _held(result) and not forge.merged
    assert "tests this card added are gone: test_of_the_card" in result.note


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

    assert result.state is JobState.DONE and forge.merged, result.note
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

    assert runner.run("#41").state is JobState.DONE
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
