"""Every file a person sends is in front of the session whole, to its last line (#1276, ADR-0061).

On the classic path a breakdown is given the documents inside its prompt, with a limit a file and a
limit for all of them: of three long files the third arrived with no text at all, and nothing said
so. A session is given no prompt of documents: the files are laid where it can open them, at every
message, also the ones sent before. A requirement broken into cards from half a specification is
half a product, and nobody sees which half.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.product import attachments, engine
from beeverforge.product.key import product_key
from beeverforge.product.module import ProductModule
from tests.a_product_session import ADMIN, Session, git_bed, session  # noqa: F401
from tests.test_a_sessions_reply_is_held_against_what_happened import HERE, Scripted
from tests.test_an_answer_in_a_question_conversation_reaches_the_card_on_a_session_project import (
    on_a_session,
)

SIZES = {"closing.md": 12_000, "imports.md": 12_000, "rights.md": 12_000, "everything.md": 40_000}


def _last_line(name: str) -> str:
    return f"the last rule of {name}: nobody closes a month twice"


def _a_file(name: str, size: int) -> bytes:
    """A document of exactly `size` characters whose last line is found nowhere else in it."""
    line = f"{name}: each ledger line keeps its supplier and its date.\n"
    end = "\n" + _last_line(name)
    body = (line * (size // len(line) + 1))[:size - len(end)].rstrip()
    return (body.ljust(size - len(end), ".") + end).encode()


class Opens(Scripted):
    """The harness, and what it finds in `found/` while it works."""

    def __init__(self, *plan: dict) -> None:
        super().__init__(*plan)
        self.found: list[dict[str, str]] = []

    def converse(self, turn, *, sandbox=None, workspace=None, **_k):
        there = Path(workspace.path) / "found"
        self.found.append({one.name: one.read_text(encoding="utf-8") for one in
                           sorted(there.iterdir())} if there.is_dir() else {})
        return super().converse(turn)


def _sends(session: Session, harness: Opens, text: str, files: dict[str, bytes]) -> None:
    """One message through the whole turn, with `files` sent beside it."""
    project = on_a_session(session)
    sent = [{"id": attachments.store(product_key(project), conversation=HERE, name=name,
                                     data=data).id, "name": name} for name, data in files.items()]
    at = session.wrote(text, conversation=HERE)
    engine.turn(project, engine.Message(
        project="acme", conversation=HERE, speaker=ADMIN, text=text, id=f"m-{at:%H%M%S%f}",
        at=at.isoformat(), attachments=sent), module=ProductModule(project, agent=harness))


def _opened(harness: Opens, heard: int) -> dict[str, str]:
    """`{a file's name: the text the session finds where it was told to open it}`."""
    told = dict(line[2:].split(": open found/") for line in harness.heard[heard].splitlines()
                if line.startswith("- ") and ": open found/" in line)
    return {name: harness.found[heard][at] for name, at in told.items()}


def test_three_files_and_a_long_one_are_there_to_their_last_line(session):
    harness = Opens({"say": "I have read the four of them."})
    files = {name: _a_file(name, size) for name, size in SIZES.items()}
    assert [len(data.decode()) for data in files.values()] == list(SIZES.values())
    _sends(session, harness, "this is all we agreed, break it into cards", files)
    opened = _opened(harness, 0)
    assert list(opened) == list(SIZES)
    for name, data in files.items():
        assert data.decode() in opened[name], f"{name} is not whole"
        assert opened[name].count(_last_line(name)) == 1
        assert "only its beginning" not in opened[name]


def test_the_ones_sent_before_are_there_whole_when_the_cards_are_asked_for_later(session):
    harness = Opens({"say": "I have them."}, {"say": "Here are the cards."})
    files = {name: _a_file(name, size) for name, size in SIZES.items()}
    _sends(session, harness, "this is all we agreed", files)
    _sends(session, harness, "now break it into cards", {})
    assert "Sent earlier in this conversation, laid again:" in harness.heard[1]
    opened = _opened(harness, 1)
    assert set(opened) == set(SIZES)
    assert all(data.decode() in opened[name] for name, data in files.items())


@pytest.mark.parametrize("broken", [b"%PDF-1.7\nthis is no document\n%%EOF\n"])
def test_one_that_cannot_be_read_is_named_with_its_true_reason_and_hides_no_other(session,
                                                                                 broken):
    harness = Opens({"say": "I could not read one of them."})
    files = {"signed.pdf": broken, "closing.md": _a_file("closing.md", 12_000)}
    _sends(session, harness, "break this into cards", files)
    project = on_a_session(session)
    [kept] = [one for one in attachments.sent_earlier(product_key(project), HERE)
              if one.name == "signed.pdf"]
    why = attachments.read(project, kept, broken).reason
    assert why and f"- signed.pdf: could not be read: {why}" in harness.heard[0]
    assert list(_opened(harness, 0)) == ["closing.md"]
    assert files["closing.md"].decode() in _opened(harness, 0)["closing.md"]


def test_a_file_of_another_persons_conversation_is_never_handed_even_when_it_is_named(session):
    """Its id written in a message opens nothing: a file is of the conversation it was sent in."""
    harness = Opens({"say": "I have it."})
    project = on_a_session(session)
    theirs = attachments.store(product_key(project), conversation="person:bruno",
                               name="salaries.md", data=b"what bruno sent in private")
    at = session.wrote("what does the file say?", conversation=HERE)
    engine.turn(project, engine.Message(
        project="acme", conversation=HERE, speaker=ADMIN, text="what does the file say?",
        id=f"m-{at:%H%M%S%f}", at=at.isoformat(),
        attachments=[{"id": theirs.id, "name": theirs.name}]),
        module=ProductModule(project, agent=harness))

    assert "what bruno sent" not in " ".join([*harness.heard, *harness.found[0].values()])
