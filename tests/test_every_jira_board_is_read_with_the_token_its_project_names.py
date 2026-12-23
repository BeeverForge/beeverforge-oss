"""Every read of a Jira board outside the doctor uses the token its project names (#843).

THE GAP. #737 made the doctor's probes pass the token `tracker.options.token_env` names. Two places
in the action catalogue still built the board with a `token_provider` alone, which the Jira row
never takes: the board's columns, and the trial of a new mapping. And seven readers pass nothing at
all (a card's state, its ending, the start of a waiting card, ...): for them the Jira row itself
read `JIRA_API_TOKEN` and never the variable the project names. Each of those reads was anonymous.

WHAT IS NOW TRUE. The two places pass the named token, and a Jira row handed no token resolves the
one its project names, as the Azure row's client already did.

DRIVEN through the real rows, with a fake Jira site at `urllib.request.urlopen` that answers only
the named token.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from beeverforge import actions
from beeverforge.adapters.board import factory as board_factory
from beeverforge.adapters.credential_store.file import DIR_VAR
from beeverforge.adapters.credential_store.registry import STORE_VAR
from beeverforge.adapters.tracker.registry import build_tracker
from beeverforge.contracts.project import Project
from beeverforge.registry import ProjectRegistry
from tests import a_jira_site_for_one_token as site
from tests.a_jira_site_for_one_token import TOKEN, ado_project, github_project, jira_project

ADMIN = actions.Actor(id="rob", via="panel", admin=True)


def _jira_site(req, timeout=0):
    """The shared site, which here also answers the board's search, for the named token alone."""
    if "/search/jql?" in req.full_url:
        probe = type(req)(f"{site.SITE}/rest/api/3/project/{site.KEY}/statuses",
                          headers=dict(req.headers))
        site.jira_site(probe)                  # refuses an anonymous call, as Jira does
        return site.Answer({"isLast": True, "issues": [
            {"key": "ACME-1", "fields": {"status": {"name": "To Do"}}}]})
    return site.jira_site(req, timeout)


@pytest.fixture(autouse=True)
def _environment(monkeypatch, tmp_path):
    for name in ("JIRA_API_TOKEN", "BEEVERFORGE_BOT_TOKEN", "BEEVERFORGE_TRACKER_TOKEN",
                 STORE_VAR, DIR_VAR):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("ACME_JIRA_TOKEN", TOKEN)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setattr("urllib.request.urlopen", _jira_site)


@pytest.fixture
def built(monkeypatch) -> list[dict]:
    """The credentials each board the catalogue builds is handed, in order."""
    seen: list[dict] = []
    real = board_factory.build_board

    def build_board(project, **kw):
        seen.append(kw)
        return real(project, **kw)

    monkeypatch.setattr(board_factory, "build_board", build_board)
    return seen


def _do(action: str, **params):
    return asyncio.run(actions.perform(action, by=ADMIN, project=params.pop("name"), **params))


def test_a_jira_projects_columns_are_read_with_the_token_it_names(built, tmp_path):
    ProjectRegistry().add(jira_project(tmp_path))

    out = _do("project_board_columns", name="acme")

    assert out.ok, out
    assert out.data["columns"] == ["To Do", "Done"]
    assert [kw.get("token") for kw in built] == [TOKEN]


def test_a_new_mapping_is_tried_on_a_board_built_with_the_token_the_project_names(built, tmp_path):
    """Two boards: the one whose columns are read, and the one built as it would be."""
    ProjectRegistry().add(jira_project(tmp_path))

    out = _do("project_set_board_columns", name="acme", columns={"done": "Done"})

    assert out.ok, out
    assert out.data["mapping"]["done"] == "Done"
    assert [kw.get("token") for kw in built] == [TOKEN, TOKEN]


class _Columns:
    """A board of another vendor, so nothing reaches one. It reads the option the set writes."""

    stage_option = "columns"

    def __init__(self, project: Project) -> None:
        self.named = json.loads(project.tracker.options.get("columns") or "{}")

    def column_names(self) -> list[str]:
        return ["Ready", "Shipped"]

    def pickup_column(self) -> str:
        return self.stage_column("todo")

    def stage_column(self, key: str) -> str:
        return self.named.get(key, "")

    def stage_key(self, column: str) -> str:
        return next((k for k, c in self.named.items() if c == column), "")


@pytest.mark.parametrize(("project_of", "variable"), [
    (github_project, "BEEVERFORGE_TRACKER_TOKEN"),
    (ado_project, "FX_ADO_TOKEN"),
], ids=["github", "azure_devops"])
def test_another_vendors_board_gets_the_token_its_provider_resolves(monkeypatch, tmp_path,
                                                                    project_of, variable):
    """The token is the one the provider answers first, and the provider is still handed over: a
    deployment with no static token goes on minting through it."""
    seen: list[dict] = []

    def build_board(project, **kw):
        seen.append(kw)
        return _Columns(project)

    monkeypatch.setattr(board_factory, "build_board", build_board)
    monkeypatch.setenv(variable, "another-vendors-token")
    project = project_of(tmp_path)
    ProjectRegistry().add(project)

    out = _do("project_set_board_columns", name=project.name, columns={"todo": "Ready"})

    assert out.ok, out
    assert [(kw.get("token"), kw["token_provider"]()) for kw in seen] == [
        ("another-vendors-token", "another-vendors-token")] * 2


# ── the readers that pass no token ──────────────────────────────────────────────────────────────


def test_a_jira_board_handed_no_token_reads_with_the_one_its_project_names(tmp_path):
    board = board_factory.build_board(jira_project(tmp_path))

    assert board.column_names() == ["To Do", "Done"]


def test_a_cards_state_finds_its_column_on_a_jira_board_with_a_named_token(tmp_path):
    """One of the seven, as it is called: the column was `""`, "cannot be said", without it."""
    from beeverforge.runtime import card_state

    assert card_state._where(jira_project(tmp_path), "ACME-1", None) == ("To Do", "todo")


def test_a_named_variable_that_is_empty_still_falls_to_the_vendors_own(monkeypatch, tmp_path,
                                                                       caplog):
    """The resolution is `tracker_token_for`'s, so its next step is kept, and it is said: the
    operator named a variable, and another one is what reaches Jira."""
    monkeypatch.setenv("ACME_JIRA_TOKEN", "")
    monkeypatch.setenv("JIRA_API_TOKEN", TOKEN)

    assert board_factory.build_board(jira_project(tmp_path)).column_names() == ["To Do", "Done"]
    assert ("acme names ACME_JIRA_TOKEN as its tracker credential and it is empty — "
            "`JIRA_API_TOKEN`, the vendor's own variable, is asked instead") in caplog.text


def test_a_token_the_caller_passes_is_the_one_used(monkeypatch, tmp_path):
    monkeypatch.setenv("ACME_JIRA_TOKEN", "a-token-jira-refuses")

    tracker = build_tracker(jira_project(tmp_path), token=TOKEN)

    assert tracker._call("GET", "myself") == {"emailAddress": site.EMAIL}
