"""A job does not validate, repair, publish or call a builder for a pull request a person already
ended.

WHAT A DEPLOYMENT SAW. A person merged the pull request of a job that was bringing its branch onto
the new base. The job went on: it validated, repaired, pushed the branch of a merged pull request
again and started a builder pass on a conflict with the very change it had landed, holding its lane
and its card for over an hour. `_onto_the_current_base` never read the pull request's state.

Driven through the real `JobRunner._auto_merge`, the real worktree box and real git; only the forge
(its answer to "what state is this pull request in") and the builder are fakes.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import test_a_conflict_gets_a_builder_pass_before_anybody_is_called as bed

from beeverforge.contracts import JobState

# the bed's fixtures, by assignment: pytest finds them here, and no argument redefines an import
world = bed.world
git_bed = bed.git_bed
_a_git_that_knows_nobody = bed._a_git_that_knows_nobody
Builder, THE_BASES, mends_the_gate = bed.Builder, bed.THE_BASES, bed.mends_the_gate
the_job, _branch_tip = bed.the_job, bed._branch_tip


def _ended_when(runner, status: str, *, after_validations: int = 0, tmp_path: Path | None = None):
    """The pull request reads `open` until the project's gate has run `after_validations` times
    (counted in a file the gate appends to), then `status`; `status` at once when it is 0."""
    forge = runner.forge
    counted = (tmp_path / "validations") if tmp_path else None
    forge.reads = 0

    def pr_status(*, pr: str) -> str:
        forge.reads += 1
        if counted is None or after_validations == 0:
            return status
        ran = len(counted.read_text().splitlines()) if counted.exists() else 0
        return status if ran >= after_validations else "open"

    forge.pr_status = pr_status


def _counting(tmp_path: Path) -> dict:
    return {"test": f"echo x >> {tmp_path}/validations"}


def _the_card_goes_to(result) -> JobState:
    """The last state the job hands back for its card: the worker applies it through the card's
    door, and a job that ended (`DONE`, `SKIPPED`) holds its lane no longer."""
    return result.handed_back[-1].state


# ── 1. merged by a person: no conflict pass, no repair pass ────────────────────────────────────

def test_a_pull_request_merged_by_a_person_gets_no_conflict_pass(tmp_path, world):
    builder = Builder([])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=builder)
    _ended_when(runner, "merged")

    result = runner.run("#41")

    assert builder.briefs == [], "a builder was called to resolve a conflict with a merged change"
    assert result.state is JobState.DONE, result.note
    assert _the_card_goes_to(result) is JobState.DONE, "the card is not handed back as done"
    assert "merged" in result.note
    assert len(box.pushed_tips) == 1, "the branch was pushed after the merge"


def test_a_pull_request_merged_by_a_person_while_the_checks_run_gets_no_repair_pass(
        tmp_path, world):
    builder = Builder([mends_the_gate])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"poison.txt": "BAD\n"}, builder=builder,
        validate={"test": f"echo x >> {tmp_path}/validations; ! test -f poison.txt"})
    _ended_when(runner, "merged", after_validations=2, tmp_path=tmp_path)

    result = runner.run("#41")

    assert builder.briefs == [], "a repair pass was made for a merged pull request"
    assert result.state is JobState.DONE, result.note
    assert _the_card_goes_to(result) is JobState.DONE, "the card is not handed back as done"
    assert len(box.pushed_tips) == 1


@pytest.mark.parametrize("follows", [
    {"post_merge_deploy": {"workflow": "deploy.yml"}},
    {"environments": {"staging": {"health_url": "https://staging.example/health"}}},
], ids=["deploy", "environments"])
def test_where_a_deploy_follows_the_job_ends_as_merged_and_not_as_done(tmp_path, world, follows):
    """The workflow watches the deploy, or promotes, from MERGED: a card settled as done here would
    be done before its change was delivered."""
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=Builder([]), **follows)
    _ended_when(runner, "merged")

    result = runner.run("#41")

    assert result.state is JobState.MERGED, result.note
    assert _the_card_goes_to(result) is JobState.MERGED, "the card is done before its deploy"
    assert len(box.pushed_tips) == 1


def test_the_note_does_not_say_who_merged_it(tmp_path, world):
    """An automatic merge the factory armed earlier may have landed: the forge's one word does not
    say whose merge it was, so the note does not either."""
    runner, *_ = the_job(tmp_path, world, base_files={"shared.py": THE_BASES}, builder=Builder([]))
    _ended_when(runner, "merged")

    note = runner.run("#41").note

    assert "was merged while the job worked on it" in note and "somebody" not in note, note


# ── 2. merged while the checks run: nothing is pushed ─────────────────────────────────────────

def test_a_pull_request_merged_while_the_checks_run_gets_nothing_pushed(tmp_path, world):
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": "ALPHA = 1\nBETA = 2\nGAMMA = 30\n"},
        builder=Builder([]), validate=_counting(tmp_path))
    _ended_when(runner, "merged", after_validations=2, tmp_path=tmp_path)

    result = runner.run("#41")

    assert result.state is JobState.DONE, result.note
    assert _the_card_goes_to(result) is JobState.DONE, "the card is not handed back as done"
    assert len(box.pushed_tips) == 1, "the rebased branch was published under a merged pull request"
    assert _branch_tip(origin) == box.tip_before_the_merge


@pytest.mark.parametrize("status", ["merged", "closed"])
def test_a_conflict_settled_when_the_pull_request_ended_is_not_counted_as_a_persons(
        tmp_path, world, status):
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=Builder([bed.resolves]),
        validate=_counting(tmp_path))
    _ended_when(runner, status, after_validations=2, tmp_path=tmp_path)

    result = runner.run("#41")

    assert [met.ended for met in result.conflicts] == ["over"], result.note
    assert len(box.pushed_tips) == 1


# ── 3. closed without a merge ──────────────────────────────────────────────────────────────────

def test_a_pull_request_closed_without_a_merge_ends_the_job_skipped_with_its_own_reason(
        tmp_path, world):
    builder = Builder([])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=builder)
    _ended_when(runner, "closed")

    result = runner.run("#41")

    assert result.state is JobState.SKIPPED, result.note
    assert "closed without merging" in result.note
    assert result.stop is not None and result.stop.code == "closed-outside"
    assert builder.briefs == [] and len(box.pushed_tips) == 1


def test_a_pull_request_closed_while_the_checks_run_gets_no_repair_pass(tmp_path, world):
    builder = Builder([mends_the_gate])
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"poison.txt": "BAD\n"}, builder=builder,
        validate={"test": f"echo x >> {tmp_path}/validations; ! test -f poison.txt"})
    _ended_when(runner, "closed", after_validations=2, tmp_path=tmp_path)

    result = runner.run("#41")

    assert result.state is JobState.SKIPPED, result.note
    assert result.stop is not None and result.stop.code == "closed-outside"
    assert builder.briefs == [], "a repair pass was made for a closed pull request"
    assert len(box.pushed_tips) == 1 and _the_card_goes_to(result) is JobState.SKIPPED


def test_a_pull_request_closed_while_the_checks_run_gets_nothing_pushed(tmp_path, world):
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": "ALPHA = 1\nBETA = 2\nGAMMA = 30\n"},
        builder=Builder([]), validate=_counting(tmp_path))
    _ended_when(runner, "closed", after_validations=2, tmp_path=tmp_path)

    result = runner.run("#41")

    assert result.state is JobState.SKIPPED, result.note
    assert result.stop is not None and result.stop.code == "closed-outside"
    assert len(box.pushed_tips) == 1, "the rebased branch was published under a closed pull request"
    assert _branch_tip(origin) == box.tip_before_the_merge


# ── 4. the forge does not answer ───────────────────────────────────────────────────────────────

def test_a_forge_that_does_not_answer_leaves_the_job_going_on_as_it_did(tmp_path, world):
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": "ALPHA = 1\nBETA = 2\nGAMMA = 30\n"},
        builder=Builder([]))

    def unreadable(*, pr: str) -> str:
        raise RuntimeError("the forge is down")

    forge.pr_status = unreadable

    result = runner.run("#41")

    assert result.state in (JobState.PR_OPEN, JobState.MERGED, JobState.DONE), result.note
    assert len(box.pushed_tips) == 2, "the rebased branch was not published"
    assert _branch_tip(origin) == box.pushed_tips[-1]


@pytest.mark.parametrize("answer", ["", "unreadable", "weird"])
def test_an_answer_that_is_neither_merged_nor_closed_is_not_an_ending(tmp_path, world, answer):
    runner, box, forge, tracker, origin = the_job(
        tmp_path, world, base_files={"shared.py": "ALPHA = 1\nBETA = 2\nGAMMA = 30\n"},
        builder=Builder([]))
    forge.pr_status = lambda *, pr: answer

    result = runner.run("#41")

    assert result.state is not JobState.SKIPPED and len(box.pushed_tips) == 2, result.note
