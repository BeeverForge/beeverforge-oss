"""The mark the platform writes on what it says, so a login is not the only proof (#1471).

Where the bot's credential is a person's own token, the platform's comments and that person's carry
one login. The vendor rows that write a comment or a review sign it (`signed`); the rows that read
one take the signature off and say it was there (`TicketComment.marked`).

THE MARK ALONE PROVES NOTHING: anybody can paste it. A text is the platform's when its author is
the bot's login, or the credential itself wrote it, AND it carries the mark.

WHAT WAS WRITTEN BEFORE THE MARK carries none, so a login the deployment names as its bot's is
still taken alone for what is older than `MARKED_SINCE`."""

from __future__ import annotations

from datetime import UTC, datetime

#: Invisible where markdown is rendered; a line of text where it is not.
MARK = "<!-- beeverforge:platform -->"

#: From when the platform's comments carry the mark: the first release that writes it, never a
#: deployment's upgrade. Anything the platform posted unsigned after it reads as the login's
#: person's.
MARKED_SINCE = datetime(2026, 12, 25, tzinfo=UTC)


def signed(text: str) -> str:
    """`text` as the platform posts it. Nothing is added to nothing, and nothing twice."""
    if not str(text or "").strip() or carries(text):
        return text
    return f"{text}\n\n{MARK}"


def carries(text: str) -> bool:
    """Whether `text` ENDS with the mark: a quoted one in the middle of a reply is not a
    signature."""
    return str(text or "").rstrip().endswith(MARK)


def unsigned(text: str) -> str:
    """`text` as it was before `signed`."""
    if not carries(text):
        return text
    body = str(text).rstrip()[:-len(MARK)]
    for _ in range(2):
        body = body.removesuffix("\n").removesuffix("\r")
    return body


def older_than_the_mark(at: str) -> bool:
    """Whether what was written at `at` may predate the mark. A time that cannot be read may."""
    try:
        when = datetime.fromisoformat(str(at or "").replace("Z", "+00:00"))
    except ValueError:
        return True
    return (when if when.tzinfo else when.replace(tzinfo=UTC)) < MARKED_SINCE
