"""A product admin operates their own product's factory, where the project says so (#489): off by
default and then exactly the two trusts; on, their own product and nothing else."""

from __future__ import annotations

import pytest

from beeverforge import actions
from beeverforge.actions.base import PRODUCT, Actor
from beeverforge.identity.base import Subject
from beeverforge.observability import audit
from beeverforge.registry import ProjectRegistry

ANA = "ana@example.invalid"
ROWS = ("resume", "skip", "card_edit")
FROM_A_REQUIREMENT = ("## Objective\n\nExport the statement.\n\n## Source\n\n"
                      "REQ-0001 — `requirements/0001-export.md` @ `abc1234`\n\n"
                      "Nothing in this issue may go beyond that requirement.\n")
NEVER = ("approve_prod", "promote", "merge", "pr_merge", "project_set_model", "product_name",
         "card_move", "project_add", "people_invite", "stop", "start")


def _ana(**kw) -> Actor:
    return Actor(id=ANA, via="panel", scopes=frozenset({PRODUCT}),
                 subject=Subject(id=ANA, display="Ana", groups=("product",)), **kw)


@pytest.fixture
def projects(tmp_path, monkeypatch):
    """Two products Ana is the admin of; `acme` is the one the tests switch on."""
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef

    for name, value in (("BOARD_DB", "board.db"), ("REGISTRY", "registry.yaml"),
                        ("STATE_DIR", "state"), ("LOG_DIR", "logs")):
        monkeypatch.setenv(f"BEEVERFORGE_{name}", str(tmp_path / value))

    def register(**settings):
        registry = ProjectRegistry()
        for name in ("acme", "zeta"):
            registry.add(Project(
                name=name, repo_path=str(tmp_path), language="en",
                tracker=ProviderRef(kind="local", repo=name),
                product=ProductConfig(docs_repo=f"{name}/docs", admins=[ANA]),
                **(settings if name == "acme" else {})))
            LocalBoardSetup().create(project=registry.get(name), owner="", title=name, token=None)

    return register


def _admitted(row: str, project: str, by: Actor) -> bool:
    return actions.admit(actions.CATALOG[row], by=by, project=project).allowed


@pytest.mark.parametrize("row", ROWS)
def test_with_the_setting_off_the_floor_stays_the_operators(projects, row):
    projects()

    assert not _admitted(row, "acme", _ana())


@pytest.mark.parametrize("row", ROWS)
def test_with_it_on_an_admin_acts_on_their_own_product_alone(projects, row):
    projects(product_admins_operate=True)

    assert _admitted(row, "acme", _ana())
    assert not _admitted(row, "zeta", _ana())
    bea = Actor(id="bea@example.invalid", via="panel", scopes=frozenset({PRODUCT}))
    assert not _admitted(row, "acme", bea)


@pytest.mark.parametrize("row", NEVER)
def test_nothing_else_of_the_floor_comes_with_it(projects, row):
    projects(product_admins_operate=True)

    assert not _admitted(row, "acme", _ana())


def test_a_role_held_across_the_deployment_is_nobodys_own_product(projects):
    projects(product_admins_operate=True)
    owner = Subject(id="carl@example.invalid", roles=("product-owner",))

    assert not _admitted("skip", "acme", Actor(id=owner.id, via="panel", subject=owner,
                                               scopes=frozenset({PRODUCT})))


@pytest.fixture
def records(monkeypatch):
    made = []
    monkeypatch.setattr(audit, "emit", made.append)
    return made


async def test_the_admin_corrects_a_card_the_role_opened_and_its_source_stays(projects, records):
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.product.authoring import filed_by_the_product_role

    projects(product_admins_operate=True)
    project = ProjectRegistry().get("acme")
    body = FROM_A_REQUIREMENT
    ref = build_tracker(project).create_ticket(title="export the statement", body=body).lstrip("#")

    lost = await actions.perform("card_edit", by=_ana(), project="acme", issue=ref,
                                 body="## Objective\n\nSomething else")
    kept = await actions.perform("card_edit", by=_ana(), project="acme", issue=ref,
                                 body=body.replace("## Source", "Narrowed to CSV.\n\n## Source"))

    assert not lost.ok and kept.ok, (lost.message, kept.message)
    after = build_tracker(project).get_ticket(ref).raw
    assert "Narrowed to CSV." in after and filed_by_the_product_role(after)
    assert [(r.action, r.ok) for r in records] == [("card_edit", False), ("card_edit", True)]
    assert {r.actor_id for r in records} == {ANA}


@pytest.mark.parametrize("row", ("resume", "skip"))
async def test_an_act_admitted_or_refused_is_on_record_under_their_name(projects, records, row):
    projects(product_admins_operate=True)

    await actions.perform(row, by=_ana(), project="acme", issue="1")
    refused = await actions.perform(row, by=_ana(), project="zeta", issue="1")

    assert not refused.ok and [r.actor_id for r in records] == [ANA, ANA]


def _client(monkeypatch):
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", "ops-token:ops:Ops")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKENS", f"anas-token:{ANA}:Ana")
    return TestClient(app, headers={"Authorization": "Bearer anas-token"})


@pytest.mark.parametrize("on", (False, True))
def test_their_floor_is_read_only_where_the_project_says_so(projects, monkeypatch, on):
    projects(**({"product_admins_operate": True} if on else {}))
    client = _client(monkeypatch)

    assert client.get("/api/v1/floor/acme").status_code == (200 if on else 403)
    assert client.get("/api/v1/floor/zeta").status_code == 403
    assert client.get("/api/factory/acme").status_code == 403
    skipped = client.post("/api/act/skip", json={"params": {"project": "zeta", "issue": "1"}})
    assert skipped.status_code == 403


def test_through_the_panels_door_their_act_runs_on_their_own_product_alone(projects, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import done

    projects(product_admins_operate=True)
    ran: list[tuple[str, str, str]] = []

    async def _signalled(*, project, issue, by, action, **_given):
        ran.append((action, project, by.id))
        return done("Sent.")

    async def _held(*_a, **_k):
        return None                     # a job holds the card, so the act is a signal to it

    monkeypatch.setattr(catalog, "_signal_parked", _signalled)
    monkeypatch.setattr(catalog, "_back_to_the_queue", _held)
    client = _client(monkeypatch)

    own = client.post("/api/act/resume", json={"params": {"project": "acme", "issue": "1"}})
    other = client.post("/api/act/resume", json={"params": {"project": "zeta", "issue": "1"}})
    never = client.post("/api/act/merge", json={"params": {"project": "acme", "issue": "1"}})

    assert own.status_code == 200 and ran == [("resume", "acme", ANA)], own.text
    assert (other.status_code, never.status_code) == (403, 403)


@pytest.mark.parametrize("on", (False, True))
def test_a_jobs_detail_is_read_only_for_their_own_product(projects, monkeypatch, on):
    from types import SimpleNamespace

    from beeverforge.api import app

    async def connect():
        return None

    async def job_detail(_client, project, issue, _namespace):
        return {"project": project, "issue": issue}

    engine = SimpleNamespace(connect=connect, job_detail=job_detail)
    monkeypatch.setattr(app, "_temporal", lambda: (engine, "", "default"))
    projects(**({"product_admins_operate": True} if on else {}))
    client = _client(monkeypatch)

    own = client.get("/api/v1/jobs/acme/1/detail")
    other = client.get("/api/v1/jobs/zeta/1/detail")

    assert (own.status_code, other.status_code) == ((200 if on else 403), 403), own.text
    if on:
        assert own.json()["project"] == "acme"


@pytest.mark.parametrize("lost", (False, True))
def test_the_floor_they_read_holds_no_other_projects_work(projects, monkeypatch, lost):
    """The poller's pause note is free text and reaches every project's floor: an admin of one
    product reads the floor confined to it. `lost`: their grant stops being readable once the door
    has opened."""
    from importlib import import_module

    from beeverforge import floor

    async def gathered(**_given):
        return floor.FloorInputs(
            connected=True, engine_address="engine:7233",
            intake={"paused": True, "note": "held while zeta is migrated"},
            projects=[{"name": n, "enabled": True} for n in ("acme", "zeta")],
            jobs=[{"project": "zeta", "issue": "7", "status": "running"}], inbox=[])

    monkeypatch.setattr(floor, "gather", gathered)
    projects(product_admins_operate=True)
    client = _client(monkeypatch)
    if lost:
        said = iter((True,))
        monkeypatch.setattr(import_module("beeverforge.api.app"), "_operated_by",
                            lambda *_a: next(said, None))

    answer = client.get("/api/v1/floor/acme")

    assert answer.status_code == 200, answer.text
    assert answer.json()["confined_to"] == ["acme"]
    assert "zeta" not in answer.text


@pytest.mark.parametrize("source", ("grants", "registry"))
def test_what_cannot_be_read_is_unavailable_and_never_out_of_scope(projects, monkeypatch,
                                                                   source):
    from beeverforge.policy import authz

    projects(product_admins_operate=True)
    client = _client(monkeypatch)

    def unreadable(*_a, **_k):
        raise OSError("the store is away")

    if source == "grants":
        monkeypatch.setattr(authz, "_project_roles", unreadable)
    else:
        monkeypatch.setattr(ProjectRegistry, "get", unreadable)
        monkeypatch.setattr(ProjectRegistry, "list", unreadable)
    refused = actions.admit(actions.CATALOG["skip"], by=_ana(), project="acme")
    assert (refused.allowed, refused.code) == (False, actions.UNAVAILABLE)

    read = client.get("/api/v1/floor/acme")
    acted = client.post("/api/act/resume", json={"params": {"project": "acme", "issue": "1"}})

    assert (read.status_code, acted.status_code) == (503, 503), (read.text, acted.text)
    # the cause is named, and an act is not answered about what was shown
    cause = "could not read the grant source" if source == "grants" else "registry could not be read"
    assert cause in read.json()["detail"] and cause in acted.json()["detail"]
    assert "nothing was shown" not in acted.json()["detail"], acted.text


def test_a_project_nobody_registered_is_refused_and_not_called_unreadable(projects, monkeypatch):
    projects(product_admins_operate=True)

    assert _client(monkeypatch).get("/api/v1/floor/nowhere").status_code == 403
    assert not _admitted("skip", "nowhere", _ana())
