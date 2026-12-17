"""A criterion is verified in its own kind: a check by being executed, a reading by being read and
found met — so a document, or a configuration with one criterion that can only be read, does not
wait for a person to merge it (K8 of the call of 2026-12-11; #447, #1021, #1024).

WHAT HAPPENED, TWICE. A project is `merge_policy: auto`.
  - A document card was delivered — a design document under `docs/`, every gate green, the review
    read it against all ten criteria and rejected none — and the job stopped at "waiting for your
    review and merge": `should_auto_merge` holds a change where nothing EXECUTED what the card asked
    for (#447). The person waiting was a business requester who cannot review a pull request; the
    job held the project's lane.
  - A card delivering a machine-readable configuration with its validation stopped the same way:
    "1 of 7 acceptance criteria were checked only by reading". Six were executed by the gates; one
    is of the kind that can only be read. That one criterion sent the whole change to a person.

#447's hole is "a change nobody verified merges by itself". For a CHECK, verified means something
executed it. Nothing executes a reading: reading the change against the criterion IS its proof,
and the independent reviewer did exactly that.

THE RULE PINNED HERE, PER CRITERION. Each criterion has a kind of proof, and the card says which
(`verified_by`, #1024):
  - declared a check (a gate, a test, a command): verified only when something executed it;
  - declared a reading (manual verification, a document read against it): verified when the
    independent review read it and found it met;
  - declared nothing: a criterion of a DOCUMENT card whose change is only prose is about the
    document's content, a reading; anything else is about behaviour, a check.
A change is verified for `should_auto_merge` when every criterion is verified in its own kind and
none is unmet, unjudged or rejected. Every other hold of the function stays.

And the requester still accepts the CONTENT afterwards: the announcement of a delivered document
names it and where to read it.
"""

from __future__ import annotations

import pytest

from beeverforge.contracts import (
    AcceptanceCheck,
    AcceptanceCriterion,
    JobState,
    Manifest,
    ReviewResult,
    RunResult,
    ValidationResult,
)
from beeverforge.orchestrator.merge_policy import prose_only, should_auto_merge
from beeverforge.product.readiness import reading_criteria
from beeverforge.review.evidence import settle

DOC = "docs/design/pricing-rules.md"
AUTO = Manifest(merge_policy="auto", review_mode="advisory", validate={"test": "true"})


def _gates() -> list[ValidationResult]:
    return [ValidationResult(name="test", command="true", passed=True, exit_code=0)]


def _check(n: int, status: str = "passed", *, executed: bool = False) -> AcceptanceCheck:
    return AcceptanceCheck(criterion=f"criterion {n}", status=status,
                           evidence="gate:test — it asserts it" if executed
                           else "read: section 2 states it")


def _review(*checks: AcceptanceCheck, decision: str = "approved_with_findings") -> ReviewResult:
    return settle(ReviewResult(decision=decision, score=85, acceptance=list(checks),
                               summary="read against every criterion"), _gates())


def _result(review, *, reading: list[str], **more) -> RunResult:
    return RunResult(**{"ticket_id": "#7", "state": JobState.PR_OPEN, "validations": _gates(),
                        "review": review, "reading_criteria": reading, **more})


def _all_read(n: int) -> list[str]:
    return [f"criterion {i}" for i in range(1, n + 1)]


# ── 1. a document read against every criterion merges ──────────────────────────────────────────

def test_a_document_read_and_met_against_every_criterion_merges_by_itself():
    review = _review(*(_check(i) for i in range(1, 11)))
    assert should_auto_merge(AUTO, _result(review, reading=_all_read(10)))


@pytest.mark.parametrize("mode", ["blocking", "advisory"])
def test_in_either_review_mode(mode):
    manifest = Manifest(merge_policy="auto", review_mode=mode, validate={"test": "true"})
    assert should_auto_merge(manifest, _result(_review(_check(1), _check(2)),
                                               reading=_all_read(2)))


# ── 2. the mixed case: checks executed, one reading read ───────────────────────────────────────

def test_six_executed_and_one_reading_criterion_read_and_met_merges():
    review = _review(*(_check(i, executed=True) for i in range(1, 7)), _check(7))
    assert should_auto_merge(AUTO, _result(review, reading=["criterion 7"]))


def test_the_same_with_the_seventh_declared_a_check_and_not_executed_holds():
    review = _review(*(_check(i, executed=True) for i in range(1, 7)), _check(7))
    assert not should_auto_merge(AUTO, _result(review, reading=[]))


def test_the_same_with_the_reading_criterion_not_judged_holds():
    """The configuration case as it was seen: "6 passed, 1 unknown". A reading the review did not
    judge is no verification — the rule never reads "unknown" as met."""
    review = _review(*(_check(i, executed=True) for i in range(1, 7)), _check(7, "unknown"))
    assert not should_auto_merge(AUTO, _result(review, reading=["criterion 7"]))


# ── 3. anything unmet, unjudged, rejected or unread holds ──────────────────────────────────────

@pytest.mark.parametrize("statuses", [("passed", "failed"), ("passed", "unknown"), ()],
                         ids=["one-unmet", "one-not-judged", "judged-nothing"])
def test_a_reading_unmet_or_not_judged_is_no_verification(statuses):
    from beeverforge.orchestrator.merge_policy import verified_in_its_kind

    review = _review(*(_check(i, s) for i, s in enumerate(statuses, 1)))
    assert not verified_in_its_kind(_result(review, reading=_all_read(len(statuses))))


@pytest.mark.parametrize("statuses", [("passed", "unknown"), ()],
                         ids=["one-not-judged", "judged-nothing"])
def test_a_reading_not_judged_holds_it_for_a_person(statuses):
    """A reading nobody judged leaves the change unverified, and it goes to a person. (A criterion
    the review found UNMET is the review's own verdict, read by the rules before this one — a
    blocking review that rejects holds it; that is unchanged.)"""
    review = _review(*(_check(i, s) for i, s in enumerate(statuses, 1)))
    assert not should_auto_merge(AUTO, _result(review, reading=_all_read(len(statuses))))


def test_a_review_that_rejected_it_holds_it():
    review = _review(_check(1), decision="rejected")
    manifest = Manifest(merge_policy="auto", review_mode="blocking", validate={"test": "true"})
    assert not should_auto_merge(manifest, _result(review, reading=_all_read(1)))
    assert not should_auto_merge(AUTO, _result(review, reading=_all_read(1)))


def test_a_review_that_could_not_be_read_is_no_verification():
    from beeverforge.orchestrator.merge_policy import verified_in_its_kind

    review = _review(_check(1)).model_copy(update={"did_not_complete": True})
    assert not verified_in_its_kind(_result(review, reading=_all_read(1)))
    assert not should_auto_merge(AUTO, _result(review, reading=_all_read(1)))


# ── 4. which criteria are readings ─────────────────────────────────────────────────────────────

def _criteria(*declared: str | None) -> list[AcceptanceCriterion]:
    return [AcceptanceCriterion(text=f"criterion {i}", verified_by=d)
            for i, d in enumerate(declared, 1)]


@pytest.mark.parametrize("declared, document, prose, expected", [
    # a declared reading is a reading, whatever the card is
    (("manual-verify", "gate:test"), False, False, ["criterion 1"]),
    # a reading is NAMED one (proof at the source): "read the document" describes a check in
    # words, and a check described in words is a check
    (("reading", "tests/test_x.py"), False, False, ["criterion 1"]),
    (("read the document", "tests/test_x.py"), False, False, []),
    # a declared check stays a check, whatever words its name carries
    (("gate:docs-review", "tests/test-the-document-reads-back.py"), True, True, []),
    # nothing declared: a document's prose change is read; anything else is a check
    ((None, None), True, True, ["criterion 1", "criterion 2"]),
    # a card with kinds says them all (the stop of 2026-12-12): one nobody declared is a check
    ((None, "gate:test"), True, True, []),
    ((None, None), True, False, []),          # a "document" card that also changed code
    ((None, None), False, True, []),          # a code card
    ((None, None), True, None, []),           # the diff could not be read
], ids=["manual", "read", "described-in-words", "declared-checks", "document-prose",
        "document-with-a-check",
        "document-not-only-prose", "code-card", "diff-unread"])
def test_each_criterion_has_its_kind_of_proof(declared, document, prose, expected):
    assert reading_criteria(_criteria(*declared), document=document,
                            prose_only=prose) == expected


@pytest.mark.parametrize("paths, expected", [
    ([DOC], True),
    ([DOC, "docs/index.rst", "docs/notes.txt"], True),
    ([DOC, "src/pricing/rules.py"], False),
    ([DOC, "docs/conf.py"], False),
    ([DOC, "mkdocs.yml"], False),
    (["config/rules.yaml", "tests/test_rules.py"], False),
    (["README.md"], False),
    ([], False),
    (None, None),
])
def test_what_counts_as_only_prose_documents(paths, expected):
    assert prose_only(paths, ("docs",)) is expected


def test_a_configuration_with_its_validation_is_not_a_document_its_criteria_are_checks():
    """The second case, decided: a card that delivers a machine-readable configuration with its
    validation touches no prose document; with nothing declared its criteria are behaviour —
    checks — and one only read still holds. Declared a reading, it is a reading."""
    paths = ["config/rules.yaml", "tests/test_rules.py"]
    prose = prose_only(paths, ("docs",))
    assert reading_criteria(_criteria(None, None), document=False, prose_only=prose) == []
    assert reading_criteria(_criteria(None, "manual-verify"), document=False,
                            prose_only=prose) == ["criterion 2"]


# ── 5. everything else as before ───────────────────────────────────────────────────────────────

def test_a_code_card_with_nothing_executed_still_holds():
    assert not should_auto_merge(AUTO, _result(_review(_check(1), _check(2)), reading=[]))


def test_a_human_policy_project_is_unchanged():
    human = Manifest(merge_policy="human", validate={"test": "true"})
    assert not should_auto_merge(human, _result(_review(_check(1)), reading=_all_read(1)))


def test_the_other_holds_stand_for_a_reading():
    read = _review(_check(1))
    failed = [ValidationResult(name="test", command="true", passed=False, exit_code=1)]
    assert not should_auto_merge(AUTO, _result(read, reading=_all_read(1), validations=failed))
    assert not should_auto_merge(AUTO, _result(read, reading=_all_read(1),
                                               protected_hits=[".beeverforge/project.yaml"]))
    assert not should_auto_merge(AUTO, _result(read, reading=_all_read(1), diff_unreadable=True))
    assert not should_auto_merge(AUTO, _result(read, reading=_all_read(1),
                                               preview_required=True))


# ── 6. the machine says which criteria are readings ────────────────────────────────────────────

def test_the_machine_records_which_criteria_are_readings():
    from beeverforge.orchestrator.machine import JobRunner

    why = "the card names `docs/design/pricing-rules.md`, under the documentation folder"
    runner = JobRunner.__new__(JobRunner)
    runner.manifest = Manifest(validate={"test": "true"})
    runner._document = why  # noqa: SLF001
    runner._criteria = _criteria(None, None)  # noqa: SLF001 — a card with no kind at all
    runner._diff_paths = [DOC]  # noqa: SLF001
    result = RunResult(ticket_id="#7", state=JobState.PR_OPEN)
    runner._record_risk(result)  # noqa: SLF001
    assert result.document == why and result.prose_only is True
    assert result.reading_criteria == ["criterion 1", "criterion 2"]
    runner._diff_paths = [DOC, "src/x.py"]  # noqa: SLF001
    runner._record_risk(result)  # noqa: SLF001
    assert result.prose_only is False and result.reading_criteria == []


def test_the_run_keeps_what_the_card_delivers_and_how_each_criterion_is_proved():
    import inspect

    from beeverforge.orchestrator.machine import JobRunner

    source = inspect.getsource(JobRunner.run)
    assert "self._document = ctx.document" in source
    assert "self._criteria = list(ticket.acceptance_criteria)" in source


# ── 7. the requester accepts the content, told where to read it ────────────────────────────────

def test_the_announcement_of_a_delivered_document_names_it_and_where_to_read_it():
    from beeverforge.memory.ledger import DELIVERY, open_loop
    from beeverforge.product import followup

    loop = open_loop(DELIVERY, "11", owner=followup.OWNER, ts="2026-12-11T09:00:00+00:00",
                     about="acme", context={"issues": "7", "documents": DOC,
                                            "documents_at": "https://forge.example/acme/pull/9"})
    said = followup.delivered_text(loop, language="en")
    assert DOC in said and "https://forge.example/acme/pull/9" in said
    plain = followup.delivered_text(open_loop(DELIVERY, "11", owner=followup.OWNER,
                                              ts="2026-12-11T09:00:00+00:00", about="acme",
                                              context={"issues": "7"}), language="en")
    assert "document" not in plain.lower()


def test_a_delivered_document_card_is_found_with_where_it_came_in(monkeypatch):
    from types import SimpleNamespace

    from beeverforge.lifecycle import delivered, loops
    from beeverforge.memory.ledger import DELIVERY, open_loop
    from beeverforge.product import followup
    from beeverforge.product.triage import Ticket

    # THE SHAPE `read_board` RETURNS: a number and the card's body, no id and no parsed fields
    card = Ticket(number="7", title="Write the pricing rules design",
                  body=f"## Objective\nThe design document at {DOC}\n")
    monkeypatch.setattr("beeverforge.product.board.read_board", lambda project: ([card], ""))
    history = SimpleNamespace(rows=(SimpleNamespace(facts={"pr_url": "https://forge.example/p/9"}),))
    monkeypatch.setattr("beeverforge.runtime.endings.history_of", lambda project, ref: history)
    loop = open_loop(DELIVERY, "11", owner=followup.OWNER, ts="2026-12-11T09:00:00+00:00",
                     about="acme", context={"issues": "7"})

    # WHERE IT IS READ IS THE FILE, since 2026-12-13, and what came in is the change's to say: the
    # card named it, and it was linked to its pull request
    # (`test_a_document_card_is_announced_as_what_its_change_delivered.py`)
    monkeypatch.setattr(delivered, "what_a_change_delivered", lambda project, ref: delivered.Delivered(
        documents={DOC: "https://forge.example/blob/abc/" + DOC}, only_documents=True))

    found = loops.with_its_documents(SimpleNamespace(name="acme"), loop)

    assert found.context["documents"] == DOC
    assert found.context["documents_at"] == "https://forge.example/blob/abc/" + DOC
