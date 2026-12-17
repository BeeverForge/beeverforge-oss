"""A wait for a card that is not on the board yet, as a card's body says it (#487).

A front of a requirement's breakdown that builds on one that could not be filed is filed waiting on
it, named by its whole title under `## Waiting on`: there is no number to write. This is the ONE
place that section is written, read and taken out. `adapters/tracker/parse.py` reads the title as a
wait that names no card (`Ticket.waits_unread`), so every reader of what a card waits for holds the
card for it, and whatever settles the wait as a card (`authoring.with_depends_on`) takes the section
out: the number in the card's front matter is then the only thing that says it.

Pure: text in, text out.
"""

from __future__ import annotations

import re

#: The title ends at the closing quote BEFORE the sentence that follows it, so a title that itself
#: carries ” is read whole; `section` writes the title on one line.
_TITLE = re.compile(r"^## Waiting on[ \t]*\n+This card builds on “([^\n]+?)”, a part of ",
                    re.MULTILINE)
#: The section as it was written: its heading and its one paragraph, and the blank lines before it.
_SECTION = re.compile(r"\n*^## Waiting on[ \t]*\n+This card builds on “[^\n]+?”, a part of [^\n]*"
                      r"(?:\n(?!\n|## )[^\n]*)*\n*", re.MULTILINE)


def section(title: str) -> str:
    """The section a card of a breakdown ends with when it builds on a front of the same requirement
    that was not filed — `""` when it waits on none. It says on the card's face what it waits on,
    named whole, so nobody starts it on a foundation that is not there."""
    title = " ".join((title or "").split())
    if not title:
        return ""
    return (f"\n\n## Waiting on\n\nThis card builds on “{title}”, a part of the same requirement "
            f"that is not filed yet. Do not start it before that one is.")


def title_in(body: str) -> str:
    """The whole title of the front a card says it waits on (`section`) — `""` for a card that
    waits on none."""
    found = _TITLE.search((body or "").replace("\r\n", "\n"))
    return " ".join(found.group(1).split()) if found else ""


def without(body: str) -> str:
    """`body` without that section, every other line as it was."""
    if not title_in(body):
        return body
    text = body.replace("\r\n", "\n")
    out = _SECTION.sub(lambda m: "\n\n" if m.end() < len(text) else "", text, count=1)
    # A CARD WRITTEN WITH WINDOWS LINE ENDINGS KEEPS THEM: only the section goes
    whole = "\r\n" in body and "\n" not in body.replace("\r\n", "")
    return out.replace("\n", "\r\n") if whole else out


def settled(body: str, refs: list[str] | tuple[str, ...]) -> str:
    """`body` with the section `section` wrote — "a part … that is not filed yet. Do not start it
    before that one is." — said of the part's card instead, once it has one: `refs`. The sentence
    no longer opens "This card builds on", so no reader takes it for a wait in words
    (`title_in` is `""` of the result), and it is true of a card that is open, delivered or
    closed. With no `refs` the section is taken out (`without`). Every other line as it was."""
    title = title_in(body)
    cards = ", ".join(" ".join(str(r).split()) for r in refs or () if str(r).strip())
    if not title or not cards:
        return without(body)
    text = body.replace("\r\n", "\n")
    said = (f"\n\n## Built on\n\nThe part “{title}”, which this card builds on, is filed as "
            f"{cards}.")
    out = _SECTION.sub(lambda m: said + ("\n\n" if m.end() < len(text) else ""), text, count=1)
    whole = "\r\n" in body and "\n" not in body.replace("\r\n", "")
    return out.replace("\n", "\r\n") if whole else out


#: The whole title of a card whose title was shortened to fit the tracker's limit: the section a
#: card carries at the top of its body, under the front matter.
_WHOLE_TITLE = re.compile(r"^## Full title[ \t]*\n+([^\n]+)", re.MULTILINE)


def whole_title_section(whole: str, limit: int) -> str:
    """The section that keeps `whole`, the title a card was filed under in a shortened form because
    the tracker allows `limit` characters — `""` for a title that was not shortened. Written at the
    top of the card's body: the shortened title names the card, this one names the part."""
    whole = " ".join((whole or "").split())
    if not whole:
        return ""
    return (f"## Full title\n\n{whole}\n\nThe title of this card was shortened to fit the "
            f"tracker's limit of {limit} characters; this is the whole of it.\n")


def whole_title_in(body: str) -> str:
    """The whole title a card says it was shortened from (`whole_title_section`) — `""` for a card
    whose title was not shortened."""
    found = _WHOLE_TITLE.search((body or "").replace("\r\n", "\n"))
    if found is None:
        return ""
    return " ".join(found.group(1).split())


def as_titled(title: object) -> str:
    """A title as it is compared: spacing and case are not what names a front."""
    return " ".join(str(title or "").split()).casefold()
