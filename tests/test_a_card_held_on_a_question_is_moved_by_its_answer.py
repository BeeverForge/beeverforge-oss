"""A card that waits for the answer to the tech lead's question is moved by that answer, never round
it, and a card a job holds is not queued beside the job (#1276).

SEEN IN REHEARSAL. Asked the tech lead's question, in the conversation the question opened and from a
private chat, the session wrote the answer into the card's criteria with `change_card` and queued the
card with `start_work` from Needs Tech Intervention. The platform settled the conversation because
the card had moved, while the question's own row, the one a parked job and the tech lead read,
stayed open: a job parked on it would never hear the answer. `start_work` moved the card through the
queue's write alone, where the classic queue asks the tech lead, whose door refuses a card a job
still holds.

The rule: while the question is open, `change_card`, `start_work` and `send_card_on` on that card are
refused, and the refusal names the question's id; a change that is not the answer is made right
after it. The answer, by its id, is written on the card, closes the question's row as answered and
settles the conversation as answered.
"""
# ruff: noqa: F811 — `session`, `git_bed` and `says` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.memory import store
from beeverforge.memory.ledger import CARD_QUESTION, waiting
from beeverforge.product import action_sessions
from tests.a_product_session import Session, git_bed, session  # noqa: F401
from tests.test_an_answer_in_a_question_conversation_reaches_the_card_on_a_session_project import (
    says,  # noqa: F401
)

PRIVATE = "person:ana"


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _rows_open(session: Session, card: str) -> list:
    return [x for x in waiting(store.read(session.project.name), kind=CARD_QUESTION)
            if str(x.subject).lstrip("#") == card.lstrip("#")]


def _settled_where(session: Session, conversation: str) -> str:
    item = action_sessions.session_of(session.project, conversation)
    return str(item.about.get("settled_where") or "") if item.about.get("settled_at") else ""






