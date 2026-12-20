"""A card whose acceptance criterion asks for something no pass can produce — a live factory lane,
a manual run, a result recorded in the PR or card, a person's check — is held before sizing or
splitting, naming the criterion and asking for a test CI runs. Even in shadow; a project may turn
the check off. A ready verdict already recorded is not judged again."""
from __future__ import annotations

import pytest

from beeverforge.contracts import JobState
from beeverforge.orchestrator import unmeetable
from beeverforge.testing.local_flow import run_flow

#: the criterion the issue was opened for: a run on a real lane, recorded in the pull request
_CRITERION = ("One run on a real factory lane with the real gate passes. The run is recorded in "
              "the PR description.")
_BODY = f"## Objective\n\nExport the list.\n\n## Acceptance criteria\n\n- {_CRITERION}\n"


@pytest.mark.parametrize("text, why", [
    ("One manual run confirms the export.", "a manual run"),
    ("The export is checked manually.", "a manual run"),
    ("A developer manually verifies the export.", "a manual run"),
    ("Manual verification of the export is done.", "a manual run"),
    ("The export matches one run on a live factory lane.", "a live run"),
    ("The export was tried on a real deployment.", "a live run"),
    ("A card over the rule, run through the local factory, is split.", "a live run"),
    ("A live-lane run shows the result.", "a live run"),
    ("It takes one real deployment run.", "a live run"),
    (_CRITERION, "a live run"),
    ("The report is recorded in the PR description.", "a result recorded in the PR or card"),
    ("The run is recorded in the PR.", "a result recorded in the PR or card"),
    ("The result is reported on the card.", "a result recorded in the PR or card"),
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
    # a lane, a deployment and an instance are named by cards a test proves
    "Two cards that run in one lane wait for each other.",
    "The test runs against a fresh instance of the database.",
    "The migration runs against a real instance of Postgres in CI.",
    "The page shows that a live deployment is required.",
    "tests/test_flow.py runs the card through the local factory.",
    # what is said NOT to be needed asks for nothing
    "n/a because no live deployment is touched",
    "Failure paths: n/a because only a run on a live lane could break it",
    "The export never runs against a live instance.",
    "No manual run is needed.",
    "The change does not need a run on a live lane.",
    "The failure is not recorded in the PR.",
    # a manual state or a manual control is not a manual run
    "Orders above the limit go to manual review.",
    "The manual check-in button records the time.",
    # what the factory does is not what a person must do to prove the change
    "A person checks the box and the total updates.",
    "A refused clone is reported on the card.",
    "A run that fails is reported on the card.",
    "The review verdict is reported in the PR description.",
    "When a person confirms the staged card, it is filed.",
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
    assert f'It reads: "{_CRITERION}"' in said, "the criterion is quoted"
    assert run.sizer_calls == [], "sizing is never paid for a criterion no pass can produce"
    assert len(run.tracker._tickets) == 1 and run.tracker.children_of("#101") == []
    # out of the queue, in the backlog the card goes back to awaiting refinement (`_return_unready`
    # → `endings.route`), which this board names by the state its backlog column maps from
    assert run.tracker._tickets["101"]["column"] == JobState.SKIPPED.value
    assert run.tracker.items_in_status("TO-DO") == []
    assert [ref for ref, body in run.tracker.comments if "asks for a live run" in body], \
        "the reason is said on the card"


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


def _split_into(first: dict):
    def sizer(number, title, body):
        return {"verdict": "split", "reasons": "too large",
                "children": [{"title": "part 1", "objective": "o", **first},
                             {"title": "part 2", "objective": "o",
                              "criteria": ["the export works"]}]}
    return sizer


def test_a_childs_entry_is_numbered_within_its_own_list():
    run = run_flow(seed_title="Export the list", sizer=_split_into({
        "criteria": ["the export works"],
        "failure_paths": ["a refused write is said", "One manual run confirms it."]}))

    assert [v for _, _, v, _ in run.trace] == ["refused"], run.trace
    assert "'part 1' — `failure_paths` entry 2 asks for a manual run" in run.trace[0][3]


def test_a_childs_release_note_is_checked_for_a_criterion_no_pass_can_produce():
    run = run_flow(seed_title="Export the list", sizer=_split_into({
        "criteria": ["the export works"],
        "release_note": "The report is recorded in the PR description."}))

    assert [v for _, _, v, _ in run.trace] == ["refused"], run.trace
    assert "`release_note` entry 1 asks for a result recorded in the PR or card" in run.trace[0][3]
    assert run.tracker.children_of("#101") == []


def test_a_child_that_says_what_does_not_apply_is_created():
    run = run_flow(seed_title="Export the list", sizer=_split_into({
        "criteria": ["the export works"],
        "upgrade": "n/a because no live deployment holds data of it",
        "real_conditions": "n/a because only a run on a live lane could differ"}))

    assert len(run.tracker.children_of("#101")) == 2, run.trace


def test_the_switch_turns_the_splits_check_off_too():
    run = run_flow(seed_title="Export the list",
                   sizer=_split_sizer(["The report is recorded in the PR description."]),
                   manifest_extra="  unmeetable_criteria: off\n")

    assert len(run.tracker.children_of("#101")) == 2, run.trace
    assert "refused" not in [v for _, _, v, _ in run.trace], run.trace


def test_the_split_reads_the_switch_on_the_workers_own_checkout():
    run = run_flow(seed_title="Export the list",
                   sizer=_split_sizer(["The report is recorded in the PR description."]),
                   manifest_extra="  unmeetable_criteria: off\n",
                   registered_repo_path="/work/testbed")

    assert len(run.tracker.children_of("#101")) == 2, run.trace
    assert "refused" not in [v for _, _, v, _ in run.trace], run.trace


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
    assert Manifest(preflight={"unmeetable_criteria": "on"}).preflight.unmeetable_criteria \
        == "on"
    assert Manifest(preflight={"unmeetable_criteria": True}).preflight.unmeetable_criteria \
        == "on"
    assert Manifest(preflight={"unmeetable_criteria": "off"}).preflight.unmeetable_criteria \
        == "off"
    assert Manifest(preflight={"unmeetable_criteria": False}).preflight.unmeetable_criteria \
        == "off"
