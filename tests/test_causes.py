# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from temporalio.exceptions import ActivityError


def _activity_error(cause: BaseException | None) -> ActivityError:
    """A REAL `ActivityError` wearing the REAL placeholder — `temporalio`'s constructor requires
    five keyword-only fields no caller of this module will ever have on hand outside a live
    workflow, so they are filled with values that assert nothing (the SDK does not look at their
    CONTENT to build `str(err)`, only their presence)."""
    err = ActivityError(
        "Activity task failed", scheduled_event_id=1, started_event_id=2, identity="worker-1",
        activity_type="run_job", activity_id="5", retry_state=None,
    )
    err.__cause__ = cause
    return err
