"""A harness that holds a session and does what a test wrote, through the platform's real relay.

NOT A TEST FILE, so no shard owns it: the files that drive a whole turn of a session on a real
module (`tests/a_product_session.py`) import it from here. It calls no model. `ask`, the one call a
classic role is, fails the test that reaches it unless the test gives it an answer.
"""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

from beeverforge.contracts.run import AgentRunResult
from tests.legacy_tool_names import says_yes  # noqa: E402


class Scripted:
    """`plans` is one entry per run, in order: a text, or a function `(turn, call) -> text` whose
    `call(tool, **given)` is a call of the platform's tool, answering `(text, refused)`."""

    name = "scripted"

    def __init__(self, *plans, classic: str | None = None) -> None:
        self.plans = list(plans)
        self.classic = classic
        #: every run, as the platform asked for it: what it was told, its tools' names, its bound
        self.runs: list[SimpleNamespace] = []
        self.asked: list[str] = []

    def remembers(self, *, home, session, **_k) -> bool:
        return any(r.session == session for r in self.runs) and (home / "opened").is_file()

    def converse(self, turn, *, workspace=None, **_k):
        hands = _Hands(turn)
        (turn.home / "opened").write_text("yes")
        self.runs.append(SimpleNamespace(message=turn.message, session=turn.session,
                                         home=turn.home, seconds=turn.seconds, edits=turn.edits,
                                         instructions=turn.instructions,
                                         ground=workspace.path if workspace else None,
                                         tools=hands.offered()))
        plan = self.plans.pop(0) if self.plans else ""
        try:
            if not callable(plan) and says_yes(turn.message):
                import re

                # THE ROLE UNDERSTOOD IT AS A YES: it reads the ids kept for it in its message
                kept = re.findall(r"- `(S[0-9a-f]{6})`", turn.message)
                if kept:
                    hands.call("confirm", which=kept)
            said = plan(turn, hands.call) if callable(plan) else plan
        finally:
            hands.close()
        if isinstance(said, AgentRunResult):
            return said
        return AgentRunResult(ok=True, summary=said, raw_output=said)

    def ask(self, *, prompt: str = "", **_k):
        assert self.classic is not None, "the classic role was asked"
        self.asked.append(prompt)
        return AgentRunResult(ok=True, summary=self.classic, raw_output=self.classic)


class _Hands:
    """The session's end of the relay the platform starts for it."""

    def __init__(self, turn) -> None:
        self._proc = subprocess.Popen(list(turn.tools), stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, text=True)

    def _rpc(self, method: str, **params) -> dict:
        self._proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                                           "params": params}) + "\n")
        self._proc.stdin.flush()
        return json.loads(self._proc.stdout.readline())["result"]

    def offered(self) -> list[str]:
        return [tool["name"] for tool in self._rpc("tools/list")["tools"]]

    def call(self, tool: str, **given) -> tuple[str, bool]:
        from tests.legacy_tool_names import modern

        tool, given = modern(self.offered(), tool, given)
        answer = self._rpc("tools/call", name=tool, arguments=given)
        return answer["content"][0]["text"], bool(answer["isError"])

    def close(self) -> None:
        self._proc.stdin.close()
        self._proc.wait()


def on_a_session(project, *, tech_lead: bool = False):
    """`project`, with its product role set to a continuing session. THE PRODUCT ROLE WRITES THE
    CARDS, as every test written before the Tech Lead wrote them expects (`cards.author: product`,
    the way back); `tech_lead=True` leaves the default, which is the Tech Lead's."""
    product = project.product.model_copy(update={"conversation": "session"})
    cards = project.cards if tech_lead else project.cards.model_copy(update={"author": "product"})
    return project.model_copy(update={"product": product, "cards": cards})
