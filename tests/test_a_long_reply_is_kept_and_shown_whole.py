"""#713: a long product-role reply is kept and shown whole — on the page, after a reload, and in
the role's own copy of the conversation; where a bound must stay, the cut is marked, and where.

WHAT HAPPENED. A reply of about 8,000 characters was shown cut mid-word near the end of a list of
open questions, and nothing said anything was missing: `transcript.record` stored `text[:8000]`.
Asked next to translate it, the role said its copy stopped mid-point — the window it reads back
was budgeted BEFORE the arriving message was taken out, so "translate it" took the newest slot
and the long reply before it was dropped without a word (ADR-0056: a budget names what it leaves
out).

The real transcript writer and readers, the panel's reload read and the role's read-back run
here; only the store is a list (the boundary fake `tests/test_transcript_memory.py` uses).
"""

from __future__ import annotations

import types

import pytest

import beeverforge.observability.query as query_mod
from beeverforge.memory import transcript
from tests.the_sink_door import SINK_DOOR

PROJECT = "books"
THREAD = "T713"


class _Sink:
    def __init__(self):
        self.rows: list = []

    def record(self, rec):
        self.rows.append(rec)


@pytest.fixture()
def store(monkeypatch):
    """The append-only table as a list, readable through the walk `page()` takes without a
    ticket-reading sink."""
    sink = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda *a, **k: sink)

    def _read(project, kind, *, limit=500, **kw):
        return [{"ticket": r.ticket, "role": r.role, "ts": r.ts, "extra": r.extra}
                for r in sink.rows if r.project == project and r.kind == kind][-limit:]

    monkeypatch.setattr(query_mod, "records_of_kind", _read)
    return sink


def _at(minute: int) -> str:
    return f"2026-11-30T10:{minute:02d}:00+00:00"


def _long_reply(n: int = 12_000) -> str:
    """A reply of exactly `n` characters whose end is unmistakable."""
    tail = " — and the LAST OPEN QUESTION: who signs off the refund rule?"
    body = "".join(f"point {i}: the requirement reads as agreed. " for i in range(n // 20))
    return (body[: n - len(tail)] + tail)[:n]


def _say(role: str, text: str, minute: int) -> str:
    return transcript.record(PROJECT, thread=THREAD, role=role, text=text,
                             actor="ana" if role == "person" else "", at=_at(minute))


def _read_back(arrival_ts: str) -> str:
    from beeverforge.product import engine

    ex = types.SimpleNamespace(project=PROJECT, thread=THREAD, channel="", lang="en")
    said, _before = engine._this_conversation(ex, arrival_ts=arrival_ts)
    return said


def _page_text() -> list[str]:
    turns, _cursor = transcript.page(PROJECT, thread=THREAD)
    return [t.text for t in turns]


def _reload_text() -> list[str]:
    from beeverforge.api import product_chat

    lines, _cursor = product_chat._history(PROJECT, THREAD, "ana")
    return [line["text"] for line in lines]


def test_a_twelve_thousand_character_reply_is_shown_whole_after_a_reload(store):
    reply = _long_reply()
    assert len(reply) == 12_000
    _say("person", "list the open questions", 1)
    _say("agent", reply, 2)

    assert _page_text()[-1] == reply, "the page shows the reply cut"
    assert _reload_text()[-1] == reply, "a reload shows the reply cut"


def test_the_role_reads_its_whole_last_reply_back_when_asked_to_translate_it(store):
    reply = _long_reply()
    _say("person", "list the open questions", 1)
    _say("agent", reply, 2)
    arrival = _say("person", "translate it into Portuguese", 3)

    said = _read_back(arrival)
    assert reply[-200:] in said, "the role's copy of its own reply stops before its end"
    assert "translate it into Portuguese" not in said, (
        "the arriving message is in its own history")


def test_the_role_reads_its_last_reply_whole_behind_a_later_message(store):
    reply = _long_reply()
    _say("person", "list the open questions", 1)
    _say("agent", reply, 2)
    _say("person", "one moment", 3)
    arrival = _say("person", "now translate it", 4)

    said = _read_back(arrival)
    assert reply[-200:] in said, "a later short line pushed the role's last reply out of its copy"
    assert "one moment" in said


def test_a_reply_past_the_storage_ceiling_is_marked_where_it_was_cut(store, monkeypatch):
    monkeypatch.setattr(transcript, "TEXT_CEILING", 100)
    reply = "".join(f"{i % 10}" for i in range(250))
    _say("person", "say a lot", 1)
    _say("agent", reply, 2)
    arrival = _say("person", "and the end?", 3)

    stored = [r for r in store.rows if r.role == "agent"][-1]
    assert stored.extra["cut"] == {"kept": 100, "of": 250}
    assert stored.extra["text"] == reply[:100]

    marker = transcript.CUT_MARKER.format(kept=100, of=250)
    assert "100" in marker and "250" in marker
    for shown in (_page_text()[1], _reload_text()[1]):
        assert shown.startswith(reply[:100]), shown
        assert shown.endswith(marker), f"the page does not say the reply was cut: {shown!r}"
    assert reply[:100] + "\n" + marker in _read_back(arrival), (
        "the role's copy does not say where its reply was cut")


def test_a_reply_within_the_ceiling_carries_no_mark(store):
    _say("agent", "a short reply", 1)
    stored = store.rows[-1]
    assert "cut" not in stored.extra
    assert _page_text() == ["a short reply"]


def test_turns_the_prompts_budget_leaves_out_are_named(store):
    """SINCE LOT 6 THE BUDGET IS `thread.THRESHOLD` (24,000 characters), and what it leaves out is
    named while the summary — written after a reply — has not caught up: twelve turns of two
    thousand characters and the reply pass it."""
    older = [f"older turn {i:02d} " + "x" * (2000 - len(f"older turn {i:02d} "))
             for i in range(12)]
    for i, text in enumerate(older):
        _say("person" if i % 2 else "agent", text, i + 1)
    _say("agent", "r" * 1000, 20)
    arrival = _say("person", "go on", 21)

    said = _read_back(arrival)
    absent = [t for t in older if t not in said]
    assert absent, "nothing was left out; the test does not reach the budget"
    read = len(older) + 1  # the older turns and the role's reply; the arrival is taken out
    line = transcript.LEFT_OUT_LINE.format(kept=read - len(absent), of=read, turns=len(absent),
                                           chars=sum(len(t) for t in absent))
    assert said.split("\n")[1] == line, f"the block does not name what it leaves out:\n{said}"
    assert len(said.split("\n")[2:]) == read - len(absent), "the line's kept count is not the block's"


def test_a_conversation_that_fits_names_nothing_left_out(store):
    _say("person", "hello", 1)
    _say("agent", "hi there", 2)
    arrival = _say("person", "go on", 3)

    said = _read_back(arrival)
    header = transcript.LEFT_OUT_LINE.split("{")[0]
    assert header not in said, said
