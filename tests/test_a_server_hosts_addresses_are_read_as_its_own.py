"""An address on this deployment's GitHub is read as its own, whatever the host (#163, #533).

WHAT HAPPENED on a GitHub Enterprise Server. Three patterns said `github.com`:

  the checks   no red check's link was a workflow run, so `failed_ci_logs` answered "" and
               `rerun_failed` answered `[]`: a red build was neither repaired nor run again (#163)
  the board    `_content_id` refused the issue's own address, so a card was filed and never placed:
               it sat in no column and could not reach Done (#533)
  the pull     a pull request's address named no repository, so an act composed as a REST path
  request      went to the same number in the project's default repository

`gh` is a stand-in that answers what the code asks; what a real Server answers is not proven here.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.tracker.github import GitHubIssuesTracker
from beeverforge.adapters.tracker.github_project import GitHubProjectBoard
from beeverforge.contracts import JobState

SERVER = "github.example.com"
LOG = "E   assert 1 == 2"


@pytest.fixture(params=["github.com", SERVER])
def host(request, monkeypatch):
    """The deployment's host, and every claim below made of both."""
    monkeypatch.delenv("GITHUB_HOST", raising=False)
    monkeypatch.delenv("GH_HOST", raising=False)
    if request.param != "github.com":
        monkeypatch.setenv("GH_HOST", request.param)
    return request.param


def _another(host: str) -> str:
    return SERVER if host == "github.com" else "github.com"


# ── the checks (#163) ───────────────────────────────────────────────────────────────────────────

def _forge(monkeypatch, link: str) -> GitHubForge:
    """A forge whose pull request has one required workflow check, red, linking to `link`."""
    forge = GitHubForge("acme/shop")
    forge.calls = []
    row = {"name": "build", "bucket": "fail", "state": "FAILURE", "workflow": "ci", "link": link}

    def gh(args, timeout=120, *, stdin=None):
        forge.calls.append(list(args))
        said = LOG if args[:2] == ["run", "view"] else (
            json.dumps([row]) if args[:2] == ["pr", "checks"] else "")
        return subprocess.CompletedProcess(["gh", *args], 0, said, "")

    monkeypatch.setattr(forge, "_gh", gh)
    return forge


def test_a_red_runs_log_is_read_and_its_jobs_run_again(monkeypatch, host):
    pr = f"https://{host}/acme/shop/pull/2"
    forge = _forge(monkeypatch, f"https://{host}/acme/shop/actions/runs/11/job/7")

    assert LOG in forge.failed_ci_logs(pr=pr)
    assert list(forge.rerun_failed(pr=pr)) == ["build"]
    assert ["run", "rerun", "11", "--failed", "--repo", "acme/shop"] in forge.calls


def test_a_review_check_is_run_again_through_the_run_its_status_links_to(monkeypatch, host):
    pr = f"https://{host}/acme/shop/pull/2"
    forge = _forge(monkeypatch, f"https://{host}/acme/shop/actions/runs/11")

    assert list(forge.rerun_check(pr=pr, name="build")) == ["build"]
    assert ["run", "rerun", "11", "--repo", "acme/shop"] in forge.calls


def test_a_run_on_another_host_is_neither_read_nor_run_again(monkeypatch, host):
    """Its number is a run of this host's too, and not the one that failed."""
    pr = f"https://{host}/acme/shop/pull/2"
    forge = _forge(monkeypatch, f"https://{_another(host)}/acme/shop/actions/runs/11/job/7")

    assert forge.failed_ci_logs(pr=pr) == ""
    assert list(forge.rerun_failed(pr=pr)) == []
    assert list(forge.rerun_check(pr=pr, name="build")) == []
    assert not [c for c in forge.calls if c[0] == "run"]


@pytest.mark.parametrize("link", ["https://{host}.example.net/acme/shop/actions/runs/11",
                                  "https://example.net/{host}/acme/shop/actions/runs/11",
                                  "https://not{host}/acme/shop/actions/runs/11"])
def test_a_host_that_only_looks_like_it_is_another_host(monkeypatch, host, link):
    forge = _forge(monkeypatch, link.format(host=host))

    assert forge.failed_ci_logs(pr=f"https://{host}/acme/shop/pull/2") == ""


def test_a_pull_request_of_another_repository_is_acted_on_there(monkeypatch, host):
    forge = _forge(monkeypatch, "")
    pr = f"https://{host}/acme/api/pull/9"

    forge.update_branch(pr=pr)

    assert forge.calls == [["api", "--method", "PUT", "repos/acme/api/pulls/9/update-branch"]]
    assert forge.file_link(path="docs/a.md", commit="abc", pr=pr) == (
        f"https://{host}/acme/api/blob/abc/docs/a.md")
    assert forge.file_link(path="docs/a.md", commit="abc", pr="9") == (
        f"https://{host}/acme/shop/blob/abc/docs/a.md")


def test_the_declared_checks_are_read_from_the_pull_requests_repository(monkeypatch, host):
    from beeverforge.runtime.temporal import activities

    read: list[str] = []
    monkeypatch.setattr(activities, "_forge_for", lambda _project: GitHubForge("acme/shop"))
    monkeypatch.setattr(activities, "_worker_checkout", lambda _project, repo: (
        read.append(repo) or ("", SimpleNamespace(checks={}), "", None)))

    activities._forge_reading_declared_checks(object(), f"https://{host}/acme/api/pull/9")

    assert read == ["acme/api"]


# ── the board (#533) ────────────────────────────────────────────────────────────────────────────

class _Board:
    """A Projects v2 board behind `gh`: empty until a card is added, and it keeps each column."""

    def __init__(self) -> None:
        self.column: str | None = None
        self.placed = False

    def __call__(self, argv, **_kw):
        said = " ".join(argv)
        data: dict = {}
        if "projectV2(number: " in said:
            data = {"organization": {"projectV2": {"id": "P", "field": {"id": "F", "options": [
                {"name": "Backlog", "id": "o-backlog"}, {"name": "In review", "id": "o-review"},
                {"name": "Done", "id": "o-done"}]}}}}
        elif "repository(owner:" in said:
            assert {"owner=acme", "repo=shop", "number=7"} <= set(argv)
            data = {"repository": {"issue": {"id": "ISSUE7"}}}
        elif "addProjectV2ItemById" in said:
            assert "content=ISSUE7" in argv
            self.placed = True
        elif "updateProjectV2ItemFieldValue" in said:
            self.column = next(o for o in ("o-backlog", "o-review", "o-done") if o in said)
        elif argv[1:3] == ["api", "graphql"]:
            nodes = [{"id": "ITEM7", "content": {"number": 7}}] if self.placed else []
            data = {"organization": {"projectV2": {"items": {
                "pageInfo": {"hasNextPage": False}, "nodes": nodes}}}}
        return subprocess.CompletedProcess(argv, 0, json.dumps({"data": data}), "")


def test_a_filed_card_is_added_to_the_board_and_moved_to_its_column(monkeypatch, host):
    board = _Board()
    monkeypatch.setattr(subprocess, "run", board)
    tracker = GitHubIssuesTracker("acme/shop", board_owner="acme", board_number="6", token="t")

    tracker.set_state("7", JobState.REVIEWING)

    assert tracker.ticket_url("7") == f"https://{host}/acme/shop/issues/7"
    assert (board.placed, board.column) == (True, "o-review")


def test_an_issue_on_another_host_is_refused_naming_the_one_expected(host):
    board = GitHubProjectBoard("acme", "6", token="t")

    with pytest.raises(RuntimeError, match=f"is not an issue URL on {host},"):
        board._content_id(f"https://{_another(host)}/acme/shop/issues/7")


def test_no_tracker_adapter_names_github_com_in_an_address_it_reads_or_builds():
    """#533's third criterion, over every module of the directory. `cli.github.com` is the page
    that installs `gh`: it is the same one for a Server."""
    from conftest import code_only

    import beeverforge.adapters.tracker as trackers

    modules = sorted(Path(trackers.__file__).parent.glob("*.py"))
    named = [f"{path.name}:{n}" for path in modules
             for n, line in enumerate(code_only(path.read_text(encoding="utf-8")).splitlines(), 1)
             if re.search(r"github\\?\.com", line.replace("https://cli.github.com", ""))]

    assert {"github.py", "github_project.py", "github_board_setup.py"} <= {p.name for p in modules}
    assert named == []
