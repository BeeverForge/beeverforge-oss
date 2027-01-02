"""THE TECH LEAD AS ONE CONTINUING SESSION PER PROJECT, woken when work stops (#1294, ADR-0061).

A STOP USED TO END IN A SENTENCE FOR A PERSON. The diagnosis was often right and nobody acted on it:
the people of a project are the ones who ask for things, not the ones who mend them. Here the stop
is told to a session that has hands: it reads the card, the log and the change, and removes the
cause, within limits its tools hold (`limits.py`).

ONE SESSION, SO IT REMEMBERS WHAT IT DID. The same stop told again reaches the one who already
tried something about it. One turn at a time for a project: the second stop waits.

IT MENDS ON A BENCH. The one directory it may edit is under its own home; the documents and the code
it reads are laid fresh at every event, as the product role's are.

OFF UNLESS `tech_lead.mode` IS `session`, where the loop of rules stands down.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

from beeverforge.adapters.agent.base import converses
from beeverforge.contracts.tech_lead import SESSION, mode_of
from beeverforge.locks import Waited
from beeverforge.observability.limits import cut
from beeverforge.roles import at_rest, places, stop_waiting
from beeverforge.roles.desk import Desk
from beeverforge.roles.running import Kept, Role, ask, lay_the_ground, one_turn_at_a_time
from beeverforge.roles.tool import Tool
from beeverforge.roles.wakes import (
    ANSWER,
    ANSWERED,
    CHECKS,
    DEPLOY,
    MAIN,
    NOTICE,
    Wake,
    about_of,
    due,
    limit_hour,
    stops,
    unheard,
    worn_out,
)

log = logging.getLogger("beeverforge.roles")

INSTRUCTIONS = Path(__file__).resolve().parent / "instructions" / "techlead.md"

PHASE = "techlead_session"

#: Where it mends: the one directory its own hands may write in (`techlead_tools.take`).
BENCH = "bench"

#: How much of what a failing step printed is told with the stop: the lines around its errors first,
#: then its end. The whole log is read with its tool.
FAILURE_TOLD = 8000

#: How long one turn of it may take. NOBODY WAITS FOR IT AT A SCREEN, unlike the product role's: a
#: repair is done when the project's own pipeline has tested it, which the turn stays to see.
SECONDS = 40 * 60


#: HOW MANY TECH LEADS' TURNS RUN AT ONCE in this process, and no more. A turn is long (a pipeline's
#: checks are waited for) and holds one of the worker's eight activity slots all the while; the
#: conversations (`product/cap.py`: four) and the factory's own builds and reviews need the rest. A
#: turn that finds this full is not begun and nothing of it is put down: the stop is told at a
#: later look. Its own ceiling and not `product/cap.py`'s, so that neither takes a place from the
#: other.
AT_ONCE_ENV = "BEEVERFORGE_TECHLEAD_TURNS"
DEFAULT_AT_ONCE = 2


def _at_once() -> int:
    raw = (os.environ.get(AT_ONCE_ENV) or "").strip()
    try:
        value = int(raw) if raw else DEFAULT_AT_ONCE
    except ValueError:
        value = 0
    if value < 1:
        log.error("%s=%r is not a positive whole number — using %d", AT_ONCE_ENV, raw,
                  DEFAULT_AT_ONCE)
        return DEFAULT_AT_ONCE
    return value


_PLACES = threading.BoundedSemaphore(_at_once())


#: THE SESSION STARTS OVER after this many answered tellings, and the rule is a COUNT of them, not
#: a size: how big a harness's own record has grown is the harness's secret (the core reads none),
#: while a turn's context grows by what its tools returned, about as much each time. Twenty-four
#: is some days of a project with stops now and then; past it each telling would read the whole of
#: what came before. What it must know it wrote itself, in `notes.md` on its bench, and the next
#: session is handed them when it opens (`said_to_it`), with the platform's own record of the stops.
RENEW_AFTER = 24

#: The notes it keeps, and how much of them a new session is handed.
NOTES = "notes.md"
NOTES_TOLD = 8000


def chosen(project) -> bool:
    """Whether this project's tech lead is a session."""
    return mode_of(project) == SESSION


def harness_converses(project) -> tuple[str, bool]:
    """`(harness kind, whether it can hold a continuing session)` for this project's tech lead: ONE
    QUESTION for whoever sets `tech_lead.mode: session` and for `doctor`, as the product role's has
    (`adapters/agent/registry.product_harness_converses`). A harness that cannot be built cannot
    hold one either."""
    from beeverforge.adapters.agent import build_asker
    from beeverforge.adapters.agent.registry import harness_kind

    kind = harness_kind(project, "techlead")
    if why := places.why_no_session(project):
        log.warning("BEEVERFORGE_ROLE_SESSION_REFUSED %s", why)
        return kind, False
    try:
        return kind, converses(build_asker(project, role="techlead"))
    except ValueError:
        log.warning("BEEVERFORGE_TECHLEAD_HARNESS_UNBUILDABLE harness=%s: the tech lead's harness "
                    "could not be built, so it cannot hold a session", kind, exc_info=True)
        return kind, False


def conversation(project) -> str:
    """The name its session is filed under: the project's, since a product may have several."""
    return f"techlead:{getattr(project, 'name', '')}"


def home(project) -> Path:
    """The tech lead's own home, beside the conversations' folder and never in it: a person names a
    conversation, and a name that spelled the tech lead's must not land on its session."""
    return places.role_home(project, conversation(project))


# ── being told ───────────────────────────────────


def wake(project, stop: Wake, *, before: int = 0, again: bool = False, module=None) -> str:
    """Tell the project's tech lead of one stop and let it work on it: what it wrote when it was
    done, "" when it could not be asked. `before` is how many times it was told of this same stop
    and ANSWERED, `again` whether this very turn was cut and is run again."""
    from beeverforge.product.module import ProductModule
    from beeverforge.product.semaphore import refuse_a_model_here

    name = getattr(project, "name", "?")
    refuse_a_model_here(PHASE)
    if not _PLACES.acquire(blocking=False):
        log.warning("BEEVERFORGE_TECHLEAD_TURNS_FULL project=%s: %s tech leads' turns are running; "
                    "this stop is told at a later look", name, _at_once())
        return ""
    try:
        module = module or ProductModule(project, via="techlead")
        at_home = home(project)
        (at_home / BENCH).mkdir(parents=True, exist_ok=True)
        with one_turn_at_a_time(at_home):
            _begin(at_home, stop, again=again)
            agent = module._techlead_harness()
            if places.why_no_session(project) or not converses(agent):
                log.error("BEEVERFORGE_ROLE_SESSION_UNAVAILABLE project=%s: `tech_lead.mode` asks "
                          "for a session and the harness %s cannot hold one — choose another "
                          "harness for this role, or another mode", name,
                          getattr(agent, "name", type(agent).__name__))
                return ""
            desk = Desk(project, person="techlead", conversation=conversation(project),
                        turn=_turn_of(at_home, stop, before), home=at_home,
                        shelf=places.shelf(project),
                        via="techlead")
            sandbox, ground, desk.ground = _the_ground(module, project, at_home)

            def words(opens: bool, kept: Kept) -> str:
                return said_to_it(project, stop, opens=opens, before=before, again=again)

            role = Role(phase=PHASE, instructions=INSTRUCTIONS, tools=_tools(),
                        edits=at_home / BENCH, seconds=SECONDS, renew_after=RENEW_AFTER)
            with at_rest.answering(desk):
                text = ask(agent, role, desk, sandbox=sandbox, ground=ground, words=words)
                acts = desk.acts()
            _end(at_home, stop, before, text, acts=acts)
    finally:
        if module is not None:
            module.release()
        _PLACES.release()
    log.info("BEEVERFORGE_TECHLEAD_SESSION project=%s stop=%s told=%d acts=[%s]: %s", name,
             stop.key, before + 1, "; ".join(
                 f"{act.act} {act.on}{'' if act.written else ' (not done)'}".strip()
                 for act in acts), " ".join(text.split())[:400])
    return text


def _turn_of(at_home: Path, stop: Wake, before: int) -> str:
    """The name of the turn this telling is: the stop, how often it was answered before, and SINCE
    WHEN IT IS TOLD (the `first` of its row, which `_begin` lays and which goes when the stop does).

    SEEN IN USE (#1623). A queue stood idle behind the same card twice, hours apart, with a job in
    between. Both tellings were `idle:5#0`, and what a turn's tools did is kept under its name, for
    a turn that is cut and run again: the second read the first's card as an earlier try of itself,
    refused to write another, and counted that card among its own acts. A turn cut and run again,
    or told again before it was ever answered, is still the same row, so it keeps its name, also
    when a look between the two found the stop gone (`_cut_and_gone`). The
    stop is read from what stands before the `#` (`techlead_tools._what_it_was_told_of`)."""
    since = str(((_read(at_home).get("told") or {}).get(stop.key) or {}).get("first") or "")
    return f"{stop.key}#{before}" + (f"@{since}" if since else "")


def _the_ground(module, project, at_home: Path):
    """`lay_the_ground`, and an EMPTY ground when the documents cannot be read: the stop is in the
    words the factory tells it, a card's job and the board are read by tools, and a turn that broke
    here counted as a telling no session ever read."""
    try:
        return lay_the_ground(module, project, conversation(project))
    except Exception as exc:  # noqa: BLE001 — said, and the stop is told without the documents
        from beeverforge.adapters.sandbox.registry import judging_worktree

        log.warning("BEEVERFORGE_TECHLEAD_GROUND_UNREAD project=%s (%s): told without the "
                    "documents", getattr(project, "name", "?"), str(exc)[:200])
        empty = at_home / "ground-empty"
        empty.mkdir(parents=True, exist_ok=True)
        return (judging_worktree(project, root=empty), empty,
                "NO documents and NO code could be read this time, so none are here: conclude "
                "nothing from them. The stop below needs none; your tools read the card, the job "
                "and the change.")


def said_to_it(project, stop: Wake, *, opens: bool, before: int, again: bool) -> str:
    """The stop as the session reads it: from the factory, when, and whether it heard it before."""
    parts = []
    if opens:
        parts.append(f"You are the tech lead of the project {getattr(project, 'name', '')}.")
        if knew := _what_it_knew(project):
            parts.append(knew)
    if again:
        parts.append("Your work on the stop below was cut by a restart. Go on from where you were: "
                     "what your tools reported done is done; look before doing anything twice.")
    still = ("" if not before else
             f"This is still so, and you were told {before} time(s) before. If what you did did "
             f"not move it, the cause is another one.\n")
    parts.append(f"[{datetime.now(UTC):%A %Y-%m-%d %H:%M} UTC, the factory]\n{still}{stop.text}")
    return "\n\n".join(parts)


def _what_it_knew(project) -> str:
    """What a session that opens is handed of the one before: its own notes, as written, and the
    platform's record of the stops it was told of (what a person asked of it is in no notes)."""
    at_home = home(project)
    try:
        notes = cut((at_home / BENCH / NOTES).read_text(encoding="utf-8").strip(), NOTES_TOLD,
                    limit="techlead.notes", project=str(getattr(project, "name", "") or ""))
    except OSError:
        notes = ""
    told = _read(at_home).get("told") or {}
    record = "\n".join(f"- {key}: told {int(row.get('times') or 0)} time(s)"
                       for key, row in told.items() if int(row.get("times") or 0))
    if not notes and not record:
        return ""           # the first session there ever was: nothing came before it
    return ("A session of yours before this one ended, and you start from what it left.\n"
            + (f"Your notes (`{NOTES}` on your bench):\n{notes}\n" if notes else
               "It left no notes: look at everything again before you trust any belief.\n")
            + (f"The stops the factory told you of, and how often:\n{record}" if record else ""))


def _tools() -> tuple[Tool, ...]:
    from beeverforge.roles.techlead_tools import TOOLS

    return TOOLS


# ── what it is told, and when ──────────────────────────────


def next_stop(project, *, now: datetime | None = None, jobs=None, cards=None, stages=None,
              room: bool = True) -> tuple[Wake, int] | None:
    """The stop this project's tech lead is told of now, and how many times it was before; None
    when nothing stopped, or it is still working on one."""
    now = now or datetime.now(UTC)
    at_home = home(project)
    busy = _busy(at_home)
    if jobs is None:
        jobs, room = _the_floor(project)
        if jobs is None:
            return None
    board = cards is not None
    if not board:
        cards, stages = _the_board(project)
        board = cards is not None
        if not board:
            cards, stages = [], None
    kept = _read(at_home)
    was_seen = kept.get("seen") or {}
    waits = _what_waits_for_a_card(project)
    found, seen = stops(jobs, cards, now=now, seen=was_seen, stages=stages,
                        room=room, board=board, merged=lambda ref: _merged_since(project, ref),
                        asked=lambda ref: _a_person_was_asked(project, ref),
                        shared=bool(getattr(project, "shared_board", False)),
                        waits=waits,
                        pickup=lambda: _pickup_held(project, cards, stages, waits))
    found = stop_waiting.held_until_they_end(project, at_home, found, now)
    kept = _the_checks_time_is_not_its_silence(at_home, found, kept, now)
    more, unread = _beside_the_floor(project, jobs, cards, board=board)
    found += more
    live = {stop.key for stop in found}
    # A COUNT IS FORGOTTEN ONLY AFTER A LOOK THAT READ EVERYTHING. A board that could not be read
    # says nothing of the stops that need it, so what is kept of them stays as it was: a stop told
    # three times is not told four more because the board blinked once. The same for the pipeline's
    # runs, the cards' record and the notices.
    if not board:
        unread += ["ended:", "idle:", "nojob:", "merged:"]
    unread = tuple(unread)
    told = {key: row for key, row in (kept.get("told") or {}).items()
            if key in live or key.startswith(unread or ("\0",))}
    cut = _cut_and_gone(kept, told, now)
    if not board:
        seen = {**{k: v for k, v in was_seen.items()
                   if k == "idle" or k.startswith(("nojob:", "merged:"))}, **seen}
    # SINCE WHEN EACH STOP STANDS, which is what an hour with no answer is counted from
    first = {key: at for key, at in (kept.get("first") or {}).items()
             if key in live or key.startswith(unread or ("\0",))}
    for stop in found:
        first.setdefault(stop.key, now.isoformat())
    if busy:
        # A TURN IS RUNNING, and it must not hold every later stop of the project behind it: what
        # waits is counted, the road a dead session has is open to it, and the turn is told (by
        # `stop_waiting`, which its waits read) that another stop waits for it
        _the_others_while_busy(project, at_home, found, kept, first, now)
        return None
    for stop in _a_persons_now(found, told, first, now):
        if not _hand_over(project, at_home, stop, told.get(stop.key) or {}):
            continue
        told[stop.key] = {**(told.get(stop.key) or {}), "given_up": now.isoformat()}
    _write(at_home, {"seen": seen, "told": told, "first": first, **({"cut": cut} if cut else {})})
    stop_waiting.clear(at_home)
    return due(found, told, now=now)


def _the_checks_time_is_not_its_silence(at_home: Path, found: list[Wake], kept: dict,
                                        now: datetime) -> dict:
    """What is kept of the stops, with the clocks of the ones on hold for checks that run
    (`stop_waiting.held_until_they_end`) moved to now: they run for as long as they take, and it is
    told nothing meanwhile. Counted as its silence, that time would hand the stop to a person at
    the very look that finds them ended."""
    held = [stop.key for stop in found if stop.hold and stop.key.startswith(CHECKS)]
    if not held:
        return kept
    kept = _read(at_home)               # again: a turn that ended since wrote its own row
    told, first, at = dict(kept.get("told") or {}), dict(kept.get("first") or {}), now.isoformat()
    for key in held:
        first[key] = at
        row = told.get(key) or {}
        if not row.get("open"):     # one never told of too: what the turn waited for comes first
            told[key] = {**row, "at": at, **({"answered": at} if row.get("answered") else {})}
    kept = {**kept, "told": told, "first": first}
    _write(at_home, kept)
    return kept


#: How long the row of a cut turn is kept for its retry, which the engine starts within minutes.
_CUT_KEPT = timedelta(days=1)


def _cut_and_gone(kept: Mapping, told: Mapping, now: datetime) -> dict[str, dict]:
    """The rows of the turns that were cut and whose stop is gone. A TURN'S OWN ACT OFTEN ENDS ITS
    STOP (it started the card), and this look can come before the engine runs the cut turn again:
    with its row gone the retry had another name, and made the same write twice. Kept apart from
    `told`, so the same stop standing again counts from nothing and is a turn of its own."""
    rows = {**(kept.get("cut") or {}),
            **{key: row for key, row in (kept.get("told") or {}).items() if row.get("open")}}
    since = (now - _CUT_KEPT).isoformat()
    return {key: row for key, row in rows.items()
            if not (told.get(key) or {}).get("first") and str(row.get("at") or "") > since}


def _the_others_while_busy(project, at_home: Path, found: list[Wake], kept: Mapping,
                           first: Mapping[str, str], now: datetime) -> None:
    """What is done of the stops that wait while a turn runs. Only the rows of the stops are
    touched, as `_begin` and `_end` touch them, and never the turn's own."""
    told = dict(kept.get("told") or {})
    over = _a_persons_now(found, told, first, now)
    for stop in over:
        if not _hand_over(project, at_home, stop, told.get(stop.key) or {}):
            continue
        _row(at_home, stop, lambda row: {**row, "given_up": now.isoformat()})
        told[stop.key] = {**(told.get(stop.key) or {}), "given_up": now.isoformat()}
    new = {stop.key: first[stop.key] for stop in found if stop.key not in (kept.get("first") or {})}
    if new:
        again = _read(at_home)
        _write(at_home, {**again, "first": {**(again.get("first") or {}), **new}})
    waiting = due(found, told, now=now)
    stop_waiting.note(at_home, waiting[0] if waiting else None, first, now)


def _a_persons_now(found: list[Wake], told: Mapping[str, Mapping], first: Mapping[str, str],
                   now: datetime) -> list[Wake]:
    """The stops a person is told of now: the ones the session gave up, and the ones it said
    nothing of for an hour, but for a job's, which counts that hour itself and tells its people."""
    over = worn_out(found, told)
    over += [stop for stop in found if stop not in over
             # (…and one it asked about at a merge: its job counts no hour past the question)
             and (not about_of(stop.key) or stop.key.endswith(ANSWERED))
             and not (told.get(stop.key) or {}).get("given_up")
             and not (told.get(stop.key) or {}).get("theirs")
             and unheard(told.get(stop.key) or {}, first.get(stop.key, ""), now, stop.again)]
    # ONE SOMETHING ACTS ON NOW says in a moment whether it is still there
    return [stop for stop in over if not stop.quiet and not stop.hold]


def _beside_the_floor(project, jobs, cards, *, board: bool) -> tuple[list[Wake], list[str]]:
    """The stops no job says (`what_stopped.py`), and what the keys of those that could not be read
    begin with. Each is read on its own: one that fails costs the others nothing."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.ops import notice
    from beeverforge.roles import what_stopped

    unread: list[str] = []
    # AS THE CARD'S RECORD SPELLS IT, which is what these are read from
    opened = {canonical_ref(str(c.number)): c for c in cards
              if str(getattr(c, "state", "") or "") != "closed"}
    live = [canonical_ref(str(job.get("issue"))) for job in jobs if job.get("status") == "running"]
    deploys = what_stopped.red_deploys(
        project, opened, live, lambda card: _a_watch_runs(project, card)) if board else None
    mains = what_stopped.red_main(project, but=[stop.run for stop in deploys or ()])
    box = what_stopped.red_in_the_box(project)
    if board:
        notice.withdraw_what_is_over(project, jobs, cards)
    notices = what_stopped.open_notices(project)
    answers = what_stopped.answered_notices(project, datetime.now(UTC))
    for read, begins in ((deploys, DEPLOY), (mains, MAIN), (notices, NOTICE), (answers, ANSWER)):
        if read is None:
            unread.append(begins)
    from beeverforge.roles import stop_waiting

    try:
        awaited = stop_waiting.ended(project, home(project), datetime.now(UTC))
    except Exception as exc:  # noqa: BLE001 — said; every other stop is told all the same
        log.warning("BEEVERFORGE_TECHLEAD_AWAITED_UNREAD project=%s (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        awaited = []
    setup = what_stopped.red_setup(project)
    # …of a card that is still open, where the board could be read: one that closed holds nothing
    answers = [one for one in answers or ()
               if not (board and one.card) or canonical_ref(one.card) in opened]
    return [*(deploys or ()), *box, *(mains or ()), *setup, *awaited, *answers,
            *(notices or ())], unread


def _pickup_held(project, cards, stages, waits):
    """What holds pickup for the cards of the queue, read only when cards wait and nothing runs (the
    idle stop is the one place that says it). A card that waits for another is not asked of: what
    holds the one it waits for holds it."""
    from beeverforge.roles import pickup_held
    from beeverforge.roles.wakes import _key

    queued = [str(c.number) for c in cards or ()
              if str(getattr(c, "state", "") or "") != "closed" and _key(c, stages) == "todo"]
    return pickup_held.of_the_cards(
        project, [c for c in queued if c.lstrip("#") not in waits] or queued)


def _what_waits_for_a_card(project) -> set[str]:
    """The queued cards that wait for another, as the poller last wrote them down."""
    from beeverforge.runtime import lanes

    held = lanes.recorded(str(getattr(project, "name", "") or ""), "depends")
    return {str(card).lstrip("#") for card, on in held.items() if on}


def _a_watch_runs(project, card: str) -> bool:
    """Whether a deploy watch of the card runs now: it says itself what it finds. An engine that
    could not be asked says no, and the stop is told."""
    from beeverforge.runtime.temporal.standing import from_a_thread

    async def asked() -> bool:
        from beeverforge.runtime.temporal.view import connect, list_watches

        # a watch asked for again carries the card and a word of its own (`-recheck-…`)
        return any(row["project"] == project.name
                   and str(row["issue"]).split("-recheck-")[0] == card
                   for row in await list_watches(await connect()))

    try:
        return from_a_thread(asked)
    except Exception as exc:  # noqa: BLE001 — said; the stop is told
        log.warning("BEEVERFORGE_TECHLEAD_WATCHES_UNREAD project=%s card=#%s (%s)",
                    getattr(project, "name", "?"), card, str(exc)[:160])
        return False


def _merged_since(project, ref: str) -> bool:
    """Whether the change of a card whose job ended has merged: the card's record first, which
    costs no request, else its pull request on the forge. A forge that could not be asked says no:
    the stop is then told as it was. Asked only of the cards `stops` would tell as ended."""
    from beeverforge.runtime import card_state

    try:
        if card_state.merged_by_its_record(str(getattr(project, "name", "") or ""), ref):
            return True
        found = card_state.pull_request_of(project, ref)
    except Exception as exc:  # noqa: BLE001 — said by name; the stop is told as ended
        log.warning("BEEVERFORGE_TECHLEAD_MERGE_UNREAD %s#%s (%s)",
                    getattr(project, "name", "?"), ref, str(exc)[:160])
        return False
    return bool(found) and found[0] == "merged"


def _a_person_was_asked(project, ref: str) -> bool:
    """Whether the tech lead asked a person something at this card's merge and waits for it. A
    record that could not be read says no: the stop is then told, as it was."""
    from beeverforge.product import action_sessions

    try:
        return action_sessions.asked_at_its_merge(project, ref)
    except Exception as exc:  # noqa: BLE001 — said by name; the stop is told
        log.warning("BEEVERFORGE_TECHLEAD_ASKED_UNREAD %s#%s (%s)", getattr(project, "name", "?"),
                    ref, str(exc)[:160])
        return False


def _the_floor(project) -> tuple[list[dict] | None, bool]:
    """`(this project's jobs, whether the installation has a free slot)` from ONE listing of the
    engine's jobs, and no card read one by one: what a look needs of a job is in its row. None for
    the jobs when the engine could not be asked."""
    from beeverforge.runtime import card_state
    from beeverforge.runtime.lanes import HELD, place_of
    from beeverforge.runtime.temporal import max_concurrent_jobs
    from beeverforge.runtime.temporal.standing import from_a_thread

    async def listed() -> list[dict]:
        from beeverforge.runtime.temporal.connection import namespace
        from beeverforge.runtime.temporal.view import connect, forget_jobs, list_jobs

        forget_jobs()       # a job that stopped a moment ago is what woke this look
        return await list_jobs(await connect(), namespace(), limit=50)

    try:
        rows = from_a_thread(listed)
        mine = card_state.read_now(
            project, [r for r in rows if r.get("project") == getattr(project, "name", "")])
    except Exception as exc:  # noqa: BLE001 — said, and nothing is concluded from it
        log.warning("BEEVERFORGE_TECHLEAD_FLOOR_UNREAD project=%s: %s",
                    getattr(project, "name", "?"), str(exc)[:200])
        return None, True
    # a job that waits for a person holds no place (ADR-0065)
    held = sum(1 for r in rows if r.get("status") == "running" and place_of(r) == HELD)
    return mine, held < max_concurrent_jobs()


def with_the_failure(stop: Wake, failure: str) -> Wake:
    """`stop` with what the failing step printed, around its errors, and no credential in it. What
    was left out is said where it was cut."""
    from beeverforge.adapters.forge.base import error_anchored_excerpt
    from beeverforge.runtime.failure_evidence import scrubbed

    text = error_anchored_excerpt(scrubbed(str(failure or "")).strip(), FAILURE_TOLD)
    if not text:
        return stop
    return Wake(key=stop.key, card=stop.card,
                text=f"{stop.text}\nWhat the failing step printed:\n{text}")


def _the_board(project):
    from beeverforge.product.module import ProductModule

    module = ProductModule(project, via="techlead")
    rows, error = module._read_board(whole=True)
    if error:
        log.warning("BEEVERFORGE_TECHLEAD_BOARD_UNREAD project=%s: %s",
                    getattr(project, "name", "?"), str(error)[:200])
        return None, None
    return rows or [], module._stages(rows or [])


def _hand_over(project, at_home: Path, stop: Wake, row: Mapping) -> bool:
    """A person is told, once: of a stop the session was told of as often as it is told of one and
    that is still there, or of one NOBODY COULD TELL it. With what it found and tried. Whether
    somebody was: False is tried again at the next look."""
    from beeverforge.roles import handed_over

    log.warning("BEEVERFORGE_TECHLEAD_WORN_OUT project=%s stop=%s told %d times, unanswered %d",
                getattr(project, "name", "?"), stop.key, int(row.get("times") or 0),
                int(row.get("missed") or 0))
    return bool(handed_over.to_people(
        project, stop, handed_over.what_it_tried(project, stop, row, at_home)))


# ── what is kept of it ───────────────────────────────


def _busy(at_home: Path) -> bool:
    """Whether a turn of this session is running, here or in another process."""
    if not at_home.exists():
        return False
    lock = places.lock_of(at_home / "turn.lock")
    if lock.held_here():
        return True
    try:
        lock.acquire(timeout=0)
    except Waited:
        return True
    lock.release()
    return False


def _read(at_home: Path) -> dict:
    try:
        kept = json.loads((at_home / "stops.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("BEEVERFORGE_TECHLEAD_STOPS_UNREAD %s (%s): every stop counts as new",
                    at_home.name, str(exc)[:160])
        return {}
    return kept if isinstance(kept, dict) else {}


def _write(at_home: Path, kept: Mapping) -> None:
    import os

    at_home.mkdir(parents=True, exist_ok=True)
    coming = at_home / "stops.json.next"
    coming.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")
    os.replace(coming, at_home / "stops.json")


def _row(at_home: Path, stop: Wake, change) -> None:
    kept = _read(at_home)
    told = dict(kept.get("told") or {})
    told[stop.key] = change(dict(told.get(stop.key) or {}))
    _write(at_home, {**kept, "told": told})


def _begin(at_home: Path, stop: Wake, *, again: bool) -> None:
    """Put down that it is being told, before it is: a turn that is cut, or never answered, was
    tried all the same, and a stop that cannot be told must not be tried for ever. The miss is
    taken back when the session answers or is at its limit (`_end`)."""
    def change(row: dict) -> dict:
        if not (again and row.get("open")):
            row["missed"] = int(row.get("missed") or 0) + 1
        now = datetime.now(UTC).isoformat()
        return {"first": now, **row, "open": True, "at": now, "until": ""}

    kept = _read(at_home)
    if stop.key in (cut := dict(kept.get("cut") or {})):
        row = {**cut.pop(stop.key), **(kept.get("told") or {}).get(stop.key, {})}
        if again:       # it goes on as the turn it was; any other telling is a new one
            kept["told"] = {**(kept.get("told") or {}), stop.key: row}
        _write(at_home, {**kept, "cut": cut})
    _row(at_home, stop, change)


def _end(at_home: Path, stop: Wake, before: int, said: str, *, acts=()) -> None:
    """What the turn came to. An answer is a telling (`_told`); a usage limit is nothing and the
    stop waits for the hour the harness gave; anything else stays a miss. The wait before it is
    told again runs from HERE, the end of the turn, never from its start."""
    pause = str(getattr(said, "pause", "") or "")
    if str(said).strip():
        return _told(at_home, stop, before, said=str(said), acts=acts)

    def change(row: dict) -> dict:
        now = datetime.now(UTC)
        row["open"], row["at"] = False, now.isoformat()
        if pause in ("rate_limit", "auth"):
            row["missed"] = max(0, int(row.get("missed") or 0) - 1)
            row["limited"] = int(row.get("limited") or 0) + 1
            row["until"] = limit_hour(str(getattr(said, "retry_at", "") or ""), now=now,
                                      limited=row["limited"]).isoformat()
        return row

    _row(at_home, stop, change)


#: The acts that put a stop to somebody: from there it is theirs, and is not told to it again.
_PUT_TO_SOMEBODY = frozenset({"ask_person", "report_outside", "pass_on_notice"})

#: How much of its last words on a stop is kept, for the person who hears after it.
SAID_KEPT = 4000


def _told(at_home: Path, stop: Wake, before: int, *, said: str = "", acts=None) -> None:
    """Put down that the session ANSWERED a telling of this stop: the count `wakes.given_up` reads,
    what it said last, whether it did anything at all (one that did not has nothing more to try),
    and whether it put the stop to somebody. `acts` None is a turn nobody says the acts of."""
    made = {str(act.act) for act in acts or () if act.written or act.unchanged}
    idle = acts is not None and not made
    # …THIS stop, and not another card's or another notice's that it met on the way
    its = {"", f"#{stop.card}" if stop.card else "", stop.key.removeprefix(NOTICE)}
    # (a second question at one merge hides the stop until it is answered: `asked`)
    put = not stop.key.endswith(ANSWERED) and any(
        act.written and act.act in _PUT_TO_SOMEBODY and str(act.on or "") in its
        for act in acts or ())

    def change(row: dict) -> dict:
        return {**row, "times": before + 1, "open": False, "until": "", "limited": 0,
                "missed": max(0, int(row.get("missed") or 0) - (1 if row.get("open") else 0)),
                "idle": int(row.get("idle") or 0) + (1 if idle else 0),
                "said": said[:SAID_KEPT],
                **({"theirs": True} if put else {}),
                "at": (now := datetime.now(UTC).isoformat()), "answered": now}

    _row(at_home, stop, change)
