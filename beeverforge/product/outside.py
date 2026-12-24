"""What somebody OUTSIDE has to do before work goes on — the one blocker no fact holds, so the one
that is written (`product/blockers.py` derives every other).

SEEN ON A DEPLOYMENT: a delivery waited on an action in a pipeline the factory has no access to, and
nothing said who had to do it, since when, or what to send them. The card said "stopped".

ONE LOOP OF THE LEDGER (`ledger.OUTSIDE`) PER ACTION: what has to be done, where, who can do it, the
text ready to send them, and the card or the requirement it holds. Opened by the product owner role
on a person's word, by the Tech Lead when it finds that it has no access, or by a person. The same
action already waiting is not opened twice (`needed`).

A PERSON ENDS IT, because nobody here can see the other side: `done` closes it with who said so and
when, and the row that calls it looks at the held card again; `ask_again` gives it a new date and
the text to send again. Never closed by time, and never by silence.

EVERY ONE THAT WAITS RAISES WHEN IT COULD NOT BE READ OR WRITTEN: "nothing waits outside" is never
said over a ledger nobody could read, and a person is never told that something was recorded when it
was not.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from beeverforge.contracts.refs import canonical_ref, ref_label

log = logging.getLogger("beeverforge.product.outside")

#: The owner of these loops: nobody's agenda — the list shows them.
OWNER = "outside"
#: How one ends: somebody said that it was done.
DONE = "done"
#: How much of each field is kept.
KEPT = 600


class NotKept(RuntimeError):
    """The ledger did not take the row: nothing was recorded."""


@dataclass(frozen=True)
class Outside:
    """One action somebody outside has to do."""

    id: str
    what: str
    where: str = ""
    who: str = ""
    #: the text to send them, as its author wrote it ("" for the platform's own, `forward`)
    text: str = ""
    card: str = ""
    requirement: str = ""
    #: who wrote it down, and when
    by: str = ""
    since: str = ""
    #: when they were last asked, and how many times
    asked_at: str = ""
    asked: int = 1
    #: how it ended, when it did: who said it was done and when (`done`) — "" while it waits
    done_by: str = ""
    done_at: str = ""
    closed: bool = False
    #: the conversation that wrote it down: only that one is told of it, never another person
    conversation: str = ""

    def forward(self, project, *, language: str | None = None) -> str:
        """The text ready to send: its author's, or the one its fields make."""
        if self.text:
            return self.text
        from beeverforge.product.blockers import _words

        words = _words(language)["outside"]
        holds = (words["holds_card"].format(card=ref_label(self.card)) if self.card else
                 words["holds_requirement"].format(n=self.requirement) if self.requirement else "")
        return " ".join(x for x in (
            words["please"].format(project=getattr(project, "name", "") or "", what=self.what),
            words["where"].format(where=self.where) if self.where else "", holds,
            words["tell"]) if x)


def _cut(text: object) -> str:
    return " ".join(str(text or "").split())[:KEPT]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _of(loop) -> Outside:
    kept = loop.context or {}
    return Outside(id=loop.subject, since=loop.ts, asked_at=loop.chased_ts or loop.ts,
                   asked=int(kept.get("asked") or 1), closed=not loop.waiting,
                   **{f: str(kept.get(f) or "") for f in ("what", "where", "who", "text", "card",
                                                          "requirement", "by", "done_by",
                                                          "done_at", "conversation")})


def _waiting(name: str, rows=None) -> list:
    from beeverforge.memory import store
    from beeverforge.memory.ledger import OUTSIDE, waiting

    return waiting(store.read(name, strict=True) if rows is None else rows, kind=OUTSIDE,
                   owner=OWNER)


def _keep(name: str, row) -> None:
    from beeverforge.memory import store

    if store.write(name, [row]) < 1:
        raise NotKept(f"the ledger of {name} did not take what waits outside")


def waiting(project, rows=None) -> list[Outside]:
    """Every action somebody outside still has to do, oldest first. `rows`: the ledger as the
    caller already read it. RAISES when the ledger could not be read."""
    return sorted((_of(x) for x in _waiting(getattr(project, "name", "") or "", rows)),
                  key=lambda o: o.since)


def history(project, rows=None, *, card: str = "") -> list[Outside]:
    """Every action somebody outside had to do, WHETHER IT STILL WAITS OR WAS CLOSED, oldest first
    — each with when it was written and by whom and, when closed, when and by whom it was said to
    be done. `card` narrows it to the ones that hold that card. RAISES when the ledger could not be
    read.

    SEEN ON A DEPLOYMENT: a request was written down and, forty-five seconds later, closed as done
    from the list of what holds work. Asked where the card was, the product owner said it saw no
    sign that the request had been recorded: the list shows only what waits, and a closed one was
    nowhere the role could read."""
    from beeverforge.memory import store
    from beeverforge.memory.ledger import OUTSIDE, fold

    name = getattr(project, "name", "") or ""
    found = [x for x in fold(store.read(name, strict=True) if rows is None else rows)
             if x.kind == OUTSIDE and x.owner == OWNER]
    wanted = canonical_ref(card) if card else ""
    return sorted((o for o in map(_of, found) if not wanted or canonical_ref(o.card) == wanted),
                  key=lambda o: o.since)


def told(project, cards: Iterable[str], *, language: str | None = None, zone=None,
         rows=None) -> list[str]:
    """One sentence for each action written about any of `cards`, open or closed, in the order they
    were written: when it was recorded and by whom, and — for a closed one — when it was marked done
    and by whom. `[]` for none, and when the ledger could not be read (said in the log: the role
    is then told nothing, and never that nothing was recorded)."""
    try:
        found = [o for card in dict.fromkeys(canonical_ref(c) for c in cards or () if c)
                 for o in history(project, rows, card=card)]
    except Exception as exc:  # noqa: BLE001 — told nothing, and never "nothing was written"
        log.warning("BEEVERFORGE_OUTSIDE_HISTORY_UNREAD project=%s (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        return []
    return told_each(project, found, language=language, zone=zone)


def told_each(project, found: Iterable[Outside], *, language: str | None = None,
              zone=None) -> list[str]:
    """The sentence of each of `found`, oldest first (`told`)."""
    from beeverforge.product import clock
    from beeverforge.product.blockers import _words

    zone = zone or clock.zone_of(project)[0]
    words = _words(language or getattr(project, "language", None))["outside"]

    def at(ts: str) -> str:
        return clock.stamp(ts, zone) or str(ts or "")[:16]

    return [(words["history_done"] if o.closed else words["history_open"]).format(
        who=o.who or words["who"], what=o.what, card=ref_label(o.card) if o.card else "—",
        since=at(o.since), by=o.by or words["somebody"], done_at=at(o.done_at),
        done_by=o.done_by or words["somebody"])
        for o in sorted(found, key=lambda o: o.since)]


def needed(project, *, what: str, by: str, where: str = "", who: str = "", text: str = "",
           card: str = "", requirement: str = "", conversation: str = "") -> tuple[Outside, bool]:
    """Write down that somebody outside has to do `what` — `(it, whether it is new)`. The same
    action about the same card or requirement already waiting is answered as it stands. RAISES when
    the ledger could not be read or did not take it."""
    from beeverforge.memory.ledger import OUTSIDE, open_loop

    name = getattr(project, "name", "") or ""
    what, card = _cut(what), canonical_ref(card) if card else ""
    if not what:
        raise ValueError("what has to be done is missing")
    number = "".join(c for c in str(requirement or "") if c.isdigit()).lstrip("0")
    ident = hashlib.sha1("|".join(
        (what.casefold(), card, number)).encode()).hexdigest()[:10]
    there = next((x for x in _waiting(name) if x.subject == ident), None)
    if there is not None:
        return _of(there), False
    row = open_loop(OUTSIDE, ident, owner=OWNER, ts=_now(), context={
        "what": what, "where": _cut(where), "who": _cut(who), "text": _cut(text), "card": card,
        "requirement": number, "by": _cut(by), "asked": "1",
        "conversation": conversation})
    _keep(name, row)
    return _of(row), True


def done(project, ident: str, *, by: str) -> Outside | None:
    """Close the action `ident`, with who says it was done and when. None when nothing waits under
    that id. RAISES as `needed` does."""
    from beeverforge.memory.ledger import OUTSIDE, close_by_observation

    name, loop = _open(project, ident)
    if loop is None:
        return None
    loop = replace(loop, context={**loop.context, "done_by": _cut(by), "done_at": _now()})
    [row] = close_by_observation([loop], {(OUTSIDE, loop.subject, loop.about): DONE})
    _keep(name, row)
    return _of(row)


def ask_again(project, ident: str, *, by: str) -> Outside | None:
    """They are asked again: a new date on the same action, which goes on waiting. None when
    nothing waits under that id. RAISES as `needed` does."""
    from beeverforge.memory.ledger import CHASED

    name, loop = _open(project, ident)
    if loop is None:
        return None
    row = replace(loop, state=CHASED, chased_ts=_now(), context={
        **loop.context, "asked": str(_of(loop).asked + 1), "asked_by": _cut(by)})
    _keep(name, row)
    return _of(row)


def _open(project, ident: str) -> tuple[str, object | None]:
    name = getattr(project, "name", "") or ""
    wanted = str(ident or "").strip()
    return name, next((x for x in _waiting(name) if x.subject == wanted), None)


def written(project, found: Iterable[dict], *, by: str, language: str | None = None) -> list[str]:
    """Each action a role's reply names (`role.taken_outside`) written down, and the line that says
    so, with the text to send — or that it was not recorded. NEVER RAISES."""
    lines = []
    for fields in found:
        try:
            one, new = needed(project, by=by, **fields)
            line = said("new" if new else "there", one, project=project, language=language)
        except Exception as exc:  # noqa: BLE001 — said to the person, never left as recorded
            log.warning("BEEVERFORGE_OUTSIDE_UNRECORDED project=%s (%s)",
                        getattr(project, "name", "?"), str(exc)[:160])
            line = said("not_recorded", project=project, language=language)
        if line not in lines:
            lines.append(line)
    return lines


def said(key: str, one: Outside | None = None, *, project, language: str | None = None,
         card: str = "") -> str:
    """The sentence `key` about `one`, in the project's language unless another is named."""
    from beeverforge.product.blockers import _words

    language = language or getattr(project, "language", None)
    return _words(language)["outside"][key].format(
        what=one.what if one else "", who=(one.who if one else "") or _words(language)[
            "outside"]["who"], forward=one.forward(project, language=language) if one else "",
        card=f"#{str(card or (one.card if one else '')).lstrip('#')}")


__all__ = ["DONE", "NotKept", "Outside", "ask_again", "done", "history", "needed", "said",
           "told", "told_each", "waiting", "written"]


def is_theirs(one: Outside, *, person: str, conversation: str, admin: bool) -> bool:
    """Whether `person`, in `conversation`, hears what `one` asks of somebody outside: the one who
    asked for it, in their private conversations or in the very conversation it was written in; with
    no person on it, the product's admins."""
    from beeverforge.product.conversation import is_private

    if one.conversation and one.conversation == conversation:
        return True
    if one.by:
        return one.by == person and is_private(conversation)
    return admin
