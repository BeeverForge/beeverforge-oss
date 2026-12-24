# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.contracts import JobState, Manifest
from tests.test_a_card_is_named_in_the_forge_only_where_the_forge_owns_it import (
    _declaring,
    _make_repo,
)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _make_repo(tmp_path)


def _run(repo: Path, tmp_path: Path, tracker_row, forge_row, ticket, forge):
    from tests.test_walking_skeleton import FakeTracker, _runner

    tracker = _declaring(FakeTracker(ticket), tracker_row)
    forge.item_space = forge_row.item_space
    forge.closing_keyword = forge_row.closing_keyword
    runner = _runner(repo, tracker, Manifest(validate={"test": "true", "security": "true"}),
                     tmp_path, forge=forge)
    runner.project = type("_Project", (), {"name": "shop"})()
    result = runner.run(ticket.id)
    assert result.state is JobState.PR_OPEN, result
    return forge
