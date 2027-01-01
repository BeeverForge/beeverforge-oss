"""#1472: what one operator and one running card spend of GitHub's hourly GraphQL budget.

A stand-in for `gh` prices every call by GitHub's formula (the requests its connections may need,
over 100, at least 1) and the hour is driven on a moved clock. The points are COMPUTED from the
queries' shape, not measured on GitHub."""

from __future__ import annotations

import json
import subprocess

import pytest

from beeverforge.adapters.board.base import shown_columns
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.tracker import github_project as gp
from beeverforge.adapters.tracker.github import GitHubIssuesTracker
from beeverforge.contracts import JobState

CARDS, OPEN_ISSUES = 300, 100
#: The most the simulated hour may spend, of GitHub's 5,000.
HOUR_MAX = 300


class Clock:
    now = 1_000.0

    def __call__(self) -> float:
        return self.now


class Gh:
    """`subprocess.run(["gh", ...])`, answered from memory and counted."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, list[str]]] = []  # (points, argv)
        self.status = "In progress"
        self.remaining = 4000
        self.during_board_read = None

    @property
    def points(self) -> int:
        return sum(points for points, _ in self.calls)

    def board_reads(self) -> int:
        return sum(1 for _, a in self.calls if any("items(first:100" in x for x in a))

    def __call__(self, argv, **kwargs):
        args = argv[1:]
        points, out = self._answer(args)
        self.calls.append((points, args))
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")

    def _answer(self, args):
        said = " ".join(args)
        if args[:2] == ["api", "rate_limit"]:
            pool = {"remaining": 4900, "limit": 5000, "reset": 9_999_999_999}
            return 0, json.dumps({"resources": {"core": pool, "graphql": pool}})
        if args[:2] == ["api", "graphql"]:
            return 1, json.dumps({"data": self._graphql(args, said)})
        if args[:2] == ["issue", "list"]:
            # labels and assignees are one connection per issue: 1 + 100 + 100 requests a page
            rows = [{"number": 7, "title": "t", "body": "", "state": "OPEN"}]
            return 2, json.dumps(rows)
        if args[:2] == ["pr", "view"]:
            return 1, json.dumps({"state": "OPEN", "mergedAt": None, "mergeable": "MERGEABLE",
                                  "mergeStateStatus": "CLEAN", "headRefOid": "a" * 40,
                                  "statusCheckRollup": []})
        if args[:2] == ["pr", "checks"]:
            return 1, json.dumps([{"name": "ci", "bucket": "pass"}])
        return 1, "{}"

    def _graphql(self, args, said):
        if "addProjectV2ItemById" in said:
            return {"addProjectV2ItemById": {"item": {"id": "ITEM7"}}}
        if "mutation" in said:
            return {}
        if "items(first:100" in said:
            if self.during_board_read:
                self.during_board_read()
            page = next((int(a[7:]) for a in args if a.startswith("cursor=")), 0)
            nodes = [{"id": f"I{n}", "content": {"number": n, "repository":
                      {"nameWithOwner": "acme/shop"}},
                      "fieldValueByName": {"name": self.status if n == 7 else "Done"}}
                     for n in range(page * 100 + 1, page * 100 + 101)]
            more = page + 1 < CARDS // 100
            return {"organization": {"projectV2": {
                "id": "P1", "field": _STATUS,
                "items": {"pageInfo": {"hasNextPage": more, "endCursor": str(page + 1)},
                          "nodes": nodes}}}}
        if "repository(owner" in said:
            return {"repository": {"issue": {"id": "CONTENT7"}}}
        if "projectV2" in said:
            return {"organization": {"projectV2": {"id": "P1", "field": _STATUS}}}
        return {"rateLimit": {"remaining": self.remaining, "limit": 5000,
                              "resetAt": "2099-01-01T00:00:00Z"}}


_STATUS = {"id": "F1", "options": [{"id": n, "name": n} for n in
                                   ("Backlog", "TO-DO", "In progress", "In review", "Done")]}


@pytest.fixture
def gh(monkeypatch):
    stand_in = Gh()
    monkeypatch.setattr(subprocess, "run", stand_in)
    return stand_in


@pytest.fixture
def clock(monkeypatch):
    moved = Clock()
    monkeypatch.setattr(gp, "_SHARED_BOARD", gp._Shared(gp.BOARD_SHARED_FOR_S, moved))
    monkeypatch.setattr(gp, "_SHARED_RATE", gp._Shared(gp.RATE_SHARED_FOR_S, moved))
    monkeypatch.setattr(gp, "_META_CACHE", gp._MetaCache(clock=moved))
    return moved


def _tracker() -> GitHubIssuesTracker:
    return GitHubIssuesTracker("acme/shop", board_owner="acme", board_number="1", token="t")


def test_an_hour_of_one_operator_and_one_card_stays_under_the_stated_points(gh, clock,
                                                                           monkeypatch):
    panel, worker = gp._SHARED_RATE, gp._Shared(gp.RATE_SHARED_FOR_S, clock)
    forge = GitHubForge("acme/shop", token="t")
    for minute in range(60):
        clock.now += 60
        monkeypatch.setattr(gp, "_SHARED_RATE", panel)
        gp.github_rate("t")  # the panel's /api/budget
        gp.github_rate("t")  # …and its floor
        monkeypatch.setattr(gp, "_SHARED_RATE", worker)
        if minute % 3 == 0:  # the poller's tick, and the tech lead's look at the board
            gp.github_rate("t")
            _tracker().board.columns()
            _tracker().list_tickets(state="all", updated_since="2026-01-01T00:00:00Z", limit=100)
        if minute % 2 == 0:  # the merge watch of the one card
            forge.pr_status(pr="https://github.com/acme/shop/pull/1")
            forge.pr_ci_status(pr="https://github.com/acme/shop/pull/1")
        if minute % 10 == 0:  # the operator opens the board, and the card moves
            tracker = _tracker()
            shown_columns(tracker.board)
            shown_columns(_tracker().board)  # a second tab, right after
            tracker.list_tickets(state="open")
            tracker.list_tickets(state="closed", limit=30)
            tracker.set_state("7", JobState.REVIEWING)

    assert gh.points <= HOUR_MAX, gh.points


def test_a_move_finds_its_card_without_reading_the_board(gh, clock):
    assert _tracker().board.set_column(issue="7", issue_url="https://github.com/acme/shop/issues/7",
                                       name="In review")
    assert gh.board_reads() == 0


def test_shown_reads_share_one_board_read_and_deciding_reads_ask_github(gh, clock):
    board = _tracker().board
    assert shown_columns(board)["7"] == "In progress"
    gh.status = "TO-DO"  # a person moved the card on GitHub
    before = gh.board_reads()
    assert shown_columns(_tracker().board)["7"] == "In progress"
    assert gh.board_reads() == before
    assert board.items_in_status("TO-DO") == ["7"]  # the pickup
    assert board.columns()["7"] == "TO-DO"
    clock.now += gp.BOARD_SHARED_FOR_S + 1
    assert shown_columns(board)["7"] == "TO-DO"


@pytest.mark.parametrize("write", [
    lambda t: t.board.set_column(issue="7", issue_url="https://github.com/acme/shop/issues/7",
                                 name="Done"),
    lambda t: t.comment("7", "a word"),
    lambda t: t.update_body("7", "a body"),
    lambda t: GitHubForge("acme/shop", token="t").merge_pr(
        pr="https://github.com/acme/shop/pull/1"),
], ids=["a move", "a comment", "a body", "a merge"])
def test_a_write_by_this_process_drops_the_shared_copy(gh, clock, write):
    tracker = _tracker()
    shown_columns(tracker.board)
    write(tracker)
    gh.status = "Done"
    assert shown_columns(tracker.board)["7"] == "Done"


def test_a_body_write_that_times_out_drops_the_shared_copy_too(gh, clock, monkeypatch):
    """GitHub may have taken a write the call stopped waiting for."""
    def late(argv, *args, **kwargs):
        if argv[1:3] == ["issue", "edit"]:
            raise subprocess.TimeoutExpired(argv, 60)
        return gh(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", late)
    tracker = _tracker()
    shown_columns(tracker.board)
    with pytest.raises(subprocess.TimeoutExpired):
        tracker.update_body("7", "a body")
    gh.status = "Done"
    assert shown_columns(tracker.board)["7"] == "Done"


def test_a_read_that_was_in_flight_during_a_write_is_not_kept(gh, clock):
    board = _tracker().board
    gh.during_board_read = lambda: gp.drop_shared_board_after(["issue", "close"])
    shown_columns(board)
    gh.during_board_read, gh.status = None, "Done"
    assert shown_columns(board)["7"] == "Done"


def test_a_budget_near_its_floor_is_asked_every_time(gh, clock):
    gh.remaining = 500
    assert gp.github_rate("t").remaining == 500
    gh.remaining = 100
    assert gp.github_rate("t").remaining == 100
