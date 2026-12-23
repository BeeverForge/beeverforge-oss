"""An answer given in the conversation a question opened reaches the card, on every project, and a
turn there never ends with the question open in silence.

SEEN IN USE. A project's product role became a continuing session, and its messages were handed to it
before any stage of the classic path ran. The stage that offers "your answer for the Tech Lead" never
ran: the person answered, was thanked, and the card stayed stopped with its question open. The seeded
line of the same conversation had promised that the answer would be given to the Tech Lead.

The whole turn (`engine.turn`) on the real module, the local board and the card's own door, with a
harness that says "Thanks, noted." to the person in both of the ways it can be asked, and one that
gives the answer by the question's id.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import contextlib
import json
import re
import subprocess
from types import SimpleNamespace

import pytest

from beeverforge.contracts.run import AgentRunResult
from beeverforge.product import action_sessions, engine, shared
from beeverforge.product.key import product_key
from beeverforge.product.module import ProductModule
from tests.a_product_session import ADMIN, Session, git_bed, session  # noqa: F401
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board

QUESTION = "Which currency does the pack use?"
ANSWER = "Euros, also for the months before 2020."


class ThanksNoted:
    """A harness that thanks the person and does nothing else, as a session (`converse`) and as one
    call (`ask`), and keeps what it was handed as a session. Asked by the platform to word the
    answer for the tech lead, it words it in `composes`."""

    name = "scripted"

    def __init__(self) -> None:
        self.conversed: list[str] = []
        self.gives = ""
        self.composes = json.dumps({"settled": True, "record": ANSWER, "person": ANSWER})

    def remembers(self, **_k) -> bool:
        return False

    def converse(self, turn, **_k):
        self.conversed.append(turn.message)
        asked = re.search(r"- (Q-[0-9a-f]{8}): ", turn.message)
        if self.gives and asked and len(self.conversed) == 1:
            _call(turn, "answer_open_question", {"id": asked.group(1), "answer": self.gives})
            return self._said("I gave your answer to the tech lead.")
        return self._said()

    def ask(self, *, prompt: str = "", **_k):
        return self._said(self.composes if f"Latest message: {ANSWER}" in prompt else "")

    @staticmethod
    def _said(text: str = ""):
        text = text or "Thanks, noted."
        return AgentRunResult(ok=True, summary=text, raw_output=text)


from tests.legacy_tool_names import modern  # noqa: E402


def _call(turn, tool: str, given: dict) -> dict:
    """One call of a tool, through the relay the platform starts for the session."""
    hands = subprocess.Popen(list(turn.tools), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             text=True)
    hands.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 0, "method": "tools/list"}) + "\n")
    hands.stdin.flush()
    offered = [t["name"] for t in json.loads(hands.stdout.readline())["result"]["tools"]]
    tool, given = modern(offered, tool, given)
    hands.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": tool, "arguments": given}}) + "\n")
    hands.stdin.flush()
    answer = json.loads(hands.stdout.readline())["result"]
    hands.stdin.close()
    hands.wait()
    return answer


def _later(session: Session) -> None:
    from datetime import UTC, datetime, timedelta

    session.clock = datetime.now(UTC) + timedelta(minutes=1)


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def a_question_about(session: Session, *, stopped: bool = True) -> tuple[str, str]:
    """`(the card, the conversation opened to ask about it)`: a card the factory took up and stopped
    on a question the record does not settle, or one still in the backlog."""
    from beeverforge.adapters.board import build_board
    from beeverforge.knowledge import ask
    from beeverforge.product.board import forget_board
    from beeverforge.runtime.temporal import asks

    text, refused = session.call(session.desk(turn="card"), "write_cards", cards=[CARD],
                                 fault=True, requirement_number=AGREED)
    assert not refused, text
    ref = str(_board(session)[-1].number)
    tracker = session.desk().module(fresh=True)._tracker()
    if stopped:
        assert build_board(session.project).set_column(issue=ref, issue_url="", name="In progress")
        forget_board()
    record_is_silent = SimpleNamespace(
        consult=lambda question, context: SimpleNamespace(ok=True, text="The record is silent."),
        entries=lambda: [])
    asked = asks.ask_first(
        session.project, tracker, tracker.get_ticket(ref), [QUESTION], trigger=ask.MATERIAL,
        lang="en", repo="acme", role_factory=lambda project: contextlib.nullcontext(
            record_is_silent), now=lambda: session.tick().isoformat(),
        group="now" if stopped else "gate", park=stopped)
    assert asked.outcome == "asked", asked
    [item] = [i for i in shared.listed(product_key(session.project)) if i.kind == "action"]
    return f"#{ref}", item.key


def on_a_session(session: Session):
    """The project, with its product role set to a continuing session. Its role writes the cards
    (`cards.author: product`, the way back): what these tests are about is not who writes them."""
    product = session.project.product.model_copy(update={"conversation": "session"})
    cards = session.project.cards.model_copy(update={"author": "product"})
    return session.project.model_copy(update={"product": product, "cards": cards})


@pytest.fixture
def says(session, monkeypatch):
    """One message through the whole turn, and the harness that answered it. The record of the
    conversation is the real one: the turn writes it and reads it."""
    harness = ThanksNoted()
    project = on_a_session(session)

    def say(text: str, conversation: str, *, person: str = ADMIN, files=()) -> str:
        at = session.wrote(text, person=person, conversation=conversation)
        message = engine.Message(project="acme", conversation=conversation, speaker=person,
                                 text=text, id=f"m{at.isoformat()}", at=at.isoformat(),
                                 attachments=list(files))
        replies = engine.turn(say.project, message,
                              module=ProductModule(say.project, agent=harness))
        said = "\n\n".join(r.text for r in replies if r.kind != "receipt")
        session.rows.append({"ticket": conversation, "role": "agent",
                             "ts": session.tick().isoformat(), "extra": {"text": said}})
        return said

    say.harness, say.project = harness, project
    return say


def _card(session: Session, ref: str):
    return next(t for t in _board(session) if str(t.number) == ref.lstrip("#"))


def test_on_a_classic_project_the_answer_is_offered_and_the_yes_gives_it_to_the_card(
        session, says):
    card, conversation = a_question_about(session)
    assert _card(session, card).column == "Needs Tech Intervention"
    says.project = session.project

    offered = says(ANSWER, conversation)
    assert ANSWER in offered and "pass to the Tech Lead" in offered, offered
    assert ANSWER not in _card(session, card).body, "nothing is given before their yes"

    given = says("yes", conversation)
    assert "I gave it to the Tech Lead" in given, given
    now = _card(session, card)
    assert QUESTION in now.body and ANSWER in now.body
    assert now.column == "TO-DO", f"the card did not go back to the queue: {now.column}"
    assert not action_sessions.is_open(session.project, conversation)






def test_any_other_conversation_of_the_project_is_the_sessions(session, says):
    said = says("what is the state of the pack?", "room:0a1b2c3d")
    assert said.startswith("Thanks, noted.") and says.harness.conversed


def test_a_harness_that_says_the_same_to_everything_still_leaves_the_answer_in_front_of_them(
        session, says):
    """On the classic path, the platform's question to the role, "has the person settled it?", was
    answered "Thanks, noted." too, and that was read as "not yet": the turn ended there."""
    card, conversation = a_question_about(session)
    says.project = session.project
    says.harness.composes = ""
    offered = says(ANSWER, conversation)
    assert f"> {ANSWER}" in offered and "Shall I send it?" in offered, offered
    assert "I gave it to the Tech Lead" in says("yes", conversation)
    assert ANSWER in _card(session, card).body
