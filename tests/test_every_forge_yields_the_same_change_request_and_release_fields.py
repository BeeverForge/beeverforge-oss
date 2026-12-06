"""Every shipped forge reads its merged change requests and its releases a page at a time (#935).

GitHub answers both: `merged_change_requests(updated_since=, cursor=, page_size=)` and
`cut_releases(...)`, newest first, one GraphQL request a page. Azure Repos answers the change
requests and keeps no release object (a tag carries no cut moment without one more request per
tag), so it does not offer the release read. The local forge, behind a file board, offers neither.
A forge that does not offer a read is NOT AVAILABLE for it; a forge whose read failed answers
`None`, never an empty page.

The work item a change request closed is read from its own text, whatever the tracker spells its
references as: `Closes #12` on GitHub, the factory's lead line naming `PROJ-12` on Jira or `#1234`
on Azure Boards, and `card 7 on the acme board` on a file board over a hosted forge. A change
request that names none has none — absent, never `""`.

Each adapter is driven through its real code, against a fake at the one place it touches its
vendor: `gh` for GitHub, the REST client for Azure Repos.
"""

from __future__ import annotations

import json
import re
import subprocess

import pytest

from beeverforge.adapters.forge.base import (
    ChangeRequest,
    ChangeRequestPage,
    ChangeRequestsReadable,
    Release,
    ReleasePage,
    ReleasesReadable,
    closed_work_item,
)
from beeverforge.adapters.tracker.base import NOT_REPORTED, Budget

MERGED = "2026-03-02T10:00:00Z"
UPDATED = "2026-03-02T10:05:00Z"


# ── the work item a change request closed, in each tracker's spelling ────────────────────────────


@pytest.mark.parametrize("body, ref", [
    # GitHub Issues: the factory's lead and its closing line, or a person's own closing keyword
    ("Automated by BeeverForge for #12.\n\nCloses #12", "12"),
    ("Fixes a typo.\n\nfixes: #31", "31"),
    ("resolves acme/api#4", "acme/api#4"),
    # Jira: the factory names the card in words, with the board and the tracker's own link
    ("Automated by BeeverForge for card PROJ-12 on the acme board — https://x.atlassian.net/"
     "browse/PROJ-12", "PROJ-12"),
    # Azure Boards over Azure Repos: the organisation's own `#1234`, with no closing word
    ("Automated by BeeverForge for #1234.", "1234"),
    # a file board over a hosted forge: its number in words, never a `#` the forge would link
    ("Automated by BeeverForge for card 7 on the acme board.", "7"),
    # a commit trailer copied into the description
    ("Some change.\n\nCard: OPS-3", "OPS-3"),
])
def test_the_work_item_is_read_from_the_change_requests_text(body, ref):
    assert closed_work_item(body) == ref


@pytest.mark.parametrize("body", ["", "Refactor the loader.", "See #12 for context.",
                                  "Mentions card 7 in passing."])
def test_a_change_request_that_names_no_work_item_has_none(body):
    assert closed_work_item(body) is None


def test_a_change_request_without_a_work_item_publishes_no_such_field():
    cr = ChangeRequest(ref="5", merged_at=MERGED, work_item="", updated_at=UPDATED)

    assert cr.published() == {"ref": "5", "merged_at": MERGED}


def test_the_update_stamp_is_never_published():
    release = Release(ref="v1.2.0", cut_at=MERGED, version="1.2.0", updated_at=UPDATED)

    assert release.published() == {"ref": "v1.2.0", "cut_at": MERGED, "version": "1.2.0"}


# ── GitHub ───────────────────────────────────────────────────────────────────────────────────────


class _Gh:
    def __init__(self, pages: list[dict], *, fails: bool = False) -> None:
        self.pages = pages
        self.fails = fails
        self.calls: list[list[str]] = []

    def __call__(self, args, timeout=60, *, stdin=None):
        self.calls.append(list(args))
        if self.fails:
            return subprocess.CompletedProcess(args, 1, "", "HTTP 502")
        return subprocess.CompletedProcess(args, 0, json.dumps(self.pages[len(self.calls) - 1]),
                                           "")

    def var(self, call: int, name: str) -> str | None:
        args = self.calls[call]
        for i, a in enumerate(args):
            if a in ("-f", "-F") and args[i + 1].startswith(f"{name}="):
                return args[i + 1].split("=", 1)[1]
        return None


def _pr(number, *, body="", merged=MERGED, updated=UPDATED):
    return {"number": number, "mergedAt": merged, "updatedAt": updated, "body": body}


def _prs(nodes, *, more=False, cursor=None):
    return {"data": {"repository": {"pullRequests": {
        "pageInfo": {"hasNextPage": more, "endCursor": cursor}, "nodes": nodes}}}}


def _rel(tag, *, draft=False, published=MERGED, created=UPDATED):
    return {"tagName": tag, "isDraft": draft, "publishedAt": None if draft else published,
            "createdAt": created}


def _rels(nodes, *, more=False, cursor=None):
    return {"data": {"repository": {"releases": {
        "pageInfo": {"hasNextPage": more, "endCursor": cursor}, "nodes": nodes}}}}


@pytest.fixture
def github(monkeypatch):
    from beeverforge.adapters.forge.github import GitHubForge

    forge = GitHubForge("acme/web", token="t")

    def _with(fake):
        monkeypatch.setattr(forge, "_gh", fake)
        return forge
    return _with


def test_github_yields_each_merged_change_request_from_one_graphql_page(github):
    fake = _Gh([_prs([
        _pr(40, body="Automated by BeeverForge for #12.\n\nCloses #12"),
        _pr(39, body="Automated by BeeverForge for card PROJ-7 on the acme board."),
        _pr(38, body="A person's own change."),
    ], more=True, cursor="Y3I6Mw==")])
    forge = github(fake)

    page = forge.merged_change_requests(page_size=3)

    assert isinstance(forge, ChangeRequestsReadable)
    assert page.cursor == "Y3I6Mw=="
    assert page.items == [
        ChangeRequest(ref="40", merged_at=MERGED, work_item="12", updated_at=UPDATED),
        ChangeRequest(ref="39", merged_at=MERGED, work_item="PROJ-7", updated_at=UPDATED),
        ChangeRequest(ref="38", merged_at=MERGED, updated_at=UPDATED),
    ]
    query = fake.var(0, "query")
    assert "MERGED" in query and "UPDATED_AT" in query and "DESC" in query
    assert fake.var(0, "first") == "3"


def test_github_follows_the_cursor_and_stops_at_the_watermark(github):
    fake = _Gh([_prs([_pr(9, updated="2026-03-05T00:00:00Z"),
                      _pr(8, updated="2026-03-01T00:00:00Z"),
                      _pr(7, updated="2026-02-01T00:00:00Z")], more=True, cursor="next")])
    forge = github(fake)

    page = forge.merged_change_requests(updated_since="2026-03-01T00:00:00Z", cursor="abc")

    assert fake.var(0, "after") == "abc"
    # updated before the watermark: not this pass's, and nothing after it is either
    assert [c.ref for c in page.items] == ["9", "8"]
    assert page.cursor == ""


def test_github_a_change_request_page_that_could_not_be_read_is_none_never_empty(github):
    assert github(_Gh([], fails=True)).merged_change_requests() is None
    assert github(_Gh([{"errors": [{"message": "boom"}]}])).merged_change_requests() is None


def test_github_a_repository_with_no_merges_is_an_empty_page(github):
    assert github(_Gh([_prs([])])).merged_change_requests() == ChangeRequestPage()


def test_github_yields_each_cut_release_with_its_version(github):
    fake = _Gh([_rels([_rel("v1.2.0"), _rel("v1.3.0-rc.1", draft=True), _rel("2026.03")],
                      more=True, cursor="cmVs")])
    forge = github(fake)

    page = forge.cut_releases(page_size=3)

    assert isinstance(forge, ReleasesReadable)
    assert page.cursor == "cmVs"
    # a draft was never cut: it is not a release yet
    assert page.items == [
        Release(ref="v1.2.0", cut_at=MERGED, version="1.2.0", updated_at=UPDATED),
        Release(ref="2026.03", cut_at=MERGED, version="2026.03", updated_at=UPDATED),
    ]
    query = fake.var(0, "query")
    assert "releases" in query and "CREATED_AT" in query and "DESC" in query


def test_github_holds_the_pass_at_the_oldest_draft_it_met(github):
    """A draft is not cut yet, and it keeps its creation moment when it is published later: the
    page says to hold the pass's watermark at the oldest draft it met, so the next pass reads that
    far back again and finds it once it is published."""
    fake = _Gh([_rels([_rel("v2.0.0", created="2026-03-05T00:00:00Z"),
                       _rel("v2.1.0-draft", draft=True, created="2026-03-03T00:00:00Z"),
                       _rel("v1.9.0-draft", draft=True, created="2026-03-02T00:00:00Z")])])

    page = github(fake).cut_releases()

    assert [r.ref for r in page.items] == ["v2.0.0"]
    assert page.hold == "2026-03-02T00:00:00Z"


def test_github_a_page_without_a_draft_holds_nothing(github):
    assert github(_Gh([_rels([_rel("v1.0.0")])])).cut_releases().hold == ""


def test_github_a_release_page_that_could_not_be_read_is_none_never_empty(github):
    assert github(_Gh([], fails=True)).cut_releases() is None


def test_github_declares_what_a_page_costs_in_graphql_points():
    """GitHub charges a GraphQL request by the nodes it may return: `first` over 100, rounded up,
    for each connection. Both reads ask one connection of at most 100 nodes with no connection
    nested inside it, so a page costs ONE point — declared, and held to the queries."""
    from beeverforge.adapters.forge import github

    assert github.GitHubForge.delivery_page_cost == 1
    for query in (github._MERGED_QUERY, github._RELEASES_QUERY):
        assert len(re.findall(r"(?<![$\w])first:", query)) == 1, (
            "a nested connection costs more than a point a page")


def test_github_spends_the_budget_its_credential_reports(github, monkeypatch):
    from beeverforge.adapters.tracker import github_project

    seen = []
    monkeypatch.setattr(github_project, "github_rate", lambda token=None: seen.append(token) or
                        Budget(remaining=40, limit=5000, floor=10, vendor="github"))

    assert github(_Gh([])).budget().remaining == 40
    assert seen == ["t"]


# ── Azure Repos, under Azure Boards ──────────────────────────────────────────────────────────────


class _Ado:
    """Azure Repos' completed pull requests, filtered by `minTime`/`maxTime` on the closing moment
    (both inclusive), `$top` and `$skip` a page — IN THE SERVER'S OWN ORDER, which the API does not
    document: newest-closed first by default, newest-CREATED first (by id) with `by_id`, so the
    adapter is held to read every pull request whichever order the service answers in."""

    def __init__(self, rows: list[dict], *, fails: bool = False, by_id: bool = False) -> None:
        self.rows, self.fails, self.by_id = rows, fails, by_id
        self.asked: list[tuple[str, dict]] = []

    def call(self, method, path, *, body=None, params=None, **_kw):
        if self.fails:
            raise RuntimeError("azure answered 503")
        params = dict(params or {})
        self.asked.append((path, params))
        lo, hi = params.get("searchCriteria.minTime"), params.get("searchCriteria.maxTime")
        key = ((lambda r: r["pullRequestId"]) if self.by_id
               else (lambda r: (r["closedDate"], r["pullRequestId"])))
        rows = sorted((r for r in self.rows if (not lo or r["closedDate"] >= lo)
                       and (not hi or r["closedDate"] <= hi)), key=key, reverse=True)
        skip = int(params.get("$skip") or 0)
        return {"value": rows[skip:skip + int(params["$top"])]}


def _ado_pr(number, *, closed=None, description=""):
    return {"pullRequestId": number, "status": "completed",
            "closedDate": closed or f"2026-03-01T00:00:{number:02d}Z", "description": description}


#: The moment a pass's window closes at: every pull request in these tests closed before it.
NOW = "2026-03-10T00:00:00Z"


def _azure(rows, **kw):
    from datetime import datetime

    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    forge = AzureReposForge("web", organization="o", project="p", token="t")
    fake = _Ado(rows, **kw)
    forge._client = lambda: fake
    forge.clock = lambda: datetime.fromisoformat(NOW)
    return forge, fake


def _whole_pass(forge, *, page_size=2, since=""):
    out, cursor = [], ""
    while True:
        page = forge.merged_change_requests(updated_since=since, cursor=cursor,
                                            page_size=page_size)
        out += [c.ref for c in page.items]
        cursor = page.cursor
        if not cursor:
            return out


def test_azure_yields_each_completed_pull_request_a_page_at_a_time():
    forge, fake = _azure([_ado_pr(30, description="Automated by BeeverForge for #1234."),
                          _ado_pr(29), _ado_pr(28)])

    page = forge.merged_change_requests(page_size=2)

    assert isinstance(forge, ChangeRequestsReadable)
    assert page.items == [
        ChangeRequest(ref="30", merged_at="2026-03-01T00:00:30Z", work_item="1234",
                      updated_at="2026-03-01T00:00:30Z"),
        ChangeRequest(ref="29", merged_at="2026-03-01T00:00:29Z",
                      updated_at="2026-03-01T00:00:29Z"),
    ]
    assert page.cursor
    path, params = fake.asked[0]
    assert path == "git/repositories/web/pullrequests"
    assert params["searchCriteria.status"] == "completed"
    assert params["searchCriteria.queryTimeRangeType"] == "closed"

    rest = forge.merged_change_requests(cursor=page.cursor, page_size=2)

    assert [c.ref for c in rest.items] == ["28"] and rest.cursor == ""


@pytest.mark.parametrize("by_id", [False, True], ids=["newest closed first", "newest id first"])
def test_azure_reads_every_pull_request_once_whatever_order_the_service_answers_in(by_id):
    """The API does not document the order it lists completed pull requests in. The pass pages
    through ONE FIXED SET, every pull request closed in [watermark, the pass's start], in the
    server's own order — so no order the service may answer in can leave one out."""
    rows = [_ado_pr(n, closed=f"2026-03-0{1 + (n * 7) % 8}T00:00:{n:02d}Z") for n in range(1, 9)]
    forge, _ = _azure(rows, by_id=by_id)

    read = _whole_pass(forge, page_size=3)

    assert sorted(read, key=int) == [str(n) for n in range(1, 9)]
    assert len(read) == 8, "each pull request is read exactly once"


def test_azure_a_pull_request_completed_mid_pass_shifts_no_page_and_is_read_next_pass():
    from datetime import datetime

    forge, fake = _azure([_ado_pr(n) for n in (30, 29, 28, 27)], by_id=True)
    first = forge.merged_change_requests(page_size=2)

    fake.rows.append(_ado_pr(31, closed="2026-03-10T00:00:05Z"))   # after the pass's window
    rest = _whole_pass_from(forge, first.cursor)

    assert [c.ref for c in first.items] + rest == ["30", "29", "28", "27"]
    forge.clock = lambda: datetime.fromisoformat("2026-03-11T00:00:00Z")
    assert _whole_pass(forge, since=NOW) == ["31"], "the next pass's window holds it"


def _whole_pass_from(forge, cursor):
    out = []
    while cursor:
        page = forge.merged_change_requests(cursor=cursor, page_size=2)
        out += [c.ref for c in page.items]
        cursor = page.cursor
    return out


def test_azure_a_cursor_it_did_not_write_is_unreadable():
    forge, _ = _azure([_ado_pr(1)])

    assert forge.merged_change_requests(cursor="not-a-cursor") is None


def test_azure_follows_the_watermark():
    forge, fake = _azure([_ado_pr(30)])

    forge.merged_change_requests(updated_since="2026-03-01T00:00:00Z")

    assert fake.asked[0][1]["searchCriteria.minTime"] == "2026-03-01T00:00:00Z"


def test_azure_a_page_that_could_not_be_read_is_none_never_empty():
    forge, _ = _azure([], fails=True)

    assert forge.merged_change_requests() is None


def test_azure_repos_keeps_no_release_to_read_and_reports_no_budget():
    forge, _ = _azure([])

    assert not isinstance(forge, ReleasesReadable)
    assert forge.budget() == NOT_REPORTED


# ── the local forge, behind a file board ─────────────────────────────────────────────────────────


def test_the_local_forge_offers_neither_read(tmp_path):
    from beeverforge.adapters.forge.local import LocalForge

    forge = LocalForge("acme", str(tmp_path), db_path=tmp_path / "board.db")

    assert not isinstance(forge, ChangeRequestsReadable)
    assert not isinstance(forge, ReleasesReadable)


def test_the_pages_are_what_the_ports_say():
    assert ChangeRequestPage().items == [] and ChangeRequestPage().cursor == ""
    assert ReleasePage().items == [] and ReleasePage().cursor == ""
