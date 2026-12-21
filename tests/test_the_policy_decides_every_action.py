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
