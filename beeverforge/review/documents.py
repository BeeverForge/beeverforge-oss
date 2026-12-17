"""No criterion is passed on a product document the review could not read (2026-12-13).

THE REVIEW PASSED WHAT IT COULD NOT CHECK. A design record quoted a note a person had shared; the
review was not shown the note, wrote that it could not check the detail, and passed the criterion
that says what the note says. The documents a card cites are handed to every review now
(`ReviewInput.documents`); this decides what happens to a criterion when one of them could not be
read: a `passed` that needs it is `unknown`, which holds the plan (`review/plan.py`) instead of
merging on a reading that did not happen.

THE PLATFORM DECIDES IT, NOT THE MODEL'S WORD, by what the card says each criterion relies on:

  a criterion that says what it `needs`   only when one of those is the unread document
  a reading, or one with no proof fixed   any document of the card that could not be read: its
                                          proof is a person's or a model's reading, and nothing
                                          says it needed none of them
  any other proof (a test, a gate, …)     only when its own words name the document: what executed
                                          it needs no document
  a document the card only names in its   only the criterion whose own words name it, whatever its
  words, and does not declare             proof: one mentioned in passing holds nothing else

PURE: a `ReviewResult`, the card's criteria and the documents in; a `ReviewResult` out.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import PurePosixPath

from beeverforge.contracts import ReviewResult
from beeverforge.contracts.criteria import READING, parse


def needed(criterion, unread: Sequence) -> list:
    """The documents of `unread` this criterion's proof needs, by the module's table."""
    text = str(getattr(criterion, "text", "") or "").lower()
    named = [d for d in unread if d.path.lower() in text
             or PurePosixPath(d.path).name.lower() in text]
    needs = getattr(criterion, "needs", None)
    if needs is not None:
        said = [str(n).lower() for n in needs]
        return named + [d for d in unread
                        if d not in named and any(d.path.lower() in n for n in said)]
    proof = parse(getattr(criterion, "verified_by", None))
    if proof is not None and proof.kind != READING:
        return named
    return [d for d in unread if d.declared or d in named]


def without_the_unread(review: ReviewResult, criteria: Sequence, documents: Sequence,
                       held: set[int] | None = None) -> ReviewResult:
    """`review` with every criterion it passed and whose proof needs a document that could not be
    read left `unknown`, its evidence naming the document, why, and what the review had said. A
    criterion it found unmet, or could not judge, stands. `held`, when given, receives the indexes
    (from 0) left unknown for it."""
    from beeverforge.review.plan import checks_by_criterion

    unread = [d for d in documents if d.unread]
    if not unread:
        return review
    changed: dict[int, object] = {}
    for i, check in checks_by_criterion(review, [c.text for c in criteria]).items():
        lacks = needed(criteria[i], unread)
        if check.status != "passed" or not lacks:
            continue
        named = "; ".join(f"`{d.path}` ({d.unread})" for d in lacks)
        changed[id(check)] = check.model_copy(update={
            "status": "unknown", "evidence":
                f"not read: its proof needs {named}, which this review could not read"
                + (f". The review had said: {check.evidence}" if check.evidence else "")})
        if held is not None:
            held.add(i)
    if not changed:
        return review
    return review.model_copy(update={"acceptance": [changed.get(id(c), c)
                                                    for c in review.acceptance]})
