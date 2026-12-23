"""A job parked because the gates failed after its pull request was rebased is resumed by running
those gates again (#574).

Seen twice on a deployment: the base moved, the rebased change failed its gates and the job parked.
`resume` found the pull request open and went to wait for a person's merge without running a gate,
so from there `resume` said "not parked" and `merge` landed a change whose last gates were red.

Git, the worktree and the gates are real. Only the forge, the tracker and the two models are faked.
"""

from __future__ import annotations

import subprocess
import sys

import pytest
import test_walking_skeleton as spine

from beeverforge.contracts import AcceptanceCriterion, JobState, Manifest, RunResult, Ticket
from beeverforge.techlead.classify import CODE, PROJECT, classify

repo = spine.repo

BRANCH, PR = "beeverforge/9", "https://forge/pr/1"
#: green on the branch, and red on the base as it is after `_the_base_moves` until the marker goes
GATE = (f"{sys.executable} -c \"import os,sys; print('the base broke it'); "
        "sys.exit(os.path.exists('broken'))\"")


def _git(cwd, *args) -> str:
    return subprocess.run(["git", "-c", "user.name=p", "-c", "user.email=p@p.dev", *args], cwd=cwd,
                          text=True, capture_output=True, check=True).stdout.strip()


class _Forge(spine.FakeForge):
    """One pull request, open once it was opened, as the forge would list it."""

    def pr_for_head(self, branch: str) -> str:
        return PR if getattr(self, "opened", None) else ""

    status = "open"

    def pr_status(self, *, pr: str) -> str:
        return self.status


class _Agent(spine.FakeAgent):
    passes = 0
    repairs = 0

    def execute(self, **asked):
        self.passes += 1
        return super().execute(**asked)

    def repair(self, **asked):
        self.repairs += 1
        return super().repair(**asked).model_copy(update={"cost_usd": 0.02})


class _Reviewer(spine.FakeReviewer):
    reviews = 0

    def review(self, **read):
        self.reviews += 1
        return super().review(**read)


class _Job:
    def __init__(self, repo, tmp_path, *, repair_max_attempts: int = 0,
                 merge_policy: str = "auto", max_cost_usd: float | None = None) -> None:
        self.repo, self.origin = repo, tmp_path / "origin.git"
        self.gates = tmp_path / "gate-runs"
        self.forge, self.agent, self.reviewer = _Forge(), _Agent(), _Reviewer()
        self.merge_policy, self.max_cost_usd = merge_policy, max_cost_usd
        self.tracker = spine.FakeTracker(Ticket(
            id="#9", title="feature", objective="add a feature", repo="o/app",
            acceptance_criteria=[AcceptanceCriterion(text="the feature exists")]))
        self.make = lambda: spine._runner(
            repo, self.tracker,
            Manifest(validate={"test": spine.of_the_card(f"echo ran >> {self.gates}; {GATE}"),
                               "security": "true"},
                     merge_policy=self.merge_policy, review_mode="advisory",
                     repair_max_attempts=repair_max_attempts, max_cost_usd=self.max_cost_usd),
            tmp_path, agent=self.agent, reviewer=self.reviewer, forge=self.forge)

    def ran(self) -> int:
        return len(self.gates.read_text().splitlines()) if self.gates.exists() else 0

    def resume(self, parked: RunResult) -> RunResult:
        from beeverforge.runtime.temporal.workflow import _the_handle_a_park_resumes_with

        parked = RunResult.model_validate_json(parked.model_dump_json())
        return self.make().run(
            "#9", resume_handle=_the_handle_a_park_resumes_with(parked), finished=parked.finished)

    def base(self, **files: str | None) -> None:
        """Commit on the forge's base: a name with None is deleted."""
        for name, text in files.items():
            path = self.repo / name
            path.unlink() if text is None else path.write_text(text)
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "somebody else's")
        _git(self.repo, "push", "-q", "origin", "HEAD:main")


def _parked(repo, tmp_path) -> tuple[_Job, RunResult]:
    """A job whose base moved between its gates and its merge, and broke them."""
    job = _Job(repo, tmp_path)
    opens = job.forge.open_pr

    def the_base_moves_meanwhile(**asked):
        job.base(broken="x")
        return opens(**asked)

    job.forge.open_pr = the_base_moves_meanwhile
    parked = job.make().run("#9")
    assert parked.state is JobState.ON_HOLD and "validations then failed" in parked.note
    assert "`test` exited 1" in parked.note and "the base broke it" in parked.note, parked.note
    assert job.forge.merge_calls == 0
    return job, parked


def test_the_workflow_resumes_a_park_written_before_finished_was_recorded_by_running_its_gates():
    """The workflow marks the resume of that old park only: a paused attempt and an ordinary hold
    keep their own session handle."""
    from beeverforge.contracts.run import OLD_RED_REBASE_PARK
    from beeverforge.runtime.temporal.workflow import _the_handle_a_park_resumes_with

    old = RunResult(ticket_id="#9", state=JobState.ON_HOLD, pr_url=PR,
                    note=f"PR {PR} rebased onto main but validations then failed — needs a human")
    paused = RunResult(ticket_id="#9", state=JobState.PAUSED, pr_url=PR, note="rate limited")
    held = RunResult(ticket_id="#9", state=JobState.ON_HOLD, pr_url=PR, note="could not merge",
                     resume_handle="session-1")

    assert _the_handle_a_park_resumes_with(old) == OLD_RED_REBASE_PARK
    assert _the_handle_a_park_resumes_with(paused) is None
    assert _the_handle_a_park_resumes_with(held) == "session-1"


def test_a_park_written_before_finished_was_recorded_runs_its_gates_and_merges_by_a_person(
        repo, tmp_path):
    """A park from before this release carries its pull request and no reviewed head: its resume
    treats the branch as changed since, runs the gates again, and leaves the merge to a person."""
    job, parked = _parked(repo, tmp_path)
    old = parked.model_copy(update={"finished": None})
    job.base(broken=None)
    before = job.ran()

    done = job.resume(old)

    assert job.ran() == before + 1, "the resume ran no gate"
    assert done.state is JobState.PR_OPEN and done.pr_url == PR, done.note
    assert not done.auto_merge and job.forge.merge_calls == 0
    assert (job.agent.passes, job.reviewer.reviews) == (1, 1), "the card was paid for twice"


def test_a_park_written_before_finished_was_recorded_parks_again_when_its_gate_is_red(
        repo, tmp_path):
    """A park from before this release names the failing check again when its branch is red."""
    job, parked = _parked(repo, tmp_path)
    old = parked.model_copy(update={"finished": None})
    _somebody_pushes(job, tmp_path, broken="y")
    before = job.ran()

    again = job.resume(old)

    assert job.ran() == before + 1, "the resume ran no gate"
    assert again.state is JobState.ON_HOLD and again.pr_url == PR, again.note
    assert [v.name for v in again.validations if not v.passed] == ["test"]
    assert "`test`" in again.note.splitlines()[0], again.note
    assert job.forge.merge_calls == 0 and again.finished is not None


def test_a_push_on_a_park_written_before_finished_was_recorded_is_left_to_a_person(repo, tmp_path):
    """What somebody pushed on an old park is validated as it stands and never merged by itself."""
    job, parked = _parked(repo, tmp_path)
    old = parked.model_copy(update={"finished": None})
    _somebody_pushes(job, tmp_path, fix="1")
    job.base(broken=None)
    before = job.ran()

    done = job.resume(old)

    assert job.ran() == before + 1, "the resume ran no gate"
    assert done.state is JobState.PR_OPEN and done.pr_url == PR and not done.auto_merge
    assert job.forge.merge_calls == 0
    assert (job.agent.passes, job.reviewer.reviews) == (1, 1), "the card was paid for twice"


def test_a_resume_runs_the_gates_again_and_merges_once_they_are_green(repo, tmp_path):
    job, parked = _parked(repo, tmp_path)
    job.base(broken=None)
    before = job.ran()

    done = job.resume(parked)

    assert job.ran() == before + 1, "the resume ran no gate"
    assert done.state is JobState.DONE and job.forge.merge_calls == 1, done.note
    assert (job.agent.passes, job.reviewer.reviews) == (1, 1), "the card was paid for twice"


def test_a_resume_that_finds_them_red_again_parks_again_and_merges_nothing(repo, tmp_path):
    job, parked = _parked(repo, tmp_path)

    again = job.resume(parked)

    assert again.state is JobState.ON_HOLD and again.pr_url == PR, again.note
    assert [v.name for v in again.validations if not v.passed] == ["test"]
    assert job.forge.merge_calls == 0 and again.finished is not None


def test_a_resume_that_repairs_again_keeps_the_repair_it_already_paid_for(repo, tmp_path):
    """Each resume runs the gates again; the repair bound is the job's, spent across them, each
    attempt reports only its own spend, and the ticket's total stays on the finished change."""
    job = _Job(repo, tmp_path, repair_max_attempts=2)
    opens = job.forge.open_pr

    def the_base_moves_meanwhile(**asked):
        job.base(broken="x")
        return opens(**asked)

    job.forge.open_pr = the_base_moves_meanwhile
    first = job.make().run("#9")
    assert first.state is JobState.ON_HOLD and job.agent.repairs == 1
    assert first.total_cost_usd == pytest.approx(0.03)
    assert first.finished.spent_usd == pytest.approx(0.03)
    assert first.finished.result.repair_attempts == 1
    assert [m.role for m in first.finished.result.agent_runs] == ["executor", "repair"]

    second = job.resume(first)
    assert second.state is JobState.ON_HOLD and job.agent.repairs == 2
    assert second.total_cost_usd == pytest.approx(0.02), "the first attempt's row was recorded again"
    assert [m.role for m in second.agent_runs] == ["repair"]
    assert second.finished.spent_usd == pytest.approx(0.05)
    assert second.finished.result.repair_attempts == 2
    assert [m.role for m in second.finished.result.agent_runs] == ["repair"]

    third = job.resume(second)
    assert third.state is JobState.ON_HOLD
    assert job.agent.repairs == 2, "the repair bound was spent a third time on the resume"
    assert third.total_cost_usd is None and third.agent_runs == []
    assert third.finished.spent_usd == pytest.approx(0.05)
    assert third.finished.result.repair_attempts == 2


def test_the_merge_policy_of_now_decides_again_on_a_resume(repo, tmp_path):
    """A project that switched to a person's merge while the job was parked is obeyed."""
    job, parked = _parked(repo, tmp_path)
    job.base(broken=None)
    job.merge_policy = "human"
    before = job.ran()

    done = job.resume(parked)

    assert job.ran() == before + 1, "the resume ran no gate"
    assert job.forge.merge_calls == 0, "the resume merged under a person's merge policy"
    assert done.state is JobState.PR_OPEN and done.pr_url == PR and not done.auto_merge
    assert done.finished is None
    assert (job.agent.passes, job.reviewer.reviews) == (1, 1), "the card was paid for twice"


def test_the_cost_ceiling_counts_what_the_earlier_attempt_spent(repo, tmp_path):
    """A resume cannot buy another repair once the ticket it continues is over its ceiling."""
    job = _Job(repo, tmp_path, repair_max_attempts=2, max_cost_usd=0.015)
    opens = job.forge.open_pr

    def the_base_moves_meanwhile(**asked):
        job.base(broken="x")
        return opens(**asked)

    job.forge.open_pr = the_base_moves_meanwhile
    first = job.make().run("#9")
    assert first.state is JobState.ON_HOLD and job.agent.repairs == 1
    assert first.finished.spent_usd == pytest.approx(0.03)

    again = job.resume(first)

    assert again.state is JobState.ON_HOLD and job.agent.repairs == 1
    assert "cost ceiling reached" in again.note, again.note
    assert again.finished.spent_usd == pytest.approx(0.03)


def _somebody_pushes(job, tmp_path, **files: str) -> None:
    """Commits on the pull request's branch, from a checkout of their own."""
    theirs = tmp_path / "theirs"
    _git(tmp_path, "clone", "-q", "-b", BRANCH, str(job.origin), str(theirs))
    for name, text in files.items():
        (theirs / name).write_text(text)
    _git(theirs, "add", "-A")
    _git(theirs, "commit", "-q", "-m", "a person's")
    _git(theirs, "push", "-q", "origin", BRANCH)


def test_a_fix_somebody_pushed_is_validated_and_its_merge_is_a_person_s(repo, tmp_path):
    """No review has read it, so green gates do not land it by themselves."""
    job, parked = _parked(repo, tmp_path)
    _somebody_pushes(job, tmp_path, fix="1")
    before = job.ran()

    done = job.resume(parked)

    assert job.ran() == before + 1 and job.forge.merge_calls == 0
    assert done.state is JobState.PR_OPEN and done.pr_url == PR and not done.auto_merge
    assert done.finished is None and (job.agent.passes, job.reviewer.reviews) == (1, 1)


def test_what_somebody_pushed_and_is_still_red_parks_again_naming_the_gate(repo, tmp_path):
    job, parked = _parked(repo, tmp_path)
    _somebody_pushes(job, tmp_path, broken="y")

    again = job.resume(parked)

    assert again.state is JobState.ON_HOLD and again.pr_url == PR and job.forge.merge_calls == 0
    assert "`test`" in again.note.splitlines()[0] and "the base broke it" in again.note
    assert again.finished is not None, "the next resume would run no gate"


@pytest.mark.parametrize(("gate", "said", "cause"), [
    (f"{GATE} || {{ echo '503 Service Unavailable'; exit 1; }}", "503 Service Unavailable", CODE),
    ("no-such-tool", "a gate could not run", PROJECT),
    # what `dash` says of a missing command, which names no rule of `classify`, on any machine
    ("echo 'sh: 1: tool: not found'; exit 127", "a gate could not run", PROJECT),
], ids=["a gate that prints an outage", "a gate that could not run",
        "a shell that says only `not found`"])
def test_that_park_says_what_it_is_whatever_the_gate_printed(repo, tmp_path, monkeypatch, gate,
                                                             said, cause):
    """Read as a service that did not answer, the job tried it again with nobody called."""
    job, parked = _parked(repo, tmp_path)
    _somebody_pushes(job, tmp_path, broken="y")
    monkeypatch.setattr(sys.modules[__name__], "GATE", gate)

    again = job.resume(parked)

    assert again.state is JobState.ON_HOLD and said in again.note, again.note
    assert "`test`" in again.note.splitlines()[0], again.note
    assert classify(again.note, state=again.state.value, cause=again.hold_cause).cause == cause
    assert again.finished is not None, "the next resume would run no gate"


def test_a_secret_the_gate_printed_does_not_reach_that_park(repo, tmp_path, monkeypatch):
    """The value of a variable the box hands its commands, which no shape gives away (#11)."""
    job, parked = _parked(repo, tmp_path)
    _somebody_pushes(job, tmp_path, broken="y")
    monkeypatch.setattr(spine.JobRunner, "_in_the_gates_reach", lambda self: ("the base broke",))

    again = job.resume(parked)

    assert "exited 1" in again.note and "the base broke" not in again.note
    assert not [c for c in job.tracker.comments[-1:] if "the base broke" in c]


def test_a_pull_request_closed_since_is_not_gone_back_to(repo, tmp_path):
    """Its work was discarded: the job starts over, as it did."""
    job, parked = _parked(repo, tmp_path)
    job.base(broken=None)
    job.forge.status = "closed"

    job.resume(parked)

    assert job.agent.passes == 2, "a discarded pull request was taken up again"


def test_a_stop_before_the_merge_for_anything_else_is_as_it_was(repo, tmp_path):
    """A merge the forge refused has green gates: nothing is left to run again."""
    job = _Job(repo, tmp_path)
    job.forge._merge_fails = 1
    held = job.make().run("#9")
    assert held.state is JobState.ON_HOLD and "could not be merged" in held.note
    assert held.finished is None


def test_a_conflict_at_the_resume_is_as_it_was_and_not_a_red_gate_park(repo, tmp_path):
    """The gates the carried change was parked on are not this conflict's: the next resume must
    try the merge as before, not run the gates again."""
    job, parked = _parked(repo, tmp_path)
    job.base(**{"feature.py": "VALUE = 0\n"})

    again = job.resume(parked)

    assert again.state is JobState.ON_HOLD and again.pr_url == PR
    assert "conflicts with main and cannot be auto-rebased" in again.note, again.note
    assert again.finished is None, "the conflict hold carried the red gates from before it"
    assert not [v for v in again.validations if not v.passed]
    assert job.forge.merge_calls == 0
