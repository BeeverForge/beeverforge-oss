"""The product's documents have an area of their own (#1034).

  1. the list: every document, the unreadable ones too with why — name, file, type, size or pages,
     who added it and when, its audience, its source (uploaded, from a conversation with its
     thread, written by the PO), how many requirements and cards use it;
  2. the read: the text as blocks a page can render, who uses the document, and the passages a
     card quotes, marked on the blocks that hold them;
  3. the writes: upload (any person; through the attachment and record path), who may read it
     (an admin's; the document moves, its id does not), delete (an admin's, which says first what
     uses the document and repeats it in the confirmation).

WHAT IS NOT RECORDED is said, not guessed: a document filed before provenance was kept has no
"added by", and "uses" is read from the texts (a requirement or card that names the document, a
card that quotes a passage of it), not from a link anybody made.
"""

from __future__ import annotations

import asyncio
import subprocess
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts.document import DocumentRecord
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import documents_view as view
from beeverforge.product.documents import provenance
from beeverforge.product.documents.store import Store
from tests import the_git_bed

KEY = "repo:acme/docs"
ANA, CARLA, BOSS = "person:ana", "person:carla", "boss"
SENTENCE = "Table B8 sets the schedule of every payment made by the platform."
TEXT = f"""# Decision package

{SENTENCE}

| Case | Pays |
|---|---|
| B8.1 | day 1 |
| B8.2 | day 30 |

- first item
- second item

```
raw = 1
```
"""
PATHS = {"from-chat": "from-chat/2026-12-09-b8.md", "plan": "notes/plan.pdf",
         "po": "conversations/room/0123456789abcdef/2026-12-01.md"}


def _digest(n: int) -> str:
    return f"{n:064x}"


def _project():
    return Project(name="acme", repo_path="/t", language="en",
                   tracker=ProviderRef(kind="github", repo="a/b"),
                   forge=ProviderRef(kind="github", repo="a/b"),
                   product=ProductConfig(docs_repo="acme/docs", admins=[BOSS]))


@pytest.fixture
def store(tmp_path):
    s = Store(KEY, root=tmp_path / "documents")
    lines = {}
    for n, (name, path) in enumerate(PATHS.items(), start=1):
        readable = name != "plan"
        record = DocumentRecord(
            product=KEY, path=path, digest=_digest(n), size=2048 * n, type="markdown" if
            readable else "pdf", audience="internal", readable=readable,
            reason="" if readable else "it is a scan: there is no text layer to read",
            text=TEXT if readable else "", title="Decision package" if readable else "",
            pages=None if readable else 4, ingested_at="2026-12-09T09:00:00+00:00")
        s.put(record)
        lines[path] = {"digest": record.digest, "size": record.size, "type": record.type,
                       "audience": record.audience, "readable": readable, "reason": record.reason,
                       "title": record.title}
    s.update_index(lines, checked_at="2026-12-09T09:00:00+00:00")
    return s


@pytest.fixture
def uses():
    return view.Uses(
        requirements=[(7, "Late fees", f"Pays as in {PATHS['from-chat']}."),
                      (8, "Refunds", "Nothing about it.")],
        cards=[("41", "Pay the scenarios", f"Executes **REQ-0007**\n\n> {SENTENCE}"),
               ("42", "Other work", "Names Decision package in passing."),
               ("43", "Unrelated", "Nothing here.")])


@pytest.fixture
def provenance_file(tmp_path, monkeypatch):
    monkeypatch.setattr(provenance, "_where", lambda key: tmp_path / "provenance.json")
    provenance.record(KEY, PATHS["from-chat"], by=ANA, source="conversation", thread="room:abc12345",
                      name="b8.md", at="2026-12-09T10:00:00+00:00")
    return tmp_path / "provenance.json"


# ── 1. the list ────────────────────────────────────────────────────────────────────────────────

def test_every_document_is_listed_with_what_the_area_draws(store, uses, provenance_file):
    out = view.product_documents(_project(), store=store, uses=uses,
                                 provenance=provenance.read(KEY))
    assert out["total"] == 3
    one = next(d for d in out["documents"] if d["path"] == PATHS["from-chat"])
    assert set(one) >= {"id", "path", "file", "name", "type", "size", "pages", "added_by",
                        "added_at", "audience", "source", "readable", "reason", "requirements",
                        "cards"}
    assert one["file"] == "2026-12-09-b8.md" and one["name"] == "Decision package"
    assert one["type"] == "markdown" and one["size"] == 2048 and one["audience"] == "internal"
    assert one["added_by"] == ANA and one["added_at"] == "2026-12-09T10:00:00+00:00"
    assert one["source"] == {"kind": "conversation", "thread": "room:abc12345",
                             "conversation": True}


def test_a_document_that_could_not_be_read_is_listed_and_says_why(store, uses):
    out = view.product_documents(_project(), store=store, uses=uses, provenance={})
    plan = next(d for d in out["documents"] if d["path"] == PATHS["plan"])
    assert plan["readable"] is False and "no text layer" in plan["reason"]
    assert plan["pages"] == 4 and plan["source"]["kind"] == "uploaded"
    assert plan["added_by"] == "", "nothing is guessed about who added a document"


def test_the_pos_own_documents_say_so(store, uses):
    out = view.product_documents(_project(), store=store, uses=uses, provenance={})
    written = next(d for d in out["documents"] if d["path"] == PATHS["po"])
    assert written["source"]["kind"] == "po"


def test_how_many_requirements_and_cards_use_each_document(store, uses):
    out = view.product_documents(_project(), store=store, uses=uses, provenance={})
    one = next(d for d in out["documents"] if d["path"] == PATHS["from-chat"])
    assert one["requirements"] == 1, "REQ-7 names the file"
    assert one["cards"] == 2, "#41 quotes it and #42 names it by its title; #43 is unrelated"
    assert next(d for d in out["documents"] if d["path"] == PATHS["plan"])["cards"] == 0


def test_an_index_that_cannot_be_read_raises_and_is_never_no_documents(tmp_path):
    (tmp_path / "documents").mkdir()
    (tmp_path / "documents" / "index.json").write_text("not json")
    with pytest.raises(ValueError):
        view.product_documents(_project(), store=Store(KEY, root=tmp_path / "documents"),
                               uses=view.Uses(), provenance={})


def test_a_private_conversations_key_is_never_written_as_provenance(tmp_path, monkeypatch):
    monkeypatch.setattr(provenance, "_where", lambda key: tmp_path / "p.json")
    provenance.record(KEY, "from-chat/x.md", by=ANA, source="conversation",
                      thread="person:ana~k3f9a2")
    line = provenance.read(KEY)["from-chat/x.md"]
    assert line["thread"] == "" and line["from_conversation"] is True


def test_provenance_is_bounded_and_follows_a_move_and_a_delete(tmp_path, monkeypatch):
    monkeypatch.setattr(provenance, "_where", lambda key: tmp_path / "p.json")
    monkeypatch.setattr(provenance, "MAX_LINES", 3)
    for n in range(5):
        provenance.record(KEY, f"from-chat/{n}.md", by=ANA, source="uploaded")
    assert sorted(provenance.read(KEY)) == ["from-chat/2.md", "from-chat/3.md", "from-chat/4.md"]
    provenance.move(KEY, "from-chat/4.md", "shared/from-chat/4.md")
    provenance.forget(KEY, "from-chat/3.md")
    assert sorted(provenance.read(KEY)) == ["from-chat/2.md", "shared/from-chat/4.md"]


# ── 2. the read ────────────────────────────────────────────────────────────────────────────────

def test_a_document_is_read_as_blocks_a_page_can_render(store, uses):
    doc = view.product_document(_project(), view.doc_id(PATHS["from-chat"]), store=store,
                                uses=uses, provenance={})
    kinds = [b["type"] for b in doc["blocks"]]
    assert kinds == ["heading", "paragraph", "table", "list", "code"]
    assert doc["blocks"][0] == {"type": "heading", "level": 1, "text": "Decision package"}
    table = doc["blocks"][2]
    assert table["header"] == ["Case", "Pays"] and table["rows"][1] == ["B8.2", "day 30"]
    assert doc["blocks"][3] == {"type": "list", "ordered": False,
                                "items": ["first item", "second item"]}


def test_the_read_says_who_uses_the_document_and_marks_what_a_card_quotes(store, uses):
    doc = view.product_document(_project(), view.doc_id(PATHS["from-chat"]), store=store,
                                uses=uses, provenance={})
    assert doc["used_by"]["requirements"] == [{"number": 7, "title": "Late fees"}]
    cards = {c["ref"]: c for c in doc["used_by"]["cards"]}
    assert set(cards) == {"41", "42"} and cards["41"]["passages"] == [SENTENCE]
    assert cards["42"]["passages"] == [], "named, and quoting nothing"
    quoted = [b for b in doc["blocks"] if b.get("quoted_by")]
    assert [b["text"] for b in quoted] == [SENTENCE] and quoted[0]["quoted_by"] == ["41"]


def test_a_document_nobody_holds_is_none(store, uses):
    assert view.product_document(_project(), "0" * 16, store=store, uses=uses,
                                 provenance={}) is None


def test_an_unreadable_document_is_read_as_no_blocks_with_its_reason(store, uses):
    doc = view.product_document(_project(), view.doc_id(PATHS["plan"]), store=store, uses=uses,
                                provenance={})
    assert doc["blocks"] == [] and doc["readable"] is False and "no text layer" in doc["reason"]


def test_what_could_not_be_read_for_the_uses_is_said(store):
    out = view.product_documents(_project(), store=store, provenance={},
                                 uses=view.Uses(gaps=["which cards use each document could not "
                                                      "be read"]))
    assert out["gaps"] == ["which cards use each document could not be read"]


def test_the_id_does_not_change_when_the_audience_does():
    assert view.doc_id("shared/from-chat/a.md") == view.doc_id("from-chat/a.md")
    assert view.audience_path("from-chat/a.md", "client") == "shared/from-chat/a.md"
    assert view.audience_path("shared/from-chat/a.md", "internal") == "from-chat/a.md"
    assert view.doc_id("from-chat/a.md") != view.doc_id("from-chat/b.md")


def test_blocks_are_bounded_and_say_where_they_were_cut(monkeypatch):
    monkeypatch.setattr(view, "MAX_BLOCKS", 5)
    blocks = view.blocks_of("\n\n".join(f"paragraph {n}" for n in range(20)))
    assert len(blocks) == 6 and blocks[-1].get("cut") is True


def test_a_short_quotation_is_not_a_passage():
    assert view.passages_quoted("> day 1", TEXT) == []
    assert view.passages_quoted(f"“{SENTENCE}”", TEXT) == [SENTENCE]


# ── 3. the writes ──────────────────────────────────────────────────────────────────────────────

git_bed = the_git_bed.git_bed


@pytest.fixture
def context_repo(tmp_path, git_bed):
    seed = tmp_path / "seed"
    (seed / "from-chat").mkdir(parents=True)
    (seed / "from-chat" / "2026-12-09-b8.md").write_text(TEXT)
    return str(the_git_bed.a_bare_origin(git_bed, seed, tmp_path / "served"))


def _tree(origin: str, tmp_path) -> set[str]:
    check = tmp_path / "check"
    subprocess.run(["rm", "-rf", str(check)], check=True)
    subprocess.run(["git", "clone", "-q", origin, str(check)], check=True)
    return {str(p.relative_to(check)) for p in check.rglob("*") if p.is_file()
            and ".git" not in p.parts}


def test_changing_who_may_read_a_document_moves_it_and_keeps_its_history(context_repo, tmp_path):
    from beeverforge.product.authoring import move_document

    moved = move_document(docs_repo="acme/docs", clone_url=context_repo,
                          path="from-chat/2026-12-09-b8.md",
                          new_path="shared/from-chat/2026-12-09-b8.md", message="audience: client")
    assert moved.ok and moved.ref == "shared/from-chat/2026-12-09-b8.md"
    assert "shared/from-chat/2026-12-09-b8.md" in _tree(context_repo, tmp_path)
    assert "from-chat/2026-12-09-b8.md" not in _tree(context_repo, tmp_path)


def test_a_document_that_is_not_there_is_not_moved_or_removed(context_repo):
    from beeverforge.product.authoring import move_document, remove_document

    assert not move_document(docs_repo="acme/docs", clone_url=context_repo, path="nope.md",
                             new_path="shared/nope.md", message="x").ok
    assert not remove_document(docs_repo="acme/docs", clone_url=context_repo, path="nope.md",
                               message="x").ok


def test_a_removed_document_is_gone_from_the_repository(context_repo, tmp_path):
    from beeverforge.product.authoring import remove_document

    gone = remove_document(docs_repo="acme/docs", clone_url=context_repo,
                           path="from-chat/2026-12-09-b8.md", message="delete")
    assert gone.ok and _tree(context_repo, tmp_path) == set()


def test_only_a_product_admin_changes_who_reads_a_document_or_deletes_it():
    from beeverforge.product.module import ProductModule

    module = ProductModule(_project(), via="api")
    audience = module.set_document_audience("from-chat/x.md", "client", actor="carla")
    delete = module.remove_document("from-chat/x.md", actor="carla")
    assert not audience.ok and audience.refusal == "not_yours"
    assert not delete.ok and delete.refusal == "not_yours"


def test_an_audience_nobody_knows_is_refused_before_anything_is_written():
    from beeverforge.product.module import ProductModule

    out = ProductModule(_project(), via="api").set_document_audience(
        "from-chat/x.md", "everybody", actor=BOSS)
    assert not out.ok and out.refusal == "not_valid"
    assert "client or internal" in out.detail, "it says which audiences there are"


# ── the rows ───────────────────────────────────────────────────────────────────────────────────

class _Docs:
    """The module the rows write through, recording what it was asked."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.project = _project()

    def context(self, refresh=False):
        return SimpleNamespace(docs_path="", docs_commit="", domain=SimpleNamespace(
            live=lambda: []))

    def file_document(self, *, name, data, brought_by, conversation):
        self.calls.append(("file", name, brought_by))
        return SimpleNamespace(ok=True, ref=f"from-chat/2026-12-09-{name}", detail="")

    def set_document_audience(self, path, audience, *, actor, uploader=False):
        self.calls.append(("audience", path, audience, actor, uploader))
        return SimpleNamespace(ok=True, existed=False, ref=view.audience_path(path, audience),
                               detail="", refusal="")

    def remove_document(self, path, *, actor):
        self.calls.append(("remove", path, actor))
        return SimpleNamespace(ok=True, existed=False, ref=path, detail="", refusal="")


@pytest.fixture
def rows(monkeypatch, tmp_path, store, uses, provenance_file):
    module = _Docs()
    project = _project()
    monkeypatch.setattr(catalog, "_product_module", lambda name, **kw: (module, project, None))
    monkeypatch.setattr(view, "_store", lambda p: store)
    monkeypatch.setattr(view, "gather_uses", lambda p: uses)
    # THE ROWS ALSO READ THE DESIGN RECORDS (T4): this bed's product keeps none in its code, and
    # its records folder is the platform's default
    from beeverforge.product import design_records

    monkeypatch.setattr(design_records, "listed", lambda p, **_k: ([], []))
    monkeypatch.setattr(view, "_records_dir", lambda p: "design-records")
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)
    return module


async def _as(who, row, **params):
    by = Actor(id=who, via="panel", conversation=who, scopes=frozenset({"product"}))
    return await actions.perform(row, by=by, project="acme", **params)


async def test_the_list_and_the_read_are_rows_anybody_in_the_product_area_may_use(rows):
    listed = await _as(CARLA, "product_documents")
    assert listed.ok and listed.data["total"] == 3
    ident = next(d["id"] for d in listed.data["documents"] if d["path"] == PATHS["from-chat"])
    one = await _as(CARLA, "product_document", id=ident)
    assert one.ok and one.data["blocks"][0]["type"] == "heading"
    missing = await _as(CARLA, "product_document", id="0" * 16)
    assert not missing.ok and missing.code == actions.NOT_FOUND


async def test_anybody_adds_a_document_from_a_conversation_and_it_is_recorded_who_did(rows):
    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    key = product_key(_project())
    kept = files.store(key, conversation=CARLA, name="plan.pdf", data=b"%PDF-1.4 x")
    out = await _as(CARLA, "product_document_upload", attachment=kept.id)
    assert out.ok and out.data["path"] == "from-chat/2026-12-09-plan.pdf"
    assert rows.calls[0] == ("file", "plan.pdf", CARLA)
    line = provenance.read(KEY)["from-chat/2026-12-09-plan.pdf"]
    assert line["by"] == CARLA and line["source"] == "uploaded"


async def test_the_audience_chosen_on_upload_is_applied_after_filing(rows):
    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    kept = files.store(product_key(_project()), conversation=CARLA, name="plan.pdf",
                       data=b"%PDF-1.4 y")
    out = await _as(CARLA, "product_document_upload", attachment=kept.id, audience="client")
    assert out.ok and ("audience", "from-chat/2026-12-09-plan.pdf", "client", CARLA, True) \
        in rows.calls
    assert out.data["path"] == "shared/from-chat/2026-12-09-plan.pdf"


async def test_a_file_that_is_not_in_the_persons_conversation_is_not_found(rows):
    out = await _as(CARLA, "product_document_upload", attachment="a" * 64)
    assert not out.ok and out.code == actions.NOT_FOUND


async def test_the_audience_row_answers_with_the_new_path_and_the_same_id(rows):
    ident = view.doc_id(PATHS["from-chat"])
    out = await _as(BOSS, "product_document_audience", id=ident, audience="client")
    assert out.ok and out.data["id"] == ident and out.data["audience"] == "client"
    assert out.data["path"] == "shared/" + PATHS["from-chat"]
    assert rows.calls[-1] == ("audience", PATHS["from-chat"], "client", BOSS, False)


async def test_a_delete_says_first_what_uses_the_document_and_deletes_only_on_yes(rows):
    ident = view.doc_id(PATHS["from-chat"])
    first = await _as(BOSS, "product_document_delete", id=ident)
    assert not first.ok and first.code == actions.INVALID and first.data["confirm"] is True
    assert not rows.calls
    assert first.data["used_by"]["requirements"] == [{"number": 7, "title": "Late fees"}]
    assert "1 requirement and 2 cards" in first.message and "#41" in first.message
    again = await _as(BOSS, "product_document_delete", id=ident, yes=True)
    assert again.ok and again.data["deleted"] is True
    assert rows.calls == [("remove", PATHS["from-chat"], BOSS)]
    assert "1 requirement and 2 cards" in again.message, "the confirmation repeats it"


async def test_a_document_nobody_uses_is_deleted_with_nothing_to_say_first(rows):
    out = await _as(BOSS, "product_document_delete", id=view.doc_id(PATHS["plan"]), yes=True)
    assert out.ok and "nothing uses plan.pdf" in out.message.lower()


async def test_only_an_admin_deletes_a_document_and_a_stranger_is_told_nothing_about_it(rows):
    out = await _as(CARLA, "product_document_delete", id=view.doc_id(PATHS["from-chat"]),
                    yes=True)
    assert not out.ok and out.code == actions.DENIED and not rows.calls


def test_a_quotation_the_document_does_not_hold_is_not_a_passage():
    said = "Table B9 sets the schedule of every payment made by nobody at all."
    assert view.passages_quoted(f"> {said}", TEXT) == []


# ── review of #1061: who may change it, and what the answer says ────────────────────────────────

def _module():
    from beeverforge.product.module import ProductModule

    return ProductModule(_project(), via="api")


@pytest.fixture
def documents_dir(monkeypatch, tmp_path):
    """The module's own `Store(key)` reads the directory the fixture `store` wrote."""
    monkeypatch.setattr("beeverforge.product.documents.store.documents_dir",
                        lambda key: tmp_path / "documents")
    return tmp_path / "documents"


async def test_a_person_cannot_widen_a_document_somebody_already_filed(rows):
    """F1: `uploader=True` skips the admin's gate, and it was passed for an attachment that was
    already filed (by an admin, from the same room), so anybody in the room could move an internal
    document to `shared/`. Only the person who FILED it just now chose who reads it."""
    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    kept = files.store(product_key(_project()), conversation=CARLA, name="plan.pdf",
                       data=b"%PDF-1.4 z")
    first = await _as(CARLA, "product_document_upload", attachment=kept.id)
    assert first.ok
    again = await _as(CARLA, "product_document_upload", attachment=kept.id, audience="client")

    audience_calls = [c for c in rows.calls if c[0] == "audience"]
    assert audience_calls and all(call[-1] is False for call in audience_calls), audience_calls
    assert again.data["audience"] == "client"


def test_the_gate_is_the_modules_for_an_already_filed_document_and_a_non_admin_is_refused():
    out = _module().set_document_audience("from-chat/x.md", "client", actor=CARLA, uploader=False)

    assert not out.ok and out.refusal == "not_yours"


@pytest.mark.parametrize("path, audience, why", [
    ("client/x.md", "internal", "client"),            # the folder it sits in says client
    ("public/x.md", "internal", "client"),
    ("internal/x.md", "client", "internal"),           # moved to shared/internal/x.md, stays internal
    ("private/notes/x.md", "client", "internal"),
])
def test_an_audience_the_folders_of_the_path_do_not_allow_is_refused_before_anything_is_written(
        path, audience, why):
    """F2: `audience_path` only adds or strips a top-level `shared/`; the effective audience is the
    narrowest of every folder, so the answer "now read by internal" was untrue."""
    out = _module().set_document_audience(path, audience, actor=BOSS)

    assert not out.ok and out.refusal == "not_valid", out
    assert why in out.detail and audience in out.detail, out.detail


def test_a_document_whose_front_matter_says_internal_cannot_be_made_client_by_moving_it(
        store, documents_dir):
    record = DocumentRecord(product=KEY, path="notes/memo.md", digest=_digest(9), type="markdown",
                            audience="internal", audience_from="front matter", readable=True,
                            text="---\naudience: internal\n---\nx")
    store.put(record)
    store.update_index({"notes/memo.md": {"digest": _digest(9), "audience": "internal",
                                          "readable": True, "type": "markdown"}},
                       checked_at="2026-12-09T09:00:00+00:00")

    out = _module().set_document_audience("notes/memo.md", "client", actor=BOSS)

    assert not out.ok and out.refusal == "not_valid" and "front matter" in out.detail, out


def test_a_plain_document_can_still_be_asked_for_either_audience(store, documents_dir):
    assert view.audience_refusal("notes/plan.pdf", "client", None) is None
    assert view.audience_refusal("shared/notes/plan.pdf", "internal", None) is None


def test_a_document_of_a_conversation_cannot_have_its_audience_changed():
    """F4: a conversation's distillate moved out of `conversations/` stops being withheld."""
    out = _module().set_document_audience(PATHS["po"], "client", actor=BOSS)

    assert not out.ok and out.refusal == "not_valid" and "conversation" in out.detail.lower(), out


def test_after_an_audience_move_the_list_and_the_read_show_the_new_audience_and_text(
        store, documents_dir, uses):
    """F3: the index line was copied unchanged to the new path, and the record is keyed by path, so
    the area showed the old audience and no text until the next ingest pass."""
    old, new = PATHS["from-chat"], "shared/" + PATHS["from-chat"]

    _module()._the_document_moved(old, new, "client")

    listed = view.product_documents(_project(), store=store, uses=uses, provenance={})
    moved = next(d for d in listed["documents"] if d["path"] == new)
    assert moved["audience"] == "client" and all(d["path"] != old for d in listed["documents"])
    one = view.product_document(_project(), view.doc_id(old), store=store, uses=uses,
                                provenance={})
    assert one["path"] == new and one["blocks"][0]["type"] == "heading", "the text came with it"
    assert store.get(old, _digest(1)) is None, "the record of the old path is gone"


def test_a_delete_of_a_document_the_index_cannot_read_is_unavailable_not_a_crash(
        rows, monkeypatch):
    def broken(*_a, **_k):
        raise OSError("the index is unreadable")

    monkeypatch.setattr(view, "product_document", broken)

    out = asyncio.run(_as(BOSS, "product_document_delete", id=view.doc_id(PATHS["plan"]),
                          yes=True))

    assert not out.ok and out.code == actions.UNAVAILABLE, out


def test_a_stranger_is_told_nothing_of_where_a_document_sits():
    out = _module().set_document_audience("client/x.md", "internal", actor=CARLA)

    assert not out.ok and out.refusal == "not_yours" and "client" not in out.detail


# ── the title the person agreed to (K3 of the call of 2026-12-11) ─────────────────────────────
#
# A document filed from a conversation on a person's yes was filed under the title they agreed to,
# kept in its provenance; the row showed the title the ingestion read from its text instead. The
# row — and the document's own read — name it as the person agreed, and the ingested title is the
# fallback when nobody agreed one. Which cards and requirements USE it is still read by the
# document's own title, as before: a card names the text it quotes, not a title given afterwards.

AGREED = "Pacote fonte das regras"


@pytest.fixture
def agreed(tmp_path, monkeypatch):
    monkeypatch.setattr(provenance, "_where", lambda key: tmp_path / "provenance.json")
    provenance.record(KEY, PATHS["from-chat"], by=ANA, source="conversation",
                      thread="room:abc12345", name="b8.md", at="2026-12-09T10:00:00+00:00",
                      title=AGREED)
    return provenance.read(KEY)


def test_the_row_shows_the_title_the_person_agreed_to(store, uses, agreed):
    out = view.product_documents(_project(), store=store, uses=uses, provenance=agreed)

    one = next(d for d in out["documents"] if d["path"] == PATHS["from-chat"])
    assert one["name"] == AGREED
    other = next(d for d in out["documents"] if d["path"] == PATHS["po"])
    assert other["name"] == "Decision package", "with no agreed title, the ingested one"


def test_the_documents_own_read_shows_the_agreed_title_too(store, uses, agreed):
    one = view.product_document(_project(), view.doc_id(PATHS["from-chat"]), store=store,
                                uses=uses, provenance=agreed)
    plain = view.product_document(_project(), view.doc_id(PATHS["from-chat"]), store=store,
                                  uses=uses, provenance={})

    assert one["name"] == AGREED
    assert one["used_by"] == plain["used_by"], "what uses it is read by its own title"


def test_what_uses_the_document_is_still_read_by_its_own_title(store, uses, agreed):
    plain = view.product_documents(_project(), store=store, uses=uses, provenance={})
    titled = view.product_documents(_project(), store=store, uses=uses, provenance=agreed)

    count = {d["path"]: (d["requirements"], d["cards"]) for d in plain["documents"]}
    assert {d["path"]: (d["requirements"], d["cards"]) for d in titled["documents"]} == count


# ── a design record read from the code repository is read only: no door writes it ─────────────────

def _a_record_of_the_code(monkeypatch):
    from beeverforge.product import design_records

    path = "docs/adr/0037-the-ledger.md"
    row = {"id": design_records.ident(path), "path": path, "file": "0037-the-ledger.md",
           "name": "ADR-0037: The ledger", "type": "md", "size": 40, "kind": "design_record",
           "number": "ADR-0037", "delivered_by": None, "text": "# ADR-0037: The ledger\n",
           "read_only": True}
    monkeypatch.setattr(design_records, "listed", lambda p, **_k: ([row], []))
    return row


async def test_a_record_read_from_the_code_is_not_deleted_by_the_documents_door(rows,
                                                                                monkeypatch):
    row = await _a_record_of_the_code_then(rows, monkeypatch)
    for yes in (False, True):
        out = await _as(BOSS, "product_document_delete", id=row["id"], yes=yes)
        assert not out.ok and out.code == actions.INVALID
        assert "read" in out.message.lower() and "card" in out.message.lower(), out.message
        assert not (out.data or {}).get("confirm"), "a delete that cannot happen was offered"
    assert rows.calls == [], "the door deleted a file in the context repository for a record " \
                             "that lives in the code"


async def test_a_record_read_from_the_code_does_not_change_audience(rows, monkeypatch):
    row = await _a_record_of_the_code_then(rows, monkeypatch)
    out = await _as(BOSS, "product_document_audience", id=row["id"], audience="client")
    assert not out.ok and out.code == actions.INVALID and "card" in out.message.lower()
    assert rows.calls == []


async def _a_record_of_the_code_then(rows, monkeypatch):
    return _a_record_of_the_code(monkeypatch)
# ── second review of #1061 ─────────────────────────────────────────────────────────────────────

def _put(store, path, n, *, audience="internal", audience_from="default", text=TEXT):
    record = DocumentRecord(product=KEY, path=path, digest=_digest(n), type="markdown",
                            audience=audience, audience_from=audience_from, readable=True,
                            text=text, title=path)
    store.put(record)
    store.update_index({path: {"digest": record.digest, "audience": audience, "readable": True,
                               "type": "markdown", "title": path}},
                       checked_at="2026-12-09T09:00:00+00:00")


def test_a_document_and_its_client_copy_beside_it_have_ids_of_their_own(store, uses):
    """Finding A: `shared/notes/x.md` and `notes/x.md` both hashed `notes/x.md`, so a read, an
    audience change or a DELETE acted on whichever came first in the index."""
    _put(store, "notes/x.md", 20)
    _put(store, "shared/notes/x.md", 21)

    listed = view.product_documents(_project(), store=store, uses=uses, provenance={})

    ids = {d["path"]: d["id"] for d in listed["documents"]}
    assert len(set(ids.values())) == len(ids), f"two documents share an id: {ids}"
    for path, ident in ids.items():
        one = view.product_document(_project(), ident, store=store, uses=uses, provenance={})
        assert one["path"] == path and one["id"] == ident


def test_a_document_alone_keeps_its_id_when_its_audience_changes():
    assert (view.ids(["shared/notes/x.md"])["shared/notes/x.md"]
            == view.ids(["notes/x.md"])["notes/x.md"] == view.doc_id("notes/x.md"))


@pytest.mark.parametrize("path, from_where", [
    ("notes/x.md", "front matter"),                    # does not move: the change was a no-op
    ("shared/notes/x.md", "path and front matter"),    # moves, and its front matter still says it
])
def test_an_audience_change_the_front_matter_does_not_allow_is_refused_where_the_document_sits(
        store, documents_dir, path, from_where):
    """Finding B: a document whose own front matter makes it the client's could be "made
    internal": the answer said so, and every reader still saw it as the client's."""
    _put(store, path, 22, audience="client", audience_from=from_where,
         text="---\naudience: client\n---\nx")

    out = _module().set_document_audience(path, "internal", actor=BOSS)

    assert not out.ok and out.refusal == "not_valid", out
    assert "front matter" in out.detail and "client" in out.detail, out.detail


def test_a_move_the_document_s_own_front_matter_undoes_is_refused_in_the_repository(
        git_bed, tmp_path):
    """The same rule where the record may be behind: the document's own front matter, read in the
    clone, decides — the move writes nothing when it would leave the audience unchanged."""
    from beeverforge.product.authoring import move_document

    seed = tmp_path / "seed2"
    (seed / "shared" / "notes").mkdir(parents=True)
    (seed / "shared" / "notes" / "x.md").write_text("---\naudience: client\n---\n# X\n")
    origin = str(the_git_bed.a_bare_origin(git_bed, seed, tmp_path / "served2"))

    out = move_document(docs_repo="acme/docs", clone_url=origin, path="shared/notes/x.md",
                        new_path="notes/x.md", message="audience: internal", audience="internal")

    assert not out.ok and out.refusal == "not_valid" and "front matter" in out.detail, out
    assert _tree(origin, tmp_path) == {"shared/notes/x.md"}, "the refused move wrote something"


def test_a_move_keeps_the_documents_history(context_repo, tmp_path):
    """Not proven before: the history test only looked at the tree."""
    from beeverforge.product.authoring import move_document

    moved = move_document(docs_repo="acme/docs", clone_url=context_repo,
                          path="from-chat/2026-12-09-b8.md",
                          new_path="shared/from-chat/2026-12-09-b8.md", message="audience: client")
    assert moved.ok
    _tree(context_repo, tmp_path)
    log = subprocess.run(["git", "log", "--follow", "--format=%s", "--",
                          "shared/from-chat/2026-12-09-b8.md"], cwd=tmp_path / "check",
                         capture_output=True, text=True, check=True).stdout.splitlines()
    assert len(log) >= 2 and log[0] == "audience: client", log


def test_a_document_already_where_the_client_reads_it_is_not_moved_again():
    """Minor D: `client/x.md` set to client moved to `shared/client/x.md`: a commit that does
    nothing."""
    assert view.audience_path("client/x.md", "client") == "client/x.md"
    assert view.audience_path("shared/notes/x.md", "client") == "shared/notes/x.md"
    assert view.audience_path("notes/x.md", "client") == "shared/notes/x.md"


def _filed_once(monkeypatch, tmp_path, store):
    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    monkeypatch.setattr(view, "_store", lambda p: store)
    monkeypatch.setattr("beeverforge.product.documents.store.documents_dir",
                        lambda key: tmp_path / "documents")
    monkeypatch.setattr(provenance, "_where", lambda key: tmp_path / "provenance.json")
    key = product_key(_project())
    kept = files.store(key, conversation=CARLA, name="b8.md", data=b"# B8")
    files.mark_filed(key, kept.id, PATHS["from-chat"])
    return key, kept


def _file_again(key, kept):
    from beeverforge.product import attachments as files
    from beeverforge.product import from_chat

    module = _Docs()
    filing = from_chat.file_attachment(module, _project(), key=key, conversation=CARLA,
                                       found=kept, data=files.data_of(key, kept), by=CARLA)
    return filing, module


def test_a_file_sent_again_after_its_document_was_deleted_is_filed_again(
        monkeypatch, tmp_path, store):
    """Minor C: the attachment kept the path it was filed at, so after a delete the same file was
    answered "already the product's, at <a path that is gone>" and could never be added again."""
    key, kept = _filed_once(monkeypatch, tmp_path, store)
    _module()._the_document_moved(PATHS["from-chat"], "")

    filing, module = _file_again(key, kept)

    assert filing.ok and not filing.already, filing
    assert module.calls and module.calls[0][0] == "file", "nothing was filed again"


def test_a_file_sent_again_after_its_document_moved_is_answered_where_it_is_now(
        monkeypatch, tmp_path, store):
    key, kept = _filed_once(monkeypatch, tmp_path, store)
    _module()._the_document_moved(PATHS["from-chat"], "shared/" + PATHS["from-chat"], "client")

    filing, module = _file_again(key, kept)

    assert filing.ok and filing.already and filing.path == "shared/" + PATHS["from-chat"], filing
    assert not module.calls


# ── third review of #1061: sending a file again changes nothing nobody asked for ───────────────

@pytest.mark.parametrize("who", [BOSS, CARLA])
async def test_a_file_sent_again_with_no_audience_leaves_its_shared_document_where_it_is(
        rows, monkeypatch, tmp_path, store, who):
    """E: the document filed from a conversation was shared since (it lives under `shared/`), and
    the same file is sent again without an audience. Leaving the audience out is not a request to
    change who reads it: nothing moves, for an admin (the client lost the document) or anybody
    else (who was answered UNAVAILABLE for a harmless re-send)."""
    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    monkeypatch.setattr("beeverforge.product.documents.store.documents_dir",
                        lambda key: tmp_path / "documents")
    key = product_key(_project())
    kept = files.store(key, conversation=who, name="b8.md", data=b"# B8")
    files.mark_filed(key, kept.id, PATHS["from-chat"])
    _module()._the_document_moved(PATHS["from-chat"], "shared/" + PATHS["from-chat"], "client")

    out = await _as(who, "product_document_upload", attachment=kept.id)

    assert out.ok, out.message
    assert not [c for c in rows.calls if c[0] == "audience"], rows.calls
    assert out.data["path"] == "shared/" + PATHS["from-chat"]
    assert out.data["audience"] == "client"
    assert "already" in out.message and "shared/" + PATHS["from-chat"] in out.message


async def test_a_new_file_sent_with_no_audience_is_filed_where_filing_puts_it(rows):
    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    kept = files.store(product_key(_project()), conversation=CARLA, name="plan.pdf",
                       data=b"%PDF-1.4 q")
    out = await _as(CARLA, "product_document_upload", attachment=kept.id)

    assert out.ok and out.data["path"] == "from-chat/2026-12-09-plan.pdf"
    assert out.data["audience"] == "internal"
    assert not [c for c in rows.calls if c[0] == "audience"], rows.calls


class _Refusing(_Docs):
    """The module, refusing the move with one word of its vocabulary (or none)."""

    def __init__(self, refusal: str):
        super().__init__()
        self.refusal = refusal

    def set_document_audience(self, path, audience, *, actor, uploader=False):
        self.calls.append(("audience", path, audience, actor, uploader))
        return SimpleNamespace(ok=False, existed=False, ref="", detail="the module said no",
                               refusal=self.refusal)


@pytest.mark.parametrize("refusal, code", [("not_yours", actions.DENIED),
                                           ("not_valid", actions.INVALID),
                                           ("", actions.FAILED)])
async def test_a_move_refused_on_upload_answers_the_code_of_its_refusal(
        rows, monkeypatch, refusal, code):
    """C: every refused move on upload answered UNAVAILABLE ("try again later"), a refusal by the
    admin's gate or the front matter included. It answers the code of the module's word, as the
    audience row does (`_REFUSAL_CODE`), and says the file is filed where it is."""
    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    module = _Refusing(refusal)
    monkeypatch.setattr(catalog, "_product_module", lambda name, **kw: (module, _project(), None))
    kept = files.store(product_key(_project()), conversation=CARLA, name="plan.pdf",
                       data=b"%PDF-1.4 r")

    out = await _as(CARLA, "product_document_upload", attachment=kept.id, audience="client")

    assert not out.ok and out.code == code, (out.code, out.message)
    assert "is filed, at from-chat/2026-12-09-plan.pdf" in out.message
    assert "the module said no" in out.message


def test_the_module_asks_the_clone_to_check_the_audience_it_was_asked_for(
        store, documents_dir, monkeypatch):
    """The record may be behind the document; the clone reads the front matter itself, so the
    module must hand it the audience asked for."""
    from beeverforge.product import authoring
    from beeverforge.product.module import ProductModule

    seen: dict = {}

    def _move(**kw):
        seen.update(kw)
        return authoring.WriteResult(ok=True, ref=kw["new_path"])

    monkeypatch.setattr(authoring, "move_document", _move)
    monkeypatch.setattr(ProductModule, "_document_write",
                        lambda self, *, path, actor, act, do, uploader=False:
                        do("acme/docs", "file:///nowhere", "main"))

    out = _module().set_document_audience(PATHS["plan"], "client", actor=BOSS)

    assert out.ok and seen["audience"] == "client" and seen["new_path"] == "shared/notes/plan.pdf"


def test_a_text_is_normalised_once_however_many_documents_are_held_against_it():
    """Every document is compared with every card: the page of a large board took 37 seconds."""
    from beeverforge.product import documents_view as view

    view._norm.cache_clear()
    quoted = "the total of an invoice is rounded to two decimals"
    uses = view.Uses(cards=[(str(n), f"Card {n}", f"> {quoted}\n\nNumber {n}.")
                            for n in range(60)])
    for n in range(40):
        used = view.usage(f"docs/{n}.md", f"Rule {n}", f"# Rule {n}\n\n{quoted.title()}.", uses)
        assert len(used["cards"]) == min(60, view.MAX_USERS)
        assert used["cards"][0]["passages"] == [quoted]

    assert view._norm.cache_info().misses < 400, "60 cards and 40 documents, not their 2,400 pairs"
