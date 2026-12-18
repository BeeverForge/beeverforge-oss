"""Production is approved by the person who is signed in and holds the approver role (#1231).

What is real here: the action layer's `perform`, the card's door, the approver file store
(`approvals.py` on a real file), the local provider's password check (`approvals` scrypt) and the
OIDC provider's own id_token verification (a real RSA key signs the tokens). What is faked: the
durable engine's signal (`approve_job`) and the people store's rows, by the doubles below.
"""

from __future__ import annotations

import json
import logging
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from beeverforge import actions, approvals
from beeverforge.identity import oidc
from beeverforge.identity.base import Subject
from beeverforge.identity.local import LocalIdentity
from beeverforge.identity.oidc import OidcIdentity
from beeverforge.identity.people import Person, Snapshot
from tests.the_card_at_its_last_gate import at_its_last_gate

WINDOW_ENV = "BEEVERFORGE_APPROVAL_STEP_UP_SECONDS"
ISSUER = "https://sso.acme.example"
CLIENT = "beeverforge-panel"


# ── doubles ─────────────────────────────────────────────────────────────────────────────────────

class _People:
    """The people store, as far as the local provider reads it: one fold."""

    def __init__(self, **passwords: str) -> None:
        self._snap = Snapshot(people={
            ident: Person(id=ident, password_hash=approvals.hash_password(pw))
            for ident, pw in passwords.items()})

    def snapshot(self) -> Snapshot:
        return self._snap

    def has_people(self) -> bool:
        return bool(self._snap.people)

    def session_of(self, token: str):
        return None


class _Issuer:
    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def fetch(self, url: str) -> dict:
        if url.endswith("/.well-known/openid-configuration"):
            return {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/keys"}
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        return {"keys": [{**jwk, "kid": "k1", "use": "sig", "alg": "RS256"}]}

    def token(self, **claims) -> str:
        now = int(time.time())
        body = {"iss": ISSUER, "aud": CLIENT, "sub": "sub-1", "email": "ana@acme.example",
                "email_verified": True, "iat": now, "exp": now + 3600, **claims}
        body = {k: v for k, v in body.items() if v is not None}
        return jwt.encode(body, self.key, algorithm="RS256", headers={"kid": "k1"})


def _oidc(issuer: _Issuer) -> OidcIdentity:
    oidc.reset_cache()
    return OidcIdentity(env={oidc.ISSUER_ENV: ISSUER, oidc.CLIENT_ID_ENV: CLIENT},
                        fetch=issuer.fetch, post=lambda *a, **k: {})


@pytest.fixture
def signals(monkeypatch, tmp_path):
    """A registered `demo` project at its production gate, and the engine's signal recorded."""
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import start_scope

    project = Project(name="demo", repo_path="/tmp/demo-repo",
                      tracker=ProviderRef(kind="github", repo="o/demo"))
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(start_scope, "refusal", lambda project, ref: "")
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", "ana@acme.example")
    monkeypatch.delenv(WINDOW_ENV, raising=False)
    at_its_last_gate(monkeypatch)
    sent: list[dict] = []

    async def connect():
        return object()

    async def approve_job(client, project, issue, **kw):
        sent.append({"project": project, "issue": issue, **kw})

    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", connect)
    monkeypatch.setattr("beeverforge.runtime.temporal.view.approve_job", approve_job)
    return sent


def _person(ident: str = "ana@acme.example", *, groups=(), credential: str = "") -> actions.Actor:
    subject = Subject(id=ident, display=ident, via="local", groups=tuple(groups))
    return actions.Actor(id=ident, display=ident, via="panel", admin=True, subject=subject,
                         credential=credential)


async def _approve(by, **params):
    return await actions.perform("approve_prod", by=by, project="demo", issue="7",
                                 version="1.2.0", **params)


def _provider_is(monkeypatch, provider) -> None:
    monkeypatch.setattr("beeverforge.identity.build_identity", lambda *a, **k: provider)


# ── the signed-in approver ──────────────────────────────────────────────────────────────────────

async def test_a_signed_in_approver_approves_without_a_name_or_a_password(signals):
    out = await _approve(_person())

    assert out.ok and out.data["approver"] == "ana@acme.example"
    assert not out.data.get("deprecated")
    assert signals == [{"project": "demo", "issue": "7", "version": "1.2.0",
                        "approver": "ana@acme.example", "comment": ""}]


async def test_a_group_the_provider_asserts_can_be_the_approver_grant(signals):
    out = await _approve(_person("bia@acme.example", groups=("ana@acme.example",)))

    assert out.ok and signals[0]["approver"] == "bia@acme.example"


async def test_a_signed_in_caller_without_the_role_cannot_approve_with_anothers_password(
        signals, monkeypatch, tmp_path, caplog):
    store = tmp_path / "approvers.json"
    store.write_text(json.dumps({"ana@acme.example": approvals.hash_password("ana-secret")}))
    monkeypatch.setenv("BEEVERFORGE_APPROVERS_FILE", str(store))
    monkeypatch.delenv("BEEVERFORGE_APPROVERS", raising=False)

    out = await _approve(_person("bruno@acme.example"), approver="ana@acme.example",
                         password="ana-secret")

    assert out.code == actions.DENIED and signals == []
    assert "ana-secret" not in out.message and "ana-secret" not in caplog.text


async def test_a_caller_nobody_named_with_no_name_or_password_is_refused(signals):
    out = await _approve(actions.Actor(id="", display="panel", via="panel", admin=True))

    assert out.code == actions.DENIED and signals == []


# ── step-up, with both providers ────────────────────────────────────────────────────────────────

async def test_with_a_window_the_local_provider_wants_the_persons_own_password(
        signals, monkeypatch):
    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, LocalIdentity(env={}, store=_People(**{"ana@acme.example": "pw-123456"})))

    refused = await _approve(_person())
    wrong = await _approve(_person(), proof="not-it")
    allowed = await _approve(_person(), proof="pw-123456")

    assert refused.code == actions.DENIED and "password" in refused.message
    assert wrong.code == actions.DENIED
    assert allowed.ok and len(signals) == 1


async def test_with_a_window_the_oidc_provider_wants_a_fresh_auth_time(signals, monkeypatch):
    issuer = _Issuer()
    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, _oidc(issuer))
    now = int(time.time())

    stale = await _approve(_person(credential=issuer.token(auth_time=now - 3600)))
    absent = await _approve(_person(credential=issuer.token()))
    fresh = await _approve(_person(credential=issuer.token(auth_time=now - 30)))

    assert stale.code == actions.DENIED and "300" in stale.message
    assert absent.code == actions.DENIED
    assert fresh.ok and len(signals) == 1


async def test_an_expired_credential_is_not_a_step_up(signals, monkeypatch):
    issuer = _Issuer()
    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, _oidc(issuer))
    now = int(time.time())

    out = await _approve(_person(credential=issuer.token(auth_time=now - 10, exp=now - 7200,
                                                        iat=now - 7300)))

    assert out.code == actions.DENIED and signals == []


async def test_a_provider_that_cannot_step_up_refuses_rather_than_waves_through(
        signals, monkeypatch):
    class _Bare:
        def identify(self, *, credential, via=""):
            return None

    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, _Bare())

    out = await _approve(_person())

    assert out.code == actions.UNAVAILABLE and signals == []


async def test_a_local_person_with_no_password_of_their_own_cannot_step_up(signals, monkeypatch):
    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, LocalIdentity(env={}, store=_People()))

    out = await _approve(_person(), proof="anything")

    assert out.code == actions.UNAVAILABLE and signals == []


def test_the_providers_answer_step_up_as_a_value_and_never_raise(monkeypatch):
    issuer = _Issuer()
    subject = Subject(id="ana@acme.example", via="oidc")
    provider = _oidc(issuer)

    assert provider.step_up(subject, credential="not-a-jwt", within=300).state == "needed"
    assert provider.step_up(subject, credential=issuer.token(auth_time=int(time.time())),
                            within=300).state == "fresh"

    class _Broken:
        def snapshot(self):
            raise RuntimeError("store down")

    local = LocalIdentity(env={}, store=_Broken())
    assert local.step_up(subject, credential="", within=300, proof="x").state == "unavailable"


# ── the deprecated break-glass path ─────────────────────────────────────────────────────────────

async def test_the_deprecated_path_still_works_says_so_and_is_idempotent(
        signals, monkeypatch, tmp_path, caplog):
    store = tmp_path / "approvers.json"
    store.write_text(json.dumps({"ana@acme.example": approvals.hash_password("ana-secret")}))
    monkeypatch.setenv("BEEVERFORGE_APPROVERS_FILE", str(store))
    monkeypatch.delenv("BEEVERFORGE_APPROVERS", raising=False)
    caplog.set_level(logging.WARNING)

    first = await _approve(actions.SYSTEM, approver="ana@acme.example", password="ana-secret")
    assert first.ok and first.data["deprecated"] is True
    assert "deprecated" in first.message
    assert "BEEVERFORGE_APPROVER_PASSWORD_DEPRECATED" in caplog.text
    assert "ana-secret" not in caplog.text

    # the workflow is no longer parked at its gate: a repeat changes nothing and says so
    async def not_parked(client, project, issue, **kw):
        raise RuntimeError("job is not parked awaiting prod approval")

    monkeypatch.setattr("beeverforge.runtime.temporal.view.approve_job", not_parked)
    again = await _approve(actions.SYSTEM, approver="ana@acme.example", password="ana-secret")

    assert again.code == actions.CONFLICT
    assert len(signals) == 1


async def test_an_existing_file_store_and_an_old_client_still_approve(signals, monkeypatch,
                                                                       tmp_path):
    """The upgrade: an `approvers.json` written before this release, read by the real store, and
    a caller that presents no signed-in person (the CLI, a script on the shared token)."""
    store = tmp_path / "approvers.json"
    store.write_text(json.dumps({"ana@acme.example": approvals.hash_password("ana-secret")}))
    monkeypatch.setenv("BEEVERFORGE_APPROVERS_FILE", str(store))
    monkeypatch.delenv("BEEVERFORGE_APPROVERS", raising=False)
    anonymous = actions.Actor(id="", display="somebody with the panel token", via="panel",
                              admin=True)

    wrong = await _approve(anonymous, approver="ana@acme.example", password="nope")
    right = await _approve(anonymous, approver="ana@acme.example", password="ana-secret")

    assert wrong.code == actions.DENIED
    assert right.ok and signals[0]["approver"] == "ana@acme.example"


def _file_store(monkeypatch, tmp_path, **people: str) -> None:
    store = tmp_path / "approvers.json"
    store.write_text(json.dumps({n: approvals.hash_password(pw) for n, pw in people.items()}))
    monkeypatch.setenv("BEEVERFORGE_APPROVERS_FILE", str(store))
    monkeypatch.delenv("BEEVERFORGE_APPROVERS", raising=False)


async def test_an_old_client_signed_in_as_themselves_approves_and_a_borrowed_login_does_not(
        signals, monkeypatch, tmp_path):
    """A panel client from before this release is signed in AND still sends the name and password
    the approver store holds. If the person is an approver by their own id the role carries it and
    the typed words change nothing; if not, a store entry is another person's login and is refused
    (the ticket: a caller without the role cannot approve with another's name and password)."""
    _file_store(monkeypatch, tmp_path, **{"bruno@acme.example": "bruno-secret"})
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", "bruno@acme.example")

    borrowed = await _approve(_person("carla@acme.example"), approver="bruno@acme.example",
                              password="bruno-secret")
    own = await _approve(_person("bruno@acme.example"), approver="bruno@acme.example",
                         password="bruno-secret")

    assert borrowed.code == actions.DENIED
    assert own.ok and signals[0]["approver"] == "bruno@acme.example" and len(signals) == 1


async def test_a_signed_in_old_client_is_held_to_the_window_and_the_typed_words_change_nothing(signals, monkeypatch, tmp_path):
    _file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-secret"})
    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, LocalIdentity(env={}, store=_People(**{"ana@acme.example": "pw-123456"})))
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", "ana@acme.example")

    out = await _approve(_person(), approver="ana@acme.example", password="ana-secret")

    # she holds the role, so the role path asks the step-up and the typed words change nothing
    assert out.code == actions.DENIED and signals == []


def test_the_credential_a_person_presented_is_never_printed():
    by = _person(credential="eyJ.secret.token")

    assert "eyJ.secret.token" not in repr(by) and "eyJ.secret.token" not in str(by)


def test_a_malformed_window_asks_for_five_minutes_and_names_its_own_variable(monkeypatch, caplog):
    from beeverforge.actions import catalog

    monkeypatch.setenv(WINDOW_ENV, "five")
    caplog.set_level(logging.ERROR)

    assert catalog._step_up_window() == 300
    assert WINDOW_ENV in caplog.text


# ── promote ─────────────────────────────────────────────────────────────────────────────────────

async def test_promote_is_allowed_to_the_signed_in_approver_and_not_to_anyone_else(
        signals, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.contracts.manifest import Manifest

    built: list[dict] = []

    class _Runner:
        def __init__(self, **kw):
            built.append(kw)

        def release_prod(self, ref, **kw):
            built.append({"ref": ref, **kw})
            from types import SimpleNamespace
            return SimpleNamespace(note="released", state=SimpleNamespace(value="delivered"))

    manifest = Manifest(prod_approvers=["ana@acme.example"])
    monkeypatch.setattr(catalog, "_forge_and_manifest", lambda name: (_project(), manifest, object()))
    monkeypatch.setattr("beeverforge.orchestrator.promotion.PromotionRunner", _Runner)
    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker", lambda *a, **k: object())
    monkeypatch.setattr("beeverforge.adapters.environment.registry.build_observer",
                        lambda *a, **k: object())
    monkeypatch.setattr("beeverforge.lifecycle.handed_back.apply", lambda *a, **k: None)

    other = await actions.perform("promote", by=_person("bruno@acme.example"), project="demo",
                                  issue="7", version="1.2.0")
    assert other.code == actions.DENIED and built == []

    out = await actions.perform("promote", by=_person(), project="demo", issue="7",
                                version="1.2.0")
    assert out.ok and built[-1]["approver"] == "ana@acme.example"


def _project():
    from beeverforge.registry import ProjectRegistry

    return ProjectRegistry().get("demo")


def test_a_step_up_login_asks_the_provider_for_max_age():
    issuer = _Issuer()
    provider = _oidc(issuer)

    plain, _ = provider.begin_login(callback_url="https://panel/auth/callback", next_path="/")
    asked, _ = provider.begin_login(callback_url="https://panel/auth/callback", next_path="/",
                                    max_age=300)

    assert "max_age" not in plain
    assert "max_age=300" in asked and "prompt=login" in asked
