"""A merge that waits for a person says what releases it, and which criterion nothing verified."""

from __future__ import annotations

import pytest

from beeverforge.contracts.manifest import Manifest
from beeverforge.contracts.review import AcceptanceCheck, ReviewResult
from beeverforge.contracts.run import MergeHold, RunResult, ValidationResult
from beeverforge.orchestrator import merge_policy
from beeverforge.review import holds


def test_the_criterion_nothing_verified_is_named_with_what_releases_it():
    review = ReviewResult(decision="approved", score=1, summary="", evidence_checked=True,
                          acceptance=[
                              AcceptanceCheck(criterion="1. listed", status="passed",
                                              executed_by="test"),
                              AcceptanceCheck(criterion="2. exported", status="passed")])
    passed = ValidationResult(name="test", command="pytest", exit_code=0, passed=True)
    result = RunResult(ticket_id="7", state="pr_open", review=review, validations=[passed])

    hold = merge_policy.hold_of(Manifest(merge_policy="auto"), result)

    assert (hold.kind, hold.what) == ("not-verified", ["2"])
    assert holds.said(hold, "en") == (
        "1 of its 2 criteria were checked by nothing that ran (2); to release it: a check the "
        "project runs executes what is unproven, or a person merges it")
    assert "(2); para liberar:" in holds.said(hold, "pt-BR")


@pytest.mark.parametrize("kind", [k for k in (*holds.KINDS, *holds.OF_A_SESSION,
                                              holds.NOT_DECIDED_AGAIN) if k != "policy"])
def test_every_hold_says_what_releases_it_in_both_languages(kind):
    hold = MergeHold(kind=kind, what=["x"], n=1, total=2)
    for language, words in (("en", "; to release it: "), ("pt-BR", "; para liberar: ")):
        said = holds.said(hold, language)
        assert words in said and "merge." not in said and "{" not in said, said


def test_a_push_after_the_review_says_what_releases_it():
    hold = MergeHold(kind=holds.AFTER_A_PASS, what=["asked"])
    said = holds.said(hold, "en")
    assert said.endswith("; to release it: a person reads the change and merges it"), said
