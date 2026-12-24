"""A new design record is drafted, the first time, where THIS project's records live.

WHAT HAPPENED. A project's design records had moved to its product's context repository a few
minutes before. A person asked the product owner role for a new one, and the card it drafted said
"write the design record docs/adr/0006-… in the code repository". The person said yes, and the
platform refused it; the second draft was right. The role had been told one thing only: that a
card's document is written in the code repository.

THE RULE. Whoever writes a card — the product owner role, and the Tech Lead when it writes a
requirement's — is told where this project's design records live, from the one thing that decides it
for a delivery and for Documents: the records folder of the context repository, when it is there. It
holds while a move is half done, when the code repository's manifest still declares `docs/adr/**`.
And a draft that puts a record elsewhere is sent back for a redraft before anybody reads it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.product import design_records
from tests.a_product_with_its_context import a_project

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "design_records"
CONTEXT = FIXTURE / "context"          # holds `design-records/`
CODE = FIXTURE / "code"                # its manifest declares `docs/adr/*.md`
NAME = "0006-a-connection-is-one-line.md"
WRONG, RIGHT = f"docs/adr/{NAME}", f"design-records/{NAME}"


def _project():
    return a_project(CODE, docs_repo="acme/shop-context")


def _draft(path: str, *, where: str = "") -> dict:
    return {"title": "Design record: a connection is one line",
            "objective": f"Write the design record `{path}`{where}.",
            "description": "The decision of last week about what a connection is, with the "
                           "alternative not chosen and why.",
            "done_when": [f"`{path}` states the decision and why."], "out_of_scope": [],
            "related": [], "source_quote": "", "questions": []}


# ── where they live ────────────────────────────────────────────────────────────────────────────

def test_records_in_the_context_repository_are_said_to_be_there_while_the_move_is_half_done():
    """BOTH HALVES AT ONCE: the context repository holds its folder, and the code repository's
    manifest still declares `docs/adr`. The folder is the one switch."""
    home = design_records.home(_project(), docs_path=CONTEXT, code_path=CODE)

    assert (home.place, home.repo, home.folder) == (design_records.IN_CONTEXT,
                                                    "acme/shop-context", "design-records")
    assert "`design-records/`" in home.rule() and "NOT in the code repository" in home.rule()


def test_records_that_did_not_move_are_said_to_be_where_the_manifest_declares_them(tmp_path):
    home = design_records.home(_project(), docs_path=tmp_path, code_path=CODE)

    assert (home.place, home.folder) == (design_records.IN_CODE, "docs/adr")
    assert "`docs/adr/`" in home.rule() and "code repository" in home.rule()


@pytest.mark.parametrize("code", ["", "nowhere"])
def test_what_is_not_known_is_not_claimed(tmp_path, code):
    home = design_records.home(_project(), docs_path=tmp_path,
                               code_path=tmp_path / code if code else "")

    assert home.place == design_records.NOT_KNOWN and home.rule() == ""
    assert home.misplaced(title="ADR: x", objective=f"Write the ADR {WRONG}") == ""


# ── the first draft ────────────────────────────────────────────────────────────────────────────


def _home():
    return design_records.home(_project(), docs_path=CONTEXT, code_path=CODE)


@pytest.mark.parametrize("draft, misplaced", [
    (_draft(WRONG), True),
    (_draft(RIGHT), False),
    # it names its place, and the old one as what it follows
    ({**_draft(RIGHT), "done_when": [f"`{RIGHT}` amends what docs/adr/0002-x.md said."]}, False),
    # a card of code that cites a record by its old path writes none
    ({**_draft(WRONG), "title": "Show the sign-ins", "objective": f"Show them as {WRONG} says.",
      "description": "The page lists them.", "done_when": ["The page lists them."]}, False),
    # a document that is no record
    ({**_draft("docs/runbook.md"), "title": "Runbook", "objective": "Write docs/runbook.md"}, False),
])
def test_only_a_record_written_elsewhere_is_misplaced(draft, misplaced):
    why = _home().misplaced(title=draft["title"], objective=draft["objective"],
                            texts=(draft["description"], *draft["done_when"]))

    assert bool(why) is misplaced, why


# ── the Tech Lead's cards, and the roles' own prompts ──────────────────────────────────────────
