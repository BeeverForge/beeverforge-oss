"""Outside the product role, what a fixed bound leaves out is said where the rest is read (#1298).

No bound moved. Each test fills one past its number and reads what is handed on: the text, the
note, or, where nothing is acted on, the log line that names the bound.
"""
from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest

from beeverforge import box_prove
from beeverforge.actions import catalog
from beeverforge.contracts import AcceptanceCheck, ReviewResult, decision
from beeverforge.contracts.run import SETUP_REPAIR_FILES, SetupRepair, ValidationResult
from beeverforge.knowledge import gather
from beeverforge.memory import store, transcript
from beeverforge.onboarding import move_records
from beeverforge.orchestrator import base_red_hold, machine
from beeverforge.review import plan, verdict
from beeverforge.runtime import (
    ci_park,
    endings,
    failure_evidence,
    later_deploy,
    rehearsal,
    test_evidence,
)
from beeverforge.runtime.temporal import activities
from beeverforge.techlead import diagnosis
from beeverforge.util.cut import last_lines, line_of

LONG = "word " * 2000


def test_a_line_that_was_cut_is_not_cut_again():
    once = line_of(LONG, 400, "this note")

    assert once.endswith("characters in total, the first 400 shown.]") and "\n" not in once
    assert line_of(once, 400, "this note") == once == line_of(once, 1200, "this note")
    assert line_of("short", 400, "this note") == "short"
    assert "first 100 shown" in line_of(once, 100, "this note")


def test_the_last_lines_of_an_output_say_how_many_are_above_them():
    out = "\n".join(f"line {n}" for n in range(100))

    said = last_lines(out, 40).splitlines()

    assert said[0] == "[... 61 earlier lines were cut here: the last 39 are shown.]"
    assert said[1:] == out.splitlines()[-39:] and len(said) == 40
    assert last_lines("one\ntwo\n", 40) == "one\ntwo"


def test_a_decision_and_a_hand_off_say_which_of_their_texts_were_cut():
    asked = decision.parse_decision(json.dumps(
        {"question": "Which?", "context": "c" * 4001, "options": [{"label": "a"}, {"label": "b"}]}))
    handed = decision.parse_handoff(json.dumps(
        {"headline": "h", "correction": "x" * 801, "recommendation": "y" * 900, "why": "z"}))

    assert "this context was cut here: 4,001 characters" in asked.context
    assert "this correction was cut here: 801 characters" in handed.correction
    assert "this recommendation was cut here: 900 characters" in handed.recommendation
    assert handed.why == "z"


def test_a_diagnosis_is_told_it_read_the_start_of_a_long_card():
    card = SimpleNamespace(title="T", body="b" * 5000)

    said = diagnosis._ticket_text("1", "#1", tracker=SimpleNamespace(get_ticket=lambda _: card))

    assert "the card's text was cut here: 5,000 characters in total, the first 2,000" in said


def test_a_long_line_of_a_gate_in_a_park_note_ends_in_a_mark_and_is_still_matched():
    name = "tests/test_totals.py::test_" + "a" * 200
    gate = ValidationResult(name="test", command="pytest", exit_code=1, passed=False,
                            output_tail=f"FAILED {name}")

    [line] = machine._gate_tail(gate)

    assert line.endswith("…") and len(line) == machine._GATE_LINE_CHARS
    assert base_red_hold._named_in(line, name)


def test_a_hold_that_is_full_says_there_may_be_more():
    hold = base_red_hold.Hold(reds=tuple(
        base_red_hold.Red("test", f"t{n}", "abc", "2026-01-01")
        for n in range(base_red_hold._MAX_TESTS)), earlier=("#1",))

    assert "a hold lists at most 200; there may be more" in hold.text()


def test_a_setup_repair_says_how_many_files_it_does_not_name():
    repair = SetupRepair(command="make setup", more=5,
                         changed=[f"f{n}" for n in range(SETUP_REPAIR_FILES)])

    assert "and 5 more (only 20 are named)" in repair.said()
    assert "and 5 more" in repair.said_undone()


def test_why_a_criterion_was_not_judged_says_it_was_cut():
    assert "this reason was cut here" in verdict._said({"evidence": LONG})
    # … and it is still said after the projection the gate reads
    review = ReviewResult(decision="approved", score=90, summary="read", acceptance=[
        AcceptanceCheck(criterion="1. it exports", status="unknown", evidence=LONG)])
    kept = verdict.of_result(SimpleNamespace(review=review, validations=[],
                                             added_suppressions=[]))["acceptance"][0]
    assert verdict._said(kept).count("this reason was cut here") == 1


def test_a_gates_lines_trimmed_to_the_room_still_end_in_the_mark():
    test = "tests/test_the_export.py::test_" + "a_long_name_" * 9
    tail = "\n".join([f"FAILED {test}", *("w" * 300 for _ in range(4))])
    lines = machine._gate_tail(ValidationResult(name="test", command="t", passed=False,
                                                exit_code=1, duration_s=1, output_tail=tail))

    assert sum(len(ln) for ln in lines) <= machine._GATE_TAIL_CHARS
    assert all(ln.endswith("…") for ln in lines)
    assert base_red_hold._named_in(lines[0], test)


def test_the_operators_message_keeps_the_first_telling_line(monkeypatch):
    log = "\n".join(["ok"] * 50 + [f"error {n}: " + "x" * 110 for n in range(12)])
    monkeypatch.setattr("beeverforge.adapters.forge.base.deploy_failure_of",
                        lambda forge, run: {"stage": "s", "url": "u", "excerpt": log})
    found = failure_evidence.read_deploy_failure(object(), run="1")

    assert found["excerpt"].splitlines()[0] in later_deploy.for_operators(
        "p", "1", env="prod", failing=found)
    assert "lines read of this log are shown here" in found["excerpt"]


def test_two_criteria_that_begin_alike_are_not_answered_by_each_others_check():
    start = "The report lists every invoice of the month for the customer, " * 3
    criteria = [start + "sorted by date.", start + "with its total."]
    review = SimpleNamespace(acceptance=[SimpleNamespace(criterion=criteria[0])])

    assert list(plan.checks_by_criterion(review, criteria)) == [0]
    cut = SimpleNamespace(acceptance=[SimpleNamespace(criterion=start[:plan._KEY])] * 3)
    assert plan.checks_by_criterion(cut, criteria) == {}


def test_a_reviews_findings_on_a_ci_park_say_how_many_lines_are_not_shown():
    findings = "\n".join(["x" * 300, *(f"finding {n}" for n in range(9))])
    check = SimpleNamespace(name="review", url="", evidence=findings)
    carries = ci_park.carries_findings
    ci_park.carries_findings = lambda _evidence: True
    try:
        said = "\n".join(ci_park._block(check))
    finally:
        ci_park.carries_findings = carries

    assert "this line was cut here: 300 characters" in said
    assert "4 more line(s) of its findings" in said


def test_a_long_log_line_keeps_the_end_that_names_the_cause():
    line = "ERROR while restoring " + "p" * 500 + ": 401 unauthorized"

    said = failure_evidence.clean(line)

    assert len(said) == failure_evidence.LINE_CHARS and " [...] " in said
    assert said.startswith("ERROR while restoring") and said.endswith("401 unauthorized")


def test_a_deploys_excerpt_says_it_is_a_choice_from_the_log(monkeypatch):
    log = "\n".join(["ok"] * 50 + ["the disk is full"])
    monkeypatch.setattr("beeverforge.adapters.forge.base.deploy_failure_of",
                        lambda forge, run: {"stage": "s", "url": "u", "excerpt": log})

    excerpt = failure_evidence.read_deploy_failure(object(), run="1")["excerpt"]

    assert "2 of the last 51 lines read of this log are shown here" in excerpt
    assert failure_evidence.strongest(excerpt) == "the disk is full"


def test_why_a_card_ended_says_it_was_cut():
    record = endings._reason(LONG, endings.REASON_LIMIT)

    assert "this reason was cut here" in record and len(record) <= endings.REASON_LIMIT
    assert endings._reason(record, endings.REASON_LIMIT) == record
    assert "this reason was cut here" in endings._reason(LONG, endings.SAID_LIMIT)


def test_a_box_is_told_that_comments_were_left_out_on_the_way():
    said = [{"author": "a", "body": "x" * 7000, "standing": ""} for _ in range(8)]

    env = activities._the_said_env(said)["BEEVERFORGE_SAID_SINCE"]
    [*kept, note] = json.loads(env)

    assert f"{8 - len(kept)} comment(s) on this card were left out" in note["body"]
    assert "32,000 characters" in note["body"] and len(env) <= activities.SAID_ENV_MAX_CHARS


def test_the_thread_beside_a_question_says_how_many_turns_it_left_out(monkeypatch):
    turns = [transcript.Turn(role="person", text="y" * 1000, ts=str(n), actor="")
             for n in range(5)]
    monkeypatch.setattr(transcript, "of_messages", lambda project, budget: turns)

    said = catalog._thread_so_far("acme")

    assert "3 earlier" in said, said


def test_a_later_deploy_that_was_not_found_says_how_far_it_looked(monkeypatch):
    runs = [{"id": str(n), "sha": "s", "status": "failure"} for n in range(3)]
    monkeypatch.setattr("beeverforge.adapters.forge.base.deploy_runs_of", lambda *a, **k: runs)
    monkeypatch.setattr(failure_evidence, "read_deploy_failure", lambda *a, **k: None)

    out = later_deploy.look(object(), merge_sha="m", workflow="deploy", branch="main", limit=3)

    assert out.why == "only the newest 3 runs of deploy were looked at"


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_the_evidence_of_a_cards_tests_says_runs_were_not_opened(language):
    told = test_evidence.told(test_evidence.Evidence(card="#1", not_opened=2), language=language)

    assert "\n2 " in told or " 2 execu" in told
    assert f" {test_evidence.RUNS_OPENED} " in told


def test_a_plan_says_that_files_a_step_names_were_left_out():
    files = [f"f{n}.py" for n in range(rehearsal.ITEMS_MAX + 4)]

    out = rehearsal.parse({"plan": [{"criterion": 1, "changes": files}]})

    assert "4 of 34 files named by steps of this plan were left out" in [n.text for n in out.notes]


def test_a_search_for_citations_says_what_it_did_not_read(tmp_path, monkeypatch):
    for name in ("a.md", "b.md"):
        (tmp_path / name).write_text("z" * 50)
    monkeypatch.setattr(move_records, "_text_files", lambda checkout: ["a.md", "b.md"])
    monkeypatch.setattr(move_records, "SCAN_FILES_MAX", 1)
    monkeypatch.setattr(move_records, "SCAN_FILE_MAX_BYTES", 10)
    cut: list[str] = []

    list(move_records._texts(tmp_path, set(), cut))

    assert "1 of 2 files" in cut[0] and "SCAN_FILES_MAX 1" in cut[0]
    assert cut[1] == "a.md searched in the first 10 bytes only (SCAN_FILE_MAX_BYTES)"
    # many large files are one sentence, not one each
    monkeypatch.setattr(move_records, "_text_files", lambda checkout: ["a.md"] * 9)
    monkeypatch.setattr(move_records, "SCAN_FILES_MAX", 9)
    many: list[str] = []
    list(move_records._texts(tmp_path, set(), many))
    assert len(many) == 1 and "and 4 more" in many[0]


def test_a_harnesss_own_lines_say_how_many_came_before(monkeypatch):
    raw = "\n".join(f"own {n}" for n in range(9))
    monkeypatch.setattr("beeverforge.adapters.agent.base.prose_only", lambda text: text)

    said = box_prove._with_its_own_words("failed", raw)

    assert "3 earlier lines of its own are not shown" in said


def test_a_ledger_read_in_part_is_said_once(caplog, monkeypatch):
    monkeypatch.setattr(store, "READ_LAST", 1)
    monkeypatch.setattr(store, "_WINDOWED", set())
    rows = [{"kind": store.LEDGER_KIND, "project": "acme", "ts": str(n)} for n in range(3)]

    with caplog.at_level(logging.WARNING):
        store.read("acme", scan=lambda: rows)
        store.read("acme", scan=lambda: rows)

    assert caplog.text.count("(READ_LAST)") == 1


def test_a_folder_judged_in_part_is_said_in_the_log(tmp_path, caplog, monkeypatch):
    (tmp_path / "pkg").mkdir()
    for name in ("a.py", "b.py"):
        (tmp_path / "pkg" / name).write_text("")
    monkeypatch.setattr(gather, "MAX_FILES_PER_TOUCH", 1)

    with caplog.at_level(logging.WARNING):
        assert gather.expand_touches(["pkg"], tmp_path) == ["pkg/a.py"]

    assert "MAX_FILES_PER_TOUCH" in caplog.text
