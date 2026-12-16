"""The reviewer's decision is computed from its findings, not chosen by the model (#1195).

MEASURED: the factory's reviewer wrote a `high` finding ("the new code is dead in production") and
still answered `approved_with_findings`; the required review then rejected the pull request on the
same finding. `settle` now computes the decision: `rejected` when a criterion failed or an in-scope
finding is `high`/`critical`, and the existing review repair runs on it.
"""

from __future__ import annotations

import json

import pytest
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
from beeverforge.orchestrator.merge_policy import review_event
from beeverforge.review.evidence import settle
from beeverforge.testing.local_flow import run_flow

repo = spine.repo


def _review(decision="approved_with_findings", findings=(), acceptance=(), **kw) -> ReviewResult:
    return ReviewResult(decision=decision, score=70, findings=list(findings),
                        acceptance=list(acceptance), summary="s", **kw)


def _f(severity, in_scope=True, **kw) -> Finding:
    return Finding(severity=severity, description=f"a {severity} finding", in_scope=in_scope, **kw)


@pytest.mark.parametrize("severity", ["high", "critical"])
def test_an_in_scope_high_finding_makes_the_decision_rejected(severity):
    out = settle(_review(findings=[_f(severity)]), [])
    assert out.decision == "rejected"
    assert out.model_decision == "approved_with_findings"  # the model's own word is kept


def test_a_failed_criterion_makes_the_decision_rejected():
    out = settle(_review("approved", acceptance=[AcceptanceCheck(criterion="c", status="failed")]),
                 [])
    assert out.decision == "rejected" and out.model_decision == "approved"


@pytest.mark.parametrize("findings", [
    [_f("low"), _f("medium")],
    [_f("critical", in_scope=False), _f("high", in_scope=False)],
])
def test_low_medium_or_out_of_scope_findings_keep_the_models_word(findings):
    out = settle(_review(findings=findings), [])
    assert out.decision == "approved_with_findings"


def test_an_approval_with_no_findings_stands():
    assert settle(_review("approved"), []).decision == "approved"


def test_a_review_that_did_not_complete_is_untouched():
    review = _review("rejected", findings=[_f("high")], did_not_complete=True)
    out = settle(review, [])
    assert out.decision == "rejected" and out.model_decision is None
    paused = settle(_review("rejected", findings=[_f("high")], pause_reason="rate_limit"), [])
    assert paused.model_decision is None


def test_a_review_stored_before_this_change_reads_every_finding_as_in_scope():
    stored = {"decision": "approved_with_findings", "score": 60,
              "findings": [{"severity": "high", "description": "old"}], "summary": ""}
    review = ReviewResult(**json.loads(json.dumps(stored)))
    assert review.findings[0].in_scope is True and review.model_decision is None
    assert settle(review, []).decision == "rejected"


def test_an_unknown_severity_counts_as_medium_and_says_so():
    review = ReviewResult(decision="approved_with_findings", score=70, summary="",
                          findings=[{"severity": "Blocker", "description": "odd"}])
    finding = review.findings[0]
    assert finding.severity == "medium" and finding.severity_assumed == "Blocker"
    assert settle(review, []).decision == "approved_with_findings"
    from beeverforge.orchestrator.machine import _review_lines
    assert any("severity `Blocker` was not one the platform knows" in line
               for line in _review_lines(review))


def test_advisory_mode_computes_the_decision_but_stays_a_comment():
    out = settle(_review(findings=[_f("high")]), [])
    assert out.decision == "rejected"
    assert review_event(out, "advisory") == "comment"
    assert review_event(out, "blocking") != "comment"


# ── real conditions: local_flow, a real repo and branch, real gates, a faked model and forge ────

class _Reviewer:
    def __init__(self, *verdicts):
        self.verdicts, self.calls = list(verdicts), 0

    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        v = self.verdicts[min(self.calls, len(self.verdicts) - 1)]
        self.calls += 1
        return v


class _Agent:
    def __init__(self):
        self.briefs: list[str] = []

    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "feature.py").write_text("VALUE = 42\n")
        return AgentRunResult(ok=True, cost_usd=0.01, actions=["Edit: feature.py"])

    def repair(self, *, sandbox, workspace, context, failure_log, **_):
        self.briefs.append(failure_log)
        (workspace.path / "feature.py").write_text("VALUE = 43  # wired in\n")
        return AgentRunResult(ok=True, cost_usd=0.01, actions=["Edit: feature.py"])


def _flow(repo, tmp_path, reviewer, agent, *, attempts=1, mode="blocking"):
    forge = spine.FakeForge()
    project = Project(name="testbed", repo_path=str(repo),
                      tracker=ProviderRef(kind="github", repo="testbed/app"))

    def card(issue):
        ticket = Ticket(id=f"#{issue}", title="feature", objective="add x", repo="o/app",
                        acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])
        manifest = Manifest(validate={"test": "true"}, review_mode=mode,
                            review_repair_max_attempts=attempts)
        runner = spine._runner(repo, spine.FakeTracker(ticket), manifest, tmp_path,
                               reviewer=reviewer, agent=agent, forge=forge)
        runner.project = project
        return runner.run(f"#{issue}")

    flow = run_flow(seed_title="card", seed_body="add x",
                    sizer=lambda *_: {"verdict": "fit", "reasons": "one change"}, code=card)
    return flow, forge


def test_an_in_scope_high_finding_is_repaired_once_and_a_clean_re_review_opens_the_pr(
        repo, tmp_path):
    blocking = _review(findings=[_f("high", file="feature.py", line=1)])
    cited = [AcceptanceCheck(criterion="feature.py exists", status="passed",
                             evidence="gate:test — the suite ran it")]
    clean = _review(findings=[_f("low")], acceptance=cited)
    reviewer, agent = _Reviewer(blocking, clean), _Agent()

    flow, forge = _flow(repo, tmp_path, reviewer, agent)

    result = next(iter(flow.coded.values()))
    assert reviewer.calls == 2
    assert len(agent.briefs) == 1 and "a high finding" in agent.briefs[0]
    assert result.review.decision == "approved_with_findings"
    assert result.state is JobState.PR_OPEN
    assert "Review — approved_with_findings" in forge.opened["body"]


def test_when_the_repair_is_exhausted_the_pr_opens_with_the_computed_decision(repo, tmp_path):
    still = _review(findings=[_f("high", file="feature.py", line=1)])
    reviewer, agent = _Reviewer(still, still), _Agent()

    flow, forge = _flow(repo, tmp_path, reviewer, agent)

    result = next(iter(flow.coded.values()))
    assert len(agent.briefs) == 1 and reviewer.calls == 2
    assert result.review.decision == "rejected" and result.state is JobState.PR_OPEN
    # held as NOT VERIFIED (nothing executed the criterion), with the computed decision and finding
    assert ("NOT VERIFIED (computed rejected; the reviewer said approved_with_findings"
            in forge.opened["body"])
    assert "a high finding" in forge.opened["body"]
    assert forge.reviews[-1]["event"] != "approve"


def test_an_out_of_scope_finding_is_not_in_the_repair_brief(repo, tmp_path):
    mixed = _review(findings=[_f("high", file="feature.py"),
                              Finding(severity="medium", description="elsewhere", in_scope=False)])
    reviewer, agent = _Reviewer(mixed, _review("approved")), _Agent()

    _flow(repo, tmp_path, reviewer, agent)

    assert "elsewhere" not in agent.briefs[0] and "a high finding" in agent.briefs[0]


def test_a_computed_decision_that_differs_from_the_models_word_shows_both_in_the_body():
    from beeverforge.contracts import ValidationResult
    from beeverforge.orchestrator.machine import _review_lines
    ran = [ValidationResult(name="test", command="true", exit_code=0, passed=True)]
    cited = [AcceptanceCheck(criterion="c", status="passed", evidence="gate:test — ran")]
    out = settle(_review(findings=[_f("high")], acceptance=cited), ran)
    assert "rejected (score 70, the reviewer said approved_with_findings)" in _review_lines(out)[0]
    same = settle(_review(findings=[_f("low")], acceptance=cited), ran)
    assert "the reviewer said" not in _review_lines(same)[0]


def test_a_criterion_failed_alone_runs_the_repair_and_the_brief_names_it(repo, tmp_path):
    failed = _review("approved", acceptance=[AcceptanceCheck(
        criterion="feature.py is wired into the CLI", status="failed", evidence="no caller")])
    reviewer, agent = _Reviewer(failed, _review("approved")), _Agent()

    flow, _ = _flow(repo, tmp_path, reviewer, agent)

    result = next(iter(flow.coded.values()))
    assert len(agent.briefs) == 1 and reviewer.calls == 2
    assert "feature.py is wired into the CLI" in agent.briefs[0]
    assert result.state is JobState.PR_OPEN


def test_a_failed_criterion_with_only_an_out_of_scope_finding_briefs_the_criterion_alone(
        repo, tmp_path):
    failed = _review("approved", findings=[_f("high", in_scope=False)], acceptance=[
        AcceptanceCheck(criterion="feature.py is wired into the CLI", status="failed",
                        evidence="no caller")])
    reviewer, agent = _Reviewer(failed, _review("approved")), _Agent()

    _flow(repo, tmp_path, reviewer, agent)

    assert len(agent.briefs) == 1
    assert "feature.py is wired into the CLI" in agent.briefs[0]
    assert "a high finding" not in agent.briefs[0]


def test_a_model_rejection_whose_findings_are_all_out_of_scope_is_still_repaired(repo, tmp_path):
    rejected = _review("rejected", findings=[_f("high", in_scope=False)])
    reviewer, agent = _Reviewer(rejected, _review("approved")), _Agent()

    _flow(repo, tmp_path, reviewer, agent)

    assert len(agent.briefs) == 1 and reviewer.calls == 2


def test_advisory_mode_runs_no_repair_when_the_decision_computes_to_rejected(repo, tmp_path):
    reviewer, agent = _Reviewer(_review(findings=[_f("high")])), _Agent()

    flow, forge = _flow(repo, tmp_path, reviewer, agent, mode="advisory")

    result = next(iter(flow.coded.values()))
    assert result.review.decision == "rejected"
    assert agent.briefs == [] and reviewer.calls == 1
    assert forge.reviews[-1]["event"] == "comment"
