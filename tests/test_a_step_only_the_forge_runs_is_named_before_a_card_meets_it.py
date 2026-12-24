"""A step only the forge runs is named before a card meets it.

WHAT IT COST. A project's required build ran a dependency audit and a secret scan that no gate of
the box ran, and nothing said so: the card was built, gated and reviewed green, and its pull request
then went red on a check nobody could have seen coming. The pipeline that runs them is a file in the
same repository, and the reader of pipelines exists.

So each step that gates a pull request is read and is covered by the box, declared as the forge's
alone with a reason from a closed list, or undeclared. `box prove` and the certificate warn of an
undeclared one. NOTHING IS HELD AND NOTHING FAILS FOR IT: a project that works today goes on as it
did.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from beeverforge.adapters.forge.base import required_pipelines_of
from beeverforge.box_prove import FORGE_STEPS, prove
from beeverforge.contracts import Manifest
from beeverforge.contracts.manifest import ForgeOnlyStep
from beeverforge.onboarding import forge_steps as fs
from beeverforge.policy.scanners import AUDIT, SECRET_SCAN, is_only, kind_of, same_as
from tests.test_box_prove import _probes

AZURE = """\
trigger: {branches: {include: [main]}}
pr: {branches: {include: [main]}}
stages:
  - stage: Quality
    jobs:
      - job: gates
        steps:
          - task: NodeTool@0
            displayName: "Use Node"
          - script: npm --prefix web ci --no-audit --no-fund
            displayName: "web dependencies"
          - script: npm --prefix web run lint && npm --prefix web test
            displayName: "web lint and tests"
          - script: npm --prefix web audit --audit-level=high
            displayName: "dependency audit"
          - script: pytest --cov=app
            displayName: "pytest"
          - ${{ if eq(parameters.scan, true) }}:
            - script: >
                docker run --rm -v "$(Build.SourcesDirectory):/repo"
                ghcr.io/gitleaks/gitleaks:v8 detect --source=/repo
              displayName: "gitleaks"
          - template: steps/images.yml
          - template: shared/security.yml@templates
          - script: docker rm -f db || true
            displayName: "Tear down"
          - script: ./scripts/nightly-report.sh
            displayName: "Report"
            continueOnError: true
  - stage: Deploy
    condition: and(succeeded(), eq(variables['Build.SourceBranch'], 'refs/heads/main'))
    jobs:
      - deployment: dev
        strategy: {runOnce: {deploy: {steps: [{script: ./deploy.sh, displayName: "Deploy"}]}}}
"""
IMAGES = """\
steps:
  - script: |
      set -euo pipefail
      docker build -t app .
      docker run app --check
    displayName: "Build the image"
"""
GITHUB = """\
on: {pull_request: {}}
jobs:
  test:
    steps:
      - uses: actions/checkout@v4
      - uses: acme/scan-action@v2
      - run: uv run pytest -q
      - name: Audit
        run: pip-audit -r requirements.txt
  shared: {uses: ./.github/workflows/shared.yml}
  publish:
    if: github.event_name == 'push'
    steps: [{run: ./publish.sh}]
"""
BOX = ["npm --prefix web ci", "npm --prefix web run lint", "npm --prefix web test -- --run",
       "pytest -q"]


@pytest.fixture
def azure(tmp_path) -> Path:
    (tmp_path / "ci" / "steps").mkdir(parents=True)
    (tmp_path / "ci" / "pr.yml").write_text(AZURE)
    (tmp_path / "ci" / "steps" / "images.yml").write_text(IMAGES)
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "package.json").write_text(
        '{"scripts": {"lint": "eslint .", "test": "vitest"}}')
    return tmp_path


@pytest.fixture
def github(tmp_path) -> Path:
    flows = tmp_path / ".github" / "workflows"
    flows.mkdir(parents=True)
    (flows / "ci.yml").write_text(GITHUB)
    (flows / "shared.yml").write_text(
        "on: {workflow_call: {}}\njobs: {a: {steps: [{name: Contract, run: ./contract.sh}]}}\n")
    (flows / "nightly.yml").write_text(
        "on: {schedule: [{cron: '0 0 * * *'}]}\njobs: {a: {steps: [{run: ./nightly.sh}]}}\n")
    return tmp_path


def _names(reading, state):
    return [s.name for s in reading.of(state)]


# ═══ the three lists ════════════════════════════════════════════════════════════════════════════

def test_each_step_of_the_required_build_is_covered_undeclared_or_said_as_not_read(azure):
    got = fs.read(azure, box=BOX, required=["/ci/pr.yml"])
    assert _names(got, fs.UNDECLARED) == ["dependency audit", "gitleaks", "Build the image"]
    assert _names(got, fs.COVERED) == ["web lint and tests", "pytest"]
    assert _names(got, fs.UNREAD) == ["Use Node", "shared/security.yml@templates"]
    assert _names(got, fs.PREPARES) == ["web dependencies", "Tear down"]
    assert got.required_known


def test_a_step_is_cited_at_the_line_it_is_written_on(azure):
    audit, scan, image = fs.read(azure, box=BOX, required=["ci/pr.yml"]).of(fs.UNDECLARED)
    lines = AZURE.splitlines()
    assert audit.file == "ci/pr.yml" and "audit" in lines[audit.line - 1]
    assert image.at.startswith("ci/steps/images.yml:")
    assert (audit.kind, scan.kind, image.kind) == (AUDIT, SECRET_SCAN, "")


def test_a_step_declared_with_its_reason_is_neither_missing_nor_covered(azure):
    declared = [ForgeOnlyStep(step="Build the  image", reason="needs-containers"),
                ForgeOnlyStep(step="shared/security.yml@templates", reason="needs-a-secret"),
                ForgeOnlyStep(step="a step that is gone", reason="reports")]
    got = fs.read(azure, box=BOX, forge_only=declared, required=["ci/pr.yml"])
    assert set(_names(got, fs.DECLARED)) == {"shared/security.yml@templates", "Build the image"}
    assert "Build the image" not in _names(got, fs.UNDECLARED)
    assert got.stale == ("a step that is gone",)


def test_a_check_the_box_runs_only_in_part_is_not_covered(azure):
    got = fs.read(azure, box=["npm --prefix web run lint", "pytest"], required=["ci/pr.yml"])
    step = next(s for s in got.of(fs.UNDECLARED) if s.name == "web lint and tests")
    assert step.missing == ("npm --prefix web test",)


def test_the_same_tool_in_another_directory_is_another_check(azure):
    got = fs.read(azure, box=[*BOX, "npm --prefix tools audit"], required=["ci/pr.yml"])
    assert "dependency audit" in _names(got, fs.UNDECLARED)
    got = fs.read(azure, box=[*BOX, "npm --prefix web audit"], required=["ci/pr.yml"])
    assert "dependency audit" in _names(got, fs.COVERED)


def test_a_pipeline_the_forge_requires_and_this_repository_has_not_is_said(azure):
    got = fs.read(azure, box=BOX, required=["ci/gone.yml"])
    assert _names(got, fs.UNREAD) == ["ci/gone.yml"] and not got.of(fs.UNDECLARED)


def test_no_required_build_is_nothing_to_compare(azure):
    got = fs.read(azure, box=BOX, required=[])
    assert got.steps == () and got.required_known


def test_on_github_the_workflows_of_a_pull_request_are_read_and_no_other(github):
    got = fs.read(github, box=["pytest"], required=None)
    assert got.files == (".github/workflows/ci.yml",) and not got.required_known
    assert _names(got, fs.UNDECLARED) == ["Audit", "Contract"]
    assert _names(got, fs.UNREAD) == ["acme/scan-action@v2"]
    assert _names(got, fs.COVERED) == ["uv run pytest -q"]


@pytest.mark.parametrize("file,text", [
    (".gitlab-ci.yml", "audit: {script: [npm audit]}\n"), ("Jenkinsfile", "sh 'npm audit'\n"),
    ("bitbucket-pipelines.yml", "pipelines: {}\n"), ("azure-pipelines.yml", "steps: [\n")])
def test_a_pipeline_this_reader_does_not_know_is_said_as_not_read(tmp_path, file, text):
    """Never as "no build runs here": somebody's build does, and nobody looked at it."""
    (tmp_path / file).write_text(text)
    got = fs.read(tmp_path, box=[])
    assert _names(got, fs.UNREAD) == [file]
    _, said = _proved(got)
    assert said.ok and file in said.message and "no build runs" not in said.message


def test_a_template_that_names_itself_ends(tmp_path):
    (tmp_path / "a.yml").write_text("steps: [{template: a.yml}, {script: make check}]\n")
    got = fs.read(tmp_path, box=[], required=["a.yml"])
    assert _names(got, fs.UNDECLARED) == ["make check"] and _names(got, fs.UNREAD) == ["a.yml"]


@pytest.mark.parametrize("command,kind", [
    ("npm audit", AUDIT), ("npm --prefix web audit --omit=dev", AUDIT),
    ("npx -y pnpm@9.1.0 --dir web audit --prod", AUDIT), ("python -m pip_audit", AUDIT),
    ("dotnet list A.sln package --vulnerable", AUDIT),
    ("dotnet restore -p:NuGetAudit=true", AUDIT), ("npm ci --no-audit --no-fund", ""),
    ("npm run audit-log", ""), ("gitleaks detect", SECRET_SCAN),
    ("docker run x/gitleaks:v8 detect", SECRET_SCAN), ("pytest -k audit", "")])
def test_an_audit_and_a_secret_scan_are_known_wherever_the_tool_stands(command, kind):
    assert kind_of(command) == kind


@pytest.mark.parametrize("command,kind,only", [
    ("npm audit", AUDIT, True), ("cd web && npm audit", AUDIT, True),
    ("npm audit && pip-audit", AUDIT, True), ("cd web && gitleaks git .", SECRET_SCAN, True),
    ("pytest -q && pip-audit", AUDIT, False), ("npm audit || true", AUDIT, False),
    ("npm audit; npm test", AUDIT, False), ("ruff check . && gitleaks git .", SECRET_SCAN, False),
    ("cd web", AUDIT, False), ("", AUDIT, False)])
def test_a_gate_is_an_audit_or_a_scan_only_when_that_is_all_it_does(command, kind, only):
    assert is_only(command, kind) is only


@pytest.mark.parametrize("ours,theirs,same", [
    ("pytest -q", "uv run pytest --cov=app tests", True),
    ("npm test", "npm run test -- --run", True),
    ("npm --prefix web audit", "npx npm --prefix=web audit --json", True),
    ("docker run ghcr.io/x/gitleaks:v8 detect", "gitleaks git .", True),
    ("npm test", "npm audit", False), ("ruff check .", "ruff format --check .", False),
    ("bash scripts/a.sh", "bash scripts/b.sh", False), ("pip-audit", "npm audit", False)])
def test_two_commands_are_one_check_by_what_they_run(ours, theirs, same):
    assert (same_as(ours)[0] == same_as(theirs)[0]) is same


# ═══ the manifest ═══════════════════════════════════════════════════════════════════════════════

def test_a_reason_outside_the_list_is_refused():
    with pytest.raises(ValidationError, match="needs-a-secret"):
        Manifest(forge_only=[{"step": "npm audit", "reason": "it is slow"}])
    assert Manifest().forge_only == []


# ═══ which builds the forge requires ════════════════════════════════════════════════════════════

def _policy(definition, **over):
    return {"isEnabled": True, "isDeleted": False, "isBlocking": True,
            "type": {"id": "0609b952-1397-4640-95ec-e00a01b2c241"},
            "settings": {"buildDefinitionId": definition, "scope": [
                {"repositoryId": "this", "refName": "refs/heads/main", "matchKind": "Exact"}]},
            **over}


def _azure_forge(configs, definitions):
    from tests.test_the_forge_can_read_a_foreign_repository import ado_forge

    forge = ado_forge({"GET policy/configurations": {"value": configs},
                       **{f"GET build/definitions/{n}": d for n, d in definitions.items()}})
    forge._repo_guid = "this"  # noqa: SLF001 — its own route, covered by its own tests
    return forge


def test_azure_repos_names_the_file_of_each_build_a_merge_requires():
    reviewers = _policy(0, type={"id": "fa4e907d-c16b-4a4c-9dfa-4906e5d171dd"})
    forge = _azure_forge(
        [_policy(1), _policy(2, isBlocking=False), _policy(3, isEnabled=False), reviewers,
         _policy(4), _policy(5), _policy(1)],
        {1: {"process": {"yamlFilename": "/ci/pr.yml"}, "repository": {"id": "THIS"}},
         4: {"process": {"type": 1}},
         5: {"process": {"yamlFilename": "ci/pr.yml"}, "repository": {"id": "another"}}})
    assert required_pipelines_of(forge, "main") == [
        "ci/pr.yml", "build definition 4, which has no YAML file",
        "ci/pr.yml in another repository"]
    assert required_pipelines_of(forge, "release") == []


def test_a_forge_that_cannot_say_is_not_one_that_requires_nothing():
    from beeverforge.adapters.azure_devops import AzureDevOpsError

    forge = _azure_forge([_policy(1)], {})
    forge.fake.raises["GET build/definitions/1"] = AzureDevOpsError("→ 403 Forbidden", status=403)
    assert required_pipelines_of(forge, "main") is None
    assert required_pipelines_of(object(), "main") is None


@pytest.mark.parametrize("answer", [RuntimeError("no network"), "ci/pr.yml", [1], None])
def test_a_row_that_breaks_or_answers_no_list_of_files_could_not_say(answer):
    class _Row:
        def required_pipelines(self, *, base):
            if isinstance(answer, Exception):
                raise answer
            return answer

    assert required_pipelines_of(_Row(), "main") is None


# ═══ `box prove`, the command, the certificate, the pull request ════════════════════════════════

def _proved(reading):
    proof = prove("acme", "img:1", _probes(forge_steps=lambda: reading))
    return proof, next(f for f in proof.findings if f.check == FORGE_STEPS)


def test_the_proof_names_every_undeclared_step_and_holds_no_card(azure):
    proof, said = _proved(fs.read(azure, box=BOX, required=["ci/pr.yml"]))
    assert said.ok is False and said.advisory is True
    for word in ("docker build", "gitleaks", "npm audit", "dependency audit (ci/pr.yml:",
                 "not read, so not compared: Use Node"):
        assert word in said.message, word
    assert "forge_only:" in said.remedy and "validate:" in said.remedy
    assert proof.ok, "a project that works today was stopped by the new check"


def test_the_proof_says_it_when_every_step_is_accounted_for_and_when_none_could_be_read(azure):
    ok = fs.read(azure, box=[*BOX, "npm --prefix web audit", "gitleaks detect", "docker build ."],
                 forge_only=[ForgeOnlyStep(step="Build the image", reason="needs-containers")],
                 required=["ci/pr.yml"])
    proof, said = _proved(ok)
    assert said.ok and "4 step(s)" in said.message and "1 declared" in said.message
    assert "not read, so not compared" in said.message, "an unread step was left out"
    _, unread = _proved(None)
    assert unread.ok and "could not be read" in unread.message
    assert not [f for f in prove("a", "i", _probes()).findings if f.check == FORGE_STEPS]


@pytest.mark.parametrize("missing", [True, False])
@pytest.mark.parametrize("ref", ["", "a-branch"])
def test_the_command_warns_and_answers_as_the_proof_does(monkeypatch, missing, ref):
    """A project that works today does not start failing a command because it was told something."""
    from types import SimpleNamespace

    from typer.testing import CliRunner

    from beeverforge import cli
    from beeverforge.actions.base import done

    finding = {"check": FORGE_STEPS, "ok": not missing, "message": "npm audit", "advisory": missing}
    monkeypatch.setattr(cli, "_get_project", lambda _n: SimpleNamespace(name="acme"))
    monkeypatch.setattr(cli, "_perform", lambda *_a, **_k: done(
        "PROVEN", key="acme", state="proven", recorded_at="/proofs/acme.json",
        proof={"ok": True, "findings": [finding]}))
    got = CliRunner().invoke(cli.app, ["box", "prove", "acme", *(["--ref", ref] if ref else [])])
    assert got.exit_code == 0, got.output
    assert ("warn  forge steps" in got.output) is missing
    assert ("WOULD PROVE" if ref else "PROVEN — acme can build") in got.output
    assert ("Cards keep running" in got.output) is (missing and not ref)


def test_the_certificate_warns_naming_the_tools_and_nothing_of_the_repository():
    """Nothing that certifies today starts failing because this learned to see more."""
    from tests import test_certify_controls_answer_from_what_was_read as cert

    box = {"valid": True, "state": "valid", "advisories": [
        {"check": FORGE_STEPS, "message": "2 step(s): gitleaks, npm audit\n- Acme scan (ci:3)"}]}
    got = cert._answer("C-PROOF", cert._reading(projects=[cert._project(cert._repo(box=box))]))  # noqa: SLF001
    assert got.result == "pass" and "warning: 2 step(s): gitleaks, npm audit" in got.detail
    assert "`forge_only:`" in got.detail and "Acme" not in got.detail
    expired = {**box, "valid": False, "state": "expired"}
    got = cert._answer("C-PROOF", cert._reading(projects=[cert._project(cert._repo(box=expired))]))  # noqa: SLF001
    assert got.result == "fail" and "gitleaks" in got.detail
    for advisories in (None, [], [{"check": "validate", "message": "a gate"}]):
        box = {"valid": True, "state": "valid", "advisories": advisories}
        got = cert._answer("C-PROOF", cert._reading(projects=[cert._project(cert._repo(box=box))]))  # noqa: SLF001
        assert got.result == "pass" and "warning" not in got.detail


@pytest.mark.parametrize("command,tool", [
    ("npm --prefix web audit", "npm audit"), ("bash scripts/acme.sh", "a script"),
    ('conn="Server=db,1433', "a script"), ("docker build .", "docker build")])
def test_a_tool_is_named_and_a_path_is_not(command, tool):
    assert fs.Step("f", 1, "n", fs.UNDECLARED, missing=(command,)).tool() == tool


def test_the_pull_request_says_which_steps_only_the_forge_runs():
    from types import SimpleNamespace

    from beeverforge.contracts import JobState, RunResult, Ticket
    from beeverforge.orchestrator.machine import JobRunner

    ticket = Ticket(id="#1", title="t", objective="o", repo="o/app", acceptance_criteria=[])
    result = RunResult(ticket_id="#1", state=JobState.VALIDATING)

    def body(**manifest):
        return JobRunner._pr_body(  # noqa: SLF001
            SimpleNamespace(manifest=Manifest(**manifest)), ticket, result)

    said = body(forge_only=[{"step": "Build the image", "reason": "needs-containers"}])
    assert "Only the forge runs: `Build the image` (needs-containers)" in said
    assert "Only the forge runs" not in body()


def test_a_project_s_own_reading_compares_with_every_gate_it_declares(azure, monkeypatch):
    """Through the door `box prove` uses: the manifest's setup, its gates and its components'."""
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                        lambda *_a, **_k: object())
    monkeypatch.setattr("beeverforge.credentials.forge_token_for", lambda _p: None)
    (azure / "azure-pipelines.yml").write_text(AZURE.replace("steps/images", "ci/steps/images"))
    manifest = Manifest(validate={"test": "pytest", "audit": {"command": "npm --prefix web audit",
                                                              "advisory": True}},
                        components={"web": {"path": "web/**", "stack": "node", "validate": {
                            "lint": "npm --prefix web run lint", "test": "npm --prefix web test"}}})
    got = fs.of_project(object(), azure, manifest)
    assert got.files == ("azure-pipelines.yml",) and not got.required_known
    assert _names(got, fs.UNDECLARED) == ["gitleaks", "Build the image"]
