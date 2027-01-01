"""A running deployment says which version it runs, and what is installed into it (#681).

WHAT WAS MISSING. `beeverforge.__version__` reached the evidence pack and the job records and no
API: a supervisor could not ask a running deployment which version it was, which image it ran from,
or which add-ons were installed into it — and add-ons join every axis from outside the tree, through
the `beeverforge.adapters` entry-point group, so the answer is not the same as the core's.

THE RULES THIS FILE HOLDS, at `GET /api/v1/version`:

  · it answers the package's own version, the one the evidence pack records;
  · `image` is null outside an image, and inside one carries the stamp the image wrote and the digest
    the deployment names (`BEEVERFORGE_IMAGE_DIGEST`);
  · `engine.address_kind` is the kind of address the engine is reached at, for every kind
    `view.ADDRESS_KINDS` names — and never the address;
  · `addons` is every row an installed distribution declares in the group, with its distribution,
    version, axis and kind — read from a real distribution on disk, and never loaded;
  · no credential is a 401. A product credential is told the version and the `reads` this core
    serves, so that it can learn that `GET /api/v1/may` is there for it, and nothing of what is
    installed: that is the floor's.
"""

from __future__ import annotations

import sys
from importlib.metadata import entry_points

import pytest
from fastapi.testclient import TestClient

import beeverforge
from beeverforge import plugins
from beeverforge.observability import health
from tests import stranger_addon


@pytest.fixture
def client(monkeypatch):
    for name in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS", "BEEVERFORGE_PRODUCT_TOKEN",
                 "BEEVERFORGE_PRODUCT_TOKENS", "BEEVERFORGE_IDENTITY",
                 health.IMAGE_DIGEST_VARIABLE):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("beeverforge.namespace.build_stamp", lambda: ("", ""))
    from beeverforge.api.app import app

    return TestClient(app)


def _version(client) -> dict:
    answer = client.get(health.VERSION_PATH)
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_it_answers_the_packages_own_version(client):
    assert _version(client)["version"] == beeverforge.__version__


# ── the image ───────────────────────────────────────────────────────────────────────────────────

def test_outside_an_image_there_is_no_image(client):
    assert _version(client)["image"] is None


def test_inside_an_image_it_says_the_stamp_and_the_digest_its_deployment_names(client,
                                                                               monkeypatch):
    monkeypatch.setattr("beeverforge.namespace.build_stamp",
                        lambda: ("3f9a1c0e2b7d", "2026-10-19T08:00:00Z"))
    assert _version(client)["image"] == {"digest": None, "code": "3f9a1c0e2b7d",
                                         "built_at": "2026-10-19T08:00:00Z"}

    monkeypatch.setenv(health.IMAGE_DIGEST_VARIABLE, " sha256:0123abcd ")
    assert _version(client)["image"]["digest"] == "sha256:0123abcd"


# ── the engine ──────────────────────────────────────────────────────────────────────────────────

#: An address of each kind `view.ADDRESS_KINDS` names; `None` is nobody saying anything. A kind
#: added there without an example here fails `test_every_address_kind_is_answered`.
ADDRESSES = {
    "undeclared": None,
    "unreadable": "localhost:not-a-port",
    "cloud": "acme-prod.a1b2c.tmprl.cloud:7233",
    "local": "127.0.0.1:7233",
    "remote": "temporal.internal.example:7233",
}


@pytest.mark.parametrize("kind", sorted(ADDRESSES))
def test_every_address_kind_is_answered_and_never_the_address(client, monkeypatch, kind):
    from beeverforge.runtime.temporal import view

    assert set(ADDRESSES) == set(view.ADDRESS_KINDS)
    for name in ("TEMPORAL_ADDRESS", "TEMPORAL_ENDPOINT"):
        monkeypatch.delenv(name, raising=False)
    if ADDRESSES[kind] is not None:
        monkeypatch.setenv("TEMPORAL_ADDRESS", ADDRESSES[kind])

    answer = client.get(health.VERSION_PATH)

    assert answer.json()["engine"] == {"address_kind": kind}, answer.text
    if ADDRESSES[kind]:
        assert ADDRESSES[kind].split(":")[0] not in answer.text


def test_without_the_engines_client_the_kind_is_null(client, monkeypatch):
    import beeverforge.runtime.temporal as engine

    monkeypatch.delattr(engine, "view", raising=False)
    monkeypatch.setitem(sys.modules, "beeverforge.runtime.temporal.view", None)

    assert _version(client)["engine"] == {"address_kind": None}


# ── the add-ons ─────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def stranger(tmp_path, monkeypatch):
    """The stranger's distribution, installed on disk — and NOT imported."""
    monkeypatch.syspath_prepend(str(stranger_addon.write_distribution(tmp_path)))
    monkeypatch.delitem(sys.modules, "acme_addons", raising=False)
    monkeypatch.setattr(plugins, "_cache", None)


def test_every_row_an_installed_distribution_declares_is_listed_unloaded(client, stranger):
    listed = _version(client)["addons"]

    for name in stranger_addon.ENTRY_POINTS:
        axis, _, kind = name.partition(".")
        assert {"distribution": "acme-addons", "version": "0.1", "axis": axis,
                "kind": kind} in listed, (name, listed)
    assert "acme_addons" not in sys.modules, "the version route imported a stranger's code"


def test_the_list_is_the_group_and_nothing_else(client, stranger):
    """Every row listed is an entry point of the group, and every well-formed one is listed."""
    declared = {(p.name, p.dist.name) for p in entry_points(group=plugins.GROUP) if "." in p.name}
    listed = {(f'{r["axis"]}.{r["kind"]}', r["distribution"]) for r in _version(client)["addons"]}

    assert listed == declared


def test_a_name_that_is_no_row_is_not_listed(client, monkeypatch):
    class _Dist:
        name, version = "acme-odd", "2.0"

    class _Point:
        def __init__(self, name):
            self.name, self.dist = name, _Dist()

        def load(self):
            raise AssertionError("listed by loading it")

    monkeypatch.setattr("importlib.metadata.entry_points",
                        lambda group=None: [_Point("forge.acme"), _Point("nodot")]
                        if group == plugins.GROUP else [])

    assert _version(client)["addons"] == [{"distribution": "acme-odd", "version": "2.0",
                                           "axis": "forge", "kind": "acme"}]


def test_a_metadata_store_that_cannot_be_read_lists_nothing_and_answers(client, monkeypatch):
    def _broken(group=None):
        raise OSError("the metadata store is corrupt")

    monkeypatch.setattr("importlib.metadata.entry_points", _broken)

    assert _version(client)["addons"] == []


# ── the credential ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def credentialed(client, stranger, monkeypatch):
    """A deployment that has something to tell: an image with its digest, a declared engine and an
    add-on, asked by a credential of each kind the `local` row issues."""
    monkeypatch.setattr("beeverforge.namespace.build_stamp",
                        lambda: ("3f9a1c0e2b7d", "2026-10-19T08:00:00Z"))
    monkeypatch.setenv(health.IMAGE_DIGEST_VARIABLE, "sha256:0123abcd")
    monkeypatch.setenv("TEMPORAL_ADDRESS", ADDRESSES["remote"])
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "the-operator")
    monkeypatch.setenv("BEEVERFORGE_BOARD_TOKENS", "the-board:leo")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKENS", "the-analyst:bia")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKEN", "the-shared-product")
    return client


def _bearer(credential: str) -> dict:
    return {"headers": {"Authorization": f"Bearer {credential}"}}


@pytest.mark.parametrize("asked", [
    {}, _bearer("nobody-issued-this"), {"params": {"token": "nobody-issued-this"}}])
def test_a_caller_with_no_credential_is_told_nothing(credentialed, asked):
    answer = credentialed.get(health.VERSION_PATH, **asked)

    assert (answer.status_code, answer.json()) == (401, {"detail": "unauthorized"})


@pytest.mark.parametrize("credential", ["the-operator", "the-board"])
def test_a_credential_that_reaches_the_floor_is_told_all_of_it(credentialed, credential):
    said = credentialed.get(health.VERSION_PATH, **_bearer(credential)).json()

    assert said["image"] == {"digest": "sha256:0123abcd", "code": "3f9a1c0e2b7d",
                             "built_at": "2026-10-19T08:00:00Z"}
    assert said["engine"] == {"address_kind": "remote"}
    assert "acme-addons" in {row["distribution"] for row in said["addons"]}
    assert (said["version"], said["reads"]) == (beeverforge.__version__, ["may", "may_card", "may_room", "may_question"])


@pytest.mark.parametrize("asked", [
    _bearer("the-analyst"), _bearer("the-shared-product"), {"params": {"token": "the-analyst"}},
    {"headers": {"Cookie": "beeverforge_token=the-shared-product"}},
], ids=["a person's", "the shared one", "in the query", "in the cookie"])
def test_a_product_credential_is_told_the_reads_and_nothing_installed(credentialed, asked):
    """The whole body, so a key added to the read is the floor's until somebody decides otherwise."""
    answer = credentialed.get(health.VERSION_PATH, **asked)

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"version": beeverforge.__version__, "reads": ["may", "may_card", "may_room", "may_question"]}
    # …and the read it learns of is one it is answered
    assert credentialed.get("/api/v1/may", **asked).status_code == 200


def test_the_reads_every_credential_makes_are_these_and_no_other():
    """Opening an address to every credential is a decision: a route that joins these by a prefix,
    or by a list that grew, is seen here."""
    from beeverforge.api.app import _ROUTE_CLASSES, _scope_of_path

    assert {path for method, path in _ROUTE_CLASSES
            if method == "GET" and _scope_of_path(path) is None} == {
        "/api/whoami", "/api/v1/whoami", "/api/v1/vocabulary", "/api/v1/may", health.VERSION_PATH,
        "/api/preview/{project}/{unit}", "/api/v1/preview/{project}/{unit}"}


def test_it_declares_the_shape_it_answers_in(client):
    from fastapi.routing import APIRoute

    from beeverforge.api import read_models
    from beeverforge.api.app import app

    route = next(r for r in app.routes
                 if isinstance(r, APIRoute) and r.path == health.VERSION_PATH)
    assert route.response_model is read_models.VersionRead
    assert set(read_models.VersionRead.model_fields) == set(_version(client))
