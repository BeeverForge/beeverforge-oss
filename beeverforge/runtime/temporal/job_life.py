"""How long a job may live at most: one number and one argument, for every door that starts one.

A leaf module: the poller, the scan, the durable start and the command line all import it, and none
of them may import another to get it."""

from __future__ import annotations

from datetime import timedelta

#: The wall a JobWorkflow hits when nothing else stops it. Past the 14-day merge wait, because a
#: job legitimately parked on a human is not a job that failed — this exists for the one that
#: cannot progress at all, which no other bound in the system can see.
JOB_EXECUTION_CEILING_DAYS = 21


def job_ends_by() -> timedelta:
    """The `execution_timeout` of every start of a `JobWorkflow`. Without it a job's stop never
    ends and nobody is told before (`JobWorkflow._its_own_end`)."""
    return timedelta(days=JOB_EXECUTION_CEILING_DAYS)
