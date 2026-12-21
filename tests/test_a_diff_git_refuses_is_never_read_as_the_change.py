"""A `git diff` git refused is never read as the change (#389).

The run reads the job's own diff up to five times: after the gates, after a suppression repair,
after a review repair, after a proof repair, and before a reading the review left out is read
again. Each read threw git's exit code away, so a refusal (exit 128: dubious ownership, a commit
that is gone) came back as TEXT, and the text was taken for the diff.

MEASURED ON THE UNCHANGED CODE, 2026-12-19, with the box below: at every one of the five the
reviewer was handed "fatal: detected dubious ownership ..." as the change, the pull request was
opened, and the note named nothing. `_note_stripped_workflows` read the same words as a porcelain
listing and announced a workflow file called `al: detected dubious ownership ...`, which the pull
request then asked a person to apply by hand.

Git, the worktree and the gates are real; the box answers for git at the one read a test names.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import test_walking_skeleton as spine
from test_the_plan_is_verified_not_judged import _Answers, _card, _Writes

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import AgentRunResult, Finding, JobState, Manifest, ReviewResult

repo = spine.repo

REMEDY = "make git usable on this workspace in the box"
REFUSED = (128, "fatal: detected dubious ownership in repository at '/work'\n"
                "To add an exception for this directory, call:\n\n"
                "\tgit config --global --add safe.directory /work")
GATES = {"test": "true", "security": "true"}


def _reads_the_change(command: str) -> bool:
    """The whole diff of the job, and not the paths, the dropped files or the index."""
    return command.startswith("git diff ") and command.endswith("..HEAD") and "--" not in command


class _RefusesTheDiff:
    """A real worktree box whose git refuses the `nth` read of the job's diff (1 is the first), or
    answers it with `answer`."""

    def __init__(self, root: Path, nth: int, answer: tuple[int, str] = REFUSED) -> None:
        self._inner, self._nth, self.reads = WorktreeSandbox(root=root), nth, 0
        self._answer = answer

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def run(self, *, workspace, command, timeout, **kw):
        if _reads_the_change(command):
            self.reads += 1
            if self.reads == self._nth:
                return self._answer
        return self._inner.run(workspace=workspace, command=command, timeout=timeout, **kw)


class _SaysWhatItRead:
    """A reviewer that keeps every diff it was handed, then answers as the one it wraps."""

    def __init__(self, inner) -> None:
        self._inner, self.read = inner, []

    def review(self, *, sandbox, workspace, review_input):
        self.read.append(review_input.diff)
        return self._inner.review(sandbox=sandbox, workspace=workspace, review_input=review_input)


class _RejectsOnce:
    def __init__(self) -> None:
        self.asked = 0

    def review(self, *, sandbox, workspace, review_input):
        self.asked += 1
        if self.asked == 1:
            return ReviewResult(decision="rejected", score=40, summary="VALUE is wrong",
                                cost_usd=0.25,
                                findings=[Finding(severity="high", description="VALUE is wrong",
                                                  file="feature.py")])
        return ReviewResult(decision="approved", score=90, summary="fixed")


class _WritesAndRepairs:
    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "feature.py").write_text("VALUE = 1\n")
        return AgentRunResult(ok=True, summary="wrote it", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log):
        (workspace.path / "feature.py").write_text("VALUE = 42\n")
        return AgentRunResult(ok=True, summary="repaired it", cost_usd=0.02)


def _ordinary():
    return spine._sizing_ticket_id("#9"), spine.FakeAgent(), spine.FakeReviewer(), {}


def _suppression():
    return spine._supp_ticket("#9"), spine._PragmaRemovableAgent(), spine.FakeReviewer(), {}


def _review_repair():
    return (spine._sizing_ticket_id("#9"), _WritesAndRepairs(), _RejectsOnce(),
            {"review_mode": "blocking"})


def _proof():
    return (_card(("A refund posts an entry", "test")),
            _Writes({"refunds.py": "X = 1\n"},
                    repaired={"tests/test_refunds.py": "def test(): ...\n"}),
            _Answers({1: "passed"}), {})


def _reading():
    return (_card(("The page says who may refund", "reading"),
                  ("The page names who may reverse it", "reading")),
            _Writes({"docs/refunds.md": "# Refunds\n"}), _Answers({1: "passed"}), {})


#: what reads the diff, which read of the run it is, and the job that gets there
READS = [("after the gates", 1, _ordinary), ("after a suppression repair", 2, _suppression),
         ("after a review repair", 2, _review_repair), ("after a proof repair", 2, _proof),
         ("before a reading left out is read again", 2, _reading)]


def _run(repo: Path, tmp_path: Path, job, nth: int, answer: tuple[int, str] = REFUSED):
    ticket, agent, reviewer, manifest = job()
    box = _RefusesTheDiff(tmp_path / "wt", nth, answer)
    reads = _SaysWhatItRead(reviewer)
    tracker = spine.FakeTracker(ticket)
    runner = spine._runner(repo, tracker, Manifest(validate=GATES, **manifest), tmp_path,
                           agent=agent, reviewer=reads, sandbox=box)
    return runner.run(ticket.id, names_tests=False), runner, box, reads


@pytest.mark.parametrize(("where", "nth", "job"), READS, ids=[r[0] for r in READS])
def test_a_diff_git_refuses_holds_the_run_and_is_never_the_change(repo, tmp_path, where, nth, job):
    result, runner, box, reads = _run(repo, tmp_path, job, nth)

    assert box.reads >= nth, f"the run never read the diff {where}"
    assert not [d for d in reads.read if "fatal:" in d], (
        f"the reviewer was handed git's error text as the change ({where})")
    assert runner.forge.opened is None, f"a pull request was opened on a change unread {where}"
    assert result.state is JobState.ON_HOLD, result.note

    cause = (result.note or "").split("\n\n")[0]
    assert "128" in cause and "dubious ownership" in cause and REMEDY in cause, result.note
    assert "\n" not in cause, "the cause is one sentence"
    assert result.hold_cause == "environment", "no pass on the code makes git usable in the box"
    assert any("dubious ownership" in c for c in runner.tracker.comments), "the card says why"


def test_the_work_of_a_run_held_on_an_unread_diff_is_kept(repo, tmp_path):
    """The gates passed on a change this platform then could not read: the work is pushed and the
    resume continues it, as at every hold that follows an agent pass."""
    result, *_ = _run(repo, tmp_path, _ordinary, 1)

    assert result.resume_handle, "a Resume would have started from the base"
    pushed = spine.subprocess.run(
        ["git", "show", f"{result.branch}:feature.py"], cwd=tmp_path / "origin.git",
        capture_output=True, text=True)
    assert pushed.stdout == "VALUE = 42\n", pushed.stderr
    assert f"`{result.branch}`" in result.note and "fix the gate" not in result.note


def test_a_hold_on_the_second_read_keeps_what_the_run_had_spent_and_the_review_it_had(repo,
                                                                                      tmp_path):
    """The read after a review repair: two agent passes and a review were paid for, and the
    verdict is what the repair was made for. The holds of the repair loop carry both."""
    result, *_ = _run(repo, tmp_path, _review_repair, 2)

    assert result.review is not None and result.review.summary == "VALUE is wrong"
    assert result.total_cost_usd == pytest.approx(0.28), "0.01 written, 0.25 read, 0.02 repaired"
    assert [r.role for r in result.agent_runs] == ["executor", "review", "review_repair"]


def test_a_diff_git_answered_is_read_as_before(repo, tmp_path):
    result, runner, box, reads = _run(repo, tmp_path, _ordinary, 0)

    assert result.state is JobState.PR_OPEN and runner.forge.opened, result.note
    assert "+VALUE = 42" in reads.read[0]


def test_an_empty_diff_git_answered_is_a_pass_that_changed_nothing(repo, tmp_path):
    """Exit 0 and no text is an answer: the run ends as one that changed nothing, not on a hold
    that tells a person to repair git."""
    result, *_ = _run(repo, tmp_path, _ordinary, 1, (0, ""))

    assert result.state is JobState.NEEDS_REFINEMENT, result.note
    assert REMEDY not in (result.note or "")


def test_gits_words_are_never_announced_as_a_workflow_file(repo, tmp_path):
    """The listing of the workflow files a commit drops: a refusal is said, and names no file."""
    from beeverforge.adapters.sandbox.base import Workspace

    class _Refuses:
        def run(self, *, workspace, command, timeout):
            return REFUSED

    class _Keeps:
        events: list = []

        def emit(self, event):
            self.events.append(event)

    ticket = spine._sizing_ticket_id("#9")
    runner = spine._runner(repo, spine.FakeTracker(ticket), Manifest(), tmp_path,
                           sandbox=_Refuses(), events=_Keeps())
    runner._note_stripped_workflows(Workspace(path=repo, branch="b", base_branch="main"), ticket)

    assert not getattr(runner, "_stripped_workflows", None), "git's words became a file name"
    (said,) = [e.message for e in _Keeps.events if e.kind == "warning"]
    assert "could not be read" in said and "128" in said and REMEDY in said, said
