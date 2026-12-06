"""A forge's rate limit, carried over the activity boundary and waited out on a timer (#700).

An activity that meets `RateLimited` used to fail as one more error, and the workflow parked the job
for a person to resume after the limit reset. Two halves fix that:

- the ACTIVITY raises the limit as a typed, non-retryable `ApplicationError` whose first detail is
  `reset_at` — the SDK's own retry would only ask again inside the same spent budget;
- the WORKFLOW calls `retry_through_rate_limit`, which sleeps until `reset_at` and retries, up to a
  bound, then raises `RateLimitBoundSpent` naming the limit and its reset.

The clock and the sleep are parameters: in a workflow they are `workflow.now` and `workflow.sleep`
(a durable timer, never an external scheduler); in a test they are fakes, so nothing here waits.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from temporalio.exceptions import ApplicationError

from beeverforge.adapters.rate_limit import RateLimited

#: The `ApplicationError.type` a rate limit travels as.
RATE_LIMITED = "RateLimited"

#: How many times a rate-limited call is retried after its reset before the job parks.
DEFAULT_BOUND = 3

#: A longest single wait. A reset further out than this is read as this far (a bad header must not
#: park a workflow for days); the next attempt finds the limit still up and waits again, within the
#: bound.
MAX_WAIT_SECONDS = 2 * 3600


class RateLimitBoundSpent(RuntimeError):
    """The forge's rate limit was still up after every retry; says when it resets."""

    def __init__(self, reset_at: float, attempts: int) -> None:
        self.reset_at = reset_at
        when = datetime.fromtimestamp(reset_at, UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
        super().__init__(f"the forge's rate limit was still spent after {attempts} retries "
                         f"(it resets at {when}, epoch {reset_at:.0f})")


def as_application_error(exc: RateLimited) -> ApplicationError:
    """The error an activity raises for a rate limit: typed, non-retryable, `reset_at` detailed."""
    return ApplicationError(str(exc), exc.reset_at, type=RATE_LIMITED, non_retryable=True)


def reset_of(exc: BaseException | None) -> float | None:
    """`reset_at` when `exc` (or something down its cause chain) is a rate limit; else `None`."""
    seen = 0
    while exc is not None and seen < 10:
        if isinstance(exc, RateLimited):
            return exc.reset_at
        if isinstance(exc, ApplicationError) and exc.type == RATE_LIMITED and exc.details:
            first = exc.details[0]
            if isinstance(first, (int, float)) and not isinstance(first, bool):
                return float(first)
        exc = exc.__cause__
        seen += 1
    return None


async def retry_through_rate_limit[T](
    call: Callable[[], Awaitable[T]], *, now: Callable[[], float],
    sleep: Callable[[float], Awaitable[None]], bound: int = DEFAULT_BOUND,
) -> T:
    """Run `call`; on a rate limit sleep until its `reset_at` and run it again, at most `bound`
    times. Any other failure passes through. Spent bound → `RateLimitBoundSpent`."""
    waits = 0
    while True:
        try:
            return await call()
        except Exception as exc:
            reset = reset_of(exc)
            if reset is None:
                raise
            if waits >= bound:
                raise RateLimitBoundSpent(reset, waits) from exc
            waits += 1
            await sleep(min(max(reset - now(), 0.0), float(MAX_WAIT_SECONDS)))
