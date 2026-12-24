"""How a card's last run ended without delivering, and what every start door does with it.

A START REMEMBERS HOW THE CARD LAST ENDED. The start check used to judge a card by its text alone,
never by its own history — and the strongest evidence that a card will stop is that it stopped
before, for a stated reason, and nothing on it changed since. Measured on a deployment: a card
whose source material was not in the repository ran, changed nothing and parked; a person skipped
it; it came back to the queue with its text unchanged, ran again, parked again for the same reason
and held its project's one lane for hours while five cards waited behind it.

WHAT IS RECORDED. A job that ends without delivering — the run found the card needs refinement
(it changed nothing, the card is not code, its spec or its size is the card's own problem), the
start check would not start it, or a person skipped or stopped it — leaves `ENDED` on the card's
own record, through its door (`lifecycle/card.py`, ADR-0055): the outcome, the reason sentence,
when, who, a DIGEST of what the next run would read of the card (`digest`) and of the requirement
it executes (`product_material.requirement_digest`) — and, for a refinement, its CAUSE and THE
BUILDER'S FINDING, part by part and word for word: what it needed, where it looked, what would
unblock it (`contracts/refinement.py`).

WHAT THE START DOORS DO. Pickup, the manual scan, a start by name and the ask to queue each ask
`held` before anything starts. A card whose latest endings were not lifted since — no change of
the card through the platform, no resume, no answer landed — whose digest is the same, and on
which no person has commented since, is NOT started: it is turned away to the backlog with ONE
comment per (card, digest) that quotes the earlier reason and its date and says what lets it run
(`turn_away`). It never takes the lane. A product admin may start it as it is (`force=yes`), and
that is recorded in the log (`FORCED`).

A CARD AWAITING REFINEMENT IS THE PRODUCT OWNER'S. A run that finds the card needs refinement does
not park any more: the job ends and the lane frees, the card goes back to the backlog awaiting
refinement through its door (`refused`), and the product owner takes it to its requester in a
needs-action conversation. Its start is refused with the refinement sentence until it changes.
The question the product owner is asked is BUILT FROM THE FINDING'S PARTS, never from a clipped
note; an end with no finding says what was found, and one whose builder gave no reason says that.

ROUTED BY CAUSE, IN ONE FUNCTION (`route`). Whatever found that a card cannot be built as written
— a run's end, the start check before any run — hands its cause and its finding to `route`: the
card's content and a builder that gave no reason are the product owner's; a capability the
deployment lacks and a broken environment are the operators', and are never put to the product
owner as a refinement nor recorded on the card as one.

NEVER RAISES AND NEVER HOLDS SILENTLY. A history that cannot be read (a store that does not keep
one, a store that does not answer, a thread that cannot be read) is said in the log, by name, once,
and the card is judged as it always was.

PURE BUT FOR `held_for`, `turn_away`, `stamp_for`, `refinement_end` and `route`, which read the
record and the card and write through the door. The sentences are a voice table, `en` and
`pt-BR`, served through the product voice's choice (Portugal reads its own).
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from beeverforge.contracts import refinement
from beeverforge.contracts import stop as stops
from beeverforge.lifecycle.table import LEFT_UNANSWERED as LEFT
from beeverforge.lifecycle.table import TURNED_AWAY as _TABLE_TURNED_AWAY
from beeverforge.util.bounded import BoundedDict
from beeverforge.util.cut import line_of, line_within

log = logging.getLogger("beeverforge.endings")

#: The fact a door row carries when it is an ending without delivery.
ENDED = "ended_without_delivery"
#: The fact a turned-away move carries: the digest its one comment was written for — the door's
#: table reads it to write that one comment (`lifecycle/table.py`).
TURNED_AWAY = _TABLE_TURNED_AWAY
#: How each ending is named on the record.
REFINEMENT, SKIPPED, STOPPED = "refinement", "skipped", "stopped"
OUTCOMES = (REFINEMENT, SKIPPED, STOPPED)
#: What the log says when an admin starts a card as it is.
FORCED = "BEEVERFORGE_UNCHANGED_FORCED"
#: What the log says when a card's history could not be read, by name.
UNREAD = "BEEVERFORGE_ENDING_UNREAD"
#: What the log says when the forge could not say whether what stopped a card is gone.
CAUSE_UNREAD = "BEEVERFORGE_STOP_CAUSE_UNREAD"
#: The stops the forge alone can see gone, with no new commit: a conflict, and a red check.
_A_CONFLICT = frozenset({stops.CONFLICT, stops.CONFLICT_WHILE_IT_WAITED,
                         stops.FORGE_WILL_NOT_MERGE})
_A_RED_CHECK = frozenset({stops.CHECKS_RED, stops.CHECK_NO_PASS_SETTLES,
                          stops.MERGE_HELD_BY_A_CHECK})
#: The stops that say nothing against the change itself: the run, its limits, the forge or the time
#: ended it. For any other, what was found (a red gate of the factory's, a secret, a check that was
#: loosened, a document nobody proved) is not gone because the forge is green. `""` is a card set
#: aside with no stop. A kind not named here holds.
_NOT_OF_THE_CHANGE = _A_CONFLICT | _A_RED_CHECK | frozenset({
    "", stops.SET_ASIDE, stops.USAGE_LIMIT, stops.LIMIT_OUTLASTED, stops.AGENT_REFUSED,
    stops.AGENT_STOPPED, stops.AGENT_STILL_RUNNING, stops.EFFORT_SPENT, stops.COST_CEILING,
    stops.PASS_OVER_TIME, stops.JOB_FAILED, stops.BOX_FAILED, stops.BOX_HOST_SILENT,
    stops.WORKER_LOST, stops.WORKSPACE_UNPREPARED, stops.WORKSPACE_UNREAD, stops.BRANCH_HELD,
    stops.DELIVERY_UNDECIDED, stops.PLANNER_OVER_TIME, stops.OPEN_CHANGE_UNREAD,
    stops.CHECKS_UNREAD, stops.BRANCH_MOVED, stops.MERGE_SET_BY_SOMEBODY, stops.PUSH_HELD_BACK,
    stops.REBASE_FAILED, stops.MERGE_REFUSED, stops.BEHIND_ITS_BASE, stops.NOT_MERGED_IN_TIME,
    stops.MERGE_UNANSWERED, stops.NO_PLACE_IN_TIME})
#: The forge's words for a pull request that conflicts with nothing (`behind` is not one: a forge
#: may say it before it looked for a conflict).
_NO_CONFLICT = frozenset({"clean", "unstable", "has_hooks", "blocked"})
#: The longest reason a record keeps and a sentence quotes. A finding's parts are kept beside it
#: at their own bounds (`refinement.parts_of`), whole.
REASON_LIMIT = 400
#: The most of a reason the product owner's question and the door's own comment carry: what was
#: found is said to the person WHOLE — a start check's sentence names every problem of the card —
#: and only a note past this is cut.
SAID_LIMIT = 1200
#: Who found that the card cannot be built as written, when it was not a run: the start check,
#: before any run (`found_by` on the record; `""` is a run).
START_CHECK = "start-check"


# ── the digest ──────────────────────────────────────────────────────────────────────────────────

def _norm(value) -> str:
    return " ".join(str(value or "").split())


def _reason(reason: object, most: int) -> str:
    """`reason` on one line, at most `most` characters of it, and the cut said."""
    said = _norm(reason)
    # THE RECORD HOLDS `REASON_LIMIT` AND NO MORE; what a person reads takes the mark after it
    cut = line_within if most == REASON_LIMIT else line_of
    return cut(said, most, "this reason")


def digest(ticket) -> str:
    """What the next run would read of `ticket`, as a short hash: its title, objective, context,
    scope, criteria and how each is verified, its deliverable, what it waits for (the decision,
    its three states) and every other line of its text. Whitespace does not count; a word does.

    THE COMMIT OF THE PRODUCT'S DOCUMENTS THE CARD PINS IS ONE OF ITS LINES (its Source section),
    so a card aligned to a revised requirement reads differently here. What the documents hold at
    that commit is not the card's: the requirement's text is compared beside this digest
    (`requirement_now`, `judge`), and a move of the repository's head that changes neither is no
    change — it would start every held card again after every unrelated commit."""
    from beeverforge.product.readiness import deliverable_of

    decided = getattr(ticket, "waits_decided", None)
    try:
        deliverable = deliverable_of(ticket)
    except Exception as exc:  # noqa: BLE001 — the field as written stands in for its reading
        log.info("the deliverable of %s could not be read for its digest (%s) — the field as "
                 "written stands in", getattr(ticket, "id", "?"), exc)
        deliverable = _norm(getattr(ticket, "deliverable", ""))
    content = {
        "title": _norm(getattr(ticket, "title", "")),
        "objective": _norm(getattr(ticket, "objective", "")),
        "context": _norm(getattr(ticket, "context", "")),
        "from_parent": _norm(getattr(ticket, "from_parent", "")),
        "in_scope": [_norm(x) for x in getattr(ticket, "in_scope", None) or []],
        "out_of_scope": [_norm(x) for x in getattr(ticket, "out_of_scope", None) or []],
        "criteria": [[_norm(getattr(c, "text", c)), _norm(getattr(c, "verified_by", ""))]
                     for c in getattr(ticket, "acceptance_criteria", None) or []],
        "deliverable": deliverable,
        "waits": (None if decided is None else
                  sorted(_norm(d).lstrip("#").lower()
                         for d in getattr(ticket, "depends_on", None) or [])),
        "manual_verify": [bool(getattr(ticket, "manual_verify", False)),
                          _norm(getattr(ticket, "manual_verify_accepted_by", ""))],
        "text": _norm(getattr(ticket, "raw", "")),
    }
    raw = json.dumps(content, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


# ── the record ──────────────────────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(UTC).isoformat()


def _when_it_stopped(at: str) -> str:
    """`at` when it reads as a moment that is not in the future, else `""` (the ending is dated
    now): a caller's clock is data."""
    moment = _when(str(at or ""))
    if moment is None or moment > datetime.now(UTC):
        return ""
    return moment.isoformat()


def stamp(outcome: str, reason: str, the_digest: str, *, by: str = "", at: str = "",
          finding: object = None, cause: str = "", requirement: str = "",
          found_by: str = "", commits: dict | None = None, stop: str = "") -> dict:
    """The `ENDED` fact of one ending, as the door's row carries it.

    A REFINEMENT'S FINDING IS KEPT PART BY PART, WORD FOR WORD (`refinement.parts_of`: what was
    needed, where it was looked for, what would unblock it), beside the reason sentence and never
    cut to its length; with its `cause` (`refinement.CAUSES`), who found it when that was not a
    run (`found_by`), and the digest of the requirement the card executed (`requirement`, `""`
    when there was none to read). Each only when there is one: a row without them reads as it
    always did.

    A START CHECK'S REFUSAL KEEPS THE COMMITS IT WAS VALIDATED AGAINST (`commits`: the code head a
    run checks out and the context commit it is lent — ready-before-the-lane): a refusal fixed
    elsewhere — a gate added to the manifest, a document filed — lifts by itself once they move
    (`judge`), with no comment and no force."""
    if outcome not in OUTCOMES:
        raise ValueError(f"{outcome!r} is no ending without delivery ({', '.join(OUTCOMES)})")
    said = {"outcome": outcome, "reason": _reason(reason, REASON_LIMIT), "at": at or _now(),
            "digest": the_digest, "by": str(by or "")}
    parts = refinement.parts_of(finding)
    if parts:
        said["finding"] = parts
    if cause in refinement.CAUSES:
        said["cause"] = cause
    if requirement:
        said["requirement"] = str(requirement)
    if found_by:
        said["found_by"] = str(found_by)
    if stop:
        said["stop"] = str(stop)
    kept = {k: str(v) for k, v in (commits or {}).items() if k in ("code", "context") and v}
    if kept:
        said["commits"] = kept
    return said


def requirement_now(project, ticket, *, cache=None) -> str:
    """The digest of the requirement `ticket` executes, as its next run would be handed it
    (`product_material.requirement_digest`) — `""` when there is none to compare or it could not
    be read, which is never a change. NEVER RAISES."""
    try:
        from beeverforge.runtime import product_material

        return product_material.requirement_digest(project, ticket, cache=cache)
    except Exception as exc:  # noqa: BLE001 — not known is not a change
        log.info("BEEVERFORGE_PRODUCT_REQUIREMENT_UNREAD project=%s card=%s — could not be read "
                 "for its digest (%s)", getattr(project, "name", "?"), getattr(ticket, "id", "?"),
                 str(exc)[:160])
        return ""


def stamp_for(project, card: str, *, tracker, outcome: str, reason: str, by: str = "",
              finding: object = None, cause: str = "", found_by: str = "",
              stop: object = None) -> dict:
    """`stamp` for `card` as it reads now, and its requirement as the next run would be handed it.
    A card that cannot be read is stamped with no digest, said in the log by name: its ending is
    recorded, and a start door judges it as it always did."""
    the_digest, requirement = "", ""
    try:
        if tracker is None:
            from beeverforge.adapters.tracker.registry import build_tracker

            tracker = build_tracker(project)
        ticket = tracker.get_ticket(card)
        the_digest = digest(ticket)
        requirement = requirement_now(project, ticket)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning("%s %s %s — the card could not be read to record how it ended (%s); a start "
                    "door judges it as it always did", UNREAD, getattr(project, "name", "?"), card,
                    str(exc)[:160])
    return stamp(outcome, reason, the_digest, by=by, finding=finding, cause=cause,
                 requirement=requirement, found_by=found_by, stop=stops.code_of(stop))


@dataclass(frozen=True)
class Ending:
    """One ending without delivery, as the card's record holds it."""

    outcome: str
    reason: str
    at: str
    digest: str
    by: str = ""
    seq: int = 0
    #: a refinement's cause (`refinement.CAUSES`), `""` on a row written before causes
    cause: str = ""
    #: the builder's finding, part by part (`refinement.parts_of`), or None when it gave none
    finding: dict | None = None
    #: the digest of the requirement the card executed, `""` when there was none to read
    requirement: str = ""
    #: who found it when that was not a run (`START_CHECK`)
    found_by: str = ""
    #: the commits a start check's refusal was validated against (`{"code", "context"}`), `{}`
    #: for a run's ending or a row written before them
    commits: tuple = ()
    #: the code of the stop a skip or a stop ended (`contracts/stop.py`), `""` when not said
    stop: str = ""

    @property
    def date(self) -> str:
        return str(self.at or "")[:10]


#: The events that say nothing about whether the card's last run delivered: a move between the
#: operator's columns, a filing, a promise, and the job's own stops and a person's endings. Every
#: other event after an ending LIFTS it — a change through the platform (`edited`: a correction,
#: a split corrected, a waits decision), an answer landed, a resume, a pull request, a delivery.
#: A COMMENT READ AS AN INSTRUCTION (`instructed`) lifts nothing by itself: it is what a comment
#: lifts a hold by, and only while its author's word may (`_who_lifts`). A SIZING (`sized`) is a
#: record-only fact on the card and lifts nothing either.
_NEUTRAL = frozenset({"promoted", "reordered", "filed", "promised", "parked", "refused",
                      "sized", "skipped", "stopped", "discarded", "question_asked", "picked_up",
                      "instructed", "amended", "move_refused"})


def streak(history) -> list[Ending]:
    """The card's endings since anything last lifted them, newest first — `[]` when its latest
    word is not an ending without delivery."""
    out: list[Ending] = []
    for row in reversed(getattr(history, "rows", ()) or ()):
        said = (row.facts or {}).get(ENDED)
        if isinstance(said, dict) and said.get("outcome") in OUTCOMES:
            out.append(Ending(outcome=str(said["outcome"]), reason=str(said.get("reason") or ""),
                              at=str(said.get("at") or row.ts or ""),
                              digest=str(said.get("digest") or ""),
                              by=str(said.get("by") or row.by or ""), seq=row.seq,
                              cause=str(said.get("cause") or ""),
                              finding=refinement.parts_of(said.get("finding")),
                              requirement=str(said.get("requirement") or ""),
                              found_by=str(said.get("found_by") or ""),
                              stop=str(said.get("stop") or ""),
                              commits=tuple(sorted((said.get("commits") or {}).items()))
                              if isinstance(said.get("commits"), dict) else ()))
            continue
        if row.event in _NEUTRAL and not (row.facts or {}).get(LEFT):
            continue
        break       # …and a job that ran since and ended with no answer is no ending of this kind
    return out


def said_for(history, the_digest: str) -> bool:
    """Whether the card was already told, for this digest, that it is not started as it is."""
    return any((row.facts or {}).get(TURNED_AWAY) == the_digest
               for row in getattr(history, "rows", ()) or ())


def _when(text: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text or "").strip())
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Held:
    """A card a start door does not start as it is: the endings it stopped at, the one the comment
    quotes, its digest, and whether it was told for this digest already."""

    card: str
    endings: tuple[Ending, ...]
    digest: str
    said: bool = False
    #: the moment a person's comment lifts it from, when the record said it (`_the_cut`); `""`
    #: when it did not, and `since` falls back to the endings alone
    lifts_after: str = ""

    @property
    def refinement(self) -> bool:
        return any(e.outcome == REFINEMENT for e in self.endings)

    @property
    def quoted(self) -> Ending:
        """The ending the comment quotes: the newest refinement — the run's own finding — else
        the newest ending."""
        return next((e for e in self.endings if e.outcome == REFINEMENT), self.endings[0])

    @property
    def last(self) -> Ending:
        return self.endings[0]

    @property
    def since(self) -> str:
        """From when a person's comment lifts it: the end of the newest run — a run after a
        comment already read it (`_the_cut`, from the record); without the record, the newest run
        that ended needing refinement, else the oldest ending (a skip or a stop ran nothing a
        comment could have reached)."""
        if self.lifts_after:
            return self.lifts_after
        return self.quoted.at if self.refinement else self.endings[-1].at


#: The record's rows that say a run happened between two endings.
_A_RUN_HAPPENED = frozenset({"picked_up", "parked", "question_asked", "refused"})


def _the_cut(history, endings: list[Ending]) -> str:
    """THE MOMENT A PERSON'S COMMENT LIFTS THE CARD FROM: the end of the newest run. A run that
    began after a comment read it, so an ending that closed a run — a refinement the run found, or
    a skip or a stop with a run's own rows between it and the ending before — is the cut. A skip
    or a stop that ran nothing (no such row between) leaves the older cut, and the oldest ending
    is the last resort. A comment written while a run was under way, and read by it, never lifts
    the card again once that run is skipped or stopped."""
    rows = tuple(getattr(history, "rows", ()) or ())
    for i, ending in enumerate(endings):
        if ending.outcome == REFINEMENT:
            return ending.at
        if i + 1 < len(endings) and any(
                endings[i + 1].seq < r.seq < ending.seq and r.event in _A_RUN_HAPPENED
                for r in rows):
            return ending.at
    return endings[-1].at


class Unread(Exception):
    """The card's history, or its thread, could not be read: it is judged as it always was."""


def judge(card: str, history, ticket, thread, *, requirement: str = "",
          commits_now=None, may_lift: Callable[[dict], bool] | None = None,
          branch_tip=None, cause_gone: Callable[[str], bool] | None = None) -> Held | None:
    """PURE: whether `ticket` is held, from its record (`history`) and its thread (`thread`, the
    tracker's `comments`, read only by a caller that found it held so far: `None` means the thread
    was not read, and raises `Unread` when it is needed).

    `requirement` is the digest of the requirement the card executes as its next run would be
    handed it (`requirement_now`). A CARD WHOSE REQUIREMENT WAS REVISED IS NOT UNCHANGED: when an
    ending recorded another one, the card starts. `""` — none to compare, or it could not be read
    just now — is never a change, and neither is an ending recorded without one.

    A START CHECK'S REFUSAL LIFTS WHEN ITS VALIDATED COMMITS MOVED (ready-before-the-lane):
    `commits_now` answers the commits a run of the card would have now (`{"code", "context"}`, or
    None when they could not be read — no change); a refusal recorded against others was perhaps
    fixed elsewhere (a gate added, a document filed), and the card is checked again.

    A COMMENT SINCE LIFTS IT ONLY WHEN `may_lift` SAYS SO — the door's rule (`_who_lifts`): the
    Tech Lead read it as an instruction (`read_as_an_instruction`), never a question, and its author
    may (K7). Handed in so this stays pure; None lets no comment lift it.

    WHAT WAS CORRECTED ON THE CARD'S BRANCH IS A CHANGE (`branch_tip`): a card set aside, whose
    change was then mended on its own branch, was turned away as "nothing changed" because only
    its text was compared — and the mending was the whole change. `branch_tip` answers the commit
    time of the tip of the card's branch (ISO, `""` when it has no branch, None when it could not
    be read, which is never a change); a tip committed after the newest ending lifts the hold.
    Asked last, since it reads the forge.

    SO IS WHAT STOPPED IT BEING GONE (`cause_gone`, given the stop's code): a conflict somebody
    else's merge removed, or a red check run again, leaves no commit. Asked after the branch, and
    only for a card set aside at such a stop.

    AND SO DOES A CHANGE LEFT OPEN AND READY (#1281): a start takes it to its merge gate and builds
    nothing, so there is no loop to guard against. Only where the stop said nothing against the
    change (`_NOT_OF_THE_CHANGE`), and not where the card waits for refinement: what it asks for is
    not settled, so no change can be said to answer it."""
    endings = streak(history)
    if not endings:
        return None
    if any(not e.digest for e in endings):
        raise Unread("an ending was recorded with no digest")
    now = digest(ticket)
    if _text_moved(endings, ticket, now):
        return None
    if requirement and any(e.requirement and e.requirement != requirement for e in endings):
        return None
    if _the_commits_moved(endings, commits_now):
        return None
    held = Held(card=card, endings=tuple(endings), digest=now, said=said_for(history, now),
                lifts_after=_the_cut(history, endings))
    if thread is None:
        raise Unread("the card's thread could not be read")
    # A COMMENT LIFTS IT ONLY WHEN ITS AUTHOR MAY (K7, `may_lift`): any person's did, so a word
    # from somebody who may not start work set a held card running. A judgement handed no rule
    # lets no comment lift it
    if may_lift is not None and any(may_lift(said) for said in said_since(thread, held.since)):
        return None
    if _the_branch_moved(endings, branch_tip):
        return None
    if cause_gone is not None and not held.refinement:
        code = _stopped_at(history, endings[0])
        of_the_forge = code in _A_CONFLICT | _A_RED_CHECK
        if code in _NOT_OF_THE_CHANGE and (of_the_forge or opened_a_change(history)) \
                and cause_gone(code):
            return None
    return held


def _text_moved(endings: list[Ending], ticket, now: str) -> bool:
    """Whether the card's text is no longer the one `endings` stopped at — and so lifts them.

    EXCEPT FOR A START CHECK'S REFUSAL OF A CARD THAT STILL WAITS FOR A PERSON'S ACCEPTANCE of
    verifying it by hand (`readiness.MANUAL_UNACCEPTED`): that check refuses the card again whatever
    its text says, and only the acceptance — `manual_verify_accepted_by`, a person's act — takes the
    hold off. A line written on the card (the record's answer, a comment's words) accepts nothing,
    and a hold it lifted was one the next pickup refused again, with nobody asked."""
    if not any(e.digest != now for e in endings):
        return False
    if not all(e.found_by == START_CHECK for e in endings):
        return True
    from beeverforge.product import readiness

    try:
        return not readiness.awaits_acceptance(ticket)
    except Exception as exc:  # noqa: BLE001 — a card that cannot be read that way is lifted, as ever
        log.info("the card %s could not be read for an acceptance it waits for (%s)",
                 getattr(ticket, "id", "?"), str(exc)[:120])
        return True


def _the_commits_moved(endings: list[Ending], commits_now) -> bool:
    """Whether a start check's refusal among `endings` was validated against commits a run of the
    card would no longer have. Asked only when one carries its commits; what cannot be read now
    (`commits_now` None, or answering None) is never a move."""
    pinned = [dict(e.commits) for e in endings if e.found_by == START_CHECK and e.commits]
    if not pinned or commits_now is None:
        return False
    now = commits_now() if callable(commits_now) else commits_now
    if not now:
        return False
    return any(any(was.get(k) and now.get(k) and was[k] != now[k] for k in ("code", "context"))
               for was in pinned)


def _the_branch_moved(endings: list[Ending], branch_tip) -> bool:
    """Whether the card's own branch got a commit after its newest ending: the run that ended
    without delivering left its commits BEFORE it ended, so a tip committed later is somebody's
    mending. What cannot be read (`branch_tip` None, answering None, or a time that is not one) is
    never a move: the rule exists so that a card that failed is not started again in a loop with
    nothing new, and a guess would reopen the loop."""
    if branch_tip is None or not endings:
        return False
    tip = _when(str((branch_tip() if callable(branch_tip) else branch_tip) or ""))
    ended = _when(endings[0].at)
    return tip is not None and ended is not None and tip > ended


def opened_a_change(history) -> bool:
    """Whether the card's record says a job of it opened a pull request."""
    return any(getattr(row, "event", "") == "pr_opened"
               for row in getattr(history, "rows", ()) or ())


def _stopped_at(history, ending: Ending) -> str:
    """The code of the stop `ending` ended: what it says itself, else what the last park of that
    run wrote on the card, else `""`."""
    if ending.stop and ending.stop != stops.SET_ASIDE:
        return ending.stop
    for row in reversed(getattr(history, "rows", ()) or ()):
        if row.seq >= ending.seq:
            continue
        code = stops.code_of((row.facts or {}).get("stop"))
        if code and code != stops.SET_ASIDE:
            return code
        if row.event in ("parked", "picked_up"):
            break
    return ""


def said_since(thread, since: str) -> list[dict]:
    """WHAT PEOPLE SAID ON THE CARD AFTER `since` — `{author, body, created_at}`, oldest first,
    never the platform's own (`board.by_the_platform`), credentials withheld. THE ONE ANSWER the
    start door reads for what lifts a hold — each counted only when its author may (`judge`'s
    `may_lift`) — and the next run is handed (`instruction_for`, which says whose words instruct
    it), so the two can never disagree (K7: a comment lifted the hold and the builder never saw
    it). A comment whose time cannot be read is
    taken as after: what cannot be told never holds a card, and is never kept from the run it
    lifted.

    A THREAD THAT COULD NOT BE READ IS NOT AN EMPTY ONE. The tracker port answers `None` for "could
    not look" (`TrackerAdapter.comments`; every adapter does, none raises), and `said_by_people`
    passes it on: this RAISES `Unread` for it, so no caller reads "nobody said anything" for a
    thread nobody read."""
    from beeverforge.product.board import said_by_people

    found = said_by_people(thread, limit=10_000)
    if found is None:
        raise Unread("the card's thread could not be read")
    cut = _when(since)
    out = []
    for said in found:
        when = _when(said.get("created_at", ""))
        if cut is None or when is None or when > cut:
            out.append(said)
    return out


def a_person_spoke_since(thread, since: str) -> bool:
    """Whether a person — never the platform — commented on the card after `since`
    (`said_since`)."""
    return bool(said_since(thread, since))


def since_the_last_ending(history) -> str | None:
    """From when what people say on a card whose ENDINGS STAND is the instruction for its next
    run: the moment a held card's comment lifts it (`Held.since`) — or None when no ending stands
    (the card never ended without delivering, or something lifted its endings since).

    NEVER AN ENDING PICKED FROM FURTHER BACK. This fell back to the newest ending anywhere in the
    record, and a card that had once ended and was then run and DELIVERED was read from that old
    ending for ever after: every later run was handed everything said since it — words a whole
    run had already read and acted on. What the next run is handed when no ending stands is
    `since_the_last_run`'s to say, from the newest trace any run left."""
    endings = streak(history)
    if endings:
        return Held(card="", endings=tuple(endings), digest="",
                    lifts_after=_the_cut(history, endings)).since
    return None


#: The record's events a JOB writes on its card — a run that reached it (a refusal at its start
#: included, a park, a question, a pull request, a merge): the cut of what the next run is handed
#: for a card that never ended without delivering.
_A_RUN_WROTE = frozenset({"refused", "parked", "question_asked", "pr_opened", "merged",
                          "adjusted", "staged", "delivered"})
#: The record's events that write the card's TEXT.
_TEXT_WRITTEN = frozenset({"filed", "edited"})


def _a_person_wrote_its_text(row) -> bool:
    """Whether `row` is A PERSON'S write of the card's text — `filed` or `edited` by a person, or
    by a role on a person's confirmed word, which the record keeps under that person's name.

    WHAT THE FACTORY ITSELF WRITES ON A CARD IS NEVER ONE, WHOEVER WROTE IS WHAT DECIDES
    (`voice.who_wrote`, the one rule — what settles a needs-action question reads it too), not a
    flag each write would have to remember to set: the start
    check's own writes — each criterion's kind, what the card delivers, what it waits for — and
    every other annotation by the platform's hand leave what people said where it was. A person
    commented on a card that had never run, the start check annotated it a moment before the
    run, and the run was handed nothing: the instruction was lost exactly on the cards the
    factory writes on."""
    from beeverforge.product.voice import platforms_own_hand

    return (str(getattr(row, "event", "")) in _TEXT_WRITTEN
            and not platforms_own_hand(str(getattr(row, "by", "") or "")))


def since_the_last_run(history) -> str:
    """From when what people say on a card is the instruction for its next run, FOR EVERY CARD
    (T1) — SINCE THE LAST THING THAT READ THEM: the cut of its standing endings when it has them
    (`since_the_last_ending`, K7, which the start door counts by); else the card's last run — the
    newest trace a run left on its record (`_a_run_left`: a row a job wrote, an ending; a card
    returned at its start by a check that is no ending included); else the last time A PERSON
    wrote its text (`_a_person_wrote_its_text`: what was said before a person rewrote the card is
    in the card they wrote — and what the platform itself writes on it moves nothing); else `""`,
    which is everything people said. A card that never ran is handed what was said on it: an
    instruction written on a card that never ran reached nothing before."""
    found = since_the_last_ending(history)
    if found is not None:
        return found
    rows = tuple(getattr(history, "rows", ()) or ())
    left = next((when for when in map(_a_run_left, reversed(rows)) if when), "")
    if left:
        return left
    row = next((r for r in reversed(rows) if _a_person_wrote_its_text(r)), None)
    return str(getattr(row, "ts", "") or "") if row is not None else ""


def _a_run_left(row) -> str:
    """WHEN A RUN LAST LEFT ITS TRACE ON THE CARD, if `row` is one — `""` when it is not: an
    ending without delivery, at the moment it recorded (whoever ended it: the run, or a person who
    skipped or stopped it), or a row a job wrote (`_A_RUN_WROTE`: a pull request, a merge, a
    delivery, a question, a park). THE NEWEST OF THEM, in the record's own order, is the last
    thing that read what people had said — an ending is that only while no run came after it."""
    ended = (getattr(row, "facts", None) or {}).get(ENDED)
    if isinstance(ended, dict) and ended.get("outcome") in OUTCOMES:
        return str(ended.get("at") or getattr(row, "ts", "") or "")
    if str(getattr(row, "event", "")) in _A_RUN_WROTE:
        return str(getattr(row, "ts", "") or "")
    return ""


#: The log line of a card whose instruction for its next run could not be read: the run starts
#: with the card alone, and the operator reads why.
INSTRUCTION_UNREAD = "BEEVERFORGE_INSTRUCTION_UNREAD"


def _keeps_a_record() -> bool:
    """Whether this deployment keeps the card's record at all (`record.keyed_sink` answers)."""
    from beeverforge.lifecycle import record

    try:
        record.keyed_sink()
    except record.Unrecordable:
        return False
    return True


def instruction_for(project, card: str, *, tracker) -> list[dict]:
    """WHAT PEOPLE SAID ON `card` SINCE IT LAST RAN, AND WHOSE WORDS INSTRUCT ITS NEXT RUN — each
    `{author, body, created_at, standing}` for its brief (K7): `standing` is why its author may
    instruct the run (`contracts.ticket.INSTRUCTS`, decided by `with_their_standing`), or `""` for
    what is only context. Read from the card's record and its thread by the door's own rule
    (`said_since`), from the cut `since_the_last_run` takes: its last ending, else its last run,
    else the last write of its text, else everything (T1: a card that never ended is handed what
    was said on it too). A deployment that keeps NO record cuts at nothing. `[]` — said in the log
    by name (`INSTRUCTION_UNREAD`) — when the record could not be read, or the thread could not,
    whether the tracker answers `None` (the port's contract: every adapter) or raises. NEVER
    RAISES."""
    from beeverforge.contracts.refs import canonical_ref

    name = str(getattr(project, "name", "") or "")
    ref = canonical_ref(card)
    try:
        history = history_of(project, ref)
        if history is None and _keeps_a_record():
            # A RECORD THAT COULD NOT BE READ IS NOT ONE THAT WAS NEVER KEPT: the cut is unknown,
            # and handing the whole thread would hand the run every stale instruction ever written
            log.warning("%s project=%s card=%s — the card's record could not be read, so the cut "
                        "of what was said since its last run is not known", INSTRUCTION_UNREAD,
                        name, ref)
            return []
        since = since_the_last_run(history) if history is not None else ""
        return with_their_standing(project, ref, said_since(tracker.comments(ref), since),
                                   history=history, tracker=tracker)
    except Exception as exc:  # noqa: BLE001 — the run starts with the card alone, said here
        log.warning("%s project=%s card=%s (%s) — the run is not handed what people said on the "
                    "card since its last ending", INSTRUCTION_UNREAD, name, ref, str(exc)[:160])
        return []


#: The log line of a card whose requester could not be read, so only its admins' words instruct.
STANDING_UNREAD = "BEEVERFORGE_INSTRUCTION_STANDING_UNREAD"


def with_their_standing(project, ref: str, said: list[dict], *, history, tracker) -> list[dict]:
    """`said` (`said_since`), each with WHY ITS AUTHOR MAY INSTRUCT the card's run, or `""`.

    THE RULE IS NOT THIS FUNCTION'S: who may send the card back to work is asked of the product
    module (`may_send_back`: a product admin by `may_act`, and the card's own requester), and the
    one person added to it is the one the card's own question was answered by. What is decided here
    is only WHO A COMMENT'S AUTHOR IS, because a comment is signed in the tracker's namespace and
    the rule knows people of the platform: the two meet where the deployment declared it, or where
    the board is the platform's own (`requester.forge_identity_for`, the bridge every question on a
    card already crosses). A login merely spelled like an admin's id is nobody's.

    WHO CANNOT BE TOLD INSTRUCTS NOBODY: a card that cannot be read names no requester, said in the
    log by name (`STANDING_UNREAD`), and its requester's words travel as context."""
    from beeverforge.contracts.ticket import ANSWERED, PRODUCT_ADMIN, REQUESTER
    from beeverforge.contracts.ticket import tracker_requester_of as signed_as
    from beeverforge.product.module import ProductModule, approver_logins, may_act
    from beeverforge.product.requester import forge_identity_for

    if not said:
        return []
    once = _ReadOnce(tracker)
    module = ProductModule(project, tracker=once)
    asked_by, asked_as = "", ""
    try:
        ticket = once.get_ticket(f"#{ref}")
        asked_by = str(getattr(ticket, "requester", "") or "").strip()
        asked_as = _login(signed_as(ticket))
    except Exception as exc:  # noqa: BLE001 — nobody is then known to have asked, said here
        log.warning("%s project=%s card=%s (%s) — who asked for the card could not be read, so "
                    "only a product admin's words instruct its run", STANDING_UNREAD,
                    getattr(project, "name", "?"), ref, str(exc)[:160])
    answered_by, answered_as = _who_answered(history)
    logins = {person: _login(forge_identity_for(project, person, tracker))
              for person in {*approver_logins(project), asked_by, *answered_by} if person}

    def standing(author: str, *, of_the_platform: bool) -> str:
        login = _login(author)
        people = [author] if of_the_platform else [p for p, as_ in logins.items()
                                                   if as_ and as_ == login]
        if any(module.may_send_back(ref, p) for p in people):
            return (REQUESTER if any(module.asked_for(ref, p) for p in people)
                    else PRODUCT_ADMIN if any(may_act(project, p) for p in people) else "")
        if not of_the_platform and login and login == asked_as:
            return REQUESTER       # the requester as the tracker knows them: no id to bridge from
        if any(p in answered_by for p in people) or (not of_the_platform
                                                     and login in answered_as):
            return ANSWERED
        return ""

    out: list[dict] = []
    known: dict[tuple[str, bool], str] = {}
    for one in said:
        entry = dict(one)
        poster = entry.pop("posted_by", None)
        own = entry.pop("posted_own", False)
        carried = poster is not None
        if carried and not _the_platform_wrote_it(entry, poster, history, own=own):
            entry["author"], carried = poster, False
        key = (str(entry.get("author") or ""), carried)
        if key not in known:
            known[key] = standing(key[0], of_the_platform=carried)
        out.append({**entry, "standing": known[key]})
    return out


class _ReadOnce:
    """A tracker whose cards are read once each: deciding who may instruct asks who the card's
    requester is for every person who spoke on it, and the answer is one read."""

    def __init__(self, inner):
        self._inner = inner
        self._read: dict[str, object] = {}

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def get_ticket(self, ref: str, *args, **more):
        if ref not in self._read:
            self._read[ref] = self._inner.get_ticket(ref, *args, **more)
        return self._read[ref]


def _login(value: object) -> str:
    """A tracker's login as it is compared: no hosted tracker tells two of them apart by case."""
    return str(value or "").strip().casefold()


def _who_answered(history) -> tuple[set[str], set[str]]:
    """WHO ANSWERED THE CARD'S OWN QUESTION, from its record: `(people, logins)`. An answer read
    off the card is signed by the login the question was put to (`asked.requester`); one given in a
    conversation is a person's of the platform. The two are kept apart: a name recorded in one
    namespace says nothing about the other. The platform's own answers (a question the record
    settled) name nobody."""
    from beeverforge.product.voice import PERSON, who_wrote

    people: set[str] = set()
    logins: set[str] = set()
    asked = ""
    for row in getattr(history, "rows", ()) or ():
        event = str(getattr(row, "event", ""))
        if event == "question_asked":
            put = (getattr(row, "facts", None) or {}).get("asked")
            asked = _login(put.get("requester")) if isinstance(put, dict) else ""
        elif event == "question_answered":
            by = str(getattr(row, "by", "") or "").strip()
            if who_wrote(by) != PERSON:
                continue
            if asked and _login(by) == asked:
                logins.add(asked)
            else:
                people.add(by)
    return people, logins


def _the_platform_wrote_it(entry: dict, poster: str, history, *, own: bool = False) -> bool:
    """Whether a comment in the form of the platform's note of a person's instruction
    (`voice.instruction_note`) is one: posted by the platform's own identity (`own`,
    `board.posted_by_the_platform`), or — on a tracker
    written through a person's token, which signs it with theirs — recorded on the card, by that
    person, with those words. The note's form is on every card, so the form alone proves nothing."""
    from beeverforge.product.model import scrub_credentials
    from beeverforge.product.voice import instruction_said_by

    if own:
        return True
    for row in getattr(history, "rows", ()) or ():
        if str(getattr(row, "event", "")) != "edited":
            continue
        told = instruction_said_by(str((getattr(row, "facts", None) or {}).get("note") or ""))
        if (told is not None and told[0] == entry.get("author")
                and _norm(scrub_credentials(told[1])) == _norm(entry.get("body"))):
            return True
    return False


# ── reading it ──────────────────────────────────────────────────────────────────────────────────

#: What was said in the log of a history that could not be read, per process: `(project, card,
#: why)` — said once, never on every poll. A BoundedDict: an evicted key is said once more.
_SAID_UNREAD: BoundedDict[tuple[str, str, str], bool] = BoundedDict(2048)


def _say_unread(project_name: str, card: str, why: str, *, level: int = logging.WARNING) -> None:
    key = (project_name, card, why[:80])
    if key in _SAID_UNREAD:
        return
    _SAID_UNREAD[key] = True
    log.log(level, "%s %s %s — %s; the card is judged as it always was, and starts if nothing "
                   "else holds it", UNREAD, project_name, card, why)


def history_of(project, card: str):
    """`card`'s record, or `None` when it cannot be read — said in the log, once."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import record

    name = str(getattr(project, "name", "") or "")
    ref = canonical_ref(card)
    try:
        sink = record.keyed_sink()
    except record.Unrecordable as exc:
        _say_unread(name, "*", f"this deployment keeps no record of a card's endings ({exc})",
                    level=logging.INFO)
        return None
    try:
        return record.read(sink, name, ref)
    except Exception as exc:  # noqa: BLE001 — an unread history is not an empty one
        _say_unread(name, ref, f"its record could not be read ({str(exc)[:160]})")
        return None


def held_for(project, ticket, *, tracker, history=None) -> Held | None:
    """Whether a start door turns `ticket` away. NEVER RAISES: a history or a thread that cannot be
    read is said in the log by name, once, and the card is judged as it always was (None)."""
    from beeverforge.contracts.refs import canonical_ref

    name = str(getattr(project, "name", "") or "")
    card = canonical_ref(getattr(ticket, "id", ""))
    if history is None:
        history = history_of(project, card)
        if history is None:
            return None
    endings = streak(history)
    if not endings:
        return None
    thread = None
    try:
        thread = tracker.comments(card)
    except Exception as exc:  # noqa: BLE001 — an unread thread is said below, by name
        log.info("the thread of %s %s could not be read (%s)", name, card, str(exc)[:120])
    try:
        return _the_doors_judgement(project, card, history, ticket, thread, tracker=tracker)
    except Unread as exc:
        _say_unread(name, card, str(exc))
        return None
    except Exception as exc:  # noqa: BLE001 — a judgement that broke holds nothing
        _say_unread(name, card, f"its history could not be judged ({str(exc)[:160]})")
        return None


def _the_doors_judgement(project, card: str, history, ticket, thread, *, tracker,
                         quiet: bool = False, cache=None) -> Held | None:
    """THE START DOOR'S JUDGEMENT OF `ticket` (`judge`), with what the door reads beside the card
    — ONE FUNCTION for the door (`held_for`) and for the one reading of a card's state
    (`awaiting_of`), so the two never judge a hold apart (the live check of 2026-12-15: the door
    let through cards whose start-check refusals were pinned to commits that had moved, while
    their state was still said to await refinement). RAISES `Unread` as `judge` does.

    Affordable on a board of hundreds: the requirement is read only for a card an ending recorded
    one for, since nothing else compares it; the commits only for a start check's refusal that
    recorded the ones it was validated against — a refusal fixed elsewhere lifts by itself when
    they move (ready-before-the-lane). `quiet`: a reading of the card's state asks the door's rule
    for who lifts a hold (`_who_lifts`) without saying each refusal again."""
    endings = streak(history)
    requirement = (requirement_now(project, ticket, cache=cache)
                   if any(e.requirement for e in endings) else "")
    return judge(card, history, ticket, thread, requirement=requirement,
                 commits_now=lambda: _commits_now(project, ticket),
                 branch_tip=lambda: _branch_tip(project, ticket),
                 cause_gone=lambda code: _cause_gone(project, ticket, code),
                 may_lift=_who_lifts(project, tracker, card, thread, history, quiet=quiet))


#: The log line of a comment on a held card that did not lift it, its author's word not being one.
NOT_LIFTED = "BEEVERFORGE_HOLD_NOT_LIFTED"
#: …and of one the Tech Lead has not read as an instruction: a question, or not read yet.
NOT_AN_INSTRUCTION = "BEEVERFORGE_HOLD_NOT_AN_INSTRUCTION"


def _who_lifts(project, tracker, card: str, thread, history, *,
               quiet: bool = False) -> Callable[[dict], bool]:
    """Whether a comment said since the card's hold (`said_since`) lifts it: its author may, by THE
    ONE RULE a comment's every act is asked (`techlead.comments.may_lift`, once per author), AND
    THE TECH LEAD READ IT AS AN INSTRUCTION — its reading on the card's record
    (`read_as_an_instruction`), never the comment's raw words.

    A QUESTION LIFTS NOTHING (the live check of 2026-12-15): a product admin asked on a held card
    which card it waited for, was answered that the question changed nothing — and the door let
    the card through all the same, as any comment by somebody who may lifted it. Whether a comment
    is a question or an instruction is the order reader's to tell (`techlead.comments.Orders`), and
    the door reads what it recorded, never a second guess of its own: a judgement that stays the
    same wherever it is asked. A comment the Tech Lead has not answered yet lifts nothing yet — the
    hold waits the minute its reading takes. A comment by somebody who may not, or one read as no
    instruction, is still answered on the card; here it is said in the log by name (`NOT_LIFTED`,
    `NOT_AN_INSTRUCTION`), and the card stays held.

    THE PLATFORM'S NOTE OF A PERSON'S INSTRUCTION (K3) lifts it once it is proved the platform's
    (`_the_platform_wrote_it`): the person's own door wrote it, and its `edited` lifts the card
    anyway. One that is not proved is its poster's word, asked like any. A rule that could not be
    asked lifts nothing — said, never a hold dropped because a read failed. `quiet`: a reading of
    the card's state (`awaiting_of`) asks the same rule without saying each refusal again."""
    from beeverforge.techlead.comments import comment_id, may_lift

    name = str(getattr(project, "name", "") or "")
    operators = {(str(getattr(c, "author", "") or ""), str(getattr(c, "created_at", "") or ""))
                 for c in thread or () if getattr(c, "operator", False) is True}
    # THE COMMENTS READ AS INSTRUCTIONS, by the author and the time the thread gives each: the
    # record names a comment by its id, its words included — an edited comment is another one
    read = _read_as_instructions(history)
    instructions = {(str(getattr(c, "author", "") or ""), str(getattr(c, "created_at", "") or ""))
                    for c in thread or () if read and comment_id(c) in read}
    asked: dict[tuple[str, bool], str] = {}

    def lifts(said: dict) -> bool:
        entry = dict(said)
        poster = entry.pop("posted_by", None)
        own = entry.pop("posted_own", False)
        if poster is not None:
            if _the_platform_wrote_it(entry, poster, history, own=own):
                return True
            entry["author"] = poster
        author = str(entry.get("author") or "")
        key = (author, (author, str(entry.get("created_at") or "")) in operators)
        if key not in asked:
            try:
                asked[key] = may_lift(project, tracker, card, entry, operator=key[1])
            except Exception as exc:  # noqa: BLE001 — not asked lifts nothing, said here
                asked[key] = f"the rule could not be asked ({str(exc)[:160]})"
        if asked[key] and not quiet:
            log.info("%s project=%s card=%s author=%s — %s", NOT_LIFTED, name, card, author,
                     asked[key][:200])
        if asked[key]:
            return False
        if (author, str(entry.get("created_at") or "")) not in instructions:
            if not quiet:
                log.info("%s project=%s card=%s author=%s — the Tech Lead has not read this "
                         "comment as an instruction (a question, or not answered yet); the card "
                         "stays held", NOT_AN_INSTRUCTION, name, card, author)
            return False
        return True

    return lifts


#: The fact an `instructed` row of the card's record carries: the comment the Tech Lead read as an
#: instruction, by its id (`techlead.comments.comment_id`: its author, its time and its words).
INSTRUCTION = "instruction"
#: The log line of a reading that could not be written: the comment is answered again later.
INSTRUCTION_UNRECORDED = "BEEVERFORGE_INSTRUCTION_UNRECORDED"


def _read_as_instructions(history) -> set[str]:
    """The ids of the comments the Tech Lead read as instructions on this card (`instructed`)."""
    out: set[str] = set()
    for row in getattr(history, "rows", ()) or ():
        said = (getattr(row, "facts", None) or {}).get(INSTRUCTION)
        if str(getattr(row, "event", "")) == "instructed" and isinstance(said, dict) \
                and said.get("comment"):
            out.add(str(said["comment"]))
    return out


def read_as_an_instruction(project, card: str, *, comment: str, author: str, at: str, by: str,
                           tracker=None) -> bool:
    """THE TECH LEAD READ A PERSON'S COMMENT ON `card` AS AN INSTRUCTION — it supplies what was
    missing, corrects the card or tells the factory to run it again; never a question — WRITTEN ON
    THE CARD'S RECORD, through its door (`instructed`), BEFORE anything is asked of a start door.
    It is what a comment lifts a hold by (`_who_lifts`), for the start door and the card's state
    alike. `comment` is the comment's id (`techlead.comments.comment_id`), `author` and `at` who
    wrote it and when, as the thread has them; `by` is the person that author is.

    Once per comment, whoever asks again (its event id). Whether the reading stands on the record —
    True also where the deployment keeps no record, where no hold is kept either. NEVER RAISES: a
    reading that could not be written is said in the log by name (`INSTRUCTION_UNRECORDED`), and
    the caller answers the comment again later rather than say the hold was lifted."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import CardEvent, transition

    name = str(getattr(project, "name", "") or "")
    ref = canonical_ref(card)
    once = hashlib.sha256(f"{name}|{ref}|{comment}".encode()).hexdigest()[:20]
    try:
        # NO BOARD IS READ (`columns={}`): the reading moves nothing, and a board that could not be
        # read would refuse it
        moved = transition(project, ref, CardEvent.INSTRUCTED, by=by or author or "a person",
                           facts={"note": "", INSTRUCTION: {"comment": str(comment),
                                                            "author": str(author or "")[:120],
                                                            "at": str(at or "")}},
                           event_id=f"instructed-{once}", tracker=tracker, board=None,
                           columns={})
    except Exception as exc:  # noqa: BLE001 — said, and the comment is answered again later
        log.warning("%s project=%s card=%s (%s)", INSTRUCTION_UNRECORDED, name, ref, str(exc)[:160])
        return False
    if moved.refused:
        log.warning("%s project=%s card=%s — %s", INSTRUCTION_UNRECORDED, name, ref,
                    moved.refused[:160])
        return False
    if moved.recorded or not _keeps_a_record():
        return True
    log.warning("%s project=%s card=%s — the card's record did not take it", INSTRUCTION_UNRECORDED,
                name, ref)
    return False


def _commits_now(project, ticket) -> dict | None:
    """The commits a run of `ticket` would have now — None when they cannot be read (said in the
    log by the reader), which is never a move. NEVER RAISES."""
    try:
        from beeverforge.runtime import ready

        return ready.commits_now(project, ticket)
    except Exception as exc:  # noqa: BLE001 — not known is not a move
        log.info("the commits a run of %s %s would have could not be read (%s)",
                 getattr(project, "name", "?"), getattr(ticket, "id", "?"), str(exc)[:160])
        return None


def _branch_tip(project, ticket) -> str | None:
    """The commit time of the tip of `ticket`'s own branch — `""` when it has none, None when it
    cannot be read (said in the log by the reader). NEVER RAISES."""
    try:
        from beeverforge.runtime import ready

        return ready.branch_tip_time(project, ticket)
    except Exception as exc:  # noqa: BLE001 — not known is not a move
        log.info("BEEVERFORGE_COMMITS_UNREAD the branch of %s %s could not be read (%s)",
                 getattr(project, "name", "?"), getattr(ticket, "id", "?"), str(exc)[:160])
        return None


def _cause_gone(project, ticket, code: str) -> bool:
    """Whether the forge says the stop `code` has no cause any more, on the card's open pull
    request: it conflicts with nothing, or its blocking checks are green; for any other stop, both.
    No pull request, a forge with no checks asked about a red one, and an answer that cannot be
    read change nothing. NEVER RAISES."""
    from beeverforge.contracts.checks import declares_no_checks
    from beeverforge.runtime import job_branch

    name, card = getattr(project, "name", "?"), str(getattr(ticket, "id", "?"))
    try:
        forge = job_branch._forge_of(project)
        if code in _A_RED_CHECK and declares_no_checks(forge):
            return False
        url, _branch = job_branch.pull_request_of(project, card, forge)
        if url == "":
            return False
        if url is None or (status := str(forge.pr_status(pr=url) or "")) == "":
            raise ValueError("its pull request could not be read")
        if status != "open":
            return False
        if code in _A_RED_CHECK:
            return forge.pr_ci_status(pr=url) == "success"
        answer = str(forge.mergeable_state(pr=url) or "unknown")
        if answer == "unknown":
            raise ValueError("whether it can be merged is not known")
        if answer not in _NO_CONFLICT:
            return False
        if code in _A_CONFLICT or declares_no_checks(forge):
            return True
        return forge.pr_ci_status(pr=url) not in ("failure", "pending")
    except Exception as exc:  # noqa: BLE001 — not known is not gone
        log.info("%s project=%s card=%s stop=%s — the forge could not say whether it is gone (%s)",
                 CAUSE_UNREAD, name, card, code, str(exc)[:160])
        return False


def awaiting_refinement(history, ticket=None, thread=None, *,
                        may_lift: Callable[[dict], bool] | None = None) -> Ending | None:
    """The run's finding when the card is AWAITING REFINEMENT WITH THE PRODUCT OWNER — its latest
    endings hold a refinement and nothing lifted them; with `ticket`, only while the card reads as
    it did; with `thread` (its comments), only while nobody whose word lifts it (`may_lift`, the
    start door's rule, `_who_lifts`) spoke on it since — the two ways a person lifts a hold, as the
    start door reads them (`judge`). With no `may_lift`, any person's word counts. None otherwise:
    what the board and the roles say of the card. Without them it is the record's word alone,
    which only a later run takes back: read a card's state through `awaiting_of` or
    `awaiting_in`."""
    endings = streak(history)
    found = next((e for e in endings if e.outcome == REFINEMENT), None)
    if found is None:
        return None
    if ticket is not None:
        try:
            if _text_moved(endings, ticket, digest(ticket)):
                return None
        except Exception:  # noqa: BLE001 — a card that cannot be digested is said as recorded
            log.info("the card %s could not be digested for the board", getattr(ticket, "id", "?"))
    if thread is not None:
        since = Held(card="", endings=tuple(endings), digest="",
                     lifts_after=_the_cut(history, endings)).since
        try:
            # THE DOOR'S RULE, NOT ANY WORD (the live check of 2026-12-15): a comment by somebody
            # who may not lift the hold left the card held at the door and no longer said to
            # await refinement on the board
            if any((may_lift or bool)(said) for said in said_since(thread, since)):
                return None
        except Unread as exc:  # a thread that is no thread is said as recorded
            log.info("the thread of a card awaiting refinement could not be read (%s)", exc)
    return found


#: The log line of a card whose hold is said as its record has it: its text or its thread could
#: not be read, so whether a person lifted it is not known.
AS_RECORDED = "BEEVERFORGE_AWAITING_AS_RECORDED"


def awaiting_of(project, card: str, history, *, ticket=None, thread=None,
                tracker=None, cache=None) -> Ending | None:
    """THE ONE READING OF WHETHER `card` AWAITS REFINEMENT NOW (the live check of 2026-12-15: a
    person's instruction lifted a card's hold, the Tech Lead queued it, and its state was still
    said to be awaiting refinement — read from the record alone). The record's refinement, while
    THE START DOOR HOLDS THE CARD, by the door's own judgement (`_the_doors_judgement`): its text,
    its requirement, the commits a start check's refusal was validated against, and what people
    said on it since. A second reading beside the door's said cards the door let through — their
    refusals pinned to commits that had moved — to await refinement still (the live check of
    2026-12-15). The card (`ticket`) and its comments (`thread`) are read through `tracker` when
    not handed, and only for a card the record holds a refinement for; what could not be read
    keeps the record's word, said in the log (`AS_RECORDED`). NEVER RAISES."""
    found = awaiting_refinement(history)
    if found is None:
        return None
    name = str(getattr(project, "name", "") or "")
    if ticket is None or thread is None:
        if tracker is None:
            from beeverforge.techlead.conversation import tracker_for

            tracker = tracker_for(project)
        if tracker is None:
            log.info("%s %s#%s — no tracker to read the card by", AS_RECORDED, name, card)
            return found
        if ticket is None:
            try:
                ticket = tracker.get_ticket(card)
            except Exception as exc:  # noqa: BLE001 — said, and the record's word stands
                log.info("%s %s#%s — the card could not be read (%s)", AS_RECORDED, name, card,
                         str(exc)[:120])
        if thread is None:
            try:
                thread = tracker.comments(card)
            except Exception as exc:  # noqa: BLE001 — said, and the record's word stands
                log.info("%s %s#%s — its comments could not be read (%s)", AS_RECORDED, name,
                         card, str(exc)[:120])
            if thread is None:
                log.info("%s %s#%s — its comments could not be read", AS_RECORDED, name, card)
    if tracker is None and thread is not None:
        from beeverforge.techlead.conversation import tracker_for

        tracker = tracker_for(project)
    if ticket is None:
        # no card to judge: what people said on it is still held to the door's rule
        return awaiting_refinement(history, ticket, thread,
                                   may_lift=_who_lifts(project, tracker, card, thread, history,
                                                       quiet=True))
    try:
        held = _the_doors_judgement(project, card, history, ticket, thread, tracker=tracker,
                                    quiet=True, cache=cache)
    except Exception as exc:  # noqa: BLE001 — Unread above all: the record's word, held to its text
        # an ending recorded with no digest holds nothing at the door, and is no refinement awaited
        # here either; a thread that could not be read (said above) leaves the card as recorded
        log.info("%s %s#%s — the door's judgement could not be formed (%s)", AS_RECORDED, name,
                 card, str(exc)[:120])
        return awaiting_refinement(history, ticket)
    return found if held is not None else None


class Unreadable(Exception):
    """The cards' record could not be read: which cards await refinement is unknown, not none."""


def awaiting_in(project, tickets: dict | None = None, *, tracker=None) -> dict[str, Ending]:
    """Every card of `project` awaiting refinement with the product owner, by its canonical ref,
    with the finding — from the cards' record in ONE read, each held to the card as it reads now
    and to what people said on it since (`awaiting_of`, the one reading). `tickets` (`{ref:
    Ticket}`) are the cards as the caller read them: a card the record holds a refinement for and
    `tickets` leaves out is the record's word, never read — the caller did not ask about it.
    Without `tickets`, each such card is read through `tracker`. `{}` on a deployment that keeps
    no record; RAISES `Unreadable` when the record could not be read, which every reader says as
    unknown."""
    from beeverforge.lifecycle import record

    try:
        sink = record.keyed_sink()
    except record.Unrecordable:
        return {}
    try:
        histories = record.cards(sink, str(getattr(project, "name", "") or ""))
    except Exception as exc:  # noqa: BLE001 — the caller says it as unknown
        raise Unreadable(str(exc)[:160]) from exc
    from beeverforge.runtime.repo_cache import OneRead

    out: dict[str, Ending] = {}
    documents = OneRead()     # brought up once for the board, never once for each of its cards
    for card, history in histories.items():
        ref = str(card).lstrip("#")
        if awaiting_refinement(history) is None:
            continue
        if tickets is not None and ref not in tickets:
            found = awaiting_refinement(history)
        else:
            if tracker is None:
                from beeverforge.techlead.conversation import tracker_for

                tracker = tracker_for(project)
            found = awaiting_of(project, ref, history, ticket=(tickets or {}).get(ref),
                                tracker=tracker, cache=documents)
        if found is not None:
            out[ref] = found
    return out


# ── what a door does with it ────────────────────────────────────────────────────────────────────

def _event_id(project_name: str, card: str, the_digest: str) -> str:
    """The one comment's transition, per (card, digest): two doors turning the card away at once
    are one transition, and the second is answered from the record."""
    raw = f"{project_name}|{card}|{the_digest}".encode()
    return f"turned-away-{hashlib.sha256(raw).hexdigest()[:20]}"


def turn_away(project, held: Held, *, tracker=None, board=None, by: str = "the workflow") -> bool:
    """Put `held`'s card back in the backlog through its door (`reordered`), with ONE comment per
    (card, digest) — the first time only. Returns whether the door moved it. NEVER RAISES: a door
    that refuses (the card is not in the backlog or the queue) is said in the log, and the card is
    still not started."""
    from beeverforge.lifecycle import CardEvent, transition

    language = getattr(project, "language", None)
    name = str(getattr(project, "name", "") or "")
    first = not held.said
    facts: dict = ({TURNED_AWAY: held.digest, "note": said_on_the_card(held, language=language)}
                   if first else {})
    try:
        moved = transition(project, held.card, CardEvent.REORDERED, by=by,
                           why=f"not started: unchanged since its {held.last.outcome} ending",
                           facts=facts, tracker=tracker, board=board,
                           event_id=_event_id(name, held.card, held.digest) if first else "")
    except Exception as exc:  # noqa: BLE001 — the card is still not started
        log.warning("BEEVERFORGE_TURNED_AWAY_STAYED %s %s — the card could not be put back in the "
                    "backlog (%s); it is not started", name, held.card, str(exc)[:160])
        return False
    if moved.refused:
        log.info("BEEVERFORGE_TURNED_AWAY_STAYED %s %s — the card's door did not move it (%s); "
                 "it is not started", name, held.card, moved.refused[:160])
        return False
    log.info("BEEVERFORGE_TURNED_AWAY %s %s — unchanged since it %s on %s; not started%s", name,
             held.card, held.last.outcome, held.last.date,
             "" if first else " (it was told for this text already)")
    return True


def forced(project, card: str, held: Held, by: str) -> str:
    """An admin started `card` as it is: said in the log and returned as the answer's sentence."""
    language = getattr(project, "language", None)
    log.warning("%s %s %s started unchanged since it %s on %s — %s forced it", FORCED,
                getattr(project, "name", "?"), card, held.last.outcome, held.last.date, by)
    return _words(language)["forced"].format(card=_shown(card), by=by)


# ── a run that found its card needs refinement ─────────────────────────────────────────────────

@dataclass(frozen=True)
class Refined:
    """What `refinement_end` did: the door's transition, the card as it was read (None when it
    could not be), and whether its refinement came back twice."""

    moved: object
    ticket: object | None
    twice: bool


def refinement_end(project, card: str, *, reason: str, tracker, event_id: str,
                   box_said: bool, by: str = "the workflow", finding: object = None,
                   cause: str = "", found_by: str = "", commits: dict | None = None,
                   at: str = "") -> Refined:
    """The card goes back to the backlog AWAITING REFINEMENT, through its door (`refused`), with
    what was found — the `reason` sentence, and the builder's `finding` part by part when it gave
    one — and the ending stamped on its record. `box_said`: the box already said it on the card as
    it refused it, so the door writes no comment of its own (and `event_id` is the box's own
    transition, answered from the record); otherwise the door's one comment carries it whole.
    NEVER RAISES. Called through `route`, which decides whose the end is.

    TWICE is two refinement endings in a row — nothing lifted between them — on the same digest:
    the card came back unchanged and needed refining again."""
    from beeverforge.contracts import JobState
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product.voice import card_note

    name = str(getattr(project, "name", "") or "")
    language = getattr(project, "language", None)
    ticket, the_digest, requirement = None, "", ""
    try:
        ticket = tracker.get_ticket(card)
        the_digest = digest(ticket)
        # (the box's own transition already carries it: this one is answered from the record)
        requirement = "" if box_said else requirement_now(project, ticket)
    except Exception as exc:  # noqa: BLE001 — recorded with no digest: a door judges it as ever
        log.warning("%s %s %s — the card could not be read to record how it ended (%s)", UNREAD,
                    name, card, str(exc)[:160])
    # DATED WHEN THE RUN STOPPED (`at`), when the caller knows it and it is not now: a park ended
    # by an operator a day later stopped a day ago, and what a person said on the card since then
    # is the instruction the next run reads — dated at the command, it would come before the
    # ending and lift nothing
    ended = stamp(REFINEMENT, reason, the_digest, by=by, finding=finding, cause=cause,
                  commits=commits,
                  requirement=requirement, found_by=found_by, at=_when_it_stopped(at))
    facts: dict = {"job_state": JobState.NEEDS_REFINEMENT.value,
                   "reason": _reason(reason, REASON_LIMIT), ENDED: ended}
    # ONE COMMENT, AND WHAT WAS FOUND WHOLE IN IT: the box's own when it said it, else the door's
    # — worded here, so neither a finding's parts nor a start check's sentence is cut to the
    # length of the record's reason
    if box_said:
        facts["note"] = ""
    else:
        said = (_found(ended["finding"], reason, _words(language)) if ended.get("finding")
                else _reason(reason, SAID_LIMIT))
        facts["note"] = card_note("refused", who=by, language=language, why=said)
    try:
        moved = transition(project, card, CardEvent.REFUSED, by=by, why=_norm(reason)[:280],
                           facts=facts, tracker=tracker, event_id=event_id)
    except Exception as exc:  # noqa: BLE001 — the job ends whatever the door did, said here
        log.warning("BEEVERFORGE_REFINEMENT_UNRECORDED %s %s — the card could not go back to the "
                    "backlog awaiting refinement (%s)", name, card, str(exc)[:160])
        return Refined(moved=None, ticket=ticket, twice=False)
    if moved.refused:
        log.warning("BEEVERFORGE_REFINEMENT_UNRECORDED %s %s — the card's door refused it (%s)",
                    name, card, moved.refused[:160])
    history = history_of(project, card)
    endings = [e for e in streak(history) if e.outcome == REFINEMENT] if history else []
    twice = (len(endings) >= 2 and bool(endings[0].digest)
             and endings[0].digest == endings[1].digest)
    return Refined(moved=moved, ticket=ticket, twice=twice)


# ── routed by cause ─────────────────────────────────────────────────────────────────────────────

#: What the log says when an end whose cause is not the product owner's reached `route`.
NOT_THE_PRODUCT_OWNERS = "BEEVERFORGE_NOT_THE_PRODUCT_OWNERS"


@dataclass(frozen=True)
class Asking:
    """What putting the question to the product owner needs of whoever routes the end: how a
    comment is said on the card, the clock, and the ids its transitions carry (an activity's own,
    so a retried activity asks nothing twice)."""

    comment: Callable
    now: Callable[[], str]
    event_id: Callable[[str], str]
    poster: str = ""


@dataclass(frozen=True)
class Telling:
    """What telling the operators and the requester needs of whoever routes a capability the
    deployment lacks (ready-before-the-lane §3): how the operators are told (the project's channel
    and the log, `ready.tell_the_operators`), how a comment is said on the card, and whether the
    card leaves the queue for the backlog — a door before the lane moves it, so it holds no lane
    and no queue; a run's end leaves it where its park put it."""

    operators: Callable[[str], object]
    comment: Callable[[str, str], object]
    move: bool = True
    board: object = None


@dataclass(frozen=True)
class Routed:
    """What `route` did: whose the end is, its cause, the door's transition and the card as read
    (None when nothing was moved), whether its refinement came back twice, and what asking the
    product owner came to, in a few words."""

    owner: str
    cause: str
    moved: object | None = None
    ticket: object | None = None
    twice: bool = False
    asked: str = ""

    @property
    def awaiting(self) -> bool:
        """Whether the card now awaits refinement in the backlog: the door recorded it."""
        return self.moved is not None and not getattr(self.moved, "refused", "")


def route(project, card: str, *, cause: str, reason: str, tracker, event_id: str,
          box_said: bool, finding: object = None, found_by: str = "",
          by: str = "the workflow", asking: Asking | None = None, proposed: str = "",
          commits: dict | None = None, telling: Telling | None = None,
          at: str = "") -> Routed:
    """THE ONE FUNCTION THAT ROUTES A CARD THAT CANNOT BE BUILT AS WRITTEN, BY ITS CAUSE
    (`refinement.CAUSES`) — whoever found it: a run's end (`end_for_refinement`), the start check
    before any run (the pre-flight's refusal), an operator ending a former build's parks.

      * THE PRODUCT OWNER'S (the card's content; a builder that gave no reason): the card goes
        back to the backlog awaiting refinement through its door, with `reason` and the builder's
        `finding` on its record (`refinement_end`), and the product owner is asked — the question
        built from the finding's parts (`ask_the_product_owner`). `asking=None` records and asks
        nobody: the caller already put its own question, or found nobody to ask. WHERE THE TECH
        LEAD WRITES THE CARDS AND ITS SESSION LOOKS, IT IS TOLD FIRST
        (`the_tech_lead_corrects_it`): the text is its own, and a person is asked what it leaves,
        or the second time in a row.
      * THE OPERATORS' (a capability the deployment lacks; a broken environment): NOTHING is
        recorded on the card as a refinement and the product owner is NOT asked — a person would
        be sent to rewrite a card that was never the problem. Said in the log by name
        (`NOT_THE_PRODUCT_OWNERS`), and returned to the caller, whose own path takes it to the
        people who run the deployment (today: the run parks as an impediment about the run).
        A CAPABILITY THE DEPLOYMENT LACKS, handed a `telling`: the operators are told with what was
        found, and the requester is told plainly on the card that the factory cannot do this yet
        and who was told (`tell_the_operators_and_the_requester`) — once per (card, digest); a
        door before the lane also puts the card back in the backlog, where it holds no queue.

    `proposed` is a PROPOSED WORDING OF THE CORRECTION (ready-before-the-lane §3): it is put to the
    product owner with the question, and seeds its conversation, so the person's yes writes it on
    the card through its door. `commits` are what a start check's refusal was validated against:
    it lifts by itself when they move (`judge`).

    A cause this build does not know is the card's content, as every such end was. NEVER RAISES."""
    cause = cause if cause in refinement.CAUSES else refinement.CARD_CONTENT
    owner = refinement.owner_of(cause)
    name = str(getattr(project, "name", "") or "")
    if owner != refinement.PRODUCT_OWNER:
        log.warning("%s %s %s — its end is the %s' (%s), not a refinement: nothing is recorded on "
                    "the card and the product owner is not asked. What was found: %s",
                    NOT_THE_PRODUCT_OWNERS, name, card, owner, cause, _norm(reason)[:200])
        if cause == refinement.PLATFORM_CAPABILITY and telling is not None:
            moved, told = tell_the_operators_and_the_requester(
                project, card, reason, tracker=tracker, telling=telling, by=by)
            return Routed(owner=owner, cause=cause, moved=moved, asked=told)
        return Routed(owner=owner, cause=cause, asked=f"not asked: the {owner}' ({cause})")
    done = refinement_end(project, card, reason=reason, finding=finding, cause=cause,
                          found_by=found_by, tracker=tracker, event_id=event_id,
                          box_said=box_said, by=by, commits=commits, at=at)
    if asking is None:
        asked = "not asked: the caller put its own question"
    elif not done.twice and the_tech_lead_corrects_it(project, card, reason, finding):
        asked = "the Tech Lead writes the cards, and has it"
    else:
        asked = ask_the_product_owner(
            project, tracker, done.ticket, reason, finding=finding, cause=cause,
            found_by=found_by, twice=done.twice, comment=asking.comment, now=asking.now,
            event_id=asking.event_id, poster=asking.poster, proposed=proposed)
    return Routed(owner=owner, cause=cause, moved=done.moved, ticket=done.ticket,
                  twice=done.twice, asked=asked)


def tell_the_operators_and_the_requester(project, card: str, reason: str, *, tracker,
                                         telling: Telling, by: str = "the workflow"):
    """A CAPABILITY THIS DEPLOYMENT LACKS IS NOT THE PRODUCT OWNER'S (ready-before-the-lane §3):
    the operators are told with the finding (`telling.operators`), and the requester is told
    plainly, on the card, that the factory cannot do this yet and who was told — ONE comment per
    (card, digest). A door before the lane (`telling.move`) puts the card back in the backlog
    through its door with that comment, so it holds no queue; nothing is recorded as a refinement.
    Returns `(the door's transition or None, what was told)`. NEVER RAISES."""
    from beeverforge.contracts.ticket import tracker_requester_of
    from beeverforge.lifecycle import CardEvent, transition

    name = str(getattr(project, "name", "") or "")
    language = getattr(project, "language", None)
    words = _words(language)
    ticket, the_digest = None, ""
    try:
        ticket = tracker.get_ticket(card)
        the_digest = digest(ticket)
    except Exception as exc:  # noqa: BLE001 — the operators are told whatever the card says
        log.warning("%s %s %s — the card could not be read to tell its requester (%s)", UNREAD,
                    name, card, str(exc)[:160])
    told = []
    try:
        telling.operators(words["operators"].format(card=_shown(card), project=name,
                                                    found=_reason(reason, SAID_LIMIT)))
        told.append("operators")
    except Exception as exc:  # noqa: BLE001 — the requester is still told
        log.warning("BEEVERFORGE_OPERATORS_UNTOLD %s %s — %s", name, card, str(exc)[:160])
    requester = tracker_requester_of(ticket) if ticket is not None else ""
    note = words["cannot_yet"].format(
        mention=f"@{requester} " if requester else "", found=_reason(reason, SAID_LIMIT))
    first = bool(the_digest) and not _told_for(project, card, the_digest)
    moved = None
    if telling.move:
        try:
            from beeverforge.lifecycle.table import CANNOT_YET

            moved = transition(project, card, CardEvent.REORDERED, by=by,
                               why="the factory cannot do this card yet: a capability",
                               facts={"note": note, CANNOT_YET: the_digest} if first else {},
                               tracker=tracker,
                               board=telling.board,
                               event_id=_told_id(name, card, the_digest) if first else "")
        except Exception as exc:  # noqa: BLE001 — said below, and the comment still goes
            log.warning("BEEVERFORGE_CAPABILITY_STAYED %s %s — the card could not be put back in "
                        "the backlog (%s)", name, card, str(exc)[:160])
        if moved is not None and not getattr(moved, "refused", ""):
            told.append("requester")
            return moved, "told: " + ", ".join(told)
    try:
        if first and not _told_already(tracker, card, note):
            telling.comment(card, note)
        told.append("requester")
    except Exception as exc:  # noqa: BLE001 — the operators were told; the log says the rest
        log.warning("BEEVERFORGE_REQUESTER_UNTOLD %s %s — %s", name, card, str(exc)[:160])
    return moved, "told: " + ", ".join(told) if told else "nobody could be told"


def _told_for(project, card: str, the_digest: str) -> bool:
    """Whether the card's record already says its requester was told, for this digest, that the
    factory cannot do it yet — a door that finds it in the queue again moves it, and says nothing
    twice. A record that cannot be read is taken as not told."""
    from beeverforge.lifecycle.table import CANNOT_YET

    history = history_of(project, card)
    return history is not None and any(
        (row.facts or {}).get(CANNOT_YET) == the_digest for row in history.rows)


def _told_id(project_name: str, card: str, the_digest: str) -> str:
    raw = f"{project_name}|{card}|{the_digest}|capability".encode()
    return f"cannot-yet-{hashlib.sha256(raw).hexdigest()[:20]}"


def _told_already(tracker, card: str, note: str) -> bool:
    """Whether the card's thread already carries `note` — read once, and a thread that cannot be
    read is taken as not told (one comment more, never one fewer)."""
    try:
        return any((getattr(c, "body", "") or "").strip() == note.strip()
                   for c in tracker.comments(card) or [])
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.info("the thread of %s could not be read before telling its requester (%s)", card,
                 str(exc)[:120])
        return False


def ask_the_product_owner(project, tracker, ticket, reason: str, *, twice: bool, comment, now,
                          event_id, poster: str = "", finding: object = None, cause: str = "",
                          found_by: str = "", proposed: str = "") -> str:
    """THE REFINEMENT IS THE PRODUCT OWNER'S: what was found and the question, put to the product
    role first and, what the record cannot settle, to the card's requester in a needs-action
    conversation (`asks.ask_first`, group `gate`) that the product admins read — or, when the
    card's refinement came back twice, to the product admins. Asked once per question (`once`);
    the card is never parked for it and never queued by an answer (`park=False`): it starts again
    once it is corrected. Returns what happened, in a few words. NEVER RAISES."""
    from beeverforge.knowledge.ask import REFINEMENT as TRIGGER
    from beeverforge.runtime.card_repo import _ref_repo
    from beeverforge.runtime.temporal import asks

    if ticket is None:
        return "the card could not be read, so nobody was asked"
    name = str(getattr(project, "name", "") or "")
    lang = str(getattr(project, "language", "") or "")
    admins: tuple[str, ...] = ()
    if twice:
        listed = getattr(getattr(project, "product", None), "admins", None) or ()
        admins = tuple(str(a) for a in listed if str(a).strip())
        if not admins:
            log.warning("BEEVERFORGE_REFINEMENT_TWICE_NOBODY %s %s came back needing refinement "
                        "twice and the product names no admin — its requester is asked", name,
                        ticket.id)
    try:
        repo, _bare = _ref_repo(project, ticket.id)
        put = asks.ask_first(
            project, tracker, ticket,
            [question(ticket.id, reason, finding=finding, cause=cause, found_by=found_by,
                      twice=bool(admins), language=lang, proposed=proposed)],
            trigger=TRIGGER, lang=lang, repo=repo, comment=comment, now=now, event_id=event_id,
            poster=poster, once=True, park=False, group="gate", asked_of=admins,
            proposed=proposed)
    except Exception as exc:  # noqa: BLE001 — the card's own comment carries the finding
        log.warning("BEEVERFORGE_REFINEMENT_UNASKED %s %s — the product owner could not be asked "
                    "(%s)", name, ticket.id, str(exc)[:160])
        return f"not asked: {str(exc)[:120]}"
    if put.degraded:
        log.warning("BEEVERFORGE_REFINEMENT_UNASKED %s %s — %s", name, ticket.id,
                    put.degraded[:160])
        return f"{put.outcome}: {put.degraded[:120]}"
    return put.outcome


def the_tech_lead_corrects_it(project, card: str, reason: str, finding: object = None) -> bool:
    """A card that cannot be built AS IT IS WRITTEN, told to who wrote it: where the Tech Lead
    writes the cards and its session looks, it corrects the card and queues it again, and asks a
    person only what is theirs. Whether it was told; False is the product owner's, as before."""
    from beeverforge.ops import notice
    from beeverforge.roles import who_writes_cards

    if not (who_writes_cards.the_tech_lead(project) and notice.a_session_looks(project)):
        return False
    words, parts = _words(getattr(project, "language", None)), refinement.parts_of(finding)
    why = _found(parts, reason, words) if parts else _norm(reason) or words["no_reason"]
    kept = notice.notify(project, seen=words["not_as_written"].format(why=why), card=card,
                         by=notice.FACTORY, kind=notice.TECHNICAL, on_the_card=False,
                         matter=why, whole=True)
    if kept.inbox:
        return False  # it could not be kept for the session, which therefore does not have it
    try:
        # ONE THE SESSION HAD AND CLOSED TODAY does not open again: the product owner is asked then
        return any(one["id"] == kept.id for one in notice.for_the_tech_lead(project))
    except Exception as exc:  # noqa: BLE001 — nobody can say it has it: a person is asked
        log.warning("BEEVERFORGE_REFINEMENT_LEAD_UNREAD %s %s (%s)",
                    getattr(project, "name", "?"), card, str(exc)[:160])
        return False


def _why_not_as_written(seen: str) -> str:
    """What was found, out of what the Tech Lead was told (`not_as_written`): what it was told to do
    about it is not said to a person."""
    for words in _SAID.values():
        before, after = words["not_as_written"].split("{why}")
        if seen.startswith(before) and seen.endswith(after.rstrip()):
            return seen.removeprefix(before).removesuffix(after.rstrip()).strip()
    return seen


def ask_about_a_card_left_by_the_tech_lead(project, card: str, seen: str, report: str) -> None:
    """What the Tech Lead's session left of such a card (`seen`, as it was told, and its own
    `report`), put to the product owner and to whoever asked for it (`ask_the_product_owner`).
    RAISES when the question could not be put: the caller keeps the notice."""
    from beeverforge.product.module import ProductModule
    from beeverforge.runtime.temporal.asks import DID_NOT_ASK

    tracker = ProductModule(project, via="api")._tracker()
    ticket = tracker.get_ticket(card)
    if ticket is None:
        raise RuntimeError(f"card {card} could not be read")
    history = history_of(project, card)
    ended = next((e for e in streak(history) if e.outcome == REFINEMENT), None) if history else None
    put = ask_the_product_owner(
        project, tracker, ticket, " ".join(x for x in (_why_not_as_written(seen), report) if x),
        twice=False, found_by=ended.found_by if ended else "", comment=tracker.comment,
        event_id=lambda name: "", now=lambda: datetime.now(UTC).isoformat())
    if put.startswith(("not asked", f"{DID_NOT_ASK}:")):
        raise RuntimeError(put)


def question(card: str, reason: str, *, twice: bool = False, language=None,
             finding: object = None, cause: str = "", found_by: str = "",
             proposed: str = "") -> str:
    """What the product owner is asked to settle with the card's requester — or, when the card's
    refinement came back twice, with the product admins.

    BUILT FROM THE FINDING'S PARTS, WORD FOR WORD, when the builder gave one: what it needed, each
    place it looked, what would unblock it — whole, never cut to a note's length. With no finding
    the question quotes what was found (`reason`); and when the builder gave no reason it says so,
    and asks the one thing only a person can tell: what should change, or whether what the card
    asks for is already true."""
    words = _words(language)
    parts = refinement.parts_of(finding)
    who = words["by_start_check" if found_by == START_CHECK else "by_run"]
    said = _reason(reason, SAID_LIMIT) or words["no_reason"]
    # A PROPOSED WORDING, WHEN ONE COULD BE DRAFTED (ready-before-the-lane §3): said after the
    # question, and written on the card through its door only after the person's yes
    wording = line_of(_norm(proposed), SAID_LIMIT, "this wording")
    offer = " " + words["proposal"].format(proposed=wording) if wording else ""
    if twice:
        return words["question_twice"].format(
            card=_shown(card), found=_found(parts, reason, words, limit=SAID_LIMIT)) + offer
    if parts:
        return words["question_material"].format(card=_shown(card), who=who,
                                                 parts=_parts_said(parts, words)) + offer
    if cause == refinement.NO_REASON:
        return words["question_no_reason"].format(card=_shown(card), who=who,
                                                  finding=said) + offer
    return words["question"].format(card=_shown(card), who=who, finding=said) + offer


# ── the sentences ───────────────────────────────────────────────────────────────────────────────

_SAID = {
    "en": {
        "refinement_open": "Not started: this card is awaiting refinement with the product owner.",
        "by_run": "Its last run",
        "by_start_check": "The start check",
        "not_as_written": "the card cannot be built as it is written, and is back in the backlog: "
                          "{why} Correct the card and queue it again; ask a person only what the "
                          "product should do.",
        "refinement": "{who}, on {date}, found: {found} Nothing on the card changed since.",
        "found": "“{reason}”.",
        "found_material": "the builder could not deliver it without material it did not have. "
                          "{parts}",
        "parts": "It needed: “{needed}”. It looked in: {looked}.{unblocks}",
        "parts_unblocks": " What would unblock it: “{unblocks}”.",
        "looked_nowhere": "nowhere it could name",
        "unchanged_open": "Not started: nothing on this card changed since its last run ended "
                          "without delivering anything.",
        "unchanged": "On {date} it {outcome}: “{reason}”.",
        "then": " Then it {outcome} on {date}.",
        "lets_it_run": "It starts again once the card changes (its title, objective, criteria, "
                       "deliverable or what it waits for), once its branch has a commit "
                       "made after that run, once it is resumed with an instruction, or once "
                       "a person says on it what the next run should do. If it stopped on a "
                       "conflict or a red check, it also starts once its pull request no longer "
                       "conflicts or that check is green. One whose pull request is open, with no "
                       "conflict and no check failing or running, starts and goes to its merge, "
                       "unless what stopped it was found in the change itself. "
                       "A product admin can start it as it is with force=yes.",
        "refinement_lets_it_run": "The product owner takes it up with its requester. It starts "
                                  "again once the card is corrected, its branch has a commit made "
                                  "after that run, or a person says on it what the next run "
                                  "should do; a product admin can start it as it is "
                                  "with force=yes.",
        "refinement-ended": "needed refinement",
        "skipped": "was skipped",
        "stopped": "was stopped",
        "no_reason": "no reason was recorded",
        "forced": "{card} was started as it is, unchanged since it last stopped, because {by} "
                  "forced it.",
        "awaiting": "awaiting refinement with the product owner since {date}: {found}",
        "awaiting_found": "“{reason}”",
        "question": "{card} needs refining before the factory can build it. {who} found: "
                    "“{finding}”. What should change on the card — its objective, its criteria or "
                    "what it delivers — so that a run can do it?",
        "question_material": "{card} needs refining before the factory can build it. {who} could "
                             "not deliver it without material it did not have. {parts} Can you "
                             "provide that, or say what should change on the card — its "
                             "objective, its criteria or what it delivers — so that a run can do "
                             "it?",
        "question_no_reason": "{card} needs refining before the factory can build it. {who} "
                              "changed nothing, and the builder gave no reason: the factory "
                              "cannot tell whether nothing was needed or the builder found "
                              "nothing it could do. What it left: “{finding}”. What should change "
                              "on the card — its objective, its criteria or what it delivers — so "
                              "that a run can do it, or is what it asks for already true?",
        "question_twice": "{card} came back needing refinement twice, with nothing on it "
                          "changed: {found} A product admin decides: correct the card, split "
                          "it, or close it.",
        "proposal": "{proposed} Say yes and it is written on the card.",
        "operators": "The factory cannot do card {card} of {project} yet — this deployment lacks "
                     "what it needs: “{found}”. It was not started, and its requester was told. "
                     "It is not something to change on the card.",
        "cannot_yet": "_The factory cannot do this card yet._ {mention}What it needs is not "
                      "something this deployment can do today: “{found}”. This is not a "
                      "problem with the card, and nothing on it needs to change: the people who "
                      "run the factory were told. It waits in the backlog until they can.",
    },
    "pt-BR": {
        "refinement_open": "Não iniciado: este cartão está aguardando refinamento com o PO.",
        "by_run": "A última execução",
        "by_start_check": "A verificação de início",
        "not_as_written": "o cartão não pode ser construído como está escrito, e voltou ao "
                          "backlog: {why} Corrija o cartão e ponha-o de novo na fila; pergunte a "
                          "uma pessoa só o que o produto deve fazer.",
        "refinement": "{who}, em {date}, encontrou: {found} Nada no cartão mudou desde então.",
        "found": "“{reason}”.",
        "found_material": "o construtor não conseguiu entregá-lo sem material que não tinha. "
                          "{parts}",
        "parts": "Precisava de: “{needed}”. Procurou em: {looked}.{unblocks}",
        "parts_unblocks": " O que destravaria: “{unblocks}”.",
        "looked_nowhere": "nenhum lugar que soubesse nomear",
        "unchanged_open": "Não iniciado: nada neste cartão mudou desde que a última execução "
                          "terminou sem entregar nada.",
        "unchanged": "Em {date} ele {outcome}: “{reason}”.",
        "then": " Depois ele {outcome} em {date}.",
        "lets_it_run": "Ele começa de novo quando o cartão mudar (o título, o objetivo, os "
                       "critérios, a entrega ou o que ele espera), quando a branch dele tiver um "
                       "commit feito depois dessa execução, quando for retomado com uma "
                       "instrução, ou quando uma pessoa disser nele o que a próxima execução deve "
                       "fazer. Se ele parou por um conflito ou um check vermelho, também "
                       "começa quando o pull request já não tiver conflito ou esse check ficar "
                       "verde. Se o pull request dele está aberto, sem conflito e sem check "
                       "falhando ou rodando, ele começa e vai para o merge, a não ser que o que "
                       "o parou tenha sido encontrado na própria mudança. "
                       "Um administrador do produto pode iniciá-lo como está com "
                       "force=yes.",
        "refinement_lets_it_run": "O PO leva isso ao solicitante. Ele começa de novo quando o "
                                  "cartão for corrigido, quando a branch dele tiver um commit "
                                  "feito depois dessa execução, ou quando uma pessoa disser "
                                  "nele o que a "
                                  "próxima execução deve fazer; um administrador do produto pode "
                                  "iniciá-lo como está com force=yes.",
        "refinement-ended": "precisou de refinamento",
        "skipped": "foi pulado",
        "stopped": "foi parado",
        "no_reason": "nenhum motivo foi registrado",
        "forced": "{card} foi iniciado como está, sem mudança desde que parou, porque {by} "
                  "forçou.",
        "awaiting": "aguardando refinamento com o PO desde {date}: {found}",
        "awaiting_found": "“{reason}”",
        "question": "{card} precisa de refinamento antes de a fábrica poder construí-lo. {who} "
                    "encontrou: “{finding}”. O que deve mudar no cartão — o objetivo, os "
                    "critérios ou o que ele entrega — para que uma execução consiga fazê-lo?",
        "question_material": "{card} precisa de refinamento antes de a fábrica poder construí-lo. "
                             "{who} não conseguiu entregá-lo sem material que não tinha. {parts} "
                             "Você consegue fornecer isso, ou dizer o que deve mudar no cartão — "
                             "o objetivo, os critérios ou o que ele entrega — para que uma "
                             "execução consiga fazê-lo?",
        "question_no_reason": "{card} precisa de refinamento antes de a fábrica poder "
                              "construí-lo. {who} não mudou nada, e o construtor não deu motivo: "
                              "a fábrica não consegue dizer se nada era necessário ou se o "
                              "construtor não encontrou o que fazer. O que ele deixou: "
                              "“{finding}”. O que deve mudar no cartão — o objetivo, os critérios "
                              "ou o que ele entrega — para que uma execução consiga fazê-lo, ou o "
                              "que ele pede já é verdade?",
        "question_twice": "{card} voltou precisando de refinamento duas vezes, sem nada mudado "
                          "nele: {found} Um administrador do produto decide: corrigir o "
                          "cartão, dividi-lo ou fechá-lo.",
        "proposal": "{proposed} Diga sim e isso é escrito no cartão.",
        "operators": "A fábrica ainda não consegue fazer o cartão {card} de {project} — falta a "
                     "esta instalação o que ele precisa: “{found}”. Ele não foi iniciado, e "
                     "quem pediu foi avisado. Não é algo a mudar no cartão.",
        "cannot_yet": "_A fábrica ainda não consegue fazer este cartão._ {mention}O que ele "
                      "precisa não é algo que esta instalação consiga fazer hoje: “{found}”. "
                      "Não é um problema do cartão, e nada nele precisa mudar: quem opera a "
                      "fábrica foi avisado. Ele espera no backlog até que consigam.",
    },
}


def _words(language) -> dict[str, str]:
    """The table for `language` — the product voice's choice, so Portugal reads its own."""
    from beeverforge.product.voice import _pick

    return _pick(_SAID, language)


def _shown(ref) -> str:
    text = str(ref).strip()
    return text if "#" in text or "-" in text else f"#{text}"


def _outcome(ending: Ending, words: dict[str, str]) -> str:
    return words["refinement-ended" if ending.outcome == REFINEMENT else ending.outcome]


def _parts_said(parts: dict, words: dict[str, str]) -> str:
    """A finding's parts in the reader's language around the builder's own words: what it needed,
    each place it looked, what would unblock it — whole."""
    looked = ", ".join(f"`{place}`" for place in parts.get("looked") or [])
    unblocks = (words["parts_unblocks"].format(unblocks=parts["unblocks"])
                if parts.get("unblocks") else "")
    return words["parts"].format(needed=parts["needed"],
                                 looked=looked or words["looked_nowhere"], unblocks=unblocks)


def _found(finding: object, reason: str, words: dict[str, str], *,
           limit: int = REASON_LIMIT) -> str:
    """What was found, as one or more whole sentences: the builder's finding part by part when it
    gave one — and then NEVER the reason sentence beside it, which says the same in one
    language's frame — else the reason, quoted."""
    parts = refinement.parts_of(finding)
    if parts:
        return words["found_material"].format(parts=_parts_said(parts, words))
    return words["found"].format(reason=_reason(reason, limit) or words["no_reason"])


def said(held: Held, *, language=None) -> str:
    """Why `held`'s card is not started, in one paragraph: the earlier reason and its date, that
    nothing changed, and what lets it run."""
    words = _words(language)
    quoted = held.quoted
    reason = quoted.reason or words["no_reason"]
    if held.refinement:
        who = words["by_start_check" if quoted.found_by == START_CHECK else "by_run"]
        text = (f"{words['refinement_open']} "
                + words["refinement"].format(who=who, date=quoted.date,
                                             found=_found(quoted.finding, quoted.reason, words)))
    else:
        text = (f"{words['unchanged_open']} "
                + words["unchanged"].format(date=quoted.date, outcome=_outcome(quoted, words),
                                            reason=reason))
    if held.last is not quoted:
        text += words["then"].format(outcome=_outcome(held.last, words), date=held.last.date)
    return f"{text} {words['refinement_lets_it_run' if held.refinement else 'lets_it_run']}"


def said_on_the_card(held: Held, *, language=None) -> str:
    """`said` as the door's note on the card: its first sentence in italics, as every note the
    door writes opens (`product/voice.py::door_note_forms` lists these)."""
    words = _words(language)
    opening = words["refinement_open" if held.refinement else "unchanged_open"]
    text = said(held, language=language)
    return f"_{opening}_{text[len(opening):]}"


def note_forms() -> tuple[str, ...]:
    """The italic openings this module writes on a card, every language — so a reader telling the
    platform's comments from people's knows them (`product/board.py::by_the_platform`)."""
    from beeverforge.product.voice import _pick

    # PORTUGAL'S OWN RENDERING TOO (`_words` serves it through `_pick`): a note the door wrote in
    # pt-PT must be known as the platform's, or a requeue reads it as a person speaking
    tables = [*_SAID.values(), _pick(_SAID, "pt-PT")]
    return tuple(dict.fromkeys(
        [f"_{table[key]}_" for table in tables for key in ("refinement_open", "unchanged_open")]
        + [table["cannot_yet"].split("_ ", 1)[0] + "_" for table in tables]))


def said_awaiting(ending: Ending, *, language=None) -> str:
    """What the board and the roles say of a card awaiting refinement: since when, and what was
    found — the builder's finding part by part when it gave one."""
    words = _words(language)
    if ending.finding:
        found = words["found_material"].format(parts=_parts_said(ending.finding, words))
    else:
        found = words["awaiting_found"].format(reason=ending.reason or words["no_reason"])
    return words["awaiting"].format(date=ending.date, found=found)
