"""WHAT EVERY SESSION SHARES, whichever role it is (ADR-0061): the name it is known by between two
messages, one turn at a time, the harness beside its tools, and the ground it reads.

The product role is one session per conversation (`session.py`), the tech lead one per project
(`techlead_session.py`). What differs is who speaks to them, what they are told and what their hands
can do. How a session is opened, gone on with, lost and opened again, ended, and paid for is the
same, and is here once.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import json
import logging
import os
import shutil
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.adapters.agent.base import SessionLost, SessionTurn, final_text
from beeverforge.locks import Waited
from beeverforge.roles import places
from beeverforge.roles.desk import Desk
from beeverforge.roles.hands import Hands
from beeverforge.roles.tool import Tool

log = logging.getLogger("beeverforge.roles")

#: How long one turn of a session may take, in seconds: under the fifteen minutes a turn of the
#: conversation has (`product/stop.py::TURN_SECONDS`), so the harness is ended here, where what it
#: did is known, and never by the engine.
SECONDS = 13 * 60

#: What a turn keeps back from the end of its activity: the harness is ended this long before it, so
#: its last words are read, the answer is written and the activity ends by itself, never by the
#: engine's ceiling (an activity ended by it is run again, whole).
MARGIN_S = 45

#: How long a session's ground is kept after its last message: it is made again at the next.
GROUND_TTL_S = 14 * 24 * 3600


@dataclass(frozen=True)
class Kept:
    """What a session is known by, between two messages."""

    session: str
    #: what the session has cost so far, as its harness counts it (`AgentRunResult.cost_usd` of a
    #: session is a running total: this is what the next one is taken from)
    cost: float = 0.0
    #: the message it last answered, and when: what was said here after it, it has not heard
    turn: str = ""
    at: str = ""
    #: how many messages this session has answered: a role whose session starts over past some
    #: number (`Role.renew_after`) counts them here
    turns: int = 0
    #: the deployment's credential it was last answered on, by the operator's own name for it: the
    #: provider's cache of a session is its account's
    credential: str = ""

    def idle_s(self) -> float | None:
        """Seconds since it last answered; None when it has not, or nobody can say."""
        try:
            return (datetime.now(UTC) - datetime.fromisoformat(self.at)).total_seconds()
        except (ValueError, TypeError):
            return None

    @staticmethod
    def read(home: Path) -> Kept:
        """The session kept in `home`, or a new one's name."""
        try:
            row = json.loads((home / "session.json").read_text(encoding="utf-8"))
            return Kept(session=str(row["session"]), cost=float(row.get("cost") or 0.0),
                        turn=str(row.get("turn") or ""), at=str(row.get("at") or ""),
                        turns=int(row.get("turns") or 0),
                        credential=str(row.get("credential") or ""))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("BEEVERFORGE_ROLE_SESSION_UNREAD %s (%s): another session is opened",
                        home.name, str(exc)[:160])
        return Kept.new()

    @staticmethod
    def new() -> Kept:
        return Kept(session=str(uuid.uuid4()))

    def write(self, home: Path) -> None:
        """Whole or not at all: a name cut in half is a session nobody finds again."""
        coming = home / "session.json.next"
        coming.write_text(json.dumps(asdict(self)), encoding="utf-8")
        os.replace(coming, home / "session.json")


class Said(str):
    """What a session answered, and WHY it answered nothing when it did not: the harness's own word
    for a pause (`rate_limit`, `auth`) and the hour it gave. Still the text, for whoever only reads
    that: "" is "no answer", and what the harness refused is never an answer."""

    pause: str = ""
    retry_at: str = ""

    @staticmethod
    def of(text: str, pause: str = "", retry_at: str = "") -> Said:
        said = Said(text)
        said.pause, said.retry_at = pause or "", retry_at or ""
        return said


@dataclass(frozen=True)
class Role:
    """What makes a session one role's: its page, its hands, where it may write, and the name its
    model calls are counted under."""

    phase: str
    instructions: Path
    tools: tuple[Tool, ...]
    #: the one directory it may edit, when it has a bench; None for a role that only reads
    edits: Path | None = None
    #: how long one turn of it may take
    seconds: int = SECONDS
    #: the session starts over after this many answered messages; 0 never. What it must know it has
    #: written down by itself (the tech lead's `notes.md`), and `words` is told it opens.
    renew_after: int = 0


def left_of_the_activity() -> float | None:
    """Seconds this attempt of the activity still has, or None outside an activity or one with no
    limit. A turn's own wall is fixed (`Role.seconds`), while what an activity spent before the
    harness began (waiting for a slot, the lock, the ground) is not: the wall alone let a turn
    outlive its activity."""
    from beeverforge.product import stop

    try:
        from temporalio import activity
    except ImportError:         # an install made without the engine has no activity to outlive
        return None
    if not activity.in_activity():
        return None
    info = activity.info()
    if info.start_to_close_timeout is None:
        return None
    left = (info.started_time + info.start_to_close_timeout - datetime.now(UTC)).total_seconds()
    # A CONVERSATION'S TURN HAS A TIME OF ITS OWN, before its activity's (`stop.TurnStop.left`)
    own = stop.left()
    return left if own is None else min(left, own)


def ask(agent, role: Role, desk: Desk, *, sandbox, ground: Path,
        words: Callable[[bool, Kept], str]) -> str:
    """Say something to the session kept on `desk` and answer what it said back; "" when it said
    nothing. `words` composes what is said, told whether the session opens with it and what it last
    heard. A session that is lost is opened again, once."""
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.product import stop

    home, name = desk.home, getattr(desk.project, "name", "") or ""
    kept = Kept.read(home)
    if role.renew_after and kept.turns >= role.renew_after:
        log.info("BEEVERFORGE_ROLE_SESSION_RENEWED project=%s thread=%s after %d messages",
                 name or "?", desk.conversation, kept.turns)
        kept = Kept.new()
    workspace = Workspace(path=ground, branch="", base_branch="")
    for last in (False, True):
        opens = not agent.remembers(home=home, session=kept.session)
        message = words(opens, kept)
        # THE NAME IS KEPT BEFORE THE RUN, not after it: a first turn that is cut (the worker
        # replaced, a person's Stop) leaves a session that already read and did things, and the
        # turn run again must find it, not open a second one that knows none of it.
        kept.write(home)
        began = time.monotonic()
        left = left_of_the_activity()
        if left is not None:
            role = replace(role, seconds=max(10, min(role.seconds, int(left - MARGIN_S))))
        try:
            res = _one_run(agent, role, desk, sandbox, workspace, message, kept, left=left)
        except (stop.TurnStopped, stop.TurnCancelled) as cut:
            # WHAT A TURN SPENT BEFORE IT WAS ENDED IS PAID FOR ALL THE SAME (the adapter keeps a
            # killed run's tokens for this): a cost nobody sees is a cost nobody counts
            spent = getattr(cut, "spent", None)
            if spent is not None:
                _paid(name, agent, role, spent, kept, opens, began, message)
                kept.write(home)
            raise
        except SessionLost as gone:
            log.warning("BEEVERFORGE_ROLE_SESSION_LOST project=%s (%s): another is opened from the "
                        "record", name or "?", str(gone)[:200])
            kept = Kept.new()
            if last:
                kept.write(home)
                return Said.of("")
            continue
        break
    kept = _paid(name, agent, role, res, kept, opens, began, message)
    text = final_text(res).strip() if res.ok else ""
    if text:
        kept = replace(kept, turn=desk.turn, at=datetime.now(UTC).isoformat(),
                       turns=kept.turns + 1,
                       credential=str((res.credential or {}).get("id") or ""))
    else:
        log.error("BEEVERFORGE_ROLE_SESSION_FAILED project=%s thread=%s pause=%s: %s",
                  name or "?", desk.conversation, res.pause_reason or "",
                  " ".join(str(res.summary or "no answer").split())[:400])
    kept.write(home)
    return Said.of(text, res.pause_reason or "", getattr(res, "retry_at", "") or "")


def _paid(name: str, agent, role: Role, res, kept: Kept, opens: bool, began: float,
          message: str) -> Kept:
    """What a run cost, counted under the role's name, and `kept` with the session's total."""
    from beeverforge.product.role import meter

    if res.cost_usd is not None:
        # A RUNNING TOTAL, SO A DIFFERENCE, from nothing when the session opened with this message.
        # Lower than the last one, the count began again by itself
        total, before = float(res.cost_usd), 0.0 if opens else kept.cost
        res.cost_usd = round(total - before if total >= before else total, 6)
        kept = replace(kept, cost=total)
    meter(name, getattr(agent, "name", "") or "", res, role.phase,
          wall_s=round(time.monotonic() - began, 2), prompt_chars=len(message))
    return kept


def _one_run(agent, role: Role, desk: Desk, sandbox, workspace, message: str, kept: Kept,
             left: float | None = None):
    """The harness on a thread of its own, its tools on this one (`hands.py` says why). Whatever
    ends this ends the harness: nothing of a turn runs on after it. `left` is what the activity has:
    a tool that waits (the tech lead's wait for checks) is ended with the turn when it is nearly
    spent, and never waits past it."""
    from beeverforge.product import stop, streaming

    halt = stop.current() or stop.TurnStop()
    outcome: list = []
    with (stop.holding(halt), streaming.lent(), streaming.listening(role.phase),
          Hands(role.tools, desk) as hands):
        turn = SessionTurn(message=message, session=kept.session, home=desk.home,
                           instructions=role.instructions, tools=tuple(hands.command),
                           seconds=role.seconds, edits=role.edits, scratch=desk.scratch,
                           shown=desk.shown, idle_s=kept.idle_s(),
                           last_credential=kept.credential)

        def run() -> None:
            try:
                outcome.append(agent.converse(turn, sandbox=sandbox, workspace=workspace))
            except BaseException as exc:  # noqa: BLE001 — carried to the turn's thread, whole
                outcome.append(exc)

        # what the turn holds (its listener, its stop) is bound to its context, so it goes along
        harness = threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True,
                                   name="role-session")
        harness.start()
        # A PERSON'S TURN SAYS THAT IT TOOK TOO LONG; one nobody waits for is only ended
        over = (halt.out_of_time if halt.left() is not None else functools.partial(
            halt.cancel, "the turn reached the end of its activity's time"))
        end = threading.Timer(max(1.0, left - 5), over) if left is not None else None
        if end is not None:
            end.daemon = True
            end.start()
        try:
            hands.serve(harness.is_alive)
        except BaseException as cut:
            halt.cancel("the turn ended before its session did")
            harness.join(timeout=30)
            if outcome and not isinstance(outcome[0], BaseException):
                cut.spent = outcome[0]      # what the ended run still reports, for `ask` to pay for
            raise
        finally:
            if end is not None:
                end.cancel()
            harness.join(timeout=30)
    try:
        stop.checkpoint()
    except BaseException as cut:
        if outcome and not isinstance(outcome[0], BaseException):
            cut.spent = outcome[0]      # what the ended run still reports, for `ask` to pay for
        raise
    if not outcome:
        raise RuntimeError("the session's harness did not end with its turn")
    if isinstance(outcome[0], BaseException):
        raise outcome[0]
    return outcome[0]


#: The file a person's turn leaves in the session's home while it waits for the one before it. What
#: the platform composes on its own (`news.py`) gives way to it: a person who wrote is never made to
#: wait for the platform's news.
WAITING = "a-turn-is-waiting"

#: A mark older than this is one a dead worker left behind, not a turn that waits.
WAITING_STALE_S = 20 * 60


def a_turn_is_waiting(home: Path) -> bool:
    """Whether a person's turn waits, right now, for this session."""
    try:
        return time.time() - (home / WAITING).stat().st_mtime < WAITING_STALE_S
    except OSError:
        return False


@contextlib.contextmanager
def one_turn_at_a_time(home: Path, *, wait: float | None = None) -> Iterator[None]:
    """One message of a session at a time. Its queue already says so; this holds when an attempt
    given up for dead is still ending as the next one begins: two turns on one session fork it.

    `wait` is for a turn that is not a person's (the news, `news.py`): it gives up after that many
    seconds with `TimeoutError`, and never leaves the mark a person's turn leaves while it waits."""
    from beeverforge.adapters.agent.base import private_home
    from beeverforge.product import stop

    private_home(home)
    mark = home / WAITING
    began, marked = time.monotonic(), False
    lock = places.lock_of(home / "turn.lock")
    try:
        while True:
            stop.checkpoint()
            try:
                lock.acquire(timeout=0)
                break
            except Waited:
                if wait is not None and time.monotonic() - began >= wait:
                    raise TimeoutError(
                        f"the session at {home.name} was busy for {wait:.0f} s") from None
                if wait is None and not marked:
                    mark.touch()
                    marked = True
                time.sleep(0.2)
    finally:
        if marked:
            with contextlib.suppress(OSError):
                mark.unlink()
    try:
        yield
    finally:
        lock.release()


def lay_the_ground(module, project, conversation: str, *, keep: Iterable[str] = ()):
    """The documents and the code as they are now, at this session's own path:
    `(sandbox, path, what it holds)`. Made beside the last one and put in its place, so a ground is
    never half of two. From the view the module mounts for a turn (`ProductModule._workspace`),
    file by file as links: what may not be shown to this reader is already out of it. `keep` are
    the names of what a session made at its own path and goes on with (a bench)."""
    from beeverforge.product.workspace import _link_or_copy

    sandbox, view = module._workspace()
    # WHAT THE MAP OF THE CODE (`docs/.okf/`) SAYS AND THE CODE NO LONGER DOES IS TAKEN OUT OF THIS
    # VIEW BEFORE IT IS COPIED (ADR-0052 D20): the classic turn asked for it and the session did not
    left_out = list(getattr(module.sight(), "withheld", None) or [])
    path = places.ground(module.context().docs_path, project, conversation)
    if Path(view.path).resolve() in path.resolve().parents:
        raise RuntimeError(f"{path} is inside {view.path}: a copy of a folder into itself has no "
                           f"end, so nothing was laid")
    path.parent.mkdir(parents=True, exist_ok=True)
    mark = uuid.uuid4().hex[:8]
    coming = path.with_name(f"{path.name}.{mark}.next")
    gone = path.with_name(f"{path.name}.{mark}.old")
    alone = getattr(module, "_docs_at", "docs") == "."
    shutil.copytree(view.path, coming / "docs" if alone else coming, symlinks=True,
                    copy_function=_link_or_copy)
    for name in keep:
        if (path / name).exists():
            os.rename(path / name, coming / name)
    with contextlib.suppress(FileNotFoundError):
        os.rename(path, gone)
    os.rename(coming, path)
    shutil.rmtree(gone, ignore_errors=True)
    _sweep(path.parent, keep=path)
    missing = dict(getattr(module, "_missing_sources", None) or {})
    said = (f"docs/ and src/ are each repository's main line, copied at "
            f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC.")
    if alone:
        said = "Only docs/ could be copied: the code is NOT here. Say so before you speak of it."
    if missing:
        said += (" NOT here, so conclude nothing about them: "
                 + "; ".join(f"{repo} ({why})" for repo, why in sorted(missing.items())) + ".")
    said += "".join(f" {line}" for line in left_out)
    return sandbox, path, said


def _sweep(base: Path, *, keep: Path) -> None:
    """Grounds nobody spoke on for `GROUND_TTL_S`, and what a cut left half made, removed. They are
    made again at the next message. Best effort: one that stays costs disk, not a turn."""
    now = time.time()
    with contextlib.suppress(OSError):
        for old in base.iterdir():
            age = now - old.stat().st_mtime
            if old != keep and (age > GROUND_TTL_S
                                or (old.suffix in (".next", ".old") and age > 2 * SECONDS)):
                shutil.rmtree(old, ignore_errors=True)
