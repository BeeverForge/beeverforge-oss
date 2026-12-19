"""An address written with its credential is logged without it (#206).

The audit line prints some parameters as given, because they are names and numbers. Four of them
take an address (`target`, `repo_path`, `docs_repo`, `source`), and a clone URL may be written
`https://user:token@host/…`: the line then held the credential, at a level a deployment ships off
the host, whether the action ran or was refused. The registry's warning about a context in another
organisation and the journal of an onboarding, which the panel serves, printed the same address.

THE ADDRESS STAYS READABLE: it is what the line is for. The credential is replaced by the marker,
so a reader knows that one was there.

NOR DOES IT NAME A DIRECTORY. The checkout and the box's proof of a repository are filed under a key
made of its address, which is logged too.
"""
# ruff: noqa: F811 — `demo` is a fixture, imported by name

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.actions import base, catalog
from beeverforge.runtime.card_repo import _checkout_key
from tests import the_git_bed
from tests.test_onboard_is_a_catalogue_row import (  # noqa: F401
    _in_the_shell,
    _journal,
    _shell,
    demo,
)

git_bed = the_git_bed.git_bed

INVENTED = "an-invented-value"
WITHHELD = "https://[credential withheld]@git.example/acme/shop.git"

#: As a person types it → as a log line holds it.
WITH_ONE = {
    "a user and a password": f"https://someone:{INVENTED}@git.example/acme/shop.git",
    "a user only": f"https://{INVENTED}@git.example/acme/shop.git",
}
PLAIN = ("https://git.example/acme/shop.git", "ssh://git@git.example/acme/shop.git",
         "git@git.example:acme/shop.git", "acme/shop", "/srv/code/shop")

#: A row for each parameter that takes an address, with what else the row requires.
ROWS = {"target": ("env_read", {}), "repo_path": ("project_add", {"project": "shop"}),
        "docs_repo": ("product_start", {"project": "shop"}),
        "source": ("product_init", {"project": "shop"})}

ADMIN = actions.Actor(id="ana", display="Ana", via="cli", admin=True)


def _row(monkeypatch, name: str, **changes) -> None:
    async def ran(**_kw):
        return base.done("done")

    spec = dataclasses.replace(catalog.CATALOG[name], run=ran, **{"needs_code": False, **changes})
    monkeypatch.setattr(catalog, "CATALOG", {name: spec})


async def _said(caplog, row: str, by=ADMIN, **params) -> str:
    """The one line `perform` writes of this call."""
    with caplog.at_level("DEBUG"):
        await actions.perform(row, by=by, **params)
    [line] = [r.getMessage() for r in caplog.records if r.name == "beeverforge.actions"]
    return line


@pytest.mark.parametrize("typed", WITH_ONE)
@pytest.mark.parametrize("name", ROWS)
async def test_the_audit_line_holds_the_address_and_not_its_credential(
        name, typed, monkeypatch, caplog):
    row, others = ROWS[name]
    _row(monkeypatch, row)

    line = await _said(caplog, row, **others, **{name: WITH_ONE[typed]})

    assert line.startswith(f"action={row} ") and f"'{name}': '{WITHHELD}'" in line
    assert INVENTED not in caplog.text


@pytest.mark.parametrize("address", PLAIN)
@pytest.mark.parametrize("name", ROWS)
async def test_an_address_with_no_credential_is_printed_whole(name, address, monkeypatch, caplog):
    row, others = ROWS[name]
    _row(monkeypatch, row)
    assert f"'{name}': '{address}'" in await _said(caplog, row, **others, **{name: address})


#: Each line a refusal writes: what makes the row refuse, and who asks.
REFUSALS = {
    "DENIED_SCOPE": ({}, dataclasses.replace(ADMIN, scopes=frozenset({base.PRODUCT}))),
    "DENIED_INSTALLATION": ({"installation": True},
                            dataclasses.replace(ADMIN, scopes=frozenset({base.FLOOR}))),
    "DENIED": ({"needs_admin": True}, dataclasses.replace(ADMIN, admin=False)),
    "NO_CODE_YET": ({"needs_code": True}, ADMIN),
}


@pytest.mark.parametrize("marker", REFUSALS)
async def test_a_refusal_s_line_holds_no_credential_either(marker, monkeypatch, caplog):
    changes, by = REFUSALS[marker]
    _row(monkeypatch, "project_add", scope=base.FLOOR, **changes)
    monkeypatch.setattr(actions, "_waiting_for_its_code", lambda *_a: "it has no code yet")

    line = await _said(caplog, "project_add", by, project="shop",
                       repo_path=WITH_ONE["a user and a password"])

    assert line.startswith(f"{marker} project_add ") and WITHHELD in line
    assert INVENTED not in caplog.text


async def test_a_credential_inside_a_list_or_an_object_is_withheld_too(monkeypatch, caplog):
    address = WITH_ONE["a user and a password"]
    _row(monkeypatch, "pickup_priority")

    line = await _said(caplog, "pickup_priority", project="shop",
                       labels=["p0", address, {address: [address]}])

    assert "'p0'" in line and line.count(WITHHELD) == 3
    assert INVENTED not in caplog.text


def test_what_is_no_text_is_printed_as_it_is():
    given = {"number": 7, "yes": True, "hours": 1.5, "issue": None}
    assert actions._loggable("any", given) == given  # noqa: SLF001


async def test_a_scrub_that_cannot_run_withholds_the_value_and_the_action_runs(
        monkeypatch, caplog):
    def broken(*_a, **_kw):
        raise OSError("the store cannot be read")

    monkeypatch.setattr("beeverforge.product.model.scrub_credentials", broken)
    _row(monkeypatch, "env_read")

    line = await _said(caplog, "env_read", target=WITH_ONE["a user only"])

    assert "ok=True" in line and "'target': '[withheld]'" in line
    assert INVENTED not in caplog.text


# ── the same address, in the two other places a row writes it ───────────────────────────────────

def test_the_registry_s_warning_names_the_context_without_its_credential(
        tmp_path, monkeypatch, caplog):
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    ProjectRegistry().add(Project(
        name="shop", repo_path="https://git.example/acme/shop.git", language="en",
        tracker=ProviderRef(kind="github", repo="acme/shop", options={}),
        product=ProductConfig(docs_repo=WITH_ONE["a user and a password"])))

    assert f"points product.docs_repo at '{WITHHELD}'" in caplog.text
    assert INVENTED not in caplog.text


async def test_the_journal_of_an_onboarding_names_its_sources_without_a_credential(demo):
    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo",
                                    sources=WITH_ONE["a user and a password"])
    assert out.ok, out.message

    [started] = [e for e in _journal() if e["message"].startswith("onboarding ")]
    assert started["message"] == f"onboarding acme/demo, {WITHHELD}"
    assert started["data"]["repos"] == ["acme/demo", WITHHELD]
    assert WITHHELD in {e["data"].get("repo") for e in _journal()}, "its steps name no repository"
    assert INVENTED not in json.dumps(_journal())


# ── the directory a repository is kept in ───────────────────────────────────────────────────────

SHOP = SimpleNamespace(name="shop", forge=None,
                       tracker=SimpleNamespace(repo="acme/api", kind="github"))


@pytest.mark.parametrize("typed", [
    *WITH_ONE.values(), f"https://someone:an@{INVENTED}@git.example/acme/shop.git",
    f"ssh://git:{INVENTED}@git.example/acme/shop.git"])
def test_a_checkout_is_filed_under_the_address_without_its_credential(typed):
    plain = typed.split("://")[0] + "://git.example/acme/shop.git"
    assert _checkout_key(SHOP, typed) == _checkout_key(SHOP, plain)


@pytest.mark.parametrize("address", PLAIN)
def test_an_address_with_no_credential_keeps_the_directory_it_has(address):
    assert _checkout_key(SHOP, address) == "shop--" + address.replace("/", "--")


def test_a_checkout_under_the_old_name_is_left_and_the_repository_is_cloned_again(
        git_bed, tmp_path):
    """The upgrade: nothing on a person's disk is deleted, whatever its name holds."""
    from beeverforge.runtime.repo_cache import RepoCache

    typed, root = WITH_ONE["a user and a password"], tmp_path / "cache"
    old = root / ("shop--" + typed.replace("/", "--"))
    old.mkdir(parents=True)
    (old / "kept.txt").write_text("a person's")
    origin = the_git_bed.a_hosted_door(git_bed, tmp_path / "door") / "forge.git"

    got = RepoCache(root).sync(_checkout_key(SHOP, typed), str(origin))

    assert got is not None and (got / ".git").exists() and got != old
    assert (old / "kept.txt").read_text() == "a person's"
    assert [p.name for p in root.rglob("*") if INVENTED in p.name] == [old.name]
