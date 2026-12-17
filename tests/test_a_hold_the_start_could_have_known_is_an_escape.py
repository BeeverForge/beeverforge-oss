"""Every hold at the merge whose reason the start check could have known is an ESCAPE, counted
(proof at the source, part 5).

THE RULE PINNED HERE, through the real functions and a real store:

  1. What is an escape: a criterion no proof was fixed for; a proof naming a gate the project does
     not run; a card from before proofs held because "nothing executed it". What is not: a `test`
     whose change added no test (the builder's), a criterion found not met (a finding), a declared
     `manual-verify` (said at the start).
  2. Each is said by name (`BEEVERFORGE_READINESS_ESCAPED`) with the card, the criterion and the
     reason, and counted ONCE per (card, criterion, reason) in the deployment's store.
  3. The number is read on the floor beside the project's verdict (`start_check`); counters that
     could not be read are left out — unknown, never zero.
"""
# ruff: noqa: F811 — `deployment` and `repo` are fixtures, imported by name

from __future__ import annotations

import logging

from beeverforge.contracts import JobState, Manifest, ReviewResult, RunResult
from beeverforge.contracts.review import AcceptanceCheck
from beeverforge.contracts.run import ValidationResult
from beeverforge.runtime import escapes
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)
from tests.test_walking_skeleton import repo  # noqa: F401

GREEN = [ValidationResult(name="test", command="pytest -q", exit_code=0, passed=True)]
BEHAVIOUR = "The refund endpoint returns 404 for an unknown order"
LOOKS = "The refunds page looks right on a phone"


def _result(proofs, *, tests_changed=True, review=None, validations=GREEN) -> RunResult:
    return RunResult(ticket_id="#5", state=JobState.PR_OPEN, validations=validations,
                     review=review, proofs=list(proofs),
                     criteria=[BEHAVIOUR, LOOKS][:len(proofs)], tests_changed=tests_changed)


# ── 1. what is an escape ────────────────────────────────────────────────────────────────────────

def test_a_criterion_no_proof_was_fixed_for_is_an_escape():
    assert escapes.reasons(_result(["test", ""])) == [(1, escapes.NO_PROOF)]


def test_a_proof_naming_a_gate_the_project_does_not_run_is_an_escape():
    assert escapes.reasons(_result(["gate:e2e"])) == [(0, escapes.GATE_NOT_RUN)]


def test_a_card_from_before_proofs_held_for_nothing_executed_is_an_escape():
    unexecuted = ReviewResult(decision="approved", score=90, summary="read",
                              evidence_checked=True,
                              acceptance=[AcceptanceCheck(criterion=BEHAVIOUR, status="passed")])
    old = RunResult(ticket_id="#5", state=JobState.PR_OPEN, validations=GREEN, review=unexecuted)

    assert escapes.reasons(old) == [(-1, escapes.BEFORE_PROOFS)]


def test_what_the_start_could_not_have_known_is_not_an_escape():
    assert escapes.reasons(_result(["test"], tests_changed=False)) == [], "the builder's"
    assert escapes.reasons(_result(["test", "manual-verify"])) == [], "said at the start"
    found = ReviewResult(decision="approved", score=60, summary="x", acceptance=[
        AcceptanceCheck(criterion=f"1. {BEHAVIOUR}", status="failed")])
    assert escapes.reasons(_result(["test"], review=found)) == [], "a finding"
    assert escapes.reasons(_result(["test"])) == [], "nothing holds"


# ── 2. said, and counted once ───────────────────────────────────────────────────────────────────

def test_an_escape_is_said_by_name_and_counted_once_per_card_criterion_and_reason(
        deployment, caplog):
    held = _result(["test", ""])

    with caplog.at_level(logging.WARNING, logger="beeverforge.runtime.escapes"):
        first = escapes.count(deployment.name, "#5", held)
        again = escapes.count(deployment.name, "#5", held)

    assert (first, again) == (1, 0)
    said = [r.getMessage() for r in caplog.records if escapes.ESCAPED in r.getMessage()]
    assert said and "criterion=2" in said[0] and escapes.NO_PROOF in said[0]
    assert LOOKS in said[0]
    counted = escapes.counters(deployment)
    assert counted["escaped"] == 1
    [row] = counted["rows"]
    assert (row["card"], row["criterion"], row["reason"]) == ("#5", 2, escapes.NO_PROOF)


def test_a_store_that_cannot_keep_it_says_so_and_the_counters_are_unknown(monkeypatch, caplog):
    from beeverforge.lifecycle import record

    def refuse():
        raise record.Unrecordable("this store writes no keyed row")

    monkeypatch.setattr(record, "keyed_sink", refuse)
    with caplog.at_level(logging.WARNING, logger="beeverforge.runtime.escapes"):
        assert escapes.count("acme", "#5", _result(["test", ""])) == 0
        assert escapes.counters("acme") is None, "unknown, never zero"
    text = caplog.text
    assert escapes.ESCAPED in text, "the log line is the escape's record"
    assert escapes.UNRECORDED in text


def test_a_store_that_fails_to_read_is_unknown_never_zero(deployment, monkeypatch):
    from beeverforge.lifecycle import record

    sink = record.keyed_sink()

    def broken(*_a, **_k):
        raise OSError("disk I/O error")

    monkeypatch.setattr(type(sink), "records_under", broken)
    assert escapes.counters(deployment) is None


# ── 3. read on the floor ────────────────────────────────────────────────────────────────────────

def _walked(start_check):
    from beeverforge.floor import ladder

    inputs = ladder.FloorInputs(projects=[{"name": "acme", "start_check": start_check}])
    return ladder._walk(inputs)[0]["acme"]  # noqa: SLF001


def test_the_floor_reads_the_start_checks_escapes_beside_the_projects_verdict():
    rows = [{"card": "#5", "criterion": 2, "reason": escapes.NO_PROOF}]

    assert _walked({"escaped": 1, "rows": rows})["start_check"] == {"escaped": 1, "rows": rows}
    assert "start_check" not in _walked(None), "an unread counter is left out, never zero"


def test_the_floor_reads_the_counters_from_the_store(deployment):
    from beeverforge.floor import reading

    escapes.count(deployment.name, "#5", _result(["test", ""]))

    [row] = [p for p in reading._projects() or [] if p["name"] == deployment.name]  # noqa: SLF001
    assert row["start_check"]["escaped"] == 1


# ── the real run counts it ──────────────────────────────────────────────────────────────────────

def test_a_run_whose_merge_is_held_for_a_criterion_no_proof_was_fixed_for_counts_it(
        deployment, repo, tmp_path):
    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
    from tests.test_the_plan_is_verified_not_judged import _Answers, _Writes
    from tests.test_walking_skeleton import FakeTracker, _runner

    ticket = Ticket(id="#5", title="Refunds", objective="o", repo="o/app", acceptance_criteria=[
        AcceptanceCriterion(text=BEHAVIOUR, verified_by="test"),
        AcceptanceCriterion(text=LOOKS)])
    runner = _runner(repo, FakeTracker(ticket),
                     Manifest(merge_policy="auto", validate={"test": "true"}), tmp_path,
                     reviewer=_Answers({1: "passed", 2: "passed"}),
                     agent=_Writes({"refunds.py": "X = 1\n", "tests/test_r.py": "def t(): ...\n"}))
    from types import SimpleNamespace

    runner.project = SimpleNamespace(name=deployment.name, language="en")

    runner.run("#5")

    assert not runner.forge.merged
    assert escapes.counters(deployment)["escaped"] == 1
