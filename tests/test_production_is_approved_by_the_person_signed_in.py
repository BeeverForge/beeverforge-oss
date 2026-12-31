"""Production is approved by the person who is signed in and holds the approver role.

What is real here: the action layer's `perform`, the card's door, the approver file store
(`approvals.py` on a real file), the local provider's password check (`approvals` scrypt) and the
OIDC provider's own id_token verification (a real RSA key signs the tokens). What is faked: the
durable engine's signal (`approve_job`) and the people store's rows, by the doubles below.
"""

from __future__ import annotations

import ast
import hashlib
import json
import logging
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from test_sso_is_a_row_the_core_ships import CLIENT, Issuer, flight_of, provider

from beeverforge import actions, approvals
from beeverforge.identity import oidc
from beeverforge.identity.base import LOGIN_PATH, SATISFIED, StepUp, Subject
from beeverforge.identity.local import LocalIdentity
from beeverforge.identity.people import Person, Snapshot
from beeverforge.observability import board_publication
from tests.the_card_at_its_last_gate import at_its_last_gate
from tests.the_folder_at_rest import files_at_rest
from tests.the_tree_read_once import parsed

WINDOW_ENV = "BEEVERFORGE_APPROVAL_STEP_UP_SECONDS"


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


def _oidc(issuer: Issuer):
    oidc.reset_cache()
    return provider(issuer)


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


@pytest.fixture
def no_step_up(monkeypatch):
    """This deployment turns the step-up off (`0`), for a test about something else that only
    needs an approval to happen. Asked for by name, test by test, never for the whole suite: the
    default window stays the one every other test meets."""
    monkeypatch.setenv(WINDOW_ENV, "0")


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

async def test_a_signed_in_approver_approves_without_a_name_or_a_password(signals, monkeypatch):
    """Under the default window, as a deployment ships: the person signed in a minute ago, and
    their sign-in is the proof. Nothing typed."""
    issuer = Issuer()
    _provider_is(monkeypatch, _oidc(issuer))

    out = await _approve(_person(credential=issuer.token(auth_time=int(time.time()) - 60)))

    assert out.ok and out.data["approver"] == "ana@acme.example"
    assert not out.data.get("deprecated")
    assert signals == [{"project": "demo", "issue": "7", "version": "1.2.0",
                        "approver": "ana@acme.example", "comment": ""}]


async def test_a_group_the_provider_asserts_can_be_the_approver_grant(signals, no_step_up):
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

class _Clock:
    """One clock for the provider and the approval, moved by hand: no test waits out a window."""

    def __init__(self) -> None:
        self.now = float(int(time.time()))

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch) -> _Clock:
    from beeverforge.actions import catalog

    moved = _Clock()
    monkeypatch.setattr(catalog, "_step_up_now", moved, raising=False)
    return moved


def _slow_engine(monkeypatch, clock: _Clock, seconds: int) -> None:
    """The engine answers `seconds` after it is asked, so the release is sent that much later."""
    async def connect():
        clock.now += seconds
        return object()

    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", connect)


async def test_the_local_step_up_refused_expired_and_satisfied(signals, monkeypatch, clock):
    """The criterion, for the local provider. Its proof is the person's own password, typed with
    the approval, so it is as fresh as the request, and "expired" would not exist for it. It
    exists once the release is sent: an approval is held to the window when the release goes
    out, not only when the password was checked, and an engine that took longer than the window
    to answer leaves a proof that no longer counts."""
    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, LocalIdentity(env={}, store=_People(**{"ana@acme.example": "pw-123456"}),
                                            now=clock))

    nothing = await _approve(_person())
    wrong = await _approve(_person(), proof="not-it")
    _slow_engine(monkeypatch, clock, 301)
    expired = await _approve(_person(), proof="pw-123456")
    _slow_engine(monkeypatch, clock, 299)
    satisfied = await _approve(_person(), proof="pw-123456")

    for out in (nothing, wrong, expired):
        assert out.code == actions.DENIED, out
    assert "password" in nothing.message and "password" in wrong.message
    assert "more than 300 seconds" in expired.message
    assert satisfied.ok and len(signals) == 1


async def test_the_oidc_step_up_refused_expired_and_satisfied(signals, monkeypatch, clock):
    """The same criterion for the OIDC provider, whose proof is the id_token's own `auth_time`:
    refused without one, expired when it is older than the window when asked or when the release
    is sent, satisfied inside it."""
    issuer = Issuer()
    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, _oidc(issuer))
    now = int(clock.now)

    refused = await _approve(_person(credential=issuer.token()))
    expired = await _approve(_person(credential=issuer.token(auth_time=now - 3600)))
    satisfied = await _approve(_person(credential=issuer.token(auth_time=now - 30)))
    _slow_engine(monkeypatch, clock, 290)
    late = await _approve(_person(credential=issuer.token(auth_time=now - 30)))

    for out in (refused, expired, late):
        assert out.code == actions.DENIED, out
    assert "auth_time" in refused.message
    assert "more than 300 seconds" in expired.message and "more than 300 seconds" in late.message
    assert satisfied.ok and len(signals) == 1


async def test_a_step_up_refusal_names_how_to_make_one_on_each_provider(
        signals, monkeypatch, clock):
    """Failures speak by name, and the remedy differs: the local row wants the person's own
    password again, as `proof`; a row that signs people in by redirect wants a fresh sign-in, and
    the panel's step-up login is where that happens. Asked at the check and at the release."""
    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, LocalIdentity(env={}, store=_People(**{"ana@acme.example": "pw-1"}),
                                            now=clock))
    local = await _approve(_person())
    _slow_engine(monkeypatch, clock, 301)
    local_late = await _approve(_person(), proof="pw-1")

    issuer = Issuer()
    _provider_is(monkeypatch, _oidc(issuer))
    _slow_engine(monkeypatch, clock, 0)
    now = int(clock.now)
    sso = await _approve(_person(credential=issuer.token(auth_time=now - 3600)))
    _slow_engine(monkeypatch, clock, 301)
    sso_late = await _approve(_person(credential=issuer.token(auth_time=now)))

    for out in (local, local_late):
        assert out.code == actions.DENIED and "`proof`" in out.message, out
        assert "step_up" not in out.message, out
    for out in (sso, sso_late):
        assert out.code == actions.DENIED and f"{LOGIN_PATH}?step_up=1" in out.message, out
    assert signals == []


async def test_a_redirect_provider_reads_the_presented_credential_and_the_local_row_never_does(
        signals, monkeypatch):
    """What each provider is handed as proof. A provider that signs people in by redirect reads
    the id_token its own login left, so it is handed the credential the person presented; any
    other reads a password typed now, so a session token is never offered to it as one. A proof
    the caller typed is handed over as typed, to either."""
    monkeypatch.setenv(WINDOW_ENV, "300")
    handed: list[str] = []

    class _Asks:
        def identify(self, *, credential, via=""):
            return None

        def step_up(self, subject, *, within, proof=""):
            handed.append(proof)
            return StepUp(SATISFIED, "", int(time.time()), within)

    class _Redirects(_Asks):
        def begin_login(self, **kwargs):
            return "not used here"

        def finish_login(self, **kwargs):
            return None

    _provider_is(monkeypatch, _Asks())
    await _approve(_person(credential="session-tok-1"))
    await _approve(_person(credential="session-tok-1"), proof="typed-now")
    _provider_is(monkeypatch, _Redirects())
    await _approve(_person(credential="id-token-1"))
    await _approve(_person(credential="id-token-1"), proof="typed-now")

    assert handed == ["", "typed-now", "id-token-1", "typed-now"]
    assert len(signals) == 4


async def test_promote_holds_the_step_up_to_its_window_when_it_releases(
        releases, monkeypatch, clock):
    """`promote` releases in this process: whatever it does between the check and the release
    (here, building the release runner) counts against the window as well."""
    from beeverforge.orchestrator import promotion

    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, LocalIdentity(env={}, store=_People(**{"ana@acme.example": "pw-123456"}),
                                            now=clock))
    built = promotion.PromotionRunner

    def slow(**kw):
        clock.now += 301
        return built(**kw)

    monkeypatch.setattr("beeverforge.orchestrator.promotion.PromotionRunner", slow)

    out = await _promote(_person(), proof="pw-123456")

    assert out.code == actions.DENIED and "more than 300 seconds" in out.message
    assert not any("ref" in each for each in releases), "nothing was released"


async def test_an_expired_credential_is_not_a_step_up(signals, monkeypatch):
    issuer = Issuer()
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


async def test_where_no_step_up_can_be_asked_ones_own_store_login_is_still_the_old_way(
        signals, monkeypatch, tmp_path):
    """A provider that cannot ask anybody to prove it again refuses a signed-in approval (above).
    The old way under the person's own login is release 1's exception there too, whatever the
    window, and its remedy is the operator's `0`: the one thing that lets them approve as
    themselves on such a deployment."""
    class _Bare:
        def identify(self, *, credential, via=""):
            return None

    _file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-store-pw"})
    _provider_is(monkeypatch, _Bare())

    out = await _approve(_person(), approver="ana@acme.example", password="ana-store-pw")

    assert out.ok and out.data["approver"] == OLD_WAY, out
    assert f"{WINDOW_ENV}=0" in out.message and [s["approver"] for s in signals] == [OLD_WAY]


async def test_a_local_person_with_no_password_of_their_own_cannot_step_up(signals, monkeypatch):
    """The local row answers an unknown person exactly as a wrong password: refused."""
    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, LocalIdentity(env={}, store=_People()))

    out = await _approve(_person(), proof="anything")

    assert out.code == actions.DENIED and signals == []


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
    assert "BEEVERFORGE_APPROVERS_DEPRECATED" in caplog.text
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
    assert right.ok and signals[0]["approver"] == OLD_WAY


def _file_store(monkeypatch, tmp_path, **people: str) -> None:
    store = tmp_path / "approvers.json"
    store.write_text(json.dumps({n: approvals.hash_password(pw) for n, pw in people.items()}))
    monkeypatch.setenv("BEEVERFORGE_APPROVERS_FILE", str(store))
    monkeypatch.delenv("BEEVERFORGE_APPROVERS", raising=False)


def _anonymous() -> actions.Actor:
    return actions.Actor(id="", display="somebody with the panel token", via="panel", admin=True)


def _checks(monkeypatch) -> list[tuple]:
    """Every question put to the approver store, recorded: a refusal that came before it asked
    nothing, so no password can be guessed by the answer."""
    asked: list[tuple] = []
    real = approvals.verify_approver

    def verify(*args, **kwargs):
        asked.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(approvals, "verify_approver", verify)
    return asked


async def test_a_signed_in_approvers_old_client_is_told_the_name_and_password_were_not_used(
        signals, releases, monkeypatch, tmp_path, caplog, no_step_up):
    """A panel client from before this release, signed in, still sends a name and a password.
    For a signed-in person those words never decide anything, whatever they are — their own, a
    wrong one, somebody else's: the approval is the person's, by their role, as without them.
    They do not vanish in silence either, where the same client on a shared token is told the
    path is deprecated: both rows say, in the answer and in the log, that the words were sent,
    were not used, and are deprecated."""
    _file_store(monkeypatch, tmp_path, **{"bruno@acme.example": "bruno-store-pw"})
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", "ana@acme.example,bruno@acme.example")
    caplog.set_level(logging.DEBUG)

    wrong = await _approve(_person(), approver="ana@acme.example", password="a-typo-of-ana")
    borrowed = await _approve(_person(), approver="bruno@acme.example", password="bruno-store-pw")
    name_only = await _approve(_person(), approver="ana@acme.example")
    promoted = await _promote(_person(), approver="ana@acme.example", password="a-typo-of-ana")

    for out in (wrong, borrowed, name_only, promoted):
        assert out.ok, out
        assert out.data["deprecated"] is True
        assert "were not used" in out.message and "ana@acme.example" in out.message
    assert [s["approver"] for s in signals] == ["ana@acme.example"] * 3
    assert releases[-1]["approver"] == "ana@acme.example"
    assert caplog.text.count("BEEVERFORGE_APPROVERS_DEPRECATED") == 4
    assert "a-typo-of-ana" not in caplog.text and "bruno-store-pw" not in caplog.text


async def test_a_signed_in_caller_without_the_role_is_told_why_anothers_password_does_not_help(
        signals, monkeypatch, tmp_path):
    _file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-store-pw"})

    out = await _approve(_person("carla@acme.example"), approver="ana@acme.example",
                         password="ana-store-pw")

    assert out.code == actions.DENIED and signals == []
    assert "carla@acme.example" in out.message and "not an approver" in out.message
    assert "were not used" in out.message, "the words she sent are answered, not ignored"


@pytest.mark.parametrize("window", [None, "300", "60"])
async def test_the_old_way_is_release_ones_exception_whatever_the_window(
        signals, releases, monkeypatch, tmp_path, caplog, window):
    """ADR-0057 D5, release 1: a login and its password from the approver store, with nobody
    signed in (the panel's shared token, the CLI), is still accepted, only when the login is an
    approver grant and the password matches, and whatever the window is: the password typed now
    is the proof. Under the default window, and under one set on purpose."""
    _file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-secret",
                                          "carla@acme.example": "carla-secret"})
    if window is None:
        monkeypatch.delenv(WINDOW_ENV, raising=False)
    else:
        monkeypatch.setenv(WINDOW_ENV, window)
    caplog.set_level(logging.DEBUG)
    shell = actions.Actor(id="ops", display="ops", via="cli", admin=True)

    form = await _approve(_anonymous(), approver="ana@acme.example", password="ana-secret")
    cli = await _approve(shell, approver="ana@acme.example", password="ana-secret")
    promoted = await _promote(shell, approver="ana@acme.example", password="ana-secret")
    wrong = await _approve(_anonymous(), approver="ana@acme.example", password="nope")
    no_grant = await _approve(_anonymous(), approver="carla@acme.example",
                              password="carla-secret")

    for out in (form, cli, promoted):
        assert out.ok and out.data["deprecated"] is True, out
        assert out.data["approver"] == OLD_WAY and out.data["via"] == STORE
    assert [each["approver"] for each in signals] == [OLD_WAY, OLD_WAY]
    assert releases[-1]["approver"] == OLD_WAY
    assert wrong.code == actions.DENIED and no_grant.code == actions.DENIED
    assert caplog.text.count("BEEVERFORGE_APPROVERS_DEPRECATED") == 3
    assert REMEDY in caplog.text and "ana-secret" not in caplog.text


async def test_a_window_that_cannot_be_read_refuses_the_name_and_password_path_too(
        signals, monkeypatch, tmp_path):
    _file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-secret"})
    monkeypatch.setenv(WINDOW_ENV, "five")

    out = await _approve(_anonymous(), approver="ana@acme.example", password="ana-secret")

    assert out.code == actions.UNAVAILABLE and WINDOW_ENV in out.message and signals == []


async def test_an_old_client_signed_in_as_themselves_approves_and_a_borrowed_login_does_not(
        signals, monkeypatch, tmp_path, no_step_up):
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


async def test_on_the_local_row_ones_own_password_in_the_dialog_is_ones_step_up(
        signals, releases, monkeypatch, tmp_path, caplog):
    """The panel's approval dialog still sends a name and a password, and the panel keeps working
    without a change. Signed in on the local row, under the default window: the person's own name,
    or none, with a password, and that password is their step-up proof, checked by the provider
    against their own entry in the people store. It passes, so they approve as themselves, and
    the approver store, which here holds another password for the same login, is never asked."""
    _file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-store-pw"})
    _provider_is(monkeypatch, LocalIdentity(env={}, store=_People(**{"ana@acme.example": "pw-123456"})))
    asked = _checks(monkeypatch)
    caplog.set_level(logging.DEBUG)

    named = await _approve(_person(), approver="ana@acme.example", password="pw-123456")
    unnamed = await _approve(_person(), approver="", password="pw-123456")
    promoted = await _promote(_person(), approver="ana@acme.example", password="pw-123456")

    for out in (named, unnamed, promoted):
        assert out.ok, out
        assert out.data["approver"] == "ana@acme.example" and "via" not in out.data
        assert "step-up" in out.message and "were not used" not in out.message, out.message
    assert len(signals) == 2 and releases[-1]["approver"] == "ana@acme.example"
    assert asked == [], "a step-up that passed leaves the approver store unasked"
    assert "pw-123456" not in caplog.text and "ana-store-pw" not in caplog.text


async def test_on_the_local_row_someone_elses_name_gets_no_step_up_from_the_password(
        signals, monkeypatch, tmp_path):
    """Somebody else's name in the dialog: the name and the password are not used, the person is
    told so, and the approval needs a step-up of its own. Not even the person's own password
    counts when it is typed under another name: there is never a second identity."""
    _file_store(monkeypatch, tmp_path, **{"bruno@acme.example": "bruno-store-pw"})
    _provider_is(monkeypatch, LocalIdentity(env={}, store=_People(**{"ana@acme.example": "pw-123456"})))
    asked = _checks(monkeypatch)

    theirs = await _approve(_person(), approver="bruno@acme.example", password="bruno-store-pw")
    mine_under_theirs = await _approve(_person(), approver="bruno@acme.example",
                                       password="pw-123456")
    with_a_proof = await _approve(_person(), approver="bruno@acme.example",
                                  password="bruno-store-pw", proof="pw-123456")

    for out in (theirs, mine_under_theirs):
        assert out.code == actions.DENIED, out
        assert "`proof`" in out.message and "were not used" in out.message, out.message
    assert with_a_proof.ok and "were not used" in with_a_proof.message
    assert [each["approver"] for each in signals] == ["ana@acme.example"]
    assert asked == []


async def test_on_the_oidc_row_a_stale_sign_in_under_ones_own_store_login_is_the_old_way(
        signals, monkeypatch, tmp_path, caplog):
    """On a row that signs people in by redirect, the proof is the sign-in itself, and the name
    and password the dialog sends are never read as one. A fresh sign-in approves as the person,
    the words not used. A stale one does not pass, and then the words are the old way (ADR-0057
    D5, release 1): the person's own id, typed as the login, is an approver grant in the approver
    store and the password matches it, so the approval is accepted, recorded via the store and
    logged with the remedy, the step-up login. A password that does not match is refused with
    that remedy and says the store did not accept it either."""
    _file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-store-pw"})
    issuer = Issuer()
    _provider_is(monkeypatch, _oidc(issuer))
    now = int(time.time())
    stale = issuer.token(auth_time=now - 3600)
    fresh = issuer.token(auth_time=now - 60)
    caplog.set_level(logging.DEBUG)

    old_way = await _approve(_person(credential=stale), approver="ana@acme.example",
                             password="ana-store-pw")
    wrong = await _approve(_person(credential=stale), approver="ana@acme.example",
                           password="not-it")
    approved = await _approve(_person(credential=fresh), approver="ana@acme.example",
                              password="ana-store-pw")

    assert old_way.ok and old_way.data["deprecated"] is True, old_way
    assert old_way.data["approver"] == OLD_WAY and old_way.data["via"] == STORE
    assert f"{LOGIN_PATH}?step_up=1" in old_way.message, "the remedy is the step-up login"
    assert wrong.code == actions.DENIED
    assert f"{LOGIN_PATH}?step_up=1" in wrong.message and "did not match" in wrong.message
    assert approved.ok and approved.data["approver"] == "ana@acme.example", approved
    assert "via" not in approved.data and "were not used" in approved.message
    assert [each["approver"] for each in signals] == [OLD_WAY, "ana@acme.example"]
    said = [r.getMessage() for r in caplog.records
            if r.getMessage().startswith("BEEVERFORGE_APPROVERS_DEPRECATED ")
            and f"via={STORE}" in r.getMessage()]
    assert len(said) == 1 and f"{LOGIN_PATH}?step_up=1" in said[0], said
    assert "ana-store-pw" not in caplog.text


# ── a person signed in with a token row of their own ───────────────────────────────────────────

#: The deployment's per-person token rows: ana, bruno and dora each sign in with their own token,
#: and none of them is registered by invitation, so the people store holds no password of theirs.
_TOKEN_ROWS = "tok-ana:ana@acme.example:Ana,tok-bruno:bruno@acme.example:Bruno,tok-dora:dora@acme.example:Dora"

#: What a person who cannot make a step-up can do, every part of it named in the refusal.
_WHAT_THEY_CAN_DO = ("invitation", "OIDC", "your own approver login", f"{WINDOW_ENV}=0")


def _token_rows(monkeypatch):
    """The real local provider reading `BEEVERFORGE_PANEL_TOKENS`, over the real people store on
    rows kept in memory (empty until a test registers somebody), as this deployment's provider.
    ana, bruno and dora are the project's approvers. Answers the provider and the store."""
    from beeverforge.identity.people import PeopleStore

    rows: list[dict] = []

    def write(event, extra, **_):
        rows.append({"role": event, "extra": {"event": event, **extra}})
        return True

    store = PeopleStore(read=lambda: list(rows), write=write, read_names=lambda: [])
    provider = LocalIdentity(env={"BEEVERFORGE_PANEL_TOKENS": _TOKEN_ROWS}, store=store)
    _provider_is(monkeypatch, provider)
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS",
                       "ana@acme.example,bruno@acme.example,dora@acme.example")
    return provider, store


@pytest.fixture
def token_panel(signals, monkeypatch):
    """The panel on a deployment whose people sign in with their own token rows, under the
    default window (`_token_rows`). Answers the client and the people store."""
    from beeverforge.api.app import app

    for name in ("BEEVERFORGE_IDENTITY", "BEEVERFORGE_PANEL_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    _, store = _token_rows(monkeypatch)
    return TestClient(app), store


def _in_the_dialog(client: TestClient, credential: str, **typed: str):
    """The panel's approval dialog, unchanged by this release: the version, and whatever name and
    password the person typed, sent with the credential they signed in with."""
    return client.post("/api/temporal/approve/demo/7", json={"version": "1.2.0", **typed},
                       headers={"authorization": f"Bearer {credential}"})


def _signed_in(provider, credential: str) -> actions.Actor:
    """The actor the panel builds for `credential`: the person the provider resolves it to."""
    subject = provider.identify(credential=credential, via="panel")
    assert subject is not None and subject.known, credential
    return actions.Actor(id=subject.id, display=subject.display, via="panel", admin=True,
                         subject=subject, credential=credential)


def test_an_approver_signed_in_with_a_token_row_approves_the_old_way_under_their_own_login(
        token_panel, signals, monkeypatch, tmp_path, caplog):
    """A person signed in with a token row has no entry in the people store, so no step-up of
    theirs passes under the default window. Before this release the same person, typing their own
    login and their approvers.json password in the dialog, approved, and the dialog has not
    changed. ADR-0057 D5, release 1, as written: an approval presented the old way is accepted
    when the login is an approver grant and the password matches, signed in or not. Recorded via
    the approver store and logged with the remedy, as for a caller nobody signed in."""
    client, _ = token_panel
    _file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-store-pw"})
    caplog.set_level(logging.DEBUG)

    out = _in_the_dialog(client, "tok-ana", approver="ana@acme.example", password="ana-store-pw")

    assert out.status_code == 200, out.text
    assert [each["approver"] for each in signals] == [OLD_WAY]
    said = [r.getMessage() for r in caplog.records
            if r.getMessage().startswith("BEEVERFORGE_APPROVERS_DEPRECATED ")]
    assert len(said) == 1, said
    assert "ana@acme.example" in said[0] and f"via={STORE}" in said[0], said
    assert "invitation" in said[0], "the remedy is one a person on a token row can use"
    assert "ana-store-pw" not in caplog.text and "tok-ana" not in caplog.text


async def test_a_token_row_approval_the_old_way_is_answered_and_released_as_one(
        signals, releases, monkeypatch, tmp_path):
    """The same approval, as the answer says it and as `promote` releases it."""
    provider, _ = _token_rows(monkeypatch)
    _file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-store-pw"})
    by = _signed_in(provider, "tok-ana")

    approved = await _approve(by, approver="ana@acme.example", password="ana-store-pw")
    promoted = await _promote(by, approver="ana@acme.example", password="ana-store-pw")

    for out in (approved, promoted):
        assert out.ok and out.data["deprecated"] is True, out
        assert out.data["approver"] == OLD_WAY and out.data["via"] == STORE
        assert "deprecated" in out.message and "invitation" in out.message, out.message
    assert releases[-1]["approver"] == OLD_WAY


def test_a_token_row_person_typing_another_approvers_login_is_refused_with_what_they_can_do(
        token_panel, signals, monkeypatch, tmp_path):
    """Somebody else's name is never used, signed in on a token row as anywhere: ana typing
    bruno's login and bruno's password is refused, the store is not asked, and the refusal names
    what she can do instead, none of it a password she does not have."""
    client, _ = token_panel
    _file_store(monkeypatch, tmp_path, **{"bruno@acme.example": "bruno-store-pw"})
    asked = _checks(monkeypatch)

    out = _in_the_dialog(client, "tok-ana", approver="bruno@acme.example",
                         password="bruno-store-pw")

    assert out.status_code == 403 and signals == [], out.text
    said = out.json()["detail"]
    assert "were not used" in said, said
    for remedy in _WHAT_THEY_CAN_DO:
        assert remedy in said, said
    assert "send your own password" not in said
    assert asked == [], "somebody else's login is never put to the approver store"


def test_a_token_row_person_with_no_approver_store_entry_is_refused_with_what_they_can_do(
        token_panel, signals, monkeypatch, tmp_path, caplog):
    """dora signs in with her token and is an approver, but has no password in the people store
    and no entry in the approver store: nothing she can type approves. Each refusal names what
    she can do, and the one where she typed her login says the store did not accept it, in the
    answer and on the deprecation line."""
    client, _ = token_panel
    _file_store(monkeypatch, tmp_path, **{"bruno@acme.example": "bruno-store-pw"})
    caplog.set_level(logging.DEBUG)

    typed = _in_the_dialog(client, "tok-dora", approver="dora@acme.example",
                           password="anything-at-all")
    nothing = _in_the_dialog(client, "tok-dora")

    for out in (typed, nothing):
        assert out.status_code == 403, out.text
        said = out.json()["detail"]
        for remedy in _WHAT_THEY_CAN_DO:
            assert remedy in said, said
        assert "send your own password" not in said, said
    assert "did not match" in typed.json()["detail"]
    assert signals == []
    said = [r.getMessage() for r in caplog.records
            if r.getMessage().startswith("BEEVERFORGE_APPROVERS_DEPRECATED ")]
    assert len(said) == 1 and "dora@acme.example" in said[0], said
    assert "anything-at-all" not in caplog.text


def test_an_invited_persons_own_login_with_another_store_password_is_the_old_way(
        token_panel, signals, monkeypatch, tmp_path, caplog):
    """eva was registered by invitation, and her approvers.json password is not her sign-in
    password. Her own step-up comes first: her sign-in password approves as herself. Her store
    password does not pass as a step-up, so it is read the old way, under her own login, and
    approves recorded so. A password that is neither is refused, and the remedy is her own
    password, which she has."""
    client, store = token_panel
    token, _ = store.invite("eva@acme.example", display="Eva", by="operator")
    assert not isinstance(store.register(token=token, display="Eva",
                                         password="eva-signs-in-with-this"), str)
    session = store.login("eva@acme.example", "eva-signs-in-with-this")
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", "eva@acme.example")
    _file_store(monkeypatch, tmp_path, **{"eva@acme.example": "eva-store-pw"})
    caplog.set_level(logging.DEBUG)

    own = _in_the_dialog(client, session, approver="eva@acme.example",
                         password="eva-signs-in-with-this")
    old = _in_the_dialog(client, session, approver="eva@acme.example", password="eva-store-pw")
    neither = _in_the_dialog(client, session, approver="eva@acme.example", password="neither-pw")
    unnamed = _in_the_dialog(client, session, password="eva-store-pw")

    assert own.status_code == 200 and old.status_code == 200, (own.text, old.text)
    assert [each["approver"] for each in signals] == ["eva@acme.example",
                                                      f"eva@acme.example (via {STORE})"]
    assert neither.status_code == 403
    assert "send your own password" in neither.json()["detail"]
    assert "did not match" in neither.json()["detail"]
    assert unnamed.status_code == 403, "with no login typed, a password is a step-up and only that"
    for word in ("eva-signs-in-with-this", "eva-store-pw", "neither-pw"):
        assert word not in caplog.text


def test_the_credential_a_person_presented_is_never_printed():
    by = _person(credential="eyJ.secret.token")

    assert "eyJ.secret.token" not in repr(by) and "eyJ.secret.token" not in str(by)


@pytest.mark.parametrize("bad", ["five", "-5", "5m", "3.5"])
async def test_a_window_that_is_not_whole_seconds_refuses_the_approval_by_name(
        signals, monkeypatch, caplog, bad):
    """Never a guess: falling back to 300 on a word, or reading `-5` as `0`, which is no step-up
    at all, would each be one. The refusal names the variable, the value and the remedy, and
    the log tag is the variable's own name."""
    from beeverforge.actions import catalog

    monkeypatch.setenv(WINDOW_ENV, bad)
    caplog.set_level(logging.ERROR, logger="beeverforge.actions")

    out = await _approve(_person())

    assert out.code == actions.UNAVAILABLE and signals == []
    assert catalog.STEP_UP_WINDOW_ENV == WINDOW_ENV
    assert WINDOW_ENV in out.message and repr(bad) in out.message and "0" in out.message
    assert f"{WINDOW_ENV}_UNREADABLE" in caplog.text


@pytest.mark.parametrize("zero", ["0", " 0 "])
async def test_a_window_of_zero_turns_the_step_up_off(signals, releases, monkeypatch, zero):
    """ADR-0057 D4: `0`, set on purpose, is the one way to approve with no step-up."""
    monkeypatch.setenv(WINDOW_ENV, zero)

    approved = await _approve(_person())
    promoted = await _promote(_person())

    assert approved.ok and promoted.ok and len(signals) == 1


@pytest.mark.parametrize("unset", [None, ""])
async def test_unset_the_window_is_five_minutes_for_both_providers_and_promote(
        signals, releases, monkeypatch, clock, unset):
    """ADR-0057 D4: with nothing set, an approval needs a step-up within the last five minutes.
    Held on the local row, on the OIDC row and on `promote`, with the injected clock: 299 seconds
    is inside, 301 is not."""
    from beeverforge.orchestrator import promotion

    if unset is None:
        monkeypatch.delenv(WINDOW_ENV, raising=False)
    else:
        monkeypatch.setenv(WINDOW_ENV, unset)
    issuer = Issuer()
    _provider_is(monkeypatch, _oidc(issuer))
    now = int(clock.now)
    sso_in = await _approve(_person(credential=issuer.token(auth_time=now - 240)))
    sso_out = await _approve(_person(credential=issuer.token(auth_time=now - 360)))

    _provider_is(monkeypatch, LocalIdentity(env={}, store=_People(**{"ana@acme.example": "pw-1"}),
                                            now=clock))
    nothing = await _approve(_person())
    _slow_engine(monkeypatch, clock, 299)
    local_in = await _approve(_person(), proof="pw-1")
    _slow_engine(monkeypatch, clock, 301)
    local_late = await _approve(_person(), proof="pw-1")

    built = promotion.PromotionRunner
    late_runner = {"seconds": 0}

    def runner(**kw):
        clock.now += late_runner["seconds"]
        return built(**kw)

    monkeypatch.setattr("beeverforge.orchestrator.promotion.PromotionRunner", runner)
    promote_in = await _promote(_person(), proof="pw-1")
    late_runner["seconds"] = 301
    promote_late = await _promote(_person(), proof="pw-1")

    assert nothing.code == actions.DENIED
    for out in (local_late, promote_late, sso_out):
        assert out.code == actions.DENIED and "300 seconds" in out.message, out
    for out in (local_in, promote_in, sso_in):
        assert out.ok, out
    assert len(signals) == 2


# ── promote ─────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def releases(signals, monkeypatch):
    """`promote`'s in-process release, recorded instead of run: what the runner was built with and
    what it was asked to release. The project's manifest lists ana as its approver."""
    from types import SimpleNamespace

    from beeverforge.actions import catalog
    from beeverforge.contracts.manifest import Manifest

    built: list[dict] = []

    class _Runner:
        def __init__(self, **kw):
            built.append(kw)

        def release_prod(self, ref, **kw):
            built.append({"ref": ref, **kw})
            return SimpleNamespace(note="released", state=SimpleNamespace(value="delivered"))

    manifest = Manifest(prod_approvers=["ana@acme.example"])
    monkeypatch.setattr(catalog, "_forge_and_manifest",
                        lambda name: (_project(), manifest, object()))
    monkeypatch.setattr("beeverforge.orchestrator.promotion.PromotionRunner", _Runner)
    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                        lambda *a, **k: object())
    monkeypatch.setattr("beeverforge.adapters.environment.registry.build_observer",
                        lambda *a, **k: object())
    monkeypatch.setattr("beeverforge.lifecycle.handed_back.apply", lambda *a, **k: None)
    return built


async def _promote(by, **params):
    return await actions.perform("promote", by=by, project="demo", issue="7", version="1.2.0",
                                 **params)


async def test_promote_is_allowed_to_the_signed_in_approver_and_not_to_anyone_else(releases, no_step_up):
    other = await _promote(_person("bruno@acme.example"))
    assert other.code == actions.DENIED and releases == []

    out = await _promote(_person())
    assert out.ok and releases[-1]["approver"] == "ana@acme.example"


def _project():
    from beeverforge.registry import ProjectRegistry

    return ProjectRegistry().get("demo")


# ── the old way is recorded as the old way ──────────────────────────────────────────────────────

STORE = "approvers-store"
OLD_WAY = f"ana@acme.example (via {STORE})"
REMEDY = "sign in with your own credential and approve as yourself"


@pytest.fixture
def released(monkeypatch, tmp_path):
    """The facts of every `released` row the card's door wrote, read back from a real metrics
    store kept under the test's own directory."""
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))

    def read() -> list[dict]:
        from beeverforge.lifecycle import record

        return [row.facts for history in record.cards(record.keyed_sink(), "demo").values()
                for row in history.rows if row.event == "released"]

    return read


def _audit_line(caplog, action: str) -> str:
    """`perform`'s audit line for the one call of `action` this test made."""
    (line,) = [r.getMessage() for r in caplog.records
               if r.getMessage().startswith(f"action={action} ")]
    return line


async def test_an_approval_the_old_way_is_recorded_as_the_old_way_wherever_the_approver_is(
        signals, releases, released, monkeypatch, tmp_path, caplog):
    """ADR-0057 D5, release 1: an approval presented the old way, a login and a password, is
    still accepted, "recorded with `via=approvers-store` and logged
    `BEEVERFORGE_APPROVERS_DEPRECATED` with the remedy". Recorded wherever the two rows record who
    approved: the engine's signal and `promote`'s release (what the card's comment and the
    release note beside the tag are written from), the card's record, the answer, and the audit
    line. The log line names the login, the path and the remedy."""
    _file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-secret"})
    caplog.set_level(logging.INFO)

    approved = await _approve(_anonymous(), approver="ana@acme.example", password="ana-secret")
    promoted = await _promote(_anonymous(), approver="ana@acme.example", password="ana-secret")

    assert approved.ok and promoted.ok
    assert signals[0]["approver"] == OLD_WAY and releases[-1]["approver"] == OLD_WAY
    (facts,) = released()
    assert facts["approver"] == OLD_WAY and facts["via"] == STORE
    for out, action in ((approved, "approve_prod"), (promoted, "promote")):
        assert out.data["approver"] == OLD_WAY and out.data["via"] == STORE
        line = _audit_line(caplog, action)
        assert f"'approved_by': '{OLD_WAY}'" in line and f"'via': '{STORE}'" in line, line
    said = [r.getMessage() for r in caplog.records
            if r.getMessage().startswith("BEEVERFORGE_APPROVERS_DEPRECATED ")]
    assert len(said) == 2, said
    assert f"approved by {OLD_WAY}." in approved.message
    for line in said:
        assert "ana@acme.example" in line and f"via={STORE}" in line and REMEDY in line, line
    assert "ana-secret" not in caplog.text


async def test_a_signed_in_approval_records_the_person_and_nothing_of_the_store(
        signals, releases, released, caplog, no_step_up):
    """The other side: a signed-in person is recorded as their own subject id, as before this
    release, with nothing of the approver store beside it."""
    caplog.set_level(logging.INFO)

    approved = await _approve(_person())
    promoted = await _promote(_person())

    assert approved.ok and promoted.ok
    assert signals[0]["approver"] == "ana@acme.example"
    assert releases[-1]["approver"] == "ana@acme.example"
    (facts,) = released()
    assert facts["approver"] == "ana@acme.example" and "via" not in facts
    for out, action in ((approved, "approve_prod"), (promoted, "promote")):
        assert out.data["approver"] == "ana@acme.example" and "via" not in out.data
        line = _audit_line(caplog, action)
        assert "'approved_by': 'ana@acme.example'" in line and STORE not in line, line
    assert "BEEVERFORGE_APPROVERS_DEPRECATED" not in caplog.text


# ── the panel's own login asks the issuer to re-authenticate ───────────────────────────────────

@pytest.fixture
def sso_panel(signals, monkeypatch):
    """The panel on an SSO deployment, against the SSO suite's in-memory issuer: `demo` at its
    production gate, ana its approver, and the default five-minute window."""
    from beeverforge.api.app import app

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
    yield TestClient(app), issuer
    oidc.reset_cache()


def _sign_in(client: TestClient, issuer: Issuer, path: str, *, auth_time: int,
             **claims) -> dict:
    """Through the panel's own routes: out to the issuer from `path`, back with a code, holding
    the id_token the callback left in the cookie. Answers the query the issuer was asked."""
    out = client.get(path, follow_redirects=False)
    assert out.status_code == 302, out.text
    flight = flight_of(client)
    issuer.answer = {"id_token": issuer.token(nonce=flight["n"], auth_time=auth_time, **claims)}
    back = client.get(f"/auth/callback?code=c0de&state={flight['s']}", follow_redirects=False)
    assert back.status_code == 302, back.text
    return parse_qs(urlparse(out.headers["location"]).query)


def _approve_on_the_panel(client: TestClient):
    """The panel's approval, as the page sends it: the credential the login left, as a Bearer."""
    token = client.cookies[oidc.TOKEN_COOKIE]
    return client.post("/api/temporal/approve/demo/7", json={"version": "1.2.0"},
                       headers={"authorization": f"Bearer {token}"})


def test_the_panels_step_up_login_asks_the_issuer_for_max_age_and_its_token_approves(
        sso_panel, signals):
    """`begin_login(max_age=...)` is only useful if a route passes it: without one the panel
    never asks the issuer to re-authenticate, and an approver whose sign-in is older than the
    window has no way to make a fresh one. The whole path through the panel's routes:
    the approval is refused naming the step-up login, that login asks the issuer for `max_age`
    equal to the window, and the id_token it leaves approves."""
    client, issuer = sso_panel
    now = int(time.time())

    plain = _sign_in(client, issuer, f"{LOGIN_PATH}?next=/p/demo", auth_time=now - 3600)
    stale = _approve_on_the_panel(client)

    assert "max_age" not in plain
    assert stale.status_code == 403, stale.text
    assert f"{LOGIN_PATH}?step_up=1" in stale.json()["detail"] and signals == []

    asked = _sign_in(client, issuer, f"{LOGIN_PATH}?step_up=1&next=/p/demo", auth_time=now)
    fresh = _approve_on_the_panel(client)

    assert asked["max_age"] == ["300"]
    assert fresh.status_code == 200, fresh.text
    assert [each["approver"] for each in signals] == ["ana@acme.example"]


def test_a_step_up_login_asks_five_minutes_by_default_none_at_zero_and_names_a_bad_window(
        sso_panel, monkeypatch):
    client, _ = sso_panel

    monkeypatch.delenv(WINDOW_ENV, raising=False)
    default = client.get(f"{LOGIN_PATH}?step_up=1", follow_redirects=False)
    monkeypatch.setenv(WINDOW_ENV, "0")
    none = client.get(f"{LOGIN_PATH}?step_up=1", follow_redirects=False)
    monkeypatch.setenv(WINDOW_ENV, "five")
    bad = client.get(f"{LOGIN_PATH}?step_up=1", follow_redirects=False)
    plain = client.get(LOGIN_PATH, follow_redirects=False)

    assert default.status_code == 302
    assert parse_qs(urlparse(default.headers["location"]).query)["max_age"] == ["300"]
    assert none.status_code == 302
    assert "max_age" not in parse_qs(urlparse(none.headers["location"]).query)
    assert bad.status_code == 503 and WINDOW_ENV in bad.text and "'five'" in bad.text
    assert plain.status_code == 302, "a sign-in that asks for no step-up does not read the window"



# ── what a person presented stays theirs ────────────────────────────────────────────────────────

def _everything_written_under(root: Path) -> str:
    return "\n".join(path.read_bytes().decode("utf-8", "replace")
                     for path in files_at_rest(root))


def test_the_credential_a_person_presented_reaches_no_log_answer_signal_or_record(
        sso_panel, signals, monkeypatch, tmp_path, caplog):
    """`Actor.credential` carries the person's raw id_token through the
    action layer, for the one question that reads it, the step-up. Every place it could surface,
    read after each path an approval takes on the panel: refused for a stale sign-in, refused for
    a person who is not an approver, approved after a step-up login. The log at every level, each
    answer, the engine's signal, and every file the deployment under test wrote (its log
    directory, its home, and the metrics store the card's record goes to) hold neither a token
    nor its signature."""
    client, issuer = sso_panel
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    caplog.set_level(logging.DEBUG)
    now = int(time.time())
    tokens: list[str] = []
    answers = []
    for path, auth_time, claims in (
            (f"{LOGIN_PATH}?next=/p/demo", now - 3600, {}),
            (f"{LOGIN_PATH}?step_up=1", now, {"email": "bruno@acme.example", "sub": "sub-b"}),
            (f"{LOGIN_PATH}?step_up=1&next=/p/demo", now, {})):
        _sign_in(client, issuer, path, auth_time=auth_time, **claims)
        tokens.append(client.cookies[oidc.TOKEN_COOKIE])
        answers.append(_approve_on_the_panel(client))

    assert [answer.status_code for answer in answers] == [403, 403, 200], answers[-1].text
    written = _everything_written_under(tmp_path)
    assert "card_transition" in written and "ana@acme.example" in written, \
        "the card's record was written where this test reads"
    for token in tokens:
        for part in (token, token.rsplit(".", 1)[-1]):
            assert part not in caplog.text
            assert all(part not in answer.text for answer in answers)
            assert part not in json.dumps(signals)
            assert part not in written


async def test_a_proof_reaches_no_log_line_not_even_as_a_digest(signals, monkeypatch, clock,
                                                                 caplog):
    """`perform` writes an audit line for every call, refusals included, and prints a digest of
    any parameter it is not told is secret. A digest of a password can be guessed offline, and
    `proof` is a password, so the audit line masks it as it masks `password`."""
    monkeypatch.setenv(WINDOW_ENV, "300")
    _provider_is(monkeypatch, LocalIdentity(
        env={}, store=_People(**{"ana@acme.example": "pw-sentinel-123"}), now=clock))
    caplog.set_level(logging.DEBUG)

    wrong = await _approve(_person(), proof="not-the-pw-sentinel")
    right = await _approve(_person(), proof="pw-sentinel-123")

    assert wrong.code == actions.DENIED and right.ok
    for word in ("not-the-pw-sentinel", "pw-sentinel-123"):
        assert word not in caplog.text
        assert hashlib.sha256(word.encode()).hexdigest() not in caplog.text
    assert "'proof': '***'" in caplog.text


#: The sources an `Actor` lives in from the request to the release: the panel builds it, the
#: action layer carries it and the catalog runs the rows. Named, not walked.
_WHERE_AN_ACTOR_TRAVELS = ("beeverforge/api/app.py", "beeverforge/actions/__init__.py",
                           "beeverforge/actions/base.py", "beeverforge/actions/catalog.py")


def test_a_presented_credential_is_read_in_one_place_the_step_up():
    """The tests above drive the paths that exist; a line added tomorrow that logs
    `by.credential` is one they would not drive. So the attribute itself is held: across the
    panel and the action layer it is read in exactly one function, the step-up, which hands it
    to the provider and nowhere else. Read from the syntax tree, so a comment naming it does not
    count."""
    root = Path(__file__).resolve().parent.parent
    reads: list[tuple[str, str]] = []
    for name in _WHERE_AN_ACTOR_TRAVELS:
        tree = parsed(root / name)
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            inner = {id(node) for child in ast.walk(function) if child is not function
                     and isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda)
                     for node in ast.walk(child)}
            reads += [(name, function.name) for node in ast.walk(function)
                      if isinstance(node, ast.Attribute) and node.attr == "credential"
                      and isinstance(node.ctx, ast.Load) and id(node) not in inner]

    assert reads == [("beeverforge/actions/catalog.py", "_after_the_step_up")]


def test_the_read_of_the_folder_waits_for_the_publication_to_close_the_store(tmp_path):
    """The publication holds the store's side file open, and the one it schedules as it ends removes
    it. A read made while either runs would list the file and then fail to open it; the read waits
    for both, so it finds the folder at rest. Each is held until a wait of the read is queued behind
    it: no real time is waited on."""
    import threading

    side = tmp_path / "metrics.db-shm"
    opened, read_waits, waits_again = (threading.Event() for _ in range(3))
    queued: list = []

    def publish() -> None:
        side.write_text("open")
        opened.set()
        read_waits.wait(timeout=10)
        # as `publish_board` does, whose end schedules the requirements' publication
        board_publication.schedule("held-back", close, key="requirements:held-back")

    def close() -> None:
        waits_again.wait(timeout=10)
        side.unlink()

    class TellsOfTheWait:
        """The publication's worker, which says when something was queued behind the publication."""

        def submit(self, work):
            its_own = worker.submit(work)   # returned as it is: the publication submits meanwhile
            queued.append(its_own)
            read_waits.set()
            if len(queued) == 3:    # the read's wait, the second publication, the read's next wait
                waits_again.set()
            return its_own

    board_publication.schedule("held-back", publish)
    worker = board_publication._worker
    assert opened.wait(timeout=10)
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(board_publication, "_worker", TellsOfTheWait())
            written = _everything_written_under(tmp_path)
    finally:
        read_waits.set()
        waits_again.set()
        board_publication.drain()
        board_publication.drain()

    assert not side.exists() and written == ""


def test_a_folder_whose_publication_does_not_end_is_never_read(tmp_path, monkeypatch):
    """A wait that gave up and read anyway would bring the chance failure back on a loaded
    machine: the read fails, naming what it waited for."""
    import threading

    from tests import the_folder_at_rest

    monkeypatch.setattr(the_folder_at_rest, "LONGEST", 0.01)
    over = threading.Event()
    board_publication.schedule("held-back", lambda: over.wait(timeout=10))
    try:
        with pytest.raises(AssertionError, match="publication had not ended"):
            files_at_rest(tmp_path)
    finally:
        over.set()
        board_publication.drain()
