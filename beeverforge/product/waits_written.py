"""A wait a card cannot have is refused at every door that writes the card's text: the same rule,
the same words, and nothing written.

SEEN ON A DEPLOYMENT: three cards were made to wait in a line, the first for the second and the
second for the third, and the third was then asked to wait for the first. The product owner would
not propose it, the correction of the card's split refused it, and the start door held the cards of
a circle. The board's own edit of the card wrote it: the person typed the wait into the third
card's front matter, the edit compared the sections, wrote them, and the circle was on the board.
The rule (`module._a_wait_that_cannot_be`) was asked by the doors that write a wait as a field, and
by neither door that writes a card's text whole, where a wait is one line of its fence — so a card
opened with such a fence closed one too.

ONE QUESTION FOR A DOOR THAT WRITES A CARD'S TEXT AS IT WAS HANDED (`a_wait_refused`): what the text
adds to what the card waits for, judged by the one rule and refused in its words
(`voice.correction_refused`, "dependency"). Which writer of a card's text asks, and why every other
one need not, is a census (`tests/test_every_door_that_writes_a_wait_asks_the_one_rule.py`): a
writer added tomorrow fails it until it asks or says why.

ONLY WHAT THE TEXT ADDS IS JUDGED. A wait the card holds already — one that closes a circle too,
written on the vendor's own screen — is the start door's to hold and to say (`runtime/circles.py`):
an edit of the card's description is not refused for it, and the edit that takes it away is how a
person ends the circle. Words that name no card are no card: the start settles which they mean, and
that settling asks the rule (`unfiled_waits`).

THE BOARD IS READ ONLY WHEN THE TEXT ADDS A WAIT, and whole: a circle runs through any card. A board
that could not be read is not a board with no circle — the text is not written, and the person is
told to try again.

AND THE CARD BEING WRITTEN IS ON IT, AS IT WILL BE (`_as_written`). Seen on a test product: a card
waited on a part not filed yet, by the part's TITLE; a card was opened under that title, waiting
for the first, and the board showed the circle at once. The rule judged the new card as one nothing
could be waiting for, and the board it read held an edited card under its old title: a wait on a
title reaches the card that carries it only on the board's own reading (`circles.of_the_board`),
which never saw the card as it was about to be. So the board is judged with the card in it — its
number, or a key no card is spelled with for one not opened yet, its title and its text as written
— and every door that asks gets the circle through a title as it gets one through a number.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import NamedTuple

log = logging.getLogger("beeverforge.product.waits_written")


class Refused(NamedTuple):
    """Why a card's text was not written: the sentence a person reads, and whether it is because
    the board could not be read (`unread`), which is tried again rather than corrected."""

    said: str
    unread: bool = False


def added(before: str, after: str, *, default_repo: str = "") -> list[str]:
    """The cards `after` — a card's whole text — waits for that `before` does not, as `after`
    names them, each once and in its order. A card is the same card however it is spelled
    (`circles.key`); words that name no card are none of them."""
    from beeverforge.runtime import circles

    held = {circles.key(ref, default_repo) for ref in _cards_of(before)}
    out: dict[str, str] = {}
    for ref in _cards_of(after):
        out.setdefault(circles.key(ref, default_repo), ref)
    return [ref for key, ref in out.items() if key not in held]


def _cards_of(text: str) -> list[str]:
    """The cards a card's text says it waits for, read as every reader reads them. A fence that
    does not parse is no fence to any of them, so it waits for nothing here either."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.runtime.waits import waits_of

    if not str(text or "").strip():
        return []
    return [str(ref) for ref in waits_of(parse_ticket_body(id="", title="", body=text, repo=""))]


#: How the card being opened is keyed while it has no number: no card is ever spelled so.
NOT_OPENED = "(new)"


def a_wait_refused(number: str, before: str, after: str, *,
                   board: Callable[[], tuple[list, str]], default_repo: str = "",
                   named: str = "", title: str = "",
                   language: str | None = None) -> Refused | None:
    """Why `after` may not be written over `before` on the card `number` — None when it adds no
    wait, or only waits the card can have.

    `board` reads the board whole, `(tickets, error)`, and is called only when the text adds a
    wait. `number` is `""` for a card not opened yet; `title` is the card's title as it is being
    written (a new card's, or the one an edit gives it), which a card already on the board may wait
    on (`_as_written`); `named` is how the sentence names the card when it is not its number (a new
    card, by its title)."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.product.module import _a_wait_that_cannot_be
    from beeverforge.product.voice import correction_refused, wait_cannot_be

    new = added(before, after, default_repo=default_repo)
    if not new:
        return None
    who = named or number
    try:
        tickets, error = board()
    except Exception as exc:  # noqa: BLE001 — an unread board is said, never taken for an empty one
        tickets, error = [], str(exc) or type(exc).__name__
    if error:
        log.warning("BEEVERFORGE_WAIT_UNCHECKED card=%s waits=%s — the board could not be read to "
                    "judge them, so the text was not written (%s)", who, ",".join(new),
                    str(error)[:160])
        return Refused(correction_refused("dependency_unread", number=who, language=language,
                                          detail=", ".join(ref_label(r) or r for r in new)),
                       unread=True)
    from beeverforge.runtime import circles

    me = number or NOT_OPENED
    written = _as_written(tickets, me, title, after, default_repo=default_repo)
    bad = _a_wait_that_cannot_be(me, new, written, default_repo=default_repo, named=named,
                                 graph=circles.of_the_board(written, default_repo=default_repo))
    if not bad:
        return None
    log.info("BEEVERFORGE_WAIT_REFUSED card=%s — it cannot wait for %s", who, bad)
    return Refused(correction_refused("dependency", number=who, language=language,
                                      detail=wait_cannot_be(bad, language=language)))


def _as_written(tickets, number: str, title: str, after: str, *, default_repo: str = "") -> list:
    """`tickets` with the card `number` as it is being written: its title (`title`, else the one it
    has) and its text `after` — added when the board does not hold it yet."""
    from beeverforge.product.triage import Ticket
    from beeverforge.runtime import circles

    me = circles.key(number, default_repo)
    out, found = [], False
    for t in tickets or ():
        if circles.key(t.number, default_repo) != me:
            out.append(t)
            continue
        found = True
        out.append(Ticket(number=str(t.number), title=title or str(getattr(t, "title", "") or ""),
                          body=after, state=str(getattr(t, "state", "") or "open"),
                          state_reason=str(getattr(t, "state_reason", "") or ""),
                          column=str(getattr(t, "column", "") or "")))
    if not found:
        out.append(Ticket(number=number, title=title, body=after))
    return out
