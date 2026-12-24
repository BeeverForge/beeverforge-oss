"""The product owner keeps the line of its reasoning: the WHOLE conversation, in a cache-ordered
prompt (lot 6, slice 1; #1035).

THE COMPLAINT. Every message was a cold run that read the conversation's tail within 6,000
characters, cut from the product's newest 300 rows of ALL conversations. A quiet conversation in a
busy product lost its first turns before the budget applied, and the volatile briefing sat before
the conversation, so a prefix cache lost the whole conversation on every turn.

WHAT THIS HOLDS:
  · the conversation is read BY ITS KEY, whole (`transcript.of_conversation`), whatever the product
    wrote since: the 300-row case;
  · it reaches the prompt whole up to `thread.THRESHOLD`; above it the oldest turns are one rolling
    summary plus thread notes, written outside the turn, monotonic, stored beside the conversation;
  · a summary missing or failed never fails the turn: the newest turns that fit, the cut named;
  · a retry (`again`) does not put the first attempt's answer in front of the model;
  · the prompt is ordered stable, then the conversation, then the volatile blocks, so turn k+1's
    prompt starts with turn k's bytes through the end of the conversation block;
  · an old sqlite file gets the conversation's index when it is opened.
"""

# ruff: noqa: F811 — `books` is the paging test's fixture, imported, and used as a parameter
from __future__ import annotations

import logging
import sqlite3
from datetime import timedelta
from types import SimpleNamespace

import pytest

from beeverforge.memory import thread, transcript
from tests.test_the_product_chat_pages_the_whole_conversation import (  # noqa: F401
    SAID_FROM,
    THREAD,
    _said,
    books,
)


def _turns(project, n: int, *, size: int = 1000, thread_key: str = THREAD, start: int = 0):
    _said(project, thread_key, n, size=size, start=start)
    return transcript.of_conversation(project, thread_key)


def _summary_of(text: str = "the summary", notes: str = "- fact: one") -> str:
    return f"SUMMARY:\n{text}\nNOTES:\n{notes}\n"


class _Asked:
    """A summariser that records its prompts and answers `reply`."""

    def __init__(self, reply: str | Exception = "") -> None:
        self.prompts: list[str] = []
        self.reply = reply or _summary_of()

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


# ── one conversation, read by its key ───────────────────────────────────────────────────────────

def test_a_quiet_conversation_in_a_busy_product_keeps_all_its_turns(books):
    """THE 300-ROW CASE: 30 turns of a thousand characters, then 400 turns of another conversation
    after them. The window read found none of the first; the keyed read finds all 30, whole."""
    written = _said(books, THREAD, 30, size=1000)
    _said(books, "person:bruno", 400, size=50, prefix="later", start=100)

    kept = transcript.of_conversation(books, THREAD)

    assert [t.text for t in kept] == written
    assert sum(len(t.text) for t in kept) > transcript.DEFAULT_BUDGET * 4
    assert transcript.recent(books, thread=THREAD) == [], "the old read no longer shows the case"


def test_the_whole_conversation_is_not_found_by_walking_the_products_rows(books, monkeypatch):
    _said(books, THREAD, 5, size=100)
    monkeypatch.setattr(transcript, "rows", lambda *a, **k: pytest.fail("walked the product"))

    assert len(transcript.of_conversation(books, THREAD)) == 5


def test_the_whole_read_leaves_out_what_a_room_said_to_somebody_else(books):
    _said(books, THREAD, 2, size=100)
    transcript.record(books, thread=THREAD, role="person", text="aside, not for the role",
                      addressed=False, at=(SAID_FROM + timedelta(minutes=5)).isoformat())

    assert all("aside" not in t.text for t in transcript.of_conversation(books, THREAD))
    assert any("aside" in t.text for t in transcript.of_conversation(books, THREAD,
                                                                    overheard=True))


def test_a_store_without_the_keyed_read_is_walked_and_the_turns_are_still_found(books,
                                                                              monkeypatch):
    from beeverforge.observability import registry as sinks

    _said(books, THREAD, 6, size=100)
    real = sinks.deployment_metrics_sink()

    class _Plain:
        """A sink with no `records_of_ticket`: the capability is declared, never assumed."""

        def __getattr__(self, name):
            if name == "records_of_ticket":
                raise AttributeError(name)
            return getattr(real, name)

    monkeypatch.setattr(sinks, "deployment_metrics_sink", lambda *a, **k: _Plain())

    assert len(transcript.of_conversation(books, THREAD)) == 6


# ── a retry does not duplicate ──────────────────────────────────────────────────────────────────

def test_a_retry_does_not_put_the_first_attempts_answer_in_front_of_the_model(books):
    """The first attempt recorded its answer to message `m2` and its worker died; the retry reads
    the conversation again. That answer is the model's own reply to the question it is asked
    now, so it is out of what the model reads."""
    base = SAID_FROM
    transcript.record(books, thread=THREAD, role="person", text="first question", actor="ana",
                      message_id="m1", at=base.isoformat())
    transcript.record(books, thread=THREAD, role="agent", text="first answer", in_reply_to="m1",
                      at=(base + timedelta(seconds=5)).isoformat())
    arrival = transcript.record(books, thread=THREAD, role="person", text="second question",
                                actor="ana", message_id="m2",
                                at=(base + timedelta(seconds=10)).isoformat())
    transcript.record(books, thread=THREAD, role="agent", text="a first attempt's answer",
                      in_reply_to="m2", at=(base + timedelta(seconds=15)).isoformat())

    again = transcript.of_conversation(books, THREAD, excluding=arrival,
                                       excluding_answer_to="m2")

    assert [t.text for t in again] == ["first question", "first answer"]


def _exchange(project, message_id: str = "m"):
    return SimpleNamespace(project=project, thread=THREAD, channel="", lang="en",
                           message=SimpleNamespace(id=message_id))


# ── the summary: the trigger, the cut, the notes ────────────────────────────────────────────────


def test_the_cut_only_moves_forward(books):
    turns = _turns(books, 40, size=1000)
    first = thread.extend(books, THREAD, turns, ask=_Asked(_summary_of("EARLIER-GIST")))
    assert first is not None
    # a few more turns: the tail is still under the threshold, so there is nothing to fold
    more = _turns(books, 45, size=1000)
    assert thread.extend(books, THREAD, more, ask=_Asked(_summary_of("two"))) is None
    assert thread.read(books, THREAD).summary == "EARLIER-GIST"
    # many more: the cut advances, and the new summary was told the old one
    longer = _turns(books, 70, size=1000)
    asked = _Asked(_summary_of("three", "- fact: two"))
    third = thread.extend(books, THREAD, longer, ask=asked)
    assert third is not None and thread.when(third.through) > thread.when(first.through)
    assert "EARLIER-GIST" in asked.prompts[0], "the earlier summary is carried into the next"
    # a writer that read less cannot pull the cut back
    assert thread.write(books, THREAD, first) is False
    assert thread.read(books, THREAD).through == third.through


# ── the summary missing or failed ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("reply", [RuntimeError("model down"), "no markers at all", "",
                                   "SUMMARY:\n\nNOTES:\n- x"])
def test_a_summary_that_failed_changes_nothing_and_fails_no_turn(books, caplog, reply):
    turns = _turns(books, 40, size=1000)

    with caplog.at_level(logging.WARNING):
        cut = thread.extend(books, THREAD, turns, ask=_Asked(reply) if reply != "" else
                            (lambda prompt: ""))

    assert cut is None and thread.read(books, THREAD) is None
    assert any("BEEVERFORGE_THREAD_SUMMARY_FAILED" in r.getMessage() for r in caplog.records)


def test_after_the_reply_runs_the_summary_and_never_raises(books, monkeypatch):
    _said(books, THREAD, 40, size=1000)
    asked = _Asked()

    thread.after_the_reply(books, thread=THREAD, ask=asked, background=False)
    assert thread.read(books, THREAD) is not None

    def _boom(*a, **k):
        raise RuntimeError("the store is gone")

    monkeypatch.setattr(thread, "read", _boom)
    thread.after_the_reply(books, thread=THREAD, ask=asked, background=False)  # no raise


def test_a_summary_is_forgotten_with_the_conversation_it_belongs_to(books):
    turns = _turns(books, 40, size=1000)
    thread.extend(books, THREAD, turns, ask=_Asked())

    assert thread.forget(books, THREAD) == 1
    assert thread.read(books, THREAD) is None


def test_a_summary_is_deleted_with_its_conversation_even_when_it_cannot_be_read(books, monkeypatch):
    """Review of #1057, F1/F4: `forget` read the summary first, and `read` swallows a store error
    as "none", so a conversation deleted while the read failed erased its lines and left the
    summary, which never expires, and reported it done."""
    turns = _turns(books, 40, size=1000)
    thread.extend(books, THREAD, turns, ask=_Asked())
    real = transcript._rows_of_conversation

    def unreadable(project, ticket, **kw):
        if kw.get("kind") == thread.KIND:
            raise OSError("the store would not read it")
        return real(project, ticket, **kw)

    monkeypatch.setattr(transcript, "_rows_of_conversation", unreadable)
    assert thread.forget(books, THREAD) == 1, "the delete does not depend on the read"
    monkeypatch.setattr(transcript, "_rows_of_conversation", real)

    assert thread.read(books, THREAD) is None, "the summary row is gone"


def test_forgetting_a_conversation_with_no_summary_deletes_nothing_and_says_zero(books):
    assert thread.forget(books, "room:nothing-said-here") == 0


def test_the_deletion_of_a_conversation_reports_the_summaries_it_took(books, caplog):
    from beeverforge.product import sessions

    turns = _turns(books, 40, size=1000)
    thread.extend(books, THREAD, turns, ask=_Asked())

    with caplog.at_level(logging.WARNING):
        sessions.delete(books, conversation=THREAD)

    assert "summaries=1" in caplog.text, caplog.text
    assert thread.read(books, THREAD) is None


# ── the engine reads the whole conversation, with the summary above the threshold ───────────────


# ── the index on a sqlite file that already exists ──────────────────────────────────────────────

def test_an_existing_file_gets_the_conversations_index_when_it_is_opened(tmp_path):
    """MIGRATION: a store written before the index existed keeps its rows, gains the index on its
    first open, and the conversation read seeks by it."""
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE metrics (pk TEXT NOT NULL, sk TEXT NOT NULL, kind TEXT NOT NULL,
            ts TEXT NOT NULL, ticket TEXT NOT NULL, expires_at INTEGER, data TEXT NOT NULL,
            PRIMARY KEY (pk, sk));
        CREATE INDEX metrics_by_kind ON metrics (pk, kind, ts);
        CREATE INDEX metrics_expiry ON metrics (expires_at);
    """)
    db.execute("INSERT INTO metrics VALUES ('p','2026-01-01T00:00:00+00:00#t#person','message',"
               "'2026-01-01T00:00:00+00:00','t',NULL,"
               "'{\"project\":\"p\",\"ticket\":\"t\",\"kind\":\"message\",\"role\":\"person\","
               "\"ts\":\"2026-01-01T00:00:00+00:00\",\"extra\":{\"text\":\"old\"}}')")
    db.commit()
    db.close()
    names = lambda: {r[1] for r in sqlite3.connect(path).execute("PRAGMA index_list(metrics)")}  # noqa: E731
    assert "metrics_by_ticket_key" not in names()

    sink = SqliteMetricsSink(path)
    assert [r["extra"]["text"] for r in sink.records_of_ticket("p", "message", "t")] == ["old"]
    sink.record(MetricRecord(project="p", ticket="t", ts="2026-01-02T00:00:00+00:00",
                             kind="message", role="agent", extra={"text": "new"}))

    assert "metrics_by_ticket_key" in names()
    assert len(sink.records_of_ticket("p", "message", "t", limit=10)) == 2


# ── the order of the prompt ─────────────────────────────────────────────────────────────────────

class _Recorded:
    name = "recorded"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def ask(self, *, sandbox, workspace, prompt: str, phase: str):
        self.prompts.append(prompt)
        return SimpleNamespace(ok=False, raw_output="", summary="recorded", harness="recorded",
                               pause_reason=None, structured=None, input_tokens=0,
                               output_tokens=0, cost_usd=0.0)


def _role(tmp_path, harness):
    from beeverforge.product.role import ProductRole
    from tests import index_bed as bed

    corpus = bed.corpus(bed.context(tmp_path, into="ctx"))
    role = ProductRole(harness, corpus=corpus, agent_name="Nina", cards=bed.cards(),
                       mounted={"docs": "docs", "code": "code", "facts": ".beeverforge-facts-0000"},
                       project_name="tidewater", language="en")
    role.lookup_written = True    # what the module says once `add_lookup` wrote the files
    return role


def _ask(role, conversation: str, question: str, *, elsewhere: str = "", now: str = ""):
    role.answer(sandbox=None, workspace=None, question=question, conversation=conversation,
                elsewhere=elsewhere, now=now, context="state of the product")


# ── a conversation longer than a page, and the engine's two hand-overs ───────────────────────────

def test_a_conversation_longer_than_a_page_is_read_page_by_page(books, monkeypatch):
    written = _said(books, THREAD, 30, size=100)
    monkeypatch.setattr(transcript, "WHOLE_PAGE", 7)

    assert [t.text for t in transcript.of_conversation(books, THREAD)] == written


def test_a_conversation_past_the_ceiling_is_cut_at_its_newest_turns_and_says_so(books, monkeypatch,
                                                                                caplog):
    written = _said(books, THREAD, 12, size=100)
    monkeypatch.setattr(transcript, "WHOLE_CEILING", 5)
    monkeypatch.setattr(transcript, "WHOLE_PAGE", 3)

    with caplog.at_level(logging.WARNING):
        kept = transcript.of_conversation(books, THREAD)

    assert [t.text for t in kept] == written[-5:]
    assert any("BEEVERFORGE_TRANSCRIPT_CONVERSATION_TRUNCATED" in r.getMessage()
               for r in caplog.records)


class _Module:
    """The product module with the model replaced: what it was handed is what a turn hands."""

    def __init__(self) -> None:
        self.got: dict = {}

    def settle_acceptance(self, text):
        return None

    def close_decisions_answered(self, *, channel=""):
        return 0

    def context(self, **_kw):
        from beeverforge.product.corpus import Corpus

        return SimpleNamespace(available=True, reason="", corpus=Corpus())

    def answer(self, question, *, context="", conversation="", pending="", elsewhere=""):
        from beeverforge.product.role import ProductAnswer

        self.got = {"conversation": conversation, "elsewhere": elsewhere}
        return ProductAnswer(ok=True, text="an answer")


# ── what the fallback keeps and names ───────────────────────────────────────────────────────────
