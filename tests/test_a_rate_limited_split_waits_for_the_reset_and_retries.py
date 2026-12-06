"""#700 — a split that meets the forge's rate limit waits for the reset (a workflow timer) and
retries; only after the bound does the job park, naming the limit and when it resets."""

from __future__ import annotations

import asyncio

from temporalio.exceptions import ActivityError, ApplicationError

from beeverforge.adapters.rate_limit import RateLimited
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import SplitInput
from beeverforge.runtime.temporal.rate_wait import (
    RATE_LIMITED,
    RateLimitBoundSpent,
    as_application_error,
    retry_through_rate_limit,
)


def _limited(reset_at: float) -> Exception:
    """What the workflow sees: the activity's failure, one level down an ActivityError."""
    err = ActivityError("Activity task failed", scheduled_event_id=1, started_event_id=2,
                        identity="w", activity_type="split_ticket", activity_id="1",
                        retry_state=None)
    err.__cause__ = as_application_error(RateLimited("API rate limit exceeded", reset_at=reset_at))
    return err


class _Clock:
    def __init__(self, now: float) -> None:
        self.t = now
        self.slept: list[float] = []

    def now(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.t += seconds


def test_the_activity_raises_a_rate_limit_as_a_typed_non_retryable_error():
    err = as_application_error(RateLimited("API rate limit exceeded", reset_at=1234.5))
    assert isinstance(err, ApplicationError)
    assert err.type == RATE_LIMITED and err.non_retryable
    assert err.details[0] == 1234.5


def test_a_split_that_hits_the_limit_is_retried_after_reset_at_and_succeeds():
    clock = _Clock(1000.0)
    calls: list[float] = []

    async def call():
        calls.append(clock.now())
        if len(calls) == 1:
            raise _limited(1300.0)
        return "split into #1, #2"

    out = asyncio.run(retry_through_rate_limit(call, now=clock.now, sleep=clock.sleep, bound=3))
    assert out == "split into #1, #2"
    assert clock.slept == [300.0]          # slept exactly until the reset — one timer, no polling
    assert calls[1] >= 1300.0              # the retry ran only after reset_at


def test_after_the_bound_the_job_parks_naming_the_limit_and_its_reset():
    clock = _Clock(1000.0)

    async def call():
        raise _limited(clock.now() + 60)

    try:
        asyncio.run(retry_through_rate_limit(call, now=clock.now, sleep=clock.sleep, bound=2))
    except RateLimitBoundSpent as spent:
        assert "rate limit" in str(spent).lower()
        assert "1180" in str(spent) or "1970-01-01" in str(spent)  # the last reset, named
        assert spent.reset_at == 1180.0
    else:
        raise AssertionError("the bound must end in RateLimitBoundSpent")
    assert len(clock.slept) == 2


def test_another_failure_passes_through_untouched():
    clock = _Clock(0.0)

    async def call():
        raise ValueError("boom")

    try:
        asyncio.run(retry_through_rate_limit(call, now=clock.now, sleep=clock.sleep, bound=3))
    except ValueError:
        pass
    else:
        raise AssertionError("a non-rate-limit failure must not be retried here")
    assert clock.slept == []


def test_the_split_activity_hands_a_rate_limit_to_the_workflow_typed(monkeypatch):
    def boom(inp):
        raise RateLimited("API rate limit exceeded", reset_at=99.0)

    async def inline(fn, detail):  # no engine here to heartbeat to
        return fn()

    monkeypatch.setattr(acts, "_do_split", boom)
    monkeypatch.setattr(acts, "_heartbeat_while", inline)
    try:
        asyncio.run(acts.split_ticket(SplitInput(project="p", issue="1", reasons="r",
                                                              children=[])))
    except ApplicationError as exc:
        assert exc.type == RATE_LIMITED and exc.details[0] == 99.0
    else:
        raise AssertionError("the activity must raise the typed error")
