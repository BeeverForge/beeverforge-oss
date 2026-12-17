"""Who completed, abandoned or closed a pull request by hand is named, as its forge records it.

SEEN ON A DEPLOYMENT: a pull request on Azure Repos was completed by hand while its job waited,
and the job's note said it was merged "by an account the forge does not name". The pull request
itself named that account in `closedBy`. The project-wide read the adapter made answered no name.

THE RULE, on each forge:
  * Azure Repos: `closedBy`, from the project-wide read and, when that names nobody, from the
    pull request read in its own repository. For a completion nothing else names, the account
    that set its auto-complete. A read that still names nobody is said in the log by name;
  * GitHub: who merged it (`mergedBy`); for one closed without merging, the actor of its `closed`
    event — the pull request itself has no such field.
"""

from __future__ import annotations

import json
import logging
import subprocess

import pytest

PR = "https://dev.azure.com/acme/podbeam/_git/web/pullrequest/12"
GH_PR = "https://github.com/acme/podbeam/pull/7"
REPO = {"id": "r-1", "name": "web", "project": {"name": "podbeam"}}


def _ado(monkeypatch, first: dict, by_repository: dict | None = None):
    """An Azure Repos adapter whose project-wide read answers `first` and whose read in the pull
    request's own repository answers `by_repository`; the routes asked are kept."""
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    asked: list[str] = []

    class Client:
        def call(self, method, route, **_kw):
            asked.append(route)
            if route.startswith("git/repositories/"):
                if by_repository is None:
                    raise RuntimeError("404")
                return by_repository
            return first

    forge = object.__new__(AzureReposForge)
    forge.organization, forge.project, forge.repo = "acme", "podbeam", "web"
    monkeypatch.setattr(AzureReposForge, "_client_for", lambda self, repo: Client())
    monkeypatch.setattr(AzureReposForge, "_client", lambda self: Client())
    return forge, asked


def test_THE_DEFECT_a_completion_the_project_wide_read_does_not_name_is_read_in_its_repository(
        monkeypatch):
    forge, asked = _ado(monkeypatch, {"status": "completed", "repository": REPO},
                        {"status": "completed", "repository": REPO,
                         "closedBy": {"displayName": "Rui Costa", "uniqueName": "rui@podbeam"}})

    assert forge.pr_ended_by(pr=PR) == "Rui Costa"
    assert asked == ["git/pullrequests/12", "git/repositories/r-1/pullrequests/12"], asked


def test_a_completion_named_by_the_first_read_asks_nothing_more(monkeypatch):
    forge, asked = _ado(monkeypatch, {"status": "completed", "repository": REPO,
                                      "closedBy": {"displayName": "Rui Costa"}})

    assert forge.pr_ended_by(pr=PR) == "Rui Costa" and asked == ["git/pullrequests/12"]


def test_a_completion_nothing_else_names_is_named_by_who_set_its_auto_complete(monkeypatch):
    forge, _asked = _ado(monkeypatch, {"status": "completed", "repository": REPO,
                                       "autoCompleteSetBy": {"displayName": "Ana Lima"}},
                         {"status": "completed", "repository": REPO})

    assert forge.pr_ended_by(pr=PR) == "Ana Lima"


def test_an_abandonment_is_never_named_by_an_auto_complete(monkeypatch):
    forge, _asked = _ado(monkeypatch, {"status": "abandoned", "repository": REPO,
                                       "autoCompleteSetBy": {"displayName": "Ana Lima"}},
                         {"status": "abandoned", "repository": REPO})

    assert forge.pr_ended_by(pr=PR) == ""


def test_a_pull_request_nobody_is_named_for_is_said_in_the_log(monkeypatch, caplog):
    forge, _asked = _ado(monkeypatch, {"status": "completed", "repository": REPO}, None)

    with caplog.at_level(logging.INFO):
        assert forge.pr_ended_by(pr=PR) == ""

    assert "BEEVERFORGE_PR_ENDED_BY_UNNAMED" in caplog.text


def test_an_active_pull_request_is_ended_by_nobody(monkeypatch):
    forge, asked = _ado(monkeypatch, {"status": "active", "repository": REPO,
                                      "closedBy": {"displayName": "Rui Costa"}})

    assert forge.pr_ended_by(pr=PR) == "" and asked == ["git/pullrequests/12"]


# ── GitHub ─────────────────────────────────────────────────────────────────────────────────────

def _github(monkeypatch, *, merged_by: str, events: list | None):
    from beeverforge.adapters.forge.github import GitHubForge

    asked: list[list[str]] = []

    def gh(self, args, *a, **k):
        asked.append(list(args))
        if args[:2] == ["pr", "view"]:
            said = {"mergedBy": {"login": merged_by} if merged_by else None}
            return subprocess.CompletedProcess(["gh", *args], 0, json.dumps(said), "")
        if args[0] == "api" and events is not None:
            return subprocess.CompletedProcess(["gh", *args], 0, json.dumps(events), "")
        return subprocess.CompletedProcess(["gh", *args], 1, "", "gh: Not Found (HTTP 404)")

    monkeypatch.setattr(GitHubForge, "_gh", gh)
    return GitHubForge("acme/podbeam", token="t"), asked


def test_github_names_who_closed_a_pull_request_without_merging_it(monkeypatch):
    forge, asked = _github(monkeypatch, merged_by="", events=[
        {"event": "labeled", "actor": {"login": "beever-bot"}},
        {"event": "closed", "actor": {"login": "rui-costa"}},
    ])

    assert forge.pr_ended_by(pr=GH_PR) == "rui-costa"
    assert any(a[:2] == ["api", "repos/acme/podbeam/issues/7/events"] or
               (a[0] == "api" and "repos/acme/podbeam/issues/7/events" in a[1]) for a in asked), (
        asked)


def test_github_names_the_last_close_of_one_closed_twice(monkeypatch):
    forge, _asked = _github(monkeypatch, merged_by="", events=[
        {"event": "closed", "actor": {"login": "ana-lima"}},
        {"event": "reopened", "actor": {"login": "ana-lima"}},
        {"event": "closed", "actor": {"login": "rui-costa"}},
    ])

    assert forge.pr_ended_by(pr=GH_PR) == "rui-costa"


@pytest.mark.parametrize("events", [None, []])
def test_github_says_nobody_when_its_events_do_not_name_a_close(monkeypatch, events):
    forge, _asked = _github(monkeypatch, merged_by="", events=events)

    assert forge.pr_ended_by(pr=GH_PR) == ""


def test_github_names_who_merged_it_and_reads_no_events(monkeypatch):
    forge, asked = _github(monkeypatch, merged_by="rui-costa", events=[])

    assert forge.pr_ended_by(pr=GH_PR) == "rui-costa"
    assert all(a[0] != "api" for a in asked), asked
