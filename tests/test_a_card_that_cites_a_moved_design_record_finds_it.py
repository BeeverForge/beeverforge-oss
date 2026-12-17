"""A card that cites a design record by the path it had before it moved finds it where it is now.

SEEN ON A DEPLOYMENT: a project's records moved from its code repository to its context repository,
numbers and file names kept, and the open cards went on citing them under the old folder. The start
check of one said its criterion needed a file "in neither the code repository nor the product's
documents".

What these pin: one rule follows the former path for every reader — the start check, the builder's
brief, the review and a plan — and only for a record the product really keeps; a card that cites a
record is not read as one that writes it in the code repository, and one that amends it delivers it
where it lives; and the move lists the open cards that cite what it moves, corrects each through its
door with one comment, and can do it for a project whose records moved before.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.onboarding import records_cited
from beeverforge.product import contract, delivery, records
from beeverforge.runtime import product_material
from tests import the_git_bed
from tests.test_a_builder_reads_the_products_design_records_where_they_live import (  # noqa: F401
    _lent,
    context,
)
from tests.test_beeverforge_records_move_takes_the_design_records_to_the_context import (  # noqa: F401
    FIRST,
    SECOND,
    _cli,
    _move,
    product,
)

git_bed = the_git_bed.git_bed

WAS, NOW = "docs/adr/0036-round-once.md", "design-records/0036-round-once.md"
HELD = [NOW, "design-records/0037-the-cache.md", "requirements/0004-x.md", "docs/runs.md"]
#: The record the product's documents of the bed hold, as a card cites it where it was.
CACHED = "0002-prices-are-cached-for-a-minute.md"
CACHED_WAS, CACHED_NOW = f"docs/adr/{CACHED}", f"design-records/{CACHED}"


def _card(criterion="it is there", *, needs=None, title="A card", objective="Do it.", extra="",
          check="test", ref="#41"):
    import json

    fence = f"proves_with: [{json.dumps(check)}]\n"
    if needs is not None:
        fence += f"needs: {json.dumps([needs])}\n"
    return parse_ticket_body(id=ref, title=title, repo="acme/shop", body=(
        f"---\n{fence}{extra}depends_on: []\n---\n\n## Objective\n\n{objective}\n\n"
        f"## Acceptance criteria\n\n- [ ] {criterion}\n"))


# ── 1. the rule ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cited, now", [
    (WAS, NOW), (f"./{WAS}", NOW), ("architecture/decisions/0036-round-once.md", NOW),
    (NOW, ""),                                  # where it is
    ("docs/adr/0036-another-name.md", ""),      # a number is not enough
    ("docs/adr/0099-new.md", ""),               # no record of the product
    ("docs/runs.md", ""), ("src/0036-round-once.py", ""), ("", "")])
def test_a_former_path_is_the_record_of_that_name_and_nothing_else(cited, now):
    assert records.moved_to(cited, HELD, "design-records") == now


def test_a_product_that_keeps_no_records_and_a_name_two_records_share_follow_nothing():
    assert records.moved_to(WAS, HELD, "") == ""
    two = [NOW, "design-records/old/0036-round-once.md"]
    assert records.moved_to(WAS, two, "design-records") == ""


# ── 2. the start check ───────────────────────────────────────────────────────────────────────────

@pytest.fixture
def reach(tmp_path):
    for rel in (*HELD, ".beeverforge/product.yaml"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("product: shop\n" if rel.endswith("yaml") else "# x\n")
    return contract.Reach(code=lambda path: path == "src/app.py", context_repo="acme/shop-context",
                          context=product_material.reach_in(tmp_path), gates=("suite: pytest",))


@pytest.mark.parametrize("cited", [WAS, f"code:{WAS}", f"context:{WAS}", f"context:{NOW}"])
def test_a_criterion_that_needs_a_moved_record_is_not_held_for_it(reach, cited):
    found = contract.validate(_card(needs=[cited]), reach)

    assert found.missing == (), found.missing


def test_a_file_that_is_in_neither_repository_is_still_missing(reach):
    for cited in ("docs/adr/0099-new.md", "docs/adr/0036-another-name.md"):
        [missing] = contract.validate(_card(needs=[cited]), reach).missing
        assert cited in missing.needed


def test_a_proof_by_reading_a_moved_record_can_be_read(reach):
    for path in (WAS, NOW):
        assert contract.executable(f"read: {path}", _card(), reach) is True
    assert contract.executable("read: docs/adr/0099-new.md", _card(), reach) is False


def test_the_tree_of_a_commit_answers_as_the_checkout_does(context, tmp_path):  # noqa: F811
    from beeverforge.runtime.repo_cache import RepoCache
    from tests.a_product_with_its_context import a_project

    reach = product_material.reach_for(a_project(tmp_path, docs_repo="acme/shop-context"),
                                       cache=RepoCache(root=tmp_path / "cache"))
    assert reach(CACHED_WAS) and reach(CACHED_NOW) and not reach("docs/adr/0099-new.md")


# ── 3. the builder and the review ────────────────────────────────────────────────────────────────

@pytest.fixture
def lent(context, tmp_path):  # noqa: F811
    card = _card(f"The page follows {CACHED_WAS}", needs=[f"code:{CACHED_WAS}"])
    material = _lent(tmp_path, card)
    yield card, material
    product_material.give_back(material)


def test_the_builders_brief_carries_the_record_and_says_where_it_is_now(lent, tmp_path, git_bed):
    from beeverforge.adapters.agent.base import ticket_brief
    from beeverforge.contracts import Manifest
    from beeverforge.orchestrator.context import build_context
    from tests.a_product_with_its_context import a_code_repository

    card, material = lent
    found = product_material.lent_records(material, card)
    built = build_context(Manifest(validate={"test": "true"}, docs={"records": "context"}),
                          a_code_repository(git_bed, tmp_path / "code"), card, records=found)
    brief = ticket_brief(built)

    assert [r.path for r in found.cited] == [CACHED_NOW], "the record it cites is not handed whole"
    assert f"`{CACHED_WAS}`, which this card names, moved: it is `/product/{CACHED_NOW}`" in brief
    assert f"nothing is written at `{CACHED_WAS}` in the code repository" in brief
    assert built.document == "", "it was told to deliver the record in the code repository"


def test_a_card_that_names_a_document_of_the_code_repository_is_still_told_to_deliver_it(
        lent, tmp_path, git_bed):
    from beeverforge.contracts import Manifest
    from beeverforge.orchestrator.context import build_context
    from tests.a_product_with_its_context import a_code_repository

    _card_, material = lent
    card = _card("docs/runbooks/restore.md lists each step")
    built = build_context(Manifest(validate={"test": "true"}), a_code_repository(git_bed, tmp_path / "code"), card,
                          records=product_material.lent_records(material, card))
    assert "docs/runbooks/restore.md" in built.document


def test_the_review_is_handed_the_record_the_card_cites_by_its_former_path(lent):
    card, material = lent
    [found] = [d for d in product_material.cited_documents(None, card, material)
               if CACHED in d.path]

    assert found.path == CACHED_NOW and found.text and not found.unread


def test_a_document_that_is_not_there_is_still_said_to_the_review(lent):
    _card_, material = lent
    card = _card(needs=["context:docs/adr/0099-new.md"])
    [found] = product_material.cited_documents(None, card, material)
    assert found.path == "docs/adr/0099-new.md" and "not in the product's documents" in found.unread


# ── 4. what the card delivers ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("objective, kind", [
    (f"Round as {WAS} says.", "code"), (f"Implement `{WAS}`.", "code"),
    (f"Amend `{WAS}` with the new rule.", "documents"), (f"Update {WAS}.", "documents"),
    (f"Atualizar {WAS}.", "documents"), ("Update docs/runs.md.", "code")])
def test_a_card_that_amends_a_moved_record_delivers_it_where_records_live(objective, kind):
    found = delivery.delivery_of(_card(objective=objective, check="reading"), context=True,
                                 records_dir="design-records")
    assert found.kind == kind


# ── 5. the card's text ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("said, becomes", [
    (f"as {WAS} says.", f"as {NOW} says."), (f"`./{WAS}`", f"`{NOW}`"),
    (f'needs: [["code:{WAS}"]]', f'needs: [["context:{NOW}"]]'),
    (f"read: {WAS}", f"read: {NOW}"),
    (f"https://forge.example/acme/api/blob/main/{WAS}", None), (f"{WAS}.bak", None),
    (f"other/{WAS}", None), ("docs/adr/0036-round-once-more.md", None)])
def test_only_the_path_itself_is_written_again(said, becomes):
    after, found = records_cited.rewritten(said, {WAS: NOW})
    assert after == (said if becomes is None else becomes)
    assert found == (() if becomes is None else ((WAS, NOW),))


def test_a_corrected_card_delivers_what_it_delivered():
    """A path under the records folder reads as a document the card delivers."""
    for objective, extra, kind, path in (
            (f"Round as {WAS} says.", "", "code", None),
            (f"Amend {WAS} with the rule.", "", "documents", None),
            ("Write the rule down.", f"deliverable_path: {WAS}\n", "documents", None),
            (f"Round as {WAS} says.", "delivers: both\n", "both", None)):
        card = _card(objective=objective, extra=extra, check="reading")
        body, found = records_cited._corrected(card, card.raw, {WAS: NOW}, "design-records")
        after = parse_ticket_body(id="#41", title="A card", body=body, repo="")
        assert found == ((WAS, NOW),) and WAS not in body
        assert delivery.delivery_of(after, context=True,
                                    records_dir="design-records").kind == kind, objective
        assert after.deliverable_path == path


# ── 6. the move, and a move made before ──────────────────────────────────────────────────────────

SECOND_NOW = f"design-records/{Path(SECOND).name}"


def _open(built, title, body):
    return str(built.tracker().create_ticket(title=title, body=body))


def _cites(path=SECOND):
    return _card(f"An order is kept, as {path} says", needs=[f"code:{path}"]).raw


def _cards_cmd(*args):
    return CliRunner().invoke(_cli(), ["records", "cards", "acme-api", *args])


def _fresh(monkeypatch):
    from beeverforge.product import board

    board.forget_board()


@pytest.fixture
def built(product, monkeypatch):  # noqa: F811
    from beeverforge.product import board

    board.forget_board()
    made = product()
    made.citing = _open(made, "Cancel an order", _cites())
    made.plain = _open(made, "Show an order", _card("it is shown").raw)
    yield made
    board.forget_board()


def test_the_dry_run_lists_the_open_cards_that_cite_the_records_and_writes_nothing(built):
    closed = _open(built, "Delivered already", _cites())
    built.tracker().close_ticket(closed, "done")
    before = built.tracker().get_ticket(built.citing).raw
    out = _move()

    assert out.exit_code == 0, out.output
    assert "1 open card(s) cite them by their former path" in out.output, out.output
    assert "Cancel an order" in out.output and f"{SECOND} → {SECOND_NOW}" in out.output
    assert "Show an order" not in out.output and "Delivered already" not in out.output
    assert built.tracker().get_ticket(built.citing).raw == before
    assert not built.tracker().comments(built.citing)


def test_the_move_corrects_each_card_once_and_says_so_on_it(built):
    out = _move("--apply")

    assert out.exit_code == 0, out.output
    assert "1 of 1 open card(s) corrected" in out.output, out.output
    card = built.tracker().get_ticket(built.citing)
    assert SECOND not in card.raw and SECOND_NOW in card.raw
    assert card.acceptance_criteria[0].needs == [f"context:{SECOND_NOW}"]
    assert card.delivers == "code", "citing the record made it a card that delivers it"
    [note] = [c.body for c in built.tracker().comments(built.citing)]
    assert f"`{SECOND}` → `{SECOND_NOW}`" in note and "acme/docs" in note
    assert not built.tracker().comments(built.plain)
    # THE CARD THAT TAKES THEM OUT OF THE CODE REPOSITORY NAMES WHERE THEY WERE, on purpose
    taking = next(c for c in built.cards() if c["title"].startswith("Take out"))
    assert SECOND in built.tracker().get_ticket(f"#{taking['ref']}").raw


def test_a_project_whose_records_moved_before_has_its_cards_corrected_once(built, monkeypatch):
    assert _move("--apply").exit_code == 0
    late = _open(built, "Refund an order", _cites(FIRST))
    _fresh(monkeypatch)
    listed = _cards_cmd()

    assert listed.exit_code == 0, listed.output
    assert "Refund an order" in listed.output and "nothing was written" in listed.output
    assert FIRST in built.tracker().get_ticket(late).raw
    _fresh(monkeypatch)
    assert _cards_cmd("--apply").exit_code == 0
    assert FIRST not in built.tracker().get_ticket(late).raw
    _fresh(monkeypatch)
    again = _cards_cmd("--apply")
    assert "No open card cites a moved record" in again.output
    assert len(built.tracker().comments(late)) == 1


def test_a_card_being_worked_on_is_left_as_it_is_and_said(built, monkeypatch):
    from beeverforge.adapters.board.local import LocalBoard

    board = LocalBoard(built.tracker())
    assert board.set_column(issue=built.citing.lstrip("#"), issue_url="", name="In progress")
    out = _move("--apply")

    assert SECOND in built.tracker().get_ticket(built.citing).raw
    assert "0 of 1 open card(s) corrected" in out.output and "not corrected" in out.output
    assert "filed in acme-api" in out.output, "a card that could not be corrected stopped the move"


def test_a_board_that_cannot_be_read_is_not_a_board_where_no_card_cites_them(built, monkeypatch):
    from beeverforge.product import board

    monkeypatch.setattr(board, "read_board", lambda p, **_k: ([], "the forge is down"))
    for out in (_move(), _move("--apply")):
        assert "which open cards cite the records is not known" in out.output, out.output
        assert "the forge is down" in out.output
    failed = _cards_cmd()
    assert failed.exit_code == 1 and "could not be read" in failed.output


def test_the_note_is_in_the_projects_language():
    said = {lang: records_cited.note(((WAS, NOW),), repo="acme/docs", language=lang)
            for lang in ("en", "pt-BR", "pt-PT")}
    assert "no longer are" in said["en"] and "já não estão" in said["pt-BR"]
    assert all(f"`{WAS}` → `{NOW}`" in s and "acme/docs" in s for s in said.values())
