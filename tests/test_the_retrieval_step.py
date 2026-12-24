"""The engine retrieves before the turn; the role reads files; `[[BUSCA: …]]` asks for more (#269
slice 2, ADR-0053 D8, D12).

THE ACCEPTANCE CRITERIA, each a test below by name:

  - the search before the turn is a file in the role's facts pack, named by its manifest;
  - that search never includes a line said in a group to somebody else — an explicit search may;
  - a `[[BUSCA]]` round works on a stub harness — the engine searches, writes the hits as a file,
    and asks again — and it is bounded;
  - every search is recorded: who formulated it, the query, the hits and the conversation.

And the rules around them: a private conversation's lines reach only that conversation, a pack
another conversation's turn may read is searched as a room, a memory that could not be searched
is a gap and never "nothing was found", and the switch turns the whole step off.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.product.index import retrieval
from beeverforge.product.module import ProductModule
from tests import index_bed as bed


@pytest.fixture(autouse=True)
def _no_embedder_is_remembered():
    from beeverforge.adapters.embed import registry

    registry._reset_for_tests()
    yield
    registry._reset_for_tests()


def _ts(days_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()


def _recall(project, lines) -> None:
    """The product's conversation lines, as this turn's recall index would hold them."""
    from beeverforge.memory.recall import INDEX_FILE, MemoryIndex
    from beeverforge.paths import project_memory_dir

    held = MemoryIndex(project=project.name)
    for line in lines:
        held.add(line)
    held.save(Path(project_memory_dir(project)) / INDEX_FILE)


# ── acceptance: before the turn, a file ─────────────────────────────────────────────────────────

# ── the conversations' own rules ────────────────────────────────────────────────────────────────

# ── acceptance: every search is recorded ────────────────────────────────────────────────────────

def test_the_record_forgets_what_the_transcript_forgets(tmp_path, monkeypatch):
    from beeverforge.product.index.search import Found, Query

    monkeypatch.setenv("BEEVERFORGE_CONVERSATION_RETENTION_DAYS", "180")
    old = datetime.now(UTC) - timedelta(days=185)
    retrieval.record(bed.KEY, by=retrieval.ENGINE, found=Found(query=Query(text="old words"),
                                                                hits=[]), now=old)
    retrieval.record(bed.KEY, by=retrieval.ENGINE, found=Found(query=Query(text="new words"),
                                                                hits=[]))

    kept = retrieval.recorded(bed.KEY)
    assert len(kept) == 1 and kept[0]["ts"] > old.isoformat()


def test_a_deletion_request_forgets_what_was_derived_from_the_conversations(tmp_path,
                                                                           monkeypatch):
    """`forget-conversations` deletes the rows; the index's lines, the search record's queries and
    the recall index the sync reads lines from are derived from them, and go with them — or the
    next turn would read the forgotten lines back into the index."""
    from typer.testing import CliRunner

    from beeverforge.cli import app
    from beeverforge.memory import transcript
    from beeverforge.memory.recall import INDEX_FILE
    from beeverforge.paths import project_memory_dir
    from beeverforge.product.index.search import Query
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_SEAL", "off")  # there is a file to forget only then (ADR-0070)
    project, _index = bed.build(tmp_path, said=[
        bed.said("tidewater", "the zeppelin tariff is agreed", ts=_ts(1))])
    ProjectRegistry().add(project)
    _recall(project, [bed.said("tidewater", "the zeppelin tariff is agreed", ts=_ts(1))])
    retrieval.run(project, Query(text="zeppelin tariff"), by=retrieval.ENGINE, conversation="")
    assert retrieval.recorded(bed.KEY)
    monkeypatch.setattr(transcript, "forget", lambda _where, **_k: 1)

    done = CliRunner().invoke(app, ["project", "forget-conversations", project.name, "--yes"])

    assert done.exit_code == 0, done.output
    assert "deleted 1 line(s) from the product's index" in done.output
    assert retrieval.recorded(bed.KEY) == []
    assert not (Path(project_memory_dir(project)) / INDEX_FILE).exists()
    found = retrieval.run(project, Query(text="zeppelin tariff"), by=retrieval.ENGINE,
                          conversation="")
    assert not found.hits, "a forgotten line came back from the index"
    assert retrieval.run(project, Query(text="invoice numbering"), by=retrieval.ENGINE,
                         conversation="").hits, "the documents are not a conversation's"


# ── the step's edges ────────────────────────────────────────────────────────────────────────────

def test_a_short_message_is_searched_with_the_lines_before_it():
    said = ("## Conversa até aqui (mais antigo primeiro)\n"
            "pessoa: what did we decide about invoice numbering?\n"
            "você: REQ-0009 holds.\n\n## Said elsewhere in this project\n- elsewhere: noise")

    assert retrieval.query_of("e o segundo?", said) == (
        "e o segundo?\nwhat did we decide about invoice numbering?\nREQ-0009 holds.")
    assert retrieval.query_of("what holds about invoice numbering?", said) == (
        "what holds about invoice numbering?")


def test_the_scheduled_pass_brings_the_index_up_to_the_documents(tmp_path, monkeypatch):
    """After the documents are read on the schedule, the index holds them — searchable at the next
    turn, without that turn paying for it."""
    from beeverforge.product.domain import Domain
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput

    project = bed.project(tmp_path)
    ProjectRegistry().add(project)
    tree = bed.context(tmp_path)
    monkeypatch.setattr(ProductModule, "context", lambda self, **_k: SimpleNamespace(
        docs_path=str(tree), docs_commit="c0ffee", reason="", domain=Domain(),
        corpus=bed.corpus(tree), requirements_dir="requirements"))
    monkeypatch.setattr("beeverforge.product.documents.ingest.ModelReader",
                        lambda **_k: bed.FixtureReader())

    acts._do_ingest_documents(KnowledgeRefreshInput(project=project.name))

    found = retrieval.run(project, retrieval.Query(text="What holds today about invoice "
                                                        "numbering?"),
                          by=retrieval.ENGINE, conversation="")
    assert any(h.number == 9 for h in found.hits)
    assert any(h.source.startswith("client/minutes/") for h in found.hits)
