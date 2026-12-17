"""The proof rule is replayed on cards that reached their merge, model-free (proof at the source).

`tools/replay_proofs.py` reads a file of cards and the projects' facts and prints, per card, the
proof the start check would write for each criterion, the "how it ends" line, whether it starts
(and if not which criterion and why), and the merge decision had every gate passed; then the totals
the rule is judged by and every criterion left undecided, verbatim. Neutral cards here: the real
replay is run on a private file and never kept in the repository.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import replay_proofs as tool  # noqa: E402

PROJECTS = {"shop": {"gates": ["test: pytest -q", "lint: ruff check ."], "watch": "deploy-main",
                     "merge_policy": "auto", "docs": ["docs"]}}
CARDS = [
    {"project": "shop", "card": "1", "title": "Refunds", "outcome": "merged",
     "criteria": [{"text": "The refund endpoint returns 404 for an unknown order",
                   "verified_by": ""}],
     "merge": {"tests_changed": True}},
    {"project": "shop", "card": "2", "title": "Write the refunds record", "outcome": "held",
     "held_said": ["PR ready for review: 2 of 2 checked only by reading"],
     "raw": "## Objective\n\nWrite docs/records/refunds.md\n",
     "criteria": [{"text": "docs/records/refunds.md states how a refund is reversed"},
                  {"text": "The record names who may reverse a refund"}]},
    {"project": "shop", "card": "3", "title": "Refunds page", "outcome": "held",
     "held_said": ["PR ready for review"],
     "criteria": [{"text": "The refunds page looks good on a phone"}]},
    {"project": "shop", "card": "4", "title": "Publish the refunds file", "outcome": "held",
     "held_said": ["PR ready for review"],
     "criteria": [{"text": "One trunk run publishes refunds.json as a trunk artifact"}],
     "merge": {"tests_changed": False}},
]


@pytest.fixture
def files(tmp_path):
    cards, projects = tmp_path / "cards.json", tmp_path / "projects.json"
    cards.write_text(json.dumps(CARDS))
    projects.write_text(json.dumps(PROJECTS))
    return cards, projects, tmp_path / "replay.md"


def test_each_card_is_replayed_with_its_proofs_its_ending_its_start_and_its_merge(files):
    cards, projects, out = files

    assert tool.main([str(cards), "--projects", str(projects), "--out", str(out)]) == 0
    said = out.read_text()

    assert "| shop #1 | merged | yes | It merges by itself when the project's tests pass" in said
    assert "| 1 | `reading` | about what the document it delivers holds |" in said
    # a criterion read off its prose as a judgement is a SUSPICION at the door: rehearsed, never
    # refused — it starts, and its merge holds it for the criterion no proof was fixed for
    assert "| shop #3 | held | yes |" in said and "suspected at the door" in said
    assert "held: criterion 1 has no proof fixed before the start (an escape)" in said
    assert "one repair pass: the change adds no test for criteria 1" in said
    assert "NEEDS A FAILING CHECK IN THE PIPELINE" in said


def test_the_totals_say_what_the_rule_is_judged_by(files):
    cards, projects, out = files
    tool.main([str(cards), "--projects", str(projects), "--out", str(out)])
    said = out.read_text()

    assert "Of the 3 held at their merge:" in said
    assert "- merges by itself: 1 (shop #2)" in said
    assert "- stopped at the start: 0" in said
    assert "- held at the merge for another reason: 1 (shop #3)" in said
    assert "after one repair pass that adds the test its change lacked (or the operators are " \
           "told): 1 (shop #4)" in said
    assert "- kept from starting (false holds — must be 0): 0" in said


def test_every_criterion_left_undecided_is_listed_verbatim(files):
    cards, projects, out = files
    tool.main([str(cards), "--projects", str(projects), "--out", str(out)])

    assert ("- shop #3, criterion 1 (asks for a person's judgement): “The refunds page looks good "
            "on a phone”") in out.read_text()


def test_a_card_of_a_project_with_no_facts_is_refused_by_name(files, capsys):
    cards, _projects, _out = files

    assert tool.main([str(cards)]) == 2
    assert "shop" in capsys.readouterr().err


def test_what_happened_at_a_merge_can_be_given_beside_the_cards(files, tmp_path):
    cards, projects, out = files
    merges = tmp_path / "merges.json"
    merges.write_text(json.dumps({"shop#4": {"tests_changed": True}}))

    tool.main([str(cards), "--projects", str(projects), "--merges", str(merges), "--out",
               str(out)])

    assert "- merges by itself: 2 (shop #2, shop #4)" in out.read_text()


def test_a_merged_card_the_rule_would_keep_from_starting_is_counted_as_a_false_hold(tmp_path):
    cards, projects, out = tmp_path / "c.json", tmp_path / "p.json", tmp_path / "r.md"
    cards.write_text(json.dumps([{"project": "shop", "card": "9", "title": "Page",
                                  "outcome": "merged",
                                  "criteria": [{"text": "The page refunds an order",
                                                "verified_by": "gate:e2e"}]}]))
    projects.write_text(json.dumps(PROJECTS))

    tool.main([str(cards), "--projects", str(projects), "--out", str(out)])

    assert "- kept from starting (false holds — must be 0): 1 (shop #9)" in out.read_text()


def test_the_per_criterion_rule_is_replayed_beside_the_per_card_one(tmp_path):
    """Each criterion names its test (2026-12-13): the replay says which criteria have one in the
    evidence, which are named and not there or run by no gate, and which a builder would be asked
    for — and never takes "not in the evidence" for "not there"."""
    criteria = [{"text": "The refund endpoint returns 404", "verified_by": "test"},
                {"text": "The refund is stored", "verified_by": "new test: tests/test_store.py"},
                {"text": "The refund page validates the total", "verified_by": "test"}]
    cards, projects, out = tmp_path / "c.json", tmp_path / "p.json", tmp_path / "r.md"
    projects.write_text(json.dumps(PROJECTS))
    merges = {
        "20": {"tests_changed": True, "tests": ["tests/test_api.py"],
               "named": {"1": ["tests/test_api.py::test_404"], "3": ["web/total.test.ts"]}},
        "21": {"tests_changed": True}, "22": {"tests_changed": False}}
    cards.write_text(json.dumps([{"project": "shop", "card": n, "title": "Refunds",
                                  "outcome": "merged", "criteria": criteria, "merge": m}
                                 for n, m in merges.items()]))

    tool.main([str(cards), "--projects", str(projects), "--out", str(out)])
    said = {line.split(":")[0]: line for line in out.read_text().splitlines()
            if line.startswith("- shop #2")}

    assert "named and there: 1; named, and not there: 2, 3" in said["- shop #20"]
    assert "whether it is there is not in the evidence: 2" in said["- shop #21"]
    assert "no name in the evidence: 1, 3" in said["- shop #21"]
    assert "named, and not there: 2" in said["- shop #22"]
    assert "the builder must name the test of 1, 2, 3" in said["- shop #22"]


def test_a_published_file_is_replayed_by_the_path_the_projects_forge_allows(tmp_path):
    """The same card on a forge that can list a run's artefacts, and on one nobody said can."""
    cards, projects, out = tmp_path / "c.json", tmp_path / "p.json", tmp_path / "r.md"
    cards.write_text(json.dumps([{**CARDS[3], "project": name} for name in ("lists", "shop")]))
    projects.write_text(json.dumps({**PROJECTS, "lists": {**PROJECTS["shop"], "artefacts": True}}))

    tool.main([str(cards), "--projects", str(projects), "--out", str(out)])
    said = out.read_text()

    assert "| 1 | `after-merge: refunds.json` | only that a run publishes a file it names" in said
    assert "| 1 | `test` | NEEDS A FAILING CHECK IN THE PIPELINE" in said
    assert "the factory looks inside it" in said
