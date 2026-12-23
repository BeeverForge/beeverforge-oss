"""A document a person gave is read to its end: by the draft of the requirement, by the breakdown
that writes its cards, and by the record the product keeps of it (#1270).

THE DEFECT. The breakdown was handed the first 12,000 characters of each document, with no mark of
the cut, and 24,000 of all of them: the third of three was shown as "(no text could be read)", of a
text that was. The draft was handed none, and a document's summary and decisions were made from its
first 60,000 characters and kept to the fiftieth.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from beeverforge.contracts.document import Decision
from beeverforge.observability import limits
from beeverforge.product import attachments, confirm, from_chat, voice
from beeverforge.product.documents import given as reader
from beeverforge.product.documents import ingest as pass_
from beeverforge.product.documents.reading import READ_CHARS, ModelReader, Reading
from beeverforge.product.from_chat import FiledDocument
from tests import documents_bed as bed
from tests.test_card_maintenance import _project
from tests.test_the_tech_lead_writes_a_requirements_cards import (
    REQUIREMENT,
    _front,
    _Harness,
    _issues,
    _module,
)


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("BEEVERFORGE_PRODUCT_DOCUMENTS_MAX", raising=False)


def _text(length: int, fact: str) -> str:
    """`length` characters of lines, with `fact` as the last one."""
    line = "Uma linha do documento que não decide nada.\n"
    return (line * (length // len(line) + 1))[:length - len(fact) - 1] + "\n" + fact


_PROJECT = _project().name
FACTS = {"rendas.md": "A renda mínima é de 1.317 por mês.",
         "prazos.md": "O prazo de resposta é de 11 dias úteis.",
         "limites.md": "O limite por cliente é de 48.200.",
         "contrato.md": "A cláusula 92 proíbe a cobrança antecipada."}
SIZES = {"rendas.md": 12_000, "prazos.md": 12_000, "limites.md": 12_000, "contrato.md": 40_000}


def _documents() -> list[FiledDocument]:
    return [FiledDocument(name=name, path=f"from-chat/{name}", text=_text(SIZES[name], fact))
            for name, fact in FACTS.items()]


class _Reads(_Harness):
    """A model that answers a part with the lines of it that hold a figure, and the rest with
    `answer`."""

    failing: tuple[int, ...] = ()

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        if phase != "product_documents":
            return super().ask(sandbox=sandbox, workspace=workspace, prompt=prompt, phase=phase)
        self.parts = [*getattr(self, "parts", []), prompt]
        part = prompt.rpartition("## Part ")[2]
        if int(part.split()[0]) in self.failing:
            return SimpleNamespace(ok=False, summary="down", raw_output="", pause_reason=None)
        found = [line for line in part.splitlines()[2:] if any(c.isdigit() for c in line)]
        return SimpleNamespace(ok=True, raw_output="", summary=json.dumps({"passages": found}))


def _broken_down(tmp_path, monkeypatch, documents, **kw):
    techlead = _Reads("tl", _issues(_front("Aplicar a regra R1")))
    for name, value in kw.items():
        setattr(techlead, name, value)
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"), techlead=techlead)
    results = mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None,
                              documents=documents)
    return results, techlead


# ── the breakdown and the draft ─────────────────────────────────────────────────────────────────

def test_the_breakdown_is_handed_every_document_whole(tmp_path, monkeypatch):
    results, techlead = _broken_down(tmp_path, monkeypatch, _documents())

    for name, fact in FACTS.items():
        assert fact in techlead.prompts[0], name
    assert "text could not be read" not in techlead.prompts[0]
    assert results[0].ok and results[0].left_out == ""
    assert not hasattr(techlead, "parts"), "documents that fit together were read one by one"
    assert limits.counted(_PROJECT) == {}


def test_documents_that_fill_the_room_of_one_call_are_still_handed_whole():
    one = [FiledDocument(name="a.md", path="", text="x" * reader.CALL_CHARS)]
    half = [FiledDocument(name=f"{n}.md", path="", text=str(n) * 120_000) for n in range(2)]

    for handed in (one, half):
        found = reader.given(handed, ask=lambda p: 1 / 0, about="cards")
        assert all(d.text in found.section for d in handed) and not found.left_out


def test_a_file_filed_at_the_first_yes_is_handed_whole(tmp_path, monkeypatch):
    long = _text(40_000, FACTS["contrato.md"])
    found = SimpleNamespace(name="contrato.md", type="markdown", id="x")

    assert from_chat.text_of(None, found, long.encode()) == (long, "")
    monkeypatch.setattr(attachments, "read", lambda *a: SimpleNamespace(readable=True, text=long))
    assert from_chat.text_of(None, SimpleNamespace(name="c.pdf", type="pdf", id="x"), b"%") == (
        long, "")


def test_documents_one_call_cannot_hold_are_read_in_parts_to_their_end(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_DOCUMENTS_MAX", "20000")
    results, techlead = _broken_down(tmp_path, monkeypatch, _documents())

    prompt = techlead.prompts[0]
    for name, fact in FACTS.items():
        assert fact in prompt, name
    # the shortest is whole, the other two of its length take one part each and the long one takes
    # the fewest that hold it
    assert len(techlead.parts) == 1 + 1 + 3
    assert "read in 3 parts" in prompt and "read in 1 part:" in prompt
    assert "Uma linha do documento" in prompt, "the one that fits is whole"
    assert results[0].left_out == "" and limits.counted(_PROJECT) == {}
    asked = techlead.parts[-1]
    assert REQUIREMENT.title in asked and REQUIREMENT.body in asked, "what the cards are about"


def test_the_parts_of_a_document_leave_the_turn_time_for_the_work_itself(tmp_path, monkeypatch):
    from beeverforge.product import stop

    monkeypatch.setenv("BEEVERFORGE_PRODUCT_DOCUMENTS_MAX", "20000")
    for left, parts in ((6 * 60, 0), (60 * 60, 3)):
        turn = stop.TurnStop()
        turn.ends_within(left)
        with stop.holding(turn):
            results, techlead = _broken_down(tmp_path, monkeypatch, _documents()[3:],
                                             parts=[])
        assert len(techlead.parts) == parts
        assert ("40.000 de 40.000" in results[0].left_out) is (parts == 0)


def test_a_passage_the_document_does_not_hold_is_not_handed_on():
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return {"passages": ["a regra R1 usa a renda", "a regra R9 foi inventada"]}

    doc = FiledDocument(name="regras.md", path="", text="x " * 10 + "a regra R1\nusa a renda")
    found = reader.given([doc, FiledDocument(name="b.md", path="", text="y" * 239_990)], ask=ask,
                         about="cards")

    assert "a regra R9" not in found.section and "a regra R1\nusa a renda" in found.section
    assert len(asked) == 2, "what was not there is asked for once more, and no third time"


def test_what_no_call_could_read_is_named_to_the_writer_and_to_the_person(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_DOCUMENTS_MAX", "20000")
    results, techlead = _broken_down(tmp_path, monkeypatch, _documents(), failing=(3,))

    assert FACTS["contrato.md"] not in techlead.prompts[0]
    [missing] = [p for p in reader.parts(_documents()[3].text, 20_000)][2:]
    figure = f"{len(missing):,}".replace(",", ".")
    assert f"{len(missing)} of 40000 characters were left out" in techlead.prompts[0]
    assert results[0].left_out == voice.documents_left_out(
        [reader.LeftOut(name="contrato.md", of=40_000, left_out=len(missing))], language="pt-BR")
    assert f"De “contrato.md” ficaram de fora {figure} de 40.000 caracteres" in results[0].left_out
    assert limits.counted(_PROJECT)["product.documents"] == 1


def test_a_document_past_the_parts_one_piece_of_work_reads_says_by_how_much(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_DOCUMENTS_MAX", "1000")
    calls = []
    doc = FiledDocument(name="livro.md", path="", text="z" * 10_000)
    found = reader.given([doc], ask=lambda p: calls.append(p) or {"passages": []}, about="cards")

    assert len(calls) == reader.PARTS_AT_MOST
    assert found.left_out == [reader.LeftOut(name="livro.md", of=10_000, left_out=2_000)]
    assert "nothing in what was read of it is about this work" in found.section


def test_the_passages_past_the_room_are_counted_as_left_out(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_DOCUMENTS_MAX", "1000")
    text = "\n".join(["a" * 600, "b" * 600])
    found = reader.given([FiledDocument(name="t.md", path="", text=text)], about="cards",
                         ask=lambda p: {"passages": p.rpartition("»\n\n")[2].split()})

    assert "a" * 600 in found.section and "b" * 600 not in found.section
    assert found.left_out == [reader.LeftOut(name="t.md", of=1201, left_out=600)]


def test_a_document_that_really_cannot_be_read_says_why_and_the_person_is_told(tmp_path,
                                                                               monkeypatch):
    doc = FiledDocument(name="scan.pdf", path="from-chat/scan.pdf",
                        unread="its pages are images and no reader here opens them")
    results, techlead = _broken_down(tmp_path, monkeypatch, [doc])

    assert "its text could not be read: its pages are images" in techlead.prompts[0]
    assert "Não consegui ler o texto de “scan.pdf”" in results[0].left_out


def test_no_character_is_lost_between_two_parts():
    text = "um dois três\n\n" * 400 + "x" * 3_000 + " fim"
    found = reader.parts(text, 1_000)

    assert "".join(found) == text and max(map(len, found)) <= 1_000
    assert found[0].endswith("\n\n"), "cut inside a paragraph that fits"
    assert reader.parts("", 10) == [] and reader.parts("abc", 3) == ["abc"]


def test_the_draft_is_written_from_the_documents_of_the_conversation(tmp_path, monkeypatch):
    texts = {"found/attached-1.md": _text(12_000, FACTS["rendas.md"]),
             "found/attached-3.md": _text(40_000, FACTS["contrato.md"])}
    listed = [{"name": "rendas.md", "file": "found/attached-1.md", "said": "read as markdown"},
              {"name": "ecra.png", "file": "found/attached-2.png", "said": "an image"},
              {"name": "contrato.md", "file": "found/attached-3.md", "said": "read", "earlier": True,
               "left_out": 5_000},
              {"name": "scan.pdf", "file": "", "said": "could not be read: no text in it"},
              {"name": "antigo.pdf", "file": "", "said": "could not be read", "earlier": True}]
    draft = json.dumps({"title": "Regras de renda", "why": "o contrato as pede",
                        "must_be_true": ["a renda mínima é de 1.317"]})
    product = _Reads("po", draft)
    mod, _tracker = _module(tmp_path, monkeypatch, product=product)
    from beeverforge.product import module as module_

    def read(module):
        module._attached_listed = listed
        return texts, []

    monkeypatch.setattr(module_, "_the_attachments", read)
    answer = mod.draft("escreve o requisito do que está nos documentos")

    assert answer.ok, answer.error
    for name in ("rendas.md", "contrato.md"):
        assert FACTS[name] in product.prompts[0], name
    assert "ecra.png" not in product.prompts[0], "an image has no text to hand"
    assert answer.documents_left_out == [
        reader.LeftOut(name="contrato.md", of=45_000, left_out=5_000),
        reader.LeftOut(name="scan.pdf")]


def test_the_person_reads_it_with_the_proposal_and_with_the_question(monkeypatch):
    from beeverforge.product import engine, staging
    from beeverforge.product.role import ProductAnswer, RequirementDraft
    from tests.test_the_conversation_is_pinned import _project

    left = [reader.LeftOut(name="contrato.md", of=40_000, left_out=1_000)]

    def offered(**kw):
        staging._reset_for_tests()
        drafted = RequirementDraft(title="Regras", why="w", must_be_true=["a"], **kw)
        module = SimpleNamespace(draft=lambda request, asked_by="": ProductAnswer(
            ok=True, draft=drafted, documents_left_out=left))
        return str(getattr(said := engine.offer_draft(
            _project(), request="r", user="U1", thread="T", module=module), "text", said))

    for said in (offered(), offered(ask_first=["Qual é o prazo?"])):
        assert said.count("ficaram de fora 1.000 de 40.000 caracteres") == 1


# ── a breakdown asked for later ─────────────────────────────────────────────────────────────────

def test_a_breakdown_asked_for_after_the_first_yes_reads_the_documents_the_requirement_names(
        tmp_path, monkeypatch):
    folder = tmp_path / "from-chat"
    folder.mkdir()
    (folder / "2026-12-09-contrato.md").write_text(_text(40_000, FACTS["contrato.md"]))
    (folder / "2026-12-09-outro.md").write_text("nada a ver")
    named = REQUIREMENT.model_copy(update={"body": "Como está em contrato.md."}) if hasattr(
        REQUIREMENT, "model_copy") else REQUIREMENT
    techlead = _Reads("tl", _issues(_front("Aplicar a regra R1")))
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"), techlead=techlead)

    mod.file_issues(named, actor="<@U1>", tracker=tracker, board=None)

    assert FACTS["contrato.md"] in techlead.prompts[0]
    assert "from-chat/2026-12-09-contrato.md" in techlead.prompts[0]
    assert "nada a ver" not in techlead.prompts[0]


def test_documents_that_cannot_be_looked_for_cost_the_breakdown_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(from_chat, "kept_for", lambda *a: 1 / 0)
    results, _techlead = _broken_down(tmp_path, monkeypatch, None)

    assert [r.ok for r in results] == [True]


def test_every_door_that_tells_a_breakdown_says_what_was_left_out(tmp_path, monkeypatch):
    from beeverforge.runtime.temporal.activities import _breakdown_row

    results, _techlead = _broken_down(tmp_path, monkeypatch, [FiledDocument("s.pdf", "", unread="x")])
    project = SimpleNamespace(name="books", language="pt-BR")
    module = SimpleNamespace(_board_words=lambda: {})
    told = confirm.breakdown_told(project, 6, results, asked_for=True, module=module)
    panel = confirm.breakdown_outcome([_breakdown_row(r) for r in results], number=6,
                                      project=project)

    for said in (told, panel):
        assert said.count("Não consegui ler o texto de “s.pdf”") == 1
    assert "ficaram" not in confirm._with_the_documents("x", [])


def test_the_first_yes_is_told_what_its_breakdown_left_out():
    from beeverforge.product.authoring import WriteResult

    module = SimpleNamespace(open_cards_for=lambda number, **_kw: [
        WriteResult(ok=True, ref="#31", left_out="De “c.md” ficaram de fora 9 de 10 caracteres.")],
        _board_words=lambda: {})
    said, cards = confirm._the_official_cards(module, 6, "U1", _project(), "pt-BR", "Escrito.")

    assert cards == ["#31"] and said.startswith("Escrito.")
    assert said.endswith("De “c.md” ficaram de fora 9 de 10 caracteres.")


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
