"""A hold at the merge the start check could have known is an ESCAPE of the start check — counted.

PROOF AT THE SOURCE, MEASURED. The start check fixes every criterion's proof before a card starts;
the end verifies that plan. When the end holds a merge for a reason the start could have known —
a criterion no proof was fixed for, a gate the project does not run, a card from before proofs
held because "nothing executed it" — the start check let through what it should have stopped.
Each is an ESCAPE: said in the log by name (`BEEVERFORGE_READINESS_ESCAPED`), with the card, the
criterion and the reason, and counted once per (card, criterion, reason) in the deployment's store
(`readiness_escape` rows), beside the door's own counters. The number to drive to zero is read on
the floor (`floor/reading.py`, `start_check`).

What is NOT an escape: a `test` whose change added no test (the builder's, found at the end), a
criterion the review found not met (a finding), a declared `manual-verify` (said at the start), a
project whose policy is human, a rejected review, the risk rules.

`reasons` IS PURE; `count` and `counters` read and write the store and NEVER RAISE: a count the
store could not take is said in the log, and counters that could not be read are None — said as
unknown, never as zero.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

log = logging.getLogger("beeverforge.runtime.escapes")

#: The log line of an escape, by name.
ESCAPED = "BEEVERFORGE_READINESS_ESCAPED"
#: What the log says when an escape could not be kept, by name.
UNRECORDED = "BEEVERFORGE_READINESS_ESCAPE_UNRECORDED"
#: The metrics kind of an escape row, and the prefix of its key (never a digit).
KIND = "readiness_escape"
_PREFIX = "escape#"
#: The most escape rows the floor shows; the count is whole.
ROWS_SHOWN = 20

#: WHY A HOLD WAS AN ESCAPE — the reasons, as the log and the floor say them.
NO_PROOF = "no proof was fixed before the start"
GATE_NOT_RUN = "its proof names a gate this project does not run"
NO_TEST_GATE = "it is proven by tests, and no gate of this project runs tests"
BEFORE_PROOFS = "held because nothing executed it, on a card no proof was fixed for"


def reasons(result) -> list[tuple[int, str]]:
    """The holds of `result`'s merge the start check could have known — `(criterion index from 0,
    reason)`, `-1` for the whole card — or `[]`. PURE."""
    from beeverforge.orchestrator.merge_policy import _not_verified, plan_of, verified_in_its_kind
    from beeverforge.review.plan import GATE_NOT_RUN as _NOT_RUN
    from beeverforge.review.plan import NO_TEST_GATE as _NO_TESTS

    if not getattr(result, "proofs", None):
        review = getattr(result, "review", None)
        if review is not None and _not_verified(review) and not verified_in_its_kind(result):
            return [(-1, BEFORE_PROOFS)]
        return []
    plan = plan_of(result)
    out = [(i, NO_PROOF) for i in plan.undecided]
    out += [(i, GATE_NOT_RUN) for i, why in plan.not_proven if why == _NOT_RUN]
    out += [(i, NO_TEST_GATE) for i, why in plan.not_proven if why == _NO_TESTS]
    return out


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _sink():
    from beeverforge.lifecycle import record

    try:
        return record.keyed_sink()
    except record.Unrecordable as exc:
        log.warning("%s this deployment's metrics store cannot keep an escape (%s): the log line "
                    "is its only record", UNRECORDED, exc)
        return None


def count(project: str, card: str, result) -> int:
    """Each escape of `result`'s merge, said by name and counted ONCE per (card, criterion,
    reason). Returns how many were counted now. NEVER RAISES."""
    try:
        found = reasons(result)
    except Exception as exc:  # noqa: BLE001 — said; the merge stands as it was decided
        log.warning("%s %s %s — whether the hold was an escape could not be read (%s)",
                    UNRECORDED, project, card, str(exc)[:160])
        return 0
    if not found:
        return 0
    from beeverforge.observability.metrics import MetricRecord

    criteria = list(getattr(result, "criteria", None) or [])
    counted = 0
    sink = None
    for i, why in found:
        text = criteria[i] if 0 <= i < len(criteria) else ""
        log.warning("%s %s %s criterion=%s — %s%s", ESCAPED, project, card,
                    "card" if i < 0 else i + 1, why, f": “{text[:160]}”" if text else "")
        sink = sink or _sink()
        if sink is None:
            continue
        at = _now()
        try:
            counted += bool(sink.record_if_absent(MetricRecord(
                project=project, ticket=str(card), ts=at, kind=KIND,
                extra={"card": str(card), "criterion": i + 1 if i >= 0 else 0,
                       "text": text[:300], "reason": why, "at": at}),
                key=f"{_PREFIX}{card}#{i + 1}#{why[:40]}"))
        except Exception as exc:  # noqa: BLE001 — the log line above is the escape's record
            log.warning("%s %s %s — the store did not take the escape (%s)", UNRECORDED, project,
                        card, str(exc)[:160])
    return counted


def counters_of(rows) -> dict:
    """The escapes in metrics rows a caller already read: how many, and the newest rows."""
    out: list[dict] = []
    for raw in rows or []:
        if not isinstance(raw, dict) or (raw.get("kind") or KIND) != KIND:
            continue
        out.append(dict(raw.get("extra") or {}))
    out.sort(key=lambda r: str(r.get("at") or ""), reverse=True)
    return {"escaped": len(out), "rows": out[:ROWS_SHOWN]}


def counters(project) -> dict | None:
    """The escapes of `project`, read from its store — None when they could not be read (said in
    the log), which every reader says as unknown, never as zero."""
    name = str(getattr(project, "name", project) or "")
    sink = _sink()
    if sink is None:
        return None
    try:
        rows = sink.records_under(name, _PREFIX)
    except Exception as exc:  # noqa: BLE001 — said as unknown by the reader
        log.warning("%s the escapes of %s could not be read (%s)", UNRECORDED, name,
                    str(exc)[:160])
        return None
    return counters_of(rows)
