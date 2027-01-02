# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
import sys
import textwrap
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.memory import transcript
from beeverforge.product import engine
from beeverforge.roles import places, session
from beeverforge.roles.tool import Act, Done, Tool, arguments

#: Claude Code, as far as the platform depends on it. Its plan is one entry per run.
CLI = '''
import json, os, subprocess, sys, time
HERE = {here!r}
argv = sys.argv[1:]
def after(flag): return argv[argv.index(flag) + 1] if flag in argv else ""
runs = HERE + "/runs.jsonl"
n = len(open(runs).readlines()) if os.path.exists(runs) else 0
plan = json.load(open(HERE + "/plan.json"))[n]
message = sys.stdin.read()
open(runs, "a").write(json.dumps({{"argv": argv, "env": dict(os.environ), "message": message,
    "cwd": os.getcwd(), "sees": sorted(os.listdir("."))}}) + "\\n")
opens, name = after("--session-id"), after("--session-id") or after("--resume")
kept = os.path.join(os.environ["HOME"], ".claude", "projects", os.getcwd().replace("/", "-"))
mine = os.path.join(kept, name + ".jsonl")
if opens and os.path.exists(mine): sys.exit("Error: Session ID " + name + " is already in use.")
if not opens and not os.path.exists(mine):
    sys.exit("No conversation found with session ID: " + name)
os.makedirs(kept, exist_ok=True)
open(mine, "a").write(json.dumps({{"said": message}}) + "\\n")
def out(**event): print(json.dumps(event), flush=True)
out(type="system", subtype="init", session_id=name)
server = json.load(open(after("--mcp-config")))["mcpServers"]["factory"]
told = []
if plan.get("calls"):
    hands = subprocess.Popen([server["command"], *server["args"]], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
    for i, (tool, given) in enumerate(plan["calls"]):
        out(type="assistant", message={{"content": [{{"type": "tool_use", "id": str(i),
            "name": "mcp__factory__" + tool, "input": given}}]}})
        hands.stdin.write(json.dumps({{"jsonrpc": "2.0", "id": i, "method": "tools/call",
            "params": {{"name": tool, "arguments": given}}}}) + "\\n"); hands.stdin.flush()
        told.append(json.loads(hands.stdout.readline())["result"])
    hands.stdin.close(); hands.wait()
open(HERE + "/told.jsonl", "a").write(json.dumps(told) + "\\n")
if plan.get("dies"): os._exit(137)
if plan.get("waits"): time.sleep(plan["waits"])
text = plan.get("say", "")
for i in range(1, len(text) + 1, 7):
    out(type="stream_event", event={{"type": "content_block_delta",
        "delta": {{"type": "text_delta", "text": text[i - 1:i + 6]}}}})
out(type="assistant", message={{"content": [{{"type": "text", "text": text}}]}})
out(type="result", subtype="success", is_error=bool(plan.get("fails")), result=text or "API Error",
    total_cost_usd=plan.get("cost", 0.0), num_turns=1, session_id=name)
sys.exit(1 if plan.get("fails") else 0)
'''


def _write_down(desk, what: str) -> Done:
    with (desk.home / "written.txt").open("a") as out:
        out.write(what + "\n")
    return Done(text=f"written: {what}", acts=(Act("decision", on="REQ-0007", said=f"{what}."),))


def _propose(desk, title: str) -> str:
    return f"proposal {desk.propose(title=title, why='they asked', must_be_true=['it holds'])}"


TOOLS = (Tool("write", "", arguments({"what": {"type": "string"}}, ["what"]), _write_down,
              writes=True),
         Tool("propose", "", arguments({"title": {"type": "string"}}, ["title"]), _propose))


class World:
    """One project with one conversation, and the program that answers it."""

    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        self.tmp, self.rows = tmp_path, []
        self.cli = tmp_path / "claude"
        (tmp_path / "cli.py").write_text(textwrap.dedent(CLI).format(here=str(tmp_path)))
        self.cli.write_text(f"#!/bin/sh\nexec {sys.executable} {tmp_path}/cli.py \"$@\"\n")
        self.cli.chmod(0o755)
        view = tmp_path / "cache" / "acme-turns" / "turn-1"
        (view / "docs").mkdir(parents=True), (view / "src" / "shop").mkdir(parents=True)
        (view / "docs" / "README.md").write_text("what it promises")
        (view / "src" / "shop" / "app.py").write_text("print('today')")
        self.view = view
        self.project = SimpleNamespace(
            name="acme", language="pt-PT", product=SimpleNamespace(
                conversation="session", agent_name="Nina", admins=["ana"], timezone="",
                docs_repo="acme/context"))
        agent = ClaudeCodeAdapter()
        agent._pool, agent.planner_model = [], "opus"
        sandbox = SimpleNamespace(harness_path=lambda name: str(self.cli), extra_env=())
        self.module = SimpleNamespace(
            project=self.project, _agent=agent, _docs_at="docs", _missing_sources={},
            context=lambda: SimpleNamespace(available=True, name="Shop",
                                            docs_path=str(tmp_path / "cache" / "docs")),
            _workspace=lambda: (sandbox, SimpleNamespace(path=view)), sight=lambda: None,
            release=lambda: None)
        self.metered: list = []
        monkeypatch.setattr(session, "_tools", lambda: TOOLS)
        monkeypatch.setattr(places, "shelf", lambda project: tmp_path / "shelf")
        monkeypatch.setattr(transcript, "rows_of", lambda project, thread: list(self.rows))
        monkeypatch.setattr(transcript, "recent_window", lambda project, **k: transcript.Window(
            turns=[transcript.Turn(role=r["role"], text=r["extra"]["text"], ts=r["ts"],
                                   actor=r["extra"].get("actor", "")) for r in self.rows
                   if r["ts"] != k.get("excluding")]))
        monkeypatch.setattr("beeverforge.product.role.meter",
                            lambda *a, **k: self.metered.append((a, k)))

    @property
    def home(self) -> Path:
        return places.home(self.project, "person:ana")

    def plans(self, *runs: dict) -> None:
        done = self.runs()
        (self.tmp / "plan.json").write_text(json.dumps([{} for _ in done] + list(runs)))

    def runs(self) -> list[dict]:
        path = self.tmp / "runs.jsonl"
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def says(self, role: str, text: str, at: datetime, **extra) -> None:
        self.rows.append({"role": role, "ts": at.isoformat(), "ticket": "person:ana",
                          "extra": {"text": text, **extra}})

    def asks(self, text: str, *, ident: str = "m1", at: datetime | None = None, again: bool = False):
        """One message answered, as the engine hands it over; its answer recorded as it does."""
        at = at or datetime.now(UTC)
        message = engine.Message(project="acme", conversation="person:ana", speaker="ana",
                                 text=text, id=ident, at=at.isoformat())
        if not again:
            self.says("person", text, at, actor="ana", message_id=ident)
        ex = SimpleNamespace(project=self.project, module=self.module, message=message, text=text,
                             user="ana", thread="person:ana", channel="", via="panel",
                             lang="pt-PT", replies=[], performed=[])
        reply = session.answer(ex, arrival_ts=at.isoformat(), again=again)
        said = reply if isinstance(reply, str) else reply.text
        self.says("agent", said, datetime.now(UTC), in_reply_to=ident)
        return reply, ex
