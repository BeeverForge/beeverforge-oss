"""What a card, a diff or a gate's output carries reaches a harness with its credentials taken out,
and everything else exactly as it was written. Driven through each shipped row with a box that
records what it was handed to send."""
from __future__ import annotations

import pytest

from beeverforge.adapters.agent.base import AgentContext
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.adapters.agent.codex import CodexAdapter
from beeverforge.adapters.agent.kimi import KimiAdapter
from beeverforge.adapters.agent.opencode import OpenCodeAdapter
from beeverforge.adapters.reviewer.base import ReviewInput
from beeverforge.adapters.reviewer.claude_code import ClaudeCodeReviewer
from beeverforge.adapters.reviewer.harness import HarnessReviewer
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import Ticket

# joined here, so no whole token is written in the repository
IN_THE_CARD = "ghp_" + "q7" + "CARD" * 9
IN_THE_DIFF = "ghp_" + "z3" + "DIFF" * 9
KEY_LINES = ["MIIEow" + "IBAAKC" * 10, "Zx81" * 16]
NEIGHBOUR = "+    token = next_token()  # see https://{user}@example.test/x"
DIFF = "\n".join([
    "@@ -1,2 +1,8 @@",
    " import os",
    f'+FORGE = "{IN_THE_DIFF}"',
    "+KEY = '''-----BEGIN " + "PRIVATE KEY-----",
    *[f"+{line}" for line in KEY_LINES],
    "+-----END " + "PRIVATE KEY-----'''",
    NEIGHBOUR,
])


class _Box:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def stage_input(self, *, workspace, text: str):
        self.sent.append(text)
        return "/box/prompt"

    def harness_path(self, name: str) -> str:
        return name

    def run(self, *, workspace, command: str, timeout: int, on_output=None):
        return 1, ""


def _ticket() -> Ticket:
    return Ticket(id="1", repo="fx", title="Read the forge", objective=f"Use {IN_THE_CARD} to read.")


def _review(reviewer, box, ws) -> None:
    reviewer.review(sandbox=box, workspace=ws,
                    review_input=ReviewInput(ticket=_ticket(), diff=DIFF))


ROWS = [ClaudeCodeAdapter, CodexAdapter, KimiAdapter, OpenCodeAdapter]
DOORS = {
    "plan": lambda a, box, ws, ctx: a.plan(sandbox=box, workspace=ws, context=ctx),
    "execute": lambda a, box, ws, ctx: a.execute(sandbox=box, workspace=ws, context=ctx),
    "repair": lambda a, box, ws, ctx: a.repair(sandbox=box, workspace=ws, context=ctx,
                                               failure_log=DIFF),
    "ask": lambda a, box, ws, ctx: a.ask(sandbox=box, workspace=ws,
                                         prompt=f"{IN_THE_CARD}\n{DIFF}"),
}


def _clean(sent: str) -> None:
    for secret in (IN_THE_CARD, IN_THE_DIFF, *KEY_LINES):
        assert secret not in sent


def _sends(row) -> _Box:
    box = _Box()
    if row is KimiAdapter:      # takes its prompt on the command line, never through the box
        box.run = lambda *, workspace, command, timeout, on_output=None: (
            box.sent.append(command) or (1, ""))
        box.stage_input = None
    return box


@pytest.mark.parametrize("row", ROWS)
@pytest.mark.parametrize("door", DOORS)
def test_no_row_is_handed_the_credential(row, door, tmp_path):
    box, ws = _sends(row), Workspace(path=tmp_path, branch="b", base_branch="main")

    DOORS[door](row(), box, ws, AgentContext(ticket=_ticket()))

    sent = "\n".join(box.sent)
    assert "[credential withheld]" in sent
    _clean(sent)


@pytest.mark.parametrize("reviewer", [ClaudeCodeReviewer, lambda: HarnessReviewer(CodexAdapter())])
def test_the_reviewer_sees_that_one_was_committed_and_not_which(reviewer, tmp_path):
    box, ws = _Box(), Workspace(path=tmp_path, branch="b", base_branch="main")

    _review(reviewer(), box, ws)

    sent = box.sent[0]
    _clean(sent)
    assert '+FORGE = "[credential withheld]"' in sent
    assert NEIGHBOUR in sent


def test_a_diff_keeps_its_lines_and_the_card_stays_as_written(tmp_path):
    box, ws = _Box(), Workspace(path=tmp_path, branch="b", base_branch="main")
    card = _ticket()

    CodexAdapter().ask(sandbox=box, workspace=ws, prompt=DIFF)
    CodexAdapter().execute(sandbox=box, workspace=ws, context=AgentContext(ticket=card))

    written, read = DIFF.split("\n"), box.sent[0].split("\n")[-len(DIFF.split("\n")):]
    assert [line[:1] for line in read] == [line[:1] for line in written]
    assert read[:2] == written[:2] and read[-1] == NEIGHBOUR
    assert card.objective == _ticket().objective
