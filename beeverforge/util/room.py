"""How much of a person's words a prompt has room for, under its one budget (ADR-0056).

A comment used to be cut at a ceiling of its own (3,000, 1,500, 400 characters), chosen when the
reader was written and never measured, while the prompt it went into was far from the one budget
the design gives it (`orchestrator/context.py::prompt_budget`, 160,000 bytes by default). The words
now take what the rest of the prompt leaves of that budget, and are cut — with the mark each reader
already has — only when it is reached.

A READ OF THE BUDGET THAT FAILS IS NOT THE COMMENT'S FAILURE. `room_left` answers `None` and logs
the cause, and the reader keeps the ceiling it had: the comment is handed as before, and the next
look at it (a retry, or a later comment) reads the budget again. Nothing here writes anything, so
a try repeated is the same try.
"""
from __future__ import annotations

import logging
from collections.abc import Callable

log = logging.getLogger(__name__)

#: The log line of a budget that could not be read, so an operator can find it.
UNREAD = "BEEVERFORGE_ROOM_UNREAD"


def size(text: str) -> int:
    """BYTES, the unit the prompt budget is counted in (`adapters/agent/base.py::_size`)."""
    return len(text.encode("utf-8"))


def room_left(fixed: int, *, what: str) -> int | None:
    """The bytes the comments `what` names may take of the prompt budget once `fixed` bytes of the
    prompt are spoken for: never below zero. `None` — the reader keeps its own ceiling — when no
    budget bounds the pass (`BEEVERFORGE_PROMPT_BUDGET=off`) or the budget could not be read,
    which is logged with its cause."""
    try:
        from beeverforge.orchestrator.context import prompt_budget

        budget = prompt_budget()
    except Exception as exc:
        log.warning("%s — the prompt budget could not be read for %s (%s); its ceiling of before "
                    "stands", UNREAD, what, str(exc)[:200])
        return None
    if budget is None:
        return None
    return max(budget - max(fixed, 0), 0)


def past_bytes(text: str, ceiling: int) -> int:
    """How many bytes `text` has past its first `ceiling` characters: what it asks of the room."""
    return size(text[ceiling:])


def each_of(room: int, asked: list[int]) -> int:
    """The most one reader of `room` bytes may take when they ask for `asked`. WHAT A SHORT ONE
    DOES NOT USE GOES TO THE LONGER ONES, so nobody is cut while there is room, and where there is
    not, only the longest are, all at the same length."""
    for done, one in enumerate(sorted(asked)):
        share = room // (len(asked) - done)
        if one > share:
            return share
        room -= one
    return max(asked, default=0)


def chars_within(text: str, room: int) -> int:
    """How many leading characters of `text` fit in `room` bytes: all of them when it fits."""
    if size(text) <= room:
        return len(text)
    return len(text.encode("utf-8")[:max(room, 0)].decode("utf-8", errors="ignore"))


#: Bytes kept back from a second try for the marks of a cut, longer by a digit or by a line.
_MARKS = 400

#: How many times a prompt is said again, each time nearer, before its comments go back to the
#: ceilings they had.
_TRIES = 4


class Elastic(str):
    """A prompt, or a part of one, whose comments were given the room the budget leaves, and which
    can be said again with less of it when it cannot be delivered
    (`adapters/agent/base.py::hand_over`). Still the text, for whoever only reads that."""

    #: the same text with at most so many bytes of comments past the ceilings they had before they
    #: shared the budget; `at(0)` is the text of before
    at: Callable[[int], str]

    def past(self) -> int:
        """How many bytes of comments past those ceilings it holds."""
        return max(size(self) - size(self.at(0)), 0)

    def within(self, limit: int, cost: Callable[[str], int]) -> str:
        """The text with its comments as long as `cost` of the whole allows under `limit`, and the
        text of before when nothing longer does, whether or not that one fits."""
        before = self.at(0)
        text, past, least = str(self), self.past(), cost(before)
        for _ in range(_TRIES):
            costs = cost(text)
            if costs <= limit:
                return text
            # what the words cost is not what they weigh (a quote is five bytes of a command
            # line), so the next try is taken from what these ones cost, and measured again
            past = past * max(limit - least, 0) // max(costs - least, 1) - _MARKS
            if past <= 0:
                return before
            text = self.at(past)
        return text if cost(text) <= limit else before


def _elastic(text: str, at: Callable[[int], str]) -> Elastic:
    made = Elastic(text)
    made.at = at
    return made


def elastic(render: Callable[[int | None], str]) -> Elastic:
    """`render(None)`, the comments in what the budget leaves; `render(most)` is `Elastic.at`."""
    return _elastic(render(None), render)


def joined(render: Callable[..., str], *parts: str) -> str:
    """`render(*parts)`, elastic when one of them is: the first one is served first."""
    whole = render(*parts)
    if not any(isinstance(p, Elastic) for p in parts):
        return whole

    def at(most: int) -> str:
        given = []
        for part in parts:
            if isinstance(part, Elastic):
                share = min(most, part.past())
                most -= share
                part = part.at(share)
            given.append(part)
        return render(*given)

    return _elastic(whole, at)
