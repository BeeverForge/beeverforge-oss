"""EVERY MODEL OF THE JOURNEY, WRITTEN BY HAND. It is one harness (`scripted`), used by all roles.

A session's turn (`converse`) starts the command the platform gives it as its tool server and calls
the tools over it, as the real harness does: the desk, the hands, the relay and every rule behind a
tool are the product's own. What is written here is only WHICH tool is called and what is said.

A turn `script.py` does not know is kept in `unscripted.jsonl`, and the journey fails on it: a
question nobody foresaw is a finding, not something to answer at random."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

HOME = Path(os.environ.get("JOURNEY_HOME", "."))


def keep(name: str, **row) -> None:
    with (HOME / name).open("a", encoding="utf-8") as out:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")


class Tools:
    """The tool server of one turn, spoken to over its own standard input and output."""

    def __init__(self, command) -> None:
        self._p = subprocess.Popen(list(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   text=True, bufsize=1)
        self._n, self.calls = 0, []
        self._ask("initialize", {"protocolVersion": "2025-06-18"})
        self.names = [t["name"] for t in self._ask("tools/list", {})["tools"]]

    def _ask(self, method: str, params: dict) -> dict:
        self._n += 1
        self._p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self._n, "method": method,
                                        "params": params}) + "\n")
        self._p.stdin.flush()
        said = json.loads(self._p.stdout.readline())
        if "error" in said:
            raise RuntimeError(said["error"])
        return said["result"]

    def __call__(self, name: str, **given) -> str:
        said = self._ask("tools/call", {"name": name, "arguments": given})
        text = said["content"][0]["text"]
        self.calls.append({"tool": name, "given": given, "refused": bool(said.get("isError")),
                           "said": text})
        return text

    def close(self) -> None:
        self._p.stdin.close()
        self._p.wait(timeout=10)


def _result(text: str, **more):
    from beeverforge.contracts import AgentRunResult

    return AgentRunResult(ok=True, summary=text[:900], cost_usd=0.0, model="script",
                          harness="scripted", num_turns=1,
                          raw_output=json.dumps({"type": "result", "result": text}), **more)


class Scripted:
    """The harness. `name` is what the registry calls it."""

    name = "scripted"

    # ── the sessions: the product owner and the Tech Lead ──

    def remembers(self, *, home: Path, session: str) -> bool:
        return (home / f"{session}.said").exists()

    def converse(self, turn, *, sandbox, workspace):
        from tests.journey import script

        tools = Tools(turn.tools)
        try:
            text = script.session(turn.message, tools)
        finally:
            tools.close()
            keep("turns.jsonl", at=time.time(), session=turn.session, tools=tools.names,
                 message=turn.message, calls=tools.calls)
        if text is None:
            keep("unscripted.jsonl", what="session", tools=tools.names, message=turn.message)
            text = "."
        with (turn.home / f"{turn.session}.said").open("a", encoding="utf-8") as out:
            out.write(text + "\n")
        return _result(text)

    # ── the builder ──

    def execute(self, *, sandbox, workspace, context):
        from tests.journey import script

        keep("built.jsonl", at=time.time(), how="begun", wrote=[])
        wrote = script.build(workspace.path, context, HOME)
        keep("built.jsonl", at=time.time(), how="execute", wrote=wrote)
        return _result(script.account(wrote),
                       actions=[f"Edit: {w}" for w in wrote])

    def repair(self, *, sandbox, workspace, context, failure_log):
        from tests.journey import script

        wrote = script.repair(workspace.path, context, failure_log)
        keep("built.jsonl", at=time.time(), how="repair", wrote=wrote, why=str(failure_log)[:2000])
        return _result(script.account(wrote),
                       actions=[f"Edit: {w}" for w in wrote])

    # ── every reading asked without a session: the review, the readiness, the triage ──

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        from tests.journey import script

        text = script.reading(phase, prompt)
        keep("asked.jsonl", at=time.time(), phase=phase, prompt=prompt, said=text)
        if text is None:
            keep("unscripted.jsonl", what=f"ask:{phase}", message=prompt)
            text = "{}"
        return _result(text)


def register() -> None:
    from beeverforge.adapters.agent.registry import HARNESSES
    from tests.journey import forge

    forge.register()

    HARNESSES["scripted"] = lambda **_: Scripted()

