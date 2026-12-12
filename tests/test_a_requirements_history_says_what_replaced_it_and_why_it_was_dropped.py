"""A requirement's History says what replaced it and why it was dropped, without reading files.

THE GAP. `Requirement.superseded_by` was parsed and `_set_status_dropped` wrote who dropped a
requirement and why, but the `product_requirements` row carried neither: a surface drawing a
History had to open the markdown to say "replaced by 0004" or "dropped because the client left".

THE RULE THIS FILE HOLDS:
  1. the corpus reads the `- **Dropped by:** who on day — reason` line the writer produces, into
     `dropped_by`, `dropped_on` and `dropped_reason`, and a file without it or with an odd one
     still parses, with empty fields;
  2. the row carries `superseded_by` (a number or null) and `dropped_reason` (a string);
  3. what the writer writes, the corpus reads back.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from beeverforge.product import load_corpus
from beeverforge.product.authoring import _set_status_dropped

ACME = SimpleNamespace(name="acme", language="en")

FILE = """# REQ-{n:04d} — a thing

- **Status:** {status}
{extra}- **Asked by:** Alice
- **Date:** 2026-07-26

## Why

Because.
"""


def _corpus(tmp_path, files: dict[int, tuple[str, str]]):
    for n, (status, extra) in files.items():
        (tmp_path / f"{n:04d}-a-thing.md").write_text(
            FILE.format(n=n, status=status, extra=extra), encoding="utf-8")
    return load_corpus(tmp_path)


def test_a_dropped_requirement_with_a_reason(tmp_path):
    r = _corpus(tmp_path, {1: ("dropped", "- **Dropped by:** ana on 2026-12-01 — the client left\n")
                           }).by_number(1)
    assert (r.dropped_by, r.dropped_on, r.dropped_reason) == ("ana", "2026-12-01", "the client left")


def test_a_dropped_requirement_without_a_reason(tmp_path):
    r = _corpus(tmp_path, {1: ("dropped", "- **Dropped by:** ana on 2026-12-01\n")}).by_number(1)
    assert (r.dropped_by, r.dropped_on, r.dropped_reason) == ("ana", "2026-12-01", "")


def test_a_file_with_no_dropped_by_line_has_empty_fields(tmp_path):
    r = _corpus(tmp_path, {1: ("dropped", "")}).by_number(1)
    assert (r.status, r.dropped_by, r.dropped_on, r.dropped_reason) == ("dropped", "", "", "")


def test_an_odd_dropped_by_line_never_raises(tmp_path):
    corpus = _corpus(tmp_path, {1: ("dropped", "- **Dropped by:**\n"),
                                2: ("dropped", "- **Dropped by:** nobody knows — — why\n")})
    assert corpus.by_number(1).dropped_reason == ""
    assert corpus.by_number(2).dropped_reason == ""
    assert corpus.by_number(2).dropped_by == ""


def test_what_the_writer_writes_the_corpus_reads_back(tmp_path):
    text = FILE.format(n=3, status="proposed", extra="")
    updated, outcome = _set_status_dropped(text, dropped_by="ana", day="2026-12-02",
                                           reason="  out of scope — for now ")
    assert outcome == "flipped"
    (tmp_path / "0003-a-thing.md").write_text(updated, encoding="utf-8")
    r = load_corpus(tmp_path).by_number(3)
    assert r.status == "dropped"
    assert (r.dropped_by, r.dropped_on) == ("ana", "2026-12-02")
    assert r.dropped_reason == "out of scope — for now"


# ── the row ─────────────────────────────────────────────────────────────────────────────────────

def _rows(tmp_path, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import PRODUCT, Actor
    from beeverforge.product import board, unfiled

    corpus = _corpus(tmp_path, {
        1: ("superseded-by 0002", ""),
        2: ("accepted", ""),
        3: ("dropped", "- **Dropped by:** ana on 2026-12-01 — the client left\n"),
        # reinstated by hand: the status moved on and the old line stayed
        4: ("accepted", "- **Dropped by:** ana on 2026-12-01 — the client left\n"),
    })
    module = SimpleNamespace(context=lambda: SimpleNamespace(available=True, corpus=corpus),
                             corpus_findings=lambda: [])
    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_k: (module, ACME, None))
    monkeypatch.setattr(board, "read_board", lambda _p, **_k: ([], ""))
    monkeypatch.setattr(unfiled, "left_out", lambda _p: {})
    out = asyncio.run(catalog._product_requirements(
        project="acme", by=Actor(id="ana", display="Ana", via="panel", admin=True,
                                 scopes=frozenset({PRODUCT}))))
    return {r["number"]: r for r in out.data["requirements"]}


def test_the_row_says_what_replaced_a_requirement(tmp_path, monkeypatch):
    rows = _rows(tmp_path, monkeypatch)
    assert rows[1]["superseded_by"] == 2
    assert rows[2]["superseded_by"] is None


def test_the_row_says_why_a_requirement_was_dropped(tmp_path, monkeypatch):
    rows = _rows(tmp_path, monkeypatch)
    assert rows[3]["dropped_reason"] == "the client left"
    assert rows[1]["dropped_reason"] == "" and rows[2]["dropped_reason"] == ""


def test_a_stale_dropped_by_line_on_a_reinstated_requirement_shows_no_reason(tmp_path,
                                                                             monkeypatch):
    rows = _rows(tmp_path, monkeypatch)
    assert rows[4]["status"] == "accepted" and rows[4]["dropped_reason"] == ""
