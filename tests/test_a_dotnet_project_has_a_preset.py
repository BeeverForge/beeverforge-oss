"""A .NET project has a preset, and onboarding aims it at the solution it found (#1289).

NO .NET SDK RUNS HERE. `dotnet` is a script on the PATH that records what it was asked and with
which environment: these tests hold what the platform hands the SDK, through the shell that hands
it over, and not what the SDK does with it. The commands, the filter's syntax and the roll-forward
policy are Microsoft's documentation's (`dotnet test` with VSTest, "Run selected unit tests",
"Select which .NET version to use").
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess

import pytest

from beeverforge.box_prove import component_gates
from beeverforge.contracts import Manifest
from beeverforge.onboarding.infer import infer, propose, render_yaml, to_manifest_dict
from beeverforge.orchestrator.validation import applicable_validations, gate_commands
from beeverforge.policy import load_preset
from beeverforge.policy.conformance import check
from beeverforge.util import yaml_io
from tests import the_git_bed

git_bed = the_git_bed.git_bed


@pytest.fixture
def dotnet(tmp_path, monkeypatch):
    """`dotnet` as a script that records its arguments and the roll-forward it was given."""
    tools, asked = tmp_path / "tools", tmp_path / "asked.jsonl"
    tools.mkdir()
    script = tools / "dotnet"
    script.write_text(
        "#!/usr/bin/env python3\nimport json, os, sys\n"
        f"print(json.dumps([sys.argv[1:], os.environ.get('DOTNET_ROLL_FORWARD', '')]), "
        f"file=open({str(asked)!r}, 'a'))\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("DOTNET_ROLL_FORWARD", raising=False)

    def run(gates: dict) -> list[tuple[list[str], str]]:
        for command in gate_commands(gates).values():
            subprocess.run(["sh", "-c", command], check=True, capture_output=True)
        return [tuple(json.loads(line)) for line in asked.read_text().splitlines()]

    return run


def _manifest(**over) -> Manifest:
    return Manifest.model_validate({"version": 1, "validate": {"security": "true"}, **over})


@pytest.fixture
def repo(git_bed, tmp_path):
    return lambda files: the_git_bed.a_repository_with_files(git_bed, tmp_path / "repo", files)


POLYGLOT = {
    "backend/Shop.sln": "Microsoft Visual Studio Solution File\n",
    "backend/src/Shop.csproj": "<Project></Project>\n",
    "web/package.json": '{"scripts": {"test": "node --test"}}\n',
    "web/package-lock.json": "{}\n",
}


def test_a_component_on_the_stack_restores_builds_tests_and_checks_the_format(dotnet, tmp_path):
    manifest = _manifest(components={"api": {"path": "src/**", "stack": "dotnet"}})
    assert not [i for i in check(manifest, tmp_path).issues if "unknown stack" in i.message]

    gates = applicable_validations(["api"], manifest)
    asked = dotnet({role: gates[role] for role in load_preset("dotnet")["validate"]})

    assert [argv[0] for argv, _ in asked] == ["restore", "build", "test", "format"]
    assert asked[3][0] == ["format", "--verify-no-changes"], "the check would rewrite the code"


def test_the_tests_run_without_what_needs_the_outside_world_and_on_the_runtime_there_is(dotnet):
    """The filter reaches `dotnet` as ONE argument (it holds `&` and `!`, which a shell reads), and
    names each category both ways: a framework that does not know one name excludes nothing by it."""
    (argv, roll_forward), = dotnet({"test": load_preset("dotnet")["validate"]["test"]})

    assert argv[:2] == ["test", "--filter"] and len(argv) == 3, argv
    conditions = argv[2].split("&")
    for category in ("Integration", "E2E", "EndToEnd", "External"):
        assert f"Category!={category}" in conditions and f"TestCategory!={category}" in conditions
    assert roll_forward == "Major"


def test_a_project_s_own_gate_wins_over_the_preset_s():
    manifest = _manifest(components={"api": {"path": "src/**", "stack": "dotnet", "validate": {
        "test": "dotnet test --framework net8.0"}}})

    assert applicable_validations(["api"], manifest)["test"] == "dotnet test --framework net8.0"


def test_a_dotnet_area_is_declared_and_its_gates_name_the_solution_that_is_not_at_the_root(
        repo, dotnet):
    """`dotnet` looks for a solution where it runs, the repository's root: aimed at nothing, every
    gate of a `backend/Shop.sln` would fail before it read the code."""
    proposal = infer(repo(POLYGLOT))
    assert not proposal.cannot_express, proposal.cannot_express

    manifest = Manifest.model_validate(to_manifest_dict(proposal))

    assert manifest.components["backend"].stack == "dotnet"
    proven = {label: gate for label, gate in component_gates(manifest).items()
              if label.startswith("backend:")}
    asked = dotnet(proven)
    assert [argv[0] for argv, _ in asked] == ["restore", "build", "test", "format"], asked
    assert all(argv[1] == "backend/Shop.sln" for argv, _ in asked), asked


def test_the_command_the_team_runs_is_not_replaced_by_the_preset_s(repo):
    """A component's gate wins over the repository's, so the preset's is left out of the component
    where the pipeline already says how the tests run."""
    own = "dotnet test backend/Shop.sln --filter Category=Unit"
    root = repo({**POLYGLOT, "azure-pipelines.yml":
                 f"pr: [main]\nsteps:\n- script: {own}\n"})

    manifest = Manifest.model_validate(to_manifest_dict(infer(root)))

    assert "test" not in manifest.components["backend"].validation
    assert applicable_validations(["backend"], manifest)["test"] == own


def _proposed(root) -> Manifest:
    return Manifest.model_validate(to_manifest_dict(infer(root)))


@pytest.mark.parametrize("files, others", [
    ({"api/pyproject.toml": "[project]\nname = 'api'\n[tool.pytest.ini_options]\n",
      "api/tests/test_a.py": "def test_a(): pass\n"}, "pytest"),
    ({"web/package.json": '{"scripts": {"test": "node --test", "lint": "eslint ."}}\n',
      "web/package-lock.json": "{}\n",
      "azure-pipelines.yml": "pr: [main]\nsteps:\n- script: ruff check backend\n"
                             "- script: python -m pytest backend\n"}, "pytest"),
])
def test_another_stack_s_command_is_not_the_dotnet_area_s(repo, files, others):
    """Review of 916923dd: the repository's `pytest` took the role, so a change of the .NET area
    ran `pytest`, and neither its tests nor its format check."""
    manifest = _proposed(repo({"backend/Shop.sln": "\n", "backend/src/Shop.csproj": "<Project/>\n",
                               **files}))
    assert others in manifest.validation["test"], manifest.validation

    gates = applicable_validations(["backend"], manifest)

    assert "dotnet test backend/Shop.sln --filter" in gates["test"], gates
    assert gates["lint"] == "dotnet format backend/Shop.sln --verify-no-changes"


@pytest.mark.parametrize("command", [
    "dotnet test build/Api.slnf", "dotnet test build/dirs.proj",
    "dotnet test", "dotnet test --filter Category=Unit"])
def test_a_command_on_a_solution_in_no_area_is_not_every_area_s(repo, command):
    """A command that names another solution, a solution filter or nothing at all (`dotnet test`
    at the root) does not take `billing/`'s gate: a change there ran the API's tests, or nothing,
    and passed."""
    manifest = _proposed(repo({
        **WEB, "api/Api.csproj": "<Project/>\n", "billing/Billing.csproj": "<Project/>\n",
        "build/Api.slnf": "{}\n", "build/dirs.proj": "<Project/>\n",
        "azure-pipelines.yml": f"pr: [main]\nsteps:\n- script: {command}\n"}))
    assert manifest.validation["test"] == command, manifest.validation

    ran = applicable_validations(["billing"], manifest)["test"]

    assert "dotnet test billing/Billing.csproj --filter" in ran, ran


@pytest.mark.parametrize("pipeline", [
    ("azure-pipelines.yml",
     "pr: [main]\nsteps:\n- script: dotnet test\n  workingDirectory: backend\n"),
    (".github/workflows/ci.yml",
     "name: ci\non: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
     "      - run: cd backend && dotnet test\n"),
])
def test_a_team_command_run_in_one_area_does_not_take_another_area_s_test(repo, pipeline):
    """`workingDirectory:` and `cd` are dropped when a command is read, so the bare `dotnet test`
    they ran in `backend/` looks like a command of the whole repository. Run at the root it reaches
    no area whose solution is elsewhere, so `billing/` keeps its own test."""
    path, body = pipeline
    manifest = _proposed(repo({
        **WEB, "backend/Shop.sln": "\n", "backend/src/Shop.csproj": "<Project/>\n",
        "billing/Billing.csproj": "<Project/>\n", path: body}))

    assert "dotnet test billing/Billing.csproj --filter" in (
        manifest.components["billing"].validation["test"])


def test_a_command_onboarding_guessed_does_not_stand_for_the_preset_s(repo):
    """With nothing in the repository that says how the tests run, the whole repository's command
    is this module's guess: it has no filter, and it took the preset's place."""
    root = repo({"backend/Shop.sln": "\n", "backend/src/Shop.csproj": "<Project/>\n",
                 "web/package.json": "{}\n", "web/package-lock.json": "{}\n"})

    manifest = _proposed(root)

    assert manifest.validation["test"].startswith("dotnet test"), manifest.validation
    assert "Category!=Integration" in applicable_validations(["backend"], manifest)["test"]


WEB = {"web/package.json": "{}\n", "web/package-lock.json": "{}\n"}


def test_each_dotnet_area_names_its_own_solution_or_project(repo):
    """Every area's gates named the repository's first solution, so a change of `tools/` was
    checked by building `backend/`. A team's command for one area is not the other's either."""
    manifest = _proposed(repo({
        **WEB, "backend/Shop.sln": "\n", "backend/src/Shop.csproj": "<Project/>\n",
        "tools/Seed.csproj": "<Project/>\n",
        "azure-pipelines.yml": "pr: [main]\nsteps:\n- script: dotnet test backend/Shop.sln\n"}))

    assert "test" not in manifest.components["backend"].validation
    tools = manifest.components["tools"].validation
    assert tools["build"] == "dotnet build tools/Seed.csproj"
    assert "dotnet test tools/Seed.csproj --filter" in tools["test"]


@pytest.mark.parametrize("solution", [
    'Project("{FAE0}") = "Shop", "..\\src\\Shop\\Shop.csproj", "{1}"\nEndProject\n',
    '<Solution><Project Path="../src/Shop/Shop.csproj" /></Solution>\n'])
def test_an_area_is_checked_by_the_solution_that_holds_its_projects(repo, solution):
    kind = "slnx" if solution.startswith("<") else "sln"
    manifest = _proposed(repo({**WEB, f"eng/Shop.{kind}": solution,
                               "src/Shop/Shop.csproj": "<Project/>\n"}))

    assert manifest.components["src"].validation["build"] == f"dotnet build eng/Shop.{kind}"


def test_an_area_whose_tests_are_elsewhere_is_asked_about_and_not_guessed(repo):
    """`dotnet test` on a project with no tests passes: naming `lib/`'s own would be a gate that is
    green and ran nothing, while the tests that reference it sit in another area."""
    root = repo({**WEB, "backend/Shop.sln": "\n", "backend/Shop.csproj": "<Project/>\n",
                 "lib/Lib.csproj": "<Project/>\n",
                 "checks/Lib.Tests.csproj":
                 '<Project><ProjectReference Include="..\\lib\\Lib.csproj" /></Project>\n'})
    proposal = infer(root)

    components = proposal.fields["components"].value
    assert "validate" not in components["lib"], components
    assert components["checks"]["validate"]["build"] == "dotnet build checks/Lib.Tests.csproj"
    asked = [q for q in proposal.questions if "are the gates of" in q]
    assert len(asked) == 1 and "`lib/`" in asked[0] and "`checks/`" not in asked[0], asked


def test_a_solution_at_the_root_needs_no_gate_of_its_own():
    """The preset's own commands find it, and a copy of them in the manifest would be one more
    thing to keep."""
    from beeverforge.onboarding.infer import StackSighting, _components_proposal

    stacks = [StackSighting(stack=s, expressible=True, roots=[r], evidence=[])
              for s, r in (("dotnet", "backend"), ("node", "web"))]

    proposal, _ = _components_proposal(stacks, dotnet_targets={"backend": "Shop.slnx"})

    assert proposal.value["backend"] == {"path": "backend/**", "stack": "dotnet"}


def test_env_apply_writes_the_gates_of_a_component(repo, tmp_path, monkeypatch):
    """`env apply` gets one `components` field carrying each component's `validate` gates;
    accepting it writes them with the component."""
    from beeverforge.actions.base import Actor
    from beeverforge.actions.catalog import _env_apply_impl

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    root = repo(POLYGLOT)

    out = asyncio.run(_env_apply_impl(project=str(root), by=Actor(id="tester", via="test"),
                                      yes=True, accept=["components"]))

    assert out.ok, out.message
    written = Manifest.model_validate(
        yaml_io.load((root / ".beeverforge/project.yaml").read_text()))
    assert written.components["backend"].validation == _proposed(
        root).components["backend"].validation != {}


def test_the_proposal_shown_is_the_proposal_made(repo):
    """The page a person reads carries the gates too, one on each line and in YAML that says the
    same, and so do the fields an agent reads."""
    root = repo(POLYGLOT)
    proposal = infer(root)
    gates = proposal.fields["components"].value["backend"]["validate"]

    page = render_yaml(proposal)
    assert yaml_io.load(page)["components"]["backend"]["validate"] == gates
    assert '      build: "dotnet build backend/Shop.sln"' in page.splitlines(), page
    assert propose(root)["components.backend.validate.build"]["value"] == "dotnet build backend/Shop.sln"
