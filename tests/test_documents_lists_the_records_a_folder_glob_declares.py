"""Documents lists the design records an unmoved project's manifest declares with a folder glob.

SEEN ON A DEPLOYMENT (2026-12-12): a project whose manifest says `docs: { constraints: docs/adr/** }`
and whose code repository holds its design records under `docs/adr/` got, from `product_documents`,
every row `kind: "document"`, no design record and `gaps: []`; `q=ADR-0037` found nothing, and
nothing was in the logs.

THE CAUSE: `design_records._read` resolved the manifest's glob with `Path.glob` itself. Python 3.12
reads a pattern that ENDS in `**` as "the folders under here" — it yields `docs/adr` and no file —
so every record was filtered out as "not a file", and an empty list was answered as "no records".
The builder's reader (`orchestrator/context._md_files`) had met the same trap once and normalised
it; the Documents reader, the dry run of `records move` and the conformance check each globbed on
their own.

THE RULE, held here, on the shape the deployment has — a real git repository behind the cache, read
through the `product_documents` row as the panel calls it:
  * every reader of `docs.constraints` resolves it through ONE function (`records.declared`), so a
    folder glob names the same files for the builder, Documents, the move and the conformance check;
  * the records are listed as design records, found by number, opened by id, and linked from the
    role's answer;
  * a glob that names no record is a GAP said in words, and a classed log line — never an empty
    list that reads as "this project has no design records".
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import design_records, documents_view, links
from beeverforge.product.documents import provenance
from beeverforge.product.documents.store import Store
from tests import the_git_bed

git_bed = the_git_bed.git_bed

LIVE_GLOB = "docs/adr/**"
RECORD = "docs/adr/0037-the-ledger-is-append-only.md"
OTHER = "docs/adr/0036-one-store.md"
NESTED = "docs/adr/superseded/0012-two-stores.md"


def _manifest(glob: str) -> str:
    return (f"version: 1\nbase_branch: main\ndocs:\n  constraints: {glob}\n"
            f"validate:\n  test: \"true\"\n")


CODE = {
    RECORD: "# The ledger is append-only\n\nEvery posting is kept; a correction is a new posting.\n",
    OTHER: "# One store\n\nWe keep one store.\n",
    NESTED: "# Two stores\n\nSuperseded by ADR-0036.\n",
    "docs/adr/README.md": "# Design records\n\nThe index of this folder.\n",
    "docs/runbook.md": "# Runbook\n\nRestart the worker.\n",
    "src/ledger.py": "# see docs/adr/0037-the-ledger-is-append-only.md\n",
}


@pytest.fixture
def unmoved(tmp_path, monkeypatch, git_bed):
    """A project whose code repository — a real git repository the factory's cache clones — keeps
    its design records under `docs/adr/`, declared with the deployment's glob; its context
    repository's documents are one runbook. Returns a function that builds it for a glob."""
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)
    monkeypatch.setattr(provenance, "_where", lambda key: tmp_path / "provenance.json")
    store = Store("repo:acme/docs", root=tmp_path / "documents")
    store.update_index({"notes/runbook.md": {"size": 10, "type": "markdown", "readable": True,
                                             "audience": "internal", "title": "Runbook"}},
                       checked_at="2026-12-12T09:00:00+00:00")
    monkeypatch.setattr(documents_view, "_store", lambda p: store)
    monkeypatch.setattr(documents_view, "gather_uses", lambda p: documents_view.Uses())
    monkeypatch.setattr(documents_view, "_records_dir", lambda p: "design-records")

    def _make(glob: str = LIVE_GLOB) -> Project:
        src = tmp_path / f"src-{len(list(tmp_path.glob('src-*')))}"
        for rel, text in {**CODE, ".beeverforge/project.yaml": _manifest(glob)}.items():
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            (src / rel).write_text(text, encoding="utf-8")
        code = the_git_bed.a_served_tree(git_bed, src, tmp_path / f"{src.name}.git")
        monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                            lambda project, repo="", *, token=None: str(code))
        project = Project(name="acme", repo_path=f"https://forge.example/acme/api-{src.name}.git",
                          language="en",
                          tracker=ProviderRef(kind="github", repo="acme/api"),
                          forge=ProviderRef(kind="github", repo="acme/api"),
                          product=ProductConfig(docs_repo="acme/docs"))
        monkeypatch.setattr(catalog, "_product_module", lambda name, **kw: (None, project, None))
        design_records.forget()
        return project

    yield _make
    design_records.forget()


def _row(name: str, **params):
    by = Actor(id="person:ana", via="panel", conversation="person:ana",
               scopes=frozenset({"product"}))
    out = asyncio.run(actions.perform(name, by=by, project="acme", **params))
    assert out.ok, out.message
    return out.data


def _records(listed: dict) -> list[dict]:
    return [d for d in listed["documents"] if d["kind"] == design_records.RECORD]


# ── the live shape ─────────────────────────────────────────────────────────────────────────────

def test_a_folder_glob_lists_every_record_under_it_as_a_design_record(unmoved):
    unmoved()

    listed = _row("product_documents")

    assert listed["gaps"] == [], listed["gaps"]
    found = {d["path"]: d for d in _records(listed)}
    assert set(found) == {RECORD, OTHER, NESTED}, sorted(found)
    one = found[RECORD]
    assert (one["number"], one["name"], one["read_only"]) == (
        "ADR-0037", "The ledger is append-only", True)
    # THE FOLDER'S INDEX IS NO RECORD, and the context repository's documents are listed as before
    assert "docs/adr/README.md" not in {d["path"] for d in listed["documents"]}
    assert [d["path"] for d in listed["documents"] if d["kind"] == "document"] == \
        ["notes/runbook.md"]


@pytest.mark.parametrize("query", ["ADR-0037", "adr-37", "37", "append-only"])
def test_the_search_finds_such_a_record_by_its_number_and_its_words(unmoved, query):
    unmoved()

    listed = _row("product_documents", q=query)

    assert [d["path"] for d in listed["documents"]] == [RECORD], listed
    assert listed["gaps"] == []


def test_such_a_record_opens_by_its_id_read_only(unmoved):
    unmoved()
    ident = next(d["id"] for d in _records(_row("product_documents")) if d["path"] == RECORD)

    one = _row("product_document", id=ident)

    assert one["read_only"] is True and one["number"] == "ADR-0037"
    assert any("correction is a new posting" in str(b) for b in one["blocks"]), one["blocks"]


def test_the_roles_answer_links_such_a_record_to_its_page_in_documents(unmoved, monkeypatch):
    project = unmoved()
    monkeypatch.setattr("beeverforge.adapters.tracker.local.panel_url",
                        lambda: "https://factory.example")
    ident = next(d["id"] for d in _records(_row("product_documents")) if d["path"] == RECORD)

    said = links.served("ADR-0037 says the ledger is append-only.", project)

    assert said == (f"[ADR-0037](https://factory.example/p/acme/product/documents?d={ident}) says "
                    f"the ledger is append-only."), said


# ── one resolver of the glob ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("glob", [LIVE_GLOB, "docs/adr/**/*.md", "docs/adr/*.md", "docs/adr/"])
def test_every_reader_of_the_glob_names_the_same_records(tmp_path, glob):
    """The builder's reader, Documents, the move's plan and the conformance check: ONE resolver,
    so a glob the builder reads records from is never "no records" to Documents."""
    from beeverforge.contracts import Manifest
    from beeverforge.orchestrator.context import _md_files
    from beeverforge.policy.conformance import check
    from beeverforge.product import records

    for rel, text in CODE.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    names = {p.relative_to(tmp_path).as_posix() for p in records.declared(tmp_path, glob)}
    shallow = glob == "docs/adr/*.md"

    assert names >= ({RECORD, OTHER} if shallow else {RECORD, OTHER, NESTED}), names
    assert "docs/runbook.md" not in names and "src/ledger.py" not in names
    built = {p.relative_to(tmp_path).as_posix() for p in _md_files(tmp_path, glob)}
    assert built == {n for n in names if n.endswith(".md")}
    listed = {r["path"] for r in design_records._read(design_records.Source(tmp_path, glob))[0]}
    assert listed == {n for n in names if not n.endswith("README.md")}
    manifest = Manifest.model_validate({"docs": {"constraints": glob},
                                        "validate": {"test": "true"}})
    said = [i.message for i in check(manifest, tmp_path).issues]
    assert not any("matches no files" in m for m in said), said


def test_a_folder_glob_over_an_empty_folder_is_no_record_to_every_reader(tmp_path):
    from beeverforge.contracts import Manifest
    from beeverforge.policy.conformance import check
    from beeverforge.product import records

    (tmp_path / "docs" / "adr").mkdir(parents=True)

    assert records.declared(tmp_path, LIVE_GLOB) == []
    manifest = Manifest.model_validate({"docs": {"constraints": LIVE_GLOB},
                                        "validate": {"test": "true"}})
    said = [i.message for i in check(manifest, tmp_path).issues]
    assert any("docs.constraints glob 'docs/adr/**' matches no files" in m for m in said), said


# ── nothing found is said ──────────────────────────────────────────────────────────────────────

def test_a_glob_that_names_no_record_is_a_gap_in_words_and_a_classed_log_line(unmoved, caplog):
    unmoved("docs/decisions/**")
    caplog.set_level(logging.WARNING, logger="beeverforge.product.design_records")

    listed = _row("product_documents")
    asked = _row("product_documents", q="ADR-0037")

    gap = ("the manifest declares the design records at `docs/decisions/**`, and no record was "
           "found there")
    assert _records(listed) == [] and gap in listed["gaps"], listed["gaps"]
    assert asked["documents"] == [] and gap in asked["gaps"], asked["gaps"]
    lines = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("BEEVERFORGE_DESIGN_RECORDS_NONE project=acme glob=docs/decisions/**")
               for m in lines), lines


def test_the_gap_is_said_in_the_projects_language(unmoved, monkeypatch):
    project = unmoved("docs/decisions/**").model_copy(update={"language": "pt-BR"})
    monkeypatch.setattr(catalog, "_product_module", lambda name, **kw: (None, project, None))
    design_records.forget()

    listed = _row("product_documents")

    assert any("nenhum registro foi encontrado" in g for g in listed["gaps"]), listed["gaps"]


def test_a_code_repository_that_cannot_be_cloned_is_a_gap_too(unmoved, monkeypatch, tmp_path):
    unmoved()
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo="", *, token=None: str(tmp_path / "nowhere.git"))
    shutil.rmtree(tmp_path / "cache", ignore_errors=True)
    design_records.forget()

    listed = _row("product_documents")

    assert _records(listed) == []
    assert "the design records could not be read just now" in listed["gaps"], listed["gaps"]


def test_records_already_read_are_not_read_again_within_the_window(unmoved, monkeypatch):
    project = unmoved()
    first = design_records.listed(project)
    monkeypatch.setattr(design_records, "_source",
                        lambda p: (_ for _ in ()).throw(AssertionError("read again")))

    assert design_records.listed(project) == first
    assert Path(first[0][0]["path"]).name.startswith("00")


# ── the glob every onboarded project starts with, and the other shapes ─────────────────────────

def test_the_starters_own_glob_names_the_records_where_it_lays_them_out(tmp_path):
    """The onboarding starter writes `constraints: docs/adr/**`: every project onboarded from it
    is on the shape the deployment met."""
    from beeverforge.onboarding.starter import MANIFEST_TEMPLATE
    from beeverforge.product import records
    from beeverforge.util import yaml_io

    glob = yaml_io.load(MANIFEST_TEMPLATE)["docs"]["constraints"]
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    (tmp_path / RECORD).write_text(CODE[RECORD])

    assert [p.relative_to(tmp_path).as_posix() for p in records.declared(tmp_path, glob)] == \
        [RECORD]
    rows, gaps = design_records._read(design_records.Source(tmp_path, glob))
    assert [r["number"] for r in rows] == ["ADR-0037"] and gaps == []


def test_a_bare_double_star_names_every_file_for_every_reader(tmp_path):
    from beeverforge.orchestrator.context import _md_files
    from beeverforge.product import records

    for rel, text in CODE.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")

    names = {p.relative_to(tmp_path).as_posix() for p in records.declared(tmp_path, "**")}

    assert names == set(CODE), names
    assert {p.relative_to(tmp_path).as_posix() for p in _md_files(tmp_path, "**")} == \
        {n for n in CODE if n.endswith(".md")}


def test_a_folder_holding_files_the_glob_does_not_name_says_so_in_the_gap(tmp_path):
    for rel, text in CODE.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")

    rows, gaps = design_records._read(design_records.Source(tmp_path, "docs/adr/*.rst"))

    assert rows == []
    assert gaps == ["the manifest declares the design records at `docs/adr/*.rst`, and no record "
                    "was found there — `docs/adr/` holds 4 file(s) it does not name"], gaps


def test_a_record_that_is_a_link_is_named_as_a_gap_and_never_read(tmp_path):
    secret = tmp_path / "host-secret.txt"
    secret.write_text("NOT A RECORD\n")
    code = tmp_path / "code"
    (code / "docs" / "adr").mkdir(parents=True)
    (code / RECORD).write_text(CODE[RECORD])
    (code / "docs" / "adr" / "0040-a-link.md").symlink_to(secret)

    rows, gaps = design_records._read(design_records.Source(code, LIVE_GLOB))

    assert [r["path"] for r in rows] == [RECORD]
    assert gaps == ["docs/adr/0040-a-link.md is a symbolic link, and is not read"], gaps
    assert not any("NOT A RECORD" in r["text"] for r in rows)
