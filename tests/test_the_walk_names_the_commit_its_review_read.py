"""With `merge_policy: auto` and a base that requires a build, the walk that opens the pull
request arms nothing and hands its job the commit the review read.

WHY THE WALK NAMES IT. The forge refuses to merge any commit but the one it is told, so what matters
is that the one it is told is the one that was read: named from the checkout BEFORE the reviewer
runs, because the reviewer shares that checkout and anything written there afterwards was read by
nobody. A clean rebase carries the name to the commit it made, and only when the branch still stood
where the review read it.

Pinned on the real `JobRunner`, the real worktree box and real git (the harness of
`test_a_conflict_gets_a_builder_pass_before_anybody_is_called`). Where it cannot be done (no required build, an unwatched run), the calls are
pinned by `test_a_card_no_pass_touched_asks_the_forge_and_the_box_what_it_always_did`.
"""

from __future__ import annotations

import pytest

from beeverforge.contracts import JobState, ReviewResult
from beeverforge.contracts.run import A_PASS_AT_THE_MERGE, THE_PULL_REQUEST_WAS_ALREADY_OPEN
from tests import test_a_conflict_gets_a_builder_pass_before_anybody_is_called as at_the_merge
from tests import test_walking_skeleton as skeleton
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    _a_git_that_knows_nobody,
    _git,
    git_bed,
    world,
)

STILL, MOVES = {}, {"other.py": "OTHER = 1\n"}


class Reviewer(skeleton.FakeReviewer):
    """Reads, and notes the commit the checkout stood at when it was called; `writes` commits
    something of its own there, as an agent that shares the checkout could."""

    def __init__(self, *, writes: bool = False) -> None:
        self.writes, self.read_at = writes, []

    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        self.read_at.append(_git("rev-parse", "HEAD", cwd=workspace.path))
        if self.writes:
            (workspace.path / "by_the_reviewer.py").write_text("X = 1\n")
            _git("add", "-A", cwd=workspace.path)
            _git("-c", "user.name=R", "-c", "user.email=r@example.invalid", "commit", "-qm",
                 "the reviewer wrote", cwd=workspace.path)
        return super().review(sandbox=sandbox, workspace=workspace, review_input=review_input)


def _job(tmp_path, world, *, base_files=None, reviewer=None, builder=None, takes=True,  # noqa: F811
         watched=True, **manifest):
    runner, box, forge, tracker, origin = at_the_merge.the_job(
        tmp_path, world, base_files=base_files or None,
        builder=builder or at_the_merge.Builder(), **manifest)
    runner.reviewer = reviewer
    runner.a_watch_follows = watched
    # what the forge says of the base: it names a commit, and requires a build when `takes`
    forge.complete_named = lambda **kw: None
    queue = [{"name": "Merge queue", "blocking": False, "kind": "queue", "remedy": ""}]
    forge.merge_gates = lambda base: (
        [{"name": "build", "blocking": True, "kind": "code"}, *(queue if takes == "queue" else [])]
        if takes else [])
    return runner, box, forge, tracker, origin


def test_the_walk_arms_nothing_and_hands_over_the_commit_the_review_read(tmp_path, world):  # noqa: F811
    reviewer = Reviewer()
    runner, box, forge, _, origin = _job(tmp_path, world, reviewer=reviewer)

    result = runner.run("#41")

    assert result.state is JobState.PR_OPEN and result.auto_merge is True, result.note
    assert forge.merge_calls == 0 and not forge.merged, "a merge was armed"
    assert result.read_commit == reviewer.read_at[-1] == at_the_merge._branch_tip(origin)


def test_a_clean_rebase_carries_the_name_to_the_commit_it_made(tmp_path, world):  # noqa: F811
    reviewer = Reviewer()
    runner, box, forge, _, origin = _job(tmp_path, world, base_files=MOVES, reviewer=reviewer)

    result = runner.run("#41")

    assert len(box.pushed_tips) == 2 and forge.merge_calls == 0
    assert result.read_commit == box.pushed_tips[1] == at_the_merge._branch_tip(origin)
    assert result.read_commit != reviewer.read_at[-1]


@pytest.mark.parametrize("base_files", [STILL, MOVES], ids=["base still", "base moved"])
def test_what_the_reviewer_wrote_is_never_named(tmp_path, world, base_files):  # noqa: F811
    """The branch on the forge holds it, and the commit named does not: the forge refuses."""
    reviewer = Reviewer(writes=True)
    runner, box, forge, _, origin = _job(tmp_path, world, base_files=base_files,
                                         reviewer=reviewer)

    result = runner.run("#41")

    assert result.read_commit == reviewer.read_at[-1]
    assert result.read_commit != at_the_merge._branch_tip(origin)


def test_with_no_review_it_is_the_commit_the_checks_passed_on(tmp_path, world):  # noqa: F811
    runner, box, forge, _, origin = _job(tmp_path, world, reviewer=None, review_mode="off")

    result = runner.run("#41")

    assert result.auto_merge is True and forge.merge_calls == 0
    assert result.read_commit == at_the_merge._branch_tip(origin)


@pytest.mark.parametrize("mode", ["advisory", "off"])
def test_the_pull_request_a_run_opens_says_which_commit_its_checks_ran_on(
        tmp_path, world, mode):  # noqa: F811
    """Read from what the forge was given, so the commit is known by the time the body is written."""
    runner, _, forge, _, origin = _job(
        tmp_path, world, reviewer=None if mode == "off" else Reviewer(), review_mode=mode)
    opened, real = [], forge.open_pr
    forge.open_pr = lambda **kw: opened.append(kw["body"]) or real(**kw)

    runner.run("#41")

    checked = at_the_merge._branch_tip(origin)
    assert len(opened) == 1
    assert opened[0].split("## Validations")[1].lstrip().startswith(
        f"Checks ran on commit `{checked[:10]}`"), opened[0]


def test_a_card_a_person_merges_is_as_it_always_was(tmp_path, world):  # noqa: F811
    reviewer = Reviewer()
    runner, _, forge, _, _ = _job(tmp_path, world, reviewer=reviewer)
    runner.manifest = runner.manifest.model_copy(update={"merge_policy": "human"})

    result = runner.run("#41")

    assert result.auto_merge is False and forge.merge_calls == 0
    assert result.read_commit is None


def test_the_pr_ready_announcement_names_what_holds_the_merge(tmp_path, world, monkeypatch):  # noqa: F811
    """ADR-0003 (2026-12-19): what is left to a person is named on the card. A protected file used
    to vanish from the PR-open announcement, which said only "A person completes it.\""""
    from beeverforge.contracts.run import MergeHold

    reviewer = Reviewer()
    runner, _, _, tracker, _ = _job(tmp_path, world, reviewer=reviewer)
    runner.manifest = runner.manifest.model_copy(update={"merge_policy": "human"})
    monkeypatch.setattr("beeverforge.orchestrator.machine.hold_of",
                        lambda *a, **k: MergeHold(kind="protected", what=["ci.yml"]))

    result = runner.run("#41")

    assert result.auto_merge is False
    said = [c for c in tracker.comments if "A person completes it" in c]
    assert said and "protected file" in said[0] and "ci.yml" in said[0], said


def test_a_pass_at_the_merge_is_a_persons_as_on_every_project(tmp_path, world):  # noqa: F811
    runner, _, forge, _, _ = _job(
        tmp_path, world, base_files={"shared.py": at_the_merge.THE_BASES}, reviewer=Reviewer(),
        builder=at_the_merge.Builder([at_the_merge.resolves]))

    result = runner.run("#41")

    assert result.auto_merge is False and result.pushed_after_review == A_PASS_AT_THE_MERGE
    assert forge.merge_calls == 0


@pytest.mark.parametrize("more", [{"takes": False}, {"watched": False}, {"takes": "queue"}],
                         ids=["no build required on the base", "no job behind the run",
                              "a merge queue"])
def test_the_branch_is_taken_where_the_commit_cannot_be(tmp_path, world, more):  # noqa: F811
    runner, _, forge, _, _ = _job(tmp_path, world, reviewer=Reviewer(), **more)

    result = runner.run("#41")

    assert forge.merge_calls == 1 and result.read_commit is None


def test_a_pull_request_found_already_open_names_no_commit(tmp_path, world):  # noqa: F811
    for takes, named in ((True, ""), (False, None)):
        runner, _, forge, _, _ = _job(tmp_path / str(takes), world, reviewer=Reviewer(),
                                      takes=takes)
        forge.pr_for_head = lambda head, **kw: "https://forge/pr/1"
        result = runner.run("#41")
        assert result.pushed_after_review == THE_PULL_REQUEST_WAS_ALREADY_OPEN
        assert result.read_commit == named


def test_every_reading_of_the_open_pull_request_names_the_commit_it_read(tmp_path, world):  # noqa: F811
    """On every project: the job it belongs to says whether its merge takes it (a result with no
    `read_commit` is a job that began as it was, and the workflow ignores the name)."""
    for takes in (True, False):
        runner, _, _, _, origin = _job(tmp_path / str(takes), world, reviewer=Reviewer(),
                                       takes=takes)
        runner.run("#41")
        again = Reviewer()
        runner.reviewer = again

        read = runner.review_pr("#41", pr_url="https://forge/pr/1")

        assert again.read_at == [at_the_merge._branch_tip(origin)]
        assert read.read_commit == again.read_at[0]
