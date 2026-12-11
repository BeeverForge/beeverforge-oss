"""The requirements row says whether each requirement still holds, as the server decides it (#1119).

THE GAP. `Requirement.is_live` decides whether a requirement still says what the product should
do, and the `product_requirements` row did not send it: a surface that splits what is valid today
from its History (the panel's requirements page, BeeverForge/beeverforge-panel#224) had to copy the
rule with the status words. The copy is already wrong in one case: a file that says `superseded`
and names no replacement has a null `superseded_by`, so a page reading `superseded_by` alone lists
it as valid.

THE RULE THIS FILE HOLDS:
  1. every row carries `live`, a boolean;
  2. it is the corpus's own `is_live` for every status a file can hold, a replacement nobody named
     included: proposed, accepted and observed are live, replaced and dropped are not.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from beeverforge.product import load_corpus

ACME = SimpleNamespace(name="acme", language="en")

FILE = """# REQ-{n:04d} — a thing

- **Status:** {status}
- **Asked by:** Alice
- **Date:** 2026-07-26

## Why

Because.
"""

#: one requirement per status a file can hold, and whether the core holds it live
STATUSES = {
    1: ("proposed", True),
    2: ("accepted", True),
    3: ("observed", True),
    4: ("superseded-by 0002", False),
    # the corpus's `superseded-without-target`: replaced, with no replacement named
    5: ("superseded", False),
    6: ("dropped", False),
}


def _rows(tmp_path, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import PRODUCT, Actor
    from beeverforge.product import board, unfiled

    for n, (status, _live) in STATUSES.items():
        (tmp_path / f"{n:04d}-a-thing.md").write_text(FILE.format(n=n, status=status),
                                                      encoding="utf-8")
    corpus = load_corpus(tmp_path)
    module = SimpleNamespace(context=lambda: SimpleNamespace(available=True, corpus=corpus),
                             corpus_findings=lambda: [])
    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_k: (module, ACME, None))
    monkeypatch.setattr(board, "read_board", lambda _p, **_k: ([], ""))
    monkeypatch.setattr(unfiled, "left_out", lambda _p: {})
    out = asyncio.run(catalog._product_requirements(
        project="acme", by=Actor(id="ana", display="Ana", via="panel", admin=True,
                                 scopes=frozenset({PRODUCT}))))
    assert out.ok, out.message
    return corpus, {r["number"]: r for r in out.data["requirements"]}


def test_every_row_says_whether_its_requirement_still_holds(tmp_path, monkeypatch):
    _corpus, rows = _rows(tmp_path, monkeypatch)
    assert sorted(rows) == sorted(STATUSES)
    for n, row in rows.items():
        assert isinstance(row["live"], bool), (n, row)


def test_valid_requirements_are_live_and_replaced_or_dropped_ones_are_not(tmp_path, monkeypatch):
    _corpus, rows = _rows(tmp_path, monkeypatch)
    assert {n: row["live"] for n, row in rows.items()} == {
        n: live for n, (_status, live) in STATUSES.items()}


def test_a_replacement_nobody_named_is_not_live(tmp_path, monkeypatch):
    _corpus, rows = _rows(tmp_path, monkeypatch)
    # the case a page reading `superseded_by` alone gets wrong
    assert rows[5]["superseded_by"] is None
    assert rows[5]["live"] is False


def test_the_row_sends_the_corpus_own_verdict(tmp_path, monkeypatch):
    corpus, rows = _rows(tmp_path, monkeypatch)
    assert {n: row["live"] for n, row in rows.items()} == {
        r.number: r.is_live for r in corpus.requirements}
