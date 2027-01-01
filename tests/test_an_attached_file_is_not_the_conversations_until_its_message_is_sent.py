"""A file attached and not yet sent is its person's draft, and nobody else's.

The page hands a file to the server the moment it is attached. Bound to the conversation there and
then, it was listed, handed to the turn being answered and filed by the role while its person was
still writing the message that would carry it. These tests hold:

  1. a draft is not a file of the conversation: not listed, not handed to a turn, not fileable;
  2. only its person opens, sends or removes it;
  3. a message they send makes it the conversation's, and a refused message sends nothing;
  4. a draft removed, or never sent, leaves no byte behind, and takes no sent file with it;
  5. files kept before are read as before, and with sealing on no draft rests in clear.
"""
from __future__ import annotations

import os
import time

import pytest

from beeverforge import actions
from beeverforge.actions.base import NOT_FOUND, Actor
from beeverforge.memory import sealed
from beeverforge.paths import product_state_dir
from beeverforge.product import attachments as files
from beeverforge.product import shared_files
from tests import documents_bed as bed
from tests import test_a_file_is_attached_in_the_conversation as attached

ANA, BRUNO, KEY = attached.ANA, attached.BRUNO, attached.KEY
_as, _upload = attached._as, attached._upload
dispatched, filing, panel = attached.dispatched, attached.filing, attached.panel

ROOM = "lark"
ANA_ACTOR = Actor(id="ana", via="panel", conversation=ANA)
BRUNO_ACTOR = Actor(id="bruno", via="panel", conversation=BRUNO)
SECRET = b"%PDF what Ana has not sent yet"


def _attach(actor=ANA_ACTOR, conversation=ROOM, name="ata.pdf", data=SECRET) -> files.Attachment:
    return files.keep_draft(KEY, conversation=conversation, owner=files.draft_owner(actor),
                            name=name, data=data)


def _draft(kept, actor=ANA_ACTOR, conversation=ROOM):
    return files.draft(KEY, conversation=conversation, owner=files.draft_owner(actor),
                       ident=kept.id)


def _on_disk() -> list[bytes]:
    root = product_state_dir(KEY) / "attachments"
    return [one.read_bytes() for one in root.rglob("*") if one.is_file()]


async def _say(actor=ANA_ACTOR, *, message="olha", attachments=(), wait="false", **more):
    return await actions.perform("product_say", by=actor, project="lark", thread=ROOM,
                                 message=message, attachments=list(attachments), wait=wait,
                                 **more)


def _listed(conversation=ROOM) -> list[str]:
    return [f["id"] for f in files.listed_in(KEY, conversation)]


def _handed(conversation=ROOM) -> list[str]:
    return [f.id for f in files.sent_earlier(KEY, conversation)]


# ── 1. a draft is not the conversation's ───────────────────────────────────────────────────────

def test_a_file_attached_and_not_sent_is_not_a_file_of_the_conversation(panel, tmp_path):
    sent = _upload(panel, "ana-token", "ata.pdf", SECRET, query="room=1").json()
    assert sent["ok"] and sent["name"] == "ata.pdf" and sent["size"] == len(SECRET), sent

    listed = panel.get("/api/product/lark/attachments?room=1", headers=_as("ana-token"))
    assert listed.json()["files"] == []
    assert _listed() == [] and _handed() == []
    assert files.find(KEY, conversation=ROOM, ident=sent["id"]) is None
    here = shared_files.shared_here(bed.project(tmp_path), ROOM, ["ata.pdf"])
    assert here.missing == ["ata.pdf"] and here.found == []
    # its own person sees it back, by the id the upload answered
    back = panel.get(f"/api/product/lark/attachments/{sent['id']}?room=1",
                     headers=_as("ana-token"))
    assert back.status_code == 200 and back.content == SECRET
    other = panel.get(f"/api/product/lark/attachments/{sent['id']}?room=1",
                      headers=_as("bruno-token"))
    assert other.status_code == 404


# ── 2. nobody else's ───────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_message_that_does_not_carry_the_draft_is_not_handed_it(dispatched):
    kept = _attach()

    for actor in (BRUNO_ACTOR, ANA_ACTOR):
        out = await _say(actor)
        assert out.ok, out.message
        assert dispatched["input"].attachments == []
        assert _handed() == [] and _listed() == []

    refused = await _say(BRUNO_ACTOR, attachments=[kept.id])
    assert not refused.ok and "not one sent in this conversation" in refused.message
    assert _listed() == [] and _draft(kept) is not None
    assert _draft(kept, BRUNO_ACTOR) is None


def test_two_browsers_nobody_identified_do_not_share_a_draft():
    one, two = (Actor(id="", via="panel", conversation=f"visitor:{n}") for n in (1, 2))
    kept = _attach(one)
    assert _draft(kept, one) is not None and _draft(kept, two) is None


# ── 3. sent with its message ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_message_that_carries_the_draft_makes_it_the_conversations(dispatched, tmp_path):
    kept = _attach()

    out = await _say(message="", attachments=[kept.id])

    assert out.ok, out.message
    assert len(dispatched["input"].attachments) == 1
    assert _listed() == [kept.id] and _handed() == [kept.id] and _draft(kept) is None
    assert files.data_of(KEY, files.find(KEY, conversation=ROOM, ident=kept.id)) == SECRET
    assert shared_files.shared_here(bed.project(tmp_path), ROOM, ["ata.pdf"]).missing == []


@pytest.mark.asyncio
async def test_a_message_refused_before_the_door_sends_nothing(dispatched):
    kept = _attach()

    out = await _say(attachments=[kept.id], message_id="no")

    assert not out.ok
    assert _listed() == [] and _draft(kept) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("wait", ["false", "true"], ids=["sent and left", "sent and waited for"])
async def test_a_message_the_door_refuses_gives_the_draft_back(dispatched, monkeypatch, wait):
    from beeverforge.actions import catalog

    class _Down:
        async def start_workflow(self, *_a, **_k):
            raise ConnectionError("nobody there")

    async def _connected():
        return _Down(), None

    monkeypatch.setattr(catalog, "_connected", _connected)
    before = files.store(KEY, conversation=ROOM, name="antes.pdf", data=b"%PDF sent before")
    again = _attach(name="antes.pdf", data=b"%PDF sent before")
    kept = _attach()

    out = await _say(attachments=[kept.id, again.id], wait=wait)

    assert not out.ok and "not answering" in out.message, out.message
    assert _listed() == [before.id], "a refused message sent a file, or took a sent one out"
    assert _draft(kept) is not None and _draft(again) is not None


# ── 4. removed, or never sent ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_draft_removed_is_erased_and_takes_no_sent_file_with_it(filing, monkeypatch):
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    sent = files.store(KEY, conversation=ROOM, name="ata.pdf", data=b"%PDF minutes")
    same = _attach(BRUNO_ACTOR, data=b"%PDF minutes")
    only = _attach(BRUNO_ACTOR, name="so-meu.pdf")
    hers = _attach(ANA_ACTOR, name="so-meu.pdf")

    # in the project's room, by a person who is no admin: their own draft is theirs to remove
    for kept in (same, only):
        out = await actions.perform("product_discard_attachment", by=BRUNO_ACTOR,
                                    project="lark", attachment=kept.id, room="1")
        assert out.ok and out.data["discarded"] == kept.id, out.message
        assert _draft(kept, BRUNO_ACTOR) is None

    assert _listed() == [sent.id]
    assert files.data_of(KEY, sent) == b"%PDF minutes"
    assert _draft(hers) is not None, "one person's removal took another's draft"
    assert files.drop_draft(KEY, conversation=ROOM, owner=files.draft_owner(ANA_ACTOR),
                            ident=hers.id)
    assert SECRET not in _on_disk()
    # with no draft, the sent file is still an admin's alone to take out
    out = await actions.perform("product_discard_attachment", by=BRUNO_ACTOR, project="lark",
                                attachment=sent.id, room="1")
    assert not out.ok and "product admin" in out.message


@pytest.mark.asyncio
async def test_a_removal_said_to_be_of_the_unsent_file_never_reaches_a_sent_one(filing,
                                                                               monkeypatch):
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    data = b"%PDF minutes"
    sent = files.store(KEY, conversation=ANA, name="ata.pdf", data=data)

    async def remove(**said):
        return await actions.perform("product_discard_attachment", by=ANA_ACTOR, project="lark",
                                     attachment=sent.id, room="0", **said)

    # no draft is left under that id: its message went, or its time passed
    out = await remove(draft="1")
    assert not out.ok and out.code == NOT_FOUND and "nothing was touched" in out.message
    assert _listed(ANA) == [sent.id] and files.data_of(KEY, sent) == data

    # the same bytes attached again: the draft goes, and the file already sent stays
    again = _attach(ANA_ACTOR, conversation=ANA, data=data)
    assert again.id == sent.id
    out = await remove(draft="1")
    assert out.ok and out.data["discarded"] == sent.id, out.message
    assert _draft(again, ANA_ACTOR, ANA) is None
    assert _listed(ANA) == [sent.id] and files.data_of(KEY, sent) == data

    # without the word, the call is the discard of a sent file, as it was
    out = await remove()
    assert out.ok and _listed(ANA) == [], out.message


def test_a_draft_never_sent_is_erased_when_the_next_one_is_kept(monkeypatch):
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    monkeypatch.setenv(files.DRAFT_HOURS_ENV, "2")
    old, fresh = _attach(), _attach(name="novo.pdf", data=b"%PDF fresh")
    past = time.time() - 3 * 3600
    for meta in (product_state_dir(KEY) / "attachments" / "drafts").rglob(f"{old.id}.json"):
        os.utime(meta, (past, past))

    _attach(BRUNO_ACTOR, conversation=BRUNO, data=b"%PDF another")

    assert _draft(old) is None and SECRET not in _on_disk()
    assert _draft(fresh) is not None


def test_forgetting_a_conversation_or_the_product_erases_its_drafts(monkeypatch):
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    _attach(conversation=ANA)
    _attach(conversation=ROOM, data=b"%PDF of the room")

    files.forget_conversation(KEY, ANA)
    assert SECRET not in _on_disk() and b"%PDF of the room" in _on_disk()
    files.forget_product(KEY)
    assert _on_disk() == []


# ── 5. filing it oneself, what was kept before, and sealing ────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("row", ["product_file_attachment", "product_document_upload"])
async def test_a_person_files_what_they_attached_from_the_page(filing, row):
    kept = _attach(conversation=ANA)

    out = await actions.perform(row, by=ANA_ACTOR, project="lark", attachment=kept.id, room="0")

    assert out.ok, out.message
    assert filing.written[0][1] == SECRET
    assert _listed(ANA) == [kept.id] and _draft(kept, conversation=ANA) is None
    assert files.listed_in(KEY, ANA)[0]["filed"] == out.data["path"]


@pytest.mark.asyncio
async def test_nobody_files_another_persons_draft(filing):
    kept = _attach(BRUNO_ACTOR)

    out = await actions.perform("product_file_attachment", by=ANA_ACTOR, project="lark",
                                attachment=kept.id, room="1")

    assert not out.ok and filing.written == [] and _listed() == []
    assert _draft(kept, BRUNO_ACTOR) is not None


@pytest.mark.parametrize("switch", ["off", ""])
def test_a_file_kept_before_is_read_as_before(monkeypatch, switch):
    monkeypatch.setenv(sealed.SWITCH_ENV, switch)
    kept = files.store(KEY, conversation=ANA, name="antigo.pdf", data=b"%PDF old")
    monkeypatch.delenv(sealed.SWITCH_ENV)

    assert _listed(ANA) == [kept.id] and _handed(ANA) == [kept.id]
    found, why = files.resolve(KEY, conversation=ANA, idents=[kept.id],
                               sender=files.draft_owner(ANA_ACTOR))
    assert not why and files.data_of(KEY, found[0]) == b"%PDF old"


def test_with_sealing_on_no_byte_of_a_draft_rests_in_clear():
    assert sealed.sealing_on()
    kept = _attach(name="segredo-da-ana.pdf")

    on_disk = b"".join(_on_disk())
    assert on_disk and SECRET not in on_disk and b"segredo-da-ana" not in on_disk
    found = _draft(kept)
    assert found.name == "segredo-da-ana.pdf" and files.data_of(KEY, found) == SECRET
    root = product_state_dir(KEY) / "attachments" / "drafts"
    written = [one for one in root.rglob("*") if one.is_file() and one.suffix != ".lock"]
    assert written and all(one.stat().st_mode & 0o077 == 0 for one in written)
    assert all("ana" not in str(one.relative_to(root)) for one in written)
