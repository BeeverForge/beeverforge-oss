# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from datetime import UTC, datetime

from beeverforge import floor

NOW = datetime(2026, 8, 19, 22, 8, tzinfo=UTC)


#: A poller that is on, ticking every three minutes, fired two minutes ago, next tick queued.
HEALTHY_INTAKE = {"known": True, "on": True, "note": "", "every_s": 180, "fired_ago_s": 60,
                  "next_in_s": 120, "num_actions": 100, "created_ago_s": 90000,
                  "fired_at": "2026-08-19T22:06:00Z", "next_at": "2026-08-19T22:09:00Z",
                  "watchers": {}}


def world(**over) -> floor.FloorInputs:
    """A healthy deployment, so a case states only what it changes."""
    intake = over.pop("intake", None)
    base = {"jobs": [], "intake": dict(HEALTHY_INTAKE),
            "projects": [{"name": "acme", "enabled": True,
                          "box": {"state": "proven", "gate": "", "detail": ""}}],
            "inbox": [], "budget": {"state": "ok"}, "connected": True,
            "engine_address": "engine:7233", "now": NOW}
    if intake is not None:
        base["intake"] = {**HEALTHY_INTAKE, **intake} if isinstance(intake, dict) else intake
    base.update(over)
    return floor.FloorInputs(**base)
