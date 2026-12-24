"""A deployment may name the registry namespaces a box image comes from, a refusal never repeats
the value, and the reads name the image in effect by digest when it is known (#665)."""

from __future__ import annotations

import asyncio
import json
import logging

import pytest
import yaml

from beeverforge import actions, box_prove, doctor
from beeverforge.factory import BOX_IMAGE_NAMESPACES_ENV, image_outside_namespaces
from beeverforge.registry import ProjectRegistry

DIGEST = "sha256:" + "a" * 64
ALLOWED = "ghcr.io/acme, registry.local:5000/team/, docker.io/library"


@pytest.mark.parametrize("image", [
    "ghcr.io/acme/box:1.2",
    f"ghcr.io/acme/deep/box@{DIGEST}",
    "GHCR.io/acme/box",
    "registry.local:5000/team/box:1",
    "python",
    "python:3.12",
    "library/python",
    "index.docker.io/library/python",
])
def test_an_image_inside_an_allowed_namespace_is_named(image, monkeypatch):
    monkeypatch.setenv(BOX_IMAGE_NAMESPACES_ENV, ALLOWED)

    assert image_outside_namespaces(image) == ""


@pytest.mark.parametrize("image", [
    "ghcr.io/acme-evil/box",
    "ghcr.io.evil/acme/box",
    "evil.io/ghcr.io/acme/box",
    "ghcr.io/Acme/box",
    "Ghcr/acme/box",
    "ghcr.io:443/acme/box",
    "ghcr.io/box",
    "acme/box",
    "registry.local/team/box",
    "registry.local:5001/team/box",
    "registry.local:5000/teams/box",
    "someone/python",
    "docker.io/someone/python",
    f"ghcr.io/other/box@{DIGEST}",
])
def test_an_image_outside_is_refused_without_repeating_it(image, monkeypatch):
    monkeypatch.setenv(BOX_IMAGE_NAMESPACES_ENV, ALLOWED)

    why = image_outside_namespaces(image)

    assert BOX_IMAGE_NAMESPACES_ENV in why
    assert image not in why


@pytest.mark.parametrize("unset", [None, "", "   "])
def test_without_the_setting_any_image_is_named(unset, monkeypatch):
    if unset is None:
        monkeypatch.delenv(BOX_IMAGE_NAMESPACES_ENV, raising=False)
    else:
        monkeypatch.setenv(BOX_IMAGE_NAMESPACES_ENV, unset)

    assert image_outside_namespaces("anywhere.example/x/y:1") == ""


def test_a_setting_that_lists_nothing_usable_allows_nothing(monkeypatch):
    monkeypatch.setenv(BOX_IMAGE_NAMESPACES_ENV, ",")

    assert image_outside_namespaces("python")


@pytest.fixture
def registered(tmp_path, monkeypatch):
    path = tmp_path / "registry.yaml"
    path.write_text(yaml.safe_dump({"projects": {"api": {
        "name": "api", "repo_path": str(tmp_path), "enabled": True,
        "tracker": {"kind": "local", "repo": "api"}}}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.delenv("BEEVERFORGE_SANDBOX_IMAGE", raising=False)
    monkeypatch.setenv(BOX_IMAGE_NAMESPACES_ENV, "ghcr.io/acme")
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    return path


def _act(name, **params):
    by = actions.Actor(id="ana", display="Ana", via="panel", admin=True)
    return asyncio.run(actions.perform(name, by=by, **params))


@pytest.mark.parametrize("action, params", [
    ("project_set_box_image", {"project": "api", "image": "quay.io/sneaky/box:1"}),
    ("project_set_box_image", {"project": "api", "image": "sneaky box"}),
    ("project_set_box_image", {"project": "ghost", "image": "quay.io/sneaky/box:1"}),
    ("box_prove", {"project": "api", "image": "quay.io/sneaky/box:1"}),
])
def test_a_refused_image_reaches_no_answer_no_log_and_no_audit_record(
        action, params, registered, caplog):
    from beeverforge.observability import audit

    caplog.set_level(logging.DEBUG)
    before = registered.read_bytes()

    out = _act(action, **params)

    assert not out.ok, out
    if params["project"] == "api" and " " not in params["image"]:
        assert BOX_IMAGE_NAMESPACES_ENV in out.message, out.message
    assert registered.read_bytes() == before
    [record] = audit.records()
    assert not record.ok
    for where in (out.message, json.dumps(out.data), caplog.text, json.dumps(record.as_dict())):
        assert "sneaky" not in where


def test_project_add_holds_its_image_to_the_same_namespaces(registered):
    out = _act("project_add", project="web",
               repo_path="https://dev.azure.com/acme/Desk/_git/web",
               options=["box.image=quay.io/sneaky/box:1"])

    assert out.code == actions.INVALID and BOX_IMAGE_NAMESPACES_ENV in out.message, out
    assert "sneaky" not in out.message + json.dumps(out.data)
    assert "web" not in ProjectRegistry().names()


def test_an_allowed_image_is_set_and_an_empty_one_still_clears(registered):
    assert _act("project_set_box_image", project="api", image="ghcr.io/acme/box:1").ok
    assert ProjectRegistry().get("api").box.image == "ghcr.io/acme/box:1"
    assert _act("project_set_box_image", project="api", image="").ok


def _named(monkeypatch, image: str, *, proven_digest: str = "", proven_image: str = "",
           held: str | None = None) -> dict:
    ProjectRegistry().set_box_image("api", image)
    proof = box_prove.Proof(project="api", image=proven_image or image, ok=True,
                            digest=proven_digest) if proven_digest else None
    monkeypatch.setattr(box_prove, "load", lambda *_a, **_k: proof)
    monkeypatch.setattr(box_prove, "gate_reason", lambda *_a, **_k: held)
    return box_prove.health(ProjectRegistry().get("api"))


def test_the_project_read_names_the_image_in_effect_by_digest_when_known(registered, monkeypatch):
    pinned = f"ghcr.io/acme/box@{DIGEST}"
    assert _named(monkeypatch, pinned)["digest_in_effect"] == DIGEST
    proven = _named(monkeypatch, "ghcr.io/acme/box:1", proven_digest=DIGEST)
    assert proven["digest_in_effect"] == DIGEST and DIGEST in proven["image_said"]
    assert proven["image_in_effect"] == "ghcr.io/acme/box:1"


@pytest.mark.parametrize("more", [
    {},
    {"proven_digest": DIGEST, "held": "the image changed"},
    {"proven_digest": DIGEST, "proven_image": "ghcr.io/acme/box:0"},
])
def test_the_project_read_says_when_only_a_tag_is_known(more, registered, monkeypatch):
    read = _named(monkeypatch, "ghcr.io/acme/box:1", **more)

    assert read["digest_in_effect"] == ""
    assert "only by a tag" in read["image_said"] and DIGEST not in read["image_said"]


def test_a_box_that_runs_no_image_names_none(registered, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setattr(box_prove, "load", lambda *_a, **_k: None)
    monkeypatch.setattr(box_prove, "gate_reason", lambda *_a, **_k: None)

    assert box_prove.health(ProjectRegistry().get("api"))["image_said"] == ""


@pytest.mark.parametrize("held", [None, "the box has never been proven"])
def test_the_doctors_box_proof_finding_names_the_image(held, registered, monkeypatch):
    ProjectRegistry().set_box_image("api", "ghcr.io/acme/box:1")
    monkeypatch.setattr(box_prove, "gate_reason", lambda *_a, **_k: held)
    probes = doctor.probes_for(ProjectRegistry().get("api"))

    finding = doctor._box_proof(probes)

    assert finding.ok is (held is None)
    assert "ghcr.io/acme/box:1, named only by a tag" in finding.message, finding
