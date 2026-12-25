"""What a person says is searched for in its record, and the search keeps none of it (ADR-0070,
delivery 3): the index holds no line, the record of searches no words, no file of its own the text.

The store is a real sqlite file, the index the real one, the model that embeds stood in for."""

from __future__ import annotations

import logging
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from beeverforge.memory import recall, said_before, sealed, transcript
from beeverforge.paths import project_memory_dir
from beeverforge.product import case
from beeverforge.product.index import retrieval
from beeverforge.product.index.items import DISTILLATE, TURN, Item
from beeverforge.product.index.search import Query
from beeverforge.product.index.store import Index
from beeverforge.product.index.sync import sync
from beeverforge.product.key import product_key
from tests.index_bed import ConceptEmbedder
from tests.test_what_a_person_says_rests_sealed import ANA, PHRASE, _on_disk, _said, books  # noqa: F401

WORD = "pumpernickel"


def _search_everything(project) -> None:
    """Every road that reads what was said, as a turn and the scheduled pass take them."""
    said_before.look(project, ANA, PHRASE)
    recall.recall(project.name, PHRASE, index_dir=project_memory_dir(project), own=ANA,
                  partition=transcript.partition(project))
    sync(Index(product_key(project)), said=retrieval.said_of(project), embedder=ConceptEmbedder())
    retrieval.run(project, Query(text=PHRASE, own=ANA), by=retrieval.ENGINE, conversation=ANA)
    case.note_turn(project, ANA, "ana", PHRASE, SimpleNamespace(text=f"is it {PHRASE}?"))


def _lines_held(project) -> int:
    with Index(product_key(project)).open() as con:
        return con.execute("SELECT count(*) FROM items WHERE kind = ?", (TURN,)).fetchone()[0]


def test_no_file_of_the_search_holds_what_was_said(books, tmp_path):  # noqa: F811
    case._reset_for_tests()
    _said(books, ANA, PHRASE)

    _search_everything(books)

    assert retrieval.recorded(product_key(books))[-1]["conversation"]
    assert _on_disk(tmp_path, WORD) == []
    assert _lines_held(books) == 0


def test_a_line_is_still_found_inside_its_conversation(books):  # noqa: F811
    _said(books, ANA, PHRASE)

    found = said_before.look(books, ANA, "when does the merger close")

    assert [line.said.text for line in found.lines] == [PHRASE]
    assert "not searched by meaning" in found.note


def test_a_record_that_cannot_be_read_fails_the_scheduled_readings_by_name(books, monkeypatch):  # noqa: F811
    """Neither the distil nor the memory step takes it for a product nobody spoke in."""
    from beeverforge.product import distil, remember
    from beeverforge.product.module import ProductModule
    from beeverforge.runtime.temporal import activities

    held = recall.MemoryIndex(project=books.name)
    held.stale = "the stores could not be read just now"
    monkeypatch.setattr(recall, "refresh", lambda *a, **k: held)
    with pytest.raises(OSError, match="could not be read: the stores"):
        retrieval.said_of(books)

    assert "could not be read" in said_before.look(books, ANA, "the merger").note

    def never(*_a, **_k):
        raise AssertionError("a step went on with no lines")

    monkeypatch.setattr(distil, "distil", never)
    monkeypatch.setattr(remember, "run", never)
    monkeypatch.setattr(activities, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda _name: books))
    monkeypatch.setattr(ProductModule, "context",
                        lambda self, **_k: SimpleNamespace(available=True, docs_path="/docs"))
    said = []
    monkeypatch.setattr(activities.activity.logger, "warning",
                        lambda text, *a, **_k: said.append(str(sys.exc_info()[1])))
    tick = SimpleNamespace(project=books.name)

    assert activities._do_distil_conversations(tick) == "failed"
    assert activities._remember_conversations(books) == "memory: failed"
    assert activities._do_remember_more(tick) == {"said": "memory: failed", "more": False}
    assert len(said) == 3 and all("could not be read: the stores" in one for one in said)


def test_an_index_built_before_loses_its_lines_at_its_next_sync(books, tmp_path, monkeypatch,  # noqa: F811
                                                               caplog):
    key = product_key(books)
    _said(books, ANA, PHRASE)
    index = Index(key)
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    recall.refresh(books.name, project_memory_dir(books), partition=transcript.partition(books))
    sync(index, said=retrieval.said_of(books), embedder=ConceptEmbedder())
    with index.open() as con, con:
        index.replace_group(con, "distil:one", "1", [Item(
            id="distil:one#0", grp="distil:one", product=key, kind=DISTILLATE,
            source="a distilled conversation", text="they agreed on the rhubarb contract")])
    assert _lines_held(books) == 1
    assert [n for n in _on_disk(tmp_path / "logs", WORD) if n.startswith("memory")]
    monkeypatch.delenv(sealed.SWITCH_ENV)

    with caplog.at_level(logging.WARNING):
        done = sync(index)

    assert done.lines_removed == 1 and _lines_held(books) == 0
    assert "BEEVERFORGE_PRODUCT_INDEX_LINES_REMOVED" in caplog.text
    assert [n for n in _on_disk(tmp_path / "logs", WORD) if n.startswith("memory")] == []
    found = retrieval.run(books, Query(text="rhubarb"), by=retrieval.ENGINE, conversation=ANA)
    assert [hit.kind for hit in found.hits] == [DISTILLATE]


def test_a_reader_in_the_way_leaves_the_scrub_to_the_next_sync(books, monkeypatch, caplog):  # noqa: F811
    """The lines leave the index at once. Their bytes leave its file and its log when no other
    connection is reading: the index remembers that it owes that, and a later sync does it."""
    key = product_key(books)
    _said(books, ANA, PHRASE)
    index = Index(key)
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    recall.refresh(books.name, project_memory_dir(books), partition=transcript.partition(books))
    sync(index, said=retrieval.said_of(books), embedder=ConceptEmbedder())
    assert _lines_held(books) == 1
    monkeypatch.delenv(sealed.SWITCH_ENV)

    reading = sqlite3.connect(index.path)       # somebody in the middle of a read
    reading.execute("BEGIN")
    reading.execute("SELECT count(*) FROM items").fetchone()
    try:
        with caplog.at_level(logging.WARNING):
            first = sync(index)
    finally:
        reading.close()

    assert first.lines_removed == 1 and _lines_held(books) == 0
    assert "BEEVERFORGE_INDEX_SCRUB_PENDING" in caplog.text
    with index.open() as con:
        assert Index.meta(con, "scrub_due")

    again = sync(index)

    assert again.lines_removed == 0
    with index.open() as con:
        assert not Index.meta(con, "scrub_due")
    assert _on_disk(index.path.parent, WORD) == []


def test_what_an_earlier_version_left_in_its_files_is_removed(books, tmp_path, monkeypatch,  # noqa: F811
                                                             caplog):
    case._reset_for_tests()
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    _said(books, "room", "nothing of note")
    recall.refresh(books.name, project_memory_dir(books),
                   partition=transcript.partition(books))
    retrieval.run(books, Query(text=PHRASE), by=retrieval.ENGINE, conversation=ANA)
    case.note_turn(books, ANA, "ana", PHRASE, SimpleNamespace(text="noted."))
    monkeypatch.delenv(sealed.SWITCH_ENV)
    case._reset_for_tests()
    memory = project_memory_dir(books)
    assert (memory / recall.INDEX_FILE).is_file() and "cases.json" in _on_disk(tmp_path, WORD)

    with caplog.at_level(logging.WARNING):
        said_before.look(books, ANA, "nothing")
        retrieval.run(books, Query(text="something else"), by=retrieval.ENGINE, conversation=ANA)
        kept = case.open_cases(books, ANA)

    assert not (memory / recall.INDEX_FILE).exists()
    assert len(kept) == 1 and kept[0].facts == [PHRASE]
    assert [("query" in one) for one in retrieval.recorded(product_key(books))] == [False, False]
    assert _on_disk(tmp_path / "logs", WORD) == []
    for named in ("RECALL_INDEX_REMOVED", "SEARCH_WORDS_REMOVED", "CASE_WORDS_SEALED"):
        assert named in caplog.text


def test_with_sealing_off_the_search_keeps_what_it_kept(books, tmp_path, monkeypatch):  # noqa: F811
    case._reset_for_tests()
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    _said(books, ANA, PHRASE)

    _search_everything(books)

    assert _lines_held(books) == 1
    assert retrieval.recorded(product_key(books))[-1]["query"] == PHRASE
    assert (project_memory_dir(books) / recall.INDEX_FILE).is_file()
    assert case.open_cases(books, ANA)[0].facts == [PHRASE]


def _intake(project) -> None:
    case._reset_for_tests()
    case.note_turn(project, ANA, "ana", PHRASE, SimpleNamespace(text=f"is it {PHRASE}?"))
    case.hook("proposed", project, ANA, {"kind": "request", "title": "a date"})
    case.hook("filed", project, ANA, {"kind": "request", "title": "a date"}, said=PHRASE)


def _listed(project) -> str:
    """What `product_cases` renders, of every case of the conversation, filed ones too."""
    case.open_cases(project, ANA)
    return "\n".join(case.render_case(c) + str(c.result)
                     for c in case._CASES[project.name].values())


def test_a_case_rests_sealed_and_is_shown_as_it_was(books, tmp_path):  # noqa: F811
    _intake(books)

    assert _on_disk(tmp_path, WORD) == []
    case._reset_for_tests()  # another process
    shown = _listed(books)
    assert f"- {PHRASE}" in shown and f"- is it {PHRASE}?" in shown and "'said'" in shown


@pytest.mark.parametrize("switch", ["on", "off"])
def test_words_that_look_sealed_are_shown_as_they_were_written(books, monkeypatch,  # noqa: F811
                                                               switch):
    """A person may paste what a sealed value looks like. It is their words and no value of this
    installation: it is kept and shown as written, whichever way the switch is."""
    looks = sealed.seal(product_key(books), "person:somebody-else", "not this one's", place="x")
    assert sealed.is_sealed(looks)
    monkeypatch.setenv(sealed.SWITCH_ENV, switch)
    case._reset_for_tests()
    case.note_turn(books, ANA, "ana", looks, SimpleNamespace(text=f"is it {looks}?"))

    for _ in ("the process that wrote it", "another one"):
        shown = _listed(books)
        assert f"- {looks}" in shown and f"- is it {looks}?" in shown
        case._reset_for_tests()


def test_a_case_of_a_deleted_conversation_stays_without_its_words(books):  # noqa: F811
    _intake(books)
    case.note_turn(books, "person:bruno", "bruno", "the other one", SimpleNamespace(text=""))
    assert PHRASE in _listed(books)  # this process has read them

    sealed.forget(product_key(books), ANA)

    for _ in ("the process that had them", "another one"):
        shown = _listed(books)
        assert "filed" in shown and WORD not in shown and "the other one" in shown
        case._reset_for_tests()


def test_a_key_that_does_not_answer_is_said_and_no_case_is_taken_for_empty(books,  # noqa: F811
                                                                          tmp_path,
                                                                          monkeypatch):
    _intake(books)
    case._reset_for_tests()
    before = (project_memory_dir(books) / case.CASES_FILE).read_bytes()
    monkeypatch.setenv(sealed.VAULT_ENV, "https://not-a-vault.example/secrets/x")

    with pytest.raises(sealed.NoInstallationKey):
        case.open_cases(books, ANA)

    monkeypatch.delenv(sealed.VAULT_ENV)
    assert PHRASE in _listed(books)
    assert (project_memory_dir(books) / case.CASES_FILE).read_bytes() == before


def test_a_case_file_written_readable_is_sealed_at_its_first_read(books, tmp_path,  # noqa: F811
                                                                 monkeypatch):
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    _intake(books)
    assert "cases.json" in _on_disk(tmp_path, WORD)
    monkeypatch.delenv(sealed.SWITCH_ENV)
    case._reset_for_tests()

    assert PHRASE in _listed(books)

    assert "cases.json" not in _on_disk(tmp_path, WORD)
