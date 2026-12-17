"""A module has ONE machine-written description, and re-describing it removes the ones it replaces.

SEEN ON A DEPLOYMENT. A source repository of about forty modules held 311 descriptions, the same
module described up to nine times under nine titles ("Browser end-to-end tests (Playwright)",
"... acceptance tests (Playwright)", "... journeys (Playwright)"), and the count grew by five to
seven every round for weeks. The identity of a concept was `(type, title)`, both chosen by the
model each time: re-authoring a module almost always landed on a NEW file, the old one stayed,
stale, and the renewal counted it as a gap whose module it authored again the next round — for
ever, an agent pass each time.

So the identity is the MODULE, recorded by the platform when a machine writes the description and
derived from the sources (longest prefix, the renewal's own rule) for one written before. When a
round writes a module again, the machine-written descriptions it replaces go in the same publish;
a person's, another module's, and anything whose module could not be told stay; and nothing at all
goes when the authoring of that module failed. A module already described afresh is not authored
again: its stale older duplicates are dropped with no agent pass.

The fixtures are real repositories and the real writers, as in the renewal's own tests.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from beeverforge.knowledge.bundle import compute_checksums
from beeverforge.knowledge.contracts import Concept, ConceptSource, OkfManifest
from beeverforge.knowledge.okf import (
    OKF_INDEX_FILE,
    parse_concept,
    read_concepts,
    read_manifest,
    render_concept,
    write_okf,
)
from beeverforge.onboarding import onboard
from beeverforge.onboarding.renew import STALE_GAP, renew_concepts

_PROJECT = SimpleNamespace(name="podbeam", language=None)
_OLD = "2026-01-01T00:00:00+00:00"
_LATER = "2026-02-01T00:00:00+00:00"
_NOW = "2026-03-01T00:00:00+00:00"


def _repo(tmp_path: Path) -> Path:
    """Two modules, `billing` and `shipping`, two lines each so a citation of line 2 anchors."""
    src = tmp_path / "src"
    for module, body in (("billing", "def charge():\n    return 1\n"),
                         ("shipping", "def ship():\n    return 1\n")):
        (src / module).mkdir(parents=True)
        (src / module / "__init__.py").write_text(f'"""{module}."""\n', encoding="utf-8")
        (src / module / "rules.py").write_text(body, encoding="utf-8")
    return src


def _fps(repo: Path) -> dict[str, str]:
    return {c.file: c.sha256 for c in compute_checksums(repo)}


def _machine(title: str, *paths: str, fps: dict[str, str], module: str = "",
             at: str = _OLD, kind: str = "service", status: str = "draft",
             by: str = "machine:backfill") -> Concept:
    return Concept(type=kind, title=title, status=status, generated_by=by, generated_at=at,
                   module=module, what_it_does=f"{title}, as it was read.",
                   sources=[ConceptSource(path=p, fingerprint=fps.get(p, ""), commit="c1")
                            for p in paths])


def _bundle(tmp_path: Path, concepts: list[Concept]) -> Path:
    bundle = tmp_path / "bundle"
    write_okf(bundle, manifest=OkfManifest(source_commit="c1", generated_at=_OLD),
              concepts=concepts)
    return bundle


def _files(bundle: Path) -> list[str]:
    return sorted(p.relative_to(bundle).as_posix() for p in (bundle / "concepts").rglob("*.md"))


def _harness(monkeypatch, answers, budget: int = 5) -> list[str]:
    """The backfill's seams, faked where the renewal imports them; `answers` maps a module path to
    the JSON the agent returns for it (None: the agent's answer cannot be read)."""
    asked: list[str] = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        module = prompt.split("`", 2)[1]
        answer = answers.get(module)
        return json.dumps(answer) if answer is not None else "I would rather not."

    monkeypatch.setattr(onboard, "semantic_pass_for",
                        lambda project, source: (ask, "fake-harness"))
    monkeypatch.setattr(onboard, "_concept_budget", lambda project, source: budget)
    return asked


def _no_harness(monkeypatch) -> None:
    monkeypatch.setattr(onboard, "semantic_pass_for",
                        lambda project, source: (None, "no harness on this machine"))
    monkeypatch.setattr(onboard, "_concept_budget", lambda project, source: 5)


def _about(module: str, title: str, kind: str = "service") -> dict:
    return {"type": kind, "title": title, "what_it_does": f"{title}, read today.",
            "business_rules": [{"text": "it returns", "cites": [f"{module}/rules.py:2"]}]}


# ── the identity is recorded, never chosen ──────────────────────────────────────────────────────

def test_a_description_records_the_module_it_describes_and_reads_it_back(tmp_path):
    from beeverforge.onboarding.concepts import propose_concepts
    from beeverforge.onboarding.context import RepoSurvey, SurveyedModule

    repo = _repo(tmp_path)
    survey = RepoSurvey(repo=str(repo), modules=[SurveyedModule(
        name="billing", path="billing", purpose="billing", purpose_is_folder_name=True, files=2)])

    [concept], _ = propose_concepts(survey, ask=lambda _p: json.dumps(
        _about("billing", "Charging, as the model names it today")), budget=1)

    assert concept.module == "billing", "the module is the platform's word, not the model's"
    back = parse_concept(render_concept(concept))
    assert back is not None and back.module == "billing"


def test_a_concept_written_before_the_module_was_recorded_reads_with_none():
    text = "---\ntype: service\ntitle: Old\nstatus: draft\n---\n# Old\n"

    assert parse_concept(text).module == ""


# ── a rewrite replaces what it rewrote, and nothing else ────────────────────────────────────────

def test_rewriting_a_module_removes_its_older_machine_descriptions_whatever_their_title(
        tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Browser tests (Playwright)", "billing/rules.py", fps=fps, kind="test-suite"),
        _machine("Browser journeys (Playwright)", "billing/rules.py", fps=fps, at=_LATER),
        _machine("Shipping", "shipping/rules.py", fps=fps),
        _machine("What the requester established", "billing/rules.py", fps=fps,
                 by="human:ana", kind="policy"),
    ])
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    asked = _harness(monkeypatch, {"billing": _about("billing", "Acceptance specs (Playwright)")})

    got = renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert len(asked) == 1, "one module moved, one pass"
    titles = sorted(c.title for c in read_concepts(bundle))
    assert titles == ["Acceptance specs (Playwright)", "Shipping",
                      "What the requester established"], titles
    assert got.removed == 2 and got.wrote
    [new] = [c for c in read_concepts(bundle) if c.title.startswith("Acceptance")]
    assert new.module == "billing"
    assert not [g for g in read_manifest(bundle).gaps if g.kind == STALE_GAP
                and "Playwright" in g.detail]


def test_nothing_is_removed_when_the_authoring_of_the_module_fails(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Billing", "billing/rules.py", fps=fps, module="billing"),
        _machine("Billing again", "billing/rules.py", fps=fps, module="billing", at=_LATER)])
    before = _files(bundle)
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    _harness(monkeypatch, {"billing": None})

    got = renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert _files(bundle) == before, "a refused authoring must never become data loss"
    assert got.removed == 0 and got.rewritten == 0 and got.left == 2


def test_nothing_is_removed_when_there_is_no_agent(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [_machine("Billing", "billing/rules.py", fps=fps)])
    before = _files(bundle)
    (repo / "billing" / "rules.py").write_text("changed\n", encoding="utf-8")
    _no_harness(monkeypatch)

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert _files(bundle) == before


def test_a_module_the_round_did_not_reach_keeps_its_descriptions(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [_machine("Billing", "billing/rules.py", fps=fps),
                                _machine("Shipping", "shipping/rules.py", fps=fps)])
    for module in ("billing", "shipping"):
        (repo / module / "rules.py").write_text("def f():\n    return 9\n", encoding="utf-8")
    _harness(monkeypatch, {"billing": _about("billing", "Charging"),
                           "shipping": _about("shipping", "Dispatch")}, budget=1)

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert sorted(c.title for c in read_concepts(bundle)) == ["Charging", "Shipping"]


def test_a_rewrite_never_overwrites_a_file_that_is_not_its_own(tmp_path, monkeypatch):
    """The old writer put a rewrite on the path its type and title give, whoever's file was there:
    a person's description that happened to share the title was overwritten in silence."""
    repo = _repo(tmp_path)
    fps = _fps(repo)
    person = _machine("Billing", "billing/rules.py", fps=fps, by="human:ana", kind="service")
    bundle = _bundle(tmp_path, [person,
                                _machine("Billing (old)", "billing/rules.py", fps=fps)])
    mine = (bundle / "concepts" / "service" / "billing.md").read_text(encoding="utf-8")
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    _harness(monkeypatch, {"billing": _about("billing", "Billing")})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert (bundle / "concepts" / "service" / "billing.md").read_text(encoding="utf-8") == mine
    assert "concepts/service/billing-2.md" in _files(bundle)
    assert "concepts/service/billing-old.md" not in _files(bundle)


def test_a_rewrite_with_the_title_it_had_lands_on_its_own_file(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [_machine("Billing", "billing/rules.py", fps=fps)])
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    _harness(monkeypatch, {"billing": _about("billing", "Billing")})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert _files(bundle) == ["concepts/service/billing.md"]
    assert "read today" in (bundle / "concepts/service/billing.md").read_text(encoding="utf-8")


# ── an older description: placed by its sources, and kept when it cannot be told ───────────────

def test_an_older_description_of_several_modules_is_kept_while_it_still_holds(tmp_path,
                                                                             monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Billing", "billing/rules.py", fps=fps),
        _machine("Both", "billing/__init__.py", "shipping/rules.py", fps=fps)])
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    _harness(monkeypatch, {"billing": _about("billing", "Charging")})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert sorted(c.title for c in read_concepts(bundle)) == ["Both", "Charging"]


def test_a_stale_older_description_of_several_modules_goes_once_each_is_described_afresh(
        tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [_machine("Both", "billing/rules.py", "shipping/rules.py",
                                         fps=fps)])
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    asked = _harness(monkeypatch, {"billing": _about("billing", "Charging"),
                                   "shipping": _about("shipping", "Dispatch")}, budget=1)

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)
    assert "Both" in {c.title for c in read_concepts(bundle)}, (
        "one of its two modules is described afresh: which one it described cannot be told yet")

    renew_concepts(_PROJECT, bundle, repo, commit="c3", generated_at="2026-03-02T00:00:00+00:00")

    assert sorted(c.title for c in read_concepts(bundle)) == ["Charging", "Dispatch"]
    assert len(asked) == 2


# ── a module described afresh is not authored again ─────────────────────────────────────────────

def test_stale_duplicates_of_a_module_described_afresh_go_with_no_agent_pass(tmp_path,
                                                                           monkeypatch):
    repo = _repo(tmp_path)
    old = _fps(repo)
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    now = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Billing (one)", "billing/rules.py", fps=old),
        _machine("Billing (two)", "billing/rules.py", fps=old, module="billing", at=_LATER),
        _machine("Billing today", "billing/rules.py", fps=now, module="billing", at=_NOW)])
    asked = _harness(monkeypatch, {"billing": _about("billing", "Should not be asked")})

    got = renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert asked == [], "a module whose newest description is fresh costs no agent pass"
    assert [c.title for c in read_concepts(bundle)] == ["Billing today"]
    assert got.removed == 2 and got.wrote
    assert not [g for g in read_manifest(bundle).gaps if g.kind == STALE_GAP]


def test_a_persons_stale_description_costs_one_pass_and_not_one_every_round(tmp_path,
                                                                           monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [_machine("What the requester established", "billing/rules.py",
                                         fps=fps, by="human:ana", kind="policy")])
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    asked = _harness(monkeypatch, {"billing": _about("billing", "Charging")})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)
    renew_concepts(_PROJECT, bundle, repo, commit="c3", generated_at="2026-03-02T00:00:00+00:00")

    assert len(asked) == 1
    assert sorted(c.title for c in read_concepts(bundle)) == [
        "Charging", "What the requester established"], "a person's word is never removed"
    [gap] = [g for g in read_manifest(bundle).gaps if g.kind == STALE_GAP]
    assert "person" in gap.detail


def test_a_verified_description_is_never_removed(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [_machine("Billing", "billing/rules.py", fps=fps,
                                         module="billing", status="stable")])
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    _harness(monkeypatch, {"billing": _about("billing", "Charging")})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert sorted(c.title for c in read_concepts(bundle)) == ["Billing", "Charging"]


# ── nothing points at a removed file ────────────────────────────────────────────────────────────

def test_the_index_and_the_manifest_name_only_what_is_there(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Billing (one)", "billing/rules.py", fps=fps, kind="test-suite"),
        _machine("Billing (two)", "billing/rules.py", fps=fps, kind="test-suite", at=_LATER)])
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    _harness(monkeypatch, {"billing": _about("billing", "Charging")})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    index = (bundle / OKF_INDEX_FILE).read_text(encoding="utf-8")
    assert "Billing (one)" not in index and "Billing (two)" not in index
    assert "(concepts/service/charging.md)" in index
    manifest = read_manifest(bundle)
    assert not any("Billing (" in g.detail for g in manifest.gaps)
    rows = {r.kind: r.concepts for r in manifest.coverage}
    assert "test-suite" not in rows and rows.get("service") == 1


def test_the_index_links_the_file_a_concept_is_in(tmp_path):
    """Its links were derived from type and title, not read: a file whose name its title does not
    give — a person's, or one beside a removed twin — was linked where nothing is."""
    from beeverforge.knowledge.okf import render_index

    bundle = tmp_path / "bundle"
    (bundle / "concepts" / "policy").mkdir(parents=True)
    (bundle / "concepts" / "policy" / "billing-2.md").write_text(
        "---\ntype: policy\ntitle: Billing\nstatus: draft\n---\n# Billing\n", encoding="utf-8")

    index = render_index(OkfManifest(), read_concepts(bundle))

    assert "(concepts/policy/billing-2.md)" in index and "(concepts/policy/billing.md)" not in index


def test_the_flows_link_the_file_a_concept_is_in(tmp_path):
    from beeverforge.knowledge.flows import _concepts_of

    bundle = tmp_path / "acme--orders"
    (bundle / "concepts" / "policy").mkdir(parents=True)
    (bundle / "concepts" / "policy" / "orders-2.md").write_text(
        "---\ntype: policy\ntitle: Orders\nstatus: draft\n---\n# Orders\n", encoding="utf-8")

    [(_concept, home, _named)] = _concepts_of(bundle)

    assert home.endswith("concepts/policy/orders-2.md")


def test_write_okf_removes_only_the_concept_files_it_is_given(tmp_path):
    bundle = _bundle(tmp_path, [_machine("A", "a.py", fps={}), _machine("B", "b.py", fps={})])
    (bundle / "inventory.json").write_text("{}", encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("x", encoding="utf-8")

    write_okf(bundle, manifest=OkfManifest(), concepts=[],
              replaced=["concepts/service/a.md", "inventory.json", "../outside.md",
                        str(outside), "concepts/service/missing.md"])

    assert _files(bundle) == ["concepts/service/b.md"]
    assert (bundle / "inventory.json").is_file() and outside.is_file()


def test_write_okf_never_removes_what_it_writes_in_the_same_call(tmp_path):
    bundle = _bundle(tmp_path, [_machine("A", "a.py", fps={})])

    write_okf(bundle, manifest=OkfManifest(), concepts=[_machine("A", "a.py", fps={}, at=_NOW)],
              replaced=["concepts/service/a.md"])

    [concept] = read_concepts(bundle)
    assert concept.generated_at == _NOW


# ── the other writers: the gate's covering and the onboarding backfill ──────────────────────────

def test_the_gates_covering_replaces_the_modules_older_description(tmp_path, monkeypatch):
    from beeverforge.onboarding.cover import cover_paths

    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [_machine("Billing", "billing/__init__.py", fps=fps,
                                         module="billing"),
                                _machine("Shipping", "shipping/rules.py", fps=fps)])
    _harness(monkeypatch, {"billing": _about("billing", "Charging")})

    cover_paths(_PROJECT, bundle, repo, ["billing/rules.py"], commit="c2", generated_at=_NOW)

    assert sorted(c.title for c in read_concepts(bundle)) == ["Charging", "Shipping"]
    assert "Billing" not in (bundle / OKF_INDEX_FILE).read_text(encoding="utf-8")


def test_a_backfill_run_again_replaces_what_it_described_before(tmp_path, monkeypatch):
    from beeverforge.onboarding import context as ctx

    repo = _repo(tmp_path)
    fps = _fps(repo)
    docs = tmp_path / "docs"
    here = docs / ".okf" / "repos" / "acme--src"
    write_okf(here, manifest=OkfManifest(), concepts=[
        _machine("Billing (first backfill)", "billing/rules.py", fps=fps, module="billing")])
    monkeypatch.setattr(onboard, "_bundle_home", lambda project, docs_clone, repo="": here)
    monkeypatch.setattr(onboard, "_concept_budget", lambda project, source: 5)
    answers = {"billing": _about("billing", "Charging"),
               "shipping": _about("shipping", "Dispatch")}

    def ask(prompt: str) -> str:
        return json.dumps(answers[prompt.split("`", 2)[1]])

    onboard._write_concepts(_PROJECT, ctx.survey(str(repo)), repo, docs, ask_fn=ask,
                            commit="c2", repo="acme/src")

    assert sorted(c.title for c in read_concepts(here)) == ["Charging", "Dispatch"]
    assert "Billing (first backfill)" not in (here / OKF_INDEX_FILE).read_text(encoding="utf-8")


def test_every_writer_of_concepts_says_what_it_replaces():
    """THE ONE SHARED PLACE. A writer of machine descriptions that passed no `replaced=` would put
    the duplicates back: the renewal, the gate's covering and the backfill all ask the identity
    module, and nothing else writes a machine description into a source's bundle."""
    root = Path(__file__).resolve().parents[1]
    for name in ("beeverforge/onboarding/renew.py", "beeverforge/onboarding/cover.py",
                 "beeverforge/onboarding/onboard.py"):
        src = (root / name).read_text(encoding="utf-8")
        assert "replaced=" in src and "identity." in src, name


# ── the publish mirrors a removal into the context repository ───────────────────────────────────

def test_the_publish_removes_from_the_context_repository_what_the_round_removed(tmp_path):
    from beeverforge.knowledge.bundle import build_bundle, write_bundle
    from beeverforge.knowledge.pipeline import okf_subpath, publish_bundle
    from tests.test_knowledge_pipeline import _context_repo, _git

    repo = _repo(tmp_path)
    fps = _fps(repo)
    context = _context_repo(tmp_path, with_docs=True)
    subpath = okf_subpath("acme/src")
    staged = write_bundle(build_bundle(repo, commit="c1", generated_at="t"), tmp_path / "staged",
                          force=True)
    write_okf(staged, manifest=OkfManifest(), concepts=[
        _machine("Billing (one)", "billing/rules.py", fps=fps),
        _machine("Billing (two)", "billing/rules.py", fps=fps)])
    project = SimpleNamespace(name="podbeam", product=None)
    assert publish_bundle(staged, str(context), project=project, subpath=subpath)

    write_okf(staged, manifest=OkfManifest(source_commit="c2"), concepts=[],
              replaced=["concepts/service/billing-one.md"])
    assert publish_bundle(staged, str(context), project=project, subpath=subpath)

    files = _git(context, "ls-tree", "-r", "--name-only", "main").split()
    assert f"{subpath.as_posix()}/concepts/service/billing-two.md" in files
    assert f"{subpath.as_posix()}/concepts/service/billing-one.md" not in files
    assert "docs/survey.md" in files, "nothing outside the bundle's folder is touched"
