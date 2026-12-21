"""`card_forecast` writes a caller's expected date into a project's tracker date field (#511).

A project whose board has no place for a forecast has no way to show when a card is expected to be
done. `card_forecast` writes a date into a date field named by the manifest's `forecast_field:`:
absent, the action does nothing and says why; named, the first supported row is a GitHub Projects
date field and the write is idempotent; a missing or wrong-typed field is refused with a coded
reason and nothing is created; no comment is ever posted. The action is the writing mechanism
only — where the date comes from is the caller's.

The rules held here:

  · without `forecast_field:`, nothing is written and the answer says why;
  · a named GitHub Projects date field is set, and a second call with the same date makes no
    changing API call (proved over a double and over the real adapter with a fake `gh`);
  · a field that does not exist and one that is not a date answer coded reasons, and neither
    creates a field or adds a card to the board;
  · the tracker double's comment method fails the test if the action ever calls it;
  · the manifest key and the action are in the references a client reads;
  · dates are fixed values and no test waits on a clock.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATE = "2026-12-31"


def _manifest(repo: Path, text: str) -> None:
    path = repo / ".beeverforge" / "project.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class ForecastTracker:
    """A tracker double: writes a date into a field it holds, and fails on any comment."""

    def __init__(self, *, outcome: str = "set", current: dict | None = None):
        self.outcome = outcome
        self.current = dict(current or {})
        self.calls: list[tuple[str, str, str]] = []
        self.writes: list[tuple[str, str, str]] = []
        self.comments: list[tuple] = []

    def write_forecast(self, *, ref: str, field: str, date: str) -> str:
        self.calls.append((ref, field, date))
        if self.outcome != "set":
            return self.outcome
        key = (ref, field)
        if self.current.get(key) == date:
            return "unchanged"
        self.current[key] = date
        self.writes.append((ref, field, date))
        return "set"

    def comment(self, *args, **kwargs):  # pragma: no cover - called only by a defect
        self.comments.append((args, kwargs))
        raise AssertionError("the forecast action posted a comment on the tracker")


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    _manifest(tmp_path, "version: 1\nforecast_field: Expected finish\n")
    ProjectRegistry().add(Project(
        name="acme", repo_path=str(tmp_path), language="en",
        tracker=ProviderRef(kind="github", repo="acme/web",
                            options={"board_owner": "acme", "board_number": "7"}),
        forge=ProviderRef(kind="local", repo="acme", options={})))
    made: dict = {}

    def serve(tracker) -> None:
        made["tracker"] = tracker
        monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                            lambda project, token=None, **kw: made["tracker"])
        monkeypatch.setattr("beeverforge.adapters.board.build_board",
                            lambda project, token=None, **kw: None)

    return type("Deployment", (), {"repo": tmp_path, "serve": staticmethod(serve)})


def _forecast(date: str = DEFAULT_DATE, issue: str = "7", project: str = "acme"):
    from beeverforge import actions
    from beeverforge.actions.base import Actor

    return asyncio.run(actions.perform(
        "card_forecast", project=project, issue=issue, date=date,
        by=Actor(id="ana", display="Ana", via="panel", admin=True)))


# ── the manifest key ────────────────────────────────────────────────────────────────────────────

def test_the_manifest_reads_an_optional_forecast_field_and_keeps_the_default_off():
    from beeverforge.contracts.manifest import Manifest

    assert Manifest.model_validate({"version": 1}).forecast_field is None
    assert Manifest.model_validate(
        {"version": 1, "forecast_field": "Expected finish"}).forecast_field == "Expected finish"


# ── the action ──────────────────────────────────────────────────────────────────────────────────

def test_with_no_forecast_field_the_action_writes_nothing_and_says_why(deployment):
    _manifest(deployment.repo, "version: 1\n")
    tracker = ForecastTracker()
    deployment.serve(tracker)

    out = _forecast()

    assert out.ok, out.message
    assert "forecast_field" in out.message
    assert out.data.get("changed") is False
    assert tracker.calls == [] and tracker.comments == []


def test_a_named_date_field_is_set_and_a_second_call_with_the_same_date_changes_nothing(deployment):
    tracker = ForecastTracker()
    deployment.serve(tracker)

    first = _forecast()

    assert first.ok, first.message
    assert first.data.get("changed") is True
    assert tracker.writes == [("7", "Expected finish", DEFAULT_DATE)]
    assert tracker.comments == []

    second = _forecast()

    assert second.ok, second.message
    assert second.data.get("changed") is False
    assert tracker.writes == [("7", "Expected finish", DEFAULT_DATE)]
    assert len(tracker.calls) == 2 and tracker.comments == []


def test_a_missing_field_is_a_coded_refusal_and_nothing_is_created(deployment):
    tracker = ForecastTracker(outcome="field_missing")
    deployment.serve(tracker)

    out = _forecast()

    assert not out.ok and out.data.get("reason") == "forecast_field_missing"
    assert out.code == "not_found"
    assert tracker.writes == [] and tracker.comments == []


def test_a_field_that_is_not_a_date_is_a_coded_refusal_and_nothing_is_created(deployment):
    tracker = ForecastTracker(outcome="field_not_date")
    deployment.serve(tracker)

    out = _forecast()

    assert not out.ok and out.data.get("reason") == "forecast_field_not_date"
    assert out.code == "invalid"
    assert tracker.writes == [] and tracker.comments == []


def test_a_card_that_is_not_on_the_board_is_a_coded_refusal(deployment):
    tracker = ForecastTracker(outcome="no_card")
    deployment.serve(tracker)

    out = _forecast()

    assert not out.ok and out.data.get("reason") == "forecast_card_missing"
    assert tracker.writes == [] and tracker.comments == []


def test_a_tracker_that_cannot_write_a_date_field_is_a_coded_refusal(deployment):
    from beeverforge import plugins
    from beeverforge.adapters.tracker.registry import tracker_row

    class NoForecast:
        def comment(self, *args, **kwargs):  # pragma: no cover - must never be called
            raise AssertionError("the forecast action posted a comment")

    deployment.serve(NoForecast())

    out = _forecast()

    assert not out.ok and out.data.get("reason") == "forecast_unsupported"
    assert out.code == "invalid"
    row_says = plugins.sentence(tracker_row("github"), "when_unwritable", "")
    assert row_says and row_says in out.message


def test_a_date_that_is_not_a_calendar_date_is_refused_before_anything_is_written(deployment):
    tracker = ForecastTracker()
    deployment.serve(tracker)

    out = _forecast(date="31/12/2026")

    assert not out.ok and out.code == "invalid"
    assert tracker.calls == [] and tracker.comments == []


# ── the real GitHub Projects adapter, over a fake gh ────────────────────────────────────────────

class _FakeGH:
    """Answers the GraphQL calls the date-field write makes, and fails on a comment."""

    def __init__(self, *, field_type: str | None = "DATE", current: str | None = None):
        self.field_type = field_type
        self.current = current
        self.calls: list[list[str]] = []
        self.mutations: list[list[str]] = []
        self.comments: list[list[str]] = []

    def __call__(self, argv, **kw):
        import subprocess

        self.calls.append(list(argv))
        joined = " ".join(argv)
        if "issue comment" in joined:
            self.comments.append(list(argv))
        if "updateProjectV2ItemFieldValue" in joined:
            self.mutations.append(list(argv))
            if "value:{date:" in joined or "date:" in joined:
                self.current = next((part.split("date=", 1)[1] for part in argv
                                     if part.startswith("date=")), self.current)
            return subprocess.CompletedProcess(
                argv, 0,
                stdout=json.dumps({"data": {"updateProjectV2ItemFieldValue": {
                    "projectV2Item": {"id": "ITEM7"}}}}), stderr="")
        if "field(name: $field)" in joined or "field(name:$field)" in joined:
            field = ({"id": "FDATE", "dataType": self.field_type}
                     if self.field_type is not None else None)
            return subprocess.CompletedProcess(
                argv, 0,
                stdout=json.dumps({"data": {"organization": {"projectV2": {
                    "id": "PID", "field": field}}}}), stderr="")
        if "fieldValueByName(name: $field)" in joined or "fieldValueByName(name:$field)" in joined:
            value = ({"date": self.current} if self.current else None)
            return subprocess.CompletedProcess(
                argv, 0,
                stdout=json.dumps({"data": {"node": {"fieldValueByName": value}}}), stderr="")
        if "items(first:100" in joined:
            return subprocess.CompletedProcess(
                argv, 0,
                stdout=json.dumps({"data": {"organization": {"projectV2": {
                    "id": "PID",
                    "field": None,
                    "items": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                              "nodes": [{"id": "ITEM7",
                                         "content": {"number": 7, "repository": {
                                             "nameWithOwner": "acme/web"}},
                                         "fieldValueByName": {"name": "TO-DO"}}]}}}}}),
                stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")


@pytest.fixture
def fake_gh(monkeypatch):
    import subprocess

    def install(**kw):
        fake = _FakeGH(**kw)
        monkeypatch.setattr(subprocess, "run", lambda argv, **_k: fake(argv, **_k))
        return fake

    return install


def test_the_real_projects_board_sets_the_date_once_and_never_comments(fake_gh):
    from beeverforge.adapters.tracker.github_project import GitHubProjectBoard

    gh = fake_gh()
    board = GitHubProjectBoard("acme", "7", token="t")

    first = board.write_date_field(issue="7", issue_url="https://github.com/acme/web/issues/7",
                                   field="Expected finish", date=DEFAULT_DATE)

    assert first == "set"
    assert len(gh.mutations) == 1
    argv = " ".join(gh.mutations[0])
    assert "FDATE" in argv and "ITEM7" in argv and DEFAULT_DATE in argv
    assert gh.comments == []

    second = board.write_date_field(issue="7", issue_url="https://github.com/acme/web/issues/7",
                                    field="Expected finish", date=DEFAULT_DATE)

    assert second == "unchanged"
    assert len(gh.mutations) == 1, "a second call with the same date changed the field again"
    assert gh.comments == []


def test_a_missing_field_and_a_wrong_typed_field_are_told_apart_and_never_create_one(fake_gh):
    from beeverforge.adapters.tracker.github_project import GitHubProjectBoard

    missing = GitHubProjectBoard("acme", "7", token="t")
    gh = fake_gh(field_type=None)
    assert missing.write_date_field(
        issue="7", issue_url="https://github.com/acme/web/issues/7",
        field="Missing", date=DEFAULT_DATE) == "field_missing"
    assert gh.mutations == []
    assert not any("createProjectV2Field" in " ".join(c) for c in gh.calls)

    wrong = GitHubProjectBoard("acme", "7", token="t")
    gh = fake_gh(field_type="TEXT")
    assert wrong.write_date_field(
        issue="7", issue_url="https://github.com/acme/web/issues/7",
        field="Expected finish", date=DEFAULT_DATE) == "field_not_date"
    assert gh.mutations == []
    assert not any("createProjectV2Field" in " ".join(c) for c in gh.calls)
    assert gh.comments == []


def test_the_github_tracker_writes_through_its_board_and_never_comments(fake_gh):
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker

    gh = fake_gh()
    tracker = GitHubIssuesTracker("acme/web", board_owner="acme", board_number="7", token="t")

    outcome = tracker.write_forecast(ref="7", field="Expected finish", date=DEFAULT_DATE)

    assert outcome == "set" and len(gh.mutations) == 1 and gh.comments == []


# ── the catalogue reference ─────────────────────────────────────────────────────────────────────

def test_the_catalogue_lists_card_forecast_with_the_manifest_key():
    from beeverforge import actions

    assert "card_forecast" in actions.names()
    spec = actions.CATALOG["card_forecast"]
    assert {"project", "issue", "date"} <= set(spec.parameters)
    assert "forecast_field_missing" in actions.reasons("card_forecast")
    assert "forecast_field_not_date" in actions.reasons("card_forecast")


def test_the_references_name_the_action_and_the_manifest_key():
    api = (ROOT / "docs" / "reference" / "the-front-end-api.md").read_text()
    configuration = (ROOT / "docs" / "configuration.md").read_text()
    example = (ROOT / "docs" / "project.yaml.example").read_text()

    assert "`card_forecast`" in api and "forecast_field" in api
    assert "forecast_field" in configuration
    assert "forecast_field:" in example
