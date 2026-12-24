"""A job stopped while opening its pull request is resumed at that step (#952).

Seen on a deployment: the change was committed, validated and approved, and the forge's rate limit
refused the pull request. The job was resumed, and the agent, the gates and the review all ran
again: the card was paid for twice.

Git and the worktree are real. Only the forge, the tracker and the two models are faked.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_walking_skeleton as spine

from beeverforge.adapters.rate_limit import RateLimited
from beeverforge.adapters.sandbox.base import DaemonTimedOut
from beeverforge.adapters.sandbox.stopping import JobStopped, Stop
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    RunResult,
    Ticket,
)
from beeverforge.contracts.run import FROM_THE_FORGE
from beeverforge.techlead.classify import TRANSIENT, unanswered

repo = spine.repo

BRANCH = "beeverforge/9"
PR = "https://forge/pr/1"
REFUSED = "gh pr create failed: GraphQL: API rate limit already exceeded"


class _Forge(spine.FakeForge):
    """Refuses the first `refuses` requests for a pull request, and the first review if told to."""

    def __init__(self, refuses: int = 1, *, review_fails: bool = False) -> None:
        super().__init__()
        self.refuses, self.review_fails, self.asked = refuses, review_fails, 0

    def open_pr(self, **asked) -> str:
        self.asked += 1
        if self.asked <= self.refuses:
            raise RateLimited(REFUSED, reset_at=0.0)
        return super().open_pr(**asked)

    def review_pr(self, **posted) -> None:
        if self.review_fails:
            raise RuntimeError("the review could not be posted")
        super().review_pr(**posted)


class _Agent(spine.FakeAgent):
    def __init__(self, **ends) -> None:
        self.passes, self.ends = 0, ends

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        self.passes += 1
        done = super().execute(sandbox=sandbox, workspace=workspace, context=context)
        return done.model_copy(update=self.ends)


class _Reviewer(spine.FakeReviewer):
    def __init__(self) -> None:
        self.reviews = 0

    def review(self, **read):
        self.reviews += 1
        return super().review(**read).model_copy(update={"cost_usd": 0.25})


class _Job:
    """One card's job on one forge: `run` is an attempt of it, on a worktree made again."""

    def __init__(self, repo, tmp_path, forge=None, agent=None, setup=(), **manifest) -> None:
        self.gate = tmp_path / "gate-runs"
        self.origin = tmp_path / "origin.git"
        self.forge, self.agent, self.reviewer = forge or _Forge(), agent or _Agent(), _Reviewer()
        self.tracker = spine.FakeTracker(Ticket(
            id="#9", title="feature", objective="add a feature", repo="o/app",
            acceptance_criteria=[AcceptanceCriterion(text="the feature exists")]))
        self.make = lambda: spine._runner(
            repo, self.tracker,
            Manifest(validate={"test": f"echo ran >> {self.gate}", "security": "true"},
                     setup=list(setup), **manifest),
            tmp_path, agent=self.agent, reviewer=self.reviewer, forge=self.forge)

    def run(self, **given) -> RunResult:
        return self.make().run("#9", **given)

    def resume(self, parked: RunResult, **given) -> RunResult:
        """What the workflow does with a park: its handle and what it left to open, both through
        the JSON they travel in."""
        parked = RunResult.model_validate_json(parked.model_dump_json())
        return self.run(resume_handle=parked.resume_handle, finished=parked.finished, **given)

    def work(self) -> tuple[int, int, int]:
        ran = len(self.gate.read_text().splitlines()) if self.gate.exists() else 0
        return self.agent.passes, ran, self.reviewer.reviews

    def tip(self) -> str:
        return subprocess.run(["git", "-C", str(self.origin), "rev-parse", BRANCH], text=True,
                              capture_output=True, check=True).stdout.strip()


def test_a_job_that_could_not_open_its_pull_request_resumes_there(repo, tmp_path):
    job = _Job(repo, tmp_path)
    parked = job.run()
    built, head = job.work(), job.tip()

    done = job.resume(parked)

    assert done.state is JobState.PR_OPEN and done.pr_url == PR
    assert built == (1, 1, 1) and job.work() == built, "the card was paid for twice"
    assert job.tip() == head, "the branch that was reviewed is not the one proposed"
    assert (done.note, done.finished, done.resume_handle) == (None, None, None)
    assert [v.passed for v in done.validations] == [True, True] and done.review.score == 88


def test_the_pull_request_says_what_the_first_attempt_found_and_cost(repo, tmp_path):
    job = _Job(repo, tmp_path)
    job.resume(job.run())

    body = job.forge.opened["body"]
    assert "Review — approved_with_findings" in body and "`test`" in body
    assert "Cost: $0.2600" in body, "the attempt that opened it spent nothing, the card did"
    assert len(job.forge.reviews) == 1, "the review was not posted on the pull request"


def test_the_resume_reports_only_its_own_spend_and_the_body_keeps_the_first(repo, tmp_path):
    """Each attempt reports the passes it ran: the workflow records them a second time otherwise,
    and the pull request's `Cost:` line still says what the first attempt spent."""
    job = _Job(repo, tmp_path)
    parked = job.run()

    done = job.resume(parked)

    assert parked.total_cost_usd == pytest.approx(0.26)
    assert [m.role for m in parked.finished.result.agent_runs] == ["executor", "review"]
    assert done.agent_runs == [] and done.total_cost_usd is None
    assert "Cost: $0.2600" in job.forge.opened["body"]


def test_the_stop_is_a_hold_that_keeps_the_work_and_is_still_a_service_to_try_again(repo, tmp_path):
    job = _Job(repo, tmp_path)
    parked = job.run()

    assert parked.state is JobState.ON_HOLD and parked.pr_url is None
    assert parked.resume_handle == FROM_THE_FORGE and parked.finished.head == job.tip()
    assert REFUSED in parked.note.splitlines()[0] and REFUSED in parked.failure
    assert f"`{BRANCH}`" in parked.note and "runs nothing again" in parked.note
    assert unanswered(parked.note, cause=parked.hold_cause).cause == TRANSIENT
    assert parked.total_cost_usd == pytest.approx(0.26)


def test_a_project_that_merges_by_itself_still_does_after_the_resume(repo, tmp_path):
    job = _Job(repo, tmp_path, merge_policy="auto", review_mode="advisory")
    done = job.resume(job.run())

    assert done.state is JobState.DONE and job.forge.merge_calls == 1, done.note
    assert job.agent.passes == 1 and job.reviewer.reviews == 1


def test_a_forge_that_refuses_again_leaves_the_same_work_to_open(repo, tmp_path):
    job = _Job(repo, tmp_path, _Forge(refuses=2))
    again = job.resume(job.run())
    assert again.state is JobState.ON_HOLD and again.finished is not None

    done = job.resume(again)

    assert done.state is JobState.PR_OPEN and job.work() == (1, 1, 1)
    assert "Cost: $0.2600" in job.forge.opened["body"]


def test_an_attempt_to_open_it_that_was_lost_costs_nothing_either(repo, tmp_path):
    """Its park is made by the workflow, out of an exception, and carries no handle."""
    job = _Job(repo, tmp_path)
    done = job.run(finished=job.run().finished)
    assert done.state is JobState.PR_OPEN and job.work() == (1, 1, 1)


class _LimitedTracker(spine.FakeTracker):
    """GitHub's tracker while its limit lasts: every call is refused, `get_ticket` in the words the
    incident's hold had."""

    limited = False

    def _ask(self) -> None:
        if self.limited:
            raise RateLimited("gh issue view failed: GraphQL: API rate limit already exceeded",
                              reset_at=0.0)

    def get_ticket(self, ref):
        self._ask()
        return super().get_ticket(ref)

    def set_state(self, ref, state, reason=None, *, needs_person=None):
        self._ask()
        super().set_state(ref, state, reason, needs_person=needs_person)

    def comment(self, ref, body):
        self._ask()
        super().comment(ref, body)

    def assignees(self, ref):
        self._ask()
        return super().assignees(ref)

    def ticket_url(self, ref):
        self._ask()
        return f"https://tracker/{ref}"


def test_a_limit_that_also_refuses_the_card_s_tracker_loses_none_of_the_work(repo, tmp_path):
    """THE INCIDENT'S OWN WORDS are `gh issue view failed`, and a run reads its card only at its
    start: the refused pull request raised, the engine ran the job again, and that attempt was
    refused its card. So the refusal must not raise, whatever else the limit refuses with it."""
    job = _Job(repo, tmp_path)
    tracker = job.tracker = _LimitedTracker(job.tracker.ticket)
    opens = job.forge.open_pr

    def refused_with_everything_else(**asked):
        tracker.limited = job.forge.asked < 1
        return opens(**asked)

    job.forge.open_pr = refused_with_everything_else
    parked = job.run()
    assert parked.state is JobState.ON_HOLD and parked.finished is not None, parked.note
    assert REFUSED in parked.note.splitlines()[0]
    with pytest.raises(RateLimited, match="gh issue view failed"):
        job.resume(parked)  # still limited: refused before anything ran, as at the incident
    tracker.limited = False

    done = job.resume(parked)

    assert done.state is JobState.PR_OPEN and job.work() == (1, 1, 1)


def _the_forge_cannot_say_what_is_open(job, runner) -> None:
    def refused(branch):
        raise RateLimited("gh pr list failed: API rate limit already exceeded", reset_at=0.0)

    job.forge.pr_for_head = refused


def _the_box_cannot_start(job, runner) -> None:
    def refused(**asked):
        raise DaemonTimedOut("docker did not answer within 60s", name="box")

    runner.sandbox.prepare = refused


@pytest.mark.parametrize("stops", [_the_forge_cannot_say_what_is_open, _the_box_cannot_start])
def test_a_try_that_stops_before_the_pull_request_still_leaves_it_to_open(repo, tmp_path, stops):
    """A limit outlasts the first try, and the first thing a run asks the forge is what is open."""
    job = _Job(repo, tmp_path)
    left = job.run().finished
    runner = job.make()
    stops(job, runner)
    again = runner.run("#9", finished=left)
    assert again.state is JobState.ON_HOLD and again.finished == left, again.note
    vars(job.forge).pop("pr_for_head", None)

    done = job.resume(again)

    assert done.state is JobState.PR_OPEN and job.work() == (1, 1, 1)


def test_a_pause_before_the_finished_change_is_opened_hands_it_on(repo, tmp_path):
    """A mend of the repository's own setup that pauses is a stop before the pull request too."""
    marker = tmp_path / "stop-the-setup"
    (repo / "scripts").mkdir()
    (repo / "scripts" / "prepare.sh").write_text(
        f"test ! -f '{marker}' || {{ echo 'npm error `npm ci` can only install packages when "
        "your package.json and package-lock.json are in sync.'; exit 1; }\n")
    for args in (["add", "-A"], ["commit", "-m", "setup"], ["push", "origin", "main"]):
        subprocess.run(["git", "-c", "user.name=p", "-c", "user.email=p@p.dev", *args],
                       cwd=repo, check=True, capture_output=True)

    class _Pauses(_Agent):
        def repair(self, **asked):
            return AgentRunResult(ok=False, pause_reason="rate_limit",
                                  retry_at="2026-12-20T01:00:00Z", resume_handle="mend-1")

    job = _Job(repo, tmp_path, agent=_Pauses(), setup=["sh scripts/prepare.sh"])
    parked = job.run()
    assert parked.state is JobState.ON_HOLD and parked.finished is not None

    marker.write_text("break the preparation\n")
    paused = job.resume(parked)
    assert paused.state is JobState.PAUSED and paused.finished == parked.finished, paused.note

    marker.unlink()
    done = job.resume(paused)

    assert done.state is JobState.PR_OPEN and job.work() == (1, 1, 1)


@pytest.mark.parametrize(("paused", "state", "starts"), [
    ({"pause_reason": "rate_limit", "retry_at": "2026-12-20T01:00:00Z"},
     JobState.PAUSED, "rate limited"),
    ({"pause_reason": "auth"}, JobState.ON_HOLD, "agent auth failed"),
], ids=["the limit", "a credential"])
def test_a_mend_of_a_finished_change_that_did_not_finish_pushes_nothing(
        repo, tmp_path, paused, state, starts):
    """Its partial edits over the finished change moved the tip, so the next resume built the
    card again instead of opening what was reviewed."""
    marker = tmp_path / "stop-the-setup"
    (repo / "scripts").mkdir()
    (repo / "scripts" / "prepare.sh").write_text(
        f"test ! -f '{marker}' || test -f package-lock.json || {{ echo 'npm error `npm ci` can "
        "only install packages when your package.json and package-lock.json are in sync.'; "
        "exit 1; }\n")
    for args in (["add", "-A"], ["commit", "-m", "setup"], ["push", "origin", "main"]):
        subprocess.run(["git", "-c", "user.name=p", "-c", "user.email=p@p.dev", *args],
                       cwd=repo, check=True, capture_output=True)

    class _MendsAndStops(_Agent):
        def repair(self, **asked):
            (Path(asked["workspace"].path) / "package-lock.json").write_text("v1\n")
            return AgentRunResult(ok=False, **paused)

    job = _Job(repo, tmp_path, agent=_MendsAndStops(), setup=["sh scripts/prepare.sh"])
    parked = job.run()
    assert parked.state is JobState.ON_HOLD and parked.finished is not None
    head = job.tip()
    marker.write_text("break the preparation\n")

    stopped = job.resume(parked)

    assert stopped.state is state and stopped.note.startswith(starts), stopped.note
    assert stopped.finished == parked.finished
    assert job.tip() == head, "the mend's unfinished pass moved the branch past what was reviewed"
    assert any("Nothing was pushed: the pass did not finish" in c for c in job.tracker.comments), (
        job.tracker.comments)
    marker.unlink()
    done = job.resume(stopped)

    assert done.state is JobState.PR_OPEN and done.pr_url == PR
    assert job.work() == (1, 1, 1), "the card was built again over what the mend pushed"


def test_a_change_a_person_had_built_again_is_not_left_to_open_as_it_was(repo, tmp_path):
    """The decision is given to one run only: were the old change still carried, the next resume
    would open it without what the person decided."""
    job = _Job(repo, tmp_path, recovery_max_attempts=0)
    left = job.run().finished
    job.agent.ends = {"ok": False, "summary": "turn cap"}

    stopped = job.run(finished=left, **_a_person_decided(job, tmp_path))

    assert stopped.state is JobState.ON_HOLD and "turn cap" in stopped.note, stopped.note
    assert stopped.finished is None


def test_a_job_stopped_before_it_opens_the_pull_request_is_stopped_and_not_held(repo, tmp_path):
    """A person's stop is not a refusal of the forge: nothing is opened, and no hold is made."""
    job = _Job(repo, tmp_path)
    runner = job.make()
    runner.stop = Stop()
    unless = runner._unless_stopped

    def stopped_there(step):
        if step == "open_pr":
            runner.stop.request("somebody stopped it")
        unless(step)

    runner._unless_stopped = stopped_there
    with pytest.raises(JobStopped) as left:
        runner.run("#9")

    assert left.value.step == "open_pr", "it was caught, and the hold's own step raised it again"
    assert job.forge.asked == 0 and JobState.ON_HOLD not in job.tracker.states
    assert not any("could not be opened" in c for c in job.tracker.comments)


# ── what makes the resume build again ────────────────────────────────────────────────────────────

def _somebody_pushed(job, tmp_path) -> dict:
    other = tmp_path / "other"
    for args in (["clone", "-q", "-b", BRANCH, str(job.origin), str(other)],
                 ["-C", str(other), "-c", "user.name=p", "-c", "user.email=p@p.dev", "commit",
                  "-q", "--allow-empty", "-m", "a person's"],
                 ["-C", str(other), "push", "-q", "origin", BRANCH]):
        subprocess.run(["git", *args], check=True, capture_output=True)
    return {}


def _the_card_was_edited(job, tmp_path) -> dict:
    job.tracker.ticket = job.tracker.ticket.model_copy(update={"objective": "another feature"})
    return {}


def _the_requester_spoke(job, tmp_path) -> dict:
    return {"said_since": [{"author": "ana", "created_at": "2026-12-05T13:00:00Z",
                            "body": "rename it first", "standing": "requester"}]}


def _a_person_decided(job, tmp_path) -> dict:
    return {"decision": "DECISION A — rename it first"}


@pytest.mark.parametrize("meanwhile", [_somebody_pushed, _the_card_was_edited,
                                       _the_requester_spoke, _a_person_decided])
def test_work_that_is_no_longer_what_was_reviewed_is_built_again(repo, tmp_path, meanwhile):
    job = _Job(repo, tmp_path)
    parked = job.run()

    done = job.resume(parked, **meanwhile(job, tmp_path))

    assert done.state is JobState.PR_OPEN and job.work() == (2, 2, 2)


def test_a_remark_of_somebody_who_may_not_instruct_builds_nothing_again(repo, tmp_path):
    job = _Job(repo, tmp_path)
    done = job.resume(job.run(), said_since=[
        {"author": "eve", "created_at": "2026-12-05T13:00:00Z", "body": "hm", "standing": ""}])
    assert done.state is JobState.PR_OPEN and job.work() == (1, 1, 1)


def test_a_job_stopped_before_its_change_was_validated_resumes_the_agent(repo, tmp_path):
    job = _Job(repo, tmp_path, _Forge(refuses=0),
               _Agent(pause_reason="rate_limit", resume_handle="s-1"))
    paused = job.run()
    assert paused.state is JobState.PAUSED and paused.finished is None
    job.agent.ends = {}

    done = job.resume(paused)

    assert done.state is JobState.PR_OPEN and job.work() == (2, 1, 1)


def test_a_failure_after_the_pull_request_is_open_is_not_one_of_opening_it(repo, tmp_path):
    job = _Job(repo, tmp_path, _Forge(refuses=0, review_fails=True))
    with pytest.raises(RuntimeError, match="the review could not be posted"):
        job.run()


# ── how it reaches the box ───────────────────────────────────────────────────────────────────────

def _in_the_box(env: dict[str, str]):
    from beeverforge.runtime.boxed_job import config_from_env

    return config_from_env({"BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "9",
                            "BEEVERFORGE_REPO": "o/app", **env}).finished


def test_a_remote_box_is_handed_the_same_work_to_open(repo, tmp_path):
    from beeverforge.runtime.temporal.activities import _the_finished_env

    left = _Job(repo, tmp_path).run().finished

    assert _in_the_box(_the_finished_env(left)) == left
    assert _the_finished_env(None) == {} and _in_the_box({}) is None
    assert _in_the_box({"BEEVERFORGE_FINISHED": '{"head": 3'}) is None


def test_work_too_large_for_a_variable_is_not_sent_cut(repo, tmp_path):
    from beeverforge.runtime.temporal import activities as acts

    left = _Job(repo, tmp_path).run().finished
    left = left.model_copy(update={"body": "x" * acts.SAID_ENV_MAX_CHARS})
    assert acts._the_finished_env(left) == {}


class _WithNotes(_Agent):
    """Leaves change notes beside its pass, and says `summary` as its whole final message."""

    def __init__(self, notes: str, *, summary: str) -> None:
        super().__init__(summary=summary)
        self.notes = notes

    def execute(self, *, sandbox, workspace, context):
        from beeverforge.contracts import run as run_contract

        path = Path(workspace.path) / run_contract.PR_NOTES_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.notes)
        return super().execute(sandbox=sandbox, workspace=workspace, context=context)


def test_a_finished_change_as_large_as_a_result_carries_is_still_sent_whole(repo, tmp_path):
    """The account and the notes are quoted in the body already: keeping them on the result as well
    put a realistic change over the 32,000 characters a box's variable carries."""
    from beeverforge.contracts import run as run_contract
    from beeverforge.runtime.temporal import activities as acts

    account = "a" * 4 * run_contract.AGENT_ACCOUNT_MAX
    notes = "n" * 4 * run_contract.PR_NOTES_MAX
    job = _Job(repo, tmp_path, agent=_WithNotes(notes, summary=account))
    parked = job.run()

    assert parked.finished is not None
    assert parked.finished.result.agent_account == "" and parked.finished.result.pr_notes is None
    assert account[:200] in parked.finished.body and notes[:200] in parked.finished.body
    sent = acts._the_finished_env(parked.finished)
    assert sent and len(sent["BEEVERFORGE_FINISHED"]) <= acts.SAID_ENV_MAX_CHARS
    assert _in_the_box(sent) == parked.finished
