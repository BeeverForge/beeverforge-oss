"""A document read while the role answers is not shown as the role's words.

THE DEFECT. The role filed a file in the middle of its answer. The reading of that file is a model
call of its own, made by the tool while the answer's listener was still installed, so the reading's
raw record was written into the chat as the role's text.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import json

import pytest

from beeverforge.adapters.agent import live
from beeverforge.adapters.extract import model as seam
from beeverforge.contracts.run import AgentRunResult
from beeverforge.product import attachments, cards, stop, streaming
from beeverforge.product.documents.store import Store
from beeverforge.product.key import product_key
from tests.a_product_session import ADMIN, ROOM, Session, git_bed, session  # noqa: F401

SUMMARY = "The official rates, one code and one rate on each line."
RECORD = json.dumps({"summary": SUMMARY, "decisions": []})


class _Speaking:
    """A harness that narrates its run to whoever listens, as the real one does: a tool it opens,
    then its text."""

    name, model = "speaking", "m"

    def __init__(self, text: str) -> None:
        self.text = text
        self.listeners: list = []

    def ask(self, **_k) -> AgentRunResult:
        listened = live.current()
        self.listeners.append(listened)
        if listened is not None:
            reader = live.Reader(listened)
            for block in ({"type": "tool_use", "name": "Read",
                           "input": {"file_path": "document.txt"}},
                          {"type": "text", "text": self.text}):
                reader.feed(json.dumps({"type": "assistant", "message": {"content": [block]}}))
        return AgentRunResult(ok=True, summary=self.text, raw_output=self.text)


def _file_sent(session: Session) -> None:
    one = attachments.store(product_key(session.project), conversation=ROOM, name="rates.csv",
                            data=b"code;rate\n" + b"A;1.5\n" * 100)
    session.rows.append({"ticket": ROOM, "role": "person", "ts": session.tick().isoformat(),
                         "extra": {"text": "file it", "actor": ADMIN,
                                   "attachments": [{"id": one.id, "name": one.name}]}})


def test_the_reading_of_a_file_filed_during_the_answer_is_not_part_of_the_answer(
        session, monkeypatch):
    reading = _Speaking(RECORD)
    monkeypatch.setattr(seam, "asker", lambda project: (reading, ""))
    # the line that says the file was read is another turn's work, and no model is called here
    monkeypatch.setattr("beeverforge.product.events.document_ingested", lambda *a, **k: False)
    _file_sent(session)
    shown: list[str] = []
    halt = stop.TurnStop()

    # what the turn holds around the role's session, and the session around its tools
    with streaming.partials(shown.append), stop.holding(halt):
        with streaming.listening(streaming.PHASE):
            answering = live.current()
            answering.text("I will file it.")
            text, refused = session.call(session.desk(), "file_documents",
                                         files=[{"name": "rates.csv"}])
            assert live.current() is answering
            answering.text("I filed rates.csv into the product's documents.")

    assert not refused, text
    assert len(reading.listeners) == 1, "the file was not read"
    assert shown[-1] == "I filed rates.csv into the product's documents."
    assert not [one for one in shown if SUMMARY in one], shown
    # the person's Stop still ends the reading
    assert reading.listeners[0].stop is halt.box
    # the record keeps the summary, and the role is handed the platform's sentence, not the record
    store = Store(product_key(session.project))
    [(path, kept)] = [(p, e) for p, e in store.index()["paths"].items()
                      if p.startswith("from-chat/")]
    assert store.get(path, kept["digest"]).summary == SUMMARY
    assert SUMMARY not in text


@pytest.mark.parametrize("halt", [None, stop.TurnStop()], ids=["no stop", "a stop"])
@pytest.mark.parametrize("how", ["the extract seam", "a call in a room"])
def test_a_call_that_is_not_the_answer_is_heard_by_nobody(tmp_path, how, halt):
    other = _Speaking(RECORD)
    shown: list[str] = []
    with streaming.partials(shown.append), stop.holding(halt):
        with streaming.listening(streaming.PHASE):
            if how == "the extract seam":
                said = seam.ask(other, None, tmp_path, "read it", phase="documents_record")[0]
            else:
                said = cards.in_a_room(None, other, "card_judge")("judge it")
            live.current().text("The role's own words.")

    assert said == RECORD
    assert shown == ["The role's own words."]
