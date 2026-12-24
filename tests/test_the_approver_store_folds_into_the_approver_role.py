"""The legacy approver store folds into people holding the approver role.

The entries of `approvers.json`, `BEEVERFORGE_APPROVERS` and `BEEVERFORGE_APPROVERS_FILE` are
people holding the `approver` role until BeeverForge 1.1: both the salted scrypt entries this platform
writes and the legacy unsalted SHA-256 entries it still accepts. The verbs still write that store,
carry a deprecation notice and are safe to repeat; a write is atomic and a rerun completes it. A
corrupt store says its reason and neither grants silently nor denies silently.

The panel's approval dialog also says when the deployment turned the step-up off, and offers a
"sign in again" link that returns to the same card when an old sign-in was refused.
"""

from __future__ import annotations

import asyncio
import hashlib
import html as html_lib
import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import yaml
from fastapi.testclient import TestClient
from test_sso_is_a_row_the_core_ships import CLIENT, Issuer, flight_of
from typer.testing import CliRunner

from beeverforge import actions, approvals, former_names
from beeverforge.actions import base
from beeverforge.api.app import app as panel_app
from beeverforge.cli import app as cli_app
from beeverforge.contracts.manifest import Manifest
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.deprecations import removed_in
from beeverforge.identity import oidc
from beeverforge.identity.base import LOGIN_PATH, Subject
from beeverforge.identity.people import PeopleStore
from beeverforge.policy import authz
from beeverforge.registry import ProjectRegistry
from beeverforge.runtime import start_scope
from tests.test_a_refusal_is_not_an_answer import run as run_js
from tests.the_card_at_its_last_gate import at_its_last_gate

WINDOW_ENV = "BEEVERFORGE_APPROVAL_STEP_UP_SECONDS"
ROOT = Path(__file__).resolve().parents[1]


def _no_env(monkeypatch) -> None:
    for name in ("BEEVERFORGE_APPROVERS", "BEEVERFORGE_APPROVERS_FILE",
                 "BEEVERFORGE_PROD_APPROVERS", "BEEVERFORGE_PANEL_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def _file_store(tmp_path, monkeypatch, mapping: dict) -> Path:
    _no_env(monkeypatch)
    path = tmp_path / "approvers.json"
    path.write_text(json.dumps(mapping))
    monkeypatch.setenv("BEEVERFORGE_APPROVERS_FILE", str(path))
    return path


@pytest.fixture(autouse=True)
def _a_home_of_this_tests_own(tmp_path, monkeypatch):
    """The verbs write the default store under `HOME`: an entry left there grants `approver` to
    whoever a later test registers under the same login."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


# ── criterion 1: every legacy entry is an approver-role holder ──────────────────────────────────

def test_legacy_store_entries_are_approver_role_holders_with_scrypt_and_sha256(
        tmp_path, monkeypatch):
    legacy = hashlib.sha256(b"old-password").hexdigest()
    _file_store(tmp_path, monkeypatch, {
        "ana@acme.example": approvals.hash_password("new-password"),
        "old@acme.example": legacy,
    })

    for who in ("ana@acme.example", "old@acme.example"):
        assert "approver" in authz.roles_of(Subject(id=who, via="local"), env=os.environ), who
    assert "approver" not in authz.roles_of(Subject(id="other@acme.example", via="local"), env=os.environ)

    monkeypatch.delenv("BEEVERFORGE_APPROVERS_FILE", raising=False)
    monkeypatch.setenv("BEEVERFORGE_APPROVERS", json.dumps({
        "ana@acme.example": approvals.hash_password("new-password"),
        "old@acme.example": legacy,
    }))
    for who in ("ana@acme.example", "old@acme.example"):
        assert "approver" in authz.roles_of(Subject(id=who, via="local"), env=os.environ), who


def test_a_group_named_like_a_store_login_is_not_that_person(tmp_path, monkeypatch):
    _file_store(tmp_path, monkeypatch, {"ana": approvals.hash_password("a-password")})

    member = Subject(id="bia@acme.example", via="oidc", groups=("ana",))

    assert "approver" not in authz.roles_of(member, env=os.environ)


def test_the_default_approvers_json_grants_the_approver_role(tmp_path, monkeypatch):
    _no_env(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / ".beeverforge" / "approvers.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "ana@acme.example": approvals.hash_password("new-password"),
        "old@acme.example": hashlib.sha256(b"old-password").hexdigest(),
    }))
    monkeypatch.delenv("BEEVERFORGE_APPROVERS_FILE", raising=False)

    for who in ("ana@acme.example", "old@acme.example"):
        assert "approver" in authz.roles_of(Subject(id=who, via="local"), env=os.environ), who


def test_the_former_environment_names_carry_the_approver_role(tmp_path, monkeypatch):
    # `carry_over` writes the environment itself: recorded here first, so the teardown removes what
    # it wrote and no later test inherits ana's grant
    for name in ("BEEVERFORGE_APPROVERS", "BEEVERFORGE_APPROVERS_FILE"):
        monkeypatch.setenv(name, "")
    _no_env(monkeypatch)
    monkeypatch.setenv("OPENFACTORY_APPROVERS", json.dumps({
        "ana@acme.example": approvals.hash_password("new-password")}))
    former_names.carry_over()
    assert "approver" in authz.roles_of(Subject(id="ana@acme.example", via="local"), env=os.environ)

    monkeypatch.delenv("BEEVERFORGE_APPROVERS", raising=False)
    path = tmp_path / "legacy-approvers.json"
    path.write_text(json.dumps({
        "old@acme.example": hashlib.sha256(b"old-password").hexdigest()}))
    monkeypatch.setenv("OPENFACTORY_APPROVERS_FILE", str(path))
    former_names.carry_over()
    assert "approver" in authz.roles_of(Subject(id="old@acme.example", via="local"), env=os.environ)


def test_a_malformed_legacy_entry_is_never_granted_and_is_said(tmp_path, monkeypatch, caplog):
    _file_store(tmp_path, monkeypatch, {
        "bad@acme.example": None,
        "good@acme.example": approvals.hash_password("a-password"),
    })
    caplog.set_level(logging.DEBUG, logger="beeverforge.policy")

    assert "approver" not in authz.roles_of(Subject(id="bad@acme.example", via="local"), env=os.environ)
    assert "approver" in authz.roles_of(Subject(id="good@acme.example", via="local"), env=os.environ)
    assert "BEEVERFORGE_APPROVER_ENTRY_UNUSABLE" in caplog.text
    assert "bad@acme.example" in caplog.text


# ── criterion 2: the verbs grant/revoke the role, say deprecated, are safe to repeat ───────────

def test_the_approver_verbs_grant_and_revoke_the_role_with_a_deprecation_notice(
        tmp_path, monkeypatch):
    path = _file_store(tmp_path, monkeypatch, {})
    runner = CliRunner()

    added = runner.invoke(cli_app, ["approver", "add", "ana@acme.example"],
                          input="pw-123456\npw-123456\n")
    assert added.exit_code == 0, added.output
    assert "deprecated" in added.output.lower()
    assert "roles:" in added.output and "group map" in added.output
    assert f"until BeeverForge {removed_in('approver-store')}" in added.output
    assert "approver" in authz.roles_of(Subject(id="ana@acme.example", via="local"), env=os.environ)

    again = runner.invoke(cli_app, ["approver", "add", "ana@acme.example"],
                          input="pw-654321\npw-654321\n")
    assert again.exit_code == 0, again.output
    assert "deprecated" in again.output.lower()
    assert sorted(json.loads(path.read_text())) == ["ana@acme.example"]
    assert "approver" in authz.roles_of(Subject(id="ana@acme.example", via="local"), env=os.environ)

    removed = runner.invoke(cli_app, ["approver", "remove", "ana@acme.example"])
    assert removed.exit_code == 0, removed.output
    assert "deprecated" in removed.output.lower()
    assert "approver" not in authz.roles_of(Subject(id="ana@acme.example", via="local"), env=os.environ)

    repeat = runner.invoke(cli_app, ["approver", "remove", "ana@acme.example"])
    assert "Traceback" not in repeat.output
    assert json.loads(path.read_text()) == {}
    assert "approver" not in authz.roles_of(Subject(id="ana@acme.example", via="local"), env=os.environ)


# ── criterion 3: a corrupt store says why, and a stopped step leaves nothing half done ──────────

@pytest.fixture
def demo_at_gate(monkeypatch, tmp_path):
    project = Project(name="demo", repo_path=str(tmp_path / "no-demo-repo"),
                      tracker=ProviderRef(kind="github", repo="o/demo"))
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(start_scope, "refusal", lambda project, ref: "")
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv(WINDOW_ENV, "0")
    monkeypatch.delenv("BEEVERFORGE_PROD_APPROVERS", raising=False)
    at_its_last_gate(monkeypatch)
    sent: list[dict] = []

    async def connect():
        return object()

    async def approve_job(client, project, issue, **kw):
        sent.append({"project": project, "issue": issue, **kw})

    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", connect)
    monkeypatch.setattr("beeverforge.runtime.temporal.view.approve_job", approve_job)
    return sent


def test_a_corrupt_store_is_a_visible_reason_and_is_not_granted(tmp_path, monkeypatch, caplog):
    _file_store(tmp_path, monkeypatch, {})
    (tmp_path / "approvers.json").write_text("{not json")
    caplog.set_level(logging.DEBUG, logger="beeverforge.policy")

    assert "approver" not in authz.roles_of(Subject(id="ana@acme.example", via="local"), env=os.environ)
    assert "BEEVERFORGE_APPROVER_STORE_UNREADABLE" in caplog.text
    assert "not JSON" in caplog.text

    caplog.clear()
    monkeypatch.delenv("BEEVERFORGE_APPROVERS_FILE", raising=False)
    monkeypatch.setenv("BEEVERFORGE_APPROVERS", "{not json")
    assert "approver" not in authz.roles_of(Subject(id="ana@acme.example", via="local"), env=os.environ)
    assert "BEEVERFORGE_APPROVER_STORE_UNREADABLE" in caplog.text
    assert "not JSON" in caplog.text


async def test_a_corrupt_store_refuses_a_signed_in_approval_with_its_reason(
        tmp_path, monkeypatch, demo_at_gate):
    _file_store(tmp_path, monkeypatch, {})
    (tmp_path / "approvers.json").write_text("{not json")
    subject = Subject(id="ana@acme.example", display="Ana", via="local")
    by = actions.Actor(id="ana@acme.example", display="Ana", via="panel", admin=True,
                       subject=subject)

    out = await actions.perform("approve_prod", by=by, project="demo", issue="7",
                                version="1.2.0")

    assert out.code == actions.UNAVAILABLE, out
    assert "not JSON" in out.message and "approver" in out.message.lower()
    assert demo_at_gate == []


@pytest.mark.parametrize("row", ["approve_prod", "promote"])
@pytest.mark.parametrize("granted", ["the host's list", "a group's role", "the registry"])
def test_nobody_approves_while_the_store_cannot_be_read_whatever_grants_them(
        tmp_path, monkeypatch, granted, row):
    path = _file_store(tmp_path, monkeypatch, {"bia@acme.example": None})
    roles = frozenset({"approver"}) if granted == "a group's role" else frozenset()
    ana = Subject(id="ana@acme.example", via="oidc", roles=roles)
    project = Project(name="demo", repo_path=".", tracker=ProviderRef(kind="github", repo="a/b"),
                      roles={"approver": [ana.id]} if granted == "the registry" else {})
    if granted == "the host's list":
        monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", ana.id)

    def asked():
        return authz.may(ana, action=actions.CATALOG[row], project=project, env=os.environ)

    assert asked().allowed, "an entry that is not a hash costs only its own login"
    path.write_text("{not json")
    refused = asked()
    assert (refused.allowed, refused.unavailable) == (False, True) and "not JSON" in refused.why
    path.unlink()
    assert asked().allowed, "no store is not one that cannot be read"


@pytest.mark.parametrize("verb", ["add", "remove"])
def test_a_step_stopped_halfway_leaves_the_old_store_whole_and_a_rerun_completes(
        verb, tmp_path, monkeypatch):
    before_mapping = {
        "ana@acme.example": approvals.hash_password("a-password"),
        "old@acme.example": hashlib.sha256(b"old-password").hexdigest(),
    }
    path = _file_store(tmp_path, monkeypatch, before_mapping)
    before = path.read_bytes()
    real_replace = os.replace

    def stopped(*args, **kwargs):
        raise OSError("disk full before the replace")

    monkeypatch.setattr("beeverforge.util.filelock.os.replace", stopped)
    with pytest.raises(OSError):
        if verb == "add":
            approvals.add_approver("bia@acme.example", "a-password")
        else:
            approvals.remove_approver("ana@acme.example")

    assert path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir()) == ["approvers.json"]

    monkeypatch.setattr("beeverforge.util.filelock.os.replace", real_replace)
    if verb == "add":
        approvals.add_approver("bia@acme.example", "a-password")
        assert sorted(json.loads(path.read_text())) == [
            "ana@acme.example", "bia@acme.example", "old@acme.example"]
        assert approvals.verify_approver("bia@acme.example", "a-password",
                                         ["bia@acme.example"]) is True
    else:
        assert approvals.remove_approver("ana@acme.example") is True
        assert sorted(json.loads(path.read_text())) == ["old@acme.example"]
        assert approvals.verify_approver("ana@acme.example", "a-password",
                                         ["ana@acme.example"]) is False


# ── criterion 4: the salted scrypt wording, legacy SHA-256 still accepted ───────────────────────

def test_the_wording_says_salted_scrypt_and_legacy_sha256_still_accepted():
    doc = approvals.__doc__ or ""
    assert "salted scrypt" in doc and "SHA-256" in doc and "legacy" in doc.lower()

    help_text = CliRunner().invoke(cli_app, ["approver", "add", "--help"]).output
    assert "salted scrypt" in help_text
    assert "SHA-256" in help_text and "legacy" in help_text.lower()

    example = (ROOT / ".env.example").read_text()
    assert "salted scrypt" in example
    assert "SHA-256" in example and "legacy" in example.lower()


# ── criterion 5: an existing legacy store keeps working unchanged ───────────────────────────────

async def test_an_existing_legacy_store_keeps_working_unchanged_for_the_release(
        tmp_path, monkeypatch, demo_at_gate):
    mapping = {
        "ana@acme.example": approvals.hash_password("a-password"),
        "old@acme.example": hashlib.sha256(b"old-password").hexdigest(),
    }
    path = _file_store(tmp_path, monkeypatch, mapping)
    before = path.read_bytes()

    old_way = await actions.perform("approve_prod", by=actions.SYSTEM, project="demo",
                                    issue="7", version="1.2.0",
                                    approver="old@acme.example", password="old-password")
    signed_in = await actions.perform(
        "approve_prod", by=actions.Actor(
            id="ana@acme.example", display="Ana", via="panel", admin=True,
            subject=Subject(id="ana@acme.example", display="Ana", via="local")),
        project="demo", issue="7", version="1.2.0")

    assert old_way.ok and old_way.data["approver"] == "old@acme.example (via approvers-store)"
    assert signed_in.ok and signed_in.data["approver"] == "ana@acme.example"
    assert path.read_bytes() == before


# ── the carried dialog criteria from #1231 ──────────────────────────────────────────────────────

@pytest.fixture
def promote_client(tmp_path, monkeypatch):
    from beeverforge.login_names import CLOSING_ENVS

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.delenv("BEEVERFORGE_IDENTITY", raising=False)
    for name in CLOSING_ENVS:
        monkeypatch.delenv(name, raising=False)
    project = Project(name="demo", repo_path=str(tmp_path / "repo"),
                      tracker=ProviderRef(kind="github", repo="o/demo"))
    ProjectRegistry().add(project)

    class _Forge:
        def latest_tag(self):
            return "v1.0.0"

    monkeypatch.setattr("beeverforge.actions.catalog._forge_and_manifest",
                        lambda name: (project, Manifest(), _Forge()))
    return TestClient(panel_app)


def test_the_approve_dialog_says_when_step_up_is_off(promote_client, monkeypatch):
    monkeypatch.setenv(WINDOW_ENV, "0")
    off = promote_client.get("/api/promote/demo/7").json()
    monkeypatch.delenv(WINDOW_ENV, raising=False)
    default = promote_client.get("/api/promote/demo/7").json()

    assert off["step_up_seconds"] == 0
    assert default["step_up_seconds"] == 300

    def shown(info: dict) -> str:
        return run_js(
            f"routes={{'/api/promote/demo/7':[{{status:200,body:{json.dumps(info)}}}]}};"
            "await openPromote('demo','7');return shown",
            "openPromote", "promoteDialog", "promoteStepUpLink", "_promoteDialogShow",
            stubs="let shown='';function modal(h){shown=h}document.querySelectorAll=()=>[];"
                  "let _sug={};")

    off_html, default_html = shown(off), shown(default)

    assert 'id="pv_stepup"' in off_html
    assert "Step-up is off" in off_html
    assert f"{WINDOW_ENV}=0" in off_html
    assert "Confirm release" in off_html
    note, button = off_html.index('id="pv_stepup"'), off_html.index('data-act="submitPromote"')
    assert note < button and "</div>" not in off_html[note:button], (
        "the note is not beside the approve button")
    assert 'id="pv_stepup"' not in default_html
    assert "Step-up is off" not in default_html


@pytest.fixture
def sso_panel(demo_at_gate, monkeypatch):
    issuer = Issuer()
    oidc.reset_cache()
    monkeypatch.setenv("BEEVERFORGE_IDENTITY", "oidc")
    monkeypatch.setenv(oidc.ISSUER_ENV, issuer.issuer)
    monkeypatch.setenv(oidc.CLIENT_ID_ENV, CLIENT)
    for name in (oidc.CLIENT_SECRET_ENV, oidc.REDIRECT_ENV, oidc.GROUPS_ENV,
                 "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(oidc, "_http_json", issuer.fetch)
    monkeypatch.setattr(oidc, "_http_post_form", issuer.post)
    monkeypatch.delenv(WINDOW_ENV, raising=False)
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", "ana@acme.example")
    yield TestClient(panel_app), issuer
    oidc.reset_cache()


def _sign_in(client: TestClient, issuer: Issuer, path: str, *, auth_time: int) -> dict:
    out = client.get(path, follow_redirects=False)
    assert out.status_code == 302, out.text
    flight = flight_of(client)
    issuer.answer = {"id_token": issuer.token(nonce=flight["n"], auth_time=auth_time)}
    back = client.get(f"/auth/callback?code=c0de&state={flight['s']}", follow_redirects=False)
    assert back.status_code == 302, back.text
    return parse_qs(urlparse(out.headers["location"]).query)


def test_the_dialog_offers_sign_in_again_on_an_old_sign_in_and_it_returns_to_the_card(
        sso_panel, monkeypatch):
    client, issuer = sso_panel
    now = int(time.time())
    _sign_in(client, issuer, f"{LOGIN_PATH}?next=/p/demo/card/7", auth_time=now - 3600)
    token = client.cookies[oidc.TOKEN_COOKIE]
    stale = client.post("/api/temporal/approve/demo/7", json={"version": "1.2.0"},
                        headers={"authorization": f"Bearer {token}"})
    assert stale.status_code == 403, stale.text
    detail = stale.json()["detail"]
    assert f"{LOGIN_PATH}?step_up=1" in detail

    html = run_js(
        "nodes['#pv_login']=node();nodes['#pv_login'].value='ana@acme.example';"
        "nodes['#pv_pass']=node();nodes['#pv_pass'].value='typed-password';"
        "nodes['#pv_ver']=node();nodes['#pv_ver'].value='1.2.0';"
        "nodes['#pv_comment']=node();nodes['#pv_comment'].value='';"
        f"routes={{'/api/temporal/approve/demo/7':[{{status:403,body:{{detail:"
        f"{json.dumps(detail)}}}}}]}};"
        "await submitPromote('demo','7');return shown",
        "submitPromote", "promoteDialog", "promoteStepUpLink", "_promoteDialogShow",
        stubs="let shown='';function modal(h){shown=h}function closeModal(){}"
              "document.querySelectorAll=()=>[];let _promoteInfo={};let _sug={};")
    assert "Sign in again" in html
    found = re.search(r'<a id="pv_signin_again" href="([^"]+)"', html)
    assert found, html
    href = html_lib.unescape(found.group(1))
    parsed = urlparse(href)
    assert parsed.path == LOGIN_PATH
    query = parse_qs(parsed.query)
    assert query["step_up"] == ["1"]
    assert query["next"] == ["/p/demo/card/7"]

    out = client.get(href, follow_redirects=False)
    assert out.status_code == 302, out.text
    asked = parse_qs(urlparse(out.headers["location"]).query)
    assert asked["max_age"] == ["300"]
    flight = flight_of(client)
    issuer.answer = {"id_token": issuer.token(nonce=flight["n"], auth_time=int(time.time()))}
    back = client.get(f"/auth/callback?code=c0de&state={flight['s']}", follow_redirects=False)
    assert back.status_code == 302, back.text
    assert back.headers["location"] == "/p/demo/card/7"


# ── no verb creates an approver: an id the host grants is invited at the host only ────────────────

GRANTED = "boss@acme.test"
ADMIN = base.Actor(id="adm@acme.test", via="panel", admin=True, roles=frozenset({"admin"}))
HOST = base.Actor(id="root", via="cli", admin=True, roles=frozenset({"admin"}))


@pytest.fixture
def people(tmp_path, monkeypatch):
    """A local deployment that keeps who was invited, with nobody granted `approver` yet."""
    _file_store(tmp_path, monkeypatch, {})
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    registry = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(registry))
    return PeopleStore()


def _in_the_store(tmp_path, monkeypatch):
    _file_store(tmp_path, monkeypatch, {GRANTED: approvals.hash_password("x" * 12)})


def _in_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv(authz.PROD_APPROVERS_ENV, f"other@acme.test, {GRANTED}")


def _in_a_project(tmp_path, monkeypatch):
    (tmp_path / "registry.yaml").write_text(yaml.safe_dump({"projects": {"demo": {
        "name": "demo", "repo_path": str(tmp_path), "roles": {"approver": [GRANTED]}}}}))


GRANTS = [_in_the_store, _in_the_environment, _in_a_project]


def _invite(person: str, by: base.Actor = ADMIN, **more):
    return asyncio.run(actions.perform("people_invite", by=by, person=person, **more))


@pytest.mark.parametrize("grant", GRANTS)
@pytest.mark.parametrize("spelled", [GRANTED, f"  {GRANTED.upper()} "])
def test_an_admin_cannot_invite_an_id_the_host_grants_approver(
        people, tmp_path, monkeypatch, grant, spelled):
    grant(tmp_path, monkeypatch)

    said = _invite(spelled)

    assert said.code == base.DENIED and "beeverforge people invite" in said.message
    assert PeopleStore().pending() == []


@pytest.mark.parametrize("grant", GRANTS)
def test_the_host_still_invites_an_approver_and_the_link_registers(
        people, tmp_path, monkeypatch, grant):
    grant(tmp_path, monkeypatch)

    said = _invite(GRANTED, by=HOST)

    assert said.ok, said.message
    [pending] = PeopleStore().pending()
    assert pending.from_host is True


def test_an_admin_still_invites_an_id_the_host_grants_nothing(people, tmp_path, monkeypatch):
    _in_the_environment(tmp_path, monkeypatch)

    assert _invite("colleague@acme.test").ok


def test_a_project_that_names_an_area_as_approver_closes_invitations_to_it(
        people, tmp_path, monkeypatch):
    (tmp_path / "registry.yaml").write_text(yaml.safe_dump({"projects": {"demo": {
        "name": "demo", "repo_path": str(tmp_path), "roles": {"approver": ["product"]}}}}))

    assert _invite("anyone@acme.test", product=True).code == base.DENIED
    assert _invite("anyone@acme.test").ok


def test_somebody_already_registered_is_answered_as_before(people, tmp_path, monkeypatch):
    token, _inv = people.invite(GRANTED, by="root", from_host=True)
    people.register(token=token, display="Boss", password="a long enough password")
    _in_the_environment(tmp_path, monkeypatch)

    said = _invite(GRANTED)

    assert said.code == base.INVALID and "already registered" in said.message


@pytest.mark.parametrize("grant", GRANTS)
def test_a_link_issued_before_the_grant_no_longer_registers(people, tmp_path, monkeypatch, grant):
    assert _invite(GRANTED).ok
    token, _inv = people.invite(GRANTED, by="adm@acme.test")
    grant(tmp_path, monkeypatch)

    said = PeopleStore().register(token=token, display="", password="a long enough password")

    assert isinstance(said, str) and "beeverforge people invite" in said
    assert PeopleStore().people() == []


def _store_cut_short(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_APPROVERS", "{not json")


def _registry_cut_short(tmp_path, monkeypatch):
    (tmp_path / "registry.yaml").write_text("projects: [unclosed")


@pytest.mark.parametrize("broken", [_store_cut_short, _registry_cut_short])
def test_a_grant_source_that_cannot_be_read_lets_nobody_through(
        people, tmp_path, monkeypatch, broken):
    token, _inv = people.invite("earlier@acme.test", by="adm@acme.test")
    broken(tmp_path, monkeypatch)

    said = _invite("colleague@acme.test")
    registered = PeopleStore().register(token=token, display="", password="a long enough password")

    assert said.code == base.UNAVAILABLE, said.message
    assert isinstance(registered, str) and "could not be read" in registered
