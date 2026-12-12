"""The story-sizing and review rules of this repository's own manifest reach the roles that act on
them: the reviewer (through `docs.constraints`) and the planner and executor (through the
brief's guidelines), whole and under the product role's per-convention cut."""

from __future__ import annotations

from pathlib import Path

import yaml

from beeverforge.contracts import Manifest, Ticket
from beeverforge.orchestrator.context import build_context, review_constraints
from beeverforge.product.sizing import CONVENTION_CHARS, read_rules

ROOT = Path(__file__).resolve().parent.parent
GUIDELINES = ROOT / ".beeverforge" / "guidelines"


def _manifest():
    raw = yaml.safe_load((ROOT / ".beeverforge" / "project.yaml").read_text(encoding="utf-8"))
    return Manifest.model_validate(raw)


def test_the_reviewer_is_handed_both_rules():
    text = "\n".join(review_constraints(_manifest(), ROOT, budget=None))
    assert "fixed in the pull request under review" in text
    assert "real conditions" in text


def test_the_planner_and_executor_brief_carries_both_rules():
    ctx = build_context(_manifest(), ROOT, Ticket(id="1", title="t", objective="o", repo="r"))
    named = {d.open_at for d in ctx.documents if d.source == "docs.guidelines"}
    assert named == {".beeverforge/guidelines/stories.md", ".beeverforge/guidelines/review.md"}


def test_the_product_role_reads_each_rule_whole():
    for c in read_rules("core", ROOT, "").conventions:
        assert not c.unread and not c.cut, c.path
    for f in GUIDELINES.glob("*.md"):
        assert len(f.read_text(encoding="utf-8")) < CONVENTION_CHARS
