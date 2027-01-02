"""A requirement longer than 12,000 characters is quoted whole while the prompt is within its
budget (ADR-0056), and above it the brief names the file as today.

The brief is built the way a pass builds it (`ticket_brief` over an `AgentContext`), with the
product's requirement carried as the material reads it.
"""

from __future__ import annotations

from beeverforge.adapters.agent.base import AgentContext, ProductInReach, ticket_brief
from beeverforge.contracts import AcceptanceCriterion, Ticket
from beeverforge.runtime import product_material as pm
from tests.a_product_with_its_context import DOCS_REPO, REQUIREMENT_PATH

LONG = "Rule 7 of the catalogue applies here. " * 600      # 22,800 characters


def _brief(budget: int | None) -> str:
    card = Ticket(id="BOSS-1", repo="o/r", title="t", objective="o",
                  acceptance_criteria=[AcceptanceCriterion(text="c")], raw="")
    product = ProductInReach(repo=DOCS_REPO, root="/opt/beeverforge-product", commit="a" * 40,
                             requirement="REQ-0011", requirement_path=REQUIREMENT_PATH,
                             requirement_found=True, requirement_long=LONG,
                             requirement_chars=len(LONG))
    return ticket_brief(AgentContext(ticket=card, product=product, prompt_budget=budget), most=None)


def test_a_requirement_past_12000_characters_is_quoted_whole_while_the_prompt_is_within_budget():
    assert len(LONG) > pm.REQUIREMENT_INLINE_MAX
    brief = _brief(160_000)
    assert LONG.strip() in brief
    assert "too long to inline" not in brief


def test_above_the_prompts_budget_the_brief_names_the_file_as_today():
    brief = _brief(10_000)
    assert "Rule 7 of the catalogue" not in brief
    assert "too long to inline" in brief
    assert f"/opt/beeverforge-product/{REQUIREMENT_PATH}" in brief
