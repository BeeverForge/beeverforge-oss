"""A summary written after its conversation was deleted does not stay (review of #1091).

THE RACE. A turn near the threshold ends by starting the summary on a thread of its own
(`thread.after_the_reply`): it reads the turns, asks a model, which takes seconds, and writes. A
person who deletes or shares the conversation meanwhile has its lines erased and its summary
forgotten (`sessions.delete`, `sessions.share`), and the deletion is reported done. Then the model
answers, and a summary of the deleted words was written, with no expiry, where only `project
forget` would ever take it. The delete may run in another process than the summary, so no lock
here could have held the two apart.

WHAT IS PINNED: the summary is kept only while the conversation still holds the turn it ends at,
asked BEFORE the write (a delete that finished while the model wrote writes nothing) and AGAIN
AFTER it (a delete that landed between the question and the write is undone). Every deleting path
erases the lines first and forgets the summary second, so between the two checks and that order no
interleaving leaves a row.
"""

# ruff: noqa: F811 — `books` is the paging test's fixture, imported, and used as a parameter
from __future__ import annotations

import logging

import pytest

from beeverforge.memory import thread, transcript
from beeverforge.product import sessions
from tests.test_the_product_chat_pages_the_whole_conversation import (  # noqa: F401
    THREAD,
    _said,
    books,
)

SUMMARY = "SUMMARY:\nthe summary\nNOTES:\n- fact: one\n"


def _rows(project, key: str = THREAD) -> list[dict]:
    """Every summary row the store holds for the conversation, read or erased."""
    return transcript._rows_of_conversation(project, key, kind=thread.KIND, ceiling=20)


class _Meanwhile:
    """A summariser during whose call something else happens: `then()` runs while "the model
    writes", and the summary comes back after it."""

    def __init__(self, then) -> None:
        self.then, self.asked = then, 0

    def __call__(self, prompt: str) -> str:
        self.asked += 1
        self.then()
        return SUMMARY


@pytest.fixture
def puts(monkeypatch):
    """Every summary row written, as `thread._put` was asked to write it."""
    written: list[dict] = []
    real = thread._put

    def spied(project, key, extra):
        written.append(dict(extra))
        return real(project, key, extra)

    monkeypatch.setattr(thread, "_put", spied)
    return written


def test_a_conversation_deleted_while_its_summary_is_written_leaves_no_summary(
        books, puts, caplog):
    _said(books, THREAD, 40, size=1000)
    model = _Meanwhile(lambda: sessions.delete(books, conversation=THREAD))

    with caplog.at_level(logging.WARNING):
        thread.after_the_reply(books, thread=THREAD, ask=model, background=False)

    assert model.asked == 1, "the summary was due and the model was asked"
    assert thread.read(books, THREAD) is None and _rows(books) == [], (
        "a summary of a deleted conversation stayed, and it never expires")
    assert puts == [], "it was written and taken back: a deletion already done writes nothing"
    assert "BEEVERFORGE_THREAD_SUMMARY_WITHDRAWN" in caplog.text


def test_a_conversation_shared_while_its_summary_is_written_leaves_none_under_the_private_key(
        books, puts):
    _said(books, THREAD, 40, size=1000)
    model = _Meanwhile(lambda: sessions.share(books, conversation=THREAD, name="Exports",
                                              by="ana"))

    thread.after_the_reply(books, thread=THREAD, ask=model, background=False)

    assert model.asked == 1
    assert thread.read(books, THREAD) is None and _rows(books) == []
    assert puts == []


def test_a_delete_that_lands_between_the_question_and_the_write_is_undone_after_the_write(
        books, monkeypatch, caplog):
    """The window the first check cannot close: the conversation was there when asked, and is
    deleted before the row lands. The deletion has finished, so nothing but this takes the row."""
    turns = _said_and_read(books)
    real = thread.write

    def deleted_just_before(project, key, cut):
        sessions.delete(project, conversation=key)
        return real(project, key, cut)

    monkeypatch.setattr(thread, "write", deleted_just_before)
    with caplog.at_level(logging.WARNING):
        got = thread.extend(books, THREAD, turns, ask=lambda prompt: SUMMARY)

    assert got is None, "a summary that was taken back is not handed on as written"
    assert thread.read(books, THREAD) is None and _rows(books) == []
    assert "BEEVERFORGE_THREAD_SUMMARY_WITHDRAWN" in caplog.text


def _said_and_read(project, n: int = 40):
    _said(project, THREAD, n, size=1000)
    return transcript.of_conversation(project, THREAD)


def test_a_person_who_deletes_and_starts_again_does_not_get_the_old_summary_back(books, puts):
    """The key is the person's, so a new conversation under it is not the one that was folded:
    what decides is the turn the summary ends at, never that some line is there."""
    _said(books, THREAD, 40, size=1000)

    def deletes_and_writes_again():
        sessions.delete(books, conversation=THREAD)
        _said(books, THREAD, 2, size=200, prefix="again", start=5000)

    thread.after_the_reply(books, thread=THREAD, ask=_Meanwhile(deletes_and_writes_again),
                           background=False)

    assert thread.read(books, THREAD) is None and puts == []
    assert [t.text[:5] for t in transcript.of_conversation(books, THREAD)] == ["again", "again"]


def test_a_conversation_that_is_still_there_keeps_its_summary(books, puts, caplog):
    turns = _said_and_read(books)

    with caplog.at_level(logging.WARNING):
        got = thread.extend(books, THREAD, turns, ask=lambda prompt: SUMMARY)

    assert got is not None and thread.read(books, THREAD).through == got.through
    assert len(puts) == 1 and "WITHDRAWN" not in caplog.text


def test_the_check_reads_the_conversation_the_fold_read_room_and_all(books, puts):
    """A conversation is its thread plus the room's own exchange (`of_conversation(channel=)`): the
    turn a summary ends at may be a line of the room, and a check that asked the thread alone
    would take back every such summary."""
    _said(books, "room:finance", 40, size=1000)

    thread.after_the_reply(books, thread="room:finance:ask-7", channel="room:finance",
                           ask=lambda prompt: SUMMARY, background=False)

    assert thread.read(books, "room:finance:ask-7") is not None and len(puts) == 1


def test_a_conversation_that_cannot_be_read_after_the_write_does_not_keep_the_summary(
        books, monkeypatch, caplog):
    turns = _said_and_read(books)
    real, calls = transcript.of_conversation, []

    def unreadable_the_second_time(project, key, **kw):
        calls.append(key)
        if len(calls) >= 2:
            raise OSError("the store would not read it")
        return real(project, key, **kw)

    monkeypatch.setattr(transcript, "of_conversation", unreadable_the_second_time)
    with caplog.at_level(logging.WARNING):
        got = thread.extend(books, THREAD, turns, ask=lambda prompt: SUMMARY)

    assert got is None and len(calls) == 2, "asked before the write and again after it"
    assert thread.read(books, THREAD) is None and _rows(books) == [], (
        "a summary nobody could confirm belongs to a living conversation was kept")
    assert "BEEVERFORGE_THREAD_SUMMARY_WITHDRAWN" in caplog.text
    assert "the store would not read it" in caplog.text


def test_a_summary_that_could_not_be_taken_back_is_said_under_its_own_code(
        books, monkeypatch, caplog):
    turns = _said_and_read(books)
    real = thread.write

    def cannot_delete(project, key):
        raise OSError("the store would not delete it")

    def deleted_just_before(project, key, cut):
        sessions.delete(project, conversation=key)
        # the deletion itself went through; the store fails only for the taking back
        monkeypatch.setattr(thread, "forget", cannot_delete)
        return real(project, key, cut)

    monkeypatch.setattr(thread, "write", deleted_just_before)
    with caplog.at_level(logging.WARNING):
        got = thread.extend(books, THREAD, turns, ask=lambda prompt: SUMMARY)   # never raises

    assert got is None
    assert "BEEVERFORGE_THREAD_SUMMARY_NOT_WITHDRAWN" in caplog.text
    assert "the store would not delete it" in caplog.text and THREAD in caplog.text


@pytest.mark.parametrize("deleting", ["delete", "share"])
def test_a_fold_that_lands_between_the_two_steps_of_a_deletion_leaves_nothing(
        deleting, books, monkeypatch):
    """Another worker's fold, landing exactly between the erasing of the lines and the forgetting
    of the summary: it finds the lines gone and writes nothing. Were the summary forgotten first,
    it would find them there, write, and the erasing that follows would leave its row for good."""
    turns = _said_and_read(books)
    real, landed = thread.forget, []

    def forgotten_and_then_a_fold_lands(project, key):
        taken = real(project, key)
        landed.append(thread.extend(project, key, turns, ask=lambda prompt: SUMMARY))
        return taken

    monkeypatch.setattr(thread, "forget", forgotten_and_then_a_fold_lands)
    if deleting == "delete":
        sessions.delete(books, conversation=THREAD)
    else:
        sessions.share(books, conversation=THREAD, name="Exports", by="ana")

    assert landed == [None], "the fold landed once, and kept nothing"
    assert _rows(books) == [] and thread.read(books, THREAD) is None


def test_every_deleting_path_erases_the_lines_before_it_forgets_the_summary():
    """The two checks close every interleaving only in this order: a summary written between the
    two steps is then either seen by the forget or written over erased lines, which the check
    after the write sees. Read off the code, comments and docstrings left out."""
    import ast
    import inspect
    import textwrap

    def order(function, first: str, second: str) -> tuple[int, int]:
        tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
        lines = {name: [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call)
                        and ast.unparse(n.func) == name] for name in (first, second)}
        assert lines[first] and lines[second], f"{function.__name__} no longer calls both"
        return max(lines[first]), min(lines[second])

    from beeverforge.product import forget

    for function, erase, summary in ((sessions.delete, "transcript.erase", "thread.forget"),
                                     (sessions.share, "transcript.erase", "thread.forget"),
                                     (forget.conversations, "transcript.forget",
                                      "thread.forget_product")):
        erased, forgotten = order(function, erase, summary)
        assert erased < forgotten, f"{function.__name__} forgets the summary before the lines"
