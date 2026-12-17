"""A criterion the review proved by reading is proven on every surface that reads the merge.

SEEN ON A LIVE CHECK: a card's pull request said of its two criteria "1 passed, 1 unknown" — one a
reading the review found met, one a test nothing ran. The list of what holds the product said, of
the same card: "None of its 2 criteria could be executed before the merge". The merge gate's
readers (the list, the Tech Lead's reply at the gate, the merge a person authorised) read the
`verdict` query's projection (`review.verdict.of_result`), and the projection left each
criterion's proof out: a criterion proved by reading read there as one nothing verified.

THE RULE, held here: the projection carries each criterion's proof, so the tally it gives is the
full review's own (`review.verdict.criteria`), and what is said of the same card is one reading.
A verdict settled before proofs carries none, and is read as it always was.
"""

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.contracts.review import AcceptanceCheck, ReviewResult
from beeverforge.product.voice import _pick
from beeverforge.review import verdict as rv
from beeverforge.techlead import comments

READ = "The summary names every price rule of 2026"
TESTED = "The export of the summary passes its test"


def _result(*, proofs: bool = True):
    review = ReviewResult(decision="approved", score=90, evidence_checked=True, acceptance=[
        AcceptanceCheck(criterion=READ, status="passed", proof="reading" if proofs else None),
        AcceptanceCheck(criterion=TESTED, status="unknown", proof="test" if proofs else None)])
    return SimpleNamespace(review=review, validations=[], added_suppressions=[])


def _tally(verdict: dict) -> dict:
    counted = rv.criteria(verdict)
    return {k: counted[k] for k in ("total", "verified", "read", "unread", "after_merge",
                                    "by_hand", "unverified")}


def test_THE_CHECK_the_gates_readers_say_one_of_two_could_not_run_never_none():
    projected = rv.of_result(_result())
    words = _pick(comments._SAID, "en")

    said = comments._the_reviews_reason(projected, words)
    assert said == words["some_ran"].format(n=1, total=2), said
    assert comments.what_is_missing(projected, "en") == said


def test_the_projection_counts_what_the_full_review_counts():
    result = _result()
    projected = rv.of_result(result)

    assert [c.get("proof") for c in projected["acceptance"]] == ["reading", "test"]
    assert _tally(projected) == _tally(result.review.model_dump())
    assert rv.not_verified(projected) == rv.not_verified(result.review.model_dump())


def test_a_verdict_settled_before_proofs_is_read_as_it_always_was():
    projected = rv.of_result(_result(proofs=False))
    words = _pick(comments._SAID, "en")

    assert comments._the_reviews_reason(projected, words) == words["none_ran"].format(total=2)
