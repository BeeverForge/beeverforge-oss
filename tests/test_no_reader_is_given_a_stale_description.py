"""No reader is handed a description that does not match the code it is looking at.

KNOWLEDGE OF THE CODE THAT IS OUT OF DATE IS WORSE THAN NONE. ADR-0052 D20 as first written kept a
stale description in the folder a reader opened and named it stale in a prompt section bounded at
fourteen lines; the reader opened the file. Now what the reader's own check finds stale or missing
is not in the view it reads, not linked from the index it opens, and one line per source, never
cut, says what was left out and which folders' code to read instead (`knowledge/reader_view.py`).

  1. the shared function, alone: what is left out, what is given, what is marked not verified,
     and the one line;
  2. the product owner's turn: its view holds only what matches, the flows included, the prompt
     says the line and no longer names each stale description, and the published context
     repository is untouched;
  3. the Tech Lead's pack, and the builder's lent material;
  4. the guard: a new reader of descriptions goes through the shared function.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.knowledge.bundle import compute_checksums
from beeverforge.knowledge.check import check_concepts
from beeverforge.knowledge.contracts import Concept, ConceptSource, OkfManifest
from beeverforge.knowledge.okf import OKF_INDEX_FILE, read_concepts, render_index, write_okf
from tests import test_capabilities_and_checks as po_turn
from tests import the_git_bed
from tests.test_capabilities_and_checks import FLOW_FILE, _commit, _move_billing, _Recording

ROOT = Path(__file__).resolve().parents[1]
#: The fixtures of the product owner's turn over three services, registered here as theirs are.
git_bed = the_git_bed.git_bed
bed = po_turn.bed
_the_prompt_that_pastes = po_turn._the_prompt_that_pastes


# ── a bundle and the code it describes ──────────────────────────────────────────────────────────

def _code(where: Path) -> Path:
    for rel, body in (("billing/rules.py", "def charge():\n    return 1\n"),
                      ("shipping/rates.py", "def rate():\n    return 1\n"),
                      ("refunds/core.py", "def refund():\n    return 1\n"),
                      ("legacy/old.py", "def old():\n    return 1\n")):
        (where / rel).parent.mkdir(parents=True, exist_ok=True)
        (where / rel).write_text(body, encoding="utf-8")
    return where


def _concept(title: str, path: str, fps: dict[str, str] | None, *, module: str = "",
             by: str = "machine:backfill") -> Concept:
    return Concept(type="policy", title=title, description=f"About {title.lower()}.",
                   generated_by=by, generated_at="2026-01-01T00:00:00+00:00", module=module,
                   sources=[ConceptSource(path=path, fingerprint=(fps or {}).get(path, ""))]
                   if path else [])


def _bundle(where: Path, code: Path) -> Path:
    """Five descriptions: billing and shipping fresh when written, refunds too, legacy with no
    fingerprint, and a note that cites no code."""
    fps = {c.file: c.sha256 for c in compute_checksums(code)}
    concepts = [_concept("Billing", "billing/rules.py", fps, module="billing"),
                _concept("Shipping", "shipping/rates.py", fps, module="shipping"),
                _concept("Refunds", "refunds/core.py", fps),
                _concept("Legacy", "legacy/old.py", None),
                _concept("A note", "", None, by="human:mara")]
    manifest = OkfManifest(source_commit="c1")
    write_okf(where, manifest=manifest, concepts=concepts)
    (where / OKF_INDEX_FILE).write_text(render_index(manifest, read_concepts(where)),
                                        encoding="utf-8")
    return where


def _moved(code: Path) -> None:
    """Shipping's bytes move; refunds' file is gone."""
    (code / "shipping" / "rates.py").write_text("def rate():\n    return 2\n", encoding="utf-8")
    (code / "refunds" / "core.py").unlink()


def _files(bundle: Path) -> set[str]:
    return {p.relative_to(bundle).as_posix() for p in (bundle / "concepts").rglob("*.md")}


def _links(index: Path) -> set[str]:
    return set(re.findall(r"\]\(([^)\s]+)\)", index.read_text(encoding="utf-8")))


# ── 1. the shared function ──────────────────────────────────────────────────────────────────────

def test_a_description_that_no_longer_matches_is_not_in_the_readers_copy(tmp_path):
    from beeverforge.knowledge.reader_view import reader_view

    code = _code(tmp_path / "code")
    bundle = _bundle(tmp_path / "bundle", code)
    _moved(code)

    view = reader_view(bundle, check_concepts(bundle, code), source="acme/app")

    assert _files(bundle) == {"concepts/policy/billing.md", "concepts/policy/legacy.md",
                              "concepts/policy/a-note.md"}
    assert _links(bundle / OKF_INDEX_FILE) == _files(bundle), "nothing links a file left out"
    assert sorted(view.left_out) == ["concepts/policy/refunds.md", "concepts/policy/shipping.md"]


def test_one_line_says_how_many_were_left_out_and_whose_code_to_read(tmp_path):
    from beeverforge.knowledge.reader_view import reader_view

    code = _code(tmp_path / "code")
    bundle = _bundle(tmp_path / "bundle", code)
    _moved(code)

    view = reader_view(bundle, check_concepts(bundle, code), source="acme/app")

    assert view.line() == ("2 of 5 descriptions of acme/app do not match its code and were left "
                           "out: read the code for these areas: `refunds/`, `shipping/`")


def test_a_description_with_no_fingerprint_is_given_and_marked_not_verified(tmp_path):
    """It cites code and nothing can say whether that code moved. Given, so what a person wrote
    about a file is not dropped with it; marked, so it never passes for checked."""
    from beeverforge.knowledge.reader_view import reader_view

    code = _code(tmp_path / "code")
    bundle = _bundle(tmp_path / "bundle", code)

    view = reader_view(bundle, check_concepts(bundle, code), source="acme/app")

    assert view.unverified == ("concepts/policy/legacy.md",)
    [line] = [x for x in (bundle / OKF_INDEX_FILE).read_text().splitlines() if "legacy.md" in x]
    assert "**not verified**" in line
    text = (bundle / "concepts" / "policy" / "legacy.md").read_text()
    assert text.startswith("---\n") and "> **Not verified against the code.**" in text
    assert read_concepts(bundle)[0].title, "the front matter still reads"
    [billing] = [x for x in (bundle / OKF_INDEX_FILE).read_text().splitlines() if "billing" in x]
    assert "not verified" not in billing


def test_a_fresh_bundle_is_given_whole_and_says_nothing(tmp_path):
    from beeverforge.knowledge.reader_view import reader_view

    code = _code(tmp_path / "code")
    bundle = _bundle(tmp_path / "bundle", code)
    before = (bundle / OKF_INDEX_FILE).read_text()

    view = reader_view(bundle, check_concepts(bundle, code), source="acme/app")

    assert view.line() == "" and view.left_out == ()
    assert len(_files(bundle)) == 5
    assert "billing.md" in before and "shipping.md" in (bundle / OKF_INDEX_FILE).read_text()


def test_a_source_the_reader_has_no_code_for_is_left_out_and_said(tmp_path):
    from beeverforge.knowledge.reader_view import reader_view

    code = _code(tmp_path / "code")
    bundle = _bundle(tmp_path / "bundle", code)

    view = reader_view(bundle, None, source="acme/web")

    assert _files(bundle) == {"concepts/policy/a-note.md"}, "only what cites no code is given"
    assert view.line() == ("the 4 descriptions of acme/web could not be checked against its code "
                           "here and were left out: read its code")



def test_a_copy_that_is_a_link_is_never_pruned_through(tmp_path):
    """A folder of the reader's copy that is a link points at a bundle another reader reads, or at
    the published one: removing a description through it would remove it there. The link goes,
    and nothing of it is given."""
    from beeverforge.knowledge.reader_view import reader_view

    code = _code(tmp_path / "code")
    published = _bundle(tmp_path / "published", code)
    whole = tmp_path / "copy" / "acme--app"
    whole.parent.mkdir()
    os.symlink(published, whole)
    part = tmp_path / "copy2"
    part.mkdir()
    os.symlink(published / "concepts", part / "concepts")

    for root in (whole, part):
        view = reader_view(root, check_concepts(published, code), source="acme/app")
        assert view.line() == ("the descriptions of acme/app could not be checked against its "
                               "code here and were left out: read its code"), view.line()
        assert not (root / "concepts").exists()
    assert len(_files(published)) == 5, "what it pointed at is kept"

# ── 2. the product owner's turn ─────────────────────────────────────────────────────────────────

def _view_docs(module) -> Path:
    return Path(module._combined) / "docs"


def test_the_product_owner_reads_only_what_matches_the_code_mounted_for_it(bed):
    _move_billing(bed)
    harness = _Recording()
    module = bed.module(agent=harness)
    module.answer("is the freight on the invoice?")
    prompt = harness.prompts[0]
    docs = _view_docs(module)
    billing = docs / ".okf" / "repos" / "quayside-billing"

    assert not (billing / "concepts" / "workflow" / "invoicing-a-placed-order.md").exists()
    assert "invoicing-a-placed-order.md" not in (billing / OKF_INDEX_FILE).read_text()
    assert ("- 1 of 1 descriptions of quayside-billing do not match its code and were left out: "
            "read the code for these areas: `billing/`") in prompt
    assert "'Invoicing a placed order' is STALE" not in prompt
    # the other sources' descriptions match their code, and are there
    assert (docs / ".okf" / "repos" / "quayside-orders" / "concepts" / "workflow"
            / "placing-an-order.md").is_file()


def test_a_session_reads_only_what_matches_the_code_copied_for_it(bed):
    from beeverforge.roles.running import lay_the_ground

    _move_billing(bed)
    module = bed.module(agent=_Recording())
    _sandbox, ground, said = lay_the_ground(module, module.project, "c-1")
    repos = ground / "docs" / ".okf" / "repos"

    assert not (repos / "quayside-billing" / "concepts" / "workflow"
                / "invoicing-a-placed-order.md").exists()
    assert "invoicing-a-placed-order.md" not in (
        repos / "quayside-billing" / OKF_INDEX_FILE).read_text()
    assert ("1 of 1 descriptions of quayside-billing do not match its code and were left out: "
            "read the code for these areas: `billing/`") in said
    assert (repos / "quayside-orders" / "concepts" / "workflow"
            / "placing-an-order.md").is_file()


def test_a_flow_that_no_longer_matches_is_out_of_the_view_its_index_and_flows_yaml(bed):
    from beeverforge.knowledge.flows import read_flows

    _move_billing(bed)
    harness = _Recording()
    module = bed.module(agent=harness)
    module.answer("is the freight on the invoice?")
    flows = _view_docs(module) / ".okf" / "flows"

    assert not (flows / FLOW_FILE).exists()
    assert FLOW_FILE not in (flows / OKF_INDEX_FILE).read_text()
    assert read_flows(flows).flows == []
    assert "the flow 'An order is invoiced the moment it is placed' is STALE" not in \
        harness.prompts[0]
    assert "of the flows across services do not match" in harness.prompts[0]


def test_the_published_context_repository_is_never_touched(bed):
    _move_billing(bed)
    bed.module(agent=_Recording()).answer("is the freight on the invoice?")

    published = bed.context / ".okf" / "repos" / "quayside-billing" / "concepts" / "workflow"
    assert (published / "invoicing-a-placed-order.md").is_file()
    status = subprocess.run(["git", "-C", str(bed.context), "status", "--porcelain"],
                            capture_output=True, text=True, check=True).stdout
    assert status == ""


def test_a_bundle_the_turn_did_not_check_is_not_in_its_view(bed):
    """A folder of `.okf/repos/` the product does not declare (a source since removed, a spelling
    the declaration does not match) had nothing of it checked, so nothing said it matched the code;
    it stayed in the view whole, every description in it one the role could open."""
    removed = bed.context / ".okf" / "repos" / "quayside-legacy"
    shutil.copytree(bed.context / ".okf" / "repos" / "quayside-billing", removed)
    _commit(bed.context, "a source since removed left its descriptions")
    harness = _Recording()
    module = bed.module(agent=harness)
    module.answer("is the freight on the invoice?")
    legacy = _view_docs(module) / ".okf" / "repos" / "quayside-legacy"

    assert not list(legacy.rglob("concepts/**/*.md")), "nothing unchecked is given"
    assert ("- the 1 descriptions of quayside-legacy could not be checked against its code here "
            "and were left out: read its code") in harness.prompts[0]
    assert (removed / "concepts" / "workflow" / "invoicing-a-placed-order.md").is_file()


def test_a_turn_that_cannot_have_a_view_of_its_own_reads_none_never_the_shared_one(
        bed, monkeypatch):
    """The shared directory holds every published description, the stale ones too, and nothing of
    it may be removed: other turns read it. A turn whose own view could not be made read it all
    the same, when nothing was withheld from its audience. Now it reads an empty view of its own
    and answers from its prompt."""
    from beeverforge.product import workspace

    _move_billing(bed)

    def broken(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(workspace, "turn_view", broken)
    module = bed.module(agent=_Recording())
    module.answer("is the freight on the invoice?")
    root = Path(module._combined)

    assert module._turn_view == str(root), "a view of its own"
    read = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]
    # what the turn writes for itself (its facts) and nothing of the context repository
    assert read and all(p.startswith(".beeverforge-facts-") for p in read), read
    assert not any(".okf" in p or "invoicing" in p for p in read)


def test_what_was_left_out_is_never_cut_by_the_blind_spots_bound():
    from beeverforge.product.role import ProductRole
    from beeverforge.product.sight import MAX_LINES

    withheld = [f"{n} of 9 descriptions of acme/s{n} do not match its code and were left out: "
                f"read the code for these areas: `a/`" for n in range(1, 6)]
    role = SimpleNamespace(sight=SimpleNamespace(blind=["x"] * MAX_LINES, left_out=40,
                                                 withheld=withheld))
    said = "\n".join(ProductRole._blind_spots_section(role))

    assert all(f"- {line}" in said for line in withheld)


def test_a_shared_view_is_never_pruned_and_its_stale_descriptions_are_still_named(tmp_path):
    """The degrade: a turn that could not have a view of its own reads the shared directory, which
    other turns read too. Nothing of it is removed; what is stale is named, as before."""
    from beeverforge.product.sight import look

    code = _code(tmp_path / "src" / "app")
    docs = tmp_path / "docs"
    bundle = _bundle(docs / ".okf" / "repos" / "acme--app", code)
    (docs / ".beeverforge").mkdir(parents=True)
    (docs / ".beeverforge" / "product.yaml").write_text(
        "product: acme\nsources:\n  - acme/app\n", encoding="utf-8")
    _moved(code)
    mount = SimpleNamespace(repo="acme/app", path="src/app", why="", own=True, left_out=())

    sight = look(docs_root=docs, root=tmp_path, mounts=[mount], docs_rel="docs", own=False)

    assert len(_files(bundle)) == 5
    assert any("'Shipping' is STALE" in line for line in sight.blind)
    assert sight.withheld == []


# ── 3. the Tech Lead's pack and the builder's material ──────────────────────────────────────────

def test_the_tech_lead_is_handed_only_what_matches_and_the_line(monkeypatch, tmp_path):
    from beeverforge.techlead import conversation
    from tests.test_a_fingerprint_gains_a_reader import _Project, _wire

    code = _code(tmp_path / "code")
    fetched = _bundle(tmp_path / "fetched" / ".okf" / "repos" / "acme--src", code)
    _moved(code)
    _wire(monkeypatch, fetched)

    got, gaps = conversation._bundle_for(_Project(), source=code)

    assert got == fetched
    assert "concepts/policy/shipping.md" not in _files(got)
    assert gaps == ["2 of 5 descriptions of acme/src do not match its code and were left out: "
                    "read the code for these areas: `refunds/`, `shipping/`"]


def _commit_all(repo: Path, message: str) -> None:
    for args in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "-c",
                                 "commit.gpgSign=false", "commit", "-qm", message]):
        subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)


def test_the_builder_is_lent_only_what_matches_its_code(git_bed, tmp_path, monkeypatch):
    from beeverforge.adapters.agent.base import product_section
    from beeverforge.runtime import product_material as pm
    from beeverforge.runtime.repo_cache import RepoCache
    from tests.a_product_with_its_context import (
        a_card,
        a_context_repository,
        a_project,
        the_forge_serves,
    )

    code = _code(tmp_path / "code")
    context = a_context_repository(git_bed, tmp_path / "context")
    _bundle(context.path / ".okf" / "repos" / "acme--shop", code)
    _bundle(context.path / ".okf" / "repos" / "acme--web", code)
    _commit_all(context.path, "the knowledge of two sources")
    the_forge_serves(monkeypatch, context.path)
    _moved(code)

    material = pm.lend(a_project(tmp_path), a_card(), cache=RepoCache(root=tmp_path / "cache"),
                       code=code, source="acme/shop")
    try:
        lent = material.host_dir / ".okf" / "repos"
        assert _files(lent / "acme--shop") == {"concepts/policy/billing.md",
                                               "concepts/policy/legacy.md",
                                               "concepts/policy/a-note.md"}
        assert _files(lent / "acme--web") == {"concepts/policy/a-note.md"}
        assert material.knowledge == [
            "2 of 5 descriptions of acme/shop do not match its code and were left out: read the "
            "code for these areas: `refunds/`, `shipping/`",
            "the 4 descriptions of acme/web could not be checked against its code here and were "
            "left out: read its code"]
        material.in_box = "/product"
        said = "\n".join(product_section(material.for_the_brief(), "n0nce"))
        assert all(line in said for line in material.knowledge)
    finally:
        pm.give_back(material)
    assert (context.path / ".okf" / "repos" / "acme--shop" / "concepts" / "policy"
            / "shipping.md").is_file(), "the context repository itself is untouched"


# ── 4. the guard ────────────────────────────────────────────────────────────────────────────────

#: What reads a bundle's descriptions, or fetches one.
_READS = re.compile(r"\b(read_concepts|parse_concept|read_flows|fetch_bundle|"
                    r"fetch_published_bundle|bundles_of|check_concepts|check_across)\(")

#: The modules that hand descriptions to a reader, which go through `reader_view`.
READERS = {
    "beeverforge/product/sight.py": "the product owner's turn view",
    "beeverforge/techlead/conversation.py": "the Tech Lead's pack",
    "beeverforge/runtime/product_material.py": "the material lent to a builder's run",
}

#: Every other module that reads descriptions, and why none of it reaches a reader unchecked.
NOT_READERS = {
    "beeverforge/knowledge/okf.py": "defines the reading",
    "beeverforge/knowledge/check.py": "the check itself",
    "beeverforge/knowledge/corrections.py": "finds the concept a person names; hands no reader its "
                                            "text",
    "beeverforge/knowledge/reader_view.py": "the shared function",
    "beeverforge/knowledge/identity.py": "a writer: what a round removes and authors",
    "beeverforge/knowledge/gaps.py": "a writer: retires an answered question",
    "beeverforge/knowledge/flows.py": "a writer: observes the flows for the publish",
    "beeverforge/knowledge/gate.py": "a judge: a verdict per changed file, a stale citation is "
                                     "said as stale",
    "beeverforge/knowledge/pipeline.py": "defines the fetch",
    "beeverforge/knowledge/system/refresh.py": "a writer: the system layer's publish",
    "beeverforge/onboarding/renew.py": "a writer",
    "beeverforge/onboarding/cover.py": "a writer",
    "beeverforge/onboarding/onboard.py": "a writer",
    "beeverforge/orchestrator/machine.py": "the knowledge gate's fetch, judged by `gate.judge`",
    "beeverforge/cli.py": "`knowledge check`: the check's verdicts, for an operator",
    "beeverforge/runtime/temporal/activities.py":
        "writers, a count, and a gather that posts only what it just authored: a file judged "
        "`no-concept` is cited by no earlier description",
    "beeverforge/product/readable.py": "a count of what is published, for the operators' pages",
    "beeverforge/product/reading.py": "bounds a reply against the bundles of the turn's view, "
                                      "which `sight.look` pruned",
    "beeverforge/product/capabilities.py": "reads `sight.bundles`, the turn's view `sight.look` "
                                           "pruned",
    "beeverforge/product/chain.py": "reads `sight.bundles` and `sight.flows`, the turn's view "
                                    "`sight.look` pruned",
    "beeverforge/product/module.py": "a person's confirmation writes a flow as a capability; the "
                                     "turn's sight is `sight.look`'s",
}


@pytest.mark.whole_tree
def test_every_reader_of_descriptions_goes_through_the_shared_function():
    """A new module that reads a bundle's descriptions is either a reader, and calls
    `reader_view`, or says here why nothing of what it reads reaches a reader unchecked."""
    found = {p.relative_to(ROOT).as_posix() for p in (ROOT / "beeverforge").rglob("*.py")
             if _READS.search(p.read_text(encoding="utf-8"))}
    unexplained = sorted(found - set(READERS) - set(NOT_READERS))
    assert not unexplained, f"read descriptions without `reader_view`: {unexplained}"
    for module, what in READERS.items():
        assert "reader_view(" in (ROOT / module).read_text(encoding="utf-8"), \
            f"{what} ({module}) is handed descriptions without `reader_view`"
    stale_names = sorted(set(NOT_READERS) - found)
    assert not stale_names, f"listed and no longer reading descriptions: {stale_names}"
