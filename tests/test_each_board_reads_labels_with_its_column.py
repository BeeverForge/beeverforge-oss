"""Each board row answers its pickup column WITH each card's labels, in the read that lists it.

`pickup_priority` orders the queue by label, and the labels must come from the read that lists
the column — never one call per card, which is the cost this codebase has paid for twice on the
GitHub board (303 points a read, 2026-07-28 and 2026-08-14) and once more in board metadata. Each
row is driven against its recorded fake, the way its own adapter tests drive it:

  * GitHub Projects: the issue's labels, in the same paged GraphQL query; the query's cost stays
    one point a page however many cards the page holds;
  * Jira: the issue's `labels` field, in the same search;
  * Azure DevOps: the work item's `System.Tags`, `; `-separated, read for the whole column in one
    batch beside the WIQL query (the query answers ids only);
  * the local board: its `labels` table, joined into the column query;
  * the testing double the poller is driven with in the suite.

The plain read, `items_in_status`, is unchanged on every row: with the setting empty the forge
sees exactly the calls it saw before.
"""

from __future__ import annotations

import math
import re

import pytest

from tests.test_a_jira_project_is_a_board import _FakeJira
from tests.test_the_ado_board import _board as _ado_board
from tests.test_the_ado_board import world  # noqa: F401 — the recorder's fixture

# ── the port's default: a row that cannot say keeps today's queue ──────────────────────────────


def test_a_board_that_reads_no_labels_still_answers_its_queue_with_none():
    from beeverforge.adapters.board.base import items_with_labels

    class _Plain:
        def items_in_status(self, status):
            return ["7", "8"]

    assert items_with_labels(_Plain(), "TO-DO") == [("7", []), ("8", [])]


# ── GitHub Projects ─────────────────────────────────────────────────────────────────────────────

def _gh_page(cards, *, cursor=None, more=False):
    """One page of the board's GraphQL answer — the recorded shape, trimmed to what is read."""
    return {"data": {"organization": {"projectV2": {
        "id": "PVT_kw",
        "field": {"id": "PVTSSF_x", "options": [{"id": "o1", "name": "Backlog"},
                                                {"id": "o2", "name": "TO-DO"}]},
        "items": {
            "pageInfo": {"hasNextPage": more, "endCursor": cursor},
            "nodes": [{"id": f"PVTI_{n}",
                       "content": {"number": n, "repository": {"nameWithOwner": "acme/web"},
                                   **({"labels": {"nodes": [{"name": x} for x in labels]}}
                                      if labels is not None else {})},
                       "fieldValueByName": {"name": status}}
                      for n, status, labels in cards]}}}}}


def _gh_board(monkeypatch, pages_for):
    from beeverforge.adapters.tracker import github_project as gp

    sent: list[str] = []

    def fake(args, token=None):
        query = next(a for a in args if a.startswith("query="))[len("query="):]
        sent.append(query)
        cursor = next((a[len("cursor="):] for a in args if a.startswith("cursor=")), None)
        return pages_for(query, cursor)

    monkeypatch.setattr(gp, "_gh_json", fake)
    return gp.GitHubProjectBoard(owner="acme", number="1", token="t",
                                 default_repo="acme/web"), sent


def test_the_github_board_reads_each_issues_labels_in_the_column_query(monkeypatch):
    def pages(query, cursor):
        wants = "labels" in query
        return _gh_page([(1, "TO-DO", [] if wants else None),
                         (2, "Backlog", ["urgent"] if wants else None),
                         (3, "TO-DO", ["Urgent", "bug"] if wants else None)])

    board, sent = _gh_board(monkeypatch, pages)

    assert board.items_in_status_with_labels("TO-DO") == [("1", []), ("3", ["Urgent", "bug"])]
    assert len(sent) == 1 and "labels(first:" in sent[0], sent


def test_the_plain_github_queue_read_is_the_query_it_always_was(monkeypatch):
    board, sent = _gh_board(monkeypatch, lambda q, c: _gh_page([(1, "TO-DO", None)]))

    assert board.items_in_status("TO-DO") == ["1"]
    assert len(sent) == 1 and "labels" not in sent[0], "the plain read now pays for labels"


def _points(query: str) -> int:
    """GitHub's documented GraphQL rate-limit cost of one call: the requests each connection
    needs (`first:` of the parent × one request per connection, summed over the tree), divided
    by 100 and rounded, never under one. Only the two connections this query nests are counted —
    the items of the page and each item's labels."""
    items = int(re.search(r"items\(first:(\d+)", query).group(1))
    requests = 1  # the items connection itself
    if re.search(r"labels\(first:\d+", query):
        requests += items  # one labels connection per item of the page
    return max(1, round(requests / 100))


@pytest.mark.parametrize("cards", [1, 100, 250])
def test_the_labelled_column_read_costs_no_more_per_card(monkeypatch, cards):
    """#728's rule, held at the query: the labelled read is still one call per 100 cards, and
    each call still costs one point — the labels ride in the page, never a call per card."""
    numbers = list(range(1, cards + 1))

    def pages(query, cursor):
        start = int(cursor or 0)
        chunk = numbers[start:start + 100]
        more = start + 100 < len(numbers)
        return _gh_page([(n, "TO-DO", ["urgent"]) for n in chunk],
                        cursor=str(start + 100) if more else None, more=more)

    board, sent = _gh_board(monkeypatch, pages)

    assert len(board.items_in_status_with_labels("TO-DO")) == cards
    assert len(sent) == math.ceil(cards / 100), f"{len(sent)} calls for {cards} cards"
    assert all(_points(q) == 1 for q in sent), [_points(q) for q in sent]


# ── Jira ────────────────────────────────────────────────────────────────────────────────────────

def test_the_jira_board_reads_each_issues_labels_in_the_same_search():
    from beeverforge.adapters.board.jira import JiraProjectBoard

    jira = _FakeJira({"search/jql": {"isLast": True, "issues": [
        {"key": "DAR-9", "fields": {"status": {"name": "TO-DO"}, "labels": ["urgent"]}},
        {"key": "DAR-2", "fields": {"status": {"name": "TO-DO"}}},
    ]}})

    assert JiraProjectBoard(jira).items_in_status_with_labels("TO-DO") == [
        ("DAR-9", ["urgent"]), ("DAR-2", [])]
    assert len(jira.calls) == 1 and "labels" in jira.calls[0][1], jira.calls


def test_the_plain_jira_queue_read_asks_for_the_status_alone():
    from beeverforge.adapters.board.jira import JiraProjectBoard

    jira = _FakeJira({"search/jql": {"isLast": True, "issues": [
        {"key": "DAR-9", "fields": {"status": {"name": "TO-DO"}}}]}})

    assert JiraProjectBoard(jira).items_in_status("TO-DO") == ["DAR-9"]
    assert "fields=status&" in jira.calls[0][1] or jira.calls[0][1].endswith("fields=status"), (
        jira.calls)


# ── Azure DevOps ────────────────────────────────────────────────────────────────────────────────

def test_the_azure_board_reads_the_columns_tags_in_one_batch(world):  # noqa: F811
    w = world(by_column={"To Do": [3, 5, 8]}, tags_of={"3": "urgent; Bug", "8": "docs"})

    got = _ado_board(board="Issues").items_in_status_with_labels("To Do")

    assert got == [("3", ["urgent", "Bug"]), ("5", []), ("8", ["docs"])]
    batches = w.sent("GET", "wit/workitems")
    assert len(batches) == 1 and "System.Tags" in batches[0].params["fields"], batches
    assert not [c for c in w.calls if c.path.startswith("wit/workitems/")], "a read per card"


def test_the_azure_board_keeps_its_queue_when_the_tags_cannot_be_read(world, caplog):  # noqa: F811
    from beeverforge.adapters.azure_devops import AzureDevOpsError

    w = world(by_column={"To Do": [3, 5]})
    real = w._answer

    def no_batch(call):
        if call.path == "wit/workitems":
            w.calls.append(call)
            raise AzureDevOpsError("GET wit/workitems → 503 Service Unavailable")
        return real(call)

    w._answer = no_batch
    with caplog.at_level("WARNING"):
        got = _ado_board(board="Issues").items_in_status_with_labels("To Do")

    assert got == [("3", []), ("5", [])], "an unreadable tag set emptied the queue"
    assert "tags" in caplog.text


def test_the_plain_azure_queue_read_makes_no_batch_read(world):  # noqa: F811
    w = world(by_column={"To Do": [3]})

    assert _ado_board(board="Issues").items_in_status("To Do") == ["3"]
    assert not w.sent("GET", "wit/workitems"), "the plain read now pays for tags"


# ── the local board ─────────────────────────────────────────────────────────────────────────────

def test_the_local_board_joins_its_labels_into_the_column_query(monkeypatch, tmp_path):
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    ProjectRegistry().add(Project(name="acme", repo_path=str(tmp_path),
                                  tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = ProjectRegistry().get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    tracker, board = build_tracker(project), build_board(project)
    queue = board.pickup_column()
    for title, labels in (("One", ["bug", "Urgent"]), ("Two", []), ("Three", ["docs"])):
        ref = tracker.create_ticket(title=title, body="x")
        for label in labels:
            tracker.add_label(ref, label)
        board.set_column(issue=ref.lstrip("#"), issue_url="", name=queue)

    got = board.items_in_status_with_labels(queue)

    assert [ref for ref, _ in got] == board.items_in_status(queue) == ["1", "2", "3"]
    assert {ref: sorted(labels) for ref, labels in got} == {
        "1": ["Urgent", "bug"], "2": [], "3": ["docs"]}


# ── the testing double ──────────────────────────────────────────────────────────────────────────

def test_the_in_memory_board_answers_its_labels_too():
    from beeverforge.testing.local_flow import InMemoryTracker

    double = InMemoryTracker()
    double.create("One", column="TO-DO")
    second = double.create("Two", column="TO-DO")
    double.create("Three", column="Backlog")
    double.add_label(second, "urgent")

    assert double.items_in_status_with_labels("TO-DO") == [("101", []), ("102", ["urgent"])]
    assert double.get_ticket(second).labels == ["urgent"]
