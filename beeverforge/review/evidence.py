"""Which acceptance criteria something EXECUTED — decided by the platform, not the reviewer (#447).

MEASURED ON A LIVE PULL REQUEST. The review of a CSS fix wrote, in its own summary, that the only
evidence for every acceptance criterion was a Playwright spec "never actually executed by any
CI/validate gate, so the PASS results … don't include proof the fix works in a live browser — only
code-level reasoning does". It decided `approved_with_findings`, the platform said "Review approved
it", and the requester was told "the automatic review approved it". The requester resized the
window and the toolbar was still cut off.

The reviewer is asked to cite the gate that executed a criterion's evidence as `gate:<name>`. This
module checks that citation against the gates that actually ran on the attempt, and keeps the name
only when the gate ran and passed. Anything else — no citation, a gate that did not run, a gate
that failed, a gate that could not run — leaves `executed_by` empty, and the stance is computed
from that (`review/verdict.py::headline`), never from the reviewer's decision word.

PURE: a `ReviewResult` and the attempt's `ValidationResult`s in, a `ReviewResult` out.
"""

from __future__ import annotations

import re

from beeverforge.contracts import ReviewResult, ValidationResult
from beeverforge.contracts.criteria import GATE_NAME
from beeverforge.contracts.review import not_a_verdict

#: How the reviewer cites a gate in `evidence`. A bare gate name is not a citation: gates are
#: called `test`, `lint`, `type`, and those words appear in every sentence about code.
CITATION = re.compile(rf"\bgate:\s*`?({GATE_NAME})`?", re.IGNORECASE)


def _the_gate_of(said: str, gates) -> str:
    """The longest head of `said`, cut at its colons, that is one of `gates`; `said` whole where
    none is. A review writes a test after its gate (`gate:test:test_rounds`), and a project may
    call a gate `test:web`: which one it is, only the names of the gates can say."""
    parts = said.split(":")
    heads = (":".join(parts[:n]) for n in range(len(parts), 0, -1))
    return next((h for h in heads if h in gates), said)


def cited(evidence: str | None, gates=()) -> list[str]:
    """The gate names `evidence` cites, in order, lower-cased, each read among `gates`, the ones
    that ran (`_the_gate_of`). THE FULL STOP OF THE SENTENCE IS NOT
    OF THE NAME: "executed by gate:test." was read as a gate called `test.`, which never ran, so a
    criterion its tests had executed held the merge for a person (seen on a real stop)."""
    return [_the_gate_of(m.group(1).rstrip(".-").lower(), gates)
            for m in CITATION.finditer(evidence or "")]


def settle(review: ReviewResult, validations: list[ValidationResult], *,
           proofs: list[str] | None = None, criteria: list[str] | None = None,
           tests_changed: bool | None = None, test_gates: list[str] | None = None,
           named=None, files_limited: bool = False) -> ReviewResult:
    """`review` with each criterion's `executed_by` set from the gates that ran, and
    `evidence_checked` true. A criterion's own `executed_by` is never trusted: it is recomputed
    here, so a reviewer that writes the field itself gains nothing by it.

    THE PLAN IS VERIFIED, NOT JUDGED (proof at the source). Handed each criterion's `proofs` (as
    the card spells them, in the order of its `criteria`), a check the review mapped to a criterion
    carries that criterion's proof, and its execution is the PLAN's, not the reviewer's citation:
    a `test` is executed when every gate passed and the tests `named` for it are there and run
    (`plan.the_named_test`) — or, for a job begun before names were asked for (None), when the
    change adds or changes a test (`tests_changed`), by the gates that run tests; a `gate:<name>`
    when that gate ran and passed — and on a card that limits its files (`files_limited`,
    `plan.verify`) a `test` nobody named a test for by the gates alone;
    a reading, an after-merge observation and a person's verification are executed by nothing. A
    check the review did not map to a criterion is settled by its citation, as before."""
    from beeverforge.contracts.criteria import GATE, TEST, parse
    from beeverforge.review.plan import checks_by_criterion, no_room_for_one, the_named_test

    passed = {v.name.lower(): v.name for v in validations or []
              if v.passed and not v.unrunnable}
    ran_here = {v.name.lower() for v in validations or []}
    blocking = [v for v in validations or [] if not getattr(v, "advisory", False)]
    all_passed = bool(blocking) and all(v.passed and not v.unrunnable for v in blocking)
    planned: dict[int, tuple[str, str | None]] = {}
    if proofs and criteria and len(proofs) == len(criteria):
        for i, check in checks_by_criterion(review, criteria).items():
            proof = parse(proofs[i])
            if proof is None:
                planned[id(check)] = ("", None)
                continue
            ran = None
            happened = (tests_changed if named is None else
                        not the_named_test(named, i, [f"{v.name}: {v.command}" for v in blocking
                                                      if v.passed and not v.unrunnable])[0])
            happened = happened or no_room_for_one(files_limited, named, i)
            if proof.kind == TEST and all_passed and happened:
                ran = next((passed[g.lower()] for g in test_gates or () if g.lower() in passed),
                           None) or next(iter(passed.values()), None)
            elif proof.kind == GATE:
                ran = passed.get(proof.what.lower())
            planned[id(check)] = (proof.kind, ran)
    checks = []
    for check in review.acceptance:
        if id(check) in planned:
            kind, name = planned[id(check)]
            checks.append(check.model_copy(update={"executed_by": name, "proof": kind or None}))
            continue
        name = next((passed[g] for g in cited(check.evidence, ran_here) if g in passed), None)
        checks.append(check.model_copy(update={"executed_by": name, "proof": None}))
    out = review.model_copy(update={"acceptance": checks, "evidence_checked": True})
    return _decided(out)


def _decided(review: ReviewResult) -> ReviewResult:
    """The decision as the findings make it (#1195), the model's own word kept in `model_decision`.

    `rejected` when a criterion failed or an in-scope finding is `high` or `critical`; otherwise
    the model's word stands (so `approved_with_findings` only ever survives on in-scope `low` or
    `medium` findings, or on findings that are all out of scope). A rule never lifts a rejection.
    A review that did not complete judged nothing and is left as it is."""
    if not_a_verdict(review):
        return review
    blocking = (any(c.status == "failed" for c in review.acceptance)
                or any(f.in_scope and f.severity in ("high", "critical")
                       for f in review.findings))
    decision = "rejected" if blocking else review.decision
    return review.model_copy(update={
        "decision": decision, "model_decision": review.model_decision or review.decision})
