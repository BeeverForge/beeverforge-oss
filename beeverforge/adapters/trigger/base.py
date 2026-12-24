"""The trigger port — one contract, the platform's own: "project P changed" (#273).

Never a vendor's event shape: the caller hands a project name, and the row says what it did. The
poller is the `poll` row's schedule; the `http` row receives `{"project": "P"}` over an
authenticated POST and starts the same `scan` action the poller starts work through.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from beeverforge.actions.base import Outcome


@runtime_checkable
class Trigger(Protocol):
    """One row on the trigger axis."""

    #: `poll` or `http`, or an installed add-on's kind.
    kind: str
    #: Whether this row exposes an HTTP receiver that accepts a change notification.
    receiver: bool
    #: Whether polling remains the fallback for this row — always true today.
    polling_fallback: bool

    def authorised(self, credential: str) -> bool:
        """Whether `credential` is this receiver's credential; a row without a receiver refuses."""
        ...

    async def project_changed(self, project: str) -> Outcome:
        """'project P changed' — start the same scan for `project`, or say why polling will."""
        ...
