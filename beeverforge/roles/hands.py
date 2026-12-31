"""THE HANDS OF ONE TURN: the platform's end of a role's tools, served on the turn's own thread
(#1276, ADR-0061).

THE SERVER IS THE PLATFORM'S, NOT THE HARNESS'S CHILD. The harness starts `relay.py`, which carries
bytes to a socket this opens for the turn, in a directory only this user reads, and which is gone
when the turn ends. So the process the model runs in, and everything it starts, holds no credential
of the factory's, no identity, and no argument that says who is speaking: there is nothing there to
change.

ON THE TURN'S THREAD, because what a tool needs is bound to it: the person's Stop
(`product/stop.py`), the stage line, what the turn spends, and the connections of the stores. A
person who presses Stop is heard between two calls, and by every door a write goes through inside
one.

A WRITE ASKED FOR TWICE BY A TURN THAT WAS CUT IS NOT MADE TWICE. The worker can die between a write
and the moment the session hears of it; the turn is then run again, and the model asks again. Each
write is recorded before it is made and after (`desk.Desk.begins`, `.ended`), so the same call from
an earlier attempt is answered with what it did, or, when it never ended, with "look first".
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import selectors
import socket
import struct
import sys
import tempfile
import time
import traceback
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from beeverforge.product import stop
from beeverforge.product.model import scrub_credentials
from beeverforge.roles import relay
from beeverforge.roles.desk import Desk
from beeverforge.roles.protocol import Protocol
from beeverforge.roles.tool import Done, Refused, Tool

log = logging.getLogger("beeverforge.roles")

#: How long one look at the socket lasts: what bounds how late a Stop, or the end of the role's
#: process, is noticed while no tool is being called.
PAUSE = 0.2

#: How long an answer may take to be carried back before the other end is taken for gone.
_CARRY = 60.0


def _texts(given) -> Iterator[str]:
    """Every text in what a tool was given, however deep."""
    if isinstance(given, str):
        yield given
    elif isinstance(given, dict):
        for value in given.values():
            yield from _texts(value)
    elif isinstance(given, (list, tuple)):
        for value in given:
            yield from _texts(value)


class Hands:
    """The tools of one turn, at the end of a socket. Use it as a context: it opens the socket, and
    removes it whatever ended the turn."""

    def __init__(self, tools: Iterable[Tool], desk: Desk) -> None:
        self.desk = desk
        self.protocol = Protocol(tools, self.call)
        self._listener: socket.socket | None = None
        self._dir: tempfile.TemporaryDirectory | None = None
        #: the same write of an earlier attempt, already answered once in this one: asked for again
        #: after that, it is meant, and it is made
        self._answered: set[str] = set()

    def __enter__(self) -> Hands:
        # A SHORT PATH, AND A DIRECTORY ONLY THIS USER ENTERS (it is made 0700): a unix socket's
        # path may hold about a hundred characters, which a conversation's folder exceeds
        self._dir = tempfile.TemporaryDirectory(prefix="bf-hands-", ignore_cleanup_errors=True)
        self._listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._listener.bind(self._path)
            self._listener.listen(4)
        except OSError:
            self._close()
            raise
        return self

    def __exit__(self, *exc: object) -> None:
        self._close()

    def _close(self) -> None:
        if self._listener is not None:
            self._listener.close()
            self._listener = None
        if self._dir is not None:
            self._dir.cleanup()

    @property
    def _path(self) -> str:
        return os.path.join(self._dir.name if self._dir is not None else "", "s")

    @property
    def command(self) -> list[str]:
        """What the harness starts as its tool server. `-I -S`: nothing is read from the environment
        or the site packages of the process it is started in."""
        return [sys.executable, "-I", "-S", str(Path(relay.__file__).resolve()), self._path]

    # ── carrying ───────────────────────────────────�

    def serve(self, running: Callable[[], bool], *, pause: float = PAUSE) -> None:
        """Answer what the role asks until `running` says its process has ended and nothing it sent
        is left unread. Raises what a Stop raises (`stop.checkpoint`), between two calls."""
        if self._listener is None:
            raise RuntimeError("the hands are served inside `with`")
        with contextlib.closing(selectors.DefaultSelector()) as ready:
            ready.register(self._listener, selectors.EVENT_READ, None)
            unread: dict[socket.socket, bytes] = {}
            try:
                while True:
                    stop.checkpoint()
                    alive = running()
                    events = ready.select(pause if alive else 0)
                    if not events and not alive:
                        return
                    for key, _ in events:
                        if key.fileobj is self._listener:
                            wire, _ = self._listener.accept()
                            if not _is_the_harnesss(wire):
                                wire.close()
                                continue
                            wire.settimeout(_CARRY)
                            unread[wire] = b""
                            ready.register(wire, selectors.EVENT_READ, None)
                        elif not self._carry(key.fileobj, unread):
                            ready.unregister(key.fileobj)
                            unread.pop(key.fileobj, None)
                            key.fileobj.close()
            finally:
                for wire in unread:
                    wire.close()

    def _carry(self, wire: socket.socket, unread: dict[socket.socket, bytes]) -> bool:
        """Answer every whole line that arrived on `wire`. False when its other end is gone."""
        try:
            chunk = wire.recv(65536)
            if not chunk:
                return False
            *lines, rest = (unread[wire] + chunk).split(b"\n")
            unread[wire] = rest
            for line in lines:
                if not line.strip():
                    continue
                said = self.protocol.reply_to(line.decode("utf-8", errors="replace"))
                if said is not None:
                    wire.sendall(said.encode("utf-8") + b"\n")
                stop.checkpoint()
        except OSError as gone:
            log.info("the role's tool channel closed (%s)", str(gone)[:120])
            return False
        return True

    # ── one call ───────────────────────────────────�

    def call(self, tool: Tool, given: dict) -> tuple[str, bool]:
        """Run `tool` and answer what the role reads, and whether it is an error. NEVER A SILENCE:
        a tool that breaks says so, and says that what it did is not known."""
        if self.desk.deleted():     # nothing runs, so nothing of it is written anywhere
            return ("This conversation was deleted while you were answering. Nothing was done, and "
                    "nothing more is to be done in it: end your answer here."), True
        if tool.writes and (known := self._already(tool, given)) is not None:
            return known
        mark = self.desk.begins(tool.name, given, writes=tool.writes)
        began = time.monotonic()
        done, refused, broke = Done(text="the turn ended before this did"), True, True
        try:
            answered = tool.run(self.desk, **given)
            done = answered if isinstance(answered, Done) else Done(text=str(answered))
            refused = broke = False
        except Refused as no:
            done, refused, broke = Done(text=str(no), acts=getattr(no, "acts", ())), True, False
            if tool.name in WRITES_A_CARD:
                self._kept(tool, given, str(no))
        except Exception as exc:  # noqa: BLE001 — the role must read what broke, never a silence
            # SCRUBBED, THE MESSAGE AND THE TRACEBACK: an exception quotes what it was doing (a git
            # command's address carries the forge's token), and a log is read by more people than
            # the platform's own record is. The traceback is text of this line, never `exc_info`.
            said = f"{type(exc).__name__}: {scrub_credentials(str(exc))[:300]}"
            log.warning("BEEVERFORGE_ROLE_TOOL_BROKE project=%s tool=%s: %s\n%s",
                        getattr(self.desk.project, "name", "?"), tool.name, said,
                        scrub_credentials("".join(traceback.format_exception(exc))))
            done = Done(text=(f"`{tool.name}` broke ({said})."
                              + (" Whether it wrote anything is not known: look before you call it "
                                 "again, and do not tell the person it was done."
                                 if tool.writes else " Nothing is known from it.")))
        finally:
            self.desk.ended(mark, text=done.text, acts=done.acts, refused=refused, broke=broke,
                            seconds=time.monotonic() - began, whole=tool.writes)
        return done.text, refused or broke

    def _kept(self, tool: Tool, given: dict, why: str) -> None:
        """THE REFUSAL OF A TOOL THAT WRITES A CARD IS KEPT IN THE AUDIT: who, which tool, why and
        when, and how long each title was, NEVER the card's text. The card as it was given is in
        the turn's own sealed record (`Desk.begins`), whole. Never raises."""
        from types import SimpleNamespace

        from beeverforge.observability import audit
        from beeverforge.roles.product_tools import title_as_written

        try:
            many = given.get("cards")
            # A CORRECTION'S LENGTH IS THE ONE ITS REFUSAL SAYS: without the platform's split mark
            lengths = ([len(str(c.get("title") or "").strip()) for c in many if isinstance(c, dict)]
                       if isinstance(many, list) else [len(title_as_written(given.get("title")))])
            who = str(self.desk.person)
            audit.emit(audit.make_record(
                action="role_tool_refused",
                by=SimpleNamespace(id=who, display=who, via="role"),
                params={"tool": tool.name, "project": str(getattr(self.desk.project, "name", "")),
                        "title_lengths": lengths, "cards": len(lengths)},
                ok=False, code="refused", reason=_without_the_text(why, given)))
        except Exception as exc:  # noqa: BLE001 — the answer to the writer stands; this is said
            log.warning("BEEVERFORGE_ROLE_REFUSAL_NOT_KEPT tool=%s: %s", tool.name, str(exc)[:160])

    def _already(self, tool: Tool, given: dict) -> tuple[str, bool] | None:
        """What the same write did in an earlier attempt of this turn, said once; None when there
        was none, or it was already said."""
        key = self.desk.key(tool.name, given)
        if key in self._answered:
            return None
        earlier = self.desk.earlier(tool.name, given)
        if earlier is None:
            return None
        self._answered.add(key)
        if earlier.ended and not earlier.refused and not earlier.broke:
            return (f"This was already done, before your answer was cut. It was not done again. "
                    f"What it did:\n\n{earlier.text}"), False
        if earlier.ended and earlier.refused and not earlier.broke:
            self._answered.discard(key)
            return None     # it was refused then, and wrote nothing: it is simply asked again
        return (f"`{tool.name}` was started with these same words before your answer was cut, and "
                f"whether it finished is not known. Nothing was done now. Look first: if it is "
                f"there, go on; if it is not, call it again and it will be done."), True


#: the tools that write a card, whose refusals the audit keeps
WRITES_A_CARD = frozenset({"write_cards", "change_card", "correct_card"})


#: the start of a given text this long is taken for that text: a refusal quotes a title cut short
_A_START = 12
#: the kinds of proof that are one plain word of a refusal's own; any other proof is the card's text
_PROOF_KINDS = ("test", "reading")


def _texts_in(given: object) -> set[str]:
    """Every text a call was given, at any depth, as a refusal may repeat it: as it is, and as a
    list of it prints. A card's number is not text, nor is the kind of a proof that is one."""
    if isinstance(given, dict):
        return {t for key, value in given.items()
                if not (key == "proof" and value in _PROOF_KINDS) for t in _texts_in(value)}
    if isinstance(given, list | tuple):
        return {t for value in given for t in _texts_in(value)}
    if not isinstance(given, str) or re.fullmatch(r"\s*#?\d*\s*", given):
        return set()
    return {" ".join(form.split()) for form in (given, repr(given)[1:-1])}


def _without_the_text(why: str, given: dict) -> str:
    """A refusal's words as the audit keeps them: what the call was given (a title, a label, a
    wait) is left out, quoted or not, whole or cut short; then anything else in “ ”, and anything
    past a bound."""
    said = " ".join(why.split())
    for text in sorted(_texts_in(given), key=len, reverse=True):
        said = re.sub(rf"(?<!\w){re.escape(text)}(?!\w)", "…", said)
        while text[:_A_START] in said and len(text) >= _A_START:
            # THE LONGEST START OF IT THAT IS THERE, by halves: when one is, every shorter one is
            low, high = _A_START, len(text)
            while low < high:
                half = (low + high + 1) // 2
                low, high = (half, high) if text[:half] in said else (low, half - 1)
            said = said.replace(text[:low], "…")
    # SCRUBBED, THEN CUT: a credential the cut left half of is no longer read as one
    return scrub_credentials(re.sub(r"“[^”]*”", "“…”", said))[:600]


# ── who may call ───────────────────────────────────

def _parents(pid: int) -> list[int] | None:
    """`pid` and its parents up to the first, read from `/proc`; None when they cannot be read."""
    chain = []
    while pid > 1 and len(chain) < 64:
        chain.append(pid)
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as stat_file:
                pid = int(stat_file.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return None if len(chain) == 1 else chain
    return chain


def _harness_groups() -> set[int]:
    """The process groups of the harness this turn started, when the turn's stop holds them."""
    ask = getattr(getattr(stop.current(), "box", None), "groups", None)
    return set(ask()) if callable(ask) else set()


def _is_the_harnesss(wire: socket.socket, *, harness: set[int] | None = None) -> bool:
    """Whether the process at the other end of `wire` is the turn's own harness or a child of it.
    The folder's mode keeps out other users and no more: another process of the worker's user could
    otherwise ask for the tools."""
    ask = getattr(socket, "SO_PEERCRED", None)
    if ask is None:
        return True
    try:
        pid, uid, _ = struct.unpack("3i", wire.getsockopt(socket.SOL_SOCKET, ask,
                                                         struct.calcsize("3i")))
    except OSError as exc:
        log.warning("BEEVERFORGE_ROLE_TOOL_CHANNEL_REFUSED: the peer could not be read (%s)",
                    str(exc)[:120])
        return False
    chain = _parents(pid)
    wanted = _harness_groups() if harness is None else harness
    if uid != os.getuid() or not chain or not (set(chain) & (wanted or {os.getpid()})):
        log.warning("BEEVERFORGE_ROLE_TOOL_CHANNEL_REFUSED: a process that is not the turn's "
                    "harness asked for its tools (pid %s)", pid)
        return False
    return True
