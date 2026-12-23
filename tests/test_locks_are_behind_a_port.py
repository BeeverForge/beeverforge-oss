"""Every lock in the core goes through one port, and the product's lock can hold across hosts.

ADR-0022: an axis is agnostic when it is born with two. The lock axis ships `file` — today's
`flock`, and the default — and `shared`, a lease in a directory every host of a deployment sees
(one rename is the exclusion; the holder renews its lease, so a killed one is let go after it).
The product's semaphore passes its product key to the port, so two workers on two hosts with
separate journals still take one lock for one product.
"""

from __future__ import annotations

import ast
import errno
import gc
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from beeverforge import locks, plugins
from beeverforge.adapters.lock import registry as lock_registry
from beeverforge.adapters.lock import store
from beeverforge.adapters.lock.base import Lock, Waited
from beeverforge.adapters.lock.file import FileLock
from beeverforge.adapters.lock.registry import (
    AXIS,
    DEFAULT_KIND,
    KIND_ENV,
    LOCKS,
    STORE_ENV,
    build_lock,
)
from beeverforge.adapters.lock.store import SharedStoreLock
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parents[1]


def test_the_lock_axis_is_born_with_two_kinds_and_file_is_the_default(monkeypatch, tmp_path):
    monkeypatch.delenv(KIND_ENV, raising=False)
    monkeypatch.setenv(STORE_ENV, str(tmp_path / "store"))

    assert AXIS == "lock" and AXIS in plugins.AXES
    assert DEFAULT_KIND == "file" and lock_registry.kind() == "file"
    assert {"file", "shared"} <= set(LOCKS)
    built = build_lock(tmp_path / "a.lock")
    assert isinstance(built, Lock) and isinstance(built, FileLock)


def test_a_deployment_selects_the_shared_kind_for_every_lock(monkeypatch, tmp_path):
    monkeypatch.setenv(KIND_ENV, "shared")
    monkeypatch.setenv(STORE_ENV, str(tmp_path / "store"))

    assert lock_registry.kind() == "shared"
    assert isinstance(locks.lock_for(tmp_path / "a.lock"), SharedStoreLock)
    assert isinstance(locks.lock_beside(tmp_path / "state.json"), SharedStoreLock)


def test_the_shared_kind_refuses_to_start_without_a_shared_store(monkeypatch, tmp_path):
    monkeypatch.setenv(KIND_ENV, "shared")
    monkeypatch.delenv(STORE_ENV, raising=False)

    with pytest.raises(ValueError, match=STORE_ENV):
        build_lock(tmp_path / "a.lock")


def test_an_unknown_lock_kind_raises_naming_what_is_known(monkeypatch, tmp_path):
    monkeypatch.setenv(KIND_ENV, "nope")

    with pytest.raises(ValueError) as raised:
        build_lock(tmp_path / "a.lock")

    said = str(raised.value)
    assert "unknown lock" in said and "known:" in said
    for kind in lock_registry.LOCKS:
        assert kind in said


def test_the_registry_is_not_an_axis_and_keeps_no_lock_provider(monkeypatch, tmp_path):
    monkeypatch.delenv(KIND_ENV, raising=False)

    assert "registry" not in plugins.AXES
    assert "registry" not in LOCKS


def test_a_shared_store_lock_excludes_a_second_holder_and_lets_go(monkeypatch, tmp_path):
    monkeypatch.setenv(KIND_ENV, "shared")
    monkeypatch.setenv(STORE_ENV, str(tmp_path / "shared"))
    held = locks.lock_for(tmp_path / "host-a" / "semaphore.lock", key="product:acme/books")
    other = locks.lock_for(tmp_path / "host-b" / "semaphore.lock", key="product:acme/books")
    ready, release = threading.Event(), threading.Event()

    def hold() -> None:
        with held.held(timeout=10):
            ready.set()
            release.wait(10)

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert ready.wait(10)
        with pytest.raises(Waited):
            other.acquire(timeout=0.2)
    finally:
        release.set()
        thread.join(10)

    other.acquire(timeout=5)
    other.release()


@pytest.fixture
def shared(monkeypatch, tmp_path):
    """The deployment's locks held across hosts, in a directory of this test's own."""
    monkeypatch.setenv(KIND_ENV, "shared")
    monkeypatch.setenv(STORE_ENV, str(tmp_path / "shared"))
    return tmp_path / "shared"


def _elsewhere(work):
    """`work()` on another thread, which holds nothing this one holds: what it returned."""
    got: list = []
    thread = threading.Thread(target=lambda: got.append(work()))
    thread.start()
    thread.join(30)
    assert got, "the other thread did not end"
    return got[0]


_DIES_HOLDING = """
import sys, time
from beeverforge import locks
from beeverforge.adapters.lock import store
store.LEASE_SECONDS, store.RENEW_SECONDS = 4.0, 0.3
locks.lock_for("x", key="product:books").acquire(timeout=10)
print("held", flush=True)
time.sleep(120)
"""


def test_a_host_that_dies_holding_a_lock_is_let_go_and_a_live_one_never_is(
        monkeypatch, shared, caplog):
    monkeypatch.setattr(store, "LEASE_SECONDS", 4.0)
    host = subprocess.Popen([sys.executable, "-c", _DIES_HOLDING], cwd=ROOT, text=True,
                            stdout=subprocess.PIPE)
    try:
        assert host.stdout.readline().strip() == "held"
        lock = locks.lock_for("y", key="product:books")
        with pytest.raises(Waited):  # longer than a lease: the holder renews it
            lock.acquire(timeout=6)
        host.kill()
        host.wait(10)
        lock.acquire(timeout=30)
        lock.release()
    finally:
        host.kill()
        host.wait(10)
    assert "BEEVERFORGE_LOCK_EXPIRED" in caplog.text
    assert list((shared / "locks").iterdir()) == []


def test_a_waiter_that_puts_aside_a_live_lock_puts_it_back(monkeypatch, shared):
    """Between its look and its rename, another waiter had let the dead one go and a third had
    taken the lock."""
    lock = locks.lock_for("x", key="product:books")
    really = store._dead
    lock.acquire(timeout=5)
    try:
        monkeypatch.setattr(store, "_dead",
                            lambda where: True if where == lock._dir else really(where))
        assert lock._put_aside_the_dead() is False
        monkeypatch.setattr(store, "_dead", really)
        with pytest.raises(Waited):
            SharedStoreLock("y", key="product:books", root=shared)._take(time.monotonic(), 0)
    finally:
        lock.release()
    assert list((shared / "locks").iterdir()) == []


def test_a_lock_let_go_while_it_was_asked_for_is_waited_for_not_an_error(monkeypatch, shared):
    lock = locks.lock_for("x", key="product:books")
    really, refused = os.rename, []

    def rename(src, dst):
        if not refused:
            refused.append(dst)     # another's stood there, and is gone by the time it is looked at
            raise OSError(errno.ENOTEMPTY, "Directory not empty")
        really(src, dst)

    monkeypatch.setattr(store.os, "rename", rename)
    lock.acquire(timeout=5)
    lock.release()
    assert len(refused) == 1


@pytest.mark.parametrize("kind", ["file", "shared"])
def test_what_a_process_keeps_of_a_lock_goes_with_its_last_user(monkeypatch, shared, kind):
    from beeverforge.adapters.lock import base

    monkeypatch.setenv(KIND_ENV, kind)
    before = set(base._GUARDS)
    for n in range(50):
        with locks.lock_for(shared.parent / f"{n}.lock").held(timeout=5):
            pass
    gc.collect()
    assert set(base._GUARDS) <= before


def test_a_holder_whose_lock_was_taken_says_so_and_does_not_let_the_others_go(
        monkeypatch, shared, caplog):
    monkeypatch.setattr(store, "RENEW_SECONDS", 0.05)
    lock = locks.lock_for("x", key="product:books")
    lock.acquire(timeout=5)
    store._write_owner(lock._dir, "another host")
    until = time.monotonic() + 20
    while "BEEVERFORGE_LOCK_LOST" not in caplog.text and time.monotonic() < until:
        time.sleep(0.02)
    lock.release()
    assert "BEEVERFORGE_LOCK_LOST" in caplog.text
    assert store._owner(lock._dir)["token"] == "another host"


def test_a_lock_taken_twice_on_one_thread_is_let_go_through_any_object_of_it(shared):
    first, second = (locks.lock_for(n, key="product:books") for n in ("x", "y"))
    first.acquire(timeout=5)
    second.acquire(timeout=0)
    first.release()
    assert _elsewhere(lambda: _taken(first)) is False
    second.release()
    assert _elsewhere(lambda: _taken(first)) is True
    assert list((shared / "locks").iterdir()) == []


def _taken(lock) -> bool:
    try:
        lock.acquire(timeout=0)
    except Waited:
        return False
    lock.release()
    return True


@pytest.mark.parametrize("kind", ["file", "shared"])
def test_a_box_knows_the_caches_checkout_whichever_kind_the_lock_is(
        monkeypatch, tmp_path, shared, kind):
    """The box asks whether the key's lock file is there: with a kind that keeps its lock
    elsewhere, a worktree was added to a tree a sync was about to swap."""
    from beeverforge.adapters.sandbox import worktree
    from beeverforge.runtime import repo_cache

    monkeypatch.setenv(KIND_ENV, kind)
    root = tmp_path / "cache"
    served = root / "acme"
    served.mkdir(parents=True)
    with worktree._cache_key_held(served):
        assert not repo_cache.served_lock(served).held_here(), "no sync has made this checkout"
    with repo_cache._syncing(root, "acme"):
        pass
    with worktree._cache_key_held(served):
        assert repo_cache.served_lock(served).held_here()
        assert _elsewhere(lambda: _taken(repo_cache.served_lock(served))) is False


@pytest.mark.parametrize("kind", ["file", "shared"])
def test_the_turn_a_thread_is_in_reads_as_running(monkeypatch, tmp_path, shared, kind):
    from beeverforge.roles import running, techlead_session

    monkeypatch.setenv(KIND_ENV, kind)
    home = tmp_path / "home"
    assert techlead_session._busy(home) is False
    with running.one_turn_at_a_time(home):
        assert techlead_session._busy(home) is True
        assert _elsewhere(lambda: techlead_session._busy(home)) is True
    assert techlead_session._busy(home) is False


def test_a_queue_whose_lock_stays_held_works_on_the_file_as_it_is(monkeypatch, tmp_path):
    from beeverforge.adapters.rate_limit import RateLimited
    from beeverforge.adapters.tracker import deferred

    class _Limited:
        def comment(self, ref, body):
            raise RateLimited("the hour's budget is spent", reset_at=2_000.0)

    monkeypatch.delenv(KIND_ENV, raising=False)
    monkeypatch.setattr(deferred, "QUEUE_LOCK_SECONDS", 0.1)
    path = tmp_path / "queue.json"
    ours, theirs = (deferred.DeferringTracker(_Limited(), clock=lambda: 1_000.0, path=path)
                    for _ in range(2))
    theirs.comment("7", "queued by another process")
    held, let_go = threading.Event(), threading.Event()

    def hold():
        with locks.lock_for(path.with_suffix(".lock"),
                            key=f"deferred-tracker:{path}").held(timeout=5):
            held.set()
            let_go.wait(30)

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        assert held.wait(10)
        ours.comment("8", "queued while the lock is held")
    finally:
        let_go.set()
        holder.join(30)
    kept = deferred.DeferringTracker(_Limited(), clock=lambda: 1_000.0, path=path)
    assert sorted(e["ref"] for e in kept.pending) == ["7", "8"]


def _wait_for(path: Path, proc: subprocess.Popen, what: str) -> None:
    deadline = time.monotonic() + 30
    while not path.exists():
        assert proc.poll() is None, f"the holding process died before {what}"
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.02)


_PROJECT = """
import pathlib, sys, time
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product import semaphore

project = Project(name="books", repo_path="/t",
                  product=ProductConfig(docs_repo="acme/books-docs"))
"""

_HOLDER = _PROJECT + """
ready, go, done = map(pathlib.Path, sys.argv[1:4])
with semaphore.held(project, timeout=20):
    ready.write_text("held")
    until = time.monotonic() + 30
    while not go.exists() and time.monotonic() < until:
        time.sleep(0.02)
    done.write_text("done")
"""

_CONTENDER = _PROJECT + """
first_out, done_file, second_out = map(pathlib.Path, sys.argv[1:4])
try:
    with semaphore.held(project, timeout=0.4):
        first = "acquired"
except semaphore.Busy:
    first = "busy"
first_out.write_text(first)
if first == "busy":
    until = time.monotonic() + 30
    while not done_file.exists() and time.monotonic() < until:
        time.sleep(0.02)
    with semaphore.held(project, timeout=20):
        pass
    second_out.write_text("acquired")
"""


def _two_hosts(tmp_path: Path, kind: str) -> tuple[str, bool]:
    """A holder on host A and a contender on host B, each with a journal directory of its own.
    Returns the contender's first answer and whether it took the lock after A let go."""
    shared = tmp_path / "shared"
    shared.mkdir()
    ready, go, done = tmp_path / "ready", tmp_path / "go", tmp_path / "done"
    first, second = tmp_path / "first", tmp_path / "second"
    base = {**os.environ, KIND_ENV: kind, STORE_ENV: str(shared)}
    host_a = {**base, "BEEVERFORGE_LOG_DIR": str(tmp_path / "host-a")}
    host_b = {**base, "BEEVERFORGE_LOG_DIR": str(tmp_path / "host-b")}

    holder = subprocess.Popen([sys.executable, "-c", _HOLDER, str(ready), str(go), str(done)],
                              cwd=ROOT, env=host_a, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    contender = None
    try:
        _wait_for(ready, holder, "host A to take the product's lock")
        contender = subprocess.Popen(
            [sys.executable, "-c", _CONTENDER, str(first), str(done), str(second)],
            cwd=ROOT, env=host_b, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        _wait_for(first, contender, "host B's first try")
        answer = first.read_text()
        go.write_text("go")
        if answer == "busy":
            _wait_for(second, contender, "host B to take the lock after host A let go")
        holder.wait(timeout=30)
        contender.wait(timeout=30)
        assert holder.returncode == 0, holder.stderr.read()
        assert contender.returncode == 0, contender.stderr.read()
        return answer, second.exists()
    finally:
        for proc in (holder, contender):
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


def test_two_workers_on_two_hosts_let_only_one_take_a_products_lock(tmp_path):
    first, after = _two_hosts(tmp_path, "shared")

    assert first == "busy", "host B took the product's lock while host A held it"
    assert after, "host B never took the lock after host A let go"


def test_the_file_kind_holds_on_one_host_only(tmp_path):
    first, _after = _two_hosts(tmp_path, "file")

    assert first == "acquired", (
        "with separate journals the file kind should not have held across hosts; the two-host "
        "test above would otherwise pass for the wrong reason")


#: One lock in the core stands outside the port on purpose: the pytest plugin copied into an
#: agent's box, where only the project's interpreter and pytest are guaranteed (`session_guard`).
_STANDALONE = {
    "beeverforge/orchestrator/session_guard.py":
        "a pytest plugin copied into a client's box under the project's own pytest; it imports the "
        "standard library and pytest only",
}
#: The compatibility facade re-exports the file adapter's class for tests that patch it; it never
#: constructs a lock itself.
_FACADES = {"beeverforge/util/filelock.py"}


def _lock_escapes(root: Path) -> list[str]:
    """Every core file that takes a lock outside the port: imports fcntl, imports FileLock, or
    constructs FileLock directly. The adapters under `adapters/lock/` and the compatibility facade
    are the port itself; the standalone box plugin is the one declared exception."""
    offenders: list[str] = []
    for path in sorted((root / "beeverforge").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel.startswith("beeverforge/adapters/lock/") or rel in _FACADES or rel in _STANDALONE:
            continue
        tree = parsed(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                if any(alias.name.split(".")[0] == "fcntl" for alias in node.names):
                    offenders.append(f"{rel}:{node.lineno} imports fcntl")
            elif isinstance(node, ast.ImportFrom):
                module = (node.module or "").split(".")[0]
                if module == "fcntl":
                    offenders.append(f"{rel}:{node.lineno} imports from fcntl")
                if any(alias.name == "FileLock" for alias in node.names):
                    offenders.append(f"{rel}:{node.lineno} imports FileLock")
            elif isinstance(node, ast.Call):
                name = getattr(node.func, "id", "") or getattr(node.func, "attr", "")
                if name == "FileLock":
                    offenders.append(f"{rel}:{node.lineno} constructs FileLock")
    return offenders


@pytest.mark.whole_tree
def test_every_lock_in_the_core_goes_through_the_port():
    offenders = _lock_escapes(ROOT)

    assert not offenders, (
        "these files take a lock outside the lock port (beeverforge.locks / adapters/lock):\n  "
        + "\n  ".join(offenders))
    scanned = list((ROOT / "beeverforge").rglob("*.py"))
    assert len(scanned) > 80, f"scanned only {len(scanned)} files — run from the repository root"


def test_the_guard_sees_a_planted_fcntl_or_direct_file_lock(tmp_path):
    planted = tmp_path / "beeverforge" / "rogue.py"
    planted.parent.mkdir(parents=True)
    planted.write_text(
        "import fcntl\n"
        "from beeverforge.adapters.lock.file import FileLock\n"
        "def take():\n"
        "    return FileLock('x')\n")
    allowed = tmp_path / "beeverforge" / "adapters" / "lock" / "file.py"
    allowed.parent.mkdir(parents=True)
    allowed.write_text("import fcntl\nclass FileLock:\n    pass\n")

    found = _lock_escapes(tmp_path)

    assert any("rogue.py" in f and "imports fcntl" in f for f in found), found
    assert any("rogue.py" in f and "imports FileLock" in f for f in found), found
    assert any("rogue.py" in f and "constructs FileLock" in f for f in found), found
    assert not any("adapters/lock/file.py" in f for f in found), found
