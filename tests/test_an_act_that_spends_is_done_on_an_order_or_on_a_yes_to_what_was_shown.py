"""An act that spends money is always shown first and done by their plain yes to it; one that takes
something away or decides is done on their order when code reads one, and shown otherwise (#1276,
ADR-0061).

SEEN IN USE. One long message named three cards, asked for their queue authorisation to be prepared
and the confirmation to be shown, and said that two of them should be worked on "whenever eligible".
The role quoted that sentence as the person's words, the tool found them in the message, and three
cards went in the queue. The role then said, truly, that it had been asked to show them first.

The message's very shape, in English and in Portuguese, through the tool and through the whole turn:
the cards are shown, with what would happen to each, and the next yes queues them. The same for a
close and for a requirement withdrawn. The model that once read confirmations is stood in for: it
would say "approve", and these prove that nobody asks it.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from tests.a_product_session import ADMIN, Session, git_bed, session  # noqa: F401
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _cards(session: Session, *titles: str) -> list[str]:
    refs = []
    for title in titles:
        text, refused = session.call(session.desk(turn=f"card {title}"), "write_cards",
                                     cards=[{**CARD, "title": title}], fault=True,
                                     requirement_number=AGREED)
        assert not refused, text
        refs.append(next(str(t.number) for t in _board(session) if t.title == title))
    return refs


def _columns(session: Session) -> dict[str, str]:
    return {str(t.number): t.column for t in _board(session)}


ENGLISH = """Yes. Ask the operators to apply the correction directly, with my explicit approval.
Do not create a duplicate incident. Do not interrupt independent work.
Meanwhile, prepare queue authorisation for the two previously omitted cards:
#{a} - triage completion for an empty assessment plan.
#{b} - per-assessment immutable history.
Preserve their valid dependencies. Allow #{a} and #{b} to provide independent executable work whenever eligible.
Show the queue confirmation for these cards without waiting for the operators' response."""

PORTUGUESE = """Sim. Pede aos operadores para aplicarem a correção diretamente, com a minha aprovação.
Não abras um incidente duplicado.
Entretanto, prepara a autorização de fila para os dois cartões que ficaram de fora:
#{a} - triagem de um plano vazio.
#{b} - histórico imutável por avaliação.
Mantém as dependências que valem. Deixa o #{a} e o #{b} avançarem como trabalho independente sempre que puderem.
Mostra-me a confirmação da fila destes cartões sem esperar pela resposta dos operadores."""

















# ── a close, and a requirement withdrawn ────────────────────────────────────────────────────────





def _a_requirement(session: Session) -> int:
    from beeverforge.product.role import ProductAnswer, RequirementDraft

    made = session.desk().module(fresh=True).propose(
        ProductAnswer(ok=True, draft=RequirementDraft(title="Monthly pack", why="by hand today",
                                                      must_be_true=["it holds"])),
        actor=ADMIN, asked_by=ADMIN, date="2026-12-18", source="test", on_own_behalf=True)
    assert made.ok, made.detail
    return int(made.number)




# ── through the whole turn ──────────────────────────────────────────────────────────────────────



