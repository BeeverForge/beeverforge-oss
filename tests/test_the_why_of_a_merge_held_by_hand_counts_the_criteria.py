"""What holds a merge is said as what holds it: a criterion a person verifies by hand is not the
project's merge policy.

SEEN ON A LIVE CHECK: a card's change had one criterion proven by reading and one to be verified by
a person (accepted). Its pull request said "acceptance criteria: 1 passed, 1 unknown", the card said
it waited for a person to verify criterion 2 by hand — and the list of what holds the product said
only "the project's merge policy leaves this merge to a person", on a project whose policy is
`auto`. THE RULE: the why counts the criteria as the pull request's own comment does, and names what
holds the merge — the criterion verified by hand, a failed criterion, or the policy only when the
policy is what holds it.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from beeverforge.product.voice import _pick
from beeverforge.review import verdict as rv
from beeverforge.techlead import comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)
from tests.test_every_blocker_of_a_product_is_one_list import (
    _at_its_merge,
    _card,
    _of,
)

BY_HAND = {"decision": "approve", "evidence_checked": True, "acceptance": [
    {"criterion": "the summary names every rule", "status": "passed", "proof": "reading"},
    {"criterion": "a person sees the export", "status": "unknown", "proof": "manual-verify"}]}
WHOLE = {"decision": "approve", "evidence_checked": True, "acceptance": [
    {"criterion": "it can be seen", "status": "passed", "executed_by": "test", "proof": "test"}]}


def test_THE_CHECK_the_why_counts_the_criteria_and_names_the_one_verified_by_hand():
    words = _pick(comments._SAID, "en")
    said = comments._the_reviews_reason(BY_HAND, words)
    assert said == ("1 of 2 criteria passed; criterion 2 waits for a person to verify it by hand")
    assert said != words["review_merge"]


def test_several_criteria_by_hand_are_named_together():
    review = {"decision": "approve", "acceptance": [
        {"criterion": "a", "status": "passed", "proof": "reading"},
        {"criterion": "b", "status": "unknown", "proof": "manual-verify"},
        {"criterion": "c", "status": "unknown", "proof": "manual-verify"},
        {"criterion": "d", "status": "unknown", "proof": "manual-verify"}]}
    assert rv.criteria(review)["by_hand_at"] == [2, 3, 4]
    assert comments._the_reviews_reason(review, _pick(comments._SAID, "en")) == (
        "1 of 4 criteria passed; criteria 2, 3 and 4 wait for a person to verify them by hand")


def test_it_is_said_in_portuguese_through_the_same_catalogue():
    said = comments._the_reviews_reason(BY_HAND, _pick(comments._SAID, "pt-BR"))
    assert said == "1 de 2 critérios passaram; o critério 2 espera uma pessoa verificá-lo à mão"


def test_the_policy_is_named_only_when_the_policy_is_what_holds_it():
    words = _pick(comments._SAID, "en")
    assert comments._the_reviews_reason(WHOLE, words) == words["review_merge"]
    failed = {"decision": "reject", "acceptance": [
        {"criterion": "a", "status": "failed"},
        {"criterion": "b", "status": "unknown", "proof": "manual-verify"}]}
    assert comments._the_reviews_reason(failed, words) == words["rejected"].format(n=1, total=2)


def test_the_list_of_what_holds_the_product_says_it_too(deployment):
    card = _card(deployment, "Export the report")
    [item] = _of(deployment, _at_its_merge(card, BY_HAND)).items
    assert item.why == ("1 of 2 criteria passed; criterion 2 waits for a person to verify it by "
                        "hand."), item.why
    [item] = _of(deployment, _at_its_merge(card, BY_HAND), language="pt-BR").items
    assert "critério 2 espera uma pessoa" in item.why
