"""A project's conversations with the product role can be shared, renamed and deleted (#1029,
#1023).

WHAT THE PROOF IS: two people of one project open two shared conversations, rename one, and delete
a private one; one of them shares a private conversation, the other reads and continues it, and a
person of another project cannot see that it exists.

    1. several shared conversations, each named, opened by anybody in the project;
    2. every private conversation of one's own, the first included, renamed and deleted;
    3. a shared one is renamed and deleted by who opened it and by the product's admins — nobody
       else — and the project's room by nobody;
    4. deleting says what is erased and what stays;
    5. a private conversation shared moves: the project reads it and continues it, and it says who
       shared it and when; the private lines are gone;
    6. who can read a conversation is said before a person writes;
    7. another project's person is told "not found", never "denied";
    8. a shared conversation is a ROOM in every rule the core has (ADR-0026, ADR-0032).
"""
from __future__ import annotations

import asyncio

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.memory import transcript

ANA, BRUNO, CARLA = "person:ana", "person:bruno", "person:carla"


def _by(who: str) -> Actor:
    return Actor(id=who, via="panel", conversation=f"person:{who}")


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Two projects of two products — acme (admin: `boss`) and other — on a real SQLite store."""
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)

    def make(name: str, admins: list[str]):
        return Project(name=name, repo_path="/t", language="en",
                       tracker=ProviderRef(kind="github", repo="a/b"),
                       forge=ProviderRef(kind="github", repo="a/b"),
                       product=ProductConfig(docs_repo=f"{name}/docs", agent_name="Clara",
                                             admins=admins))

    projects = {"acme": make("acme", ["boss"]), "other": make("other", [])}
    monkeypatch.setattr(catalog, "_product_module",
                        lambda name, **_k: (object(), projects[name], None) if name in projects
                        else (None, None, catalog.refused(catalog.NOT_FOUND, "no such project")))
    return projects


async def _do(row: str, who: str, project: str = "acme", **params):
    return await actions.perform(row, by=_by(who), project=project, **params)


async def _open(who: str, title: str, project: str = "acme") -> str:
    out = await _do("product_shared_create", who, project, title=title)
    assert out.ok, out.message
    return out.data["thread"]


# ── 1. several shared conversations ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_project_has_several_shared_conversations_each_with_a_name(world):
    first = await _open("ana", "Pricing rules")
    second = await _open("bruno", "Onboarding flow")
    assert first != second and first.startswith("room:") and second.startswith("room:")
    for who in ("ana", "bruno"):
        listed = (await _do("product_sessions", who)).data["shared"]
        assert {s["name"] for s in listed} == {"Pricing rules", "Onboarding flow"}
        assert all(s["audience"] == "project" for s in listed)
    named = {s["name"]: s for s in (await _do("product_sessions", "ana")).data["shared"]}
    assert named["Pricing rules"]["created_by"] == "ana" and named["Pricing rules"]["created_at"]


@pytest.mark.asyncio
async def test_a_shared_conversation_needs_a_name(world):
    out = await _do("product_shared_create", "ana", title="  \n ")
    assert not out.ok and out.code == actions.INVALID


@pytest.mark.asyncio
async def test_anybody_in_the_project_may_read_and_continue_a_shared_conversation(world):
    from beeverforge.api.product_chat import conversation_for

    key = await _open("ana", "Pricing rules")
    bruno = _by("bruno")
    assert conversation_for(bruno, world["acme"], {"thread": key}) == (key, "")
    thread = await _do("product_thread", "bruno", thread=key)
    assert thread.ok and thread.data["thread"] == key and thread.data["private"] is False


@pytest.mark.asyncio
async def test_a_room_name_nobody_opened_is_no_conversation(world):
    from beeverforge.api.product_chat import conversation_for

    assert conversation_for(_by("ana"), world["acme"], {"thread": "room:abcdef12"})[0] == ""
    out = await _do("product_thread", "ana", thread="room:abcdef12")
    assert not out.ok and out.code == actions.NOT_FOUND
    # a name that is not shaped like one is refused too, and the project's room still opens
    assert not (await _do("product_thread", "ana", thread="room:../x")).ok
    assert (await _do("product_thread", "ana", thread="acme")).ok


# ── 2. every private conversation of one's own, the first included ──────────────────────────────

@pytest.mark.asyncio
async def test_the_first_private_conversation_is_renamed_and_deleted_like_any_other(world):
    transcript.record(world["acme"], thread=ANA, role="person", actor="ana", text="a first idea")
    named = await _do("product_session_rename", "ana", session="", title="My notes")
    assert named.ok and named.data["title"] == "My notes"
    listed = (await _do("product_sessions", "ana")).data["sessions"]
    assert [(s["session"], s["title"]) for s in listed] == [("", "My notes")]

    gone = await _do("product_session_delete", "ana", session="")
    assert gone.ok and gone.data["lines"] == 1
    assert (await _do("product_sessions", "ana")).data["sessions"] == []
    assert transcript.recent(world["acme"], thread=ANA) == []


# ── 3. who may rename and delete a shared one ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_creator_and_a_product_admin_rename_a_shared_conversation_and_nobody_else(world):
    key = await _open("ana", "Pricing rules")
    out = await _do("product_session_rename", "bruno", thread=key, title="Mine now")
    assert not out.ok and out.code == actions.DENIED
    assert (await _do("product_session_rename", "ana", thread=key, title="Pricing v2")).ok
    assert (await _do("product_session_rename", "boss", thread=key, title="Pricing v3")).ok
    listed = {s["thread"]: s for s in (await _do("product_sessions", "bruno")).data["shared"]}
    assert listed[key]["name"] == "Pricing v3" and listed[key]["can_manage"] is False
    assert {s["thread"]: s for s in (await _do("product_sessions", "ana")).data["shared"]}[
        key]["can_manage"] is True
    # its name is how the project finds it: never cleared
    assert not (await _do("product_session_rename", "ana", thread=key, title="")).ok


@pytest.mark.asyncio
async def test_a_shared_conversation_is_deleted_by_its_creator_or_an_admin_only(world):
    key, other = await _open("ana", "One"), await _open("ana", "Two")
    refused = await _do("product_session_delete", "bruno", thread=key)
    assert not refused.ok and refused.code == actions.DENIED
    assert (await _do("product_session_delete", "ana", thread=key)).ok
    assert (await _do("product_session_delete", "boss", thread=other)).ok
    assert (await _do("product_sessions", "bruno")).data["shared"] == []
    gone = await _do("product_thread", "bruno", thread=key)
    assert not gone.ok and gone.code == actions.NOT_FOUND


@pytest.mark.asyncio
async def test_the_room_is_nobody_s_to_rename_or_delete(world):
    for row in ("product_session_rename", "product_session_delete"):
        extra = {"title": "x"} if row.endswith("rename") else {}
        out = await _do(row, "boss", thread="acme", **extra)
        assert not out.ok and out.code == actions.DENIED, row


# ── 4. deleting says what is erased and what stays ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_deleting_lists_what_is_erased_and_what_stays(world):
    key = await _open("ana", "Pricing rules")
    transcript.record(world["acme"], thread=key, role="person", actor="ana",
                      text="the discount is ten percent")
    transcript.record(world["acme"], thread="room:keepme01", role="person", actor="ana",
                      text="another conversation's words")
    out = await _do("product_session_delete", "ana", thread=key)
    assert out.ok and out.data["lines"] == 1 and out.data["complete"]
    assert "stays" in out.message
    assert any("lines said" in e for e in out.data["erased"])
    stays = " ".join(out.data["stays"])
    assert all(word in stays for word in ("requirements", "decisions", "cards"))
    assert transcript.recent(world["acme"], thread=key) == []
    assert [t.text for t in transcript.recent(world["acme"], thread="room:keepme01")] == [
        "another conversation's words"]


# ── 5. sharing a private conversation ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_private_conversation_shared_is_read_and_continued_by_the_project(world):
    proj = world["acme"]
    transcript.record(proj, thread="person:ana~aaaa1", role="person", actor="ana",
                      text="what does the contract say about renewal?")
    transcript.record(proj, thread="person:ana~aaaa1", role="agent",
                      text="It renews yearly unless cancelled.")
    assert (await _do("product_thread", "bruno", thread="person:ana~aaaa1")).ok is False

    shared = await _do("product_session_share", "ana", session="aaaa1")
    assert shared.ok, shared.message
    key = shared.data["thread"]
    assert shared.data["shared_by"] == "ana" and shared.data["shared_at"]
    assert shared.data["lines"] == 2 and shared.data["private_erased"] is True
    assert shared.data["name"].startswith("what does the contract say")

    read = await _do("product_thread", "bruno", thread=key)
    assert read.ok and [t["text"] for t in read.data["turns"]] == [
        "what does the contract say about renewal?", "It renews yearly unless cancelled."]
    # it is continued where it is shared, and the private one is gone from her list
    transcript.record(proj, thread=key, role="person", actor="bruno", text="and termination?")
    assert [t.text for t in transcript.recent(proj, thread=key)][-1] == "and termination?"
    assert (await _do("product_sessions", "ana")).data["sessions"] == []
    assert transcript.recent(proj, thread="person:ana~aaaa1") == []
    info = (await _do("product_conversation", "bruno", thread=key)).data
    assert info["audience"] == "project" and info["shared_by"] == "ana" and info["shared_at"]


@pytest.mark.asyncio
async def test_sharing_leaves_no_rolling_summary_of_the_private_conversation_behind(world):
    from beeverforge.memory import thread

    proj = world["acme"]
    transcript.record(proj, thread="person:ana~aaaa1", role="person", actor="ana", text="hello")
    thread.write(proj, "person:ana~aaaa1", thread.Cut(
        summary="a private summary", notes="", through="2026-01-01T00:00:00+00:00", turns=1))
    assert thread.read(proj, "person:ana~aaaa1") is not None
    assert (await _do("product_session_share", "ana", session="aaaa1")).ok
    assert thread.read(proj, "person:ana~aaaa1") is None


@pytest.mark.asyncio
async def test_only_the_owner_shares_and_only_what_was_said(world):
    transcript.record(world["acme"], thread="person:ana~aaaa1", role="person", actor="ana",
                      text="private words")
    # Bruno's "aaaa1" is Bruno's own, which holds nothing
    out = await _do("product_session_share", "bruno", session="aaaa1")
    assert not out.ok and out.code == actions.INVALID
    # the room cannot be shared, and a caller nobody keyed has no conversation of their own
    anon = await actions.perform("product_session_share", by=Actor(id="cli", via="cli"),
                                 project="acme", session="aaaa1")
    assert not anon.ok
    assert transcript.recent(world["acme"], thread="person:ana~aaaa1")


@pytest.mark.asyncio
async def test_a_shared_conversation_keeps_its_files(world, tmp_path):
    from beeverforge.product import attachments
    from beeverforge.product.key import product_key

    proj = world["acme"]
    transcript.record(proj, thread=ANA, role="person", actor="ana", text="see the notes")
    sent = attachments.store(product_key(proj), conversation=ANA, name="notes.txt",
                             data=b"hello there")
    out = await _do("product_session_share", "ana", session="")
    assert out.ok, out.message
    assert attachments.find(product_key(proj), conversation=out.data["thread"],
                            ident=sent.id) is not None
    assert attachments.find(product_key(proj), conversation=ANA, ident=sent.id) is None


# ── 6. who can read it, said before a person writes ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_audience_of_every_kind_of_conversation_is_said_up_front(world):
    key = await _open("ana", "Pricing rules")
    private = (await _do("product_conversation", "ana", session="aaaa1")).data
    assert private["audience"] == "owner" and private["kind"] == "private"
    assert "Only you" in private["readers"] and private["can_share"] is True
    assert private["on_delete"]["erased"] and private["on_delete"]["stays"]
    room = (await _do("product_conversation", "ana", thread="acme")).data
    assert room["audience"] == "project" and room["kind"] == "room" and not room["can_delete"]
    shared = (await _do("product_conversation", "bruno", thread=key)).data
    assert shared["audience"] == "project" and shared["kind"] == "shared"
    assert "Everybody in the project" in shared["readers"]
    assert shared["can_rename"] is False and shared["can_share"] is False
    assert (await _do("product_conversation", "ana", thread=key)).data["can_delete"] is True


# ── 7. another project's person is told "not found" ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_person_of_another_project_gets_not_found_never_denied(world):
    key = await _open("ana", "Pricing rules")
    for row, extra in (("product_thread", {}), ("product_conversation", {}),
                       ("product_session_rename", {"title": "x"}),
                       ("product_session_delete", {}), ("product_say", {"message": "hi"})):
        out = await _do(row, "carla", project="other", thread=key, **extra)
        assert not out.ok and out.code == actions.NOT_FOUND, (row, out)
    assert (await _do("product_sessions", "carla", project="other")).data["shared"] == []
    # nothing of it was touched
    assert [s["name"] for s in (await _do("product_sessions", "ana")).data["shared"]] == [
        "Pricing rules"]


@pytest.mark.asyncio
async def test_the_socket_refuses_a_conversation_of_another_project_as_not_there(world):
    from beeverforge.api.product_chat import conversation_for

    key = await _open("ana", "Pricing rules")
    key2, why = conversation_for(_by("carla"), world["other"], {"thread": key})
    assert key2 == "" and "no such conversation" in why


@pytest.mark.asyncio
async def test_sharing_in_one_project_is_invisible_in_the_other(world):
    transcript.record(world["acme"], thread=ANA, role="person", actor="ana", text="acme secret")
    shared = await _do("product_session_share", "ana", session="")
    assert shared.ok
    assert (await _do("product_sessions", "carla", project="other")).data["shared"] == []


# ── 8. a shared conversation is a room in every rule ────────────────────────────────────────────

def test_a_shared_conversation_is_answered_as_a_room_never_as_a_direct_one():
    from beeverforge.product.conversation import is_private, is_room
    from beeverforge.product.door import is_direct
    from beeverforge.product.engine import Message

    key = "room:abcdef12"
    assert is_room(key) and not is_private(key)
    assert is_direct(Message(text="hi", project="acme", conversation=key)) is False
    assert is_direct(Message(text="hi", project="acme", conversation=ANA)) is True


def test_a_shared_conversation_s_frames_reach_whoever_may_read_the_project_and_no_other():
    from beeverforge.api.product_chat import Subscriber, may_receive

    def sub(own, may=True, product="acme"):
        return Subscriber(person=own, own=own, product=product, project="acme",
                          conversation="room:abcdef12", may_read_room=may,
                          frames=asyncio.Queue())

    key = "room:abcdef12"
    assert may_receive(sub(ANA), product="acme", conversation=key)
    assert may_receive(sub(BRUNO), product="acme", conversation=key)
    assert not may_receive(sub(BRUNO, may=False), product="acme", conversation=key)
    assert not may_receive(sub(BRUNO, product="other"), product="acme", conversation=key)


def test_a_shared_name_is_one_line_and_bounded():
    from beeverforge.product import shared

    assert shared.clean_name("  Pricing\n rules\x07 " + "x" * 200).startswith("Pricing rules")
    assert len(shared.clean_name("x" * 200)) == 80


@pytest.mark.asyncio
async def test_a_conversation_with_a_proposal_waiting_is_not_shared_until_it_is_answered(
        world, monkeypatch):
    from beeverforge.product import staging

    transcript.record(world["acme"], thread=ANA, role="person", actor="ana", text="a requirement")
    monkeypatch.setattr(staging, "waiting_in", lambda *_a, **_k: {"token": "t"})
    out = await _do("product_session_share", "ana", session="")
    assert not out.ok and out.code == actions.CONFLICT
    assert transcript.recent(world["acme"], thread=ANA)
    assert (await _do("product_sessions", "bruno")).data["shared"] == []


def test_a_product_whose_registry_cannot_be_read_can_still_be_forgotten(tmp_path, monkeypatch):
    """`project forget` unlinks the registry: an unreadable one is the case it exists for."""
    from beeverforge.product import shared

    path = tmp_path / "shared_conversations.json"
    path.write_text("{ this is not json", encoding="utf-8")
    monkeypatch.setattr(shared, "_file", lambda product: path)

    assert shared.forget_product("acme") == 0

    assert not path.exists()
