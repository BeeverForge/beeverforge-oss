"""What the Tech Lead tried on a card: one row per diagnosis, play and result (the loop's step 6).

WHY A ROW ON THE CARD. The Tech Lead of the audit (2026-12-15) produced a diagnosis written for a
person, did not act, did not check that anything got resolved, and KEPT NO ACCOUNT OF WHAT IT
TRIED. Without an account three things are impossible: telling a person, when it escalates, what
was tried and with what result; keeping a budget (a ceiling of tries per card per day is a count of
rows); and never trying the same thing twice on the same evidence, which is how a factory that
retries turns into a loop with a good story.

ONE ROW, FOUR READERS: the card's story and the product owner read it to say what the Tech Lead did;
the Tech Lead's own answers read it before answering; the loop reads it before every play. In
shadow the row says what it WOULD have done, and is the measure the plays are turned on by: it is
compared with what people then did.

KEPT WHERE THE CARD'S OTHER RECORDS ARE: rows of kind `techlead_try` in the deployment's metrics
store, through its keyed capability, under `techlead#<card>#<at>#<digest>` — append-only, like the
card's transitions; a result is a new row, never an edit. A store that cannot keep them (a `null`
sink) keeps them in this process only, said once in the log, exactly as the door's verdicts are.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from hashlib import blake2b

from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.techlead.tried")

KIND = "techlead_try"
_PREFIX = "techlead#"

# ── what became of a try ──────────────────────────────────────────────────────────────────────────

#: in shadow: the play the loop WOULD have run, and nothing ran
WOULD = "would"
#: the play acted, and its check has not answered yet (a deploy watch, a review, a resumed job)
PENDING = "pending"
#: the play's objective check passed: the stop is resolved
RESOLVED = "resolved"
#: the play acted and its check failed, or the act itself was refused
FAILED = "failed"
#: the platform refused the play before it acted (a precondition, a hold, the budget): said why
REFUSED = "refused"
#: the loop handed the stop to a person or to who maintains the factory, with its report
ESCALATED = "escalated"
#: a model's diagnosis that did not parse or quoted what was not read: thrown away, and counted
DISCARDED = "discarded"
#: the stop was no longer a stop when read again: its notice withdrawn
WITHDRAWN = "withdrawn"
#: a stop the loop only classified (business, information): left where it goes, said so once
NOTED = "noted"
RESULTS = (WOULD, PENDING, RESOLVED, FAILED, REFUSED, ESCALATED, DISCARDED, WITHDRAWN, NOTED)

#: THE RESULTS THAT SPEND A TRY: a play that acted, or in shadow would have. A refusal, an
#: escalation or a diagnosis spends nothing — the ceiling counts what was DONE to the card.
SPENDS = frozenset({WOULD, PENDING, RESOLVED, FAILED})


@dataclass(frozen=True)
class Try:
    """One row. `stop` is the stop's identity (`Stop.identity`), `play` "" for a row that is only
    a diagnosis or an escalation; `mode` the play's switch when it was written (`shadow`/`on`)."""

    card: str
    stop: str
    at: str
    where: str = ""
    kind: str = ""
    play: str = ""
    mode: str = ""
    result: str = ""
    why: str = ""
    #: who diagnosed: `rules` or `model`, and the rule that decided
    by: str = "rules"
    rule: str = ""
    confidence: float = 1.0
    cause: str = ""
    #: the evidence the diagnosis rests on, quoted as read (bounded)
    evidence: tuple[str, ...] = ()
    #: text the loop read that addressed the agent: quoted, and it changed nothing
    quoted: tuple[str, ...] = ()
    #: the escalation's report, as a person reads it
    report: str = ""
    #: the stop itself, so a later round can read it again (`where`, `note`, `facts`, `notice`)
    stop_record: Mapping[str, object] = field(default_factory=dict)

    @property
    def day(self) -> str:
        return self.at[:10]

    @property
    def spent(self) -> bool:
        return self.result in SPENDS

    def as_extra(self) -> dict:
        out = asdict(self)
        out["evidence"] = list(self.evidence)
        out["quoted"] = list(self.quoted)
        out["stop_record"] = dict(self.stop_record or {})
        return out

    @classmethod
    def from_extra(cls, raw: object) -> Try | None:
        if not isinstance(raw, Mapping) or not raw.get("card") or not raw.get("at"):
            return None
        known = {f for f in cls.__dataclass_fields__}
        kept = {k: v for k, v in raw.items() if k in known}
        try:
            kept["evidence"] = tuple(str(x) for x in kept.get("evidence") or ())
            kept["quoted"] = tuple(str(x) for x in kept.get("quoted") or ())
            kept["confidence"] = float(kept.get("confidence", 1.0) or 0.0)
            kept["stop_record"] = dict(kept.get("stop_record") or {})
            return cls(**kept)
        except (TypeError, ValueError):
            return None


# ── the account, read before every play ───────────────────────────────────────────────────────────

def spent_today(tries: Iterable[Try], *, day: str) -> int:
    """Tries spent on one card on `day` (UTC date): the number the ceiling is held against."""
    return sum(1 for t in tries if t.spent and t.day == day)


def spent_on(tries: Iterable[Try], *, stop: str) -> int:
    """Plays spent on one stop, whatever the day: at most two per stop (`loop.PLAYS_PER_STOP`)."""
    return sum(1 for t in tries if t.spent and t.stop == stop)


def tried_already(tries: Iterable[Try], *, stop: str, play: str) -> Try | None:
    """The newest try of `play` on this very stop and evidence, or None: the loop never tries the
    same thing twice on the same evidence — a pending one is checked, never run again."""
    found = [t for t in tries if t.stop == stop and t.play == play and t.spent]
    return max(found, key=lambda t: t.at) if found else None


def said_once(tries: Iterable[Try], *, stop: str, result: str, play: str = "") -> bool:
    """Whether a row of `result` (and `play`) was already written for this stop: a classification,
    an escalation or a would-have is recorded once per stop and evidence, not once per round."""
    return any(t.stop == stop and t.result == result and t.play == play for t in tries)


# ── the ledgers ───────────────────────────────────────────────────────────────────────────────────

class MemoryLedger:
    """The account in this process — what tests and the replay use, and what a deployment whose
    store cannot keep rows falls back to."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str], list[Try]] = {}
        self._lock = threading.Lock()

    def tries(self, project: str, card: str) -> list[Try]:
        with self._lock:
            return list(self._rows.get((project, card), ()))

    def add(self, project: str, row: Try) -> bool:
        with self._lock:
            self._rows.setdefault((project, row.card), []).append(row)
        return True

    def all(self) -> list[Try]:
        with self._lock:
            return [t for rows in self._rows.values() for t in rows]


#: The fallback account of a deployment whose store cannot keep rows — one per process.
_IN_PROCESS = MemoryLedger()
#: What the log said about a store that cannot keep rows, per process — said once.
_SAID: BoundedDict[str, bool] = BoundedDict(16)


def _sink():
    from beeverforge.lifecycle import record

    try:
        return record.keyed_sink()
    except record.Unrecordable as exc:
        if "unrecordable" not in _SAID:
            _SAID["unrecordable"] = True
            log.warning("BEEVERFORGE_TECHLEAD_TRIES_UNRECORDED this deployment's metrics store "
                        "cannot keep what the Tech Lead tried (%s): it is kept in this process "
                        "only", exc)
        return None


class StoreLedger:
    """The account in the deployment's store. NEVER RAISES: a row the store did not take is said in
    the log and kept in this process, and a store that cannot be read answers what this process
    holds — said, because an unread account is not an empty one, and a loop that took it for one
    would try again what it already tried. So a failed read REFUSES every play
    (`readable` False), and the loop escalates instead of acting blind."""

    def __init__(self) -> None:
        self.readable = True

    def tries(self, project: str, card: str) -> list[Try]:
        sink = _sink()
        if sink is None:
            return _IN_PROCESS.tries(project, card)
        try:
            rows = sink.records_under(project, f"{_PREFIX}{card}#")
        except Exception as exc:  # noqa: BLE001 — said, and every play is refused for it
            self.readable = False
            log.warning("BEEVERFORGE_TECHLEAD_TRIES_UNREAD project=%s card=%s (%s) — no play runs "
                        "on a card whose account could not be read", project, card,
                        str(exc)[:160])
            return _IN_PROCESS.tries(project, card)
        found = [t for t in (Try.from_extra(r.get("extra") if isinstance(r, Mapping) else None)
                             for r in rows) if t is not None]
        return sorted(found + [t for t in _IN_PROCESS.tries(project, card)
                               if t not in found], key=lambda t: t.at)

    def add(self, project: str, row: Try) -> bool:
        from beeverforge.observability.metrics import MetricRecord

        sink = _sink()
        if sink is None:
            return _IN_PROCESS.add(project, row)
        digest = blake2b(f"{row.stop}|{row.play}|{row.result}|{row.at}".encode(),
                         digest_size=4).hexdigest()
        try:
            took = bool(sink.record_if_absent(MetricRecord(
                project=project, ticket=row.card, ts=row.at, kind=KIND, extra=row.as_extra()),
                key=f"{_PREFIX}{row.card}#{row.at}#{digest}"))
        except Exception as exc:  # noqa: BLE001 — kept in this process, said in the log
            log.warning("BEEVERFORGE_TECHLEAD_TRIES_UNRECORDED project=%s card=%s (%s) — kept in "
                        "this process only", project, row.card, str(exc)[:160])
            return _IN_PROCESS.add(project, row)
        if took:
            # A WRITE OF THE RUNNING TURN'S, when the loop is asked inside one (#1016): a notice a
            # turn raises goes through the loop, and the row the store took stays
            _wrote()
        return took


def _wrote() -> None:
    """A WRITE OF THE RUNNING TURN'S, when a turn's notice reached the Tech Lead's loop (#1016):
    a row of its account the store took — the card's story reads it whatever the turn says next,
    so a Stop heard after it never says that nothing was recorded. Free, and nothing, outside a
    turn; a row kept in this process only is no write."""
    from beeverforge.product import stop

    stop.wrote()


def _reset_for_tests() -> None:
    _IN_PROCESS._rows.clear()
    _SAID.clear()


__all__ = ["DISCARDED", "ESCALATED", "FAILED", "KIND", "MemoryLedger", "NOTED", "PENDING",
           "REFUSED", "RESOLVED", "RESULTS", "SPENDS", "StoreLedger", "Try", "WITHDRAWN", "WOULD",
           "said_once", "spent_on", "spent_today", "tried_already"]
