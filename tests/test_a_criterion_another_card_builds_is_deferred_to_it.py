"""A criterion that only another card's work can meet does not hold an `auto` project's merge.

The review says so in a field of its answer, naming the card. The merge goes by itself only when
that card exists, is open and is another one: the criterion is written into its acceptance criteria
and recorded on this card first. A criterion that could have been executed here and was not still
holds the merge.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import test_walking_skeleton as spine

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts import (
    AcceptanceCheck,
    AcceptanceCriterion,
    Manifest,
    ReviewResult,
    Ticket,
)
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.contracts.run import RunResult
from beeverforge.review import holds
from beeverforge.review import left as what_is_left
from beeverforge.testing.local_flow import run_flow
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (
    _queued,
    _tracker,
    deployment,  # noqa: F401 — the fixture
)

repo = spine.repo


@pytest.fixture
def queued(monkeypatch):
    """The walk's project has no board; the real one is asked in the last test."""
    monkeypatch.setattr("beeverforge.orchestrator.deferred._started", lambda project, card: "")

HERE = "the export writes every row"
ELSEWHERE = "the request appears in the triage queue"
THERE = "## Objective\n\nThe triage queue\n\n## Acceptance criteria\n\n- [ ] the queue lists them\n"


class _Tracker(spine.FakeTracker):
    """This card, and card 51, which builds the queue."""

    def __init__(self, ticket, *, there: str = "open", refuses: bool = False) -> None:
        super().__init__(ticket)
        self.body, self.there, self.refuses, self.said = THERE, there, refuses, []
        self.comments = lambda ref: []      # the double's own list of that name is `said`

    def get_ticket(self, ref):
        if str(ref).lstrip("#") != "51":
            return self.ticket
        if self.there == "missing":
            raise LookupError("no such card")
        return parse_ticket_body(id="51", title="Queue", body=self.body, repo="o/app").model_copy(
            update={"raw": self.body, "state": self.there})

    def update_body(self, ref, body):
        if self.refuses:
            raise RuntimeError("the board did not take it")
        self.body = body

    def comment(self, ref, body):
        self.said.append(body)


class _Reviewer:
    def __init__(self, needs_card, decision: str = "approved") -> None:
        self.needs_card, self.decision = needs_card, decision

    def review(self, *, sandbox, workspace, review_input):
        return ReviewResult(
            decision=self.decision, score=90, summary="read the change",
            acceptance=[
                AcceptanceCheck(criterion=f"1. {HERE}", status="passed", evidence="feature.py:1"),
                AcceptanceCheck(criterion=f"2. {ELSEWHERE}", status="unknown",
                                needs_card=self.needs_card)])


def _walk(repo, tmp_path, *, needs_card, policy="auto", protected=(), **tracker_more):
    forge = spine.FakeForge()
    ticket = Ticket(id="53", title="triage", objective="start triage", repo="o/app",
                    acceptance_criteria=[
                        AcceptanceCriterion(text=HERE, verified_by="reading"),
                        AcceptanceCriterion(text=ELSEWHERE, verified_by="test")])
    tracker = _Tracker(ticket, **tracker_more)
    project = Project(name="testbed", repo_path=str(repo),
                      tracker=ProviderRef(kind="github", repo="testbed/app"))

    def card(issue):
        manifest = Manifest(validate={"test": "true"}, merge_policy=policy,
                            protected_paths=list(protected))
        runner = spine._runner(repo, tracker, manifest, tmp_path,
                               reviewer=_Reviewer(needs_card), forge=forge)
        runner.project = project
        return runner.run(f"#{issue}")

    flow = run_flow(seed_title="card", seed_body="add x",
                    sizer=lambda *_: {"verdict": "fit", "reasons": "one change"}, code=card)
    return next(iter(flow.coded.values())), forge, tracker


def _criteria(body):
    return [c.text for c in parse_ticket_body(id="", title="", body=body,
                                              repo="").acceptance_criteria]


def test_only_the_criterion_another_open_card_builds_lets_the_merge_go_by_itself(
        repo, tmp_path, queued):
    # one that waits for card 51 …
    result, forge, tracker = _walk(repo, tmp_path / "a", needs_card="#51")

    assert forge.merge_calls == 1 and result.held_by is None
    assert _criteria(tracker.body) == ["the queue lists them", ELSEWHERE]
    assert [(d.criterion, d.card) for d in result.deferred] == [(2, "51")]
    assert any("#51" in said and "2" in said for said in tracker.said)

    # … and, side by side, the same one that could have been executed here and was not
    result, forge, tracker = _walk(repo, tmp_path / "b", needs_card=None)

    assert forge.merge_calls == 0 and result.held_by.kind == "not-proven"
    assert tracker.body == THERE and result.deferred == []


@pytest.mark.parametrize(("card", "more", "why"), [
    ("53", {}, "same"), ("51", {"there": "closed"}, "closed"),
    ("51", {"there": "missing"}, "missing"), ("51", {"refuses": True}, "unwritten")])
def test_a_card_that_cannot_take_it_leaves_the_merge_to_a_person_and_says_why(
        repo, tmp_path, card, more, why, queued):
    result, forge, tracker = _walk(repo, tmp_path, needs_card=card, **more)

    assert forge.merge_calls == 0 and result.deferred == []
    assert tracker.body == THERE
    assert (result.held_by.undeferred.why, result.held_by.undeferred.card) == (why, card)
    assert f"#{card}" in holds.said(result.held_by, "en")


def test_a_card_nobody_can_place_leaves_the_merge_to_a_person(repo, tmp_path):
    result, forge, tracker = _walk(repo, tmp_path, needs_card="51")    # a project with no board

    assert forge.merge_calls == 0 and tracker.body == THERE
    assert result.held_by.undeferred.why == "unknown"
    assert "does not say whether work on card #51" in holds.said(result.held_by, "en")


@pytest.mark.parametrize("columns", [{}, {"51": "Waiting for legal"}])
def test_a_card_on_no_column_or_an_unknown_one_is_not_taken_for_queued(monkeypatch, columns):
    from beeverforge.orchestrator import deferred

    monkeypatch.setattr("beeverforge.adapters.board.build_board",
                        lambda project: SimpleNamespace(columns=lambda: columns))
    assert deferred._started(object(), "51") == "unknown"


@pytest.mark.parametrize(("policy", "passes"), [("auto", 0), ("human", 1)])
def test_a_project_whose_merges_are_a_persons_keeps_its_repair_pass(
        repo, tmp_path, queued, policy, passes):
    result, _forge, tracker = _walk(repo, tmp_path, needs_card="#51", policy=policy)

    assert [p.kind for p in result.agent_passes].count("proof repair") == passes
    assert (tracker.body == THERE) is (policy == "human")


def _read_again(repo, tmp_path, *, needs_card="#51", decision="approved", **tracker_more):
    """The runner of a card a review held, and the result it was held with."""
    held, _forge, tracker = _walk(repo, tmp_path, needs_card=None)
    assert held.held_by.kind == "not-proven"
    for name, value in tracker_more.items():
        setattr(tracker, name, value)
    runner = spine._runner(repo, tracker, Manifest(validate={"test": "true"}, merge_policy="auto"),
                           tmp_path, reviewer=_Reviewer(needs_card, decision),
                           forge=spine.FakeForge())
    runner.project = Project(name="testbed", repo_path=str(repo),
                             tracker=ProviderRef(kind="github", repo="testbed/app"))
    return runner, tracker, held


def _asked_again(runner, held, *, defers_at=None, **more) -> RunResult:
    """`review_pr` handed what the job hands it."""
    decided = held.decision_inputs()
    if defers_at is not None:
        decided["defers_at"] = defers_at
    return runner.review_pr("#53", pr_url=held.pr_url, decided_from=decided, **more)


def test_a_new_review_of_the_change_defers_it_as_the_first_would(repo, tmp_path, queued):
    runner, tracker, held = _read_again(repo, tmp_path)

    got = _asked_again(runner, held)

    assert got.auto_merge and got.held_by is None
    assert [(d.criterion, d.card) for d in got.deferred] == [(2, "51")]
    assert _criteria(tracker.body) == ["the queue lists them", ELSEWHERE]


def test_a_new_review_of_a_corrected_change_says_why_it_could_not_defer(repo, tmp_path, queued):
    runner, tracker, held = _read_again(repo, tmp_path, there="closed")

    got = _asked_again(runner, held, first=held.validated_head)

    assert not got.auto_merge and tracker.body == THERE
    assert [x.why for x in got.left_to_a_person] == ["not-proven"]
    assert "card #51 is closed" in what_is_left.said(got.left_to_a_person, "en")
    # …and it reaches the job with the rest of the result
    back = RunResult.model_validate(got.model_dump(mode="json"))
    assert back.left_to_a_person[0].undeferred.why == "closed"


@pytest.mark.parametrize("corrected", [False, True])
def test_a_rejected_new_review_writes_nothing_on_the_other_card(
        repo, tmp_path, queued, corrected):
    runner, tracker, held = _read_again(repo, tmp_path, decision="rejected")

    got = _asked_again(runner, held, **({"first": held.validated_head} if corrected else {}))

    assert tracker.body == THERE and not any("#51" in said for said in tracker.said)
    assert got.deferred == []
    if corrected:       # the rejection is what holds it, and is what is named
        assert [x.why for x in got.left_to_a_person] == ["not-approved"]


def test_a_corrected_change_measured_at_another_commit_writes_nothing_on_the_other_card(
        repo, tmp_path, queued, monkeypatch):
    runner, tracker, held = _read_again(repo, tmp_path)
    decide = runner._a_corrected_change_is_decided

    def after_the_head_moved(*args, **more):
        runner._read_commit = "0" * 40
        return decide(*args, **more)

    monkeypatch.setattr(runner, "_a_corrected_change_is_decided", after_the_head_moved)

    got = _asked_again(runner, held, first=held.validated_head)

    assert not got.auto_merge and "commit" in [x.why for x in got.left_to_a_person]
    assert tracker.body == THERE and not any("#51" in said for said in tracker.said)


@pytest.mark.parametrize("corrected", [False, True])
@pytest.mark.parametrize("where", ["nowhere", "another commit", "this commit"])
def test_a_criterion_goes_to_the_other_card_only_at_a_commit_the_job_would_merge(
        repo, tmp_path, queued, corrected, where):
    """Only the job knows that the merge is a person's: after a pass a person asked for, or when
    somebody else pushed since the last reading."""
    runner, tracker, held = _read_again(repo, tmp_path)
    at = {"nowhere": [], "another commit": ["0" * 40], "this commit": [held.validated_head]}[where]

    got = _asked_again(runner, held, defers_at=at,
                       **({"first": held.validated_head} if corrected else {}))

    taken = where == "this commit"
    assert got.auto_merge is taken and bool(got.deferred) is taken
    assert (tracker.body != THERE) is taken
    assert any("#51" in said for said in tracker.said) is taken


def test_a_change_held_for_something_else_writes_nothing_on_the_other_card(
        repo, tmp_path, queued):
    result, forge, tracker = _walk(repo, tmp_path, needs_card="#51", protected=["*.py"])

    assert forge.merge_calls == 0 and result.protected_hits
    assert tracker.body == THERE and not any("#51" in said for said in tracker.said)
    assert result.deferred == []


def test_a_card_that_waited_for_the_main_line_says_what_it_deferred(
        repo, tmp_path, queued, monkeypatch):
    from beeverforge.orchestrator import after_main

    runner, tracker, held = _read_again(repo, tmp_path)
    review = _Reviewer("#51").review(sandbox=None, workspace=None, review_input=None)
    decided = held.what_the_policy_reads()
    for name, answer in {"_pr_diff": "diff", "_take_census": None, "_what_the_head_is": {},
                         "_settled": review}.items():
        monkeypatch.setattr(runner, name, lambda *_a, answer=answer, **_kw: answer, raising=False)
    decided["review"] = review.model_dump(mode="json")
    # a pass wrote to it: a person merges, and nothing goes to the other card meanwhile
    back = RunResult.model_validate(held.model_dump(mode="json"))
    after_main._decided_now(runner, tracker.ticket, None, "main", back,
                            {**decided, "pushed_after_review": "repair"})

    assert not back.deferred and tracker.body == THERE

    back = RunResult.model_validate(held.model_dump(mode="json"))
    after_main._decided_now(runner, tracker.ticket, None, "main", back, decided)

    assert back.auto_merge and back.held_by is None
    assert [(d.criterion, d.card) for d in back.deferred] == [(2, "51")]


def test_what_was_written_before_a_write_that_failed_is_still_said(queued, monkeypatch):
    from beeverforge.contracts.state import JobState
    from beeverforge.orchestrator import deferred

    monkeypatch.setattr("beeverforge.orchestrator.merge_policy.should_auto_merge",
                        lambda *_a, **_kw: True)
    monkeypatch.setattr(deferred, "_record_here", lambda *_a: None)

    def _write(_tracker, card, _text):
        if card == "52":
            raise RuntimeError("the board did not take it")
    monkeypatch.setattr(deferred, "_write_there", _write)
    result = RunResult(
        ticket_id="53", state=JobState.PR_OPEN, branch="b", criteria=[HERE, ELSEWHERE],
        proofs=["reading", "reading"], code_changed=True,
        review=ReviewResult(decision="approved", score=90, summary="read", acceptance=[
            AcceptanceCheck(criterion=f"1. {HERE}", status="unknown", needs_card="51"),
            AcceptanceCheck(criterion=f"2. {ELSEWHERE}", status="unknown", needs_card="52")]))
    ticket = Ticket(id="53", title="triage", objective="o", repo="o/app", acceptance_criteria=[
        AcceptanceCriterion(text=HERE), AcceptanceCriterion(text=ELSEWHERE)])
    tracker = SimpleNamespace(get_ticket=lambda ref: SimpleNamespace(state="open"))
    deferred.defer(Manifest(validate={"test": "true"}, merge_policy="auto"), result, ticket, tracker)

    assert [d.card for d in result.deferred] == ["51"]
    assert (result.not_deferred.card, result.not_deferred.why) == ("52", "unwritten")


def test_on_a_real_board_the_criterion_joins_the_others_once(deployment):  # noqa: F811
    from beeverforge.orchestrator.deferred import _write_there

    ref = _queued(deployment)
    tracker = _tracker(deployment)
    for _twice in range(2):
        _write_there(tracker, ref, ELSEWHERE)

    assert [c.text for c in tracker.get_ticket(ref).acceptance_criteria] == [
        "every rule is listed", ELSEWHERE]


def test_a_card_the_factory_already_took_up_is_given_nothing_more_to_verify(
        deployment, monkeypatch):  # noqa: F811
    from beeverforge.adapters.board import build_board
    from beeverforge.contracts.run import ValidationResult
    from beeverforge.contracts.state import JobState
    from beeverforge.orchestrator import deferred

    def _asked(there):
        result = RunResult(
            ticket_id="53", state=JobState.PR_OPEN, branch="b", criteria=[ELSEWHERE],
            proofs=["test"], code_changed=True,
            validations=[ValidationResult(name="test", command="true", passed=True, exit_code=0,
                                          duration_s=1, output_tail="1 passed")],
            review=ReviewResult(decision="approved", score=90, summary="read", acceptance=[
                AcceptanceCheck(criterion=f"1. {ELSEWHERE}", status="unknown",
                                needs_card=there)]))
        ticket = Ticket(id="53", title="triage", objective="o", repo="acme",
                        acceptance_criteria=[AcceptanceCriterion(text=ELSEWHERE)])
        deferred.defer(Manifest(validate={"test": "true"}, merge_policy="auto"), result, ticket,
                       tracker, project=deployment)
        return result

    # what else holds a merge is not this test's: only where the other card stands
    monkeypatch.setattr("beeverforge.orchestrator.merge_policy.should_auto_merge",
                        lambda *_a, **_kw: True)
    tracker = _tracker(deployment)
    queued, taken = _queued(deployment), _queued(deployment, "Another analysis")
    build_board(deployment).set_column(issue=taken, issue_url="", name="In progress")

    assert [d.card for d in _asked(queued).deferred] == [queued]

    result = _asked(taken)
    assert result.deferred == [] and result.not_deferred.why == "started"
    assert [c.text for c in tracker.get_ticket(taken).acceptance_criteria] == [
        "every rule is listed"]
