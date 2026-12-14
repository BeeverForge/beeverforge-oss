"""Azure board and tracker settings are changed through the existing action."""

import asyncio
import json

import pytest

from beeverforge import actions
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.registry import ProjectRegistry

ADMIN = actions.Actor(id="operator", via="panel", admin=True)


@pytest.fixture
def registered(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    project = Project(
        name="api", repo_path="https://dev.azure.com/acme/Desk/_git/api",
        tracker=ProviderRef(kind="azure_devops", repo="Desk",
                            options={"organization": "acme", "work_item_type": "Issue"}),
        forge=ProviderRef(kind="azure_devops", repo="api",
                          options={"organization": "acme", "project": "Desk"}),
    )
    ProjectRegistry().add(project)
    return project


def _set(options):
    return asyncio.run(actions.perform("project_set_tracker_options", by=ADMIN,
                                       project="api", options=options))


def test_azure_board_and_tracker_read_the_settings_written_by_the_action(registered):
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.tracker.registry import build_tracker

    outcome = _set({"team": "Platform", "areas": {"Portal": "web"},
                    "state_map": {"todo": "Ready", "done": "Done"},
                    "columns": {"todo": "Ready", "done": "Done"}})
    assert outcome.ok, outcome.message
    project = ProjectRegistry().get("api")
    assert project.forge == registered.forge
    assert json.loads(project.tracker.options["areas"]) == {"Portal": "web"}
    assert project.tracker.options["team"] == "Platform"
    assert build_tracker(project).state_map["todo"] == "Ready"
    board = build_board(project)
    assert board._team == "Platform"
    assert board._areas == {"portal": "web"}


@pytest.mark.parametrize("areas", ["not-json", [], {"Portal": 5}, {"": "web"}, {"Portal": ""},
                                   {"Portal": "web", " portal ": "api"}])
def test_bad_area_maps_are_refused_without_changing_the_project(registered, areas):
    before = ProjectRegistry().get("api").model_dump()
    outcome = _set({"team": "Platform", "areas": areas})
    assert not outcome.ok and "areas" in outcome.message
    assert ProjectRegistry().get("api").model_dump() == before


def test_unknown_azure_options_are_refused_without_changing_the_project(registered):
    before = ProjectRegistry().get("api").model_dump()
    assert not _set({"teem": "Platform"}).ok
    assert ProjectRegistry().get("api").model_dump() == before


def test_cli_sets_azure_tracker_options(registered):
    from typer.testing import CliRunner

    from beeverforge.cli import app

    out = CliRunner().invoke(app, ["project", "set-tracker-options", "api",
                                  "team=Platform", 'areas={"Portal":"web"}'])
    assert out.exit_code == 0, out.output
    options = ProjectRegistry().get("api").tracker.options
    assert options["team"] == "Platform"
    assert json.loads(options["areas"]) == {"Portal": "web"}


def test_workload_identity_is_validated_and_written_on_the_tracker(registered):
    out = _set({"identity": "workload", "identity_client_id": "identity-123"})
    assert out.ok, out.message
    options = ProjectRegistry().get("api").tracker.options
    assert options["identity"] == "workload"
    assert options["identity_client_id"] == "identity-123"


@pytest.mark.parametrize("asked", [
    {"identity": "unknown"},
    {"identity_client_id": "identity-123"},
    {"identity": "workload", "token_env": "AZURE_DEVOPS_PAT"},
])
def test_invalid_identity_is_refused_without_writing(registered, asked):
    before = ProjectRegistry().get("api").model_dump()
    assert not _set(asked).ok
    assert ProjectRegistry().get("api").model_dump() == before
