"""A file taken back before it is sent is erased through the panel's own door, and leaves nothing.

Two made-up products of different shape: `lark`, where people sign in and speak Portuguese, and
`osprey`, an open panel where browsers are told apart only by the visitor cookie. Every removal
here goes through `POST /api/act/product_discard_attachment`, so the door's admission is in it.

  1. a requester signed in removes their draft in their own conversation: the bytes are erased;
  2. a browser nobody identified does the same in its own, and another browser cannot;
  3. an erased or expired draft leaves no file of its own, and an erase beside an attach of the
     same file never leaves bytes without a description;
  4. in the project's room a person takes back their own draft and no other, and a removal that
     does not say it is of a draft is still a product owner's.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from urllib.parse import quote

import pytest

from beeverforge.memory import sealed
from beeverforge.paths import product_state_dir
from beeverforge.product import attachments as files
from beeverforge.product.key import product_key
from beeverforge.registry import ProjectRegistry
from tests import documents_bed as bed

MARIA = {"authorization": "Bearer maria-token"}


def _client(cookies=None):
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    return TestClient(app, cookies=cookies or {})


def _product(tmp_path, name: str, language: str):
    project = bed.project(tmp_path, name)
    project.language = language
    ProjectRegistry().add(project)
    return project


@pytest.fixture(autouse=True)
def _as_written(monkeypatch):
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")      # so that bytes left behind can be seen
    for name in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                 "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def lark(monkeypatch, tmp_path):
    """People sign in; maria is a requester and no product owner."""
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "floor-secret")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKENS", "maria-token:maria:Maria")
    return _product(tmp_path, "lark", "pt-BR")


@pytest.fixture
def osprey(tmp_path):
    """No credential configured: whoever gets in is nobody in particular."""
    return _product(tmp_path, "osprey", "en")


def _attach(client, project: str, data: bytes, query: str, headers=None) -> str:
    got = client.post(f"/api/product/{project}/attachments?{query}", content=data,
                      headers={**(headers or {}), "x-attachment-name": quote("nota.pdf")})
    assert got.status_code == 200, got.text
    return got.json()["id"]


def _remove(client, project: str, ident: str, headers=None, **where):
    return client.post("/api/act/product_discard_attachment", headers=headers or {},
                       json={"params": {"project": project, "attachment": ident, **where}})


def _kept(project) -> dict[str, bytes]:
    root = product_state_dir(product_key(project)) / "attachments"
    return {one.relative_to(root).as_posix(): one.read_bytes()
            for one in root.rglob("*") if one.is_file()}


def _nothing_of(project, ident: str, data: bytes) -> None:
    kept = _kept(project)
    assert not [name for name in kept if ident in name], kept.keys()
    assert data not in kept.values()


@pytest.mark.parametrize("query, where", [
    ("room=0", {"room": "0"}),
    ("room=0&session=k3f9a2", {"room": "0", "session": "k3f9a2"}),
], ids=["their conversation", "one of their sessions"])
def test_a_requester_takes_back_a_draft_of_their_own_conversation(lark, query, where):
    client, data = _client(), b"%PDF o que Maria nao enviou"
    ident = _attach(client, "lark", data, query, MARIA)

    got = _remove(client, "lark", ident, MARIA, **where)

    assert got.status_code == 200 and got.json()["data"]["discarded"] == ident, got.text
    _nothing_of(lark, ident, data)
    back = client.get(f"/api/product/lark/attachments/{ident}?{query}", headers=MARIA)
    assert back.status_code == 404


def test_a_removal_said_to_be_of_the_unsent_file_is_taken_at_the_door(lark):
    client, data = _client(), b"%PDF o que Maria nao enviou"
    ident = _attach(client, "lark", data, "room=0", MARIA)

    got = _remove(client, "lark", ident, MARIA, room="0", draft="1")

    assert got.status_code == 200 and got.json()["data"]["discarded"] == ident, got.text
    _nothing_of(lark, ident, data)
    # told twice, the second finds nothing of theirs waiting and says so
    again = _remove(client, "lark", ident, MARIA, room="0", draft="1")
    assert again.status_code == 404 and "nothing was touched" in again.json()["message"]


def test_a_browser_nobody_identified_takes_back_its_own_draft_and_no_other(osprey):
    mine = _client({"beeverforge_visitor": "firstbrowser01"})
    other = _client({"beeverforge_visitor": "otherbrowser02"})
    data = b"%PDF what this browser has not sent"
    ident = _attach(mine, "osprey", data, "room=0")

    refused = _remove(other, "osprey", ident, room="0")
    assert refused.status_code == 404, refused.text
    assert data in _kept(osprey).values()

    got = _remove(mine, "osprey", ident, room="0")
    assert got.status_code == 200 and got.json()["data"]["discarded"] == ident, got.text
    _nothing_of(osprey, ident, data)


def test_removing_more_drafts_leaves_no_more_files(osprey):
    client = _client({"beeverforge_visitor": "firstbrowser01"})

    def one_round(data: bytes) -> str:
        ident = _attach(client, "osprey", data, "room=0")
        assert _remove(client, "osprey", ident, room="0").status_code == 200
        return ident

    first = one_round(b"%PDF number one")
    after_one = set(_kept(osprey))
    later = [one_round(b"%%PDF number %d" % n) for n in range(2, 6)]

    assert set(_kept(osprey)) == after_one
    assert not [name for name in after_one for ident in (first, *later) if ident in name]


def test_a_draft_never_sent_in_time_leaves_no_file_of_its_own(lark, monkeypatch):
    monkeypatch.setenv(files.DRAFT_HOURS_ENV, "1")
    client, data = _client(), b"%PDF esquecido"
    old = _attach(client, "lark", data, "room=0", MARIA)
    past = time.time() - 2 * 3600
    for meta in (product_state_dir(product_key(lark)) / "attachments").rglob(f"{old}.json"):
        os.utime(meta, (past, past))

    _attach(client, "lark", b"%PDF outro", "room=0", MARIA)

    _nothing_of(lark, old, data)


def test_an_erase_beside_an_attach_of_the_same_file_never_leaves_half_a_draft(osprey):
    key, data = product_key(osprey), b"%PDF attached and removed at once"
    ident = hashlib.sha256(data).hexdigest()
    where = {"conversation": "visitor:firstbrowser01", "owner": "a" * 64}
    failed: list[BaseException] = []

    def again_and_again(act) -> None:
        try:
            for _ in range(100):
                act()
        except BaseException as exc:  # noqa: BLE001 — said by the assert below
            failed.append(exc)

    threads = [threading.Thread(target=again_and_again, args=(act,)) for act in (
        lambda: files.keep_draft(key, name="nota.pdf", data=data, **where),
        lambda: files.drop_draft(key, ident=ident, **where))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not failed
    parts = [name for name in _kept(osprey) if ident in name]
    assert len(parts) in (0, 2), parts        # its bytes and its description, or neither


async def test_an_erase_that_waits_for_another_files_write_leaves_the_door_free(osprey,
                                                                                monkeypatch):
    """A product's drafts share one lock, and another file may be in the middle of being written
    under it. The act waits for it away from the event loop: the door goes on answering, and the
    draft is erased once the write is over."""
    import asyncio

    import httpx

    from beeverforge.api.app import app

    cookies = {"beeverforge_visitor": "firstbrowser01"}
    data = b"%PDF taken back while another file is written"
    ident = _attach(_client(cookies), "osprey", data, "room=0")
    writing, go_on, real = threading.Event(), threading.Event(), files._private

    def slowly(path, what) -> None:
        writing.set()
        go_on.wait(20)
        real(path, what)

    monkeypatch.setattr(files, "_private", slowly)
    another = threading.Thread(target=lambda: files.keep_draft(
        product_key(osprey), name="large.pdf", data=b"%PDF another, large",
        conversation="visitor:otherbrowser02", owner="b" * 64))
    another.start()
    try:
        assert writing.wait(10), "the other file never came to be written"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://door", cookies=cookies) as door:
            erase = asyncio.create_task(door.post(
                "/api/act/product_discard_attachment",
                json={"params": {"project": "osprey", "attachment": ident, "room": "0"}}))
            await asyncio.sleep(0.3)
            other = await asyncio.wait_for(
                door.get("/api/v1/product/osprey/attachments?room=0"), timeout=5)
            waited = not erase.done()
            go_on.set()
            got = await asyncio.wait_for(erase, timeout=20)
    finally:
        go_on.set()
        another.join()

    assert other.status_code == 200 and waited, "the door answered nothing while the erase waited"
    assert got.status_code == 200 and got.json()["data"]["discarded"] == ident, got.text
    assert not [name for name in _kept(osprey) if ident in name]


@pytest.mark.parametrize("shape", ["signed in", "nobody identified"])
def test_in_the_room_a_person_takes_back_their_own_draft(request, shape):
    if shape == "signed in":
        project, client, who = request.getfixturevalue("lark"), _client(), MARIA
    else:
        project, who = request.getfixturevalue("osprey"), {}
        client = _client({"beeverforge_visitor": "firstbrowser01"})
    data = b"%PDF in the room, not sent"
    ident = _attach(client, project.name, data, "room=1", who)

    refused = _remove(client, project.name, ident, who, room="1")
    assert refused.status_code == 403, refused.text
    assert "product-owner" in refused.json()["message"]
    assert data in _kept(project).values()

    got = _remove(client, project.name, ident, who, room="1", draft="1")

    assert got.status_code == 200 and got.json()["data"]["discarded"] == ident, got.text
    _nothing_of(project, ident, data)


def test_another_browser_nobody_identified_cannot_take_back_a_draft_in_the_room(osprey):
    first = _client({"beeverforge_visitor": "firstbrowser01"})
    second = _client({"beeverforge_visitor": "secondbrowser02"})
    data = b"%PDF in the room, not sent"
    ident = _attach(first, "osprey", data, "room=1")

    got = _remove(second, "osprey", ident, room="1", draft="1")

    assert got.status_code == 404, got.text
    assert data in _kept(osprey).values()
