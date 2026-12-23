"""The project's own events in the card record (#510).

A card's record says what happened to a card; it had nothing to say when the factory itself stood
still. Turning a project's pickup off or on, and a vendor quota pausing the poller and letting it
go, now leave rows under `record.PROJECT_PREFIX` in the same kind (`card_transition`):

    project#<seq:08d>    one event, with `event` and `by`

`by` is who or what did it: a person's id for `pickup_off` and `pickup_on`, and `quota` for a
vendor quota's `paused` and `resumed`. No title or free text is added: the facts carry only the
tracker kind the quota belonged to. Readers that do not know an event ignore it.

BEST EFFORT, AS THE CARD'S OWN RECORD IS: a store that cannot keep the row is named in the log and
never undoes the switch or the tick it describes.
"""

from __future__ import annotations

import logging

from beeverforge.lifecycle import record

log = logging.getLogger("beeverforge.lifecycle.project")

PICKUP_OFF = "pickup_off"
PICKUP_ON = "pickup_on"
PAUSED = "paused"
RESUMED = "resumed"
EVENTS = frozenset({PICKUP_OFF, PICKUP_ON, PAUSED, RESUMED})
QUOTA = "quota"


def _sink():
    try:
        return record.keyed_sink()
    except Exception as exc:  # noqa: BLE001 — a store that cannot be built keeps no row, and the
        # switch or the tick it would describe stands
        log.warning("BEEVERFORGE_PROJECT_RECORD_REFUSED — %s", exc)
        return None


def _remember(sink, project: str, event: str, *, by: str, facts: dict | None = None) -> bool:
    """Append `event` under the project's next sequence number; never loses a race silently."""
    for _ in range(3):
        try:
            events = record.read_events(sink, project)
        except Exception as exc:  # noqa: BLE001 — an unread record is not an empty one
            log.warning("BEEVERFORGE_PROJECT_EVENT_UNREAD project=%s — %s", project, exc)
            return False
        seq = (events[-1].seq + 1) if events else 1
        row = record.Row(card="", seq=seq, event_id=f"{event}-{project}-{seq}", event=event,
                         by=by, facts=dict(facts or {}))
        try:
            if record.write_event(sink, project, row):
                return True
        except Exception as exc:  # noqa: BLE001 — the switch or tick stands; the row is lost
            log.warning("BEEVERFORGE_PROJECT_EVENT_UNRECORDED project=%s event=%s — %s",
                        project, event, exc)
            return False
    log.warning("BEEVERFORGE_PROJECT_EVENT_RACED project=%s event=%s — the row was not written",
                project, event)
    return False


def remember(project: str, event: str, *, by: str, facts: dict | None = None) -> bool:
    """Record one project-level `event`, answered by `by`; False when the store could not."""
    if event not in EVENTS:
        raise ValueError(f"{event!r} is not a project event ({', '.join(sorted(EVENTS))})")
    sink = _sink()
    return False if sink is None else _remember(sink, str(project or ""), event, by=by,
                                                facts=facts)


def pickup(project: str, *, enabled: bool, by: str) -> bool:
    """Record a project's pickup switched off or on, once by the person who did it."""
    return remember(project, PICKUP_ON if enabled else PICKUP_OFF, by=str(by or ""))


def events(project: str) -> tuple[record.Row, ...]:
    """The project's recorded events, oldest first; empty when the store cannot keep them."""
    sink = _sink()
    if sink is None:
        return ()
    try:
        return record.read_events(sink, str(project or ""))
    except Exception as exc:  # noqa: BLE001 — unreadable is named, never an empty promise
        log.warning("BEEVERFORGE_PROJECT_EVENT_UNREAD project=%s — %s", project, exc)
        return ()


def _last_quota(rows, kind: str) -> record.Row | None:
    return next((row for row in reversed(rows)
                 if row.event in (PAUSED, RESUMED)
                 and str(row.facts.get("kind") or "") == kind), None)


def for_budgets(rows) -> None:
    """Record one `paused` and one `resumed` per vendor quota episode (#510).

    `rows` is `tracker_budgets`'s answer. A vendor whose budget is `low` pauses its projects once;
    while it stays low the next tick records nothing; when it is no longer low the end is recorded
    once. A budget that could not be read ends it too: the poller takes the project's cards then
    (it fails open), and the record says what the poller did. The next exhaustion is a new episode
    and records `paused` again."""
    sink = _sink()
    if sink is None:
        return
    cache: dict[str, tuple[record.Row, ...]] = {}
    for row in rows or []:
        kind = str(row.get("kind") or "")
        state = str(row.get("state") or "")
        for project in row.get("projects") or []:
            name = str(project or "")
            if not name:
                continue
            try:
                if name not in cache:
                    cache[name] = record.read_events(sink, name)
                last = _last_quota(cache[name], kind)
                paused = last is not None and last.event == PAUSED
            except Exception as exc:  # noqa: BLE001 — an unread record is not an empty one
                log.warning("BEEVERFORGE_PROJECT_EVENT_UNREAD project=%s — %s", name, exc)
                continue
            if state == "low" and not paused:
                if _remember(sink, name, PAUSED, by=QUOTA, facts={"kind": kind}):
                    cache.pop(name, None)
            elif state != "low" and paused:
                if _remember(sink, name, RESUMED, by=QUOTA, facts={"kind": kind}):
                    cache.pop(name, None)
