"""The Requirements tab says what each status allows, what was filed, and an honest count (#488).

WHAT WAS SEEN. A requirement's row carried the last breakdown's refusal sentences verbatim,
hundreds of words of "was not opened, so I held …"; a superseded requirement still showed Accept
and Drop; the head read "2 requirements written down, 0 counting as a promise" on the day a person
agreed one of them — the agreement was recorded, then a renumbered draft superseded the agreed
text and the stamp erased that it had been agreed; and nothing on the page said what a status
means or allows.

THE RULE THIS FILE HOLDS:
  1. each action appears only for a status it applies to: Accept and Drop for proposed and
     observed, Break down… and Drop for accepted, none of the three for superseded, dropped or a status
     the page does not know; Ask stays on every row;
  2. the page draws a legend of what each status means and allows, from the same table;
  3. the requirements read sends, per requirement, the cards that cite it and how many fronts
     were not filed — counts, never the breakdown's sentences — and the row draws them as one line;
     each front not filed keeps its whole title and its short cause, and the row shows them in a
     disclosure, so the reason is one click away when the reply that said it is gone;
  4. superseding an accepted requirement keeps that it was agreed, and the head says that
     agreement beside the promise count, as waiting to be confirmed again on the live revision —
     never as a promise: the count and the data both read 0 until somebody accepts the revision.
"""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace

import pytest

from beeverforge.product.corpus import status_words
from tests.test_a_refusal_is_not_an_answer import run

ACME = SimpleNamespace(name="acme", language="pt-BR")
REFUSED = "a frente «Armazenamento» não foi registrada: a revisão recusou o card (sem critério)."
OUT_OF_TIME = "a frente «Exportação» não foi registrada: o tempo da quebra acabou."
#: a front's short cause, as the breakdown's summary says it after "because" (#487)
NO_CRITERION = "falta o critério de aceite"
NO_TIME = "não deu tempo de revisá-la nesta rodada"
NO_REASON = "no short reason was recorded"
HELPERS = ("reqStatusRules", "reqFiledLine", "reqNotFiledWhy")
ACTS = ("acceptRequirement", "dropRequirement", "breakDownRequirement")


# ── 1. the actions follow the status ────────────────────────────────────────────────────────────

def _painted(reqs) -> str:
    return run("nodes['#prodReqs']=node();nodes['#prodCount']=node();paintRequirements();"
               "return nodes['#prodReqs'].innerHTML", "paintRequirements", *HELPERS,
               stubs=f"let _prod={{reqs:{json.dumps(reqs)},reqFindings:[]}};"
                     # the words the page is handed at render time (#1335)
                     f"const VOCAB={{requirement_statuses:{json.dumps(status_words())}}};")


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
    # an accepted requirement can still be dropped: `product_drop` takes the promise back (#1335)
    ("accepted", {"breakDownRequirement", "dropRequirement"}),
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

    left = {66: [{"front": "Armazenamento", "why": NO_CRITERION}, {"front": "", "why": ""}],
            9: [{"front": "Exportação", "why": NO_TIME}]}

    got = filed_for(tickets, stages, left)

    assert got == {
        66: {"cards": [{"ref": "#4", "title": "", "stage": "in_progress", "closed": False},
                       {"ref": "#5", "title": "", "stage": "todo", "closed": False},
                       {"ref": "#6", "title": "", "stage": "done", "closed": True}],
             "not_filed": 2, "left_out": left[66]},
        9: {"cards": [], "not_filed": 1, "left_out": left[9]},
    }


def _corpus_module():
    reqs = [SimpleNamespace(number=n, title=f"req {n}", status="accepted", slug=f"r{n}",
                            asked_by="", date="", path=f"{n}.md", has_decisions=False, affects=(),
                            came_from_the_code=False, evidence="", observed_at="",
                            superseded_by=None, dropped_reason="", is_live=True)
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
        "cards": [{"ref": "#4", "title": "", "stage": "in_progress", "closed": False},
                  {"ref": "#5", "title": "", "stage": "todo", "closed": False}],
        "not_filed": 1, "left_out": [{"front": "", "why": ""}]}, rows[66]
    assert rows[7]["filed"] == {"cards": [], "not_filed": 0, "left_out": []}, rows[7]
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
    assert rows[66]["filed"] == {"cards": None, "not_filed": 0, "left_out": []}, rows[66]
    assert "the board of acme could not be read" in caplog.text


def test_a_board_that_cannot_be_read_is_not_an_empty_one_where_fronts_were_left_out(
        ledger, monkeypatch):
    """The requirement the ledger knows of got `cards: []` while every other row got `None`: its
    row read as a requirement with no card, over a board nobody had read."""
    from beeverforge.product import unfiled
    from beeverforge.product.authoring import WriteResult

    unfiled.record(ACME, 66, [WriteResult(ok=False, detail=REFUSED)], now="2026-10-11T10:00:00Z")

    def _down(_p, **_k):
        raise ConnectionError("the tracker is down")

    out = _read(monkeypatch, _down)

    rows = {r["number"]: r for r in out.data["requirements"]}
    assert rows[66]["filed"]["cards"] is None, rows[66]
    assert rows[66]["filed"]["not_filed"] == 1, rows[66]
    assert "the cards could not be read, 1 not filed" in _painted(out.data["requirements"])


def test_a_board_that_answers_in_a_sentence_is_logged_by_it_with_no_traceback(
        ledger, monkeypatch, caplog):
    """A project that names no tracker is the everyday case of a board that cannot be read: the
    board answers with its own sentence, and that sentence is the log line — every load of the tab
    used to write a traceback of an error raised three lines above it."""
    said = "this deployment does not name a tracker for acme"

    with caplog.at_level(logging.WARNING):
        out = _read(monkeypatch, lambda _p, **_k: ([], said))

    rows = {r["number"]: r for r in out.data["requirements"]}
    assert rows[66]["filed"]["cards"] is None, rows[66]
    told = [r for r in caplog.records if "the board of acme could not be read" in r.getMessage()]
    assert len(told) == 1 and said in told[0].getMessage(), caplog.text
    assert told[0].exc_info is None, "the board's own sentence was logged under a traceback"


# ── 3b. why a front was not filed: its title and short cause, never the sentence ────────────────

def _left_out_fronts():
    from beeverforge.product.authoring import WriteResult

    return [WriteResult(ok=True, ref="#40", front="Cadastro"),
            WriteResult(ok=False, detail=REFUSED, front="Armazenamento", because=NO_CRITERION),
            WriteResult(ok=False, detail=OUT_OF_TIME, front="Exportação", because=NO_TIME)]


def test_a_front_not_filed_keeps_its_title_and_its_short_cause(ledger):
    from beeverforge.product import unfiled

    unfiled.record(ACME, 66, _left_out_fronts(), now="2026-10-11T10:00:00Z")

    assert unfiled.left_out(ACME) == {66: [{"front": "Armazenamento", "why": NO_CRITERION},
                                           {"front": "Exportação", "why": NO_TIME}]}
    # the sentences are kept as they were (#564): the cause rides beside them, not over them
    assert unfiled.open_fronts(ACME) == {66: [REFUSED, OUT_OF_TIME]}


def test_a_front_whose_cause_was_never_kept_is_still_counted(ledger):
    """A loop written before the cause was kept, and a refusal of the whole breakdown, which names
    no front: the row still says how many, and says that no short reason was recorded."""
    from beeverforge.memory.ledger import UNFILED, open_loop
    from beeverforge.product import unfiled
    from beeverforge.product.authoring import WriteResult

    ledger.rows.append(open_loop(UNFILED, "7", owner=unfiled.OWNER, ts="2026-10-11T10:00:00Z",
                                 context={"fronts": json.dumps([REFUSED, OUT_OF_TIME])}))
    unfiled.record(ACME, 66, [WriteResult(ok=False, detail=REFUSED)], now="2026-10-11T10:00:00Z")

    assert unfiled.left_out(ACME) == {7: [{"front": "", "why": ""}, {"front": "", "why": ""}],
                                      66: [{"front": "", "why": ""}]}


def test_the_read_says_why_each_front_was_not_filed_and_never_in_the_sentence(ledger, monkeypatch):
    from beeverforge.product import unfiled

    unfiled.record(ACME, 66, _left_out_fronts(), now="2026-10-11T10:00:00Z")

    out = _read(monkeypatch, lambda _p, **_k: ([], ""))

    filed = {r["number"]: r["filed"] for r in out.data["requirements"]}
    assert filed[66]["left_out"] == [{"front": "Armazenamento", "why": NO_CRITERION},
                                     {"front": "Exportação", "why": NO_TIME}], filed[66]
    assert filed[66]["not_filed"] == len(filed[66]["left_out"]) == 2
    assert filed[7] == {"cards": [], "not_filed": 0, "left_out": []}, filed[7]
    sent = json.dumps(out.data, ensure_ascii=False)
    assert "não foi registrada" not in sent, "the breakdown's sentence reached the read"


def _row_with(left_out, status="accepted"):
    return {"number": 66, "title": "req 66", "status": status,
            "filed": {"cards": [], "not_filed": len(left_out), "left_out": left_out}}


def _disclosure(html: str) -> str:
    assert html.count("<details") == 1, html
    return html[html.index("<details"):html.index("</details>")]


def test_the_row_shows_why_each_front_was_not_filed_in_a_disclosure():
    html = _painted([_row_with([{"front": "Armazenamento", "why": NO_CRITERION},
                                {"front": "", "why": ""}])])

    shown = _disclosure(html)
    assert "<summary>why</summary>" in shown, shown
    assert f"<b>Armazenamento</b> — {NO_CRITERION}" in shown, shown
    assert NO_REASON in shown, shown
    # closed until it is asked for: the row stays one line of counts
    assert "<details open" not in html and " open>" not in shown, shown


def test_a_row_with_no_front_left_out_has_no_disclosure():
    for filed in ({"cards": [], "not_filed": 0, "left_out": []}, {"cards": [], "not_filed": 0},
                  None):
        html = _painted([{"number": 66, "title": "req 66", "status": "accepted", "filed": filed}])
        assert "<details" not in html, (filed, html)


def test_a_cause_reaches_the_row_as_text_never_as_markup():
    html = _painted([_row_with([{"front": "<img src=x onerror=alert(1)>",
                                 "why": "<script>alert(2)</script>"}])])

    assert "<img" not in html and "<script" not in html, html
    assert "&lt;script&gt;alert(2)&lt;/script&gt;" in html, html


def test_the_cause_the_read_sends_is_the_cause_the_row_shows(ledger, monkeypatch):
    """The disclosure's contract crosses from the server to the panel as plain data, like the
    counts: the read's own rows, painted as they are, name the front and its cause."""
    from beeverforge.product import unfiled

    unfiled.record(ACME, 66, _left_out_fronts(), now="2026-10-11T10:00:00Z")

    out = _read(monkeypatch, lambda _p, **_k: ([], ""))
    shown = _disclosure(_painted(out.data["requirements"]))

    assert f"<b>Armazenamento</b> — {NO_CRITERION}" in shown, shown
    assert f"<b>Exportação</b> — {NO_TIME}" in shown, shown
    assert "não foi registrada" not in shown, shown


def test_the_row_shows_filed_counts_not_the_sentences():
    filed = {"cards": [{"ref": "#4", "title": "", "stage": "in_progress", "closed": False},
                       {"ref": "#5", "title": "", "stage": "todo", "closed": False}], "not_filed": 2}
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


def test_a_requirement_with_no_card_says_only_what_was_not_filed():
    """Two fronts left out and nothing on the board read "2 cards: 2 not filed": a count of cards
    over no card. The total is said when there is a card to count."""
    html = _painted([{"number": 66, "title": "req 66", "status": "accepted",
                      "filed": {"cards": [], "not_filed": 2}}])

    assert ">2 not filed — <b>Break down…</b> files what is missing." in html, html
    assert "2 cards" not in html, html

    one = _painted([{"number": 66, "title": "req 66", "status": "accepted",
                     "filed": {"cards": [{"ref": "#4", "title": "", "stage": "todo", "closed": False}],
                               "not_filed": 2}}])
    assert "3 cards: #4 queued, 2 not filed" in one, one


# ── 4. an agreement superseded by a revision is said beside the count, never in it ──────────────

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


#: the head on the day a renumbered draft replaced the agreed text: no promise, and one agreement
#: waiting on its revision — the count and the clause say two different things, both true
HEAD = ("On the product itself: **2** requirements written down, **0** counting as a promise; "
        "**1** agreement waiting to be confirmed again on its revision.")


def test_an_agreement_superseded_by_a_renumbered_draft_is_said_beside_the_count(
        tmp_path, monkeypatch):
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

    assert out.message == HEAD
    # the data agrees with the sentence: the revision is not a promise, and one agreement waits
    assert (out.data["accepted"], out.data["carried"]) == (0, 1), out.data


def test_the_conversation_says_the_carried_agreement_too(tmp_path, monkeypatch):
    """The chat's "como estamos?" is the same head said in the conversation: the same sentence."""
    from beeverforge.product import engine, followup
    from beeverforge.product.corpus import load_corpus

    corpus = load_corpus(_superseded_folder(tmp_path))
    module = SimpleNamespace(
        context=lambda: SimpleNamespace(available=True, reason="", corpus=corpus))
    monkeypatch.setattr(followup, "waiting_line", lambda _name, **_k: "")

    reply = engine._run_intent(SimpleNamespace(name="acme", language="en"), "status", {},
                               module=module, lang="en", user="ana", thread="C1", channel="C1")

    assert reply == HEAD


@pytest.mark.parametrize("language,carried,said", [
    ("en", 1, "**1** counting as a promise; **1** agreement waiting to be confirmed again on its "
              "revision."),
    ("en", 2, "**1** counting as a promise; **2** agreements waiting to be confirmed again on "
              "their revisions."),
    ("pt-BR", 1, "**1** valendo como promessa; **1** acordo esperando ser confirmado de novo na "
                 "sua revisão."),
    ("pt-BR", 2, "**1** valendo como promessa; **2** acordos esperando ser confirmados de novo "
                 "nas suas revisões."),
], ids=["en-one", "en-several", "pt-BR-one", "pt-BR-several"])
def test_a_carried_agreement_is_never_added_to_the_promises(language, carried, said):
    """A revision awaiting its yes is not a promise (ADR-0019): the factory does not defend it, so
    the promise count stays what `promises()` is, in both languages and for one or several."""
    from beeverforge.product.voice import corpus_state

    got = corpus_state(available=True, requirements=4, promises=1, carried=carried,
                       language=language)

    assert got.endswith(said), got


def test_a_corpus_that_carries_no_agreement_reads_as_it_did():
    from beeverforge.product.voice import corpus_state

    assert corpus_state(available=True, requirements=2, promises=1, language="en") == (
        "On the product itself: **2** requirements written down, **1** counting as a promise.")
