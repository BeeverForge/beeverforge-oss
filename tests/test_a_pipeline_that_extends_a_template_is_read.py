"""An onboarding reads the steps a pipeline takes from a template of another repository of the
product, and says what it could not read and what it proposed without it. Files are read and nothing
of them is run."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import the_git_bed
from the_git_bed import a_repository_with_files

from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.onboarding import forge_steps
from beeverforge.onboarding import onboard as ob
from beeverforge.onboarding.infer import INFERRED, OBSERVED, infer, to_manifest_dict

git_bed = the_git_bed.git_bed

PIPELINE = """trigger: [main]
resources:
  repositories:
    - repository: templates
      type: git
      name: Ledger/ledger-templates
      ref: refs/tags/v2
variables:
  buildConfiguration: Release
extends:
  template: dotnet/service.yml@templates
  parameters:
    solution: Ledger.sln
    extra:
      - script: dotnet format Ledger.sln --verify-no-changes
"""
TEMPLATE = """parameters:
  - name: solution
    type: string
  - name: integration
    type: boolean
    default: false
  - name: extra
    type: stepList
    default: []
jobs:
  - job: build
    steps:
      - task: UseDotNet@2
      - script: dotnet restore ${{ parameters.solution }}
        displayName: Restore
      - ${{ parameters.extra }}
      - template: steps/test.yml
        parameters:
          solution: ${{ parameters.solution }}
      - ${{ if eq(parameters.integration, true) }}:
          - script: semgrep --config=auto .
      - script: pip_audit --url $(FeedOfAdvisories)
"""
STEPS = """parameters:
  solution: none.sln
steps:
  - script: >-
      dotnet test ${{ parameters.solution }} -c $(buildConfiguration) --no-build
      --results-directory $(Agent.TempDirectory)
"""


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def _ledger(tmp_path: Path, pipeline: str = PIPELINE, **more: str) -> Path:
    return _write(tmp_path / "ledger", {"azure-pipelines.yml": pipeline, "Ledger.sln": "",
                                        "src/Ledger.csproj": "<Project></Project>", **more})


def _templates(tmp_path: Path, **more: str) -> Path:
    return _write(tmp_path / "templates", {"dotnet/service.yml": TEMPLATE,
                                           "dotnet/steps/test.yml": STEPS, **more})


def _opens(root: Path | None, why: str = "", asked: list | None = None):
    def elsewhere(name, ref):
        if asked is not None:
            asked.append((name, ref))
        return root, why

    return elsewhere


def test_the_commands_of_the_template_are_read_filled_in_and_cited(tmp_path):
    asked: list = []

    proposal = infer(_ledger(tmp_path), elsewhere=_opens(_templates(tmp_path), asked=asked))

    assert asked[0] == ("Ledger/ledger-templates", "v2"), "the tag the pipeline pins is the one read"
    test, setup = proposal.fields["validate.test"], proposal.fields["setup"]
    assert test.value == "dotnet test Ledger.sln -c Release --results-directory /tmp"
    assert "`--no-build`" in test.note and test.confidence == OBSERVED
    assert test.evidence[0].locator == "Ledger/ledger-templates: dotnet/steps/test.yml:5"
    assert setup.value == ["dotnet restore Ledger.sln"], "the install of the job that runs the test"
    assert setup.evidence[0].locator == "Ledger/ledger-templates: dotnet/service.yml:14"
    assert proposal.fields["validate.lint"].value == "dotnet format Ledger.sln --verify-no-changes"
    assert proposal.fields["validate.security"].value == "semgrep --config=auto .", (
        "a step under a condition is a step")


def test_a_command_with_a_value_no_file_gives_is_not_proposed_and_is_said(tmp_path):
    proposal = infer(_ledger(tmp_path), elsewhere=_opens(_templates(tmp_path)))

    said = [q for q in proposal.questions if "a value no file gives" in q]
    assert len(said) == 1 and "`dotnet/service.yml@templates`, and 1 of the commands" in said[0]
    assert "NOT read" not in " ".join(proposal.questions), "the rest of it was"
    assert "FeedOfAdvisories" not in str(to_manifest_dict(proposal))


def test_the_shells_own_substitution_is_no_missing_value(tmp_path):
    steps = "steps:\n  - script: pytest --rootdir $(pwd)\n"
    templates = _write(tmp_path / "t", {"dotnet/service.yml": steps})

    proposal = infer(_ledger(tmp_path), elsewhere=_opens(templates))

    assert proposal.fields["validate.test"].value == "pytest --rootdir $(pwd)"


@pytest.mark.parametrize("where", ["azure-pipelines.yml", "ci/steps.yml"])
def test_a_value_no_file_gives_keeps_a_command_of_the_projects_own_files_out(tmp_path, where):
    steps = ("steps:\n  - script: dotnet test $(solution)\n"
             "  - script: $(Build.ArtifactsPath)/run-tests.sh\n    displayName: Run tests\n"
             "  - script: ruff check --cache-dir $(mine) .\n"
             "  - script: semgrep --config=auto $(Build.SourcesDirectory)\n")
    files = {where: steps}
    if where != "azure-pipelines.yml":
        files["azure-pipelines.yml"] = f"steps:\n  - template: {where}\n"
    files[where] = "variables:\n  mine: /tmp/c\n" + files[where]

    proposal = infer(_write(tmp_path / "r", files))

    assert proposal.fields["validate.test"].value is None
    assert "validate.run-tests" not in proposal.fields
    assert proposal.fields["validate.security"].value == "semgrep --config=auto ."
    if where == "azure-pipelines.yml":
        assert proposal.fields["validate.lint"].value == "ruff check --cache-dir /tmp/c ."
    said = [q for q in proposal.questions if "a value no file gives" in q]
    assert len(said) == 1 and "2 of the commands" in said[0] and where in said[0]


@pytest.mark.parametrize(("pipeline", "elsewhere", "why"), ids=range(4), argvalues=[
    (PIPELINE, None, "it lives in the repository `Ledger/ledger-templates`"),
    (PIPELINE, _opens(None, "the product declares no repository `Ledger/ledger-templates`"),
     "the product declares no repository"),
    (PIPELINE.replace("repository: templates", "repository: other"), _opens(None),
     "`resources.repositories` maps `templates` to no repository"),
    (PIPELINE.replace("type: git", "type: github"), _opens(None),
     "`templates` is a repository on github"),
])
def test_what_could_not_be_read_is_said_with_what_was_proposed_without_it(
        tmp_path, pipeline, elsewhere, why):
    proposal = infer(_ledger(tmp_path, pipeline), elsewhere=elsewhere)

    said = next(q for q in proposal.questions if "NOT read" in q)
    assert why in said and "`azure-pipelines.yml`" in said
    assert "`dotnet/service.yml@templates`" in said
    assert "`setup`" in said, "what was proposed without it is named"
    assert proposal.fields["setup"].confidence == INFERRED
    assert "`dotnet/service.yml@templates`" in proposal.fields["setup"].note, (
        "the note stands beside the command it may have got wrong")
    # THE TESTS THE PIPELINE RUNS ARE IN THE TEMPLATE: an unfiltered `dotnet test` is not proposed
    # in its place, because the pipeline may leave tests out
    test = proposal.fields["validate.test"]
    assert not test.known and "`dotnet/service.yml@templates`" in test.note
    assert proposal.templates_not_read == ["dotnet/service.yml@templates"]


@pytest.mark.parametrize(("files", "why"), [
    ({"dotnet/service.yml": "steps:\n\t- script: pytest\n"}, "not a file this pass can parse"),
    ({"README.md": ""}, "the repository `Ledger/ledger-templates` holds no such file"),
])
def test_a_template_that_is_not_there_or_does_not_parse_is_said(tmp_path, files, why):
    templates = _write(tmp_path / "t", files)

    proposal = infer(_ledger(tmp_path), elsewhere=_opens(templates))

    assert any(why in q for q in proposal.questions), proposal.questions


def test_a_path_out_of_the_template_repository_opens_nothing(tmp_path):
    _write(tmp_path, {"secret.yml": "steps:\n  - script: pytest --outside\n"})
    for way in ("../secret.yml", "/../secret.yml"):
        pipeline = PIPELINE.replace("dotnet/service.yml", way)
        proposal = infer(_ledger(tmp_path, pipeline), elsewhere=_opens(_templates(tmp_path)))
        assert "--outside" not in str(proposal.model_dump()), way


@pytest.mark.parametrize("odd", ["resources: 3\nvariables: 4\n", "resources: {repositories: x}\n",
                                 "variables: [a, {name: b}]\nresources: {repositories: [1, {}]}\n"])
def test_a_pipeline_of_any_shape_is_read_without_stopping_the_onboarding(tmp_path, odd):
    templates = _write(tmp_path / "t", {"dotnet/service.yml": "parameters: 5\nsteps: 6\n"})

    proposal = infer(_ledger(tmp_path, f"{odd}extends:\n  template: dotnet/service.yml@templates\n"),
                     elsewhere=_opens(templates))

    # read to its end, and the template is not read in any of these: no test command is made up
    assert not proposal.fields["validate.test"].known
    assert proposal.fields["setup"].confidence == INFERRED


def test_templates_that_name_each_other_end(tmp_path):
    loop = "steps:\n  - script: pytest -q\n  - template: {}\n"
    templates = _write(tmp_path / "t", {"dotnet/service.yml": loop.format("again.yml"),
                                        "dotnet/again.yml": loop.format("service.yml")})

    proposal = infer(_ledger(tmp_path), elsewhere=_opens(templates))

    assert proposal.fields["validate.test"].value == "pytest -q"
    assert not [q for q in proposal.questions if "files deep" in q], "it goes round, not deep"


def test_a_chain_of_templates_too_long_to_follow_is_said(tmp_path):
    templates = _write(tmp_path / "t", {
        f"dotnet/{name}.yml": f"steps:\n  - template: {after}.yml\n"
        for name, after in zip(["service", *"abcdef"], "abcdefg", strict=False)})

    proposal = infer(_ledger(tmp_path), elsewhere=_opens(templates))

    assert any("files deep" in q for q in proposal.questions), proposal.questions


def test_a_file_of_the_pipelines_own_repository_is_named_with_self(tmp_path):
    templates = _write(tmp_path / "t", {
        "dotnet/service.yml": "steps:\n  - template: ci/own.yml@self\n"})
    root = _ledger(tmp_path, **{"ci/own.yml": "steps:\n  - script: pytest --own\n"})

    proposal = infer(root, elsewhere=_opens(templates))

    assert proposal.fields["validate.test"].value == "pytest --own"
    assert proposal.fields["validate.test"].evidence[0].path == "ci/own.yml"


@pytest.mark.parametrize(("inputs", "command"), [
    ("command: test\n          projects: '**/*Tests.csproj'\n          arguments: -c Release",
     "dotnet test Ledger.sln -c Release"),
    ("command: test\n          projects: t/T.csproj", "dotnet test t/T.csproj"),
])
def test_the_task_that_runs_dotnet_is_read_and_is_no_line_of_the_pipelines(
        tmp_path, inputs, command):
    """A task's fields say a command nobody wrote: it is proposed as inferred, and left out of what
    the pipelines are quoted as running, which the doctor holds a manifest against."""
    pipeline = (f"trigger: [main]\nsteps:\n  - task: DotNetCoreCLI@2\n    inputs:\n"
                f"          {inputs}\n  - task: DotNetCoreCLI@2\n    inputs:\n"
                f"          command: push\n")

    proposal = infer(_ledger(tmp_path, pipeline, **{"t/T.csproj": "<Project></Project>"}))

    test = proposal.fields["validate.test"]
    assert (test.value, test.confidence) == (command, INFERRED)
    assert test.evidence[0].locator == "azure-pipelines.yml:3"
    assert not proposal.ci_commands and not proposal.ci_files_with_checks
    assert "dotnet push" not in str(proposal.model_dump())


# ── the onboarding opens the repository the product declares ────────────────────────────────────

def _tagged(work: Path, tag: str) -> Path:
    """`work` with its one commit tagged, and a newer one on its main line."""
    def git(*args):
        subprocess.run(["git", "-C", str(work), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       check=True, capture_output=True)

    git("tag", tag)
    (work / "dotnet/steps/test.yml").write_text("steps:\n  - script: pytest --newer\n")
    git("commit", "-qam", "two")
    return work


def _project(docs: str = "") -> Project:
    extra = {"product": {"docs_repo": docs}} if docs else {}
    where = ProviderRef(kind="azure_devops", repo="ledger",
                        options={"organization": "acme", "project": "Ledger"})
    return Project(name="ledger", repo_path="/nowhere", tracker=where, forge=where, **extra)


@pytest.fixture
def cloned(tmp_path, monkeypatch, git_bed):
    """The addresses asked for, each served by a repository on this machine; no box, no review."""
    asked: list[str] = []
    (tmp_path / "clones").mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "clones"))
    origins = {name: a_repository_with_files(git_bed, tmp_path / f"{name}-origin", files)
               for name, files in {
        "ledger": {"azure-pipelines.yml": PIPELINE, "Ledger.sln": "", "a.csproj": "<Project/>"},
        "ledger-templates": {"dotnet/service.yml": TEMPLATE, "dotnet/steps/test.yml": STEPS},
        "ledger-context": {".beeverforge/product.yaml": "product: ledger\nsources: [ledger, "
                                                        "Ledger/ledger-templates]\n"}}.items()}
    _tagged(origins["ledger-templates"], "v2")

    def address(_view, repo="", token=None):
        asked.append(repo)
        return str(origins[repo.rsplit("/", 1)[-1]])

    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", lambda *a, **k: object())
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for", address)
    monkeypatch.setattr(ob, "_prove_in_box", lambda *a, **k: ("proven", [], []))
    proposed: list[str] = []

    def propose(*, checkout, manifest_path, **_):
        from types import SimpleNamespace

        proposed.append((Path(checkout) / manifest_path).read_text())
        return SimpleNamespace(ok=True, url="https://example.test/1", existed=False, detail="")

    monkeypatch.setattr("beeverforge.onboarding.propose_manifest.propose", propose)
    monkeypatch.setattr("beeverforge.onboarding.propose_manifest.already_proposed",
                        lambda *a, **k: "")
    return asked, proposed


def test_an_onboarding_reads_the_template_of_a_repository_named_with_it(tmp_path, cloned):
    asked, proposed = cloned

    out = ob.onboard_source_repo(_project(), "ledger", declared=["ledger", "ledger-templates"])

    assert out.ok, out.detail
    assert "dotnet test Ledger.sln -c Release --results-directory /tmp" in proposed[0], (
        "the tag's file, not the newer one of the main line")
    assert asked == ["ledger", "ledger-templates"]
    assert not list((tmp_path / "clones").iterdir()), "what was opened to be read is removed"


def test_an_onboarding_asks_the_product_which_repositories_are_its_own(tmp_path, cloned):
    asked, proposed = cloned

    ob.onboard_source_repo(_project("ledger-context"), "ledger")

    assert "-c Release" in proposed[0]
    assert [r.lower() for r in asked] == ["ledger", "ledger-context", "ledger/ledger-templates"]


def test_a_template_repository_of_the_forges_project_is_read_though_no_source_names_it(
        tmp_path, cloned):
    asked, proposed = cloned

    out = ob.onboard_source_repo(_project(), "ledger")

    assert out.ok, out.detail
    assert asked == ["ledger", "Ledger/ledger-templates"]
    assert "dotnet test Ledger.sln -c Release --results-directory /tmp" in proposed[0]
    assert not any("NOT read" in q for q in out.questions)


def test_a_template_repository_of_another_project_the_product_does_not_declare_is_not_opened(
        tmp_path, cloned, monkeypatch):
    asked, proposed = cloned
    other = PIPELINE.replace("Ledger/ledger-templates", "Elsewhere/ledger-templates")
    monkeypatch.setattr(ob, "_the_products_sources", lambda project: ([], ""))
    ob_clone = Path(tmp_path / "ledger-origin")
    (ob_clone / "azure-pipelines.yml").write_text(other)
    subprocess.run(["git", "-C", str(ob_clone), "commit", "-qam", "other project"], check=True)

    out = ob.onboard_source_repo(_project(), "ledger")

    assert asked == ["ledger"] and "-c Release" not in proposed[0]
    assert any("`Elsewhere/ledger-templates` is not a repository of this forge's project" in q
               and "`sources:`" in q for q in out.questions)


def test_the_same_name_in_another_project_is_another_repository(tmp_path, cloned):
    here = ob._TheProductsRepositories(_project(), ["ledger-templates"], token=None)

    assert here("Elsewhere/ledger-templates", "")[0] is None
    assert here("Ledger/ledger-templates", "")[0] is not None
    here.close()


def test_a_clone_that_failed_is_said_with_no_address(tmp_path, cloned, monkeypatch):
    monkeypatch.setattr("beeverforge.onboarding.propose_manifest.clone_for_proposal",
                        lambda **k: (None, "fatal: https://bot:s3cr3t-value@example.test/x denied"))
    here = ob._TheProductsRepositories(_project(), ["ledger-templates"], token=None)

    root, why = here("ledger-templates", "v2")

    assert root is None and "`ledger-templates` at `v2` could not be read" in why
    assert "s3cr3t-value" not in why


def test_nothing_of_a_template_is_run_by_the_reader(tmp_path, monkeypatch):
    def refused(*a, **k):
        raise AssertionError("a reader ran something")

    monkeypatch.setattr(subprocess, "run", refused)
    monkeypatch.setattr(subprocess, "Popen", refused)

    assert infer(_ledger(tmp_path), elsewhere=_opens(_templates(tmp_path))).fields




def test_what_to_do_about_a_template_nobody_read_is_said_with_it(tmp_path):
    proposal = infer(_ledger(tmp_path), elsewhere=None)

    said = next(q for q in proposal.questions if "NOT read" in q)
    assert "sources:" in said and "what it runs" in said


def test_an_unfiltered_test_command_is_proposed_where_the_pipeline_is_all_read(tmp_path):
    pipeline = "steps:\n  - script: dotnet test Ledger.sln\n"

    proposal = infer(_ledger(tmp_path, pipeline))

    assert proposal.fields["validate.test"].value == "dotnet test Ledger.sln"
    assert proposal.templates_not_read == []


def test_a_repository_with_no_pipeline_at_all_is_given_the_stacks_convention(tmp_path):
    root = _write(tmp_path / "plain", {"Ledger.sln": "", "src/Ledger.csproj": "<Project></Project>"})

    proposal = infer(root)

    assert proposal.fields["validate.test"].value == "dotnet test Ledger.sln --nologo -m:1"
    assert proposal.fields["validate.test"].confidence == INFERRED


def test_a_filter_the_pipeline_itself_runs_is_proposed_though_a_template_is_not_read(tmp_path):
    pipeline = PIPELINE + "    after:\n      - script: dotnet test Ledger.sln --filter Category!=Dev\n"
    pipeline = pipeline.replace("extends:", "steps:\n  - script: dotnet test Ledger.sln "
                                "--filter Category!=Dev\nextends:", 1)

    proposal = infer(_ledger(tmp_path, pipeline), elsewhere=None)

    assert "--filter Category!=Dev" in str(proposal.fields["validate.test"].value)


def test_the_convention_of_another_stack_is_proposed_though_a_template_is_not_read(tmp_path):
    root = _write(tmp_path / "py", {"azure-pipelines.yml": PIPELINE, "pyproject.toml":
                                    "[project]\nname='x'\n[tool.pytest.ini_options]\n",
                                    "tests/test_a.py": "def test_a():\n    pass\n"})

    proposal = infer(root, elsewhere=None)

    assert proposal.fields["validate.test"].known, proposal.fields["validate.test"]


def test_a_pipeline_whose_checks_are_all_left_out_is_still_one_with_checks(tmp_path):
    """What only the forge runs is read from the pipelines with checks: no `pr:` says it is one."""
    root = _write(tmp_path / "r", {"azure-pipelines.yml":
                  "jobs:\n  - job: build\n    variables:\n      - group: shared\n    steps:\n"
                  "      - script: dotnet test $(solution)\n"
                  "      - script: ./tools/audit-licences.sh\n"})

    assert infer(root).ci_files_with_checks == ["azure-pipelines.yml"]
    assert "audit-licences" in str(forge_steps.read(root, box=[]).steps)


@pytest.mark.parametrize("variables", ["  apiToken: made-up-value\n",
                                       "  - name: apiToken\n    value: made-up-value\n"])
def test_the_value_of_a_variable_named_as_a_secret_is_copied_nowhere(tmp_path, variables):
    root = _write(tmp_path / "r", {"azure-pipelines.yml": f"variables:\n{variables}"
                                   "steps:\n  - script: pytest --token $(apiToken)\n"})

    assert "made-up-value" not in infer(root).model_dump_json()


def test_filling_the_pipelines_own_file_does_not_start_reading_its_conditional_steps(tmp_path):
    pipeline = "steps:\n  - ${{ if eq(1, 1) }}:\n      - script: pytest -q\n"

    assert infer(_write(tmp_path, {"azure-pipelines.yml": pipeline})).fields[
        "validate.test"].value is None


_RUNS = "    steps:\n      - script: dotnet test -c $(mode)\n"
_OWN = "    variables:\n      mode: Release\n"


@pytest.mark.parametrize(("jobs", "command"), [
    (f"jobs:\n  - job: a\n{_RUNS}", "dotnet test -c Debug"),
    (f"jobs:\n  - job: a\n{_OWN}{_RUNS}", "dotnet test -c Release"),
    (f"jobs:\n  - job: a\n    variables:\n      - name: Mode\n        value: Release\n{_RUNS}",
     "dotnet test -c Release"),
    (f"stages:\n- stage: s\n  variables: {{mode: Release}}\n  jobs:\n  - job: a\n{_RUNS}",
     "dotnet test -c Release"),
    (f"jobs:\n  - job: other\n{_OWN}    steps: []\n  - job: a\n{_RUNS}", "dotnet test -c Debug"),
    (f"jobs:\n  - job: a\n    variables:\n      - ${{{{ if eq(1, 1) }}}}:\n          - name: mode\n"
     f"            value: Release\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    variables:\n      mode: $[ variables.other ]\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    strategy:\n      matrix:\n        one: {{mode: Release}}\n"
     f"        two: {{mode: Fast}}\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    variables:\n      - group: release\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    variables:\n      - template: vars/release.yml\n{_RUNS}", None),
    (f"stages:\n- stage: s\n  variables:\n  - ${{{{ if eq(1, 1) }}}}:\n    - group: release\n"
     f"  jobs:\n  - job: a\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    variables:\n      - name: mode\n        value: Fast\n"
     f"      - group: release\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    variables:\n      - group: release\n      - name: mode\n"
     f"        value: Fast\n{_RUNS}", "dotnet test -c Fast"),
    (f"jobs:\n  - job: a\n    variables: ${{{{ parameters.more }}}}\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    variables:\n      - name: ${{{{ parameters.one }}}}\n"
     f"        value: Fast\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    ${{{{ if eq(1, 1) }}}}:\n      variables: {{mode: Release}}\n{_RUNS}",
     None),
    (f"jobs:\n  - job: a\n    ${{{{ if eq(1, 1) }}}}:\n      variables: {{other: Release}}\n{_RUNS}",
     "dotnet test -c Debug"),
    (f"stages:\n- stage: s\n  ${{{{ if eq(1, 1) }}}}:\n    ${{{{ if eq(2, 2) }}}}:\n"
     f"      variables:\n      - group: release\n  jobs:\n  - job: a\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    ${{{{ insert }}}}: ${{{{ parameters.more }}}}\n{_RUNS}", None),
    (f"jobs:\n  - ${{{{ if eq(1, 1) }}}}:\n    - job: b\n      variables: {{mode: Release}}\n"
     f"      steps: []\n  - job: a\n{_RUNS}", "dotnet test -c Debug"),
    (f"jobs:\n  - job: a\n    strategy: ${{{{ parameters.legs }}}}\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    ${{{{ if eq(1, 1) }}}}:\n      strategy:\n        matrix:\n"
     f"          one: {{mode: Release}}\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    strategy:\n      matrix:\n        ${{{{ if eq(1, 1) }}}}:\n"
     f"          one: {{mode: Release}}\n{_RUNS}", None),
    (f"jobs:\n  - job: a\n    strategy:\n      ${{{{ if eq(1, 1) }}}}:\n        matrix:\n"
     f"          one: {{other: Release}}\n{_RUNS}", "dotnet test -c Debug"),
], ids=["the pipeline's", "the job's", "the job's, listed", "the stage's", "another job's",
        "under a condition", "worked out as it runs", "of a matrix", "of a group",
        "of a variables template", "of a group under a condition", "then a group",
        "after a group", "an expression", "a name that is an expression",
        "a condition around the block", "a condition around a block of others",
        "a condition in a condition", "an expression in the job", "a condition around another job",
        "an expression for the strategy", "a condition around the strategy",
        "a condition around a leg", "a condition around a matrix of others"])
def test_a_variable_has_the_value_of_the_place_that_sets_it(tmp_path, jobs, command):
    root = _write(tmp_path / "r", {"azure-pipelines.yml": f"variables:\n  mode: Debug\n{jobs}"})

    proposal = infer(root)

    assert proposal.fields["validate.test"].value == command
    assert any("a value no file gives" in q for q in proposal.questions) is (command is None)


def _names(ref: str, *own: str) -> str:
    return "jobs:\n" + "".join(f"  - job: j{n}\n{mine}    steps:\n      - template: {ref}\n"
                               for n, mine in enumerate(own))


_GROUP = "    variables:\n      - group: release\n"


@pytest.mark.parametrize(("own", "mode"), [
    ([""], "Debug"), ([_OWN], "Release"), ([_OWN, _OWN], "Release"), ([_OWN, ""], None),
    ([_GROUP], None), (["", _GROUP], None)])
@pytest.mark.parametrize("ref", ["ci/steps.yml", "steps.yml@templates"])
def test_a_template_is_given_what_holds_at_every_place_that_names_it(tmp_path, ref, own, mode):
    """It is read once, whoever names it."""
    steps = {ref.partition("@")[0]: "steps:\n  - script: dotnet test -c $(mode)\n"
                                    "  - script: ./tools/audit-licences.sh $(mode)\n"}
    head = ("resources:\n  repositories:\n    - repository: templates\n      type: git\n"
            "      name: Acme/ci\nvariables:\n  mode: Debug\n")
    root = _write(tmp_path / "r", {"azure-pipelines.yml": head + _names(ref, *own)})
    elsewhere = _opens(_write(tmp_path / "t", steps))
    if "@" not in ref:
        _write(root, steps)

    assert infer(root, elsewhere=elsewhere).fields["validate.test"].value == (
        mode and f"dotnet test -c {mode}")
    if "@" in ref:
        said = str(forge_steps.read(root, box=[], elsewhere=elsewhere,
                                    required=["azure-pipelines.yml"]).steps)
        assert f"audit-licences.sh {mode or '$(mode)'}" in said


@pytest.mark.parametrize(("one", "other", "mode", "kind"), [
    (_OWN, _OWN, "Release", "unit"), (_OWN, "", None, "unit"), ("", "", "Debug", "unit"),
    ("", _GROUP, None, None)], ids=["the same", "two values", "the pipeline's", "a group in one"])
def test_a_template_that_two_files_name_is_given_what_both_give_it(
        tmp_path, one, other, mode, kind):
    root = _write(tmp_path / "r", {
        "azure-pipelines.yml": "variables:\n  mode: Debug\n  kind: unit\njobs:\n"
                               "  - template: ci/a.yml\n  - template: ci/b.yml\n",
        "ci/a.yml": _names("steps.yml", one), "ci/b.yml": _names("steps.yml", other),
        "ci/steps.yml": "steps:\n  - script: npm run lint -- $(kind)\n  - template: more.yml\n",
        "ci/more.yml": "steps:\n  - script: dotnet test -c $(mode)\n"})

    proposal = infer(root)

    assert proposal.fields["validate.lint"].value == (kind and f"npm run lint -- {kind}")
    assert proposal.fields["validate.test"].value == (mode and f"dotnet test -c {mode}")
    assert any("a value no file gives" in q for q in proposal.questions) is (mode is None)


_TEST = "steps:\n  - script: dotnet test $(args)\n"


@pytest.mark.parametrize(("pipeline", "command"), [
    ("variables:\n  args: -c $(mode)\n  mode: Release\n" + _TEST, "dotnet test -c Release"),
    ("variables:\n  args: $(Build.SourcesDirectory)/App.sln\n" + _TEST, "dotnet test ./App.sln"),
    ("variables:\n- name: mode\n  value: Release\n- name: args\n"
     "  value: -c ${{ variables.mode }}\n" + _TEST, "dotnet test -c Release"),
    ("variables:\n  mode: Debug\n  args: -c $(mode)\njobs:\n- job: a\n"
     "  variables:\n    mode: Release\n  steps:\n  - script: dotnet test $(args)\n",
     "dotnet test -c Release"),
    ("variables:\n  args: -c Release\njobs:\n- job: a\n  variables:\n"
     "    args: ${{ variables.args }} --nologo\n  steps:\n  - script: dotnet test $(args)\n",
     "dotnet test -c Release --nologo"),
    ("variables:\n  args: -c $(mode)\n  mode: $(args)\n" + _TEST, None),
    ("variables:\n  args: -c $(unsaid)\n" + _TEST, None),
    ("variables:\n  args: --key $(apiToken)\n  apiToken: hunter2\n" + _TEST, None),
    ("variables:\n  a0: x\n" + "".join(f"  a{n}: $(a{n - 1}) $(a{n - 1})\n" for n in range(1, 41))
     + "  args: $(a40)\n" + _TEST, None),
], ids=["set after it", "a place of the service's", "through an expression",
        "one a job sets again", "itself in an outer place", "in a circle", "that no file sets",
        "named as a secret", "doubled forty times"])
def test_a_variable_whose_value_names_another_is_followed(tmp_path, pipeline, command):
    proposal = infer(_write(tmp_path / "r", {"azure-pipelines.yml": pipeline}))

    assert proposal.fields["validate.test"].value == command
    assert "hunter2" not in proposal.model_dump_json()


def test_what_a_variable_names_is_worth_what_the_templates_own_job_says(tmp_path):
    root = _write(tmp_path / "r", {
        "azure-pipelines.yml": "variables:\n  mode: Debug\n  args: -c $(mode)\njobs:\n"
                               "- template: ci/test.yml\n  parameters:\n    filter: Unit\n",
        "ci/test.yml": "parameters:\n- name: filter\njobs:\n- job: a\n  variables:\n"
                       "    mode: Release\n    only: --filter ${{ parameters.filter }}\n"
                       "  steps:\n  - script: dotnet test $(args) $(only)\n"})

    assert infer(root).fields["validate.test"].value == "dotnet test -c Release --filter Unit"


def test_a_whole_command_handed_over_as_a_parameter_has_its_variables_written_in(tmp_path):
    root = _write(tmp_path / "r", {
        "azure-pipelines.yml": "variables:\n  mode: Release\njobs:\n- template: ci/run.yml\n",
        "ci/run.yml": "parameters:\n- name: run\n  default: dotnet test -c $(mode)\njobs:\n"
                      "- job: a\n  steps:\n  - script: ${{ parameters.run }}\n"})

    assert infer(root).fields["validate.test"].value == "dotnet test -c Release"


def test_a_job_that_names_no_template_takes_nothing_from_one_that_does(tmp_path):
    root = _write(tmp_path / "r", {
        "azure-pipelines.yml": "variables:\n  mode: Debug\n" + _names("ci/steps.yml", "")
                               + f"  - job: deploy\n{_GROUP}    steps: []\n",
        "ci/steps.yml": "steps:\n  - script: dotnet test -c $(mode)\n"})

    assert infer(root).fields["validate.test"].value == "dotnet test -c Debug"


def test_a_template_reached_through_one_of_the_projects_own_is_given_what_holds_there(tmp_path):
    root = _write(tmp_path / "r", {
        "azure-pipelines.yml": "resources:\n  repositories:\n    - repository: templates\n"
                               "      type: git\n      name: Acme/ci\nvariables:\n  mode: Debug\n"
                               + _names("ci/mine.yml", _OWN),
        "ci/mine.yml": "steps:\n  - template: steps.yml@templates\n"})
    templates = _write(tmp_path / "t", {
        "steps.yml": "steps:\n  - script: ./tools/audit-licences.sh $(mode)\n"})

    said = str(forge_steps.read(root, box=[], elsewhere=_opens(templates),
                                required=["azure-pipelines.yml"]).steps)

    assert "audit-licences.sh Release" in said


@pytest.mark.parametrize(("other", "said"), [
    (_OWN, ["Release"]), ("    variables:\n      mode: Fast\n", ["Release", "Fast"])],
    ids=["the same", "two values"])
def test_a_step_that_two_files_run_with_two_values_is_two_steps(tmp_path, other, said):
    root = _write(tmp_path / "r", {
        "azure-pipelines.yml": "resources:\n  repositories:\n    - repository: templates\n"
                               "      type: git\n      name: Acme/ci\njobs:\n"
                               "  - template: ci/a.yml\n  - template: ci/b.yml\n",
        "ci/a.yml": _names("steps.yml@templates", _OWN),
        "ci/b.yml": _names("steps.yml@templates", other)})
    templates = _write(tmp_path / "t", {
        "steps.yml": "steps:\n  - script: ./tools/audit-licences.sh $(mode)\n"
                     "    displayName: Licences\n"})

    steps = forge_steps.read(root, box=[], elsewhere=_opens(templates),
                             required=["azure-pipelines.yml"]).steps

    assert [s.commands for s in steps] == [(f"./tools/audit-licences.sh {m}",) for m in said]


def test_a_condition_in_a_template_gives_no_value_to_the_templates_it_names(tmp_path):
    templates = _write(tmp_path / "t", {
        "dotnet/service.yml": "variables:\n  - name: mode\n    value: Debug\n"
                              "  - ${{ if eq(1, 1) }}:\n      - name: mode\n"
                              "        value: Release\njobs:\n  - job: a\n    steps:\n"
                              "      - template: steps.yml\n",
        "dotnet/steps.yml": "steps:\n  - script: dotnet test -c $(mode)\n"})

    root = _write(tmp_path / "r", {"azure-pipelines.yml": PIPELINE})

    assert infer(root, elsewhere=_opens(templates)).fields["validate.test"].value is None
