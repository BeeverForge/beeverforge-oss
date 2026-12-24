"""A card is checked before it is filed (#383, #392).

THE DEFECT, AS IT HAPPENED. A card landed with the sentence that asked for it as its whole body and
its title cut at 80 characters; triage then flagged it as having nothing that says when it is done.

The FLOOR refuses the gesture as a body, an over-long title, a card with no done criterion, a
quote nobody said, and anything the pickup gate would refuse; the pens that write a card or a
defect refuse an over-long title themselves.
"""

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.product import cards
from beeverforge.product.authoring import filed_by_the_product_role, ticket_body
from beeverforge.product.cards import TITLE_LIMIT, CardDraft, floor
from beeverforge.product.module import _WHAT_WAS_ASKED, _section_re

#: THE FIXTURES BELOW ARE A PORTUGUESE CONVERSATION (#429).
PT = "pt-BR"

GESTURE = "pode criar um card novo e siga para a correção"

CONVERSATION = (
    "## Conversa até aqui (mais antigo primeiro)\n"
    "- pessoa: em telas menores a página inicial não é responsiva, corta a dica e às vezes o "
    "botão Criar some\n"
    "- você: na altura de ~646 px a caixa de texto empurra a dica e o botão Criar para fora da "
    "área visível, sem rolagem. O cartão #41 registrou só a dica; o botão é informação nova.")

GOOD = {
    "title": "Página inicial: botão Criar e dica fora da vista em telas baixas",
    "objective": "O botão Criar e a dica continuam alcançáveis em telas de pouca altura.",
    "description": "Com a janela a cerca de 646 px de altura, a caixa de texto da página inicial "
                   "empurra a dica e o botão Criar para fora da área visível, e a página não "
                   "rola. O cartão #41 registrou apenas a dica.",
    "done_when": ["Com 646 px de altura, o botão Criar e a dica ficam visíveis ou alcançáveis "
                  "por rolagem"],
    "out_of_scope": [],
    "related": [{"ref": "#41", "why": "mesma tela; registrou só a dica e foi fechado"}],
    "source_quote": "às vezes o botão Criar some",
    "questions": [],
}


# ── the shipped files ──────────────────────────────────────────────────────────────────────────

# ── the floor ──────────────────────────────────────────────────────────────────────────────────

def _laid_out(draft: CardDraft) -> str:
    """A card's body, under the two headings the gate and a correction read."""
    done = "\n".join(f"- {line}" for line in draft.done_when)
    return (f"## Objetivo\n\n{draft.objective}\n\n## O que foi pedido\n\n{draft.description}"
            + (f"\n\n## Critérios de aceite\n\n{done}" if done else ""))


def _floor(raw: dict, request: str = GESTURE) -> list[str]:
    draft = CardDraft(**raw)
    return floor(draft, _laid_out(draft), request=request, conversation=CONVERSATION)


def test_a_good_card_clears_the_floor():
    assert _floor(GOOD) == []


def test_the_gesture_as_the_body_is_refused():
    problems = _floor({**GOOD, "description": GESTURE})

    assert any("request to open the card" in p for p in problems)


def test_a_card_with_no_description_is_told_so_rather_than_called_a_gesture():
    problems = _floor({**GOOD, "description": ""})

    assert any("no description of the work" in p for p in problems)
    assert not any("request to open the card" in p for p in problems)


def test_a_title_over_the_bound_is_refused_and_never_cut():
    problems = _floor({**GOOD, "title": "x" * (TITLE_LIMIT + 1)})

    assert any(f"limit is {TITLE_LIMIT}" in p for p in problems)


def test_a_card_that_never_says_when_it_is_done_is_refused_by_the_floor_and_the_gate():
    problems = _floor({**GOOD, "done_when": []})

    assert any("nothing says when" in p for p in problems)
    assert any("pickup gate would refuse" in p for p in problems)


def test_a_quote_nobody_said_is_refused():
    problems = _floor({**GOOD, "source_quote": "o sistema inteiro caiu"})

    assert any("not in the conversation" in p for p in problems)


# ── the verdict ────────────────────────────────────────────────────────────────────────────────

# ── the loop ───────────────────────────────────────────────────────────────────────────────────


# ── the product's own files ────────────────────────────────────────────────────────────────────

# ── the pen: what is written ───────────────────────────────────────────────────────────────────

def test_the_body_written_is_the_card_under_the_codes_own_lines():
    card = _laid_out(CardDraft(**GOOD))

    body = ticket_body(language=PT, described=GESTURE, reported_by="<@U1>", source="#produto", card=card)

    assert filed_by_the_product_role(body) == "request", "correct_card must still know it"
    assert body.index("**Pedido por:**") < body.index("## Objetivo")
    # the section a correction rewrites, found as a correction finds it — under its pt-BR name here
    assert len(_section_re(_WHAT_WAS_ASKED["request"]).findall(body)) == 1
    assert GESTURE not in body


def test_an_over_long_title_is_refused_by_the_pen_and_nothing_is_opened(tmp_path):
    from tests.test_the_product_owner_opens_a_card_as_described import _module, _Tracker

    tracker = _Tracker()
    result = _module(tmp_path, tracker).file_ticket(
        title="y" * (TITLE_LIMIT + 5), described="d", reported_by="<@U1>", tracker=tracker,
        board=None)

    assert not result.ok and tracker.created == []
    assert str(TITLE_LIMIT) in result.detail


# ── the module: the loop wired to the role and to the reviewer axis ────────────────────────────


# ── the defect path runs the same loop (#392) ──────────────────────────────────────────────────


def test_the_defect_body_is_the_card_under_the_codes_own_lines_and_promise():
    from beeverforge.product.authoring import defect_body

    card = _laid_out(CardDraft(**GOOD)).replace("## O que foi pedido",
                                                          "## O que está acontecendo")
    body = defect_body(language=PT, restated="x", reported_by="<@U1>", severity="", source="#produto",
                       requirement=None, requirement_path="", docs_repo="a/docs", card=card)

    assert filed_by_the_product_role(body) == "defect", "correct_card must still know it"
    assert len(_section_re(_WHAT_WAS_ASKED["defect"]).findall(body)) == 1
    # THE CODE'S CLOSING SECTION, whichever name it has: "A promessa violada" before #399, "Sem
    # requisito escrito" for a defect that cites none after it — the card sits above it either way
    closing = next(h for h in ("## A promessa violada", "## Sem requisito escrito") if h in body)
    assert body.index("## Objetivo") < body.index(closing)


def test_an_over_long_defect_title_is_refused_by_the_pen(tmp_path):
    from tests.test_the_product_owner_opens_a_card_as_described import _module, _Tracker

    tracker = _Tracker()
    result = _module(tmp_path, tracker).file_defect(
        restated="r", reported_by="<@U1>", violates=None, tracker=tracker, board=None,
        card="## O que está acontecendo\n\nd", title="z" * (TITLE_LIMIT + 1))

    assert not result.ok and tracker.created == []


# ── the cards a requirement is broken into pass the same check (#392) ──────────────────────────

ISSUE = {"title": "Exportar o relatório mensal em CSV", "objective": "O relatório mensal pode "
         "ser baixado em CSV com os totais do mês.", "acceptance_criteria": [
             "Baixar o relatório de setembro entrega um CSV com uma linha por lançamento"],
         "proves_with": ["test"],
         "out_of_scope": [], "target_repo": "", "cites": 7, "already_on_board": None}
SOURCE = "REQ-0007 — Relatório em CSV\n\nO cliente precisa baixar o relatório mensal em CSV."


# ── readiness is part of the floor of a requirement's card (S1) ───────────────────────────────

def test_a_str_room_reaches_the_box_as_a_path_so_the_judge_can_stage_its_prompt(monkeypatch):
    """Review of #390: the judge's room is a `TemporaryDirectory()` str, and the box divides its
    root (`stage_input`). On 0.4.1 a str root killed every judging turn (#380). The room is handed
    as a Path whatever the box does, so the card judge cannot reintroduce it at any merge order."""
    from beeverforge.adapters.sandbox import registry as sandbox_registry

    seen = []
    monkeypatch.setattr(sandbox_registry, "judging_worktree",
                        lambda project, root: seen.append(root) or SimpleNamespace())
    harness = SimpleNamespace(name="h", ask=lambda **kw: SimpleNamespace(ok=False))
    cards.in_a_room(SimpleNamespace(name="p"), harness, "product_card_judge")("prompt")

    from pathlib import Path

    assert seen and isinstance(seen[0], Path)
