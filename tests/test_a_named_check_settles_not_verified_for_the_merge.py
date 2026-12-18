"""#1200 — a project can name the required check that verifies a change, and its pass on the head
commit settles NOT VERIFIED for the merge; nothing else it says moves any other hold.

The policy half: `should_auto_merge(..., check_settles=True)` is asked by the merge watch once the
named check has passed on the head. With no check named, NOT VERIFIED still goes to a person.
"""

from __future__ import annotations

import pytest

from beeverforge.contracts import Component, Manifest, ReviewResult, RunResult, ValidationResult
from beeverforge.contracts.review import AcceptanceCheck
from beeverforge.orchestrator.merge_policy import should_auto_merge
from beeverforge.review.evidence import settle

NAMED = "opus/semantic-review"
_PASS = [ValidationResult(name="test", command="t", exit_code=0, passed=True)]


def _not_verified_review(decision: str = "approved_with_findings") -> ReviewResult:
    return settle(
        ReviewResult(decision=decision, score=80, summary="read only",
                     acceptance=[AcceptanceCheck(criterion="it works", status="unknown",
                                                 evidence="nothing ran it")]),
        _PASS and [ValidationResult(name="test", command="t", exit_code=0, passed=True)])


def _result(**kw) -> RunResult:
    base = dict(ticket_id="#1", state="pr_open", validations=_PASS, review=_not_verified_review())
    base.update(kw)
    return RunResult(**base)


def _manifest(**kw) -> Manifest:
    return Manifest(merge_policy="auto", review_mode="blocking", **kw)


def test_the_premise_the_review_is_not_verified():
    from beeverforge.review.verdict import not_verified

    assert not_verified(_not_verified_review().model_dump())


def test_with_no_check_named_not_verified_goes_to_a_person_even_if_a_pass_is_claimed():
    assert should_auto_merge(_manifest(), _result(), check_settles=True) is False


def test_without_the_check_passing_a_named_check_does_not_settle():
    assert should_auto_merge(_manifest(merge_verified_by=NAMED), _result()) is False


def test_a_named_check_that_passed_settles_not_verified():
    assert should_auto_merge(_manifest(merge_verified_by=NAMED), _result(),
                             check_settles=True) is True


@pytest.mark.parametrize("what,result", [
    ("a rejected blocking review", _result(review=_not_verified_review("rejected"))),
    ("a protected path", _result(protected_hits=[".beeverforge/project.yaml"])),
    ("a hard suppression", _result(added_suppressions=["noqa"])),
    ("a failed validation", _result(validations=[ValidationResult(
        name="test", command="t", exit_code=1, passed=False)])),
])
def test_what_a_check_cannot_settle_still_goes_to_a_person(what, result):
    assert should_auto_merge(_manifest(merge_verified_by=NAMED), result,
                             check_settles=True) is False, what


def test_a_high_risk_component_still_goes_to_a_person():
    manifest = _manifest(merge_verified_by=NAMED,
                         components={"pay": Component(path="pay/", stack="python", risk="high")})
    assert should_auto_merge(manifest, _result(touched_components=["pay"]),
                             check_settles=True) is False


# ── a result with a plan (proof at the source): the check settles what the plan could not verify ──

BEHAVIOUR = "The refund endpoint returns 404 for an unknown order"
CONTENT = "The record states how a refund is reversed"


def _planned(proofs, statuses, **kw) -> RunResult:
    criteria = [BEHAVIOUR, CONTENT][:len(proofs)]
    review = ReviewResult(decision="approved", score=90, summary="read", acceptance=[
        AcceptanceCheck(criterion=criteria[i], status=s) for i, s in enumerate(statuses)])
    base = dict(ticket_id="#1", state="pr_open", validations=_PASS, review=review,
                proofs=list(proofs), criteria=criteria, tests_changed=True)
    base.update(kw)
    return RunResult(**base)


#: what the plan could not verify: a `test` proof with no test in the change, a reading the
#: review did not answer
_UNVERIFIED_PLANS = {
    "a test proof with no test": _planned(["test"], ["unknown"], tests_changed=False),
    "a reading nobody answered": _planned(["test", "reading"], ["passed", "unknown"]),
}


@pytest.mark.parametrize("what", sorted(_UNVERIFIED_PLANS))
def test_the_premise_the_plan_holds_what_it_could_not_verify(what):
    from beeverforge.orchestrator.merge_policy import the_plan_holds

    assert the_plan_holds(_UNVERIFIED_PLANS[what]), what
    assert should_auto_merge(_manifest(), _UNVERIFIED_PLANS[what]) is False, what


@pytest.mark.parametrize("what", sorted(_UNVERIFIED_PLANS))
def test_a_named_check_that_passed_settles_what_the_plan_could_not_verify(what):
    assert should_auto_merge(_manifest(merge_verified_by=NAMED), _UNVERIFIED_PLANS[what],
                             check_settles=True) is True, what


@pytest.mark.parametrize("what", sorted(_UNVERIFIED_PLANS))
def test_the_plans_hold_needs_both_a_named_check_and_its_pass(what):
    result = _UNVERIFIED_PLANS[what]
    assert should_auto_merge(_manifest(), result, check_settles=True) is False, what
    assert should_auto_merge(_manifest(merge_verified_by=NAMED), result) is False, what


@pytest.mark.parametrize("what,result", [
    ("a criterion the review found not met", _planned(["test", "reading"], ["passed", "failed"])),
    ("a declared manual verification", _planned(["test", "manual-verify"], ["passed", "unknown"])),
])
def test_what_the_plan_holds_for_a_person_no_check_settles(what, result):
    assert should_auto_merge(_manifest(merge_verified_by=NAMED), result,
                             check_settles=True) is False, what


# ── what the merge watch asks before a poll carries the result (`a_check_may_settle`) ────────────

def _verified() -> RunResult:
    review = ReviewResult(decision="approved", score=95, summary="ran it", acceptance=[
        AcceptanceCheck(criterion="it works", status="passed", executed_by="test")])
    return _result(review=review)


@pytest.mark.parametrize("what,result", [
    ("a review that could not verify, on a result from before proofs", _result()),
    *[pytest.param(what, r, id=what) for what, r in _UNVERIFIED_PLANS.items()],
])
def test_a_check_may_settle_what_the_factory_could_not_verify(what, result):
    from beeverforge.orchestrator.merge_policy import a_check_may_settle

    assert a_check_may_settle(result) is True, what


@pytest.mark.parametrize("what,result", [
    ("a change the review verified", _verified()),
    ("no review at all", _result(review=None)),
    ("a criterion the review found not met", _planned(["test", "reading"], ["passed", "failed"])),
    ("a declared manual verification", _planned(["test", "manual-verify"], ["passed", "unknown"])),
])
def test_a_check_may_not_settle_what_is_verified_or_a_persons(what, result):
    """Nothing here is held by NOT VERIFIED alone, so no poll carries the result for it."""
    from beeverforge.orchestrator.merge_policy import a_check_may_settle

    assert a_check_may_settle(result) is False, what


def test_a_check_may_not_settle_a_plan_that_holds_nothing():
    from beeverforge.orchestrator.merge_policy import a_check_may_settle, the_plan_holds

    verified = _planned(["test"], ["passed"])
    assert not the_plan_holds(verified), "the premise: the plan verified it"
    assert a_check_may_settle(verified) is False


def test_a_check_may_not_settle_a_reading_verified_by_being_read():
    """Nothing executed a reading, so the review's stance says NOT VERIFIED; reading it against the
    criterion is its proof (K8), and the policy merges it without any check."""
    from beeverforge.orchestrator.merge_policy import a_check_may_settle, verified_in_its_kind

    review = settle(ReviewResult(decision="approved", score=95, summary="read", acceptance=[
        AcceptanceCheck(criterion=CONTENT, status="passed", evidence="read the record")]), _PASS)
    read = _result(review=review, reading_criteria=[CONTENT])
    assert verified_in_its_kind(read), "the premise: verified in its kind"
    assert a_check_may_settle(read) is False
