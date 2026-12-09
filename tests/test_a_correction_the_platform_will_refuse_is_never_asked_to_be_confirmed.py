"""A correction of a card that carries out a requirement is not staged for a yes (#994).

THE RUN. The role proposed correcting a card, the person confirmed, and the platform answered
"#56 carries out a requirement, so its text is not what changes" and applied nothing: twelve
times on one product, twice for one card. The rule was only checked AFTER the yes.

Now it is checked before the question: for such a card no confirmation is asked, and the same turn
says which requirement the card follows and offers the path that exists (change the requirement,
then realign the card).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.product.authoring import WriteResult
from beeverforge.product.module import ProductModule
from beeverforge.product.role import read_answer
from beeverforge.product.voice import correction_not_applied
from tests.test_closing_correcting_and_aligning_are_acts_the_role_proposes import (
    ADMIN,
    KEY,
    _clean_stage,  # noqa: F401 — the autouse fixture
    _Project,
    _Role,
    _say,
    _staged,
)


class _Board(_Role):
    """The turn's module double, reading the board the way `ProductModule` does."""

    def __init__(self, said, body, state="open"):
        super().__init__(said)
        self.body, self.state, self.asked = body, state, 0

    def answer(self, question, **_):
        """The model proposes the correction once; a bare yes is not a new request."""
        self.asked += 1
        return super().answer(question) if self.asked == 1 else read_answer("Certo.")

    def correction_blocked(self, number):
        return ProductModule.correction_blocked(
            SimpleNamespace(_read_board=lambda: ([SimpleNamespace(
                number=number, body=self.body, state=self.state)], "")), number)


FROM_REQUIREMENT = ("## Source\n\nExecutes **REQ-0007** in `a/docs` — `0007-x.md`.\n\n"
                    "Nothing in this issue may go beyond that requirement. If the work needs.")
FROM_REQUEST = "**Type:** requested task\n\n## What was asked\n\nSomething somebody asked.\n"

CORRECTION = "Corrijo o #56.\n[[CORRIGIR: #56; o novo texto]]"


def test_a_card_that_carries_out_a_requirement_is_not_offered_for_a_yes_and_the_path_is_said():
    role = _Board(CORRECTION, FROM_REQUIREMENT)

    said = _say(role, "corrige o 56 para dizer o novo texto")

    assert _staged() is None, "a confirmation was asked for a correction the platform refuses"
    assert "requisito 7" in said and "alinho" in said, said
    assert "Confirma" not in said and "[[" not in said, said
    assert role.wrote == []


def test_a_card_that_carries_out_nothing_is_still_corrected_on_a_yes():
    role = _Board(CORRECTION, FROM_REQUEST)

    _say(role, "corrige o 56 para dizer o novo texto")
    assert _staged() and _staged()["kind"] == "correct"

    _say(role, "sim")
    assert role.wrote == [("correct_card", "56", {"actor": ADMIN, "text": "o novo texto",
                                                   "title": ""})]


def test_a_second_yes_does_not_apply_the_correction_twice():
    role = _Board(CORRECTION, FROM_REQUEST)
    _say(role, "corrige o 56 para dizer o novo texto")

    _say(role, "sim")
    _say(role, "sim")

    assert len(role.wrote) == 1, role.wrote
    assert pc.find_waiting(KEY, KEY, project=_Project())[1] is None


def test_a_correction_refused_after_the_yes_says_it_was_not_applied():
    role = _Board(CORRECTION, FROM_REQUEST)
    _say(role, "corrige o 56 para dizer o novo texto")
    role.correct_card = lambda number, **kw: WriteResult(
        ok=False, detail="o #56 executa um requisito, então não é o texto dele que muda.")

    said = _say(role, "sim")

    assert "não apliquei" in said.lower() or "nada foi aplicado" in said.lower(), said


def test_a_card_the_role_did_not_open_is_not_offered_for_a_yes_and_the_refusal_is_said():
    role = _Board(CORRECTION, "## Objective\n\nWritten straight on the board.\n")

    said = _say(role, "corrige o 56 para dizer o novo texto")

    assert _staged() is None, "a confirmation was asked for a card the role did not open"
    assert "escrito direto no quadro" in said, said
    assert role.wrote == []


def test_a_closed_card_is_not_offered_for_a_yes_and_the_refusal_is_said():
    role = _Board(CORRECTION, FROM_REQUEST, state="closed")

    said = _say(role, "corrige o 56 para dizer o novo texto")

    assert _staged() is None, "a confirmation was asked for a card that is closed"
    assert "já está fechado" in said, said


def test_a_close_reason_over_the_limit_is_refused_before_anything_is_staged():
    role = _Board("Fecho.\n[[FECHAR: #56; " + "x" * 4001 + "]]", FROM_REQUEST)

    said = _say(role, "fecha o 56")

    assert _staged() is None and "4001" in said and "4000" in said, said


def test_a_correction_text_over_the_limit_is_refused_before_anything_is_staged():
    role = _Board("Corrijo.\n[[CORRIGIR: #56; " + "x" * 4001 + "]]", FROM_REQUEST)

    said = _say(role, "corrige o 56")

    assert _staged() is None and "4001" in said and "4000" in said, said


@pytest.mark.parametrize("length", [2001, 4000])
def test_a_close_reason_up_to_the_limit_is_staged_whole_and_closed_whole(length):
    reason = "x" * length
    role = _Board("Fecho.\n[[FECHAR: #56; " + reason + "]]", FROM_REQUEST)

    _say(role, "fecha o 56")
    assert _staged() and _staged()["reason"] == reason

    _say(role, "sim")
    assert role.wrote[0][0] == "close_card" and role.wrote[0][2]["reason"] == reason, role.wrote


@pytest.mark.parametrize("length", [2001, 4000])
def test_a_correction_text_up_to_the_limit_is_staged_whole_and_applied_whole(length):
    text = "x" * length
    role = _Board("Corrijo.\n[[CORRIGIR: #56; " + text + "]]", FROM_REQUEST)

    _say(role, "corrige o 56")
    assert _staged() and _staged()["text"] == text

    _say(role, "sim")
    assert role.wrote[0][0] == "correct_card" and role.wrote[0][2]["text"] == text, role.wrote


def test_a_refusal_with_no_detail_ends_cleanly_without_a_dangling_colon():
    for language in ("pt-BR", "en"):
        said = correction_not_applied(number="56", why="", language=language)
        assert said == said.rstrip() and not said.endswith(":"), repr(said)
