"""THE THREE SETTINGS OF A PROJECT THAT ARE ONE WORD: how its stopped cards are handled
(`tech_lead.mode`), how its start check stands (`door`) and who answers for its product role
(`product.conversation`). Who set each, when and why; and which projects run which.

THE RECORD IS THE DEPLOYMENT'S. The audit line of an act says who, and only a digest of a person's
words, so the reason somebody gave was read by nobody afterwards. Each change is one row of the
metrics store, kept like the rest of what is known of the project, and `doctor` reads the last one
back. Nothing is decided from it: the registry says what a project runs, and a change made in the
file by hand has no row.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, datetime

from beeverforge.contracts import tech_lead as authority
from beeverforge.contracts.project import DOOR_GATE, DOOR_SHADOW

log = logging.getLogger("beeverforge.ops.modes")

#: The metrics kind of one change, and the prefix of its key (`KeyedSink`).
KIND = "project_mode"
_PREFIX = "mode#"
#: The most characters kept of the reason somebody gave.
WHY_CHARS = 300

STOPS, START_CHECK, PRODUCT_ROLE = "tech_lead.mode", "door", "product.conversation"
#: Every setting, with what a line for an operator calls it and its words.
SETTINGS: dict[str, tuple[str, tuple[str, ...]]] = {
    STOPS: ("stopped cards", authority.PROJECT_MODES),
    START_CHECK: ("start check", (DOOR_SHADOW, DOOR_GATE)),
    PRODUCT_ROLE: ("product role", ("classic", "session")),
}


def word_of(project, setting: str) -> str:
    """What `project` runs for `setting`; "" for the product role of a project that has none."""
    from beeverforge.runtime import ready

    if setting == STOPS:
        return authority.mode_of(project)
    if setting == START_CHECK:
        return ready.mode_of(project)
    product = getattr(project, "product", None)
    return str(getattr(product, "conversation", "") or "classic") if product is not None else ""


def remember(project: str, setting: str, *, was: str, now: str, by: str, why: str = "") -> bool:
    """Put down one change. NEVER RAISES, for the setting is written already: a store that did not
    take it is said in the log, by name, with who made the change."""
    from beeverforge.lifecycle import record
    from beeverforge.observability.metrics import MetricRecord

    at = datetime.now(UTC).isoformat()
    log.warning("BEEVERFORGE_PROJECT_MODE_SET project=%s setting=%s was=%s now=%s by=%s", project,
                setting, was, now, by)
    try:
        return bool(record.keyed_sink().record_if_absent(MetricRecord(
            project=project, ticket=setting, ts=at, kind=KIND,
            extra={"was": was, "now": now, "by": by, "at": at,
                   "why": " ".join(str(why or "").split())[:WHY_CHARS]}),
            key=f"{_PREFIX}{setting}#{at}"))
    except Exception as exc:  # noqa: BLE001 — said by name; the setting stands
        log.warning("BEEVERFORGE_PROJECT_MODE_UNRECORDED project=%s setting=%s now=%s by=%s (%s)",
                    project, setting, now, by, str(exc)[:160])
        return False


def last(project: str, setting: str) -> dict | None:
    """The last change put down of `setting`, or None: none was made through the act, or the store
    could not be read (said in the log)."""
    from beeverforge.lifecycle import record

    try:
        rows = record.keyed_sink().records_under(project, f"{_PREFIX}{setting}#")
    except Exception as exc:  # noqa: BLE001 — who set it is not known, and is not said
        log.warning("BEEVERFORGE_PROJECT_MODE_UNREAD project=%s setting=%s (%s)", project, setting,
                    str(exc)[:160])
        return None
    return dict(rows[-1].get("extra") or {}) if rows else None


def _since(project: str, setting: str, word: str) -> str:
    """" (since 2026-12-19, by ana: to try it)", or "" when the last change is not what runs now:
    the file was edited by hand since, and that row would name the wrong person."""
    row = last(project, setting)
    if not row or row.get("now") != word:
        return ""
    why = f": {row['why']}" if row.get("why") else ""
    return f" (since {str(row.get('at') or '')[:10]}, by {row.get('by') or '?'}{why})"


def said_of(project) -> str:
    """The three settings of one project, with who set each and why."""
    name = project.name
    return "; ".join(f"{called} `{word}`{_since(name, setting, word)}"
                     for setting, (called, _words) in SETTINGS.items()
                     if (word := word_of(project, setting)))


def said_of_all(projects: Iterable) -> str:
    """Which projects run which word, setting by setting."""
    projects = list(projects)
    lines = []
    for setting, (called, words) in SETTINGS.items():
        each = [(word, sorted(p.name for p in projects if word_of(p, setting) == word))
                for word in words]
        if said := ", ".join(f"`{word}` {' '.join(names)}" for word, names in each if names):
            lines.append(f"{called}: {said}")
    return "; ".join(lines)
