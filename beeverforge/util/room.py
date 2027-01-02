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
from functools import cache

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


def newest_within(lines: list[str], room: int) -> int:
    """How many of the NEWEST `lines`, joined by a newline, fit in `room` bytes: all when they do,
    none when not even the last one does. A line is kept whole or left out, never cut."""
    spent, kept = 0, 0
    for line in reversed(lines):
        spent += size(line) + (1 if kept else 0)
        if spent > room:
            break
        kept += 1
    return kept


#: What stands where the beginning of a line was cut.
CUT = "… "


def end_within(line: str, room: int, *, lead: str = "") -> str:
    """The end of a `line` that does not fit in `room` bytes, marked as cut; "" where there is no
    room for any of it. `lead` is what the line opens with (who said it, and when), and is kept
    before the mark unless it would take more of the room than the words."""
    left = room - size(CUT)
    if left <= 0:
        return ""
    if size(lead) > left // 2:
        lead = ""
    words = line[len(lead):].encode("utf-8")[-(left - size(lead)):]
    return lead + CUT + words.decode("utf-8", errors="ignore")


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


#: How near the longest comments that can be delivered a search for them stops, in bytes.
_NEAR = 256


class Elastic(str):
    """A prompt, or a part of one, whose comments were given the room the budget leaves, and which
    can be said again with less of it when it cannot be delivered
    (`adapters/agent/base.py::hand_over`). Still the text, for whoever only reads that."""

    #: the same text with at most so many bytes of comments past the ceilings they had before they
    #: shared the budget, and nothing longer in their place; `at(0)` is the text of before, with
    #: whatever a long comment had left out
    at: Callable[[int], str]

    def past(self) -> int:
        """The least `at` needs to say this very text. NOT HOW MUCH LONGER IT IS THAN `at(0)`: a
        long instruction leaves out documents that `at(0)` takes back in, so the two can be near
        in length and the comment far past its ceiling."""
        said = str(self)
        if self.at(0) == said:
            return 0
        short, enough = 0, size(said)
        while enough - short > 1:
            most = (short + enough) // 2
            short, enough = (short, most) if self.at(most) == said else (most, enough)
        return enough

    def within(self, limit: int, cost: Callable[[str], int]) -> str:
        """The text with its comments as long as `cost` of the whole allows under `limit`, and the
        text of before when nothing longer does, whether or not that one fits."""
        if cost(self) <= limit:
            return str(self)
        text, most, over = None, 0, size(self)
        while over - most > _NEAR:
            longer = (most + over) // 2
            tried = self.at(longer)
            if cost(tried) <= limit:
                text, most = tried, longer
            else:
                over = longer
        return self.at(0) if text is None else text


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

    last = max(n for n, part in enumerate(parts) if isinstance(part, Elastic))
    past = cache(lambda n: parts[n].past())     # one per part, whatever the tries

    def at(most: int) -> str:
        given = []
        for n, part in enumerate(parts):
            if isinstance(part, Elastic):
                share = most if n == last else min(most, past(n))
                most -= share
                part = part.at(share)
            given.append(part)
        return render(*given)

    return _elastic(whole, at)
