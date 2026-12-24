# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
import stat
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product import engine
from beeverforge.product.engine import Message
from beeverforge.product.role import ProductAnswer, ProductRole, read_answer

LANG = "pt-BR"


def _project(language: str = LANG) -> Project:
    return Project(name="books", repo_path="/work/books", language=language,
                   product=ProductConfig(docs_repo="acme/books-docs", admins=["U0ADMIN"],
                                         agent_name="Nina"))


def _tool(name: str, **inp) -> dict:
    return {"type": "assistant", "message": {"id": f"m-{name}", "content": [
        {"type": "tool_use", "name": name, "input": inp}]}}


def _harness(tmp_path: Path, script: list[tuple[float, dict]], *, then_sleep: float = 0.0,
             pidfile: Path | None = None) -> str:
    """An executable that ignores its arguments and writes `script` — `(seconds to wait, event)` —
    flushing each line, then (optionally) hangs for `then_sleep` seconds as a model that is still
    thinking would."""
    path = tmp_path / "fake-claude"
    path.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, time\n"
        f"PID = {str(pidfile)!r}\n"
        "if PID:\n    open(PID, 'w').write(str(os.getpid()))\n"
        f"SCRIPT = json.loads({json.dumps(json.dumps(script))})\n"
        "sys.stdin.read() if not sys.stdin.isatty() else None\n"
        "for wait, event in SCRIPT:\n"
        "    time.sleep(wait)\n"
        "    print(json.dumps(event), flush=True)\n"
        f"time.sleep({then_sleep})\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


class _Box(WorktreeSandbox):
    """The real worktree box, with the harness it is told about instead of the one on the PATH."""

    def __init__(self, root: Path, harness: str) -> None:
        super().__init__(root=root)
        self._fake = harness

    def harness_path(self, name: str) -> str:
        return self._fake


class _Memory:
    """The transcript, kept in a list with the kind each line was recorded as."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, project, *, thread, role, text, **kw):
        self.rows.append({"role": role, "text": text, **kw})
        return f"ts{len(self.rows)}"


@pytest.fixture
def memory(monkeypatch) -> _Memory:
    from beeverforge.memory import transcript

    mem = _Memory()
    monkeypatch.setattr(transcript, "record", mem.record)
    monkeypatch.setattr(transcript, "supersede", lambda *a, **k: 0)
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    monkeypatch.setattr(transcript, "recent_window", lambda *a, **k: transcript.Window(turns=[]))
    monkeypatch.setattr(engine, "_with_elsewhere", lambda project, conversation, *a, **k:
                        conversation)
    return mem


@pytest.fixture
def metered(monkeypatch) -> list:
    from beeverforge.product import role as role_mod

    seen: list = []
    monkeypatch.setattr(role_mod, "meter", lambda project, harness, res, phase, **kw:
                        seen.append((phase, res, kw)))
    return seen


class _Staged:
    """What the module would have staged or written: the turn that is stopped must not."""

    def __init__(self) -> None:
        self.calls: list[str] = []


class _Module:
    """The product module with the model path REAL: it asks through a real `ProductRole._ask` on
    the real box with the fake harness, and reads the answer the way the role does. What a turn
    would stage after the answer is `stage`, and it is counted."""

    def __init__(self, tmp_path: Path, harness: str, staged: _Staged, agent=None) -> None:
        self.tmp_path, self.harness, self.staged = tmp_path, harness, staged
        self.role = ProductRole(agent or ClaudeCodeAdapter(), project_name="books",
                                language=LANG)

    def settle_acceptance(self, text):
        return None

    def close_decisions_answered(self, *, channel=""):
        return 0

    def context(self, **_kw):
        from beeverforge.product.corpus import Corpus

        return SimpleNamespace(available=True, reason="", corpus=Corpus())

    def answer(self, question, *, context="", conversation="", pending=""):
        box = _Box(self.tmp_path, self.harness)
        ws = Workspace(path=self.tmp_path, branch="main", base_branch="main")
        res = self.role._ask(box, ws, question, "product_answer")
        text = res.summary if res.ok else ""
        out = read_answer(text, raw=res.raw_output or "")
        return out if res.ok else ProductAnswer(ok=False, error="the harness failed")

    def draft(self, request, *, asked_by=""):
        self.staged.calls.append(f"draft:{request}")
        return ProductAnswer(ok=False, error="nothing to draft")


def _turn_in_a_thread(project, module, stopper, partials, *, text="exportar em PDF?"):
    out: dict = {}

    def _run():
        try:
            out["replies"] = engine.turn(
                project, Message(project="books", conversation="C0PROD", room="C0PROD",
                                 speaker="U0CLIENT", text=text, id="m1"),
                module=module, partial=partials, halt=stopper)
        except BaseException as exc:  # noqa: BLE001 — carried to the test's thread
            out["error"] = exc

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return thread, out
