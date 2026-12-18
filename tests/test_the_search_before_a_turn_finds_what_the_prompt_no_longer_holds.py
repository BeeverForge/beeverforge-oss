"""The search before a turn covers the OLDER part of the conversation in front of the role.

It left out every line of that conversation ("the caller already has it") while the prompt holds
the recent turns word for word and only a short rolling summary of every earlier one: what was said
before the recent turns could not be found as the line itself. Now only the lines the prompt carries word for word are left out (`held_from` is the `ts`
of the oldest of them); everything older is found, by the conversation's own person and nobody
else. The role's own `[[BUSCA]]` search has never left a conversation out.
"""

# ruff: noqa: F811 — `books` is the whole-conversation test's fixture, imported, used as a parameter
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from beeverforge.product.index import retrieval
from tests import index_bed as bed
from tests.test_the_po_keeps_the_whole_conversation import books  # noqa: F401

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
QUESTION = "zeppelin hangar quotation"


@pytest.fixture(autouse=True)
def _no_embedder_is_remembered():
    from beeverforge.adapters.embed import registry

    registry._reset_for_tests()
    yield
    registry._reset_for_tests()


def _ts(hours_ago: float) -> str:
    return (NOW - timedelta(hours=hours_ago)).isoformat()


def _texts(found) -> list[str]:
    return [h.text for h in found.hits if h.kind == "turn"]


def _built(tmp_path, *lines):
    project, _index = bed.build(tmp_path, said=list(lines))
    return project


def test_a_line_older_than_the_prompts_window_is_found_and_one_inside_it_is_not_repeated(tmp_path):
    project = _built(
        tmp_path,
        bed.said("acme", "the zeppelin hangar quotation was agreed last week", ts=_ts(200)),
        bed.said("acme", "the zeppelin hangar quotation moves to january", ts=_ts(1)),
        bed.said("acme", "the zeppelin hangar quotation is in the prompt", ts=_ts(0.5)))

    found, _text = retrieval.before_the_turn(project, question=QUESTION, conversation="acme",
                                             held_from=_ts(1))

    assert _texts(found) == ["the zeppelin hangar quotation was agreed last week"]


def test_with_no_window_said_the_whole_conversation_is_left_out_as_it_always_was(tmp_path):
    project = _built(
        tmp_path,
        bed.said("acme", "the zeppelin hangar quotation was agreed last week", ts=_ts(200)))

    found, _text = retrieval.before_the_turn(project, question=QUESTION, conversation="acme")

    assert _texts(found) == []


def test_a_private_line_older_than_the_window_is_found_by_its_own_conversation_alone(tmp_path):
    project = _built(
        tmp_path,
        bed.said("person:edu", "my zeppelin hangar quotation note from long ago", ts=_ts(300)),
        bed.said("person:ana", "ana's private zeppelin hangar quotation from long ago",
                 ts=_ts(300)),
        bed.said("acme", "the room's zeppelin hangar quotation from long ago", ts=_ts(300)),
        bed.said("person:edu", "recent zeppelin hangar quotation", ts=_ts(1)))

    own, _t = retrieval.before_the_turn(project, question=QUESTION, conversation="person:edu",
                                        held_from=_ts(2))
    other, _t = retrieval.before_the_turn(project, question=QUESTION, conversation="person:ana",
                                          own=False, held_from=_ts(2))

    assert "my zeppelin hangar quotation note from long ago" in _texts(own)
    assert not any("ana's private" in t for t in _texts(own))
    assert "recent zeppelin hangar quotation" not in _texts(own)
    assert not any("private" in t or "my zeppelin" in t for t in _texts(other)), (
        "a pack others may read holds no private line, whatever the window")


def test_the_role_s_own_search_never_left_the_conversation_out(tmp_path):
    project = _built(
        tmp_path,
        bed.said("acme", "the zeppelin hangar quotation was agreed last week", ts=_ts(200)))

    founds, _text = retrieval.for_the_role(project, [QUESTION], round_=1, conversation="acme")

    assert _texts(founds[0]) == ["the zeppelin hangar quotation was agreed last week"]


def test_the_turn_hands_the_search_the_oldest_line_the_prompt_carries(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.product import module as mod

    asked: dict = {}
    monkeypatch.setattr(retrieval, "before_the_turn",
                        lambda project, **kw: asked.update(kw) or (SimpleNamespace(hits=[]), ""))
    monkeypatch.setattr(retrieval, "refresh", lambda *a, **k: None)
    monkeypatch.setattr(retrieval, "said_of", lambda p: [])
    project, _index = bed.build(tmp_path)
    ctx = SimpleNamespace(available=False, corpus=None, requirements_dir="requirements")
    fake = SimpleNamespace(project=project, _combined=str(tmp_path), _turn_view=str(tmp_path),
                           context=lambda: ctx, _board_cards=lambda: [], _facts_for="U1",
                           _question="zeppelin", _said_before="", _conversation="person:edu",
                           _documents_audience="internal", _held_from=_ts(3))

    mod._the_search_before_the_turn(fake, str(tmp_path))

    assert asked["held_from"] == _ts(3)


def test_the_engine_tells_the_module_where_the_prompts_conversation_starts(books):
    from beeverforge.product import engine
    from beeverforge.product.module import ProductModule
    from tests.test_the_po_keeps_the_whole_conversation import (
        THREAD,
        _exchange,
        _turns,
    )

    turns = _turns(books, 40, size=1000)
    ex = _exchange(books)
    ex.thread_tail = 0
    ex.held_from = ""

    _said, before = engine._this_conversation(ex, arrival_ts="")

    assert before and THREAD
    kept = [t for t in turns if t.text in _said]
    assert 0 < len(kept) < len(turns), "the prompt holds the newest part, not the whole"
    assert ex.held_from == min(t.ts for t in kept), (
        "the search is told where the prompt's conversation starts")
    module = ProductModule.__new__(ProductModule)
    module.holding_from(ex.held_from)
    assert module._held_from == ex.held_from


def test_a_turns_moment_is_the_same_string_in_the_transcript_and_in_the_recall_index(
        books, tmp_path):
    """The search compares `held_from` (the prompt's turn, from the transcript row's `ts`) with the
    index item's `extra.ts` (the same row, through the recall index and `from_turn`) as strings:
    they are one string for one row, with microseconds and without."""
    from beeverforge.memory import transcript
    from beeverforge.memory.recall import refresh
    from beeverforge.product.index.items import from_turn
    from beeverforge.product.index.retrieval import said_of

    base = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=1)
    moments = [base.isoformat(), (base + timedelta(seconds=1, microseconds=250000)).isoformat(),
               (base + timedelta(seconds=2)).isoformat().replace("+00:00", "Z")]
    for n, at in enumerate(moments):
        assert transcript.record(books, thread="person:ana", role="person" if n % 2 == 0
                                 else "agent", text=f"line {n}", at=at, actor="ana")
    turns = transcript.of_conversation(books, "person:ana")

    from beeverforge.paths import project_memory_dir

    refresh(books.name, project_memory_dir(books), partition=transcript.partition(books))
    items = [from_turn(s, product="p") for s in said_of(books)]

    assert len(turns) == 3 and len(items) == 3
    assert sorted(t.ts for t in turns) == sorted(i.extra["ts"] for i in items), (
        "one row, one string, in the prompt's turn and in the index")
