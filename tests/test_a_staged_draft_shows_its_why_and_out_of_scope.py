"""#825 — a staged draft shows its why and its out-of-scope, and each criterion reads as one entry.

THE DEFECT. `staging._proposal_summary` is what a person reads before approving a staged
requirement draft, and `proposal_token` hashes it. It read the draft's title and criteria but
neither its `why` nor its `out_of_scope`, so a person approved a requirement without reading why
it exists or what it leaves out, and two drafts that differed only there shared one token. A
criterion holding a newline spread over several lines of the numbered list, so its second half
read as an entry of its own. And `beeverforge product pending` printed a row's criteria at column
0, as if they belonged to no row.

Every test drives the real `_proposal_summary`, `proposal_token`, `remember` and the CLI.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.product import staging
from beeverforge.product.role import ProductAnswer, RequirementDraft
from tests.test_confirmation_by_click import KEY
from tests.the_sink_door import SINK_DOOR

PROJECT = SimpleNamespace(name="books", language="pt-BR")
ROOM = "books"

WHY = "o financeiro fecha o mês sem abrir a planilha"
OUT = ["exportar para PDF", "enviar por e-mail"]
CRITERIA = ["o total do dia aparece", "cada venda tem sua linha", "o relatório abre em 2s"]
LABELS = {"pt-BR": ("por quê", "fora do escopo", "critérios"),
          "en": ("why", "out of scope", "criteria")}
INDENT = " " * 13


def _draft(*, why=WHY, out_of_scope=None, criteria=None):
    """A requirement draft as `engine` stages it."""
    draft = RequirementDraft(title="Relatório de vendas", why=why,
                             must_be_true=list(CRITERIA if criteria is None else criteria),
                             out_of_scope=list(OUT if out_of_scope is None else out_of_scope))
    answer = ProductAnswer(ok=True, text="Vou registrar.", is_request=True, draft=draft)
    return {"kind": "draft", "number": 7, "answer": answer}


def _block(summary: str, label: str) -> list[str]:
    """The lines under `label:` up to the next `word:` label line or the end."""
    lines = summary.splitlines()
    start = lines.index(f"{label}:") + 1
    block = []
    for line in lines[start:]:
        if not re.match(r"^\d+\. ", line):
            break
        block.append(line)
    return block


@pytest.fixture(autouse=True)
def durable_store(monkeypatch):
    """The store `remember` mirrors into and every reader reads, in memory (as in #305's tests)."""
    from tests.test_the_panel_is_a_channel import _Sink

    store = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: store)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: store.of_kind(project, kind,
                                                                             limit))
    staging._reset_for_tests()
    pc._PENDING.clear()
    yield store
    staging._reset_for_tests()
    pc._PENDING.clear()


@pytest.fixture
def resolvable_product(monkeypatch):
    """The project the product rows resolve, so the reader under test is reached at all."""
    from beeverforge.actions import catalog

    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_kw: (object(), PROJECT, None))


# ═══ the summary shows why the requirement exists and what it leaves out ════════════════════════

def test_the_summary_shows_the_why_and_the_out_of_scope():
    for language, (why, out, _criteria) in LABELS.items():
        said = staging._proposal_summary(_draft(), language=language)
        lines = said.splitlines()
        assert f"{why}: {WHY}" in lines, f"no {why!r} line in the {language} summary:\n{said}"
        assert f"{out}:" in lines, f"no {out!r} block in the {language} summary:\n{said}"
        assert _block(said, out) == [f"{n}. {item}" for n, item in enumerate(OUT, start=1)], said


def test_two_drafts_differing_only_in_why_never_share_a_token():
    one = _draft()
    other = _draft(why="o financeiro confere o caixa do dia")
    assert staging.proposal_token(KEY, one) != staging.proposal_token(KEY, other)


def test_two_drafts_differing_only_in_the_last_out_of_scope_item_never_share_a_token():
    one = _draft()
    other = _draft(out_of_scope=[OUT[0], "enviar por WhatsApp"])
    assert staging.proposal_token(KEY, one) != staging.proposal_token(KEY, other)


# ═══ a criterion holding a newline is still one numbered entry ══════════════════════════════════

def test_a_criterion_with_a_newline_is_one_numbered_entry():
    criteria = ["o total aparece no topo", "o total aparece\n3. no rodapé", "cada venda tem linha"]
    said = staging._proposal_summary(_draft(criteria=criteria,
                                            out_of_scope=["exportar\r\npara PDF"]))
    lines = said.splitlines()
    start = lines.index("critérios:") + 1
    block = lines[start:start + 4]

    entries = [line for line in block if re.match(r"^\d+\. ", line)]
    assert [int(line.split(".")[0]) for line in entries] == [1, 2, 3], said
    assert block[1] == "2. o total aparece 3. no rodapé", said
    assert "no rodapé" not in lines, said
    assert _block(said, "fora do escopo") == ["1. exportar para PDF"], said


# ═══ product pending keeps a row's lines under the row ══════════════════════════════════════════

def test_the_product_pending_verb_indents_each_rows_criteria_under_it(resolvable_product):
    from typer.testing import CliRunner

    from beeverforge.cli import app as cli

    key = staging.key_for(ROOM, "ana")
    entry = _draft()
    staging.remember(key, entry, lang="pt-BR", project=PROJECT, person="ana")
    result = CliRunner().invoke(cli, ["product", "pending", "books"])

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    header = next(i for i, line in enumerate(lines) if line.startswith("  draft"))
    token = lines.index(f"{INDENT}{staging.proposal_token(key, entry)}", header)
    under = lines[header + 1:token]
    assert under, result.output
    flush = [line for line in under if not line.startswith(INDENT)]
    assert not flush, f"lines at column 0 under the row:\n{result.output}"
    for n, criterion in enumerate(CRITERIA, start=1):
        assert f"{INDENT}{n}. {criterion}" in under, result.output
