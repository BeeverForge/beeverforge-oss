"""A board is read to its last card, on every row; a read that stopped before it says so to whoever
asked; and nobody who judges with the whole board judges on a part of it.

The list of two trackers stopped at 1,000 items and the third at 2,000, one board answered 200
cards a column, and the only thing that said so was a line in the log: a card past the end was
"not on the board", its title was free to file again, and the health answer said the board reads.

Each fake below answers as its vendor does: pages, tokens, keys and the vendor's own limits.
"""

# ruff: noqa: F811 — a fixture is imported to be used by name
from __future__ import annotations

import json
import re
import subprocess
from types import SimpleNamespace
from urllib.parse import parse_qs

import pytest

from beeverforge.adapters.tracker.base import TicketSummary
from beeverforge.contracts.in_part import ListInPart, MapInPart, why_in_part
from beeverforge.product import board as product_board

MANY = 1_500


# ── the vendors, as they answer ─────────────────────────────────────────────────────────────────

class _AzureItems:
    """WIQL and the batch read: newest changed first, ties by id, `$top`, the key and the state
    conditions honoured, 200 ids a batch, and the process's types with their states."""

    TYPES = [{"name": "Issue", "states": [{"name": "To Do", "category": "Proposed"},
                                          {"name": "Parked", "category": "InProgress"},
                                          {"name": "Done", "category": "Completed"}]},
             {"name": "Risk", "states": [{"name": "To Do", "category": "Proposed"},
                                         {"name": "Parked", "category": "Completed"}]}]

    def __init__(self, count: int, *, state=lambda n: "To Do", kind=lambda n: "Issue",
                 types=None) -> None:
        self.rows = [{"id": n, "fields": {
            "System.Id": n, "System.Title": f"card {n}", "System.State": state(n),
            "System.WorkItemType": kind(n),
            # ten cards a second: the key's tie by id is walked too
            "System.ChangedDate": f"2026-08-06T10:{n // 600:02}:{n // 10 % 60:02}Z"}}
            for n in range(1, count + 1)]
        self.types = self.TYPES if types is None else types
        self.queries: list[str] = []
        self.batches = 0

    def call(self, method, path, *, body=None, params=None, **_kw):
        assert (method, path) == ("POST", "wit/wiql"), path
        query = body["query"]
        self.queries.append(query)
        found = sorted(self.rows, key=lambda r: (r["fields"]["System.ChangedDate"], r["id"]),
                       reverse=True)
        if key := re.search(r"ChangedDate\] < '([^']*)' OR \(.* AND \[System.Id\] < (\d+)\)", query):
            assert (params or {}).get("timePrecision") == "true"
            found = [r for r in found if (r["fields"]["System.ChangedDate"], r["id"])
                     < (key.group(1), int(key.group(2)))]
        if states := re.search(r"\[System.State\] IN \(([^)]*)\)", query):
            named = set(re.findall(r"'([^']*)'", states.group(1)))
            found = [r for r in found if r["fields"]["System.State"] in named]
        left_out = set(re.findall(r"\[System.State\] <> '([^']*)'", query))
        found = [r for r in found if r["fields"]["System.State"] not in left_out]
        if title := re.search(r"\[System.Title\] = '([^']*)'", query):
            found = [r for r in found if r["fields"]["System.Title"] == title.group(1)]
        top = int((params or {}).get("$top") or 20_000)
        assert top <= 20_000, "the service refuses a query that asks for more"
        return {"workItems": [{"id": r["id"]} for r in found[:top]]}

    def values(self, path, params=None, **_kw):
        if path == "wit/workitemtypes":
            if isinstance(self.types, Exception):
                raise self.types
            return self.types
        if path.startswith("wit/workitemtypes/"):
            name = path.split("/")[2]
            return next(t["states"] for t in self.TYPES if t["name"] == name)
        ids = params["ids"].split(",")
        assert len(ids) <= 200, "the service answers 400 past 200 ids"
        self.batches += 1
        wanted = set(ids)
        return [r for r in self.rows if str(r["id"]) in wanted]


def _azure(items: _AzureItems):
    from beeverforge.adapters.tracker.azure_devops import AzureBoardsTracker

    return AzureBoardsTracker(organization="o", project="p", client=items)


def _github(count: int, *, refuses_past: int = 0, hangs_past: int = 0):
    """`gh issue list`: at most `--limit` rows, and at most 1,000 through `--search`."""
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker

    class _Gh(GitHubIssuesTracker):
        limits: list[int] = []

        def _gh(self, args, timeout=60, *, stdin=None):  # noqa: ARG002
            assert args[:2] == ["issue", "list"]
            asked = int(args[args.index("--limit") + 1])
            self.limits = [*self.limits, asked]
            if hangs_past and asked > hangs_past:
                raise subprocess.TimeoutExpired(args, timeout)
            if refuses_past and asked > refuses_past:
                return subprocess.CompletedProcess(args, 1, "", "HTTP 502")
            rows = [{"number": n, "title": f"card {n}", "body": "", "state": "OPEN",
                     "updatedAt": f"2026-08-06T10:{n // 60 % 60:02}:{n % 60:02}Z"}
                    for n in range(count, 0, -1)]
            most = min(asked, 1_000) if "--search" in args else asked
            return subprocess.CompletedProcess(args, 0, json.dumps(rows[:most]), "")

    return _Gh("o/r")


class _JiraSite:
    """`search/jql`: at most 100 issues a page whatever is asked, a token for the next."""

    scope_jql = ""
    project_key = "DAR"
    status_map: dict = {}

    def __init__(self, count: int, *, stuck: bool = False) -> None:
        self.count, self.stuck, self.pages = count, stuck, 0

    def _call(self, method, path, payload=None, **_kw):  # noqa: ARG002
        self.pages += 1
        asked = payload or {k: v[0] for k, v in parse_qs(path.partition("?")[2]).items()}
        at = int(asked.get("nextPageToken") or 0)
        until = min(at + min(int(asked["maxResults"]), 100), self.count)
        issues = [{"key": f"DAR-{n + 1}", "fields": {
            "summary": f"card {n + 1}", "updated": f"2026-08-06T10:{n // 60 % 60:02}:{n % 60:02}Z",
            "status": {"name": "TO-DO", "statusCategory": {"key": "new"}}}} for n in range(at, until)]
        if until >= self.count:
            return {"isLast": True, "issues": issues}
        return {"isLast": False, "nextPageToken": str(at if self.stuck and at else until),
                "issues": issues}


def _jira(site: _JiraSite):
    from beeverforge.adapters.tracker.jira import JiraTracker

    tracker = JiraTracker(site="https://acme.example", project_key="DAR", email="a@b.c", token="t")
    tracker._call = site._call
    return tracker


def _local(count: int, tmp_path):
    from beeverforge.adapters.board_db import connect
    from beeverforge.adapters.tracker.local import LocalTracker

    tracker = LocalTracker("acme", db_path=tmp_path / "board.db")
    tracker.create_ticket(title="card 1", body="")
    with connect(tmp_path / "board.db") as conn:
        columns = [r["name"] for r in conn.execute("PRAGMA table_info(cards)")]
        first = dict(conn.execute("SELECT * FROM cards").fetchone())
        conn.execute("BEGIN")
        for n in range(2, count + 1):
            row = {**first, "ref": int(first["ref"]) + n - 1, "title": f"card {n}"}
            conn.execute(f"INSERT INTO cards ({','.join(columns)}) VALUES "
                         f"({','.join('?' * len(columns))})", [row[c] for c in columns])
        conn.commit()
    return tracker


# ── the tracker: every item ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("row", ["azure_devops", "github", "jira", "local"])
def test_every_tracker_lists_the_whole_board(row, tmp_path):
    tracker = {"azure_devops": lambda: _azure(_AzureItems(MANY)), "github": lambda: _github(MANY),
               # past the 2,000 this row used to stop at
               "jira": lambda: _jira(_JiraSite(2_350)),
               "local": lambda: _local(MANY, tmp_path)}[row]()

    found = tracker.list_tickets()

    assert len({t.ref for t in found}) == (2_350 if row == "jira" else MANY)
    assert why_in_part(found) == ""


def test_the_azure_walk_goes_past_one_query_by_the_key_of_the_last_card(monkeypatch):
    from beeverforge.adapters.tracker import azure_devops as ado

    monkeypatch.setattr(ado, "_IDS_PAGE", 400)
    items = _AzureItems(MANY)

    found = _azure(items).list_tickets()

    assert [int(t.ref) for t in found] == list(range(MANY, 0, -1)), "each card once, newest first"
    assert len(items.queries) == 4 and why_in_part(found) == ""


def test_an_azure_board_with_years_of_closed_cards_asks_for_the_open_ones_alone():
    """The open cards of a board are read by its page every few minutes: the closed ones are left
    out by the server, by the states the process itself says are closed."""
    items = _AzureItems(MANY, state=lambda n: "To Do" if n <= 30 else "Done")

    found = _azure(items).list_tickets(state="open")

    assert sorted(int(t.ref) for t in found) == list(range(1, 31))
    assert items.batches == 1, "the fields of 1,470 closed cards were read for thirty open ones"
    assert re.findall(r"System.State\] <> '(\w+)'", items.queries[-1]) == ["Done"], (
        "a name live for one type is not left out")


def test_the_closed_cards_are_asked_by_every_name_that_closes_one():
    items = _AzureItems(MANY, state=lambda n: ("Parked", "Done", "To Do")[n % 3],
                        kind=lambda n: "Risk" if n % 6 == 3 else "Issue")

    found = _azure(items).list_tickets(state="closed")

    closed = [n for n in range(1, MANY + 1) if n % 3 == 1 or n % 6 == 3]
    assert sorted(int(t.ref) for t in found) == closed
    assert "IN ('Done', 'Parked')" in items.queries[-1]


@pytest.mark.parametrize("types", [RuntimeError("403"), [],
                                   [{"name": "Issue", "states": []}, *_AzureItems.TYPES]])
def test_a_process_that_does_not_say_its_states_has_every_card_read(types):
    items = _AzureItems(MANY, state=lambda n: "To Do" if n <= 30 else "Done", types=types)

    found = _azure(items).list_tickets(state="open")

    assert len(found) == 30 and not any("System.State" in q for q in items.queries)


def test_an_azure_title_is_looked_for_among_every_card_that_has_it():
    """The duplicate check of a title that came back more than 200 times: the open one is the
    oldest, past the first batch the service takes."""
    items = _AzureItems(260, state=lambda n: "To Do" if n == 3 else "Done")
    for row in items.rows:
        row["fields"]["System.Title"] = "nightly check failed"

    assert _azure(items).find_ticket(title="nightly check failed") == "3"


def test_a_jira_title_is_looked_for_on_every_page():
    assert _jira(_JiraSite(180)).find_ticket(title="card 170") == "DAR-170"
    with pytest.raises(RuntimeError, match="could not be told"):
        _jira(_JiraSite(180, stuck=True)).find_ticket(title="card 170")


# ── a read that stopped says so to who asked ────────────────────────────────────────────────────

def _stops_at(monkeypatch, most: int) -> None:
    from beeverforge.adapters.tracker import azure_devops, github, github_project, jira

    for module in (azure_devops, github, github_project, jira):
        monkeypatch.setattr(module, "WHOLE_BOARD_MAX", most)


@pytest.mark.parametrize("row", ["azure_devops", "github", "jira"])
def test_a_tracker_that_stops_before_the_end_answers_a_part(row, monkeypatch):
    from beeverforge.adapters.tracker import azure_devops as ado

    _stops_at(monkeypatch, 1_200)
    monkeypatch.setattr(ado, "_IDS_PAGE", 400)
    tracker = {"azure_devops": lambda: _azure(_AzureItems(MANY)), "github": lambda: _github(MANY),
               "jira": lambda: _jira(_JiraSite(MANY))}[row]()

    found = tracker.list_tickets()

    assert isinstance(found, ListInPart) and 1_200 <= len(found) < MANY
    assert re.fullmatch(r"the first 120[01] (work items|issues) were read and there are more",
                        why_in_part(found))


@pytest.mark.parametrize("how", ["refuses_past", "hangs_past"])
def test_a_long_github_read_that_fails_keeps_its_first_thousand_as_a_part(how):
    tracker = _github(MANY, **{how: 1_001})

    found = tracker.list_tickets()

    assert len(found) == 1_001 and why_in_part(found)


def test_a_github_board_of_up_to_a_thousand_costs_the_one_call_it_always_did():
    tracker = _github(1_000)

    assert len(tracker.list_tickets()) == 1_000
    assert len(tracker.limits) == 1


def test_githubs_search_stops_at_a_thousand_and_the_answer_says_so():
    found = _github(MANY).list_tickets(updated_since="2026-08-06T00:00:00Z")

    assert len(found) == 1_000 and why_in_part(found)
    assert why_in_part(_github(MANY).list_tickets(limit=20)) == "", "twenty were asked for"


def test_a_limit_past_githubs_search_is_answered_in_part():
    """GitHub's own ceiling arrived before the limit asked for: a list shorter than its limit
    would otherwise read as every card there is."""
    found = _github(MANY).list_tickets(limit=2_000)

    assert len(found) == 1_000 and why_in_part(found)
    assert why_in_part(_github(MANY).list_tickets(limit=1_000)) == "", "a thousand were asked for"
    assert why_in_part(_github(400).list_tickets(limit=2_000)) == "", "there were only 400"


def test_a_jira_search_that_names_no_way_on_is_a_part():
    found = _jira(_JiraSite(MANY, stuck=True)).list_tickets()

    assert why_in_part(found) and len(found) < MANY


# ── the board: every card of a column ───────────────────────────────────────────────────────────

def _azure_board(monkeypatch, count: int, **options):
    from tests.test_the_ado_board import _board, _World

    from beeverforge.adapters.board import azure_devops as ado

    class _World200(_World):
        def _answer(self, call):
            ids = str((call.params or {}).get("ids", "")).split(",")
            assert len(ids) <= 200, "the service answers 400 past 200 ids"
            return super()._answer(call)

    world = _World200(by_column={"Doing": range(1, count + 1)},
                      areas_of={str(n): "factory\\web" for n in range(201, count + 1)},
                      tags_of={str(n): f"t{n}" for n in range(1, count + 1)})
    monkeypatch.setattr(ado, "AzureDevOpsClient", world.client)
    return _board(board="Issues", **options)


def test_a_jira_board_is_read_past_its_first_page(monkeypatch):
    from beeverforge.adapters.board.jira import JiraProjectBoard

    board = JiraProjectBoard(_JiraSite(MANY))

    assert len(board.columns()) == MANY and not why_in_part(board.columns())
    assert len(board.items_in_status("TO-DO")) == MANY
    _stops_at(monkeypatch, 300)
    assert why_in_part(board.columns()) and why_in_part(board.items_in_status("TO-DO"))
    assert why_in_part(board.items_in_status_with_labels("TO-DO"))


def _github_board(monkeypatch, count: int, *, stuck: bool = False, cli: bool = False):
    from beeverforge.adapters.tracker import github_project as gp

    def answer(args, _token=None):
        if args[:2] == ["project", "item-list"]:
            most = int(args[args.index("--limit") + 1])
            return {"totalCount": count, "items": [
                {"id": f"I{n}", "status": "TO-DO", "content": {"number": n, "repository": "o/r"}}
                for n in range(1, min(most, count) + 1)]}
        if cli:
            raise RuntimeError("Could not resolve to an Organization with the login of 'o'")
        cursor = next((a.partition("=")[2] for a in args if a.startswith("cursor=")), "0")
        at = int(cursor)
        until = min(at + 100, count)
        return {"data": {"organization": {"projectV2": {"id": "P", "items": {
            "pageInfo": {"hasNextPage": until < count,
                         "endCursor": str(at if stuck and at else until)},
            "nodes": [{"id": f"I{n + 1}", "content": {"number": n + 1,
                                                      "repository": {"nameWithOwner": "o/r"}},
                       "fieldValueByName": {"name": "TO-DO"}} for n in range(at, until)]}}}}}

    monkeypatch.setattr(gp, "_gh_json", answer)
    return gp.GitHubProjectBoard(owner="o", number="1", default_repo="o/r", token="t")


def test_a_github_board_is_read_past_two_thousand_cards(monkeypatch):
    board = _github_board(monkeypatch, 2_350)

    assert len(board.columns()) == 2_350 and not why_in_part(board.columns())
    assert len(board.items_in_status("TO-DO")) == 2_350


def test_a_github_board_that_cannot_go_on_is_a_part(monkeypatch):
    for how, read in (({"stuck": True}, 200), ({"cli": True}, 800)):
        board = _github_board(monkeypatch, MANY, **how)
        assert f"the first {read} cards" in why_in_part(board.columns())
        assert why_in_part(board.items_in_status("TO-DO"))
        assert why_in_part(board.items_in_status_with_labels("TO-DO"))
    assert not why_in_part(_github_board(monkeypatch, 700, cli=True).columns())


# ── who judges with the whole board ─────────────────────────────────────────────────────────────

PART = "the first 2 cards were read and there are more"


class _Project:
    name = "books"
    language = "en"

    class tracker:
        kind = "github"
        repo = "o/r"
        options: dict = {}

    forge = None


def _card(ref: str, *, at: str = "2026-07-27T00:00:00Z", **kw) -> TicketSummary:
    return TicketSummary(ref=ref, title=f"card {ref}", updated_at=at, **kw)


class _Tracker:
    def __init__(self, cards, changed=()):
        self.cards, self.changed, self.whole_reads = cards, list(changed), 0

    def list_tickets(self, *, state="all", updated_since="", limit=0):  # noqa: ARG002
        if updated_since:
            return self.changed[:limit] if limit else self.changed
        self.whole_reads += 1
        return self.cards


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    product_board.forget_board()
    yield
    product_board.forget_board()


@pytest.mark.parametrize("which", ["tickets", "columns"])
def test_a_reader_of_the_whole_board_is_told_it_holds_a_part_and_a_window_is_not(which,
                                                                                monkeypatch):
    from beeverforge.observability import limits

    cards = [_card("1"), _card("2")]
    placed = {"1": "Backlog", "2": "Backlog"}
    monkeypatch.setattr(product_board, "_columns", lambda *_a: (
        MapInPart(placed, why=PART) if which == "columns" else placed))
    tracker = _Tracker(ListInPart(cards, why=PART) if which == "tickets" else cards)

    read, error = product_board.read_board(_Project(), tracker=tracker, limit=0)

    assert len(read) == 2 and "o/r was read in part" in error and PART in error
    assert product_board.read_board(_Project(), tracker=tracker)[1] == "", (
        "the newest cards are the newest cards of a part too")
    assert limits.counted("books") == {"board": 1}, "counted once, when the board was swept"


def test_a_part_stays_a_part_while_the_board_is_only_refreshed(monkeypatch):
    monkeypatch.setattr(product_board, "_columns", lambda *_a: {"1": "Backlog"})
    tracker = _Tracker(ListInPart([_card("1")], why=PART))
    product_board.read_board(_Project(), tracker=tracker, limit=0)

    assert product_board.read_board(_Project(), tracker=tracker, limit=0)[1], "nothing changed"
    tracker.changed = [_card("2", at="2026-07-28T00:00:00Z")]
    assert product_board.read_board(_Project(), tracker=tracker, limit=0)[1], "a card changed"
    monkeypatch.setattr(product_board, "_columns", lambda *_a: None)
    assert product_board.read_board(_Project(), tracker=tracker, limit=0)[1], "its columns unread"
    assert tracker.whole_reads == 1


def test_more_changes_than_a_refresh_merges_sweep_the_board(monkeypatch):
    """The oldest of them were left out of the merge and stayed as they had been for six hours."""
    monkeypatch.setattr(product_board, "_columns", lambda *_a: {})
    tracker = _Tracker([_card(str(n)) for n in range(1, 121)])
    product_board.read_board(_Project(), tracker=tracker, limit=0)
    tracker.cards = [_card(str(n), at="2026-07-28T00:00:00Z", state="closed")
                     for n in range(1, 121)]
    tracker.changed = tracker.cards

    read, _error = product_board.read_board(_Project(), tracker=tracker, limit=0)

    assert {t.state for t in read} == {"closed"} and tracker.whole_reads == 2


def test_a_card_the_part_does_not_hold_is_not_a_card_nobody_took(monkeypatch):
    """An edit, a close and a removal are refused for a card a job runs: "not on the board" let
    each of them through, and it may only be past the end of the read."""
    from beeverforge.actions import catalog
    from beeverforge.lifecycle.ports import Ports

    placed = MapInPart({"1": "Backlog"}, why=PART)
    board = SimpleNamespace(columns=lambda: placed, column_names=lambda: ["Backlog"],
                            stage_key=lambda _c: "backlog")
    tracker = SimpleNamespace(get_ticket=lambda ref: SimpleNamespace(
        id=ref, title="t", raw="", state="open"))

    assert catalog._stage(_Project(), board, "7").cannot_tell
    assert not catalog._stage(_Project(), board, "1").cannot_tell
    assert Ports(_Project(), tracker=tracker, board=board).seen("7").cannot_tell
    assert not Ports(_Project(), tracker=tracker, board=board).seen("1").cannot_tell


def test_a_queue_read_in_part_does_not_say_a_card_left_it():
    from beeverforge.runtime import authorised

    def why(found) -> str:
        board = SimpleNamespace(items_in_status=lambda _s: found, pickup_column=lambda: "TO-DO")
        return authorised.still_queued(_Project(), "7", board=board)

    assert "taken out of the queue" in why(["1"])
    assert "could not be read" in why(ListInPart(["1"], why=PART))
    assert why(ListInPart(["1", "7"], why=PART)) == ""


def test_the_factorys_own_problem_cards_read_in_part_are_unread(monkeypatch):
    from beeverforge.ops import impediment

    tracker = SimpleNamespace(list_tickets=lambda **_k: ListInPart([], why=PART))
    monkeypatch.setattr(impediment, "_tracker_for", lambda *_a: tracker)
    with pytest.raises(RuntimeError, match="to its end"):
        impediment.still_open(_Project(), tracker=tracker)


@pytest.fixture
def a_module_with_old_cards(monkeypatch):
    """Four hundred cards changed this month, and three nobody touched for years: one open that
    executes a requirement, one delivered, one in the queue."""
    from beeverforge.product.module import ProductModule

    body = "## Source\nExecutes **REQ-0007** (`requirements/0007-a.md`)\n"
    years_ago = {"at": "2020-01-01T00:00:00Z"}
    tracker = _Tracker([*(_card(str(n)) for n in range(100, 500)),
                        _card("5", body=body, **years_ago), _card("7", **years_ago),
                        _card("6", state="closed", state_reason="completed", **years_ago)])
    board = SimpleNamespace(stage_key=lambda c: "todo" if c == "TO-DO" else "")
    monkeypatch.setattr(product_board, "_columns", lambda *_a: {"7": "TO-DO"})
    monkeypatch.setattr(product_board, "_tracker", lambda *_a: tracker)
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda *_a, **_k: board)
    module = ProductModule(_Project())
    monkeypatch.setattr(module, "_live_path", lambda _n: "")
    return module


def test_a_card_nobody_touched_for_years_is_on_the_board_like_the_others(a_module_with_old_cards,
                                                                        monkeypatch):
    """Each of these read the newest 300 cards of the board: an older one was "not on the board",
    and a requirement whose card it was had none, so its work could be filed again."""
    from beeverforge.product import events
    from beeverforge.product import module as product_module
    from beeverforge.runtime.temporal import activities

    module = a_module_with_old_cards
    monkeypatch.setattr(product_module, "ProductModule", lambda _p: module)

    assert module._cards_executing(7) == ["#5"]
    assert module._the_card_on_the_board("5", act="correct", language="en")[0] is None
    assert module.correction_blocked("6")[0] == "closed"
    assert module._what_a_split_meets("6", only_the_waits=True, ctx=None, language="en")[
        0].refusal == product_module.ALREADY_CLOSED
    assert module._remove_one("6", actor="x", reason="y").refusal == product_module.ALREADY_CLOSED
    assert events._title_of(_Project(), "5") == "card 5"
    assert "6" in events._delivered_now(_Project())
    assert activities._queued_tickets(_Project()) == ["7"]

    monkeypatch.setattr(product_module, "may_act", lambda *_a, **_k: True)
    assert module.correct_card("6", text="", title="x", actor="x").refusal == (
        product_module.ALREADY_CLOSED)
    monkeypatch.setattr(module, "context", lambda: SimpleNamespace(
        available=True, corpus=SimpleNamespace(
            by_number=lambda _n: SimpleNamespace(is_live=False))))
    monkeypatch.setattr(product_module, "_successor", lambda *_a: 8)
    assert [(c.number, cited, new) for c, cited, new in module._orphans()] == [("5", 7, 8)]


def test_the_documents_of_a_delivery_are_looked_for_on_its_card_however_old(
        a_module_with_old_cards, monkeypatch):
    from beeverforge.lifecycle import loops

    seen = []
    monkeypatch.setattr(loops, "_filed_by", lambda *_a: [])
    monkeypatch.setattr(loops, "_as_the_pipeline_reads_it", lambda card: seen.append(card))
    monkeypatch.setattr("beeverforge.product.events.issues_of", lambda _l: {"6"})

    loops.with_its_documents(_Project(), SimpleNamespace(context={}))

    assert [c.number for c in seen] == ["6"]


# ── what the operators read ─────────────────────────────────────────────────────────────────────

def test_the_health_of_a_project_warns_when_its_board_is_read_in_part(monkeypatch):
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.tracker import registry
    from beeverforge.observability import factory_health as fh

    def health(cards, placed):
        board = SimpleNamespace(columns=lambda: placed, column_names=lambda: ["Backlog"],
                                pickup_column=lambda: "TO-DO", stage_key=lambda _c: "backlog")
        monkeypatch.setattr(boards, "build_board", lambda *_a, **_k: board)
        monkeypatch.setattr(registry, "build_tracker", lambda *_a, **_k: SimpleNamespace(
            list_tickets=lambda **_kw: cards))
        read = fh._read_board(_Project())
        from datetime import UTC, datetime

        return fh.board_check(read), fh.needs_action_check(read, fh.DEFAULTS, datetime.now(UTC))

    whole, waiting = health([_card("1")], {"1": "Backlog"})
    assert (whole.status, waiting.status) == (fh.OK, fh.OK)

    for cards, placed in ((ListInPart([_card("1")], why=PART), {"1": "Backlog"}),
                          ([_card("1")], MapInPart({"1": "Backlog"}, why=PART))):
        part, waiting = health(cards, placed)
        assert part.status == fh.WARN and PART in part.said and part.value["whole"] is False
        assert waiting.status == fh.UNKNOWN and "in the part of the board" in waiting.said


# ── a breakdown, a queue and the board's page ───────────────────────────────────────────────────

def test_cards_are_not_placed_after_the_end_of_a_queue_read_in_part(monkeypatch, caplog):
    from beeverforge.product import module as product_module

    monkeypatch.setattr(product_module, "may_act", lambda *_a, **_k: True)
    module = product_module.ProductModule(_Project())
    monkeypatch.setattr(module, "_tracker", lambda: None)
    for queue, said in ((ListInPart(["1"], why=PART), True), (["1"], False)):
        caplog.clear()
        module.promote([], actor="ana", board=SimpleNamespace(
            columns=dict, items_in_status=lambda _s, queue=queue: queue))
        assert ("BEEVERFORGE_QUEUE_END_UNREAD" in caplog.text) is said
