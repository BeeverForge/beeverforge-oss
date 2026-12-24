"""Each shipped tracker says which release a work item is planned for, in its own spelling (#984):
GitHub's milestone, Jira's first fix version, Azure Boards' iteration path, and nothing on the file
board. Each adapter is driven through its real code against a fake at its vendor."""

from __future__ import annotations

import json
import subprocess

import pytest

from beeverforge.adapters.tracker.base import HistoryReadable, WorkItem

CREATED = "2026-01-05T10:00:00Z"
CLOSED = "2026-02-01T12:00:00Z"


def _keys(item: WorkItem) -> set[str]:
    return set(item.model_dump(exclude_none=True))


def _gh_node(number: int, *, state="OPEN", reason=None, kind="Bug", parent=None, status=None,
             project=3, owner="acme", labels=("bug",), closed=None, updated="2026-03-01T00:00:00Z",
             milestone=None):
    items = []
    if status is not None:
        items.append({"project": {"number": project, "owner": {"login": owner}},
                      "fieldValueByName": {"name": status}})
    return {"number": number, "state": state, "stateReason": reason, "createdAt": CREATED,
            "closedAt": closed, "updatedAt": updated,
            "issueType": {"name": kind} if kind else None,
            "labels": {"nodes": [{"name": x} for x in labels]},
            "milestone": {"title": milestone} if milestone else None,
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
        _gh_node(12, status="In Progress", milestone="v2.0",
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
                             column="In Progress", opened_at=CREATED, release="v2.0",
                             updated_at="2026-03-01T00:00:00Z")
    assert (second.state, second.closed_at, second.closing_reason, second.column) == (
        "closed", CLOSED, "wont_do", "Done")
    assert third.closing_reason == "duplicate"
    # no type on the repository, no parent, a card on another project's board only: absent
    assert third.type is None and third.parent is None and third.column is None
    assert third.labels == []
    query = fake.var(0, "query")
    assert "milestone { title }" in query
    assert "UPDATED_AT" in query and "DESC" in query
    assert fake.var(0, "first") == "3"


def _jira_issue(key, *, status="Em andamento", category="indeterminate", resolution=None,
                resolved=None, kind="Story", parent=None, labels=("web",), fix_versions=()):
    fields = {"issuetype": {"name": kind} if kind else None, "labels": list(labels),
              "status": {"name": status, "statusCategory": {"key": category}},
              "created": "2026-01-05T10:00:00.000+0000", "updated": "2026-03-01T00:00:00.000+0000",
              "resolution": {"name": resolution} if resolution else None,
              "resolutiondate": resolved,
              "fixVersions": [{"name": name} for name in fix_versions]}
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
        _jira_issue("DAR-3", parent="DAR-1", fix_versions=("v2.0", "v3.0")),
        _jira_issue("DAR-2", status="Cancelado", category="done", resolution="Won't Do",
                    resolved="2026-02-01T12:00:00.000+0000"),
        _jira_issue("DAR-1", status="Concluído", category="done", resolution="Done",
                    resolved="2026-02-01T12:00:00.000+0000", kind=None, labels=()),
    ], "nextPageToken": "tok-2", "isLast": False}])
    tracker = jira(fake)

    page = tracker.work_items(page_size=3)

    assert isinstance(tracker, HistoryReadable)
    assert page.cursor
    first, second, third = page.items
    assert first == WorkItem(ref="DAR-3", state="open", type="Story", labels=["web"],
                             parent="DAR-1", column="Em andamento", release="v2.0",
                             opened_at="2026-01-05T10:00:00.000+0000",
                             updated_at="2026-03-01T00:00:00.000+0000")
    assert (second.state, second.closing_reason, second.closed_at) == (
        "closed", "wont_do", "2026-02-01T12:00:00.000+0000")
    # closed in Jira's own Done category and not in what the deployment declared as not
    # delivered: delivered work, as the rest of the platform reads it
    assert third.state == "closed" and third.closing_reason == "done"
    assert third.type is None and third.labels == []
    payload = fake.calls[0][2]
    # newest first, ties by the issue key: a stable order a token can resume
    assert "fixVersions" in payload["fields"]
    assert payload["maxResults"] == 3 and payload["jql"].endswith("ORDER BY updated DESC, key DESC")
    assert "nextPageToken" not in payload


class _Ado:
    """An Azure Boards project as WIQL answers it: newest-changed first, ties by id, at most
    `CAP` ids per query whatever `$top` asks — the service's documented limit."""

    STATES = [{"name": "New", "category": "Proposed"}, {"name": "Doing", "category": "InProgress"},
              {"name": "Done", "category": "Completed"}, {"name": "Removed", "category": "Removed"}]
    CAP = 20_000

    def __init__(self, rows: list[dict], *, fails=False):
        self.rows, self.fails = rows, fails
        self.wiql: list[tuple[str, dict]] = []

    def call(self, method, path, *, body=None, params=None, **_kw):
        import re

        if self.fails:
            raise RuntimeError("azure answered 503")
        assert path == "wit/wiql", path
        query, params = body["query"], dict(params or {})
        self.wiql.append((query, params))
        assert "ORDER BY [System.ChangedDate] DESC, [System.Id] DESC" in query, query
        found = sorted(self.rows, key=lambda r: (r["fields"]["System.ChangedDate"], r["id"]),
                       reverse=True)
        if since := re.search(r"\[System.ChangedDate\] >= '([^']*)'", query):
            found = [r for r in found if r["fields"]["System.ChangedDate"] >= since.group(1)]
        if key := re.search(r"\[System.ChangedDate\] < '([^']*)' OR \(\[System.ChangedDate\] = "
                            r"'([^']*)' AND \[System.Id\] < (\d+)\)", query):
            stamp, last = key.group(1), int(key.group(3))
            found = [r for r in found if r["fields"]["System.ChangedDate"] < stamp
                     or (r["fields"]["System.ChangedDate"] == stamp and r["id"] < last)]
        top = int(params.get("$top") or 0)
        if not top and len(found) > self.CAP:
            raise RuntimeError("VS402337: the number of work items returned exceeds the size limit")
        return {"workItems": [{"id": r["id"]} for r in found[:min(top or self.CAP, self.CAP)]]}

    def values(self, path, params=None, **_kw):
        if path.startswith("wit/workitemtypes/"):
            return self.STATES
        wanted = set(params["ids"].split(","))
        return [r for r in self.rows if str(r["id"]) in wanted]


def _ado_row(number, *, state="Doing", kind="Bug", tags="Web; Urgent", parent=None,
             column="Doing", closed=None, changed="2026-03-01T00:00:00Z", release=None):
    fields = {"System.Id": number, "System.WorkItemType": kind, "System.State": state,
              "System.CreatedDate": CREATED, "System.ChangedDate": changed}
    if release:
        fields["System.IterationPath"] = release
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
    tracker = _azure([_ado_row(30, parent=7, release="Project\\Sprint 12"),
                      _ado_row(29, state="Removed", closed=CLOSED),
                      _ado_row(28, state="Done", closed=CLOSED, tags="", column="")])

    page = tracker.work_items(page_size=2)

    assert isinstance(tracker, HistoryReadable)
    assert page.cursor
    first, second = page.items
    from beeverforge.adapters.tracker.azure_devops import _HISTORY_FIELDS

    assert "System.IterationPath" in _HISTORY_FIELDS
    assert first == WorkItem(ref="30", state="open", type="Bug", labels=["Web", "Urgent"],
                             parent="7", column="Doing", opened_at=CREATED,
                             release="Project\\Sprint 12",
                             updated_at="2026-03-01T00:00:00Z")
    assert (second.state, second.closing_reason, second.closed_at) == ("closed", "wont_do", CLOSED)

    last = tracker.work_items(page_size=2, cursor=page.cursor)

    assert last.cursor == ""
    (third,) = last.items
    assert (third.closing_reason, third.labels, third.column) == ("done", [], None)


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
    assert by["2"].parent == "1" and by["2"].column == "TO-DO" and by["2"].labels == ["Web"]
    assert by["3"].state == "closed" and by["3"].closing_reason == "wont_do"
    # the file board records neither a type nor the moment a card was closed
    assert by["3"].type is None and by["3"].closed_at is None
    assert by["1"].opened_at and by["1"].labels == []
    assert _keys(by["1"]) == {"ref", "state", "labels", "column", "opened_at", "updated_at"}
    assert by["1"].release is None


@pytest.mark.parametrize("blank", ["", "   ", "\n\t "])
def test_a_blank_release_is_absent_never_an_empty_string(blank):
    item = WorkItem(ref="1", release=blank)

    assert item.release is None and "release" not in item.published()


def test_a_release_the_tracker_gives_is_published_as_it_spells_it():
    item = WorkItem(ref="1", release="2027 Q1")

    assert item.release == "2027 Q1" and item.published()["release"] == "2027 Q1"
