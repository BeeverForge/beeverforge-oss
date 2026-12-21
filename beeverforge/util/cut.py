"""A text kept to its first characters, with the cut said where it was made (#1298).

A text cut with nothing saying so reads as the whole one: whoever reads it, a person or an agent,
takes what is not there for what was never written. The mark stands at the cut, gives both lengths,
and says what to do about the rest. The forge's diffs and logs have marks of their own
(`adapters/forge/base.py`), which other code reads back.
"""
from __future__ import annotations


def cut_mark(what: str, total: int, shown: int, rest: str = "") -> str:
    """The line that says `what` was cut: its length, how much is shown, and about the `rest`."""
    said = f"{what} was cut here: {total:,} characters in total, the first {shown:,} shown."
    return f"[... {said}{' ' + rest if rest else ''}]"


def first_of(text: str, most: int, what: str, rest: str = "") -> str:
    """The first `most` characters of `text` and the mark, or `text` itself when it fits."""
    if len(text) <= most:
        return text
    return f"{text[:most]}\n\n{cut_mark(what, len(text), most, rest)}"
