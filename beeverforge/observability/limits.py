"""A LIMIT THAT IS REACHED IS SAID: to whoever judges with what is left, in the log, and in a count
the health answer reads.

The factory holds its work inside numbers: how much of a document a review is shown, how many
steps a plan may have, how long a reviewer may take. A number that cut something used to say so in
one log line or nowhere, so whoever judged with the rest judged as if it were everything, and the
operators learned of it from the wrong decision that followed.

ONE FUNCTION FOR EVERY LIMIT: `reached` logs it, counts it for its project and day, and answers
the words "X of Y … were left out" for the text it was cut from; `cut` is the same for a text,
with the words where it ends. The counts are one small file a project, in the directory the halves
of a deployment share (`project.limits` in `GET /api/v1/health` reads it): numbers and the limit's
name only, never what was cut. IT NEVER BREAKS THE WORK IT SAYS SOMETHING ABOUT: a count that
could not be written is a line in the log, once per project."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.limits")

REACHED = "BEEVERFORGE_LIMIT_REACHED"
UNCOUNTED = "BEEVERFORGE_LIMIT_NOT_COUNTED"

#: THE LIMITS WHOSE REACH HELD, STOPPED OR LOST SOMETHING: the ones the health answer warns for. The
#: others told whoever read what was left that there was more, which is what they are for, and are
#: only counted: a check that warns every day is one nobody reads. A document shown in part is one
#: of those, until a criterion needs the rest of it and is held: `review.criterion`.
PRESSING = frozenset({"board", "review.criterion", "review.time", "card.criteria",
                      "operators.notices", "rehearsal.time", "rehearsal.turns",
                      "conversation.turn"})

#: How many days of counts a project's file keeps: a week is what a person compares a day with.
DAYS_KEPT = 7
#: How long a count waits for another process's before it is given up: the work is waiting.
WAIT_SECONDS = 1.0

#: The projects whose uncounted limit the log has named, until a count is written again.
_TOLD: BoundedDict[str, bool] = BoundedDict(512)
#: The value of each variable the log has already refused.
_TOLD_SETTING: BoundedDict[str, str] = BoundedDict(64)


def setting(variable: str, default: int) -> int:
    """The bound an operator sets with `variable`: a positive whole number, or `default` when it is
    unset or anything else — and anything else is said in the log, once for each value."""
    given = (os.environ.get(variable) or "").strip()
    if not given:
        return default
    try:
        wanted = int(given)
    except ValueError:
        wanted = 0
    if wanted > 0:
        return wanted
    if _TOLD_SETTING.get(variable) != given:
        _TOLD_SETTING[variable] = given
        log.warning("%s=%r is not a positive whole number — %d is used", variable, given[:80],
                    default)
    return default


#: How much of a red build's log whoever repairs it is handed: the lines around each error first
#: (`adapters/forge/base.py::error_anchored_excerpt`), then its end. `BEEVERFORGE_CI_LOG_MAX` sets
#: it, never past what a box's environment takes as one value.
CI_LOG_MAX = 20_000
_CI_LOG_CEILING = 100_000


def ci_log_max() -> int:
    return min(setting("BEEVERFORGE_CI_LOG_MAX", CI_LOG_MAX), _CI_LOG_CEILING)


def left_out(shown: int, of: int | None, what: str = "characters") -> str:
    """The words for whoever judges with what is left: `of` None when nobody knows how many."""
    if of is None:
        return f"only the first {shown} {what} are here and there are more"
    return f"{max(0, of - shown)} of {of} {what} were left out"


def reached(limit: str, project: str, *, shown: int, of: int | None = None,
            what: str = "characters", said: str = "", now: datetime | None = None) -> str:
    """`limit` was reached for `project`: `shown` of `of` `what` were kept. Logged and counted;
    answers `left_out`, the words to hand on with what is left — or `said`, for a limit that stops
    something and cuts nothing. NEVER RAISES."""
    said = said or left_out(shown, of, what)
    log.warning("%s limit=%s project=%s shown=%d of=%s — %s", REACHED, limit, project or "-",
                shown, "?" if of is None else of, said)
    _count(limit, project, now or datetime.now(UTC))
    return said


def cut(text: str, at_most: int, *, limit: str = "", project: str = "", end: bool = False) -> str:
    """`text`, or `at_most` characters of it and, where it was cut, the words that say so: its first
    ones, or its last with `end`. Counted under `limit`; with none, only said, for a text that is
    made again at every look."""
    if len(text) <= at_most:
        return text
    said = (reached(limit, project, shown=at_most, of=len(text)) if limit
            else left_out(at_most, len(text)))
    if end:
        return f"[… {said} before this]\n{text[-at_most:].lstrip()}"
    return f"{text[:at_most].rstrip()}\n[… cut here: {said}]"


def counted(project: str, *, now: datetime | None = None, days: int = 2) -> dict[str, int]:
    """How often each limit was reached for `project` in the last `days` days, today included.
    RAISES when the file is there and cannot be read: unread is never "none"."""
    try:
        held = json.loads(_path(project).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    at = now or datetime.now(UTC)
    out: dict[str, int] = {}
    for back in range(days):
        day = held.get((at - timedelta(days=back)).date().isoformat()) or {}
        for limit, times in day.items():
            out[limit] = out.get(limit, 0) + int(times)
    return out


def _path(project: str) -> Path:
    from beeverforge.namespace import _state_dir

    return _state_dir() / "limits" / (re.sub(r"[^A-Za-z0-9._-]", "_", project or "-") + ".json")


def _count(limit: str, project: str, now: datetime) -> None:
    if not project:
        return          # nobody's health answer would read it; the log line above stands
    from beeverforge.util import filelock

    try:
        path = _path(project)
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = filelock.lock_beside(path)
        lock.acquire(timeout=WAIT_SECONDS)
        try:
            try:
                held = json.loads(path.read_text(encoding="utf-8"))
            except (FileNotFoundError, ValueError):
                held = {}       # a damaged file costs its past, never the counts after it
            day = held.setdefault(now.date().isoformat(), {})
            day[limit] = int(day.get(limit, 0)) + 1
            kept = {d: held[d] for d in sorted(held)[-DAYS_KEPT:]}
            filelock.replace_atomically(path, json.dumps(kept, sort_keys=True))
        finally:
            lock.release()
    except Exception as exc:  # noqa: BLE001 — see the module: the work goes on
        if project not in _TOLD:
            _TOLD[project] = True
            log.warning("%s project=%s (%s: %s) — the health answer does not see this project's "
                        "limits until a count is written again; said once until then", UNCOUNTED,
                        project or "-", type(exc).__name__, str(exc)[:160])
        return
    _TOLD.pop(project, None)


__all__ = ["CI_LOG_MAX", "PRESSING", "REACHED", "UNCOUNTED", "ci_log_max", "counted", "cut",
           "left_out", "reached", "setting"]
