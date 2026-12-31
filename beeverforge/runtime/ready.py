"""READY BEFORE THE LANE: no card takes a lane, or starts a job, before the platform verified it
can be built as written (ready-before-the-lane, the owner's rule).

THE RULE. "A card must never enter the factory needing something from the product owner or the
Tech Lead, because the cards were born there. For a card written by hand, the pre-flight must catch
the need and never get to execute and 'discover' that it needs refinement." Readiness ran inside
the job's pre-flight — after the job was started, so the project's lane was held while it checked,
and a card that was not ready had already taken it.

THE DOOR (`before_the_lane`). Every start door asks it before a job exists: the pickup (the
poller's `ready_to_start`, between the scan and the start), the manual scan, a start by name (the
panel, `beeverforge act start`, the command-line starter), the ask to queue, and the attended
`beeverforge run`. It reads the card and the trees the builder would have, and answers:

  * a VERDICT RECORDED for the card's current digest and the commits it was validated against
    (the code head a run checks out, the context commit it is lent) — the card is not judged
    again: ready starts, not ready stays where its routing put it;
  * otherwise THE CONTRACT (`product/contract.py`, deterministic): what is missing is routed by
    its cause, and a complete contract that resolves is ready with no model asked;
  * otherwise THE REHEARSAL (`runtime/rehearsal.py`): ONE model call carrying the sizing, the
    waits question and the plan; the platform verifies the plan; a verified plan is recorded with
    the verdict, handed to the builder as its `## Plan` AT A GATE ONLY (`handed`), and compared
    with what the card's run changed (`compared`) — in shadow that comparison is all a plan does.

The implementation of the last two is the pre-flight (`activities._do_preflight`), which every
door calls; this module records, reads and interprets its verdicts.

NOT READY IS ROUTED BY CAUSE (`activities._route_not_ready`): the card's content goes to the
product owner through the refinement routing (`endings.route`) with the missing items and a
PROPOSED WORDING of the correction, applied through the card's door after the person's yes, or to
the Tech Lead's session first where it writes the cards (`endings.the_tech_lead_corrects_it`); a
capability this deployment lacks goes to the operators, and the requester is told plainly that the
factory cannot do this yet; a true wait becomes a decision about what the card waits for. NO NEEDS
ACTION BEFORE A JOB EXISTS: nothing here parks a card.

A VERDICT IS RECORDED WITH THE CARD'S DIGEST AND ITS VALIDATED COMMITS, in the deployment's metrics
store (kind `card_readiness`). An unchanged card is not rehearsed again; a changed digest, or moved
commits, invalidate the verdict — so a refusal fixed elsewhere (a gate added to the manifest, a
document filed) lifts by itself when the commits move.

THE JOB READS THE VERDICT (`in_the_job`): its pre-flight starts no model; a card that changed
between its door and its job is not verified and the job ends without a pass, the card left in its
queue for the next door.

A NEW GATE STARTS AS A WITNESS (`mode_of`: `Project.door`, `shadow` unless the registry says
`gate`). IN SHADOW the door judges every card at every start, records the verdict it would have
given, and HOLDS NOTHING FOR IT: a card the rehearsal or the contract's references find not ready
starts, with no word on the card and nothing routed, and a door that could not run starts it too.
What stopped a start before this door existed still stops it — what the card DECLARES (a gate the
project lacks, a deliverable that is not the builder's, a person's verification nobody accepted),
the sizer's split and its "cannot be sized", a wait the Tech Lead decided: shadow isolates the NEW
judgement, it does not switch the factory's older ones off.

MEASURED IN PRODUCTION (`count`, `counters`). In gate: HELD (every refusal, once per card and
text), ESCAPED — a run that ended without delivery for a cause the door should have caught — and
FALSE HOLDS — a card refused, started by an admin's force unchanged, and delivered. A FALSE HOLD
NOBODY FORCES IS NEVER SEEN IN GATE: a person rewords the card until the door lets it by, and the
cost was paid uncounted — which is why the door is measured in shadow first, where every card
runs and the four cells are counted whole: WOULD HAVE HELD (once per card and text), and of those
FALSE HOLDS (it was delivered) and CAUGHT (it ended without delivery for the door's kind of
cause); ESCAPED is a card it would have started that ended so. A run that changed nothing and
gave no reason is none of these — the builder may have failed — and is counted apart
(`ENDED_UNSAID`). On the costs read and the operators' view.

NEVER RAISES TO A DOOR, AND NEVER SILENT. A rehearsal that cannot run (the model is down, the
checkout failed): AT A GATE the next door tries again, and at the `TRIES`-th in a row the card
starts, not checked: recorded `not-rehearsed` with why, one note on the card, the operators told
once (`_check_failed`). Two things still start nothing, being no check that failed to run: a proof
plan that cannot be written, and a wait whose state cannot be read (`_could_not_run`). IN SHADOW
the card starts unjudged at the first door, recorded as such and said in the log by name.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from beeverforge.product import card_text
from beeverforge.util.bounded import BoundedDict
from beeverforge.util.cut import line_of

log = logging.getLogger("beeverforge.ready")

#: The metrics kinds this module writes: one verdict per row, and one counted event per row.
KIND = "card_readiness"
COUNT_KIND = "readiness_count"
#: The prefixes of the keys it chooses (`KeyedSink`): never a digit, so never a time-keyed row's.
_VERDICT_PREFIX = "ready#"
_COUNT_PREFIX = "readiness#"

#: What took the verdict.
CONTRACT = "contract"          # the card's contract resolved, complete: born ready, no model
REHEARSED = "rehearsed"        # the rehearsal's plan, verified by the platform
FORCED = "forced"              # a product admin started it as it is
NOT_REHEARSED = "not-rehearsed"  # pre-flight off, an e2e card, or a check that could not run
KINDS = (CONTRACT, REHEARSED, FORCED, NOT_REHEARSED)

#: The counters: what the door got wrong (`ESCAPED`, `FALSE_HOLD`), what it held (`HELD`), and —
#: in shadow — what it would have held (`WOULD_HOLD`) and what of that was right (`CAUGHT`).
ESCAPED = "escaped"
FALSE_HOLD = "false_hold"
HELD = "held"
WOULD_HOLD = "would_hold"
CAUGHT = "caught"
#: A VERIFIED PLAN, MEASURED WITHOUT ACTING ON IT: recorded with its verdict (`PLAN_RECORDED`, once
#: per card and text), and compared with the change its card's run made (`PLAN_COMPARED`: per
#: planned proof, the file the plan named is in the change or not — `compared`).
PLAN_RECORDED = "plan_recorded"
PLAN_COMPARED = "plan_compared"
#: A RUN THAT CHANGED NOTHING AND GAVE NO REASON (`refinement.NO_REASON`), counted APART from the
#: door's cells. Nothing says the card was the problem: the builder may have failed, or found the
#: card already true, and said neither. Counted as ESCAPED it charged the door with a miss nobody
#: can show (measured: one of the two escapes of a reading was such a run, delivered unchanged
#: once a person looked); counted as CAUGHT it would credit a hold with a failure it did not
#: predict. So it is neither, and the operators read how many there were beside the four cells.
ENDED_UNSAID = "ended_unsaid"
COUNTERS = (ESCAPED, FALSE_HOLD, HELD, WOULD_HOLD, CAUGHT, PLAN_RECORDED, PLAN_COMPARED,
            ENDED_UNSAID)
#: How many of a plan's proofs a comparison's row keeps, and how many comparisons a reader is shown.
PROOFS_MAX = 40
PLANS_SHOWN = 50

#: The two ways the door stands (`Project.door`), and how it stands for a project that says
#: nothing: a new gate starts as a witness.
SHADOW = "shadow"
GATE = "gate"
DEFAULT_DOOR = SHADOW

#: How many doors in a row may find the check unable to run before the card starts without it, or,
#: for what still holds it, before the operators are told.
TRIES = 3

#: The most of a split's refusal sentence kept from the exception, and the same as the door says
#: it: each is cut with no mark, the refusal being the sentence.
SPLIT_REFUSAL_MAX_CHARS = 900
SPLIT_REFUSAL_SAID_MAX_CHARS = 1200

#: What the log says, by name.
UNRECORDED = "BEEVERFORGE_READINESS_UNRECORDED"
COULD_NOT_RUN = "BEEVERFORGE_REHEARSAL_COULD_NOT_RUN"
NOT_VERIFIED = "BEEVERFORGE_NOT_VERIFIED_BEFORE_THE_LANE"
FORCED_NOT_READY = "BEEVERFORGE_NOT_READY_FORCED"
COUNTED = "BEEVERFORGE_READINESS_COUNTED"
PLAN_NOT_COMPARED = "BEEVERFORGE_PLAN_NOT_COMPARED"
WOULD_HAVE_HELD = "BEEVERFORGE_DOOR_WOULD_HAVE_HELD"

#: The pre-flight's own reasons for admitting a card without a rehearsal: the project turned it off
#: (`preflight.enabled: false`, its operator's switch), or the card is an e2e run with no builder.
ADMITTED_BY_CONFIGURATION = frozenset({"disabled", "e2e ticket"})


@dataclass(frozen=True)
class Verdict:
    """What a door found about one card, for its digest and the commits it was validated against."""

    card: str
    digest: str
    ready: bool
    kind: str = REHEARSED
    code_commit: str = ""
    context_commit: str = ""
    plan: str = ""
    steps: tuple = ()
    missing: tuple = ()
    cause: str = ""
    said: str = ""
    by: str = ""
    at: str = ""
    touches: tuple = ()
    #: for a forced start: the refusal it was forced over (its kind, cause, digest, when, what)
    over: dict = field(default_factory=dict)
    #: TAKEN IN SHADOW: the door found the card not ready, recorded it, and held nothing — the
    #: card started. Never set on a ready verdict, nor on a refusal that held.
    shadow: bool = False
    #: WHAT PEOPLE HAD SAID ON THE CARD SINCE ITS LAST ENDING when the verdict was taken, as a
    #: short hash (`spoken`; `""` for nothing): the instruction its run would have been handed.
    instruction: str = ""
    #: THE DETAILS THE REHEARSAL LEFT TO THE BUILDER (`rehearsal.Note.as_dict`: criterion and
    #: text) — what the door did NOT hold the card for, kept on the card's record beside why it
    #: was ready or not. Never a reason to hold.
    notes: tuple = ()

    def valid_for(self, digest: str, code_commit: str, context_commit: str,
                  instruction: str = "") -> bool:
        """Whether this verdict still holds for the card as it reads now, against the trees a run
        would have now, AND FOR WHAT ITS RUN WOULD BE HANDED NOW: the same digest, the same
        validated commits, the same `instruction` — what people said on the card since its last
        ending is in the builder's brief, so a verdict taken before a person answered is not the
        verdict of the run that will read the answer. A commit nobody could read (`""`) on either
        side is no match — what is not known is not a verdict.

        A FORCED START HOLDS FOR ITS TEXT, WHATEVER ELSE MOVED: a product admin started this card
        as it is, and was answered that it started. The start may run in another process that
        asks the door again; a comment made since the refusal, or a first door that could not run
        (no commits to compare), must not refuse what the person was told had started. A changed
        text is another card, judged again."""
        if self.kind == FORCED:
            return bool(self.digest) and self.digest == digest
        return (bool(self.digest) and self.digest == digest
                and bool(self.code_commit) and self.code_commit == code_commit
                and self.context_commit == context_commit
                and self.instruction == (instruction or ""))

    def as_extra(self) -> dict:
        return {"card": self.card, "digest": self.digest, "ready": self.ready, "kind": self.kind,
                "code_commit": self.code_commit, "context_commit": self.context_commit,
                "plan": self.plan, "steps": list(self.steps), "missing": list(self.missing),
                "cause": self.cause, "said": self.said, "by": self.by, "at": self.at,
                "touches": list(self.touches), "over": dict(self.over),
                "shadow": self.shadow, "instruction": self.instruction,
                "notes": [dict(n) for n in self.notes if isinstance(n, dict)]}

    @classmethod
    def from_extra(cls, raw: object) -> Verdict | None:
        if not isinstance(raw, dict) or not str(raw.get("card") or "").strip():
            return None
        kind = str(raw.get("kind") or REHEARSED)
        return cls(card=str(raw["card"]), digest=str(raw.get("digest") or ""),
                   ready=bool(raw.get("ready")), kind=kind if kind in KINDS else REHEARSED,
                   code_commit=str(raw.get("code_commit") or ""),
                   context_commit=str(raw.get("context_commit") or ""),
                   plan=str(raw.get("plan") or ""), steps=tuple(raw.get("steps") or ()),
                   missing=tuple(raw.get("missing") or ()), cause=str(raw.get("cause") or ""),
                   said=str(raw.get("said") or ""), by=str(raw.get("by") or ""),
                   at=str(raw.get("at") or ""), touches=tuple(raw.get("touches") or ()),
                   over=dict(raw.get("over") or {}),
                   shadow=bool(raw.get("shadow")) and not bool(raw.get("ready")),
                   instruction=str(raw.get("instruction") or ""),
                   notes=tuple(n for n in raw.get("notes") or () if isinstance(n, dict)))


@dataclass(frozen=True)
class Ready:
    """A door's answer about one card: whether it may take the lane now, and why not.

    `said` is the sentence of a card that does not start (its routing already said it on the card,
    or why it is held); `could_not_run` is why the check itself could not run (with `ok` false it is
    tried again; with `ok` true the card starts, not checked); `split` says the card was split at
    the door; `plan` is the verified plan AS
    THE BUILDER IS HANDED IT (`handed`): at a gate. In shadow it is `""` — the plan is in the
    record, and reaches nothing."""

    ok: bool
    card: str = ""
    said: str = ""
    could_not_run: str = ""
    split: bool = False
    plan: str = ""
    verdict: Verdict | None = None
    kind: str = ""
    #: IN SHADOW: the door would have held this card (`said` is why), and it starts
    would_have_held: bool = False
    #: THE CIRCLE OF WAITS the card is in, or waits on (`runtime/circles.py`): it starts by no door,
    #: in shadow or by force, until a person corrects what one of those cards waits for
    circle: tuple[str, ...] = ()


def spoken(said) -> str:
    """WHAT PEOPLE SAID ON A CARD SINCE ITS LAST ENDING, as the short hash a verdict is recorded
    with (`Verdict.instruction`) — `""` for nothing said. `said` as the door reads it
    (`endings.instruction_for`: `{author, body, created_at, standing}`, oldest first): who, when,
    the words and — where they instruct the run — why they may, so one more comment, one edited,
    or one that now binds is another instruction."""
    import hashlib
    import json

    lines = [[str(c.get("author") or ""), str(c.get("created_at") or ""), str(c.get("body") or ""),
              *([str(c["standing"])] if c.get("standing") else [])]
             for c in said or [] if isinstance(c, dict)]
    if not lines:
        return ""
    return hashlib.sha256(json.dumps(lines, ensure_ascii=False).encode()).hexdigest()[:16]


def mode_of(project) -> str:
    """HOW THE DOOR STANDS FOR `project`: what its registry entry says (`door: gate`, `door:
    shadow`), else `DEFAULT_DOOR` — SHADOW: the door judges and records, and holds nothing for
    what it finds. One setting, the operator's (`contracts/project.py::Project.door`)."""
    said = str(getattr(project, "door", None) or "").strip().lower()
    return said if said in (SHADOW, GATE) else DEFAULT_DOOR


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical(card: str) -> str:
    from beeverforge.contracts.refs import canonical_ref

    return canonical_ref(card)


# ── the record ──────────────────────────────────────────────────────────────────────────────────

#: The newest verdict of each card, per process: `(project, card)`. Only where the store cannot
#: keep them (a `null` sink) is this the record; otherwise the store is read and this is filled
#: from it. A BoundedDict: an evicted card is read from the store again, or rehearsed again.
_LATEST: BoundedDict[tuple[str, str], Verdict] = BoundedDict(2048)
#: The newest verdict carrying `touches` of each card, per process — the same fallback for a store
#: that cannot keep verdicts (`verdicts_of`): a later one without `touches` does not hide the
#: sizer's paths (review F4 of #1304).
_LATEST_TOUCHES: BoundedDict[tuple[str, str], Verdict] = BoundedDict(2048)
#: What the log said about a store that cannot keep verdicts, per process — said once.
_SAID: BoundedDict[str, bool] = BoundedDict(64)


def _sink():
    """The deployment's keyed store, or None when it cannot keep these rows — said once."""
    from beeverforge.lifecycle import record

    try:
        return record.keyed_sink()
    except record.Unrecordable as exc:
        if "unrecordable" not in _SAID:
            _SAID["unrecordable"] = True
            log.warning("%s this deployment's metrics store cannot keep a card's readiness verdict "
                        "(%s): each is kept in this process only, and a door in another process "
                        "rehearses the card again", UNRECORDED, exc)
        return None


def record(project, verdict: Verdict) -> bool:
    """Record `verdict` — in the store, and in this process. Returns whether the store took it.
    NEVER RAISES: a verdict the store could not take is said by name, and kept in this process."""
    from beeverforge.observability.metrics import MetricRecord

    name = str(getattr(project, "name", "") or "")
    card = _canonical(verdict.card)
    stamped = Verdict(**{**verdict.__dict__, "card": card, "at": verdict.at or _now()})
    _LATEST[(name, card)] = stamped
    if stamped.touches:
        _LATEST_TOUCHES[(name, card)] = stamped
    sink = _sink()
    if sink is None:
        return False
    key = f"{_VERDICT_PREFIX}{card}#{stamped.at}#{stamped.digest[:8]}"
    try:
        took = bool(sink.record_if_absent(MetricRecord(
            project=name, ticket=card, ts=stamped.at, kind=KIND, extra=stamped.as_extra()),
            key=key))
    except Exception as exc:  # noqa: BLE001 — the verdict holds in this process; the log says so
        log.warning("%s %s %s — the store did not take the verdict (%s); it holds in this process "
                    "only", UNRECORDED, name, card, str(exc)[:160])
        return False
    if took:
        # A WRITE OF THE RUNNING TURN'S, when the door is asked inside one (#1016): the verdict the
        # store took — the next door reads it and judges the card no more
        _wrote()
    if stamped.ready and stamped.steps:
        # A VERIFIED PLAN IS RECORDED: counted here, at the one place a verdict is recorded, once
        # per card and text — in shadow and at a gate alike
        count(project, card, PLAN_RECORDED, once=stamped.digest[:16] or stamped.at,
              facts={"digest": stamped.digest, "door": mode_of(project),
                     "steps": len(stamped.steps), "proofs": len(proofs_of(stamped.steps))})
    return took


def latest(project, card: str) -> Verdict | None:
    """The newest verdict recorded for `card` — from the store when it keeps them, else from this
    process. None when there is none, or the store could not be read (said in the log)."""
    name = str(getattr(project, "name", "") or "")
    ref = _canonical(card)
    sink = _sink()
    if sink is None:
        return _LATEST.get((name, ref))
    try:
        rows = sink.records_under(name, f"{_VERDICT_PREFIX}{ref}#")
    except Exception as exc:  # noqa: BLE001 — not known is not a verdict: the door checks again
        log.warning("%s %s %s — the verdicts could not be read (%s); the card is checked again",
                    UNRECORDED, name, ref, str(exc)[:160])
        return None
    found = [v for v in (Verdict.from_extra(r.get("extra") if isinstance(r, dict) else None)
                         for r in rows) if v is not None]
    if not found:
        return _LATEST.get((name, ref))
    newest = max(found, key=lambda v: v.at)
    _LATEST[(name, ref)] = newest
    return newest


def newest_of(project, cards) -> dict[str, Verdict] | None:
    """The newest verdict recorded for each of `cards`, by its canonical ref, in ONE read of the
    store — for a reader of many cards at once (`runtime/startable.py`), which would otherwise ask
    the store once per card. A card with none is not in the answer. None when the store could not
    be read (said in the log): not known is never "no verdict"."""
    name = str(getattr(project, "name", "") or "")
    wanted = {_canonical(c) for c in cards or ()}
    wanted.discard("")
    if not wanted:
        return {}
    sink = _sink()
    if sink is None:
        return {ref: v for ref in wanted if (v := _LATEST.get((name, ref))) is not None}
    try:
        rows = sink.records_under(name, _VERDICT_PREFIX)
    except Exception as exc:  # noqa: BLE001 — not known, said, and never "no verdict"
        log.warning("%s %s — the verdicts could not be read (%s)", UNRECORDED, name,
                    str(exc)[:160])
        return None
    out: dict[str, Verdict] = {}
    for row in rows:
        v = Verdict.from_extra(row.get("extra") if isinstance(row, dict) else None)
        ref = _canonical(v.card) if v is not None else ""
        if v is not None and ref in wanted and (ref not in out or v.at > out[ref].at):
            out[ref] = v
    return out


def verdicts_of(project, cards) -> dict[str, list[Verdict]] | None:
    """Every recorded verdict of each of `cards`, newest first, by its canonical ref, in ONE read
    of the store — for the hold of #1304, which reads the sizer's paths for a card's digest and
    must not lose them under a later verdict without `touches` (review F4). None when the store
    could not be read (said in the log): not known is never "no path"."""
    name = str(getattr(project, "name", "") or "")
    wanted = {_canonical(c) for c in cards or ()}
    wanted.discard("")
    if not wanted:
        return {}
    sink = _sink()
    if sink is None:
        out: dict[str, list[Verdict]] = {}
        for ref in wanted:
            seen: list[Verdict] = []
            for v in (_LATEST.get((name, ref)), _LATEST_TOUCHES.get((name, ref))):
                if v is not None and all(v is not one for one in seen):
                    seen.append(v)
            if seen:
                seen.sort(key=lambda v: v.at, reverse=True)
                out[ref] = seen
        return out
    try:
        rows = sink.records_under(name, _VERDICT_PREFIX)
    except Exception as exc:  # noqa: BLE001 — not known, said, and never "no verdict"
        log.warning("%s %s — the verdicts could not be read (%s)", UNRECORDED, name,
                    str(exc)[:160])
        return None
    out = {}
    for row in rows:
        v = Verdict.from_extra(row.get("extra") if isinstance(row, dict) else None)
        ref = _canonical(v.card) if v is not None else ""
        if v is not None and ref in wanted:
            out.setdefault(ref, []).append(v)
    for found in out.values():
        found.sort(key=lambda v: v.at, reverse=True)
    return out


def forget(project, card: str) -> None:
    """Drop this process's memory of a card's verdict (the store keeps its rows)."""
    key = (str(getattr(project, "name", "") or ""), _canonical(card))
    _LATEST.pop(key, None)
    _LATEST_TOUCHES.pop(key, None)


# ── the door ────────────────────────────────────────────────────────────────────────────────────

#: Doors in a row that held a card for something they could not do, per `(project, card)`, in this
#: process: whatever it was, so causes that take turns still reach the operators. A BoundedDict: an
#: evicted card counts from one again, a few doors later.
_TRIED: BoundedDict[tuple[str, str], int] = BoundedDict(4096)
#: Doors in a row where the check itself failed to run: counted apart, so that a card held for
#: another reason is not one failed check away from starting.
_UNCHECKED: BoundedDict[tuple[str, str], int] = BoundedDict(4096)

#: A PLAN THAT CANNOT BE WRITTEN COSTS A PAID CALL AT EVERY TRY: past `TRIES` the pickup's door
#: tries the card once in this many seconds, where it tried at every poll for ever. A person who
#: starts the card is never made to wait for it.
SPENT_AGAIN_S = 3600
_SPENT: BoundedDict[tuple[str, str], tuple[float, str]] = BoundedDict(4096)

#: A card whose proof plan the tracker, or the card's own text, does not take: in shadow too.
UNWRITTEN = "its proof plan could not be written"


def rests(project_name: str, ref: str) -> bool:
    """Whether the pickup waits before it asks this card's door again (`SPENT_AGAIN_S`)."""
    until, why = _SPENT.get((project_name, _canonical(ref)), (0.0, ""))
    return why.startswith(UNWRITTEN) and time.time() < until


#: A CARD THE DOOR TURNED AWAY HOLDS NO CARD BEHIND IT. The lane keeps the first cards of the queue,
#: so one that stays in it unready was asked again at every poll, first each time, and the ready
#: ones behind it were never looked at (seen: one card, an hour and a half, 59 behind it). For this
#: long it is asked after the others; then at its own place again, in case what it lacked is there.
TURNED_AWAY_S = 1800
_TURNED_AWAY: BoundedDict[tuple[str, str], float] = BoundedDict(4096)


def _forget_tries(key: tuple[str, str]) -> None:
    """The door ran: whatever was counted for the card starts over."""
    _TRIED.pop(key, None)
    _UNCHECKED.pop(key, None)


def the_door_answered(project_name: str, ref: str, ok: bool) -> None:
    """Keep that the pickup's door turned `ref` away just now, or forget that it did."""
    key = (project_name, _canonical(ref))
    if ok:
        _TURNED_AWAY.pop(key, None)
    else:
        _TURNED_AWAY[key] = time.time()


def the_turned_away_last(project_name: str, refs: list[str]) -> list[str]:
    """`refs` with those turned away lately behind the others, the longest ago first, so that two of
    them take turns. The order is kept among the rest."""
    now = time.time()

    def when(ref: str) -> float:
        at = _TURNED_AWAY.get((project_name, _canonical(ref)), 0.0)
        return at if now - at < TURNED_AWAY_S else 0.0

    return sorted(refs, key=when)


#: WHO ASKS ONLY FOR A CARD'S PATHS (`activities._ask_for_the_paths`) and starts nothing by the
#: answer. What the door does about a START is not done for it: a check that could not run counts
#: no try, records no admission and tells nobody (`_not_judged_for_the_scan`).
THE_SCAN = "the scan"

#: One lock per card, for the doors of this process.
_AT_THE_DOOR: BoundedDict = BoundedDict(4096)
_AT_THE_DOOR_MUTEX = threading.Lock()


def before_the_lane(project, ref: str, *, by: str = "the workflow") -> Ready:
    """The door (`_before_the_lane`), ONE AT A TIME FOR ONE CARD: the scan asks for a card's paths
    beside its pass, and the card's own start could meet the door meanwhile. Two at once paid for
    two model calls and could split one card twice; the second now reads what the first recorded."""
    key = (str(getattr(project, "name", "") or ""), _canonical(ref))
    with _AT_THE_DOOR_MUTEX:
        lock = _AT_THE_DOOR.get(key)
        if lock is None:
            lock = _AT_THE_DOOR[key] = threading.RLock()
    with lock:
        return _before_the_lane(project, ref, by=by)


def _before_the_lane(project, ref: str, *, by: str) -> Ready:
    """THE DOOR: whether `ref` may take its project's lane now — asked by every start door before a
    job exists. It runs the pre-flight (`activities._do_preflight`: the recorded verdict, else the
    contract, else the rehearsal) and reads its answer. NEVER RAISES. A check that cannot run: at a
    gate it is tried again at the next door, and at the `TRIES`-th in a row the card starts, not
    checked (`_check_failed`); in shadow it starts unjudged at once (`_unjudged_in_shadow`)."""
    from beeverforge.runtime import job_branch
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import PreflightInput, SplitInput

    name = str(getattr(project, "name", "") or "")
    card = _canonical(ref)
    shadow = mode_of(project) == SHADOW
    held = _in_a_circle(project, ref, card, by=by)
    if held is not None:
        return held
    again_at, spent = _SPENT.get((name, card), (0.0, ""))
    if by in ("the workflow", THE_SCAN) and time.time() < again_at:
        return Ready(ok=False, card=card, could_not_run=spent)
    # A CARD WHOSE CHANGE IS OPEN HAS NOTHING LEFT TO BUILD (#1281): its job goes to the merge
    # gate, so nothing is rehearsed, held or split
    if job_branch.open_change_of(project, ref):
        said = "its change is already open: the job takes it to its merge"
        if by == THE_SCAN:
            return Ready(ok=True, card=card, kind=NOT_REHEARSED, said=said)
        _admitted_without_a_rehearsal(project, ref, said, by=by)
        _forget_tries((name, card))
        return Ready(ok=True, card=card, kind=NOT_REHEARSED, said=said)
    try:
        v = acts._do_preflight(PreflightInput(project=name, issue=str(ref).lstrip("#"),
                                             paths_only=by == THE_SCAN))
    except Exception as exc:  # noqa: BLE001 — a door that broke starts nothing, and says so
        why = f"the pre-flight failed ({str(exc)[:160]})"
        if by == THE_SCAN:
            return _not_judged_for_the_scan(project, card, why)
        return (_unjudged_in_shadow(project, ref, why, by=by) if shadow
                else _check_failed(project, ref, why, by=by))
    if v.kind == UNWRITTEN:
        if by == THE_SCAN:
            return _not_judged_for_the_scan(project, card, v.reasons)
        return _could_not_run(project, card, v.reasons)
    if v.verdict == "fit" and v.degraded:
        if by == THE_SCAN:
            return (Ready(ok=True, card=card, kind=NOT_REHEARSED, said=v.degraded)
                    if v.degraded in ADMITTED_BY_CONFIGURATION
                    else _not_judged_for_the_scan(project, card, v.degraded))
        if v.degraded in ADMITTED_BY_CONFIGURATION:
            _admitted_without_a_rehearsal(project, ref, v.degraded, by=by)
            return Ready(ok=True, card=card, kind=NOT_REHEARSED, said=v.degraded)
        return (_unjudged_in_shadow(project, ref, v.degraded, by=by) if shadow
                else _check_failed(project, ref, v.degraded, by=by))
    if v.verdict == "split" and v.children:
        try:
            # CLOSED WHILE IT WAS JUDGED: its children would be open cards for the next pickups
            if gone := closed_before_its_pass(
                    project, acts._tracker_for(project).get_ticket(str(ref).lstrip("#"))):
                _forget_tries((name, card))
                return Ready(ok=False, card=card, said=gone)
            note = acts._do_split(SplitInput(project=name, issue=str(ref).lstrip("#"),
                                             children=v.children, reasons=v.reasons))
        except Exception as exc:  # noqa: BLE001 — nothing is started; see `_split_failed`
            refusal = _the_split_refused(exc, acts.ApplicationError)
            if refusal:
                _forget_tries((name, card))
                return _split_refused_at_the_door(project, ref, card, refusal, acts)
            if by == THE_SCAN:
                return _not_judged_for_the_scan(project, card, f"the split failed: {exc}")
            return _split_failed(project, ref, list(v.children), str(exc),
                                 by_hand=acts._split_by_hand)
        _forget_tries((name, card))
        return Ready(ok=False, card=card, split=True, said=str(note or "")[:600])
    _forget_tries((name, card))
    if v.verdict == "fit" and getattr(v, "would_have_held", ""):
        # IN SHADOW: judged, recorded, and not held (`_do_preflight` recorded the verdict)
        log.warning("%s %s %s (%s, %s) — %s — the door stands in shadow: recorded, and the card "
                    "starts", WOULD_HAVE_HELD, name, card, getattr(v, "kind", "") or REHEARSED,
                    getattr(v, "cause", "") or "?", str(v.would_have_held)[:300])
        return Ready(ok=True, card=card, kind=getattr(v, "kind", "") or REHEARSED,
                     said=str(v.would_have_held)[:1200], would_have_held=True)
    if v.verdict == "fit":
        return Ready(ok=True, card=card, plan=handed(project, getattr(v, "plan", "") or ""),
                     kind=getattr(v, "kind", "") or REHEARSED)
    return Ready(ok=False, card=card, said=str(v.reasons or v.verdict)[:1200], kind=v.verdict)


def _in_a_circle(project, ref: str, card: str, *, by: str) -> Ready | None:
    """The answer about a card in a circle of waits, or behind one — None for any other card. WHAT
    IT WAITS FOR, NOT WHETHER IT IS READY: asked before the pre-flight, in shadow too, and said on
    the card. The waits are followed from card to card; a chain that could not be read is tried
    again at the next door, as any check that could not run (`_could_not_run`)."""
    from beeverforge.runtime import circles
    from beeverforge.runtime.temporal import activities as acts

    try:
        tracker = acts._tracker_for(project)
        circle, unknown = circles.of_a_card(str(ref), tracker.get_ticket,
                                            key_of=circles.keys_of(project),
                                            gone=acts._not_found)
    except Exception as exc:  # noqa: BLE001 — the pre-flight reads the card too, and says why
        log.warning("BEEVERFORGE_CIRCLES_UNREAD %s %s — what it waits for could not be followed "
                    "(%s); the pre-flight judges it", getattr(project, "name", "?"), card,
                    str(exc)[:160])
        return None
    if circle:
        _forget_tries((str(getattr(project, "name", "") or ""), card))
        said = circles.said(circle, card=ref, language=getattr(project, "language", None))
        log.warning("BEEVERFORGE_IN_A_CIRCLE_OF_WAITS %s %s — %s: not started",
                    getattr(project, "name", "?"), card, circles.shown(circle))
        acts._say_on_the_card(project, tracker, ref, said)
        return Ready(ok=False, card=card, said=said, circle=tuple(circle))
    if unknown:
        why = f"what it waits for is not known: {unknown}"
        return (_not_judged_for_the_scan(project, card, why) if by == THE_SCAN
                else _could_not_run(project, card, why))
    return None


def said_in(project, ref: str, answer, language) -> str:
    """Why `answer` — the door's, just given — does not start `ref`, in `language`, for somebody who
    reads another than the one the project's records are in: said again from what the door recorded
    (`Verdict.missing`), a question in the words it was asked in, and what exists in no words but
    the records' said to be written on the card — as the whole is when nothing of it was recorded.
    NEVER RAISES."""
    from beeverforge.product import contract, techlead_asks

    on_the_card = techlead_asks.written_on(ref, language)
    try:
        found = latest(project, _canonical(ref))
    except Exception as exc:  # noqa: BLE001 — where it is written is an answer
        log.info("what the door recorded of %s could not be read (%s)", ref, str(exc)[:120])
        found = None
    if found is None or found.ready or found.said[:200] != str(answer.said or "")[:200]:
        return on_the_card
    items = [m for m in map(contract.Missing.from_dict, found.missing) if m is not None]
    theirs = [m for m in items if contract.in_any_language(m)]
    if not theirs:
        return on_the_card
    said = contract.sentence(theirs, language)
    return said if len(theirs) == len(items) else f"{said} {on_the_card}"


def _the_split_refused(exc: BaseException, error: type[BaseException]) -> str:
    """The sentence a proposed split was refused with (#1148/#1198), when `exc` is the split
    activity's `SplitRefused` (`error`: its `ApplicationError`); "" when the failure is anything
    else. `error` is handed in by the door, which already imported the engine's code, so this
    module asks the engine for nothing of its own."""
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, error) and getattr(cur, "type", "") == "SplitRefused":
            return line_of(str(getattr(cur, "message", "")), SPLIT_REFUSAL_MAX_CHARS,
                           "this refusal")
        cur = cur.__cause__
    return ""


def _split_refused_at_the_door(project, ref: str, card: str, refusal: str, acts) -> Ready:
    """A PROPOSED SPLIT THE DOOR MAY NOT CARRY OUT (#1198): no child was filed, and the parent is
    the card's content — put back in the backlog awaiting refinement with the refusal's sentence,
    and put to its product owner as every start-check refusal is. Before, it was taken for a split
    that failed: retried at every door and the operators told "split failed". `acts` is the
    engine's code, handed in by the door that already imported it. NEVER RAISES."""
    name = str(getattr(project, "name", "") or "")
    log.warning("BEEVERFORGE_SPLIT_REFUSED_AT_THE_DOOR %s %s — %s", name, card, refusal[:300])
    try:
        tracker = acts._tracker_for(project)
        ticket = tracker.get_ticket(str(ref).lstrip("#"))
        acts._return_unready(project, tracker, ticket, refusal,
                             str(getattr(project, "language", "") or ""))
    except Exception as exc:  # noqa: BLE001 — the door never raises; the refusal still holds it
        log.warning("BEEVERFORGE_SPLIT_REFUSED_AT_THE_DOOR %s %s — it could not be routed for "
                    "refinement (%s)", name, card, str(exc)[:160])
    said = line_of(refusal, SPLIT_REFUSAL_SAID_MAX_CHARS, "this refusal")
    return Ready(ok=False, card=card, said=said, kind="not_ready")


def _split_failed(project, ref: str, children: list, why: str, *, by_hand) -> Ready:
    """A CARD JUDGED TOO LARGE WHOSE SPLIT COULD NOT BE MADE (the forge refused a child, the
    parent could not be closed): nothing starts, and the next door tries again — a forge that
    hiccupped answers the second time. BOUNDED, AND A PERSON IS TOLD: at the `TRIES`-th door in a
    row the operators are told, and the card goes to its product owner to be split by hand
    (`by_hand`: `activities._split_by_hand`, handed in by the door, which holds the engine's
    side), recorded so the same text is not judged again. It was tried again at every door for
    ever — a model call and a "too large" comment each time — and nobody was told."""
    name, card = str(getattr(project, "name", "") or ""), _canonical(ref)
    _UNCHECKED.pop((name, card), None)
    tries = _TRIED.get((name, card), 0) + 1
    _TRIED[(name, card)] = tries
    log.warning("BEEVERFORGE_SPLIT_AT_THE_DOOR_FAILED %s %s — the card was judged too large and "
                "its split failed (%s); it is not started (try %d of %d)", name, card, why[:160],
                tries, TRIES)
    if tries < TRIES:
        return Ready(ok=False, card=card, could_not_run=f"the split failed: {why}"[:300])
    _TRIED.pop((name, card), None)
    tell_the_operators(project, card, _words(getattr(project, "language", None))[
        "split_failed"].format(card=_shown(card), why=why[:300], tries=tries))
    try:
        said = by_hand(project, str(ref), children, why)
    except Exception as exc:  # noqa: BLE001 — still not started; the operators were told above
        log.warning("BEEVERFORGE_SPLIT_AT_THE_DOOR_FAILED %s %s — and it could not be sent to "
                    "its product owner to split by hand (%s)", name, card, str(exc)[:160])
        return Ready(ok=False, card=card, could_not_run=f"the split failed: {why}"[:300])
    return Ready(ok=False, card=card, said=said[:1200], kind="split")


def _not_judged_for_the_scan(project, card: str, why: str) -> Ready:
    """The answer to `THE_SCAN` when the door could not do its work: the card is held with the
    cause, by the scan. The tries, the admission and what is told are its real start's."""
    log.warning("%s %s %s — %s; only its paths were asked for", COULD_NOT_RUN,
                getattr(project, "name", "?"), card, why[:200])
    return Ready(ok=False, card=card, could_not_run=why[:300])


def _could_not_run(project, card: str, why: str) -> Ready:
    """What still holds a card when the door cannot do its work: the proof plan cannot be written,
    or what the card waits for cannot be read. Nothing starts, the next door tries again, and after
    `TRIES` in a row the operators are told — once, by name, in the log and on the channel."""
    name = str(getattr(project, "name", "") or "")
    _UNCHECKED.pop((name, card), None)
    tries = _TRIED.get((name, card), 0) + 1
    _TRIED[(name, card)] = tries
    log.warning("%s %s %s — %s; not started, tried again at the next door (try %d of %d)",
                COULD_NOT_RUN, name, card, why[:200], tries, TRIES)
    if tries == TRIES:
        tell_the_operators(project, card, _words(getattr(project, "language", None))[
            "still_waits"].format(card=_shown(card), why=why[:300], tries=tries))
    if tries >= TRIES and why.startswith(UNWRITTEN):
        _SPENT[(name, card)] = (time.time() + SPENT_AGAIN_S, why[:300])
    return Ready(ok=False, card=card, could_not_run=why[:300])


def _check_failed(project, ref: str, why: str, *, by: str) -> Ready:
    """AT A GATE, A CHECK THAT COULD NOT RUN holds the card until the `TRIES`-th door in a row, and
    then the card starts, not checked: a broken check must not leave a card waiting on the people
    who run the factory. Recorded, said on the card and to the operators."""
    name, card = str(getattr(project, "name", "") or ""), _canonical(ref)
    tries = _UNCHECKED.get((name, card), 0) + 1
    _UNCHECKED[(name, card)] = tries
    if tries < TRIES:
        doors = _TRIED[(name, card)] = _TRIED.get((name, card), 0) + 1
        log.warning("%s %s %s — %s; not started, tried again at the next door (try %d of %d)",
                    COULD_NOT_RUN, name, card, why[:200], tries, TRIES)
        if doors == TRIES:      # held in turns by this and by something else
            tell_the_operators(project, card, _words(getattr(project, "language", None))[
                "still_waits"].format(card=_shown(card), why=why[:300], tries=doors))
        return Ready(ok=False, card=card, could_not_run=why[:300])
    _forget_tries((name, card))
    log.warning("%s %s %s — %s; the card starts, not checked (try %d of %d)",
                COULD_NOT_RUN, name, card, why[:200], tries, TRIES)
    _admitted_without_a_rehearsal(project, ref, f"not checked: {why}"[:300], by=by)
    words = _words(getattr(project, "language", None))
    tell_the_operators(project, card, words["could_not_run"].format(
        card=_shown(card), why=why[:300], tries=tries))
    _say_it_started_unchecked(project, ref, words["started_unchecked"], why, tries)
    return Ready(ok=True, card=card, kind=NOT_REHEARSED, could_not_run=why[:300])


def starts_unchecked(project, answer: Ready) -> bool:
    """Whether `answer` is the gate's start after `TRIES` failed checks (`_check_failed`): the one
    unjudged start a card is told of, and one the Tech Lead may queue. In shadow an unjudged start
    is the door holding nothing, which is no reason to call a card ready."""
    return bool(answer.ok and answer.could_not_run and mode_of(project) != SHADOW)


def _say_it_started_unchecked(project, ref: str, sentence: str, why: str, tries: int) -> None:
    """One note on the card: it starts without its check, and why. NEVER RAISES."""
    from beeverforge.runtime.boxed_job import redact
    from beeverforge.runtime.temporal import activities as acts

    try:
        acts._say_on_the_card(project, acts._tracker_for(project), f"#{str(ref).lstrip('#')}",
                              sentence.format(why=redact(why)[:300], tries=tries))
    except Exception as exc:  # noqa: BLE001 — the card starts whether or not it was told
        log.warning("%s %s %s — the card starts, and could not be told it starts unchecked (%s)",
                    COULD_NOT_RUN, getattr(project, "name", "?"), _canonical(ref),
                    str(exc)[:160])


def _unjudged_in_shadow(project, ref: str, why: str, *, by: str) -> Ready:
    """IN SHADOW A DOOR THAT COULD NOT RUN HOLDS NOTHING EITHER: the card starts unjudged, recorded
    as such so its job's pre-flight finds a verdict, and the log says it by name. (In gate the same
    door is tried again first: `_check_failed`.)"""
    log.warning("%s %s %s — %s; the door stands in shadow: the card starts, not judged",
                COULD_NOT_RUN, getattr(project, "name", "?"), _canonical(ref), why[:200])
    _admitted_without_a_rehearsal(project, ref, f"not judged, in shadow: {why}"[:300], by=by)
    return Ready(ok=True, card=_canonical(ref), kind=NOT_REHEARSED, could_not_run=why[:300])


def _admitted_without_a_rehearsal(project, ref: str, why: str, *, by: str) -> None:
    """A card admitted without a rehearsal (the pre-flight is off, an e2e run, a change already
    open, or a check that could not run) is recorded as such, so its job's pre-flight finds a
    verdict and the operators' view can say how many cards started unrehearsed."""
    from beeverforge.runtime import endings
    from beeverforge.runtime.temporal import activities as acts

    try:
        ticket = acts._tracker_for(project).get_ticket(str(ref).lstrip("#"))
        record(project, Verdict(card=str(ticket.id), digest=endings.digest(ticket), ready=True,
                                kind=NOT_REHEARSED, said=why, by=by))
    except Exception as exc:  # noqa: BLE001 — the job's pre-flight then says it was not verified
        log.warning("%s %s %s — admitted without a rehearsal (%s) and not recorded (%s)",
                    UNRECORDED, getattr(project, "name", "?"), ref, why, str(exc)[:160])


def force(project, card: str, *, by: str, digest: str) -> Verdict:
    """A product admin starts a card the door refused AS IT IS: recorded as a verdict of its own,
    over the refusal it was forced over, so the job's pre-flight proceeds, the log says it
    (`FORCED_NOT_READY`), and a delivery of it is counted as a FALSE HOLD."""
    before = latest(project, card)
    over = ({"kind": before.kind, "cause": before.cause, "digest": before.digest,
             "at": before.at, "said": before.said[:400]}
            if before is not None and not before.ready else {})
    verdict = Verdict(card=card, digest=digest, ready=True, kind=FORCED, by=by, over=over,
                      code_commit=before.code_commit if before else "",
                      context_commit=before.context_commit if before else "")
    record(project, verdict)
    log.warning("%s %s %s started as it is, though the door found it not ready (%s) — %s forced "
                "it", FORCED_NOT_READY, getattr(project, "name", "?"), _canonical(card),
                (over.get("said") or "could not check")[:200], by)
    return verdict


# ── the job reads the verdict ───────────────────────────────────────────────────────────────────

def in_the_job(project_name: str, issue: str):
    """THE JOB'S PRE-FLIGHT, NOW THAT READINESS IS BEFORE THE LANE: no model, no checkout — the
    verdict its door recorded, read for the card as it reads now. A ready verdict for this digest
    is `fit`, carrying the verified plan's `touches` for the gather; anything else is `unverified`:
    the card changed between its door and its job, or reached the engine past every door. The job
    then ends without a pass and the card stays in its queue for the next door."""
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import endings
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import PreflightVerdict

    project = ProjectRegistry().get(project_name)
    tracker = acts._tracker_for(project)
    elsewhere = acts._belongs_elsewhere_said(project, tracker, issue)
    if elsewhere:
        return PreflightVerdict(verdict="unclear", questions=[elsewhere], reasons=elsewhere)
    language = getattr(project, "language", None)
    try:
        ticket = tracker.get_ticket(issue)
        now = endings.digest(ticket)
    except Exception as exc:  # noqa: BLE001 — not read is not verified: the next door asks
        said = _words(language)["unread_in_the_job"].format(card=_shown(issue),
                                                             why=str(exc)[:160])
        log.warning("%s %s %s — %s", NOT_VERIFIED, project_name, issue, said)
        return PreflightVerdict(verdict="unverified", reasons=said)
    if said := closed_before_its_pass(project, ticket):
        # CLOSED SINCE ITS DOOR: the text is the one verified, and nobody wants the work
        return PreflightVerdict(verdict="unverified", reasons=said)
    verdict = latest(project, str(ticket.id))
    if verdict is not None and verdict.ready and verdict.digest == now:
        return PreflightVerdict(verdict="fit", touches=list(verdict.touches),
                                reasons=f"verified before the lane ({verdict.kind}, "
                                        f"{verdict.at[:19]})")
    if verdict is not None and verdict.shadow and verdict.digest == now:
        # JUDGED IN SHADOW AND NOT HELD: its door recorded what it would have said, and let it by
        return PreflightVerdict(verdict="fit", touches=list(verdict.touches),
                                reasons=f"judged before the lane in shadow ({verdict.kind}, "
                                        f"{verdict.at[:19]}): it would have been held, and was "
                                        f"not")
    said = _words(language)["not_verified"].format(card=_shown(issue))
    log.warning("%s %s %s — %s", NOT_VERIFIED, project_name, issue,
                "its verdict is for another text" if verdict is not None else "it has no verdict")
    return PreflightVerdict(verdict="unverified", reasons=said)


def closed_before_its_pass(project, ticket) -> str:
    """The sentence a job ends with when its card is closed and no pass of it has run, or `""`
    while the card is open."""
    if str(getattr(ticket, "state", None) or "open").lower() != "closed":
        return ""
    said = _words(getattr(project, "language", None))["closed_in_the_job"].format(
        card=_shown(ticket.id))
    log.warning("BEEVERFORGE_CARD_CLOSED_BEFORE_ITS_PASS %s %s — %s",
                getattr(project, "name", "?"), ticket.id, said)
    return said


def handed(project, plan: str) -> str:
    """`plan` AS THE BUILDER IS HANDED IT — at a gate, whole; IN SHADOW, NOTHING. A door that
    stands in shadow measures, holds nothing and changes nothing: a run of its project is exactly
    the run it would have been, so a plan it verified is recorded (`record`), compared with what
    the run then changed (`compared`), and reaches no brief. ONE PLACE, read by every way a plan
    leaves the record: the door's answer, the pre-flight's, and the builder's `## Plan`."""
    return plan if mode_of(project) == GATE else ""


def plan_for(project, ticket) -> str:
    """The verified plan the builder is handed as its `## Plan` (`handed`: at a gate only): the
    newest ready verdict of `ticket` whose digest is the card's now — `""` when there is none, or
    the door stands in shadow (the builder investigates, as it always did). NEVER RAISES."""
    from beeverforge.runtime import endings

    try:
        if not handed(project, "asked"):
            return ""
        verdict = latest(project, str(getattr(ticket, "id", "")))
        if verdict is None or not verdict.ready or not verdict.plan:
            return ""
        return verdict.plan if verdict.digest == endings.digest(ticket) else ""
    except Exception as exc:  # noqa: BLE001 — the builder plans for itself, as before
        log.info("BEEVERFORGE_PLAN_UNREAD the rehearsed plan of %s %s could not be read (%s) — "
                 "the builder plans", getattr(project, "name", "?"), getattr(ticket, "id", "?"),
                 str(exc)[:160])
        return ""


def steps_for(project, ticket) -> tuple[dict, ...]:
    """The steps of the plan the builder is handed (`plan_for`: the same verdict, the same
    door) — `()` where no plan is handed. NEVER RAISES."""
    if not plan_for(project, ticket):
        return ()
    verdict = latest(project, str(getattr(ticket, "id", "")))
    return tuple(s for s in verdict.steps if isinstance(s, dict)) if verdict else ()


# ── the plan, measured against what the run changed ────────────────────────────────────────────

def proofs_of(steps) -> list[tuple[int, str]]:
    """`(criterion, file)` for each file a plan's steps are compared by: THE FILE A STEP'S CHECK
    NAMES — the test it adds or runs, the document read against the criterion
    (`contract.checked_file`) — else the files the step creates. A step that names neither (a
    gate, a person's look, with nothing created) has nothing to look for."""
    from beeverforge.product import contract

    out: list[tuple[int, str]] = []
    for step in steps or ():
        if not isinstance(step, dict):
            continue
        try:
            n = int(step.get("criterion") or 0)
        except (TypeError, ValueError):
            n = 0
        named = contract.checked_file(str(step.get("check") or ""))
        files = [named] if named else [contract.relative(str(c)) for c in step.get("creates") or ()]
        out += [(n, f) for f in dict.fromkeys(files) if f]
    return out


def compared(project, card: str, result) -> bool | None:
    """WHAT THE CHANGE DID WITH THE PLAN, recorded beside the verdict when a run of `card` ends
    with a change — a pull request, or documents delivered. MECHANICAL, no model: per planned
    proof (`proofs_of`), the file the plan named is in the change or it is not.

    The change is the files the run's result says it touched (`RunResult.changed_paths`) and the
    documents it delivers (`documents`; a plan names one under the outbox). A proof found is
    PRESENT whatever else is unknown. One not found is ABSENT only when the change is known whole
    — the diff was read and the list was not cut, or the card delivers documents alone, which
    carries nothing else — else it is NOT TOLD (None): an unread diff, a cut list, a result from
    a box older than the list.

    Returns whether the plan MATCHED — every proof present; False when one is absent; None when
    nothing was compared (no recorded plan for the card, a run that ended with no change, a plan
    that names no file) or a proof could not be told. Counted ONCE PER CARD AND TEXT: the first
    change. The same in shadow and at a gate; the row says how the door stood."""
    from beeverforge.product.delivery import DOCUMENTS, OUTBOX

    had = latest(project, card)
    if had is None or not had.ready or not had.steps:
        return None         # no verified plan was recorded for this card
    documents = [str(getattr(d, "path", "") or "")
                 for d in getattr(result, "documents", None) or ()]
    if not getattr(result, "pr_url", None) and not documents:
        return None         # the run ended with no change: nothing to compare yet
    listed = [str(p) for p in getattr(result, "changed_paths", None) or ()]
    counted = getattr(result, "changed_count", None)
    change = {*listed, *documents, *(f"{OUTBOX}/{d}" for d in documents)}
    whole = (counted is not None and counted == len(listed)) or (
        getattr(result, "delivers", "") == DOCUMENTS and not getattr(result, "pr_url", None))
    proofs = [{"criterion": n, "file": file,
               "present": True if file in change else False if whole else None}
              for n, file in proofs_of(had.steps)]
    states = [p["present"] for p in proofs]
    matched = (False if False in states else None if (None in states or not states) else True)
    why = ("" if matched is not None else "the plan names no file" if not states
           else "the change could not be read whole")
    if matched is None:
        log.warning("%s %s %s — %s; the plan is neither matched nor unmatched",
                    PLAN_NOT_COMPARED, getattr(project, "name", "?"), _canonical(card), why)
    count(project, card, PLAN_COMPARED, once=had.digest[:16] or had.at, facts={
        "digest": had.digest, "door": mode_of(project), "matched": matched, "why": why,
        "planned": len(proofs), "present": states.count(True), "absent": states.count(False),
        "proofs": proofs[:PROOFS_MAX], "pr": str(getattr(result, "pr_url", "") or "")[:300]})
    return matched


# ── the operators ───────────────────────────────────────────────────────────────────────────────

#: What was said to the operators, per process: `(project, card, sentence)` — once, not per door.
_TOLD: BoundedDict[tuple[str, str, str], bool] = BoundedDict(4096)


def tell_the_operators(project, card: str, sentence: str, *, once: str = "") -> bool:
    """Say `sentence` to the people who run this deployment: the log, by name, and the project's
    channel (its notifier). Once per (project, card, `once`) in this process — `once` is the
    caller's own key when the sentence holds something that changes without the matter changing
    (a path), and the sentence itself when it gives none. Returns whether a channel took it; the
    log line is said whatever the channel does."""
    name = str(getattr(project, "name", "") or "")
    key = (name, _canonical(card), (once or sentence)[:200])
    if key in _TOLD:
        return False
    _TOLD[key] = True
    log.warning("BEEVERFORGE_TOLD_THE_OPERATORS %s %s — %s", name, _canonical(card), sentence)
    try:
        from beeverforge.factory import notifier_for_project

        notifier_for_project(project).notify(message=sentence, level="warning")
        _wrote()
        return True
    except Exception as exc:  # noqa: BLE001 — a channel is an add-on; the log line is the record
        log.warning("BEEVERFORGE_OPERATORS_CHANNEL_FAILED could not tell the operators of %s on "
                    "a channel (%s) — the log line is the "
                    "only record", name, str(exc)[:160])
        return False


# ── the counters ────────────────────────────────────────────────────────────────────────────────

def count(project, card: str, counter: str, *, once: str, facts: dict) -> bool:
    """Count one of `COUNTERS` for `card`, ONCE per `once` (a key the caller chooses: the job's
    run, the card's digest), in the deployment's store. Returns whether it was counted now. A
    count the store could not take is said in the log, by name, and never raised; a `counter`
    that is not one of `COUNTERS` is the caller's mistake, and raises `ValueError`."""
    from beeverforge.observability.metrics import MetricRecord

    if counter not in COUNTERS:
        raise ValueError(f"{counter!r} is not a readiness counter ({', '.join(COUNTERS)})")
    name = str(getattr(project, "name", "") or "")
    ref = _canonical(card)
    log.warning("%s %s %s %s — %s", COUNTED, counter, name, ref,
                "; ".join(f"{k}={str(v)[:120]}" for k, v in facts.items()))
    sink = _sink()
    if sink is None:
        return False
    at = _now()
    try:
        counted = bool(sink.record_if_absent(MetricRecord(
            project=name, ticket=ref, ts=at, kind=COUNT_KIND,
            extra={"counter": counter, "card": ref, "at": at, **facts}),
            key=f"{_COUNT_PREFIX}{counter}#{ref}#{once}"))
    except Exception as exc:  # noqa: BLE001 — the log line above is the count's record
        log.warning("%s %s %s %s — the store did not take the count (%s)", UNRECORDED, counter,
                    name, ref, str(exc)[:160])
        return False
    if counted:
        _wrote()
    return counted


def _wrote() -> None:
    """A WRITE OF THE RUNNING TURN'S, when the door before the lane is asked inside one (#1016) —
    a person's queue reaches it through the Tech Lead: a verdict or a counter the store took, the
    operators told on a channel. A Stop heard after it never says that nothing was recorded. Free,
    and nothing, outside a turn."""
    from beeverforge.product import stop

    stop.wrote()


def counters_of(rows, project: str = "") -> dict:
    """The counters from metrics rows a caller already read (the dashboard's scan): how many of
    each, the rows of what the door got right or wrong, newest first — what feeds the labelled
    set — and the comparisons of the plans (`compared`). BOUNDED: 50 rows, `PLANS_SHOWN` plans."""
    out: dict = {"escaped": 0, "false_holds": 0, "held": 0, "would_have_held": 0, "caught": 0,
                 "ended_unsaid": 0, "plans_recorded": 0, "plans_compared": 0,
                 "plans_matched": 0, "rows": [], "plans": []}
    keys = {ESCAPED: "escaped", FALSE_HOLD: "false_holds", HELD: "held",
            WOULD_HOLD: "would_have_held", CAUGHT: "caught", PLAN_RECORDED: "plans_recorded",
            ENDED_UNSAID: "ended_unsaid"}
    for raw in rows or []:
        if not isinstance(raw, dict) or raw.get("kind") != COUNT_KIND:
            continue
        if project and str(raw.get("pk") or raw.get("project") or "") != project:
            continue
        extra = raw.get("extra") or {}
        counter = str(extra.get("counter") or "")
        if counter == PLAN_COMPARED:
            # COMPARED is a plan whose every proof could be told; MATCHED, one whose every proof
            # is in the change. One that could not be told (`matched` None) is neither.
            matched = extra.get("matched")
            out["plans_compared"] += matched is not None
            out["plans_matched"] += matched is True
            out["plans"].append(dict(extra))
            continue
        if counter not in keys:
            continue
        out[keys[counter]] += 1
        if counter in (HELD, WOULD_HOLD, PLAN_RECORDED):
            continue        # counted; the rows a person reads are what the door got right or wrong
        out["rows"].append({k: v for k, v in extra.items() if k != "plan"})
    for shown, most in (("rows", 50), ("plans", PLANS_SHOWN)):
        out[shown].sort(key=lambda r: str(r.get("at") or ""), reverse=True)
        out[shown] = out[shown][:most]
    return out


def counters(project) -> dict | None:
    """The counters of `project`, read from its store — None when they could not be read (said
    in the log), which every reader says as unknown, never as zero."""
    name = str(getattr(project, "name", project) or "")
    sink = _sink()
    if sink is None:
        return None
    try:
        rows = sink.records_under(name, _COUNT_PREFIX)
    except Exception as exc:  # noqa: BLE001 — said as unknown by the reader
        log.warning("%s the readiness counters of %s could not be read (%s)", UNRECORDED, name,
                    str(exc)[:160])
        return None
    return counters_of([{**r, "kind": r.get("kind") or COUNT_KIND} for r in rows], name)


def escaped(project, card: str, *, cause: str, reason: str, finding: dict | None = None,
            cost_usd: float | None = None, once: str = "") -> bool:
    """A run ended without delivery for a cause the door should have caught — the card's content,
    or a capability this deployment lacks — counted with the card, the verdict it had, the
    builder's finding and what the run cost. A builder that changed nothing and GAVE NO REASON is
    counted too, and APART (`ENDED_UNSAID`): it is not shown to be the door's miss, nor its catch.
    """
    from beeverforge.contracts import refinement

    if cause not in (refinement.CARD_CONTENT, refinement.PLATFORM_CAPABILITY,
                     refinement.NO_REASON):
        return False
    had = latest(project, card)
    # IN SHADOW the card ran whatever the door said. A card it WOULD HAVE HELD that ended so is
    # what the door was right about (CAUGHT); one it would have started is an escape, as in gate.
    # An end with no reason is neither: nobody can tell the card from the builder there
    counter = (ENDED_UNSAID if cause == refinement.NO_REASON
               else CAUGHT if had is not None and had.shadow and not had.ready else ESCAPED)
    return count(project, card, counter, once=once or _now(), facts={
        "cause": cause, "reason": " ".join(str(reason or "").split())[:400],
        "finding": finding or {}, "cost_usd": cost_usd,
        "verdict": ({"kind": had.kind, "ready": had.ready, "at": had.at, "digest": had.digest,
                     "shadow": had.shadow, "would_have_said": had.said[:400] if had.shadow
                     else ""} if had is not None else {})})


def held(project, card: str, *, digest: str, cause: str, kinds, shadow: bool) -> bool:
    """The door found `card` not ready: counted ONCE PER CARD AND TEXT — HELD when it held the
    card, WOULD HOLD when it stands in shadow and let it by. The denominators of the two mistakes:
    a false hold is one of these that was delivered, and what was right is the rest."""
    return count(project, card, WOULD_HOLD if shadow else HELD, once=digest[:16] or _now(),
                 facts={"cause": cause, "kinds": sorted({str(k) for k in kinds})[:12]})


def delivered(project, card: str) -> bool:
    """A job of `card` delivered. When its start was FORCED over a refusal of the same text — the
    door said not ready, a product admin started it unchanged, and it was built — the refusal was a
    FALSE HOLD, counted once per card and digest. IN SHADOW every card the door would have held
    runs, so every one that is delivered is counted, forced by nobody."""
    had = latest(project, card)
    if had is not None and had.shadow and not had.ready:
        # IN SHADOW: the door would have held it, it ran, and it was delivered
        return count(project, card, FALSE_HOLD, once=f"shadow#{had.digest[:16] or _now()}", facts={
            "shadow": True, "refused": {"kind": had.kind, "cause": had.cause, "digest": had.digest,
                                        "at": had.at, "said": had.said[:400]}})
    if had is None or had.kind != FORCED or not had.over:
        return False
    if had.over.get("digest") and had.over.get("digest") != had.digest:
        return False
    return count(project, card, FALSE_HOLD, once=had.digest[:16] or _now(), facts={
        "refused": dict(had.over), "forced_by": had.by, "forced_at": had.at})


# ── the sentences ───────────────────────────────────────────────────────────────────────────────

_SAID_TABLE = {
    "en": {
        "could_not_run": "The factory could not check whether card {card} is ready to build, "
                         "{tries} times in a row: {why}. The card started without its check; "
                         "look at the worker's log for BEEVERFORGE_REHEARSAL_COULD_NOT_RUN.",
        "still_waits": "The factory could not check whether card {card} is ready to build, "
                       "{tries} times in a row: {why}. The card is not started until it can; "
                       "look at the worker's log for BEEVERFORGE_REHEARSAL_COULD_NOT_RUN.",
        "started_unchecked": "⚠️ This card starts without its check: the factory could not check "
                             "whether it is ready to build, {tries} times in a row ({why}). Nobody "
                             "has to do anything: if it cannot be built as written, the build "
                             "stops and says why.",
        "split_failed": "Card {card} was judged too large for one run and the factory could not "
                        "split it, {tries} times in a row: {why}. It was sent to its product "
                        "owner to be split by hand; look at the worker's log for "
                        "BEEVERFORGE_SPLIT_AT_THE_DOOR_FAILED.",
        "not_verified": "Not started: {card} was not verified before it took the lane (it changed "
                        "after its check, or reached the factory past every door). It stays in "
                        "its queue and is checked again at the next pickup.",
        "map_behind": "The code map of {project} could not be refreshed after {tries} tries, so it "
                      "describes the code as it was before: {why}. Nothing waits for it; the next "
                      "merge and the next scheduled refresh try again.",
        "map_behind_a_merge": "The code map of {project} could not be refreshed after {card} "
                              "merged, in {tries} tries, so it describes the code as it was "
                              "before: {why}. Nothing waits for it; the next merge and the next "
                              "scheduled refresh try again.",
        "memory_behind": "The product role's memory of {project} is {hours} hours or more behind "
                         "its conversations: {lines} lines, {chars} characters, in "
                         "{conversations} conversations are not read yet, the oldest said at "
                         "{oldest}. The role does not hold what was said in them. The knowledge "
                         "tick keeps reading; this is not said again until the memory has "
                         "caught up.",
        "map_behind_no_cause": "no try ended with a cause of its own, each was interrupted",
        "map_behind_interrupted": "The last try was interrupted: the worker running it stopped "
                                  "answering{at}, as it does when it is restarted.",
        "map_behind_interrupted_at": " while on `{step}`",
        "closed_in_the_job": "Not started: {card} is closed.",
        "unread_in_the_job": "Not started: {card} could not be read to confirm it was verified "
                             "before the lane ({why}). It stays in its queue and is checked "
                             "again at the next pickup.",
        "descriptions_behind": "The descriptions of the code of {source} are not catching up: for "
                               "{rounds} refreshes in a row the areas with no description that "
                               "matches the code did not go down, and {count} are left. {reasons}. "
                               "Readers are sent to the code of these areas instead; this is not "
                               "said again until every area is described.",
        "descriptions_not_renewed": "The descriptions of the code of {source} were not renewed "
                                    "this refresh: {reason}. Until it is fixed no description "
                                    "is renewed and the map falls behind the code; this is not "
                                    "said again by this worker.",
        "behind_refused": "the agent's pass failed",
        "behind_unreadable": "the agent's answer could not be read",
        "behind_unowned": "no module of the map owns the files it cites",
        "behind_no-agent": "no agent is configured to write a description",
        "behind_waiting": "each refresh's time ran out before it was reached",
        "behind_rounds": "{n} refreshes",
    },
    "pt-BR": {
        "could_not_run": "A fábrica não conseguiu verificar se o cartão {card} está pronto para "
                         "construir, {tries} vezes seguidas: {why}. O cartão começou sem a "
                         "verificação; veja no log do worker "
                         "BEEVERFORGE_REHEARSAL_COULD_NOT_RUN.",
        "still_waits": "A fábrica não conseguiu verificar se o cartão {card} está pronto para "
                       "construir, {tries} vezes seguidas: {why}. O cartão não começa enquanto "
                       "não for possível; veja no log do worker "
                       "BEEVERFORGE_REHEARSAL_COULD_NOT_RUN.",
        "started_unchecked": "⚠️ Este cartão começa sem a verificação: a fábrica não conseguiu "
                             "verificar se ele está pronto para construir, {tries} vezes seguidas "
                             "({why}). Ninguém precisa fazer nada: se ele não puder ser construído "
                             "como está escrito, a construção para e diz o motivo.",
        "split_failed": "O cartão {card} foi julgado grande demais para uma execução e a fábrica "
                        "não conseguiu dividi-lo, {tries} vezes seguidas: {why}. Ele foi enviado "
                        "ao product owner para ser dividido à mão; veja no log do worker "
                        "BEEVERFORGE_SPLIT_AT_THE_DOOR_FAILED.",
        "not_verified": "Não iniciado: {card} não foi verificado antes de ocupar a raia (mudou "
                        "depois da verificação, ou chegou à fábrica sem passar por uma porta). "
                        "Ele fica na fila e é verificado de novo na próxima coleta.",
        "map_behind": "O mapa do código de {project} não pôde ser atualizado em {tries} "
                      "tentativas e descreve o código como era antes: {why}. Nada fica à espera "
                      "dele; o próximo merge e a próxima atualização agendada tentam de novo.",
        "map_behind_a_merge": "O mapa do código de {project} não pôde ser atualizado depois do "
                              "merge de {card}, em {tries} tentativas, e descreve o código como "
                              "era antes: {why}. Nada fica à espera dele; o próximo merge e a "
                              "próxima atualização agendada tentam de novo.",
        "memory_behind": "A memória do product owner de {project} está {hours} horas ou mais "
                         "atrás das conversas: {lines} linhas, {chars} caracteres, em "
                         "{conversations} conversas ainda não foram lidas, a mais antiga dita "
                         "em {oldest}. O product owner não guarda o que foi dito nelas. A "
                         "atualização do conhecimento continua a ler; isto não é dito de novo "
                         "até a memória estar em dia.",
        "map_behind_no_cause": "nenhuma tentativa terminou com uma causa própria, todas foram "
                               "interrompidas",
        "map_behind_interrupted": "A última tentativa foi interrompida: o worker que a executava "
                                  "parou de responder{at}, como acontece quando é reiniciado.",
        "map_behind_interrupted_at": " durante `{step}`",
        "closed_in_the_job": "Não iniciado: {card} está fechado.",
        "unread_in_the_job": "Não iniciado: não foi possível ler {card} para confirmar que foi "
                             "verificado antes da raia ({why}). Ele fica na fila e é verificado "
                             "de novo na próxima coleta.",
        "descriptions_behind": "As descrições do código de {source} não estão acompanhando: em "
                               "{rounds} atualizações seguidas as áreas sem uma descrição que "
                               "corresponda ao código não diminuíram, e restam {count}. {reasons}. "
                               "Quem lê é mandado ao código dessas áreas; isto não é dito de novo "
                               "até que todas estejam descritas.",
        "descriptions_not_renewed": "As descrições do código de {source} não foram renovadas "
                                    "nesta atualização: {reason}. Até que isso seja corrigido "
                                    "nenhuma descrição é renovada e o mapa fica para trás do "
                                    "código; este worker não diz isto de novo.",
        "behind_refused": "a passagem do agente falhou",
        "behind_unreadable": "a resposta do agente não pôde ser lida",
        "behind_unowned": "nenhum módulo do mapa é dono dos arquivos que ela cita",
        "behind_no-agent": "nenhum agente está configurado para escrever uma descrição",
        "behind_waiting": "o tempo de cada atualização acabou antes de chegar a ela",
        "behind_rounds": "{n} atualizações",
    },
}


def _words(language) -> dict[str, str]:
    from beeverforge.product.voice import _pick

    return _pick(_SAID_TABLE, language)


def map_behind_said(project, *, issue: str, why: str, tries: int, interrupted: bool = False,
                    step: str = "") -> str:
    """What the operators read when the code map could not be refreshed, every try spent: the
    last real cause the tries ended with (`why`; "" when every try was interrupted, which is said),
    and, when the last try was interrupted — its worker stopped answering, as when it is restarted
    — that, with the step it was on, quoted as the worker wrote it."""
    words = _words(getattr(project, "language", None))
    cause = " ".join(str(why or "").split()).rstrip(".") or words["map_behind_no_cause"]
    said = words["map_behind_a_merge" if issue else "map_behind"].format(
        project=getattr(project, "name", "") or "", card=_shown(issue) if issue else "",
        why=cause, tries=tries)
    if not interrupted:
        return said
    step = " ".join(str(step or "").split()).replace("`", "'")
    return f"{said} " + words["map_behind_interrupted"].format(
        at=words["map_behind_interrupted_at"].format(step=step) if step else "")


def memory_behind_said(project, *, hours: float, record: dict) -> str:
    """What the operators read when the role's memory of its people and product is a day or more
    behind its conversations (`product/remember.py::late`): numbers and a moment, never a word
    anybody said."""
    words = _words(getattr(project, "language", None))
    return words["memory_behind"].format(
        project=getattr(project, "name", "") or "", hours=f"{hours:g}",
        lines=int(record.get("lines") or 0), chars=int(record.get("chars") or 0),
        conversations=int(record.get("conversations") or 0), oldest=record.get("oldest") or "?")


def descriptions_behind_said(project, *, source: str, memory) -> str:
    """What the operators read when the descriptions of a source's code stopped catching up
    (`knowledge/behind.py`): how many areas, for how many refreshes, and each area under its
    reason, with how long it has been behind. Ten areas a reason, and how many more."""
    from beeverforge.knowledge.behind import by_reason

    words = _words(getattr(project, "language", None))
    parts = []
    for why, areas in by_reason(memory).items():
        shown = ", ".join(f"`{area}` ({words['behind_rounds'].format(n=n)})"
                          for area, n in areas[:10])
        more = f" +{len(areas) - 10}" if len(areas) > 10 else ""
        parts.append(f"{words.get(f'behind_{why}', why)}: {shown}{more}")
    reasons = "; ".join(parts)
    return words["descriptions_behind"].format(
        source=source, rounds=memory.not_shrinking, count=len(memory.modules),
        reasons=reasons[:1].upper() + reasons[1:])


def descriptions_not_renewed_said(project, *, source: str, reason: str) -> str:
    """What the operators read when a refresh could not renew the descriptions at all — the
    manifest or the corrections it must read first could not be: the reason, as the round put it."""
    words = _words(getattr(project, "language", None))
    return words["descriptions_not_renewed"].format(
        source=source, reason=" ".join(str(reason or "").split()).rstrip(".") or "no reason given")


def _shown(ref) -> str:
    text = str(ref).strip()
    return text if "#" in text or "-" in text else f"#{text}"


# ── the commits a run would have ────────────────────────────────────────────────────────────────

def commits_now(project, ticket) -> dict | None:
    """The commits a run of `ticket` would have now — the head of the card's repository as a run
    checks it out, and the commit of the context repository it would be lent — or None when the
    checkout could not be brought up (said in the log). What a verdict and a start check's refusal
    are compared against."""
    from beeverforge.runtime import product_material
    from beeverforge.runtime.card_repo import _ref_repo
    from beeverforge.runtime.temporal import activities as acts

    try:
        repo, _bare = _ref_repo(project, getattr(ticket, "id", ""))
        checkout, _manifest, _url, _token = acts._worker_checkout(project, repo)
    except Exception as exc:  # noqa: BLE001 — not known is not a move
        log.info("BEEVERFORGE_COMMITS_UNREAD the checkout of %s could not be brought up to read "
                 "its head (%s)",
                 getattr(project, "name", "?"), str(exc)[:160])
        return None
    code = acts._head_of(checkout)
    if not code:
        return None
    return {"code": code, "context": product_material.lent_commit(project, ticket)}


def branch_tip_time(project, ticket) -> str | None:
    """When the tip of the card's own branch was committed (ISO) — `""` when the card has no branch
    on the forge, None when it could not be read (said in the log). What a held card is compared
    against: a mending pushed to its branch after its last run ended is a change the card's text
    never shows."""
    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.runtime.card_repo import _ref_repo, branch_of

    ref = getattr(ticket, "id", "")
    repo, _bare = _ref_repo(project, ref)
    token = forge_token_for(project) or deployment_forge_token(project) or ""
    return tip_time_of(clone_url_for(project, repo, token=token), branch_of(project, ref))


def tip_time_of(url: str, branch: str) -> str | None:
    """The commit time (ISO) of `branch`'s tip on the repository at `url`: `""` when it has no such
    branch, None when it could not be read. One `ls-remote`, and a one-commit fetch into a
    throwaway repository only when the branch exists; no checkout is ever written."""
    import subprocess
    import tempfile

    from beeverforge import gitcredential, gitowner, gitpin
    from beeverforge.preview.demand import ls_remote, redact

    tip = ls_remote(url, branch)
    if not tip:
        return tip
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    try:
        with tempfile.TemporaryDirectory(prefix="bf-branch-tip-") as tmp, \
                gitowner.upload_pack(url) as served:
            steps = (gitpin.argv(["init", "-q", "--bare", tmp]),
                     gitpin.argv(["-C", tmp, "fetch", "-q", "--depth=1", *served, "--", url,
                                  f"+refs/heads/{branch}:refs/heads/tip"]),
                     gitpin.argv(["-C", tmp, "log", "-1", "--format=%cI", "refs/heads/tip"]))
            out = ""
            for command in steps:
                command, signed = gitcredential.signed(command, env)
                done = subprocess.run(command, capture_output=True, text=True, timeout=60,
                                      check=False, env=signed)
                if done.returncode:
                    log.info("BEEVERFORGE_COMMITS_UNREAD the tip of %s could not be read (%s)",
                             branch, redact(done.stderr.strip()[:160]))
                    return None
                out = done.stdout.strip()
            return out or None
    except (OSError, subprocess.SubprocessError, gitowner.Refused) as exc:
        log.info("BEEVERFORGE_COMMITS_UNREAD the tip of %s could not be read (%s)", branch,
                 redact(str(exc)[:160]))
        return None


# ── material a person pasted in the thread ──────────────────────────────────────────────────────

#: What the card's body says once the pasted material is filed and cited (ready-before-the-lane
#: §2: material a person pasted in a comment is filed as a document and cited, never left there).
_FILED = {
    "en": {"heading": "## Material filed from the card's thread",
           "line": "- `context:{path}` — pasted by {author} on {date}, filed as a document of the "
                   "product so the builder can open it",
           "said": "_The material pasted in this card's thread is now a document of the product._ "
                   "It was filed as {paths} and cited on the card: the builder cannot open a "
                   "comment, and can open this. The card is checked again at its next door."},
    "pt-BR": {"heading": "## Material arquivado a partir da conversa do cartão",
              "line": "- `context:{path}` — colado por {author} em {date}, arquivado como "
                      "documento do produto para quem constrói conseguir abri-lo",
              "said": "_O material colado na conversa deste cartão agora é um documento do "
                      "produto._ Ele foi arquivado como {paths} e citado no cartão: quem constrói "
                      "não consegue abrir um comentário, e consegue abrir isto. O cartão é "
                      "verificado de novo na próxima porta."},
}


def file_what_was_pasted(project, tracker, ticket) -> list[str]:
    """FILE THE MATERIAL A PERSON PASTED IN THE CARD'S THREAD, AND CITE IT ON THE CARD: tables and
    long quotes its requester or a product admin pasted (`contract.pasted`) — only theirs, whose
    word the card is — each filed as a document of the product (`_filer`: the product module's
    own filing), then the card's body cites each by its path, through the card's door (`edited`).
    Returns the paths filed NOW; `[]` when there was nothing to file, or it could not be (said in
    the log). The card's text changes, so its next door checks it again.

    ONCE: what an earlier door filed is cited on the card, and is not filed again
    (`_already_cited`). The comment stays in the thread, and a door that filed it again at every
    start wrote one more section on the card each time and never routed it to anybody."""
    from beeverforge.contracts.ticket import tracker_requester_of
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product import contract
    from beeverforge.product.board import comment_by_the_platform
    from beeverforge.product.voice import _pick

    name = str(getattr(project, "name", "") or "")
    ref = str(getattr(ticket, "id", "") or "")
    try:
        thread = tracker.comments(ref) or []
    except Exception as exc:  # noqa: BLE001 — nothing is filed from a thread nobody could read
        log.info("BEEVERFORGE_PASTED_UNREAD the thread of %s %s could not be read for pasted "
                 "material (%s)", name, ref, str(exc)[:160])
        return []
    whose = {str(w).strip().lower() for w in (
        tracker_requester_of(ticket), *(getattr(getattr(project, "product", None), "admins",
                                                 None) or ())) if str(w or "").strip()}
    found = [p for p in contract.pasted(
        thread, by_the_platform=comment_by_the_platform)
             if p.author.strip().lower() in whose]
    if not found:
        return []
    cited = getattr(ticket, "raw", "") or ""
    todo = [(n, item) for n, item in enumerate(found, start=1)
            if not _already_cited(cited, _pasted_label(ref, n))]
    if not todo:
        return []
    filer = _filer(project)
    paths: list[str] = []
    lines: list[str] = []
    words = _pick(_FILED, getattr(project, "language", None))
    for n, item in todo:
        label = _pasted_label(ref, n)
        try:
            path = filer(label, item.text.encode("utf-8"), item.author)
        except Exception as exc:  # noqa: BLE001 — the next item is still filed; this one is said
            log.warning("BEEVERFORGE_PASTED_NOT_FILED %s %s — %s (%s)", name, ref, label,
                        str(exc)[:160])
            continue
        if path:
            paths.append(path)
            lines.append(words["line"].format(path=path, author=item.author,
                                              date=item.at[:10] or "?"))
    if not paths:
        return []
    body = (getattr(ticket, "raw", "") or "").rstrip() + "\n\n" + words["heading"] + "\n\n" + \
        "\n".join(lines) + "\n"
    said = words["said"].format(paths=", ".join(f"`{p}`" for p in paths))

    def act():
        card_text.write(tracker, ref, cited, body)

    try:
        moved = transition(project, ref, CardEvent.EDITED, by="tech-lead",
                           facts={"note": said}, act=act, tracker=tracker)
        if getattr(moved, "refused", ""):
            log.warning("BEEVERFORGE_PASTED_NOT_CITED %s %s — filed as %s, and the card's door "
                        "refused the citation (%s)", name, ref, ", ".join(paths), moved.refused)
    except Exception as exc:  # noqa: BLE001 — the documents are filed; the log names them
        log.warning("BEEVERFORGE_PASTED_NOT_CITED %s %s — filed as %s, not cited on the card (%s)",
                    name, ref, ", ".join(paths), str(exc)[:160])
    log.info("BEEVERFORGE_PASTED_FILED %s %s — %s", name, ref, ", ".join(paths))
    return paths


def _pasted_label(ref: str, n: int) -> str:
    """The name the `n`-th pasted item of card `ref` is filed under."""
    return f"card-{str(ref).lstrip('#')}-pasted-{n}.md"


def _already_cited(body: str, label: str) -> bool:
    """Whether the card's `body` already cites the document filed under `label` — as it was filed,
    or with the `-2`, `-3` the filing gives a name already taken."""
    stem = label.rsplit(".", 1)[0]
    return re.search(rf"{re.escape(stem)}(?:-\d+)?\.md\b", body or "") is not None


def _filer(project):
    """How a pasted text is filed: the product module's own filing, into the product's documents
    (`from-chat/`), in the name of who pasted it — a write of the record, under its semaphore."""
    from beeverforge.product.module import ProductModule

    module = ProductModule(project, via="api")

    def filed(label: str, data: bytes, author: str) -> str:
        result = module.file_document(name=label, data=data, brought_by=author,
                                      conversation=f"the card's thread ({label})")
        if not getattr(result, "ok", False):
            raise RuntimeError(getattr(result, "detail", "") or "the document was not filed")
        return str(getattr(result, "ref", "") or "")

    return filed
