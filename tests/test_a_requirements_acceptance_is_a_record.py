"""A requirement's acceptance is a record the core keeps, and its file shows it.

ACCEPTANCE USED TO BE A LINE OF MARKDOWN. `parse_requirement` read `- **Status:** …` out of the
file's text, so whether a requirement was a promise depended on every writer of that text never
writing a status line by accident. Now the core keeps a record — the requirement, the revision of
its file that was accepted, who accepted it and when — and the corpus reads the status from it.
The file keeps its status line for people reading it in Git; when it disagrees with the record,
the disagreement is reported and the record is trusted.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product import authoring, load_corpus, requirement_acceptance
from beeverforge.product.authoring import accept_requirement, drop_requirement, render_requirement
from beeverforge.product.config import ProductLink
from beeverforge.product.corpus import (
    ACCEPTED,
    DROPPED,
    PROPOSED,
    SUPERSEDED,
    parse_requirement,
)
from beeverforge.product.loader import ProductContext
from beeverforge.product.module import ProductModule
from beeverforge.product.role import RequirementDraft
from tests import the_git_bed

DOCS = "acme/books-documentation"
PRODUCT = requirement_acceptance.product_of(DOCS)
ADMIN = "U0ADMIN"
OTHER = "U0OTHER"
PATH = "requirements/0007-pacote-de-fecho.md"

git_bed = the_git_bed.git_bed


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch):
    for key, value in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                       ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(key, value)


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A real SQLite metrics store: both the writer and the reader see the same file."""
    db = tmp_path / "metrics.db"
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(db))
    return db


def _git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


def _draft(**kw) -> RequirementDraft:
    kw.setdefault("title", "Pacote de fecho")
    kw.setdefault("why", "o cliente fecha o mês")
    kw.setdefault("must_be_true", ["o fecho gera o pacote completo"])
    return RequirementDraft(**kw)


def _rendered(number: int = 7, *, status: str = "proposed", asked_by: str = "Alice",
              date: str = "2026-09-01", title: str = "Pacote de fecho") -> str:
    draft = _draft(title=title)
    text = render_requirement(draft, number=number, asked_by=asked_by, date=date)
    return text.replace("- **Status:** proposed", f"- **Status:** {status}")


def _file(number: int = 7, *, status_line: str) -> str:
    body = [
        f"# REQ-{number:04d} — Pacote de fecho",
        "",
        status_line,
        "- **Asked by:** Alice",
        "- **Date:** 2026-09-01",
        "",
        "## Why",
        "",
        "porque sim",
        "",
        "## What must be true",
        "",
        "- [ ] o fecho gera o pacote completo",
        "",
        "## Decisions taken during execution",
        "",
        "| date | decision | where it came from |",
        "|---|---|---|",
        "| 2026-09-02 | shipped | #1 |",
        "",
    ]
    return "\n".join(line for line in body if line is not None)


def _repo(git_bed, tmp_path: Path, files: dict[str, str],
          name: str = "docs-origin") -> Path:
    src = the_git_bed.a_repository_with_files(git_bed, tmp_path / name, files)
    _git("config", "receive.denyCurrentBranch", "ignore", cwd=src)
    return src


def _migrated(folder: Path, product: str = PRODUCT) -> None:
    """Create the one-time migration marker on a folder with no requirements to carry over."""
    folder.mkdir(parents=True, exist_ok=True)
    load_corpus(folder, product=product)


def _codes(corpus) -> set[str]:
    return {f.code for f in corpus.findings}


def _file_on_main(origin: Path, rel: str = PATH) -> str:
    return _git("show", f"main:{rel}", cwd=origin).stdout


def _rewrite_on_main(origin: Path, tmp_path: Path, rel: str, transform) -> None:
    """A hand edit pushed to `main`, as a person editing the file in Git would make it."""
    work = tmp_path / "editor"
    _git("clone", "--no-local", str(origin), str(work))
    target = work / rel
    target.write_text(transform(target.read_text(encoding="utf-8")), encoding="utf-8")
    _git("add", "--", rel, cwd=work)
    _git("commit", "-m", "a hand edit", cwd=work)
    _git("push", "origin", "HEAD:main", cwd=work)


# ── 1. the record decides the status, not the file's text ───────────────────────────────────────

def test_a_file_that_says_accepted_without_a_record_is_not_accepted(tmp_path, store):
    folder = tmp_path / "requirements"
    _migrated(folder)
    (folder / "0001-x.md").write_text(_file(1, status_line="- **Status:** accepted"))

    corpus = load_corpus(folder, product=PRODUCT)

    assert corpus.by_number(1).status == PROPOSED
    assert corpus.by_number(1).is_promise is False
    assert "status-disagrees-with-record" in _codes(corpus)


@pytest.mark.parametrize("status_line", [
    "- **Status:** proposed",
    "- **Status:** accepted",
    "- **Status:** observed",
    "- **Status:** superseded-by 0002",
    "- **Status:** dropped",
    "- Status: probably fine?",
    "",
])
def test_any_status_line_the_file_holds_is_ignored_when_the_record_says_accepted(
        tmp_path, store, status_line):
    folder = tmp_path / "requirements"
    _migrated(folder)
    text = _file(1, status_line=status_line)
    (folder / "0001-x.md").write_text(text)
    assert requirement_acceptance.record(
        PRODUCT, number=1, revision=requirement_acceptance.revision_of(text),
        by="ana", on="2026-10-11", path="0001-x.md")

    req = load_corpus(folder, product=PRODUCT).by_number(1)

    assert req.status == ACCEPTED
    assert req.is_promise is True
    assert req.accepted_by == "ana" and req.accepted_on == "2026-10-11"
    assert req.accepted_revision == requirement_acceptance.revision_of(text)
    if status_line != "- **Status:** accepted":
        assert "status-disagrees-with-record" in _codes(load_corpus(folder, product=PRODUCT))


def test_a_record_that_says_dropped_is_trusted_over_the_file_status_line(tmp_path, store):
    folder = tmp_path / "requirements"
    _migrated(folder)
    text = _file(1, status_line="- **Status:** accepted")
    (folder / "0001-x.md").write_text(text)
    assert requirement_acceptance.record(
        PRODUCT, number=1, status="dropped", revision=requirement_acceptance.revision_of(text),
        by="ana", on="2026-10-11", path="0001-x.md")

    corpus = load_corpus(folder, product=PRODUCT)

    assert corpus.by_number(1).status == DROPPED
    assert corpus.by_number(1).is_promise is False
    assert "status-disagrees-with-record" in _codes(corpus)


def test_parse_requirement_reads_the_status_from_the_record_it_is_given(tmp_path, store):
    text = _file(1, status_line="- **Status:** accepted")
    from beeverforge.product.requirement_acceptance import Acceptance

    req, findings = parse_requirement(
        Path("0001-x.md"), text,
        acceptances={1: Acceptance(number=1, status=ACCEPTED, revision="rev", by="ana",
                                   on="2026-10-11", path="0001-x.md")})

    assert req.status == ACCEPTED
    assert req.accepted_by == "ana"
    assert not [f for f in findings if f.code == "status-disagrees-with-record"]


def test_a_record_without_a_status_does_not_accept_a_requirement(tmp_path):
    from beeverforge.product.requirement_acceptance import Acceptance

    text = _file(1, status_line="- **Status:** accepted")
    req, _findings = parse_requirement(
        Path("0001-x.md"), text,
        acceptances={1: Acceptance(number=1, status="", path="0001-x.md")})

    assert req.status == PROPOSED


@pytest.mark.parametrize("extra", [{"number": 1}, {"number": 1, "status": "maybe"}])
def test_a_malformed_record_row_is_skipped_and_never_makes_a_requirement_accepted(
        tmp_path, store, extra):
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink

    folder = tmp_path / "requirements"
    _migrated(folder)
    (folder / "0001-x.md").write_text(_file(1, status_line="- **Status:** accepted"))
    assert deployment_metrics_sink().record(MetricRecord(
        project=PRODUCT, ticket="REQ-0001", ts="2026-12-01T00:00:00+00:00",
        kind=requirement_acceptance.KIND, role=requirement_acceptance.KIND, extra=extra))

    corpus = load_corpus(folder, product=PRODUCT)

    assert corpus.by_number(1).status == PROPOSED
    assert 1 not in requirement_acceptance.read(PRODUCT)
    assert "status-disagrees-with-record" in _codes(corpus)


# ── 2. accepting writes both halves, or says which ──────────────────────────────────────────────

def test_accepting_writes_the_record_and_the_file_status_line_together(tmp_path, store,
                                                                        git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")

    res = accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                             path=PATH, number=7, accepted_by=ADMIN, today="2026-10-11")

    assert res.ok is True and res.existed is False
    file_text = _file_on_main(origin)
    assert "**Status:** accepted" in file_text
    record = requirement_acceptance.read(PRODUCT)[7]
    assert record.status == ACCEPTED
    assert record.by == ADMIN and record.on == "2026-10-11"
    assert record.revision == requirement_acceptance.revision_of(file_text)
    loaded = load_corpus(origin / "requirements", product=PRODUCT).by_number(7)
    assert loaded.status == ACCEPTED and loaded.is_promise
    assert loaded.accepted_by == ADMIN and loaded.accepted_on == "2026-10-11"


def test_a_second_acceptance_does_not_rewrite_who_agreed(tmp_path, store, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")
    assert accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                              path=PATH, number=7, accepted_by=ADMIN,
                              today="2026-10-11").ok is True

    again = accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                               path=PATH, number=7, accepted_by=OTHER, today="2026-10-12")

    assert again.ok is True and again.existed is True
    assert "already agreed" in again.detail
    assert requirement_acceptance.read(PRODUCT)[7].by == ADMIN


def test_a_file_that_cannot_be_flipped_leaves_no_record_written(tmp_path, store, git_bed):
    origin = _repo(git_bed, tmp_path, {"requirements/0002-broken.md": "# REQ-0002 — x\n\ncorpo\n"})
    _migrated(origin / "requirements")
    before = _file_on_main(origin, "requirements/0002-broken.md")

    res = accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                             path="requirements/0002-broken.md", number=2,
                             accepted_by=ADMIN, today="2026-10-11")

    assert res.ok is False
    assert 2 not in requirement_acceptance.read(PRODUCT)
    assert _file_on_main(origin, "requirements/0002-broken.md") == before
    assert len(_git("log", "--format=%s", "main", cwd=origin).stdout.splitlines()) == 1


def test_a_record_that_could_not_be_written_says_the_file_was_written_and_is_not_accepted(
        tmp_path, store, monkeypatch, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")

    class _Broken:
        def record(self, rec):
            return False

    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda: _Broken())

    res = accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                             path=PATH, number=7, accepted_by=ADMIN, today="2026-10-11")

    assert res.ok is False
    assert "file" in res.detail and "record" in res.detail, res.detail
    assert "**Status:** accepted" in _file_on_main(origin)
    assert 7 not in requirement_acceptance.read(PRODUCT)
    after, findings = parse_requirement(
        Path("0007-pacote-de-fecho.md"), _file_on_main(origin),
        acceptances=requirement_acceptance.read(PRODUCT))
    assert after.status == PROPOSED
    assert "status-disagrees-with-record" in {f.code for f in findings}


def test_a_module_acceptance_is_recorded_and_a_fresh_read_of_the_corpus_sees_it(
        tmp_path, store, monkeypatch, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo="", *, token=None: str(origin))
    project = Project(name="books", repo_path="/work/books",
                      product=ProductConfig(docs_repo=DOCS, admins=[ADMIN]))
    ctx = ProductContext(
        link=ProductLink(active=True, docs_repo=DOCS, kind="ok", reason="fine"),
        corpus=load_corpus(origin / "requirements", product=PRODUCT),
        docs_path=str(origin), docs_commit="abc123", requirements_dir="requirements")
    mod = ProductModule(project, token="", context=ctx)

    res = mod.accept(7, actor=ADMIN)

    assert res.ok is True, res.detail
    assert requirement_acceptance.read(PRODUCT)[7].by == ADMIN
    fresh = load_corpus(origin / "requirements", product=PRODUCT).by_number(7)
    assert fresh.status == ACCEPTED and fresh.is_promise


def test_dropping_an_accepted_requirement_records_the_drop_and_the_corpus_reads_it(
        tmp_path, store, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")
    assert accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                              path=PATH, number=7, accepted_by=ADMIN,
                              today="2026-10-11").ok is True

    res = drop_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                           path=PATH, number=7, dropped_by=ADMIN, reason="not needed",
                           today="2026-10-12")

    assert res.ok is True
    record = requirement_acceptance.read(PRODUCT)[7]
    assert record.status == DROPPED
    loaded = load_corpus(origin / "requirements", product=PRODUCT).by_number(7)
    assert loaded.status == DROPPED and loaded.is_promise is False


def test_superseding_an_accepted_requirement_records_the_replacement(tmp_path, store,
                                                                     git_bed):
    old_path = "requirements/0008-pacote-antigo.md"
    origin = _repo(git_bed, tmp_path, {
        PATH: _rendered(7),
        old_path: _rendered(8, title="Pacote antigo"),
    })
    _migrated(origin / "requirements")
    assert accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                              path=old_path, number=8, accepted_by=ADMIN,
                              today="2026-10-10").ok is True

    class _DocsForge:
        def list_branches(self, repo="", *, prefix=""):
            return ["main"]

        def pr_for_head(self, head, *, repo=""):
            return ""

    res = authoring.propose_requirement(
        language="en", docs_repo=DOCS, clone_url=str(origin),
        draft=_draft(title="Pacote novo", supersedes=[8]), number=9, forge=_DocsForge(),
        asked_by="ana", date="2026-10-12")

    assert res.ok is True, res.detail
    record = requirement_acceptance.read(PRODUCT)[8]
    assert record.status == SUPERSEDED and record.superseded_by == 9
    assert record.was_accepted is True
    assert 9 not in requirement_acceptance.read(PRODUCT)
    retired, findings = parse_requirement(
        Path("0008-pacote-antigo.md"),
        _git("show", "main:" + old_path, cwd=origin).stdout,
        acceptances=requirement_acceptance.read(PRODUCT))
    assert retired.status == SUPERSEDED and retired.was_accepted is True
    assert not [f for f in findings if f.code == "status-disagrees-with-record"]


def test_a_second_drop_does_not_rewrite_who_dropped_it(tmp_path, store, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")
    first = drop_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                             path=PATH, number=7, dropped_by=ADMIN, reason="not needed",
                             today="2026-10-12")
    assert first.ok is True

    again = drop_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                             path=PATH, number=7, dropped_by=OTHER, reason="still not needed",
                             today="2026-10-13")

    assert again.ok is True and again.existed is True
    assert "already dropped" in again.detail
    record = requirement_acceptance.read(PRODUCT)[7]
    assert (record.status, record.by, record.on) == (DROPPED, ADMIN, "2026-10-12")


def test_dropping_reads_the_record_not_a_stale_file_status_line(tmp_path, store, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")
    text = _rendered(7)
    assert requirement_acceptance.record(
        PRODUCT, number=7, status=SUPERSEDED,
        revision=requirement_acceptance.revision_of(text), by="ana", on="2026-10-11",
        path=PATH, superseded_by=8)

    res = drop_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                           path=PATH, number=7, dropped_by=ADMIN, reason="not needed",
                           today="2026-10-12")

    assert res.ok is False
    assert requirement_acceptance.read(PRODUCT)[7].status == SUPERSEDED
    assert _file_on_main(origin) == text


def test_a_drop_whose_record_cannot_be_read_changes_nothing(tmp_path, store, monkeypatch,
                                                           git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")
    before = _file_on_main(origin)

    def _unreadable(_product):
        raise RuntimeError("the store would not answer")

    monkeypatch.setattr(requirement_acceptance, "snapshot", _unreadable)

    res = drop_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                           path=PATH, number=7, dropped_by=ADMIN, reason="not needed",
                           today="2026-10-12")

    assert res.ok is False
    assert "record" in res.detail
    assert _file_on_main(origin) == before
    assert len(_git("log", "--format=%s", "main", cwd=origin).stdout.splitlines()) == 1


def test_a_hand_edited_status_line_does_not_let_a_twin_retire_an_accepted_promise(
        tmp_path, store, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")
    assert accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                              path=PATH, number=7, accepted_by=ADMIN,
                              today="2026-10-11").ok is True
    _rewrite_on_main(origin, tmp_path, PATH,
                     lambda text: text.replace("- **Status:** accepted", "- **Status:** proposed"))

    class _DocsForge:
        def list_branches(self, repo="", *, prefix=""):
            return ["main"]

        def pr_for_head(self, head, *, repo=""):
            return ""

    res = authoring.propose_requirement(
        language="en", docs_repo=DOCS, clone_url=str(origin),
        draft=_draft(title="Pacote de fecho"), number=8, forge=_DocsForge(),
        asked_by="ana", date="2026-10-12")

    assert res.ok is False
    assert requirement_acceptance.read(PRODUCT)[7].status == ACCEPTED
    assert "superseded-by" not in _file_on_main(origin)
    assert _git("ls-tree", "-r", "--name-only", "main", cwd=origin).stdout.split() == [PATH]


def test_superseding_an_accepted_requirement_keeps_its_stamp_when_the_file_line_is_stale(
        tmp_path, store, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")
    assert accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                              path=PATH, number=7, accepted_by=ADMIN,
                              today="2026-10-11").ok is True
    _rewrite_on_main(origin, tmp_path, PATH,
                     lambda text: text.replace("- **Status:** accepted", "- **Status:** proposed"))

    class _DocsForge:
        def list_branches(self, repo="", *, prefix=""):
            return ["main"]

        def pr_for_head(self, head, *, repo=""):
            return ""

    res = authoring.propose_requirement(
        language="en", docs_repo=DOCS, clone_url=str(origin),
        draft=_draft(title="Pacote novo", supersedes=[7]), number=8, forge=_DocsForge(),
        asked_by="ana", date="2026-10-12")

    assert res.ok is True, res.detail
    retired = _file_on_main(origin)
    assert "**Status:** superseded-by 0008 (was accepted)" in retired
    record = requirement_acceptance.read(PRODUCT)[7]
    assert record.status == SUPERSEDED and record.was_accepted is True


# ── 3. the upgrade: existing requirements keep their status, and hand edits are not trusted ─────

def test_existing_requirements_keep_their_status_across_the_upgrade(tmp_path, store):
    folder = tmp_path / "requirements"
    folder.mkdir()
    accepted = _rendered(1, status="accepted", asked_by="ana", date="2026-01-02")
    superseded = _rendered(2, status="superseded-by 0003", asked_by="rui", date="2026-01-03")
    superseded = superseded.replace("- **Status:** superseded-by 0003",
                                    "- **Status:** superseded-by 0003 (was accepted)")
    (folder / "0001-accepted.md").write_text(accepted)
    (folder / "0002-retired.md").write_text(superseded)
    (folder / "0003-replacement.md").write_text(_rendered(3))
    (folder / "0004-unreadable.md").write_text("# REQ-0004 — x\n\nno status line here\n")

    corpus = load_corpus(folder, product=PRODUCT)

    assert corpus.by_number(1).status == ACCEPTED and corpus.by_number(1).is_promise
    assert corpus.by_number(2).status == SUPERSEDED and corpus.by_number(2).was_accepted
    assert corpus.by_number(4).status == PROPOSED
    records = requirement_acceptance.read(PRODUCT)
    assert records[1].status == ACCEPTED
    assert (records[1].by, records[1].on) == ("ana", "2026-01-02")
    assert records[1].revision == requirement_acceptance.revision_of(accepted)
    assert records[2].status == SUPERSEDED and records[2].was_accepted is True
    assert 4 not in records
    assert "status-missing" in _codes(corpus)


def test_a_hand_edit_of_the_status_line_after_the_upgrade_is_reported_never_trusted(tmp_path, store):
    folder = tmp_path / "requirements"
    folder.mkdir()
    original = _rendered(1, status="accepted", asked_by="ana", date="2026-01-02")
    (folder / "0001-accepted.md").write_text(original)
    assert load_corpus(folder, product=PRODUCT).by_number(1).status == ACCEPTED

    (folder / "0001-accepted.md").write_text(
        original.replace("- **Status:** accepted", "- **Status:** proposed"))
    edited = load_corpus(folder, product=PRODUCT)
    assert edited.by_number(1).status == ACCEPTED
    assert "status-disagrees-with-record" in _codes(edited)

    (folder / "0002-new.md").write_text(_rendered(2, status="accepted"))
    added = load_corpus(folder, product=PRODUCT)
    assert added.by_number(2).status == PROPOSED
    assert "status-disagrees-with-record" in _codes(added)


def test_the_product_context_loader_reads_the_corpus_against_its_product(tmp_path, store,
                                                                           monkeypatch, git_bed):
    from beeverforge.product import load_product_context
    from beeverforge.runtime.repo_cache import RepoCache

    docs = _repo(git_bed, tmp_path, {
        ".beeverforge/product.yaml": "product: books\nsources: [acme/books]\n",
        "requirements/0001-x.md": _rendered(1, status="accepted"),
    }, name="docs")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo="", *, token=None: str(docs))
    project = Project(name="books", repo_path=str(tmp_path / "code"),
                      tracker={"kind": "github", "repo": "acme/books"},
                      product=ProductConfig(docs_repo=DOCS))
    ctx = load_product_context(project, cache=RepoCache(root=tmp_path / "cache"),
                               source_claim=DOCS)

    assert ctx.available is True
    assert ctx.corpus.by_number(1).status == ACCEPTED
    assert requirement_acceptance.read(PRODUCT)[1].status == ACCEPTED


def test_an_installation_with_no_metrics_store_behaves_as_before(tmp_path, monkeypatch):
    from beeverforge.observability.registry import metrics_sink_kind

    monkeypatch.delenv("BEEVERFORGE_METRICS_SINK", raising=False)
    monkeypatch.delenv("BEEVERFORGE_METRICS_TABLE", raising=False)
    monkeypatch.delenv("BEEVERFORGE_METRICS_DB", raising=False)
    assert metrics_sink_kind() == "null"
    folder = tmp_path / "requirements"
    folder.mkdir()
    (folder / "0001-x.md").write_text(_rendered(1, status="accepted"))

    corpus = load_corpus(folder, product=PRODUCT)

    assert corpus.by_number(1).status == ACCEPTED
    assert requirement_acceptance.store_enabled() is False


def test_a_sink_that_cannot_be_read_back_counts_as_no_store(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "memory")
    folder = tmp_path / "requirements"
    folder.mkdir()
    (folder / "0001-x.md").write_text(_rendered(1, status="accepted"))

    corpus = load_corpus(folder, product=PRODUCT)

    assert requirement_acceptance.store_enabled() is False
    assert corpus.by_number(1).status == ACCEPTED
    assert "status-disagrees-with-record" not in _codes(corpus)


# ── 4. a proposal that lands later, and the other doors that agree or retire ─────────────────────

class _NoPrForge:
    def list_branches(self, repo="", *, prefix=""):
        return ["main"]

    def pr_for_head(self, head, *, repo=""):
        return ""


def _protect_main(origin: Path) -> Path:
    hook = origin / ".git" / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\nwhile read old new ref; do\n'
                    '  [ "$ref" = refs/heads/main ] && exit 1\ndone\nexit 0\n')
    hook.chmod(0o755)
    return hook


@pytest.mark.parametrize("agreed", [False, True])
def test_what_a_proposal_on_review_changes_is_recorded_once_it_lands(
        tmp_path, store, git_bed, agreed):
    old_path = "requirements/0008-pacote-antigo.md"
    origin = _repo(git_bed, tmp_path, {old_path: _rendered(8, title="Pacote antigo")})
    _migrated(origin / "requirements")
    assert accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                              path=old_path, number=8, accepted_by=ADMIN,
                              today="2026-10-10").ok is True
    _protect_main(origin)

    res = authoring.propose_requirement(
        language="en", docs_repo=DOCS, clone_url=str(origin),
        draft=_draft(title="Pacote novo", supersedes=[8]), number=9, forge=_NoPrForge(),
        asked_by="ana", date="2026-10-12", agreed=agreed, agreed_by=ADMIN)

    assert res.ref.startswith("req/0009"), res.detail
    # not landed: nothing changed yet
    before = load_corpus(origin / "requirements", product=PRODUCT)
    assert before.by_number(8).status == ACCEPTED and 9 not in requirement_acceptance.read(PRODUCT)

    _git("update-ref", "refs/heads/main", f"refs/heads/{res.ref}", cwd=origin)
    work = tmp_path / "landed"
    _git("clone", "--no-local", str(origin), str(work))
    corpus = load_corpus(work / "requirements", product=PRODUCT)

    old = corpus.by_number(8)
    assert old.status == SUPERSEDED and old.was_accepted and old.superseded_by == 9
    assert corpus.by_number(9).status == (ACCEPTED if agreed else PROPOSED)
    if agreed:
        assert corpus.by_number(9).accepted_by == ADMIN
    assert "status-disagrees-with-record" not in _codes(corpus)


def test_a_waiting_record_that_could_not_be_written_is_said_to_the_caller(
        tmp_path, store, monkeypatch, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")
    _protect_main(origin)

    class _Forge(_NoPrForge):
        def open_pr(self, **_kw):
            return "https://example.test/pr/1"

        def merge_pr(self, **_kw):
            return False

    class _Broken:
        def record(self, rec):
            return False

    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda: _Broken())
    monkeypatch.setattr(authoring, "_open_review_request", lambda *a, **kw: "pr/1")
    monkeypatch.setattr(authoring, "_merge_and_confirm", lambda *a, **kw: False)

    res = authoring.propose_requirement(
        language="en", docs_repo=DOCS, clone_url=str(origin), draft=_draft(title="Pacote novo"),
        number=8, forge=_Forge(), asked_by="ana", date="2026-10-12", agreed=True,
        agreed_by=ADMIN)

    assert res.ok is False and "record" in res.detail and res.number == 8, res


def test_a_requirement_agreed_as_it_is_written_gets_its_record(tmp_path, store, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")

    res = authoring.propose_requirement(
        language="en", docs_repo=DOCS, clone_url=str(origin), draft=_draft(title="Pacote novo"),
        number=8, forge=_NoPrForge(), asked_by="ana", date="2026-10-12", agreed=True,
        agreed_by=ADMIN)

    assert res.ok is True, res.detail
    assert requirement_acceptance.read(PRODUCT)[8].by == ADMIN


def test_marking_one_requirement_replaced_by_another_records_it(tmp_path, store, git_bed):
    other = "requirements/0008-pacote-novo.md"
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7),
                                       other: _rendered(8, title="Pacote novo")})
    _migrated(origin / "requirements")
    assert accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                              path=PATH, number=7, accepted_by=ADMIN,
                              today="2026-10-11").ok is True

    res = authoring.supersede_requirement(docs_repo=DOCS, clone_url=str(origin), number=7, by=8,
                                          asked_by=ADMIN, language="en", spoken="en")

    assert res.ok is True, res.detail
    record = requirement_acceptance.read(PRODUCT)[7]
    assert (record.status, record.superseded_by, record.was_accepted) == (SUPERSEDED, 8, True)


def test_an_acceptance_whose_record_cannot_be_read_changes_nothing(tmp_path, store, monkeypatch,
                                                                    git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")
    before = _file_on_main(origin)

    def _unreadable(_product):
        raise RuntimeError("the store would not answer")

    monkeypatch.setattr(requirement_acceptance, "snapshot", _unreadable)

    res = accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                             path=PATH, number=7, accepted_by=ADMIN, today="2026-10-11")

    assert res.ok is False and "record" in res.detail, res.detail
    assert _file_on_main(origin) == before


def test_a_drop_nobody_had_agreed_to_is_not_said_to_still_count_as_agreed(
        tmp_path, store, monkeypatch, git_bed):
    origin = _repo(git_bed, tmp_path, {PATH: _rendered(7)})
    _migrated(origin / "requirements")

    class _Broken:
        def record(self, rec):
            return False

    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda: _Broken())

    res = drop_requirement(language="en", docs_repo=DOCS, clone_url=str(origin),
                           path=PATH, number=7, dropped_by=ADMIN, today="2026-10-12")

    assert res.ok is False and "record" in res.detail, res.detail
    assert "still counts as agreed" not in res.detail


def test_the_migration_leaves_a_record_already_kept_as_it_is(store, tmp_path):
    """The file only names who asked: a migration after an acceptance must not put them over the
    person who agreed."""
    folder = tmp_path / "requirements"
    folder.mkdir()
    (folder / "0007-pacote-de-fecho.md").write_text(_rendered(7, status="accepted"))
    (folder / "0008-outro.md").write_text(_rendered(8, status="accepted", title="Outro"))
    assert requirement_acceptance.record(PRODUCT, number=7, revision="r", by=ADMIN,
                                         on="2026-09-02", path="0007-pacote-de-fecho.md")

    corpus = load_corpus(folder, product=PRODUCT)

    assert corpus.by_number(7).accepted_by == ADMIN
    assert corpus.by_number(8).status == ACCEPTED and corpus.by_number(8).accepted_by == "Alice"


# ── a drop that says what becomes of what the text had replaced (#1306) ──────────────────────────

OLD = "requirements/0008-pacote-antigo.md"


def _replaced_pair(git_bed, tmp_path: Path, *, agreed: bool) -> Path:
    stamp = "superseded by REQ-0007" + (" (was accepted)" if agreed else "")
    return _repo(git_bed, tmp_path, {
        PATH: _rendered(7),
        OLD: _rendered(8, status=stamp, title="Pacote antigo")})


def _drop_seven(origin: Path, replaced: str, by: str = OTHER):
    return drop_requirement(language="en", docs_repo=DOCS, clone_url=str(origin), path=PATH,
                            number=7, dropped_by=by, today="2026-10-12", replaced=replaced)


def _corpus_of_main(origin: Path, tmp_path: Path, name: str, product: str | None = PRODUCT):
    work = tmp_path / name
    _git("clone", "--no-local", str(origin), str(work))
    return load_corpus(work / "requirements", **({"product": product} if product else {}))


@pytest.mark.parametrize("agreed", [True, False])
def test_a_restored_requirement_reads_from_its_record_as_it_stood(tmp_path, store, git_bed,
                                                                 agreed):
    origin = _replaced_pair(git_bed, tmp_path, agreed=agreed)
    _corpus_of_main(origin, tmp_path, "before")

    res = _drop_seven(origin, "restore")

    assert res.ok is True, res
    corpus = _corpus_of_main(origin, tmp_path, "after")
    old = corpus.by_number(8)
    assert (old.status, old.superseded_by) == ("accepted" if agreed else "proposed", None)
    assert old.is_live and "status-disagrees-with-record" not in _codes(corpus)
    kept = requirement_acceptance.read(PRODUCT)[8]
    assert (kept.status, kept.by, kept.on, kept.path) == (old.status, OTHER, "2026-10-12", OLD)
    assert kept.revision == requirement_acceptance.revision_of(_file_on_main(origin, OLD))


def test_a_restore_keeps_who_had_agreed_and_when(tmp_path, store, git_bed):
    origin = _replaced_pair(git_bed, tmp_path, agreed=True)
    _corpus_of_main(origin, tmp_path, "before")
    assert requirement_acceptance.record(PRODUCT, number=8, revision="r", by=ADMIN,
                                         on="2026-09-02", path=OLD)
    assert requirement_acceptance.record(PRODUCT, number=8, status=SUPERSEDED, revision="r",
                                         by="7", on="2026-09-03", path=OLD, superseded_by=7,
                                         was_accepted=True)

    assert _drop_seven(origin, "restore").ok is True

    kept = requirement_acceptance.read(PRODUCT)[8]
    assert (kept.status, kept.by, kept.on) == ("accepted", ADMIN, "2026-09-02")


def test_a_requirement_restored_as_proposed_can_still_be_agreed(tmp_path, store, git_bed):
    origin = _replaced_pair(git_bed, tmp_path, agreed=False)
    assert _drop_seven(origin, "restore").ok is True

    res = accept_requirement(language="en", docs_repo=DOCS, clone_url=str(origin), path=OLD,
                             number=8, accepted_by=ADMIN, today="2026-10-13")

    assert res.ok is True, res
    assert requirement_acceptance.read(PRODUCT)[8].status == "accepted"


def test_left_with_none_changes_no_record_of_the_old_one(tmp_path, store, git_bed):
    origin = _replaced_pair(git_bed, tmp_path, agreed=True)
    _corpus_of_main(origin, tmp_path, "before")
    before = requirement_acceptance.read(PRODUCT)[8]

    assert _drop_seven(origin, "none").ok is True

    assert requirement_acceptance.read(PRODUCT)[8] == before
    assert _corpus_of_main(origin, tmp_path, "after").by_number(8).superseded_by == 7


def test_a_restore_whose_record_did_not_land_is_finished_by_asking_again(tmp_path, store,
                                                                        git_bed, monkeypatch):
    origin = _replaced_pair(git_bed, tmp_path, agreed=True)
    _corpus_of_main(origin, tmp_path, "before")
    landing = requirement_acceptance.record
    monkeypatch.setattr(requirement_acceptance, "record", lambda *a, **kw: False)
    failed = _drop_seven(origin, "restore")
    assert failed.ok is False and "REQ-0008" in failed.detail, failed
    monkeypatch.setattr(requirement_acceptance, "record", landing)

    again = _drop_seven(origin, "restore")

    assert again.ok is True, again
    corpus = _corpus_of_main(origin, tmp_path, "after")
    assert (corpus.by_number(8).status, corpus.by_number(7).status) == ("accepted", "dropped")
    assert "status-disagrees-with-record" not in _codes(corpus)


def test_a_drop_recorded_earlier_keeps_who_dropped_it_when_the_old_one_is_settled(tmp_path, store,
                                                                                 git_bed):
    origin = _replaced_pair(git_bed, tmp_path, agreed=True)
    _corpus_of_main(origin, tmp_path, "before")
    assert _drop_seven(origin, "none", by=ADMIN).ok is True

    assert _drop_seven(origin, "restore").ok is True

    assert requirement_acceptance.read(PRODUCT)[7].by == ADMIN
    assert requirement_acceptance.read(PRODUCT)[8].status == "accepted"


def test_a_restored_requirement_is_in_force_with_no_store(tmp_path, monkeypatch, git_bed):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "null")
    origin = _replaced_pair(git_bed, tmp_path, agreed=True)

    assert _drop_seven(origin, "restore").ok is True

    old = _corpus_of_main(origin, tmp_path, "after").by_number(8)
    assert (old.status, old.superseded_by) == ("accepted", None)
