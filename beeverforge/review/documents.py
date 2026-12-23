"""No criterion is passed on a product document the review could not read (2026-12-13).

THE REVIEW PASSED WHAT IT COULD NOT CHECK. A design record quoted a note a person had shared; the
review was not shown the note, wrote that it could not check the detail, and passed the criterion
that says what the note says. The documents a card cites are handed to every review now
(`ReviewInput.documents`); this decides what happens to a criterion when one of them could not be
read: a `passed` that needs it is `unknown`, which holds the plan (`review/plan.py`) instead of
merging on a reading that did not happen. A DOCUMENT SHOWN IN PART IS ONE OF THEM: the review is
told that what rests on the rest is `unknown`, and a model that answered `passed` all the same was
believed, on text it never saw.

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
from beeverforge.observability.limits import left_out


def why_not_read(document) -> str:
    """Why `document` was not read whole: what kept it from the review, or how much it left out."""
    return document.unread or left_out(len(document.text), len(document.text) + document.left_out)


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


def held_by_a_limit(review: ReviewResult, criteria: Sequence, documents: Sequence) -> list[int]:
    """The criteria (from 0) `review` could not judge whose proof needs what a limit kept from it: a
    document shown in part, or one there was no room for. One nobody could open is not a limit's."""
    from beeverforge.review.plan import checks_by_criterion

    cut = [d for d in documents if d.left_out]
    if not cut:
        return []
    judged = checks_by_criterion(review, [c.text for c in criteria])
    return [i for i in sorted(judged) if judged[i].status == "unknown" and needed(criteria[i], cut)]


def without_the_unread(review: ReviewResult, criteria: Sequence, documents: Sequence,
                       held: set[int] | None = None) -> ReviewResult:
    """`review` with every criterion it passed and whose proof needs a document that could not be
    read, or was read in part, left `unknown`, its evidence naming the document, why, and what the
    review had said. A criterion it found unmet, or could not judge, stands. `held`, when given,
    receives the indexes (from 0) left unknown for it."""
    from beeverforge.review.plan import checks_by_criterion

    unread = [d for d in documents if d.unread or d.left_out]
    if not unread:
        return review
    changed: dict[int, object] = {}
    for i, check in checks_by_criterion(review, [c.text for c in criteria]).items():
        lacks = needed(criteria[i], unread)
        if check.status != "passed" or not lacks:
            continue
        named = "; ".join(f"`{d.path}` ({why_not_read(d)})" for d in lacks)
        changed[id(check)] = check.model_copy(update={
            "status": "unknown", "evidence":
                f"not read: its proof needs {named}, which this review could not read whole"
                + (f". The review had said: {check.evidence}" if check.evidence else "")})
        if held is not None:
            held.add(i)
    if not changed:
        return review
    return review.model_copy(update={"acceptance": [changed.get(id(c), c)
                                                    for c in review.acceptance]})
