"""A job waits for a credential store that cannot be reached; nobody else does.

THE INCIDENT. A job that had worked for almost three hours read its forge token again while the
deployment's credential store was restarting, which took about 40 seconds. The row raised, that
was read as a refusal, and the job ended on its first attempt with its last step not taken.

RAISED IS NOT REFUSED, and the port already says so: `CredentialRefused` is the store's own "no",
and anything else a row raises is a store that FAILED (`registry.Answer.failed`). ANY exception
counts, because a row installed from elsewhere raises its client library's own types and the port
asks for no other. That is safe: nothing is used in the credential's place while it is asked again,
the wait is bounded, and a row whose defect raises every time costs one wait and then stops the job
with the exception's type in the sentence. A refusal met at any ask ends the wait.

WHO WAITS IS A SCOPE, `a_job_waits()`, entered by the thread that does a job's work: the worker's
job passes, a remote box's program and the attended driver. Outside it (a page, the poller, the
doctor) a store that fails is answered at once, as before. Inside it these do not wait either:

  · a quiet reader (`registry.lookup(quiet=True)`): it asks whether a name is refused, or reads
    every entry to withhold it, and some hold a lock other processes need (`memory/sealed.py`);
  · a thread that is running an event loop, whose other tasks a sleep would stop. A coroutine
    handed to a loop from the job's thread carries this scope with it.

THE WAIT HOLDS NO LOCK. A caller with one asks outside it (`credentials.stored_token_provider`).
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from beeverforge.adapters.credential_store.registry import Answer

log = logging.getLogger("beeverforge.credential_store")

#: How long a job waits for a store that cannot be reached, in seconds. FIVE MINUTES: the restart
#: that cost a job took 40 s, and one that also pulls an image or moves to another machine takes a
#: few minutes; past that it is an outage a person has to look at, and the job holds its lane.
WAIT_VAR = "BEEVERFORGE_CREDENTIAL_STORE_WAIT"
WAIT_SECONDS = 300.0
#: The longest wait the setting may name: an hour.
WAIT_MAX_SECONDS = 3600.0

#: The pauses between two asks: one second, doubled up to fifteen, so a store that is back is met
#: within fifteen seconds and one that is away is asked about 23 times in five minutes.
FIRST_PAUSE_SECONDS = 1.0
LONGEST_PAUSE_SECONDS = 15.0


class StoreUnreachable(RuntimeError):
    """The store of a credential a job needs could not be reached for as long as the job waits.
    Raised by the core inside a job, never by a store's row. Not a refusal."""

    def __init__(self, reference: str, why: str, waited: float) -> None:
        self.reference = reference
        self.why = why
        self.waited = waited
        super().__init__(
            f"the credential `{reference}` could not be read, because its store could not be "
            f"reached for {waited:.0f} s ({why}) — nothing is used in its place; run the job again "
            f"once the store answers ({WAIT_VAR} is how long a job waits for it)")


def _now() -> float:
    """What a wait is measured by, as a seam of its own: a test moves its clock."""
    return time.monotonic()


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _bound() -> float:
    """`WAIT_VAR` in seconds, or five minutes; one that is not between 0 and an hour is said."""
    raw = (os.environ.get(WAIT_VAR) or "").strip()
    if not raw:
        return WAIT_SECONDS
    try:
        bound = float(raw)
    except ValueError:
        bound = math.nan
    if 0 <= bound <= WAIT_MAX_SECONDS:  # False for a NaN
        return bound
    log.warning("%s=%r is not a number of seconds from 0 to %d — a job waits %d s for its "
                "credential store", WAIT_VAR, raw, int(WAIT_MAX_SECONDS), int(WAIT_SECONDS))
    return WAIT_SECONDS


@dataclass(eq=False)
class _Patience:
    """One job's: how long it waits, how it sleeps, and what it has already waited out."""

    bound: float
    sleep: Callable[[float], None]
    #: the references whose store stayed away for the whole bound, until one answers. A job's
    #: best-effort steps catch what they are raised, and each would wait the bound again.
    given_up: set[str] = field(default_factory=set)


_PATIENCE: ContextVar[_Patience | None] = ContextVar("beeverforge_job_waits_for_its_store",
                                                     default=None)


@contextmanager
def a_job_waits(sleep: Callable[[float], None] | None = None) -> Iterator[None]:
    """The credentials read inside this block are a job's. `sleep` is how it waits: the worker's
    hears a stop of the job."""
    token = _PATIENCE.set(_Patience(_bound(), sleep or (lambda seconds: _sleep(seconds))))
    try:
        yield
    finally:
        _PATIENCE.reset(token)


def _in_force() -> _Patience | None:
    patience = _PATIENCE.get()
    if patience is None:
        return None
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return patience  # no loop runs in this thread: it may sleep
    return None


def waits_for(reference: str) -> bool:
    """Whether a read of `reference` here and now would wait for its store."""
    patience = _in_force()
    return patience is not None and reference not in patience.given_up


def it_answered(reference: str) -> None:
    """The store of `reference` has answered a read made elsewhere (a held token read again), so
    the job waits its whole bound for it again."""
    patience = _PATIENCE.get()
    if patience is not None:
        patience.given_up.discard(reference)


def until_it_answers(reference: str, ask: Callable[[bool], Answer]) -> Answer:
    """What `ask` answers for `reference`, asked again inside a job while the store fails; `ask` is
    handed whether this is the first time. Raises `StoreUnreachable` when the bound runs out;
    outside a job the failure is the answer."""
    found, patience = ask(True), _in_force()
    if patience is None:
        return found
    began, pause = _now(), FIRST_PAUSE_SECONDS
    bound = 0.0 if reference in patience.given_up else patience.bound
    if found.failed and bound:
        log.warning("the credential `%s` cannot be read now (%s): it is asked again for up to "
                    "%d s (%s), and nothing is used in its place", reference, found.refused,
                    int(bound), WAIT_VAR)
    while found.failed:
        waited = _now() - began
        if waited >= bound:
            patience.given_up.add(reference)
            raise StoreUnreachable(reference, found.refused, waited)
        patience.sleep(min(pause, bound - waited))
        pause = min(pause * 2, LONGEST_PAUSE_SECONDS)
        found = ask(False)
        if not found.failed:
            log.info("the store of the credential `%s` answers again after %d s", reference,
                     int(_now() - began))
    patience.given_up.discard(reference)
    return found
