"""A .NET project has a preset, and onboarding aims it at the solution it found (#1289).

NO .NET SDK RUNS HERE. `dotnet` is a script on the PATH that records what it was asked and with
which environment: these tests hold what the platform hands the SDK, through the shell that hands
it over, and not what the SDK does with it. The commands, the filter's syntax and the roll-forward
policy are Microsoft's documentation's (`dotnet test` with VSTest, "Run selected unit tests",
"Select which .NET version to use").
"""

from __future__ import annotations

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
    assert {argv[0] for argv, _ in asked} >= {"restore", "build", "format"}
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


def test_a_solution_at_the_root_needs_no_gate_of_its_own(repo):
    """The preset's own commands find it, and a copy of them in the manifest would be one more
    thing to keep."""
    from beeverforge.onboarding.infer import StackSighting, _components_proposal

    stacks = [StackSighting(stack=s, expressible=True, roots=[r], evidence=[])
              for s, r in (("dotnet", "backend"), ("node", "web"))]

    proposal, _ = _components_proposal(stacks, dotnet_target="Shop.slnx")

    assert proposal.value["backend"] == {"path": "backend/**", "stack": "dotnet"}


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
