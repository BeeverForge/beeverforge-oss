"""#728 — a GitHub board's metadata is one cheap query, read once per process, and a spent GraphQL
budget is held until its reset.

`gh project field-list` costs about 101 GraphQL points a call, and every activity built a new board
that fetched it again. The metadata (project id, Status field, its options) now comes from one
hand-written query, is cached per process by owner and project number, and the first
`graphql_rate_limit` answer holds every call of the board until the reset it names.

Every `gh` call here is a stub on `subprocess.run`; the clock is injected, nothing waits.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from beeverforge.adapters.rate_limit import RateLimited
from beeverforge.adapters.tracker import github_project as gp

NOW = 1_800_000_000.0


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> float:
        return self.now


class Gh:
    """A `gh` that answers the metadata query, records every call and can run out of budget."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.options = ["Backlog", "TO-DO", "Done"]
        self.limited_until: float | None = None

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        if self.limited_until is not None:
            reset = _iso(self.limited_until)
            return subprocess.CompletedProcess(
                argv, 1,
                stdout=json.dumps({"errors": [{"type": "RATE_LIMIT", "code": "graphql_rate_limit",
                                               "message": "API rate limit already exceeded",
                                               "resetAt": reset}]}),
                stderr="GraphQL: API rate limit already exceeded for installation 1")
        joined = " ".join(argv)
        if "rateLimit" in joined and "projectV2" not in joined:
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"data": {"rateLimit": {
                "cost": 1, "limit": 5000, "remaining": 4000,
                "resetAt": _iso(NOW + 1800)}}}), stderr="")
        data = {"rateLimit": {"cost": 1, "remaining": 4999, "resetAt": _iso(NOW + 3600)},
                "organization": {"projectV2": {"id": "PVT_1", "field": {
                    "id": "F1", "options": [{"id": f"o{i}", "name": n}
                                            for i, n in enumerate(self.options)]}}}}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"data": data}), stderr="")

    def metadata_calls(self) -> list[list[str]]:
        return [c for c in self.calls if "projectV2(number" in " ".join(c)]


def _iso(epoch: float) -> str:
    from datetime import UTC, datetime

    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def gh(monkeypatch) -> Gh:
    fake = Gh()
    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(gp, "_clock", Clock())
    return fake


def _board(owner: str = "acme", number: str = "6") -> gp.GitHubProjectBoard:
    return gp.GitHubProjectBoard(owner=owner, number=number, token="t")


def test_the_metadata_is_one_hand_written_query_that_costs_a_point_or_less(gh):
    board = _board()

    assert board.column_names() == ["Backlog", "TO-DO", "Done"]

    assert len(gh.calls) == 1, "one query answers the project id, the field and its options"
    argv = gh.calls[0]
    assert argv[:3] == ["gh", "api", "graphql"], "no `gh project …` subcommand: those cost ~101"
    query = next(a for a in argv if a.startswith("query="))
    # the shape: ONE project node, ONE field looked up by name, its options — and nothing paged
    assert "projectV2(number: 6)" in query
    assert 'field(name: "Status")' in query
    assert "ProjectV2SingleSelectField" in query
    assert "options" in query
    assert "rateLimit" in query and "cost" in query and "remaining" in query
    for dear in ("fields(", "items(", "first:", "last:", "views", "workflows"):
        assert dear not in query, f"{dear!r} multiplies the node count, and so the cost"


def test_n_boards_in_n_activities_fetch_the_metadata_once(gh):
    for _ in range(8):  # each activity builds a new tracker and a new board
        assert _board().column_names() == ["Backlog", "TO-DO", "Done"]

    assert len(gh.metadata_calls()) == 1


def test_the_cache_is_keyed_by_owner_and_project_number(gh):
    _board("acme", "6").column_names()
    _board("acme", "7").column_names()
    _board("other", "6").column_names()

    assert len(gh.metadata_calls()) == 3


def test_a_column_rename_is_picked_up_after_the_ttl(gh):
    clock = gp._clock
    assert _board().column_names() == ["Backlog", "TO-DO", "Done"]

    gh.options = ["Backlog", "Ready", "Done"]
    clock.now += gp.META_TTL - 1
    assert _board().column_names() == ["Backlog", "TO-DO", "Done"], "still inside the TTL"

    clock.now += 2
    assert _board().column_names() == ["Backlog", "Ready", "Done"]
    assert len(gh.metadata_calls()) == 2


def test_a_failed_read_is_not_cached(gh, monkeypatch):
    real = gh.__call__
    gh.limited_until = None
    monkeypatch.setattr(subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "boom"))
    with pytest.raises(RuntimeError):
        _board()._ensure_meta()

    monkeypatch.setattr(subprocess, "run", real)
    assert _board().column_names() == ["Backlog", "TO-DO", "Done"]


def test_a_graphql_rate_limit_holds_every_call_until_the_reset_and_says_so(gh):
    clock = gp._clock
    reset = NOW + 1200
    gh.limited_until = reset

    with pytest.raises(RateLimited) as first:
        _board()._ensure_meta()
    assert first.value.reset_at == reset
    assert "GraphQL" in str(first.value) and "held" in str(first.value)

    spent = len(gh.calls)
    gh.limited_until = None  # GitHub would answer now; the guard must not even ask
    board = _board("acme", "9")
    with pytest.raises(RateLimited) as held:  # a read of another board…
        board._ensure_meta()
    with pytest.raises(RateLimited):  # …and a write
        board.set_column(issue="1", issue_url="https://github.com/acme/web/issues/1", name="Done")
    assert len(gh.calls) == spent, "a held guard spends no call"
    assert held.value.reset_at == reset
    said = str(held.value)
    assert "GraphQL" in said and _iso(reset) in said and "held" in said

    clock.now = reset + 1
    assert _board("acme", "9").column_names() == ["Backlog", "TO-DO", "Done"]


def test_the_budget_reads_the_graphql_rate_limit_not_only_rest(gh, monkeypatch):
    real_json = gp._gh_json

    def rest_says_plenty(args, token=None):
        if args[:2] == ["api", "rate_limit"]:
            return {"resources": {"core": {"remaining": 4900, "limit": 5000, "reset": 1},
                                  "graphql": {"remaining": 1947, "limit": 5000, "reset": 2}}}
        return real_json(args, token)

    monkeypatch.setattr(gp, "_gh_json", rest_says_plenty)

    got = gp.github_rate("t")

    assert got.resource == "graphql" and got.remaining == 1947


def test_a_spent_graphql_budget_reads_as_zero_remaining_with_its_reset(gh, monkeypatch):
    """REST still says plenty while GraphQL answers `graphql_rate_limit`: the budget is the lower."""
    real_json = gp._gh_json

    def rest_says_plenty(args, token=None):
        if args[:2] == ["api", "rate_limit"]:
            return {"resources": {"core": {"remaining": 3053, "limit": 5000, "reset": 5},
                                  "graphql": {"remaining": 3053, "limit": 5000, "reset": 5}}}
        return real_json(args, token)

    monkeypatch.setattr(gp, "_gh_json", rest_says_plenty)
    gh.limited_until = NOW + 900

    got = gp.github_rate("t")

    assert got.remaining == 0 and got.low
    assert got.reset_epoch == int(NOW + 900)
