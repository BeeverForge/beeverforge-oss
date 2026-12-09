"""One line per turn of the product role: what the turn spent (lot 6, PBI 76670).

THE OWNER'S COMPLAINT WAS A FEELING, AND THE REPO HELD NO NUMBER FOR IT. How many model processes a
turn starts, how large its prompt is, how much of the conversation reached it, whether the prompt
cache served any of it and how long the person waited were each knowable from some row or other and
never said together. `BEEVERFORGE_PRODUCT_TURN` says them in one line, at the end of every turn, so
a deployment's log is the measurement and a change to the prompt is judged by it.

HOW IT COUNTS. `engine.turn` opens a count (`begin`) and closes it (`finish`) around everything it
does; `role.meter` — which every product model call passes, the role's own, a card's draft, its
judge — adds the call to the open count of the thread that made it, through a context variable, so
no parameter travels. A call made outside a turn (a sweep, the summary written after the reply) is
counted by nobody, and the cheap-model call that writes a conversation's summary is not the turn's.

NONE IS "NOT MEASURED", NEVER ZERO: a harness that does not report the cache leaves
`cache_read_tokens` as `none`, which is not the same fact as no hit.
"""

from __future__ import annotations

import contextvars
import logging
import time
from dataclasses import dataclass, field

log = logging.getLogger("beeverforge.product")


@dataclass
class Count:
    """What one turn has spent so far."""

    started: float = field(default_factory=time.monotonic)
    model_calls: int = 0
    prompt_chars: int = 0
    conversation_chars: int = 0
    input_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None


_OPEN: contextvars.ContextVar[Count | None] = contextvars.ContextVar("product_turn_count",
                                                                     default=None)


def begin() -> tuple[Count, contextvars.Token]:
    """Open the count of a turn; `finish` closes it with the token."""
    count = Count()
    return count, _OPEN.set(count)


def note_conversation(chars: int) -> None:
    """The characters of the conversation block this turn's prompt carried."""
    count = _OPEN.get()
    if count is not None:
        count.conversation_chars = max(count.conversation_chars, int(chars))


def note_call(res, *, prompt_chars: int = 0) -> None:
    """One model call of the open turn, with what the harness reported of it. Never raises."""
    count = _OPEN.get()
    if count is None:
        return
    try:
        count.model_calls += 1
        count.prompt_chars += int(prompt_chars or 0)
        for name in ("input_tokens", "cache_read_tokens", "cache_creation_tokens"):
            seen = getattr(res, name, None)
            if isinstance(seen, int) and not isinstance(seen, bool):
                setattr(count, name, (getattr(count, name) or 0) + seen)
    except Exception:  # noqa: BLE001 — a count that broke costs the line, never the turn
        log.warning("could not count a model call of the turn", exc_info=True)


def _said(value: int | None) -> str:
    return "none" if value is None else str(value)


def finish(count: Count, token: contextvars.Token, *, project: str) -> None:
    """Close the turn's count and say it in one line. Never raises."""
    try:
        _OPEN.reset(token)
    except ValueError:  # closed from another context than it was opened in: the var is its own
        _OPEN.set(None)
    try:
        log.info("BEEVERFORGE_PRODUCT_TURN project=%s model_calls=%d prompt_chars=%d "
                 "conversation_chars=%d input_tokens=%s cache_read_tokens=%s "
                 "cache_creation_tokens=%s wall_s=%.2f", project, count.model_calls,
                 count.prompt_chars, count.conversation_chars, _said(count.input_tokens),
                 _said(count.cache_read_tokens), _said(count.cache_creation_tokens),
                 time.monotonic() - count.started)
    except Exception:  # noqa: BLE001
        log.warning("could not write the turn's line", exc_info=True)
