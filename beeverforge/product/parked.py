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
release path keeps (`release.client`) — `adjust._gate`'s way to the engine. Here rather than in
`agenda.py` (a pure view of the ledger) or `board.py` (the board snapshot), which would each gain a
second reason to change.

ONE KNOWLEDGE, THREE REGISTERS (ADR-0052 D10). A raw diagnosis goes only to an engineer, in a
private conversation: the card's thread — the tech-lead's triage — is read only when the diagnosis
is asked for (`read(..., diagnosed=True)`, the role's turn in that register, `register_of`). The
product page, its read-only board and every other conversation read whether a card is parked and
never its triage; what the stop means, and what is needed from a product admin, are the voice's
sentences (`voice.parked_said`).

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

#: A job's status while it is live.
LIVE = "running"

#: The engine's filter for the jobs still running: a park is a live job, so a card parked long ago
#: is read however many newer jobs closed since — the newest-jobs page would drop it (#482).
RUNNING_ONLY = "ExecutionStatus = 'Running'"

#: How many running jobs one read lists; a list that reaches it is said in the log as cut.
RUNNING_LIMIT = 200

#: How long a recommendation may be: a line on a panel and in a prompt, never the whole triage.
LINE_CHARS = 300

#: Why a resume was not sent: the job is not parked, it is parked on a question with its own
#: options, or the engine could not be asked.
NOT_PARKED, DECISION, UNREACHABLE = "not_parked", "decision", "unreachable"
#: What holds a job that a resume answers (`briefing.held_at`'s words): a park on a person, a
#: question with its options (answered by one of them), a provider's limit (tried again now). A
#: merge and a production approval are gates with verbs of their own, and a job nothing can advance
#: is stopped, not resumed.
ANSWERED_BY_A_RESUME = ("impediment", "decision", "rate_limit")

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
    #: the park takes words for the builder: one pass on its open pull request (`adjust`)
    hears_adjust: bool = False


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


def _newest_triage(thread) -> str:
    """The body of the newest tech-lead triage on a card's thread (the port's, oldest first), or
    `""`. PURE."""
    from beeverforge.product.board import is_diagnosis

    for comment in reversed(list(thread or [])):
        get = comment.get if isinstance(comment, dict) else (lambda k, c=comment: getattr(c, k, ""))
        body = str(get("body") or "")
        if is_diagnosis(body):
            return body
    return ""


def _recommended(thread) -> str:
    from beeverforge.product.model import scrub_credentials

    return scrub_credentials(recommendation_of(_newest_triage(thread)))


def _asks(action) -> tuple[str, ...]:
    decision = (action.get("decision") or {}) if isinstance(action, dict) else {}
    return tuple(str(o.get("key") or "") for o in (decision.get("options") or [])
                 if isinstance(o, dict) and o.get("key"))


def parked_of(rows: Iterable[dict], project: str,
              thread_of: Callable[[str], object] | None = None) -> dict[str, Parked]:
    """The cards of `project` whose job is parked on a person — held, by the one definition
    (`briefing.held_at`), on something a resume answers (`ANSWERED_BY_A_RESUME`) — by canonical
    ref, from the engine's job list (newest first), each with what the tech-lead recommends on its
    thread (`thread_of(ref)`, asked of the parked ones alone) when there is a `thread_of`, else
    none. PURE but for `thread_of`.

    LIVE, NOT REMEMBERED: a closed run keeps the state it ended in, and a card whose job was
    stopped while parked is not waiting on anybody (`view._enriched` stamps it `closed`)."""
    # THE ONE DEFINITION OF A HELD JOB, not a set of this module's own (#482): a card whose state
    # says it is held on a person is in Pending and parked on its card view too, unless what holds
    # it is a gate with a verb of its own
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product.briefing import held_at

    out: dict[str, Parked] = {}
    for row in rows:
        if row.get("project") != project or held_at(row) not in ANSWERED_BY_A_RESUME:
            continue
        if row.get("status") != LIVE:
            continue
        ref = canonical_ref(str(row.get("issue") or ""))
        if not ref or ref in out:
            continue
        action = row.get("action")
        action = action if isinstance(action, dict) else {}
        out[ref] = Parked(ref=ref, title=str(row.get("title") or ""),
                          recommendation=_recommended(thread_of(ref)) if thread_of else "",
                          since=str(action.get("parked_at") or row.get("start_time") or ""),
                          asks=_asks(action), hears_adjust=action.get("hears_adjust") is True)
    return out


def _jobs() -> list[dict] | None:
    """The engine's job list, on the process's standing loop — `None` when it could not be read,
    which is said in the log and is never "nothing is parked"."""

    async def _run() -> list[dict]:
        from beeverforge.product.release import client
        from beeverforge.runtime.temporal import view as tv
        from beeverforge.runtime.temporal.connection import namespace

        return await tv.list_jobs(await client(), namespace(), limit=RUNNING_LIMIT,
                                  query=RUNNING_ONLY)

    try:
        from beeverforge.runtime.temporal.standing import from_a_thread

        rows = from_a_thread(_run)
    except Exception as exc:  # a person's page must never see a traceback; the log says why
        log.warning("BEEVERFORGE_PARKED_UNREADABLE — the engine's job list could not be read, so "
                    "whether a card is parked is not known (%s)", str(exc)[:200])
        return None
    if len(rows) >= RUNNING_LIMIT:
        log.warning("BEEVERFORGE_PARKED_LIST_CUT — %d running jobs were listed, the most one read "
                    "takes, so a card parked behind them is not shown as parked", len(rows))
    return rows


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


def read(project, *, tracker=None, only: str = "",
         diagnosed: bool = False) -> dict[str, Parked] | None:
    """`project`'s parked cards by canonical ref — or `None` when the engine could not be read, or
    when a job among them did not answer (#145).
    `only` narrows it to one card. `diagnosed` reads each parked card's thread for the tech-lead's
    recommendation — ONLY for an engineer in a private conversation (ADR-0052 D10); without it no
    thread is read and every `recommendation` is `""`.

    NEVER RAISES: every reader of a park (the agenda, "what is waiting on me", the card view, the
    role) stands without it, so a read that failed is logged here, once, and is `None`."""
    try:
        return _read(project, tracker=tracker, only=only, diagnosed=diagnosed)
    except Exception:  # a person's page must never see a traceback; the log says why
        log.warning("BEEVERFORGE_PARKED_UNREADABLE — the parked cards of %s could not be read",
                    getattr(project, "name", "") or "?", exc_info=True)
        return None


def _read(project, *, tracker, only: str, diagnosed: bool) -> dict[str, Parked] | None:
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.runtime.temporal.vocabulary import the_lead_has_it

    rows = _jobs()
    if rows is None:
        return None
    if only:
        wanted = canonical_ref(only)
        rows = [r for r in rows if canonical_ref(str(r.get("issue") or "")) == wanted]
    else:
        # A STOP THE TECH LEAD'S SESSION HAS waits on no person, so no list of theirs holds it; an
        # act on that one card still finds it
        rows = [r for r in rows if not the_lead_has_it(r.get("action"))]
    name = str(getattr(project, "name", "") or "")
    silent = [str(r.get("issue")) for r in rows if r.get("unread") and r.get("project") == name]
    if silent:
        # NOT THE OTHERS ALONE: a list without it reads as whole, and every reader takes a card that
        # is not in it for one that is not parked
        log.warning("BEEVERFORGE_PARKED_UNREADABLE — %s of %s did not answer, so whether they are "
                    "parked is not known", ", ".join(silent), name)
        return None
    return parked_of(rows, name, _thread_reader(project, tracker) if diagnosed else None)


def of_card(project, ref: str) -> Parked | None:
    """The one card's park, its triage unread, or `None` — not parked, or not known (see `read`)."""
    from beeverforge.contracts.refs import canonical_ref

    found = read(project, only=ref)
    return (found or {}).get(canonical_ref(ref))


def resume(project, ref: str, *, by: str) -> str:
    """Resume the job parked on `ref` — `""` when the signal was sent, else `NOT_PARKED`,
    `DECISION` or `UNREACHABLE`. NEVER RAISES. Through `view.act_job`, which asks the job whether
    it is parked before it signals, so a stale press lands on nothing and says so."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product.adjust import no_such_workflow

    name, card = str(getattr(project, "name", "") or ""), canonical_ref(ref)

    async def _run() -> str:
        from beeverforge.product.release import client
        from beeverforge.runtime.temporal import view as tv

        try:
            await tv.act_job(await client(), name, card, action="resume")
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


def register_of(person, *, private: bool) -> str:
    """How a parked card is said to `person` (ADR-0052 D10): `speaker.ENGINEER` — the tech-lead's
    diagnosis — to an engineer in a private conversation alone (`briefing.raw_for`); `ADMIN` —
    what the stop means and what is needed from them — to a person whose confirmation records
    (`approver`); `CLIENT` — what the stop means — to everybody else."""
    from beeverforge.product.briefing import raw_for
    from beeverforge.product.speaker import ADMIN, CLIENT, ENGINEER

    if raw_for(person, private=private):
        return ENGINEER
    return ADMIN if getattr(person, "approver", False) else CLIENT


__all__ = ["ANSWERED_BY_A_RESUME", "DECISION", "NOT_PARKED", "UNREACHABLE", "Parked", "of_card",
           "parked_of", "read", "recommendation_of", "register_of", "resume"]
