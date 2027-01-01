"""A text kept to its first characters, with the cut said where it was made (#1298).

A text cut with nothing saying so reads as the whole one: whoever reads it, a person or an agent,
takes what is not there for what was never written. The mark stands at the cut, gives both lengths,
and says what to do about the rest. The forge's diffs and logs have marks of their own
(`adapters/forge/base.py`), which other code reads back.
"""
from __future__ import annotations

import re


def cut_mark(what: str, total: int, shown: int, rest: str = "") -> str:
    """The line that says `what` was cut: its length, how much is shown, and about the `rest`."""
    said = f"{what} was cut here: {total:,} characters in total, the first {shown:,} shown."
    return f"[... {said}{' ' + rest if rest else ''}]"


def first_of(text: str, most: int, what: str, rest: str = "") -> str:
    """The first `most` characters of `text` and the mark, or `text` itself when it fits."""
    if len(text) <= most:
        return text
    return f"{text[:most]}\n\n{cut_mark(what, len(text), most, rest)}"


def at_a_word(text: str, most: int) -> str:
    """`text` in at most `most` characters: cut between two words, with "…" where it was.

    NEVER INSIDE A WORD: a job's reason ended "Unable to find image 'beeverforge-…", and the name
    was the answer. Half a name, a path or an address reads as another one. A TEXT WITH NO WORDS TO
    CUT BETWEEN (a JSON body, an address as long as the line) is cut where the room ends: going
    back to the word before would give up more than half of the room, and say less than the half."""
    if len(text) <= most:
        return text
    room = max(1, most - 1)
    kept = text[:room]
    if not text[room].isspace() and (word := re.search(r"\s\S*$", kept)):
        kept = kept[:word.start()] if word.start() * 2 >= room else kept
    return kept.rstrip() + "…"


#: A mark `line_of` wrote, at the end of its line.
_MARKED = re.compile(r" \[\.\.\. [^\[\]]* was cut here: [\d,]+ characters in total, "
                     r"the first [\d,]+ shown\.\]$")


def line_of(text: str, most: int, what: str) -> str:
    """`first_of` for a text that stays one line. A text cut here before, at this bound or a
    smaller one, is handed back as it is: cut again, it would lose its mark."""
    said = _MARKED.search(text)
    if len(text) <= most or (said and said.start() <= most):
        return text
    return f"{text[:most]} {cut_mark(what, len(text), most)}"


def line_within(text: str, most: int, what: str) -> str:
    """`line_of` for a record that holds no more than `most` characters: the mark is inside it."""
    if len(text) <= most:
        return text
    room = most - len(cut_mark(what, len(text), most)) - 1
    return f"{text[:room].rstrip()} {cut_mark(what, len(text), room)}"


def last_lines(text: str, most: int) -> str:
    """An output in at most `most` lines: its last ones, headed, where some were left out, by how
    many."""
    lines = text.splitlines()
    if len(lines) <= most:
        return "\n".join(lines)
    shown = most - 1
    said = f"[... {len(lines) - shown:,} earlier lines were cut here: the last {shown} are shown.]"
    return "\n".join([said, *lines[-shown:]])


#: What ends a person's words, or the Tech Lead's, that did not fit a record: the reader is told it
#: was cut. It names no place for the rest: an answer given on a card is whole on the card, one
#: given in a conversation is whole there, and the Tech Lead's own is kept nowhere past its bound.
CUT_MARK = " … [cut here: the text was longer]"


def kept(text, limit: int) -> str:
    """A text with its spaces folded, whole up to `limit`; past it, cut WITH `CUT_MARK` inside the
    limit, so keeping what was kept already changes nothing (and a text the previous release cut
    with no mark loads as it is). A space just before the cut goes: the next fold would take it."""
    folded = " ".join(str(text or "").split())
    if len(folded) <= limit:
        return folded
    return folded[:limit - len(CUT_MARK)].rstrip() + CUT_MARK
