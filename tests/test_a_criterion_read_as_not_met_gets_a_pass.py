"""A criterion the review reads as not met gets one builder pass in advisory mode too (#1300).

WHAT HAPPENED. With `review_mode: advisory` (the default) the review still read the change against
the card's criteria and could find one not met — the acceptance gate held the merge for a person,
told the tally ("7 passed, 1 failed"), and nobody was sent to fix it. Measured on a deployment:
17 hours 18 minutes for a person; the builder pass with the reviewer's own sentence took 4 minutes
24 seconds.

WHAT IS PINNED. A criterion read as not met earns one builder pass with the reviewer's finding,
whatever the review mode. Findings that are not criteria keep advisory's meaning: they stay a
comment and a comment never triggers the repair loop. What is still not met after the bounded pass
opens the pull request for the Tech Lead's pass (`review/settles.py::by_a_pass`), not a merge; a
review that the builder's pass satisfies goes on as an advisory comment.
"""

from __future__ import annotations

import test_walking_skeleton as spine

from beeverforge.contracts import (
    AcceptanceCheck,
    AcceptanceCriterion,
    AgentRunResult,
    Finding,
    JobState,
    Manifest,
    ReviewResult,
    Ticket,
)
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.orchestrator.merge_policy import (
    plan_of,
    should_auto_merge,
    the_plan_holds_for_a_person,
)
from beeverforge.review import settles
from beeverforge.testing.local_flow import run_flow

repo = spine.repo

CRITERIA = ["feature.py exists", "feature.py is wired into the CLI"]


class _Reviewer:
    def __init__(self, *verdicts: ReviewResult) -> None:
        self.verdicts, self.calls = list(verdicts), 0

    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        v = self.verdicts[min(self.calls, len(self.verdicts) - 1)]
        self.calls += 1
        return v


class _Agent:
    def __init__(self) -> None:
        self.briefs: list[str] = []

    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "feature.py").write_text("VALUE = 42\n")
        return AgentRunResult(ok=True, cost_usd=0.01, actions=["Edit: feature.py"])

    def repair(self, *, sandbox, workspace, context, failure_log, **_):
        self.briefs.append(failure_log)
        (workspace.path / "feature.py").write_text("VALUE = 43  # wired in\n")
        return AgentRunResult(ok=True, cost_usd=0.01, actions=["Edit: feature.py"])


def _review(*, met: bool, finding: bool = True) -> ReviewResult:
    return ReviewResult(
        decision="approved" if met else "rejected",
        score=90 if met else 40,
        summary="read the change against the card",
        acceptance=[
            AcceptanceCheck(criterion=f"1. {CRITERIA[0]}", status="passed",
                            evidence="feature.py:1"),
            AcceptanceCheck(criterion=f"2. {CRITERIA[1]}", status="passed" if met else "failed",
                            evidence="cli.py:1" if met else "no caller imports feature.py",
                            settled_by=None if met else "pass"),
        ],
        findings=[Finding(severity="high", description="the CLI never imports feature.py",
                          file="feature.py", line=1, criterion="2")] if finding and not met else [],
    )


def _flow(repo, tmp_path, reviewer, agent, *, mode="advisory", attempts=1):
    forge = spine.FakeForge()
    project = Project(name="testbed", repo_path=str(repo),
                      tracker=ProviderRef(kind="github", repo="testbed/app"))

    def card(issue):
        ticket = Ticket(
            id=f"#{issue}", title="feature", objective="add the feature", repo="o/app",
            acceptance_criteria=[AcceptanceCriterion(text=text, verified_by="reading")
                                 for text in CRITERIA])
        manifest = Manifest(validate={"test": "true"}, review_mode=mode,
                            review_repair_max_attempts=attempts)
        runner = spine._runner(repo, spine.FakeTracker(ticket), manifest, tmp_path,
                               reviewer=reviewer, agent=agent, forge=forge)
        runner.project = project
        return runner.run(f"#{issue}")

    flow = run_flow(seed_title="card", seed_body="add x",
                    sizer=lambda *_: {"verdict": "fit", "reasons": "one change"}, code=card)
    return flow, forge


def test_an_advisory_criterion_read_as_not_met_gets_one_builder_pass_with_the_finding(
        repo, tmp_path):
    reviewer = _Reviewer(_review(met=False), _review(met=True))
    agent = _Agent()

    flow, forge = _flow(repo, tmp_path, reviewer, agent)

    result = next(iter(flow.coded.values()))
    assert reviewer.calls == 2, "the review did not read the builder's repair again"
    assert len(agent.briefs) == 1, "the criterion read as not met sent the builder no pass"
    assert CRITERIA[1] in agent.briefs[0], "the brief does not name the criterion not met"
    assert "the CLI never imports feature.py" in agent.briefs[0], (
        "the brief does not carry the reviewer's finding")
    assert CRITERIA[0] not in agent.briefs[0], "a criterion the review found met was sent back"
    assert result.review.decision == "approved" and result.state is JobState.PR_OPEN
    assert forge.reviews and forge.reviews[-1]["event"] == "comment", (
        "an advisory review no longer comments as advisory")


def test_the_brief_carries_the_evidence_of_a_criterion_not_met_with_no_finding(repo, tmp_path):
    reviewer = _Reviewer(_review(met=False, finding=False), _review(met=True))
    agent = _Agent()

    _flow(repo, tmp_path, reviewer, agent)

    assert len(agent.briefs) == 1, "a failed criterion with no finding sent the builder no pass"
    assert CRITERIA[1] in agent.briefs[0], "the brief does not name the criterion not met"
    assert "no caller imports feature.py" in agent.briefs[0], (
        "the brief does not carry the review's evidence for the criterion not met")


def test_an_advisory_rejection_that_is_only_findings_still_gets_no_repair_pass(repo, tmp_path):
    rejected = ReviewResult(
        decision="rejected", score=40, summary="the change has a high finding",
        acceptance=[AcceptanceCheck(criterion=f"{i}. {t}", status="passed", evidence="feature.py")
                    for i, t in enumerate(CRITERIA, 1)],
        findings=[Finding(severity="high", description="a high finding", file="feature.py")],
    )
    reviewer, agent = _Reviewer(rejected), _Agent()

    flow, forge = _flow(repo, tmp_path, reviewer, agent)

    result = next(iter(flow.coded.values()))
    assert reviewer.calls == 1 and agent.briefs == []
    assert result.review.decision == "rejected" and forge.reviews[-1]["event"] == "comment"


def test_still_not_met_after_the_advisory_pass_goes_to_the_tech_lead_not_a_merge(
        repo, tmp_path):
    still = _review(met=False)
    reviewer, agent = _Reviewer(still, still), _Agent()

    flow, _ = _flow(repo, tmp_path, reviewer, agent)

    result = next(iter(flow.coded.values()))
    assert reviewer.calls == 2 and len(agent.briefs) == 1, (
        "the bounded review-repair pass ran more than once")
    assert result.review.decision == "rejected" and result.state is JobState.PR_OPEN
    assert not should_auto_merge(Manifest(merge_policy="auto", review_mode="advisory"), result)
    held = plan_of(result)
    assert held.not_met == ((1, "no caller imports feature.py"),), (
        "the merge is not held by the criterion the review found not met")
    assert the_plan_holds_for_a_person(result), (
        "the unmet criterion was not kept for a person over a named check")
    wanted = settles.by_a_pass(result)
    assert wanted is not None and CRITERIA[1] in wanted.instruction, (
        "what is still not met did not open for the Tech Lead's pass")


def test_no_builder_pass_is_asked_when_the_project_allows_none(repo, tmp_path):
    reviewer, agent = _Reviewer(_review(met=False)), _Agent()

    flow, _ = _flow(repo, tmp_path, reviewer, agent, attempts=0)

    result = next(iter(flow.coded.values()))
    assert reviewer.calls == 1 and agent.briefs == []
    assert result.review.decision == "rejected"
