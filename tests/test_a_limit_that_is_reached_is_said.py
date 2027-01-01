"""A number that cuts something, or stops it, says so to whoever judges with the rest.

Each of these cut in silence or stopped the work without naming itself: a criterion was passed on a
document shown in part, a rule was checked up to its eight thousandth character, a plan lost every
step after the twentieth, the twenty-first notice of a day reached nobody, and a review stopped at
twenty minutes read "rc=124". Now one function says it, counts it for the project and the day, and
the health answer reads the counts.
"""

# ruff: noqa: F811 — the fixtures are imported to be used by name
from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.contracts import Manifest, Ticket
from beeverforge.contracts.review import AcceptanceCheck, ReviewResult
from beeverforge.contracts.ticket import AcceptanceCriterion
from beeverforge.observability import limits
from tests.test_a_role_tells_the_operators_and_never_sends_the_person import (  # noqa: F401
    commented,
    sink,
)
from tests.test_every_review_reads_the_documents_the_card_cites import (  # noqa: F401
    NOTE,
    _cited,
    _write,
    context,
    git_bed,
)

TODAY = datetime(2026, 12, 19, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    limits._TOLD.clear()
    return tmp_path / "state" / "limits"


# ── the one function ────────────────────────────────────────────────────────────────────────────

def test_a_limit_says_what_it_left_out_is_logged_and_counted_by_project_and_day(caplog):
    with caplog.at_level(logging.WARNING, logger="beeverforge"):
        said = limits.reached("a.b", "shop", shown=12, of=30, what="steps", now=TODAY)
    limits.reached("a.b", "shop", shown=1, of=2, now=TODAY - timedelta(days=1))
    limits.reached("c", "shop", shown=1, now=TODAY - timedelta(days=2))
    limits.reached("a.b", "books", shown=1, of=2, now=TODAY)

    assert said == "18 of 30 steps were left out"
    assert "BEEVERFORGE_LIMIT_REACHED limit=a.b project=shop shown=12 of=30" in caplog.text
    assert limits.counted("shop", now=TODAY) == {"a.b": 2}
    assert limits.counted("shop", now=TODAY, days=3) == {"a.b": 2, "c": 1}
    assert limits.counted("nobody") == {}


@pytest.mark.whole_tree
def test_every_limit_the_code_counts_is_in_the_health_reference():
    """…and the ones that warn are marked there as the ones that do."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    counted = set()
    for path in (root / "beeverforge").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        counted |= set(re.findall(r'limits\.reached\(\s*"([a-z.]+)"', text))
        counted |= set(re.findall(r'\blimit="([a-z]+\.[a-z]+)"', text))
        counted |= set(re.findall(r'_MAX, "(rehearsal\.[a-z]+)"', text))
    table = (root / "docs/reference/health.md").read_text(encoding="utf-8").split(
        "### The limits", 1)[1].split("\n### ", 1)[0]
    rows = [r.split("|")[1] for r in table.splitlines() if r.startswith("| `")]
    named = {n for r in rows for n in re.findall(r"`([a-z.]+)`", r)}

    assert counted == named and len(counted) > 12
    assert {n for r in rows for n in re.findall(r"`([a-z.]+)` \*", r)} == limits.PRESSING


def test_a_limit_whose_end_nobody_knows_and_one_that_stops_something_are_said_too():
    assert limits.left_out(5, None, "cards") == "only the first 5 cards are here and there are more"
    assert limits.reached("x", "shop", shown=0, said="stopped after 20 minutes") == (
        "stopped after 20 minutes")


def test_a_text_past_its_limit_ends_with_the_words_and_one_within_it_is_as_it_was():
    assert limits.cut("abcdef", 4, limit="x", project="shop") == (
        "abcd\n[… cut here: 2 of 6 characters were left out]")
    assert limits.cut("abcd", 4, limit="y", project="shop") == "abcd"
    assert limits.counted("shop") == {"x": 1}


def test_the_count_keeps_a_week_and_survives_a_damaged_file(state):
    for back in range(12, -1, -1):
        limits.reached("a", "shop", shown=1, of=2, now=TODAY - timedelta(days=back))
    assert len(json.loads((state / "shop.json").read_text())) == limits.DAYS_KEPT

    (state / "shop.json").write_text("{not json")
    with pytest.raises(ValueError):
        limits.counted("shop")
    limits.reached("a", "shop", shown=1, of=2)
    assert limits.counted("shop") == {"a": 1}


def test_a_count_that_cannot_be_written_stops_nothing_and_is_said_once(tmp_path, monkeypatch,
                                                                       caplog):
    (tmp_path / "file").write_text("")
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "file"))
    for _ in range(2):
        assert limits.reached("a", "shop", shown=1, of=2) == "1 of 2 characters were left out"
    assert caplog.text.count("BEEVERFORGE_LIMIT_NOT_COUNTED project=shop") == 1

    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    limits.reached("a", "shop", shown=1, of=2)
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "file"))
    limits.reached("a", "shop", shown=1, of=2)
    assert caplog.text.count("BEEVERFORGE_LIMIT_NOT_COUNTED project=shop") == 2


def test_a_limit_of_no_project_is_logged_and_counted_for_nobody(state):
    limits.reached("a", "", shown=1, of=2)

    assert not state.exists()


@pytest.mark.parametrize("said,bound", [("", 7), ("12", 12), ("0", 7), ("-3", 7), ("many", 7)])
def test_a_bound_an_operator_sets_is_a_positive_whole_number_or_the_default(monkeypatch, said,
                                                                             bound):
    monkeypatch.setenv("BEEVERFORGE_REVIEW_TIMEOUT", said)

    assert limits.setting("BEEVERFORGE_REVIEW_TIMEOUT", 7) == bound


def test_a_bound_that_is_not_valid_is_named_in_the_log_once_with_what_is_used(monkeypatch,
                                                                              caplog):
    monkeypatch.setattr(limits, "_TOLD_SETTING", {})
    with caplog.at_level(logging.WARNING, logger="beeverforge"):
        for said in ("", "12", "many", "many", "0"):
            monkeypatch.setenv("BEEVERFORGE_REVIEW_TIMEOUT", said)
            limits.setting("BEEVERFORGE_REVIEW_TIMEOUT", 7351)

    told = [r.getMessage() for r in caplog.records if "BEEVERFORGE_REVIEW_TIMEOUT" in r.getMessage()]
    assert len(told) == 2, told
    assert "'many'" in told[0] and "7351" in told[0]
    assert "'0'" in told[1] and "7351" in told[1]


def test_the_health_answer_reads_the_counts_of_each_project():
    from beeverforge.observability import factory_health as fh

    def check(**threshold):
        read = fh._read_limits(SimpleNamespace(name="shop"))
        return fh.limits_check(read, {**fh.DEFAULTS, **threshold})

    assert (check().status, check().value) == (fh.OK, {"times": 0, "limits": {}})
    limits.reached("review.time", "shop", shown=1, of=2)
    limits.reached("board", "shop", shown=1)
    limits.reached("board", "shop", shown=1)

    found = check()
    assert found.status == fh.WARN and found.value == {
        "times": 3, "limits": {"board": 2, "review.time": 1}}
    assert "board (2), review.time (1)" in found.said and "BEEVERFORGE_LIMIT_REACHED" in found.said
    limits.reached("build.log", "shop", shown=1, of=2)
    assert check(limits_warn_count=4).status == fh.OK, "a log cut around its errors was told so"
    assert check(limits_warn_count=0).status == fh.OK
    assert fh.limits_check(fh.BROKEN, fh.DEFAULTS).status == fh.UNKNOWN


@pytest.mark.parametrize("limit,warns", [
    *((name, True) for name in ("board", "review.criterion", "review.time", "card.criteria",
                                "operators.notices")),
    *((name, False) for name in ("review.document", "review.documents", "review.records",
                                 "review.guidelines", "size.rule", "rehearsal.steps",
                                 "rehearsal.missing", "rehearsal.notes", "build.log",
                                 "techlead.job", "techlead.notes", "product.comment")),
])
def test_only_what_held_stopped_or_lost_something_is_a_warning(limit, warns):
    """An alarm reads the overall word, and a text whose reader was told it is a part is no alarm,
    however often it happens."""
    from beeverforge.observability import factory_health as fh

    for _ in range(1 if warns else 50):
        limits.reached(limit, "shop", shown=1, of=2)

    found = fh.limits_check(fh._read_limits(SimpleNamespace(name="shop")), fh.DEFAULTS)

    assert found.status == (fh.WARN if warns else fh.OK) and limit in found.said


def test_the_guide_marks_the_limits_that_warn_and_no_other():
    guide = (Path(__file__).resolve().parents[1] / "docs/reference/health.md").read_text()
    table = guide[guide.index("| limit | what it means"):].split("\n\n")[0]

    assert set(re.findall(r"`([a-z.]+)` \*", table)) == limits.PRESSING


# ── the documents of a review ───────────────────────────────────────────────────────────────────

LONG = "design-records/0007-long.md"
CRITERION = "The record agrees with the long record."


def _document_card(*docs):
    return Ticket(id="#31", title="Design record", repo="acme/shop", raw="", objective="Write it.",
                  relevant_docs=list(docs),
                  acceptance_criteria=[AcceptanceCriterion(text=CRITERION, verified_by="reading",
                                                           needs=[f"context:{LONG}"])])


def _passed(card, read):
    from beeverforge.review.documents import without_the_unread

    review = ReviewResult(decision="approved", score=90, acceptance=[
        AcceptanceCheck(criterion=f"1. {CRITERION}", status="passed", evidence="read it")])
    return without_the_unread(review, card.acceptance_criteria, read).acceptance[0]


def test_a_long_document_is_shown_whole_while_the_cited_ones_fit_together(context, tmp_path,
                                                                          monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_REVIEW_DOCUMENT_MAX", raising=False)
    _write(context, LONG, "x" * 150_000)
    card = _document_card(NOTE)

    read = _cited(tmp_path, card)

    assert next(len(d.text) for d in read if d.path == LONG) == 150_001
    assert _passed(card, read).status == "passed"


def test_a_criterion_passed_on_a_document_shown_in_part_is_not_passed(context, tmp_path,
                                                                      monkeypatch):
    """The review is told to answer `unknown`; one that answered `passed` was believed."""
    monkeypatch.setenv("BEEVERFORGE_REVIEW_DOCUMENT_MAX", "1000")
    _write(context, LONG, "x" * 4_000)
    card = _document_card(NOTE)

    read = _cited(tmp_path, card)
    held = _passed(card, read)

    assert held.status == "unknown"
    assert f"`{LONG}` (3001 of 4001 characters were left out)" in held.evidence
    assert "could not read whole" in held.evidence and "read it" in held.evidence
    assert limits.counted("shop") == {"review.document": 1}


@pytest.mark.parametrize("lengths,room,shown", [
    ([10, 20], 240_000, 40_000),              # all fit: the floor, and nothing is cut by it
    ([150_000, 30_000], 240_000, 150_000),    # all fit: the longest is shown whole
    ([300_000, 20_000, 60_000], 240_000, 160_000),  # the longest takes what the others leave
    ([90_000] * 10, 240_000, 40_000),         # too many: never under the floor
    ([], 240_000, 40_000),
])
def test_what_each_document_is_given_is_what_the_others_leave(monkeypatch, lengths, room, shown):
    from beeverforge.runtime import product_material as pm

    monkeypatch.delenv("BEEVERFORGE_REVIEW_DOCUMENT_MAX", raising=False)
    assert pm._each_shown(lengths, room) == shown


def _run_a_review(context, git_bed, tmp_path, monkeypatch, *, needs, answered, lengths=4_000):
    """A job whose review answers `answered` for a criterion that needs `needs`, the long document
    shown in part; the limits it reached."""
    from tests.a_product_with_its_context import a_code_repository
    from tests.test_every_review_reads_the_documents_the_card_cites import READING, _card, _runner

    class _Reads:
        def review(self, *, sandbox, workspace, review_input):
            return ReviewResult(decision="approved", score=90, summary="fine", acceptance=[
                AcceptanceCheck(criterion=f"1. {READING}", status=answered, evidence="read it")])

    _write(context, LONG, "x" * lengths)
    card = _card(NOTE).model_copy(update={
        "relevant_docs": [NOTE, LONG], "acceptance_criteria": [
            AcceptanceCriterion(text=READING, verified_by="reading", needs=needs)]})
    runner = _runner(tmp_path, a_code_repository(git_bed, tmp_path / "repo"), _Reads(), card=card)
    name = runner.project.name
    runner.run("#31")
    return limits.counted(name)


@pytest.mark.parametrize("answered", ["passed", "unknown"])
@pytest.mark.parametrize("room", ["BEEVERFORGE_REVIEW_DOCUMENT_MAX",
                                  "BEEVERFORGE_REVIEW_DOCUMENTS_MAX"])
def test_a_criterion_held_for_the_rest_of_a_document_is_counted_as_held(
        context, git_bed, tmp_path, monkeypatch, answered, room):
    """Whether the review said so itself or the platform took its `passed` back, and whether the
    document was shown in part or there was no room for it."""
    monkeypatch.setenv(room, "1000")

    counted = _run_a_review(context, git_bed, tmp_path, monkeypatch, answered=answered,
                            needs=[f"context:{LONG}"])

    assert counted["review.criterion"] >= 1, counted


@pytest.mark.parametrize("answered", ["passed", "unknown"])
def test_a_document_shown_in_part_that_no_criterion_needed_held_nothing(
        context, git_bed, tmp_path, monkeypatch, answered):
    monkeypatch.setenv("BEEVERFORGE_REVIEW_DOCUMENT_MAX", "1000")

    counted = _run_a_review(context, git_bed, tmp_path, monkeypatch, answered=answered,
                            needs=[f"context:{NOTE}"])

    assert counted.get("review.document") and "review.criterion" not in counted


def test_a_document_nobody_could_open_is_not_a_limits(context):
    from beeverforge.review.documents import held_by_a_limit

    card = _document_card(NOTE)
    review = ReviewResult(decision="approved", score=90, acceptance=[
        AcceptanceCheck(criterion=f"1. {CRITERION}", status="unknown", evidence="not there")])
    gone = SimpleNamespace(path=LONG, text="", unread="it is not there", left_out=0, declared=True)
    cut = SimpleNamespace(path=LONG, text="x", unread="", left_out=9, declared=True)

    assert held_by_a_limit(review, card.acceptance_criteria, [gone]) == []
    assert held_by_a_limit(review, card.acceptance_criteria, [gone, cut]) == [0]
    judged = review.model_copy(update={"acceptance": [
        review.acceptance[0].model_copy(update={"status": "failed"})]})
    assert held_by_a_limit(judged, card.acceptance_criteria, [cut]) == [], "it was judged"


@pytest.mark.parametrize("language,words", [
    ("en", "Not read whole for criterion 1"), ("pt-BR", "Não foi lido inteiro, para o critério 1")])
def test_the_operators_line_names_the_document_a_criterion_was_not_judged_for(
        context, git_bed, tmp_path, monkeypatch, language, words):
    """It named a missing test, a gate and an absent proof, and the cause was none of the three."""
    from tests.a_product_with_its_context import a_code_repository
    from tests.test_every_review_reads_the_documents_the_card_cites import READING, _card, _runner

    class _Reads:
        def review(self, *, sandbox, workspace, review_input):
            return ReviewResult(decision="approved", score=90, summary="fine", acceptance=[
                AcceptanceCheck(criterion=f"1. {READING}", status="passed", evidence="read it")])

    monkeypatch.setenv("BEEVERFORGE_REVIEW_DOCUMENT_MAX", "1000")
    _write(context, LONG, "x" * 4_000)
    card = _card(NOTE, needs=[f"context:{LONG}"]).model_copy(update={"acceptance_criteria": [
        AcceptanceCriterion(text=READING, verified_by="reading", needs=[f"context:{LONG}"])]})
    runner = _runner(tmp_path, a_code_repository(git_bed, tmp_path / "repo"), _Reads(), card=card)
    runner.project = runner.project.model_copy(update={"language": language})
    told = []
    monkeypatch.setattr(runner, "_notify", lambda message, level="info": told.append(message))

    runner.run("#31")

    line = next((t for t in told if "BEEVERFORGE_REVIEW_DOCUMENTS_MAX" in t), "")
    assert words in line and f"`{LONG}` (3001 of 4001 characters were left out)" in line, told


def test_the_operators_line_says_nothing_of_documents_when_none_was_the_cause():
    from beeverforge.orchestrator.machine import _not_read_whole

    card = _document_card(NOTE)
    whole = SimpleNamespace(path=LONG, text="x", unread="", left_out=0, declared=True)
    gone = SimpleNamespace(path=LONG, text="", unread="it is not there", left_out=0, declared=True)

    assert _not_read_whole(card, [0], [whole]) == ""
    assert _not_read_whole(card, [0], [gone, gone]) == f"`{LONG}` (it is not there)"


# ── the rules a review checks a change against ─────────────────────────────────────────────────

def _rules(tmp_path, *texts):
    from beeverforge.contracts.manifest import DocRoles

    for n, text in enumerate(texts):
        path = tmp_path / f"docs/rules/{n}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return Manifest(validate={"test": "true"}, docs=DocRoles(
        constraints="docs/rules/*.md",
        guidelines=[f"docs/rules/{n}.md" for n in range(len(texts))]))


def test_a_long_record_and_a_long_guideline_reach_the_reviewer_whole(tmp_path):
    from beeverforge.orchestrator.context import review_constraints, review_guidelines

    long = "x" * 20_000 + "THE RULE AT THE END"
    manifest = _rules(tmp_path, long, "short")

    for handed in (review_constraints(manifest, tmp_path, project="shop"),
                   review_guidelines(manifest, tmp_path, project="shop"),
                   review_constraints(manifest, tmp_path, budget=None)):
        assert handed == [long, "short"]
    assert limits.counted("shop") == {}


def test_a_rule_the_prompt_has_no_room_for_says_how_much_of_it_is_missing(tmp_path):
    """As many are shown as ever were: the room left is what makes a cut one whole."""
    from beeverforge.orchestrator.context import review_constraints, review_guidelines

    manifest = _rules(tmp_path, "a" * 30_000, "b" * 30_000)

    first, last = review_constraints(manifest, tmp_path, budget=40_000, project="shop")
    assert last == "b" * 30_000, "the last record amends the others, and is made whole first"
    assert first.startswith("a" * 8_000 + "\n[… cut here: 22000 of 30000 characters were left out")
    assert "docs/rules/0.md" in first
    assert limits.counted("shop") == {"review.records": 1}

    both = review_guidelines(manifest, tmp_path, budget=80_000, project="shop")
    assert [len(t) == 30_000 for t in both] == [False, True], (
        "the guidelines took more than half of the room the records are fitted into")
    assert limits.counted("shop")["review.guidelines"] == 1


def test_a_size_rule_is_never_cut_without_a_word(tmp_path):
    from beeverforge.contracts.manifest import DocRoles
    from beeverforge.orchestrator.size_rule import _MAX_RULE_CHARS, read_size_rule

    manifest = Manifest(validate={"test": "true"}, docs=DocRoles(size_rule="rule.md"))
    (tmp_path / "rule.md").write_text("r" * 9_000)
    assert read_size_rule(manifest, tmp_path, project="shop").rule.text == "r" * 9_000

    (tmp_path / "rule.md").write_text("r" * (_MAX_RULE_CHARS + 50))
    said = read_size_rule(manifest, tmp_path, project="shop").rule.text
    assert said.endswith(f"[… cut here: 50 of {_MAX_RULE_CHARS + 50} characters were left out]")
    assert limits.counted("shop") == {"size.rule": 1}


# ── the review's clock ──────────────────────────────────────────────────────────────────────────

def _reviewed(out: str, rc: int = 124):
    from beeverforge.adapters.reviewer.base import ReviewInput
    from beeverforge.adapters.reviewer.claude_code import ClaudeCodeReviewer

    asked = []

    class _Box:
        def run(self, *, workspace, command, timeout, **_kw):
            asked.append(timeout)
            return rc, out

        def harness_path(self, name):
            return name

    return asked, ClaudeCodeReviewer().review(
        sandbox=_Box(), workspace=SimpleNamespace(path="/w", host_path=None),
        review_input=ReviewInput(ticket=_document_card(NOTE), diff="+x", validations=[]))


@pytest.mark.parametrize("out", [
    "BEEVERFORGE_TIMEOUT: killed after 1800s",
    json.dumps({"type": "result", "subtype": "error", "is_error": True, "result": ""})])
def test_a_review_stopped_by_the_clock_says_so_and_what_sets_it(monkeypatch, out):
    monkeypatch.setenv("BEEVERFORGE_REVIEW_TIMEOUT", "1800")

    asked, review = _reviewed(out)

    assert asked == [1800] and review.did_not_complete and review.decision == "rejected"
    assert "stopped after 30 minutes" in review.summary
    assert "`BEEVERFORGE_REVIEW_TIMEOUT`" in review.summary and "rc=124" not in review.summary
    from beeverforge.orchestrator.machine import _unfinished_review_note

    held = _unfinished_review_note(review)     # what the card and the operators read
    assert "after 30 minutes" in held and "`BEEVERFORGE_REVIEW_TIMEOUT`" in held


def test_the_reviews_clock_stays_inside_the_passes_own(monkeypatch):
    from beeverforge.adapters.reviewer.claude_code import review_timeout
    from beeverforge.adapters.sandbox.timeouts import AGENT_TIMEOUT

    monkeypatch.delenv("BEEVERFORGE_REVIEW_TIMEOUT", raising=False)
    assert review_timeout() == 1200
    monkeypatch.setenv("BEEVERFORGE_REVIEW_TIMEOUT", str(AGENT_TIMEOUT * 10))
    assert review_timeout() == AGENT_TIMEOUT


def test_a_review_that_failed_for_another_reason_does_not_blame_the_clock():
    _asked, review = _reviewed("no envelope here", rc=1)

    assert "BEEVERFORGE_REVIEW_TIMEOUT" not in review.summary


@pytest.mark.parametrize("summary,unfinished,counted", [
    ("stopped (`BEEVERFORGE_REVIEW_TIMEOUT`, in seconds)", True, {"review.time": 1}),
    ("stopped (`BEEVERFORGE_REVIEW_TIMEOUT`, in seconds)", False, {}), ("rc=1", True, {})])
def test_a_review_the_clock_stopped_is_counted_for_its_project(summary, unfinished, counted):
    """Once for each reading the clock stopped: one that judged nothing is asked once more, and the
    reading that came to a verdict reached no limit."""
    from beeverforge.orchestrator.machine import JobRunner

    runner = object.__new__(JobRunner)
    runner.project = SimpleNamespace(name="shop")
    runner.manifest = Manifest(validate={"test": "true"})
    runner.events = SimpleNamespace(emit=lambda _event: None)
    readings = [ReviewResult(decision="rejected", score=0, summary=summary,
                             did_not_complete=unfinished),
                ReviewResult(decision="approved", score=9, summary="read")]
    runner.reviewer = SimpleNamespace(review=lambda **_k: readings.pop(0))
    from beeverforge.adapters.reviewer.base import ReviewInput

    runner._review(sandbox=None, workspace=None, review_input=ReviewInput(
        ticket=_document_card(NOTE), diff="+x", validations=[]))

    assert limits.counted("shop") == counted and len(readings) == (0 if unfinished else 1)


# ── the plan of a card ──────────────────────────────────────────────────────────────────────────

def _steps(*criteria):
    return [{"criterion": n, "check": "gate:test", "notes": f"step {at}"}
            for at, n in enumerate(criteria)]


def test_a_plan_of_more_than_twenty_steps_is_read_whole():
    from beeverforge.runtime import rehearsal

    plan = rehearsal.parse({"plan": _steps(*range(1, 46)), "missing": [
        {"needed": f"file {n}", "kind": "material", "criterion": n} for n in range(1, 30)]})

    assert [s.criterion for s in plan.steps] == list(range(1, 46)) and len(plan.missing) == 29


def test_a_plan_past_its_bound_keeps_the_first_step_of_every_criterion_and_says_the_rest(
        monkeypatch):
    from beeverforge.runtime import rehearsal

    monkeypatch.setattr(rehearsal, "STEPS_MAX", 4)
    plan = rehearsal.parse({"plan": _steps(1, 1, 1, 2, 1, 3)}, project="shop")

    assert [(s.criterion, s.notes) for s in plan.steps] == [
        (1, "step 0"), (1, "step 1"), (2, "step 3"), (3, "step 5")]
    assert [(n.criterion, n.text) for n in plan.notes] == [
        (0, "2 of 6 steps of this plan were left out")]
    assert limits.counted("shop") == {"rehearsal.steps": 1}


def test_what_is_missing_and_the_details_are_bounded_the_same_way(monkeypatch):
    from beeverforge.runtime import rehearsal

    monkeypatch.setattr(rehearsal, "MISSING_MAX", 1)
    plan = rehearsal.parse({"missing": [
        *({"needed": f"file {n}", "kind": "material", "criterion": n} for n in (1, 2)),
        *({"needed": f"detail {n}", "kind": "decision", "criterion": n} for n in (1, 2))]},
        project="shop")

    assert len(plan.missing) == 1 and len(plan.notes) == 3
    assert limits.counted("shop") == {"rehearsal.missing": 1, "rehearsal.notes": 1}


def test_the_executor_is_handed_the_whole_plan_and_the_gates_read_its_end(git_bed, tmp_path):
    """A harness's summary is its first thousand characters: the planner's estimate, its verdict
    and the plan's last steps were in none of it."""
    from beeverforge.adapters.agent.claude_code import _summarize
    from beeverforge.contracts import AgentRunResult
    from tests.a_product_with_its_context import a_code_repository
    from tests.test_every_review_reads_the_documents_the_card_cites import _Approves, _runner

    plan = "A step of the plan.\n" * 100 + "THE LAST STEP"
    seen = []

    class _Plans:
        name = "planner"

        def plan(self, *, sandbox, workspace, context):
            stream = json.dumps({"type": "result", "subtype": "success", "result": plan})
            return AgentRunResult(ok=True, raw_output=stream,
                                  summary=_summarize({"result": plan}, True, None))

        def execute(self, *, sandbox, workspace, context):
            seen.append(context.plan)
            return AgentRunResult(ok=False, summary="stopped here", pause_reason="rate_limit")

    runner = _runner(tmp_path, a_code_repository(git_bed, tmp_path / "repo"), _Approves(),
                     docs_repo="")
    runner.agent = _Plans()
    runner.manifest = Manifest(validate={"test": "true"}, planner_stage=True)
    runner.run("#31")

    assert seen and seen[0] == plan


def test_an_agents_summary_that_was_cut_says_so():
    from beeverforge.adapters.agent.claude_code import SUMMARY_MAX, _summarize

    long = _summarize({"result": "s" * (SUMMARY_MAX + 200)}, False, None)

    assert long == "s" * SUMMARY_MAX + " [… cut here: 200 of 1200 characters were left out]"
    assert _summarize({"result": "s" * SUMMARY_MAX}, False, None) == "s" * SUMMARY_MAX


# ── the criteria a merge asks the proof of ──────────────────────────────────────────────────────

def _card_of(count: int) -> Ticket:
    return Ticket(id="#9", title="t", objective="o", repo="o/app", acceptance_criteria=[
        AcceptanceCriterion(text=f"criterion {n}", verified_by="after-merge")
        for n in range(1, count + 1)])


def test_every_criterion_of_a_large_card_is_asked_its_proof():
    from beeverforge.orchestrator.machine import _the_plan

    plan = _the_plan(_card_of(75), (), "shop")

    assert len(plan["proofs"]) == len(plan["criteria"]) == len(plan["after_merge"]) == 75
    assert limits.counted("shop") == {}


def test_the_criteria_past_what_a_result_keeps_hold_the_merge(monkeypatch):
    """They were forgotten, and nothing asked their proof when the change merged."""
    from beeverforge.orchestrator import machine
    from beeverforge.review.plan import verify

    monkeypatch.setattr(machine, "CRITERIA_KEPT", 3)
    plan = machine._the_plan(_card_of(5), (), "shop")

    assert plan["criteria"][-1] == "2 of 5 criteria were left out" and plan["proofs"][-1] == ""
    assert len(plan["after_merge"]) == 3
    held = verify(plan["proofs"], criteria=plan["criteria"])
    assert held.holds and held.undecided == (3,)
    assert not verify(plan["proofs"][:3], criteria=plan["criteria"][:3]).holds
    assert limits.counted("shop") == {"card.criteria": 1}


# ── the log of a red build ──────────────────────────────────────────────────────────────────────

def test_a_red_builds_log_is_as_long_as_the_setting_says_and_is_counted_when_cut(monkeypatch):
    from beeverforge.adapters.forge import base

    monkeypatch.delenv("BEEVERFORGE_CI_LOG_MAX", raising=False)
    assert limits.ci_log_max() == 20_000
    monkeypatch.setenv("BEEVERFORGE_CI_LOG_MAX", "9000")
    assert limits.ci_log_max() == 9_000
    monkeypatch.setenv("BEEVERFORGE_CI_LOG_MAX", "9000000")
    assert limits.ci_log_max() == 100_000, "past what a box's environment takes as one value"

    log = "\n".join(f"line {n}" for n in range(5_000)) + "\n##[error] it broke\n" + "end\n" * 50
    for excerpt in (base.error_anchored_excerpt(log, 6_000), base.truncated_tail(log, 6_000)):
        assert base.log_cut_from(excerpt) == len(log)
    assert base.log_cut_from("a whole log") == 0


def test_a_log_that_was_cut_for_a_repair_is_counted_for_its_project(monkeypatch):
    from beeverforge.adapters.forge.base import truncated_tail
    from beeverforge.runtime.temporal import activities

    class _Enough(Exception): ...

    def stop(*_a, **_k):
        raise _Enough

    monkeypatch.setattr(activities, "ProjectRegistry", lambda: SimpleNamespace(
        get=lambda _n: SimpleNamespace(name="shop")))
    monkeypatch.setattr(activities, "_ref_repo", lambda *_a: ("o/r", "9"))
    monkeypatch.setattr(activities, "carries_findings", stop)
    for log in (truncated_tail("x" * 30_000, 20_000), "x" * 20_000):
        monkeypatch.setattr(activities, "_nothing_to_repair", lambda *_a, log=log: (None, log))
        with pytest.raises(_Enough):
            activities._run_ci_repair(SimpleNamespace(project="shop", issue="9"), "run")

    assert limits.counted("shop") == {"build.log": 1}


# ── the twenty-first notice of a day ────────────────────────────────────────────────────────────

@pytest.fixture
def inbox(sink, commented):
    from beeverforge.memory import messages
    from beeverforge.ops import notice
    from tests.test_a_role_tells_the_operators_and_never_sends_the_person import _Project

    return SimpleNamespace(
        project=_Project(), notice=notice, messages=messages,
        open=lambda: [m for m in messages.pending("books") if m.token.startswith("notice:")])


def test_the_notices_after_the_twentieth_are_gathered_and_none_is_held_by_the_log_alone(inbox,
                                                                                         caplog):
    say, each = inbox.notice.notify, inbox.notice.PER_DAY
    for n in range(each):
        say(inbox.project, seen=f"defect {n}", card=f"#{100 + n}", conversation="C1")

    caplog.set_level(logging.WARNING)
    first = say(inbox.project, seen="the deploy has no credential", card="#900",
                words="why is it stuck?", conversation="C1")
    second = say(inbox.project, seen="the registry is full", card="#901", conversation="C2")

    assert len(inbox.open()) == each + 1, "the ones past the bound are one notice"
    text = inbox.open()[-1].text
    for said in ("the deploy has no credential", "#900", "why is it stuck?",
                 "the registry is full", "#901"):
        assert said in text
    assert first.bounded and first.inbox and first.id == second.id
    assert first.id in first.said and f"a line of {first.id}" in caplog.text

    again = say(inbox.project, seen="the deploy has no credential", card="#900",
                conversation="C1")
    assert again.again and again.id == first.id and inbox.open()[-1].text == text
    inbox.notice._FILED.clear()      # a worker that started since
    assert say(inbox.project, seen="the deploy has no credential", card="#900").again
    assert inbox.open()[-1].text == text
    assert limits.counted("books") == {}, "nothing was left out"


def test_a_gathering_that_is_full_or_answered_is_followed_by_another(inbox, monkeypatch):
    monkeypatch.setattr(inbox.notice, "PER_DAY", 1)
    monkeypatch.setattr(inbox.notice, "GATHERED", 2)
    ids = [inbox.notice.notify(inbox.project, seen=f"defect {n}", card=f"#{n}").id
           for n in range(100, 104)]
    assert ids[1] == ids[2] != ids[3] and len(inbox.open()) == 3

    last = inbox.open()[-1]
    inbox.messages.answer("books", token=last.token, answer="approve")
    assert inbox.notice.notify(inbox.project, seen="defect", card="#200").id not in ids


def test_the_answer_to_a_gathering_is_told_in_every_conversation_it_gathers(inbox, monkeypatch):
    from beeverforge.product import door

    monkeypatch.setattr(inbox.notice, "PER_DAY", 0)
    inbox.notice.notify(inbox.project, seen="one", card="#1", conversation="C1")
    inbox.notice.notify(inbox.project, seen="two", card="#2", conversation="C2")
    told = []
    monkeypatch.setattr(door, "announce_now",
                        lambda *_a, conversation, **_k: told.append(conversation) or True)

    inbox.notice.answered(inbox.project, token=inbox.open()[-1].token, answer="approve")

    assert sorted(told) == ["C1", "C2"]


@pytest.mark.parametrize("how", ["no room left", "the inbox refused", "the inbox broke"])
def test_a_notice_no_inbox_takes_is_the_logs_and_counted(inbox, monkeypatch, caplog, how):
    monkeypatch.setattr(inbox.notice, "PER_DAY", 0)
    if how == "no room left":
        monkeypatch.setattr(inbox.notice, "GATHERINGS", 0)
    elif how == "the inbox refused":
        monkeypatch.setattr(inbox.messages, "ask", lambda *_a, **_k: False)
    else:
        real = inbox.messages.asked
        calls = []

        def asked(name, **how_read):
            calls.append(name)
            if len(calls) > 1:
                raise RuntimeError("the store went away")
            return real(name, **how_read)

        monkeypatch.setattr(inbox.messages, "asked", asked)

    told = inbox.notice.notify(inbox.project, seen="one", card="#1")

    assert told.bounded and not told.inbox and "held by the line above alone" in caplog.text
    assert limits.counted("books") == {"operators.notices": 1}


@pytest.mark.parametrize("language,words", [("en", "your answer is for all of them"),
                                            ("pt-BR", "a sua resposta vale para todos eles")])
def test_the_gathering_says_what_it_is_in_the_projects_language(inbox, monkeypatch, language,
                                                                words):
    monkeypatch.setattr(inbox.notice, "PER_DAY", 0)
    inbox.notice.notify(inbox.project, seen="one", words="help", card="#1", language=language)

    assert words in inbox.open()[0].text and "“help”" in inbox.open()[0].text


# ── what the two roles are handed ───────────────────────────────────────────────────────────────

def test_the_tech_lead_is_told_when_a_verdict_or_a_job_was_cut(monkeypatch):
    """It was headed "What the reviewer said, whole" and ended at its 14,000th character."""
    from beeverforge.roles import techlead_tools as tools

    job = {"state": "on_hold", "action": {"why": "a" * 12_000}, "verdict": {"summary": "v" * 20_000}}
    monkeypatch.setattr(tools, "_job", lambda *_a: job)
    monkeypatch.setattr(tools, "_pr_of", lambda *_a: "")
    monkeypatch.setattr(tools.product, "read_card", lambda *_a, **_k: "the card")
    monkeypatch.setattr(tools, "_ref", lambda _d, number: number)
    monkeypatch.setattr(tools.limits, "rows", lambda *_a, **_k: [])
    desk = SimpleNamespace(project=SimpleNamespace(name="shop"))

    said = tools.look(desk, "7")

    assert said.count("characters were left out]") == 2 and "said, whole" not in said
    assert limits.counted("shop") == {"techlead.job": 1, "techlead.verdict": 1}


def test_a_session_is_told_when_its_notes_or_a_comment_were_cut(monkeypatch, tmp_path):
    from beeverforge.roles import product_tools, techlead_session

    project = SimpleNamespace(name="shop")
    (tmp_path / techlead_session.BENCH).mkdir()
    (tmp_path / techlead_session.BENCH / techlead_session.NOTES).write_text("n" * 9_000)
    monkeypatch.setattr(techlead_session, "home", lambda _p: tmp_path)
    assert "1000 of 9000 characters were left out" in techlead_session._what_it_knew(project)

    comments = [SimpleNamespace(body="c" * 1_600, author="ana", created_at="2026-12-19")]
    module = SimpleNamespace(_tracker=lambda: SimpleNamespace(comments=lambda *_a, **_k: comments))
    monkeypatch.setattr(product_tools, "_board", lambda _d: [SimpleNamespace(
        number="7", column="Doing", state="open", title="t", body="b")])
    monkeypatch.setattr(product_tools, "_readable", lambda _d, found: found)
    for name in ("_what_it_waits_for", "_behind_its_waits"):
        monkeypatch.setattr(product_tools, name, lambda *_a, **_k: "")
    said = product_tools.read_card(SimpleNamespace(
        project=project, module=lambda: module, turn="t1"), "7")

    assert "100 of 1600 characters were left out" in said
    assert limits.counted("shop") == {"techlead.notes": 1, "product.comment": 1}


# ── the job names its project to the count ──────────────────────────────────────────────────────

def test_what_a_job_cuts_is_counted_for_its_project(tmp_path, monkeypatch):
    from beeverforge.orchestrator.machine import JobRunner
    from beeverforge.orchestrator.size_rule import _MAX_RULE_CHARS

    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "60000")
    manifest = _rules(tmp_path, "r" * (_MAX_RULE_CHARS + 60_000))
    manifest.docs.size_rule = "docs/rules/0.md"
    runner = object.__new__(JobRunner)
    runner.project, runner.manifest = SimpleNamespace(name="shop"), manifest
    runner.repo_path = tmp_path

    handed = runner._review_constraints(_document_card(NOTE), "+x", [])
    assert runner._plan_gate(_document_card(NOTE), "a plan", None, "branch") is None

    assert "characters were left out" in handed["constraints"][0] + handed["guidelines"][0]
    assert limits.counted("shop") == {
        "review.records": 1, "review.guidelines": 1, "size.rule": 1}


def test_the_diagnosis_reads_the_log_it_was_given_from_its_first_error(monkeypatch):
    """The log is cut around its errors, and it was cut again to its last 6,000 characters."""
    from beeverforge.techlead import diagnosis

    monkeypatch.setattr(diagnosis, "_why_its_deploy_failed", lambda *_a: "")
    said = diagnosis._situation(SimpleNamespace(name="shop"), issue="9", state="on_hold",
                                note="red", tracker=SimpleNamespace(),
                                ci_log="##[error] the first\n" + "x" * 12_000)

    assert "##[error] the first" in said
