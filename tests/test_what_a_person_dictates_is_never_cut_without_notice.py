"""What a person dictates to be recorded is recorded whole, or refused before it is asked (PBI 76544).

THE RUN. A decision of 450 characters was shown back ending in the middle of a word ("...both
disabled and enabled behaviour, includi") and recorded that way: the engine cut it at 400 with
no word, and the person had to guess the limit and send it again shorter.

Now a text up to `DICTATED_LIMIT` is shown and recorded whole, and a longer one is refused, in one
sentence that states the limit and the length, before any confirmation is asked.
"""

from __future__ import annotations

import pytest

import beeverforge.product.channel as pc
from beeverforge.product.authoring import add_decision_row, render_requirement
from beeverforge.product.corpus import _decision_rows
from beeverforge.product.role import RequirementDraft, read_answer
from tests.test_a_decision_is_written_down import _clean_stage  # noqa: F401 — the autouse fixture
from tests.test_a_decision_is_written_down import _Module, _Project
from tests.the_chat_turn import chat_turn

#: The bound the platform names (`engine.DICTATED_LIMIT`); written out so the test reads the promise.
DICTATED_LIMIT = 4000

TEMPLATE = render_requirement(
    RequirementDraft(title="Portal do cliente", why="porque sim", must_be_true=["abre"]),
    number=6, asked_by="<@UADM>", date="2026-07-01")


def _sentence(length: int) -> str:
    """Words, not a run of one letter, so a cut in the middle of a word would show."""
    words, text = iter(f"palavra{n:04d}" for n in range(10_000)), ""
    while len(text) < length:
        text += next(words) + " "
    return text[:length].rstrip().ljust(length, "x")


def _say(module, text="registra isso", project=None):
    return chat_turn(project or _Project(), text=text, user="UADM", thread="C1", channel="C1",
                     module=module)


@pytest.mark.parametrize("length", [300, 400, 401, 2000, DICTATED_LIMIT])
def test_a_decision_up_to_the_limit_is_shown_whole_and_recorded_whole(length):
    decision = _sentence(length)
    module = _Module(said=f"Vou registrar.\n[[REGISTRO: REQ-0006; {decision}]]")

    asked = _say(module)
    assert decision in asked, "the confirmation does not show the whole decision"
    assert module.recorded is None

    _say(module, "sim")
    assert module.recorded[1] == decision

    updated, _ = add_decision_row(TEMPLATE, day="2026-07-31", decision=module.recorded[1],
                                  who="<@UADM>")
    assert decision in _decision_rows(updated)[0], "the register row does not hold the whole text"


def test_a_decision_over_the_limit_is_refused_before_any_confirmation_with_the_limit_and_length():
    decision = _sentence(DICTATED_LIMIT + 1)
    module = _Module(said=f"Vou registrar.\n[[REGISTRO: REQ-0006; {decision}]]")

    said = _say(module)

    assert pc.pending_for("C1") is None, "a confirmation was asked for a text that cannot be recorded"
    assert "4.000" in said or "4000" in said or "4,000" in said, said
    assert str(DICTATED_LIMIT + 1) in said, said
    assert decision not in said


def test_the_refusal_is_said_in_english_in_an_english_project():
    decision = _sentence(DICTATED_LIMIT + 5)
    project = _Project()
    project.language = "en"
    module = _Module(said=f"Recording it.\n[[REGISTRO: REQ-0006; {decision}]]")

    said = _say(module, project=project)

    assert pc.pending_for("C1") is None
    assert "too long" in said and str(DICTATED_LIMIT + 5) in said, said


def test_a_drop_reason_up_to_the_limit_is_shown_whole_and_over_it_is_refused():
    reason = _sentence(2000)
    module = _Module(said=f"Descartando.\n[[DESCARTE: REQ-0006; {reason}]]")
    asked = _say(module, "descarta o 6")
    assert reason in asked, "the drop confirmation cut the reason"
    assert pc.pending_for("C1")["reason"] == reason

    too_long = _sentence(DICTATED_LIMIT + 1)
    other = _Module(said=f"Descartando.\n[[DESCARTE: REQ-0006; {too_long}]]")
    from beeverforge.product import staging

    staging._PENDING.clear()
    said = _say(other, "descarta o 6")
    assert pc.pending_for("C1") is None, "a drop was asked to be confirmed with a reason too long"
    assert str(DICTATED_LIMIT + 1) in said, said


def test_a_decision_with_pipes_and_line_breaks_keeps_the_register_a_valid_table():
    decision = ("regime de caixa | não competência\nsegunda linha | terceira\r\n"
                + _sentence(1500))

    updated, outcome = add_decision_row(TEMPLATE, day="2026-07-31", decision=decision,
                                        who="<@UADM>")

    assert outcome == "written"
    rows = _decision_rows(updated)
    assert len(rows) == 1, rows
    import re

    cells = re.split(r"(?<!\\)\|", rows[0].strip().strip("|"))
    assert len(cells) == 3, f"the row grew a column: {rows[0]}"
    assert "\n" not in rows[0]
    assert _sentence(1500) in cells[1], "the long text was cut"
