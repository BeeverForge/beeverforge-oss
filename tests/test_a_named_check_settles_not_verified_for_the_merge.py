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
