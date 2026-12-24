"""#214 — a statement in a concept that is false can be corrected, and the correction is an input
of the pipeline: the passes are told, the concept says so, and it holds while the code it was
about is the same."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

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

    return renew_concepts(_project(), bundle, code, commit="", generated_at=AT)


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
