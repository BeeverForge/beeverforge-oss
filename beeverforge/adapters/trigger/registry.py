"""Which trigger this deployment uses — from configuration, never from an import (#273).

`BEEVERFORGE_TRIGGER` names the row; unset, it is `poll`, today's scheduled poll, and an
installation that upgrades behaves as it did. `http` adds the authenticated receiver at
`POST /hooks/project-changed` and keeps polling as the fallback — both rows say
`polling_fallback = True` and the poller schedule is never removed for a receiver. An add-on's
row joins through the `trigger.<kind>` entry point (`plugins.py`); an unknown kind raises naming
what is known.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from beeverforge import plugins
from beeverforge.adapters.trigger.base import Trigger

#: The entry-point axis name: `trigger.<kind>`.
AXIS = "trigger"

#: The deployment's choice of row, and what it is when nobody chose.
KIND_ENV = "BEEVERFORGE_TRIGGER"
POLL = "poll"
HTTP = "http"
DEFAULT_KIND = POLL


def _poll(**_kw) -> Trigger:
    from beeverforge.adapters.trigger.poll import PollTrigger

    return PollTrigger()


def _http(**_kw) -> Trigger:
    from beeverforge.adapters.trigger.http import HttpTrigger

    return HttpTrigger.from_environment()


#: kind → builder. Every row the platform ships; an add-on's join through the entry point, and a
#: built-in wins a collision (`plugins.builder`).
TRIGGERS: dict[str, Callable[..., object]] = {
    POLL: _poll,
    HTTP: _http,
}


def kind() -> str:
    return (os.environ.get(KIND_ENV) or "").strip().lower() or DEFAULT_KIND


def known() -> list[str]:
    return plugins.known(AXIS, TRIGGERS)


def build_trigger(name: str | None = None, *, project=None) -> Trigger:
    """The row `name` (the configured one when None); raises `ValueError` naming the known rows
    for a kind nobody installed."""
    chosen = (name or kind()).strip().lower()
    builder = TRIGGERS.get(chosen) or plugins.builder(AXIS, chosen, builtin=TRIGGERS)
    if builder is None:
        raise ValueError(f"unknown trigger {chosen!r} — known: {', '.join(known())}"
                         f"{plugins.install_hint(AXIS, chosen)}")
    row = builder(project=project)
    if not callable(getattr(row, "project_changed", None)):
        raise ValueError(f"the trigger row {chosen!r} built something with no "
                         f"`project_changed(project)` — it cannot start a scan")
    return row  # type: ignore[return-value]
