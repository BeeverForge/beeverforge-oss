"""#229: the board view carried column names only, so a screen read each column's stage from its name.

A deployment calls its columns what it likes. The default panel matched its column notes by name, so
a park mapped `needs_action: "Needs Review"` was drawn as the review wait. A panel built on the
public API had nothing better: on a Jira project mapping `backlog` to "To Do" it called that column
the queue, and the platform's `Backlog`/`TO-DO` it offered for a new card were both refused by
`card_create`, because the board has no column by either name (BeeverForge/beeverforge-panel#34).

WHAT IS PROVEN HERE:

  · the view answers `column_keys`, one per column and in their order, read through the board's own
    row — on the local board, on the real Jira row over a fake at `urlopen`, and on the real Azure
    row with its stock column names;
  · `pickup_column` is the column the poller reads, and `backlog_column` is a column the board has,
    or `None`;
  · what the view publishes is what the write takes: `card_move`'s own gate accepts exactly those two
    columns;
  · a board that could not be read answers `None` for all three, never an empty or a guessed one;
  · the product role's board file says the same;
  · the default panel draws a column by its key, and by its name only for a view without keys.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from tests.test_a_refusal_is_not_an_answer import ARRIVAL, CODE, run
from tests.test_the_queues_readers_read_columns_by_key import (
    DOING,
    DONE,
    OPENED,
    PENDING,
    READY,
    TODO,
    WAITING,
    jira,  # noqa: F401 — a fixture
    site,  # noqa: F401 — a fixture
)

KEYS = ["backlog", "todo", "in_progress", "in_review", "needs_review", "needs_action", "done"]
NOTHING = {"column_keys": None, "pickup_column": None, "backlog_column": None}


def _register(**options):
    """A local project whose board `project init` has created, columns renamed by `options`."""
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=".",
                         tracker=ProviderRef(kind="local", repo="acme", options=options)))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    return project


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    return _register


@pytest.fixture
def on_jira(jira, monkeypatch):  # noqa: F811 — the imported fixture
    """The renamed Jira project, in the registry the route reads."""
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("JIRA_API_TOKEN", "t")

    def _open(status_map: dict | None = None, **more):
        project, _module, _tracker, board = jira(status_map, **more)
        ProjectRegistry().add(project)
        return project, board
    return _open


def _view(project: str = "acme") -> dict:
    from beeverforge.api.app import board_view

    return board_view(project)


def _staged(view: dict) -> dict:
    return dict(zip(view["columns"], view["column_keys"], strict=True))


def _a_person_may_move_to(project, board, names) -> list[str]:
    """The columns `card_move` and `card_create` accept, asked of their own gate."""
    from beeverforge.actions.catalog import _operators_column

    return [name for name in names if _operators_column(project, board, name)[1] is None]


# ── the view ────────────────────────────────────────────────────────────────────────────────────

def test_the_boards_columns_arrive_with_their_stage_keys(local):
    local()

    view = _view()

    assert view["column_keys"] == KEYS
    assert (view["pickup_column"], view["backlog_column"]) == ("TO-DO", "Backlog")


def test_a_park_called_needs_review_is_answered_as_the_park(local):
    """#229's own case: the name belongs to the optional review wait, the column to the park."""
    local(columns=json.dumps({"needs_action": "Needs Review"}))

    view = _view()

    assert _staged(view)["Needs Review"] == "needs_action", view
    assert "needs_review" not in view["column_keys"], view


def test_a_renamed_jira_board_says_which_status_is_which(on_jira):
    project, board = on_jira()

    view = _view()

    assert _staged(view) == {OPENED: "", PENDING: "backlog", TODO: "todo", READY: "",
                             DOING: "in_progress", WAITING: "needs_action", DONE: "done"}
    assert (view["pickup_column"], view["backlog_column"]) == (TODO, PENDING)
    assert _a_person_may_move_to(project, board, view["columns"]) == [PENDING, TODO]


def test_the_queue_named_with_pickup_status_is_the_queue_the_view_names(on_jira):
    project, board = on_jira(pickup_status=READY)

    view = _view()

    assert view["pickup_column"] == READY and _staged(view)[READY] == "todo", view
    assert _a_person_may_move_to(project, board, view["columns"]) == [PENDING, READY]


def test_a_queue_the_board_does_not_have_is_named_and_is_in_no_column(on_jira):
    """The poller reads `TO-DO` on a project that mapped no `todo`, and the site has no such status.
    Answering one of the board's columns instead would show a queue nothing is taken from."""
    on_jira({"backlog": PENDING})

    view = _view()

    assert view["pickup_column"] == "TO-DO" and "TO-DO" not in view["columns"], view
    assert "todo" not in view["column_keys"], view


@pytest.mark.parametrize("more", [{}, {"pickup_status": READY}], ids=["mapped", "pickup_status"])
def test_the_pickup_column_is_the_one_the_poller_reads(on_jira, more):
    from beeverforge.runtime.temporal import activities

    on_jira(**more)

    [scanned] = asyncio.run(activities.scan_projects())

    assert _view()["pickup_column"] == scanned["pickup_status"]


def test_a_stock_azure_board_names_its_own_queue_and_no_backlog(local, monkeypatch):
    """Azure's Basic process: three columns, none of them a backlog, the queue spelled `To Do`."""
    from beeverforge.adapters.board.azure_devops import AzureBoardsBoard

    project = local()
    board = AzureBoardsBoard(organization="acme", project="demo")
    monkeypatch.setattr(board, "column_names", lambda: ["To Do", "Doing", "Done"])
    monkeypatch.setattr(board, "columns", lambda: {})
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda *a, **kw: board)

    view = _view()

    assert view["column_keys"] == ["todo", "in_progress", "done"]
    assert (view["pickup_column"], view["backlog_column"]) == ("To Do", None)
    assert _a_person_may_move_to(project, board, view["columns"]) == ["To Do"]


class _Board:
    """A row with no stage map and no pickup column of its own to speak of."""

    def __init__(self, names):
        self.names = names

    def column_names(self):
        return self.names

    def columns(self):
        return None if self.names is None else {}


def test_a_board_that_cannot_be_read_answers_nothing_about_its_columns(local, monkeypatch):
    local(pickup_status="Ready")
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda *a, **kw: _Board(None))

    view = _view()

    assert view["columns"] is None
    assert {key: view[key] for key in NOTHING} == NOTHING


def test_a_project_with_no_board_answers_nothing_about_columns(local, monkeypatch):
    local()
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda *a, **kw: None)

    view = _view()

    assert view["board"] is False
    assert {key: view[key] for key in NOTHING} == NOTHING


def test_a_row_that_cannot_name_its_queue_leaves_it_unnamed(local, monkeypatch):
    local()
    monkeypatch.setattr("beeverforge.adapters.board.build_board",
                        lambda *a, **kw: _Board(["Backlog", "Elsewhere"]))

    view = _view()

    assert view["column_keys"] == ["backlog", ""]
    assert (view["pickup_column"], view["backlog_column"]) == (None, "Backlog")


def test_a_declared_queue_is_named_whatever_the_row_says(local, monkeypatch):
    """The poller reads `pickup_status` before it asks the row anything."""
    local(pickup_status="Ready")
    row = _Board(["Ready", "TO-DO"])
    row.pickup_column = lambda: "TO-DO"
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda *a, **kw: row)

    assert _view()["pickup_column"] == "Ready"


# ── the product role ────────────────────────────────────────────────────────────────────────────

def test_the_roles_board_file_says_each_columns_stage_the_queue_and_the_backlog(local):
    from beeverforge.product import model as read_model

    project = local(columns=json.dumps({"todo": "Ready", "needs_action": "Blocked"}))
    board = read_model._board_of(project, SimpleNamespace(gaps=[]))
    model = SimpleNamespace(key="acme", members=["acme"], history={"acme": {"board": board}})

    said = read_model._render_board(model, names=None)

    assert "- stages: Backlog = backlog · Ready = todo · " in said, said
    assert " · Blocked = needs_action · Done = done" in said, said
    assert "- pickup column: Ready" in said and "- backlog column: Backlog" in said, said


# ── the default panel ───────────────────────────────────────────────────────────────────────────

_BCOL = CODE[CODE.index("const _BCOL = ["):CODE.index("];", CODE.index("const _BCOL = [")) + 2]


def _meta(name: str, view: dict | None) -> dict:
    return run(f"return _bmeta({json.dumps(name)},{json.dumps(view)})", "_bmeta", stubs=_BCOL)


def test_the_panel_draws_a_column_by_its_key():
    view = {"columns": ["Needs Review", "Pronto"], "column_keys": ["needs_action", "todo"]}

    park, queue = _meta("Needs Review", view), _meta("Pronto", view)

    assert (park["tone"], park["name"]) == ("err", "Needs Tech Intervention"), park
    assert queue["pickup"] is True, queue


def test_the_panel_gives_no_note_to_a_column_mapped_to_no_stage():
    """The factory reads it as no stage, so a name that spells one of the platform's says nothing."""
    assert _meta("Done", {"columns": ["Done"], "column_keys": [""]}) == {"tone": "", "note": ""}


def test_the_panel_reads_names_only_from_a_view_with_no_keys():
    assert _meta("Done", {"columns": ["Done"], "column_keys": None})["tone"] == "ok"
    assert _meta("Done", {"columns": ["Done"]})["tone"] == "ok"


def test_the_painted_board_marks_the_renamed_queue():
    view = {"board": True, "columns": ["Pronto", "TO-DO"], "column_keys": ["todo", ""],
            "cards": []}

    painted = run(
        "nodes['#boardview']=node();paintBoard();return nodes['#boardview'].innerHTML",
        "paintBoard", "_bcard", "_bmeta", *ARRIVAL,
        stubs=_BCOL + f"let _bd={{project:'acme',data:{json.dumps(view)}}},_movedNote=false;"
                      "function _bplace(){}function _breplace(){}function _bwire(){}")

    assert 'class="col pickup" data-col="Pronto"' in painted, painted
    assert 'class="col" data-col="TO-DO"' in painted, painted


@pytest.mark.parametrize("to, queued", [("Pronto", True), ("TO-DO", False)])
def test_a_card_moved_to_the_queue_is_said_to_be_queued_by_the_columns_key(to, queued):
    view = {"columns": ["Backlog", "Pronto", "TO-DO"], "column_keys": ["backlog", "todo", ""],
            "cards": [{"ref": "7", "column": "Backlog"}]}

    got = run(
        f"await boardMove('7',{json.dumps(to)});return toasts.map(t=>t[0])",
        "boardMove", "_bmeta",
        stubs=_BCOL + f"let _bd={{project:'acme',data:{json.dumps(view)}}};"
                      "async function act(){return{ok:true}}async function refreshBoard(){}")

    assert got == (["7 is queued"] if queued else []), got
