"""A NEW project keeps its design records in its product's context repository from its first day.

Decided by the product's architect and the operator: design records are product documents. `records
move` takes an existing project's records there; THE GAP WAS THE OTHER DOOR. Onboarding a new
project wrote `docs: constraints: docs/adr/**` into the code repository's manifest
(`onboarding/starter.py`), so every new project began with its records declared where they must not
live, and the next `records move` was the same work again. And a new context repository had no
records folder, which is the ONE SWITCH of where a card's record is delivered
(`product/delivery.py`), so a record card of a brand-new project was still built as code.

What is held, through the real onboarding of a real (temporary) code repository and context
repository and through the real `delivery_of`:

- `project init` on a project with a context repository writes `docs: records: context` and NO
  records folder of the code repository, says so in one line, and seeds the context repository with
  its `design-records/` folder;
- a project WITHOUT one keeps `constraints: docs/adr/**`, and says that in one line;
- `onboard` proposes the same manifest for a repository that has none (a context repository
  declared, or one about to be created), writes nothing about records for a project that skips it,
  and the context half proposes the records folder only when the manifest it came with said
  `records: context`;
- a card that asks for a design record, on such a project, is delivered into the context
  repository's `design-records/`, beside the last record there, and nothing reaches the code
  repository; the builder is told to number it after the last one.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "tests")
import one_machine as om  # noqa: E402

from tests import the_git_bed  # noqa: E402

git_bed = the_git_bed.git_bed

from beeverforge.contracts.product import ProductConfig  # noqa: E402
from beeverforge.contracts.project import Project, ProviderRef  # noqa: E402
from beeverforge.onboarding import onboard as ob  # noqa: E402
from tests.test_onboard_builds_the_context_too import _bare  # noqa: E402
from tests.test_onboard_proposes_a_measured_setup import _origin, wired  # noqa: E402, F401

RECORDS = "design-records"
IN_CODE = "docs/adr/**"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


def _the_manifest(text: str, tmp_path: Path):
    """The manifest as the platform reads it back — the real loader, not a yaml parse."""
    from beeverforge import namespace
    from beeverforge.loader import load_manifest

    root = tmp_path / "read-back"
    (root / namespace.DIR).mkdir(parents=True, exist_ok=True)
    (root / namespace.MANIFEST).write_text(text)
    return load_manifest(Project(name="novo", repo_path=str(root),
                                 tracker=ProviderRef(kind="github", repo="o/r")))


def _held(bare: Path, rev: str = "main") -> list[str]:
    return _git(bare, "ls-tree", "-r", "--name-only", rev).split()


# ── 1. `project init`: the starter ─────────────────────────────────────────────────────────────

def test_init_with_a_context_repository_declares_the_records_there_and_none_in_the_code(
        tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    repo = om.a_repository(tmp_path)
    om.a_deployment(tmp_path, monkeypatch=monkeypatch)

    code, out = om.cli("project", "init", "myapp", str(repo))

    assert code == 0, out
    from beeverforge import namespace

    manifest = _the_manifest((repo / namespace.MANIFEST).read_text(), tmp_path)
    assert manifest.docs.records == "context"
    assert manifest.docs.constraints is None, "a records folder is declared in the code repository"
    from beeverforge.policy.conformance import floor_reason

    assert floor_reason(manifest) is None, "the starter is refused by the floor it must pass"
    # ONE LINE SAYS WHERE THE RECORDS GO
    said = [ln for ln in out.splitlines() if "design records" in ln]
    assert len(said) == 1 and "context repository" in said[0], out


def test_init_seeds_the_context_repository_with_the_folder_that_switches_a_record_card_over(
        tmp_path, monkeypatch):
    """THE ONE SWITCH of where a record is delivered is the folder's presence (`records_dir_in`)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    repo = om.a_repository(tmp_path)
    om.a_deployment(tmp_path, monkeypatch=monkeypatch)
    assert om.cli("project", "init", "myapp", str(repo))[0] == 0
    bare = tmp_path / ".beeverforge" / "context" / "myapp-context.git"

    assert f"{RECORDS}/.gitkeep" in _held(bare)
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(bare), str(clone)], check=True)
    from beeverforge.runtime.product_material import records_dir_in

    assert records_dir_in(clone) == RECORDS


def test_init_again_adds_nothing_and_says_the_manifest_is_there(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    repo = om.a_repository(tmp_path)
    om.a_deployment(tmp_path, monkeypatch=monkeypatch)
    assert om.cli("project", "init", "myapp", str(repo))[0] == 0
    before = (repo / ".beeverforge" / "project.yaml").read_text()
    bare = tmp_path / ".beeverforge" / "context" / "myapp-context.git"
    head = _git(bare, "rev-parse", "main")

    code, out = om.cli("project", "init", "myapp", str(repo))

    assert code == 0, out
    assert (repo / ".beeverforge" / "project.yaml").read_text() == before
    assert _git(bare, "rev-parse", "main") == head


def test_a_checkout_whose_registry_names_a_context_repository_gets_the_same_manifest(
        tmp_path, git_bed):
    from beeverforge.actions.catalog import _the_manifest_step

    checkout = tmp_path / "code"
    the_git_bed.a_card_repository(git_bed, checkout)
    project = Project(name="acme", repo_path=str(checkout),
                      product=ProductConfig(docs_repo="acme/acme-context"))

    step, _branch = _the_manifest_step(project, local=False)

    assert step["state"] == "done", step
    manifest = _the_manifest((checkout / ".beeverforge" / "project.yaml").read_text(), tmp_path)
    assert manifest.docs.records == "context" and manifest.docs.constraints is None
    assert step["said"].count("design records") == 1 and "context repository" in step["said"]


def test_a_project_without_a_context_repository_keeps_its_records_in_the_code_as_today(
        tmp_path, git_bed):
    from beeverforge.actions.catalog import _the_manifest_step

    checkout = tmp_path / "code"
    the_git_bed.a_card_repository(git_bed, checkout)

    step, _branch = _the_manifest_step(Project(name="acme", repo_path=str(checkout)), local=False)

    assert step["state"] == "done", step
    manifest = _the_manifest((checkout / ".beeverforge" / "project.yaml").read_text(), tmp_path)
    assert manifest.docs.constraints == IN_CODE and manifest.docs.records is None
    # SAID IN ONE LINE, so nobody reads the absence as an oversight
    assert step["said"].count("design records") == 1, step["said"]
    assert "no context repository" in step["said"] and "this repository" in step["said"]


def test_a_manifest_that_is_already_there_is_never_rewritten_to_say_either(tmp_path, git_bed):
    from beeverforge.actions.catalog import _the_manifest_step

    checkout = tmp_path / "code"
    the_git_bed.a_card_repository(git_bed, checkout)
    (checkout / ".beeverforge").mkdir(parents=True)
    (checkout / ".beeverforge" / "project.yaml").write_text("version: 1\n")
    project = Project(name="acme", repo_path=str(checkout),
                      product=ProductConfig(docs_repo="acme/acme-context"))

    step, _branch = _the_manifest_step(project, local=False)

    assert step["state"] == "already"
    assert (checkout / ".beeverforge" / "project.yaml").read_text() == "version: 1\n"


# ── 2. `onboard`: the manifest it proposes, and the context's records folder ───────────────────

def _project(docs_repo: str = "") -> Project:
    return Project(name="dsk", repo_path="https://github.com/acme/api.git",
                   tracker=ProviderRef(kind="github", repo="acme/api"),
                   forge=ProviderRef(kind="github", repo="acme/api"),
                   product=ProductConfig(docs_repo=docs_repo) if docs_repo else None)


def _proposed(bare: Path, branch: str = "beeverforge/onboard") -> str:
    return _git(bare, "show", f"{branch}:.beeverforge/project.yaml")


def test_onboard_proposes_the_manifest_with_the_records_in_the_context(tmp_path, wired):  # noqa: F811
    origins, forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api")

    out = ob.onboard_source_repo(_project("acme/dsk-context"), "acme/api")

    assert out.ok, out.detail
    manifest = _the_manifest(_proposed(origins["acme/api"]), tmp_path)
    assert manifest.docs.records == "context" and manifest.docs.constraints is None
    assert out.records_in_context
    assert "design records" in forge.opened[0]["body"], "the reviewer is not told where they go"


def test_onboard_expecting_a_context_repository_it_is_about_to_create_proposes_the_same(
        tmp_path, wired):  # noqa: F811
    origins, _forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api")

    out = ob.onboard_source_repo(_project(), "acme/api", context_expected=True)

    assert out.ok, out.detail
    assert _the_manifest(_proposed(origins["acme/api"]), tmp_path).docs.records == "context"


def test_onboard_with_no_context_repository_declares_no_records_and_says_so_in_one_line(
        tmp_path, wired):  # noqa: F811
    origins, _forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api")
    heard: list[tuple[str, str]] = []

    out = ob.onboard_source_repo(_project(), "acme/api", context_expected=False,
                                 stream=lambda kind, text: heard.append((kind, text)))

    assert out.ok, out.detail
    manifest = _the_manifest(_proposed(origins["acme/api"]), tmp_path)
    assert manifest.docs.records is None and not out.records_in_context
    lines = [t for _k, t in heard if "design records" in t]
    assert len(lines) == 1 and "no context repository" in lines[0], heard


def test_onboard_never_edits_a_manifest_the_repository_already_declares(tmp_path, wired):  # noqa: F811
    origins, forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api", with_manifest=True)

    out = ob.onboard_source_repo(_project("acme/dsk-context"), "acme/api")

    assert out.manifest_already_there and not out.records_in_context
    assert "beeverforge/onboard" not in _git(origins["acme/api"], "branch", "--list",
                                             "--format=%(refname:short)"), "re-proposed"
    assert not forge.opened or "design records" not in forge.opened[0]["body"]


def test_onboard_the_product_hands_the_context_half_the_word_of_the_manifests(tmp_path, wired,  # noqa: F811
                                                                              monkeypatch):
    """The context half proposes the records folder when a manifest it came with said
    `records: context` — through the real `onboard_the_product`, both repositories real."""
    origins, forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api")
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx", seed={"README.md": "docs live here\n"})
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    def _never_created(name):
        raise AssertionError("a context repository was declared; none is created")

    document = ob.onboard_the_product(_project("acme/dsk-context"), repos=["acme/api"],
                                      create_context=_never_created)

    assert document["ok"], document["detail"]
    ctx = origins["acme/dsk-context"]
    assert f"{RECORDS}/.gitkeep" in _held(ctx, "beeverforge/onboard-dsk")
    assert _the_manifest(_proposed(origins["acme/api"]), tmp_path).docs.records == "context"


def test_onboard_the_product_with_no_context_proposes_no_records_folder_anywhere(
        tmp_path, wired):  # noqa: F811
    origins, _forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api")

    document = ob.onboard_the_product(_project(), repos=["acme/api"], skip_context=True,
                                      create_context=lambda name: None)

    assert document["ok"], document["detail"]
    assert _the_manifest(_proposed(origins["acme/api"]), tmp_path).docs.records is None


def test_the_context_half_without_the_word_proposes_no_records_folder(tmp_path, wired):  # noqa: F811
    """A project whose records are still in its code repository must not gain the folder — the
    folder is what switches a record card to documents, and a record card would then split them."""
    origins, _forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api", with_manifest=True)
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx", seed={"README.md": "docs live here\n"})

    out = ob.onboard_product_context(_project("acme/dsk-context"), sources=["acme/api"])

    assert out.ok, out.detail
    assert not any(p.startswith(f"{RECORDS}/")
                   for p in _held(origins["acme/dsk-context"], "beeverforge/onboard-dsk"))


# ── 3. a record card of such a project is delivered into the context repository ────────────────

def _a_record_card():
    from beeverforge.contracts.ticket import Ticket

    return Ticket(id="#7", title="ADR proposal: cache the prices",
                  objective="Write the design record for the price cache.", repo="acme/dsk")


def test_a_record_card_of_a_new_project_is_delivered_into_its_context_records_folder(
        tmp_path, monkeypatch):
    """The whole road, real: the project is initialised; its context repository holds two records;
    the card is decided by the real `delivery_of` from what the run is lent; the builder's brief
    says the next number; the filed record lands beside the last one and the code repository gets
    nothing."""
    from beeverforge.adapters.agent.base import DocumentsDelivery, delivery_section
    from beeverforge.contracts.ticket import DOCUMENTS
    from beeverforge.product import authoring, records
    from beeverforge.product.delivery import OUTBOX, delivery_of
    from beeverforge.runtime.product_material import records_dir_in

    monkeypatch.setenv("HOME", str(tmp_path))
    repo = om.a_repository(tmp_path)
    om.a_deployment(tmp_path, monkeypatch=monkeypatch)
    assert om.cli("project", "init", "myapp", str(repo))[0] == 0
    bare = tmp_path / ".beeverforge" / "context" / "myapp-context.git"
    code_head = _git(repo, "rev-parse", "HEAD")

    def _read() -> Path:
        clone = tmp_path / f"read-{len(list(tmp_path.glob('read-*')))}"
        subprocess.run(["git", "clone", "-q", str(bare), str(clone)], check=True)
        return clone

    # the first two records of the product, filed as the factory files a delivered document
    first = authoring.file_delivered_documents(
        docs_repo="myapp-context", clone_url=str(bare), base="main", message="records 1-2",
        documents={f"{RECORDS}/0001-use-a-store.md": "# ADR-0001: Use a store\n",
                   f"{RECORDS}/0002-orders-are-never-deleted.md": "# ADR-0002: Orders stay\n"})
    assert first.ok, first.detail

    clone = _read()
    folder = records_dir_in(clone)
    decided = delivery_of(_a_record_card(), context=True, records_dir=folder)
    assert decided.kind == DOCUMENTS and decided.records_dir == RECORDS, decided

    listed, _unread = records.listing(clone, folder)
    last = max(r.number for r in listed)
    assert last == 2
    brief = "\n".join(delivery_section(DocumentsDelivery(
        kind=decided.kind, why=decided.why, repo="myapp-context", records_dir=decided.records_dir,
        outbox=OUTBOX, named=list(decided.named))))
    assert f"{OUTBOX}/{RECORDS}/<number>-<title>.md" in brief and "next free number" in brief

    filed = authoring.file_delivered_documents(
        docs_repo="myapp-context", clone_url=str(bare), base="main", message="the price cache",
        documents={f"{RECORDS}/{last + 1:04d}-the-price-cache.md": "# ADR-0003: Price cache\n"})
    assert filed.ok, filed.detail
    assert f"{RECORDS}/0003-the-price-cache.md" in _held(bare)
    assert _git(repo, "rev-parse", "HEAD") == code_head, "the code repository was written"
    assert not (repo / "docs" / "adr").exists()


def test_a_record_card_is_code_while_the_context_repository_has_no_records_folder(tmp_path):
    """THE GAP, as it was: no folder, no switch — the card ran as a pull request on the code."""
    from beeverforge.contracts.ticket import CODE
    from beeverforge.product.delivery import delivery_of
    from beeverforge.runtime.product_material import records_dir_in

    bare = _bare(tmp_path, "ctx", seed={".beeverforge/product.yaml": "product: dsk\n"})
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(bare), str(clone)], check=True)

    folder = records_dir_in(clone)

    assert folder == ""
    assert delivery_of(_a_record_card(), context=True, records_dir=folder).kind == CODE


def test_onboard_the_product_with_a_declared_manifest_hands_the_context_half_no_word(
        tmp_path, wired, monkeypatch):  # noqa: F811
    """The repository declared its manifest itself, so nothing was proposed about records: the
    context half, run for real in the same onboarding, proposes no folder either."""
    origins, _forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api", with_manifest=True)
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx", seed={"README.md": "docs live here\n"})
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    document = ob.onboard_the_product(_project("acme/dsk-context"), repos=["acme/api"],
                                      create_context=lambda name: None)

    assert document["ok"], document["detail"]
    assert not any(p.startswith(f"{RECORDS}/")
                   for p in _held(origins["acme/dsk-context"], "beeverforge/onboard-dsk"))


def test_a_records_folder_the_context_already_has_is_left_as_it_is(tmp_path, wired):  # noqa: F811
    origins, _forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api")
    origins["acme/dsk-context"] = _bare(
        tmp_path, "ctx", seed={f"{RECORDS}/0001-a-store.md": "# ADR-0001\n",
                               "README.md": "docs live here\n"})

    out = ob.onboard_product_context(_project("acme/dsk-context"), sources=["acme/api"],
                                     records_folder=True)

    assert out.ok, out.detail
    held = _held(origins["acme/dsk-context"], "beeverforge/onboard-dsk")
    assert f"{RECORDS}/0001-a-store.md" in held and f"{RECORDS}/.gitkeep" not in held
