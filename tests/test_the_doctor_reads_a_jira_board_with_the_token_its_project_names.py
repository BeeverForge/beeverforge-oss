"""The doctor reads a Jira board with the token its project names (#737).

THE GAP. `beeverforge doctor <project>` built every board and tracker probe with
`token_provider=_board_credential(project)` only. The Jira registry row refuses a caller's provider
(registry.py, docs/core/07-extensibility.md) and reads `token=` or `JIRA_API_TOKEN`, so a Jira
project whose registry entry names its credential with `tracker.options.token_env` reached Jira
with no token, Jira answered anonymously, and the doctor reported `FAIL board_columns ... is
configured but could not be read` while the poller, which passes `token=`, read the same board.

WHAT IS NOW TRUE. Each board/tracker probe resolves `tracker_token_for(project)` when it runs and
passes it as `token=` next to the provider. A GitHub project still receives the provider.

DRIVEN through `probes_for` against spies that wrap the real `build_board` / `build_tracker`, and a
fake Jira site at `urllib.request.urlopen` (no network) that answers only the named token.
"""

from __future__ import annotations

import base64
import io
import json
import urllib.error

import pytest

from beeverforge import doctor
from beeverforge.adapters.board import factory as board_factory
from beeverforge.adapters.credential_store.file import DIR_VAR
from beeverforge.adapters.credential_store.registry import STORE_VAR
from beeverforge.adapters.tracker import registry as tracker_registry
from beeverforge.adapters.tracker.base import NOT_REPORTED
from beeverforge.contracts.project import Project, ProviderRef

KEY = "ACME"
SITE = "https://acme.atlassian.net"
EMAIL = "bot@acme.ai"
TOKEN = "named-jira-token"


class _Answer:
    def __init__(self, payload) -> None:
        self._body = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


def _refuse(url: str, code: int):
    return urllib.error.HTTPError(url, code, "refused", {}, io.BytesIO(b"{}"))


def _jira_site(req, timeout=0):
    """A Jira site that answers the statuses read only for `EMAIL:TOKEN`, and an anonymous call
    as Jira Cloud does: 404 on the resource and 401 on `myself`."""
    route = req.full_url.split("/rest/api/3/", 1)[1].split("?", 1)[0]
    raw = req.get_header("Authorization", "").removeprefix("Basic ")
    signed = base64.b64decode(raw).decode() == f"{EMAIL}:{TOKEN}"
    if route == "myself":
        if signed:
            return _Answer({"emailAddress": EMAIL})
        raise _refuse(req.full_url, 401)
    if (req.get_method(), route) == ("GET", f"project/{KEY}/statuses") and signed:
        return _Answer([{"name": "Task", "statuses": [
            {"name": "To Do", "statusCategory": {"key": "new"}},
            {"name": "Done", "statusCategory": {"key": "done"}}]}])
    raise _refuse(req.full_url, 404)


class _Spy:
    """Records the credential each `build_board` / `build_tracker` call received."""

    def __init__(self) -> None:
        self.boards: list[dict] = []
        self.trackers: list[dict] = []


@pytest.fixture(autouse=True)
def _environment(monkeypatch):
    monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
    monkeypatch.delenv(STORE_VAR, raising=False)
    monkeypatch.delenv(DIR_VAR, raising=False)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("ACME_JIRA_TOKEN", TOKEN)


@pytest.fixture
def spy(monkeypatch) -> _Spy:
    """Wraps the real builders, so the probe still reaches the fake site."""
    seen = _Spy()
    real_board, real_tracker = board_factory.build_board, tracker_registry.build_tracker

    def build_board(project, **kw):
        seen.boards.append(kw)
        return real_board(project, **kw)

    def build_tracker(project, **kw):
        seen.trackers.append(kw)
        return real_tracker(project, **kw)

    monkeypatch.setattr(board_factory, "build_board", build_board)
    monkeypatch.setattr(tracker_registry, "build_tracker", build_tracker)
    monkeypatch.setattr("urllib.request.urlopen", _jira_site)
    return seen


def _jira_project(tmp_path) -> Project:
    return Project(name="acme", repo_path=str(tmp_path / "acme"),
                   tracker=ProviderRef(kind="jira", repo=KEY, options={
                       "site": SITE, "email": EMAIL, "token_env": "ACME_JIRA_TOKEN",
                       "status_map": '{"todo": "To Do"}'}))


def _run(probe):
    """Runs one probe and answers what it read: a probe that raised after its build would fail
    the test here, not pass on the credential alone."""
    return probe()


def _tokens(calls: list[dict]) -> list:
    assert calls, "the probe built nothing"
    return [kw.get("token") for kw in calls]


def test_the_board_columns_probe_builds_the_board_with_the_named_token(spy, tmp_path):
    assert _run(doctor.probes_for(_jira_project(tmp_path)).board_columns) == ["To Do", "Done"]

    assert set(_tokens(spy.boards)) == {TOKEN}


def test_the_pickup_column_probe_builds_the_board_with_the_named_token(spy, tmp_path):
    assert _run(doctor.probes_for(_jira_project(tmp_path)).pickup_column) == "To Do"

    assert set(_tokens(spy.boards)) == {TOKEN}


def test_the_intake_probe_builds_the_board_with_the_named_token(spy, tmp_path):
    assert _run(doctor.probes_for(_jira_project(tmp_path)).board_intake).column == "To Do"

    assert set(_tokens(spy.boards)) == {TOKEN}


def test_the_intake_probe_builds_the_tracker_with_the_named_token(spy, tmp_path):
    """Every tracker, the doctor's own `build_tracker` call among them, not only the board's."""
    assert _run(doctor.probes_for(_jira_project(tmp_path)).board_intake).column == "To Do"

    assert set(_tokens(spy.trackers)) == {TOKEN}


def test_the_stages_probe_builds_the_board_with_the_named_token(spy, tmp_path):
    assert _run(doctor.probes_for(_jira_project(tmp_path)).board_stages) == (
        {"To Do": "todo", "Done": "done"}, "status_map")

    assert set(_tokens(spy.boards)) == {TOKEN}


def test_the_budget_probe_builds_the_tracker_with_the_named_token(spy, tmp_path):
    assert _run(doctor.probes_for(_jira_project(tmp_path)).api_budget) == NOT_REPORTED

    assert set(_tokens(spy.trackers)) == {TOKEN}


def test_board_columns_passes_against_a_jira_that_requires_the_named_token(spy, tmp_path):
    finding = doctor._board(doctor.probes_for(_jira_project(tmp_path)))

    assert (finding.check, finding.ok) == ("board_columns", True), finding
    assert "'To Do'" in finding.message


# ── a project that is not Jira ──────────────────────────────────────────────────────────────────


class _NoBudget:
    def budget(self):
        return NOT_REPORTED


@pytest.fixture
def stubbed(monkeypatch) -> _Spy:
    """Records each build and answers a stub, so nothing reaches a vendor."""
    seen = _Spy()

    def build_board(project, **kw):
        seen.boards.append(kw)

    def build_tracker(project, **kw):
        seen.trackers.append(kw)
        return _NoBudget()

    monkeypatch.setattr(board_factory, "build_board", build_board)
    monkeypatch.setattr(tracker_registry, "build_tracker", build_tracker)
    return seen


def _run_every_probe(project) -> None:
    probes = doctor.probes_for(project)
    for probe in (probes.board_columns, probes.pickup_column, probes.board_stages,
                  probes.board_intake, probes.api_budget):
        probe()


def _github_project(tmp_path) -> Project:
    return Project(name="web", repo_path=str(tmp_path / "web"),
                   tracker=ProviderRef(kind="github", repo="acme/web", options={
                       "board_owner": "acme", "board_number": "7"}))


def _ado_project(tmp_path) -> Project:
    return Project(name="fx-ado", repo_path=str(tmp_path / "fx-ado"),
                   tracker=ProviderRef(kind="azure_devops", repo="fx", options={
                       "organization": "c", "project": "P", "token_env": "FX_ADO_TOKEN"}))


def test_a_github_projects_probes_still_receive_the_provider(stubbed, tmp_path):
    """The provider stays at every site, so a GitHub board still mints through it. The builders
    are stubbed, so nothing reaches GitHub."""
    _run_every_probe(_github_project(tmp_path))

    assert len(stubbed.boards) == 4 and len(stubbed.trackers) == 1
    assert all(callable(kw.get("token_provider")) for kw in stubbed.boards + stubbed.trackers)


@pytest.mark.parametrize(("project_of", "variable", "value"), [
    (_github_project, "BEEVERFORGE_TRACKER_TOKEN", "github-tracker-token"),
    (_ado_project, "FX_ADO_TOKEN", "fx-ado-token"),
], ids=["github", "azure_devops"])
def test_a_non_jira_projects_token_is_the_one_its_provider_resolves(stubbed, monkeypatch, tmp_path,
                                                                     project_of, variable, value):
    """The static `token=` a non-Jira probe now receives is the value its provider resolves first,
    so a GitHub board and an Azure board that names its own variable authenticate as before."""
    monkeypatch.delenv("BEEVERFORGE_BOT_TOKEN", raising=False)
    monkeypatch.delenv("BEEVERFORGE_TRACKER_TOKEN", raising=False)
    monkeypatch.setenv(variable, value)

    _run_every_probe(project_of(tmp_path))

    built = stubbed.boards + stubbed.trackers
    assert built, "the probes built nothing"
    assert [(kw.get("token"), kw["token_provider"]()) for kw in built] == [(value, value)] * len(built)
