"""The reply that files a document names what it filed, live and from history (K3 of the call of
2026-12-11, the panel's half).

WHAT HAPPENED. A person's yes filed what they had shared, and the reply said where in words —
"Filed: *x* at `from-chat/…`". The page has a place for what a turn filed: each document as a link
to its row in Documents, with the cards it was cited on. It drew nothing: neither the `reply`
frame nor the recorded turn said which documents the turn filed, so the page had only the prose.

THE RULE PINNED HERE. A turn that files one or more documents carries `filed: [{id, name, cards}]`
— `id` the document's id as the Documents rows give it (`documents_view.doc_id`), `name` the title
the person agreed to (the file's name when they gave none), `cards` the cards the filing was cited
on (`[]` when none) — on the `Reply`, on its `reply` frame (always present, `[]` for a reply that
filed nothing), on its transcript row, and on the turn the history reads back. The typed yes and
the click file through the same executor, and both record it.
"""
# ruff: noqa: F811 — `table` and `ledger` are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.memory import transcript
from beeverforge.product import confirm as confirm_module
from beeverforge.product import engine, shared_files, staging
from beeverforge.product.documents_view import doc_id
from beeverforge.product.role import read_answer
from tests.test_the_conversation_is_pinned import (  # noqa: F401
    CLIENT,
    ROOM,
    _Conversation,
    _project,
    ledger,
    table,
)
from tests.test_what_a_person_shares_is_filed_on_their_word import (
    PACKAGE,
    _Module,
    _shared,
)

TITLE = "Pacote fonte das regras"
PATH = f"from-chat/2026-12-11-{PACKAGE}"


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))


def _staged_filing(project, *, title: str = TITLE):
    _Module.filed = []
    _shared(project, PACKAGE)
    said = read_answer(f"O pacote é documento do produto.\n[[ARQUIVAR: {PACKAGE} | {title} | "
                       "interno]]")
    module = _Module(project, replies={"arquiva": said})
    _Conversation(project, module).say("arquiva o pacote, por favor", user=CLIENT)
    key = staging.key_for(ROOM, CLIENT)
    entry = staging.pending_for(key, project=project)
    assert entry is not None and entry["kind"] == "file"
    return module, key, entry


def _yes(project, module) -> list:
    return engine.turn(project, engine.Message(project=project.name, conversation=ROOM, room=ROOM,
                                               speaker=CLIENT, text="sim"), module=module)


def _last_agent_row(project) -> dict:
    rows = [r for r in transcript.rows_of(project, ROOM) if r.get("role") == "agent"]
    return sorted(rows, key=lambda r: r["ts"])[-1]


# ── 1. the typed yes ───────────────────────────────────────────────────────────────────────────

def test_the_yes_that_files_names_what_it_filed_on_the_reply_and_its_row(table, ledger):
    project = _project()
    module, _key, _entry = _staged_filing(project)

    replies = _yes(project, module)

    answer = [r for r in replies if r.kind == "answer"][-1]
    assert PATH in answer.text
    assert [f.model_dump() for f in answer.filed] == [
        {"id": doc_id(PATH), "name": TITLE, "cards": []}]
    assert _last_agent_row(project)["extra"]["filed"] == [
        {"id": doc_id(PATH), "name": TITLE, "cards": []}]


def test_a_document_filed_with_no_title_is_named_by_its_file(table, ledger):
    project = _project()
    module, _key, _entry = _staged_filing(project, title="")

    answer = [r for r in _yes(project, module) if r.kind == "answer"][-1]

    assert [f.name for f in answer.filed] == [PACKAGE]


def test_a_reply_that_files_nothing_carries_no_filing(table, ledger):
    project = _project()
    _Module.filed = []
    module = _Module(project, replies={"oi": read_answer("Olá!")})

    replies = engine.turn(project, engine.Message(project=project.name, conversation=ROOM,
                                                  room=ROOM, speaker=CLIENT, text="oi"),
                          module=module)

    assert all(r.filed == [] for r in replies)
    assert "filed" not in _last_agent_row(project)["extra"]


# ── 2. the click ───────────────────────────────────────────────────────────────────────────────

def test_the_click_that_files_records_what_it_filed(table, ledger):
    project = _project()
    module, key, entry = _staged_filing(project)

    outcome, sentence = confirm_module.answer_staged(
        project, token=staging.proposal_token(key, entry), approved=True, user=CLIENT,
        module=module)

    assert outcome == "done", sentence
    assert [dict(f) for f in sentence.filed] == [{"id": doc_id(PATH), "name": TITLE, "cards": []}]
    assert _last_agent_row(project)["extra"]["filed"] == [
        {"id": doc_id(PATH), "name": TITLE, "cards": []}]


# ── 3. the cards it was cited on ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cited, cards", [(True, ["134"]), (False, [])], ids=["cited", "not"])
def test_the_filing_names_the_card_it_was_cited_on_only_when_it_was(monkeypatch, cited, cards):
    filed = [shared_files.Filed(path=PATH, title=TITLE, name=PACKAGE)]
    monkeypatch.setattr(shared_files, "file_them", lambda *_a, **_k: (filed, []))
    monkeypatch.setattr(shared_files, "cite_on_card", lambda *_a, **_k: shared_files.Written(
        ok=cited, why="" if cited else "the card could not be read"))

    said = confirm_module._confirm_file(  # noqa: SLF001
        SimpleNamespace(name="acme"), {"files": [], "for_card": "134"}, module=None,
        user=CLIENT, lang="en")

    assert [dict(f) for f in said.filed] == [{"id": doc_id(PATH), "name": TITLE, "cards": cards}]


# ── 4. the frame and the history ───────────────────────────────────────────────────────────────

def _subscriber():
    import asyncio

    from beeverforge.api.product_chat import Subscriber

    return Subscriber(person=CLIENT, own=f"person:{CLIENT}", product="repo:acme/books-docs",
                      project="acme", conversation=ROOM, may_read_room=True,
                      frames=asyncio.Queue())


def test_the_reply_frame_carries_filed_and_an_empty_list_without_one():
    from beeverforge.api.product_chat import frames_of

    one = {"id": doc_id(PATH), "name": TITLE, "cards": ["134"]}
    [with_one] = frames_of({"type": "replies", "seq": 4, "replies": [
        {"text": "Filed.", "kind": "answer", "filed": [one]}]}, _subscriber())
    [without] = frames_of({"type": "replies", "seq": 5, "replies": [
        {"text": "Olá.", "kind": "answer"}]}, _subscriber())

    assert with_one["filed"] == [one]
    assert without["filed"] == []


def test_a_turn_read_from_history_carries_what_it_filed(table, ledger):
    from beeverforge.api.product_chat import _history

    project = _project()
    one = {"id": doc_id(PATH), "name": TITLE, "cards": []}
    transcript.record(project, thread=ROOM, role="person", text="sim", actor=CLIENT,
                      message_id="m1")
    transcript.record(project, thread=ROOM, role="agent", text=f"Filed: {PATH}",
                      in_reply_to="m1", filed=[one])

    turns, _earlier = _history(project, ROOM, CLIENT)

    agent = [t for t in turns if t["role"] == "agent"][-1]
    assert agent["filed"] == [one]
    assert "filed" not in [t for t in turns if t["role"] == "person"][-1]
