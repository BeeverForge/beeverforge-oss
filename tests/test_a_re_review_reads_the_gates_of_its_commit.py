"""A re-review is handed the gates its own commit passed, and an answer nobody could read is asked
for once more (#818).

Seen on a deployment: every gate of a pull request had passed, a person asked for a fresh review,
and the reviewer was told that no validation had run. Every criterion came back unknown, and its
score replaced one that had been given with the gates in hand. Before that, an answer that could
not be parsed had stood as a score of 0 and a vote against the change.

Git, the worktree and the gates are real. Only the forge, the tracker and the two models are faked.
"""

from __future__ import annotations

import subprocess

import pytest
import test_the_review_is_read_from_the_last_result_event_of_its_stream as stream
import test_walking_skeleton as spine

from beeverforge.adapters.reviewer.harness import parse_review
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    ReviewResult,
    RunResult,
    Ticket,
)
from beeverforge.contracts.review import UNREADABLE_MAX_CHARS
from beeverforge.product.model import WITHHELD_CREDENTIAL
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import claude_cli_output as cli

repo = spine.repo

BRANCH, PR = "beeverforge/9", "https://forge/pr/1"


class _Reviewer(spine.FakeReviewer):
    """Records the gates each reading was handed; `answers` come first, one for each reading."""

    def __init__(self, *answers: ReviewResult) -> None:
        self.handed: list[list[str]] = []
        self.answers = list(answers)

    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        self.handed.append([v.name for v in review_input.validations if v.passed])
        if self.answers:
            return self.answers.pop(0)
        return super().review(sandbox=sandbox, workspace=workspace, review_input=review_input)


class _Agent(spine.FakeAgent):
    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        (workspace.path / "adjusted.txt").write_text("as asked\n")
        return AgentRunResult(ok=True, cost_usd=0.02, actions=["Write: adjusted.txt"])


class _Events:
    def __init__(self) -> None:
        self.events = []

    def emit(self, event) -> None:
        self.events.append(event)


class _Forge(spine.FakeForge):
    """Keeps the pull request's description as it was last written."""

    body = "## Validations\n- test: PASSED\n\n## Review — approved (score 88)\nfine\n"

    def pr_body(self, *, pr, repo="") -> str:
        return self.body

    def set_pr_body(self, *, pr, body, repo="") -> bool:
        self.body = body
        return True


def _runner(repo, tmp_path, reviewer, events=None, forge=None):
    ticket = Ticket(id="#9", title="feature", objective="add a feature", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(text="the feature exists")])
    return spine._runner(repo, spine.FakeTracker(ticket),
                         Manifest(validate={"test": "true", "security": "true"}), tmp_path,
                         agent=_Agent(), reviewer=reviewer, events=events,
                         forge=forge or spine.FakeForge())


def _pushed_by_hand(tmp_path) -> None:
    theirs = tmp_path / "theirs"
    for args in (["clone", "-q", "-b", BRANCH, str(tmp_path / "origin.git"), str(theirs)],
                 ["-C", str(theirs), "-c", "user.name=p", "-c", "user.email=p@p.dev", "commit",
                  "-q", "--allow-empty", "-m", "a person's"],
                 ["-C", str(theirs), "push", "-q", "origin", BRANCH]):
        subprocess.run(["git", *args], check=True, capture_output=True)


# ── the gates of the commit it reads ─────────────────────────────────────────────────────────────

def test_a_re_review_of_the_commit_the_gates_passed_is_handed_them(repo, tmp_path):
    reviewer, forge = _Reviewer(), _Forge()
    first = _runner(repo, tmp_path, reviewer).run("#9")
    assert first.state is JobState.PR_OPEN and len(first.validated_head) == 40, first.note

    again = _runner(repo, tmp_path, reviewer, forge=forge).review_pr(
        "#9", pr_url=PR, decided_from=first.decision_inputs())

    assert reviewer.handed == [["test", "security"]] * 2
    assert [v.name for v in again.validations] == ["test", "security"], "the gate shows none"
    assert again.review.acceptance[0].executed_by == "test"
    assert "looks correct" in forge.body and "given no gate results" not in forge.body


def test_a_commit_somebody_pushed_since_is_read_with_none_and_it_is_said(repo, tmp_path):
    """Those gates say nothing about it."""
    reviewer, events, forge = _Reviewer(), _Events(), _Forge()
    first = _runner(repo, tmp_path, reviewer).run("#9")
    _pushed_by_hand(tmp_path)

    again = _runner(repo, tmp_path, reviewer, events, forge).review_pr(
        "#9", pr_url=PR, decided_from=first.decision_inputs())

    assert reviewer.handed[1] == [] and again.validations == []
    assert any("given no gate results" in e.message for e in events.events)
    assert "given no gate results" in forge.body and "looks correct" in forge.body
    job = JobWorkflow()
    assert job._reviewed_again(again)
    assert "do not compare it" in job._verdict["gates_note"]


def test_a_decision_from_before_the_commit_was_recorded_is_read_with_none(repo, tmp_path):
    reviewer = _Reviewer()
    first = _runner(repo, tmp_path, reviewer).run("#9").decision_inputs()
    del first["validated_head"]

    _runner(repo, tmp_path, reviewer).review_pr("#9", pr_url=PR, decided_from=first)

    assert reviewer.handed[1] == []


def test_a_reading_that_judged_nothing_says_nothing_of_its_score(repo, tmp_path):
    forge = _Forge()
    broken = ReviewResult(decision="rejected", score=0, did_not_complete=True,
                          summary="the review did not complete: killed")
    reviewer = _Reviewer(broken, broken)     # one that judged nothing is asked once more
    _runner(repo, tmp_path, _Reviewer()).run("#9")

    _runner(repo, tmp_path, reviewer, forge=forge).review_pr("#9", pr_url=PR)

    assert "DID NOT COMPLETE" in forge.body and "given no gate results" not in forge.body


@pytest.mark.parametrize("review", [
    ReviewResult(decision="rejected", score=0, did_not_complete=True,
                 summary="the review did not complete: killed"),
    ReviewResult(decision="rejected", score=0, pause_reason="rate_limit",
                 summary="the review paused"),
    ReviewResult(decision="rejected", score=0,
                 summary="reviewer output could not be parsed"),
], ids=["did not complete", "paused", "unreadable"])
def test_a_panel_note_about_gates_speaks_of_no_score_where_the_review_judged_nothing(review):
    job = JobWorkflow()
    job._reviewed_again(RunResult(ticket_id="#9", state=JobState.PR_OPEN, review=review,
                                  validations=[]))

    assert job._verdict["gates_note"] == "the forge's own CI is the live check"


def test_a_person_s_pass_records_the_commit_its_own_gates_passed(repo, tmp_path):
    reviewer = _Reviewer()
    first = _runner(repo, tmp_path, reviewer).run("#9")

    passed = _runner(repo, tmp_path, reviewer).repair_ci("#9", "rename it", pr_url=PR, human=True)

    assert len(passed.validated_head) == 40 and passed.validated_head != first.validated_head
    _runner(repo, tmp_path, reviewer).review_pr(
        "#9", pr_url=PR, decided_from=passed.decision_inputs())
    assert reviewer.handed[-1] == ["test", "security"]


# ── an answer nobody could read ──────────────────────────────────────────────────────────────────

TOKEN = "ghp_" + "Z9" * 18


def _unread(answer: str, cost: float | None = 0.25) -> ReviewResult:
    return parse_review(answer).model_copy(update={"cost_usd": cost})


def test_an_unreadable_answer_is_asked_for_once_more_and_its_end_is_kept(repo, tmp_path):
    reviewer, events = _Reviewer(_unread(f"I would approve this. {TOKEN}")), _Events()

    result = _runner(repo, tmp_path, reviewer, events).run("#9")

    assert len(reviewer.handed) == 2 and result.review.score == 88
    assert result.total_cost_usd >= 0.25, "the first answer was paid for too"
    (said,) = [e for e in events.events if "could not be read" in e.message]
    assert "I would approve this." in said.data["answer"]
    assert WITHHELD_CREDENTIAL in said.data["answer"] and TOKEN not in repr(said)


def test_a_second_unreadable_answer_stands_and_is_not_asked_for_again(repo, tmp_path):
    reviewer = _Reviewer(_unread(""), _unread(f"{{\"decision\": \"appro {TOKEN}", None))

    result = _runner(repo, tmp_path, reviewer).run("#9")

    assert len(reviewer.handed) == 2
    assert result.review.decision == "rejected" and "could not be parsed" in result.review.summary
    assert "appro" in result.review.unreadable and TOKEN not in result.review.unreadable
    assert result.total_cost_usd >= 0.25


def test_a_review_that_was_read_is_never_asked_for_twice(repo, tmp_path):
    reviewer = _Reviewer(ReviewResult(decision="rejected", score=0, summary="it does nothing"))
    _runner(repo, tmp_path, reviewer).run("#9")
    assert len(reviewer.handed) == 1


def test_the_reviewer_hands_back_the_end_of_an_answer_it_could_not_read():
    answer = "x" * UNREADABLE_MAX_CHARS + "and so I approve"
    review = stream._review(cli.stdout(cli.init_event(), cli.result_event(answer)))

    assert review.unreadable.endswith("and so I approve")
    assert len(review.unreadable) == UNREADABLE_MAX_CHARS
    assert review.cost_usd is not None, "an answer nobody could read was paid for"


@pytest.mark.parametrize(("out", "rc"), [("killed", 124), ("sh: 1: claude: not found", 0)])
def test_a_reviewer_that_failed_or_never_ran_is_not_an_unreadable_answer(out, rc):
    assert stream._review(out, rc=rc).unreadable is None


def test_a_description_refresh_keeps_the_caveat_of_a_reading_given_no_gates(repo, tmp_path):
    """The refresh activity writes the review section again, from its own writer."""
    from beeverforge.orchestrator.description import bring_up_to_date

    reviewer, events, forge = _Reviewer(), _Events(), _Forge()
    first = _runner(repo, tmp_path, reviewer).run("#9")
    _pushed_by_hand(tmp_path)
    again = _runner(repo, tmp_path, reviewer, events, forge).review_pr(
        "#9", pr_url=PR, decided_from=first.decision_inputs())

    assert "given no gate results" in forge.body
    refreshed = bring_up_to_date(forge.body, review=again.review, diff=None)
    assert "given no gate results" in refreshed


def test_a_repair_of_a_red_check_says_in_the_journal_its_reading_had_no_gates(repo, tmp_path):
    from beeverforge.orchestrator.description import bring_up_to_date

    reviewer, events, forge = _Reviewer(), _Events(), _Forge()
    _runner(repo, tmp_path, _Reviewer()).run("#9")
    passed = _runner(repo, tmp_path, reviewer, events, forge).repair_ci(
        "#9", "the check failed", pr_url=PR, human=False)

    assert passed.review.read_without_gates is True
    assert "given no gate results" in forge.body
    assert "given no gate results" in bring_up_to_date(forge.body, review=passed.review,
                                                       diff=None)
    assert any("given no gate results" in e.message for e in events.events)


def test_an_unreadable_answer_from_a_reviewer_that_reports_only_its_sentence_is_asked_again(
        repo, tmp_path):
    reviewer, events = _Reviewer(ReviewResult(decision="rejected", score=0,
                                              summary="reviewer output could not be parsed "
                                                      "(rc=0)")), _Events()

    result = _runner(repo, tmp_path, reviewer, events).run("#9")

    assert len(reviewer.handed) == 2 and result.review.score == 88
    assert any("could not be read" in e.message for e in events.events)

