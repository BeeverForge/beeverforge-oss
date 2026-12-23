"""THE STOP THAT WAITS WHILE A TURN RUNS, said to the turn that holds it.

SEEN IN USE. A notice's turn did its last act after 90 seconds and waited 25 minutes for a pipeline;
a red deploy and a stopped job of the same project were told to nobody meanwhile. A turn never waits
for what the platform can tell it later: the poller notes here, at every look while the turn runs,
which stop waits and since when, and the waits inside a turn (`techlead_tools.wait_for_checks`) read
it and give the turn back at once, saying which.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger("beeverforge.roles")

FILE = "waiting.json"
#: A note older than this was not renewed by a look: nothing is known to wait now.
FRESH = timedelta(minutes=5)


def note(at_home: Path, wake, first: Mapping[str, str], now: datetime) -> None:
    """Put down which stop waits (None: none does)."""
    path = at_home / FILE
    if wake is None:
        path.unlink(missing_ok=True)
        return
    stop = wake
    row = {"key": stop.key, "card": stop.card, "since": first.get(stop.key, now.isoformat()),
           "at": now.isoformat()}
    try:
        path.write_text(json.dumps(row), encoding="utf-8")
    except OSError as exc:
        log.warning("BEEVERFORGE_TECHLEAD_WAITING_NOT_NOTED %s (%s)", at_home.name, str(exc)[:120])


def clear(at_home: Path) -> None:
    (at_home / FILE).unlink(missing_ok=True)


def which(at_home: Path, now: datetime) -> str:
    """The stop that waits for this turn, said in a line; "" when none does (or the note is old)."""
    try:
        row = json.loads((at_home / FILE).read_text(encoding="utf-8"))
        if now - datetime.fromisoformat(row["at"]) > FRESH:
            return ""
    except (OSError, ValueError, KeyError):
        return ""
    where = f" (card #{row['card']})" if row.get("card") else ""
    return f"`{row.get('key')}`{where}, since {str(row.get('since'))[:16]}"


# ── what a turn stopped waiting for, which the platform tells it when it ends ───────────────────

AWAITED = "awaited:"
AWAITED_FILE = "awaited.jsonl"
#: A wait nobody came back to is forgotten after this long.
FORGOTTEN = timedelta(days=2)


def awaiting(at_home: Path, card: str, pr: str, now: datetime) -> None:
    """A turn gave up waiting for the checks of `pr`: the platform tells it when they end, once."""
    try:
        with (at_home / AWAITED_FILE).open("a", encoding="utf-8") as out:
            out.write(json.dumps({"card": str(card), "pr": pr, "at": now.isoformat()}) + "\n")
    except OSError as exc:
        log.warning("BEEVERFORGE_TECHLEAD_WAIT_NOT_KEPT %s (%s)", at_home.name, str(exc)[:120])


def ended(project, at_home: Path, now: datetime) -> list:
    """The wakes of the waits whose checks have ended since, read from the disk, so that a worker
    that went away loses none. A wake is told once: `quiet`, so no person is told if the session
    finds nothing to do about it."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.roles.wakes import Wake

    try:
        rows = [json.loads(x) for x in (at_home / AWAITED_FILE).read_text(
            encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return []
    # ONE FOR EACH CHANGE, the last: it waited twice for the same checks, and they end once
    rows = list({(r["card"], r["pr"]): r for r in rows
                 if now - datetime.fromisoformat(r["at"]) < FORGOTTEN}.values())
    if not rows:
        return []
    forge = build_forge(project)
    out = []
    for row in rows:
        try:
            state = str(forge.pr_ci_status(pr=row["pr"]))
        except Exception as exc:  # noqa: BLE001 — said; asked again at the next look
            log.info("could not read the checks of %s (%s)", row["pr"], str(exc)[:120])
            continue
        if state == "pending":
            continue
        out.append(Wake(
            key=f"{AWAITED}{row['card']}:{row['at']}", card=str(row["card"]), quiet=True, most=1,
            text=(f"The checks of the change of card #{row['card']} that you stopped waiting for "
                  f"have ended: {state}. Read them with `look` and go on from there.")))
    return out
