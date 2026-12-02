"""The Requirements tab says what each status allows, what was filed, and an honest count (#488).

WHAT WAS SEEN. A requirement's row carried the last breakdown's refusal sentences verbatim,
hundreds of words of "was not opened, so I held …"; a superseded requirement still showed Accept
and Drop; the head read "2 requirements written down, 0 counting as a promise" on the day a person
agreed one of them — the agreement was recorded, then a renumbered draft superseded the agreed
text and the stamp erased that it had been agreed; and nothing on the page said what a status
means or allows.

THE RULE THIS FILE HOLDS:
  1. each action appears only for a status it applies to: Accept and Drop for proposed and
     observed, Break down… for accepted, none of the three for superseded, dropped or a status
     the page does not know; Ask stays on every row;
  2. the page draws a legend of what each status means and allows, from the same table;
  3. the requirements read sends, per requirement, the cards that cite it and how many fronts
     were not filed — counts, never the breakdown's sentences — and the row draws them as one line;
  4. superseding an accepted requirement keeps that it was agreed, and the head counts that
     agreement as carried by the live revision awaiting its yes — never as a promise of its own.
"""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace

import pytest

from tests.test_a_refusal_is_not_an_answer import run

ACME = SimpleNamespace(name="acme", language="pt-BR")
REFUSED = "a frente «Armazenamento» não foi registrada: a revisão recusou o card (sem critério)."
HELPERS = ("reqStatusRules", "reqFiledLine")
ACTS = ("acceptRequirement", "dropRequirement", "breakDownRequirement")


# ── 1. the actions follow the status ────────────────────────────────────────────────────────────

def _painted(reqs) -> str:
    return run("nodes['#prodReqs']=node();nodes['#prodCount']=node();paintRequirements();"
               "return nodes['#prodReqs'].innerHTML", "paintRequirements", *HELPERS,
               stubs=f"let _prod={{reqs:{json.dumps(reqs)},reqFindings:[]}};")


def _acts(status: str) -> set[str]:
    html = _painted([{"number": 66, "title": "req 66", "status": status}])
    assert 'data-act="pvAbout"' in html, html
    return {a for a in ACTS if f'data-act="{a}"' in html}


def test_a_superseded_requirement_shows_no_accept_or_drop():
    assert _acts("superseded") == set()


def test_an_unknown_status_shows_only_ask():
    assert _acts("archived") == set()


@pytest.mark.parametrize("status,acts", [
    ("proposed", {"acceptRequirement", "dropRequirement"}),
    ("observed", {"acceptRequirement", "dropRequirement"}),
    ("accepted", {"breakDownRequirement"}),
    ("dropped", set()),
])
def test_each_status_shows_only_the_actions_it_allows(status, acts):
    assert _acts(status) == acts


# ── 2. the legend ───────────────────────────────────────────────────────────────────────────────

def test_the_page_says_what_each_status_means_and_allows():
    html = _painted([{"number": 66, "title": "req 66", "status": "proposed"}])

    assert 'class="pv-legend"' in html, html
    legend = html[html.index('class="pv-legend"'):]
    for word in ("proposed", "observed", "accepted", "superseded", "dropped"):
        assert f"<b>{word}</b>" in legend, (word, legend)
    for allows in ("Accept or Drop", "Break down", "nothing"):
        assert allows in legend, (allows, legend)


# ── 3. what was filed, as counts ────────────────────────────────────────────────────────────────

def _ticket(number, column, body, state="open"):
    from beeverforge.product.triage import Ticket

    return Ticket(number=number, column=column, body=body, state=state)


CITES_66 = "## Objective\n\nstore it\n\n## Source\n\nREQ-0066\n"


def test_cards_are_grouped_by_the_requirement_they_cite():
    from beeverforge.product.filed import filed_for

    tickets = [_ticket("4", "Doing", CITES_66), _ticket("5", "Todo", CITES_66),
               _ticket("6", "Done", CITES_66, state="closed"),
               _ticket("7", "Todo", "## Objective\n\nnothing cited\n")]
    stages = {"Doing": "in_progress", "Todo": "todo", "Done": "done"}

    got = filed_for(tickets, stages, {66: 2, 9: 1})

    assert got == {
        66: {"cards": [{"ref": "#4", "stage": "in_progress", "closed": False},
                       {"ref": "#5", "stage": "todo", "closed": False},
                       {"ref": "#6", "stage": "done", "closed": True}], "not_filed": 2},
        9: {"cards": [], "not_filed": 1},
    }


def _corpus_module():
    reqs = [SimpleNamespace(number=n, title=f"req {n}", status="accepted", slug=f"r{n}",
                            asked_by="", date="", path=f"{n}.md", has_decisions=False, affects=(),
                            came_from_the_code=False, evidence="", observed_at="")
            for n in (7, 66)]
    corpus = SimpleNamespace(requirements=reqs, summary=lambda: "2 requirements",
                             promises=lambda: reqs, observed=lambda: [], findings=[])
    return SimpleNamespace(context=lambda: SimpleNamespace(available=True, corpus=corpus))


@pytest.fixture
def ledger(monkeypatch) -> SimpleNamespace:
    from beeverforge.memory import store as loop_store

    book = SimpleNamespace(rows=[])
    monkeypatch.setattr(loop_store, "read", lambda project, **_k: list(book.rows))
    monkeypatch.setattr(loop_store, "write",
                        lambda project, loops, **_k: book.rows.extend(loops) or len(loops))
    return book


def _read(monkeypatch, read_board):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import PRODUCT, Actor
    from beeverforge.product import board

    monkeypatch.setattr(catalog, "_product_module",
                        lambda _n, **_k: (_corpus_module(), ACME, None))
    monkeypatch.setattr(board, "read_board", read_board)
    monkeypatch.setattr(board, "stages_for",
                        lambda _p, _t, **_k: {"Doing": "in_progress", "Todo": "todo"})
    return asyncio.run(catalog._product_requirements(
        project="acme", by=Actor(id="ana", display="Ana", via="panel", admin=True,
                                 scopes=frozenset({PRODUCT}))))


def test_the_requirements_read_carries_filed_counts_and_no_report_text(ledger, monkeypatch):
    from beeverforge.product import unfiled
    from beeverforge.product.authoring import WriteResult

    unfiled.record(ACME, 66, [WriteResult(ok=False, detail=REFUSED)], now="2026-10-11T10:00:00Z")
    tickets = [_ticket("4", "Doing", CITES_66), _ticket("5", "Todo", CITES_66)]

    out = _read(monkeypatch, lambda _p, **_k: (tickets, ""))

    rows = {r["number"]: r for r in out.data["requirements"]}
    assert rows[66]["filed"] == {
        "cards": [{"ref": "#4", "stage": "in_progress", "closed": False},
                  {"ref": "#5", "stage": "todo", "closed": False}], "not_filed": 1}, rows[66]
    assert rows[7]["filed"] == {"cards": [], "not_filed": 0}, rows[7]
    assert not any("unfiled" in r for r in rows.values()), rows
    assert "Armazenamento" not in json.dumps(out.data, ensure_ascii=False)


def test_what_the_read_sends_is_what_the_row_draws(ledger, monkeypatch):
    """The `filed` contract crosses from the server to the panel as plain data: the read's own
    rows, painted as they are, give the counts line — so neither side can change its shape alone."""
    from beeverforge.product import unfiled
    from beeverforge.product.authoring import WriteResult

    unfiled.record(ACME, 66, [WriteResult(ok=False, detail=REFUSED)], now="2026-10-11T10:00:00Z")
    tickets = [_ticket("4", "Doing", CITES_66), _ticket("5", "Todo", CITES_66)]

    out = _read(monkeypatch, lambda _p, **_k: (tickets, ""))
    html = _painted(out.data["requirements"])

    assert "3 cards: #4 in progress, #5 queued, 1 not filed" in html, html
    assert "Armazenamento" not in html, html


def test_a_board_that_cannot_be_read_costs_the_cards_column_only(ledger, monkeypatch, caplog):
    def _down(_p, **_k):
        raise ConnectionError("the tracker is down")

    with caplog.at_level(logging.WARNING):
        out = _read(monkeypatch, _down)

    rows = {r["number"]: r for r in out.data["requirements"]}
    assert sorted(rows) == [7, 66]
    assert rows[66]["filed"] == {"cards": None, "not_filed": 0}, rows[66]
    assert "the board of acme could not be read" in caplog.text


def test_the_row_shows_filed_counts_not_the_sentences():
    filed = {"cards": [{"ref": "#4", "stage": "in_progress", "closed": False},
                       {"ref": "#5", "stage": "todo", "closed": False}], "not_filed": 2}
    html = _painted([{"number": 66, "title": "req 66", "status": "accepted", "filed": filed,
                      "unfiled": [REFUSED]}])

    assert "4 cards: #4 in progress, #5 queued, 2 not filed" in html, html
    assert "Armazenamento" not in html, html
    assert "files what is missing" in html, html

    empty = _painted([{"number": 66, "title": "req 66", "status": "accepted",
                       "filed": {"cards": [], "not_filed": 0}}])
    assert "card" not in empty.replace("breakDownRequirement", ""), empty

    unread = _painted([{"number": 66, "title": "req 66", "status": "accepted",
                        "filed": {"cards": None, "not_filed": 1}}])
    assert "the cards could not be read" in unread and "1 not filed" in unread, unread


# ── 4. an agreement superseded by a revision still counts ───────────────────────────────────────

ACCEPTED_0001 = ("# REQ-0001 — Pacote\n\n- **Status:** accepted\n- **Asked by:** Ana\n"
                 "- **Date:** 2026-12-01\n")
DRAFT_0002 = ("# REQ-0002 — Pacote revisto\n\n- **Status:** proposed\n- **Asked by:** Ana\n"
              "- **Date:** 2026-12-01\n- **Supersedes:** REQ-0001\n")


def _superseded_folder(tmp_path):
    from beeverforge.product.authoring import _mark_superseded

    folder = tmp_path / "requirements"
    folder.mkdir()
    (folder / "0001-pacote.md").write_text(ACCEPTED_0001, encoding="utf-8")
    (folder / "0002-pacote-revisto.md").write_text(DRAFT_0002, encoding="utf-8")
    assert _mark_superseded(tmp_path, "requirements", [1], by=2)[1] == []
    return folder


def test_superseding_an_accepted_requirement_keeps_that_it_was_agreed(tmp_path):
    from beeverforge.product.corpus import load_corpus

    corpus = load_corpus(_superseded_folder(tmp_path))

    old = corpus.by_number(1)
    assert (old.status, old.superseded_by) == ("superseded", 2)
    assert old.was_accepted is True
    assert corpus.by_number(2).was_accepted is False
    assert not corpus.errors, corpus.errors


def _req(n, status, *, by=None, was=False):
    from beeverforge.product.corpus import Requirement

    return Requirement(number=n, slug=f"r{n}", path=f"{n:04d}-r{n}.md", status=status,
                       superseded_by=by, was_accepted=was)


def test_a_carried_agreement_ends_at_the_live_draft():
    from beeverforge.product.corpus import Corpus

    chain = Corpus(requirements=[_req(1, "superseded", by=2, was=True),
                                 _req(2, "superseded", by=3), _req(3, "proposed")])
    assert [r.number for r in chain.carried_agreements()] == [3]
    assert [r.number for r in chain.promises()] == []

    cycle = Corpus(requirements=[_req(1, "superseded", by=2, was=True),
                                 _req(2, "superseded", by=1)])
    assert cycle.carried_agreements() == []

    for end in ("accepted", "dropped"):
        ended = Corpus(requirements=[_req(1, "superseded", by=2, was=True), _req(2, end)])
        assert ended.carried_agreements() == [], end

    twice = Corpus(requirements=[_req(1, "superseded", by=3, was=True),
                                 _req(2, "superseded", by=3, was=True), _req(3, "proposed")])
    assert [r.number for r in twice.carried_agreements()] == [3]


def test_an_agreement_superseded_by_a_renumbered_draft_still_counts(tmp_path, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import PRODUCT, Actor
    from beeverforge.product import refresh
    from beeverforge.product.corpus import load_corpus

    corpus = load_corpus(_superseded_folder(tmp_path))
    module = SimpleNamespace(status_line=lambda: "ready", available=True,
                             context=lambda: SimpleNamespace(available=True, corpus=corpus))
    project = SimpleNamespace(name="acme", language="en")
    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_k: (module, project, None))
    monkeypatch.setattr(refresh, "state", lambda _p, **_k: {})

    out = asyncio.run(catalog._product_status(
        project="acme", by=Actor(id="ana", display="Ana", via="panel", admin=True,
                                 scopes=frozenset({PRODUCT}))))

    assert "**0** counting as a promise" not in out.message, out.message
    assert "**1** counting as a promise" in out.message, out.message
    assert "awaiting" in out.message, out.message
    assert out.data["accepted"] == 0


def test_the_conversation_counts_the_carried_agreement_too(tmp_path, monkeypatch):
    """The chat's "como estamos?" is the same head said in the conversation: the same count."""
    from beeverforge.product import engine, followup
    from beeverforge.product.corpus import load_corpus

    corpus = load_corpus(_superseded_folder(tmp_path))
    module = SimpleNamespace(
        context=lambda: SimpleNamespace(available=True, reason="", corpus=corpus))
    monkeypatch.setattr(followup, "waiting_line", lambda _name, **_k: "")

    reply = engine._run_intent(SimpleNamespace(name="acme", language="en"), "status", {},
                               module=module, lang="en", user="ana", thread="C1", channel="C1")

    assert "**0** counting as a promise" not in reply, reply
    assert "**1** counting as a promise" in reply and "awaiting" in reply, reply
