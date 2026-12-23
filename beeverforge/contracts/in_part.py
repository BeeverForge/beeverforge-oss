"""AN ANSWER THAT HOLDS ONLY A PART OF WHAT WAS ASKED FOR SAYS SO ITSELF.

A board read that stopped early used to be a line in the log: the caller held a list like any
other and judged on it, so a card past the end was "not on the board", a title already there was
free and a count was short. The answer is still a list, or a map, so a reader that only walks it
is written as before; a reader that judges with the WHOLE of it asks `why_in_part` first."""

from __future__ import annotations

#: WHERE THE READ OF ONE WHOLE BOARD STOPS, in cards, on every row. Each row follows the vendor's
#: own pages to their end; this is only for an answer that does not end. It is not a setting: at a
#: second or so per hundred cards a read this long already takes minutes, and a project past it
#: shares its tracker with others and wants a scope (`scope_epic`, `scope_jql`), which the answer
#: says by being in part.
WHOLE_BOARD_MAX = 20_000


class ListInPart(list):
    """The first of a longer list. `why` says in a sentence how far it was read."""

    def __init__(self, items=(), *, why: str) -> None:
        super().__init__(items)
        self.why = why


class MapInPart(dict):
    """`ListInPart`, for a map."""

    def __init__(self, items=(), *, why: str) -> None:
        super().__init__(items)
        self.why = why


def why_in_part(answer: object) -> str:
    """Why `answer` is only a part of what was asked for; `""` for a whole one. Only the two types
    above count, so a test double's attributes never read as one."""
    return answer.why if isinstance(answer, (ListInPart, MapInPart)) else ""


def stopped_at(read: int, what: str = "cards") -> str:
    """The sentence of a read that ended before the end: how much was read."""
    return f"the first {read} {what} were read and there are more"


def list_of(items, why: str) -> list:
    """`items` as a list, in part when `why` says so."""
    return ListInPart(items, why=why) if why else list(items)


def map_of(items, why: str) -> dict:
    """`items` as a map, in part when `why` says so."""
    return MapInPart(items, why=why) if why else dict(items)


__all__ = ["WHOLE_BOARD_MAX", "ListInPart", "MapInPart", "list_of", "map_of", "stopped_at",
           "why_in_part"]
