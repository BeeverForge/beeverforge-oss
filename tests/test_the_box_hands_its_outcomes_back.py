# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

import pytest

from beeverforge.contracts import JobState
from beeverforge.contracts.run import HandedBack, RunResult


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    """A registered local project, the board `project init` makes, and the SQLite store a
    deployment runs — the card's record lives in it."""
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo="acme", options={}),
                         product=ProductConfig(docs_repo="acme/acme-docs",
                                               admins=["ana-asked-77"])))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    yield project
    forget_board()


def _tracker(project):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(project)


def _column(project, ref: str) -> str:
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board.base import stage_key
    from beeverforge.contracts.refs import canonical_ref

    board = build_board(project)
    return stage_key(board, (board.columns() or {}).get(canonical_ref(ref), ""))


def _a_card_the_box_is_working(project) -> str:
    """A card queued, picked up, and at the box's last progress mark — written by the box on the
    real row, as it still writes it."""
    from beeverforge.adapters.board import build_board

    tracker = _tracker(project)
    ref = tracker.create_ticket(title="Export the report", body="## Objective\n\nExport it\n")
    build_board(project).set_column(issue=ref, issue_url="", name="TO-DO")
    tracker.set_state(ref, JobState.IMPLEMENTING)
    assert _column(project, ref) == "in_progress"
    return ref.lstrip("#")


def _handed(*back: HandedBack, state: JobState | None = None) -> RunResult:
    return RunResult(ticket_id="#1", state=state or back[-1].state, handed_back=list(back))
