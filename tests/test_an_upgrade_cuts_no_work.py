"""#1297 — `install.sh --force` starts the new worker beside the running one, which retires: it
takes no new work, finishes what it holds and goes. A retiring worker stops listening to chat.

The installer is RUN, with a `docker` that keeps which worker containers exist and records every
call. The sequence was proved on a real Docker engine; the stub answers what that engine did."""

from __future__ import annotations

import asyncio
import os
import pathlib
import shutil
import signal
import subprocess
import threading

import pytest

from beeverforge.adapters.channel import ChannelAdapter, StoppableChannel
from beeverforge.observability import health
from beeverforge.runtime.temporal import retire, worker

ROOT = pathlib.Path(__file__).resolve().parent.parent
INSTALLER = ROOT / "install.sh"

needs_a_posix_shell = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("sh", "sha256sum", "awk")),
    reason="this machine cannot drive the installer")

# `$STATE/running` and `$STATE/exited` hold the worker containers, `$STATE/retired` the ones whose
# restart policy is `no`. A daemon on tcp:// needs no socket.
_DOCKER = r"""#!/bin/sh
printf '%s\n' "$*" >> "$STATE/argv"
has() { grep -qx "$1" "$STATE/$2" 2>/dev/null; }
drop() { grep -vx "$1" "$STATE/$2" > "$STATE/tmp" 2>/dev/null; mv "$STATE/tmp" "$STATE/$2"; }
case "$1" in
context) echo tcp://daemon:2375 ;;
compose)
    case " $* " in
    *" config --services "*) printf 'temporal\nworker\ncore\npanel\n' ;;
    *" ps -aq --status exited "*) cat "$STATE/exited" 2>/dev/null ;;
    *" ps -aq "*) cat "$STATE/running" "$STATE/exited" 2>/dev/null ;;
    *" ps -q "*) cat "$STATE/running" 2>/dev/null ;;
    *" --dry-run "*)
        # a line for each worker, each by its own name; a retired one is on its way out
        for id in $(cat "$STATE/running" 2>/dev/null); do
            said=$CHANGE
            ! has "$id" retired || said=Stopping
            echo " DRY-RUN MODE -  Container bf-worker-$id  $said" >&2
        done ;;
    *" --scale "*) [ -z "$SCALE_FAILS" ] || exit 1; echo new >> "$STATE/running" ;;
    esac ;;
exec) [ "$2" != "$CANNOT" ] || exit 1 ;;
inspect)
    case "$3" in
    *RestartPolicy*) if has "$4" retired; then echo no; else echo unless-stopped; fi ;;
    *.Name*) echo "/bf-worker-$4" ;;
    *container-number*) echo 2 ;;
    *State.Running*) if has "$4" running; then echo true; else echo false; fi ;;
    esac ;;
update) if [ "$2" = --restart=no ]; then echo "$3" >> "$STATE/retired"; else drop "$3" retired; fi ;;
kill) [ -z "$KILL_FAILS" ] || exit 1
      if [ -n "$IDLE" ]; then drop "$3" running; echo "$3" >> "$STATE/exited"; fi ;;
logs) echo "INFO BEEVERFORGE_RETIRING: taking no new work; 3 activities still running are let" ;;
rm) drop "$2" exited ;;
esac
exit 0
"""

_CURL = r"""#!/bin/sh
printf '%s\n' "$*" >> "$STATE/curls"
out=""; prev=""
for a in "$@"; do [ "$prev" = "-o" ] && out="$a"; prev="$a"; done
[ -n "$out" ] || exit 0
case "$out" in
  */SHA256SUMS) d=$(dirname "$out"); ( cd "$d" && sha256sum ./* | sed 's| \./| |' > ../sums \
    && mv ../sums SHA256SUMS ) ;;
  *) : > "$out" ;;
esac
exit 0
"""


class Install:
    def __init__(self, home: pathlib.Path, *, running=("old",), exited=(), retired=(),
                 change="Recreate", force=True, args=(), **switches):
        self.state = home / "state"
        binaries, target = home / "bin", home / "target"
        for folder in (self.state, binaries, target):
            folder.mkdir()
        for name, ids in (("running", running), ("exited", exited), ("retired", retired)):
            (self.state / name).write_text("".join(f"{i}\n" for i in ids))
        for name, body in (("docker", _DOCKER), ("curl", _CURL), ("sleep", "#!/bin/sh\n")):
            (binaries / name).write_text(body)
            (binaries / name).chmod(0o755)
        if force:
            (target / ".env.compose").write_text("BEEVERFORGE_WORK_DIR=" + str(home / "work") + "\n")
            args = ("--force", *args)
        env = {k: v for k, v in os.environ.items() if not k.startswith("BEEVERFORGE_")}
        env.update({"PATH": f"{binaries}:{env['PATH']}", "STATE": str(self.state),
                    "BEEVERFORGE_WORK_DIR": str(home / "work"), "CHANGE": change,
                    "CANNOT": "", "SCALE_FAILS": "", "KILL_FAILS": "", "IDLE": ""})
        env.update({k.upper(): v for k, v in switches.items()})
        self.done = subprocess.run(
            ["sh", str(INSTALLER), "--version", "v9.9.9", "--dir", str(target), *args],
            cwd=home, capture_output=True, text=True, timeout=180, env=env)
        assert self.done.returncode == 0, self.done.stdout[-2000:] + self.done.stderr[-2000:]
        self.said = self.done.stdout
        log = self.state / "argv"
        self.calls = log.read_text().splitlines() if log.exists() else []

    def ids(self, which: str) -> list[str]:
        return (self.state / which).read_text().split()

    def ups(self) -> list[str]:
        """What each real `up` was asked, after `compose --env-file .env.compose`."""
        return [c.split(".env.compose ", 1)[1] for c in self.calls
                if " up -d" in c and "--dry-run" not in c]

    def acts(self) -> list[str]:
        return [c for c in self.calls if c.split()[0] in ("update", "kill")]

    def at(self, start: str) -> int:
        return next(i for i, c in enumerate(self.calls) if start in c)


OTHERS = "up -d --no-deps temporal core panel"
BESIDE = "up -d --no-deps --no-recreate --scale worker=2 worker"
TOLD = ["update --restart=no old", "kill --signal=USR1 old"]
AS_BEFORE = "so the worker is replaced as before"


@needs_a_posix_shell
def test_a_worker_that_can_retire_is_replaced_beside_itself(tmp_path):
    run = Install(tmp_path)

    # never a plain `up`, which would recreate or remove the old one
    assert run.ups() == [OTHERS, BESIDE]
    assert run.acts() == TOLD
    # the new one is up before the old one stops taking work
    assert run.at("--scale") < run.at("exec new python -c") < run.at("update --restart=no")
    assert run.at("update --restart=no") < run.at("kill --signal=USR1")
    assert run.ids("running") == ["old", "new"]
    assert "rm old" not in run.calls
    assert "(activities: 3)" in run.said
    assert "exec --index 2 worker beeverforge preflight" in run.said
    assert "rm -f worker" in run.said


@needs_a_posix_shell
@pytest.mark.parametrize(("switches", "told"), [
    pytest.param({"cannot": "old"}, [], id="the running one cannot retire"),
    pytest.param({"cannot": "new"}, [], id="the new one never comes up"),
    pytest.param({"scale_fails": "1"}, [], id="no worker starts beside it"),
    pytest.param({"kill_fails": "1"},
                 [*TOLD, "update --restart=unless-stopped old"], id="the signal fails"),
])
def test_what_does_not_hold_ends_in_the_plain_up_of_before(tmp_path, switches, told):
    run = Install(tmp_path, **switches)

    assert run.ups()[-1] == "up -d"
    assert run.acts() == told
    assert run.said.count(AS_BEFORE) == 1
    assert "old" not in run.ids("retired")


@needs_a_posix_shell
def test_a_rerun_that_changes_nothing_in_the_worker_does_what_it_did(tmp_path):
    run = Install(tmp_path, change="Running")

    assert run.ups() == ["up -d"]
    assert run.acts() == []
    assert AS_BEFORE not in run.said


@needs_a_posix_shell
def test_a_rerun_while_one_is_retiring_does_not_stop_it(tmp_path):
    """A plain `up` converges on one worker, and removes the retiring one."""
    run = Install(tmp_path, running=("going", "old"), retired=("going",), change="Running")

    assert run.ups() == [OTHERS]
    assert run.acts() == []


@needs_a_posix_shell
def test_a_second_upgrade_leaves_the_first_retiring_one_alone(tmp_path):
    run = Install(tmp_path, running=("going", "old"), retired=("going",))

    assert run.ups() == [OTHERS, "up -d --no-deps --no-recreate --scale worker=3 worker"]
    assert run.acts() == TOLD


@needs_a_posix_shell
def test_a_retired_worker_that_ended_is_removed_before_any_up(tmp_path):
    """`up` would start it again instead of creating a worker."""
    run = Install(tmp_path, exited=("ended",), retired=("ended",))

    assert run.at("rm ended") < run.at(" up -d")
    assert run.ups() == [OTHERS, BESIDE]


@needs_a_posix_shell
def test_an_idle_worker_that_ends_at_once_is_removed_at_once(tmp_path):
    run = Install(tmp_path, idle="1")

    assert "rm old" in run.calls
    assert "takes no new work" not in run.said
    assert "exec worker beeverforge preflight" in run.said


@needs_a_posix_shell
def test_the_installer_waits_on_a_path_the_core_answers(tmp_path):
    """The panel serves `/` with no core behind it, so what is waited for must be the core's."""
    from fastapi.testclient import TestClient

    from beeverforge.api import app

    run = Install(tmp_path)

    asked = [word.split("localhost:8787")[1]
             for line in (run.state / "curls").read_text().splitlines()
             for word in line.split() if word.startswith("http://localhost:")]
    assert asked == ["/healthz"]
    assert TestClient(app.app).get(asked[0]).status_code == 200


@needs_a_posix_shell
def test_a_first_install_looks_for_no_worker(tmp_path):
    run = Install(tmp_path, running=(), force=False)

    assert run.ups() == ["up -d"]
    assert not [c for c in run.calls if " ps " in c]


@needs_a_posix_shell
def test_a_dry_run_says_it_and_asks_compose_nothing(tmp_path):
    run = Install(tmp_path, args=("--dry-run",))

    assert "replaced beside itself" in run.said
    assert not [c for c in run.calls if c.startswith(("compose", "update", "kill", "exec"))]


# ── what `install.sh` asks inside the running worker ────────────────────────────────────────────


def _process(proc: pathlib.Path, pid: int, argv: str, caught: int) -> None:
    folder = proc / str(pid)
    folder.mkdir(parents=True)
    (folder / "cmdline").write_bytes(argv.replace(" ", "\0").encode() + b"\0")
    (folder / "status").write_text(f"Name:\tx\nSigCgt:\t{caught:016x}\n")


@pytest.mark.skipif(not hasattr(signal, "SIGUSR1"), reason="no SIGUSR1 here")
@pytest.mark.parametrize(("argv", "handled", "said"), [
    ("python -m beeverforge.runtime.temporal.worker", True, True),
    ("/usr/local/bin/python3.12 -m beeverforge.runtime.temporal.worker", True, True),
    # still booting: the signal would kill it
    ("python -m beeverforge.runtime.temporal.worker", False, False),
    # a supervisor's child hands nothing on
    ("python -m beeverforge.cli up", True, False),
])
def test_only_a_worker_that_handles_the_signal_now_can_be_told_to_retire(
        tmp_path, argv, handled, said):
    usr1 = 1 << (signal.SIGUSR1 - 1)
    # the init names the module too
    _process(tmp_path, 1, "tini -s -- python -m beeverforge.runtime.temporal.worker", usr1)
    _process(tmp_path, 7, argv, usr1 if handled else 1 << (signal.SIGTERM - 1))

    assert retire.listening(tmp_path) is said


# ── the chat listeners of a retiring worker ─────────────────────────────────────────────────────


class _Listens:
    def __init__(self, raises=False):
        self.raises, self.stopped = raises, threading.Event()

    def stop_listeners(self):
        self.stopped.set()
        if self.raises:
            raise OSError("socket already gone")


def test_every_adapter_that_can_stop_is_asked_and_one_that_fails_is_a_line(caplog):
    broken, fine = _Listens(raises=True), _Listens()

    worker.stop_channel_listeners([broken, object(), fine])

    assert broken.stopped.is_set() and fine.stopped.is_set()
    lines = [r.getMessage() for r in caplog.records if "did not stop" in r.getMessage()]
    assert len(lines) == 1 and "'_Listens'" in lines[0]


def test_stopping_is_optional_for_a_channel():
    class Without:
        def say(self, *, project, channel, text): return True
        def mention(self, person, **kw): return person
        def start_listeners(self): return None

    assert isinstance(Without(), ChannelAdapter)
    assert not isinstance(Without(), StoppableChannel)
    assert isinstance(_Listens(), StoppableChannel)


class _Worker:
    def __init__(self):
        self.ended = asyncio.Event()

    async def run(self):
        await self.ended.wait()

    async def shutdown(self):
        self.ended.set()


@pytest.mark.skipif(not hasattr(signal, "SIGUSR1"), reason="no SIGUSR1 here")
@pytest.mark.parametrize(("signum", "stops"), [("SIGUSR1", True), ("SIGTERM", False)])
async def test_only_a_retire_stops_the_listeners(signum, stops):
    health.forget()
    channel = _Listens()
    try:
        serving = asyncio.ensure_future(worker.serve([_Worker()], [channel]))
        await asyncio.sleep(0.05)
        os.kill(os.getpid(), getattr(signal, signum))
        await asyncio.wait_for(serving, 5)
        assert await asyncio.to_thread(channel.stopped.wait, 1 if stops else 0.1) is stops
    finally:
        health.forget()
