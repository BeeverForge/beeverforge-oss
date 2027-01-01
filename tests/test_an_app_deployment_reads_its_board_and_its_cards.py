"""A deployment that holds the factory's identity as an App has no token in its environment.

Its credential comes from a provider that mints one. A board or a tracker built with neither a
token nor a provider asked the forge with nothing, and the refusal read as "no columns" or as a
card that had waited for nothing.

The forge is faked at the two places it is reached: the App's sign-in, and `gh`, which answers
only a call that carries the minted token.
"""

from __future__ import annotations

import json
import subprocess
import time

import pytest

from beeverforge.contracts.project import Project, ProviderRef

MINTED = "fictitious-minted-token"


def _issue(number: int, *, body: str = "", state: str = "OPEN", reason: str = "") -> dict:
    return {"number": number, "title": f"card {number}", "body": body, "state": state,
            "stateReason": reason, "labels": [], "author": {"login": "somebody"},
            "updatedAt": "2026-08-06T10:00:00Z", "createdAt": "2026-08-06T09:00:00Z",
            "url": f"https://github.com/acme/app/issues/{number}", "comments": []}


class _Forge:
    """`gh`, for one repository and one board."""

    def __init__(self, issues: list[dict], columns: dict[int, str]) -> None:
        self.issues = {i["number"]: i for i in issues}
        self.columns = columns
        #: the token each `gh` call carried
        self.asked_with: list[str | None] = []

    def run(self, argv, *args, **kwargs):
        if not argv or argv[0] != "gh":
            raise AssertionError(f"an unexpected process: {argv[:3]}")
        token = (kwargs.get("env") or {}).get("GH_TOKEN")
        self.asked_with.append(token)
        if token != MINTED:
            return subprocess.CompletedProcess(argv, 1, "", "HTTP 401: Bad credentials")
        said = self.answer(list(argv[1:]))
        return subprocess.CompletedProcess(argv, 0, json.dumps(said), "")

    def answer(self, args: list[str]):
        if args[:2] == ["issue", "list"]:
            return list(self.issues.values())
        if args[:2] == ["issue", "view"]:
            return self.issues[int(args[2])]
        if args[:2] == ["api", "users/acme"]:
            return "Organization"
        if args[:2] == ["api", "graphql"]:
            nodes = [{"id": f"item-{n}", "fieldValueByName": {"name": column},
                      "content": {"number": n, "repository": {"nameWithOwner": "acme/app"}}}
                     for n, column in self.columns.items()]
            return {"data": {"organization": {"projectV2": {
                "id": "board-1", "updatedAt": "2026-08-06T10:00:00Z",
                "field": {"id": "status", "options": [
                    {"id": c, "name": c} for c in ("TO-DO", "In Progress", "Done")]},
                "items": {"totalCount": len(nodes), "nodes": nodes,
                          "pageInfo": {"hasNextPage": False, "endCursor": None}}}}}}
        raise AssertionError(f"an unexpected call: {args[:3]}")


def _project() -> Project:
    return Project(name="acme", repo_path="/tmp/acme",
                   tracker=ProviderRef(kind="github", repo="acme/app",
                                       options={"board_owner": "acme", "board_number": "7"}),
                   forge=ProviderRef(kind="github", repo="acme/app"))


@pytest.fixture
def an_app_and_no_token(monkeypatch):
    for name in ("BEEVERFORGE_BOT_TOKEN", "BEEVERFORGE_TRACKER_TOKEN", "BEEVERFORGE_FORGE_TOKEN",
                 "BEEVERFORGE_GH_APP_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BEEVERFORGE_GH_APP_ID", "1")
    monkeypatch.setenv("BEEVERFORGE_GH_APP_INSTALLATION_ID", "2")
    monkeypatch.setenv("BEEVERFORGE_GH_APP_KEY_CONTENT", "-----BEGIN FICTITIOUS KEY-----")
    monkeypatch.setattr("beeverforge.adapters.github_app.sign_in",
                        lambda **kw: (MINTED, time.time() + 3600))
    import beeverforge.adapters.tracker.github_project as github_project

    monkeypatch.setattr(github_project, "_OWNER_KIND", {})


def _forge(monkeypatch, issues: list[dict], columns: dict[int, str]) -> _Forge:
    forge = _Forge(issues, columns)
    monkeypatch.setattr(subprocess, "run", forge.run)
    return forge


def test_the_product_role_reads_the_board_with_the_columns_of_its_cards(
        an_app_and_no_token, monkeypatch):
    from beeverforge.product.board import read_board, stages_for

    _forge(monkeypatch, [_issue(1), _issue(2)], {1: "TO-DO", 2: "In Progress"})

    tickets, error = read_board(_project(), fresh=True)

    assert not error
    assert {t.number: t.column for t in tickets} == {"1": "TO-DO", "2": "In Progress"}
    assert stages_for(_project(), tickets) == {"TO-DO": "todo", "In Progress": "in_progress"}


def test_requirements_are_listed_with_the_stage_of_their_cards(an_app_and_no_token, monkeypatch):
    from beeverforge.product.filed import filed_by_requirement

    _forge(monkeypatch, [_issue(1, body="## Source\n\nREQ-0003")], {1: "In Progress"})

    filed, _ = filed_by_requirement(_project())

    assert [(c["ref"], c["stage"]) for c in filed[3]["cards"]] == [("#1", "in_progress")]


def test_a_start_is_recorded_by_what_the_card_waited_for(
        an_app_and_no_token, monkeypatch, tmp_path):
    from beeverforge.lifecycle import record, started

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))

    _forge(monkeypatch,
           [_issue(1, state="CLOSED", reason="COMPLETED"),
            _issue(2, body="---\ndepends_on: ['#1']\n---\n## Objective\n\nx")],
           {1: "Done", 2: "TO-DO"})

    assert started.record_start(_project(), "2")

    rows = record.read(record.keyed_sink(), "acme", "2").rows
    assert [r.by for r in rows] == [
        started.BY_THE_RULE.format(cards="#1", were="was")]


def test_the_link_to_the_board_is_built_without_asking_the_app_to_sign_in(
        an_app_and_no_token, monkeypatch):
    """A link is made of coordinates the registry holds: the page that shows it pays no sign-in,
    and loses no link to one that fails."""
    from beeverforge.api import app as app_module

    asked: list[dict] = []

    def sign_in(**kw):
        asked.append(kw)
        return MINTED, time.time() + 3600

    monkeypatch.setattr("beeverforge.adapters.github_app.sign_in", sign_in)
    forge = _forge(monkeypatch, [], {})

    assert app_module._board_url(_project()).endswith("/acme/projects/7")
    assert asked == [] and MINTED not in forge.asked_with


def test_a_token_that_is_passed_is_the_one_used_and_the_app_is_not_asked(
        an_app_and_no_token, monkeypatch):
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.tracker.registry import build_tracker

    forge = _forge(monkeypatch, [_issue(1)], {1: "TO-DO"})
    theirs = "fictitious-token-of-another-identity"

    assert build_board(_project(), token=theirs).columns() is None
    with pytest.raises(Exception, match="401"):
        build_tracker(_project(), token=theirs).get_ticket("1")
    assert set(forge.asked_with) == {theirs}


def test_a_project_with_a_token_of_its_own_is_built_as_it_was(an_app_and_no_token, monkeypatch):
    from beeverforge.adapters.board import build_board

    monkeypatch.setenv("BEEVERFORGE_BOT_TOKEN", "fictitious-environment-token")
    forge = _forge(monkeypatch, [_issue(1)], {1: "TO-DO"})

    assert build_board(_project()).columns() is None
    assert MINTED not in forge.asked_with
