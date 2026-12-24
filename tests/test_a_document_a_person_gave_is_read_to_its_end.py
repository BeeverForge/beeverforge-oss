"""A document a person gave is read to its end: by the draft of the requirement, by the breakdown
that writes its cards, and by the record the product keeps of it (#1270).

THE DEFECT. The breakdown was handed the first 12,000 characters of each document, with no mark of
the cut, and 24,000 of all of them: the third of three was shown as "(no text could be read)", of a
text that was. The draft was handed none, and a document's summary and decisions were made from its
first 60,000 characters and kept to the fiftieth.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts.document import Decision
from beeverforge.product import attachments, from_chat
from beeverforge.product.documents import given as reader
from beeverforge.product.documents import ingest as pass_
from beeverforge.product.documents.reading import READ_CHARS, ModelReader, Reading
from tests import documents_bed as bed


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("BEEVERFORGE_PRODUCT_DOCUMENTS_MAX", raising=False)


def _text(length: int, fact: str) -> str:
    """`length` characters of lines, with `fact` as the last one."""
    line = "Uma linha do documento que não decide nada.\n"
    return (line * (length // len(line) + 1))[:length - len(fact) - 1] + "\n" + fact


FACTS = {"rendas.md": "A renda mínima é de 1.317 por mês.",
         "prazos.md": "O prazo de resposta é de 11 dias úteis.",
         "limites.md": "O limite por cliente é de 48.200.",
         "contrato.md": "A cláusula 92 proíbe a cobrança antecipada."}
# ── the breakdown and the draft ─────────────────────────────────────────────────────────────────

def test_a_file_filed_at_the_first_yes_is_handed_whole(tmp_path, monkeypatch):
    long = _text(40_000, FACTS["contrato.md"])
    found = SimpleNamespace(name="contrato.md", type="markdown", id="x")

    assert from_chat.text_of(None, found, long.encode()) == (long, "")
    monkeypatch.setattr(attachments, "read", lambda *a: SimpleNamespace(readable=True, text=long))
    assert from_chat.text_of(None, SimpleNamespace(name="c.pdf", type="pdf", id="x"), b"%") == (
        long, "")


def test_no_character_is_lost_between_two_parts():
    text = "um dois três\n\n" * 400 + "x" * 3_000 + " fim"
    found = reader.parts(text, 1_000)

    assert "".join(found) == text and max(map(len, found)) <= 1_000
    assert found[0].endswith("\n\n"), "cut inside a paragraph that fits"
    assert reader.parts("", 10) == [] and reader.parts("abc", 3) == ["abc"]


# ── a breakdown asked for later ─────────────────────────────────────────────────────────────────

def test_a_file_longer_than_what_is_kept_of_one_says_by_how_much(tmp_path, monkeypatch):
    monkeypatch.setattr(attachments, "_root", lambda key: tmp_path / "sent")
    monkeypatch.setattr(attachments, "MAX_TEXT", 100)
    kept = attachments.store("project:shop", conversation="C", name="a.md", data=b"x" * 140)
    _texts, _images, listed = attachments.for_the_turn(
        SimpleNamespace(name="shop", product=None), [kept], conversation="C")

    assert listed[0]["left_out"] == 40


def test_a_passage_is_asked_for_in_the_documents_own_language():
    from beeverforge.adapters.agent.roles import needs_language_directive

    assert not needs_language_directive("product_documents")


# ── the record the product keeps of it ──────────────────────────────────────────────────────────

class _PartReader:
    """A reader that answers each part with the decisions written in it."""

    def __init__(self, *, failing=()) -> None:
        self.asked, self.failing = [], list(failing)

    def read(self, record, *, part=(1, 1)):
        self.asked.append((part, record.text))
        if part in self.failing:
            self.failing.remove(part)
            return Reading(error="down")
        found = [Decision(text=line) for line in record.text.splitlines()
                 if line.startswith("Decidido")]
        return Reading(summary=f"parte {part[0]}", decisions=found, by="stub/reader")


def _long_record(lines: int = 60, parts: int = 3):
    from beeverforge.contracts.document import DocumentRecord

    filler = "texto que não decide nada\n" * (READ_CHARS * (parts - 1) // 26)
    decided = "".join(f"Decidido {n}.\n" for n in range(lines)) + "Decidido  no COMEÇO.\n"
    return DocumentRecord(product=bed.KEY, path="livro.md", digest="0" * 64, readable=True,
                          type="markdown", text=f"Decidido no começo.\n{filler}{decided}")


def test_a_long_documents_summary_and_every_decision_come_from_all_of_it():
    reader_ = _PartReader()
    record = pass_._read_with_model(_long_record(), reader_)

    texts = [text for part, text in reader_.asked if part[0]]
    assert "".join(texts) == _long_record().text and max(map(len, texts)) <= READ_CHARS
    assert [d.text for d in record.decisions] == [
        "Decidido no começo.", *(f"Decidido {n}." for n in range(60))]
    last, told = reader_.asked[-1]
    assert last == (0, len(texts)) and told == "\n\n".join(
        f"Part {n}: parte {n}" for n in range(1, len(texts) + 1))
    assert record.summary == "parte 0" and record.derived.decisions
    assert record.text == _long_record().text and record.derived.attempts == 1


def test_a_pass_whose_time_is_over_keeps_the_parts_it_read_and_the_next_goes_on(tmp_path):
    from tests.test_the_documents_are_read import _record

    tree = tmp_path / "docs"
    tree.mkdir()
    (tree / "livro.md").write_text(_long_record().text)
    project = SimpleNamespace(name="shop", product=None)
    reader_, now = _PartReader(failing=[(2, 3)]), iter(range(0, 1000, 10))

    def one_pass():
        return pass_.ingest(project, root=tree, reader=reader_, budget_seconds=15,
                            clock=lambda: next(now), announce=lambda *a, **k: True)

    one_pass()
    key = "project:shop"
    held = _record(key, "livro.md")
    assert held.derived.parts == ["parte 1"] and not held.derived.decisions
    assert pass_.Store(key).index()["paths"]["livro.md"]["reading"] == "pending"

    for _ in range(6):
        one_pass()
    done = _record(key, "livro.md")
    assert done.derived.summary and len(done.decisions) == 61 and done.derived.error == ""
    assert [part for part, _text in reader_.asked] == [(1, 3), (2, 3), (2, 3), (3, 3), (0, 3)], (
        "a part that was read is not read again, and one that failed is")


def test_the_model_is_told_which_part_it_reads():
    seen = []

    class Harness:
        name, model = "stub_harness", "m1"

        def ask(self, *, sandbox, workspace, prompt, phase):
            seen.append(prompt)
            return SimpleNamespace(ok=True, summary='{"summary": "s", "decisions": []}',
                                   raw_output="")

    record = _long_record(parts=1)
    for part in ((1, 1), (2, 3), (0, 3)):
        ModelReader(harness=Harness()).read(record, part=part)

    assert "part" not in seen[0].partition("\n")[0]
    assert "part 2 of 3" in seen[1] and "read in 3 parts" in seen[2]
