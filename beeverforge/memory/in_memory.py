"""Where what a person said is written while a turn is answered: in memory (ADR-0070).

A harness is another program and needs real paths, so "in memory" is a memory-backed filesystem:
`/dev/shm`, which every Linux container has for itself and no privilege is needed to write. Where
there is none, or it is too full, the files are on the disk while the turn runs and are removed at
its end; which of the two is in use is said at start-up (`said`).
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
from pathlib import Path

from beeverforge.memory import sealed

log = logging.getLogger("beeverforge.memory.in_memory")

#: Unset: `/dev/shm` when it is a memory filesystem, else the disk. `disk`: the disk. A path: that.
OPEN_ENV = "BEEVERFORGE_OPEN_DIR"
SHM = Path("/dev/shm")

#: Room that must be left in memory beyond what is about to be written there.
HEADROOM = 32 * 1024 * 1024

#: What a scratch folder's name says of the process that made it: the space its id counts in, its
#: id and when it started.
_MADE_BY = re.compile(r"-of(\d+)\.(\d+)\.(\d+)-")


def is_memory(path: Path) -> bool:
    """Whether `path` sits on a memory filesystem, as the system's mount table says."""
    try:
        mounts = Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="replace")
        real = path.resolve()
    except OSError:
        return False
    best, kind = -1, ""
    for line in mounts.splitlines():
        before, _, after = line.partition(" - ")
        try:
            point, fstype = Path(before.split()[4].replace("\\040", " ")), after.split()[0]
        except IndexError:
            continue
        # the last of two mounts on one point is the one that is seen
        if (point == real or point in real.parents) and len(point.parts) >= best:
            best, kind = len(point.parts), fstype
    return kind in ("tmpfs", "ramfs")


def _private(path: Path) -> Path | None:
    """`path`, this user's alone, or None when it cannot be had as that."""
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_symlink() or path.stat().st_uid != os.getuid():
            return None
        path.chmod(0o700)
    except OSError:
        return None
    return path


def disk_root() -> Path:
    """Where open homes are when memory is not to be had: beside the product's shared state."""
    from beeverforge.paths import product_state_dir

    return product_state_dir("open").parent.parent / "_open"


def memory_root() -> Path | None:
    """The private folder in memory, or None when this deployment has none."""
    named = (os.environ.get(OPEN_ENV) or "").strip()
    if named.lower() == "disk":
        return None
    if named:
        root = _private(Path(named).expanduser())
        return root if root is not None and is_memory(root) else None
    if not is_memory(SHM):
        return None
    return _private(SHM / f"beeverforge-open-{os.getuid()}")


def roots() -> list[Path]:
    """Every folder an open home may have been left in. A named one that is not this user's alone is
    not among them: what is found here says which home to write to and to empty."""
    found = [memory_root(), disk_root(), _named_on_disk()]
    return list(dict.fromkeys(r for r in found if r is not None))


def root_for(size: int = 0) -> tuple[Path, bool]:
    """`(where to open `size` bytes, whether that is memory)`."""
    root = memory_root()
    if root is not None:
        try:
            if shutil.disk_usage(root).free >= size + HEADROOM:
                return root, True
            log.warning("BEEVERFORGE_OPEN_ON_DISK %s has no room for %d bytes and %d of headroom: "
                        "this turn's files are on the disk until it ends (give the container a "
                        "larger shared memory)", root, size, HEADROOM)
        except OSError:
            pass
    return (_named_on_disk() if root is None else None) or disk_root(), False


def _named_on_disk() -> Path | None:
    """The folder `OPEN_ENV` names, when it can be had as this user's alone: one that is a link or
    another user's is never written to."""
    named = (os.environ.get(OPEN_ENV) or "").strip()
    return _private(Path(named).expanduser()) if named and named.lower() != "disk" else None


def scratch(prefix: str, *, size: int = 0) -> tempfile.TemporaryDirectory:
    """A temporary folder for files that hold what a person said: in memory while sealing is on
    and memory is to be had; else where temporary files always were."""
    root = None
    if sealed.sealing_on():
        found, memory = root_for(size)
        root = found if memory else None
    pid = os.getpid()
    return tempfile.TemporaryDirectory(prefix=f"{prefix}of{_space()}.{pid}.{_started(pid)}-",
                                       dir=root)


def _space() -> str:
    """The space this process's id counts in. Two containers that share a folder each count their
    own processes from one, and an id of one says nothing in the other. "0" where the system
    does not say."""
    try:
        return str(os.stat("/proc/self/ns/pid").st_ino)
    except OSError:
        return "0"


def _started(pid: int) -> str:
    """When the process `pid` started, as the system counts it: what tells it from a later one of
    the same id. "0" when there is no such process, or the system does not say."""
    try:
        said = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        return said.rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return "0"


def sweep_scratch() -> int:
    """The scratch folders whose process is gone, removed: a worker that died in the middle of a
    call left what people said readable there. How many. ONLY THOSE MADE IN THIS PROCESS'S OWN
    SPACE: of a folder another container made, nothing here can say whether its maker lives."""
    found, here = 0, _space()
    for root in dict.fromkeys([*roots(), Path(tempfile.gettempdir())]):
        for one in root.glob("beeverforge-*-of*"):
            made = _MADE_BY.search(one.name)
            if (made and made[1] == here and not one.is_symlink()
                    and _started(int(made[2])) != made[3]):
                shutil.rmtree(one, ignore_errors=True)
                found += 1
    return found


def said() -> tuple[int, str]:
    """`(log level, sentence)`: where conversations are while they are answered."""
    root = memory_root()
    if root is not None:
        free = shutil.disk_usage(root).free // (1 << 20)
        return logging.INFO, (f"while a turn is answered its files are in memory ({root}, "
                              f"{free} MB free)")
    where = _named_on_disk() or disk_root()
    return logging.WARNING, (f"while a turn is answered its files are ON THE DISK ({where}) "
                             f"and are removed when it ends: no memory filesystem is to be had "
                             f"here ({OPEN_ENV})")
