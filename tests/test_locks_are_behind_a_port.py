"""Every lock the deployed processes take goes through one port, and the product's lock can hold
across hosts (one standalone box test plugin keeps its own, declared below).

ADR-0022: an axis is agnostic when it is born with two. The lock axis ships `file` — today's
`flock`, and the default — and `shared`, a lease in a directory every host of a deployment sees
(mkdir is the exclusion; the holder writes a token and renews a lease, so a killed holder is let go
after the lease). The product's semaphore passes its product key to the port, so two workers on two
hosts with separate journals still take one lock for one product.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from beeverforge import locks, plugins
from beeverforge.adapters.lock import registry as lock_registry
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


def test_a_contender_that_saw_a_stale_lease_does_not_clear_the_new_holder(monkeypatch, tmp_path):
    monkeypatch.setenv(KIND_ENV, "shared")
    monkeypatch.setenv(STORE_ENV, str(tmp_path / "shared"))
    contender = locks.lock_for(tmp_path / "host-a" / "semaphore.lock", key="product:acme/books")
    holder = locks.lock_for(tmp_path / "host-b" / "semaphore.lock", key="product:acme/books")
    contender._dir.mkdir(parents=True)
    (contender._dir / "owner.json").write_text(
        json.dumps({"token": "dead", "expires": time.time() - 10}), encoding="utf-8")
    assert contender._stale()
    holder.acquire(timeout=5)
    try:
        assert contender._clear_stale() is False
        owner = holder._owner()
        assert owner is not None and owner.get("token") == holder._token, (
            "a contender cleared a live lease another host took after it saw the old one stale")
        assert holder.held_here()
    finally:
        holder.release()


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


#: One lock in the core stands outside the port on purpose: the pytest plugin copied into a
#: client's box, where only the project's interpreter and pytest are guaranteed and the core
#: package may not be importable (`session_guard`).
_STANDALONE = {
    "beeverforge/orchestrator/session_guard.py":
        "a pytest plugin copied into a client's box under the project's own pytest, where the "
        "core package may not be importable; it imports the standard library and pytest only",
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
    standalone = tmp_path / "beeverforge" / "orchestrator" / "session_guard.py"
    standalone.parent.mkdir(parents=True)
    standalone.write_text("import fcntl\n")

    found = _lock_escapes(tmp_path)

    assert any("rogue.py" in f and "imports fcntl" in f for f in found), found
    assert any("rogue.py" in f and "imports FileLock" in f for f in found), found
    assert any("rogue.py" in f and "constructs FileLock" in f for f in found), found
    assert not any("adapters/lock/file.py" in f for f in found), found
    assert not any("orchestrator/session_guard.py" in f for f in found), found
