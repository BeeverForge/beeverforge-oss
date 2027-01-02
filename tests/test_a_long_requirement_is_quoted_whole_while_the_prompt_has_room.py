"""A requirement longer than 12,000 characters is quoted whole while the prompt is within its
budget (ADR-0056), and named by its path above it, as before.

The requirement was carried inline up to `REQUIREMENT_INLINE_MAX` (12,000 characters), a ceiling
nobody measured, while the brief it goes into is far from the one budget a prompt has.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.agent.base import (
    AgentContext,
    CardComment,
    InlinedDocument,
    ProductInReach,
    ticket_brief,
    with_the_requirement_that_fits,
)
from beeverforge.contracts import AcceptanceCriterion, Ticket
from beeverforge.orchestrator.context import ENV_VAR_PROMPT_BUDGET
from beeverforge.runtime import product_material as pm
from tests.a_product_with_its_context import DOCS_REPO, REQUIREMENT_PATH

LONG = "Rule 7 of the catalogue applies here. " * 600      # 22,800 characters


def _card() -> Ticket:
    return Ticket(id="BOSS-1", repo="o/r", title="t", objective="o",
                  acceptance_criteria=[AcceptanceCriterion(text="c")], raw="")


def _product(text: str = "") -> ProductInReach:
    return ProductInReach(repo=DOCS_REPO, root="/opt/beeverforge-product", commit="a" * 40,
                          requirement="REQ-0011", requirement_path=REQUIREMENT_PATH,
                          requirement_found=True, requirement_long=text,
                          requirement_chars=len(text))


def _brief(budget: int | None) -> str:
    context = AgentContext(ticket=_card(), product=_product(LONG), prompt_budget=budget)
    return ticket_brief(context, most=None)


def test_a_requirement_past_the_old_ceiling_is_quoted_whole_while_the_prompt_is_within_budget():
    assert len(LONG) > pm.REQUIREMENT_INLINE_MAX
    brief = _brief(160_000)
    assert LONG.strip() in brief
    assert "too long to inline" not in brief


def test_above_the_budget_the_brief_names_the_file_as_today():
    brief = _brief(10_000)
    assert "Rule 7 of the catalogue" not in brief
    assert "too long to inline" in brief and f"/opt/beeverforge-product/{REQUIREMENT_PATH}" in brief


def test_with_no_budget_the_old_ceiling_stands():
    brief = _brief(None)
    assert "Rule 7 of the catalogue" not in brief and "too long to inline" in brief


def test_the_material_keeps_a_long_requirement_for_the_brief_to_decide(tmp_path, monkeypatch):
    root = tmp_path / "lent"
    (root / REQUIREMENT_PATH).parent.mkdir(parents=True)
    (root / REQUIREMENT_PATH).write_text(LONG)
    material = pm.ProductMaterial(docs_repo=DOCS_REPO, requirement_path=REQUIREMENT_PATH)

    pm._read_requirement(material, root, 11)

    assert (material.requirement_text, material.requirement_long) == ("", LONG)
    assert material.for_the_brief().requirement_long == LONG

    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, "5000")
    pm._read_requirement(material, root, 11)
    assert (material.requirement_text, material.requirement_long) == ("", "")
    assert material.requirement_chars == len(LONG)

    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, "off")
    pm._read_requirement(material, root, 11)
    assert (material.requirement_text, material.requirement_long) == ("", "")


@pytest.mark.parametrize("budget", ["junk"])
def test_a_budget_that_cannot_be_read_leaves_the_old_ceiling(tmp_path, monkeypatch, caplog, budget):
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, budget)
    assert pm._inline_or_long(LONG) == ("", "")
    assert "BEEVERFORGE_ROOM_UNREAD" in caplog.text


def test_a_real_context_carries_the_long_requirement_to_the_brief_undecided(tmp_path):
    from beeverforge.contracts import Manifest
    from beeverforge.orchestrator.context import build_context

    context = build_context(Manifest(docs={}), tmp_path, _card(), product=_product(LONG))
    context = context.model_copy(update={"prompt_budget": 160_000})

    assert context.product.requirement_long == LONG
    assert LONG.strip() in ticket_brief(context, most=None)


def test_the_failure_log_and_the_plan_of_this_pass_are_counted_before_the_requirement_is_inlined():
    context = AgentContext(ticket=_card(), product=_product(LONG), prompt_budget=40_000,
                           plan="p" * 10)
    assert LONG.strip() in ticket_brief(context, most=None)

    assert LONG.strip() not in ticket_brief(context, most=None, failures="f" * 30_000)
    heavy = context.model_copy(update={"plan": "p" * 30_000})
    brief = ticket_brief(heavy, most=None)
    assert "Rule 7 of the catalogue" not in brief and "too long to inline" in brief


def _document(path: str, *, pinned: bool = False, cited: bool = False) -> InlinedDocument:
    text = f"words of {path} " + "d" * 30_000
    return InlinedDocument(source="docs.guidelines", path=path, open_at=None if pinned else path,
                           text=text, chars_on_disk=len(text), cited=cited)


def test_a_document_that_can_be_left_out_gives_way_to_the_requirement_and_is_named():
    context = AgentContext(ticket=_card(), product=_product(), prompt_budget=40_000,
                           documents=[_document("docs/style.md")])
    assert "words of docs/style.md" in ticket_brief(context, most=None)     # it fits by itself

    brief = ticket_brief(context.model_copy(update={"product": _product(LONG)}), most=None)

    assert LONG.strip() in brief and len(brief.encode()) <= 40_000
    assert "words of docs/style.md" not in brief and "docs/style.md" in brief


@pytest.mark.parametrize("kind", ["pinned", "cited"])
def test_a_document_nothing_may_leave_out_is_counted_before_the_requirement(kind):
    context = AgentContext(ticket=_card(), product=_product(LONG), prompt_budget=40_000,
                           documents=[_document("docs/law.md", **{kind: True})])

    brief = ticket_brief(context, most=None)

    assert "words of docs/law.md" in brief and len(brief.encode()) <= 40_000
    assert "Rule 7 of the catalogue" not in brief and "too long to inline" in brief
    # with room for both, both are in it
    roomy = ticket_brief(context.model_copy(update={"prompt_budget": 70_000}), most=None)
    assert "words of docs/law.md" in roomy and LONG.strip() in roomy


def test_an_instruction_on_the_card_is_handed_whole_before_the_requirement_is():
    """The agent can open the requirement at its path, and not the end of an instruction."""
    asked = "do this " + "i" * 20_000 + " and no more"
    said = [CardComment(author="ana", at="2027-01-01T08:00:00+00:00", text=asked,
                        standing="requester")]
    context = AgentContext(ticket=_card(), product=_product(LONG), prompt_budget=40_000,
                           said_since=said)
    brief = ticket_brief(context, most=None)
    assert asked in brief and "too long to inline" in brief

    for budget in range(44_000, 52_000, 100):        # never one at the cost of the other's end
        brief = ticket_brief(context.model_copy(update={"prompt_budget": budget}), most=None)
        assert asked in brief and len(brief.encode()) <= budget
    assert LONG.strip() in brief

    # and where the prompt travels as one argument, the room is the instruction's first
    roomy = context.model_copy(update={"prompt_budget": 160_000})
    past = len(asked) - 3_000
    for most in (past, len(LONG), len(LONG) + past - 1):
        brief = ticket_brief(roomy, most=most)
        assert asked in brief and "too long to inline" in brief
    brief = ticket_brief(roomy, most=len(LONG) + past)
    assert asked in brief and LONG.strip() in brief


def test_a_prompt_that_must_fit_one_argument_names_the_file_and_pays_first_from_the_room():
    context = AgentContext(ticket=_card(), product=_product(LONG), prompt_budget=160_000)
    whole = len(LONG.encode())

    named, most = with_the_requirement_that_fits(context, most=whole - 1)
    assert named.product.requirement_text == "" and most == whole - 1

    inline, most = with_the_requirement_that_fits(context, most=whole + 500)
    assert inline.product.requirement_text == LONG and most == 500

    named, most = with_the_requirement_that_fits(context, most=-1)
    assert named.product.requirement_text == ""
    assert "too long to inline" in ticket_brief(context, most=0)
