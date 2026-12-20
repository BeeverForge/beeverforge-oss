"""Every shipped tracker reads its work-item history a page at a time, in the same fields (#934).

GitHub (with its Projects board), Jira, Azure Boards and the file board each answer
`work_items(updated_since=, cursor=, page_size=)` with `WorkItem`s, newest-updated first: the
reference, the type, the labels, the parent, the board column, when it was opened, when it was
closed and why. A field a tracker cannot give is ABSENT (`None`), never zero and never an empty
string — the file board records no closing moment and no type. Jira's closing reason is
`duplicate` for its Duplicate resolution (or the one a deployment declares), `wont_do` for the
declared not-delivered resolution or status, and `done` for any other issue in its Done category. `None` for the page is "could not read"; an empty page is "no items".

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


def test_github_declares_what_a_page_costs_in_graphql_points(github):
    """GitHub prices a query by the nodes it may return: the issues connection, then each issue's
    labels and board items — `1 + first × 2` requests, a point per hundred, rounded up. The row
    bounds its page so the cost it declares is the cost a page has."""
    import math

    from beeverforge.adapters.tracker import github as module

    fake = _Gh([_gh_page([])])
    tracker = github(fake)
    tracker.work_items(page_size=100)

    first = int(fake.var(0, "first"))
    assert first == module.HISTORY_PAGE_MAX
    assert tracker.history_page_cost == math.ceil((1 + first * 2) / 100)
    assert tracker.history_page_cost >= 2


def test_github_without_a_board_asks_for_no_board_items(monkeypatch):
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker

    tracker = GitHubIssuesTracker("acme/web", token="t")
    fake = _Gh([_gh_page([_gh_node(5)])])
    monkeypatch.setattr(tracker, "_gh", fake)

    assert tracker.work_items().items[0].ref == "5"
    assert "projectItems" not in fake.var(0, "query")


def test_github_a_token_that_cannot_read_the_board_reads_the_history_without_columns(github):
    """A token without the project scope fails a query that names `projectItems`; the history is
    read again without them, and every column is absent — never the whole page unreadable."""
    refused = {"data": None, "errors": [{"type": "INSUFFICIENT_SCOPES", "message":
               "Your token has not been granted the required scopes to execute this query. The "
               "'projectItems' field requires one of the following scopes: ['read:project']"}]}
    fake = _Gh([refused, _gh_page([_gh_node(5, status="Doing")])])
    tracker = github(fake)

    page = tracker.work_items()

    assert page is not None and page.items[0].column is None
    assert "projectItems" in fake.var(0, "query") and "projectItems" not in fake.var(1, "query")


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


def test_jira_follows_the_cursor_and_the_watermark(jira):
    fake = _Jira([{"issues": [_jira_issue("DAR-9")], "isLast": True}])
    page = jira(fake).work_items(updated_since="2026-02-01T00:00:00.000+0000", cursor="tok-2")

    payload = fake.calls[0][2]
    assert payload["nextPageToken"] == "tok-2"
    assert "updated >=" in payload["jql"]
    assert page.cursor == ""


def test_jira_sends_one_pass_the_same_absolute_window_on_every_page(jira):
    """The window is written as an absolute moment, computed once from the watermark at the
    pass's first page and carried with the cursor: every page of the pass means the same issues,
    whenever it is read. It starts a day before the watermark, because JQL reads a bare moment in
    the API user's own time zone, which nothing here can see — a day covers every zone, and what
    it reads twice the hash guard publishes once."""
    fake = _Jira([{"issues": [_jira_issue("DAR-9")], "nextPageToken": "tok-2", "isLast": False},
                  {"issues": [_jira_issue("DAR-8")], "isLast": True}])
    tracker = jira(fake)

    first = tracker.work_items(updated_since="2026-02-01T10:30:00.000+0100", page_size=1)
    last = tracker.work_items(updated_since="2026-02-01T10:30:00.000+0100", cursor=first.cursor,
                              page_size=1)

    sent = [payload for _m, path, payload in fake.calls if path == "search/jql"]
    assert 'updated >= "2026-01-31 09:30"' in sent[0]["jql"], sent[0]["jql"]
    assert sent[0]["jql"] == sent[1]["jql"]
    assert sent[1]["nextPageToken"] == "tok-2"
    assert [i.ref for i in last.items] == ["DAR-8"] and last.cursor == ""


@pytest.mark.parametrize(("resolution", "status", "declared", "reason"), [
    ("Duplicate", "Concluído", {}, "duplicate"),
    ("DUPLICATE", "Concluído", {}, "duplicate"),
    ("Duplicado", "Concluído", {"duplicate_resolution": "duplicado"}, "duplicate"),
    ("Won't Do", "Concluído", {}, "wont_do"),
    (None, "Cancelado", {"not_delivered_status": "Cancelado"}, "wont_do"),
    ("Done", "Concluído", {}, "done"),
    ("Cannot Reproduce", "Concluído", {}, "done"),
    # several not-delivered names, as a list or as the JSON list a registry option holds
    ("Obsolete", "Concluído", {"not_delivered_resolution": ["Won't Do", "Obsolete"]}, "wont_do"),
    ("obsolete", "Concluído", {"not_delivered_resolution": '["Won\'t Do", "Obsolete"]'},
     "wont_do"),
    ("Cannot Reproduce", "Concluído",
     {"not_delivered_resolution": ["Won't Do", "Cannot Reproduce"]}, "wont_do"),
    (None, "Descartado", {"not_delivered_status": '["Cancelado", "Descartado"]'}, "wont_do"),
])
def test_jira_says_why_a_closed_issue_closed(monkeypatch, resolution, status, declared, reason):
    from beeverforge.adapters.tracker.jira import JiraTracker

    declared = {"not_delivered_resolution": "Won't Do", **declared}
    tracker = JiraTracker(site="https://x.atlassian.net", project_key="DAR", email="e@x",
                          token="t", **declared)
    issue = _jira_issue("DAR-4", status=status, category="done", resolution=resolution,
                        resolved="2026-02-01T12:00:00.000+0000")
    monkeypatch.setattr(tracker, "_call", _Jira([{"issues": [issue], "isLast": True}]))

    (item,) = tracker.work_items().items

    assert item.closing_reason == reason


def test_jira_a_list_of_not_delivered_names_still_closes_with_the_first():
    """Several names are read as not delivered; a withdrawn close still writes one — the first."""
    from beeverforge.adapters.tracker.jira import JiraTracker

    tracker = JiraTracker(site="https://x.atlassian.net", project_key="DAR", email="e@x",
                          token="t", not_delivered_resolution='["Não será feito", "Obsoleto"]',
                          not_delivered_status=["Cancelado", "Descartado"])

    assert tracker.not_delivered_resolution == "Não será feito"
    assert tracker.not_delivered_status == "Cancelado"


def test_jira_a_page_that_could_not_be_read_is_none_never_empty(jira):
    assert jira(_Jira([], fails=True)).work_items() is None


def test_jira_an_empty_answer_from_a_missing_project_is_unreadable(jira):
    assert jira(_Jira([{"issues": [], "isLast": True}], exists=False)).work_items() is None


def test_jira_an_empty_incremental_page_from_a_project_it_cannot_see_is_unreadable(jira):
    """After the backfill every read carries a watermark, and Jira answers a revoked or foreign
    token with an anonymous 200 and no issues. Read as "nothing changed", the history would stay
    readable and silent for ever; the project is asked for, as on the first read."""
    since = "2026-02-01T10:30:00.000+0000"
    # one tracker, its transport swapped between the two reads
    assert jira(_Jira([{"issues": [], "isLast": True}], exists=False)).work_items(
        updated_since=since) is None
    assert jira(_Jira([{"issues": [], "isLast": True}], exists=True)).work_items(
        updated_since=since) == WorkItemPage()


def test_jira_an_empty_project_is_an_empty_page(jira):
    assert jira(_Jira([{"issues": [], "isLast": True}])).work_items() == WorkItemPage()


# ── Azure Boards ─────────────────────────────────────────────────────────────────────────────────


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


def test_azure_follows_the_watermark():
    tracker = _azure([_ado_row(30)])
    tracker.work_items(updated_since="2026-02-01T00:00:00Z")

    query, params = tracker.ado.wiql[0]
    assert "[System.ChangedDate] >= '2026-02-01T00:00:00Z'" in query
    assert params.get("timePrecision") == "true"


def test_azure_reads_a_backfill_past_the_wiql_ceiling_a_bounded_page_at_a_time():
    """WIQL answers at most 20,000 ids. Paged by an offset (`$top = offset + size`, keep the
    tail), a project larger than that ended its backfill early and called it complete, and every
    page re-read every id before it. Paged by a key — older than the last item read — each query
    asks for one page and the walk reaches the oldest item."""
    rows = [_ado_row(n, changed=f"2026-03-01T00:00:{n % 60:02d}.{n:06d}Z")
            for n in range(1, 20_251)]
    tracker = _azure(rows)

    seen, cursor, pages = [], "", 0
    for _ in range(200):
        page = tracker.work_items(cursor=cursor, page_size=200)
        assert page is not None
        seen += [i.ref for i in page.items]
        pages, cursor = pages + 1, page.cursor
        if not cursor:
            break

    assert len(seen) == 20_250 and len(set(seen)) == 20_250
    assert pages == 102
    assert {int(params["$top"]) for _q, params in tracker.ado.wiql} == {200}


def test_azure_an_item_deleted_mid_backfill_does_not_hide_another():
    tracker = _azure([_ado_row(n, changed=f"2026-03-0{n}T00:00:00Z") for n in range(1, 7)])

    first = tracker.work_items(page_size=2)
    tracker.ado.rows = [r for r in tracker.ado.rows if r["id"] != 6]   # read, then deleted
    rest = []
    cursor = first.cursor
    for _ in range(50):
        if not cursor:
            break
        page = tracker.work_items(page_size=2, cursor=cursor)
        rest += [i.ref for i in page.items]
        cursor = page.cursor

    assert [i.ref for i in first.items] == ["6", "5"]
    assert rest == ["4", "3", "2", "1"]


def test_azure_items_changed_in_the_same_instant_are_each_read_once():
    tracker = _azure([_ado_row(n) for n in range(1, 6)])        # one stamp for all five

    refs, cursor = [], ""
    for _ in range(50):
        page = tracker.work_items(page_size=2, cursor=cursor)
        refs += [i.ref for i in page.items]
        cursor = page.cursor
        if not cursor:
            break

    assert refs == ["5", "4", "3", "2", "1"]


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
    assert by["2"].parent == "1" and by["2"].column == "TO-DO" and by["2"].labels == ["Web"]
    assert by["3"].state == "closed" and by["3"].closing_reason == "wont_do"
    # the file board records neither a type nor the moment a card was closed
    assert by["3"].type is None and by["3"].closed_at is None
    assert by["1"].opened_at and by["1"].labels == []
    assert _keys(by["1"]) == {"ref", "state", "labels", "column", "opened_at", "updated_at"}
    assert by["1"].release is None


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


def test_the_file_board_an_item_deleted_mid_backfill_does_not_hide_another(board):
    for n in range(6):
        board.create_ticket(title=f"c{n}", body="b")

    first = board.work_items(page_size=2)
    board.remove_ticket(first.items[0].ref, "gone", by="someone")
    rest, cursor = [], first.cursor
    for _ in range(50):
        if not cursor:
            break
        page = board.work_items(page_size=2, cursor=cursor)
        rest += [i.ref for i in page.items]
        cursor = page.cursor

    assert [i.ref for i in first.items] == ["6", "5"]
    assert rest == ["4", "3", "2", "1"]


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


# ── blank is absent, and one shape for all four ──────────────────────────────────────────────────


@pytest.mark.parametrize("blank", ["", "   ", "\n\t "])
def test_a_blank_release_is_absent_never_an_empty_string(blank):
    item = WorkItem(ref="1", release=blank)

    assert item.release is None and "release" not in item.published()


def test_a_release_the_tracker_gives_is_published_as_it_spells_it():
    item = WorkItem(ref="1", release="2027 Q1")

    assert item.release == "2027 Q1" and item.published()["release"] == "2027 Q1"


def test_every_shipped_tracker_row_reads_history():
    from beeverforge.adapters.tracker.azure_devops import AzureBoardsTracker
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker
    from beeverforge.adapters.tracker.jira import JiraTracker
    from beeverforge.adapters.tracker.local import LocalTracker

    for row in (GitHubIssuesTracker, JiraTracker, AzureBoardsTracker, LocalTracker):
        assert callable(getattr(row, "work_items", None)), row.__name__
