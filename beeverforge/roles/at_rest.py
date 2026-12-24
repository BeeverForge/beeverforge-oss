"""Between two messages a session's home rests packed and sealed (ADR-0070).

A home holds the harness's transcript of what was said, and the platform's own notes of the turn.
A turn opens the pack into a folder in memory (`memory/in_memory.py`), answers from it, and packs
it again however it ends. The harness is given that folder as its home.

WHAT STAYS IN THE HOME ITSELF (`STAYS`) is what somebody reads or writes outside a turn, what a
turn run again after a dead worker must find (the record of its tools' calls, sealed line by
line), and the work (the Tech Lead's bench and its record of stops). Everything else is packed.

A CONVERSATION DELETED WHILE IT IS ANSWERED takes the marker the turn laid in its home, and the
turn then writes nothing of it back (`Desk.deleted`) and makes no key for it: the key is had when
the turn opens, and what is sealed after asks for that one alone.

A WORKER THAT DIED MID-TURN leaves the open folder and its marker (`open.json`). It is packed by
the next turn of that conversation, or at start-up. Where the folder was in memory and the machine
or the container started again, it is gone, and the last pack is what the next turn opens.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import io
import json
import logging
import os
import re
import shutil
import tarfile
import tempfile
import time
import uuid
import zlib
from collections.abc import Iterator
from pathlib import Path

from beeverforge.memory import in_memory, sealed

log = logging.getLogger("beeverforge.roles.at_rest")

PACK = "session.sealed"
PLACE = "session"
_MARKER = "open.json"
#: A file laid in the home while a turn has it open: a deleted conversation takes it, and the turn
#: that was running then writes nothing back.
_TAKEN = ".taken-"
#: How old a folder with no marker is before a start removes it: a turn lays the marker last, so a
#: young one may be another process's that is opening now.
_HALF_OPEN_SECONDS = 3600.0

#: The name of an open folder: the home's digest and the turn's own (`_open`).
_BOX = re.compile(r"[0-9a-f]{16}-[0-9a-f]{12}")

#: The homes this process has open for a turn now: where, and the turn's marker. Read and written
#: under the home's turn lock alone, so an entry met there is this very thread's.
_OPEN: dict[str, tuple[Path, str, bool]] = {}

STAYS = frozenset({
    PACK, "turn.lock", "a-turn-is-waiting", "untold.jsonl", "turns", "filed.jsonl", "rows.jsonl",
    "stops.json", "stops.json.next", "waiting.json", "awaited.jsonl", "techlead", "bench",
    "ground-empty",
})


def key_of(conversation: str) -> str:
    """The conversation a home's content is sealed for. The factory's own turns have no
    conversation of a person's: one key serves them all, or each would leave one behind."""
    return "factory:" if conversation.startswith("factory:") else conversation


def began(home: Path) -> bool:
    """Whether a turn was ever answered, or begun, in `home`."""
    return any((home / name).exists() for name in (PACK, "session.json", "turns"))


def _stays(name: str) -> bool:
    return name in STAYS or name.startswith((_TAKEN, ".writing-"))


def _digest(home: Path) -> str:
    return hashlib.sha256(str(home.resolve()).encode("utf-8", "surrogatepass")).hexdigest()[:16]


@contextlib.contextmanager
def answering(desk) -> Iterator[None]:
    """`desk`'s home, open for one turn. Called inside `one_turn_at_a_time`: `desk.home` is the
    open folder until this ends, and `desk.beside` the home itself throughout."""
    home = desk.home
    project, conversation = desk.project, key_of(desk.conversation)
    if held := _OPEN.get(_digest(home)):
        # A TURN INSIDE A TURN: a tool of the turn that holds this home told something here, and
        # the home's lock lets the same thread in again. It works in the folder that is open, and
        # the turn that opened it packs it.
        box, taken, keyed = held
        was = desk.home, desk.scratch, desk.shown
        desk.home, desk.scratch, desk.shown = box / home.name, box / "tmp", box / "found"
        desk.taken, desk.keyed = home / taken, keyed
        try:
            yield
        finally:
            _ends(desk, home / taken)
            desk.home, desk.scratch, desk.shown = was
        return
    keyed = sealed.key_ready(project, conversation)
    _recover(home)
    if not sealed.sealing_on():
        _unpack_in_place(project, conversation, home)
        desk.taken = home / _take(home)
        try:
            yield
        finally:
            taken = desk.taken
            _ends(desk, taken)
            taken.unlink(missing_ok=True)
        return
    box, taken = _open(project, conversation, home, keyed)
    desk.home, desk.scratch, desk.shown = box / home.name, box / "tmp", box / "found"
    desk.taken, desk.keyed = home / taken, keyed
    _OPEN[_digest(home)] = box, taken, keyed
    try:
        yield
    finally:
        _ends(desk, home / taken)
        desk.home, desk.scratch, desk.shown = home, None, None
        _OPEN.pop(_digest(home), None)
        _close(box, home, project, conversation, taken, keyed)


def _take(home: Path) -> str:
    taken = f"{_TAKEN}{uuid.uuid4().hex}"
    (home / taken).touch()
    return taken


def _ends(desk, marker: Path) -> None:
    """Whether the conversation was deleted, kept on the desk before the marker goes with the
    turn."""
    desk.gone = not marker.exists()
    desk.taken = None


def _boxes(home: Path) -> list[Path]:
    """The folders of `home` that are open, or were left open."""
    return [box for root in in_memory.roots() for box in root.glob(f"{_digest(home)}*")
            if box.is_dir()]


def _open(project, conversation: str, home: Path, keyed: bool) -> tuple[Path, str]:
    """The pack (or, before there was one, the readable files) laid out in a folder of its own."""
    if left := _left_open(home):
        return left
    pack = home / PACK
    data = _plain(project, conversation, pack)
    if data is not None:
        size = sum(m.size for m in data.getmembers())
    elif pack.exists():
        size = 0
    else:       # a home from before the packs is copied whole: counted, or it fails at every turn
        size = sum(f.stat().st_size for one in _readable(home)
                   for f in ([one] if one.is_file() else one.rglob("*"))
                   if f.is_file() and not f.is_symlink())
    root, _memory = in_memory.root_for(2 * size)
    # A NAME OF THIS TURN'S OWN: a turn whose conversation was deleted may still be running when
    # the next one opens, and must not write into that one's folder
    box = root / f"{_digest(home)}-{uuid.uuid4().hex[:12]}"
    opened = box / home.name
    for one in (root, box, opened, box / "tmp", box / "found"):
        one.mkdir(mode=0o700, parents=True, exist_ok=True)
        one.chmod(0o700)
    if data is not None:
        data.extractall(opened, filter="data")
    elif not pack.exists():     # a home written before there were packs
        for one in _readable(home):
            if one.is_dir():
                shutil.copytree(one, opened / one.name, symlinks=True)
            else:
                shutil.copy2(one, opened / one.name)
    taken = _take(home)
    (box / _MARKER).write_text(json.dumps(
        {"scope": sealed._scope(project), "conversation": conversation, "home": str(home),
         "taken": taken, "keyed": keyed}), encoding="utf-8")
    return box, taken


def _left_open(home: Path) -> tuple[Path, str] | None:
    """The folder of an earlier turn that `_recover` could not pack just now (a full disk), gone on
    with as it is: it is newer than the pack, and laying the pack over it would lose that turn."""
    for box in _boxes(home):
        try:
            taken = str(json.loads((box / _MARKER).read_text(encoding="utf-8"))["taken"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if (home / taken).exists() and (box / home.name).is_dir():
            for one in (box / "tmp", box / "found"):        # that turn's own, laid again by this
                shutil.rmtree(one, ignore_errors=True)
                one.mkdir(mode=0o700)
            return box, taken
    return None


def _plain(project, conversation: str, pack: Path) -> tarfile.TarFile | None:
    """What the pack holds, or None: there is none, or it will never open again (its key is gone,
    or it is damaged), and then the session starts over from the platform's record. RAISES when
    the installation's key cannot be had, or the pack is there and could not be read just now:
    the pack is kept and the turn fails, because a turn that went on would end by writing an
    empty session over it."""
    try:
        held = pack.read_bytes()
    except FileNotFoundError:
        return None
    try:
        blob = sealed.unseal_bytes(project, conversation, held, place=PLACE)
        held_open = tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz")
        held_open.getmembers()      # read to its end here, where damage starts the session over
        return held_open
    except (sealed.Unopenable, tarfile.TarError, EOFError, zlib.error,
            gzip.BadGzipFile) as exc:
        log.warning("BEEVERFORGE_SESSION_PACK_UNOPENED %s (%s): the session starts over",
                    pack.parent.name, str(exc)[:160])
        return None


def _readable(home: Path) -> list[Path]:
    return [one for one in home.iterdir() if not _stays(one.name) and not one.is_symlink()
            and (one.is_dir() or one.is_file())]


def _close(box: Path, home: Path, project, conversation: str, taken: str, keyed: bool) -> None:
    """The open folder packed, sealed and put in place whole, then removed with anything readable
    in the home. A pack that cannot be written leaves the folder for the next look; it never
    takes the turn's answer with it."""
    if not (home / taken).exists():     # the conversation was deleted while the turn ran
        shutil.rmtree(box, ignore_errors=True)
        return
    try:
        blob = _write_pack(box / home.name, home, project, conversation, make=not keyed)
    except Exception as exc:  # noqa: BLE001 — said, and tried again by `_recover`
        if not (home / taken).exists():     # deleted while it was packed
            shutil.rmtree(box, ignore_errors=True)
            return
        log.error("BEEVERFORGE_SESSION_NOT_PACKED %s (%s): it stays open at %s until the next "
                  "turn of this conversation or the next start", home.name, str(exc)[:200], box)
        return
    # ASKED AGAIN, because a deletion takes no turn lock: it takes the marker before it erases
    # anything (`deleting`), so a marker still here means the deletion comes after this pack and
    # takes it; a marker gone means the pack may have landed behind it, and it is taken out
    if not (home / taken).exists():
        with contextlib.suppress(OSError):
            if (home / PACK).read_bytes() == blob:      # never a later turn's own
                (home / PACK).unlink()
        shutil.rmtree(box, ignore_errors=True)
        return
    _remove(_readable(home))
    # AFTER THE READABLE FILES: a worker that dies before this line is found by the next start,
    # which packs the same folder again and removes what it left
    (box / _MARKER).unlink(missing_ok=True)
    for one in home.glob(f"{_TAKEN}*"):
        one.unlink(missing_ok=True)
    shutil.rmtree(box, ignore_errors=True)


def readable_in(home: Path) -> bool:
    """Whether files of a session rest readable: in the home, or left open by a dead worker."""
    return bool(_readable(home)) or any((root / _digest(home) / _MARKER).is_file()
                                        for root in in_memory.roots())


def seal_home(project, conversation: str, home: Path) -> None:
    """A home that rests unpacked, packed and sealed. Only under the home's turn lock. The
    readable files go only when the pack, read back, holds every one of them as it is; RAISES
    otherwise, and leaves them."""
    _recover(home)
    held = _readable(home)
    if not held:
        return
    if not (home / PACK).exists():
        # a home from before anything was sealed has no key yet: it is made here
        _write_pack(home, home, project, conversation, held, make=True)
    kept = _plain(project, conversation, home / PACK)
    if kept is None:
        raise sealed.SealError("the pack does not open")
    for top in held:
        for one in [top] if top.is_file() else sorted(top.rglob("*")):
            if one.is_symlink() or not one.is_file():
                continue
            member = one.relative_to(home).as_posix()
            if (member not in kept.getnames()
                    or kept.extractfile(member).read() != one.read_bytes()):
                raise sealed.SealError(f"the pack does not hold `{member}` as it is")
    _remove(held)
    for one in home.glob(f"{_TAKEN}*"):
        one.unlink(missing_ok=True)


def _remove(held: list[Path]) -> None:
    for one in held:
        if one.is_dir():
            shutil.rmtree(one, ignore_errors=True)
        else:
            one.unlink(missing_ok=True)


def _write_pack(opened: Path, home: Path, project, conversation: str,
                only: list[Path] | None = None, *, make: bool) -> bytes:
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w:gz", compresslevel=1) as tar:
        for one in sorted(opened.iterdir() if only is None else only):
            # files and folders only: a link or a socket of the harness's says nothing to keep
            tar.add(one, arcname=one.name,
                    filter=lambda m: m if m.isreg() or m.isdir() else None)
    blob = sealed.seal_bytes(project, conversation, held.getvalue(), place=PLACE, make=make)
    fd, tmp = tempfile.mkstemp(dir=home, prefix=".writing-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(blob)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, home / PACK)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return blob


def _recover(home: Path) -> None:
    """A folder of `home` that a turn left open, packed. Only under the home's turn lock."""
    for box in _boxes(home):
        _put_away(box)


def _put_away(box: Path) -> None:
    try:
        row = json.loads((box / _MARKER).read_text(encoding="utf-8"))
        home, taken = Path(row["home"]), str(row["taken"])
    except (OSError, ValueError, KeyError, TypeError):
        shutil.rmtree(box, ignore_errors=True)      # never whole: the home still has it all
        return
    log.warning("BEEVERFORGE_SESSION_FOUND_OPEN %s: a turn did not end; it is packed now",
                home.name)
    _close(box, home, row["scope"], row["conversation"], taken, bool(row.get("keyed")))


def _unpack_in_place(project, conversation: str, home: Path) -> None:
    """With sealing off, a home that was packed is readable files again."""
    data = _plain(project, conversation, home / PACK)
    if data is not None:
        data.extractall(home, filter="data")
    (home / PACK).unlink(missing_ok=True)


def deleting(home: Path) -> None:
    """A deletion of `home` begins: the turns running in it are told before anything is erased
    (`Desk.deleted`), by their markers going."""
    for marker in home.glob(f"{_TAKEN}*"):
        with contextlib.suppress(OSError):
            marker.unlink()


def forget(home: Path) -> None:
    """What is open of a home that is being deleted, removed. A process that does not reach the
    folder (another container's memory) leaves it to the turn, which writes nothing back."""
    for box in _boxes(home):
        shutil.rmtree(box, ignore_errors=True)


def _half_open(box: Path) -> bool:
    """A folder whose turn died before it was whole: the home still has everything it holds."""
    try:
        return (_BOX.fullmatch(box.name) is not None and box.is_dir() and not box.is_symlink()
                and not (box / _MARKER).exists()
                and time.time() - box.stat().st_mtime > _HALF_OPEN_SECONDS)
    except OSError:
        return False


def sweep() -> int:
    """Every home left open with no turn running, packed, and the scratch folders of processes
    that are gone, removed. How many were looked at."""
    from beeverforge.locks import Waited
    from beeverforge.roles import places

    found = in_memory.sweep_scratch()
    for root in in_memory.roots():
        for box in root.glob("*-*"):
            if _half_open(box):
                shutil.rmtree(box, ignore_errors=True)
                found += 1
        for marker in root.glob(f"*/{_MARKER}"):
            try:
                home = Path(json.loads(marker.read_text(encoding="utf-8"))["home"])
                if not home.is_dir():
                    shutil.rmtree(marker.parent, ignore_errors=True)
                    continue
                lock = places.lock_of(home / "turn.lock")
                if lock.held_here():
                    continue
                lock.acquire(timeout=0)
                try:
                    _put_away(marker.parent)
                    found += 1
                finally:
                    lock.release()
            except Waited:
                continue
            except (OSError, ValueError, KeyError, TypeError) as exc:
                log.warning("BEEVERFORGE_SESSION_LEFT_OPEN %s (%s)", marker.parent,
                            str(exc)[:160])
    return found


def at_start(logger: logging.Logger) -> None:
    """Said at start-up, and what a dead worker left is put away."""
    if not sealed.sealing_on():
        return
    level, sentence = in_memory.said()
    logger.log(level, "BEEVERFORGE_OPEN_FILES %s", sentence)
    sweep()
