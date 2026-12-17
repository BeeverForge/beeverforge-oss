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

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.product import cards, design_records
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

def _composed(home, *drafts):
    prompts: list[str] = []
    answers = iter(drafts)

    def draft(prompt: str):
        prompts.append(prompt)
        return next(answers)

    said = cards.compose(draft=draft, judge=None, rubric=cards.load_rubric(),
                         template=cards.load_template(language="en"),
                         conversation="person: write down last week's decision as an ADR",
                         request="write down last week's decision as an ADR", language="en",
                         records=home)
    return said, prompts


def _home():
    return design_records.home(_project(), docs_path=CONTEXT, code_path=CODE)


def test_the_drafter_is_told_where_the_records_live():
    composed, [prompt] = _composed(_home(), _draft(RIGHT))

    assert "`design-records/NNNN-short-title.md`" in prompt and "acme/shop-context" in prompt
    assert composed.ok and RIGHT in composed.card


def test_a_first_draft_that_puts_it_in_the_code_repository_never_reaches_the_person():
    """THE AFTERNOON'S DRAFT: redrafted with the right place, inside the same turn."""
    composed, prompts = _composed(_home(), _draft(WRONG, where=" in the code repository"),
                                  _draft(RIGHT))

    assert len(prompts) == 2 and f"`{RIGHT}`" in prompts[1], prompts[1][-900:]
    assert composed.ok and RIGHT in composed.card and WRONG not in composed.card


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


def test_why_a_draft_was_sent_back_is_said_to_a_person_in_their_language():
    for language, words in (("en", "design record"), ("pt-BR", "registro de design")):
        [said] = cards.review_said([cards._problem("record_misplaced", "x")], None,  # noqa: SLF001
                                   language)
        assert words in said


# ── the Tech Lead's cards, and the roles' own prompts ──────────────────────────────────────────

def test_a_requirements_card_that_puts_its_record_in_the_code_repository_is_written_again():
    fields = {"title": "Record the decision", "objective": "Write the design record of it.",
              "acceptance_criteria": ["The record says why."], "out_of_scope": [],
              "proves_with": ["reading"], "depends_on": [], "needs": [[]],
              "deliverable_path": WRONG}
    asked: list[str] = []
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    def redraft(prompt: str):
        asked.append(prompt)
        return {**fields, "objective": f"Write the design record `{RIGHT}`.",
                "deliverable_path": ""}

    kept, why = cards.vet_issue(
        fields, body_of=lambda f: issue_body(IssueDraft(**f), requirement_path="requirements/1.md",
                                             docs_repo="acme/shop-context", commit=""),
        source="REQ-0001", rubric=cards.load_rubric(), judge=None, redraft=redraft,
        records=_home())

    assert asked and f"`{RIGHT}`" in asked[0], (why, asked)
    assert kept is not None, why
    assert json.dumps(kept).count(WRONG) == 0 and RIGHT in kept["objective"]


class _Asked:
    def __init__(self):
        self.prompts: list[str] = []

    def ask(self, *, sandbox, workspace, prompt, phase):
        from beeverforge.contracts import AgentRunResult

        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary='{"issues": []}')


def test_the_answer_and_the_breakdown_are_both_told(tmp_path):
    """THROUGH THE REAL MODULE: what `_role` hands every role it builds, the Tech Lead's included."""
    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext
    from beeverforge.product.module import ProductModule
    from tests.test_card_maintenance import COMMIT, REQUIREMENTS_DIR, _corpus

    ctx = ProductContext(link=ProductLink(active=True, docs_repo="acme/shop-context", kind="ok",
                                          reason="fine"),
                         corpus=_corpus(), docs_path=str(CONTEXT), docs_commit=COMMIT,
                         requirements_dir=REQUIREMENTS_DIR)
    for author in ("", cards.AUTHOR_TECHLEAD):
        agent = _Asked()
        module = ProductModule(_project(), context=ctx, agent=agent, tracker=SimpleNamespace())
        module._techlead_harness = lambda agent=agent: agent        # noqa: SLF001
        module._board_cards = lambda: []                           # noqa: SLF001
        module._workspace = lambda: (None, None)                   # noqa: SLF001
        role = module._role(author=author)                         # noqa: SLF001
        assert "`design-records/`" in role.records_rule
        role.issues_for(sandbox=None, workspace=None, requirement=ctx.corpus.requirements[0],
                        sources=["acme/shop"])
        assert role.records_rule in agent.prompts[-1], author
        assert role.records_rule in "\n".join(role._agency_section())  # noqa: SLF001
