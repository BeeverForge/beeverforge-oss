"""The pull request a job opens on GitHub carries the milestone of its card's issue (#901).

Seen on a card of milestone 0.3.0, whose pull request had none: GitHub links the two by the closing
word and copies nothing else. The answers below are `gh api`'s for the fields read; `gh` itself is
the only thing faked, as a program on PATH that keeps the repository's state in a file.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import sys

import pytest
from test_an_azure_pull_request_is_linked_to_its_work_item import _make_repo, _run
from test_walking_skeleton import FakeForge

from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.tracker.github import GitHubIssuesTracker
from beeverforge.contracts import AcceptanceCriterion, Ticket

URL = "https://github.com/o/r/pull/99"

GH = """#!{python}
import json, pathlib, re, sys
state = pathlib.Path({state!r}); s = json.loads(state.read_text()); args = sys.argv[1:]
s["calls"].append(args)
def end(out="", rc=0, err=""):
    state.write_text(json.dumps(s)); print(out); sys.stderr.write(err); sys.exit(rc)
if args[:2] == ["pr", "list"]:
    end(s["open"])
if args[:2] == ["pr", "create"]:
    s["open"] = {url!r}; end({url!r})
if args[0] == "api":
    at = re.search(r"repos/o/r/issues/(\\d+)", " ".join(args)).group(1)
    if s["refused"]:
        end(rc=1, err="gh: Resource not accessible by integration (HTTP 403)")
    if "PATCH" in args and not s["drops"]:
        s["milestones"][at] = int([a for a in args if a.startswith("milestone=")][0][10:])
    end(s["milestones"].get(at) or "")
end()
"""


class _GitHub:
    def __init__(self, tmp_path, monkeypatch, **state) -> None:
        self.state = tmp_path / "github.json"
        self.state.write_text(json.dumps(
            {"open": "", "milestones": {}, "refused": False, "drops": False, "calls": [],
             **state}))
        gh = tmp_path / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(GH.format(python=sys.executable, state=str(self.state), url=URL))
        gh.chmod(0o755)
        monkeypatch.setenv("PATH", f"{gh.parent}{os.pathsep}{os.environ['PATH']}")

    def opens(self, items=("893",)) -> dict:
        pr = GitHubForge("o/r", token="t").open_pr(
            head="beeverforge/893", base="main", title="t", body="b", work_items=items)
        assert pr == URL, "the pull request was lost over its milestone"
        return json.loads(self.state.read_text())

    def api(self) -> list[list[str]]:
        return [c for c in json.loads(self.state.read_text())["calls"] if c[0] == "api"]


def test_the_pull_request_carries_the_milestone_of_its_issue(tmp_path, monkeypatch):
    github = _GitHub(tmp_path, monkeypatch, milestones={"893": 3})
    assert github.opens()["milestones"] == {"893": 3, "99": 3}


def test_a_retry_that_finds_the_pull_request_open_carries_it_too(tmp_path, monkeypatch):
    github = _GitHub(tmp_path, monkeypatch, open=URL, milestones={"893": 3})
    assert github.opens()["milestones"]["99"] == 3


def test_a_milestone_a_person_chose_stands(tmp_path, monkeypatch):
    github = _GitHub(tmp_path, monkeypatch, open=URL, milestones={"893": 3, "99": 7})
    assert github.opens()["milestones"]["99"] == 7


def test_a_card_with_no_milestone_writes_nothing(tmp_path, monkeypatch):
    github = _GitHub(tmp_path, monkeypatch)
    assert github.opens()["milestones"] == {}
    assert len(github.api()) == 1, "one read, and that is all a repository without any pays"


def test_a_pull_request_opened_for_no_card_asks_nothing(tmp_path, monkeypatch):
    github = _GitHub(tmp_path, monkeypatch, milestones={"893": 3})
    github.opens(items=())
    assert github.api() == []


@pytest.mark.parametrize(("state", "why"), [
    ({"refused": True}, "HTTP 403"),
    ({"drops": True}, "without push access"),
])
def test_a_milestone_github_would_not_set_is_said_and_loses_nothing(
        tmp_path, monkeypatch, caplog, state, why):
    """It answers 200 and leaves the milestone out for a token that may not push."""
    github = _GitHub(tmp_path, monkeypatch, milestones={"893": 3}, **state)
    with caplog.at_level(logging.WARNING):
        assert "99" not in github.opens()["milestones"]
    assert "BEEVERFORGE_PR_MILESTONE_NOT_SET" in caplog.text and why in caplog.text


def test_the_job_hands_the_card_s_issue_to_the_github_forge(tmp_path):
    """The real job path, with GitHub's own rows saying what they declare."""
    class _Forge(FakeForge):
        links_work_items = GitHubForge.links_work_items

        def open_pr(self, *, head, base, title, body, work_items=()):
            self.work_items = list(work_items)
            return super().open_pr(head=head, base=base, title=title, body=body)

    ticket = Ticket(id="#893", title="t", objective="o", repo="o/r",
                    acceptance_criteria=[AcceptanceCriterion(text="the feature exists")])
    forge = _run(_make_repo(tmp_path), tmp_path, GitHubIssuesTracker("o/r", token="t"),
                 GitHubForge("o/r", token="t"), ticket, _Forge())
    assert forge.work_items == ["893"]


def _takes_work_items(method: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    args = method.args
    return (args.kwarg is not None or "work_items" in {
        a.arg for a in [*args.posonlyargs, *args.args, *args.kwonlyargs]})
