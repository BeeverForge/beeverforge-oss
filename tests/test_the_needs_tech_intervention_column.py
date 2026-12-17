"""The board's parked column is called Needs Tech Intervention; the old name keeps working.

Two things were called "Needs action": the product owner's list of what is stopped, and the
board's column for cards a person must intervene on. The list is Needs Business Review now and
the column is Needs Tech Intervention. The stage KEY `needs_action` did not change, so a board
that still says Needs Action reads the same stage, and nothing is migrated.

The one-off act `board_rename_column` renames the column on a board that already exists. It is
driven here on the real local board (a real `board.db`) and on the real Azure Boards adapter
against a fake at the one place it touches the network. The rule it must keep: every card stays in
its column.
"""

from __future__ import annotations

import asyncio
import copy

import pytest

from beeverforge.adapters.azure_devops import AzureDevOpsClient, AzureDevOpsError
from beeverforge.adapters.board.azure_devops import AzureBoardsBoard
from beeverforge.adapters.board.columns import CANONICAL_COLUMNS, key_for, name_for

NEW, OLD = "Needs Tech Intervention", "Needs Action"

_A_CARD = ("## Objective\n\nExport the monthly report\n\n## Acceptance criteria\n\n"
           "- the export is a CSV\n")


# ── the vocabulary ─────────────────────────────────────────────────────────────────────────────

def test_the_platforms_name_for_the_parked_column_is_needs_tech_intervention():
    assert CANONICAL_COLUMNS["needs_action"] == NEW
    assert name_for("needs_action") == NEW
    from beeverforge.adapters.board.azure_devops import DEFAULT_COLUMNS as AZURE
    from beeverforge.adapters.tracker.github_project import DEFAULT_COLUMNS as GITHUB
    from beeverforge.adapters.tracker.github_project import STATUS_MAP
    from beeverforge.contracts import JobState

    assert AZURE["needs_action"] == GITHUB["needs_action"] == NEW
    assert STATUS_MAP[JobState.ON_HOLD] == NEW


@pytest.mark.parametrize("spelled", [NEW, NEW.upper(), f"  {NEW} ", OLD, OLD.lower(), "needs action"])
def test_both_the_new_and_the_old_name_mean_the_stage_key_needs_action(spelled):
    assert key_for(spelled) == "needs_action"


def test_a_name_the_deployment_gave_to_another_stage_is_not_taken_from_it():
    """The old spelling is a fallback: a deployment that used the words for a column of its own
    keeps them, as every renamed key beats the platform's reading."""
    assert key_for(OLD, renamed={"in_review": OLD}) == "in_review"


def test_a_name_that_is_nobodys_is_still_unmapped():
    assert key_for("Needs Business Review") == ""


# ── a board that still says Needs Action keeps working ─────────────────────────────────────────

@pytest.fixture
def deployment(tmp_path, monkeypatch):
    """A registered local project with the board `project init` makes."""
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    yield project
    forget_board()


def _board(project):
    from beeverforge.adapters.board import build_board

    return build_board(project)


def _by():
    from beeverforge import actions

    return actions.Actor(id="rob", display="Rob", via="panel", admin=True)


def _act(act: str, **params):
    from beeverforge import actions

    return asyncio.run(actions.perform(act, by=_by(), **params))


def _the_board_before_the_rename(project) -> None:
    """What a deployment made before the rename has: the column row says Needs Action."""
    from beeverforge.adapters.board_db import connect

    with connect(None, write=True) as conn:
        conn.execute("UPDATE columns SET name = ? WHERE project = ? AND key = 'needs_action'",
                     (OLD, project.name))


def _cards_per_column(project) -> dict[str, int]:
    out: dict[str, int] = {}
    for column in (_board(project).columns() or {}).values():
        out[column] = out.get(column, 0) + 1
    return out


def _a_card_in(project, column: str) -> str:
    ref = _act("card_create", project=project.name, title="Export", body=_A_CARD).data["issue"]
    assert _board(project).set_column(issue=ref, issue_url="", name=column)
    return ref


def test_a_new_local_board_has_the_new_column(deployment):
    assert NEW in _board(deployment).column_names()
    assert OLD not in _board(deployment).column_names()


def test_a_local_board_that_still_says_needs_action_reads_it_as_the_same_stage(deployment):
    _the_board_before_the_rename(deployment)
    board = _board(deployment)

    assert board.stage_key(OLD) == "needs_action"
    assert board.stage_column("needs_action") == OLD, "the board's own word is answered back"


# ── the act ────────────────────────────────────────────────────────────────────────────────────

def test_the_act_is_declared_for_an_operator_to_run_once():
    from beeverforge import actions

    spec = actions.spec("board_rename_column")
    assert spec.required == ("project", "key", "name")
    # it writes the project's board, not the installation: an administrator's act like the rest
    assert not spec.installation
    assert spec.needs_admin


def test_the_act_renames_the_column_and_every_card_stays_in_its_column(deployment):
    _the_board_before_the_rename(deployment)
    parked = _a_card_in(deployment, OLD)
    queued = _a_card_in(deployment, "TO-DO")
    before = _cards_per_column(deployment)
    assert before[OLD] == 1 and before["TO-DO"] == 1

    out = _act("board_rename_column", project="acme", key="needs_action", name=NEW)

    assert out.ok, out
    assert OLD in out.message and NEW in out.message and "Rob" in out.message, out.message
    after = _cards_per_column(deployment)
    assert after == {(NEW if k == OLD else k): v for k, v in before.items()}
    assert _board(deployment).columns()[_ref(parked)] == NEW
    assert _board(deployment).columns()[_ref(queued)] == "TO-DO"
    assert _board(deployment).stage_key(NEW) == "needs_action"


def _ref(ref: str) -> str:
    from beeverforge.contracts.refs import canonical_ref

    return canonical_ref(ref)


def test_the_act_is_idempotent_and_says_it_is_already_named(deployment):
    _the_board_before_the_rename(deployment)
    _act("board_rename_column", project="acme", key="needs_action", name=NEW)
    before = _cards_per_column(deployment)

    again = _act("board_rename_column", project="acme", key="needs_action", name=NEW)

    assert again.ok and "already" in again.message, again
    assert again.data["changed"] is False
    assert _cards_per_column(deployment) == before


def test_the_act_refuses_a_name_another_column_already_has(deployment):
    before = _cards_per_column(deployment)
    names_before = _board(deployment).column_names()

    out = _act("board_rename_column", project="acme", key="needs_action", name="done")

    assert not out.ok and "already called 'Done'" in out.message, out
    assert _board(deployment).column_names() == names_before
    assert _cards_per_column(deployment) == before


def test_the_act_refuses_a_stage_that_is_not_one_and_an_empty_name(deployment):
    assert not _act("board_rename_column", project="acme", key="parking", name="X").ok
    assert not _act("board_rename_column", project="acme", key="needs_action", name="  ").ok


def test_the_act_refuses_a_board_it_cannot_rename_with_a_sentence(deployment, monkeypatch):
    from beeverforge.actions import catalog

    class _Jira:
        def columns(self):
            return {}

    real = catalog._board_pair

    def pair(project):
        proj, tracker, _board, bad = real(project)
        return proj, tracker, _Jira(), bad

    monkeypatch.setattr(catalog, "_board_pair", pair)

    out = _act("board_rename_column", project="acme", key="needs_action", name=NEW)

    assert not out.ok and "cannot rename its columns" in out.message and "_Jira" in out.message


# ── Azure Boards: the board column is renamed, the work item state is not ──────────────────────

PROJECT = {"id": "aaa", "name": "factory", "defaultTeam": {"name": "factory Team"}}
BOARDS = {"value": [{"id": "a7d8", "name": "Issues"}]}


def _columns(parked: str) -> list[dict]:
    return [
        {"id": "c1", "name": "To Do", "itemLimit": 0, "stateMappings": {"Issue": "To Do"},
         "columnType": "incoming"},
        {"id": "c2", "name": "Doing", "itemLimit": 0, "isSplit": False, "description": "",
         "stateMappings": {"Issue": "Doing"}, "columnType": "inProgress"},
        {"id": "c3", "name": parked, "itemLimit": 0, "isSplit": False,
         "description": "Stopped and waiting on a person",
         "stateMappings": {"Issue": "Needs Action"}, "columnType": "inProgress"},
        {"id": "c4", "name": "Done", "itemLimit": 0, "stateMappings": {"Issue": "Done"},
         "columnType": "outgoing"},
    ]


class _Azure:
    """One fake Azure DevOps that remembers the board's columns and every request."""

    def __init__(self, columns: list[dict], fail_put: str = "") -> None:
        self.columns, self.calls, self.fail_put = columns, [], fail_put

    def client(self, *, organization, project, token=None, options=None):
        fake = self

        class _Client:
            def call(self, method, path, *, body=None, params=None, project_scoped=True,
                     content_type="application/json", api_version=None):
                fake.calls.append((method.upper(), path, body))
                if path.startswith("projects/"):
                    return PROJECT
                if path == "work/boards":
                    return BOARDS
                if path.endswith("/columns"):
                    if method.upper() == "PUT":
                        if fake.fail_put:
                            raise AzureDevOpsError(fake.fail_put)
                        fake.columns = copy.deepcopy(body)
                        return {"value": fake.columns}
                    return {"value": copy.deepcopy(fake.columns)}
                if path == "wit/wiql":
                    return {"workItems": []}
                raise AssertionError(f"a route this fake does not know: {method} {path}")

            values = AzureDevOpsClient.values

        return _Client()


@pytest.fixture
def azure(monkeypatch):
    def make(columns, **kw):
        fake = _Azure(columns, **kw)
        monkeypatch.setattr("beeverforge.adapters.board.azure_devops.AzureDevOpsClient",
                            fake.client)
        return fake
    return make


def _azure_board() -> AzureBoardsBoard:
    return AzureBoardsBoard(organization="acme-ai", project="factory")


def test_azure_renames_the_board_column_and_leaves_the_state_it_maps_alone(azure):
    fake = azure(_columns(OLD))
    before = copy.deepcopy(fake.columns)

    assert _azure_board().rename_column(key="needs_action", name=NEW) == OLD

    [(method, path, body)] = [c for c in fake.calls if c[0] == "PUT"]
    assert path == "work/boards/Issues/columns"
    assert [c["name"] for c in body] == ["To Do", "Doing", NEW, "Done"]
    # nothing but the one name changed: ids, limits, descriptions and every state mapping
    for was, now in zip(before, body, strict=True):
        assert {k: v for k, v in now.items() if k != "name"} == \
               {k: v for k, v in was.items() if k != "name"}
    assert body[2]["stateMappings"] == {"Issue": "Needs Action"}
    assert not [c for c in fake.calls if c[1].startswith("wit/")], "no work item was touched"


def test_azure_says_it_is_already_named_and_sends_nothing(azure):
    fake = azure(_columns(NEW))

    assert _azure_board().rename_column(key="needs_action", name=NEW) is None
    assert not [c for c in fake.calls if c[0] == "PUT"]


def test_azure_refuses_a_name_another_column_has(azure):
    from beeverforge.adapters.board.columns import ColumnRenameRefused

    fake = azure(_columns(OLD))

    with pytest.raises(ColumnRenameRefused, match="already called 'Doing'"):
        _azure_board().rename_column(key="needs_action", name="doing")
    assert not [c for c in fake.calls if c[0] == "PUT"]


def test_azure_that_rejects_the_write_says_so_and_changes_nothing(azure):
    from beeverforge.adapters.board.columns import ColumnRenameRefused

    fake = azure(_columns(OLD), fail_put="PUT work/boards/Issues/columns → 403 Forbidden")

    with pytest.raises(ColumnRenameRefused, match="403 Forbidden.*nothing was renamed"):
        _azure_board().rename_column(key="needs_action", name=NEW)
    assert [c["name"] for c in fake.columns][2] == OLD


def test_azure_finds_a_board_that_still_says_needs_action_by_its_old_name(azure):
    """A board not yet renamed: the platform asks for its new default name and the column is
    still found, so queueing and parking work between the upgrade and the one-off act."""
    fake = azure(_columns(OLD))
    board = _azure_board()

    assert board.stage_key(OLD) == "needs_action"
    assert board.stage_column("needs_action") == NEW
    assert board.items_in_status(NEW) == []
    [wiql] = [c for c in fake.calls if c[1] == "wit/wiql"]
    assert f"'{OLD}'" in wiql[2]["query"], "the query names the column the board really has"


# ── GitHub Projects: an option still called Needs Action is the park's ─────────────────────────

def test_a_github_board_whose_option_still_says_needs_action_receives_the_park(monkeypatch):
    from tests.a_pull_request_awaiting_review_on_each_row import github_person_gated_move

    options = [{"name": "Backlog", "id": "OPT_BACKLOG"}, {"name": "TO-DO", "id": "OPT_TODO"},
               {"name": "In progress", "id": "OPT_PROG"}, {"name": "In review", "id": "OPT_REV"},
               {"name": OLD, "id": "OPT_ACTION"}, {"name": "Done", "id": "OPT_DONE"}]

    moved, sent, _board = github_person_gated_move(monkeypatch, options)

    assert moved and sent == ["OPT_ACTION"], (moved, sent)
