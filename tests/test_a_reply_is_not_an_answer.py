"""#687 — a decision closed because the person wrote again is REPLIED; ANSWERED needs an answer written.

`close_decisions_answered` closes a decision loop on the person's next message, whatever it says —
that stays, it is what stops the reminder. The defect was the SHOWING: the register wrote
`ANSWERED (answered)` for a change of subject, under a header that said an answered one says how it
ended, and every later conversation read the question as settled and never asked it again.

  - a reply that answers nothing renders as replied, with no decision recorded, never ANSWERED;
  - a person with no product rights closes the reminder the same way;
  - ANSWERED appears only once an answer is written (a requirement's decision row, an accepted
    requirement, a fact), and the line names where;
  - a later conversation reads a replied question as one that may be asked again;
  - a row already closed as `answered` reads as replied, and nothing in the ledger is rewritten.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.memory.store as loop_store
from beeverforge.memory.ledger import CLOSED, DECISION, close_by_observation, fold, open_loop
from beeverforge.product import asked, followup, speaker
from beeverforge.product.facts import render_decisions
from beeverforge.product.module import ProductModule
from beeverforge.product.role import ProductRole

ANA, BIA = "U0ANA", "U0BIA"
ROOM = "C0PROD"
QUESTION = "fechar os 11 cards do backlog de exportação?"
TS = "2026-09-01T10:00:00+00:00"


@pytest.fixture()
def ledger(monkeypatch) -> list:
    rows: list = []
    monkeypatch.setattr(loop_store, "read", lambda project, **_k: list(rows))
    monkeypatch.setattr(loop_store, "write", lambda project, loops: rows.extend(loops))
    return rows


def _module() -> SimpleNamespace:
    return SimpleNamespace(project=SimpleNamespace(name="acme"))


def _ask(module, person: str = ANA) -> None:
    ProductModule.record_decisions(module, [QUESTION], channel=ROOM, conversation=ROOM,
                                   person=person)


def _reply(module, person: str = ANA) -> int:
    return ProductModule.close_decisions_answered(module, channel=ROOM, conversation=ROOM,
                                                  person=person)


def _written(module, place: str, text: str, person: str = ANA) -> int:
    return ProductModule.close_decisions_written(module, place=place, text=text,
                                                 channel=ROOM, person=person)


def _line(text: str) -> str:
    return next(x for x in text.splitlines() if x.startswith("- "))


def test_a_reply_that_answers_nothing_renders_as_replied_never_answered(ledger):
    module = _module()
    _ask(module)
    assert _reply(module) == 1                       # "I do not know" still stops the reminder

    line = _line(render_decisions(ledger))

    assert "REPLIED" in line and "no decision recorded" in line
    assert "ANSWERED" not in line


def test_a_reply_from_a_person_with_no_product_rights_closes_it_the_same_way(ledger):
    module = _module()
    _ask(module, person="U0CLIENT")                  # asked of somebody who may not decide
    _reply(module, person="U0CLIENT")

    [loop] = [x for x in fold(ledger) if x.kind == DECISION]
    assert loop.state == CLOSED and not loop.waiting
    line = _line(render_decisions(ledger))
    assert "REPLIED" in line and "ANSWERED" not in line


def test_answered_appears_only_when_an_answer_is_written_and_names_where(ledger):
    module = _module()
    _ask(module)
    _reply(module)

    assert _written(module, "the decision register of REQ-0007", QUESTION + " sim, fechar") == 1

    line = _line(render_decisions(ledger))
    assert "ANSWERED" in line and "REPLIED" not in line
    assert "the decision register of REQ-0007" in line


def test_a_written_answer_to_something_else_answers_nothing(ledger):
    module = _module()
    _ask(module)
    _reply(module)

    assert _written(module, "the fact `prazo`", "o prazo do contrato é de trinta dias") == 0
    assert "ANSWERED" not in _line(render_decisions(ledger))


def test_a_replied_question_may_be_asked_again_in_a_later_conversation(ledger):
    module = _module()
    _ask(module)
    _reply(module)

    text = render_decisions(ledger)
    assert "may be asked again" in text

    # and the "possibly already asked" section does not present it as settled
    [match] = asked.already_asked("fechar cards backlog exportação", loops=fold(ledger))
    assert match.kind == "decision" and "replied" in match.where


def test_a_row_already_closed_as_answered_reads_as_replied_and_nothing_is_rewritten():
    old = open_loop(DECISION, "fechar-cards", owner=followup.OWNER, ts=TS, about=ROOM,
                    context={"asked": QUESTION})
    rows = [old, *close_by_observation([old], {(DECISION, "fechar-cards", ROOM): "answered"})]
    before = list(rows)

    line = _line(render_decisions(rows))

    assert "REPLIED" in line and "ANSWERED" not in line
    assert rows == before, "the ledger is append-only: reading never rewrites"
    assert [x.outcome for x in rows] == ["", "answered"]


def test_the_header_says_what_each_state_means():
    text = render_decisions([open_loop(DECISION, "x", owner=followup.OWNER, ts=TS)])
    for word in ("OPEN", "REPLIED", "ANSWERED"):
        assert word in text


def test_the_role_is_told_a_replied_decision_is_not_a_settled_one():
    section = " ".join(ProductRole._facts_section(
        SimpleNamespace(mounted={"facts": "facts"}), board_in_prompt=True))

    assert "REPLIED" in section and "ANSWERED" in section
    assert "open, answered" not in section


def test_the_sealed_person_is_not_named_by_the_new_rows(ledger):
    module = _module()
    _ask(module)
    _reply(module)
    _written(module, "the fact `x`", QUESTION)
    assert ANA not in render_decisions(ledger) and speaker.sealed(ANA) not in render_decisions(
        ledger)


class _Writes:
    """A module whose writes succeed and whose ledger verb is the real one."""

    def __init__(self) -> None:
        self.project = SimpleNamespace(name="acme")

    def record_decision(self, number, **_):
        return SimpleNamespace(ok=True, existed=False)

    def note_fact(self, **_):
        return SimpleNamespace(ok=True, existed=False)

    def accept(self, number, **_):
        return SimpleNamespace(ok=True, existed=False)

    def context(self):
        """A corpus double with the real `by_number` shape (`corpus.Corpus.by_number`)."""
        title = QUESTION
        return SimpleNamespace(corpus=SimpleNamespace(
            by_number=lambda n: SimpleNamespace(title=title) if n == 12 else None))

    def close_decisions_written(self, **kw):
        return ProductModule.close_decisions_written(self, **kw)


def test_confirming_a_decision_row_answers_the_question_and_names_the_requirement(ledger):
    from beeverforge.product.confirm import _confirm_decision

    module = _Writes()
    _ask(module)
    _reply(module)

    _confirm_decision(module.project, {"number": 7, "decision": QUESTION, "channel": ROOM},
                      module=module, user=ANA, lang="en")

    assert "the decision register of REQ-0007" in _line(render_decisions(ledger))


def test_confirming_a_fact_answers_the_question_and_names_the_fact(ledger):
    from beeverforge.product.confirm import _confirm_fact

    module = _Writes()
    _ask(module)
    _reply(module)

    _confirm_fact(module.project, {"term": "fechamento", "body": QUESTION, "channel": ROOM},
                  module=module, user=ANA, lang="en")

    assert "the fact `fechamento`" in _line(render_decisions(ledger))


def test_a_written_answer_answers_only_what_was_asked_of_the_one_who_wrote_it(ledger):
    module = _module()
    _ask(module, person=ANA)
    _reply(module, person=ANA)

    assert _written(module, "the fact `x`", QUESTION, person=BIA) == 0
    assert "ANSWERED" not in _line(render_decisions(ledger))


def test_accepting_a_requirement_answers_the_question_and_names_the_requirement(ledger):
    """The review of #813: the accepted-requirement path, driven with a corpus double whose
    `by_number` is the real API's shape."""
    from beeverforge.product.confirm import _confirm_accept

    module = _Writes()
    _ask(module)
    _reply(module)

    _confirm_accept(module.project, {"number": 12, "channel": ROOM}, module=module, user=ANA,
                    lang="en")

    assert "the accepted requirement REQ-0012" in _line(render_decisions(ledger))


def test_the_corpus_reads_a_requirement_by_its_number():
    """`_requirement_title` asks `corpus.by_number`; the real corpus has it."""
    from beeverforge.product.corpus import Corpus

    assert callable(getattr(Corpus, "by_number", None))


@pytest.mark.parametrize("entry", [{"number": "7", "decision": QUESTION, "channel": ROOM},
                                   {"number": "not a number", "decision": QUESTION}])
def test_a_malformed_entry_never_costs_the_person_the_write_it_records(ledger, entry):
    """The review of #813: the place is built inside the guard, so a number that is a string, or
    one that is not a number at all, is bookkeeping that fails quietly after the write — never an
    error for a write that succeeded."""
    from beeverforge.product.confirm import _confirm_decision

    module = _Writes()
    said = _confirm_decision(module.project, entry, module=module, user=ANA, lang="en")

    assert said

