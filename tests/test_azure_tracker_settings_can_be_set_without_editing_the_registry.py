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
                                   {"Portal": "web", " portal ": "api"},
                                   '{"Portal": "web", "Portal": "api"}'])
def test_bad_area_maps_are_refused_without_changing_the_project(registered, areas):
    before = ProjectRegistry().get("api").model_dump()
    outcome = _set({"team": "Platform", "areas": areas})
    assert not outcome.ok and "areas" in outcome.message
    assert ProjectRegistry().get("api").model_dump() == before


@pytest.mark.parametrize("options", [
    '{"areas": {"Portal": "web", "Portal": "api"}}',
    '{"team": "Platform", "team": "Core"}',
])
def test_an_options_object_that_names_a_key_twice_is_refused(registered, options):
    """JSON KEEPS THE LAST OF A REPEATED KEY AND DROPS THE FIRST WITHOUT A WORD (review of #1219):
    the whole `options` object is read refusing one, at every depth, so a repeated area is not
    collapsed before the area map is checked."""
    before = ProjectRegistry().get("api").model_dump()
    outcome = _set(options)
    assert not outcome.ok and "twice" in outcome.message, outcome.message
    assert ProjectRegistry().get("api").model_dump() == before


def test_the_cli_refuses_an_area_named_twice(registered):
    """The command hands every map as text, so this is the way a repeated area comes in."""
    from typer.testing import CliRunner

    from beeverforge.cli import app

    before = ProjectRegistry().get("api").model_dump()
    out = CliRunner().invoke(app, ["project", "set-tracker-options", "api",
                                  'areas={"Portal":"web","Portal":"api"}'])
    assert out.exit_code != 0 and "areas" in out.output, out.output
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


def test_the_azure_board_reads_the_board_and_the_columns_written_by_the_action(registered):
    from beeverforge.adapters.board import build_board

    outcome = _set({"board": "Platform Board", "columns": {"todo": "Ready", "done": "Closed"}})
    assert outcome.ok, outcome.message
    board = build_board(ProjectRegistry().get("api"))
    assert board._board == "Platform Board"
    assert board._names["todo"] == "Ready"
    assert board._names["done"] == "Closed"


def test_an_area_map_replaces_the_one_the_project_holds(registered):
    from beeverforge.adapters.board import build_board

    assert _set({"areas": {"Portal": "web"}}).ok
    assert _set({"areas": {"Backoffice": "api"}}).ok
    project = ProjectRegistry().get("api")
    assert json.loads(project.tracker.options["areas"]) == {"Backoffice": "api"}
    assert build_board(project)._areas == {"backoffice": "api"}


@pytest.mark.parametrize(("held", "asked"), [
    ({"token_env": "ACME_ADO_PAT"}, {"identity": "workload"}),
    ({"identity": "workload"}, {"token_env": "ACME_ADO_PAT"}),
])
def test_switching_between_a_token_and_the_workload_identity_is_refused(registered, held, asked):
    """THE LIMIT `docs/setup/azure-devops.md` §5 STATES: options are merged and none is removed, so
    the credential the project holds stays beside the one asked, and an axis has one credential."""
    registry = ProjectRegistry()
    registry.set_tracker_options("api", held)
    before = registry.get("api").model_dump()
    outcome = _set(asked)
    assert not outcome.ok and "token_env" in outcome.message, outcome.message
    assert ProjectRegistry().get("api").model_dump() == before


def _keys_read(*functions) -> set[str]:
    """Every key a function reads with `options.get(<key>)`: a literal, or a name the credential
    registry defines (`IDENTITY_CLIENT_ID_OPTION`)."""
    import ast
    import inspect
    import textwrap

    from beeverforge.adapters.credential import registry as credentials

    read: set[str] = set()
    for function in functions:
        tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "get" and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "options" and node.args):
                continue
            key = node.args[0]
            if isinstance(key, ast.Constant):
                read.add(key.value)
            elif isinstance(key, ast.Name):
                assert hasattr(credentials, key.id), (
                    f"{function.__qualname__} reads options.get({key.id}), a name the credential "
                    f"registry does not define: say here which module it comes from")
                read.add(getattr(credentials, key.id))
    return read


def test_every_option_the_azure_row_accepts_is_one_its_readers_read():
    """Both sides from the source, as the Jira row's guard does (engineering-lessons §5). A SUBSET,
    NOT AN EQUALITY: the Azure tracker and board also read options registration writes
    (`work_item_type`, `order_by`, `pickup_status`, `scope_epic`), which this action does not set.
    The readers are the tracker's builder, the board's, the column map the board is handed and the
    one credential resolution (`azure_devops.credential_source` and the declaration it checks)."""
    from beeverforge.adapters import azure_devops
    from beeverforge.adapters.board import factory as boards
    from beeverforge.adapters.credential.registry import declared_identity
    from beeverforge.adapters.tracker import registry as trackers

    read = _keys_read(trackers._azure_devops, boards._azure_devops, boards.declared_columns,
                      azure_devops.scope_epic_of, azure_devops.credential_source,
                      declared_identity)
    declared = set(trackers.settable_options("azure_devops"))

    assert declared, "the Azure row declares the options the action sets"
    assert declared <= read, f"declared and read by nothing: {sorted(declared - read)}"
