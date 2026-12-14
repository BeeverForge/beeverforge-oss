"""A start by key cannot work a card another project's board owns."""

import asyncio

import pytest

from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts.project import Project, ProviderRef


@pytest.mark.parametrize("durable", [False, True])
@pytest.mark.parametrize("held", [False, None])
def test_a_start_refuses_an_outside_or_unreadable_slice(
    monkeypatch, tmp_path, durable, held
):
    from beeverforge import factory, paths
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.tracker import registry

    project = Project(name="api", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="jira", repo="DAR",
                                          options={"scope_jql": 'labels = "api"'}))
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))
    monkeypatch.setattr(boards, "build_board", lambda *a, **kw: type(
        "Board", (), {"holds": lambda self, ref: held})())
    monkeypatch.setattr(registry, "build_tracker", lambda *a, **kw: pytest.fail(
        "the tracker must not be changed or read after the slice refused"))
    monkeypatch.setattr(factory, "resolve_box_image", lambda *a, **kw: "image")
    monkeypatch.setattr(paths, "project_log_dir", lambda p: tmp_path)
    launched = []

    async def connected():
        return None, None

    async def durable_start(*args, **kwargs):
        launched.append("durable")
        return catalog.done("started")

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_start_durable", durable_start)
    monkeypatch.setattr("subprocess.Popen", lambda *a, **kw: launched.append("local"))
    outcome = asyncio.run(catalog._start(
        project="api", issue="DAR-2", by=Actor(id="ana", display="Ana", via="panel"),
        sandbox="worktree", durable=durable))
    assert not outcome.ok
    assert launched == []


@pytest.mark.parametrize(("area", "result", "expected"), [
    ("([System.AreaPath] UNDER 'Desk\\Team')", ["42"], True),
    ("([System.AreaPath] UNDER 'Desk\\Team')", [], False),
    ("([System.AreaPath] UNDER 'Desk\\Team')", None, None),
    ("", ["42"], None),
])
def test_an_azure_start_checks_the_teams_area(monkeypatch, area, result, expected):
    from beeverforge.adapters.board.azure_devops import AzureBoardsBoard

    board = AzureBoardsBoard(organization="acme", project="Desk", team="Team", token="test")
    queries = []
    monkeypatch.setattr(board, "_team_area_clause", lambda: area)
    monkeypatch.setattr(board, "_run", lambda where: queries.append(where) or result)
    assert board.start_holds("42") is expected
    if area:
        assert area in queries[0] and "[System.Id] = 42" in queries[0]
    else:
        assert queries == []


def test_an_azure_start_checks_epic_before_team_area(monkeypatch):
    from beeverforge.adapters.board.azure_devops import AzureBoardsBoard

    board = AzureBoardsBoard(organization="acme", project="Desk", team="Team", token="test",
                             scope_epic="100")
    monkeypatch.setattr(board, "_epic_ids", lambda: frozenset({"41"}))
    monkeypatch.setattr(board, "_team_area_clause", lambda: pytest.fail(
        "a card outside the Epic must be refused first"))
    assert board.start_holds("42") is False


@pytest.mark.parametrize("durable", [False, True])
def test_azure_start_refuses_an_item_in_another_teams_area(monkeypatch, tmp_path, durable):
    from beeverforge import credentials
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.board.azure_devops import AzureBoardsBoard
    from beeverforge.adapters.tracker import registry

    project = Project(name="api", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="azure_devops", repo="Desk"))
    board = AzureBoardsBoard(organization="acme", project="Desk", team="Platform", token="test")
    # `holds` alone answers True without an Epic, but the team-area query finds no such item.
    assert board.holds("42") is True
    monkeypatch.setattr(board, "_team_area_clause", lambda: "([System.AreaPath] UNDER 'Desk\\API')")
    queries = []
    monkeypatch.setattr(board, "_run", lambda where: queries.append(where) or [])
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))
    monkeypatch.setattr(credentials, "tracker_token_for", lambda project: None)
    monkeypatch.setattr(boards, "build_board", lambda *a, **kw: board)
    monkeypatch.setattr(registry, "build_tracker", lambda *a, **kw: pytest.fail(
        "the other team's card must not be fetched"))
    launched = []

    async def durable_start(*args, **kwargs):
        launched.append("durable")
        return catalog.done("started")

    monkeypatch.setattr(catalog, "_start_durable", durable_start)
    monkeypatch.setattr("subprocess.Popen", lambda *a, **kw: launched.append("local"))
    out = asyncio.run(catalog._start(
        project="api", issue="42", by=Actor(id="ana", display="Ana", via="panel"),
        sandbox="worktree", durable=durable))
    assert not out.ok and launched == []
    assert "not in api's slice" in out.message
    assert len(queries) == 1 and "[System.Id] = 42" in queries[0]


def test_an_azure_start_does_not_guess_the_default_team(monkeypatch):
    from beeverforge.adapters.board.azure_devops import AzureBoardsBoard

    board = AzureBoardsBoard(organization="acme", project="Desk", token="test")

    class Unreadable:
        def call(self, *args, **kwargs):
            raise RuntimeError("default team unavailable")

    monkeypatch.setattr(board, "_client", lambda **kwargs: Unreadable())
    monkeypatch.setattr(board, "_team_area_clause", lambda: pytest.fail(
        "a guessed default team cannot authorize a start"))
    assert board.start_holds("42") is None


@pytest.mark.parametrize(("home", "refused"), [
    ("web", True), ("api", False), (None, False),
])
def test_a_start_refuses_a_card_belonging_to_another_repository(monkeypatch, home, refused):
    from beeverforge import credentials
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.tracker import registry
    from beeverforge.runtime.start_scope import refusal

    project = Project(name="api", repo_path="/repo",
                      tracker=ProviderRef(kind="local", repo="api"))
    monkeypatch.setattr(credentials, "tracker_token_for", lambda project: None)
    monkeypatch.setattr(credentials, "deployment_tracker_token", lambda project: None)
    monkeypatch.setattr(boards, "build_board", lambda *a, **kw: None)
    monkeypatch.setattr(registry, "build_tracker", lambda *a, **kw: type(
        "Tracker", (), {"get_ticket": lambda self, ref: type(
            "Ticket", (), {"belongs_to": home})()})())
    why = refusal(project, "42")
    assert bool(why) is refused
    if refused:
        assert "web" in why and "not started" in why


def test_a_tracker_that_cannot_be_read_does_not_authorize_a_start(monkeypatch):
    from beeverforge import credentials
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.tracker import registry
    from beeverforge.runtime.start_scope import refusal

    project = Project(name="api", repo_path="/repo",
                      tracker=ProviderRef(kind="local", repo="api"))
    monkeypatch.setattr(credentials, "tracker_token_for", lambda project: None)
    monkeypatch.setattr(credentials, "deployment_tracker_token", lambda project: None)
    monkeypatch.setattr(boards, "build_board", lambda *a, **kw: None)

    def unreadable(*args, **kwargs):
        raise RuntimeError("tracker unavailable")

    monkeypatch.setattr(registry, "build_tracker", unreadable)
    assert "not started" in refusal(project, "42")


@pytest.mark.parametrize("durable", [False, True])
def test_a_start_inside_the_slice_runs_after_the_card_is_read(monkeypatch, tmp_path, durable):
    from beeverforge import credentials, factory, paths
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.tracker import registry

    project = Project(name="api", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="local", repo="api"))
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))
    monkeypatch.setattr(credentials, "tracker_token_for", lambda project: None)
    monkeypatch.setattr(boards, "build_board", lambda *a, **kw: type(
        "Board", (), {"holds": lambda self, ref: True})())
    reads = []
    monkeypatch.setattr(registry, "build_tracker", lambda *a, **kw: type(
        "Tracker", (), {"get_ticket": lambda self, ref: reads.append(ref) or type(
            "Ticket", (), {"belongs_to": None})()})())
    monkeypatch.setattr(factory, "resolve_box_image", lambda *a, **kw: "image")
    monkeypatch.setattr(paths, "project_log_dir", lambda p: tmp_path)
    launched = []

    async def connected():
        return None, None

    async def durable_start(*args, **kwargs):
        launched.append("durable")
        return catalog.done("started")

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_start_durable", durable_start)
    monkeypatch.setattr("subprocess.Popen", lambda *a, **kw: launched.append("local"))
    out = asyncio.run(catalog._start(
        project="api", issue="42", by=Actor(id="ana", display="Ana", via="panel"),
        sandbox="worktree", durable=durable))
    assert out.ok and reads == ["42"]
    assert launched == (["durable"] if durable else ["local"])


def test_a_scoped_jira_board_checks_the_specific_key_once(monkeypatch):
    from beeverforge import credentials
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.board.jira import JiraProjectBoard
    from beeverforge.adapters.tracker import registry
    from beeverforge.runtime.start_scope import refusal

    project = Project(name="api", repo_path="/repo",
                      tracker=ProviderRef(kind="jira", repo="DAR",
                                          options={"scope_jql": 'labels = "api"'}))
    tracker = type("Tracker", (), {"project_key": "DAR", "scope_jql": 'labels = "api"'})()
    board = JiraProjectBoard(tracker)
    queries = []
    monkeypatch.setattr(board, "_search", lambda jql: queries.append(jql) or [])
    monkeypatch.setattr(credentials, "tracker_token_for", lambda project: None)
    monkeypatch.setattr(boards, "build_board", lambda *a, **kw: board)
    monkeypatch.setattr(registry, "build_tracker", lambda *a, **kw: pytest.fail(
        "a card outside the slice must not be fetched"))
    assert refusal(project, "DAR-2")
    assert len(queries) == 1
    assert 'labels = "api"' in queries[0] and 'key = "DAR-2"' in queries[0]


def test_an_unscoped_jira_start_makes_no_scope_search(monkeypatch):
    from beeverforge import credentials
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.board.jira import JiraProjectBoard
    from beeverforge.adapters.tracker import registry
    from beeverforge.runtime.start_scope import refusal

    project = Project(name="api", repo_path="/repo",
                      tracker=ProviderRef(kind="jira", repo="DAR"))
    tracker = type("Tracker", (), {
        "project_key": "DAR", "scope_jql": "",
        "get_ticket": lambda self, ref: type("Ticket", (), {"belongs_to": None})(),
    })()
    board = JiraProjectBoard(tracker)
    monkeypatch.setattr(board, "_search", lambda jql: pytest.fail("unscoped board searched"))
    monkeypatch.setattr(credentials, "tracker_token_for", lambda project: None)
    monkeypatch.setattr(boards, "build_board", lambda *a, **kw: board)
    monkeypatch.setattr(registry, "build_tracker", lambda *a, **kw: tracker)
    assert refusal(project, "DAR-2") == ""


def test_an_unreadable_start_is_explained_in_the_projects_language(monkeypatch):
    from beeverforge import credentials
    from beeverforge.adapters import board as boards
    from beeverforge.runtime.start_scope import refusal

    project = Project(name="api", repo_path="/repo", language="pt-BR",
                      tracker=ProviderRef(kind="local", repo="api"))
    monkeypatch.setattr(credentials, "tracker_token_for", lambda project: None)
    monkeypatch.setattr(boards, "build_board", lambda *a, **kw: type(
        "Board", (), {"holds": lambda self, ref: None})())
    assert "não foi iniciado" in refusal(project, "42")


def test_cli_run_checks_before_building_or_running_the_job(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from beeverforge import cli
    from beeverforge.runtime import start_scope

    project = Project(name="api", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="local", repo="api"))
    monkeypatch.setattr(cli, "_get_project", lambda name: project)
    monkeypatch.setattr(cli, "_with_its_code", lambda project, reason: project)
    monkeypatch.setattr(start_scope, "refusal", lambda project, ref: "outside the slice")
    monkeypatch.setattr(cli, "_drive_one", lambda *a, **kw: pytest.fail("job ran"))
    out = CliRunner().invoke(cli.app, ["run", "api", "42"])
    assert out.exit_code == 1
    assert "outside the slice" in out.output
