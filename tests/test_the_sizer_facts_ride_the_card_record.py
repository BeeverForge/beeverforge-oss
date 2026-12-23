"""What the pre-flight sizer judged is on the card's record, as numbers and codes.

The sizer judges every card before it takes the lane, but the card's record kept only the
transition, not what the sizer decided: a reader of the record could not tell a card the sizer
found fit from one it split, or how many paths and criteria it expected, without reading the
card. A `sized` transition now carries `verdict`, `touches_count`, `components`, `criteria_count`
and `from_parent` in its facts, and nothing of the card's or the sizer's text or paths reaches it.
A card the sizer never judged carries none of these keys, and existing readers keep working.
"""

from __future__ import annotations

from pathlib import Path

from beeverforge.lifecycle import story as stories
from tests import the_git_bed
from tests.a_rehearsed_plan import plan_for
from tests.a_sized_card import sized_card

git_bed = the_git_bed.git_bed
ROOT = Path(__file__).resolve().parents[1]
FIVE_KEYS = ("verdict", "touches_count", "components", "criteria_count", "from_parent")


def _verdict(**extra) -> dict:
    return {
        "verdict": "fit",
        "reasons": "SECRET_REASON the change is one cohesive outcome",
        "touches": ["api/routes.py", "outside/stranger.py", "./web/app.ts"],
        "estimated_files": 2,
        "children": [{"title": "SECRET_CHILD_TITLE", "objective": "SECRET_CHILD_OBJECTIVE"}],
        "plan": [dict(step, notes="SECRET_PLAN_NOTE") for step in plan_for(2)],
        "missing": [],
        **extra,
    }


def _said(history) -> str:
    return repr([(r.event, r.why, r.by, r.before, r.after, r.facts) for r in history.rows])


def test_a_sized_card_records_the_five_codes_and_no_sizer_text_or_path(git_bed, tmp_path,
                                                                       monkeypatch):
    result, history, _, _ = sized_card(
        git_bed, tmp_path, monkeypatch, verdict=_verdict(),
        title="SECRET_CARD_TITLE add the thing", criteria=2)

    assert result.verdict == "fit" and result.degraded is None, result
    sized = [r for r in history.rows if r.event == "sized"]
    assert len(sized) == 1, [r.event for r in history.rows]
    facts = sized[0].facts
    assert facts["verdict"] == "fit"
    assert facts["touches_count"] == 3
    assert facts["components"] == ["api", "web"], "only the manifest's component names"
    assert facts["criteria_count"] == 2
    assert "from_parent" in facts and facts["from_parent"] is None

    recorded = _said(history)
    for secret in ("SECRET_REASON", "SECRET_CHILD_TITLE", "SECRET_CHILD_OBJECTIVE",
                   "SECRET_PLAN_NOTE", "SECRET_CARD_TITLE", "the thing is added", "criterion 1",
                   "api/routes.py", "web/app.ts", "outside/stranger.py"):
        assert secret not in recorded, f"{secret!r} reached the card record"
    assert "title" not in facts and "note" not in facts


def test_a_card_never_sized_carries_none_of_the_keys(git_bed, tmp_path, monkeypatch):
    result, history, sizer, _ = sized_card(
        git_bed, tmp_path, monkeypatch, verdict=_verdict(), enabled=False)

    assert result.degraded == "disabled" and sizer.prompts == []
    assert not any(r.event == "sized" for r in history.rows)
    for row in history.rows:
        assert not any(key in row.facts for key in FIVE_KEYS), row.facts


def test_a_split_child_records_its_parents_ref_as_a_code(git_bed, tmp_path, monkeypatch):
    result, history, _, _ = sized_card(
        git_bed, tmp_path, monkeypatch, verdict=_verdict(),
        title="Add a thing [auto-split of #3]", criteria=2)

    assert result.verdict == "fit" and result.degraded is None, result
    [sized] = [r for r in history.rows if r.event == "sized"]
    assert sized.facts["from_parent"] == "#3"
    assert "Add a thing" not in _said(history)


def test_existing_readers_keep_working_over_the_new_facts(git_bed, tmp_path, monkeypatch):
    _, history, _, _ = sized_card(git_bed, tmp_path, monkeypatch, verdict=_verdict(),
                                  criteria=2)

    told = stories.story(history, card="7")
    account = stories.account(history, card="7")

    assert told.card == "7" and isinstance(account, str)
    assert stories.told({"7": history}, project="books").startswith("# What happened")


def test_the_new_fact_keys_are_documented_as_additive():
    text = (ROOT / "docs/reference/metrics.md").read_text(encoding="utf-8")
    assert "additive" in text.lower()
    for key in (*FIVE_KEYS, "size", "expected_turns"):
        assert key in text, f"{key} is not documented in the metrics reference"


def test_the_operations_page_does_not_say_a_split_child_is_never_sized():
    text = (ROOT / "docs/operations.md").read_text(encoding="utf-8")
    assert "a split child or one born ready" not in text
    assert "A card the sizer never judged" in text
