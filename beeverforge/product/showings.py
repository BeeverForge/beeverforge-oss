"""WHAT BECAME OF THE LAST SHOWING OF EACH PROPOSAL, and which ones stop waiting (#1276, ADR-0061).

A showing waits two hours for its yes (`staging.PROPOSAL_TTL_SECONDS`), and its end was found only
by whoever wrote next: a person who meant to answer after lunch learned from their own late "yes"
that it answered nothing. The text is never lost, it is a row of the product's shelf (`desk.Shelf`);
what was missing is somebody saying so in time, with how to see it again.

AND ON A PROJECT THE CLASSIC ROLE ANSWERS, THE SAME (#1270): the text it staged for a yes, and the
question a card is held on, wait two hours in the same record, and are told by the same round. What
brings one back is there the person's own words (`staging.brings_back`, `staging.goes_on`).

READ FROM THE RECORD EVERY PROCESS WRITES (`memory/messages.py`), so a restart changes nothing. It
is said by the hourly round that tells the other things nobody asked for
(`activities.techlead_watch`), through the door they all go through (`events.showing_ends`).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from beeverforge.roles.door_says import say

log = logging.getLogger("beeverforge.product.showings")

#: How long before its end a showing is told: more than the hour between two rounds, so that one of
#: them always falls before it…
SOON = timedelta(minutes=70)
#: …and how long after, when none ran in time: past a day it is no news to anybody.
LATE = timedelta(days=1)

#: How a showing ended, as the record says it (beside `staging.EXPIRED`): a no; the late yes that
#: was told it expired; and, of this module's own, something else shown in its place.
REFUSED, TOLD, REPLACED = "reject", "told", "replaced"


@dataclass
class Showing:
    """One thing put in front of one person: where, since when, and how it ended, "" while it waits.
    A session's is a proposal, by its `number` on the product's shelf; the classic role's is a text
    or a card's question, by its `title` and the key it waits under."""

    conversation: str
    number: int
    at: datetime
    token: str
    ended: str = ""
    title: str = ""
    question: bool = False

    @property
    def known_by(self) -> int | str:
        return self.number or self.token.partition("|")[0]

    @property
    def ends(self) -> datetime:
        from beeverforge.product.staging import PROPOSAL_TTL_SECONDS

        return self.at + timedelta(seconds=PROPOSAL_TTL_SECONDS)


def _the_last_of_each(project) -> list[Showing]:
    """The last showing of each proposal in each conversation, oldest first. RAISES when the record
    cannot be read."""
    from beeverforge.memory import messages
    from beeverforge.product.staging import EXPIRY_NOTICE, LAPSED_TOKEN

    last: dict[tuple[str, int | str], Showing] = {}
    under: dict[str, list[Showing]] = {}        # …what was last shown under each person's key
    for row in messages.read(project.name):
        key = row.token.removeprefix(EXPIRY_NOTICE).removeprefix(LAPSED_TOKEN).partition("|")[0]
        here = under.get(key, [])
        question = _is_question(row)
        if question and row.answer:
            for one in here:
                one.ended = row.answer
            continue
        if question or row.kind == messages.ASKED:
            for one in here:
                one.ended = one.ended if one.ended == REFUSED else REPLACED
            under[key] = _asked_by(row) if question else _shown_by(row)
            for one in under[key]:
                last.pop((one.conversation, one.known_by), None)
                last[one.conversation, one.known_by] = one
        for one in here:
            if (row.kind == messages.ANSWERED and row.token == one.token
                    or row.kind == messages.HELD and row.answer == TOLD):
                one.ended = row.answer
    return list(last.values())


def _is_question(row) -> bool:
    from beeverforge.product.waiting import QUESTION_TOKEN

    return row.token.startswith(QUESTION_TOKEN)


def _asked_by(row) -> list[Showing]:
    """The card's question the hold `row` keeps."""
    try:
        held = json.loads(row.payload or "{}")
        return [Showing(row.channel, 0, datetime.fromtimestamp(float(held["at"]), UTC), row.token,
                        title=str(held["draft"]["title"]), question=True)]
    except (ValueError, TypeError, KeyError):
        return []


def _shown_by(row) -> list[Showing]:
    """The proposals the ask `row` put in front of somebody: one act, or several under one yes, of a
    session's; or the one text the classic role staged."""
    from beeverforge.product import staging
    from beeverforge.roles import door

    text = staging._thaw(row.payload) if row.payload else None
    if staging._has_a_text(text) and text.get("staged_at"):
        return [Showing(row.channel, 0, datetime.fromtimestamp(float(text["staged_at"]), UTC),
                        row.token, title=staging.title_of(text))]
    try:
        entry = json.loads(row.payload or "{}")
        return [Showing(row.channel, int(part["proposal"]),
                        datetime.fromtimestamp(float(entry["staged_at"]), UTC), row.token)
                for part in door.acts_of(entry) if part.get("act") == "proposal"]
    except (ValueError, TypeError, KeyError, AttributeError):
        return []       # …another asker's payload, in another shape: no proposal of a session's


def refused(project) -> set[int]:
    """The proposals whose last showing was answered no."""
    return {one.number for one in _the_last_of_each(project)
            if one.number and one.ended == REFUSED}


#: The hold that says when this round first ran on a project: what ended before is not told.
BEGAN = "showings-began"


def began(project, *, at: datetime | None = None) -> datetime:
    """When the round first looked at this project, written the first time it asks (or at `at`).
    A showing that ended before it began is nobody's news: the round that began with a version does
    not tell, all at once, what stopped waiting before it. RAISES when the record cannot be read."""
    from beeverforge.memory import messages

    for row, _closed in messages.held(project.name):
        if row.token == BEGAN:
            return datetime.fromisoformat(row.ts)
    at = at or datetime.now(UTC)
    messages.hold(project.name, "", token=BEGAN, now=at.isoformat())
    return at


def ending(project, *, now: datetime | None = None) -> list[tuple[Showing, str]]:
    """The showings that stop waiting within `SOON`, or stopped and nobody heard it, each with the
    title of its proposal: whoever tells them keeps to the ones of the role that answers
    (`Showing.number`). None that was answered, replaced, shown again since or agreed to by
    another road, and none of a conversation that was forgotten."""
    from beeverforge.product.staging import EXPIRED
    from beeverforge.roles import places
    from beeverforge.roles.desk import Shelf

    now = now or datetime.now(UTC)
    kept = Shelf(places.shelf(project)).proposals()
    first = began(project)
    return [(one, one.title or str(kept[one.number].get("title") or ""))
            for one in _the_last_of_each(project)
            if one.ended in ("", EXPIRED) and one.ends - SOON <= now <= one.ends + LATE
            and one.ends >= first
            and (one.title or one.number in kept and not kept[one.number].get("requirement"))]


def said_it(project, one: Showing) -> None:
    """The round said that `one` ended: the next message of the person does not say it again. Only
    what the classic role staged (a text, a card's question) has a line of its own to say it."""
    if one.number:
        return
    from beeverforge.product import cards, staging
    from beeverforge.product.waiting import QUESTION_TOKEN

    try:
        if one.question:
            key = one.token.removeprefix(QUESTION_TOKEN)
            cards.held_question(key, project=project)     # finds it ended, and closes it
            if cards.ended_question(key, project=project) is not None:
                cards.tell_ended(key, project=project)
        elif staging.pending_for(key := one.token.partition("|")[0], project=project) is None:
            staging.mention_lapsed(key, project=project)
    except Exception:  # noqa: BLE001 — the line is said twice, which is all that is lost
        log.warning("could not mark what the round said as said", exc_info=True)


def told(project, one: Showing, title: str, language, *, now: datetime | None = None) -> str:
    """What the person reads of a showing that ends, with the hour in the product's own time. IT
    ASKS NOTHING, not even with a question mark of the title's: a yes written after it is still the
    yes to what they were shown (`last_asked.asks_nothing`)."""
    from beeverforge.product import clock

    now = now or datetime.now(UTC)
    zone, name = clock.zone_of(project)
    ends = one.ends.astimezone(zone)
    until = f"{ends:%H:%M}" if ends.date() == now.astimezone(zone).date() else (
        f"{ends:%Y-%m-%d %H:%M}")
    title, until = " ".join(title.replace("?", "").split()), until + (
        " UTC" if name == "UTC" else "")
    if one.number:
        return say("showing.ended" if now >= one.ends else "showing.ends", language, title=title,
                   until=until)
    from beeverforge.product.voice import stops_waiting

    return stops_waiting(title=title, until=until, over=now >= one.ends, question=one.question,
                         language=language)
