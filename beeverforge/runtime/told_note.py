"""What a job says of its stop, as it is told outside the engine: with every credential withheld.

The workflow writes it: the note, the failure behind it, the question it asks and the stop as data
(`contracts/stop.py`). A tool that failed quotes its own command line, an agent quotes what it read,
and the workflow cannot scrub them: that reads this process's secrets, which a replay must not. So
whoever reads them first does, ALL THROUGH `the_park_told`: `view._as_told` for what a front end is
given, `activities._as_told` for what the worker writes on a card, in a journal and in a channel and
for what it asks a model, `lifecycle/handed_back.py` for what a box hands back.

NEVER IMPORTED BY THE WORKFLOW, which loads `failure_evidence`: what is kept here is kept behind a
lock, and the engine's sandbox refuses one.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from os.path import commonprefix

from beeverforge.product.model import WITHHELD_CREDENTIAL, _secrets_of_this_process
from beeverforge.runtime.failure_evidence import UNREAD, as_typed
from beeverforge.util.bounded import BoundedDict
from beeverforge.util.cut import at_a_word

log = logging.getLogger(__name__)

#: Where a text says that it was cut: `cut.at_a_word`'s mark, or the sentence of `cut.line_of`.
_CUT = re.compile(r"(…|\s+(?=\[\.\.\. [^\[\]]* was cut here: ))")
#: What a cut word is completed with, to ask whether it may be the front of a credential: enough
#: letters and digits for every shape the scrub reads by its length.
_THE_REST = "A1" * 20
#: …and what ends a user in an address, or a value that was opened with a quote.
_ENDS = ("@h/", '"', "'", "`")
#: The fewest characters of a secret this process holds that are read as the front of it.
_A_FRONT = 4
#: What was told of a note and its failure, by their text (`the_reason_told`).
_told: BoundedDict[tuple[str, str], tuple[str, str]] = BoundedDict(2000)


async def told(note: object, failure: object = "") -> tuple[str, str]:
    """`the_reason_told`, for an event loop: on a thread, and with none for a text told before, or
    for no text."""
    try:
        return _told_before(note, failure)
    except KeyError:
        return await asyncio.to_thread(the_reason_told, note, failure)


async def park_told(park: dict) -> dict:
    """`the_park_told`, for an event loop, on the terms of `told`."""
    try:
        return the_park_told(park, _told_before)
    except KeyError:
        return await asyncio.to_thread(the_park_told, park)


def _told_before(note: object, failure: object = "") -> tuple[str, str]:
    """`the_reason_told` from what is kept, and no text for none. Raises `KeyError` for a text that
    was not told before: nothing is cleaned here."""
    key = str(note or ""), str(failure or "").strip()
    return _told[key] if any(key) else key


def the_reason_told(note: object, failure: object = "") -> tuple[str, str]:
    """`(note, failure)` of a job as they are told outside the engine, every credential withheld.
    Reads this process's secrets, files included, so it is called on a thread.

    THE NOTE QUOTES THE FRONT OF THE FAILURE, CUT, and half a credential has no shape. So the quote
    is made again from the failure once that is clean. Where the note has no failure beside it, or
    one whose own start was dropped, a word that a cut ended is withheld when it may be the front of
    a credential (`_no_half`). WHAT REMAINS: the first three characters of a secret known only by
    its value, and a cut that nothing marks.

    ONCE FOR EACH TEXT: the job list is read every two seconds. The cost: a text told before this
    process held a secret goes on as it was told, until the process starts again. A text that could
    not be scrubbed is withheld whole and asked again."""
    key = str(note or ""), str(failure or "").strip()
    if (known := _told.get(key)) is not None:
        return known
    # the mark of a start that was dropped stays, whatever is withheld right after it
    dropped = "…" if key[1].startswith("…") else ""
    whole = str(as_typed(key[1].removeprefix("…"))) if key[1] else ""
    try:
        before, quote, after = _quoted_again(key[0], key[1], dropped + whole)
        said = str(as_typed(_no_half(before) + quote + _no_half(after)))
    except Exception as exc:  # noqa: BLE001 — withheld whole, never passed through unread
        log.warning("a job's note could not be scrubbed, so it is withheld whole (%s)",
                    str(exc)[:120])
        said = UNREAD
    if UNREAD not in (said, whole):
        _told[key] = said, dropped + whole
    return said, dropped + whole


def the_park_told(park: dict, tell: Callable[..., tuple[str, str]] = the_reason_told) -> dict:
    """What a job that waits answers (`awaiting_action`, `awaiting_merge`), a job's result, or what
    an activity is handed of a stop, as it is told: its note, the failure behind it, the question it
    asks, whose context quotes the same errors, and the stop as data. Called on a thread, for
    `the_reason_told`'s reason.

    EVERY VALUE OF THE STOP'S DATA, WHATEVER ITS NAME: a question is an agent's, a command and a
    check are a project's, and a name added later is cleaned from its first day. The rest of the
    entry is closed words and numbers, which decide what is done next, and stays as it is."""
    note, failure = tell(park.get("note"), park.get("failure"))
    out = {**park, **({"note": note} if park.get("note") else {}),
           **({"failure": failure} if park.get("failure") else {})}
    if isinstance(asks := park.get("decision"), dict):
        out["decision"] = {**asks, **{name: tell(asks[name])[0]
                                      for name in ("question", "context") if asks.get(name)}}
    stop = park.get("stop")
    if isinstance(stop, dict) and isinstance(data := stop.get("data"), dict):
        out["stop"] = {**stop, "data": {name: tell(said)[0] if isinstance(said, str) else said
                                        for name, said in data.items()}}
    return out


def _quoted_again(note: str, failure: str, clean: str) -> tuple[str, str, str]:
    """`note` as what stands before its quote of `failure`'s front, the quote taken from `clean` at
    the length it had, and what stands after. `(note, "", "")` where it quotes none of it."""
    line, clean = " ".join(failure.split()), " ".join(clean.split())
    at = note.find(line[:40]) if line else -1
    if at < 0 or clean == UNREAD:
        return note, "", ""
    size = len(commonprefix([note[at:], line]))
    if size == len(line):
        return note[:at], clean, note[at + size:]
    if not note.startswith("…", at + size):
        return note, "", ""         # it goes on in words that are not the failure's
    quote = at_a_word(clean, size + 1)
    # the mark is kept whole: cut, it does not say what it stands for
    for mark in re.finditer(re.escape(WITHHELD_CREDENTIAL), clean):
        if mark.start() < len(quote) - 1 < mark.end():
            quote = clean[:mark.end()] + ("…" if mark.end() < len(clean) else "")
    return note[:at], quote, note[at + size + 1:]


def _no_half(text: str) -> str:
    """`text` with each word that a cut ended withheld when it may be the front of a credential.
    AN ADDRESS CUT BEFORE ITS PATH IS WITHHELD TOO: `https://name…` may be a user and may be a
    host, and nothing in it says which."""
    pieces = _CUT.split(text)       # what was kept, the mark, what was kept, the mark, …
    if len(pieces) == 1:
        return text
    secrets = _secrets_of_this_process()
    for i in range(0, len(pieces) - 1, 2):
        if pieces[i] and not pieces[i][-1].isspace() and not pieces[i].endswith(
                WITHHELD_CREDENTIAL):
            pieces[i] = _its_last_word_told(pieces[i], secrets)
    return "".join(pieces)


def _its_last_word_told(front: str, secrets: list[str]) -> str:
    """`front`, its last word withheld when it is the front of one of `secrets`, or of a shape the
    scrub knows once the word is whole."""
    for secret in secrets:
        for n in range(min(len(secret), len(front)), _A_FRONT - 1, -1):
            if front.endswith(secret[:n]):
                return front[:-n] + WITHHELD_CREDENTIAL
    for end in _ENDS:
        whole = str(as_typed(front + _THE_REST + end))
        if _THE_REST not in whole and whole != UNREAD:
            return whole.removesuffix(end)
    return front
