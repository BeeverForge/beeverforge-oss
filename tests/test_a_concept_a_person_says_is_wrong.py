"""#214 — a statement in a concept that is false can be corrected, and the correction is an input
of the pipeline: the passes are told, the concept says so, and it holds while the code it was
about is the same."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.knowledge import corrections
from beeverforge.knowledge.contracts import Concept, ConceptSource, OkfManifest
from beeverforge.knowledge.okf import (
    OKF_INDEX_FILE,
    read_concepts,
    read_manifest,
    render_index,
    write_okf,
)

WRONG = "A failed message is retried."
RIGHT = "A failed message is dead-lettered and never delivered again."
AT = "2026-11-21T09:00:00+00:00"
LATER = "2026-11-21T12:00:00+00:00"     # when a round after it writes


def _project():
    return SimpleNamespace(name="p", language=None, product=None, forge=SimpleNamespace(
        repo="owner/repo", kind="github", options={}), tracker=SimpleNamespace(repo="owner/repo"))


def _world(tmp_path: Path, monkeypatch, answers: list):
    """A checkout with one module, its bundle with one draft concept, and a stand-in agent."""
    from beeverforge.knowledge.bundle import _sha256
    from beeverforge.onboarding import onboard

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "state"))
    code = tmp_path / "code"
    (code / "queue").mkdir(parents=True)
    (code / "queue" / "worker.py").write_text("def handle(m):\n    dead(m)\n", encoding="utf-8")
    bundle = tmp_path / "bundle"
    old = Concept(type="service", title="The queue", module="queue",
                  generated_by="machine:backfill", generated_at=AT, what_it_does=WRONG,
                  sources=[ConceptSource(path="queue/worker.py", fingerprint=_sha256(
                      (code / "queue" / "worker.py").read_bytes()))])
    manifest = OkfManifest(bundle_kind="source-repo")
    write_okf(bundle, manifest=manifest, concepts=[old])
    (bundle / OKF_INDEX_FILE).write_text(render_index(manifest, [old]), encoding="utf-8")

    def ask(prompt: str) -> str:
        answers.append(prompt)
        return "```json\n" + json.dumps({
            "type": "service", "title": "The queue worker", "what_it_does": "It handles it.",
            "business_rules": [{"text": "A failure is dead-lettered",
                                "cites": ["queue/worker.py:2"]}]}) + "\n```"

    monkeypatch.setattr(onboard, "semantic_pass_for", lambda p, s: (ask, "stand-in"))
    return code, bundle


def _renew(code: Path, bundle: Path):
    from beeverforge.onboarding.renew import renew_concepts

    return renew_concepts(_project(), bundle, code, commit="", generated_at=LATER)


def _said(bundle: Path, statement: str, corrected: str = "") -> dict:
    return corrections.record(corrections.inbox_for(_project()), repo="owner/repo",
                              concept=read_concepts(bundle)[0], statement=statement,
                              corrected=corrected, who="ana", at=AT)


def test_a_corrected_statement_is_told_to_the_pass_and_the_concept_is_rewritten_stable(
        tmp_path, monkeypatch):
    prompts: list[str] = []
    code, bundle = _world(tmp_path, monkeypatch, prompts)
    row = _said(bundle, WRONG, RIGHT)

    first = _renew(code, bundle)

    assert first.wrote and first.rewritten == 1
    assert f"ALREADY REFUTED (ana): {WRONG}" in prompts[0] and RIGHT in prompts[0]
    [concept] = read_concepts(bundle)
    assert (concept.status, concept.corrections) == ("stable", [row["id"]])
    text = (bundle / concept._file).read_text(encoding="utf-8")
    assert RIGHT in text and WRONG not in text

    second = _renew(code, bundle)
    assert not second.wrote and len(prompts) == 1


def test_until_a_pass_can_write_it_the_old_concept_carries_the_correction(tmp_path, monkeypatch):
    from beeverforge.onboarding import onboard

    code, bundle = _world(tmp_path, monkeypatch, [])
    _said(bundle, WRONG, RIGHT)
    monkeypatch.setattr(onboard, "semantic_pass_for", lambda p, s: (None, "no agent here"))

    _renew(code, bundle)

    [concept] = read_concepts(bundle)
    text = (bundle / concept._file).read_text(encoding="utf-8")
    assert concept.status == "draft" and RIGHT in text and WRONG in text
    assert corrections.report(corrections.records(corrections.inbox_for(_project()),
                                                  "owner/repo"),
                              [concept], code)[0].split()[:2] == ["correction", "open"]


def test_a_statement_with_no_right_wording_deprecates_the_concept(tmp_path, monkeypatch):
    prompts: list[str] = []
    code, bundle = _world(tmp_path, monkeypatch, prompts)
    _said(bundle, WRONG)

    _renew(code, bundle)

    [concept] = read_concepts(bundle)
    assert concept.status == "deprecated" and not prompts
    assert f"Not true: «{WRONG}»" in (bundle / concept._file).read_text(encoding="utf-8")
    assert "**(deprecated)**" in (bundle / OKF_INDEX_FILE).read_text(encoding="utf-8")


def test_when_the_cited_code_changes_the_correction_is_to_be_looked_at_again(
        tmp_path, monkeypatch):
    prompts: list[str] = []
    code, bundle = _world(tmp_path, monkeypatch, prompts)
    _said(bundle, WRONG, RIGHT)
    _renew(code, bundle)
    (code / "queue" / "worker.py").write_text("def handle(m):\n    retry(m)\n", encoding="utf-8")

    _renew(code, bundle)

    assert "ALREADY REFUTED" not in prompts[-1] and len(prompts) == 2
    [concept] = read_concepts(bundle)
    assert concept.status == "draft" and not concept.corrections
    gaps = [g for g in read_manifest(bundle).gaps if g.kind == corrections.LOOK_AGAIN]
    assert len(gaps) == 1 and WRONG in gaps[0].detail
    _renew(code, bundle)                                  # and it stays said
    assert [g.key for g in read_manifest(bundle).gaps
            if g.kind == corrections.LOOK_AGAIN] == [gaps[0].key]


def test_a_confirmed_concept_is_stable_and_the_index_names_only_the_drafts(tmp_path, monkeypatch):
    code, bundle = _world(tmp_path, monkeypatch, [])
    assert "**(draft)**" in (bundle / OKF_INDEX_FILE).read_text(encoding="utf-8")
    _said(bundle, "")

    _renew(code, bundle)

    assert read_concepts(bundle)[0].status == "stable"
    assert "**(draft)**" not in (bundle / OKF_INDEX_FILE).read_text(encoding="utf-8")


def test_a_person_records_it_through_the_catalogue_and_a_refresh_publishes_it(
        tmp_path, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.knowledge.pipeline import okf_subpath, publish_dir
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
    from tests.test_knowledge_pipeline import _client_repo, _context_repo, _git, _patch_activity

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "state"))
    remote, _ = _client_repo(tmp_path)
    context = _context_repo(tmp_path)
    acts = _patch_activity(monkeypatch, tmp_path, remote, context)
    inp = KnowledgeRefreshInput(project="p")
    assert acts._do_refresh_knowledge(inp).startswith("published")
    seed = tmp_path / "seed"
    _git(tmp_path, "clone", "-q", str(context), str(seed))
    write_okf(seed / okf_subpath("owner/repo"), manifest=OkfManifest(),
              concepts=[Concept(type="policy", title="Rules", what_it_does=WRONG)])
    assert publish_dir(seed / okf_subpath("owner/repo"), str(context),
                       subpath=okf_subpath("owner/repo"), message="concept", what="bundle",
                       project=None)
    project = acts.ProjectRegistry().get("p")
    project.product.enabled = True
    project.name = "p"
    monkeypatch.setattr(catalog, "_product_module", lambda name, by=None: (None, project, None))
    monkeypatch.setattr(catalog, "_needs_product_owner", lambda by, proj, doing: None)
    by = SimpleNamespace(id="ana")

    def act(**given):
        return asyncio.run(catalog._product_correct(project="p", by=by, **given))

    assert not act(concept="No such thing", statement=WRONG).ok
    assert not act(concept="Rules").ok                 # neither what is wrong nor a confirmation
    assert act(concept="Rules", statement=WRONG).ok
    assert acts._do_refresh_knowledge(inp).startswith("published")

    after = tmp_path / "after"
    _git(tmp_path, "clone", "-q", str(context), str(after))
    [concept] = read_concepts(after / okf_subpath("owner/repo"))
    assert concept.status == "deprecated" and concept.corrections


def test_the_two_commands_hand_the_action_what_was_typed(monkeypatch):
    from typer.testing import CliRunner

    from beeverforge import cli

    given: list[dict] = []
    monkeypatch.setattr(cli, "_perform", lambda name, **kw: given.append({"name": name, **kw}))
    monkeypatch.setattr(cli, "_says_the_row", lambda *_a, **_k: None)

    said = ["knowledge", "correct", "p", "The queue", "--statement", WRONG, "--corrected", RIGHT]
    assert CliRunner().invoke(cli.app, said).exit_code == 0
    assert CliRunner().invoke(cli.app, ["knowledge", "confirm", "p", "The queue"]).exit_code == 0

    assert given == [
        {"name": "product_correct", "project": "p", "concept": "The queue", "statement": WRONG,
         "corrected": RIGHT, "repo": ""},
        {"name": "product_correct", "project": "p", "concept": "The queue", "confirm": True,
         "repo": ""}]


def _written_by_a_person(bundle: Path) -> Path:
    path = bundle / read_concepts(bundle)[0]._file
    path.write_text(path.read_text(encoding="utf-8").replace("machine:backfill", "human:ana"),
                    encoding="utf-8")
    return path


def test_a_concept_no_pass_may_rewrite_is_a_draft_until_a_person_confirms_it(
        tmp_path, monkeypatch):
    code, bundle = _world(tmp_path, monkeypatch, [])
    path = _written_by_a_person(bundle)
    _said(bundle, WRONG, RIGHT)

    _renew(code, bundle)

    [concept] = read_concepts(bundle)
    assert concept.status == "draft" and not concept.corrections
    assert WRONG in path.read_text(encoding="utf-8") and RIGHT in path.read_text(encoding="utf-8")

    corrections.record(corrections.inbox_for(_project()), repo="owner/repo", concept=concept,
                       statement="", corrected="", who="ana", at="2026-11-22T09:00:00+00:00")
    for _ in range(2):                                    # and it stays so, round after round
        _renew(code, bundle)
        assert read_concepts(bundle)[0].status == "stable"


def test_a_concept_whose_code_changed_no_longer_carries_the_record(tmp_path, monkeypatch):
    from beeverforge.onboarding import onboard

    code, bundle = _world(tmp_path, monkeypatch, [])
    _said(bundle, "")
    _renew(code, bundle)
    assert read_concepts(bundle)[0].corrections
    monkeypatch.setattr(onboard, "semantic_pass_for", lambda p, s: (None, "no agent here"))
    (code / "queue" / "worker.py").write_text("def handle(m):\n    retry(m)\n", encoding="utf-8")

    _renew(code, bundle)

    [concept] = read_concepts(bundle)
    assert concept.status == "draft" and not concept.corrections


def test_a_pass_over_another_repository_reads_that_repositorys_records(tmp_path, monkeypatch):
    from beeverforge.onboarding.cover import cover_paths

    prompts: list[str] = []
    code, bundle = _world(tmp_path, monkeypatch, prompts)
    _said(bundle, WRONG, RIGHT)
    web = tmp_path / "web"
    (web / "page").mkdir(parents=True)
    (web / "page" / "home.py").write_text("def home():\n    pass\n", encoding="utf-8")
    store = corrections.inbox_for(_project())
    corrections.record(store, repo="owner/web", concept=Concept(
        type="service", title="The page", module="page"), statement="It is cached.",
        corrected="", who="ana", at=AT)

    cover_paths(_project(), tmp_path / "web-bundle", web, ["page/home.py"], commit="",
                generated_at=AT, repo="owner/web")

    assert "It is cached." in prompts[0] and WRONG not in prompts[0]
    [own] = corrections.records(store, "owner/repo")
    assert not own["changed"], "the record of one repository was judged against another's code"


def test_records_that_cannot_be_read_stop_the_round_before_it_writes(tmp_path, monkeypatch):
    code, bundle = _world(tmp_path, monkeypatch, [])
    _said(bundle, WRONG, RIGHT)
    store = corrections.inbox_for(_project())
    store.write_text("{half", encoding="utf-8")
    before = {p: p.read_bytes() for p in bundle.rglob("*") if p.is_file()}

    renewal = _renew(code, bundle)

    assert not renewal.wrote and str(store) in renewal.summary()
    assert "no concept is refreshed" in renewal.summary()       # the map is, by its own step
    assert {p: p.read_bytes() for p in bundle.rglob("*") if p.is_file()} == before


def test_the_check_lists_a_projects_corrections_and_names_what_it_cannot_read(
        tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from beeverforge import cli
    from beeverforge import registry as the_registry

    code, bundle = _world(tmp_path, monkeypatch, [])
    _said(bundle, WRONG, RIGHT)

    class Registry:
        def list(self):
            return []

        def get(self, name):
            if name != "p":
                raise KeyError(name)
            return _project()

    monkeypatch.setattr(the_registry, "ProjectRegistry", Registry)

    def check(project: str):
        return CliRunner().invoke(cli.app, ["knowledge", "check-concepts", str(bundle), str(code),
                                            "--project", project])

    said = check("p")
    assert said.exit_code == 0 and f"«{WRONG}»" in said.output
    assert "1 correction(s) waiting" in said.output
    unknown = check("nobody")
    assert unknown.exit_code == 2 and "not registered" in unknown.output
    corrections.inbox_for(_project()).write_text("{half", encoding="utf-8")
    unread = check("p")
    assert unread.exit_code == 2 and "cannot be read" in unread.output


def _corrects(monkeypatch, **given):
    from beeverforge.actions import catalog

    project = _project()
    monkeypatch.setattr(catalog, "_product_module", lambda name, by=None: (None, project, None))
    monkeypatch.setattr(catalog, "_needs_product_owner", lambda by, proj, doing: None)
    return asyncio.run(catalog._product_correct(project="p", by=SimpleNamespace(id="ana"),
                                                concept="The queue",
                                                **{"statement": WRONG, **given}))


def test_a_context_repository_that_cannot_be_read_is_not_a_concept_that_is_not_there(monkeypatch):
    from beeverforge.actions.base import UNAVAILABLE
    from beeverforge.knowledge import pipeline

    monkeypatch.setattr(pipeline, "fetch_bundle",
                        lambda *_a, **_k: SimpleNamespace(path=None, unreadable="timed out"))
    monkeypatch.setattr(corrections, "_docs_of", lambda _project: "owner/docs")

    assert _corrects(monkeypatch).code == UNAVAILABLE


def test_a_correction_of_another_repository_says_when_it_is_applied(monkeypatch):
    def said(repo: str) -> str:
        monkeypatch.setattr(corrections, "say", lambda *_a, **_k: (
            {"id": "x", "title": "The queue", "concept": "c.md", "repo": repo}, ""))
        return _corrects(monkeypatch, repo=repo).message

    assert "next knowledge refresh" in said("owner/repo")
    assert "next knowledge refresh" not in said("owner/web") and "owner/web" in said("owner/web")


def test_a_concept_of_another_repository_is_not_confirmed_since_nothing_would_mark_it(monkeypatch):
    kept: list = []
    monkeypatch.setattr(corrections, "say", lambda *_a, **k: kept.append(k["repo"]) or (
        {"id": "x", "title": "The queue", "concept": "c.md", "repo": "owner/repo"}, ""))

    no = _corrects(monkeypatch, statement="", confirm=True, repo="owner/web")
    assert not no.ok and "owner/web" in no.message and kept == []
    for own in ("", "owner/repo"):
        assert _corrects(monkeypatch, statement="", confirm=True, repo=own).ok
    assert kept == ["", "owner/repo"]


@pytest.mark.parametrize(("who", "written"), [("human:rui", AT), ("machine:backfill", AT),
                                              ("machine:backfill", "2026-11-21T10:00:00+00:00")])
def test_another_text_about_the_same_module_is_not_what_was_corrected(tmp_path, monkeypatch, who,
                                                                      written):
    from beeverforge.onboarding import onboard

    code, bundle = _world(tmp_path, monkeypatch, [])
    other = Concept(type="policy", title="Who drains the queue", module="queue",
                    status="stable", generated_by=who, generated_at=written,
                    what_it_does="Rui drains it.", sources=read_concepts(bundle)[0].sources)
    write_okf(bundle, manifest=read_manifest(bundle), concepts=[other])
    [mine] = [c for c in read_concepts(bundle) if c.title == "The queue"]
    row = corrections.record(corrections.inbox_for(_project()), repo="owner/repo", concept=mine,
                             statement=WRONG, corrected=RIGHT, who="ana", at=AT)

    def theirs() -> Concept:
        return next(c for c in read_concepts(bundle) if c.title == "Who drains the queue")

    as_written = (bundle / theirs()._file).read_text(encoding="utf-8")
    can = onboard.semantic_pass_for
    monkeypatch.setattr(onboard, "semantic_pass_for", lambda p, s: (None, "no agent here"))
    for reads in (onboard.semantic_pass_for, can, can):   # before the pass, and after its new title
        monkeypatch.setattr(onboard, "semantic_pass_for", reads)
        _renew(code, bundle)
        assert (bundle / theirs()._file).read_text(encoding="utf-8") == as_written
    [new] = [c for c in read_concepts(bundle) if c.title == "The queue worker"]
    assert (new.status, new.corrections) == ("stable", [row["id"]])
    assert RIGHT in (bundle / new._file).read_text(encoding="utf-8")


@pytest.mark.parametrize("module", ("queue", "billing"))
def test_a_corrected_text_that_is_gone_is_still_owed_and_its_file_is_not_the_correction(
        tmp_path, monkeypatch, module):
    """Its module's newer text is in another file, or its own file holds a text of another module:
    neither is what was corrected, and the module is described again, told of the record."""
    prompts: list[str] = []
    code, bundle = _world(tmp_path, monkeypatch, prompts)
    (code / "billing").mkdir()
    (code / "billing" / "worker.py").write_text("def bill():\n    pass\n", encoding="utf-8")
    [old] = read_concepts(bundle)
    row = _said(bundle, WRONG, RIGHT)
    from beeverforge.knowledge.bundle import _sha256

    cited = f"{module}/worker.py"
    new = Concept(type="service", title="The queue" if module == "billing" else "Its consumer",
                  module=module, generated_by="machine:backfill", generated_at=LATER,
                  what_it_does="It works.", sources=[ConceptSource(
                      path=cited, fingerprint=_sha256((code / cited).read_bytes()))])
    write_okf(bundle, manifest=read_manifest(bundle), concepts=[new], replaced=[old._file])
    [there] = read_concepts(bundle)
    assert (there._file == old._file) is (module == "billing")
    as_written = (bundle / there._file).read_text(encoding="utf-8")

    said = corrections.apply(_project(), bundle, code, [there], {}, ["billing", "queue"], at=LATER)

    assert said.owed == ("queue",) and said.changed == 0
    assert (bundle / there._file).read_text(encoding="utf-8") == as_written

    _renew(code, bundle)
    assert any(f"ALREADY REFUTED (ana): {WRONG}" in p for p in prompts)
    assert row["id"] in [i for c in read_concepts(bundle) for i in c.corrections]
