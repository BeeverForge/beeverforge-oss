"""A person confined to some projects sees only those projects in every list.

#1175 confinements are fail-closed: a confined caller's lists are refused. Here the eight lists
answer that caller, each filtered at its source before anything is counted, and each says
`confined_to`: the projects the caller is confined to, sorted. An unconfined caller's answer does
not carry the field and is the same bytes as before.

The app runs over HTTP as a confined subject (a real people store invitation confined to `alpha`)
and an unconfined one (a token row), over a real registry of three projects, journals with a job
in each, and the engine's contract-tested fake.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from beeverforge.api import app as app_module
from beeverforge.identity import people
from beeverforge.identity.people import PeopleStore
from beeverforge.paths import events_file
from beeverforge.registry import ProjectRegistry

GOOD = "correct horse battery staple"
PROJECTS = ("alpha", "beta", "gamma")
CONFINED = "confined@acme.example"
OPEN_TOKEN = "open-secret"

#: The eight lists #1176 opens, each under both names it is served at.
LISTS = (
    "/api/v1/projects", "/api/projects",
    "/api/v1/product/projects", "/api/product/projects",
    "/api/v1/jobs", "/api/jobs",
    "/api/v1/temporal/jobs", "/api/temporal/jobs",
    "/api/v1/attention", "/api/attention",
    "/api/v1/inbox", "/api/inbox",
    "/api/v1/decisions", "/api/decisions",
    "/api/v1/coordinator/messages", "/api/coordinator/messages",
)


class Rows:
    """The people store's sink in memory, as its fold reads it back."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def read(self) -> list[dict]:
        return list(self.rows)

    def write(self, event: str, extra: dict, *, expires_at: int | None = None,
              kind: str = people.KIND) -> bool:
        self.rows.append({"kind": kind, "role": event, "expires_at": expires_at,
                          "extra": {"event": event, **extra}})
        return True


def _write_registry(path: Path, names: tuple[str, ...], tmp_path: Path) -> None:
    path.write_text(yaml.safe_dump({"projects": {
        name: {
            "name": name, "repo_path": str(tmp_path), "enabled": True,
            "tracker": {"kind": "local", "repo": name},
            "forge": {"kind": "local", "repo": name},
            "ci": {"kind": "none", "repo": name},
            "product": {"docs_repo": f"{name}/docs"},
        }
        for name in names
    }}))


def _job(project, issue: str) -> dict:
    return {
        "workflow_id": f"beeverforge-{project or 'none'}-{issue}",
        "run_id": f"run-{issue}",
        "project": project,
        "issue": issue,
        "title": f"Job {issue}",
        "status": "running",
        "state": "on_hold",
        "attention": True,
        "wedged": False,
        "unread": False,
        "action": {
            "decision": {
                "question": f"Which database for {project}?",
                "context": "the card names two",
                "options": [{"key": "a", "label": "Postgres", "consequence": "one more service",
                             "recommended": True},
                            {"key": "b", "label": "SQLite", "consequence": "one file"}],
            },
            "note": f"needs a person on {project}",
            "parked_at": "2026-12-10T08:00:00Z",
            "wakes_at": None,
        },
    }


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    registry = tmp_path / "registry.yaml"
    _write_registry(registry, PROJECTS, tmp_path)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(registry))
    for name in (
        "BEEVERFORGE_IDENTITY", "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
        "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS", "BEEVERFORGE_BOARD_TOKEN",
        "BEEVERFORGE_BOARD_TOKENS", "BEEVERFORGE_PREVIEW_DOMAIN",
        "BEEVERFORGE_PROD_APPROVERS", "BEEVERFORGE_APPROVERS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", f"{OPEN_TOKEN}:open:Open")
    rows = Rows()
    monkeypatch.setattr(people, "_read_rows", rows.read)
    monkeypatch.setattr(people, "_write_row", rows.write)
    monkeypatch.setattr(people, "sink_is_durable", lambda: "")
    monkeypatch.setattr(app_module, "_box_health",
                        lambda project: {"state": "proven", "gate": "", "detail": ""})
    monkeypatch.setattr("beeverforge.product.accept.at_the_gates",
                        lambda jobs: [None] * len(jobs))
    store = PeopleStore()
    token, _ = store.invite(CONFINED, display="Confined Person",
                            groups=("project:alpha",), by="root")
    assert not isinstance(store.register(token=token, display="Confined Person",
                                         password=GOOD), str)
    session = store.login(CONFINED, GOOD)
    assert session

    # a journal with a job in each project
    for issue, name in enumerate(PROJECTS, start=7):
        path = events_file(ProjectRegistry().get(name), str(issue))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            '{"ts": "2026-12-10T08:00:00Z", "kind": "state", "message": "on_hold"}\n',
            encoding="utf-8")

    # the engine's rows: one job per project, and one that names no project at all
    engine_rows = [_job(name, str(issue)) for issue, name in enumerate(PROJECTS, start=7)]
    engine_rows.append(_job(None, "99"))

    async def connect(*_a, **_kw):
        return object()

    async def list_jobs(*_a, **_kw):
        return [dict(row) for row in engine_rows]

    async def review_verdicts(_client, jobs):
        return {str(j.get("workflow_id")): {"verdict": "approved", "findings": []} for j in jobs}

    async def coordinator_messages(_client):
        return [{"project": name, "id": n, "text": f"update {name}", "kind": "pickup"}
                for n, name in enumerate((*PROJECTS, None), start=1)]

    async def intake_cached(_client=None, **_kw):
        return {"known": True, "on": True, "note": "", "watchers": {}}

    from beeverforge.runtime.temporal import view as tv

    monkeypatch.setattr(tv, "connect", connect)
    monkeypatch.setattr(tv, "list_jobs", list_jobs)
    monkeypatch.setattr(tv, "review_verdicts", review_verdicts)
    monkeypatch.setattr(tv, "coordinator_messages", coordinator_messages)
    monkeypatch.setattr(tv, "temporal_config", lambda: ("localhost:7233", "default"))
    monkeypatch.setattr(tv, "ui_base", lambda: "")
    monkeypatch.setattr(app_module._floor_reading, "intake_cached", intake_cached)
    monkeypatch.setattr(app_module, "_closed_refs_of", lambda project, refs, timeout: set())

    from beeverforge.api.app import app

    return SimpleNamespace(client=TestClient(app), confined=_headers(session),
                           unconfined=_headers(OPEN_TOKEN), engine=list_jobs,
                           registry=registry, tmp_path=tmp_path)


def _headers(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def _items(body):
    """The list rows of a list answer, confined or not."""
    if isinstance(body, list):
        return body
    return body["items"] if "items" in body else body["jobs"]


def _projects_named(rows) -> set:
    return {row.get("name") or row.get("project") for row in rows}


# ── every list answers, filtered at the source ──────────────────────────────────────────────────

@pytest.mark.parametrize("path", LISTS)
def test_every_list_answers_a_confined_caller_with_only_their_projects_and_confined_to(
        deployment, path):
    answer = deployment.client.get(path, headers=deployment.confined)

    assert answer.status_code == 200, (path, answer.text)
    body = answer.json()
    assert isinstance(body, dict), path
    assert body["confined_to"] == ["alpha"], (path, body)
    rows = _items(body)
    assert rows, (path, body)
    assert _projects_named(rows) == {"alpha"}, (path, rows)


@pytest.mark.parametrize("path", LISTS)
def test_every_list_given_to_an_unconfined_caller_has_no_confined_to_field(deployment, path):
    answer = deployment.client.get(path, headers=deployment.unconfined)

    assert answer.status_code == 200, (path, answer.text)
    body = answer.json()
    assert "confined_to" not in answer.text, path
    named = _projects_named(_items(body))
    assert {"alpha", "beta", "gamma"} <= named, (path, named)


@pytest.mark.parametrize("path", LISTS)
def test_an_item_that_names_no_project_is_dropped_for_a_confined_caller(deployment, path):
    confined = deployment.client.get(path, headers=deployment.confined).json()
    rows = _items(confined)
    assert all(row.get("name") or row.get("project") for row in rows), (path, rows)
    assert None not in _projects_named(rows) and "" not in _projects_named(rows), path


def test_the_counts_on_the_temporal_list_match_what_is_shown(deployment):
    confined = deployment.client.get("/api/v1/temporal/jobs",
                                     headers=deployment.confined).json()

    assert confined["connected"] is True
    assert [job["project"] for job in confined["jobs"]] == ["alpha"]
    assert confined["confined_to"] == ["alpha"]
    assert all(job["issue"] != "99" for job in confined["jobs"]), \
        "the job that names no project was counted"


@pytest.mark.parametrize("path", LISTS)
def test_an_unreadable_registry_refuses_a_confined_caller_s_list_with_503(deployment, monkeypatch,
                                                                         path):
    def unreadable(self):
        raise OSError("registry file is unreadable")

    monkeypatch.setattr(ProjectRegistry, "list", unreadable)
    answer = deployment.client.get(path, headers=deployment.confined)

    assert answer.status_code == 503, (path, answer.text)
    detail = answer.json()["detail"]
    assert isinstance(detail, str) and detail.strip() and "registry" in detail.lower()


def test_a_list_whose_source_cannot_be_read_keeps_its_error_marker_and_is_never_unfiltered(
        deployment, monkeypatch):
    from beeverforge.runtime.temporal import view as tv

    async def down(*_a, **_kw):
        raise RuntimeError("the engine did not answer")

    monkeypatch.setattr(tv, "connect", down)
    confined = deployment.client.get("/api/v1/temporal/jobs",
                                     headers=deployment.confined)
    open_ = deployment.client.get("/api/v1/temporal/jobs", headers=deployment.unconfined)

    assert confined.status_code == open_.status_code == 200
    for body in (confined.json(), open_.json()):
        assert body["connected"] is False and body["jobs"] is None
        assert "the engine did not answer" in body["error"]
    assert confined.json()["confined_to"] == ["alpha"]
    assert "confined_to" not in open_.text

    for path in ("/api/v1/inbox", "/api/v1/decisions", "/api/v1/coordinator/messages"):
        answer = deployment.client.get(path, headers=deployment.confined)
        assert answer.status_code == 503, (path, answer.text)
        assert "engine" in answer.json()["detail"].lower()


# ── the read models, the contract and the route table ───────────────────────────────────────────

def test_every_list_read_model_declares_confined_to_and_the_openapi_describes_it():
    from beeverforge.api import read_models

    for name in ("ProjectsRead", "ProductProjectsRead", "JournalJobs", "InboxRead",
                 "DecisionsRead", "CoordinatorMessagesRead", "EngineJobsRead"):
        model = getattr(read_models, name)
        assert "confined_to" in model.model_fields, name

    described = json.loads(
        (Path(__file__).resolve().parents[1] / "docs/reference/openapi.json").read_text()
    )["components"]["schemas"]
    for name in ("ProjectsRead", "ProductProjectsRead", "JournalJobs", "InboxRead",
                 "DecisionsRead", "CoordinatorMessagesRead", "EngineJobsRead"):
        assert "confined_to" in described[name]["properties"], name


def test_the_unconfined_answer_is_the_body_the_route_sends_without_its_model(deployment, monkeypatch):
    from fastapi.routing import request_response

    route = next(r for r in app_module.app.routes
                 if isinstance(r, APIRoute) and r.path == "/api/v1/product/projects"
                 and "GET" in (r.methods or set()))
    with monkeypatch.context() as m:
        m.setattr(route, "response_model", None)
        m.setattr(route, "response_field", None)
        m.setattr(route, "app", request_response(route.get_route_handler()))
        undeclared = deployment.client.get("/api/v1/product/projects",
                                           headers=deployment.unconfined)
    declared = deployment.client.get("/api/v1/product/projects", headers=deployment.unconfined)

    assert declared.status_code == undeclared.status_code == 200
    assert declared.text == undeclared.text
