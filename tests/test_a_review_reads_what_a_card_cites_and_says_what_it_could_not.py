"""A card that delivers only documents was held for ever on a criterion nobody could judge.

Its cited documents were cut at 12,000 characters each and 60,000 together; five design records and
a requirement came to more than the room, the last record a criterion needs was said as not read,
and the platform turned that criterion's `passed` into `unknown` on every attempt. The hold said
"7 passed, 1 unknown" and never which criterion, or why, so nobody could diagnose it.

Now the bound holds what such a card cites (and is a setting), and a hold names each criterion it
could not judge with the platform's reason.
"""

# ruff: noqa: F811 — the fixtures are imported to be used by name
from __future__ import annotations

import types

import pytest

from beeverforge.contracts.review import AcceptanceCheck, ReviewResult
from beeverforge.review.documents import without_the_unread
from beeverforge.review.verdict import headline, line, of_result
from beeverforge.runtime import product_material as pm
from tests.test_every_review_reads_the_documents_the_card_cites import (  # noqa: F401
    NOTE,
    _cited,
    _write,
    context,
    git_bed,
)

BIG = [f"design-records/{n:04d}-big.md" for n in (1, 2, 3, 4, 5)]
NEEDED = "design-records/0016-late.md"
CRITERION = "The record agrees with the late record."


def _card(big=BIG):
    from beeverforge.contracts import Ticket
    from beeverforge.contracts.ticket import AcceptanceCriterion

    return Ticket(id="#31", title="Design record", repo="acme/shop", raw="", objective="Write it.",
                  relevant_docs=[NOTE, *big],
                  acceptance_criteria=[AcceptanceCriterion(text=CRITERION, verified_by="reading",
                                                           needs=[f"context:{NEEDED}"])])


def _fill(context):
    for path in BIG:
        _write(context, path, "x" * 19_000)  # each shown at 12,000 before, so 60,000 with the one a criterion needs after them
    _write(context, NEEDED, "y" * 9_000)


def _held(card, read):
    review = ReviewResult(decision="approved", score=90, acceptance=[
        AcceptanceCheck(criterion=f"1. {CRITERION}", status="passed", evidence="read it")])
    return without_the_unread(review, card.acceptance_criteria, read).acceptance[0]


def test_the_documents_a_card_cites_fit_by_default(context, tmp_path, monkeypatch):
    _fill(context)
    for name in ("BEEVERFORGE_REVIEW_DOCUMENT_MAX", "BEEVERFORGE_REVIEW_DOCUMENTS_MAX"):
        monkeypatch.delenv(name, raising=False)
    card = _card()

    read = _cited(tmp_path, card)

    assert not any(d.unread for d in read)
    assert _held(card, read).status == "passed"


def test_the_old_bounds_leave_the_last_document_unread(context, tmp_path, monkeypatch):
    """The rule past the bound is unchanged: unread, and the criterion that needs it unknown."""
    _fill(context)
    monkeypatch.setenv("BEEVERFORGE_REVIEW_DOCUMENT_MAX", "12000")
    monkeypatch.setenv("BEEVERFORGE_REVIEW_DOCUMENTS_MAX", "50000")
    card = _card(BIG[:4])

    read = _cited(tmp_path, card)

    assert [d.path for d in read if d.unread] == [NEEDED]
    held = _held(card, read)
    assert held.status == "unknown" and NEEDED in held.evidence


@pytest.mark.parametrize("bad", ["", "lots", "0", "-5", "1.5"])
def test_a_bound_that_is_no_positive_number_is_the_default(context, tmp_path, monkeypatch, bad):
    _fill(context)
    monkeypatch.setenv("BEEVERFORGE_REVIEW_DOCUMENT_MAX", bad)
    monkeypatch.setenv("BEEVERFORGE_REVIEW_DOCUMENTS_MAX", bad)

    read = _cited(tmp_path, _card())

    assert not any(d.unread for d in read)
    assert pm._review_bound("BEEVERFORGE_REVIEW_DOCUMENT_MAX", 40_000) == 40_000


def test_the_defaults_are_what_a_card_of_records_needs():
    assert pm.REVIEW_DOCUMENT_MAX == 40_000 and pm.REVIEW_DOCUMENTS_MAX == 240_000


# ── the hold names the criterion and why ───────────────────────────────────────────────────────

WHY = ("not read: its proof needs `design-records/0016-late.md` (it is past what one review is "
       "shown of the documents a card cites), which this review could not read")


def _result(status="unknown", evidence=WHY):
    checks = [AcceptanceCheck(criterion=f"{n}. Criterion number {n}", status="passed")
              for n in (1, 2, 3, 4)]
    checks.append(AcceptanceCheck(criterion="5. The record agrees with the late record",
                                  status=status, evidence=evidence))
    return types.SimpleNamespace(review=ReviewResult(decision="approved", score=90,
                                                     acceptance=checks),
                                 validations=[], added_suppressions=[])


def test_the_verdict_carries_the_reason_a_criterion_was_not_passed():
    verdict = of_result(_result())

    assert verdict["acceptance"][4]["evidence"].startswith("not read: its proof needs")
    assert "evidence" not in verdict["acceptance"][0]


def test_the_hold_names_the_criterion_its_start_and_why():
    points = headline(of_result(_result()))["points"]

    said = next(p for p in points if p.startswith("criterion 5 could not be judged"))
    assert "The record agrees with the late record" in said and "design-records/0016" in said
    assert "past what one review is shown" in said
    assert points.index(said) < points.index("acceptance criteria: 4 passed, 1 unknown")


def test_unmet_comes_before_unknown_and_unknown_is_bounded():
    result = _result(status="failed", evidence="")
    checks = list(result.review.acceptance) + [
        AcceptanceCheck(criterion=f"{n}. Open {n}", status="unknown", evidence="e" * 900)
        for n in (6, 7, 8)]
    result.review = result.review.model_copy(update={"acceptance": checks})

    points = headline(of_result(result))["points"]

    assert points[0].startswith("criterion NOT met")
    unknown = [p for p in points if "could not be judged" in p]
    assert len(unknown) == 3 and "1 more" in unknown[-1] and all(len(p) < 460 for p in unknown)
    assert points[-1].startswith("acceptance criteria")


def test_the_tech_leads_line_says_which_criterion_could_not_be_judged():
    said = line(of_result(_result()))

    assert "criterion 5 could not be judged" in said and "design-records/0016" in said


def test_a_reason_longer_than_the_gate_item_carries_is_cut():
    from beeverforge.review.verdict import _criteria_points

    points = _criteria_points({"acceptance": [
        {"criterion": "A" * 400, "status": "unknown", "evidence": "why " * 400}]})

    assert len(points[0]) < 520 and "was cut here" in points[0] and points[0].startswith("criterion 1 could not be judged: AAAA")


def test_the_sentence_a_documents_only_delivery_holds_with_names_the_criterion_and_why():
    """`_deliver_documents` and the code path both say the review through `_review_sentence`."""
    from beeverforge.orchestrator.machine import _review_sentence

    said = _review_sentence(_result())

    assert "criterion 5 could not be judged: 5. The record agrees" in said
    assert "design-records/0016" in said
