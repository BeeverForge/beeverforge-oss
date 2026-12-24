"""The harness stand-in and the turn helper the session's tests share (#1276, ADR-0061); and the
session is told what is open and the page the person writes from."""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime

import pytest

from beeverforge.contracts.run import AgentRunResult
from beeverforge.product import engine
from beeverforge.product.module import ProductModule
from tests.a_product_session import ADMIN, Session, git_bed, session  # noqa: F401
from tests.legacy_tool_names import modern, says_yes
from tests.test_a_session_answers_what_the_platform_asked import _a_card
from tests.test_an_answer_in_a_question_conversation_reaches_the_card_on_a_session_project import (
    on_a_session,
)

HERE = "room:0a1b2c3d"


class Scripted:
    """A harness that plays `plan`: for each thing said to its session, the tools to call through the
    relay the platform starts for it, and what to say. A question put to it as one call is answered
    with `verdict`."""

    name = "scripted"

    def __init__(self, *plan: dict, verdict: str = "false") -> None:
        self.plan, self.verdict = list(plan), verdict
        self.heard: list[str] = []
        self.judged: list[str] = []
        self.told: list[list] = []

    def remembers(self, **_k) -> bool:
        return bool(self.heard)

    def converse(self, turn, **_k):
        self.heard.append(turn.message)
        step = self.plan[min(len(self.heard), len(self.plan)) - 1]
        if says_yes(turn.message) and not step.get("calls") and not step.get("no_confirm"):
            step = {**step, "calls": [("confirm", {"which": "all"})]}
        if step.get("calls"):
            hands = subprocess.Popen(list(turn.tools), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True)
            answers = []
            hands.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 99, "method": "tools/list"})
                              + "\n")
            hands.stdin.flush()
            offered = [t["name"] for t in json.loads(hands.stdout.readline())["result"]["tools"]]
            for i, (tool, given) in enumerate(step["calls"]):
                tool, given = modern(offered, tool, given)
                hands.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                              "params": {"name": tool, "arguments": given}}) + "\n")
                hands.stdin.flush()
                answers.append(json.loads(hands.stdout.readline())["result"])
            hands.stdin.close()
            hands.wait()
            self.told.append(answers)
        return AgentRunResult(ok=True, summary=step["say"], raw_output=step["say"])

    def ask(self, *, prompt: str = "", **_k):
        self.judged.append(prompt)
        return AgentRunResult(ok=True, summary=self.verdict, raw_output=self.verdict)


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def turn(session: Session, harness: Scripted, text: str, *, conversation: str = HERE,
         person: str = ADMIN, context: dict | None = None):
    """One message through the whole turn; the reply the person reads."""
    session.clock = max(session.clock, datetime.now(UTC))
    at = session.wrote(text, person=person, conversation=conversation)
    project = on_a_session(session)
    message = engine.Message(project="acme", conversation=conversation, speaker=person, text=text,
                             id=f"m-{at:%H%M%S%f}", at=at.isoformat(), context=context or {})
    replies = engine.turn(project, message, module=ProductModule(project, agent=harness))
    session.rows.append({"ticket": conversation, "role": "agent", "ts": session.tick().isoformat(),
                         "extra": {"text": replies[-1].text}})
    return replies[-1]


# ── 1. what did not happen ──────────────────────────────────────────────────────────────────────











# ── 2. what did ─────────────────────────────────────────────────────────────────────────────────







# ── 3. what the session is told ─────────────────────────────────────────────────────────────────



# ── 4. what the message ordered by name, and nothing did ────────────────────────────────────────







def _the_rehearsals_message(session) -> tuple[str, str, str]:
    one, two = _a_card(session), _a_card(session, "Closing pack: write the CSV")
    return one, two, (f"REQ-0001 has been withdrawn by the steering group.\nWithdraw it, and close "
                      f"its two open cards #{one} and #{two} as no longer required.")






