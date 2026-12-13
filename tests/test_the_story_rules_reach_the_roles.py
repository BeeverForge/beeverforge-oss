"""The story-sizing and review rules of this repository's own manifest reach the roles that act on
them: the planner and executor (through the brief's guidelines), whole and under the product role's per-convention cut."""

from __future__ import annotations

from pathlib import Path

import yaml

from beeverforge.contracts import Manifest, Ticket
from beeverforge.orchestrator.context import build_context
from beeverforge.product.sizing import CONVENTION_CHARS, read_rules

ROOT = Path(__file__).resolve().parent.parent
GUIDELINES = ROOT / ".beeverforge" / "guidelines"
LOCAL_FLOW = "beeverforge/testing/local_flow.py"
CONTRACT_TESTS = (
    "tests/test_every_forge_yields_the_same_change_request_and_release_fields.py",
    "tests/test_every_tracker_yields_the_same_work_item_fields.py",
)


def _manifest():
    raw = yaml.safe_load((ROOT / ".beeverforge" / "project.yaml").read_text(encoding="utf-8"))
    return Manifest.model_validate(raw)


def test_the_planner_and_executor_brief_carries_both_rules():
    ctx = build_context(_manifest(), ROOT, Ticket(id="1", title="t", objective="o", repo="r"))
    named = {d.open_at for d in ctx.documents if d.source == "docs.guidelines"}
    assert named == {".beeverforge/guidelines/stories.md", ".beeverforge/guidelines/review.md"}


def test_the_product_role_reads_each_rule_whole():
    rules = read_rules("core", ROOT, "")
    assert not rules.gates_unread
    assert {c.path for c in rules.conventions} == {
        ".beeverforge/guidelines/stories.md", ".beeverforge/guidelines/review.md"}
    for c in rules.conventions:
        assert not c.unread and not c.cut, c.path
    for f in GUIDELINES.glob("*.md"):
        assert len(f.read_text(encoding="utf-8")) < CONVENTION_CHARS


def test_the_product_role_still_lists_this_repositorys_adrs():
    rules = read_rules("core", ROOT, "")
    assert len(rules.adrs) > 10
    assert "docs/adr/0002-task-sizing-and-execution-budget.md" in {a.path for a in rules.adrs}
    assert rules.adrs_from.startswith("no `docs.constraints` declared")


def test_the_real_conditions_are_a_test_ci_runs_never_a_live_run():
    """A criterion asking for a run on a live lane parks every card for a person: no agent can
    produce one. The rule asks for a test CI runs, real only where the change touches it, and
    names the shared pieces that test uses."""
    stories = (GUIDELINES / "stories.md").read_text(encoding="utf-8")
    # CONTRIBUTING.md is wrapped at 100 columns: a phrase may break across lines.
    contributing = " ".join((ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8").split())
    for text in (stories, contributing):
        assert "real install" not in text
        assert "real conditions, proven by a test CI runs" in text
        assert "never asks for a manual run" in text
        assert "where the change touches it" in text
    assert "Follow-ups obey these rules too." in stories
    assert f"`{LOCAL_FLOW}`" in stories
    for path in (LOCAL_FLOW, *CONTRACT_TESTS):
        assert f"`{path}`" in contributing, path
        assert (ROOT / path).is_file(), path
