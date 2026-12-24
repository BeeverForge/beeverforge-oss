"""A repository that has its own manifest is told what it lacks of the floor, by the doctor's
check, and is not asked for a `docs_repo:` line it already carries."""

from __future__ import annotations

import pytest
import the_git_bed
from the_git_bed import a_repository_with_files

from beeverforge import cli
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.onboarding import onboard as ob
from tests.test_onboard_builds_the_context_too import _bare
from tests.test_onboard_proposes_a_measured_setup import wired  # noqa: F401

git_bed = the_git_bed.git_bed

NO_TEST = "version: 1\nsetup: [pip install -e .]\ndocs_repo: Acme/context\n"


def _project() -> Project:
    where = ProviderRef(kind="azure_devops", repo="svc",
                        options={"organization": "acme", "project": "Acme"})
    return Project(name="acme", repo_path="/nowhere", tracker=where, forge=where,
                   product={"docs_repo": "Acme/context"})


@pytest.fixture
def declared(tmp_path, monkeypatch, git_bed):
    def make(manifest: str) -> None:
        origin = a_repository_with_files(git_bed, tmp_path / "origin",
                                         {".beeverforge/project.yaml": manifest})
        monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                            lambda *a, **k: object())
        monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                            lambda *a, **k: str(origin))
        monkeypatch.setattr(ob, "_prove_in_box", lambda *a, **k: ("proven", [], []))

    return make


def test_a_manifest_without_the_floor_is_not_said_to_declare_everything(declared):
    declared(NO_TEST)

    out = ob.onboard_source_repo(_project(), "svc")

    assert out.ok and out.lacks == "`test`"
    assert "declares no `test` validation" in out.detail and "everything" not in out.detail
    assert "Nothing was proposed" in out.detail and "remove the file" in out.detail
    document = {"project": "acme", "changed": False, "context": None,
                "repos": [ob._repo_document(out, ob.steps_of(out))]}
    said = ob.sentence(document)
    assert "svc declares no `test` validation" in said and "already as an onboarding" not in said
    closing = "\n".join(cli._handover_lines("acme", proposed=False, lacking=[("svc", out.lacks)]))
    assert "YOUR STEP" in closing and "`test`" in closing and "nothing to merge" not in closing


def test_a_manifest_with_the_floor_is_said_as_before(declared):
    declared(NO_TEST + "validate:\n  test: pytest -q\n")

    out = ob.onboard_source_repo(_project(), "svc")

    assert not out.lacks and "already declares everything" in out.detail


def test_a_deployment_that_cannot_hand_down_its_own_gate_is_not_the_repositorys_fault(
        declared, monkeypatch):
    from beeverforge.policy import conformance

    monkeypatch.setattr(conformance, "missing_floor_roles", lambda manifest: ["security", "test"])
    monkeypatch.setattr(conformance, "org_default_validation", lambda: None)
    declared(NO_TEST)

    out = ob.onboard_source_repo(_project(), "svc")

    assert out.lacks == "`test`"
    assert "could not read its own default gates" in out.detail

    monkeypatch.setattr(conformance, "missing_floor_roles", lambda manifest: ["security"])
    out = ob.onboard_source_repo(_project(), "svc")

    assert not out.lacks and "already declares everything" not in out.detail
    assert "could not read its own default gates" in out.detail
    document = {"project": "acme", "changed": False, "context": None,
                "repos": [ob._repo_document(out, ob.steps_of(out))]}
    said = ob.sentence(document)
    assert "already as an onboarding" not in said and "nothing changed" not in said
    closing = "\n".join(cli._handover_lines("acme", proposed=False,
                                            unchecked=[("svc", out.unchecked)]))
    assert "nothing to merge" not in closing
    manifest = next(s["said"] for s in ob.steps_of(out) if s["step"] == ob.MANIFEST)
    for text in (said, closing, manifest):
        assert "could not be checked" in text and "could not read its own default gates" in text


@pytest.mark.parametrize("line", [
    "docs_repo: acme/dsk-context\n", "docs_repo: acme/other\n", ""])
def test_a_docs_repo_line_the_manifest_already_carries_is_not_asked_for_again(
        tmp_path, wired, monkeypatch, line):  # noqa: F811
    origins, _forge, _proved = wired
    origins["acme/api"] = _bare(tmp_path, "api", seed={
        ".beeverforge/project.yaml": "version: 1\nvalidate:\n  test: pytest -q\n" + line})
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx", seed={"README.md": "docs\n"})
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    context = ProviderRef(kind="github", repo="acme/api")
    project = Project(name="dsk", repo_path="https://github.com/acme/api.git", tracker=context,
                      forge=context, product={"docs_repo": "acme/dsk-context"})

    document = ob.onboard_the_product(project, repos=["acme/api"],
                                      create_context=lambda name: None)

    assert document["ok"], document["detail"]
    asked = [t for t in document["context"]["todo"] if "add `docs_repo" in t]
    assert bool(asked) is not bool(line), document["context"]["todo"]
    differs = [t for t in document["context"]["todo"] if "names `acme/other` as `docs_repo`" in t]
    assert bool(differs) is ("other" in line), document["context"]["todo"]
