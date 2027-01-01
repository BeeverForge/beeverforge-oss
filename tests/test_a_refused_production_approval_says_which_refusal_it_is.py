"""A refused production approval says in a word which refusal it is.

A front end offers "Sign in again", asks for the person's own password, or says they may not
approve, by `data.reason` of the 403 — never by reading the sentence. Every door that takes the
approval is asked: the panel's two routes and the catalogue route.

The doubles and the panels are those of `test_production_is_approved_by_the_person_signed_in.py`.
"""

from __future__ import annotations

import time

import pytest
import test_production_is_approved_by_the_person_signed_in as approval

from beeverforge.identity import oidc
from beeverforge.identity.base import LOGIN_PATH

VERSION = {"version": "1.2.0"}
WINDOW_ENV = approval.WINDOW_ENV

# the fixtures those doubles and panels are
clock, releases, signals = approval.clock, approval.releases, approval.signals
sso_panel, token_panel = approval.sso_panel, approval.token_panel


def _at_every_door(client, credential: str, **typed: str) -> dict:
    """The same approval, by the same person, through each door that takes it."""
    headers = {"authorization": f"Bearer {credential}"}
    params = {"project": "demo", "issue": "7", **VERSION, **typed}
    return {
        "approve": client.post("/api/temporal/approve/demo/7", json={**VERSION, **typed},
                               headers=headers),
        "promote": client.post("/api/promote/demo/7", json={**VERSION, **typed}, headers=headers),
        "act approve_prod": client.post("/api/act/approve_prod", json={"params": params},
                                        headers=headers),
        "act promote": client.post("/api/act/promote", json={"params": params}, headers=headers),
    }


def _refused_as(answers: dict, reason: str) -> None:
    for door, out in answers.items():
        assert out.status_code == 403, (door, out.text)
        body = out.json()
        assert body["code"] == "denied", (door, body)
        assert body["data"]["reason"] == reason, (door, body)
        assert body["detail"], (door, body)


def _invited(store, monkeypatch) -> str:
    """eva, registered by invitation, so she has a password of her own; the project's approver.
    Answers her session."""
    token, _ = store.invite("eva@acme.example", display="Eva", by="operator")
    assert not isinstance(store.register(token=token, display="Eva",
                                         password="eva-signs-in-with-this"), str)
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", "eva@acme.example")
    return store.login("eva@acme.example", "eva-signs-in-with-this")


def _eva_is_the_manifests_approver(monkeypatch) -> None:
    """`promote` reads the approvers from the manifest, which `releases` fills with ana alone."""
    from beeverforge.actions import catalog
    from beeverforge.contracts.manifest import Manifest

    project = catalog._forge_and_manifest("demo")[0]
    manifest = Manifest(prod_approvers=["eva@acme.example"])
    monkeypatch.setattr(catalog, "_forge_and_manifest",
                        lambda name: (project, manifest, object()))


def test_an_old_sign_in_is_refused_as_one_that_wants_a_new_sign_in(sso_panel, releases, signals):
    client, issuer = sso_panel
    approval._sign_in(client, issuer, f"{LOGIN_PATH}?next=/p/demo", auth_time=int(time.time()) - 3600)

    answers = _at_every_door(client, client.cookies[oidc.TOKEN_COOKIE])

    _refused_as(answers, "sign_in_again")
    for out in answers.values():
        assert "step_up=1" in out.json()["detail"], "a front end released earlier reads this"
    assert signals == []


def test_a_sign_in_that_went_stale_before_the_release_wants_a_new_sign_in_too(
        sso_panel, releases, signals, monkeypatch, clock):
    client, issuer = sso_panel
    approval._sign_in(client, issuer, f"{LOGIN_PATH}?next=/p/demo", auth_time=int(clock.now))
    approval._slow_engine(monkeypatch, clock, 301)

    out = client.post("/api/temporal/approve/demo/7", json=VERSION,
                      headers={"authorization": f"Bearer {client.cookies[oidc.TOKEN_COOKIE]}"})

    _refused_as({"approve": out}, "sign_in_again")
    assert "step_up=1" in out.json()["detail"] and signals == []


@pytest.mark.parametrize("typed", [{}, {"proof": "not-her-password"}], ids=["none", "wrong"])
def test_a_person_whose_password_was_not_proved_is_refused_as_one_who_must_send_it(
        token_panel, releases, signals, monkeypatch, typed):
    client, store = token_panel
    session = _invited(store, monkeypatch)
    _eva_is_the_manifests_approver(monkeypatch)

    answers = _at_every_door(client, session, **typed)

    _refused_as(answers, "password_needed")
    for out in answers.values():
        assert "step_up=1" not in out.json()["detail"]
    assert signals == []


def test_a_password_that_went_stale_before_the_release_is_wanted_again(
        token_panel, signals, monkeypatch, clock):
    client, store = token_panel
    session = _invited(store, monkeypatch)
    monkeypatch.setenv(WINDOW_ENV, "300")
    # far past the window: the token panel's password is timed by the real clock, which has moved
    # on from the test's by however long eva's registration took
    approval._slow_engine(monkeypatch, clock, 3600)

    out = client.post("/api/temporal/approve/demo/7",
                      json={**VERSION, "proof": "eva-signs-in-with-this"},
                      headers={"authorization": f"Bearer {session}"})

    _refused_as({"approve": out}, "password_needed")
    assert signals == []


@pytest.mark.parametrize("typed", [{}, {"approver": "ana@acme.example",
                                        "password": "ana-store-pw"}],
                         ids=["as themselves", "with another approver's login"])
def test_a_person_who_may_not_approve_is_refused_as_not_holding_the_role(
        token_panel, releases, signals, monkeypatch, tmp_path, typed):
    client, _ = token_panel
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", "ana@acme.example")
    approval._file_store(monkeypatch, tmp_path, **{"ana@acme.example": "ana-store-pw"})

    answers = _at_every_door(client, "tok-bruno", **typed)

    _refused_as(answers, "not_role")
    for out in answers.values():
        assert out.json()["data"]["role"] == "approver"
    may = client.get("/api/v1/may?project=demo", headers={"authorization": "Bearer tok-bruno"})
    assert may.json()["actions"]["approve_prod"]["reason"] == "not_role"
    assert signals == []


def test_a_person_with_no_password_of_their_own_is_not_asked_for_one(token_panel, signals):
    """A token row has no password to send and no sign-in the panel can make again, so neither
    word is said of it: the sentence names what they can do."""
    client, _ = token_panel

    out = client.post("/api/temporal/approve/demo/7", json=VERSION,
                      headers={"authorization": "Bearer tok-ana"})

    _refused_as({"approve": out}, "denied")
    assert signals == []
