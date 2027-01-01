"""The integration contract each release publishes: actions, reads, checks, names and rules.

An integrator that drives the engine through its actions and reads can only find out that it
relies on something a release lacks when it runs against that release. So each release generates
one machine-readable file from the code — `docs/reference/integration-contract.json` — and holds
it to what the code says: every action with its parameters and refusal reasons, the published
read models and health checks, the credential and environment names the code reads, the rules a
message must meet to start a turn, and the GET API paths.

The file is written by `python -m beeverforge.api.contract`. The same command checks a file
against the code and answers whether an action takes a parameter. The release workflow runs the
check before it assembles the assets, so a drifted file fails the release instead of shipping.
"""

from __future__ import annotations

import ast
import json
import pathlib
import re
import shutil
import subprocess

import pytest
import yaml

from tests.the_tree_read_once import parsed

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "docs" / "reference" / "integration-contract.json"
ASSEMBLY = ROOT / "scripts" / "collect-release-assets.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
OBSERVABILITY = ROOT / "beeverforge" / "observability"
COMMAND = "python -m beeverforge.api.contract"

needs_a_posix_shell = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("sh", "sha256sum", "find", "sed")),
    reason="this machine has no sh, sha256sum, find or sed — the assembly cannot be run here")


def _contract() -> dict:
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def _as_rendered(document: dict) -> str:
    """`document` in the bytes the generator writes, so only what was changed in it differs."""
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def test_has_action_without_a_file_answers_from_the_installed_code_outside_a_checkout(
        tmp_path, monkeypatch, capsys):
    from beeverforge.api.contract import main

    name, param = _action_parameters()
    monkeypatch.chdir(tmp_path)

    assert main(["--has-action", name, "--param", param]) == 0
    assert "the installed release" in capsys.readouterr().out
    assert main(["--has-action", name, "--file", "missing.json"]) == 2


def test_the_check_says_a_file_it_cannot_read(tmp_path, capsys):
    from beeverforge.api.contract import main

    assert main(["--check", str(tmp_path / "missing.json")]) == 1
    said = capsys.readouterr().err
    assert "could not read" in said and COMMAND in said


def _action_parameters() -> tuple[str, str]:
    """An action and a parameter it takes, read from the catalogue rather than typed in."""
    from beeverforge import actions

    for name, spec in sorted(actions.CATALOG.items()):
        if spec.required:
            return name, spec.required[0]
        if spec.optional:
            return name, spec.optional[0]
    raise AssertionError("the catalogue has no action with a parameter")


# ── the file is the code's, and its check says how to write it again ──────────────────────────


def test_the_committed_contract_is_the_one_the_code_generates():
    from beeverforge.api.contract import COMMAND as SAID
    from beeverforge.api.contract import render

    assert CONTRACT.is_file(), f"{CONTRACT} is not in the tree"
    committed = CONTRACT.read_text(encoding="utf-8")
    assert committed == render(), (
        f"{CONTRACT.relative_to(ROOT)} is not what the code generates. Write it again with:\n\n"
        f"    {SAID}\n")


def test_the_contract_carries_its_schema_and_release():
    import beeverforge
    from beeverforge.api.contract import SCHEMA

    contract = _contract()
    assert contract["schema"] == SCHEMA
    assert contract["release"] == beeverforge.__version__


def test_a_new_version_changes_one_short_line_of_the_contract(monkeypatch):
    """GitHub's API leaves out a change that is too large. While the contract was one line, a
    release's pull request showed nothing of what it changed there, and its review could not
    end."""
    from beeverforge.api import contract

    before = contract.render().splitlines()
    monkeypatch.setattr(contract, "__version__", "99.0.0")
    after = contract.render().splitlines()

    assert len(after) == len(before)
    assert [new for old, new in zip(before, after, strict=True) if new != old] == [
        '  "release": "99.0.0",']


def test_the_check_refuses_a_changed_action_parameter_and_names_the_command(tmp_path, capsys):
    """A test asserts the check fails on a changed action parameter: the file says an action takes
    something it does not, and the check must refuse it and name how to write the file again."""
    from beeverforge.api.contract import render

    tampered = tmp_path / "integration-contract.json"
    document = json.loads(render())
    name = sorted(document["actions"])[0]
    document["actions"][name]["optional"] = [
        *document["actions"][name]["optional"], "a-parameter-no-action-takes"]
    tampered.write_text(_as_rendered(document), encoding="utf-8")

    from beeverforge.api.contract import main

    assert main(["--check", str(tampered)]) == 1
    error = capsys.readouterr().err
    assert COMMAND in error, error
    assert str(tampered) in error, error


def test_the_check_passes_on_the_committed_file():
    from beeverforge.api.contract import main

    assert main(["--check"]) == 0


def test_the_command_writes_the_contract(tmp_path):
    from beeverforge.api.contract import main, render

    target = tmp_path / "integration-contract.json"
    assert main([str(target)]) == 0
    assert target.read_text(encoding="utf-8") == render()


# ── every entry of its scope is in it ──────────────────────────────────────────────────────────


def test_every_action_is_present_with_its_parameters_and_refusal_reasons():
    from beeverforge import actions

    listed = _contract()["actions"]
    assert set(listed) == set(actions.CATALOG), (
        "the contract and the action catalogue do not list the same actions")

    for name, spec in actions.CATALOG.items():
        row = listed[name]
        assert row["required"] == list(spec.required), name
        assert row["optional"] == list(spec.optional), name
        assert row["refusals"] == list(actions.reasons(name)), name


def test_every_get_api_path_is_present():
    from beeverforge.api.openapi import document

    paths = document()["paths"]
    wanted = sorted(path for path, ops in paths.items() if "get" in ops)
    listed = _contract()["get_paths"]

    assert listed == wanted
    assert all(path in paths and "get" in paths[path] for path in listed)


def test_the_contract_matches_what_a_deployment_answers(monkeypatch):
    """The file attached to a release is the contract a deployment of that release serves: the
    action catalogue `GET /api/v1/actions` answers and the GET paths `/openapi.json` names."""
    from fastapi.testclient import TestClient

    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    from beeverforge.api.app import app

    client = TestClient(app)
    served = {row["name"]: row for row in client.get("/api/v1/actions").json()}
    actions = _contract()["actions"]
    assert set(actions) == set(served)
    for name, row in actions.items():
        assert row["required"] == served[name]["required"], name
        assert row["optional"] == served[name]["optional"], name
        assert row["refusals"] == served[name]["refusals"], name
        assert row["needs_admin"] == served[name]["needs_admin"], name
        assert row["installation"] == served[name]["installation"], name

    paths = client.get("/openapi.json").json()["paths"]
    assert _contract()["get_paths"] == sorted(
        path for path, ops in paths.items() if "get" in ops)


def test_every_published_read_model_and_check_is_present():
    from beeverforge.observability import factory_health

    found = _published_models_from_the_modules()
    contract = _contract()
    assert contract["read_models"] == sorted(found)
    assert contract["checks"] == {
        "factory": list(factory_health.FACTORY_CHECKS),
        "project": list(factory_health.PROJECT_CHECKS),
    }


def _published_models_from_the_modules() -> set[str]:
    """Every `MODEL` / `MODELS` a module of `observability` declares at the top of its file."""
    names: set[str] = set()
    for path in sorted(OBSERVABILITY.glob("*.py")):
        if path.name == "__init__.py":
            continue
        tree = parsed(path)
        declares = any(
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id in {"MODEL", "MODELS"} for t in node.targets)
            for node in tree.body)
        if not declares:
            continue
        module = __import__(f"beeverforge.observability.{path.stem}", fromlist=["*"])
        for attr in ("MODEL", "MODELS"):
            if not hasattr(module, attr):
                continue
            value = getattr(module, attr)
            if isinstance(value, str):
                names.add(value)
            else:
                names.update(value)
    return names


def test_every_credential_and_environment_name_is_present_and_no_value_is():
    from beeverforge import environ

    read = environ.names_read()
    contract = _contract()
    credentials = sorted(name for name in read if environ.holds_a_credential(name))
    environment = sorted(name for name in read if not environ.holds_a_credential(name))

    assert contract["credentials"] == credentials
    assert contract["environment"] == environment
    assert not (set(contract["credentials"]) & set(contract["environment"]))
    for name in (*contract["credentials"], *contract["environment"]):
        assert environ.ENV_NAME_SHAPE.match(name), name


def test_every_addressing_rule_is_present():
    from beeverforge.product import addressing

    rules = _contract()["addressing"]["rules"]
    assert list(rules) == list(addressing.REASONS)
    assert set(addressing.RULE_MEANS) == set(addressing.REASONS)
    for reason in addressing.REASONS:
        assert rules[reason] == addressing.RULE_MEANS[reason]
        assert rules[reason].strip(), reason


# ── the tool answers what a release has ─────────────────────────────────────────────────────────


def test_the_tool_answers_whether_a_release_has_an_action_with_a_parameter(capsys):
    from beeverforge.api.contract import main

    name, param = _action_parameters()
    assert main(["--has-action", name, "--param", param]) == 0
    assert name in capsys.readouterr().out

    assert main(["--has-action", name, "--param", "a-parameter-no-action-takes"]) == 1
    assert "a-parameter-no-action-takes" in capsys.readouterr().out

    assert main(["--has-action", "an-action-no-release-has"]) == 1
    assert "an-action-no-release-has" in capsys.readouterr().out


def test_the_tool_answers_about_a_named_release_file(tmp_path, capsys):
    from beeverforge.api.contract import main, render

    release = tmp_path / "release-x.json"
    document = json.loads(render())
    name, param = _action_parameters()
    document["actions"].pop(name)
    release.write_text(json.dumps(document), encoding="utf-8")

    assert main(["--has-action", name, "--param", param, "--file", str(release)]) == 1
    assert name in capsys.readouterr().out


# ── the release attaches it, checks it first, and replaces it on a re-run ───────────────────────


@needs_a_posix_shell
def test_the_release_assembly_attaches_the_contract(tmp_path):
    dist = tmp_path / "dist"
    done = subprocess.run(["sh", str(ASSEMBLY), str(dist)], cwd=ROOT, capture_output=True,
                          text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    attached = dist / CONTRACT.name
    assert attached.is_file(), done.stdout
    assert attached.read_text(encoding="utf-8") == CONTRACT.read_text(encoding="utf-8")


@needs_a_posix_shell
def test_re_running_the_release_assembly_replaces_the_contract_never_adds_a_second(tmp_path):
    tree = tmp_path / "tree"
    (tree / "docs" / "reference").mkdir(parents=True)
    shutil.copy(ROOT / "docker-compose.yml", tree / "docker-compose.yml")
    shutil.copy(ROOT / ".env.compose.example", tree / ".env.compose.example")
    contract = tree / "docs" / "reference" / CONTRACT.name
    dist = tmp_path / "dist"

    def assemble() -> subprocess.CompletedProcess[str]:
        return subprocess.run(["sh", str(ASSEMBLY), str(dist)], cwd=tree, capture_output=True,
                              text=True, timeout=120)

    contract.write_text('{"release": "first"}\n', encoding="utf-8")
    assert assemble().returncode == 0
    contract.write_text('{"release": "second"}\n', encoding="utf-8")
    done = assemble()
    assert done.returncode == 0, done.stderr

    assert [p.name for p in dist.iterdir()].count(CONTRACT.name) == 1
    assert (dist / CONTRACT.name).read_text(encoding="utf-8") == '{"release": "second"}\n'
    sums = (dist / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert sum(1 for line in sums if line.split()[-1] == CONTRACT.name) == 1


def _waits_for(jobs: dict, name: str, wanted: str) -> bool:
    needs = jobs[name].get("needs") or []
    needs = [needs] if isinstance(needs, str) else needs
    return wanted in needs or any(_waits_for(jobs, n, wanted) for n in needs)


def test_the_release_workflow_checks_the_contract_before_it_publishes():
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    steps = jobs["contract"]["steps"]
    [check] = [s for s in steps
               if COMMAND in str(s.get("run", "")) and "--check" in str(s.get("run", ""))]

    assert not check.get("continue-on-error") and not jobs["contract"].get("continue-on-error")
    assert "if" not in jobs["contract"], (
        "a skipped job would skip the images every push to main publishes")
    for publishing in ("base_image", "images", "pypi", "release"):
        assert _waits_for(jobs, publishing, "contract"), (
            f"{publishing} publishes without waiting for the contract check")
        condition = str(jobs[publishing].get("if", ""))
        assert "always()" not in condition and "failure()" not in condition, publishing
    [publish] = [s for s in jobs["release"]["steps"]
                 if str(s.get("uses", "")).startswith("softprops/action-gh-release")]
    assert publish["with"]["files"] == "dist/*", (
        "the release does not attach every file the assembly writes")
    assert publish["with"]["overwrite_files"] is True, (
        "a re-run of the release must replace the contract, not add a second")


def test_the_release_workflow_test_runs_the_check_on_a_changed_parameter(tmp_path, capsys):
    """The command the workflow runs is the one the suite drives: a changed parameter in the
    checked-in file is exit 1 and stderr names the command that writes it again."""
    from beeverforge.api.contract import main, render

    changed = tmp_path / "contract.json"
    document = json.loads(render())
    name = sorted(document["actions"])[0]
    document["actions"][name]["required"] = [*document["actions"][name]["required"], "changed"]
    changed.write_text(_as_rendered(document), encoding="utf-8")

    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    step = next(s for s in workflow["jobs"]["contract"]["steps"]
                if COMMAND in str(s.get("run", "")) and "--check" in str(s.get("run", "")))
    assert re.search(r"python\s+-m\s+beeverforge\.api\.contract\s+--check", str(step["run"]))
    assert main(["--check", str(changed)]) == 1
    assert "python -m beeverforge.api.contract" in capsys.readouterr().err


def test_the_committed_description_is_the_one_the_app_serves():
    """A stale one stops the nightly release: its version pull request writes the file again and
    may change `info.version` alone."""
    from beeverforge.api import openapi

    committed = (ROOT / openapi.COMMITTED).read_text(encoding="utf-8")
    assert committed == openapi.render(), f"write it again: {openapi.COMMAND}"


def test_the_committed_description_of_the_events_is_the_one_its_module_writes():
    """Nothing else writes it: a change to a model an event carries left it behind once, and no
    check said so."""
    from beeverforge.api import events

    committed = (ROOT / events.COMMITTED).read_text(encoding="utf-8")
    assert committed == events.render(), "write it again: python -m beeverforge.api.events"
