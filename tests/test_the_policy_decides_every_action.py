"""#40 — the policy's decision is the one every catalogued action asks."""

from __future__ import annotations

import ast
import asyncio
import dataclasses
from pathlib import Path

import pytest
from starlette.requests import Request

from beeverforge import actions
from beeverforge.actions import base, catalog
from beeverforge.identity.base import Subject
from beeverforge.policy import authz
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parents[1]


def _params_for(spec) -> dict[str, object]:
    return {p: "1.0.0" if p == "version" else True if p == "yes" else "x"
            for p in spec.required}


def test_the_only_area_names_are_floor_and_product(caplog):
    assert authz.FLOOR == "floor" and authz.PRODUCT == "product"
    assert set(authz.SCOPES) == {"floor", "product"} == set(actions.SCOPES)
    assert actions.FLOOR == base.FLOOR == "floor" and actions.PRODUCT == base.PRODUCT == "product"
    with caplog.at_level("WARNING", logger="beeverforge.policy"):
        assert authz.FACTORY == "floor"
    assert "BEEVERFORGE_AUTHZ_SCOPE_RENAMED" in caplog.text


@pytest.mark.parametrize("name", list(actions.names()))
async def test_perform_asks_the_policy_for_every_catalogued_action(name, monkeypatch):
    ran, asked = [], []

    def spy(n):
        async def run(**_kw):
            ran.append(n)
            return actions.done("ran")
        return run

    def policy(subject, *, action=None, project=None, scope=None, on=None, env=None):
        asked.append(getattr(action, "name", ""))
        return authz.Decision(False, "policy said no")

    monkeypatch.setattr(catalog, "CATALOG", {
        n: dataclasses.replace(spec, run=spy(n)) for n, spec in catalog.CATALOG.items()})
    monkeypatch.setattr(authz, "may", policy)
    spec = catalog.CATALOG[name]
    out = await actions.perform(name, by=actions.SYSTEM, **_params_for(spec))
    assert not out.ok and out.code == actions.DENIED
    assert out.data["reason"] == base.NOT_ROLE and out.data["role"] == spec.role
    assert "policy said no" in out.message and ran == [] and asked == [name]


def test_no_catalogue_row_checks_may_act_or_imports_the_policy():
    tree = parsed(ROOT / "beeverforge" / "actions" / "catalog.py")
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "may_act":
            found.append(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr == "may_act":
            found.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and (
                (node.module or "").startswith("beeverforge.policy")
                or any(a.name in ("may_act", "policy") for a in node.names)):
            found.append(node.lineno)
        elif isinstance(node, ast.Import) and any(
                a.name.startswith("beeverforge.policy") for a in node.names):
            found.append(node.lineno)
    assert not found, found


def _request(credential: str) -> Request:
    headers = [(b"authorization", f"Bearer {credential}".encode())] if credential else []
    return Request({"type": "http", "method": "POST", "path": "/api/act/skip", "scheme": "http",
                    "server": ("testserver", 80), "query_string": b"", "headers": headers})


def test_every_transport_that_builds_an_actor_is_held_to_the_policy(monkeypatch):
    from beeverforge.api.app import _actor
    from beeverforge.cli import _cli_actor
    from beeverforge.login_names import CLOSING_ENVS

    for name in CLOSING_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("BEEVERFORGE_IDENTITY", raising=False)
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", "p-secret:ana:Ana")
    ran, asked = [], []

    def spy(n):
        async def run(**_kw):
            ran.append(n)
            return actions.done("ran")
        return run

    def policy(subject, *, action=None, project=None, scope=None, on=None, env=None):
        asked.append(subject)
        return authz.Decision(False, "policy said no")

    monkeypatch.setattr(catalog, "CATALOG", {
        "skip": dataclasses.replace(catalog.CATALOG["skip"], run=spy("skip"))})
    monkeypatch.setattr(authz, "may", policy)
    channel = actions.Actor(id="U9", display="U9", via="slack",
                            subject=Subject(id="U9", display="U9", via="slack",
                                            groups=("product",), roles=("requester",)))
    transports = {"panel": _actor(_request("p-secret")), "cli": _cli_actor("shell"),
                  "channel": channel, "system": actions.SYSTEM}
    for label, by in transports.items():
        out = asyncio.run(actions.perform("skip", by=by, project="demo", issue="1"))
        assert not out.ok and out.code == actions.DENIED and label
        assert out.data["reason"] == base.NOT_ROLE and out.data["role"] == "operator"
    assert ran == [] and {s.id for s in asked} == {"ana", "shell", "U9", "system"}


def test_the_cli_is_the_break_glass_path_that_outranks_every_gate(monkeypatch):
    from beeverforge.cli import _cli_actor

    ran = []

    async def spy(**_kw):
        ran.append("approve_prod")
        return actions.done("approve_prod ran")

    monkeypatch.setattr(catalog, "CATALOG", {
        "approve_prod": dataclasses.replace(catalog.CATALOG["approve_prod"], run=spy)})
    board = actions.Actor(
        id="leo", display="Leo", via="panel",
        subject=Subject(id="leo", display="Leo", via="local", groups=("floor",),
                        roles=("operator",)))
    params = {"project": "demo", "issue": "1", "version": "1.0.0"}
    denied = asyncio.run(actions.perform("approve_prod", by=board, **params))
    assert not denied.ok and denied.code == actions.DENIED
    assert "approver" in denied.message and denied.data["reason"] == base.NOT_ROLE
    assert ran == []
    ok = asyncio.run(actions.perform("approve_prod", by=_cli_actor("shell"), **params))
    assert ok.ok and ran == ["approve_prod"]


@pytest.mark.whole_tree
def test_every_place_that_builds_an_actor_is_enumerated_and_carries_its_roles_or_subject():
    """#40's criterion, read from the source tree: a new place that builds an `Actor` fails here,
    and every transport that serves a person hands over `roles` or a `subject` rather than the
    legacy `admin=True` boolean."""
    found: dict[str, list[set[str]]] = {}
    for path in sorted((ROOT / "beeverforge").rglob("*.py")):
        for node in ast.walk(parsed(path)):
            if not (isinstance(node, ast.Call) and (
                    (isinstance(node.func, ast.Name) and node.func.id == "Actor")
                    or (isinstance(node.func, ast.Attribute) and node.func.attr == "Actor"))):
                continue
            rel = str(path.relative_to(ROOT))
            found.setdefault(rel, []).append(
                {kw.arg for kw in node.keywords if kw.arg})
    explicit = {
        "beeverforge/actions/catalog.py",
        "beeverforge/adapters/trigger/http.py",
        "beeverforge/api/app.py",
        "beeverforge/cli.py",
        "beeverforge/product/blockers_told.py",
        "beeverforge/product/queueing.py",
        "beeverforge/product/shared_files.py",
        "beeverforge/roles/door_acts.py",
        "beeverforge/roles/product_tools.py",
        "beeverforge/roles/techlead_tools.py",
        "beeverforge/runtime/later_deploy.py",
        "beeverforge/runtime/temporal/activities.py",
        "beeverforge/techlead/comments.py",
        "beeverforge/techlead/loop.py",
    }
    expected = explicit | {"beeverforge/actions/base.py"}
    assert set(found) == expected, sorted(set(found) ^ expected)
    for rel in sorted(explicit):
        for kwargs in found[rel]:
            assert kwargs & {"roles", "subject"}, (rel, kwargs)


def test_an_old_way_approval_reaches_the_row_when_the_credential_holds_admin_not_approver(
        monkeypatch):
    """ADR-0057 D5 release 1: the shared panel token stays `admin` and still reaches the old
    approver-login-and-password path, authenticated by the row itself."""
    from beeverforge.api.app import _actor
    from beeverforge.login_names import CLOSING_ENVS, SHARED_ENV

    for name in (*CLOSING_ENVS, "BEEVERFORGE_PROD_APPROVERS", "BEEVERFORGE_APPROVERS",
                 "BEEVERFORGE_IDENTITY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(SHARED_ENV, "shared-panel-secret")
    ran = []

    async def spy(**_kw):
        ran.append("approve_prod")
        return actions.done("approved")

    monkeypatch.setattr(catalog, "CATALOG", {
        "approve_prod": dataclasses.replace(catalog.CATALOG["approve_prod"], run=spy)})
    by = _actor(_request("shared-panel-secret"))
    assert by.roles == frozenset({"admin"})
    params = {"project": "demo", "issue": "1", "version": "1.0.0"}
    denied = asyncio.run(actions.perform("approve_prod", by=by, **params))
    assert not denied.ok and denied.code == actions.DENIED
    assert denied.data["reason"] == base.NOT_ROLE and denied.data["role"] == "approver"
    assert ran == []
    ok = asyncio.run(actions.perform("approve_prod", by=by, approver="alice", password="pw",
                                     **params))
    assert ok.ok and ran == ["approve_prod"]


def test_the_front_end_contract_names_the_role_refusal_and_the_role_fields():
    from pathlib import Path

    contract = (Path(__file__).resolve().parents[1] / "docs" / "reference" /
                "the-front-end-api.md").read_text(encoding="utf-8")
    assert "`not_role`" in contract and "`not_admin`" not in contract
    assert "`roles`" in contract and "`role`" in contract


def test_a_caller_on_an_open_deployment_holds_admin_and_never_approves_or_owns_the_product(
        monkeypatch):
    from beeverforge.api.app import _actor, whoami
    from beeverforge.login_names import CLOSING_ENVS

    for name in (*CLOSING_ENVS, "BEEVERFORGE_PROD_APPROVERS", "BEEVERFORGE_APPROVERS",
                 "BEEVERFORGE_IDENTITY"):
        monkeypatch.delenv(name, raising=False)

    by = _actor(_request(""))

    assert by.roles == frozenset({"admin"}), by.roles
    assert not by.has_role("approver") and not by.has_role("product-owner")
    assert whoami(_request(""))["roles"] == ["admin"]


@pytest.mark.parametrize("group", ["approver", "admin", "product-owner"])
def test_a_directory_group_named_like_a_role_grants_nothing_without_the_map(group):
    from beeverforge.identity import oidc
    from beeverforge.policy import authz
    from tests.test_the_roles_are_the_six_of_the_decision_record import Issuer, provider

    oidc.reset_cache()  # module-wide: another test's issuer must not answer this one's
    issuer = Issuer()
    who = provider(issuer).identify(credential=issuer.token(groups=[group, "product"]))

    assert authz.roles_of(who) == frozenset({"requester"}), authz.roles_of(who)
    assert group in who.groups, "the name still matches a project's allowlist"

    mapped = provider(issuer, **{oidc.GROUPS_ENV: f"{group}={group}"})
    assert mapped.identify(credential=issuer.token(groups=[group])).roles == (group,)
    oidc.reset_cache()


async def test_the_old_way_does_not_open_the_gate_to_an_actor_that_never_reached_it(monkeypatch):
    ran = []

    async def spy(**_kw):
        ran.append("approve_prod")
        return actions.done("approved")

    monkeypatch.setattr(catalog, "CATALOG", {
        "approve_prod": dataclasses.replace(catalog.CATALOG["approve_prod"], run=spy)})
    by = actions.Actor(id="U9", via="slack")

    out = await actions.perform("approve_prod", by=by, project="demo", issue="1",
                                version="1.0.0", approver="ana", password="pw")

    assert out.code == actions.DENIED and ran == [], out.message


@pytest.mark.parametrize("builder, approves", [
    ("beeverforge.techlead.loop:tech_lead_actor", False),
    ("beeverforge.roles.techlead_tools:_actor", False),
])
def test_the_tech_leads_own_name_never_holds_approver_or_product_owner(builder, approves):
    import importlib

    module, name = builder.split(":")
    by = getattr(importlib.import_module(module), name)()

    assert by.has_role("operator")
    assert by.has_role("approver") is approves and not by.has_role("product-owner")
