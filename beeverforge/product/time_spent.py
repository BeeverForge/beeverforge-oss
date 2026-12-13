"""The time spent in the conversation with the product role (#1017).

THE QUESTION. Nobody could say how much time a product owner spends with the PO: the conversation
kept the time of each message and nothing else. The CTO asked to read "the time it takes the PO to
answer and the time it takes the person to analyse what I send it".

TWO DURATIONS, WRITTEN ON THE ROWS WHEN THE ROW IS WRITTEN (`memory/transcript.py`), so a figure is
never inferred afterwards from clocks that may have moved:

  * an ANSWER carries `took_s` - seconds from the person's message being received to the reply
    being written. A streamed or stopped turn is measured to the line written last.
  * a PERSON'S line carries `after_s` - seconds since the role's previous answer in the same
    conversation; `null` for the first message and when the line before it is a person's own.

A row written before this has neither KEY. Every figure here says UNKNOWN for it (`unknown`), never
zero: a zero would claim the PO answered instantly and the person replied at once.

THE PAUSE RULE. `BEEVERFORGE_CONVERSATION_PAUSE_MINUTES`, 30 unless the operator says otherwise. A
person's gap above it is a PAUSE: a person who went to lunch has not worked on the PO for an hour,
and neither capping the gap nor counting it would say what happened. It counts as nothing, the
message is counted as a message and as a pause, and the rule is stated in the output (`rule.says`).
The PO's answering time is always counted - it is the platform's time, not the person's choice.

WHERE A FIGURE BELONGS. To the UTC day, or the ISO week starting on Monday, in which the row was
written: an answer to the day it was written, so a question asked at 23:59 and answered at 00:00 is
the next day's answering time. The rule says so.

WHO IS WHOSE. A person's message is theirs. An answer is attributed to whoever's message it answers
(`in_reply_to`, the id the row carries), and, failing that, to the owner of a private conversation;
an answer nobody can be named for is counted under no person and said in `gaps`.
"""

from __future__ import annotations

import csv
import io
import logging
import os
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

log = logging.getLogger("beeverforge.product")

#: The one setting: how many minutes of a person's gap are still work. Read once per call, from the
#: environment; documented in `docs/configuration.md`.
PAUSE_ENV = "BEEVERFORGE_CONVERSATION_PAUSE_MINUTES"
DEFAULT_PAUSE_MINUTES = 30

#: The last value refused, so a misspelt setting is said once and not on every read. One string.
_REFUSED = ""

PERIODS = ("day", "week")
FORMATS = ("json", "csv")

COLUMNS = ("period", "period_start", "person", "display", "po_answering_s", "person_time_s",
           "answers", "messages", "paused")

ANNOUNCEMENT = "announcement"


def pause_minutes() -> int:
    """How many minutes of a person's gap are still counted as work - `DEFAULT_PAUSE_MINUTES`
    unless `BEEVERFORGE_CONVERSATION_PAUSE_MINUTES` is a positive whole number. Anything else is
    refused in the log, once per value, and read as the default: a typo must not turn the rule
    into one that counts nothing or everything."""
    global _REFUSED
    raw = (os.environ.get(PAUSE_ENV) or "").strip()
    if not raw:
        return DEFAULT_PAUSE_MINUTES
    try:
        minutes = int(raw)
    except ValueError:
        minutes = 0
    if minutes < 1:
        if raw != _REFUSED:
            _REFUSED = raw
            log.warning("%s=%r is not a positive whole number of minutes - a pause is longer than "
                        "%d minutes", PAUSE_ENV, raw, DEFAULT_PAUSE_MINUTES)
        return DEFAULT_PAUSE_MINUTES
    return minutes


# ── what a row says ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Line:
    """One counted line of a conversation: who it is, when, and the duration it carries.
    `seconds` is `None` for a line that is a measured "nothing to measure" (a first message) and
    `unknown` is True for one written before the durations existed."""

    when: datetime
    person: str
    seconds: float | None
    unknown: bool = False


def _when(row: dict) -> datetime | None:
    from beeverforge.memory.transcript import _said_at

    return _said_at(str(row.get("ts", "")))


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) \
        else None


def read(rows) -> tuple[list[Line], list[Line]]:
    """`(messages, answers)` of transcript rows - every row of one product or of one conversation.

    A MESSAGE is a person's line addressed to the role; an ANSWER is the role's line answering one
    (`in_reply_to`): the role's own announcements and withdrawn lines (no text) are neither. Several
    lines of the role answering ONE message - a stopped turn's two - are one answer, measured by
    the last. A row that does not parse as a moment is left out and said."""
    from beeverforge.memory.transcript import AFTER_MARK, TOOK_MARK
    from beeverforge.product.conversation import person_of

    ordered = sorted((r for r in rows if _when(r) is not None),
                     key=lambda r: (str(r.get("ts", "")), str(r.get("sk", ""))))
    owner: dict[tuple[str, str], str] = {}
    messages: list[Line] = []
    for row in ordered:
        extra = row.get("extra") or {}
        if str(row.get("role", "")) != "person" or not str(extra.get("text", "")).strip() \
                or extra.get("addressed", True) is False:
            continue
        who = str(extra.get("actor", "") or "")
        if extra.get("id"):
            owner[(str(row.get("ticket", "")), str(extra["id"]))] = who
        if AFTER_MARK not in extra:
            messages.append(Line(_when(row), who, None, unknown=True))
        else:
            messages.append(Line(_when(row), who, _number(extra[AFTER_MARK])))
    last: dict[tuple[str, str], dict] = {}
    for row in ordered:
        extra = row.get("extra") or {}
        if str(row.get("role", "")) != "agent" or not str(extra.get("text", "")).strip() \
                or not extra.get("in_reply_to") or extra.get("kind") == ANNOUNCEMENT:
            continue
        last[(str(row.get("ticket", "")), str(extra["in_reply_to"]))] = row
    answers: list[Line] = []
    for (ticket, answered), row in last.items():
        who = owner.get((ticket, answered)) or person_of(ticket)
        took = (row.get("extra") or {}).get(TOOK_MARK)
        answers.append(Line(_when(row), who, _number(took), unknown=TOOK_MARK not in
                            (row.get("extra") or {})))
    return messages, sorted(answers, key=lambda a: a.when)


# ── the window ──────────────────────────────────────────────────────────────────────────────────

def window(since: str = "", until: str = "") -> tuple[datetime | None, datetime | None]:
    """`(from, to)` of the dates asked for: `since` is included from its first moment; `until`, a
    date, includes its whole day, and a full moment is exclusive. A UTC date or moment. Raises
    `ValueError` naming what could not be read."""
    return _moment(since, end=False), _moment(until, end=True)


def _moment(text: str, *, end: bool) -> datetime | None:
    text = str(text or "").strip()
    if not text:
        return None
    try:
        if len(text) == 10:
            day = datetime.combine(date.fromisoformat(text), datetime.min.time(), tzinfo=UTC)
            return day + timedelta(days=1) if end else day
        when = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{text!r} is not a date (2026-12-14) or a moment "
                         f"(2026-12-14T09:30:00+00:00)") from None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def period_start(when: datetime, period: str) -> str:
    """The first day of the UTC day or ISO week (Monday) `when` is in, as `YYYY-MM-DD`."""
    day = when.astimezone(UTC).date()
    return (day - timedelta(days=day.weekday()) if period == "week" else day).isoformat()


# ── the report ──────────────────────────────────────────────────────────────────────────────────

def _blank() -> dict:
    return {"po_answering_s": 0.0, "person_time_s": 0.0, "answers": 0, "messages": 0, "paused": 0}


def _rounded(figures: dict) -> dict:
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in figures.items()}


def report(rows, *, period: str, pause_s: float, since: datetime | None = None,
           until: datetime | None = None, person: str = "", only: str | None = None,
           display=lambda who: who, language: str | None = None,
           minutes: int | None = None) -> dict:
    """The figures of `rows` per period and person: `{rule, rows, totals, unknown, gaps}`.

    `person` narrows to one person; `only` is who the READER may see when they are not an admin
    (`None`: everybody) - a person asking for somebody else's rows is shown none of them. Read-only,
    and every figure comes from what the rows say: a row without durations is `unknown`."""
    from beeverforge.product import voice

    minutes = pause_minutes() if minutes is None else minutes
    messages, answers = read(rows)
    wanted = {w for w in (person, only) if w}

    def visible(line: Line) -> bool:
        if since is not None and line.when < since:
            return False
        if until is not None and line.when >= until:
            return False
        return all(line.person == w for w in wanted)

    buckets: dict[tuple[str, str], dict] = {}
    unknown = {"answers": 0, "messages": 0}
    unattributed = 0
    for line in filter(visible, messages):
        if line.unknown:
            unknown["messages"] += 1
        elif line.seconds is not None:
            figures = buckets.setdefault((period_start(line.when, period), line.person), _blank())
            figures["messages"] += 1
            if line.seconds > pause_s:
                figures["paused"] += 1
            else:
                figures["person_time_s"] += line.seconds
    for line in filter(visible, answers):
        if line.unknown or line.seconds is None:
            unknown["answers"] += 1
            continue
        if not line.person:
            unattributed += 1
        figures = buckets.setdefault((period_start(line.when, period), line.person), _blank())
        figures["answers"] += 1
        figures["po_answering_s"] += line.seconds
    shown = [{"period_start": start, "person": who, "display": display(who) if who else "",
              **_rounded(figures)} for (start, who), figures in sorted(buckets.items())]
    totals = _blank()
    for row in buckets.values():
        for key in totals:
            totals[key] += row[key]
    return {"period": period,
            "rule": {"pause_minutes": minutes,
                     "says": voice.time_rule(minutes=minutes, language=language)},
            "rows": shown, "totals": _rounded(totals), "unknown": unknown,
            "gaps": {"unattributed_answers": unattributed}}


def conversation_figures(rows, *, pause_s: float, minutes: int | None = None) -> dict:
    """The header line of ONE conversation: how long the PO took to answer and how long the people
    in it took to reply, on average, over what was measured - `null` for an average with nothing
    behind it, never zero.

    `messages` are the person's lines that followed an answer of the role (each said how long
    after), `paused` those of them above the pause rule, which the average leaves out."""
    messages, answers = read(rows)
    taken = [a.seconds for a in answers if not a.unknown and a.seconds is not None]
    waits = [m.seconds for m in messages if not m.unknown and m.seconds is not None]
    counted = [w for w in waits if w <= pause_s]
    return {"po_answered_avg_s": round(sum(taken) / len(taken), 2) if taken else None,
            "person_replied_avg_s": round(sum(counted) / len(counted), 2) if counted else None,
            "answers": len(taken), "messages": len(waits), "paused": len(waits) - len(counted),
            "pause_minutes": pause_minutes() if minutes is None else minutes}


# ── the export ──────────────────────────────────────────────────────────────────────────────────

def _cell(value) -> str:
    """A cell a spreadsheet reads as what it is: a whole number without its `.0`, and a text that
    would run as a formula (`=`, `+`, `-`, `@`, and a leading tab, carriage return or line feed,
    which spreadsheets read as the start of one too) written with a quote before it."""
    if isinstance(value, float):
        return str(int(value)) if value == int(value) else repr(value)
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r", "\n") else text


def to_csv(figures: dict) -> str:
    """`report`'s rows as a UTF-8 CSV with a header, one row per period and person, in the order
    the report has them, a line feed after each line."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in figures["rows"]:
        writer.writerow([_cell(figures["period"] if c == "period" else row[c]) for c in COLUMNS])
    return out.getvalue()
