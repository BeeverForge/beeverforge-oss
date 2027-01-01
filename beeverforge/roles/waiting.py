"""WHAT THE ROLE PROPOSED AND THE PERSON HAS NOT YET AGREED TO: one row for each (record 0066).

A row is the requirement exactly as `requirement do: write` takes it, kept under an id of its own
(random, never made from words) until it is agreed, dropped by the person's word, or replaced by
other terms the role proposes FOR IT. No clock, no slot, no lapse, no notice: proposing never
touches any other row. `confirm` is given the ids the person agreed to, and nothing here reads what
they wrote.

SEALED UNTIL THEIR YES (ADR-0070): what a row proposes (`draft`) and what was heard of what it
touches (`heard`) are still the conversation, so they rest sealed with its key. What finds a row
(its id, whose it is, where and when, its state) stays readable."""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import time
from datetime import UTC, datetime

from beeverforge.memory import sealed
from beeverforge.roles import at_rest, places

WAITS, DONE, DROPPED = "waits", "done", "dropped"

#: What of a row is the words themselves.
_WORDS = ("draft", "heard")


def _dir(project):
    return places.shelf(project) / "waiting"


@contextlib.contextmanager
def _locked(project):
    _dir(project).mkdir(parents=True, exist_ok=True)
    with places.lock_of(_dir(project) / ".lock").held(timeout=places.RECORD_LOCK_SECONDS):
        yield


def _write(project, row: dict) -> None:
    path = _dir(project) / f"{row['id']}.json"
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(row, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(path)


def _sealed(project, conversation: str, name: str, value):
    """`value` as the row's file keeps it."""
    if not value or not conversation or not sealed.sealing_on():
        return value
    return sealed.seal(project, at_rest.key_of(conversation),
                       json.dumps(value, ensure_ascii=False, default=str), place=f"waiting.{name}")


def _opened(project, row: dict) -> dict:
    """`row` as it was proposed. RAISES `sealed.Unopenable` when its conversation's key is gone,
    and `sealed.NoInstallationKey` when no key can be had, which is not a row that is not there."""
    held = {n: row[n] for n in _WORDS if isinstance(row.get(n), str) and sealed.is_sealed(row[n])}
    if not held:
        return row
    opener = sealed.Opener(project, at_rest.key_of(str(row.get("conversation", ""))))
    return {**row, **{n: json.loads(opener.text(value, place=f"waiting.{n}"))
                      for n, value in held.items()}}


def _read(project, row_id: str) -> dict | None:
    """The row as its file keeps it: what a change is made to."""
    try:
        return json.loads((_dir(project) / f"{row_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _every(project) -> list[dict]:
    """Every row that reads and opens."""
    out = []
    for path in _dir(project).glob("S*.json") if _dir(project).is_dir() else ():
        try:
            out.append(_opened(project, json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError, sealed.Unopenable):
            continue
    return out


def _bare(value) -> bool:
    return bool(value) and not (isinstance(value, str) and sealed.is_sealed(value))


def words_at_rest(project) -> list[tuple[str, str, bool]]:
    """Every row that holds words: its id, its conversation, and whether any rests readable.
    Writes nothing. RAISES when a row cannot be read."""
    out = []
    for path in sorted(_dir(project).glob("S*.json")) if _dir(project).is_dir() else ():
        row = json.loads(path.read_text(encoding="utf-8"))
        if any(row.get(n) for n in _WORDS):
            out.append((path.stem, str(row.get("conversation", "")),
                        any(_bare(row.get(n)) for n in _WORDS)))
    return out


def seal_row(project, row_id: str) -> None:
    """A row written readable, sealed. RAISES, leaving it as it is, when it cannot be."""
    with _locked(project):
        row = _read(project, row_id)
        if row is None:
            return
        conversation = str(row.get("conversation", ""))
        made = {n: _sealed(project, conversation, n, row[n])
                for n in _WORDS if _bare(row.get(n))}
        if not conversation or not all(sealed.is_sealed(value) for value in made.values()):
            raise sealed.SealError("no conversation to seal it with, or sealing is off")
        if _opened(project, {**row, **made}) != _opened(project, row):
            raise sealed.SealError("a sealed row did not read back")
        _write(project, {**row, **made})


def put(project, *, person: str, conversation: str, message: str, draft: dict,
        heard: dict | None = None) -> dict:
    """A proposal kept, not yet shown: `shown` becomes true when the turn ends with the role's own
    words sent to the person (`mark_shown`). `heard` is what their yes touches as it is now, for
    the write to be held against (`new_text.Does.read`)."""
    row = {"id": "S" + secrets.token_hex(3), "person": person, "conversation": conversation,
           "message": message, "at": time.time(), "shown": False, "draft": draft, "heard": heard,
           "state": WAITS, "outcome": ""}
    with _locked(project):
        _write(project, {**row, **{n: _sealed(project, conversation, n, row[n]) for n in _WORDS}})
    return row


def get(project, row_id: str) -> dict | None:
    row = _read(project, row_id)
    try:
        return None if row is None else _opened(project, row)
    except (ValueError, sealed.Unopenable):
        return None


def waiting(project, person: str, conversation: str) -> list[dict]:
    """The rows that wait for this person here, oldest first."""
    out = [row for row in _every(project)
           if row.get("state") == WAITS and row.get("person") == person
           and row.get("conversation") == conversation]
    return sorted(out, key=lambda r: r["at"])


def of_person(project, person: str) -> tuple[list[dict], bool]:
    """`(the rows that wait for this person's yes, wherever they were proposed, oldest first;
    whether every row was read)`. One that cannot be read could be theirs, so the list is then not
    all there is, and whoever shows it says so."""
    out, whole = [], True
    for path in _dir(project).glob("S*.json") if _dir(project).is_dir() else ():
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            if row["state"] == WAITS and row["person"] == person:
                row = _opened(project, row)
                at = datetime.fromtimestamp(float(row["at"]), UTC).timestamp()     # a real time
                out.append({**row, "at": at, "draft": dict(row["draft"]),
                            "conversation": "" + row["conversation"]})      # text, or unread
        except (OSError, OverflowError, ValueError, KeyError, TypeError,  # not ours: unread too
                sealed.Unopenable):
            whole = False
    return sorted(out, key=lambda r: r["at"]), whole


def settle(project, row_id: str, state: str, outcome: str = "") -> None:
    with _locked(project):
        row = _read(project, row_id)
        if row is not None and row.get("state") == WAITS:
            _write(project, {**row, "state": state, "outcome": outcome})


def to_be_heard_again(project, row_id: str, *, message: str, heard: dict) -> None:
    """What `row_id` touches changed since they heard it: kept, and heard only when the turn that
    answers `message` tells them, so that only a later message of theirs can agree to it."""
    with _locked(project):
        row = _read(project, row_id)
        if row is not None and row.get("state") == WAITS:
            _write(project, {**row, "message": message, "shown": False,
                             "heard": _sealed(project, str(row.get("conversation", "")), "heard",
                                              heard)})


def mark_shown(project, message: str, at: float | None = None) -> None:
    """The turn that answered `message` ended with the role's own words sent: what it proposed was
    heard."""
    with _locked(project):
        for path in _dir(project).glob("S*.json"):
            row = _read(project, path.stem)    # a damaged file does not fail the turn's end
            if row and row.get("message") == message and not row.get("shown"):
                _write(project, {**row, "shown": True, "shown_at": at or time.time()})


def others(project, person: str, conversation: str) -> list[dict]:
    """What waits for anybody else's yes (or in another conversation): the role knows it and stays
    coherent, and says no more than that something similar is being prepared."""
    return [row for row in _every(project)
            if row.get("state") == WAITS and row.get("conversation") != conversation]


def told(desk) -> str:
    """What waits for this person's yes here, for the role at each message: the id, the title, and
    when it was kept."""
    rows = waiting(desk.project, desk.person, desk.conversation)
    if not rows:
        return ""
    lines = [f"- `{row['id']}` {row['draft'].get('title', '')} "
             f"({time.strftime('%Y-%m-%d %H:%M', time.gmtime(row['at']))} UTC)" for row in rows]
    return ("KEPT FOR THEIR YES, nothing written yet:\n" + "\n".join(lines)
            + "\nWhen this message agrees to some or all of them, call `confirm` with their ids; "
              "when it does not, do not. A question, a doubt, a condition or a \"later\" is no "
              "yes; "
              "when you are not sure, ask them in a few words.")


def heard_whole(row: dict, person: str, conversation: str) -> bool:
    """Whether `person`, in `conversation`, may hear `row` whole: the same conversation, or
    the same person in a private conversation of theirs while in one. In a room only what was said
    in that room; anybody else, only that something similar is being prepared."""
    from beeverforge.product.conversation import is_private

    if row.get("conversation") == conversation:
        return True
    return (row.get("person") == person and is_private(row.get("conversation", ""))
            and is_private(conversation))


def forget(project, conversation: str) -> int:
    """A deleted conversation takes with it what waited in it, terms and all."""
    gone = 0
    with _locked(project):
        for path in _dir(project).glob("S*.json"):
            row = _read(project, path.stem)
            if row and row.get("conversation") == conversation:
                path.unlink(missing_ok=True)
                gone += 1
    return gone
