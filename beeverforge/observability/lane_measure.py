"""What the hold for an overlap did, measured per project from the card's record (#1304, b).

THREE QUESTIONS, ONE FUNCTION. Each wait for an overlap is a lifecycle record with the paths that
held it and the card it waited for (`lifecycle/serial_hold.py`); each card's prediction and what its
run changed are on its record (`lifecycle/lane_prediction.py`, `lifecycle/handed_back.py`). From
those records this answers, for one project:

  * what share of cards had a usable prediction — a prediction of paths or areas, never `unknown`
    or `unread`;
  * how often a card changed a path nobody predicted — the recorded `changed_paths` of a run whose
    count is whole, compared with the card's recorded predicted paths (a directory prediction covers
    the files beneath it, an area prediction the paths of that area under the project's declared
    `areas:` map);
  * what share of the time cards waited for a lane was a lane free for an overlap — the union of
    the overlap waits with a free lane over the union of every wait of both causes (`overlap` and
    `lane_full`), not over the span of the records: a quiet night would shrink a span share to
    nothing. An open wait runs to the latest recorded time.

THE CARDS MEASURED ARE THOSE WITH A RECORDED PREDICTION. A card filed or promoted before the hold
was on, from a period with one lane or `hold_overlap: false`, or from before this measurement
existed has no prediction on its record and enters no share and no too-few count; a one-lane
project records no wait, so its period adds no wait time either.

TOO FEW CARDS SAYS SO. Fewer cards than the configured minimum (the smallest sample of the issue's
prediction table, 8, unless `BEEVERFORGE_LANE_MEASURE_MIN_CARDS` names another) is answered with a
sentence and no percentage. A share with no wait time to divide by is `None`, never 0, and says no
card waited for a lane.

READ-ONLY. Rows in, a dict out: it reads no store, writes nothing, calls no door. The cost dashboard
and `beeverforge autonomy` both call `measure` with the rows they already scanned, so they cannot
disagree. `since` narrows the rows to those at or after that moment — what `beeverforge autonomy
--days` passes — and the project's declared area map is read only when the rows carry area
predictions, to know which paths each declared area names.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import NamedTuple

from beeverforge.areas import UNKNOWN, area_of

log = logging.getLogger("beeverforge.lanes.measure")

#: How few cards are too few to give a share: the smallest sample in the issue's prediction table.
ENV_MIN_CARDS = "BEEVERFORGE_LANE_MEASURE_MIN_CARDS"
DEFAULT_MIN_CARDS = 8

_PREDICTION = "predicted"
#: What a card's record can say a prediction is: usable kinds, and the kinds that are not.
_KINDS = ("paths", "areas", "unknown", "unread", "none")
#: No area map was handed to `measure`: read the project's declared one.
_READ_MAP = object()


class Settings(NamedTuple):
    """The measurement's settings: `min_cards` the fewest cards a project needs for a share."""

    min_cards: int = DEFAULT_MIN_CARDS

    def as_dict(self) -> dict:
        return {"min_cards": self.min_cards}


def _min_setting(name: str, default: int, *, low: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        log.warning("%s=%r is not a whole number — %s is used", name, raw[:40], default)
        return default
    if value < low:
        log.warning("%s=%r is below %d — %s is used", name, raw[:40], low, default)
        return default
    return value


def settings() -> Settings:
    """The measurement's settings as the environment stands now: the minimum of 8 cards unless
    `BEEVERFORGE_LANE_MEASURE_MIN_CARDS` names another whole number of zero or more."""
    return Settings(min_cards=_min_setting(ENV_MIN_CARDS, DEFAULT_MIN_CARDS, low=0))


_settings_now = settings


def _say(key: str, language, **params: object) -> str:
    from beeverforge.techlead import voice

    return voice.say(voice.LANE_MEASURE, key, language, **params)


def _labels(language) -> dict:
    return {key: _say(f"label.{key}", language)
            for key in ("title", "usable", "changed", "idle", "cards")}


def _said(project: str, language, headline: str, **more: str) -> dict:
    return {"title": _say("title", language, project=project), "headline": headline,
            "changed": more.get("changed", ""), "idle": more.get("idle", ""),
            "labels": _labels(language)}


def _empty(project: str, n: int, limits: Settings, language, *, enough: bool,
           reason: str) -> dict:
    headline = (_say("too_few", language, cards=n, needed=limits.min_cards)
                if reason == "too_few_cards" else "")
    return {"project": project, "readable": True, "enough": enough, "reason": reason,
            "cards": n, "needed": limits.min_cards,
            "usable": 0, "usable_pct": None,
            "changed_known": 0, "missed": 0, "missed_pct": None,
            "idle_seconds": 0.0, "wait_seconds": 0.0, "idle_pct": None,
            "settings": limits.as_dict(),
            "said": _said(project, language, headline)}


def _moment(value: object) -> datetime | None:
    if isinstance(value, datetime):
        found = value
    else:
        try:
            found = datetime.fromisoformat(str(value or "").strip())
        except ValueError:
            return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def _project_of(row: dict) -> str:
    return str(row.get("pk") or row.get("project") or "")


def _prediction(rows) -> tuple[str, tuple[str, ...]] | None:
    """The newest prediction a card's rows hold, `(kind, values)`, or None when none is recorded."""
    for row in reversed(rows):
        facts = getattr(row, "facts", None) or {}
        raw = facts.get(_PREDICTION)
        if isinstance(raw, dict):
            kind = str(raw.get("kind") or "")
            values = tuple(str(v) for v in raw.get("values") or () if str(v).strip())
            if kind in _KINDS:
                return kind, values
        if "predicted_kind" in facts:
            kind = str(facts.get("predicted_kind") or "")
            values = tuple(str(v) for v in facts.get("predicted_paths") or ()
                           if str(v).strip())
            if kind in _KINDS:
                return kind, values
    return None


def _usable(prediction: tuple[str, tuple[str, ...]] | None) -> bool:
    if prediction is None:
        return False
    kind, values = prediction
    if kind not in ("paths", "areas") or not values:
        return False
    return not (kind == "areas" and UNKNOWN in values)


def _changed(rows) -> tuple[list[str], int | None] | None:
    """The newest run's `(changed_paths, changed_count)`, or None when none is recorded. A row
    whose count is not a whole number is kept as unknown when no known one is present."""
    first: tuple[list[str], int | None] | None = None
    for row in reversed(rows):
        facts = getattr(row, "facts", None) or {}
        if "changed_paths" not in facts:
            continue
        listed = [str(p) for p in facts.get("changed_paths") or () if str(p)]
        count = facts.get("changed_count")
        known = count if isinstance(count, int) and not isinstance(count, bool) else None
        if first is None:
            first = (listed, known)
        if known is not None:
            return listed, known
    return first


def _covers(kind: str, values: tuple[str, ...], path: str, area_map=None) -> bool:
    from beeverforge.orchestrator.validation import _touches

    changed = str(path).strip().replace("\\", "/")
    while changed.startswith("./"):
        changed = changed[2:]
    if kind == "areas":
        if changed.strip("/") in values:
            return True
        return area_of(changed, area_map) in values
    for value in values:
        candidate = str(value).strip().replace("\\", "/")
        if candidate.endswith("/"):
            folder = candidate.rstrip("/")
            if changed.strip("/") == folder or changed.strip("/").startswith(folder + "/"):
                return True
        elif any(ch in candidate for ch in "*?["):
            if _touches(changed.strip("/"), candidate.strip("/")):
                return True
        elif changed.strip("/") == candidate.strip("/"):
            return True
    return False


def _pct(hits: int, total: int) -> int | None:
    return 100 * hits // total if total else None


def _waits(rows) -> list[tuple[datetime, datetime | None, str, bool]]:
    """Each wait of one card's rows as `(start, end, cause, lane_idle)`; `None` is still open. A
    row with no cause is an overlap, for a record written before `lane_full` existed; `lane_idle`
    false says the wait had no free lane, so it is a wait in the share's denominator but not its
    numerator."""
    open_wait: list | None = None
    found: list[tuple[datetime, datetime | None, str, bool]] = []
    for row in rows:
        event = str(getattr(row, "event", "") or "")
        when = _moment(getattr(row, "ts", ""))
        if event == "held_behind":
            facts = getattr(row, "facts", None) or {}
            cause = str(facts.get("cause") or "")
            if cause not in ("overlap", "lane_full"):
                cause = "overlap"
            idle = facts.get("lane_idle", True) is not False
            if when is None:
                continue
            if open_wait is not None and (cause, idle) != (open_wait[2], open_wait[3]):
                if when >= open_wait[0]:
                    found.append((open_wait[0], when, open_wait[2], open_wait[3]))
                open_wait = None
            if open_wait is None:
                open_wait = [when, None, cause, idle]
        elif event == "hold_lifted":
            if open_wait is not None and when is not None:
                if when >= open_wait[0]:
                    found.append((open_wait[0], when, open_wait[2], open_wait[3]))
                open_wait = None
    if open_wait is not None:
        found.append((open_wait[0], None, open_wait[2], open_wait[3]))
    return found


def _union_seconds(intervals: list[tuple[datetime, datetime]]) -> float:
    clamped = sorted((a, b) for a, b in intervals if b > a)
    total, cur_a, cur_b = 0.0, None, None
    for a, b in clamped:
        if cur_b is None or a > cur_b:
            if cur_b is not None:
                total += (cur_b - cur_a).total_seconds()
            cur_a, cur_b = a, b
        elif b > cur_b:
            cur_b = b
    if cur_b is not None:
        total += (cur_b - cur_a).total_seconds()
    return total


def _seconds_text(seconds: float) -> str:
    return f"{int(round(seconds))} s"


def _declared_areas(project: str):
    """The `areas:` map the project's manifest declares, or None when it cannot be read — a
    measurement of areas without a map falls back to top-level directories, as `area_of` does."""
    try:
        from beeverforge.loader import load_manifest
        from beeverforge.registry import ProjectRegistry

        return dict(load_manifest(ProjectRegistry().get(project)).areas)
    except Exception as exc:  # noqa: BLE001 — no declared map is the top-level directory
        log.info("BEEVERFORGE_LANE_MEASURE_UNREAD project=%s — the declared areas could not be "
                 "read (%s)", project, str(exc)[:120])
        return None


def measure(records: Iterable[dict], project: str, *, language=None,
            settings: Settings | None = None, area_map=_READ_MAP, since=None) -> dict:
    """The overlap measurement of `project` from `records` — the metrics store's rows as a scan
    returns them, every project and every kind (it keeps its own). `since` narrows the rows to
    those at or after that moment, as `beeverforge autonomy --days` asks; `area_map` overrides the
    project's declared `areas:` map when the caller already holds it. Never raises for a short
    record: fewer cards than the minimum is a block with a sentence and no percentage."""
    from beeverforge.lifecycle import record as card_record

    limits = settings if settings is not None else _settings_now()
    rows = list(records)
    mine = [row for row in rows if _project_of(row) == project]
    all_histories = card_record.histories(
        [row for row in mine if row.get("kind") == card_record.KIND])
    floor = None
    if since is not None:
        floor = _moment(since)
        if floor is not None:
            mine = [row for row in mine
                    if (when := _moment(row.get("ts"))) is not None and when >= floor]
    declared = area_map
    histories = card_record.histories(
        [row for row in mine if row.get("kind") == card_record.KIND])
    measured = []
    for history in histories.values():
        prediction = _prediction(history.rows)
        if prediction is not None:
            measured.append((history, prediction))
    n = len(measured)
    if n < limits.min_cards:
        return _empty(project, n, limits, language, enough=False, reason="too_few_cards")

    usable_cards = 0
    changed_known = missed = 0
    for history, prediction in measured:
        card_rows = history.rows
        if _usable(prediction):
            usable_cards += 1
            change = _changed(card_rows)
            if change is not None:
                listed, count = change
                whole = ((count is not None and count == len(listed))
                         or (count is None and bool(listed)))
                if whole:
                    changed_known += 1
                    kind, values = prediction
                    if kind == "areas" and declared is _READ_MAP:
                        declared = _declared_areas(project)
                    covered = None if declared is _READ_MAP else declared
                    if any(not _covers(kind, values, path, covered) for path in listed):
                        missed += 1
    latest: datetime | None = None
    for history in all_histories.values():
        for row in history.rows:
            when = _moment(getattr(row, "ts", ""))
            if when is not None and (latest is None or when > latest):
                latest = when
    waited: list[tuple[datetime, datetime]] = []
    idle_for_overlap: list[tuple[datetime, datetime]] = []
    for history in all_histories.values():
        for start, end, cause, idle_lane in _waits(history.rows):
            # an open wait runs to the latest recorded time; a wait cut by the window starts at it
            stop = end if end is not None else latest
            if floor is not None and start < floor:
                start = floor
            if stop is None or stop <= start:
                continue
            waited.append((start, stop))
            if cause == "overlap" and idle_lane:
                idle_for_overlap.append((start, stop))
    wait_total = _union_seconds(waited)
    idle = _union_seconds(idle_for_overlap)

    usable_pct = _pct(usable_cards, n)
    missed_pct = _pct(missed, changed_known)
    idle_pct = (int(100 * idle // wait_total) if wait_total > 0 else None)
    headline = _say("usable", language, usable=usable_cards, cards=n, pct=usable_pct)
    changed_sentence = (
        _say("changed", language, missed=missed, known=changed_known, pct=missed_pct)
        if missed_pct is not None else _say("changed.none", language))
    idle_sentence = (
        _say("idle", language, pct=idle_pct, idle=_seconds_text(idle),
             wait=_seconds_text(wait_total)) if idle_pct is not None
        else _say("idle.none", language))
    return {"project": project, "readable": True, "enough": True, "reason": "",
            "cards": n, "needed": limits.min_cards,
            "usable": usable_cards, "usable_pct": usable_pct,
            "changed_known": changed_known, "missed": missed, "missed_pct": missed_pct,
            "idle_seconds": round(idle, 3), "wait_seconds": round(wait_total, 3),
            "idle_pct": idle_pct, "settings": limits.as_dict(),
            "said": _said(project, language, headline, changed=changed_sentence,
                          idle=idle_sentence)}
