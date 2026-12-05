"""Every shipped tracker reads its work-item history a page at a time, in the same fields (#934).

GitHub (with its Projects board), Jira, Azure Boards and the file board each answer
`work_items(updated_since=, cursor=, page_size=)` with `WorkItem`s, newest-updated first: the
reference, the type, the labels, the parent, the board column, when it was opened, when it was
closed and why. A field a tracker cannot give is ABSENT (`None`), never zero and never an empty
string — the file board records no closing moment and no type, Jira says no closing reason a
deployment did not declare. `None` for the page is "could not read"; an empty page is "no items".

Each adapter is driven through its real code, against a fake at the one place it touches its
vendor: `gh` for GitHub, `_call` for Jira, the REST client for Azure Boards, a real `board.db` in
a temporary directory for the file board.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from beeverforge.adapters.tracker.base import HistoryReadable, WorkItem, WorkItemPage

CREATED = "2026-01-05T10:00:00Z"
CLOSED = "2026-02-01T12:00:00Z"


def _keys(item: WorkItem) -> set[str]:
    return set(item.model_dump(exclude_none=True))


# ── GitHub, with its Projects board ──────────────────────────────────────────────────────────────


def _gh_node(number: int, *, state="OPEN", reason=None, kind="Bug", parent=None, status=None,
             project=3, owner="acme", labels=("bug",), closed=None, updated="2026-03-01T00:00:00Z"):
    items = []
    if status is not None:
        items.append({"project": {"number": project, "owner": {"login": owner}},
                      "fieldValueByName": {"name": status}})
    return {"number": number, "state": state, "stateReason": reason, "createdAt": CREATED,
            "closedAt": closed, "updatedAt": updated,
            "issueType": {"name": kind} if kind else None,
            "labels": {"nodes": [{"name": x} for x in labels]},
            "parent": parent, "projectItems": {"nodes": items}}


class _Gh:
    def __init__(self, pages: list[dict], *, fails: bool = False) -> None:
        self.pages = pages
        self.fails = fails
        self.calls: list[list[str]] = []

    def __call__(self, args, timeout=60, *, stdin=None):
        self.calls.append(list(args))
        if self.fails:
            return subprocess.CompletedProcess(args, 1, "", "HTTP 502")
        page = self.pages[len(self.calls) - 1]
        return subprocess.CompletedProcess(args, 0, json.dumps(page), "")

    def var(self, call: int, name: str) -> str | None:
        args = self.calls[call]
        for i, a in enumerate(args):
            if a in ("-f", "-F") and args[i + 1].startswith(f"{name}="):
                return args[i + 1].split("=", 1)[1]
        return None


def _gh_page(nodes, *, more=False, cursor=None):
    return {"data": {"repository": {"issues": {
        "pageInfo": {"hasNextPage": more, "endCursor": cursor}, "nodes": nodes}}}}


@pytest.fixture
def github(monkeypatch):
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker

    tracker = GitHubIssuesTracker("acme/web", board_owner="acme", board_number="3", token="t")

    def _with(fake):
        monkeypatch.setattr(tracker, "_gh", fake)
        return tracker
    return _with


def test_github_yields_each_field_from_one_graphql_page(github):
    fake = _Gh([_gh_page([
        _gh_node(12, status="In Progress",
                 parent={"number": 7, "repository": {"nameWithOwner": "acme/web"}}),
        _gh_node(11, state="CLOSED", reason="NOT_PLANNED", closed=CLOSED, status="Done"),
        _gh_node(10, state="CLOSED", reason="DUPLICATE", closed=CLOSED, kind=None,
                 status="Elsewhere", project=9, labels=()),
    ], more=True, cursor="Y3Vyc29yOjM=")])
    tracker = github(fake)

    page = tracker.work_items(page_size=3)

    assert isinstance(tracker, HistoryReadable)
    assert page.cursor == "Y3Vyc29yOjM="
    first, second, third = page.items
    assert first == WorkItem(ref="12", state="open", type="Bug", labels=["bug"], parent="7",
                             column="In Progress", opened_at=CREATED,
                             updated_at="2026-03-01T00:00:00Z")
    assert (second.state, second.closed_at, second.closing_reason, second.column) == (
        "closed", CLOSED, "wont_do", "Done")
    assert third.closing_reason == "duplicate"
    # no type on the repository, no parent, a card on another project's board only: absent
    assert third.type is None and third.parent is None and third.column is None
    assert third.labels == []
    query = fake.var(0, "query")
    assert "UPDATED_AT" in query and "DESC" in query
    assert fake.var(0, "first") == "3"


def test_github_follows_the_cursor_and_the_watermark(github):
    fake = _Gh([_gh_page([_gh_node(5)])])
    tracker = github(fake)

    page = tracker.work_items(updated_since="2026-02-01T00:00:00Z", cursor="abc", page_size=50)

    assert page.cursor == ""
    assert fake.var(0, "after") == "abc"
    assert fake.var(0, "since") == "2026-02-01T00:00:00Z"


def test_github_a_parent_in_another_repository_is_qualified(github):
    node = _gh_node(5, parent={"number": 2, "repository": {"nameWithOwner": "acme/api"}})
    page = github(_Gh([_gh_page([node])])).work_items()

    assert page.items[0].parent == "acme/api#2"


def test_github_without_a_board_has_no_column(monkeypatch):
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker

    tracker = GitHubIssuesTracker("acme/web", token="t")
    monkeypatch.setattr(tracker, "_gh", _Gh([_gh_page([_gh_node(5, status="Doing")])]))

    assert tracker.work_items().items[0].column is None


@pytest.mark.parametrize("answer", ["fails", {"errors": [{"message": "x"}], "data": None},
                                    {"data": {"repository": None}}])
def test_github_a_page_that_could_not_be_read_is_none_never_empty(github, answer):
    fake = _Gh([answer] if answer != "fails" else [], fails=answer == "fails")

    assert github(fake).work_items() is None


def test_github_an_empty_repository_is_an_empty_page(github):
    page = github(_Gh([_gh_page([])])).work_items()

    assert page == WorkItemPage(items=[], cursor="")


# ── Jira ─────────────────────────────────────────────────────────────────────────────────────────


def _jira_issue(key, *, status="Em andamento", category="indeterminate", resolution=None,
                resolved=None, kind="Story", parent=None, labels=("web",)):
    fields = {"issuetype": {"name": kind} if kind else None, "labels": list(labels),
              "status": {"name": status, "statusCategory": {"key": category}},
              "created": "2026-01-05T10:00:00.000+0000", "updated": "2026-03-01T00:00:00.000+0000",
              "resolution": {"name": resolution} if resolution else None,
              "resolutiondate": resolved}
    if parent:
        fields["parent"] = {"key": parent}
    return {"key": key, "fields": fields}


class _Jira:
    def __init__(self, pages, *, fails=False, exists=True):
        self.pages, self.fails, self.exists = pages, fails, exists
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, method, path, payload=None, **_kw):
        self.calls.append((method, path, payload))
        if self.fails:
            raise RuntimeError("jira answered 503")
        if path.startswith("project/"):
            if not self.exists:
                raise RuntimeError("404")
            return {"key": "DAR"}
        return self.pages[len([c for c in self.calls if c[1] == "search/jql"]) - 1]


@pytest.fixture
def jira(monkeypatch):
    from beeverforge.adapters.tracker.jira import JiraTracker

    tracker = JiraTracker(site="https://x.atlassian.net", project_key="DAR", email="e@x",
                          token="t", not_delivered_resolution="Won't Do")

    def _with(fake):
        monkeypatch.setattr(tracker, "_call", fake)
        return tracker
    return _with


def test_jira_yields_each_field_and_its_status_is_the_column(jira):
    fake = _Jira([{"issues": [
        _jira_issue("DAR-3", parent="DAR-1"),
        _jira_issue("DAR-2", status="Cancelado", category="done", resolution="Won't Do",
                    resolved="2026-02-01T12:00:00.000+0000"),
        _jira_issue("DAR-1", status="Concluído", category="done", resolution="Done",
                    resolved="2026-02-01T12:00:00.000+0000", kind=None, labels=()),
    ], "nextPageToken": "tok-2", "isLast": False}])
    tracker = jira(fake)

    page = tracker.work_items(page_size=3)

    assert isinstance(tracker, HistoryReadable)
    assert page.cursor == "tok-2"
    first, second, third = page.items
    assert first == WorkItem(ref="DAR-3", state="open", type="Story", labels=["web"],
                             parent="DAR-1", column="Em andamento",
                             opened_at="2026-01-05T10:00:00.000+0000",
                             updated_at="2026-03-01T00:00:00.000+0000")
    assert (second.state, second.closing_reason, second.closed_at) == (
        "closed", "wont_do", "2026-02-01T12:00:00.000+0000")
    # a resolution this deployment never declared the meaning of is not guessed at
    assert third.state == "closed" and third.closing_reason is None
    assert third.type is None and third.labels == []
    payload = fake.calls[0][2]
    assert payload["maxResults"] == 3 and "ORDER BY updated DESC" in payload["jql"]
    assert "nextPageToken" not in payload


def test_jira_follows_the_cursor_and_the_watermark(jira):
    fake = _Jira([{"issues": [_jira_issue("DAR-9")], "isLast": True}])
    page = jira(fake).work_items(updated_since="2026-02-01T00:00:00.000+0000", cursor="tok-2")

    payload = fake.calls[0][2]
    assert payload["nextPageToken"] == "tok-2"
    assert "updated >=" in payload["jql"]
    assert page.cursor == ""


def test_jira_a_page_that_could_not_be_read_is_none_never_empty(jira):
    assert jira(_Jira([], fails=True)).work_items() is None


def test_jira_an_empty_answer_from_a_missing_project_is_unreadable(jira):
    assert jira(_Jira([{"issues": [], "isLast": True}], exists=False)).work_items() is None


def test_jira_an_empty_project_is_an_empty_page(jira):
    assert jira(_Jira([{"issues": [], "isLast": True}])).work_items() == WorkItemPage()


# ── Azure Boards ─────────────────────────────────────────────────────────────────────────────────


class _Ado:
    STATES = [{"name": "New", "category": "Proposed"}, {"name": "Doing", "category": "InProgress"},
              {"name": "Done", "category": "Completed"}, {"name": "Removed", "category": "Removed"}]

    def __init__(self, rows: list[dict], *, fails=False):
        self.rows, self.fails = rows, fails
        self.wiql: list[tuple[str, dict]] = []

    def call(self, method, path, *, body=None, params=None, **_kw):
        if self.fails:
            raise RuntimeError("azure answered 503")
        assert path == "wit/wiql", path
        self.wiql.append((body["query"], dict(params or {})))
        top = int((params or {}).get("$top") or len(self.rows))
        return {"workItems": [{"id": r["id"]} for r in self.rows[:top]]}

    def values(self, path, params=None, **_kw):
        if path.startswith("wit/workitemtypes/"):
            return self.STATES
        wanted = set(params["ids"].split(","))
        return [r for r in self.rows if str(r["id"]) in wanted]


def _ado_row(number, *, state="Doing", kind="Bug", tags="Web; Urgent", parent=None,
             column="Doing", closed=None):
    fields = {"System.Id": number, "System.WorkItemType": kind, "System.State": state,
              "System.CreatedDate": CREATED, "System.ChangedDate": "2026-03-01T00:00:00Z"}
    if tags:
        fields["System.Tags"] = tags
    if parent:
        fields["System.Parent"] = parent
    if column:
        fields["System.BoardColumn"] = column
    if closed:
        fields["Microsoft.VSTS.Common.ClosedDate"] = closed
    return {"id": number, "fields": fields}


def _azure(rows, **kw):
    from beeverforge.adapters.tracker.azure_devops import AzureBoardsTracker

    return AzureBoardsTracker(organization="o", project="p", client=_Ado(rows, **kw))


def test_azure_yields_each_field_from_its_batch_read_a_page_at_a_time():
    tracker = _azure([_ado_row(30, parent=7), _ado_row(29, state="Removed", closed=CLOSED),
                      _ado_row(28, state="Done", closed=CLOSED, tags="", column="")])

    page = tracker.work_items(page_size=2)

    assert isinstance(tracker, HistoryReadable)
    assert page.cursor == "2"
    first, second = page.items
    assert first == WorkItem(ref="30", state="open", type="Bug", labels=["web", "urgent"],
                             parent="7", column="Doing", opened_at=CREATED,
                             updated_at="2026-03-01T00:00:00Z")
    assert (second.state, second.closing_reason, second.closed_at) == ("closed", "wont_do", CLOSED)
    query = tracker.ado.wiql[0][0]
    assert "ORDER BY [System.ChangedDate] DESC" in query

    last = tracker.work_items(page_size=2, cursor=page.cursor)

    assert last.cursor == ""
    (third,) = last.items
    assert (third.closing_reason, third.labels, third.column) == ("done", [], None)


def test_azure_follows_the_watermark():
    tracker = _azure([_ado_row(30)])
    tracker.work_items(updated_since="2026-02-01T00:00:00Z")

    query, params = tracker.ado.wiql[0]
    assert "[System.ChangedDate] >= '2026-02-01T00:00:00Z'" in query
    assert params.get("timePrecision") == "true"


def test_azure_a_page_that_could_not_be_read_is_none_never_empty():
    assert _azure([], fails=True).work_items() is None


def test_azure_an_empty_project_is_an_empty_page():
    assert _azure([]).work_items() == WorkItemPage()


def test_azure_declares_what_a_page_costs():
    """Two requests a page: the WIQL and the batch read. The history read spends its budget by it."""
    assert _azure([]).history_page_cost == 2


# ── the file board ───────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def board(tmp_path):
    from beeverforge.adapters.board_db import connect
    from beeverforge.adapters.tracker.local import LocalTracker

    tracker = LocalTracker("acme", db_path=tmp_path / "board.db")
    with connect(tmp_path / "board.db", write=True) as conn:
        for pos, (key, name) in enumerate([("backlog", "Backlog"), ("todo", "TO-DO"),
                                           ("done", "Done")]):
            conn.execute("INSERT INTO columns(project, key, name, position) VALUES (?,?,?,?)",
                         ("acme", key, name, pos))
    return tracker


def test_the_file_board_yields_each_field_it_keeps_and_no_field_it_does_not(board):
    epic = board.create_ticket(title="epic", body="b")
    child = board.create_ticket(title="child", body="b", column="todo")
    dropped = board.create_ticket(title="dropped", body="b")
    board.link_child(epic, child)
    board.add_label(child, "Web")
    board.close_ticket(dropped, "", delivered=False)

    page = board.work_items(page_size=10)

    assert isinstance(board, HistoryReadable)
    by = {i.ref: i for i in page.items}
    assert set(by) == {"1", "2", "3"}
    assert by["2"].parent == "1" and by["2"].column == "TO-DO" and by["2"].labels == ["web"]
    assert by["3"].state == "closed" and by["3"].closing_reason == "wont_do"
    # the file board records neither a type nor the moment a card was closed
    assert by["3"].type is None and by["3"].closed_at is None
    assert by["1"].opened_at and by["1"].labels == []
    assert _keys(by["1"]) == {"ref", "state", "labels", "column", "opened_at", "updated_at"}


def test_the_file_board_pages_newest_updated_first(board):
    for n in range(5):
        board.create_ticket(title=f"c{n}", body="b")
    board.add_label("#2", "moved")

    first = board.work_items(page_size=2)
    second = board.work_items(page_size=2, cursor=first.cursor)
    third = board.work_items(page_size=2, cursor=second.cursor)

    assert first.items[0].ref == "2"
    assert [len(p.items) for p in (first, second, third)] == [2, 2, 1]
    assert third.cursor == ""
    seen = [i.ref for p in (first, second, third) for i in p.items]
    assert sorted(seen) == ["1", "2", "3", "4", "5"]


def test_the_file_board_follows_the_watermark(board):
    board.create_ticket(title="old", body="b")
    since = board.work_items().items[0].updated_at
    board.create_ticket(title="new", body="b")

    refs = [i.ref for i in board.work_items(updated_since=since).items]

    assert "2" in refs


def test_the_file_board_that_could_not_be_read_is_none(tmp_path):
    from beeverforge.adapters.tracker.local import LocalTracker

    (tmp_path / "not-a-db").mkdir()
    assert LocalTracker("acme", db_path=tmp_path / "not-a-db").work_items() is None


def test_the_file_board_with_no_cards_is_an_empty_page(board):
    assert board.work_items() == WorkItemPage()


# ── one shape for all four ───────────────────────────────────────────────────────────────────────


def test_every_shipped_tracker_row_reads_history():
    from beeverforge.adapters.tracker.azure_devops import AzureBoardsTracker
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker
    from beeverforge.adapters.tracker.jira import JiraTracker
    from beeverforge.adapters.tracker.local import LocalTracker

    for row in (GitHubIssuesTracker, JiraTracker, AzureBoardsTracker, LocalTracker):
        assert callable(getattr(row, "work_items", None)), row.__name__
