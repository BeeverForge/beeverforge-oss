"""#41 — the six roles of the decision record, declared on every row and mapped by every provider."""

from __future__ import annotations

import asyncio
import dataclasses
import re
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from beeverforge import actions
from beeverforge.actions import base, catalog
from beeverforge.identity import oidc
from beeverforge.identity.base import Subject
from beeverforge.identity.local import (
    BOARD_PEOPLE_ENV,
    BOARD_SHARED_ENV,
    PEOPLE_ENV,
    PRODUCT_PEOPLE_ENV,
    PRODUCT_SHARED_ENV,
    SHARED_ENV,
    LocalIdentity,
)
from beeverforge.policy import authz, vocabulary
from tests.test_sso_is_a_row_the_core_ships import Issuer, provider


@pytest.fixture(autouse=True)
def _fresh_oidc_cache():
    oidc.reset_cache()
    yield
    oidc.reset_cache()


def test_the_roles_are_the_six_the_decision_record_names():
    assert tuple(vocabulary.ROLES) == ("viewer", "requester", "product-owner", "operator",
                                       "approver", "admin",
                                       "producer")  # the seventh is #263's, proposed in D3
    assert not vocabulary.satisfies(vocabulary.ADMIN, vocabulary.PRODUCT_OWNER)
    assert not vocabulary.satisfies(vocabulary.ADMIN, vocabulary.APPROVER)
    assert not vocabulary.satisfies(vocabulary.ADMIN, vocabulary.PRODUCER)


def test_every_rows_role_belongs_to_its_scope():
    """ADR-0057 D3: a row whose role's area does not hold its scope can never be reached."""
    for name, spec in catalog.CATALOG.items():
        assert vocabulary.satisfies(spec.role, spec.role), name
        assert spec.scope in vocabulary.ROLE_AREAS[spec.role], (name, spec.role, spec.scope)


def test_every_row_declares_a_role_and_every_installation_row_needs_admin():
    assert all(spec.role in vocabulary.ROLES for spec in catalog.CATALOG.values())
    assert {n: spec.role for n, spec in catalog.CATALOG.items()
            if spec.installation and spec.role != "admin"} == {}
    for name in ("project_add", "people_invite", "poller_pause", "project_set_preview",
                 "project_set_box_image"):
        assert catalog.CATALOG[name].role == "admin", name
    assert catalog.CATALOG["approve_prod"].role == "approver"
    assert catalog.CATALOG["product_accept"].role == "product-owner"
    assert catalog.CATALOG["product_say"].role == "requester"
    assert catalog.CATALOG["product_status"].role == "viewer"
    assert actions.ActionSpec(name="x", summary="x", run=lambda **_: None).role == ""


def test_each_identity_provider_maps_its_groups_onto_the_roles():
    for env, roles in ((PRODUCT_PEOPLE_ENV, ("requester",)), (BOARD_PEOPLE_ENV, ("operator",)),
                       (PEOPLE_ENV, ("admin",)), (SHARED_ENV, ("admin",)),
                       (PRODUCT_SHARED_ENV, ("requester",)), (BOARD_SHARED_ENV, ("operator",))):
        value = "tok" if env in (SHARED_ENV, PRODUCT_SHARED_ENV, BOARD_SHARED_ENV) else "tok:x:X"
        who = LocalIdentity(env={env: value}).identify(credential="tok")
        assert who.roles == roles, env

    class _Sessions:
        def session_of(self, token):
            return SimpleNamespace(id="bia", display="Bia",
                                   groups=("product",) if token == "s-product" else ())

        def has_people(self):
            return True

    sessions = LocalIdentity(env={}, store=_Sessions())
    assert sessions.identify(credential="s-product").roles == ("requester",)
    assert sessions.identify(credential="s-plain").roles == ("admin",)

    oidc.reset_cache()
    issuer = Issuer()
    mapped = provider(issuer, **{oidc.GROUPS_ENV:
                                 "eng-leads=operator,release-board=approver,BF-BA=product"})
    for group, role in (("eng-leads", "operator"), ("release-board", "approver"),
                        ("BF-BA", "requester")):
        assert mapped.identify(credential=issuer.token(groups=[group])).roles == (role,), group
    assert provider(issuer).identify(credential=issuer.token(groups=["Everyone"])).roles == (
        "admin",)


def test_per_project_lists_keep_working_as_lists_of_role_holders(monkeypatch):
    for env in ("BEEVERFORGE_PROD_APPROVERS", "BEEVERFORGE_APPROVERS"):
        monkeypatch.delenv(env, raising=False)
    project = SimpleNamespace(admins=["u-op"],
                              product=SimpleNamespace(admins=["u-po"], enabled=True), roles=None)
    op, po = Subject(id="u-op", via="slack"), Subject(id="u-po", via="slack")
    assert authz.may(op, action=catalog.CATALOG["merge"], project=project).allowed
    denied = authz.may(po, action=catalog.CATALOG["merge"], project=project)
    assert not denied.allowed and "operator" in denied.why
    assert authz.may(po, action=catalog.CATALOG["product_accept"], project=project).allowed
    assert not authz.may(op, action=catalog.CATALOG["product_accept"], project=project).allowed
    admin = Subject(id="root", via="local", roles=("admin",))
    for row in ("product_accept", "approve_prod"):
        assert not authz.may(admin, action=catalog.CATALOG[row], project=project).allowed


def test_an_anonymous_credential_cannot_match_a_group_named_grant(monkeypatch):
    """ADR-0057 D1: an anonymous subject holds exactly its own row's role, never a grant by group
    name; the shared product token stays a requester where the project lists `product`."""
    for env in ("BEEVERFORGE_PROD_APPROVERS", "BEEVERFORGE_APPROVERS"):
        monkeypatch.delenv(env, raising=False)
    project = SimpleNamespace(admins=["floor"],
                              product=SimpleNamespace(admins=["product"], enabled=True), roles=None)
    shared = LocalIdentity(env={PRODUCT_SHARED_ENV: "ptok"}).identify(credential="ptok")
    found = authz.roles_of(shared, project)
    assert found == frozenset({"requester"})
    denied = authz.may(shared, action=catalog.CATALOG["product_accept"], project=project)
    assert not denied.allowed and "product-owner" in denied.why
    named = LocalIdentity(env={PRODUCT_PEOPLE_ENV: "ptok:ana:Ana"}).identify(credential="ptok")
    assert authz.roles_of(named, project) == frozenset({"requester", "product-owner"})


def test_a_projects_roles_map_grants_the_roles_it_names(monkeypatch):
    from beeverforge.contracts.project import Project

    for env in ("BEEVERFORGE_PROD_APPROVERS", "BEEVERFORGE_APPROVERS"):
        monkeypatch.delenv(env, raising=False)
    project = Project(name="demo", repo_path="/tmp/demo",
                      roles={"operator": ["u-op"], "product-owner": ["u-po"],
                             "approver": ["u-ap"]})
    for ident, row in (("u-op", "merge"), ("u-po", "product_accept"),
                       ("u-ap", "approve_prod")):
        who = Subject(id=ident, via="local")
        assert authz.may(who, action=catalog.CATALOG[row], project=project).allowed, (ident, row)
    assert not authz.may(Subject(id="nobody", via="local"),
                         action=catalog.CATALOG["merge"], project=project).allowed


def test_a_projects_registry_entry_writes_roles_only_when_it_grants_some(tmp_path):
    from beeverforge.contracts.project import Project
    from beeverforge.registry import ProjectRegistry

    written = tmp_path / "registry.yaml"
    registry = ProjectRegistry(written)
    registry.add(Project(name="plain", repo_path="/srv/plain"))
    registry.add(Project(name="granted", repo_path="/srv/granted",
                         roles={"operator": ["u-op"], "approver": ["u-ap"]}))
    entries = yaml.safe_load(written.read_text(encoding="utf-8"))["projects"]
    assert "roles" not in entries["plain"]
    assert entries["granted"]["roles"] == {"operator": ["u-op"], "approver": ["u-ap"]}
    assert registry.get("plain").roles == {}
    assert registry.get("granted").roles == {"operator": ["u-op"], "approver": ["u-ap"]}


def test_a_board_token_says_it_is_deprecated(caplog):
    for env, value in ((BOARD_PEOPLE_ENV, "btok:leo:Leo"), (BOARD_SHARED_ENV, "btok")):
        caplog.clear()
        with caplog.at_level("WARNING", logger="beeverforge.identity"):
            who = LocalIdentity(env={env: value}).identify(credential="btok")
        assert who is not None and who.roles == ("operator",)
        assert "BEEVERFORGE_BOARD_TOKEN_DEPRECATED" in caplog.text, env


def test_people_invite_deprecates_only_the_board_option(monkeypatch):
    from typer.testing import CliRunner

    from beeverforge import actions, cli
    from beeverforge.cli import app as cli_app

    monkeypatch.setattr(cli, "_shell_user", lambda: "roberto")

    def fake_perform(name, **params):
        return actions.done("invited", link="/auth/register?invite=tok")

    monkeypatch.setattr(cli, "_perform", fake_perform)
    # CI sets GITHUB_ACTIONS, which makes typer force terminal styling and wrap each option's
    # dashes in escape codes; a plain render plus ANSI removal reads the option names it says.
    ansi = re.compile(r"\x1b\[[0-9;]*m")
    plain = {"TERM": "dumb", "NO_COLOR": "1", "COLUMNS": "200"}
    help_text = ansi.sub("", CliRunner().invoke(
        cli_app, ["people", "invite", "--help"], env=plain).output)
    product_help = next(line for line in help_text.splitlines() if "--product" in line)
    board_help = next(line for line in help_text.splitlines() if "--board" in line)
    assert "DEPRECATED" not in product_help and "DEPRECATED" in board_help, help_text
    product = ansi.sub("", CliRunner().invoke(
        cli_app, ["people", "invite", "ana", "--product"], env=plain).output)
    board = ansi.sub("", CliRunner().invoke(
        cli_app, ["people", "invite", "ana", "--board"], env=plain).output)
    assert "deprecated" not in product, product
    assert "--board is deprecated" in board, board


@pytest.mark.parametrize(("row", "role", "held"), [
    ("project_add", "admin", ("operator",)),
    ("merge", "operator", ("requester",)),
    ("product_accept", "product-owner", ("requester",)),
    ("product_say", "requester", ("viewer",)),
    ("approve_prod", "approver", ("admin",)),
])
def test_a_credential_without_the_role_is_refused_naming_the_role(row, role, held, monkeypatch):
    ran = []

    async def spy(**_kw):
        ran.append(row)
        return actions.done("ran")

    monkeypatch.setattr(catalog, "CATALOG", {
        n: dataclasses.replace(spec, run=spy) for n, spec in catalog.CATALOG.items()})
    by = actions.Actor(id="someone", display="Somebody", via="panel",
                       subject=Subject(id="someone", display="Somebody", via="local", roles=held))
    spec = catalog.CATALOG[row]
    params = {p: "1.0.0" if p == "version" else True if p == "yes" else "x"
              for p in spec.required}
    out = asyncio.run(actions.perform(row, by=by, **params))
    assert not out.ok and out.code == actions.DENIED
    assert out.data["reason"] == base.NOT_ROLE and out.data["role"] == role
    assert role in out.message and ran == []


def _client(tmp_path, monkeypatch) -> TestClient:
    from beeverforge.login_names import CLOSING_ENVS

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.delenv("BEEVERFORGE_IDENTITY", raising=False)
    for name in CLOSING_ENVS:
        monkeypatch.delenv(name, raising=False)
    from beeverforge.api.app import app

    return TestClient(app)


def test_the_catalogue_and_the_command_line_list_each_rows_role(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    listed = client.get("/api/actions").json()
    assert [row["name"] for row in listed] == list(actions.names())
    assert {row["name"]: row["role"] for row in listed} == {
        name: spec.role for name, spec in catalog.CATALOG.items()}
    from beeverforge.cli import app as cli
    out = CliRunner().invoke(cli, ["actions"])
    assert out.exit_code == 0, out.output
    lines = {line[:30].rstrip(): line for line in out.output.splitlines() if line.strip()}
    for name, spec in catalog.CATALOG.items():
        assert name in lines and lines[name][30:44].rstrip() == spec.role, name


def test_whoami_lists_the_roles_of_the_credential_asking(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    monkeypatch.setenv(PEOPLE_ENV, "op-secret:ana:Ana")
    monkeypatch.setenv("BEEVERFORGE_BOARD_TOKENS", "bd-secret:leo:Leo")
    monkeypatch.setenv(PRODUCT_PEOPLE_ENV, "ba-secret:bia:Bia")
    for credential, roles in (("op-secret", ["admin"]), ("bd-secret", ["operator"]),
                              ("ba-secret", ["requester"])):
        said = client.get("/api/whoami", headers={"authorization": f"Bearer {credential}"})
        assert said.status_code == 200 and said.json()["roles"] == roles, (credential, said.text)


def test_a_viewer_asks_the_tech_lead_for_nothing_and_an_unlisted_product_row_has_no_role():
    for name in ("product_ask_queue", "product_ask_reorder"):
        assert catalog.CATALOG[name].role == "requester", name
    # the proposed order writes nothing: `product_promote` is where the work is started
    assert catalog.CATALOG["product_queue"].role == "viewer"
    new = actions.ActionSpec(name="product_something_new", summary="x", run=lambda **_: None,
                             scope=vocabulary.PRODUCT)
    assert catalog._role_of(new) == ""
