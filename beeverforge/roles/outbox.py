"""WHAT IS ASKED OF THE TECH LEAD, kept so a lost worker cannot lose it (#1276, ADR-0061, 0067).

A hand-over to the Tech Lead, or the preparing of a requirement's work after a yes, is started IN
THE TOOL, at once, under an id of its own, and is one row from the moment it has begun:

  begun    started on the engine (its id makes a second start the same one)
  ended    done and told
  let go   not done, with the reason: refused, withdrawn, told as not made

An act is done now and said as done, or it failed and is said as failed, and nothing of it goes on
by itself. The one thing that does: a row `begun` whose worker was lost is started again, ONCE,
under its own id, by the hourly round (`pump`). A person who says "leave it" changes the row, and
the Tech Lead's writing reads it before it files and before it queues (`stopped`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time

from beeverforge.roles import places

log = logging.getLogger("beeverforge.roles")

BEGUN, ENDED, LET_GO = "begun", "ended", "let go"
BREAKDOWN, HANDED = "breakdown", "handed"
#: A `begun` row is the hourly round's only when it is older than this: the engine has had its time.
OWED_AFTER = 300.0


def _dir(project):
    return places.shelf(project) / "outbox"


def _file(project, row_id: str):
    return _dir(project) / (hashlib.sha256(row_id.encode()).hexdigest()[:24] + ".json")


def breakdown_id(project, number: int) -> str:
    from beeverforge.runtime.temporal.io import breakdown_workflow_id

    return breakdown_workflow_id(getattr(project, "name", "") or str(project), int(number))


def _write(project, row: dict) -> None:
    path = _file(project, row["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(row, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(path)


def get(project, row_id: str) -> dict | None:
    try:
        return json.loads(_file(project, row_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def rows(project, *, state: str = "") -> list[dict]:
    out = []
    for path in sorted(_dir(project).glob("*.json")) if _dir(project).is_dir() else ():
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not state or row.get("state") == state:
            out.append(row)
    return out


def move(project, row_id: str, state: str, *, why: str = "", **changes) -> dict | None:
    """THE ONE FUNCTION THAT MOVES A ROW. None when there is none. A row that ended or was let go
    stays so: nothing moves it back."""
    row = get(project, row_id)
    if row is None and state == ENDED:      # told by a worker that was never given a row
        row = {"kind": HANDED, "id": row_id, "since": time.time(), "why": ""}
    if row is None or row.get("state") in (ENDED, LET_GO) and state != row.get("state"):
        return row
    row = {**row, **changes, "state": state, "why": why or row.get("why", "")}
    try:
        _write(project, row)
    except OSError:
        log.error("BEEVERFORGE_ROLE_OUTBOX_NOT_WRITTEN project=%s id=%s",
                  getattr(project, "name", "?"), row_id, exc_info=True)
    return row


def let_go(project, row_id: str, why: str) -> dict | None:
    return move(project, row_id, LET_GO, why=why)


def begin_anew(project, row: dict) -> None:
    """A person asks again for what ended, failed or was taken back: its row begins anew."""
    if (get(project, row["id"]) or {}).get("state") != BEGUN:      # …one that runs goes on as it is
        _write(project, {"since": time.time(), "why": "", **row, "state": BEGUN})


def stopped(project, row_id: str) -> bool:
    """Whether a person took it back: the Tech Lead's writing reads this before it files and before
    it queues, and stops."""
    row = get(project, row_id)
    return bool(row and row.get("state") == LET_GO)


# ── beginning ───────────────────────────────────────────────────────────────────────────────────

def start(project, row: dict) -> str:
    """THE ONE START, now: `begun` (the row is written only then, and started on the engine under
    its id), or what refused: `waits` (the product has no code yet: said by the breakdown), `let
    go` (its requirement stands no more) or `failed` (the engine did not answer: nothing is kept,
    and whoever asks again tries again)."""
    from beeverforge.product import breaking, engine
    from beeverforge.product.module import ProductModule
    from beeverforge.roles import handing, prepared

    try:
        if row["kind"] == BREAKDOWN:
            module = ProductModule(project, via="api")
            try:
                gone = prepared.standing(module, int(row["number"]))
            finally:
                engine.release(module)
            if gone:
                return LET_GO
            how = breaking.start_now(
                project, int(row["number"]), actor=row.get("actor", ""), asked_for=False,
                conversation=row.get("conversation", ""), room=row.get("room", ""),
                requester=row.get("requester", ""), language=row.get("language", ""),
                for_the_tech_lead=row.get("for_the_tech_lead", ""), build=bool(row.get("build")))
            if how == breaking.WAITS:
                return "waits"
        else:
            how = handing.start_now(project, row["order"])
    except Exception:  # noqa: BLE001 — said as failed by whoever asked
        log.error("BEEVERFORGE_ROLE_OUTBOX_START_FAILED project=%s id=%s",
                  getattr(project, "name", "?"), row.get("id"), exc_info=True)
        return "failed"
    _write(project, {"tries": 0, "since": time.time(), "why": "", **row, "state": BEGUN,
                     "running": how in (breaking.RUNNING, handing.RUNNING)})
    # THE TURN HAS WRITTEN from here: a stop or the turn's time never says "nothing was recorded"
    from beeverforge.product import stop

    stop.wrote()
    return BEGUN


def pump(project, *, now: float | None = None) -> list[str]:
    """A ROW `begun` WHOSE WORKER WAS LOST is started again, ONCE, under its own id; one held behind
    a breakdown that runs waits. A second start that fails is let go, and whoever asked is told.
    One whose requirement stands no more, or whose product has no code yet, did not fail: asking
    again would start nothing, so nobody is asked to."""
    from beeverforge.product.breaking import holds, with_its_build

    now, began = time.time() if now is None else now, []
    for row in rows(project):
        if row.get("state") != BEGUN or row.get("restarted") or now - float(
                row.get("since") or 0) < OWED_AFTER or holds(project, row):
            continue
        move(project, row["id"], BEGUN, restarted=True)
        how = start(project, {**with_its_build(project, row), "restarted": True})
        if how == BEGUN:
            began.append(row["id"])
        elif how == LET_GO:
            let_go(project, row["id"], "its requirement stands no more")
        elif how == "waits":
            let_go(project, row["id"], "the product has no code yet")
        else:
            let_go(project, row["id"], "the engine did not answer twice")
            from beeverforge.roles import prepared

            prepared.never_began(project, row)
    return began
