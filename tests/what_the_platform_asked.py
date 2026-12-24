"""The platform's "did it work?" as a conversation's record keeps it: the line, and what it asked.

A yes or a no answers what was last asked of the person in that conversation
(`product/last_asked.py`), so a test that answers a delivery has to have been asked about it there,
as the person was."""

from __future__ import annotations

from beeverforge.memory import transcript
from beeverforge.product import last_asked


def asked_here(project, subject: str, thread: str) -> None:
    """The platform asked, in `thread`, whether the delivery (or the release) `subject` worked."""
    transcript.record(project, thread=thread, role="agent", text="Did you get to check it?",
                      asks=last_asked.mark(last_asked.ACCEPTANCE, subject))


__all__ = ["asked_here"]
