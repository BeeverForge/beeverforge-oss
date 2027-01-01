"""What a card, a diff or a gate's output carries reaches a harness with its credentials taken out,
and everything else exactly as it was written. Driven through each shipped row with a box that
records what it was handed to send."""
from __future__ import annotations

import pytest

from beeverforge.adapters.agent.base import AgentContext, as_a_model_reads
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.adapters.agent.codex import CodexAdapter
from beeverforge.adapters.agent.kimi import KimiAdapter
from beeverforge.adapters.agent.opencode import OpenCodeAdapter
from beeverforge.adapters.reviewer.base import ReviewInput
from beeverforge.adapters.reviewer.claude_code import ClaudeCodeReviewer
from beeverforge.adapters.reviewer.harness import HarnessReviewer
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import Ticket
from beeverforge.product.model import scrub_credentials

# joined here, so no whole token is written in the repository
IN_THE_CARD = "ghp_" + "q7" + "CARD" * 9
IN_THE_DIFF = "ghp_" + "z3" + "DIFF" * 9
KEY_LINES = ["MIIEow" + "IBAAKC" * 10, "Zx81" * 16]
NEIGHBOUR = "+    token = secrets.token_hex(12)  # see https://{user}:{word}@example.test/x"
BEGIN, END = "-----BEGIN " + "PRIVATE KEY-----", "-----END " + "PRIVATE KEY-----"
#: a secret the worker holds: the `@` in it is the kind the command line would read as a path
HELD = "Pa55!" + "@word/of-the-worker"
OTHERS = {
    "a header's value": ("Authorization: Bearer " + "b4" + "HeaderValue" * 3, "HeaderValue"),
    "a signed address": ("https://files.example.test/x?sp=r&sig=" + "s9Ab" * 10, "s9Ab" * 10),
    "a presigned address": ("https://files.example.test/x?X-Amz-Signature=" + "a1" * 32, "a1" * 32),
    "a secret the worker holds": (f"the worker said {HELD} and stopped", HELD),
}
DIFF = "\n".join([
    "@@ -1,2 +1,8 @@",
    " import os",
    f'+FORGE = "{IN_THE_DIFF}"',
    f"+KEY = '''{BEGIN}",
    *[f"+{line}" for line in KEY_LINES],
    f"+{END}'''",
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


@pytest.mark.parametrize("row", ROWS)
@pytest.mark.parametrize("kind", OTHERS)
def test_every_kind_that_is_promised_is_taken_out(row, kind, tmp_path, monkeypatch):
    monkeypatch.setenv("ACME_SERVICE_PASSWORD", HELD)
    text, secret = OTHERS[kind]
    box, ws = _sends(row), Workspace(path=tmp_path, branch="b", base_branch="main")

    row().ask(sandbox=box, workspace=ws, prompt=text)

    sent = "\n".join(box.sent).replace("\u2060", "")
    assert "[credential withheld]" in sent and secret not in sent


_KEY = [KEY_LINES[0], KEY_LINES[1], "Qk9v=="]


@pytest.mark.parametrize("written", [
    "\n".join([BEGIN, *_KEY, END]),
    "\r\n".join([BEGIN, "Proc-Type: 4,ENCRYPTED", "", *_KEY, END]),
    "key: |\n  " + "\n  ".join([BEGIN, *_KEY, END]),
    '{"private_key": "' + "\\n".join([BEGIN, *_KEY, END]) + '"}',
    'KEY = ("' + '\\n"\n       "'.join([BEGIN, *_KEY, END]) + '")',
    "\n".join([BEGIN, *_KEY[:2]]),
    "\n".join(f"-{line}" for line in [BEGIN, *_KEY, END]),
], ids=["a file", "with headers", "indented", "in one string", "in code", "cut before its end",
        "a line taken out"])
def test_a_key_is_taken_out_and_what_stands_around_it_is_not(written):
    read = as_a_model_reads(f"before it\n{written}\nafter it")

    _clean(read)
    assert END not in read
    assert read.startswith("before it\n") and read.endswith("\nafter it")
    assert read.count("\n") == written.count("\n") + 2


@pytest.mark.parametrize("text", [
    f"The card names `{BEGIN}`.\n\nAcceptance criteria:\n- one\n- two\n\nFOOTER = '{END}'\n",
    f'HEADER = "{BEGIN}"\nFOOTER = "{END}"\n', f"{BEGIN}\n...\n{END}\n", NEIGHBOUR],
    ids=["named in words", "two constants", "left out on the page", "code"])
def test_what_is_no_credential_is_read_as_it_was_written(text):
    assert as_a_model_reads(text) == text
    assert scrub_credentials(text) != text, "the other way would have altered it"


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
