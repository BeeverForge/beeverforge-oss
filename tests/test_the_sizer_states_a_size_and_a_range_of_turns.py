"""The pre-flight sizer states a size bucket and an expected range of turns.

A card started with no first estimate: the sizer said whether it fit one job or had to be split,
not how large it believed the card was. Its verdict now carries `size` (`xs`, `s`, `m`, `l`,
defined in `sizer.md` as shares of the project's `effort_budget_turns`, with one worked example
per bucket) and `expected_turns` (`low` and `high`, whole agent turns). The verdict is parsed
defensively: a missing or malformed value is recorded as absent — never defaulted to `m` — and a
refused value is logged with why. Only numbers and codes reach the card's record.
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent import registry
from beeverforge.contracts import AcceptanceCriterion, AgentRunResult, Manifest, Ticket
from beeverforge.runtime import rehearsal
from beeverforge.runtime.temporal.activities import _parse_verdict
from beeverforge.runtime.temporal.io import PreflightVerdict
from tests import the_git_bed
from tests.a_rehearsed_plan import plan_for
from tests.a_sized_card import sized_card

git_bed = the_git_bed.git_bed
ROOT = Path(__file__).resolve().parents[1]
SIZER_MD = ROOT / "beeverforge/org_defaults/roles/sizer.md"
EVERY_HARNESS = sorted(registry.HARNESSES)


def _verdict(**extra) -> dict:
    return {
        "verdict": "fit",
        "reasons": "SECRET_REASON one outcome",
        "touches": ["api/routes.py"],
        "plan": plan_for(1),
        "missing": [],
        **extra,
    }


def _said(history) -> str:
    return repr([(r.event, r.why, r.by, r.facts) for r in history.rows])


# ── the role prompt: buckets against the effort budget ──────────────────────────────────────

def test_the_sizer_defines_the_four_buckets_against_the_effort_budget_with_an_example_each():
    text = SIZER_MD.read_text(encoding="utf-8")

    assert "effort_budget_turns" in text
    for span in ("under 10%", "10%–25%", "25%–50%", "above 50%"):
        assert span in text, f"the bucket boundary {span!r} is not defined"
    for bucket in ("xs", "s", "m", "l"):
        line = next((row for row in text.splitlines()
                     if row.strip().startswith(f"- `{bucket}`")), "")
        assert line, f"no bucket row for {bucket}"
        assert "Example" in line and "expected_turns" in line
        assert "low" in line and "high" in line
    assert '"size": "xs" | "s" | "m" | "l"' in text
    assert '"expected_turns": {"low": <N>, "high": <N>}' in text


# ── the budget reaches the sizer on every harness ───────────────────────────────────────────

def _card() -> Ticket:
    return Ticket(id="#7", title="Add a thing", repo="o/app", objective="add the thing",
                  acceptance_criteria=[AcceptanceCriterion(text="the thing is there")])


def _sized_by(harness: str, root: Path, manifest: Manifest, monkeypatch) -> str:
    asked: list[str] = []

    def answer(self, sandbox=None, workspace=None, prompt="", phase="", **kw):
        asked.append(prompt)
        return AgentRunResult(ok=True, summary="{}")

    project = SimpleNamespace(name="books", harness=harness, model=None, language=None)
    built = registry.build_techlead(project)
    door = "_invoke" if harness == "claude_code" else "ask"
    monkeypatch.setattr(type(getattr(built, "agent", built)), door, answer)
    rehearsal.ask(project, _card(), checkout=root, manifest=manifest)
    assert len(asked) == 1, "the sizing is one call"
    return asked[0]


@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_the_projects_effort_budget_reaches_the_sizer_prompt_on_every_harness(harness, tmp_path,
                                                                             monkeypatch):
    prompt = _sized_by(harness, tmp_path,
                       Manifest(validate={"test": "true"}, effort_budget_turns=600), monkeypatch)

    assert "effort_budget_turns" in prompt and "600" in prompt
    assert "under 10%" in prompt and "expected_turns" in prompt


# ── parsing the verdict defensively ─────────────────────────────────────────────────────────

def test_a_verdict_with_a_valid_size_and_range_is_parsed():
    got = _parse_verdict('```json\n{"verdict": "fit", "size": "m", '
                         '"expected_turns": {"low": 40, "high": 180}}\n```')

    assert got is not None and got.size == "m"
    assert got.expected_turns == {"low": 40, "high": 180}


def test_a_verdict_without_size_or_range_records_them_absent():
    got = _parse_verdict('```json\n{"verdict": "fit"}\n```')

    assert got is not None and got.size is None and got.expected_turns is None
    assert PreflightVerdict().size is None and PreflightVerdict().expected_turns is None


def test_an_absent_size_is_never_reported_as_m():
    got = _parse_verdict('```json\n{"verdict": "fit"}\n```')

    assert got is not None and got.size != "m" and got.size is None


def test_an_unknown_bucket_is_absent_and_says_why(caplog):
    with caplog.at_level(logging.WARNING):
        got = _parse_verdict('```json\n{"verdict": "fit", "size": "xl", '
                             '"expected_turns": {"low": 10, "high": 90}}\n```')

    assert got is not None and got.size is None
    assert got.expected_turns == {"low": 10, "high": 90}, "a valid range beside it still stands"
    assert "BEEVERFORGE_SIZER_SIZE_REFUSED" in caplog.text and "xl" in caplog.text


def test_turns_with_low_above_high_are_absent_and_say_why(caplog):
    with caplog.at_level(logging.WARNING):
        got = _parse_verdict('```json\n{"verdict": "fit", "size": "s", '
                             '"expected_turns": {"low": 90, "high": 10}}\n```')

    assert got is not None and got.expected_turns is None
    assert got.size == "s", "a valid bucket beside it still stands"
    assert "BEEVERFORGE_SIZER_TURNS_REFUSED" in caplog.text
    assert "low" in caplog.text and "high" in caplog.text


@pytest.mark.parametrize("turns", ["12-30", {"low": "5", "high": 9}, {"low": 5},
                                   {"low": True, "high": 9}, {"low": 0, "high": 5},
                                   {"low": -5, "high": 9}, {"low": 5, "high": 5.5},
                                   {"low": 5, "high": 100_001}])
def test_malformed_turns_are_absent_and_say_why(turns, caplog):
    import json

    payload = json.dumps({"verdict": "fit", "expected_turns": turns})
    with caplog.at_level(logging.WARNING):
        got = _parse_verdict(f"```json\n{payload}\n```")

    assert got is not None and got.expected_turns is None
    assert "BEEVERFORGE_SIZER_TURNS_REFUSED" in caplog.text


# ── the record carries the values, and only numbers and codes ──────────────────────────────

def test_the_record_carries_a_valid_size_and_range_and_no_sizer_text(git_bed, tmp_path,
                                                                      monkeypatch):
    result, history, _, _ = sized_card(
        git_bed, tmp_path, monkeypatch,
        verdict=_verdict(size="s", expected_turns={"low": 12, "high": 60}))

    assert result.verdict == "fit" and result.degraded is None, result
    [sized] = [r for r in history.rows if r.event == "sized"]
    assert sized.facts["size"] == "s"
    assert sized.facts["expected_turns"] == {"low": 12, "high": 60}
    assert all(isinstance(n, int) and not isinstance(n, bool)
               for n in sized.facts["expected_turns"].values())
    assert "SECRET_REASON" not in _said(history)
    assert "api/routes.py" not in _said(history)


def test_the_record_carries_no_size_when_the_verdict_gave_none(git_bed, tmp_path, monkeypatch):
    _, history, _, _ = sized_card(git_bed, tmp_path, monkeypatch, verdict=_verdict())

    [sized] = [r for r in history.rows if r.event == "sized"]
    assert "size" not in sized.facts and sized.facts.get("size") != "m"
    assert "expected_turns" not in sized.facts


def test_the_record_drops_a_refused_bucket_and_range_and_logs_why(git_bed, tmp_path, monkeypatch,
                                                                  caplog):
    with caplog.at_level(logging.WARNING):
        result, history, _, _ = sized_card(
            git_bed, tmp_path, monkeypatch,
            verdict=_verdict(size="xl", expected_turns={"low": 90, "high": 10}))

    assert result.verdict == "fit" and result.degraded is None, result
    [sized] = [r for r in history.rows if r.event == "sized"]
    assert "size" not in sized.facts and "expected_turns" not in sized.facts
    assert "BEEVERFORGE_SIZER_SIZE_REFUSED" in caplog.text
    assert "BEEVERFORGE_SIZER_TURNS_REFUSED" in caplog.text
