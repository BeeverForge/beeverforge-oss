"""A turn of the product role is MEASURED: the cache the model read, and one line per turn
(lot 6, slice 1; PBI 76670).

The cost dashboard's `input_tokens` is the CLI's `usage.input_tokens`, which leaves out
`cache_read_input_tokens` and `cache_creation_input_tokens` (a comment in the adapter said the
opposite). Nobody could say whether the cache-ordered prompt works, or what a turn costs, and no
line said how many model calls a turn made. Now the adapter reads the two cache counts, the sink
carries them, `meter` writes them, and each turn says in ONE line what it spent.
"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent.claude_code import _parse_stream
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.observability.metrics import MetricRecord
from beeverforge.product import engine
from beeverforge.product.engine import Message
from beeverforge.product.role import ProductAnswer, meter


def _result(**usage) -> dict:
    return {"type": "result", "is_error": False, "result": "ok", "num_turns": 3,
            "total_cost_usd": 0.2, "usage": usage}


def _stream(*events) -> str:
    return "\n".join(json.dumps(e) for e in events)


def test_the_adapter_reads_the_cache_counts_of_every_result_event():
    got = _parse_stream(0, _stream(
        _result(input_tokens=10, output_tokens=5, cache_read_input_tokens=9000,
                cache_creation_input_tokens=300),
        _result(input_tokens=4, output_tokens=2, cache_read_input_tokens=1000,
                cache_creation_input_tokens=0)))

    assert (got.input_tokens, got.cache_read_tokens, got.cache_creation_tokens) == (14, 10000, 300)


def test_a_cli_that_reports_no_cache_counts_leaves_them_unknown_not_zero():
    got = _parse_stream(0, _stream(_result(input_tokens=10, output_tokens=5)))

    assert got.cache_read_tokens is None and got.cache_creation_tokens is None


def test_the_sink_keeps_the_cache_counts_as_numbers(tmp_path):
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    sink = SqliteMetricsSink(tmp_path / "m.db")
    sink.record(MetricRecord(project="p", ticket="_product_answer_", ts="2026-12-01T10:00:00+00:00",
                             role="product_answer", input_tokens=10, cache_read_tokens=9000,
                             cache_creation_tokens=300, prompt_chars=40000))

    [row] = sink.scan()
    assert (row["cache_read_tokens"], row["cache_creation_tokens"], row["prompt_chars"]) == (
        9000, 300, 40000)


def test_a_stringified_cache_count_is_read_as_a_number(tmp_path):
    """The rule of every number the dashboard reads: a string that sneaks in is converted, so a
    cache rate is never rendered as zero."""
    from beeverforge.observability.sqlite_metrics import _NUMERIC

    assert {"cache_read_tokens", "cache_creation_tokens", "prompt_chars"} <= set(_NUMERIC)


def test_meter_writes_what_the_run_read_from_the_cache(monkeypatch):
    from beeverforge.observability import registry

    sink = SimpleNamespace(rows=[], record=lambda rec: sink.rows.append(rec) or True)
    monkeypatch.setattr(registry, "deployment_metrics_sink", lambda *a, **k: sink)
    res = SimpleNamespace(cost_usd=0.1, num_turns=2, input_tokens=12, output_tokens=7,
                          cache_read_tokens=8000, cache_creation_tokens=100)

    meter("books", "claude_code", res, "product_answer", wall_s=4.2, prompt_chars=39000)

    [row] = sink.rows
    assert (row.cache_read_tokens, row.cache_creation_tokens, row.prompt_chars, row.wall_s) == (
        8000, 100, 39000, 4.2)


# ── one line per turn ───────────────────────────────────────────────────────────────────────────

def _project() -> Project:
    return Project(name="books", repo_path="/work/books", language="en",
                   product=ProductConfig(docs_repo="acme/books-docs", admins=["U0ADMIN"],
                                         agent_name="Nina"))


class _Module:
    """A module whose answer makes two model calls, as a turn with a search round does."""

    def settle_acceptance(self, text):
        return None

    def close_decisions_answered(self, *, channel=""):
        return 0

    def context(self, **_kw):
        from beeverforge.product.corpus import Corpus

        return SimpleNamespace(available=True, reason="", corpus=Corpus())

    def answer(self, question, *, context="", conversation="", pending=""):
        for read in (7000, 3000):
            meter("books", "claude_code", SimpleNamespace(
                cost_usd=0.1, num_turns=1, input_tokens=10, output_tokens=5,
                cache_read_tokens=read, cache_creation_tokens=50), "product_answer",
                wall_s=1.0, prompt_chars=20000)
        return ProductAnswer(ok=True, text="uma resposta")


@pytest.fixture
def quiet(monkeypatch):
    from beeverforge.memory import transcript

    monkeypatch.setattr(transcript, "record", lambda *a, **k: "t1")
    monkeypatch.setattr(transcript, "recent_window", lambda *a, **k: transcript.Window(turns=[
        transcript.Turn(role="person", text="x" * 500, ts="t0")]))
    monkeypatch.setattr(engine, "_with_elsewhere", lambda project, conversation, *a, **k:
                        conversation)
    from beeverforge.observability import registry

    monkeypatch.setattr(registry, "deployment_metrics_sink",
                        lambda *a, **k: SimpleNamespace(record=lambda rec: True))


def test_a_turn_writes_one_line_with_what_it_spent(quiet, caplog):
    message = Message(project="books", conversation="person:ana", room="", speaker="ana",
                      text="what holds today?")

    with caplog.at_level(logging.INFO):
        engine.turn(_project(), message, module=_Module())

    lines = [r.getMessage() for r in caplog.records if "BEEVERFORGE_PRODUCT_TURN" in r.getMessage()]
    assert len(lines) == 1, lines
    line = lines[0]
    for field, value in (("project", "books"), ("model_calls", "2"), ("prompt_chars", "40000"),
                         ("cache_read_tokens", "10000"), ("cache_creation_tokens", "100")):
        assert f"{field}={value}" in line, (field, line)
    assert "conversation_chars=" in line and "wall_s=" in line


def test_a_turn_that_made_no_model_call_still_says_so(quiet, caplog):
    class _Silent(_Module):
        def answer(self, question, **_kw):
            return ProductAnswer(ok=True, text="sem modelo")

    message = Message(project="books", conversation="person:ana", room="", speaker="ana",
                      text="hi")
    with caplog.at_level(logging.INFO):
        engine.turn(_project(), message, module=_Silent())

    line = next(r.getMessage() for r in caplog.records if "BEEVERFORGE_PRODUCT_TURN" in r.getMessage())
    assert "model_calls=0" in line and "cache_read_tokens=none" in line
