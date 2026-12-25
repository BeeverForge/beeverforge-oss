"""A CARD'S TEXT IS WRITTEN OVER WHAT IS ON THE CARD, never over what its writer had read.

A card has many writers: a person who corrects it, the Tech Lead who answers a question on it, the
step that records what it waits for or which areas it touches. Each reads the text, makes its change
and gives the WHOLE text back; between the two another one wrote, and that change was gone with
nobody told. A model that rewrites a card takes a minute or more between its reading and its write.

So a writer gives the text it read and the text it made of it (`write`). What it changed, part by
part (a line of the front matter, a section), is put on the card as it is now, and every other part
stays as it is there. When somebody else changed the very part it changed, nothing is written and it
is told so (`CardChanged`): it was decided over a text that is no longer the card's."""

from __future__ import annotations

import re

#: How often a write is tried again when the card changed between the last reading and the write.
TRIES = 20

_KEY = re.compile(r"([A-Za-z_][\w-]*)\s*:")
_FENCE = re.compile(r"\s{0,3}(```+|~~~+)")
_EDGE = "---"
#: The parts that end in one line break, whatever comes after them.
_HEAD = ("front matter", "front matter ends")


class CardChanged(RuntimeError):
    """The part a writer changed was changed on the card since it was read. Nothing was written."""


def _parts(text: str) -> dict[tuple[str, int], str]:
    """The text in its parts, in order: each key of the front matter, what comes before the first
    section, each `## ` section. Joined they are the text."""
    out: dict[tuple[str, int], str] = {}
    lines, seen = text.splitlines(keepends=True), {}

    def begins(name: str) -> tuple[str, int]:
        seen[name] = seen.get(name, 0) + 1
        out[key := (name, seen[name])] = ""
        return key

    at = 0
    if lines and lines[0].strip() == _EDGE:
        end = next((n for n, ln in enumerate(lines[1:], 1) if ln.strip() == _EDGE), None)
        if end is not None:
            key = begins("front matter")
            for line in lines[:end]:
                found = _KEY.match(line)
                key = begins(f"key {found[1]}") if found else key
                out[key] += line
            out[begins("front matter ends")] = lines[end]
            at = end + 1
    key, fence = begins("before the sections"), ""
    for line in lines[at:]:
        mark = _FENCE.match(line)
        if mark and not fence:
            fence = mark[1][:3]
        elif mark and mark[1].startswith(fence):
            fence = ""
        elif not fence and line.startswith("## "):
            key = begins("section " + " ".join(line[3:].split()).casefold())
        out[key] += line
    return out


def _ends(text: str) -> str:
    """The blank lines a part ends with."""
    return text[len(text.rstrip()):]


def over(read: str, made: str, now: str) -> str:
    """What `made` changed of `read`, on the text as it is `now`. RAISES `CardChanged` when the
    same part was changed there too, to something else."""
    if now == read or made == now:
        return made
    was, mine, theirs = _parts(read), _parts(made), _parts(now)

    def same(a: str | None, b: str | None) -> bool:
        return (a or "").strip() == (b or "").strip()

    out, last = dict(theirs), None
    for key in (*mine, *(k for k in was if k not in mine)):
        had, wants, has = was.get(key), mine.get(key), theirs.get(key)
        if not same(had, wants) and not same(wants, has):
            if not same(had, has):
                raise CardChanged(f"{key[0]} was changed on the card since it was read")
            if wants is None:
                out.pop(key, None)
            elif key in out:
                out[key] = wants.rstrip() + _ends(has or "")
            else:                        # a part of its own: after the one it comes after in `made`
                order = list(out)
                at = order.index(last) + 1 if last in out else 0
                apart = "\n\n" if key[0].startswith("section ") else "\n"
                if last in out and out[last].strip():
                    out[last] = out[last].rstrip() + ("\n" if last[0] in _HEAD else apart)
                out = {k: wants.rstrip() + (apart if order[at:] else _ends(wants)) if k == key
                       else out[k] for k in (*order[:at], key, *order[at:])}
        last = key if key in out else last
    return "".join(out.values())


def write(tracker, ref: str, read: str, made: str, *, put=None) -> str:
    """Put what a writer made of the text it `read` on the card as it is now: what the card says
    after it. RAISES `CardChanged` with nothing written, and whatever the board raises. `put` is
    the board's write, when the text goes with something else (`card_home.take`)."""
    from beeverforge.adapters.abilities import TRACKER

    for _ in range(TRIES):
        card = tracker.get_ticket(str(ref).strip().lstrip("#"))
        now = str(getattr(card, "raw", "") or getattr(card, "body", "") or "")
        if (read or "").strip() and not now.strip():
            raise CardChanged("the card's text could not be read again, or was emptied meanwhile")
        whole = over(read or "", made or "", now)
        if whole == now:
            return now
        only_over = put or TRACKER.ask(tracker, "update_body_over")
        if only_over is None:
            tracker.update_body(ref, whole)
            return whole
        if only_over(ref, whole, instead_of=now):
            return whole
    raise CardChanged("the card was being changed by somebody else at each try")
