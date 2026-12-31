"""The end of a run looks the test named for each criterion up in the project's declared list.

It does so whether or not the tests were counted at the start: the count of tests that disappeared
needs a baseline, the lookup of a name does not. A declared list that cannot be read at the head
proves nothing, and the merge is a person's.

The real runner on a real git repository and the worktree box; the forge, the tracker, the builder
and the reviewer are doubles. The declared list never lists the named test unless a test says so.
"""

from __future__ import annotations

import subprocess

import pytest
import test_a_merge_held_by_what_the_factory_computed_is_decided_again as beds

from beeverforge.contracts import AgentRunResult, JobState
from beeverforge.observability.events import InMemoryEventSink
from beeverforge.orchestrator.merge_policy import hold_of, plan_of
from beeverforge.review.plan import NAMED_NOT_RUN, TESTS_UNREAD
from tests import the_git_bed

git_bed = the_git_bed.git_bed

BRANCH = "beeverforge/12"


@pytest.fixture(params=sorted(beds.SHAPES))
def project(request, tmp_path, git_bed):  # noqa: F811 — the fixture's name
    return beds.Project(beds.SHAPES[request.param], tmp_path, git_bed)


class PausesFirst(beds.Builder):
    """Writes the whole change, then stops on a usage limit: once."""

    def __init__(self, shape) -> None:
        super().__init__(shape)
        self.passes = 0

    def execute(self, *, sandbox, workspace, context):
        self.passes += 1
        done = self._write(workspace)
        if self.passes == 1:
            return AgentRunResult(ok=False, pause_reason="rate_limit", retry_at="16:00",
                                  resume_handle="s-1", cost_usd=0.0)
        return done


class Corrects(beds.Builder):
    """A correction pass: changes one more file and hands the same name."""

    def repair(self, *, sandbox, workspace, context, failure_log):
        done = self._write(workspace)
        (workspace.path / "NOTES.md").write_text("corrected\n")
        return done


class NamesLater(beds.Builder):
    """Writes the change and names no test; the proof repair names it and changes nothing."""

    def execute(self, *, sandbox, workspace, context):
        self._write(workspace)
        return AgentRunResult(ok=True, summary="done", cost_usd=0.0)


class PausesThenNamesLater(NamesLater):
    """The same, after a first pass that stopped on a usage limit."""

    def __init__(self, shape) -> None:
        super().__init__(shape)
        self.passes = 0

    def execute(self, **given):
        done = super().execute(**given)
        self.passes += 1
        if self.passes == 1:
            return AgentRunResult(ok=False, pause_reason="rate_limit", retry_at="16:00",
                                  resume_handle="s-1", cost_usd=0.0)
        return done


class MendsTheSetup(beds.Builder):
    """Its first pass on a workspace that cannot be prepared mends it, and touches a test."""

    def repair(self, *, sandbox, workspace, context, failure_log):
        if not (workspace.path / "ready.txt").exists():
            (workspace.path / "ready.txt").write_text("ready\n")
            other = next(p for p in self.shape.before if "other" in p)
            (workspace.path / other).write_text(self.shape.before[other] + "\n")
            return AgentRunResult(ok=True, summary="mended", cost_usd=0.0)
        return self._write(workspace)


def _job(project, builder=None, **given):
    """One attempt of the card's job, as `(runner, result)`."""
    runner = project.runner()
    runner.events = InMemoryEventSink()
    if builder is not None:
        runner.agent = builder
    runner.forge.pr_for_head = lambda head, repo="": ""
    return runner, runner.run("#12", names_tests=True, **given)


def _resumed(project, builder):
    """The second attempt of a job whose first one paused after writing the change."""
    _, paused = _job(project, builder)
    assert paused.state is JobState.PAUSED and paused.resume_handle == "s-1"
    project.ran.clear()
    return _job(project, builder, resume_handle=paused.resume_handle)


def _runs_of_the_list(project) -> int:
    return project.ran.count(project.inventory)


def _seen(project, result) -> tuple:
    held = hold_of(project.manifest(), result)
    return ([(n.test, n.found, n.collected) for n in result.named_tests or []],
            plan_of(result).not_proven, result.auto_merge, held.kind if held else None)


def _held_as_not_run(project) -> tuple:
    return ([(project.shape.named, True, False)], ((0, NAMED_NOT_RUN),), False, "not-proven")


def _warned_of_the_list(runner) -> int:
    """How many times the card was told that the project's list of its tests could not be read."""
    return sum(1 for e in runner.events.events
               if e.kind == "warning" and "list of its tests could not be read" in e.message)


def _held_as_unread(project) -> tuple:
    return ([(project.shape.named, None, None)], ((0, TESTS_UNREAD),), False, "not-proven")


def test_a_first_run_on_a_clean_base_holds_a_named_test_the_list_does_not_list(project):
    runner, result = _job(project)

    assert result.state is JobState.PR_OPEN and not runner.forge.merged
    assert _runs_of_the_list(project) == 2, "once for the baseline, once at the end"
    assert _seen(project, result) == _held_as_not_run(project)


def test_a_resumed_attempt_reads_the_list_at_the_end_and_holds_as_a_clean_one_does(project):
    builder = PausesFirst(project.shape)

    runner, result = _resumed(project, builder)

    assert builder.passes == 2 and result.state is JobState.PR_OPEN and not runner.forge.merged
    assert _runs_of_the_list(project) == 1, "no baseline, one reading at the end"
    assert (result.test_census_before, result.test_census_after) == (None, None)
    assert _seen(project, result) == _held_as_not_run(project)


def test_a_resumed_attempt_whose_list_names_the_test_merges_by_itself(project):
    project.inventory = project.shape.full_list

    runner, result = _resumed(project, PausesFirst(project.shape))

    assert result.state is JobState.DONE and runner.forge.merged
    assert _runs_of_the_list(project) == 1
    assert [n.collected for n in result.named_tests] == [True]


def test_a_list_that_fails_on_the_base_is_read_at_the_end_and_holds_the_merge(project):
    named_file = project.shape.named.split("::")[0]
    project.inventory = f"test -f {named_file} && {project.shape.short_list}"

    runner, result = _job(project)

    assert result.state is JobState.PR_OPEN and not runner.forge.merged
    assert _runs_of_the_list(project) == 2, "the baseline, which failed, and the end"
    assert (result.test_census_before, result.test_census_after) == (None, None)
    assert _seen(project, result) == _held_as_not_run(project)
    assert _warned_of_the_list(runner) == 0, "a list that was read is no warning"


def test_an_unreadable_list_with_no_count_from_the_start_leaves_the_merge_to_a_person(project):
    project.inventory = "false"

    runner, result = _job(project)

    assert result.state is JobState.PR_OPEN and not runner.forge.merged
    assert _runs_of_the_list(project) == 2
    assert (result.test_census_before, result.test_census_after) == (None, None), \
        "no count is made up for a run that never had one"
    assert _seen(project, result) == _held_as_unread(project)
    assert _warned_of_the_list(runner) == 1, "the card is told why, once"


def test_an_unreadable_list_after_a_count_from_the_start_leaves_the_merge_to_a_person(project):
    named_file = project.shape.named.split("::")[0]
    project.inventory = f"test ! -f {named_file} && {project.shape.short_list}"

    runner, result = _job(project)

    assert result.state is JobState.PR_OPEN and not runner.forge.merged
    assert _runs_of_the_list(project) == 2
    assert result.test_census_before == 1 and result.test_census_after is None
    # the count that could not be taken holds too; the criterion's proof is what is named first
    assert _seen(project, result) == _held_as_unread(project)
    assert _warned_of_the_list(runner) == 1, "the card is told why, once"


def test_a_run_from_a_persons_commits_reads_the_list_and_holds_the_merge(project, tmp_path):
    clone = tmp_path / "persons-clone"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(clone)], check=True,
                   capture_output=True)
    (clone / "by-hand.txt").write_text("by hand\n")
    for args in (("checkout", "-q", "-b", BRANCH), ("add", "-A"),
                 ("-c", "user.name=a person", "-c", "user.email=a.person@example.org",
                  "commit", "-qm", "by hand"),
                 ("push", "-q", "origin", BRANCH)):
        subprocess.run(["git", "-C", str(clone), *args], check=True, capture_output=True)

    runner, result = _job(project)

    assert result.state is JobState.PR_OPEN and not runner.forge.merged
    assert _runs_of_the_list(project) == 1, "their commits are not the base: nothing is counted"
    assert result.test_census_before is None
    assert _seen(project, result) == _held_as_not_run(project)


def test_a_mend_of_the_setup_that_touched_a_test_still_has_the_list_read(project):
    project.setup = ["test -f ready.txt"]

    runner, result = _job(project, MendsTheSetup(project.shape))

    assert result.state is JobState.PR_OPEN and not runner.forge.merged
    assert project.ran.count("test -f ready.txt") == 2, "the setup failed, was mended and ran"
    assert _runs_of_the_list(project) == 1
    assert result.test_census_before is None
    assert _seen(project, result) == _held_as_not_run(project)


def test_a_name_the_proof_repair_hands_over_is_looked_up_in_the_list_already_read(project):
    runner, result = _job(project, NamesLater(project.shape))

    assert result.state is JobState.PR_OPEN and not runner.forge.merged
    assert [p.kind for p in result.agent_passes] == ["proof repair"]
    assert _runs_of_the_list(project) == 2, "not read again for the same head"
    assert _seen(project, result) == _held_as_not_run(project)


@pytest.mark.parametrize("readable", [True, False])
def test_a_name_handed_over_late_in_a_run_with_no_count_has_the_list_read_then(project, readable):
    if not readable:
        project.inventory = "false"

    runner, result = _resumed(project, PausesThenNamesLater(project.shape))

    assert result.state is JobState.PR_OPEN and not runner.forge.merged
    assert [p.kind for p in result.agent_passes] == ["proof repair"]
    assert _runs_of_the_list(project) == 1
    expected = _held_as_not_run if readable else _held_as_unread
    assert _seen(project, result) == expected(project)


def test_a_project_that_declares_no_list_runs_no_command_for_one(project):
    project.inventory = ""

    runner, result = _resumed(project, PausesFirst(project.shape))

    assert result.state is JobState.DONE and runner.forge.merged
    assert [(n.found, n.collected) for n in result.named_tests] == [(True, None)]
    assert (result.test_census_before, result.test_census_after) == (None, None)
    gates = set(project.shape.gates.values())
    assert [c for c in project.ran if c not in gates and "git" not in c] == []


def test_a_correction_pass_reads_no_list_arms_no_merge_and_the_next_reading_does(project):
    _, first = _job(project)
    project.ran.clear()
    runner = project.runner()
    runner.agent = Corrects(project.shape)

    corrected = runner.repair_ci("#12", "say it in the notes too", pr_url=beds.PR, human=True)

    assert corrected.state is JobState.PR_OPEN and corrected.code_changed is True
    # counted before and after the pass, to see whether it deleted tests; no name is looked up
    assert _runs_of_the_list(project) == 2
    assert [(n.test, n.found, n.collected) for n in corrected.named_tests] == [
        (project.shape.named, None, None)]
    assert corrected.auto_merge is False and corrected.held_by is None

    project.ran.clear()
    again = project.runner().review_pr(
        "#12", pr_url=beds.PR, decided_from=first.model_dump(mode="json"))

    assert _runs_of_the_list(project) == 1
    assert [(n.test, n.found, n.collected) for n in again.named_tests] == [
        (project.shape.named, True, False)]
    assert again.auto_merge is False
