"""The `poll` trigger row: today's schedule, and the default (#273).

It has no HTTP receiver. A change signal handed to it starts nothing immediately: the poller's
three-minute tick scans every enabled project, which is what polling already is. Settings
translated into this row change nothing at all for an installation that upgrades.
"""

from __future__ import annotations

from beeverforge.actions.base import Outcome, done


class PollTrigger:
    kind = "poll"
    receiver = False
    polling_fallback = True

    def authorised(self, credential: str) -> bool:
        return False

    async def project_changed(self, project: str) -> Outcome:
        return done(
            f"polling is the trigger: project {project} is scanned at the poller's next tick",
            trigger="poll", project=project, started=[], skipped=[], todo=[], running=[],
        )
