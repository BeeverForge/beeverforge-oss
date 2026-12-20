"""Onboarding reads the templates a pipeline delegates to, and says plainly which it did not (#1289).

An Azure pipeline that only `extends` a template kept in another repository gave onboarding nothing
to infer, so each repository's manifest was written by hand. Real here: the files, the repositories,
their clones and their tags. The forge's address book is the only fake: it sends each repository's
name to a repository on this disk. No pipeline ran.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_onboard_proposes_a_measured_setup as measured
import test_the_backfill_reads_every_source as sources

from beeverforge.onboarding import onboard as ob
from beeverforge.onboarding.infer import TemplateRepository, infer, to_manifest_dict
from beeverforge.onboarding.templates import ProductTemplates

wired = measured.wired

ENTRY = """\
pr: [main]
resources:
  repositories:
  - repository: shared
    type: github
    name: acme/templates
    ref: refs/tags/v1
extends:
  template: dotnet.yml@shared
  parameters:
    solution: src/Shop.sln
"""
#: The repository being onboarded: the solution, and a pipeline that says nothing on its own.
SHOP = {"azure-pipelines.yml": ENTRY, "src/Shop.sln": "Microsoft Visual Studio Solution File\n",
        "tools/Tools.csproj": "<Project></Project>\n"}
#: The shared repository: the job in one file, its steps in two more, one named relative to it.
TEMPLATES = {
    "dotnet.yml": """\
parameters:
- name: solution
  type: string
- name: filter
  type: string
  default: Category!=Integration
jobs:
- job: verify
  steps:
  - template: steps/restore.yml
    parameters:
      solution: ${{ parameters.solution }}
  - template: steps/test.yml
    parameters:
      solution: ${{ parameters.solution }}
      filter: ${{ parameters['filter'] }}
""",
    # the tools come first, from a line further down their own file
    "steps/restore.yml": "steps:\n- template: tools.yml\n"
                         "- script: dotnet restore ${{ parameters.solution }}\n",
    "steps/tools.yml": "# the tools\n# the build uses\n\nsteps:\n"
                       "- script: dotnet restore tools/Tools.csproj\n",
    "steps/test.yml": "steps:\n- script: dotnet test ${{ parameters.solution }} "
                      "--filter ${{ parameters.filter }}\n",
}
SETUP = ["dotnet restore tools/Tools.csproj", "dotnet restore src/Shop.sln"]


def _files(where: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (where / rel).parent.mkdir(parents=True, exist_ok=True)
        (where / rel).write_text(text)
    return where


def _notes(proposal) -> str:
    return "\n".join(q for q in proposal.questions if "NOT read" in q)


# ── reading them ────────────────────────────────────────────────────────────────────────────────

def test_the_commands_of_a_template_in_another_repository_are_proposed_and_cited(tmp_path):
    shared = _files(tmp_path / "shared", TEMPLATES)
    asked: list[TemplateRepository] = []

    proposal = infer(_files(tmp_path / "shop", SHOP),
                     templates=lambda wanted: asked.append(wanted) or (shared, ""))

    made = to_manifest_dict(proposal)
    assert made["validate"]["test"] == "dotnet test src/Shop.sln --filter Category!=Integration"
    assert [e.locator for e in proposal.fields["validate.test"].evidence] == [
        "acme/templates:steps/test.yml:2"]
    assert {(a.name, a.kind, a.ref) for a in asked} == {
        ("acme/templates", "github", "refs/tags/v1")}
    assert not _notes(proposal), _notes(proposal)


def test_a_job_whose_steps_are_in_several_templates_is_one_job_in_the_order_it_runs(tmp_path):
    """`setup:` is the install steps of the job that runs the tests. Asked of the file, a restore
    in a template of its own belonged to no job that tests, and the proposal had no setup."""
    shared = _files(tmp_path / "shared", TEMPLATES)

    proposal = infer(_files(tmp_path / "shop", SHOP),
                     templates=lambda _wanted: (shared, ""))

    assert to_manifest_dict(proposal)["setup"] == SETUP


def test_a_template_s_steps_are_in_the_job_that_includes_it(tmp_path):
    """The tests' job installs in the pipeline itself and tests in a template; the install of the
    lint job, in a template too, is not part of it."""
    root = _files(tmp_path / "shop", {
        "azure-pipelines.yml": "pr: [main]\njobs:\n"
                               "- job: lint\n  steps:\n  - template: ci/lint.yml\n"
                               "- job: verify\n  steps:\n  - script: pip install -e .\n"
                               "  - template: ci/test.yml\n",
        "ci/lint.yml": "steps:\n- script: pip install ruff\n- script: ruff check .\n",
        "ci/test.yml": "steps:\n- script: pytest -q\n",
        "pyproject.toml": "[project]\nname='shop'\nversion='0'\n"})

    assert to_manifest_dict(infer(root))["setup"] == ["pip install -e ."]


def test_a_template_is_found_beside_the_file_that_includes_it(tmp_path):
    """As Azure resolves it. A leading `/` is the root of the repository."""
    root = _files(tmp_path / "shop", {
        "azure-pipelines.yml": "pr: [main]\nsteps:\n- template: ci/main.yml\n",
        "ci/main.yml": "steps:\n- template: lint.yml\n- template: /ci/test.yml\n",
        "ci/lint.yml": "steps:\n- script: ruff check .\n",
        "ci/test.yml": "steps:\n- script: pytest -q\n"})

    proposal = infer(root)

    assert to_manifest_dict(proposal)["validate"] == {"test": "pytest -q", "lint": "ruff check ."}
    assert not _notes(proposal), _notes(proposal)


def test_self_is_the_repository_the_run_began_in(tmp_path):
    shared = _files(tmp_path / "shared", {"all.yml": "steps:\n- template: own.yml@self\n"})
    root = _files(tmp_path / "shop", {
        "azure-pipelines.yml": ENTRY.replace("dotnet.yml", "all.yml"),
        "own.yml": "steps:\n- script: pytest -q\n"})

    proposal = infer(root, templates=lambda _wanted: (shared, ""))

    assert to_manifest_dict(proposal)["validate"]["test"] == "pytest -q", _notes(proposal)


def test_a_template_runs_where_the_pipeline_that_includes_it_runs(tmp_path):
    """The pull request's pipeline is the gate the team lives with: its template's tests win over
    a nightly pipeline's own."""
    root = _files(tmp_path / "shop", {
        "azure-pipelines-nightly.yml": "trigger: [main]\nsteps:\n- script: pytest -m slow\n",
        "azure-pipelines.yml": "pr: [main]\nsteps:\n- template: ci/test.yml\n",
        "ci/test.yml": "steps:\n- script: pytest -q\n"})

    assert to_manifest_dict(infer(root))["validate"]["test"] == "pytest -q"


@pytest.mark.parametrize("pipeline", [
    "extends:\n  template: ci/base.yml\n  parameters:\n    tests:\n    - script: pytest -q\n",
    "steps:\n- template: ci/base.yml\n  parameters:\n    tests:\n    - script: pytest -q\n",
    "extends:\n  template: ci/base.yml\n  parameters:\n    tests:\n    - template: ci/t.yml\n"])
def test_the_steps_a_pipeline_hands_to_a_template_are_read_where_they_are_written(
        tmp_path, pipeline):
    """A pipeline that extends a template writes its own steps in the call's `parameters:`. They
    were dropped, and nothing said so."""
    proposal = infer(_files(tmp_path / "shop", {
        "azure-pipelines.yml": "pr: [main]\n" + pipeline,
        "ci/t.yml": "steps:\n- script: pytest -q\n",
        "ci/base.yml": "parameters:\n- name: tests\n  type: stepList\n"
                       "  default: [{script: pytest -m default}]\n"
                       "steps:\n- ${{ parameters.tests }}\n"}))

    assert to_manifest_dict(proposal)["validate"]["test"] == "pytest -q"
    cited, = proposal.fields["validate.test"].evidence
    assert cited.path == ("ci/t.yml" if "ci/t.yml" in pipeline else "azure-pipelines.yml")
    assert not _notes(proposal), _notes(proposal)


def test_the_steps_a_template_runs_when_nobody_hands_it_any_are_read(tmp_path):
    proposal = infer(_files(tmp_path / "shop", {
        "azure-pipelines.yml": "pr: [main]\nsteps:\n- template: ci/base.yml\n",
        "ci/base.yml": "parameters:\n- name: tests\n  type: stepList\n"
                       "  default:\n  - script: pytest -m default\n"
                       "steps:\n- ${{ parameters.tests }}\n"}))

    assert to_manifest_dict(proposal)["validate"]["test"] == "pytest -m default"


@pytest.mark.parametrize("call,declares,body", [
    ("  parameters:\n    tests:\n    - script: pytest -q\n", "",
     "steps:\n- ${{ if eq(variables.x, 1) }}:\n  - ${{ parameters.tests }}\n"),
    ("", "parameters:\n- name: tests\n  type: stepList\n  default: [{script: pytest -q}]\n",
     "steps:\n- ${{ if eq(variables.x, 1) }}:\n  - ${{ parameters.tests }}\n"),
    ("  parameters:\n    tests:\n    - script: pytest -q\n", "",
     "steps:\n- ${{ each step in parameters.tests }}:\n  - ${{ step }}\n"),
    ("", "parameters:\n- name: tests\n  type: stepList\n  default: [{script: pytest -q}]\n",
     "steps:\n- ${{ each step in parameters.tests }}:\n"
     "  - ${{ if eq(variables.x, 1) }}:\n    - ${{ step }}\n")])
def test_steps_a_template_puts_under_a_condition_are_said(tmp_path, call, declares, body):
    """Read where they are written, and the pull request says they may not run."""
    proposal = infer(_files(tmp_path / "shop", {
        "azure-pipelines.yml": "pr: [main]\nsteps:\n- template: ci/base.yml\n" + call,
        "ci/base.yml": declares + body}))

    assert "`ci/base.yml` has steps under a template condition" in _notes(proposal)
    assert "steps the pipeline hands to it may not run" in _notes(proposal)


def test_the_steps_a_pipeline_hands_to_a_template_run_in_the_job_the_template_puts_them_in(
        tmp_path):
    """The caller's file has no job and its lines are not where the template inserts them: the
    test is in the template's job, and a handed install sorts where the template puts it."""
    proposal = infer(_files(tmp_path / "shop", {
        "azure-pipelines.yml": "pr: [main]\n"
                               "extends:\n"
                               "  template: ci/base.yml\n"
                               "  parameters:\n"
                               "    tests:\n"
                               "    - script: dotnet restore handed.sln\n"
                               "    - script: dotnet test src/Shop.sln\n",
        "ci/base.yml": "parameters:\n"
                       "- name: tests\n"
                       "  type: stepList\n"
                       "jobs:\n"
                       "- job: build\n"
                       "  steps:\n"
                       "  - ${{ parameters.tests }}\n"
                       "  - script: dotnet restore base.sln\n",
        "src/Shop.sln": "Microsoft Visual Studio Solution File\n",
        "handed.sln": "Microsoft Visual Studio Solution File\n",
        "base.sln": "Microsoft Visual Studio Solution File\n"}))

    setup = proposal.fields["setup"]
    assert setup.value == ["dotnet restore handed.sln", "dotnet restore base.sln"]
    assert "same Azure Pipelines job (`build`) as the test command" in setup.note


# ── saying which it did not ─────────────────────────────────────────────────────────────────────

_NO_READER = "`beeverforge onboard` reads it when the product declares that repository"


@pytest.mark.parametrize("pipeline,said", [
    (ENTRY, _NO_READER),
    ("steps:\n- template: x.yml@nowhere\n", "declares no repository `nowhere`"),
    ("steps:\n- template: gone.yml\n", "`gone.yml`, which was not read: it is not a file in this"),
    ("steps:\n- template: ${{ variables.which }}.yml\n", "its name is a template expression"),
    ("steps:\n- template: ../outside.yml\n", "it is not a file in this repository"),
    ("steps:\n- ${{ if eq(variables.x, 1) }}:\n  - script: pytest -q\n",
     "steps under a template condition"),
    # the template under a condition is followed no more than a script under one is read
    ("steps:\n- ${{ if eq(parameters.runTests, true) }}:\n  - template: ci/test.yml\n",
     "commands and templates written there were NOT read"),
    ("stages:\n- ${{ else }}:\n  - template: ci/test.yml\n", "under a template condition"),
    ("steps:\n- template: azure-pipelines.yml\n", "more than 10 templates deep"),
])
def test_a_template_that_was_not_read_is_said_with_its_reason(tmp_path, pipeline, said):
    (tmp_path / "outside.yml").write_text("steps:\n- script: pytest -q\n")

    proposal = infer(_files(tmp_path / "shop", {
        "azure-pipelines.yml": pipeline, "ci/test.yml": "steps:\n- script: pytest -q\n"}))

    assert said in _notes(proposal), proposal.questions
    assert "test" not in to_manifest_dict(proposal).get("validate", {})


# ── which repositories may be read ──────────────────────────────────────────────────────────────

@pytest.fixture
def shelf(tmp_path, monkeypatch):
    """Repositories on this disk, by the name the forge is asked for. Answers those asked for."""
    asked: list[str] = []
    bare = {"acme/api": sources._bare(tmp_path, "api", seed=SHOP),
            "acme/templates": sources._bare(tmp_path, "templates", seed=TEMPLATES),
            "acme/dsk-context": sources._bare(tmp_path, "ctx", seed={
                ".beeverforge/product.yaml": "version: 1\nproduct: Shop\n"
                                             "sources: [acme/api, acme/templates]\n"})}
    seed = tmp_path / "seed-templates"
    for args in (["tag", "v1"], ["push", "origin", "v1"]):
        subprocess.run(["git", *args], cwd=seed, check=True, capture_output=True)
    # what came after the tag is not what the pipeline runs
    (seed / "steps/test.yml").write_text("steps:\n- script: dotnet test Later.sln\n")
    for args in (["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "later"],
                 ["push", "origin", "main"]):
        subprocess.run(["git", *args], cwd=seed, check=True, capture_output=True)

    def address(_view, repo, token=None):
        asked.append(repo)
        return str(bare[repo])

    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for", address)
    return asked


def _wanted(name: str = "acme/templates", **over) -> TemplateRepository:
    return TemplateRepository(**{"alias": "shared", "name": name, "kind": "github",
                                 "ref": "refs/tags/v1", **over})


def test_a_declared_repository_is_read_at_the_ref_the_pipeline_names_and_removed(shelf):
    templates = ProductTemplates(measured._project(), declared=["acme/templates"])

    checkout, why = templates(_wanted())
    again, _ = templates(_wanted())

    assert checkout is not None, why
    assert "Later.sln" not in (checkout / "steps/test.yml").read_text()
    assert again == checkout and shelf == ["acme/templates"], "it was cloned once for each use"
    templates.close()
    assert not checkout.exists()


def test_with_no_ref_a_template_is_read_at_main_as_azure_reads_it(shelf, tmp_path):
    for args in (["branch", "old", "v1"], ["symbolic-ref", "HEAD", "refs/heads/old"]):
        subprocess.run(["git", *args], cwd=tmp_path / "templates.git", check=True,
                       capture_output=True)

    checkout, why = ProductTemplates(measured._project(), declared=["acme/templates"])(
        _wanted(ref=""))

    assert checkout is not None, why
    assert "Later.sln" in (checkout / "steps/test.yml").read_text(), "the default branch was read"


def test_a_repository_the_product_does_not_declare_is_never_asked_for(shelf):
    """What a pipeline names is not a reason for this deployment's credential to go and read it."""
    checkout, why = ProductTemplates(measured._project())(_wanted("someone/else"))

    assert checkout is None and shelf == []
    assert "`someone/else` is not a repository this product declares (it declares `acme/api`" in why


def test_the_declaration_in_the_context_repository_counts(shelf):
    """A run asked for one repository knows no other: the product's `sources:` does."""
    checkout, why = ProductTemplates(sources._project(), declared=["acme/api"])(_wanted())

    assert checkout is not None, why
    assert shelf == ["acme/dsk-context", "acme/templates"]


@pytest.mark.parametrize("over,said", [
    ({"kind": "bitbucket"}, "of type `bitbucket`, and this product's repositories are on `github`"),
    ({"ref": "refs/pull/7/merge"}, "neither a branch nor a tag"),
    ({"ref": "1234567890abcdef1234567890abcdef12345678"}, "neither a branch nor a tag"),
    ({"ref": "refs/tags/v9"}, "`acme/templates` at `v9` could not be cloned: "),
])
def test_a_declared_repository_that_cannot_be_read_says_why(shelf, over, said):
    checkout, why = ProductTemplates(measured._project(), declared=["acme/templates"])(
        _wanted(**over))

    assert checkout is None and said in why, why


@pytest.mark.parametrize("written,declared,same", [
    ("templates", "acme-org/shop/templates", True),
    ("Shop/Templates", "acme-org/shop/templates", True),
    ("shop/templates", "templates", True),
    ("other/templates", "templates", False),
    ("other/templates", "acme-org/shop/templates", False),
    ("plates", "acme-org/shop/templates", False),
    # Azure reads a bare name in the pipeline's own project: another project's is another repository
    ("templates", "acme-org/other/templates", False),
    ("templates", "other/templates", False),
    ("templates", "Templates", True),
    ("shop/templates", "elsewhere/shop/templates", False),
])
@pytest.mark.parametrize("said_by", ["forge", "tracker"])
def test_an_azure_name_is_matched_whichever_side_says_the_project(written, declared, same,
                                                                  said_by):
    """The Azure project is the forge's, or the tracker's where the forge leaves it out."""
    where = {"organization": "acme-org", **({"project": "Shop"} if said_by == "forge" else {})}
    project = measured._project()
    project.forge = project.forge.model_copy(update={
        "kind": "azure_devops", "repo": "api", "options": where})
    project.tracker = project.tracker.model_copy(update={"kind": "azure_devops", "repo": "Shop"})

    found = ProductTemplates(project, declared=[declared])._declared_as(written)

    assert found == (declared if same else "")


@pytest.mark.parametrize("declared", [
    "acme-org/shop/templates", "https://dev.azure.com/acme-org/Shop/_git/templates",
    "Shop/templates", "templates"])
def test_an_azure_repository_is_cloned_from_where_it_is_however_it_is_declared(
        monkeypatch, declared):
    """The organisation is in the address already: written again, the clone was of no repository."""
    asked: list[str] = []
    monkeypatch.setattr("beeverforge.onboarding.propose_manifest.clone_for_proposal",
                        lambda *, clone_url, base: asked.append(clone_url) or (None, "not here"))
    monkeypatch.delenv("AZURE_DEVOPS_PAT", raising=False)
    project = measured._project()
    project.forge = project.forge.model_copy(update={
        "kind": "azure_devops", "repo": "api",
        "options": {"organization": "acme-org", "project": "Shop"}})

    ProductTemplates(project, declared=[declared])(_wanted("templates", kind="git"))

    assert [url.rpartition("@")[2].removeprefix("https://").lower() for url in asked] == [
        "dev.azure.com/acme-org/shop/_git/templates"]


def test_a_forge_that_does_not_say_its_project_matches_no_bare_name():
    """Nobody can tell which project `templates` is in, so it is not said to be another's."""
    project = measured._project()
    project.forge = project.forge.model_copy(update={
        "kind": "azure_devops", "repo": "api", "options": {"organization": "acme-org"}})

    assert not ProductTemplates(project, declared=["other/templates"])._declared_as("templates")


# ── the onboarding ──────────────────────────────────────────────────────────────────────────────

def _proposed(tmp_path: Path) -> dict:
    """The manifest on the branch the onboarding pushed."""
    from beeverforge.util import yaml_io

    return yaml_io.load(subprocess.run(
        ["git", "show", "beeverforge/onboard:.beeverforge/project.yaml"],
        cwd=tmp_path / "api.git", check=True, capture_output=True, text=True).stdout)


def test_the_onboarding_proposes_what_the_declared_template_runs(wired, shelf, tmp_path):
    out = ob.onboard_source_repo(measured._project(), "acme/api", declared=["acme/templates"])

    assert out.ok, out.detail
    assert not [q for q in out.questions if "NOT read" in q], out.questions
    assert "acme/templates" in shelf
    proposed = _proposed(tmp_path)
    assert proposed["setup"] == SETUP
    assert proposed["validate"]["test"].startswith("dotnet test src/Shop.sln --filter ")


def test_the_onboarding_says_which_template_it_could_not_read(wired, shelf):
    out = ob.onboard_source_repo(measured._project(), "acme/api")

    said = [q for q in out.questions if "NOT read" in q]
    assert said and "`acme/templates` is not a repository this product declares" in said[0], said


def test_the_run_s_other_repositories_are_declared(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    given: list[list[str]] = []
    monkeypatch.setattr(ob, "onboard_source_repo", lambda _project, repo, **kw: given.append(
        list(kw["declared"])) or ob.RepoOutcome(repo=repo, ok=True, proof="proven"))

    ob.onboard_the_product(measured._project(), repos=["acme/api", "acme/templates"],
                           skip_context=True, create_context=lambda _name: None)

    assert given == [["acme/api", "acme/templates"]] * 2
