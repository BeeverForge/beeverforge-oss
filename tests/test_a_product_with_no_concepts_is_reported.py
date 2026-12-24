"""#493 — a product with no concepts is said, never left silent.

A product onboarded after its code existed could sit with no knowledge bundle or concepts while the
scheduled refresh ran every six hours and said nothing: the refresh publishes the map, the system
layer and the documents, and the concepts come only from the onboarding backfill
(`onboard_product_context`). What is held here:

  1. THE REFRESH SAYS IT. `_do_refresh_knowledge` on a source whose bundle holds no concept returns
     its word followed by one sentence naming the backfill and how to run it, and logs it; a bundle
     that holds a concept says nothing of concepts.
  2. DOCTOR SAYS IT. `knowledge_bundle_line` reports a declared source with no bundle as a pass
     WITH A NOTE carrying the backfill — a product with no bundle can still run tickets, so the
     verdict stays ready — and names each bundle's date and concept count otherwise; `diagnose`
     carries the line and `probes_for` wires it only for a product.
  3. THE PAGE'S READ SAYS IT. `product_status` answers what the role can read — documents, bundle
     and concepts, each with its date or None — and an unreadable bundle manifest is said with why,
     never as none.

Every name the change adds is imported inside the test that uses it: the fail-first proof runs this
file against the code before it.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace

from beeverforge.onboarding import renew  # noqa: F401 — loaded before a test stands in for what it reads
from tests.test_knowledge_pipeline import _client_repo, _context_repo, _patch_activity

BUNDLE_AT = "2026-11-20T08:00:00+00:00"
CONCEPT_AT = "2026-11-21T09:30:00+00:00"


def _docs_root(tmp_path: Path, *sources: str) -> Path:
    """A context checkout whose `.beeverforge/product.yaml` declares `sources`, with no bundle."""
    root = tmp_path / "context-checkout"
    (root / ".beeverforge").mkdir(parents=True)
    listed = "".join(f"  - {s}\n" for s in sources)
    (root / ".beeverforge" / "product.yaml").write_text(
        f"product: shop\nsources:\n{listed}", encoding="utf-8")
    return root


def _bundle(root: Path, repo: str, *, concepts: int = 1) -> Path:
    """`repo`'s bundle in the checkout: its manifest dated `BUNDLE_AT`, `concepts` concepts dated
    `CONCEPT_AT`, and its front door."""
    from beeverforge.knowledge.contracts import Concept, OkfManifest
    from beeverforge.knowledge.okf import OKF_INDEX_FILE, render_index, write_okf
    from beeverforge.knowledge.pipeline import okf_subpath

    home = root / okf_subpath(repo)
    manifest = OkfManifest(generated_at=BUNDLE_AT)
    made = [Concept(type="policy", title=f"Rule {i}", generated_at=CONCEPT_AT)
            for i in range(concepts)]
    write_okf(home, manifest=manifest, concepts=made)
    (home / OKF_INDEX_FILE).write_text(render_index(manifest, made), encoding="utf-8")
    return home


# ── the remedy ──────────────────────────────────────────────────────────────────────────────────

def test_the_remedy_names_the_backfill_and_how_to_run_it():
    from beeverforge.product.readable import backfill_remedy, no_concepts_said

    said = backfill_remedy("shop")
    assert "onboard_product_context" in said
    assert "beeverforge onboard shop --yes" in said
    assert "okf_concept_budget" in said
    assert no_concepts_said("shop", []) == ""
    one = no_concepts_said("shop", ["acme/web"])
    assert one == f"acme/web has no concepts published: {said}"
    two = no_concepts_said("shop", ["acme/web", "acme/api"])
    assert two == f"acme/web, acme/api have no concepts published: {said}"


# ── the refresh ─────────────────────────────────────────────────────────────────────────────────

def test_a_refresh_of_a_product_with_no_concepts_says_so_and_names_the_backfill(
        tmp_path: Path, monkeypatch, caplog):
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput

    remote, _ = _client_repo(tmp_path)
    context = _context_repo(tmp_path, with_docs=False)
    acts = _patch_activity(monkeypatch, tmp_path, remote, context)
    inp = KnowledgeRefreshInput(project="p", issue="1")

    with caplog.at_level(logging.WARNING):
        first = acts._do_refresh_knowledge(inp)
        second = acts._do_refresh_knowledge(inp)

    assert first.startswith("published; "), first
    assert second.startswith("unchanged; "), second
    for outcome in (first, second):
        assert "owner/repo" in outcome
        assert "onboard_product_context" in outcome
        assert "beeverforge onboard p --yes" in outcome
    marked = [r.getMessage() for r in caplog.records
              if "BEEVERFORGE_KNOWLEDGE_NO_CONCEPTS" in r.getMessage()]
    assert len(marked) == 2, marked
    assert all("onboard_product_context" in m for m in marked)


def _without_a_product(project):
    project.product.enabled = False
    return project


def test_a_refresh_of_a_project_with_no_product_says_nothing_of_concepts(
        tmp_path: Path, monkeypatch, caplog):
    """The twin (the review of #866): a project with no `product:` section starts with no concepts
    like every project, and its refresh says nothing of them — no warning, no backfill remedy."""
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput

    remote, _ = _client_repo(tmp_path)
    context = _context_repo(tmp_path, with_docs=False)
    acts = _patch_activity(monkeypatch, tmp_path, remote, context)
    built = acts.ProjectRegistry.get
    # the same project, its product role switched off: the map still publishes to the context
    monkeypatch.setattr(acts.ProjectRegistry, "get",
                        lambda self, name: _without_a_product(built(self, name)))

    with caplog.at_level(logging.WARNING):
        outcome = acts._do_refresh_knowledge(KnowledgeRefreshInput(project="p"))

    assert outcome == "published", outcome
    assert not any("BEEVERFORGE_KNOWLEDGE_NO_CONCEPTS" in r.getMessage() for r in caplog.records)


def test_a_refresh_of_a_product_with_concepts_says_nothing_of_them(
        tmp_path: Path, monkeypatch, caplog):
    from beeverforge.knowledge import okf
    from beeverforge.knowledge.contracts import Concept
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput

    remote, _ = _client_repo(tmp_path)
    context = _context_repo(tmp_path, with_docs=False)
    acts = _patch_activity(monkeypatch, tmp_path, remote, context)
    monkeypatch.setattr(okf, "read_concepts",
                        lambda _bundle: [Concept(type="policy", title="One")])

    with caplog.at_level(logging.WARNING):
        outcome = acts._do_refresh_knowledge(KnowledgeRefreshInput(project="p"))

    assert outcome == "published"
    assert not any("BEEVERFORGE_KNOWLEDGE_NO_CONCEPTS" in r.getMessage() for r in caplog.records)


def test_a_count_of_concepts_that_raised_leaves_a_published_refresh_published(
        tmp_path: Path, monkeypatch, caplog):
    """Counting the concepts comes after the push: a count that fails is logged, and the round it
    follows stays `published`, never `failed`."""
    from beeverforge.knowledge import okf
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput

    remote, _ = _client_repo(tmp_path)
    context = _context_repo(tmp_path, with_docs=False)
    acts = _patch_activity(monkeypatch, tmp_path, remote, context)
    renewed = renew.renew_concepts

    def _raises(_bundle):
        raise OSError("the concepts could not be listed")

    def _then_the_count_raises(*a, **k):
        # the renewal reads the concepts as it always does; only the count after it fails
        done = renewed(*a, **k)
        monkeypatch.setattr(okf, "read_concepts", _raises)
        return done

    monkeypatch.setattr(renew, "renew_concepts", _then_the_count_raises)

    with caplog.at_level(logging.WARNING):
        outcome = acts._do_refresh_knowledge(KnowledgeRefreshInput(project="p"))

    assert outcome == "published", outcome
    assert any("could not count the concepts" in r.getMessage() for r in caplog.records)


# ── what the role reads ─────────────────────────────────────────────────────────────────────────

def test_what_the_role_reads_dates_each_bundle_and_concept(tmp_path: Path, monkeypatch):
    from beeverforge.product import readable
    from beeverforge.product.documents import ingest

    root = _docs_root(tmp_path, "acme/web", "acme/api")
    _bundle(root, "acme/web")
    monkeypatch.setattr(ingest, "overview",
                        lambda key, **_k: {"read": 3, "checked_at": "2026-11-29T10:00:00+00:00"})
    project = SimpleNamespace(name="shop", product=None)

    said = readable.what_the_role_reads(project, root)

    assert said["documents"] == {"count": 3, "at": "2026-11-29T10:00:00+00:00"}
    assert said["bundle"]["at"] == BUNDLE_AT
    assert said["bundle"]["missing"] == ["acme/api"]
    assert said["concepts"] == {"count": 1, "at": CONCEPT_AT}
    by_repo = {s["repo"]: s for s in said["sources"]}
    assert by_repo["acme/web"]["bundle_at"] == BUNDLE_AT and by_repo["acme/web"]["concepts"] == 1
    assert by_repo["acme/api"]["bundle_at"] is None and by_repo["acme/api"]["concepts"] == 0
    assert readable.missing_concepts(root) == ["acme/api"]


def test_an_unreadable_bundle_manifest_is_said_with_why_never_none(tmp_path: Path):
    from beeverforge.knowledge.okf import OKF_MANIFEST_FILE
    from beeverforge.product import readable

    root = _docs_root(tmp_path, "acme/web")
    home = _bundle(root, "acme/web")
    (home / OKF_MANIFEST_FILE).write_bytes(b"\xff\xfe: [not yaml")

    (source,) = readable.sources_read(root)

    assert source["bundle_at"] is None
    assert source["why"], source
    said = readable.what_the_role_reads(SimpleNamespace(name="shop", product=None), root)
    assert said["bundle"]["why"], said["bundle"]


def test_a_read_that_raised_gives_the_page_a_fixed_sentence_and_the_log_its_cause(
        tmp_path: Path, monkeypatch, caplog):
    """The exception's text — a path on the worker here — never reaches the product page: the
    read says one fixed sentence per item, and the cause goes to the log once."""
    from beeverforge.knowledge import okf
    from beeverforge.product import readable
    from beeverforge.product.documents import ingest

    root = _docs_root(tmp_path, "acme/web")
    _bundle(root, "acme/web")
    secret = "/srv/worker/secret-checkout/okf.yaml"

    def _raises(*_a, **_k):
        raise OSError(f"cannot open {secret}")

    monkeypatch.setattr(okf, "load_manifest", _raises)
    monkeypatch.setattr(okf, "read_concepts", _raises)
    monkeypatch.setattr(ingest, "overview", _raises)
    project = SimpleNamespace(name="shop", product=None)

    with caplog.at_level(logging.WARNING):
        first = readable.what_the_role_reads(project, root)
        second = readable.what_the_role_reads(project, root)

    for said in (first, second):
        assert secret not in repr(said), said
        assert "see the worker's log" in said["bundle"]["why"], said["bundle"]
        assert "see the worker's log" in said["documents"]["why"], said["documents"]
    logged = [r for r in caplog.records if secret in r.getMessage()]
    assert logged, "the cause must reach the worker's log"
    assert len({r.getMessage() for r in logged}) == len(logged), "each cause is logged once"


# ── the read behind the product page ────────────────────────────────────────────────────────────

def test_product_status_answers_what_the_role_can_read(tmp_path: Path, monkeypatch):
    from beeverforge import actions
    from beeverforge.actions import catalog
    from beeverforge.product.documents import ingest
    from tests import index_bed as bed

    root = _docs_root(tmp_path, "acme/web")
    proj = bed.project(tmp_path)
    ctx = SimpleNamespace(docs_path=str(root), corpus=None)
    module = SimpleNamespace(status_line=lambda: "ready", available=True, context=lambda: ctx)
    monkeypatch.setattr(catalog, "_product_module", lambda name, by=None: (module, proj, None))
    monkeypatch.setattr(ingest, "overview",
                        lambda key, **_k: {"read": 2, "checked_at": "2026-11-30T10:00:00+00:00"})
    by = actions.Actor(id="ana", display="Ana", via="panel", admin=True)

    out = asyncio.run(catalog._product_status(project=proj.name, by=by))

    read = out.data["readable"]
    assert read["documents"] == {"count": 2, "at": "2026-11-30T10:00:00+00:00"}
    assert read["bundle"]["at"] is None and read["concepts"]["at"] is None
    assert read["bundle"]["missing"] == ["acme/web"]


# ── doctor ──────────────────────────────────────────────────────────────────────────────────────

def _linked(monkeypatch, root: Path) -> SimpleNamespace:
    """A product project whose context resolves, active, to the checkout at `root`."""
    import beeverforge.product.loader as loader
    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext

    link = ProductLink(active=True, docs_repo="acme/context", kind="ok", reason="")
    monkeypatch.setattr(loader, "load_product_context",
                        lambda *a, **k: ProductContext(link=link, docs_path=str(root)))
    monkeypatch.setattr("beeverforge.doctor.load_manifest_quietly", lambda _p: None)
    return SimpleNamespace(name="shop", product=SimpleNamespace(enabled=True))


def test_the_doctor_line_notes_a_source_with_no_bundle_and_names_the_backfill(
        tmp_path: Path, monkeypatch):
    from beeverforge.doctor import knowledge_bundle_line

    project = _linked(monkeypatch, _docs_root(tmp_path, "acme/web"))

    ok, message, remedy = knowledge_bundle_line(project)

    assert ok is True, message
    assert "acme/web" in message
    assert "onboard_product_context" in remedy
    assert "beeverforge onboard shop --yes" in remedy


def test_a_product_with_no_bundle_stays_ready_with_the_backfill_as_a_note(tmp_path: Path,
                                                                           monkeypatch):
    """A product with no bundle can still run tickets, and one whose backfill pull request is not
    merged yet must not read NOT ready: the line passes, with the remedy as its note."""
    from beeverforge.doctor import diagnose, knowledge_bundle_line, verdict
    from tests.pinned_probes import a_fully_pinned_probe_set

    project = _linked(monkeypatch, _docs_root(tmp_path, "acme/web"))

    report = diagnose(a_fully_pinned_probe_set(
        knowledge_bundle=lambda: knowledge_bundle_line(project)))

    (line,) = [f for f in report.findings if f.check == "knowledge_bundle"]
    assert line.ok is True and line.remedy == ""
    assert "acme/web" in line.message
    assert "onboard_product_context" in line.note
    assert verdict(report, "shop").kind == "ok"


def test_the_doctor_line_is_green_naming_the_bundle_date_and_concepts(tmp_path: Path,
                                                                       monkeypatch):
    from beeverforge.doctor import knowledge_bundle_line

    root = _docs_root(tmp_path, "acme/web")
    _bundle(root, "acme/web")
    project = _linked(monkeypatch, root)

    ok, message, remedy = knowledge_bundle_line(project)

    assert ok is True, message
    assert "acme/web" in message and BUNDLE_AT in message and "1 concept" in message
    assert remedy == ""


def test_the_doctor_line_says_an_unreadable_bundle_manifest_as_such(tmp_path: Path, monkeypatch):
    from beeverforge.doctor import knowledge_bundle_line
    from beeverforge.knowledge.okf import OKF_MANIFEST_FILE

    root = _docs_root(tmp_path, "acme/web")
    home = _bundle(root, "acme/web")
    (home / OKF_MANIFEST_FILE).write_bytes(b"\xff\xfe: [not yaml")
    project = _linked(monkeypatch, root)

    ok, message, _remedy = knowledge_bundle_line(project)

    assert ok is True, message
    assert "could not be read" in message, message


def test_the_doctor_line_says_unreadable_sources_as_such_never_as_none_declared(
        tmp_path: Path, monkeypatch):
    """A `.beeverforge/product.yaml` that cannot be read is said as unreadable (ADR-0045), never
    as a product that declares no source."""
    from beeverforge.doctor import knowledge_bundle_line

    root = _docs_root(tmp_path, "acme/web")
    (root / ".beeverforge" / "product.yaml").write_bytes(b"\xff\xfe: [not yaml")
    project = _linked(monkeypatch, root)

    ok, message, _remedy = knowledge_bundle_line(project)

    assert ok is True, message
    assert "could not be read" in message, message
    assert "declares no source" not in message, message


def test_diagnose_reports_the_knowledge_bundle_line():
    from beeverforge.doctor import diagnose
    from tests.pinned_probes import a_fully_pinned_probe_set

    report = diagnose(a_fully_pinned_probe_set(
        knowledge_bundle=lambda: (True, "acme/web has no knowledge bundle", "run the backfill")))

    (line,) = [f for f in report.findings if f.check == "knowledge_bundle"]
    assert line.ok is True and line.note == "run the backfill"


def test_probes_for_wires_the_knowledge_bundle_line_only_for_a_product(tmp_path: Path):
    from beeverforge.doctor import probes_for
    from tests import index_bed as bed

    with_product = bed.project(tmp_path)
    without = with_product.model_copy(update={"product": None})

    assert getattr(probes_for(with_product), "knowledge_bundle", None) is not None
    assert getattr(probes_for(without), "knowledge_bundle", None) is None


# ── a read that failed is not a source with no concepts (the review of #866, ADR-0045) ──────────

def _source(repo: str, *, bundle: bool = True, concepts: int = 0, why: str = "") -> dict:
    return {"repo": repo, "bundle": bundle, "bundle_at": "2026-11-30" if bundle else None,
            "concepts": concepts, "concepts_at": None, "why": why}


def test_a_source_whose_concepts_could_not_be_read_is_not_counted_as_having_none():
    from beeverforge.product import readable

    unread = _source("acme/api", why=f"acme/api's concepts {readable.UNREAD}")
    empty = _source("acme/web")

    assert readable.lacking_concepts([unread, empty]) == ["acme/web"]


def test_doctor_says_a_source_it_could_not_read_as_unread_and_names_no_backfill(
        tmp_path: Path, monkeypatch):
    from beeverforge import doctor
    from beeverforge.product import readable

    unread = _source("acme/api", why=f"acme/api's concepts {readable.UNREAD}")
    monkeypatch.setattr(doctor, "_context_checkout", lambda _project: tmp_path)
    monkeypatch.setattr(readable, "declared_sources_read", lambda _docs: ([unread], ""))

    ok, said, note = doctor.knowledge_bundle_line(SimpleNamespace(name="shop"))

    assert ok is True
    assert "could not be read" in said, said
    assert "0 concept" not in said, said
    assert "onboard" not in note and "onboard" not in said, (said, note)
