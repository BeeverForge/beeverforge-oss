"""Which of a project's cards have a job parked on a person, and what the tech-lead recommends
(#482).

A PARKED CARD NEVER REACHED THE PRODUCT SIDE. A job that parks (`on_hold`, "validations failed
after 2 repair attempt(s)") leaves its card in Needs Action, and the tech-lead posts its triage on
the card — `### Tech-lead triage — <headline>` with a `**Recommendation.** …` paragraph
(`contracts/decision.py::handoff_to_markdown`). The product page's Pending tab read the ledger's
loops and the staged proposals, the card view read no comments, and the role read the column the
board gave ("In progress"): a person who uses only the product page could see none of it.

THIS IS THE ONE READ the agenda (`agenda.from_the_parked`), "what is waiting on me"
(`catalog._product_pending`), the card view (`catalog._product_board`) and the role
(`ProductModule._role`) share: the engine's job list on the standing loop, with the client the
release path keeps — `adjust._gate`'s way to the engine — and each parked card's thread through the
tracker's port. Here rather than in `agenda.py` (a pure view of the ledger) or `board.py` (the board
snapshot), which would each gain a second reason to change.

UNREADABLE IS NEVER ABSENCE (ADR-0041): an engine that could not be asked is `None`, logged as
`BEEVERFORGE_PARKED_UNREADABLE`, and never "nothing is parked".

AND ITS ONE WRITE, `resume`: the parked job's own answer (`view.act_job(action="resume")`), through
the seam every surface's resume crosses (ADR-0016) — `""` when it was sent, else a WORD the module
chooses its sentence by, never a sentence.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

log = logging.getLogger("beeverforge.product.parked")

#: The job's domain state when it is parked on a person, and its status while it is live.
ON_HOLD, LIVE = "on_hold", "running"

#: How long a recommendation may be: a line on a panel and in a prompt, never the whole triage.
LINE_CHARS = 300

#: How many comments the card view carries — the triage and the latest others.
COMMENTS = 10

#: Why a resume was not sent: the job is not parked, it is parked on a question with its own
#: options, or the engine could not be asked.
NOT_PARKED, DECISION, UNREACHABLE = "not_parked", "decision", "unreachable"

_RECOMMENDATION = re.compile(r"\*\*Recommendation\.\*\*\s*(.+?)(?:\n\s*\n|\Z)", re.DOTALL)
_HEADLINE = re.compile(r"^#+\s*Tech-lead triage\s*[—–-]\s*(.+?)\s*$", re.MULTILINE | re.IGNORECASE)


@dataclass(frozen=True)
class Parked:
    """One card whose job is parked on a person — what every reader of a park needs."""

    ref: str
    title: str = ""
    #: the tech-lead's recommendation, credentials withheld — `""` while none is written
    recommendation: str = ""
    #: when the job parked, as the engine said it
    since: str = ""
    #: the option keys of a park that asks a question — answered with one of them, never with a
    #: bare resume (`view.act_job`'s refusal), so the product page does not offer one
    asks: tuple[str, ...] = ()


def _line(text: str) -> str:
    return " ".join(str(text or "").split())[:LINE_CHARS]


def recommendation_of(body: str) -> str:
    """The `**Recommendation.**` paragraph of a tech-lead's triage — the triage's headline when it
    wrote none, else `""`. One line, at most `LINE_CHARS`. PURE."""
    found = _RECOMMENDATION.search(body or "")
    if found and found.group(1).strip():
        return _line(found.group(1))
    headline = _HEADLINE.search(body or "")
    return _line(headline.group(1)) if headline else ""


def _is_triage(body: str) -> bool:
    from beeverforge.product.board import _DIAGNOSIS_MARKERS

    return any(m in (body or "").lower() for m in _DIAGNOSIS_MARKERS)


def _said(comment) -> dict:
    get = comment.get if isinstance(comment, dict) else (lambda k: getattr(comment, k, ""))
    return {"author": str(get("author") or ""), "body": str(get("body") or ""),
            "created_at": str(get("created_at") or "")}


def triage_first(comments: Iterable | None, limit: int = COMMENTS) -> list[dict]:
    """`{author, body, created_at, triage}` for each of `comments` (the port's, oldest first): the
    newest tech-lead triage first — the comment a product person needs before any other — then
    the latest others, newest first; at most `limit`. PURE."""
    newest = [_said(c) for c in reversed(list(comments or []))]
    triage = next((c for c in newest if _is_triage(c["body"])), None)
    rest = [{**c, "triage": False} for c in newest if c is not triage]
    return (([{**triage, "triage": True}] if triage else []) + rest)[:max(limit, 0)]


def _recommended(thread) -> str:
    from beeverforge.product.model import scrub_credentials

    triage = triage_first(thread, 1)
    return scrub_credentials(recommendation_of(triage[0]["body"])) \
        if triage and triage[0]["triage"] else ""


def _asks(action) -> tuple[str, ...]:
    decision = (action.get("decision") or {}) if isinstance(action, dict) else {}
    return tuple(str(o.get("key") or "") for o in (decision.get("options") or [])
                 if isinstance(o, dict) and o.get("key"))


def parked_of(rows: Iterable[dict], project: str,
              thread_of: Callable[[str], object]) -> dict[str, Parked]:
    """The cards of `project` whose job is parked on a person, by canonical ref — from the
    engine's job list (newest first), each with what the tech-lead recommends on its thread
    (`thread_of(ref)`, asked of the parked ones alone). PURE but for `thread_of`.

    LIVE, NOT REMEMBERED: a closed run keeps the state it ended in, and a card whose job was
    stopped while parked is not waiting on anybody (`view._enriched` stamps it `closed`)."""
    from beeverforge.contracts.refs import canonical_ref

    out: dict[str, Parked] = {}
    for row in rows:
        if row.get("project") != project or row.get("state") != ON_HOLD:
            continue
        if row.get("status") != LIVE:
            continue
        ref = canonical_ref(str(row.get("issue") or ""))
        if not ref or ref in out:
            continue
        action = row.get("action")
        action = action if isinstance(action, dict) else {}
        out[ref] = Parked(ref=ref, title=str(row.get("title") or ""),
                          recommendation=_recommended(thread_of(ref)),
                          since=str(action.get("parked_at") or row.get("start_time") or ""),
                          asks=_asks(action))
    return out


def _jobs() -> list[dict] | None:
    """The engine's job list, on the process's standing loop — `None` when it could not be read,
    which is said in the log and is never "nothing is parked"."""

    async def _run() -> list[dict]:
        from beeverforge.product.release import _client
        from beeverforge.runtime.temporal import view as tv
        from beeverforge.runtime.temporal.connection import namespace

        return await tv.list_jobs(await _client(), namespace())

    try:
        from beeverforge.runtime.temporal.standing import from_a_thread

        return from_a_thread(_run)
    except Exception as exc:  # a person's page must never see a traceback; the log says why
        log.warning("BEEVERFORGE_PARKED_UNREADABLE — the engine's job list could not be read, so "
                    "whether a card is parked is not known (%s)", str(exc)[:200])
        return None


def _thread_reader(project, tracker) -> Callable[[str], object]:
    def thread_of(ref: str):
        nonlocal tracker
        try:
            if tracker is None:
                from beeverforge.adapters.tracker.registry import build_tracker
                from beeverforge.credentials import deployment_tracker_token, tracker_token_for

                tracker = build_tracker(project, token=tracker_token_for(project)
                                        or deployment_tracker_token(project))
            return tracker.comments(ref)
        except Exception as exc:  # the park stands without its recommendation
            log.info("the thread of parked card %s could not be read (%s)", ref, exc)
            return None

    return thread_of


def read(project, *, tracker=None, only: str = "") -> dict[str, Parked] | None:
    """`project`'s parked cards by canonical ref — or `None` when the engine could not be read.
    `only` narrows it to one card, so a card view reads one thread, not every parked one's.

    NEVER RAISES: every reader of a park (the agenda, "what is waiting on me", the card view, the
    role) stands without it, so a read that failed is logged here, once, and is `None`."""
    try:
        return _read(project, tracker=tracker, only=only)
    except Exception:  # a person's page must never see a traceback; the log says why
        log.warning("BEEVERFORGE_PARKED_UNREADABLE — the parked cards of %s could not be read",
                    getattr(project, "name", "") or "?", exc_info=True)
        return None


def _read(project, *, tracker, only: str) -> dict[str, Parked] | None:
    from beeverforge.contracts.refs import canonical_ref

    rows = _jobs()
    if rows is None:
        return None
    if only:
        wanted = canonical_ref(only)
        rows = [r for r in rows if canonical_ref(str(r.get("issue") or "")) == wanted]
    name = str(getattr(project, "name", "") or "")
    return parked_of(rows, name, _thread_reader(project, tracker))


def of_card(project, ref: str, *, tracker=None) -> Parked | None:
    """The one card's park, or `None` — not parked, or not known (see `read`)."""
    from beeverforge.contracts.refs import canonical_ref

    found = read(project, tracker=tracker, only=ref)
    return (found or {}).get(canonical_ref(ref))


def resume(project, ref: str, *, by: str) -> str:
    """Resume the job parked on `ref` — `""` when the signal was sent, else `NOT_PARKED`,
    `DECISION` or `UNREACHABLE`. NEVER RAISES. Through `view.act_job`, which asks the job whether
    it is parked before it signals, so a stale press lands on nothing and says so."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product.adjust import no_such_workflow

    name, card = str(getattr(project, "name", "") or ""), canonical_ref(ref)

    async def _run() -> str:
        from beeverforge.product.release import _client
        from beeverforge.runtime.temporal import view as tv

        try:
            await tv.act_job(await _client(), name, card, action="resume")
        except tv.NotThisParksAnswer:
            return DECISION
        except tv.NotParked:
            return NOT_PARKED
        finally:
            tv.forget_jobs()
        return ""

    try:
        from beeverforge.runtime.temporal.standing import from_a_thread

        return from_a_thread(_run)
    except Exception as exc:  # a person's press must never see a traceback
        if no_such_workflow(exc):
            return NOT_PARKED
        log.error("BEEVERFORGE_PARKED_RESUME_NOT_SENT project=%s card=#%s by=%s (%s) — a person "
                  "resumed a parked card and the job was not told", name, card, by,
                  str(exc)[:200])
        return UNREACHABLE


__all__ = ["COMMENTS", "DECISION", "NOT_PARKED", "UNREACHABLE", "Parked", "of_card", "parked_of",
           "read", "recommendation_of", "resume", "triage_first"]
