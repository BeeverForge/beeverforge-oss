"""The builder's brief and the review name the files the product's search matches with the card,
among the ones the job was lent and no other (#1302).

No model: the search is made by words, over an index built by the product's own ingest and sync."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent.base import AgentContext, ticket_brief
from beeverforge.adapters.reviewer.base import found_sections
from beeverforge.memory.recall import CONVERSATION, Said
from beeverforge.product.corpus import load_corpus
from beeverforge.product.documents.ingest import ingest
from beeverforge.product.documents.store import Store
from beeverforge.product.index import retrieval
from beeverforge.product.index.measure import _NobodyReads
from beeverforge.product.index.search import Found, Hit, Query
from beeverforge.product.index.store import Index
from beeverforge.product.index.sync import sync
from beeverforge.product.key import product_key
from beeverforge.runtime import product_found
from beeverforge.runtime import product_material as pm
from tests import test_every_review_reads_the_documents_the_card_cites as bed
from tests.a_product_with_its_context import a_code_repository, a_project

git_bed = bed.git_bed
context = bed.context

GUIDE = "guides/arrival-checks.md"
GONE = "guides/arrival-gone.md"
LARGE = "guides/arrival-large.md"
SAID = "The arrival check of the file is run by hand."
CARD_SAYS = "Card words: the arrival check of the file."


@pytest.fixture
def searched(context, tmp_path, monkeypatch):
    """A context repository with its index, which also holds a card, a conversation, a document
    removed since it was indexed and one too large to be lent — every one of them matching."""
    monkeypatch.setattr(retrieval, "embedder", lambda: (None, "no model in this test"))
    bed._write(context, GUIDE, "# Arrival checks\n\nWhen the file arrives, check its total.")
    bed._write(context, GONE, "# Old arrival\n\nThe file arrives by courier, says the old page.")
    bed._write(context, LARGE, "# Arrival\n\nThe file arrives. " + "It arrives late. " * 400)
    project = a_project(tmp_path, docs_repo="acme/shop-context")
    ingest(project, root=context, reader=_NobodyReads(), announce=lambda *_a, **_kw: False)
    card = SimpleNamespace(number="7", title="Arrival check", body=CARD_SAYS, state="open")
    said = Said(id="1", ts="2026-12-01T10:00:00+00:00", store=CONVERSATION, where="slack:C1",
                role="person", actor="someone", text=SAID)
    sync(Index(product_key(project)), corpus=load_corpus(context / "requirements"), cards=[card],
         member="shop", said=[said], records=Store(product_key(project)))
    bed._git(context, "rm", "-q", GONE)
    bed._git(context, "commit", "-qm", "documents: removed")
    monkeypatch.setattr(pm, "FILE_MAX_BYTES", 4_000)
    return project


def _ticket():
    card = bed._card()
    return card.model_copy(update={"title": "Arrival check",
                                   "objective": "Say when the file arrives and how to check it."})


class _Builder(bed._Writes):
    def execute(self, *, sandbox, workspace, context):
        self.context = context
        return super().execute(sandbox=sandbox, workspace=workspace, context=context)


class _Opens(bed._Approves):
    """The reviewer, which opens each file it is named while it has them."""

    def review(self, *, sandbox, workspace, review_input):
        found = review_input.found
        self.opened = [Path(found.root, one.path).read_text() for one in found.files] \
            if found else []
        return super().review(sandbox=sandbox, workspace=workspace, review_input=review_input)


def test_the_brief_and_the_review_name_the_lent_files_and_nothing_else(searched, git_bed,
                                                                       tmp_path):
    held = searched
    everything = retrieval.search_knowledge(held, text="arrival check file arrives", limit=50)
    assert {"card", "document"} <= {hit.kind for hit in everything.hits}
    assert {GONE, LARGE, GUIDE} <= {hit.source for hit in everything.hits}
    repo = a_code_repository(git_bed, tmp_path / "repo")
    builder, reviewer = _Builder(), _Opens()
    runner = bed._runner(tmp_path, repo, reviewer, card=_ticket())
    runner.agent = builder

    result = runner.run("#31")

    assert reviewer.shown, result.note
    named = [one.path for one in builder.context.product.found.files]
    assert GUIDE in named
    assert not {GONE, LARGE, bed.NOTE} & set(named), "not lent, or already in the brief"
    assert all(n.startswith(("guides/", "requirements/", "docs/", "design-records/"))
               for n in named), named
    brief = ticket_brief(builder.context)
    root = builder.context.product.root
    assert f"`{root}/{GUIDE}`" in brief and "check its total" in brief
    assert any("check its total" in text for text in reviewer.opened)
    for prompt in reviewer.prompts:
        assert f"/{GUIDE}`" in prompt and "Pass no criterion" in prompt
    # not LARGE: the brief already says which files were too large to lend
    for text in (brief, *reviewer.prompts):
        for never in (CARD_SAYS, SAID, "courier", GONE):
            assert never not in text


def _hit(kind, source, text="When the file arrives, check its total."):
    return Hit(id=source, grp=source, kind=kind, source=source, title="t", text=text, date="",
               date_from="", origin="", audience="internal", status="current")


def _lent(tmp_path, **files):
    root = tmp_path / "lent"
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return pm.ProductMaterial(docs_repo="acme/shop-context", host_dir=root, in_box="/lent")


@pytest.fixture
def indexed(tmp_path, monkeypatch):
    monkeypatch.setattr("beeverforge.paths.product_state_dir", lambda key: tmp_path / "state")
    project = a_project(tmp_path, docs_repo="acme/shop-context")
    with Index(product_key(project)).open():
        pass
    return project


def _answers(monkeypatch, *hits, degraded=""):
    monkeypatch.setattr(retrieval, "search_knowledge", lambda _project, **kw: Found(
        query=Query(kw["text"]), hits=list(hits), degraded=degraded))


def test_only_a_document_or_a_requirement_in_the_lent_tree_is_named(indexed, tmp_path,
                                                                    monkeypatch):
    """The filter itself, whatever a search answers: every kind, and every way out of the tree."""
    text = "When the file arrives, check its total."
    material = _lent(tmp_path, **{"a.md": text, "conversations/room.md": text, "card.md": text,
                                  "requirements/REQ-0001.md": text})
    (tmp_path / "outside.md").write_text(text)
    _answers(monkeypatch, _hit("card", "card.md"), _hit("turn", "a.md"),
             _hit("distillate", "a.md"), _hit("memory", "a.md"), _hit("decision", "a.md"),
             _hit("document", "conversations/room.md"), _hit("document", "../outside.md"),
             _hit("document", "not-there.md"), _hit("document", "a.md"),
             _hit("requirement", "requirements/REQ-0001.md"))

    found = product_found.found_for(indexed, _ticket(), material)

    assert [one.path for one in found.files] == ["a.md", "requirements/REQ-0001.md"]


def test_a_search_that_did_not_run_whole_and_names_no_file_says_files_may_be_missing(
        indexed, tmp_path, monkeypatch):
    material = _lent(tmp_path)
    _answers(monkeypatch, degraded="no model")

    material.found = product_found.found_for(indexed, _ticket(), material)

    lent = material.for_the_brief()
    for said in (ticket_brief(AgentContext(ticket=_ticket(), product=lent)),
                 "\n".join(found_sections(lent.found))):
        assert "names no file" in said and "files may well be missing" in said
        assert lent.root and f"`{lent.root}`" in said, "and the reviewer is told which folder"
        assert "Pass no criterion" not in said


def test_with_search_turned_off_nobody_is_told_that_one_ran(indexed, tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_RETRIEVAL", "off")

    with caplog.at_level(logging.INFO, logger="beeverforge.product_material"):
        assert product_found.found_for(indexed, _ticket(), _lent(tmp_path)) is None

    assert "nothing was searched" in caplog.text


def test_an_older_indexs_words_are_not_quoted_and_the_file_is_still_named(indexed, tmp_path,
                                                                          monkeypatch):
    material = _lent(tmp_path, **{"a.md": "The file arrives at noon."})
    _answers(monkeypatch, _hit("document", "a.md", "The file arrives at night, a secret."),
             degraded="no model")

    found = product_found.found_for(indexed, _ticket(), material)

    assert [(one.path, one.excerpt) for one in found.files] == [("a.md", "")]
    material.found = found
    brief = ticket_brief(AgentContext(ticket=_ticket(), product=material.for_the_brief()))
    assert "`/lent/a.md`" in brief and "secret" not in brief
    assert "did not run whole by meaning" in brief


def test_what_is_named_and_quoted_is_bounded(indexed, tmp_path, monkeypatch):
    long = "arrives " * 500
    material = _lent(tmp_path, **{f"{n}.md": long for n in range(9)})
    _answers(monkeypatch, *(_hit("document", f"{n}.md", long) for n in range(9)))

    found = product_found.found_for(indexed, _ticket(), material)

    assert len(found.files) == product_found.FILES
    assert {len(one.excerpt) for one in found.files} == {product_found.EXCERPT_CHARS}


def test_a_box_that_cannot_open_what_was_lent_is_named_nothing(tmp_path):
    material = _lent(tmp_path)
    material.found = product_found.ProductFound(files=[{"path": "a.md"}])
    material.unread = "the box could not open it"

    assert material.for_the_brief().found is None


def _fails(_project, **_kw):
    raise OSError("the disk is gone")


@pytest.mark.parametrize("search, said", [
    (_fails, "the search failed (OSError: the disk is gone)"),
    (lambda _project, **kw: Found(query=Query(kw["text"]), hits=[]), "0 lent file(s) named")])
def test_a_search_that_fails_or_finds_nothing_says_one_line(indexed, tmp_path, monkeypatch,
                                                            caplog, search, said):
    monkeypatch.setattr(retrieval, "search_knowledge", search)

    with caplog.at_level(logging.INFO, logger="beeverforge.product_material"):
        assert product_found.found_for(indexed, _ticket(), _lent(tmp_path)) is None

    [line] = [r.getMessage() for r in caplog.records if "BEEVERFORGE_JOB_SEARCH" in r.getMessage()]
    assert said in line


def test_a_slow_search_is_left_behind(indexed, tmp_path, monkeypatch, caplog):
    release = threading.Event()
    monkeypatch.setattr(retrieval, "search_knowledge", lambda *_a, **_kw: release.wait())
    monkeypatch.setattr(product_found, "WAIT_SECONDS", 0.01)

    try:
        with caplog.at_level(logging.INFO, logger="beeverforge.product_material"):
            assert product_found.found_for(indexed, _ticket(), _lent(tmp_path)) is None
    finally:
        release.set()

    assert "took longer than" in caplog.text


def test_a_search_that_cannot_be_started_costs_the_run_nothing(indexed, tmp_path, monkeypatch, caplog):
    def none_left(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", none_left)

    with caplog.at_level(logging.INFO, logger="beeverforge.product_material"):
        assert product_found.found_for(indexed, _ticket(), _lent(tmp_path)) is None

    assert "was not started" in caplog.text


def test_a_machine_with_no_index_searches_nothing_and_makes_none(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr("beeverforge.paths.product_state_dir", lambda key: tmp_path / "state")
    project = a_project(tmp_path, docs_repo="acme/shop-context")
    monkeypatch.setattr(retrieval, "search_knowledge", _fails)

    with caplog.at_level(logging.INFO, logger="beeverforge.product_material"):
        assert product_found.found_for(project, _ticket(), _lent(tmp_path)) is None

    assert "holds no index" in caplog.text
    assert not Index(product_key(project)).path.exists()


def test_a_narrowed_read_of_the_products_knowledge_cannot_be_widened(tmp_path):
    found = retrieval.search_knowledge(a_project(tmp_path), text="anything", kinds=("turn",))

    assert found.hits == [] and found.query.kinds == ()
