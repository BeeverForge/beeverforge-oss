"""The release a work item is planned for, as each tracker says it (#984): GitHub's milestone, the
first of Jira's fix versions, Azure Boards' iteration path. Absent, never blank, when the tracker
plans the item for none; and each adapter asks its vendor for the field."""

from __future__ import annotations

import json
import subprocess

from beeverforge.adapters.tracker.base import WorkItem

WHEN = "2026-03-01T00:00:00Z"


def _releases(page) -> dict[str, str | None]:
    return {item.ref: item.release for item in page.items}


def test_a_blank_release_is_absent():
    assert WorkItem(ref="1", state="open", release="  ").release is None


def test_github_says_the_milestone(monkeypatch):
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker

    def node(number, milestone):
        return {"number": number, "state": "OPEN", "createdAt": WHEN, "updatedAt": WHEN,
                "labels": {"nodes": []}, "milestone": milestone}

    asked: list[str] = []

    def gh(args, timeout=60, *, stdin=None):
        asked.append(" ".join(args))
        return subprocess.CompletedProcess(args, 0, json.dumps({"data": {"repository": {"issues": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [node(2, {"title": "v2.0"}), node(1, None)]}}}}), "")

    tracker = GitHubIssuesTracker("acme/web", token="t")
    monkeypatch.setattr(tracker, "_gh", gh)

    assert _releases(tracker.work_items()) == {"2": "v2.0", "1": None}
    assert "milestone { title }" in asked[0]


def test_jira_says_the_first_fix_version(monkeypatch):
    from beeverforge.adapters.tracker.jira import JiraTracker

    def issue(key, versions):
        return {"key": key, "fields": {
            "status": {"name": "Doing", "statusCategory": {"key": "indeterminate"}},
            "created": WHEN, "updated": WHEN, "fixVersions": versions}}

    asked: list[list[str]] = []

    def call(method, path, payload=None, **_kw):
        asked.append(payload["fields"])
        return {"issues": [issue("DAR-3", [{"name": "v2.0"}, {"name": "v3.0"}]),
                           issue("DAR-2", []), issue("DAR-1", None)], "isLast": True}

    tracker = JiraTracker(site="https://x.atlassian.net", project_key="DAR", email="e@x", token="t")
    monkeypatch.setattr(tracker, "_call", call)

    assert _releases(tracker.work_items()) == {"DAR-3": "v2.0", "DAR-2": None, "DAR-1": None}
    assert "fixVersions" in asked[0]


def test_azure_says_the_iteration_and_an_item_on_the_root_is_planned_for_none():
    from beeverforge.adapters.tracker.azure_devops import AzureBoardsTracker

    asked: list[str] = []

    class Client:
        def call(self, method, path, **_kw):
            return {"workItems": [{"id": 3}, {"id": 2}, {"id": 1}]}

        def values(self, path, params=None, **_kw):
            if path.startswith("wit/workitemtypes/"):
                return [{"name": "Doing", "category": "InProgress"}]
            asked.append(params["fields"])
            return [{"id": n, "fields": {
                "System.Id": n, "System.State": "Doing", "System.WorkItemType": "Issue",
                "System.ChangedDate": WHEN, **({"System.IterationPath": path} if path else {})}}
                for n, path in ((3, "Factory\\Release 2"), (2, "Factory"), (1, None))]

    tracker = AzureBoardsTracker(organization="acme-ai", project="factory", client=Client())

    assert _releases(tracker.work_items()) == {"3": "Factory\\Release 2", "2": None, "1": None}
    assert "System.IterationPath" in asked[0]
