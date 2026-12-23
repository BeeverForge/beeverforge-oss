"""A requirement removed while delivered cards cite it is a corpus finding naming them (#490,
criterion 3).

WHAT HAPPENED. A requirement was removed from the context repository so the product could start
over. Nothing said so: the corpus read the files that were left and found nothing wrong, and the
product role later found a delivered card citing a requirement that "was never written" — and drafted
a text that said both that it supersedes requirement 1 and that it does not replace REQ-0001.

THE REMOVAL ITSELF IS NOT REFUSED: it happens in the context repository, outside the platform, so
there is no act to refuse. It is REPORTED — an `error` finding, `requirement-removed`, naming the
delivered cards and saying how to restore the file or supersede it — and the role reads it with the
corpus's other errors (`_corpus_note`), so she does not reason from the broken map.

Driven on the pure finding (`corpus.removed_requirements`) and through the module over its one board
read, stood in for.
"""

from __future__ import annotations

from beeverforge.product.corpus import Corpus
from tests.the_removed_requirement import NEW, OLD, a_card, a_module, memory, the_new_corpus


def test_a_removed_requirement_with_a_delivered_card_is_a_finding_naming_the_card():
    from beeverforge.product.corpus import removed_requirements

    [finding] = removed_requirements(the_new_corpus(),
                                     {(1, f"requirements/{OLD}"): ["#5", "#6"]})

    assert (finding.level, finding.code, finding.path) == (
        "error", "requirement-removed", f"requirements/{OLD}")
    assert "REQ-0001" in finding.message and "#5, #6" in finding.message, finding.message
    # it says what to do about it: restore the file, or write the one that supersedes it
    assert "Restore" in finding.message and "supersede" in finding.message, finding.message
    # a citation of a file the corpus still holds under that number is no finding
    assert removed_requirements(the_new_corpus(), {(1, f"requirements/{NEW}"): ["#7"]}) == []
    assert removed_requirements(the_new_corpus(), {}) == []


def test_the_role_is_told_the_requirement_its_delivered_cards_cite_was_removed(
        tmp_path, monkeypatch):
    memory(monkeypatch, tmp_path)
    module = a_module(tmp_path, monkeypatch, corpus=the_new_corpus(),
                      cards=[a_card("5", state="closed", state_reason="completed"), a_card("6")])

    note = module._corpus_note()

    # the finding itself, by the file it names and what it says happened to it
    assert f"requirements/{OLD}: REQ-0001 at requirements/{OLD} was removed" in note, note
    assert "#5" in note and "#6" not in note, note
    [finding] = [f for f in module.corpus_findings() if f.code == "requirement-removed"]
    assert finding.level == "error"


def test_a_card_closed_as_not_planned_raises_no_removed_requirement_finding(
        tmp_path, monkeypatch):
    """CLOSED IS NOT DELIVERED (`Ticket.delivered`): a card nobody built cites nothing anybody got,
    and an open one is not delivered yet."""
    memory(monkeypatch, tmp_path)
    module = a_module(tmp_path, monkeypatch, corpus=Corpus(),
                      cards=[a_card("5", state="closed", state_reason="not_planned"),
                             a_card("6")])

    assert module.corpus_findings() == []
    assert module._corpus_note() == ""


def test_the_role_reads_an_empty_board_once_for_the_note_and_its_cards(tmp_path, monkeypatch):
    """`_role()` asks for the board twice — the corpus note and the cards it hands the role — and
    an empty board is still ONE read per module, as a board with cards always was."""
    memory(monkeypatch, tmp_path)
    module = a_module(tmp_path, monkeypatch, corpus=the_new_corpus())
    reads: list[int] = []
    monkeypatch.setattr(module, "_read_board", lambda **_kw: (reads.append(1), ([], None))[1])

    assert module._corpus_note() == ""
    assert module._board_cards() == []
    assert len(reads) == 1


def test_the_panel_shows_the_removed_requirement_finding_to_a_person(tmp_path, monkeypatch):
    """WARNED, NOT ONLY PROMPTED: the requirements list a person reads on the panel carries the
    `requirement-removed` finding beside the corpus's own, naming the delivered card."""
    import asyncio

    from beeverforge.actions import catalog
    from beeverforge.actions.base import PRODUCT, Actor

    memory(monkeypatch, tmp_path)
    module = a_module(tmp_path, monkeypatch, corpus=the_new_corpus(),
                      cards=[a_card("5", state="closed", state_reason="completed")])
    monkeypatch.setattr(catalog, "_product_module",
                        lambda _n, **_k: (module, module.project, None))

    out = asyncio.run(catalog._product_requirements(
        project=module.project.name, by=Actor(id="ana", display="Ana", via="panel", admin=True,
                                              scopes=frozenset({PRODUCT}))))

    [shown] = [f for f in out.data["findings"] if f["path"] == f"requirements/{OLD}"]
    assert shown["level"] == "error" and "#5" in shown["message"], shown


def test_a_board_that_cannot_be_read_costs_the_panel_that_warning_only(tmp_path, monkeypatch,
                                                                         caplog):
    """THE LIST STANDS: when the read behind the removal warning raises, the requirements list
    still answers with the corpus's own findings, and the log says why the warning is missing."""
    import asyncio
    import logging

    from beeverforge.actions import catalog
    from beeverforge.actions.base import PRODUCT, Actor

    memory(monkeypatch, tmp_path)
    module = a_module(tmp_path, monkeypatch, corpus=the_new_corpus(),
                      cards=[a_card("5", state="closed", state_reason="completed")])

    def unreadable():
        raise RuntimeError("the board is down")

    monkeypatch.setattr(module, "corpus_findings", unreadable)
    monkeypatch.setattr(catalog, "_product_module",
                        lambda _n, **_k: (module, module.project, None))

    with caplog.at_level(logging.WARNING, logger=catalog.log.name):
        out = asyncio.run(catalog._product_requirements(
            project=module.project.name, by=Actor(id="ana", display="Ana", via="panel",
                                                  admin=True, scopes=frozenset({PRODUCT}))))

    assert out.ok, out
    assert [f for f in out.data["findings"] if f["path"] == f"requirements/{OLD}"] == []
    assert "the removed requirements of" in caplog.text, caplog.text
