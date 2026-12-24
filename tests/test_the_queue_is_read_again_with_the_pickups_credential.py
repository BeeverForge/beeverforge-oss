"""The queue read before a card starts holds the credential the pickup holds (#1466).

A worker whose only credential is `BEEVERFORGE_BOT_TOKEN` has no `gh` login. The poll read the queue
with the token and saw the card; the read before the start built the board with none, failed, and
refused every card. Its log line kept the first 200 characters of a message that opens with the
whole GraphQL query, so the reason was in none of them.

The board is the real GitHub one; what it would ask `gh` is answered here.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from beeverforge.adapters.tracker.github import GitHubIssuesTracker
from beeverforge.adapters.tracker.github_project import GitHubProjectBoard
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.runtime import authorised, card_state
from beeverforge.runtime.temporal import activities as act

pytestmark = pytest.mark.the_door      # the card's second read is the real one

_BOT = "bot-token"
_CAUSE = "To get started with GitHub CLI, please run: gh auth login"


@pytest.fixture
def worker(tmp_path, monkeypatch):
    """A project of a worker told `BEEVERFORGE_BOT_TOKEN` and nothing else."""
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_BOT_TOKEN", _BOT)

    def read(board, answer):
        if board.token != _BOT:
            query = "query($login:String!) { " + "node { id title url } " * 40 + "}"
            raise RuntimeError(f"gh api graphql -f query={query} failed: {_CAUSE}\n")
        return answer

    monkeypatch.setattr(GitHubIssuesTracker, "get_ticket",
                        lambda self, ref: read(self, SimpleNamespace(state="open")))
    monkeypatch.setattr(GitHubProjectBoard, "items_in_status",
                        lambda self, status: read(self, ["2"]))
    monkeypatch.setattr(GitHubProjectBoard, "columns", lambda self: read(self, {"2": "TO-DO"}))
    return Project(name="demo", repo_path=str(tmp_path), language="en", tracker=ProviderRef(
        kind="github", repo="o/demo", options={"board_owner": "o", "board_number": "1"}))


def test_a_queued_card_starts_with_the_bot_token_alone(worker):
    assert authorised.still_queued(worker, "2") == ""


def test_a_card_taken_out_of_the_queue_is_still_heard(worker):
    assert "taken out" in authorised.still_queued(worker, "3")


def test_where_a_card_sits_and_what_a_column_is_called_hold_it_too(worker):
    column, _stage = card_state._where(worker, "2", None)  # noqa: SLF001
    assert column == "TO-DO"
    assert act._pickup_column(worker) == "TO-DO"  # noqa: SLF001


def test_a_card_the_tracker_does_not_answer_for_is_not_started(worker, monkeypatch, caplog):
    def down(self, ref):
        raise RuntimeError("the tracker is not answering")

    monkeypatch.setattr(GitHubIssuesTracker, "get_ticket", down)
    with caplog.at_level(logging.WARNING, logger="beeverforge.runtime.authorised"):
        assert authorised.still_queued(worker, "2") \
            == "the card could not be read again before it started"
    assert "the tracker is not answering" in caplog.text
    assert "could not be read" in authorised.not_open(worker, "2")


def test_a_read_that_failed_names_its_cause_and_not_the_query_it_opened_with(
        worker, monkeypatch, caplog):
    monkeypatch.delenv("BEEVERFORGE_BOT_TOKEN")
    with caplog.at_level(logging.WARNING, logger="beeverforge.runtime.authorised"):
        assert authorised.still_queued(worker, "2") \
            == "the queue could not be read again before it started"
    [line] = [r.getMessage() for r in caplog.records if "UNREAD" in r.getMessage()]
    assert _CAUSE in line and "\n" not in line
    assert "query($login" not in line
