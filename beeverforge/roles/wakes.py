"""WHAT WAKES THE TECH LEAD: the stops, read off the floor, and which of them it is told (#1294).

A STOP IS NOT A QUESTION FOR A PERSON FIRST: the people who ask for things cannot mend it, and it
keeps waiting whoever asked and every card that depends on it. So each is told to the tech lead's
session, which finds the cause with its tools. Nothing here decides what to do about one.

WHAT IS A STOP, from what the floor already shows:

  a job that waits      parked, at its merge, or with checks that do not end
  a job that ended      not merged, its card still in a column where something works on it
  no job at all         a card in such a column, and nothing behind it
  a merged change       its job ended, its pull request merged since, and the hourly round that
                        finishes such a card has not (it has stood over an hour)
  nothing is built      cards wait in the queue, no job runs, no round has started one, and the
                        installation has a free slot

…and from what is read beside it (`what_stopped.py`): a deploy that went red after the merge, a main
line that is red, a notice a role raised.

IT IS TOLD BEFORE ANY PERSON, so a job says who has its stop (`lead`, `vocabulary.LEAD_HAS_IT`): one
the session gave up, or that is the people's to decide, is not told to it again.

WHAT IT COSTS IS BOUNDED HERE. A stop is told a few times and never for ever; a telling it answered
without doing anything counts for two; and a stop it never answered goes to a person after an hour.

PURE, so every case is a test: `stops` reads rows and answers wakes, `due` says which is told now.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from beeverforge.observability.limits import cut
from beeverforge.roles import pickup_held
from beeverforge.runtime.temporal.vocabulary import (
    LEAD_ASKED,
    LEAD_GAVE_UP,
    LEAD_THEIRS,
    WAITING,
    the_lead_has_it,
)

#: A change whose checks run is not a stop, until they have run this long.
CHECKS_LAST = timedelta(minutes=8)

#: A card whose job ended and whose change merged since is finished by the hourly round
#: (`settle_stranded`, `finish_merged`): it is a stop only once it has stood longer than that round.
THE_ROUND_FINISHES_IT = timedelta(hours=1, minutes=5)

#: Cards that wait while nothing is built are a stop after this long: a round starts one every few
#: minutes, and a card that is being read by the door before the lane shows no job yet.
IDLE_LASTS = timedelta(minutes=10)

#: A stop it was told of and that is still there is told again after this long: it may be acting,
#: or waiting for checks it started.
AGAIN = timedelta(minutes=12)

#: …and this many times in all, COUNTING ONLY THE TIMES THE SESSION ANSWERED. Past it, telling it
#: once more is not what is missing.
MOST = 4

#: …and for what takes hours to mend, whoever does it (a red deploy, a red main line: the repair is
#: a card of its own): told again after this long, and this many times in all.
AGAIN_SLOW = timedelta(hours=3)
MOST_SLOW = 2

#: A telling it answered without doing anything says that there is nothing it can do: it counts for
#: this many, so that a person hears after the second and not after the fourth.
NOTHING_DONE = 2

#: HOW LONG A STOP WAITS FOR A WORD OF THE SESSION before the person who was always told of it is
#: told: past it nobody knows that a session is there at all. Longer than one turn of it may take
#: (`techlead_session.SECONDS`), and the same hour for a job, a deploy and a notice.
NO_ANSWER = timedelta(hours=1)

#: …and how long a stop that NO TURN HAS OPENED waits for one before the road a dead session has
#: (a person is told, once). Longer than most turns that work, since the session can do it next; and
#: a turn never sits waiting (`stop_waiting`), so one this long is a session nobody hears.
NOT_READ = timedelta(minutes=25)

#: A card in a work column with no job is a stop once it has stood this long: a job that starts
#: moves the card first, and a person may be moving it.
NO_JOB_LASTS = timedelta(minutes=15)

#: A telling the session did not answer (it could not be built, the harness failed) is told again
#: after `AGAIN` and, `MOST` times in all, whoever runs the factory is told that nobody could be.
#: A usage limit is neither: it waits for its hour, and costs nothing of the count.
LIMIT_WAIT = timedelta(minutes=30)
LIMIT_WAIT_MAX = timedelta(hours=3)

#: Waits that are the factory's own and end by themselves.
_PASSES_BY_ITSELF = ("rate_limit", "self_healing")

#: What a job is when it ended well, or has not said yet; and what it is when it ended by a
#: decision that is nobody's stop: its parts were filed (`split`), another deployment holds the card
#: (`claimed_elsewhere`), a person (or the tech lead itself) set it aside (`skipped`).
_ENDED_WELL = ("merged", "done", "delivered", "split", "claimed_elsewhere", "skipped", None, "")


@dataclass(frozen=True)
class Wake:
    """One stop: the same key for as long as it is the same stop, and what is said about it."""

    key: str
    text: str
    card: str = ""
    #: the run of the project's pipeline it is about, whose failing stage and lines are told with it
    run: str = ""
    #: how soon it is told again, and how often in all
    again: timedelta = AGAIN
    most: int = MOST
    #: it stands, and something acts on it now: it is kept, and not told
    hold: bool = False
    #: it may be as it should be: no person is told when the session finds nothing to do about it
    quiet: bool = False
    #: what holds the pickup and what ends it, as a person reads it: the session is not told of such
    #: a stop (it has nothing to do), so a person must not read that it "could not run"
    held: str = ""


#: What a stop's key begins with, by what it is.
JOB, DEPLOY, MAIN, NOTICE = "stop:", "deploy:", "main:", "notice:"
#: …and an operator's answer to a notice the session raised
ANSWER = "answer:"
#: What the key of a merge ends with once the person it asked a question answered it
ANSWERED = "+answered"
#: …and the project's setup failing on its main line
SETUP = "setup:"
#: …and the checks of a change, which run for longer than `CHECKS_LAST`
CHECKS = "checks:"


def about_of(key: str) -> str:
    """Which stop of its card a job's wake is about, as the job itself names it (its moment): "" for
    the wake of anything that is no job's stop."""
    return (key.split(":", 2)[2].removesuffix(ANSWERED)
            if key.startswith(JOB) and key.count(":") > 1 else "")


def stops(jobs: Iterable[Mapping], cards: Iterable, *, now: datetime, seen: Mapping[str, str],
          stages: dict[str, str] | None = None, room: bool = True, board: bool = True,
          merged: Callable[[str], bool] | None = None,
          asked: Callable[[str], bool] | None = None,
          shared: bool = False, waits: Collection[str] = (), pickup=None
          ) -> tuple[list[Wake], dict[str, str]]:
    """The stops on one project's floor: `(wakes, first seen)`. `jobs` are the floor's rows and
    `cards` the board's."""
    jobs, cards = list(jobs), list(cards)
    held: dict[str, str] = {}

    def lasted(key: str, how_long: timedelta) -> bool:
        first = seen.get(key) or now.isoformat()
        held[key] = first
        return now - datetime.fromisoformat(first) >= how_long

    opened = {str(c.number): c for c in cards if str(getattr(c, "state", "") or "") != "closed"}
    live = [job for job in jobs if job.get("status") == "running"]
    # HOLDS A PLACE (ADR-0065): a job parked for a person does not, so it must not keep the idle
    # stop (below) from seeing that nothing is being built, though it is still told its own stop
    holds_place = [job for job in live if job.get("place") != WAITING]
    listed = {str(job.get("issue")) for job in jobs}
    wakes: list[Wake] = []
    for job in live:
        wake = _waiting(job, lasted)
        if wake is not None and not (asked is not None and _at_a_merge(job) and asked(wake.card)):
            wakes.append(wake)
    working = {str(job.get("issue")) for job in live}
    # A CARD STARTED AGAIN AND FAILED AGAIN HAS TWO ENDED ROWS ON THE FLOOR (`view.list_jobs` lists
    # every run), and one stop: it is keyed by its card and its newest run, so three failed runs
    # are told at most `MOST` times, not three times as many.
    newest: dict[str, Mapping] = {}
    for job in jobs if board else ():
        card = opened.get(str(job.get("issue")))
        if (job.get("status") == "running" or job.get("state") in _ENDED_WELL
                or card is None or str(card.number) in working or not _in_work(card, stages)):
            continue
        held_one = newest.get(str(job.get("issue")))
        if held_one is None or str(job.get("close_time") or "") > str(
                held_one.get("close_time") or ""):
            newest[str(job.get("issue"))] = job
    for issue, job in newest.items():
        card = opened[issue]
        if merged is not None and merged(issue):
            if lasted(f"merged:{issue}", THE_ROUND_FINISHES_IT):
                wakes.append(Wake(
                    key=f"merged:{issue}:{job.get('close_time') or job.get('state')}", card=issue,
                    text=(f"The change of card #{issue} “{job.get('title') or card.title}” is "
                          f"merged, no job holds the card, and it still stands in “{card.column}”: "
                          f"the hourly round that finishes such a card did not. Find out why, and "
                          f"`finish` it.{_noted(job)}")))
            continue
        wakes.append(Wake(
            key=f"ended:{issue}:{job.get('close_time') or job.get('state')}", card=issue,
            text=(f"The job on card #{issue} “{job.get('title') or card.title}” ended "
                  f"as “{job.get('state')}” without delivering it, and the card is still in "
                  f"“{card.column}”.{_noted(job)}")))
    for ref, card in opened.items() if board and not shared else ():
        # NO JOB AT ALL, not even one that ended: the engine forgot it, or somebody moved the card
        if ref in listed or not _in_work(card, stages):
            continue
        if lasted(f"nojob:{ref}", NO_JOB_LASTS) and not (merged is not None and merged(ref)):
            wakes.append(Wake(
                key=f"nojob:{ref}", card=ref,
                text=(f"Card #{ref} “{card.title}” stands in “{card.column}” and no job is behind "
                      f"it, running or ended: nothing will move it. Find out what became of it: "
                      f"its change may be open, or merged. `start` it again, `finish` it if it is "
                      f"merged, or `put_aside`.")))
    queued = [c for c in opened.values() if _key(c, stages) == "todo"]
    if board and queued and not holds_place and room and lasted("idle", IDLE_LASTS):
        minutes = int((now - datetime.fromisoformat(held["idle"])).total_seconds() // 60)
        explained = all(str(c.number).lstrip("#") in waits for c in queued)
        pickup = pickup() if callable(pickup) else pickup
        theirs = pickup is not None and pickup.by_a_person
        wakes.append(Wake(
            quiet=explained, most=0 if theirs else 1 if explained else MOST,
            # KEYED BY THE CARD AT THE HEAD OF THE QUEUE, not by the moment the wait was first seen:
            # any job that ran in between forgot the moment, and a queue that waits again after
            # every job was a new stop each time, up to `MOST` turns each. The same card at the
            # head is the same stop; the next one at the head is another.
            key=f"idle:{queued[0].number}",
            held=(f"{pickup.cause}." + (f" It ends with {pickup.command}." if pickup.command
                                        else "")) if theirs else "",
            text=(f"Nothing has been built for {minutes} minutes, and {len(queued)} card(s) wait "
                  f"in the queue, first #{queued[0].number} “{queued[0].title}”. Find out why none "
                  f"starts: a card that waits for another, a main line that is broken, a card the "
                  f"door turned away."
                  + (" Each of them waits for another card, as it is written on it: see that what "
                     "they wait for is moving." if explained else "")
                  + (f" {pickup_held.said(pickup)}" if pickup is not None else ""))))
    return wakes, held


def _at_a_merge(job: Mapping) -> bool:
    action = job.get("action")
    return isinstance(action, Mapping) and action.get("kind") == "merge_wait"


def _waiting(job: Mapping, lasted) -> Wake | None:
    """The stop a live job is in, or None when it is working."""
    action = job.get("action") if isinstance(job.get("action"), Mapping) else {}
    kind = str(action.get("kind") or "")
    if not action or kind in _PASSES_BY_ITSELF or action.get("waits_for_main"):
        return None         # the main line's own wait passes by itself (`what_stopped.red_main`)
    if action.get("working"):
        return None         # a builder is mending the change: the checks it waits for are its own
    if action.get("lead") in (LEAD_THEIRS, LEAD_GAVE_UP):
        return None         # a person's: the project's own rule says so, or it gave the stop up
    card = str(job.get("issue"))
    # ITS OWN FROM WHEN THE JOB SAYS IT ACTS: before that the checks of the change still run
    its_own = the_lead_has_it(action) and bool(action.get("acting"))
    asked = bool(action.get("needs_person") or action.get("decision") or job.get("attention")
                 or its_own)
    if kind == "merge_wait" and not asked:
        change = action.get("pr_url") or action.get("pr") or ""
        if not lasted(f"{CHECKS}{card}:{change}", CHECKS_LAST):
            return None
        what = (f"The checks of card #{card} “{job.get('title') or ''}” have not ended after "
                f"{int(CHECKS_LAST.total_seconds() // 60)} minutes. The card keeps its "
                f"place in the lane until they do, for an hour at most.")
        return Wake(key=f"{CHECKS}{card}:{change}", card=card, text=what)
    # THE ENTRY OF THE STOP FIRST, WHOLE, beside what was written about it: its code with who acts
    # and how the job goes on, its cause as data, and what was tried (`contracts/stop.py`)
    entry = action.get("stop")
    facts = {name: value for name, value in action.items()
             if value not in (None, "", [], {}, False)
             and name not in ("failure", "parked_at", "acting", "lead", "stop")}
    # …and a merge it asked a person about, told again once they answered, is named by the moment
    # the job knows it by: else its words on it, and its giving it up, reach nobody
    since = action["acting"].get("since") if its_own else ""
    if action.get("lead") == LEAD_ASKED and action.get("lead_since"):
        since = f"{action['lead_since']}{ANSWERED}"
    said = ("No person was told: it is yours first, and one is told if you cannot settle it.\n"
            if its_own else "")
    if kind == "merge_wait":
        said += the_hold_of(job)
    return Wake(
        key=f"{JOB}{card}:{action.get('parked_at') or since or kind or job.get('state')}",
        card=card, text=(f"Card #{card} “{job.get('title') or ''}” is stopped{_its_place(job)}.\n"
                         f"{said}"
                         + (f"The stop, as the factory records it: "
                            f"{json.dumps(entry, ensure_ascii=False, default=str)}\n" if entry
                            else "")
                         + "What the factory wrote about it: "
                         f"{cut(json.dumps(facts, ensure_ascii=False, default=str), 3000)}"))


#: WHAT REMOVES EACH HOLD of a merge (`review/holds.py::KINDS`), as acts of the Tech Lead. A hold
#: of none of these is the person's rule for its people, and only they remove it.
_GIVE_BACK = "give_back"
_VERIFY = "verify"
REMOVED_BY: dict[str, str] = {
    "loosened": _GIVE_BACK, "suppression": _GIVE_BACK, "tests": _GIVE_BACK,
    "not-met": _VERIFY, "not-proven": _VERIFY, "not-verified": _VERIFY, "rejected": _VERIFY,
    "checks": _VERIFY, "diff": _VERIFY,
}
_WAYS_OUT = {
    _GIVE_BACK: ("the check somebody loosened is given back (`give_back`, saying which)",
                 "`give_back`"),
    _VERIFY: ("the criterion is verified by a check the project really runs: `give_back` for the "
              "check that executes it, saying which criterion, ONLY where a gate the project "
              "already has can run that check; where none can, `ask_person`", "`give_back`"),
}


def the_hold_of(job: Mapping) -> str:
    """What holds a merge for a person and what removes it, from the job's own reading (its
    verdict's `held_by`); "" when the row names none."""
    from beeverforge.review import holds

    verdict = job.get("verdict") if isinstance(job.get("verdict"), Mapping) else {}
    held = verdict.get("held_by") if isinstance(verdict, Mapping) else None
    if not isinstance(held, Mapping) or not held.get("kind"):
        return ""
    kind = str(held["kind"])
    removes, acts = _WAYS_OUT.get(REMOVED_BY.get(kind, ""), (
        "the person decides: it is theirs, and no change of the code removes it", ""))
    return (f"What holds the merge: `{kind}`, {holds.said(dict(held)) or kind}.\n"
            f"What removes it: {removes}. "
            f"Ways out: {acts + ', or ' if acts else ''}`ask_person`. A pass that adds no check "
            f"or proof brings the same stop back, so polishing the change does not end it, and "
            f"`put_aside` is refused here until the person was asked or the hold is gone.\n")


def _its_place(job: Mapping) -> str:
    """What the stop costs the cards behind it (ADR-0065), as the job says it: a place only where it
    still has one, which the lane counts for a job that does not say."""
    if job.get("place") == WAITING:
        return (". It holds no place: the cards that do not depend on it go on, and the ones that "
                "depend on it wait")
    return " and still keeps its place in the project's lane"


def _noted(job: Mapping) -> str:
    note = " ".join(str(job.get("note") or "").split())
    return f"\nWhat the factory wrote about it: {cut(note, 1500)}" if note else ""


def _key(card, stages: dict[str, str] | None) -> str:
    """The column a card stands in, by the key the platform knows it by."""
    from beeverforge.product.triage import stage_of

    return str(stage_of(getattr(card, "column", "") or "", stages) or "")


def _in_work(card, stages: dict[str, str] | None) -> bool:
    from beeverforge.adapters.board.columns import WORK_KEYS

    return _key(card, stages) in WORK_KEYS


def limit_hour(retry_at: str, *, now: datetime, limited: int) -> datetime:
    """When a stop met at a usage limit is told again: the hour the harness gave when it is a
    moment (`2026-12-18T22:30:00Z`), else a wait that grows with each refusal, as a parked job's
    own does (the harness's other spellings are telemetry, and an early guess burns the very
    window being waited for)."""
    try:
        at = datetime.fromisoformat(str(retry_at).replace("Z", "+00:00"))
        if at.tzinfo is not None and at > now:
            return at
    except ValueError:
        pass
    return now + min(LIMIT_WAIT * max(1, limited), LIMIT_WAIT_MAX)


def _too_soon(row: Mapping, now: datetime, again: timedelta) -> bool:
    """Whether a stop is still inside the wait that follows its last telling: the limit's hour, or
    `again` from when the turn ENDED (a turn may take forty minutes, and it is not told again the
    minute it finished). A telling nobody answered is told again as soon as any."""
    if row.get("until"):
        return now < datetime.fromisoformat(str(row["until"]))
    again = again if int(row.get("times") or 0) else AGAIN
    return bool(row.get("at")) and now - datetime.fromisoformat(str(row["at"])) < again


def given_up(row: Mapping, most: int = MOST) -> bool:
    """Whether a stop's tellings are over: `most` answered, one it answered without doing anything
    counting for `NOTHING_DONE`, or `MOST` that nobody answered."""
    told = int(row.get("times") or 0) + int(row.get("idle") or 0) * (NOTHING_DONE - 1)
    return told >= most or int(row.get("missed") or 0) >= MOST


def unheard(row: Mapping, first: str, now: datetime, again: timedelta = AGAIN) -> bool:
    """Whether the session said nothing of a stop for `NO_ANSWER`, counted from when it was `first`
    seen, or, once it answered, from when it was to be told `again`; with none under way."""
    if row.get("open") and now - datetime.fromisoformat(str(row["at"])) < NO_ANSWER:
        return False
    if int(row.get("times") or 0):
        answered = str(row.get("answered") or "")
        return bool(answered) and now - datetime.fromisoformat(answered) >= again + NO_ANSWER
    if not first:
        return False
    # A STOP NOBODY HAS OPENED, behind a long turn or a dead session, waits no longer than this
    return now - datetime.fromisoformat(first) >= (NO_ANSWER if row.get("open") else NOT_READ)


def gravity(wake: Wake) -> int:
    """How grave a stop is, the gravest first: a job that stopped, a red deploy or main line, before
    what ended that a turn waited for, before a notice. The oldest is not the gravest."""
    key = wake.key
    if key.startswith((JOB, DEPLOY, MAIN, SETUP)):
        return 0
    return 2 if key.startswith(NOTICE) else 1


def due(wakes: Iterable[Wake], told: Mapping[str, Mapping], *, now: datetime
        ) -> tuple[Wake, int] | None:
    """The stop to tell now, and how many times it was told before (answered). The one told the
    fewest times first, so a stop that will not go does not keep the others waiting; None when
    none is due."""
    waiting = []
    for order, wake in enumerate(wakes):
        row = told.get(wake.key) or {}
        if (wake.hold or row.get("theirs") or given_up(row, wake.most)
                or _too_soon(row, now, wake.again)):
            continue
        waiting.append((gravity(wake), int(row.get("times") or 0) + int(row.get("missed") or 0),
                        order, wake))
    if not waiting:
        return None
    *_, wake = min(waiting, key=lambda one: one[:3])
    return wake, int((told.get(wake.key) or {}).get("times") or 0)


def worn_out(wakes: Iterable[Wake], told: Mapping[str, Mapping]) -> list[Wake]:
    """The stops whose tellings are over and that are still there: a person is told, once each
    (`told[key]["given_up"]` says it was), and not of one the session itself put to somebody."""
    return [wake for wake in wakes if given_up(told.get(wake.key) or {}, wake.most)
            and not (told.get(wake.key) or {}).get("given_up")
            and not (told.get(wake.key) or {}).get("theirs")]
