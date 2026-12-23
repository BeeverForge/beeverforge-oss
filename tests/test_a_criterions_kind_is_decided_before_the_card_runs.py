"""A criterion's kind is decided before the card runs, and verified in that kind (the stop of
2026-12-12, root cause 2).

WHAT HAPPENED. A card delivered three prose documents and the pytest modules that tie each table
row of a document to a configuration file. The review said `approved_with_findings`; the gate said
"1 of 3 acceptance criteria were checked only by reading the code — nothing executed them … 2
passed, 1 unknown", and the job waited for a person. K8 counts an undeclared criterion as a
READING only on a prose-only change, and this change also carried tests: its one reading could
never count, so a person was needed by construction — and most document cards look like this, the
builder writing a test beside the document. The reviewer was told, besides, that "reading the diff
is not execution … the status is `unknown`", so a reading came back unknown.

THE RULE PINNED HERE.

  1. Each criterion has a kind — a READING (its proof is a reading of what the card delivers) or a
     CHECK (something executes it) — decided from the card BEFORE it runs: declared by its writer
     (`proves_with`), and for a criterion declared by nobody, decided by the start check, where the
     card is already read, and written on the card through its door (`proves_with`, an `edited`
     transition that moves nothing on). Conservative: on a card that delivers code, and on a
     document card for anything about behaviour — a test, a run, a command, a validation, a
     configuration — it is a CHECK.
  2. `reading_criteria` reads those kinds; the prose-only inference stays only for a card with no
     kind at all. So the mixed card above merges: its checks executed, its reading read and met.
  3. The reviewer is shown each criterion's kind, and told to read a reading against the delivered
     document and answer it met or not met with where it read it — never `unknown` because nothing
     executed it. A check still needs a gate that executed it.
  4. The writers of cards may declare `reading`.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.contracts import AcceptanceCriterion, JobState, ReviewResult, RunResult, Ticket
from beeverforge.contracts.review import AcceptanceCheck
from beeverforge.contracts.run import ValidationResult
from beeverforge.product import readiness
from beeverforge.product.readiness import CHECK, READING
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    _history,
    _tracker,
    deployment,
)
from tests.test_a_document_card_is_delivered_into_the_context_repository import (  # noqa: F401
    context,
    git_bed,
)

DOC = "docs/rules/assessment-rules.md"
ABOUT_THE_DOCUMENT = f"`{DOC}` lists every rule with its identifier and the input it reads"
TIED_BY_A_TEST = "a test ties each row of the rules table to the configuration file"
CONFIG_VALID = "the configuration file loads and every rule identifier in it is valid"


def _card(*criteria, document: bool = True) -> Ticket:
    title = "Write the assessment rules document" if document else "Add the assessment engine"
    return Ticket(id="#41", title=title, objective=f"Write {DOC}" if document else "An engine",
                  repo="o/app",
                  acceptance_criteria=[c if isinstance(c, AcceptanceCriterion)
                                       else AcceptanceCriterion(text=c) for c in criteria])


# ── 1. the kind, decided from the card ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("declared, kind", [
    ("gate:test", CHECK), ("new test: tests/test_rules.py", CHECK), ("reading", READING),
    ("read against the document", READING), ("manual-verify", READING), ("check", CHECK)])
def test_a_declared_kind_is_the_writers(declared, kind):
    card = _card(AcceptanceCriterion(text=TIED_BY_A_TEST, verified_by=declared))

    assert readiness.kinds_of(card) == [kind]


def test_on_a_document_card_what_the_document_says_is_a_reading_and_behaviour_is_a_check():
    card = _card(ABOUT_THE_DOCUMENT, TIED_BY_A_TEST, CONFIG_VALID,
                 "every rule names the input it reads")

    assert readiness.kinds_of(card) == [READING, CHECK, CHECK, READING]


@pytest.mark.parametrize("text", [
    "o teste executa cada linha da tabela contra a configuração",
    "o cálculo retorna o total do mês",           # only the Portuguese words say it
    "a validação do arquivo de configuração passa",
    "the command returns exit code 0",
    "the endpoint responds with every rule",
])
def test_behaviour_is_a_check_in_either_language(text):
    assert readiness.kinds_of(_card(text)) == [CHECK]


def test_on_a_card_that_delivers_code_an_undeclared_criterion_is_a_check():
    card = _card("every rule names the input it reads", document=False)

    assert readiness.kinds_of(card) == [CHECK]


def test_what_the_start_check_writes_keeps_what_was_declared():
    card = _card(ABOUT_THE_DOCUMENT, AcceptanceCriterion(text=TIED_BY_A_TEST,
                                                         verified_by="new test: tests/t.py"))

    assert readiness.kinds_to_write(card) == [READING, "new test: tests/t.py"]
    assert readiness.kinds_to_write(_card(AcceptanceCriterion(
        text=TIED_BY_A_TEST, verified_by="gate:test"))) is None, "every kind was declared"


# ── 2. the readings, from the kinds ────────────────────────────────────────────────────────────

def _the_mixed_card() -> Ticket:
    return _card(*[AcceptanceCriterion(text=t, verified_by=k) for t, k in (
        (ABOUT_THE_DOCUMENT, READING), (TIED_BY_A_TEST, CHECK), (CONFIG_VALID, CHECK))])


def test_with_kinds_the_readings_are_the_declared_ones_whatever_the_paths():
    card = _the_mixed_card()

    assert readiness.reading_criteria(card.acceptance_criteria, document=True,
                                      prose_only=False) == [ABOUT_THE_DOCUMENT]


def test_with_no_kind_at_all_the_prose_only_inference_is_the_fallback():
    card = _card(ABOUT_THE_DOCUMENT, "every rule names the input it reads")

    assert readiness.reading_criteria(card.acceptance_criteria, document=True,
                                      prose_only=True) == [c.text for c in card.acceptance_criteria]
    assert readiness.reading_criteria(card.acceptance_criteria, document=True,
                                      prose_only=False) == []


def test_the_card_of_the_stop_merges_its_checks_executed_and_its_reading_met():
    from beeverforge.contracts import Manifest
    from beeverforge.orchestrator.merge_policy import should_auto_merge

    card = _the_mixed_card()
    review = ReviewResult(decision="approved_with_findings", score=86, summary="read and ran",
                          evidence_checked=True, acceptance=[
                              AcceptanceCheck(criterion=ABOUT_THE_DOCUMENT, status="passed",
                                              evidence=f"read in {DOC}, section Rules"),
                              AcceptanceCheck(criterion=TIED_BY_A_TEST, status="passed",
                                              evidence="gate:test", executed_by="test"),
                              AcceptanceCheck(criterion=CONFIG_VALID, status="passed",
                                              evidence="gate:test", executed_by="test")])
    result = RunResult(ticket_id="#41", state=JobState.PR_OPEN, review=review,
                       validations=[ValidationResult(name="test", command="pytest", exit_code=0,
                                                     passed=True)],
                       document="the card names it", prose_only=False,
                       reading_criteria=readiness.reading_criteria(
                           card.acceptance_criteria, document=True, prose_only=False))

    assert should_auto_merge(Manifest(merge_policy="auto", validate={"test": "pytest"}), result)


# ── 3. the start check writes the kinds on the card, through its door ──────────────────────────

def _queued_document_card(project, *criteria) -> str:
    from tests.test_a_card_that_stopped_unchanged_is_not_started_again import _board

    body = ("## Objective\n\nWrite " + DOC + "\n\n## Acceptance criteria\n\n"
            + "\n".join(f"- [ ] {c}" for c in criteria) + "\n")
    ref = _tracker(project).create_ticket(title="Write the assessment rules document",
                                          body=body, requester=ASKER)
    _board(project).set_column(issue=ref, issue_url="", name="TO-DO")
    return ref.lstrip("#")


def test_the_start_check_writes_the_kinds_through_the_cards_door(deployment):
    from beeverforge.product import criterion_kinds

    ref = _queued_document_card(deployment, ABOUT_THE_DOCUMENT, TIED_BY_A_TEST)

    written = criterion_kinds.written_on_the_card(deployment, ref,
                                                  tracker=_tracker(deployment))

    # A CHECK IS WRITTEN AS ITS PROOF since every criterion has one (proof at the source): `test`
    assert written == [READING, "test"]
    card = _tracker(deployment).get_ticket(ref)
    assert [c.verified_by for c in card.acceptance_criteria] == [READING, "test"]
    assert [r.event for r in _history(deployment, ref).rows][-1] == "edited"

    again = criterion_kinds.written_on_the_card(deployment, ref, tracker=_tracker(deployment))

    assert again == [], "kinds already on the card are not written again"
    assert [r.event for r in _history(deployment, ref).rows].count("edited") == 1


def test_a_card_that_delivers_code_has_its_proofs_written_too(deployment):
    """Proof at the source: EVERY card that starts carries each criterion's proof — a card that
    delivers code was left as it was when its criteria were only checks by default."""
    from beeverforge.product import criterion_kinds
    from tests.test_a_card_that_stopped_unchanged_is_not_started_again import _board

    ref = _tracker(deployment).create_ticket(
        title="Add the assessment engine", requester=ASKER,
        body="## Objective\n\nAn engine\n\n## Acceptance criteria\n\n- [ ] it scores a case\n")
    _board(deployment).set_column(issue=ref, issue_url="", name="TO-DO")

    assert criterion_kinds.written_on_the_card(deployment, ref,
                                               tracker=_tracker(deployment)) == ["test"]
    assert "edited" in [r.event for r in _history(deployment, ref.lstrip("#")).rows]


def test_the_kinds_are_written_after_what_the_card_waits_for_and_only_for_a_card_that_runs():
    import inspect

    from beeverforge.runtime.temporal import activities

    source = inspect.getsource(activities._do_preflight)  # noqa: SLF001
    # since every criterion has a proof, the kinds are written with it (`_say_how_it_ends`)
    # …where the kinds are written: after the waits, for a card that runs (and its born-ready
    # twin, earlier, writes nothing a wait could rewrite)
    waits = source.index("_decide_the_waits(")
    written = source.index("_say_how_it_ends(project, tracker, inp.issue, manifest)", waits)
    assert 'if verdict.verdict == "fit":' in source[written - 700:written]


def test_writing_the_kinds_does_not_settle_what_the_card_blocked(deployment):
    """An annotation of the platform's own moves nothing on: an open needs-action conversation
    about the card stays open (K4 settles on a correction, and this is not one)."""
    from beeverforge.product import action_sessions as sessions
    from beeverforge.product import criterion_kinds

    assert sessions.moved_on("edited", {"annotated": True}, by="ana") == ""
    assert sessions.moved_on("edited", {}, by="ana") == "corrected", "a person's edit corrects it"
    # WHO WROTE DECIDES (`voice.who_wrote`): the platform's own write corrects nothing, flag or no
    # flag, and neither does an edit nobody is named for
    assert sessions.moved_on("edited", {}, by="tech-lead") == ""
    assert sessions.moved_on("edited", {}) == ""
    ref = _queued_document_card(deployment, ABOUT_THE_DOCUMENT)
    ticket = _tracker(deployment).get_ticket(ref)
    thread = sessions.open_session(deployment, ticket=ticket, to_person=["Which source?"],
                                   requester=ASKER, group=sessions.SOON, trigger="gate",
                                   language="en", asked_at="2026-12-12T08:00:00+00:00")

    criterion_kinds.written_on_the_card(deployment, ref, tracker=_tracker(deployment))

    from beeverforge.product import shared
    from beeverforge.product.key import product_key

    assert not shared.get(product_key(deployment), thread).about.get("settled_at")


def test_a_card_that_cannot_be_written_answers_none_not_the_same_as_nothing_to_write(
        deployment, monkeypatch, caplog):
    """H (5158013): `[]` must mean two different things no longer the same way — every criterion
    already had a proof (a card that does not start either way), or the door's write FAILED (a
    card that does not start YET, with a plan at all, discovered only at the end). The second is
    `None`."""
    from beeverforge.product import criterion_kinds

    ref = _queued_document_card(deployment, ABOUT_THE_DOCUMENT)
    tracker = _tracker(deployment)

    def _refuse(*_a, **_k):
        raise OSError("the tracker is read only")

    monkeypatch.setattr(tracker, "update_body_over", _refuse)

    assert criterion_kinds.written_on_the_card(deployment, ref, tracker=tracker) is None
    assert any("BEEVERFORGE_CRITERION_KINDS_NOT_WRITTEN" in r.getMessage()
               for r in caplog.records)


def test_a_card_whose_ticket_could_not_even_be_read_also_answers_none(deployment, monkeypatch):
    """The same `None`, for the earlier failure: deciding what to write never even got that far."""
    from beeverforge.product import criterion_kinds

    ref = _queued_document_card(deployment, ABOUT_THE_DOCUMENT)
    tracker = _tracker(deployment)
    monkeypatch.setattr(tracker, "get_ticket",
                        lambda *_a, **_k: (_ for _ in ()).throw(OSError("unread")))

    assert criterion_kinds.written_on_the_card(deployment, ref, tracker=tracker) is None


def test_the_pre_flight_writes_the_kinds_again_once_before_giving_up(deployment, monkeypatch):
    """H: the plan is written again, once, before a card is told it cannot start — a transient
    door failure must not cost a card its start when trying once more clears it."""
    from beeverforge.runtime.temporal import activities

    ref = _queued_document_card(deployment, ABOUT_THE_DOCUMENT)
    tracker = _tracker(deployment)
    calls = []
    real = tracker.update_body_over

    def _flaky(issue, body, **over):
        calls.append(issue)
        if len(calls) == 1:
            raise OSError("the tracker is read only")
        return real(issue, body, **over)

    monkeypatch.setattr(tracker, "update_body_over", _flaky)

    written = activities._say_how_it_ends(deployment, tracker, ref, None)

    assert written and len(calls) == 2, (written, calls)


def test_the_pre_flight_gives_up_once_the_second_try_also_fails(deployment, monkeypatch):
    from beeverforge.runtime.temporal import activities

    ref = _queued_document_card(deployment, ABOUT_THE_DOCUMENT)
    tracker = _tracker(deployment)
    monkeypatch.setattr(tracker, "update_body_over",
                        lambda *_a, **_k: (_ for _ in ()).throw(OSError("read only")))

    assert activities._say_how_it_ends(deployment, tracker, ref, None) is None


def test_the_pre_flight_writes_the_kinds_after_the_start_check_lets_the_card_start():
    import inspect

    from beeverforge.runtime.temporal import activities

    source = inspect.getsource(activities._do_preflight)  # noqa: SLF001
    assert "criterion_kinds.written_on_the_card(" in inspect.getsource(
        activities._say_how_it_ends)  # noqa: SLF001
    assert source.index("_what_stops_it(") < source.index(
        "_say_how_it_ends(project, tracker, inp.issue, manifest)")


# ── 4. the reviewer reads a reading ────────────────────────────────────────────────────────────

def test_the_reviewer_is_shown_each_criterions_kind_and_reads_a_reading():
    from beeverforge.adapters.reviewer.base import EVIDENCE_RULE, criteria_for_the_reviewer

    shown = criteria_for_the_reviewer(_the_mixed_card())

    # numbered since proof at the source, so each is answered by its number
    assert f"- 1. [{READING}] {ABOUT_THE_DOCUMENT}" in shown
    assert f"- 2. [{CHECK}] {TIED_BY_A_TEST}" in shown
    rule = EVIDENCE_RULE.lower()
    assert "reading" in rule and "where you read it" in rule
    assert "never `unknown` because nothing executed it" in rule


def test_both_reviewers_list_the_criteria_with_their_kinds():
    import inspect

    from beeverforge.adapters.reviewer import claude_code, harness

    for module in (claude_code, harness):
        assert "criteria_for_the_reviewer(" in inspect.getsource(module), module.__name__


# ── 5. the writers may declare a reading ───────────────────────────────────────────────────────

def test_the_writers_of_cards_are_told_they_may_declare_a_reading():
    from pathlib import Path

    import beeverforge
    from beeverforge.product import role

    cards = (Path(beeverforge.__file__).parent / "org_defaults" / "roles" /
             "techlead_cards.md").read_text()
    assert "`reading`" in cards
    assert "`reading`" in role._ISSUES_SCHEMA  # noqa: SLF001


# ── 6. a card that delivers documents into the product's context repository (T7) ───────────────
#
# A card whose documents are filed into the context repository has no pull request and no merge
# gate. Its kinds are decided the same way — the card delivers documents, so it is a document card —
# and the review of its documents is handed every criterion as a reading: a card of documents only
# carries no check (a check makes it a card that also changes code, `delivery._code_signs`).

def test_on_a_card_that_delivers_only_documents_every_undeclared_criterion_is_a_reading():
    card = _card(TIED_BY_A_TEST, "every rule names the input it reads", document=False)
    card = card.model_copy(update={"delivers": "documents"})

    assert readiness.kinds_of(card) == [READING, READING]


def test_on_a_card_that_delivers_both_the_content_is_read_and_behaviour_is_checked():
    card = _card("every rule names the input it reads", TIED_BY_A_TEST, document=False)
    card = card.model_copy(update={"delivers": "both"})

    assert readiness.kinds_of(card) == [READING, CHECK]


def test_the_start_check_writes_the_kinds_on_a_card_that_delivers_documents(deployment):
    from beeverforge.product import criterion_kinds
    from tests.test_a_card_that_stopped_unchanged_is_not_started_again import _board

    body = ("---\ndelivers: documents\n---\n## Objective\n\nWrite "
            "design-records/0004-the-history-is-kept-a-week.md\n\n## Acceptance criteria\n\n"
            "- [ ] the record says how long the history is kept\n"
            "- [ ] the history file validates against its schema\n")
    ref = _tracker(deployment).create_ticket(title="ADR proposal: keep a week of history",
                                             body=body, requester=ASKER)
    _board(deployment).set_column(issue=ref, issue_url="", name="TO-DO")

    written = criterion_kinds.written_on_the_card(deployment, ref, tracker=_tracker(deployment))

    assert written == [READING, READING]


def test_the_review_of_the_documents_is_handed_every_criterion_as_a_reading(git_bed, context,
                                                                           tmp_path):
    from beeverforge.adapters.reviewer.base import criteria_for_the_reviewer
    from tests.test_a_document_card_is_delivered_into_the_context_repository import (
        NEW_RECORD,
        OUTBOX,
        RECORD_TEXT,
        _Reviewer,
        _runner,
        _Writes,
        a_code_repository,
    )
    from tests.test_a_document_card_is_delivered_into_the_context_repository import (
        _card as _record_card,
    )

    class _Shown(_Reviewer):
        shown: list[str] = []

        def review(self, *, sandbox, workspace, review_input):
            _Shown.shown.append(criteria_for_the_reviewer(review_input.ticket))
            return super().review(sandbox=sandbox, workspace=workspace, review_input=review_input)

    card = _record_card("ADR proposal: keep a week of price history",
                        "Write the design record for the price history.",
                        criteria=("The record says how long the history is kept.",
                                  "The history file validates against its schema."))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    runner = _runner(repo, card, _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT}), _Shown(),
                     tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.DOCUMENTS_READY, result.note
    assert _Shown.shown and "[check]" not in _Shown.shown[0], _Shown.shown
    assert _Shown.shown[0].count("[reading]") == 2


# ── the review's port reads the kinds from the core, the caller decides the rest (ADR-0033) ────

def test_the_reviewer_is_handed_the_kinds_its_caller_decided():
    from beeverforge.adapters.reviewer.base import criteria_for_the_reviewer

    card = _card(ABOUT_THE_DOCUMENT, TIED_BY_A_TEST)

    assert criteria_for_the_reviewer(card, [READING, CHECK]).splitlines() == [
        f"- 1. [{READING}] {ABOUT_THE_DOCUMENT}", f"- 2. [{CHECK}] {TIED_BY_A_TEST}"]
    # handed none, the port reads what each criterion declares and calls the rest checks
    assert criteria_for_the_reviewer(card).splitlines() == [
        f"- 1. [{CHECK}] {ABOUT_THE_DOCUMENT}", f"- 2. [{CHECK}] {TIED_BY_A_TEST}"]


def test_every_review_the_machine_asks_for_carries_the_cards_kinds():
    from types import SimpleNamespace

    from beeverforge.adapters.reviewer.base import ReviewInput
    from beeverforge.contracts import Manifest
    from beeverforge.orchestrator.machine import JobRunner

    seen = []
    runner = JobRunner.__new__(JobRunner)
    runner.manifest = Manifest(validate={"test": "true"})
    runner.reviewer = SimpleNamespace(review=lambda *, sandbox, workspace, review_input: seen.append(
        review_input.kinds) or ReviewResult(decision="approved", score=90, summary="read"))

    runner._review(sandbox=None, workspace=None,  # noqa: SLF001
                   review_input=ReviewInput(ticket=_card(ABOUT_THE_DOCUMENT, TIED_BY_A_TEST),
                                            diff="+ x"))

    assert seen == [[READING, CHECK]]


def test_the_review_port_imports_no_product_layer():
    import ast
    import inspect

    from beeverforge.adapters.reviewer import base

    imported = {n.module for n in ast.walk(ast.parse(inspect.getsource(base)))
                if isinstance(n, ast.ImportFrom) and n.module}
    assert not any(m.startswith("beeverforge.product") for m in imported), imported
