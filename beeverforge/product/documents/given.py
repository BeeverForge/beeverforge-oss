"""A long document cut into the parts it is read in, to its end (#1270): the pass that makes its
record asks its reader for each (`documents/ingest.py`)."""

from __future__ import annotations


def parts(text: str, at_most: int) -> list[str]:
    """`text` in pieces of at most `at_most` characters, nothing lost: cut between paragraphs, else
    between lines, else between words, so that no sentence is split where it need not be."""
    out = []
    while len(text) > at_most:
        at = next((found + len(mark) for mark in ("\n\n", "\n", " ")
                   if (found := text.rfind(mark, at_most // 2, at_most - len(mark) + 1)) >= 0),
                  at_most)
        out.append(text[:at])
        text = text[at:]
    return [*out, text] if text else out


__all__ = ["parts"]
