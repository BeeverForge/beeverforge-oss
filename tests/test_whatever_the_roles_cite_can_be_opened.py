"""Whatever the roles cite can be opened (T4).

SEEN ON A DEPLOYMENT: the product owner role cited a design record by number. The person could not
find it: it lived in the code repository's documentation (a card had delivered it), and the
Documents area listed only the product's context repository.

DECIDED (T7): design records are product documents. Documents is ONE list; a design record is a
kind in it, found by number and by words, each with the card that delivered it. A project whose
records moved keeps them in its context repository's records folder; one whose records did not
move keeps them where its manifest declares them, read only, in the same list.

THE RULE, held here:
  * every row carries `kind: "design_record" | "document"`, `number` ("ADR-0037"), `read_only`
    and `delivered_by: {ref, title}` — from the provenance of a context repository's record, and
    from the commit that added an unmoved project's record;
  * search finds a record by any spelling of its number and by its words;
  * a board card carries `delivers_document: {id, name, delivered} | null`;
  * a card, a requirement or a design record the role names in its answer carries its link, the
    panel's own page; a delivered document links to the Documents page with it open.
"""
# ruff: noqa: F811 — `said` is a fixture, imported by name

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.product import design_records, documents_view
from tests import the_git_bed
from tests.test_a_turn_says_what_it_is_doing_while_the_person_waits import said  # noqa: F401

git_bed = the_git_bed.git_bed


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


@pytest.fixture
def records(tmp_path, git_bed) -> design_records.Source:
    """An UNMOVED project's code repository: its manifest's `docs.constraints` names
    `docs/adr/*.md`, which holds two design records — one added by card #41's job, on its branch —
    and `docs/` also holds a runbook, which is no record."""
    root = the_git_bed.an_unborn_repository(git_bed, tmp_path / "code")
    (root / "README.md").unlink()
    (root / "docs" / "adr").mkdir(parents=True)
    ident = ["-c", "user.email=a@b", "-c", "user.name=a"]
    (root / "docs" / "adr" / "0036-one-store.md").write_text("# One store\n\nWe keep one store.\n")
    _git(root, "add", ".")
    _git(root, *ident, "commit", "-q", "-m", "first records")
    (root / "docs" / "adr" / "0037-the-ledger-is-append-only.md").write_text(
        "# The ledger is append-only\n\nEvery posting is kept; a correction is a new posting.\n")
    (root / "docs" / "runbook.md").write_text("# Runbook\n\nRestart the worker.\n")
    _git(root, "add", ".")
    _git(root, *ident, "commit", "-q", "-m", "Merge branch 'beeverforge/41'")
    design_records.forget()
    return design_records.Source(root=root, glob="docs/adr/*.md")


def _listed(records):
    return design_records.listed(SimpleNamespace(name="acme"), source=records)


def test_an_unmoved_projects_records_are_listed_with_their_number_and_their_card(records):
    rows, gaps = _listed(records)
    assert gaps == []
    by_file = {r["file"]: r for r in rows}
    assert set(by_file) == {"0036-one-store.md", "0037-the-ledger-is-append-only.md"}
    adr = by_file["0037-the-ledger-is-append-only.md"]
    assert (adr["kind"], adr["number"], adr["name"]) == (
        "design_record", "ADR-0037", "The ledger is append-only")
    assert adr["delivered_by"] == "41" and adr["read_only"] is True
    assert by_file["0036-one-store.md"]["delivered_by"] == ""


@pytest.mark.parametrize("query", ["ADR-0037", "adr-37", "0037", "37", "append-only posting"])
def test_a_record_is_found_by_its_number_and_by_its_words(records, query):
    rows, _gaps = _listed(records)
    found = [r["number"] for r in rows if design_records.matches(r, query)]
    assert found == ["ADR-0037"], (query, found)


class _Store:
    """The context repository's document store: two files, one in the records folder."""

    def __init__(self, texts: dict[str, str]):
        self.texts = texts

    def index(self):
        return {"paths": {p: {"digest": p, "title": t.splitlines()[0].lstrip("# "),
                              "readable": True, "type": "md"} for p, t in self.texts.items()},
                "checked_at": "t"}

    def get(self, path, digest):
        return SimpleNamespace(text=self.texts[path], title=self.texts[path].splitlines()[0]
                               .lstrip("# "), pages=None, date="", ingested_at="")


CONTEXT = {"design-records/0040-prices-are-kept-a-week.md":
           "# Prices are kept a week\n\nEach price is kept seven days.\n",
           "guides/onboarding.md": "# Onboarding\n\nHow a new client starts.\n"}


def test_documents_is_one_list_with_design_records_as_a_kind(records):
    uses = documents_view.Uses(cards=[("41", "Write the ledger record", "x"),
                                      ("31", "Keep a week of price history", "x")])
    prov = {"design-records/0040-prices-are-kept-a-week.md": {"source": "delivered",
                                                              "card": "#31"}}
    listed = documents_view.product_documents(
        SimpleNamespace(name="acme"), store=_Store(CONTEXT), uses=uses, provenance=prov,
        records=_listed(records), records_dir="design-records")
    rows = {r["file"]: r for r in listed["documents"]}
    moved = rows["0040-prices-are-kept-a-week.md"]
    assert (moved["kind"], moved["number"], moved["read_only"]) == (
        "design_record", "ADR-0040", False)
    assert moved["delivered_by"] == {"ref": "31", "title": "Keep a week of price history"}
    guide = rows["onboarding.md"]
    assert (guide["kind"], guide["number"], guide["delivered_by"]) == ("document", "", None)
    unmoved = rows["0037-the-ledger-is-append-only.md"]
    assert (unmoved["kind"], unmoved["number"], unmoved["read_only"]) == (
        "design_record", "ADR-0037", True)
    assert unmoved["delivered_by"] == {"ref": "41", "title": "Write the ledger record"}
    assert "section" not in listed

    found = documents_view.product_documents(
        SimpleNamespace(name="acme"), store=_Store(CONTEXT), uses=uses, provenance=prov,
        records=_listed(records), records_dir="design-records", q="ADR-40")
    assert [r["number"] for r in found["documents"]] == ["ADR-0040"]


def test_an_unmoved_record_opens_by_its_id_read_only(records, monkeypatch):
    listed = _listed(records)
    monkeypatch.setattr(design_records, "listed", lambda project, **_k: listed)
    ident = next(r["id"] for r in listed[0] if r["number"] == "ADR-0037")
    one = documents_view.product_document(SimpleNamespace(name="acme"), ident,
                                          uses=documents_view.Uses())
    assert one["read_only"] is True and one["kind"] == "design_record"
    assert any("append-only" in str(b) for b in one["blocks"]), one["blocks"]


def test_a_source_that_cannot_be_read_is_a_gap_never_no_records(monkeypatch):
    def broken(project):
        raise RuntimeError("the code repository could not be reached")

    monkeypatch.setattr(design_records, "_source", broken)
    design_records.forget()
    rows, gaps = design_records.listed(SimpleNamespace(name="acme"))
    assert rows == [] and gaps == ["the design records could not be read just now"]


def test_a_moved_project_reads_no_records_from_its_code(monkeypatch):
    monkeypatch.setattr(design_records, "_source", lambda project: None)
    design_records.forget()
    assert design_records.listed(SimpleNamespace(name="acme")) == ([], [])


# ── a board card says the document it delivers ─────────────────────────────────────────────────

def test_a_board_card_says_the_document_it_delivers():
    from beeverforge.product import board_view
    from beeverforge.product.triage import Ticket as BoardTicket

    tickets = [BoardTicket(number="31", title="Keep a week", body="x", column="Done",
                           state="closed"),
               BoardTicket(number="32", title="Write the archive record",
                           body="---\ndelivers: documents\n---\nx", column="Backlog"),
               BoardTicket(number="33", title="A code change", body="x", column="Backlog")]
    read = board_view.compose(SimpleNamespace(name="acme"), tickets=tickets,
                              stages={"Done": "done", "Backlog": "backlog"}, verdicts={},
                              todo=[], language="en",
                              delivered={"31": ("doc-31", "Prices are kept a week")})
    cards = {c["ref"]: c for col in read["columns"].values() for c in col}
    assert cards["31"]["delivers_document"] == {"id": "doc-31",
                                                "name": "Prices are kept a week",
                                                "delivered": True}
    assert cards["32"]["delivers_document"] == {"id": "", "name": "", "delivered": False}
    assert cards["33"]["delivers_document"] is None


# ── what the role names carries its link ──────────────────────────────────────────────────────

def test_a_card_a_requirement_and_a_record_the_role_names_carry_their_links(monkeypatch):
    from beeverforge.product import links

    monkeypatch.setenv("BEEVERFORGE_PANEL_URL", "https://factory.example")
    said = ("#134 waits for #145; REQ-0007 is agreed; ADR-0037 says the ledger is append-only; "
            "ADR-0099 is not ours.")
    out = links.linked(said, "acme", records={37: "rec-abc"})
    assert "[#134](https://factory.example/p/acme/card/134)" in out
    assert "[#145](https://factory.example/p/acme/card/145)" in out
    assert "[REQ-0007](https://factory.example/p/acme/product/requirements/7)" in out
    assert "[ADR-0037](https://factory.example/p/acme/product/documents?d=rec-abc)" in out
    assert "ADR-0099 is not ours" in out and "[ADR-0099]" not in out


def test_a_link_code_or_an_address_already_written_is_left_alone(monkeypatch):
    from beeverforge.product import links

    monkeypatch.setenv("BEEVERFORGE_PANEL_URL", "https://factory.example")
    said = ("[#12](https://x/12) and `#13` and https://forge.example/acme/issues/14#15 and "
            "owner/repo#16 and [the card #17](https://x/17) and https://x/find?q=#18")
    assert links.linked(said, "acme") == said


def test_what_the_panel_is_served_carries_links_and_a_marker_keeps_its_words(monkeypatch):
    from beeverforge.product import links

    monkeypatch.setenv("BEEVERFORGE_PANEL_URL", "https://factory.example")
    monkeypatch.setattr(links, "records_of", lambda project: {})
    said = "#7 is delivered.\n[[ESPERA: #7; #8; it waits]]"
    assert links.served(said, SimpleNamespace(name="acme")) == (
        "[#7](https://factory.example/p/acme/card/7) is delivered.\n"
        "[[ESPERA: #7; #8; it waits]]")


def test_a_delivered_document_links_to_the_documents_page_with_it_open(monkeypatch):
    from beeverforge.product.delivery import document_link

    monkeypatch.setenv("BEEVERFORGE_PANEL_URL", "https://factory.example")
    path = "design-records/0040-prices-are-kept-a-week.md"
    assert document_link("acme", path) == (
        f"https://factory.example/p/acme/product/documents?d={documents_view.doc_id(path)}")


def test_the_documents_row_finds_by_number(monkeypatch):
    import asyncio

    from beeverforge import actions
    from beeverforge.actions import catalog
    from beeverforge.policy.authz import PRODUCT

    asked: list = []
    monkeypatch.setattr(catalog, "_product_module",
                        lambda project, by: (None, SimpleNamespace(name="acme"), None))
    monkeypatch.setattr(documents_view, "product_documents",
                        lambda project, q="", **_k: asked.append(q)
                        or {"documents": [], "total": 0})
    monkeypatch.setattr(documents_view, "_records_dir", lambda project: "design-records")
    monkeypatch.setattr(design_records, "listed", lambda project: ([], []))
    by = actions.Actor(id="po", display="po", via="panel", admin=True, scopes=frozenset({PRODUCT}))
    out = asyncio.run(actions.perform("product_documents", by=by, project="acme", q="ADR-0037"))
    assert out.ok and asked == ["ADR-0037"], out.message


@pytest.mark.parametrize("docs, expected", [
    ({"constraints": "docs/adr/*.md"}, "docs/adr/*.md"),
    ({"constraints": "docs/adr/*.md", "records": "context"}, None),
    ({}, None)], ids=["unmoved", "moved", "declares none"])
def test_the_code_repository_is_read_for_records_only_while_they_have_not_moved(
        tmp_path, monkeypatch, docs, expected):
    """THE ONE PLACE the code repository is read (`_source`): an unmoved project's glob, nothing for
    a project whose records moved to its context repository (T7) or that declares none."""
    from beeverforge.contracts.project import Project, ProviderRef

    monkeypatch.setattr("beeverforge.runtime.repo_cache.RepoCache.sync",
                        lambda self, key, url, branch: tmp_path)
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo, token="": "file:///nowhere")
    monkeypatch.setattr("beeverforge.loader.load_manifest", lambda project: SimpleNamespace(
        docs=SimpleNamespace(constraints=docs.get("constraints"), records=docs.get("records"))))
    project = Project(name="acme", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="local", repo="acme", options={}))
    found = design_records._source(project)
    assert (found.glob if found else None) == expected


def test_the_roles_answer_is_stored_and_answered_as_plain_text(said, monkeypatch):
    """THE STORED SIDE: the role's answer is kept in the transcript, fed back to the model as
    history and read by the platform's own parsers of the role's sentence, word for word — no link
    is written into it, whatever the installation's address."""
    from beeverforge.product import engine
    from beeverforge.product.role import ProductAnswer
    from tests.test_a_turn_says_what_it_is_doing_while_the_person_waits import (
        _message,
        _Module,
        _project,
    )

    monkeypatch.setenv("BEEVERFORGE_PANEL_URL", "https://factory.example")

    class _Says(_Module):
        def answer(self, *a, **k):
            return ProductAnswer(text="#7 is delivered, as REQ-0002 asks.")

    replies = engine.turn(_project(), _message("was #7 delivered?"), module=_Says())
    assert replies[-1].text == "#7 is delivered, as REQ-0002 asks."
    assert said[-1] == "#7 is delivered, as REQ-0002 asks.", said
    assert "](" not in "".join(said)


def test_the_panels_reply_frame_carries_the_links(monkeypatch):
    """THE SERVED SIDE, live: the frame the panel draws an answer from names the card and the
    requirement with their pages; the person's own words are drawn as they wrote them."""
    import asyncio

    from beeverforge.api import product_chat
    from beeverforge.product import links

    monkeypatch.setenv("BEEVERFORGE_PANEL_URL", "https://factory.example")
    monkeypatch.setattr(links, "records_of", lambda project: {})
    sub = product_chat.Subscriber(person="U1", own="", product="acme", project="acme",
                                  conversation="C1", may_read_room=True, frames=asyncio.Queue())
    reply = product_chat.frames_of({"seq": 2, "replies": [
        {"text": "#7 is delivered, as REQ-0002 asks.", "kind": "answer"}]}, sub)
    assert reply[0]["text"] == ("[#7](https://factory.example/p/acme/card/7) is delivered, as "
                                "[REQ-0002](https://factory.example/p/acme/product/requirements/2)"
                                " asks."), reply
    mine = product_chat.frames_of({"seq": 1, "type": "said", "text": "was #7 delivered?",
                                   "speaker": "U1"}, sub)
    assert mine[0]["text"] == "was #7 delivered?"


def test_the_panels_history_read_carries_the_links(monkeypatch):
    """THE SERVED SIDE, read back: the history the panel draws a conversation from links the
    role's answers, and leaves what people said as they said it."""
    from beeverforge.api import product_chat
    from beeverforge.memory import transcript
    from beeverforge.product import links

    monkeypatch.setenv("BEEVERFORGE_PANEL_URL", "https://factory.example")
    monkeypatch.setattr(links, "records_of", lambda project: {})
    turns = [SimpleNamespace(role="user", actor="U1", text="was #7 delivered?", ts="t1",
                             id="m1", in_reply_to="", addressed=True, took_s=None,
                             attachments=[]),
             SimpleNamespace(role="agent", actor="", text="#7 is delivered.", ts="t2", id="m2",
                             in_reply_to="m1", addressed=True, took_s=1.0, attachments=[])]
    monkeypatch.setattr(transcript, "page", lambda project, thread, before="": (turns, ""))
    shown, _cursor = product_chat._history(SimpleNamespace(name="acme", product=None), "C1", "U1")
    assert [t["text"] for t in shown] == [
        "was #7 delivered?", "[#7](https://factory.example/p/acme/card/7) is delivered."]


def test_a_link_is_read_back_as_its_label():
    from beeverforge.product import links

    assert links.plain("see [#7](/p/acme/card/7) and [ADR-0037](/x?d=1).") == "see #7 and ADR-0037."


def test_a_code_repository_that_cannot_be_reached_is_tried_once_per_window(monkeypatch):
    """The board read asks for the records on every read: an unreachable code repository is one
    attempt a window, said as a gap each time, never a clone per read. And two deployments' projects
    of one name are two reads."""
    design_records.forget()
    tried: list[str] = []

    def unreachable(project):
        tried.append(project.repo_path)
        raise RuntimeError("the code repository could not be reached")

    monkeypatch.setattr(design_records, "_source", unreachable)
    project = SimpleNamespace(name="acme", repo_path="/srv/a")
    first, second = design_records.listed(project), design_records.listed(project)
    assert first == second == ([], ["the design records could not be read just now"])
    assert tried == ["/srv/a"], tried
    design_records.listed(SimpleNamespace(name="acme", repo_path="/srv/b"))
    assert tried == ["/srv/a", "/srv/b"], tried
    design_records.forget(project)
    design_records.listed(project)
    assert tried == ["/srv/a", "/srv/b", "/srv/a"], tried
    design_records.forget()


# ── a number that is not a card is left as written; code of any shape is never rewritten ─────────

@pytest.mark.parametrize("sentence", [
    "this is the #1 priority",              # en: a rank
    "PR #22 and run #23 failed",            # en: another namespace on Azure DevOps and GitHub
    "pull request #22 is open",
    "build #99 and pipeline #4 are red",
    "o item nº #4 da fila",                 # pt-BR
    "a pull request #22 foi aberta",
    "a cor #123456 do botão",
    "the colour #123456 of the button",
    "a cor de fundo #123456",               # pt-PT and pt-BR alike
    "o pedido número #4 da fila",
])
def test_a_number_that_is_not_a_card_is_left_as_written(sentence, monkeypatch):
    from beeverforge.product import links

    assert links.linked(sentence, "acme") == sentence


@pytest.mark.parametrize("sentence, linked", [
    ("see #14 now", "see [#14](/p/acme/card/14) now"),
    ("o card #14 falhou", "o card [#14](/p/acme/card/14) falhou"),
    ("Cards #3 and #4", "Cards [#3](/p/acme/card/3) and [#4](/p/acme/card/4)"),
])
def test_a_card_the_role_names_is_still_linked(sentence, linked, monkeypatch):
    from beeverforge.product import links

    assert links.linked(sentence, "acme") == linked


@pytest.mark.parametrize("code", ["``#14``", "``see #14 and `#15` ``", "~~~\n#14\n~~~",
                                  "```\n#14\n```", "`#14`", "an unclosed fence\n```\n#14"])
def test_code_of_any_shape_is_never_rewritten(code, monkeypatch):
    from beeverforge.product import links

    assert links.linked(code, "acme") == code
