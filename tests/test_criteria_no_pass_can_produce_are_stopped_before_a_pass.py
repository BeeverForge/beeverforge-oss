"""A card whose acceptance criterion asks for something no pass can produce — a live factory lane,
a manual run, a result recorded in the PR or card, a person's check — is held before sizing or
splitting, naming the criterion and asking for a test CI runs. Even in shadow; a project may turn
the check off. A ready verdict already recorded is not judged again."""
from __future__ import annotations

import pytest

from beeverforge.orchestrator import unmeetable
from beeverforge.testing.local_flow import run_flow

_BODY = ("## Objective\n\nExport the list.\n\n## Acceptance criteria\n\n"
         "- The export matches one run on a live factory lane.\n")


@pytest.mark.parametrize("text, why", [
    ("One manual run confirms the export.", "a manual run"),
    ("The export matches one run on a live factory lane.", "a live run"),
    ("The export was tried on a real deployment.", "a live run"),
    ("The report is recorded in the PR description.", "a result recorded in the PR or card"),
    ("A person checks the spreadsheet.", "a person's check"),
    ("The result is confirmed by a person.", "a person's check"),
])
def test_the_shapes_no_pass_can_produce(text, why):
    assert unmeetable.unmeetable(text) == why


@pytest.mark.parametrize("text", [
    "",
    None,
    7,
    "The report names which lane ran it.",
    "The export matches the fixture's totals.",
    "tests/test_export.py proves the export.",
])
def test_what_a_pass_can_prove_is_not_refused(text):
    assert unmeetable.unmeetable(text) is None


def test_the_card_is_held_before_sizing_and_names_the_criterion_and_the_fix():
    run = run_flow(seed_title="Export the list", seed_body=_BODY,
                   sizer=lambda number, title, body: {"verdict": "fit", "reasons": "small"})

    assert [v for _, _, v, _ in run.trace] == ["not_ready"], run.trace
    said = run.trace[0][3]
    assert "criterion 1 asks for a live run" in said
    assert "write the condition as a test CI runs (stories.md)" in said
    assert run.sizer_calls == [], "sizing is never paid for a criterion no pass can produce"
    assert len(run.tracker._tickets) == 1 and run.tracker.children_of("#101") == []


def _split_sizer(child_criteria):
    def sizer(number, title, body):
        return {"verdict": "split", "reasons": "too large",
                "children": [
                    {"title": "part 1", "objective": "o", "criteria": child_criteria},
                    {"title": "part 2", "objective": "o", "criteria": ["the export works"]},
                ]}
    return sizer


def test_a_split_child_with_such_a_criterion_is_refused_and_no_child_is_created():
    run = run_flow(seed_title="Export the list",
                   sizer=_split_sizer(["The report is recorded in the PR description."]))

    assert [v for _, _, v, _ in run.trace] == ["refused"], run.trace
    said = run.trace[0][3]
    assert "recorded in the PR or card" in said
    assert "write the condition as a test CI runs" in said
    assert run.tracker.children_of("#101") == [] and len(run.tracker._tickets) == 1
    assert run.tracker._tickets["101"]["open"] is True
    assert run.tracker._tickets["101"]["column"] == "TO-DO", "the board is unchanged"


def test_the_manifest_switch_skips_the_check_and_nothing_else():
    run = run_flow(seed_title="Export the list", seed_body=_BODY,
                   sizer=_split_sizer(["the export works"]),
                   manifest_extra="  unmeetable_criteria: off\n")

    assert len(run.tracker.children_of("#101")) == 2, run.trace
    assert run.sizer_calls, "the card was still sized and split"


def test_a_card_whose_criterion_names_a_test_ci_runs_goes_through_unchanged():
    body = ("## Objective\n\nExport the list.\n\n## Acceptance criteria\n\n"
            "- tests/test_export.py proves the export matches the fixture totals.\n")
    run = run_flow(seed_title="Export the list", seed_body=body,
                   sizer=lambda number, title, body: {"verdict": "fit", "reasons": "small"})

    assert [v for _, _, v, _ in run.trace] == ["fit"], run.trace
    assert run.sizer_calls == ["Export the list"]


def test_the_manifest_reads_both_spellings_of_the_switch():
    from beeverforge.contracts.manifest import Manifest

    assert Manifest().preflight.unmeetable_criteria == "on"
    assert Manifest(preflight={"unmeetable_criteria": "off"}).preflight.unmeetable_criteria \
        == "off"
    assert Manifest(preflight={"unmeetable_criteria": False}).preflight.unmeetable_criteria \
        == "off"
