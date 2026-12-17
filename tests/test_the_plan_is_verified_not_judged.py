"""At the end, the plan fixed at the start is verified, not judged (proof at the source, part 4).

WHAT HAPPENED. Whether a criterion "was executed" was decided by the reviewing model reading the
diff, and `unknown` held the merge for a business person: seven of fourteen cards in three days,
and two readings of one unchanged pull request gave 3 of 5 and 5 of 5.

THE RULE PINNED HERE, through the real functions (`review/plan.py::verify`,
`review/evidence.py::settle`, `merge_policy.should_auto_merge`):

  1. `test` / `gate:<name>`: the gates' result decides, and for `test` the platform checks that the
     test named for the criterion is there (`test_each_criterion_names_the_test_that_proves_it`)
     — or, for a job begun before criteria named theirs, that the change adds or changes a test,
     per card: the rule the tests here hold. The reviewer does not vote on execution; it may still
     find a criterion not met (a finding).
  2. `reading`: met or not met; a reading the review did not judge holds nothing.
  3. `after-merge`: not asked at the merge — the card says what is still to be seen, and the
     watch confirms it.
  4. `unknown` holds nothing. What holds: a criterion not met, a proof that did not happen, a
     declared `manual-verify`, a criterion nothing decided a proof for — and, as before, a project
     whose policy is human, a rejected review, the risk rules.
  5. A `test` proof that did not happen earns ONE repair pass with exactly that sentence; after
     it, the plan holds and the operators are told.
"""

# ruff: noqa: F811 — `repo` is a fixture, imported by name
from __future__ import annotations

import pytest

from beeverforge.contracts import JobState, Manifest, ReviewResult, RunResult
from beeverforge.contracts.review import AcceptanceCheck
from beeverforge.contracts.run import ValidationResult
from beeverforge.orchestrator.merge_policy import plan_of, should_auto_merge
from beeverforge.review import plan as p
from beeverforge.review.evidence import settle
from beeverforge.review.verdict import headline, not_verified
from tests.test_walking_skeleton import repo  # noqa: F401 — a fixture, imported by name

AUTO = Manifest(merge_policy="auto", validate={"test": "pytest -q"})
GREEN = [ValidationResult(name="test", command="pytest -q", exit_code=0, passed=True)]
RED = [ValidationResult(name="test", command="pytest -q", exit_code=1, passed=False)]
BEHAVIOUR = "The refund endpoint returns 404 for an unknown order"
CONTENT = "The record states how a refund is reversed"
DEPLOYED = "After the merge the refunds page is deployed to staging"
BY_HAND = "The refunds page looks right on a phone"


def _review(*statuses, decision="approved", evidence=None) -> ReviewResult:
    texts = (BEHAVIOUR, CONTENT, DEPLOYED, BY_HAND)
    return ReviewResult(decision=decision, score=90, summary="read", acceptance=[
        AcceptanceCheck(criterion=texts[i], status=s, evidence=(evidence or {}).get(i))
        for i, s in enumerate(statuses)])


def _result(proofs, review=None, *, validations=GREEN, tests_changed=True, **kw) -> RunResult:
    criteria = [BEHAVIOUR, CONTENT, DEPLOYED, BY_HAND][:len(proofs)]
    return RunResult(ticket_id="#3", state=JobState.PR_OPEN, validations=validations,
                     review=review, proofs=list(proofs), criteria=criteria,
                     tests_changed=tests_changed, **kw)


# ── 1–4. the plan, verified ─────────────────────────────────────────────────────────────────────

def test_a_test_is_proven_by_the_gates_and_a_change_that_adds_a_test_whatever_the_reviewer_said():
    plan = p.verify(["test"], criteria=[BEHAVIOUR], review=_review("unknown"),
                    validations=GREEN, tests_changed=True, test_gates=["test"])

    assert plan.proven == ((0, "gate:test"),) and not plan.holds
    assert should_auto_merge(AUTO, _result(["test"], _review("unknown"))), (
        "the reviewer's `unknown` about execution holds nothing")


@pytest.mark.parametrize("changed, why", [(False, p.NO_TEST), (None, p.TESTS_UNREAD)])
def test_a_test_proof_with_no_test_in_the_change_did_not_happen(changed, why):
    plan = p.verify(["test"], criteria=[BEHAVIOUR], validations=GREEN, tests_changed=changed)

    assert plan.not_proven == ((0, why),) and plan.holds
    assert plan.repairable == ((0,) if why == p.NO_TEST else ())
    assert not should_auto_merge(AUTO, _result(["test"], tests_changed=changed))


def test_a_test_proof_is_not_proven_by_red_gates():
    assert p.verify(["test"], validations=RED, tests_changed=True).not_proven == (
        (0, p.GATES_FAILED),)


def test_a_gate_proof_is_proven_by_that_gate_alone():
    lint = ValidationResult(name="lint", command="ruff", exit_code=0, passed=True)

    assert p.verify(["gate:lint"], validations=[*GREEN, lint]).proven == ((0, "gate:lint"),)
    assert p.verify(["gate:lint"], validations=GREEN).not_proven == ((0, p.GATE_NOT_RUN),)
    assert p.verify(["gate:lint"], validations=[lint.model_copy(update={"passed": False})]
                    ).not_proven == ((0, p.GATE_FAILED),)


def test_a_reading_is_met_or_not_met_and_one_the_review_did_not_answer_is_not_read():
    met = p.verify(["test", "reading"], criteria=[BEHAVIOUR, CONTENT],
                   review=_review("passed", "passed", evidence={1: "docs/r.md, Reversal"}),
                   validations=GREEN, tests_changed=True)
    assert (1, "docs/r.md, Reversal") in met.proven and not met.holds

    unread = p.verify(["test", "reading"], criteria=[BEHAVIOUR, CONTENT],
                      review=_review("passed", "unknown"), validations=GREEN, tests_changed=True)
    assert unread.unread == (1,) and unread.holds, "not read is never a pass"

    left_out = p.verify(["test", "reading"], criteria=[BEHAVIOUR, CONTENT],
                        review=_review("passed"), validations=GREEN, tests_changed=True)
    assert left_out.unread == (1,) and left_out.holds, "a reading the review left out"

    not_met = p.verify(["test", "reading"], criteria=[BEHAVIOUR, CONTENT],
                       review=_review("passed", "failed"), validations=GREEN, tests_changed=True)
    assert [i for i, _ in not_met.not_met] == [1] and not_met.holds


def test_after_the_merge_is_not_asked_at_the_merge():
    plan = p.verify(["test", "reading", "after-merge: run"], criteria=[BEHAVIOUR, CONTENT, DEPLOYED],
                    review=_review("passed", "passed", "unknown"), validations=GREEN,
                    tests_changed=True)

    assert plan.after_merge == ((2, "run"),) and not plan.holds
    assert should_auto_merge(AUTO, _result(["test", "reading", "after-merge: run"],
                                           _review("passed", "passed", "unknown")))


def test_a_declared_manual_verify_holds_the_merge_for_a_person():
    proofs = ["test", "reading", "after-merge", "manual-verify"]
    result = _result(proofs, _review("passed", "passed", "unknown", "unknown"))

    assert plan_of(result).by_hand == (3,)
    assert not should_auto_merge(AUTO, result)


def test_a_criterion_nothing_decided_a_proof_for_holds_and_is_an_escape():
    from beeverforge.runtime import escapes

    result = _result(["test", ""], _review("passed", "unknown"))

    assert plan_of(result).undecided == (1,)
    assert not should_auto_merge(AUTO, result)
    assert escapes.reasons(result) == [(1, escapes.NO_PROOF)]


def test_a_finding_tied_to_no_criterion_still_holds():
    review = ReviewResult(decision="approved", score=80, summary="x", acceptance=[
        AcceptanceCheck(criterion="1. " + BEHAVIOUR, status="passed"),
        AcceptanceCheck(criterion="something else entirely", status="failed")])

    assert p.verify(["test"], criteria=[BEHAVIOUR], review=review, validations=GREEN,
                    tests_changed=True).not_met == ((-1, ""),)


def test_each_check_is_placed_by_its_number_and_never_answers_a_neighbour():
    review = ReviewResult(decision="approved", score=80, summary="x", acceptance=[
        AcceptanceCheck(criterion="2. the record states how", status="passed"),
        AcceptanceCheck(criterion="(3) after the merge", status="unknown")])

    placed = p.checks_by_criterion(review, [BEHAVIOUR, CONTENT, DEPLOYED])
    assert sorted(placed) == [1, 2], "criterion 1 was not answered: it is absent"
    assert placed[1].criterion.startswith("2.")

    one_unplaced = ReviewResult(decision="approved", score=80, summary="x", acceptance=[
        AcceptanceCheck(criterion="1. " + BEHAVIOUR, status="passed"),
        AcceptanceCheck(criterion="overall the change looks fine", status="passed")])
    assert sorted(p.checks_by_criterion(one_unplaced, [BEHAVIOUR, CONTENT])) == [0], (
        "a check that names no criterion never answers the one left over")


def test_a_card_from_before_proofs_whose_reading_the_review_left_out_is_not_verified():
    """The older reading door (no proofs on the card): every reading criterion must be answered."""
    review = ReviewResult(decision="approved", score=90, summary="read", evidence_checked=True,
                          acceptance=[AcceptanceCheck(criterion=CONTENT, status="passed")])
    old = RunResult(ticket_id="#3", state=JobState.PR_OPEN, validations=GREEN, review=review,
                    document="the card declares its deliverable a document",
                    reading_criteria=[CONTENT, "The record names who may reverse it"])

    assert not should_auto_merge(AUTO, old)
    assert should_auto_merge(AUTO, old.model_copy(update={"reading_criteria": [CONTENT]}))


def test_what_still_holds_a_merge_holds_it_with_the_plan_met():
    ok = _result(["test"], _review("passed"))
    assert should_auto_merge(AUTO, ok)

    assert not should_auto_merge(Manifest(merge_policy="human"), ok), "the project's policy"
    assert not should_auto_merge(AUTO.model_copy(update={"review_mode": "blocking"}),
                                 _result(["test"], _review("passed", decision="rejected")))
    assert not should_auto_merge(AUTO, ok.model_copy(update={"protected_hits": [".ci.yml"]}))
    assert not should_auto_merge(AUTO, ok.model_copy(update={"added_suppressions": ["noqa"]}))


def test_a_result_written_before_proofs_is_read_as_it_always_was():
    unknown = ReviewResult(decision="approved", score=90, summary="read", evidence_checked=True,
                           acceptance=[AcceptanceCheck(criterion=BEHAVIOUR, status="passed")])
    old = RunResult(ticket_id="#3", state=JobState.PR_OPEN, validations=GREEN, review=unknown)

    assert not should_auto_merge(AUTO, old), "nothing executed it: held, as before proofs"


# ── the verdict a person reads says the same ───────────────────────────────────────────────────

def test_settled_against_the_plan_a_test_is_executed_by_the_gates_not_the_citation():
    review = _review("unknown", "passed", "unknown", "unknown")

    settled = settle(review, GREEN, proofs=["test", "reading", "after-merge", "manual-verify"],
                     criteria=[BEHAVIOUR, CONTENT, DEPLOYED, BY_HAND], tests_changed=True,
                     test_gates=["test"])

    assert [c.proof for c in settled.acceptance] == ["test", "reading", "after-merge",
                                                     "manual-verify"]
    assert settled.acceptance[0].executed_by == "test"
    assert not not_verified(settled.model_dump()), "verified in each proof"
    assert headline(settled.model_dump())["stance"] != "not_verified"


def test_settled_against_a_plan_whose_test_did_not_happen_it_reads_not_verified():
    settled = settle(_review("passed"), GREEN, proofs=["test"], criteria=[BEHAVIOUR],
                     tests_changed=False)

    assert settled.acceptance[0].executed_by is None
    assert not_verified(settled.model_dump())


def test_a_check_the_review_did_not_tie_to_a_criterion_is_settled_by_its_citation():
    review = ReviewResult(decision="approved", score=90, summary="x", acceptance=[
        AcceptanceCheck(criterion="unrelated", status="passed", evidence="gate:test")])

    settled = settle(review, GREEN, proofs=["test", "reading"], criteria=[BEHAVIOUR, CONTENT],
                     tests_changed=True)
    assert settled.acceptance[0].executed_by == "test" and settled.acceptance[0].proof is None


def test_settled_with_no_plan_it_is_the_citation_as_before():
    review = _review("passed", evidence={0: "gate:test"})

    assert settle(review, GREEN).acceptance[0].executed_by == "test"
    assert settle(review, GREEN).acceptance[0].proof is None


# ── the reviewer is told the proofs ─────────────────────────────────────────────────────────────

def test_the_reviewer_is_shown_each_proof_and_told_it_does_not_vote_on_execution():
    from beeverforge.adapters.reviewer.base import EVIDENCE_RULE, criteria_for_the_reviewer
    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket

    card = Ticket(id="#3", title="t", objective="o", repo="o/a", acceptance_criteria=[
        AcceptanceCriterion(text=BEHAVIOUR), AcceptanceCriterion(text=DEPLOYED)])

    shown = criteria_for_the_reviewer(card, ["test", "after-merge"]).splitlines()
    assert shown == [f"- 1. [test] {BEHAVIOUR}", f"- 2. [after-merge] {DEPLOYED}"]
    for said in ("Answer EVERY acceptance criterion", "with the criterion's number",
                 "`[test]`", "`[gate:<name>]`", "do not judge whether it was executed",
                 "`[after-merge]`", "`[manual-verify]`", "`[reading]`", "`[check]`"):
        assert said in EVIDENCE_RULE, said


# ── the pull request and the card say it ───────────────────────────────────────────────────────

def test_the_pull_request_says_how_each_criterion_is_proven():
    from beeverforge.orchestrator.machine import _plan_lines

    lines = "\n".join(_plan_lines(_result(["test", "reading", "after-merge: run", "manual-verify"],
                                          _review("passed", "passed", "unknown", "unknown"))))

    assert "## How each criterion is proven" in lines
    assert "- 1. `test` — proven — gate:test" in lines
    assert "- 3. `after-merge: run` — after the merge" in lines
    assert "- 4. `manual-verify` — waits for a person" in lines
    assert "The plan holds this merge for a person" in lines
    assert _plan_lines(RunResult(ticket_id="#3", state=JobState.PR_OPEN)) == []


def test_the_merge_says_what_is_still_to_be_seen_after_it():
    from beeverforge import after_merge
    from beeverforge.contracts.manifest import PostMergeDeploy

    cfg = PostMergeDeploy(workflow="deploy", env="staging")
    said = after_merge.delivered_when_deployed(cfg, still=[f"3. {DEPLOYED}"])

    assert "Still to be seen after the merge, confirmed by that run going green: 3. After" in said
    assert after_merge.delivered_when_deployed(cfg) == after_merge.delivered_when_deployed(
        cfg, still=[]), "a result from before proofs says what it always said"


# ── through the real run: the machine, its gates, a review result and the merge decision ───────

def _card(*criteria):
    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket

    return Ticket(id="#21", title="Refunds", objective="Refund an order.", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text=t, verified_by=v)
                                       for t, v in criteria])


class _Writes:
    """A builder that writes `files` on its pass and `repaired` on a repair pass."""

    def __init__(self, files: dict, repaired: dict | None = None) -> None:
        self.files, self.repaired, self.repairs = files, repaired or {}, []

    def _write(self, workspace, files) -> None:
        for rel, text in files.items():
            path = workspace.path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def execute(self, *, sandbox, workspace, context):
        from beeverforge.contracts import AgentRunResult

        self._write(workspace, self.files)
        return AgentRunResult(ok=True, summary="wrote it", cost_usd=0.01,
                              actions=[f"Edit: {f}" for f in self.files])

    def repair(self, *, sandbox, workspace, context, failure_log):
        from beeverforge.contracts import AgentRunResult

        self.repairs.append(failure_log)
        self._write(workspace, self.repaired)
        return AgentRunResult(ok=True, summary="repaired", cost_usd=0.01)


class _Answers:
    """A reviewer that answers the criteria it is given, by number — `statuses` per number."""

    def __init__(self, statuses: dict[int, str]) -> None:
        self.statuses, self.shown = statuses, []

    def review(self, *, sandbox, workspace, review_input):
        self.shown.append(review_input.kinds)
        texts = [c.text for c in review_input.ticket.acceptance_criteria]
        return ReviewResult(decision="approved", score=90, summary="read", acceptance=[
            AcceptanceCheck(criterion=f"{n}. {texts[n - 1]}", status=s,
                            evidence=f"docs/refunds.md, criterion {n}")
            for n, s in self.statuses.items()])


def _run(repo, tmp_path, ticket, agent, reviewer, *, names_tests=True, **manifest):
    from tests.test_walking_skeleton import FakeTracker, _runner

    runner = _runner(repo, FakeTracker(ticket),
                     Manifest(merge_policy="auto", validate={"test": "true"}, **manifest),
                     tmp_path, reviewer=reviewer, agent=agent)
    return runner, runner.run(ticket.id, names_tests=names_tests)


def test_a_card_whose_readings_the_review_reads_met_merges_by_itself(repo, tmp_path):
    ticket = _card((CONTENT, "reading"), ("The record names who may reverse it", "reading"))
    reviewer = _Answers({1: "passed", 2: "passed"})

    runner, result = _run(repo, tmp_path, ticket, _Writes({"docs/refunds.md": "# Refunds\n"}),
                          reviewer)

    assert result.state is JobState.DONE and runner.forge.merged, result.note
    assert reviewer.shown == [["reading", "reading"]], "the reviewer was shown each proof"
    assert "- 1. `reading` — proven — docs/refunds.md" in runner.forge.opened["body"]


def test_a_reading_the_review_left_out_is_read_again_and_never_merged_unread(repo, tmp_path):
    ticket = _card((CONTENT, "reading"), ("The record names who may reverse it", "reading"))
    reviewer = _Answers({1: "passed"})

    runner, result = _run(repo, tmp_path, ticket, _Writes({"docs/refunds.md": "# Refunds\n"}),
                          reviewer)

    assert not runner.forge.merged and result.state is JobState.PR_OPEN
    assert len(reviewer.shown) == 2, "one more review pass, then the plan holds"
    assert "- 2. `reading` — NOT READ" in runner.forge.opened["body"]


def test_a_test_proof_with_no_test_gets_one_repair_pass_then_merges(repo, tmp_path):
    ticket = _card((BEHAVIOUR, "test"))
    agent = _Writes({"refunds.py": "X = 1\n"}, repaired={"tests/test_refunds.py": "def test(): ...\n"})

    runner, result = _run(repo, tmp_path, ticket, agent, _Answers({1: "passed"}),
                          names_tests=False)

    assert len(agent.repairs) == 1 and result.state is JobState.DONE and runner.forge.merged
    assert "- 1. `test` — proven — gate:test" in runner.forge.opened["body"]


def test_a_test_proof_still_missing_after_its_repair_holds_and_tells_the_operators(repo, tmp_path):
    ticket = _card((BEHAVIOUR, "test"))
    agent = _Writes({"refunds.py": "X = 1\n"})

    runner, result = _run(repo, tmp_path, ticket, agent, _Answers({1: "passed"}),
                          names_tests=False)

    assert len(agent.repairs) == 1, "one pass, never a loop"
    assert not runner.forge.merged and result.state is JobState.PR_OPEN
    assert "NOT PROVEN — it is proven by the project's tests, and this change adds or changes no " \
           "test" in runner.forge.opened["body"]
    said = " ".join(runner.tracker.comments)
    assert "the people who run the factory have been told" in said


def test_after_the_merge_holds_nothing_at_the_merge(repo, tmp_path):
    ticket = _card((BEHAVIOUR, "new test: tests/test_refunds.py"), (DEPLOYED, "after-merge"))
    agent = _Writes({"refunds.py": "X = 1\n", "tests/test_refunds.py": "def test(): ...\n"})

    runner, result = _run(repo, tmp_path, ticket, agent, _Answers({1: "passed", 2: "unknown"}))

    assert runner.forge.merged, result.note
    assert result.after_merge == [f"2. {DEPLOYED}"]


def test_a_card_that_carries_no_proof_gets_no_plan_made_up_at_its_end(repo, tmp_path):
    """The plan is what the start wrote on the card — never derived again from its words."""
    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket

    ticket = Ticket(id="#22", title="Refunds", objective="o", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(text=BEHAVIOUR)])
    agent = _Writes({"refunds.py": "X = 1\n", "tests/test_refunds.py": "def test(): ...\n"})

    _runner, result = _run(repo, tmp_path, ticket, agent, _Answers({1: "passed"}))

    assert result.proofs == [] and result.criteria == []


# ── the matchers stay silent on ordinary text, and every sentence the card hears has its case ──

@pytest.mark.parametrize("said", ["3 retries are allowed before the order fails",
                                  "2024 totals are kept", "10 rows per page are shown"])
def test_a_check_that_starts_with_a_number_in_its_words_is_not_placed_by_it(said):
    review = ReviewResult(decision="approved", score=80, summary="x", acceptance=[
        AcceptanceCheck(criterion=said, status="passed")])

    assert p.checks_by_criterion(review, [BEHAVIOUR, CONTENT, DEPLOYED, BY_HAND]) == {}


@pytest.mark.parametrize("said, index", [("1. x", 0), ("(2) x", 1), ("#3: x", 2),
                                         ("criterion 4 — x", 3), ("critério 2 x", 1),
                                         ("1 — x", 0)])
def test_a_check_named_by_its_number_is_placed_by_it(said, index):
    review = ReviewResult(decision="approved", score=80, summary="x", acceptance=[
        AcceptanceCheck(criterion=said, status="passed")])

    assert list(p.checks_by_criterion(review, [BEHAVIOUR, CONTENT, DEPLOYED, BY_HAND])) == [index]


@pytest.mark.parametrize("held, said", [
    (["test", "manual-verify"], "Waits for a person to verify criterion 2 by hand"),
    (["test", "reading"], "The review found criterion 2 not met."),
    (["test", ""], "the people who run the factory have been told"),
])
def test_the_card_hears_what_the_plan_holds_it_for(held, said):
    from beeverforge.contracts.ticket import Ticket
    from beeverforge.orchestrator.machine import JobRunner

    runner = JobRunner.__new__(JobRunner)
    told: list[str] = []
    runner._notify = lambda message, level="info": told.append(message)  # noqa: SLF001
    review = _review("passed", "failed") if held[1] == "reading" else None

    line = runner._what_the_plan_says(  # noqa: SLF001
        Ticket(id="#3", title="t", objective="o", repo="o/a"), _result(held, review))

    assert said in line
    assert bool(told) is (held[1] == ""), "the operators are told only of what is theirs"
    assert runner._what_the_plan_says(  # noqa: SLF001
        Ticket(id="#3", title="t", objective="o", repo="o/a"), _result(["test"])) == ""


def test_a_test_proof_is_proven_only_by_a_gate_that_runs_tests():
    """A card can start with a `test` DECIDED from its words in a project whose gates run no test
    (a suspicion at the door): its end must not read a green lint as the tests passing."""
    from beeverforge.runtime import escapes

    lint = [ValidationResult(name="lint", command="ruff check .", exit_code=0, passed=True)]

    plan = p.verify(["test"], criteria=[BEHAVIOUR], validations=lint, tests_changed=True)

    assert plan.not_proven == ((0, p.NO_TEST_GATE),) and plan.holds
    assert not should_auto_merge(AUTO.model_copy(update={"validation": {"lint": "ruff check ."}}),
                                 _result(["test"], validations=lint))
    assert escapes.reasons(_result(["test"], validations=lint)) == [(0, escapes.NO_TEST_GATE)], (
        "the start check could have known: an escape")
