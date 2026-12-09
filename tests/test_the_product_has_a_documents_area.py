"""The product's documents have an area of their own (flow v2 lot 5, PBI 76635).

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
