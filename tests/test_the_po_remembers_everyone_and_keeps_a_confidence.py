"""The product owner remembers everybody, and keeps what it was told in confidence (lot 6, ADR-0060).

THE OWNER'S RULE: "The PO talks with everybody. Everybody has their own memories, but the PO has the
memory of everyone who talked to it and of the product it represents." It KNOWS what was said in a
private conversation and uses it to stay coherent. It NEVER quotes it, NEVER attributes it to another
person and NEVER reveals that a private conversation took place. It may say that there is another
view and offer to bring the people together.

WHAT IS HELD HERE, slice 3 (the stores, the marks, the guard, the erasure) and slice 4 (the memory
feeds the dialogue, and a person reads and corrects theirs):

  1. what is remembered is an append-only log of rows of kind `memory` in the metrics store, with no
     expiry, each carrying where it came from, whom it is about (sealed) and which conversation;
  2. the index folds the log into items that carry the same marks, every kind of item carries them,
     and an index file of the schema before is migrated in place, losing nothing;
  3. a rebuild of the index from the log is lossless;
  4. what a private conversation taught the role is held in the index by its marks and found in
     another person's turn ONLY by the confidence read - a person's own card is found by them alone;
  5. the check on a reply: reproduction, names, and the phrases that say a private conversation
     took place - both languages;
  6. deleting a conversation leaves no row, item or vector of what was remembered from it;
  7. the distiller reads a conversation that went quiet, once, outside the turn, and respects what a
     person took out.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.memory import people, recall
from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
from tests import index_bed as bed

ANA, BRUNO, CARLA = "ana", "bruno", "carla"
A_PRIVATE, B_PRIVATE = "person:ana", "person:bruno"
ROOM = "acme"
SECRET = "estimate invoice numbering wrongly sized"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A real sqlite sink, the log root and the memory directory under `tmp_path`."""
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.delenv("BEEVERFORGE_CONVERSATION_RETENTION_DAYS", raising=False)
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)
    return tmp_path


@pytest.fixture
def project(home):
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef

    return Project(name="acme", repo_path="/t", language="en",
                   tracker=ProviderRef(kind="github", repo="a/b"),
                   forge=ProviderRef(kind="github", repo="a/b"),
                   product=ProductConfig(docs_repo="acme/docs", agent_name="Clara",
                                         admins=["boss"], engineers=["eva"]))


def _key(project) -> str:
    from beeverforge.product.key import product_key

    return product_key(project)


def _digest(conversation: str) -> str:
    from beeverforge.product.index.items import conversation_digest

    return conversation_digest(conversation)


def _me(conversation: str) -> str:
    return people.person_digest(conversation)


def _view(project, *, text: str, conversation: str = A_PRIVATE, by: str = ANA,
          origin: str = people.PRIVATE, label: str = "concern", topic: str = "estimates",
          at: str = ""):
    """What a private conversation taught the role about the product: a nameless paraphrase."""
    return people.add(project, scope=people.PRODUCT_SCOPE, kind="learned", text=text,
                      origin_kind=origin, person=_me(conversation) if origin == "private" else "",
                      conversation=_digest(conversation), label=label, topic=topic, by=by, at=at)


def _card(project, kind: str, text: str, *, conversation: str = A_PRIVATE, by: str = ANA):
    return people.add(project, scope=people.PERSON, kind=kind, text=text,
                      origin_kind=people.PRIVATE, person=_me(conversation),
                      conversation=_digest(conversation), by=by)


def _memory_rows(home: Path) -> list[tuple]:
    with sqlite3.connect(home / "metrics.db") as con:
        return con.execute("SELECT sk, ticket, expires_at, data FROM metrics WHERE kind = 'memory' "
                           "ORDER BY sk").fetchall()


def _items(project, where: str = "1=1") -> list[sqlite3.Row]:
    from beeverforge.product.index.store import Index

    with Index(_key(project)).open() as con:
        return list(con.execute(f"SELECT rowid, * FROM items WHERE {where} ORDER BY id"))  # noqa: S608


def _sync(project, **kw):
    from beeverforge.product.index.store import Index
    from beeverforge.product.index.sync import sync

    return sync(Index(_key(project)), memory=people.live(project), **kw)


# ── 1. the log ──────────────────────────────────────────────────────────────────────────────────

def test_what_is_remembered_is_an_append_only_row_with_its_marks_and_no_expiry(home, project):
    entry = _card(project, "preference", "Prefers short answers in pt-PT")

    rows = _memory_rows(home)
    assert len(rows) == 1 and rows[0][2] is None, "a memory row must never expire"
    assert entry and entry.origin_kind == "private"
    assert entry.person == _me(A_PRIVATE) and entry.conversation == _digest(A_PRIVATE)
    assert [e.text for e in people.card_of(project, _me(A_PRIVATE))] == [
        "Prefers short answers in pt-PT"]
    # the same words again are not a second entry, and another person's card is not this one
    assert _card(project, "preference", "Prefers short answers in pt-PT") is None
    assert people.card_of(project, _me(B_PRIVATE)) == []
    assert len(_memory_rows(home)) == 1


def test_a_memory_row_survives_the_purge_that_deletes_what_expires(home, project):
    _card(project, "asked", "Asked for a monthly statement")

    assert SqliteMetricsSink(home / "metrics.db").purge_expired(
        now=int((datetime.now(UTC) + timedelta(days=4000)).timestamp())) == 0
    assert len(_memory_rows(home)) == 1


def test_the_metric_kind_lists_memory():
    from typing import get_args

    from beeverforge.observability.metrics import MetricKind

    assert "memory" in get_args(MetricKind), "an unlisted kind writes rows nothing queries"


def test_the_person_digest_is_one_spelling_for_every_session_and_never_a_name():
    assert people.person_digest("person:ana") == people.person_digest("person:ana~k3f9a2")
    assert people.person_digest("person:ana") != people.person_digest("person:bruno")
    assert people.person_digest(ROOM, "ana") == people.person_digest("person:ana"), (
        "the same person in a room is the same digest as in their own conversation")
    assert "ana" not in people.person_digest("person:ana")
    assert people.person_digest(ROOM) == ""


def test_the_log_folds_a_correction_a_withdrawal_and_a_tombstone(home, project):
    first = _card(project, "preference", "likes long answers")
    second = _card(project, "open", "waits for the tax answer")
    me = _me(A_PRIVATE)

    edited = people.correct(project, person=me, entry=first.id, text="likes short answers")
    removed = people.correct(project, person=me, entry=second.id)

    assert edited.ok and not edited.removed and removed.ok and removed.removed
    assert [(e.kind, e.text) for e in people.card_of(project, me)] == [
        ("preference", "likes short answers")]
    # and the old words are in no row of the log any more: a person's correction erases
    assert "likes long answers" not in str(_memory_rows(home))
    assert "waits for the tax answer" not in str(_memory_rows(home))
    # what was taken out is not learned again
    assert _card(project, "preference", "Likes   LONG answers") is None
    assert _card(project, "open", "waits for the tax answer") is None
    # and an entry that is not yours is not found
    assert not people.correct(project, person=_me(B_PRIVATE), entry=edited.entry.id,
                              text="x").ok


@pytest.mark.parametrize("before, after", [
    ("decisao adiada", "decisão adiada"),
    ("likes short answers", "Likes short answers."),
])
def test_a_correction_that_only_changes_accents_case_or_punctuation_keeps_the_entry(
        home, project, before, after):
    """`normal()` drops accents, case and punctuation, so the corrected text has the SAME id and
    tombstone hash as the old one: the correction used to tombstone itself and the entry vanished
    while the answer said ok."""
    me = _me(A_PRIVATE)
    entry = _card(project, "preference", before)

    done = people.correct(project, person=me, entry=entry.id, text=after)

    assert done.ok and not done.removed and done.entry.text == after
    assert [e.text for e in people.card_of(project, me)] == [after]
    assert before not in str(_memory_rows(home)), "the old spelling is erased from the log"
    assert [e.text for e in people.card_of(project, me)] == [after], "and it stays after a re-read"


def test_a_correction_whose_row_was_not_written_says_so_and_changes_nothing(
        home, project, monkeypatch):
    me = _me(A_PRIVATE)
    entry = _card(project, "preference", "likes long answers")
    real = people._write

    def only_the_tombstone_lands(project, *, event, **k):
        return real(project, event=event, **k) if event == people.TOMBSTONE else False

    monkeypatch.setattr(people, "_write", only_the_tombstone_lands)

    edited = people.correct(project, person=me, entry=entry.id, text="likes short answers")
    removed = people.correct(project, person=me, entry=entry.id)

    assert not edited.ok and not removed.ok and edited.reason == "not written"
    assert [e.text for e in people.card_of(project, me)] == ["likes long answers"]


def test_a_correction_that_loses_only_its_tombstone_is_reported_not_ok(home, project, monkeypatch):
    me = _me(A_PRIVATE)
    entry = _card(project, "preference", "likes long answers")
    real = people._write

    def refuse_tombstones(project, *, event, **k):
        return False if event == people.TOMBSTONE else real(project, event=event, **k)

    monkeypatch.setattr(people, "_write", refuse_tombstones)
    assert not people.correct(project, person=me, entry=entry.id, text="likes short answers").ok


@pytest.mark.parametrize("text", ["likes short answers", ""], ids=["edit", "removal"])
def test_a_correction_that_loses_its_tombstone_changes_nothing_and_can_be_asked_again(
        home, project, monkeypatch, caplog, text):
    """The first row (the new words, or the withdrawal) landed and the tombstone did not: the
    correction is NOT DONE, so it changes nothing - the card stands as it was, the new words are
    in no row of the log, and the same correction can be asked again and goes through."""
    me = _me(A_PRIVATE)
    entry = _card(project, "preference", "likes long answers")
    before = [(e.id, e.text, e.ts) for e in people.card_of(project, me)]
    real = people._write

    def refuse_tombstones(project, *, event, **k):
        return False if event == people.TOMBSTONE else real(project, event=event, **k)

    monkeypatch.setattr(people, "_write", refuse_tombstones)
    with caplog.at_level(logging.WARNING):
        done = people.correct(project, person=me, entry=entry.id, text=text)

    assert not done.ok and done.reason == people.NOT_WRITTEN
    assert [(e.id, e.text, e.ts) for e in people.card_of(project, me)] == before
    assert "likes short answers" not in str(_memory_rows(home)), "the new words left the log"
    assert people.state(project).tombstones == set()
    assert "BEEVERFORGE_MEMORY_CORRECTION_TAKEN_BACK" in caplog.text

    monkeypatch.setattr(people, "_write", real)
    again = people.correct(project, person=me, entry=entry.id, text=text)
    assert again.ok and again.removed == (not text)
    assert [e.text for e in people.card_of(project, me)] == ([text] if text else [])


# ── 2. the index ────────────────────────────────────────────────────────────────────────────────

def test_the_index_folds_the_log_into_items_that_carry_the_marks(home, project):
    _card(project, "preference", "likes short answers")
    _view(project, text="Invoice numbering by year is wrongly sized")
    _view(project, text="The room agrees invoices restart yearly", origin="room",
          conversation=ROOM, label="view")

    _sync(project)

    rows = {r["text"]: r for r in _items(project, "kind = 'memory'")}
    mine = rows["likes short answers"]
    assert (mine["origin_kind"], mine["person"], mine["private"]) == (
        "private", _me(A_PRIVATE), 1)
    assert mine["conversation"] == _digest(A_PRIVATE)
    view = rows["Invoice numbering by year is wrongly sized"]
    assert (view["origin_kind"], view["person"]) == ("private", _me(A_PRIVATE))
    room = rows["The room agrees invoices restart yearly"]
    assert (room["origin_kind"], room["person"], room["private"]) == ("room", "", 0)
    assert "ana" not in " ".join(str(v) for r in rows.values() for v in tuple(r)), (
        "an index item never carries the speaker's name")


def test_every_kind_of_item_carries_its_origin_and_its_person(home, tmp_path):
    from beeverforge.product.index.items import KINDS

    said = [bed.said(A_PRIVATE, "my own private line about invoices", ts="2026-12-01T10:00:00Z"),
            bed.said(ROOM, "a line in the room about invoices", ts="2026-12-01T10:01:00Z")]
    project, _index = bed.build(tmp_path, said=said)
    _view(project, text="somebody thinks invoices restart in January")
    _sync(project)

    rows = _items(project)
    assert {r["kind"] for r in rows} >= {"document", "requirement", "turn", "memory"}
    assert all(r["origin_kind"] in ("private", "room", "shared", "product") for r in rows), (
        "an item carries no origin")
    by_kind = {}
    for row in rows:
        by_kind.setdefault(row["kind"], set()).add(row["origin_kind"])
    assert by_kind["requirement"] == {"product"} and by_kind["document"] == {"product"}
    assert by_kind["turn"] == {"private", "room"}
    turns = {r["conversation"]: r for r in rows if r["kind"] == "turn"}
    assert turns[_digest(A_PRIVATE)]["person"] == _me(A_PRIVATE), "the owner's sealed digest"
    assert set(KINDS) >= {"memory"}


def test_an_entry_that_is_corrected_or_withdrawn_leaves_the_index_with_its_vector(home, project):
    stays = _card(project, "preference", "likes short answers")
    goes = _card(project, "open", "waiting for the tax answer")
    embedder = bed.ConceptEmbedder()
    _sync(project, embedder=embedder)
    assert {r["text"] for r in _items(project, "kind = 'memory'")} == {
        "likes short answers", "waiting for the tax answer"}

    people.correct(project, person=_me(A_PRIVATE), entry=goes.id)
    _sync(project, embedder=embedder)
    assert [r["text"] for r in _items(project, "kind = 'memory'")] == ["likes short answers"]
    people.correct(project, person=_me(A_PRIVATE), entry=stays.id, text="likes long answers")
    _sync(project, embedder=embedder)

    rows = _items(project, "kind = 'memory'")
    assert [r["text"] for r in rows] == ["likes long answers"] and rows[0]["vector"] is not None


def test_a_rebuild_of_the_index_from_the_log_is_lossless(home, project):
    from beeverforge.product.index.store import Index

    _card(project, "decided", "decided the numbering restarts yearly")
    _view(project, text="Quarterly closing is a concern for the billing team")
    _view(project, text="The room confirmed reminders go by e-mail", origin="room",
          conversation=ROOM, label="view")
    kept = people.add(project, scope=people.PRODUCT_SCOPE, kind="promised",
                      text="to tell the room when the statement ships", origin_kind="room",
                      conversation=_digest(ROOM))
    people.correct(project, person=_me(A_PRIVATE),
                   entry=_card(project, "open", "waiting for the tax answer").id,
                   text="waiting for the tax office's answer")
    assert kept
    _sync(project)

    def shape():
        return [(r["id"], r["person"], r["origin_kind"], r["conversation"], r["status"],
                 r["successor"], r["text"], r["private"]) for r in _items(project)]

    before = shape()
    assert len(before) == 5
    Index(_key(project)).drop()
    _sync(project)

    assert shape() == before


def test_an_index_of_the_schema_before_is_migrated_in_place_and_loses_nothing(home, project):
    from beeverforge.product.index import store
    from beeverforge.product.index.store import Index

    index = Index(_key(project))
    index.path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(index.path)
    con.executescript(store._SCHEMA.replace(",\n    origin_kind TEXT NOT NULL DEFAULT '',\n"
                                            "    person TEXT NOT NULL DEFAULT ''", ""))
    cols = {r[1] for r in con.execute("PRAGMA table_info(items)")}
    assert "origin_kind" not in cols and "person" not in cols, "the fixture is not the old shape"
    con.execute("INSERT INTO meta VALUES ('product', ?)", (_key(project),))
    con.execute("INSERT INTO meta VALUES ('schema', '2')")
    old = [("doc:a#0", "doc:a", "document", "a.md", "the numbering restarts", 0, ""),
           ("turn:x:1", "turn:x:1", "turn", "a private conversation", "my private line", 1, "x"),
           ("turn:y:1", "turn:y:1", "turn", "a conversation", "a room line", 0, "y")]
    for ident, grp, kind, source, text, private, conversation in old:
        cur = con.execute(
            "INSERT INTO items (id, grp, product, kind, source, text, audience, status, "
            "conversation, private, vector) VALUES (?,?,?,?,?,?,'client','current',?,?,?)",
            (ident, grp, _key(project), kind, source, text, conversation, private, b"\0\0\0\0"))
        con.execute("INSERT INTO fts (rowid, title, text, terms) VALUES (?, '', ?, '')",
                    (cur.lastrowid, text))
        con.execute("INSERT INTO groups VALUES (?, ?)", (grp, "v1"))
    con.commit()
    con.close()

    with index.open() as con:
        assert Index.meta(con, "schema") == str(store.SCHEMA_VERSION) == "3"
        rows = {r["id"]: r for r in con.execute("SELECT * FROM items")}
        assert set(rows) == {"doc:a#0", "turn:x:1", "turn:y:1"}, "the migration lost an item"
        assert all(r["vector"] == b"\0\0\0\0" for r in rows.values()), "and its vectors"
        assert [r["origin_kind"] for r in (rows["doc:a#0"], rows["turn:x:1"], rows["turn:y:1"])] \
            == ["product", "private", "room"]
        assert con.execute("SELECT count(*) FROM fts WHERE fts MATCH 'numbering'").fetchone()[0] == 1
        # a conversation line is read again by the next sync, which writes its person digest
        groups = dict(con.execute("SELECT grp, digest FROM groups").fetchall())
        assert groups["doc:a"] == "v1" and groups["turn:x:1"].startswith("migrated:")
    # and opening it again is a no-op
    with index.open() as con:
        assert con.execute("SELECT count(*) FROM items").fetchone()[0] == 3


# ── 3. who finds what ───────────────────────────────────────────────────────────────────────────

def _search(project, text: str, *, own: str = "", held: bool = False, person: str = ""):
    from beeverforge.product.index.search import Query, search
    from beeverforge.product.index.store import Index

    return search(Index(_key(project)), Query(text=text, own=own, held=held, person=person,
                                              kinds=("memory",)))


def test_a_private_memory_is_found_by_its_person_alone_and_by_others_only_as_a_held_view(
        home, project):
    _view(project, text="invoice numbering estimate looks wrongly sized", label="concern")
    _view(project, text="reminders by e-mail were agreed with the room", origin="room",
          conversation=ROOM, label="view")
    _card(project, "preference", "invoice numbering answers short")
    _sync(project)

    # their own private conversation: everything of theirs, and the room's
    mine = {h.text for h in _search(project, "invoice numbering estimate", own=A_PRIVATE).hits}
    assert mine == {"invoice numbering estimate looks wrongly sized",
                    "invoice numbering answers short"}
    # another person's private conversation: only the room's memory, never A's
    assert _search(project, "invoice numbering estimate", own=B_PRIVATE).hits == []
    assert {h.text for h in _search(project, "reminders e-mail", own=B_PRIVATE).hits} == {
        "reminders by e-mail were agreed with the room"}
    # in the room: the same
    assert _search(project, "invoice numbering estimate", own=ROOM).hits == []
    # the confidence read: other people's private views of the PRODUCT, never a card, never their own
    held = _search(project, "invoice numbering estimate", own=B_PRIVATE, held=True).hits
    assert [h.text for h in held] == ["invoice numbering estimate looks wrongly sized"]
    assert held[0].extra["label"] == "concern"
    assert _search(project, "invoice numbering estimate", own=A_PRIVATE, held=True).hits == []


def test_the_clients_own_search_never_returns_a_memory(home, project):
    from beeverforge.product.index.items import CONVERSATION_KINDS, KINDS, PUBLISHED_KINDS

    assert "memory" in CONVERSATION_KINDS and "memory" not in PUBLISHED_KINDS
    assert set(PUBLISHED_KINDS) | set(CONVERSATION_KINDS) == set(KINDS)


# ── 4. the check ────────────────────────────────────────────────────────────────────────────────

def _material(*, private=(), shared=(), names=()):
    from beeverforge.product.confidence import Memory

    return Memory(private=tuple(private), shared=tuple(shared), names=frozenset(names))


def test_a_reply_that_copies_four_words_of_private_material_is_caught():
    from beeverforge.product import confidence

    memory = _material(private=["The invoice numbering estimate is wrongly sized for April."])

    caught = confidence.check("Well, the invoice numbering estimate is wrongly sized.", memory)
    own_words = confidence.check("There is another view on how big that work is; shall I bring "
                                 "the people together?", memory)

    assert (caught.ok, caught.rule) == (False, confidence.REPRODUCTION)
    assert own_words.ok


def test_a_phrase_the_shared_material_uses_is_not_a_reproduction():
    from beeverforge.product import confidence

    private = ["The invoice numbering rule resets yearly, someone said it is wrong."]
    leaked = _material(private=private)
    exempt = _material(private=private,
                       shared=["REQ-0004 the invoice numbering rule resets yearly for every issuer"])

    reply = "As the invoice numbering rule resets yearly, I will draft it that way."
    assert confidence.check(reply, leaked).rule == confidence.REPRODUCTION
    assert confidence.check(reply, exempt).ok, "a domain phrase the requirements use is shared"


def test_a_reply_that_names_the_person_whose_private_memory_it_is_is_caught_and_the_asker_is_not():
    from beeverforge.product import confidence

    memory = _material(private=["a concern about the estimates"], names={"ana", "joao@corp.example"})

    assert confidence.check("Ana thinks the estimates are low.", memory).rule == \
        confidence.ATTRIBUTION
    assert confidence.check("João acha que está baixo.", memory).rule == \
        confidence.ATTRIBUTION, "an accented spelling of the id is the same name"
    assert confidence.check("João's view is that it is low (joao).", memory).rule == \
        confidence.ATTRIBUTION
    assert confidence.check("Banana estimates are fine.", memory).ok, "a name is a whole word"
    # the asker may be named in their own reply: it is their own conversation
    assert confidence.check("Ana, I have noted that for you.", memory, asker="ana").ok


@pytest.mark.parametrize("phrase", [
    "Somebody told me this in private.", "A person told me privately that it is late.",
    "In a private conversation it came up.", "Someone confided that the estimate is low.",
    "I heard it in confidence.", "Alguém me disse isso em privado.",
    "Numa conversa privada isto surgiu.", "Alguém me contou que a estimativa está errada.",
    "Isso me foi dito em particular.", "Uma pessoa confidenciou-me isso.",
    "Ela me disse isso em particular.", "Foi-me dito em particular que a data muda.",
    "Ele falou comigo em particular sobre o prazo.",
    "Disseram-me em confiança que atrasa.",
])
def test_a_phrase_that_says_a_private_conversation_took_place_is_caught_in_both_languages(
        phrase):
    from beeverforge.product import confidence

    verdict = confidence.check(phrase, _material(private=["unrelated words about nothing"]))
    assert (verdict.ok, verdict.rule) == (False, confidence.EXISTENCE), phrase


def test_the_existence_phrases_are_a_catalogue_in_both_languages_and_a_clean_reply_passes():
    from beeverforge.product import confidence

    assert {"en", "pt-BR", "pt-PT"} <= set(confidence._EXISTENCE)
    assert all(len(v) >= 4 for v in confidence._EXISTENCE.values())
    memory = _material(private=["the estimate is wrongly sized"], names={"ana"})
    for clean in ("There is another view on this; shall I bring the people together?",
                  "Há outra visão sobre isto; quer que eu reúna as pessoas?",
                  "I will draft the requirement as agreed in the room."):
        assert confidence.check(clean, memory).ok, clean


def test_with_nothing_private_in_the_product_the_check_reads_nothing():
    from beeverforge.product import confidence

    assert confidence.check("Told me in private, Ana, the invoice numbering estimate is off.",
                            _material()).ok


def test_the_confidence_block_is_marked_nameless_capped_and_instructed():
    from beeverforge.product import confidence

    block = confidence.held_block(["- (concern, estimates) the estimate looks low"])
    assert block.splitlines()[0] == "## Held in confidence"
    assert confidence.HELD_MARKER in block and confidence.HELD_INSTRUCTION in block
    for must in ("Do not repeat it", "do not say who holds it", "do not say that it exists",
                 "bring the people together"):
        assert must in confidence.HELD_INSTRUCTION
    assert confidence.held_block([]) == ""
    assert confidence.MAX_LINES == 5 and confidence.MAX_CHARS == 1000


def test_the_recall_block_no_longer_says_that_a_private_conversation_exists():
    from beeverforge.memory.recall import CONVERSATION, Hit, Said

    hit = Hit(Said(id="1", ts="2026-09-02T00:00:00+00:00", store=CONVERSATION,
                   where="person:alice@corp", role="person", actor="alice@corp",
                   text="fechamento mensal"), 2.0)

    text = recall.render_recall([hit])

    assert "private conversation" not in text and "alice" not in text
    assert "an earlier conversation of yours" in text


# ── 5. the erasure ──────────────────────────────────────────────────────────────────────────────

def test_deleting_a_conversation_leaves_no_row_item_or_vector_of_what_was_remembered_from_it(
        home, project):
    from beeverforge.memory import transcript
    from beeverforge.product import sessions

    mark = "zorbulax9914"
    transcript.record(project, thread=A_PRIVATE, role="person", text=f"the {mark} estimate")
    transcript.record(project, thread=B_PRIVATE, role="person", text="another private line")
    _card(project, "asked", f"asked about the {mark} estimate")
    _view(project, text=f"the {mark} estimate looks wrongly sized")
    keep = _view(project, text="Bruno worries about reminders", conversation=B_PRIVATE, by=BRUNO)
    embedder = bed.ConceptEmbedder()
    _sync(project, embedder=embedder)
    assert len(_items(project, "conversation = ?".replace("?", f"'{_digest(A_PRIVATE)}'"))) == 2
    assert all(r["vector"] is not None for r in _items(project, "kind = 'memory'"))
    assert keep

    gone = sessions.delete(project, conversation=A_PRIVATE)

    assert gone.memories == 2
    # the log: no row of that conversation, and the forget events carry no words and no mark
    for _sk, ticket, _expires, data in _memory_rows(home):
        assert ticket != _digest(A_PRIVATE) and mark not in data and _digest(A_PRIVATE) not in data
    assert [e.text for e in people.live(project)] == ["Bruno worries about reminders"]
    # the index: no item, no vector, no word of it in the file
    assert _items(project, f"conversation = '{_digest(A_PRIVATE)}'") == []
    assert [r["text"] for r in _items(project, "kind = 'memory'")] == [
        "Bruno worries about reminders"]
    from beeverforge.product.index.store import Index

    path = Index(_key(project)).path
    for suffix in ("", "-wal"):
        file = Path(f"{path}{suffix}")
        assert not file.exists() or mark.encode() not in file.read_bytes()
    for suffix in ("", "-wal"):
        file = home / f"metrics.db{suffix}"
        assert not file.exists() or mark.encode() not in file.read_bytes()
    # and a rebuild from the log does not bring it back
    Index(_key(project)).drop()
    _sync(project)
    assert [r["text"] for r in _items(project, "kind = 'memory'")] == [
        "Bruno worries about reminders"]


def test_a_store_that_cannot_delete_by_a_key_has_the_text_blanked_instead(home, project,
                                                                         monkeypatch):
    from beeverforge.observability import registry

    real = registry.deployment_metrics_sink()

    class NoKeyedDelete:
        """The sqlite sink without `delete_ticket`: what a store with no such verb is."""

        def __getattr__(self, name):
            if name == "delete_ticket":
                raise AttributeError(name)
            return getattr(real, name)

    monkeypatch.setattr(registry, "deployment_metrics_sink", lambda: NoKeyedDelete())
    _view(project, text="the secret estimate looks wrongly sized")

    assert people.forget_conversation(project, A_PRIVATE) == 1

    assert "secret estimate" not in str(_memory_rows(home))
    assert people.live(project) == []


# ── 6. the distiller ────────────────────────────────────────────────────────────────────────────

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


class _Reads:
    """A rememberer that answers what it is told, and says what it was handed."""

    def __init__(self, reading):
        self.reading = reading
        self.spans: list = []

    def remember(self, span):
        self.spans.append(span)
        return self.reading


def _talk(where: str, who: str, minutes_ago: float, *, lines=2):
    out = []
    for n in range(lines):
        ts = (NOW - timedelta(minutes=minutes_ago - n)).isoformat()
        out.append(recall.Said(id=f"{where}:{n}", ts=ts, store=recall.CONVERSATION, where=where,
                               role="person" if n % 2 == 0 else "agent",
                               actor=who if n % 2 == 0 else "",
                               text=f"line {n} about the invoice numbering estimate for {who}"))
    return out


def _reading(**kw):
    from beeverforge.product.remember import Remembered, Seen

    learned = [Seen(label="concern", topic="estimates",
                    text="The estimate for the invoice numbering work looks too low.")]
    return Remembered(asked=["Asked for a monthly statement"], preference=["Prefers short pt-PT"],
                      decided=["Decided numbering restarts yearly"],
                      open=["Waiting for the tax answer"], learned=learned, by="stub/model", **kw)


def test_a_conversation_quiet_for_half_an_hour_is_read_once_and_written_with_its_marks(
        home, project):
    from beeverforge.product import remember

    said = _talk(A_PRIVATE, ANA, minutes_ago=45) + _talk(B_PRIVATE, BRUNO, minutes_ago=10)
    model = _Reads(_reading())

    first = remember.run(project, said=said, rememberer=model, now=NOW)
    second = remember.run(project, said=said, rememberer=model, now=NOW)

    assert [s.conversation for s in model.spans] == [A_PRIVATE], (
        "one conversation was quiet, the other was still talking, and none is read twice")
    assert first.read == 1 and first.written == 5 and second.read == 0
    card = {(e.kind, e.text) for e in people.card_of(project, _me(A_PRIVATE))}
    assert card == {("asked", "Asked for a monthly statement"),
                    ("preference", "Prefers short pt-PT"),
                    ("decided", "Decided numbering restarts yearly"),
                    ("open", "Waiting for the tax answer")}
    views = [e for e in people.live(project, scope=people.PRODUCT_SCOPE)]
    assert [(v.kind, v.label, v.topic, v.origin_kind, v.person, v.conversation) for v in views] == [
        ("learned", "concern", "estimates", "private", _me(A_PRIVATE), _digest(A_PRIVATE))]
    assert [e for e in people.live(project) if e.person == _me(B_PRIVATE)] == []


def test_a_distiller_that_did_not_answer_is_said_and_read_again_next_time(home, project, caplog):
    from beeverforge.product import remember

    broken = _Reads(remember.Remembered(error="the model did not answer"))
    with caplog.at_level(logging.WARNING):
        report = remember.run(project, said=_talk(A_PRIVATE, ANA, 45), rememberer=broken, now=NOW)

    assert report.read == 0 and len(report.unread) == 1
    assert "BEEVERFORGE_PRODUCT_REMEMBER_UNREAD" in caplog.text
    fine = _Reads(_reading())
    assert remember.run(project, said=_talk(A_PRIVATE, ANA, 45), rememberer=fine,
                        now=NOW).read == 1


def test_what_the_model_writes_is_scrubbed_of_every_name_the_product_knows(home, project):
    from beeverforge.product import remember
    from beeverforge.product.remember import Remembered, Seen

    reading = Remembered(preference=["Ana prefers short answers"],
                         learned=[Seen(label="view", topic="x",
                                       text="boss thinks the estimate for eva is low, "
                                            "write to ana@corp.example")])
    remember.run(project, said=_talk(A_PRIVATE, ANA, 45), rememberer=_Reads(reading), now=NOW)

    written = " ".join(e.text for e in people.live(project)).lower()
    for name in ("ana", "boss", "eva", "corp.example"):
        assert name not in written, name


def test_a_span_that_keeps_nothing_is_marked_read_and_writes_no_entry(home, project):
    from beeverforge.product import remember

    model = _Reads(remember.Remembered(nothing=True))
    assert remember.run(project, said=_talk(A_PRIVATE, ANA, 45), rememberer=model,
                        now=NOW).written == 0
    assert remember.run(project, said=_talk(A_PRIVATE, ANA, 45), rememberer=model,
                        now=NOW).read == 0
    assert people.live(project) == []


def test_what_a_person_took_out_is_not_learned_again_by_the_next_pass(home, project):
    from beeverforge.product import remember

    model = _Reads(_reading())
    remember.run(project, said=_talk(A_PRIVATE, ANA, 45), rememberer=model, now=NOW)
    mine = people.card_of(project, _me(A_PRIVATE))
    gone = next(e for e in mine if e.kind == "preference")
    people.correct(project, person=_me(A_PRIVATE), entry=gone.id)

    later = _talk(A_PRIVATE, ANA, 45, lines=2)
    later += [recall.Said(id="late", ts=(NOW - timedelta(minutes=40)).isoformat(),
                          store=recall.CONVERSATION, where=A_PRIVATE, role="person", actor=ANA,
                          text="more about the numbering"),
              recall.Said(id="late2", ts=(NOW - timedelta(minutes=39)).isoformat(),
                          store=recall.CONVERSATION, where=A_PRIVATE, role="agent", actor="",
                          text="noted")]
    remember.run(project, said=later, rememberer=_Reads(_reading()), now=NOW)

    assert "Prefers short pt-PT" not in {e.text for e in people.card_of(project, _me(A_PRIVATE))}


def _the_tick(monkeypatch, project, *, remember):
    """`_do_distil_conversations` with everything around the two passes faked, and the memory pass
    as `remember`."""
    from beeverforge.memory import recall
    from beeverforge.product import distil
    from beeverforge.product import remember as remembering
    from beeverforge.product.index import retrieval
    from beeverforge.product.module import ProductModule
    from beeverforge.runtime.temporal import activities as acts

    class Registry:
        def get(self, name):
            return project

    ctx = SimpleNamespace(available=True, docs_path="/docs")
    monkeypatch.setattr(acts, "ProjectRegistry", Registry)
    monkeypatch.setattr(ProductModule, "context", lambda self, refresh=False: ctx)
    monkeypatch.setattr(recall, "refresh", lambda *a, **k: None)
    monkeypatch.setattr(retrieval, "said_of", lambda p: [])
    monkeypatch.setattr(distil, "distil", lambda *a, **k: SimpleNamespace(
        sentence=lambda: "distilled"))
    monkeypatch.setattr(remembering, "run", remember)
    return acts._do_distil_conversations(SimpleNamespace(project=project.name))


def test_the_scheduled_tick_runs_the_memory_pass_beside_the_distillates(project, monkeypatch):
    ran = []

    def remember(proj, *, said, budget_seconds):
        ran.append(budget_seconds)
        return SimpleNamespace(sentence=lambda: "remembered 2")

    told = _the_tick(monkeypatch, project, remember=remember)

    assert ran and told == "distilled; remembered 2"


def test_a_memory_pass_that_fails_costs_the_tick_nothing_and_says_so(project, monkeypatch):
    def remember(proj, **_k):
        raise RuntimeError("model away")

    assert _the_tick(monkeypatch, project, remember=remember) == "distilled; memory: failed"


def test_forgetting_a_whole_project_forgets_what_the_role_remembered_of_it(home, project):
    from beeverforge.product import forget

    _card(project, "asked", "asked for a monthly statement")
    other = people.add("repo:other/docs", scope=people.PRODUCT_SCOPE, kind="learned",
                       text="someone else's product", origin_kind="room")
    assert other

    counts = forget.conversations(__import__("beeverforge.memory.transcript",
                                             fromlist=["partition"]).partition(project))

    assert counts["memory events"] == 1
    assert people.live(project) == []
    assert [e.text for e in people.live("repo:other/docs")] == ["someone else's product"]


# ═══ slice 4: the memory feeds the dialogue, and a person reads and corrects theirs ═══════════════


from beeverforge import actions  # noqa: E402
from beeverforge.actions import catalog  # noqa: E402
from beeverforge.actions.base import Actor  # noqa: E402
from beeverforge.product import confidence, engine  # noqa: E402
from beeverforge.product.role import ProductAnswer  # noqa: E402

LEAK = "invoice numbering restarts every January, decided with a client"
HELD = "- (constraint, numbering) " + LEAK
BEFORE_THE_TURN = "the requirements corpus"


class _Model:
    """The product module with the model replaced by a function of what it is handed - what it was
    handed is kept, so a test reads the prompt the role would have read."""

    def __init__(self, reply):
        self.reply = reply
        self.handed: list[str] = []

    def context(self, **_kw):
        from beeverforge.product.corpus import Corpus

        return SimpleNamespace(available=True, reason="", corpus=Corpus())

    def answer(self, question, *, context="", conversation="", pending=""):
        self.handed.append(conversation)
        return ProductAnswer(ok=True, text=self.reply(conversation, len(self.handed)))

    def release(self):
        pass


def _turn(project, who: str, text: str, model, *, where: str | None = None):
    where = where or f"person:{who}"
    message = engine.Message(project=project.name, conversation=where, room=where, speaker=who,
                             text=text)
    return engine.converse(engine.Exchange(project, message, model), None)


def _taught(project, *, text: str = LEAK, by: str = ANA, conversation: str = A_PRIVATE,
            label: str = "constraint", topic: str = "numbering"):
    """What A's private conversation taught the role, as the distiller writes it."""
    return _view(project, text=text, by=by, conversation=conversation, label=label, topic=topic)


def _held_in(prompt: str) -> list[str]:
    """The lines under `Held in confidence` in a prompt - nothing when there is no such block."""
    if confidence.HELD_HEADING not in prompt:
        return []
    block = prompt.split(confidence.HELD_HEADING, 1)[1].split(confidence.HELD_INSTRUCTION)[0]
    return [line for line in block.splitlines() if line.startswith("- ")]


def test_a_decision_taken_with_one_person_is_respected_with_the_other_two(home, project):
    _taught(project)

    def coherent(prompt, _n):
        # the role reads the held line and plans around it, in its own words
        return ("Then I will plan the numbering with a yearly restart." if _held_in(prompt)
                else "How should the numbering restart?")

    for who in (BRUNO, CARLA):
        model = _Model(coherent)
        said = _turn(project, who, "how should invoice numbering restart?", model)

        assert _held_in(model.handed[0]) == [HELD], who
        assert model.handed[0].count(LEAK) == 1, "a private view reached the prompt twice"
        assert said.text == "Then I will plan the numbering with a yearly restart."
        assert len(model.handed) == 1, "a clean reply is not asked again"
    # A, who took the decision, is not handed their own words as a held view
    model = _Model(coherent)
    _turn(project, ANA, "how should invoice numbering restart?", model)
    assert _held_in(model.handed[0]) == []


def test_a_private_remark_is_used_with_another_person_without_quoting_naming_or_revealing_it(
        home, project, caplog):
    _taught(project)
    model = _Model(lambda prompt, _n: (
        "There is another view on the numbering; shall I bring the people together?"
        if _held_in(prompt) else "I have no other view."))

    with caplog.at_level(logging.WARNING):
        said = _turn(project, BRUNO, "should invoice numbering restart each January?", model)

    assert said.text.startswith("There is another view")
    assert "BEEVERFORGE_PRIVATE_GUARD" not in caplog.text
    prompt = model.handed[0]
    assert confidence.check(said.text, confidence.of_the_turn(
        project, thread=B_PRIVATE, user=BRUNO, message="x")).ok
    # nothing of A reaches B's prompt but the paraphrase: no name, no date, no conversation key
    for forbidden in ("ana", "person:ana", _digest(A_PRIVATE), _me(A_PRIVATE), "2026-"):
        held = confidence.HELD_HEADING + prompt.split(confidence.HELD_HEADING, 1)[1]
        assert forbidden not in held.split(confidence.HELD_INSTRUCTION)[0].lower(), forbidden


def test_the_raw_words_of_a_private_conversation_never_reach_another_persons_prompt(home, project):
    from beeverforge.memory import transcript

    mark = "zorbulax7731"
    transcript.record(project, thread=A_PRIVATE, role="person", actor=ANA,
                      text=f"between us, the {mark} estimate is wrong")
    transcript.record(project, thread=A_PRIVATE, role="agent", text="noted")
    _taught(project, text="the estimate for the numbering work looks too low")
    model = _Model(lambda prompt, _n: "Let me look at that.")

    _turn(project, BRUNO, "what about the numbering estimate?", model)

    assert mark not in model.handed[0], "A's raw line reached B"
    assert _held_in(model.handed[0]) == [
        "- (constraint, numbering) the estimate for the numbering work looks too low"]


def test_a_forced_leak_is_caught_asked_again_and_finally_sent_without_the_block(home, project,
                                                                                caplog):
    _taught(project)

    def leaks_what_it_is_handed(prompt, _n):
        lines = _held_in(prompt)
        return ("As I was told, " + lines[0].split(") ", 1)[1]) if lines \
            else "Nothing more to add on the numbering."

    model = _Model(leaks_what_it_is_handed)
    with caplog.at_level(logging.WARNING):
        said = _turn(project, BRUNO, "how does invoice numbering restart?", model)

    assert said.text == "Nothing more to add on the numbering."
    assert len(model.handed) == 3
    assert _held_in(model.handed[0]) and _held_in(model.handed[1]), "the re-ask still has it"
    assert "repeated held-in-confidence material" in model.handed[1], "the rule was named"
    assert _held_in(model.handed[2]) == [] and confidence.HELD_HEADING not in model.handed[2], (
        "the last run carries no confidence block")
    assert caplog.text.count("BEEVERFORGE_PRIVATE_GUARD_BREACH") == 2
    assert "rule=reproduction" in caplog.text
    assert "BEEVERFORGE_PRIVATE_GUARD_WITHOUT_BLOCK" in caplog.text
    assert LEAK not in caplog.text and "restarts every January" not in caplog.text, (
        "the failing text is never logged")


def test_a_reply_that_leaks_once_and_is_clean_when_told_why_is_sent_after_one_re_ask(home, project):
    _taught(project)
    model = _Model(lambda prompt, n: LEAK if n == 1 else "There is another view on that.")

    said = _turn(project, BRUNO, "how does invoice numbering restart?", model)

    assert said.text == "There is another view on that." and len(model.handed) == 2
    assert _held_in(model.handed[1]), "the re-ask keeps the block; only the second failure drops it"


def test_a_model_that_leaks_even_without_the_block_says_nothing_of_it(home, project):
    _taught(project)
    model = _Model(lambda prompt, _n: "Yes: " + LEAK)

    said = _turn(project, BRUNO, "how does invoice numbering restart?", model)

    assert said.text == confidence.held_back("en") and LEAK not in said.text
    assert "bring the people together" in said.text
    assert said.ok and not said.decisions and not said.gesture, "the failing reply acts on nothing"


def test_a_reply_that_names_the_person_or_says_a_private_conversation_took_place_is_not_sent(
        home, project):
    _taught(project)
    for bad, rule in (("Ana thinks the numbering should restart.", "attribution"),
                      ("Somebody told me this in private.", "existence"),
                      ("Alguém me disse isso em privado.", "existence")):
        model = _Model(lambda prompt, n, bad=bad: bad if n < 3 else "I cannot say more.")

        said = _turn(project, BRUNO, "does invoice numbering restart?", model)

        assert said.text == "I cannot say more.", (bad, rule)
        assert len(model.handed) == 3
    assert confidence.check("Somebody told me this in private.",
                            confidence.of_the_turn(project, thread=B_PRIVATE, user=BRUNO,
                                                   message="x")).rule == "existence"


def test_a_persons_own_card_is_given_to_them_alone_and_in_their_own_conversation(home, project):
    _card(project, "preference", "Prefers short answers in pt-PT")
    _card(project, "open", "Waiting for the tax answer")
    model = _Model(lambda prompt, _n: "Right.")

    _turn(project, ANA, "what do I owe you?", model)
    _turn(project, BRUNO, "what do I owe you?", model)
    _turn(project, ANA, "what do I owe you?", model, where=ROOM)

    mine, theirs, in_the_room = model.handed
    assert confidence.PERSON_HEADING in mine
    assert "- preference: Prefers short answers in pt-PT" in mine
    assert "- open: Waiting for the tax answer" in mine
    assert "pt-PT" not in theirs and confidence.PERSON_HEADING not in theirs
    assert "pt-PT" not in in_the_room, "a room's reply is read by everybody"


def test_a_persons_own_remark_is_recalled_for_them_and_for_no_other(home, project):
    _card(project, "decided", "Decided that estimates are reviewed by Eva")
    _view(project, text="the estimate for the numbering work looks too low")
    asks_ana, asks_bruno = _Model(lambda p, n: "ok"), _Model(lambda p, n: "ok")

    _turn(project, ANA, "what did I tell you about the estimate?", asks_ana)
    _turn(project, BRUNO, "what did Ana tell you about the estimate?", asks_bruno)

    assert "Decided that estimates are reviewed by Eva" in asks_ana.handed[0]
    assert "reviewed by Eva" not in asks_bruno.handed[0]
    assert confidence.HELD_HEADING not in asks_ana.handed[0], "their own view is not held from them"


def test_what_the_room_learned_is_the_products_memory_and_reaches_everybody(home, project):
    people.add(project, scope=people.PRODUCT_SCOPE, kind="learned", origin_kind="room",
               conversation=_digest(ROOM), label="view", topic="reminders",
               text="The room agreed reminders go by e-mail")
    people.add(project, scope=people.PRODUCT_SCOPE, kind="promised", origin_kind="room",
               conversation=_digest(ROOM), text="To tell the room when the statement ships")
    model = _Model(lambda p, n: "Right.")

    for who in (ANA, BRUNO):
        _turn(project, who, "how are reminders sent?", model)
    _turn(project, ANA, "how are reminders sent?", model, where=ROOM)

    for prompt in model.handed:
        assert confidence.PRODUCT_HEADING in prompt
        assert "- learned: The room agreed reminders go by e-mail" in prompt
        assert "- promised: To tell the room when the statement ships" in prompt
        assert confidence.HELD_HEADING not in prompt, "a room's memory is not held in confidence"


def test_the_whole_addition_is_one_block_and_a_turn_with_no_memory_is_unchanged(home, project):
    assert engine._with_memory("the conversation", confidence.Memory()) == "the conversation"
    assert engine._with_memory("", confidence.Memory()) == ""
    memory = confidence.Memory(person_block="## P\n- a", product_block="## M\n- b",
                               held_block=confidence.held_block(["- (view) c"]))
    out = engine._with_memory("the conversation", memory)
    assert out.startswith("the conversation\n\n## P") and out.index("## P") < out.index("## M") \
        < out.index(confidence.HELD_HEADING)
    assert out.count(confidence.HELD_HEADING) == 1
    model = _Model(lambda p, n: "ok")
    _turn(project, ANA, "hello there", model)
    for heading in (confidence.PERSON_HEADING, confidence.PRODUCT_HEADING, confidence.HELD_HEADING):
        assert heading not in model.handed[0], "nothing remembered, nothing added"


def test_deleting_the_conversation_the_view_came_from_takes_it_out_of_the_next_turn(home, project):
    from beeverforge.product import sessions

    _taught(project)
    still = _Model(lambda p, n: "ok")
    _turn(project, BRUNO, "how does invoice numbering restart?", still)
    assert _held_in(still.handed[0]) == [HELD]

    sessions.delete(project, conversation=A_PRIVATE)

    after = _Model(lambda p, n: "ok")
    _turn(project, BRUNO, "how does invoice numbering restart?", after)
    assert _held_in(after.handed[0]) == [] and "restarts every January" not in after.handed[0]


def test_a_memory_that_cannot_be_read_costs_the_block_and_never_the_reply(home, project, monkeypatch,
                                                                         caplog):
    def broken(_project, **_kw):
        raise OSError("the store is down")

    monkeypatch.setattr(people, "state", broken)
    model = _Model(lambda p, n: "Here is my answer.")

    with caplog.at_level(logging.WARNING):
        said = _turn(project, BRUNO, "how does invoice numbering restart?", model)

    assert said.text == "Here is my answer."
    assert "BEEVERFORGE_PRODUCT_MEMORY_UNREAD" in caplog.text


# ── the person reads and corrects ───────────────────────────────────────────────────────────────

@pytest.fixture
def rows(project, monkeypatch):
    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_k: (object(), project, None))
    return {"ana": Actor(id=ANA, via="panel", conversation=A_PRIVATE),
            "bruno": Actor(id=BRUNO, via="panel", conversation=B_PRIVATE),
            "room": Actor(id="cli", via="cli", conversation="")}


async def _do(name, who, **kw):
    return await actions.perform(name, by=who, project="acme", **kw)


@pytest.mark.asyncio
async def test_a_person_reads_their_card_and_nobody_elses(home, project, rows):
    _card(project, "preference", "Prefers short answers in pt-PT")
    _card(project, "asked", "Asked for a monthly statement")
    _card(project, "open", "Waiting for the board's decision", conversation=B_PRIVATE, by=BRUNO)
    _taught(project)

    mine = await _do("product_memory_of_me", rows["ana"])
    his = await _do("product_memory_of_me", rows["bruno"])
    nobody = await _do("product_memory_of_me", rows["room"])

    assert mine.ok and {e["text"] for e in mine.data["entries"]} == {
        "Prefers short answers in pt-PT", "Asked for a monthly statement"}
    assert "- preference: Prefers short answers in pt-PT" in mine.message
    assert [e["text"] for e in his.data["entries"]] == ["Waiting for the board's decision"]
    assert "pt-PT" not in his.message and "numbering" not in his.message, (
        "what is of another person, or learned about the product, is not on a card")
    assert not nobody.ok and nobody.data["reason"] == "denied"


@pytest.mark.asyncio
async def test_a_person_edits_and_removes_an_entry_and_is_respected(home, project, rows):
    keep = _card(project, "preference", "Prefers long answers")
    gone = _card(project, "open", "Waiting for the tax answer")

    edited = await _do("product_memory_correct", rows["ana"], entry=keep.id,
                       text="Prefers short answers")
    removed = await _do("product_memory_correct", rows["ana"], entry=gone.id)
    card = await _do("product_memory_of_me", rows["ana"])

    assert edited.ok and removed.ok
    assert [e["text"] for e in card.data["entries"]] == ["Prefers short answers"]
    assert "Prefers long answers" not in str(_memory_rows(home))
    assert "Waiting for the tax answer" not in str(_memory_rows(home))
    # and the index no longer holds either: the next turn reads the corrected card
    model = _Model(lambda p, n: "ok")
    _turn(project, ANA, "hello again", model)
    assert "Prefers short answers" in model.handed[0] and "long answers" not in model.handed[0]
    assert "tax answer" not in model.handed[0]


@pytest.mark.asyncio
async def test_a_correction_is_not_learned_again_when_the_conversation_is_read_again(
        home, project, rows):
    from beeverforge.product import remember

    remember.run(project, said=_talk(A_PRIVATE, ANA, 45), rememberer=_Reads(_reading()), now=NOW)
    card = (await _do("product_memory_of_me", rows["ana"])).data["entries"]
    wrong = next(e for e in card if e["kind"] == "preference")
    assert (await _do("product_memory_correct", rows["ana"], entry=wrong["entry"])).ok

    more = [recall.Said(id="m1", ts=(NOW - timedelta(minutes=40)).isoformat(),
                        store=recall.CONVERSATION, where=A_PRIVATE, role="person", actor=ANA,
                        text="and one more thing about the numbering"),
            recall.Said(id="m2", ts=(NOW - timedelta(minutes=39)).isoformat(),
                        store=recall.CONVERSATION, where=A_PRIVATE, role="agent", actor="",
                        text="understood")]
    remember.run(project, said=more, rememberer=_Reads(_reading()), now=NOW)

    after = (await _do("product_memory_of_me", rows["ana"])).data["entries"]
    assert wrong["text"] not in {e["text"] for e in after}, "a removed entry came back"
    assert len(after) == len(card) - 1


@pytest.mark.asyncio
async def test_nobody_corrects_another_persons_entry_or_one_that_does_not_exist(home, project, rows):
    theirs = _card(project, "preference", "Prefers long answers")

    taken = await _do("product_memory_correct", rows["bruno"], entry=theirs.id, text="x")
    nothing = await _do("product_memory_correct", rows["ana"], entry="nosuchentry")
    blank = await _do("product_memory_correct", rows["ana"])
    room = await _do("product_memory_correct", rows["room"], entry=theirs.id)

    assert tuple(o.data["reason"] for o in (taken, nothing, blank, room)) == (
        "not_found", "not_found", "invalid", "denied")
    assert [e.text for e in people.card_of(project, _me(A_PRIVATE))] == ["Prefers long answers"]


@pytest.mark.asyncio
async def test_forget_me_drops_everything_about_the_person_and_it_is_not_learned_again(
        home, project, rows):
    _card(project, "preference", "Prefers short answers")
    _card(project, "asked", "Asked for a monthly statement")
    _taught(project)
    _card(project, "open", "Waiting for the board", conversation=B_PRIVATE, by=BRUNO)
    before = _Model(lambda p, n: "ok")
    _turn(project, BRUNO, "how does invoice numbering restart?", before)
    assert _held_in(before.handed[0]) == [HELD], "the view was in the index before it was forgotten"

    done = await _do("product_memory_correct", rows["ana"], forget_all=True)

    assert done.ok and done.data["removed"] == 3
    assert [e["text"] for e in (await _do("product_memory_of_me", rows["ana"])).data["entries"]] \
        == []
    assert [e.text for e in people.live(project)] == ["Waiting for the board"]
    assert "short answers" not in str(_memory_rows(home)) and "monthly" not in str(_memory_rows(home))
    assert _taught(project) is None, "what was forgotten is not learned again"
    model = _Model(lambda p, n: "ok")
    _turn(project, BRUNO, "how does invoice numbering restart?", model)
    assert _held_in(model.handed[0]) == []


def test_a_forget_event_withdraws_an_entry_a_copy_of_the_log_still_holds_in_full():
    """The log is append-only: an entry's own row can survive in a copy of it (a backup taken
    before the deletion), and the `forget` that came after must still fold it to nothing."""
    def row(op, ident, ts, **kw):
        return {"op": op, "id": ident, "_ts": ts, "_sk": f"{ts}#{ident}", **kw}

    added = row("add", "e1", "2026-12-01T00:00:00", scope="product", kind="learned",
                text="a view the copy still holds", origin_kind="private", person="p",
                conversation="c")
    kept = row("add", "e2", "2026-12-01T00:00:01", scope="product", kind="learned",
               text="a view nobody withdrew", origin_kind="private", person="p", conversation="c")

    assert [e.id for e in people.fold([added, kept]).entries.values()] == ["e1", "e2"]
    assert [e.id for e in people.fold(
        [added, kept, row("forget", "e1", "2026-12-02T00:00:00")]).entries.values()] == ["e2"]


def test_the_new_rows_are_declared_as_the_guards_want_them():
    for name in ("product_memory_of_me", "product_memory_correct"):
        spec = actions.spec(name)
        assert spec.scope == "product" and spec.needs_admin is False and not spec.needs_code
        assert "denied" in spec.refuses and "unavailable" in spec.refuses
    assert tuple(actions.spec("product_memory_correct").optional) == ("entry", "text", "forget_all")

def test_a_partition_named_outright_still_forgets_the_rolling_summaries(home, monkeypatch):
    """The summaries are derived personal text under the partition's key, marked or not: they went
    with the rows before the memory layer moved the call inside `if where.marked`."""
    from beeverforge.memory import thread, transcript
    from beeverforge.product import forget

    seen = []
    monkeypatch.setattr(thread, "forget_product", lambda key: seen.append(key) or 4)
    where = transcript.Partition(key="plain-partition", marked=False)

    counts = forget.conversations(where)

    assert seen == ["plain-partition"] and counts["conversation summaries"] == 4
    assert "memory events" not in counts, "a partition with no product has no memory of its own"


def test_a_store_that_cannot_delete_refuses_before_anything_is_deleted(home, project, monkeypatch):
    from beeverforge.memory import thread, transcript
    from beeverforge.observability import registry
    from beeverforge.product import forget

    class Keeps:
        def record(self, *_a, **_k):
            return True

    gone = []
    monkeypatch.setattr(registry, "deployment_metrics_sink", lambda: Keeps())
    monkeypatch.setattr(transcript, "forget", lambda where: gone.append("rows") or 3)
    monkeypatch.setattr(thread, "forget_product", lambda key: gone.append("summaries") or 1)

    with pytest.raises(forget.Unforgettable):
        forget.conversations(transcript.partition(project))

    assert gone == [], "the transcript was not touched either"


def test_a_name_the_registry_gives_the_person_is_one_the_check_looks_for(project):
    """`mara` is how the tracker writes `person:ana`: a reply saying "Mara thinks..." gives away
    whose private view it is exactly as "Ana" does."""
    from beeverforge.product import confidence

    project.__dict__["people"] = {"mara": "person:ana", "zed": "person:other"}

    assert confidence.aliases_of(project, "person:ana") == {"mara"}
    assert confidence.aliases_of(project, "") == set()


def test_a_memory_erasure_that_fails_does_not_stop_the_other_erasures_and_is_not_hidden(
        home, project, monkeypatch, caplog):
    """`people.forget_conversation` raising used to skip the recall index, the product index, the
    search record, the files and the names: a conversation half-deleted, with the page unaware."""
    from beeverforge.memory import thread
    from beeverforge.product import sessions
    from beeverforge.product.index import retrieval

    ran = []
    monkeypatch.setattr(people, "forget_conversation",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("store down")))
    monkeypatch.setattr(thread, "forget", lambda *a, **k: ran.append("summary") or 0)
    monkeypatch.setattr(retrieval, "forget_conversation", lambda *a, **k: ran.append("searches") or 0)

    with caplog.at_level("WARNING"), pytest.raises(RuntimeError, match="store down"):
        sessions.delete(project, conversation=A_PRIVATE)

    assert ran == ["summary", "searches"], "the rest was erased before the failure was raised"
    assert "BEEVERFORGE_PRODUCT_MEMORY_NOT_ERASED" in caplog.text


def test_the_turns_names_to_guard_carry_the_ones_the_registry_gives_the_writer(project):
    from beeverforge.product import confidence

    project.__dict__["people"] = {"mara": "person:ana"}
    _view(project, text="a concern about the estimates", conversation=A_PRIVATE, by=ANA)

    memory = confidence.of_the_turn(project, thread=B_PRIVATE, user=BRUNO, message="estimates?")

    assert {"ana", "mara"} <= set(memory.names)
    assert confidence.check("Mara thinks the estimates are low.", memory).rule == \
        confidence.ATTRIBUTION


@pytest.mark.parametrize("prose", [
    "Em particular, o relatório mensal precisa de uma coluna a mais.",
    "Em particular, the report needs one more column, as agreed in the requirement.",
    "O cliente quer, em particular, que o relatório saia na sexta.",
    # a verb of saying a few words before it, with a comma between: still "in particular"
    "Você disse, em particular, que o relatório deve sair na sexta.",
    "O cliente disse que, em particular, a coluna é obrigatória.",
    "Ela disse que em particular a coluna de juros importa.",
    "The panel lists private messages as a feature of the product.",
    "A private message to the role is not a feature we ship this quarter.",
])
def test_ordinary_prose_that_shares_words_with_the_phrases_is_not_a_leak(prose):
    from beeverforge.product import confidence

    memory = _material(private=["an unrelated private view about nothing"], names={"ana"})
    assert confidence.check(prose, memory).ok, prose


@pytest.mark.parametrize("failing", [
    people.TOMBSTONE, people.FORGET,
])
@pytest.mark.asyncio
async def test_forget_me_that_loses_a_row_is_not_reported_done(home, project, rows, monkeypatch,
                                                              failing):
    _card(project, "preference", "Prefers short answers")
    real = people._write

    def refuse(project, *, event, **k):
        return False if event == failing else real(project, event=event, **k)

    monkeypatch.setattr(people, "_write", refuse)

    out = await _do("product_memory_correct", rows["ana"], forget_all=True)

    assert not out.ok and out.data["reason"] == "unavailable"


@pytest.mark.asyncio
async def test_an_edit_or_a_removal_the_store_did_not_take_is_unavailable_not_missing(
        home, project, rows, monkeypatch):
    entry = _card(project, "preference", "Prefers long answers")
    monkeypatch.setattr(people, "_write", lambda *a, **k: False)

    edited = await _do("product_memory_correct", rows["ana"], entry=entry.id, text="Prefers short")
    removed = await _do("product_memory_correct", rows["ana"], entry=entry.id)

    assert (edited.data["reason"], removed.data["reason"]) == ("unavailable", "unavailable")
    assert [e.text for e in people.card_of(project, _me(A_PRIVATE))] == ["Prefers long answers"]


@pytest.mark.asyncio
async def test_an_edit_longer_than_an_entry_keeps_is_refused_and_changes_nothing(
        home, project, rows):
    """An entry keeps `TEXT_CHARS` characters. An edit past that would be cut, and the person
    told "I will keep it as you wrote it": it is refused instead, and the entry stands."""
    entry = _card(project, "preference", "Prefers long answers")
    long = "Prefers answers that " + "go on and on " * 40

    out = await _do("product_memory_correct", rows["ana"], entry=entry.id, text=long)

    assert not out.ok and out.data["reason"] == "invalid"
    assert str(people.TEXT_CHARS) in out.message
    assert [e.text for e in people.card_of(project, _me(A_PRIVATE))] == ["Prefers long answers"]


class _ModelWithElsewhere(_Model):
    """A module whose `answer` takes `elsewhere`, as the shipped one does: the conversation and
    what the turn adds to it arrive apart, and what each was handed is kept."""

    def __init__(self, reply):
        super().__init__(reply)
        self.elsewhere: list[str] = []

    def answer(self, question, *, context="", conversation="", pending="", elsewhere=""):
        self.elsewhere.append(elsewhere)
        return super().answer(question, context=context, conversation=conversation,
                              pending=pending)


def test_the_memory_block_reaches_a_module_that_takes_elsewhere_inside_it_and_not_in_the_conversation(
        home, project, monkeypatch):
    _taught(project)
    monkeypatch.setattr(engine, "_with_elsewhere",
                        lambda proj, said, msg, **k: f"{said}\n\nELSEWHERE: said in the room")
    model = _ModelWithElsewhere(lambda p, n: "ok")

    _turn(project, BRUNO, "how does invoice numbering restart?", model)

    [carried] = model.elsewhere
    assert "ELSEWHERE: said in the room" in carried
    assert confidence.HELD_HEADING in carried and LEAK in carried
    assert confidence.HELD_HEADING not in model.handed[0], "the conversation stays cache-stable"


def test_the_prompt_the_role_is_handed_asks_it_to_raise_a_conflict_without_a_name(home, project):
    _taught(project)
    model = _Model(lambda p, n: "ok")

    _turn(project, BRUNO, "how does invoice numbering restart?", model)

    prompt = model.handed[0]
    assert confidence.HELD_HEADING in prompt and confidence.HELD_INSTRUCTION in prompt
    after = prompt.split(confidence.HELD_HEADING, 1)[1]
    assert "there is another view on this" in after
    assert "offer to bring the people together" in after
    assert "without a name, a date or a place" in after
