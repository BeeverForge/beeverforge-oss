"""The one credential a local box's `setup:` is handed, and the check that it is gone (#570).

A deployment that stores no token cannot restore from a private package source, so a project may
name the variable its `setup:` reads (`box.setup_identity_env`) and `setup:`, and nothing else in
the box, is handed a token minted from the machine's identity. The same box runs agent-written
code afterwards and that token may reach the forge, so it has to be GONE before an agent pass
starts, and a job that cannot show that stops (ADR-0037, addendum of 2026-12-19).

- `lent` is the one door: the job (`JobRunner._run_setup`) and the proof (`box_prove.prove`) both
  run `setup:` inside it. The token is minted on the way in and looked for on the way out, after a
  `setup:` that failed too, because a failed one may be followed by an agent pass.
- IT REACHES ONE PROCESS. The container box writes it to that `docker exec`'s standard input
  (`Handed.argv`), so it is on no command line, not in the container's configuration, which
  `docker inspect` and every later `docker exec` read, and not in the daemon's record of the exec.
  The worktree box puts it in the environment of the one shell it starts.
- IT IS LOOKED FOR IN ITS SPELLINGS (`spellings`): as it is, percent-encoded, and in base64, which
  is how `.npmrc` and a docker login keep one. What this cannot see is in `SECURITY.md`: a token
  kept in another form, exchanged for another credential, or sent away over the network.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

from beeverforge.adapters.sandbox import stopping

#: The variable every process a `setup:` command starts inherits on the worktree box, valued with
#: `Handed.mark`: how a process it left running is found on a machine that runs others.
MARK_VAR = "BEEVERFORGE_SETUP_MARK"

#: What a withheld token is printed as.
WITHHELD = "***"

#: Seconds a process `setup:` started is given to end by itself before it counts as left running.
GRACE_SECONDS = 10

#: The wall of the look through a container box, which reads every file changed since it started.
LOOK_SECONDS = 1800

#: Seconds before the container started from which a file in it counts as changed: two clocks are
#: never one.
_SKEW = 60

#: How far back a file is read where files outlive a box: this machine. An identity answers with the
#: token it answered before while that one is valid, for up to a day, so a file an earlier job left
#: may hold the very token this `setup:` is handed.
_EARLIER = 24 * 3600

#: Where a tool run as this user keeps a file beside its home and the temporary directory.
_SHARED = ("/tmp", "/var/tmp", "/dev/shm")

#: The shortest piece of base64 that says anything: a shorter one is in any large enough file.
_TELLING = 12

_CHUNK = 1 << 20
_NAMED = 5


class StillHeld(RuntimeError):
    """The token `setup:` was handed is still in the box, or could not be shown to be gone."""


@dataclass(frozen=True)
class SetupCredential:
    """What a box is built with: the variable `setup:` reads, and who mints the token. The token is
    in neither, and `mint` is asked when `setup:` starts."""

    env: str
    mint: Callable[[], str] = field(compare=False, repr=False)

    def __post_init__(self) -> None:
        # it is spelled into the shell `argv` writes, so it is a name and nothing else
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.env):
            raise ValueError("box.setup_identity_env must be an environment variable NAME, got "
                             f"{self.env!r}")


def spellings(token: str) -> tuple[str, ...]:
    """The forms a package tool writes `token` in, longest first. In base64 the token is a part of
    something longer (`user:token`), so it is spelled at each of the three offsets it can start at,
    without the characters its neighbours decide."""
    raw = token.encode()
    found = {token, urllib.parse.quote(token, safe="")}
    for offset in range(3):
        whole = (offset + len(raw)) // 3 * 3
        padded = (b"\0" * offset + raw)[:whole]
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            spelled = encode(padded).decode()[4 if offset else 0:]
            if len(spelled) >= _TELLING:
                found.add(spelled)
    return tuple(sorted(found, key=len, reverse=True))


class Handed:
    """The token, for as long as `setup:` runs and is being checked."""

    def __init__(self, env: str, token: str) -> None:
        self.env, self._token = env, token
        self.mark, self.since = uuid.uuid4().hex, time.time() - _EARLIER
        self._spelled = spellings(token)
        self._bytes = tuple(s.encode() for s in self._spelled)

    def __repr__(self) -> str:
        return f"Handed(env={self.env!r})"

    def environment(self) -> dict[str, str]:
        """What the worktree box adds to the environment of a `setup:` command."""
        return {self.env: self._token, MARK_VAR: self.mark}

    def argv(self, command: str) -> list[str]:
        """What follows `sh -c` in the container box: a shell that reads the token from its
        standard input, exports it and becomes the shell that runs `command`."""
        return [f'IFS= read -r {self.env}; export {self.env}; exec sh -c "$1" </dev/null',
                "sh", command]

    def send(self, proc: subprocess.Popen) -> None:
        """Write the token where `argv`'s shell reads it. A client that has already gone is the
        exit code's to report."""
        try:
            proc.stdin.write(self._token + "\n")
            proc.stdin.close()
        except OSError:
            pass

    def withhold(self, text: str) -> str:
        for spelled in self._spelled:
            text = text.replace(spelled, WITHHELD)
        return text

    def within(self, stream) -> bool:
        """Whether the bytes `stream` reads hold the token, a chunk boundary included."""
        keep, tail = max(map(len, self._bytes)) - 1, b""
        while chunk := stream.read(_CHUNK):
            seen = tail + chunk
            if any(spelled in seen for spelled in self._bytes):
                return True
            tail = seen[-keep:]
        return False


@contextmanager
def lent(box, workspace) -> Iterator[str]:
    """`setup:` runs in this block: each `box.run` in it is handed the project's credential, and
    the block ends only when the token is gone. Yields the variable's name, or "" when nothing is
    handed: a box with no credential runs `setup:` exactly as it always did. Raises `StillHeld`,
    caused by what `setup:` failed with when it failed too.

    A `BaseException` that is not an `Exception` (a person's stop) is not checked: no agent pass
    follows it."""
    credential = getattr(box, "setup_credential", None)
    if not isinstance(credential, SetupCredential):
        yield ""
        return
    box.handed = handed = Handed(credential.env, credential.mint())
    failed = None
    try:
        yield handed.env
    except Exception as exc:  # noqa: BLE001 — raised again below, once the token is looked for
        failed = exc
    finally:
        box.handed = None
    if held := box.setup_left(workspace=workspace, handed=handed):
        raise StillHeld(
            f"`setup:` was handed a credential minted from this machine's identity "
            f"(`${handed.env}`), and {handed.withhold(held)} — no agent pass starts in this box"
        ) from failed
    if failed is not None:
        raise failed


def _running(names: Iterable[str]) -> str:
    return (f"a process it started is still running and may hold it: {', '.join(names)}; end it "
            "before `setup:` ends (a build server has a command or a setting for that)")


def _written(paths: list[str]) -> str:
    more = f" and {len(paths) - _NAMED} more" if len(paths) > _NAMED else ""
    return (f"it is still written in {', '.join(f'`{p}`' for p in paths[:_NAMED])}{more}; have "
            "`setup:` remove it before it ends")


def _unconfirmed(why: str) -> str:
    return f"it could not be confirmed that it is gone: {' '.join(why.split())[:300]}"


# ── the worktree box: this machine ───────────────────────────────────────────────────────────────

def refused_here() -> str:
    """Why this machine cannot show that `setup:` left no process running, or ""."""
    return ("" if sys.platform.startswith("linux") and stopping._PROC.is_dir() else
            "this machine has no /proc, so a process `setup:` left running could not be found — "
            "run jobs in the container box")


def left_on_this_machine(handed: Handed, roots: Iterable[Path | None]) -> str:
    """What still holds the token after `setup:` ran on this machine, or "": a process that carries
    `MARK_VAR`, or a file of this user's, changed since, under `roots` and the directories a
    package tool writes to. Such a process is ended here, because it would outlive the job; a file
    is only named, because it may hold more than the token."""
    needle = f"{MARK_VAR}={handed.mark}".encode()
    end = time.monotonic() + GRACE_SECONDS
    while (left := stopping._marked(needle)) and time.monotonic() < end:
        time.sleep(0.2)
    if left:
        names = [f"{_name_of(pid)} (pid {pid})" for pid in sorted(left)]
        stopping._kill_marked(needle)
        return _running(names)
    looked, found, unread = set(), [], []
    for root in (*roots, Path.home(), tempfile.gettempdir(), *_SHARED):
        if root is None:
            continue
        for path in _changed_files(Path(root), handed.since, unread, looked):
            try:
                with open(path, "rb") as fh:
                    if handed.within(fh):
                        found.append(path)
            except FileNotFoundError:
                continue
            except OSError as exc:
                unread.append(f"{path} ({type(exc).__name__})")
    if found:
        return _written(found)
    return _unconfirmed(f"{unread[0]} could not be read") if unread else ""


def _name_of(pid: int) -> str:
    try:
        return (stopping._PROC / str(pid) / "comm").read_text().strip()
    except OSError:
        return "a process"


def _changed_files(root: Path, since: float, unread: list[str], looked: set[str]) -> Iterator[str]:
    """This user's regular files under `root` whose inode changed after `since` — the change time,
    which a command cannot set back. A directory already looked through is not entered again."""
    me = os.geteuid()

    def cannot(exc: OSError) -> None:
        # another user's directory is one a command run as this user could not write to either
        try:
            if os.lstat(exc.filename).st_uid == me:
                unread.append(f"{exc.filename} ({type(exc).__name__})")
        except OSError:
            pass

    for folder, inside, names in os.walk(os.path.realpath(root), onerror=cannot):
        if folder in looked:
            inside.clear()
            continue
        looked.add(folder)
        for name in names:
            path = os.path.join(folder, name)
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if (st.st_mode & 0o170000 == 0o100000 and st.st_ctime >= since
                    and (me == 0 or st.st_uid == me)):
                yield path


# ── the container box: a sidecar of the platform's own ───────────────────────────────────────────

#: What the sidecar runs. It shares the box's process namespace and reads the box's files through
#: its first process, so nothing of the client's image is run or trusted, and whatever user
#: `setup:` became is seen. It is never given the token: it names what is still running on its
#: standard error, or writes as tar, on its standard output, every file changed since the box
#: started. The box's own processes are its first one and
#: the keep-alive, known by its command (`ContainerSandbox.prepare` starts `sleep infinity`), which
#: is the first one itself on a daemon that gave the box no init. Started before anything else, it
#: is the lowest number with that command, so a second `sleep infinity` is one `setup:` left.
_LOOK = r"""
exec 5>&2 2>/dev/null
me=$(readlink /proc/self/ns/mnt) || exit 4
tries=0
while :; do
  keep=; left=
  for p in $(ls /proc | grep -E '^[0-9]+$' | sort -n); do
    [ "$(readlink /proc/$p/ns/mnt)" != "$me" ] || continue
    case "$(sed -n 's/^State:[[:space:]]*//p' /proc/$p/status)" in ''|Z*|X*) continue;; esac
    ours=$(tr '\0' ' ' </proc/$p/cmdline)
    [ -n "$keep" ] || [ "$ours" != "sleep infinity " ] || { keep=$p; continue; }
    [ "$p" = 1 ] || left="$left, $(sed -n 's/^Name:[[:space:]]*//p' /proc/$p/status) (pid $p)"
  done
  [ -n "$left" ] || break
  tries=$((tries + 1))
  [ $tries -le GRACE ] || { echo "${left#, }" >&5; exit 3; }
  sleep 1
done
exec 2>&5
[ -n "$keep" ] || { echo "the box's own process was not found" >&2; exit 4; }
boot=$(sed -n 's/^btime //p' /proc/stat)
began=$(sed 's/.*) //' /proc/1/stat | cut -d' ' -f20)
since=$((boot + began / 100 - SKEW)) && cd /proc/1/root || exit 4
find . \( -path ./proc -o -path ./sys \) -prune -o -type f -exec sh -c '
  since=$1; shift; n=$#
  stat -c %Z "$@" >/scan/times || since=0
  for f do
    read -r changed <&3
    [ "${changed:-$since}" -lt "$since" ] || set -- "$@" "$f"
  done 3</scan/times
  shift $n
  [ $# = 0 ] || tar -cf - "$@" || : >/scan/unread' sh "$since" {} + || : >/scan/unread
[ ! -e /scan/unread ]
"""


def left_in_the_container(cname: str, handed: Handed) -> str:
    """What still holds the token in the box `cname` after `setup:` ran, or "". The files come out
    of the box as they are and are read here, so the box's own tools say nothing about them."""
    from beeverforge.adapters.preview.compose import UTILITY_IMAGE

    look = f"{cname}-setup-look"
    argv = ["docker", "run", "--rm", "--name", look, "--pid", f"container:{cname}",
            "--network", "none", "--cap-drop", "ALL", "--cap-add", "SYS_PTRACE",
            "--cap-add", "DAC_READ_SEARCH", "--security-opt", "no-new-privileges",
            "--read-only", "--tmpfs", "/scan", UTILITY_IMAGE, "sh", "-c",
            _LOOK.replace("GRACE", str(GRACE_SECONDS)).replace("SKEW", str(_SKEW))]
    found: list[str] = []
    with tempfile.TemporaryFile() as said:
        try:
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=said)
        except OSError as exc:
            return _unconfirmed(f"docker could not be asked ({type(exc).__name__})")
        wall = threading.Timer(LOOK_SECONDS, proc.kill)
        wall.start()
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|", ignore_zeros=True) as files:
                for member in files:
                    if member.isreg() and handed.within(files.extractfile(member)):
                        found.append("/" + member.name.removeprefix("./"))
                    files.members.clear()  # it keeps every header it has read
        except (tarfile.TarError, OSError):
            pass  # an empty or cut stream: the exit code below says which
        finally:
            proc.stdout.close()
            code = proc.wait()
            wall.cancel()
            if code < 0:  # stopped at the wall; a daemon that hangs here too changes no answer
                with suppress(OSError, subprocess.SubprocessError):
                    subprocess.run(["docker", "rm", "-f", look], capture_output=True, timeout=120)
        said.seek(0)
        words = said.read().decode(errors="replace")
    if code == 3:
        return _running([re.sub(r"\s+", " ", words).strip()[:300]])
    if found:
        return _written(found)
    if code != 0:
        return _unconfirmed(f"the short-lived {UTILITY_IMAGE} container that looks through the box "
                            f"exited {code} ({words.strip() or 'nothing said'})")
    return ""
