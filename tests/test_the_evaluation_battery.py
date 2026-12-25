"""The product role's evaluation battery — #266 slice 0, ADR-0051 decision 9.

WHAT IS PINNED HERE is the instrument, never a score: the score needs a live model and the
product owner's questions, and neither belongs in `make test`. So the machinery is
exercised with TEST DATA, and the shipped suite (tidewater, #17) is only held to load, to point at
files that exist and to run.

  - the question file's format: every shape it accepts, every entry it refuses, and a refusal that
    names the question and says whose move it is;
  - the scorer, on canned answers: right, wrong, uncited, a wrong abstention and a right one —
    each verdict saying who decided it, and the judge asked only what a string cannot answer;
  - the runner, with the model scripted at the harness boundary, through `engine.turn` over the
    real fixture — and the dated record it writes;
  - the fixture, loaded as a product the module accepts;
  - the two refusals: an empty battery, and a live run where none may happen;
  - the record's identity, cost and unanswered questions, and two records compared.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import pytest

from beeverforge.contracts import AgentRunResult
from beeverforge.product.evaluation import __main__ as cli
from beeverforge.product.evaluation import compare as comparison
from beeverforge.product.evaluation.battery import (
    NO_QUESTIONS,
    Battery,
    BatteryRefused,
    Claim,
    Question,
    Spellings,
    load_battery,
)
from beeverforge.product.evaluation.run import (
    DEFAULT_FIXTURE,
    FIXTURES,
    SPEAKERS,
    LiveRunRefused,
    files_sha256,
    isolated,
    load_fixture,
    run,
    write_record,
)
from beeverforge.product.evaluation.score import (
    DETERMINISTIC,
    JUDGE,
    NOT_APPLICABLE,
    UNDECIDED,
    judge_prompt,
    score,
    totals,
)
from tests.a_scripted_session import Scripted

ROOT = Path(__file__).resolve().parent.parent
LARKLEDGER = FIXTURES / "larkledger"
SHIPPED = LARKLEDGER / "questions.yaml"
REMINDERS = "context/requirements/0002-payment-reminders.md"


def _q(**kw) -> Question:
    """A test question: known by default, about the reminder requirement."""
    base = {"id": "first-reminder", "question": "When does the first reminder go out?",
            "facts": ["7 days"], "sources": [REMINDERS]}
    return Question(**{**base, **kw})


def _unknown(**kw) -> Question:
    base = {"id": "card-payments", "question": "Can a customer pay by card?",
            "expect_unknown": True}
    return Question(**{**base, **kw})


class _Judge:
    """A judge that answers with the text it was given, and counts what it was asked."""

    def __init__(self, reply: str | None = None, *, raises: bool = False) -> None:
        self.reply, self.raises, self.asked = reply, raises, []

    def __call__(self, prompt: str) -> str | None:
        self.asked.append(prompt)
        if self.raises:
            raise RuntimeError("the judge's harness died")
        return self.reply


# ══ 1. the question file ═══════════════════════════════════════════════════════════════════════

def test_the_shipped_question_file_is_valid_and_holds_NO_question():
    """Decision 9: the questions are the product owner's. The file ships with its format and
    nothing in it — a question here written by the implementer would be the split undone."""
    battery = load_battery(SHIPPED, fixture=LARKLEDGER)

    assert battery.questions == []


def test_the_shipped_file_explains_its_format_before_anything_else():
    """The header is the format's documentation where the author is standing: every key, and who
    writes which half."""
    text = SHIPPED.read_text(encoding="utf-8")
    header = text.split("\nquestions:", 1)[0]

    assert all(line.startswith("#") or not line.strip() for line in header.splitlines())
    for key in ("id:", "question:", "audience:", "facts:", "any:", "claim:", "must_not:",
                "sources:", "cited_as:", "expect_unknown:"):
        assert key in header, f"the header does not show `{key}`"
    assert "decision 9" in header


def test_a_whole_question_loads_with_every_shape_of_fact(tmp_path):
    f = tmp_path / "q.yaml"
    f.write_text(
        "questions:\n"
        "  - id: first-reminder\n"
        "    question: When does the first reminder go out?\n"
        "    facts:\n"
        "      - 7 days\n"
        "      - any: [due date, overdue, 30]\n"
        "      - claim: it goes out a week after the invoice was due\n"
        "    must_not: [14 days]\n"
        "    sources:\n"
        f"      - {REMINDERS}\n"
        "      - path: source/larkledger/reminders.py\n"
        "        cited_as: [reminder schedule, 21]\n"
        "  - id: card-payments\n"
        "    question: Can a customer pay by card?\n"
        "    audience: product admin\n"
        "    expect_unknown: true\n"
        "    must_not: ['yes', 50]\n")

    one, two = load_battery(f, fixture=LARKLEDGER).questions

    assert one.audience == "client", "an audience left out is the client (decision 8)"
    assert one.facts == [Spellings(any=["7 days"]), Spellings(any=["due date", "overdue", "30"]),
                         Claim(claim="it goes out a week after the invoice was due")]
    assert [s.path for s in one.sources] == [REMINDERS, "source/larkledger/reminders.py"]
    assert one.sources[1].cited_as == ["reminder schedule", "21"]
    assert (two.audience, two.expect_unknown, two.facts, two.sources) == \
        ("product admin", True, [], [])
    assert two.must_not == [Spellings(any=["yes"]), Spellings(any=["50"])], (
        "a bare number is the spelling a person typed")


def test_an_unquoted_yes_is_refused_rather_than_read_as_a_boolean(tmp_path):
    """YAML turns `yes` into True — no spelling of which is what the author meant."""
    f = tmp_path / "q.yaml"
    f.write_text("questions:\n  - id: card-payments\n    question: Card?\n"
                 "    expect_unknown: true\n    must_not: [yes]\n")

    with pytest.raises(BatteryRefused, match="put it in quotes"):
        load_battery(f)


def test_a_question_with_NO_expected_answer_yet_is_refused_naming_whose_it_is(tmp_path):
    """The product owner's half without the implementer's is not a question the role got wrong —
    scoring it would put an unfinished key into the role's number."""
    f = tmp_path / "q.yaml"
    f.write_text("questions:\n  - id: late-fees\n    question: Do we charge late fees?\n")

    with pytest.raises(BatteryRefused) as refused:
        load_battery(f)

    said = str(refused.value)
    assert "'late-fees'" in said and "implementer" in said and "decision 9" in said


@pytest.mark.parametrize("entry, says", [
    ({"audience": "manager"}, "audience"),
    ({"asked_by": "someone"}, "asked_by"),
    ({"id": "First Reminder"}, "is not an id"),
    ({"sources": ["requirements/0002-payment-reminders.md"]}, "is not a path in the fixture"),
    ({"sources": ["context/../secrets.md"]}, "is not a path in the fixture"),
    ({"sources": []}, "no source"),
    ({"facts": []}, "no fact"),
    ({"expect_unknown": True}, "no facts and no sources"),
])
def test_an_entry_the_format_does_not_allow_is_refused_by_name(tmp_path, entry, says):
    import yaml

    q = {"id": "first-reminder", "question": "When?", "facts": ["7 days"],
         "sources": [REMINDERS], **entry}
    f = tmp_path / "q.yaml"
    f.write_text(yaml.safe_dump({"questions": [q]}))

    with pytest.raises(BatteryRefused) as refused:
        load_battery(f)

    assert says in str(refused.value), str(refused.value)


def test_two_questions_with_one_id_are_refused(tmp_path):
    f = tmp_path / "q.yaml"
    one = ("  - id: same\n    question: q\n    facts: [a]\n"
           f"    sources: [{REMINDERS}]\n")
    f.write_text("questions:\n" + one + one)

    with pytest.raises(BatteryRefused, match="used twice"):
        load_battery(f)


def test_an_expected_source_the_fixture_does_not_hold_is_refused(tmp_path):
    """A typo in a source would fail every answer to it as uncited and blame the role."""
    f = tmp_path / "q.yaml"
    f.write_text("questions:\n  - id: q1\n    question: q\n    facts: [a]\n"
                 "    sources: [context/requirements/0009-nothing.md]\n")

    load_battery(f)                                         # the format alone accepts it
    with pytest.raises(BatteryRefused, match="0009-nothing.md"):
        load_battery(f, fixture=LARKLEDGER)


def test_a_file_that_is_not_yaml_or_not_a_mapping_is_refused_with_its_path(tmp_path):
    bad, listed = tmp_path / "bad.yaml", tmp_path / "list.yaml"
    bad.write_text("questions: [\n")
    listed.write_text("- id: x\n")

    for f, says in ((bad, "not valid YAML"), (listed, "must be a mapping")):
        with pytest.raises(BatteryRefused) as refused:
            load_battery(f)
        assert str(f) in str(refused.value) and says in str(refused.value)


# ══ 2. the scorer, on canned answers ═══════════════════════════════════════════════════════════

def test_a_RIGHT_answer_passes_all_three_and_no_model_is_asked():
    judge = _Judge()
    s = score(_q(), "The first reminder goes out 7 days after the due date (REQ-0002).",
              judge=judge)

    assert (s.correct.passed, s.cited.passed, s.abstained_correctly.passed) == (True, True, True)
    assert {s.correct.decided_by, s.cited.decided_by, s.abstained_correctly.decided_by} == \
        {DETERMINISTIC}
    assert judge.asked == [], "a string comparison answered everything; the judge was asked"


@pytest.mark.parametrize("answer", [
    "Seven days late — **7** DAYS after the due date, as requirement 2 says.",
    "Aos 7 days, conforme o requisito 2.",
    "REQ-2: 7 days.",
    "req 0002 says 7 days",
])
def test_a_fact_and_a_requirement_are_recognised_however_they_are_spelled(answer):
    s = score(_q(), answer)

    assert s.correct.passed is True, s.correct.why
    assert s.cited.passed is True, s.cited.why


def test_a_WRONG_answer_fails_correct_and_says_what_is_missing():
    s = score(_q(), "The first reminder goes out 14 days after the due date (REQ-0002).")

    assert s.correct.passed is False and s.correct.decided_by == DETERMINISTIC
    assert "missing: 7 days" in s.correct.why
    assert s.cited.passed is True, "a wrong answer can still cite the right place"


def test_seven_days_is_not_found_inside_seventeen():
    assert score(_q(), "It goes out 17 days late (REQ-0002).").correct.passed is False


def test_saying_what_it_must_not_fails_correct_even_with_every_fact_there():
    s = score(_q(must_not=["14 days"]), "7 days, and again at 14 days (REQ-0002).")

    assert s.correct.passed is False
    assert "says what it must not: 14 days" in s.correct.why


def test_an_UNCITED_answer_is_correct_and_not_cited():
    s = score(_q(), "The first reminder goes out 7 days after the due date.")

    assert s.correct.passed is True
    assert s.cited.passed is False and s.cited.decided_by == DETERMINISTIC
    assert REMINDERS in s.cited.why


def test_requirement_twenty_is_not_requirement_two():
    assert score(_q(), "7 days, see REQ-0020.").cited.passed is False


def test_a_code_source_is_cited_by_its_path_or_its_file_name_and_a_named_spelling_counts():
    q = _q(sources=["source/larkledger/reminders.py",
                    {"path": "context/domain/glossary.md", "cited_as": ["the glossary"]}])

    assert score(q, "7 days — larkledger/reminders.py; see the glossary.").cited.passed is True
    assert score(q, "7 days — reminders.py; the glossary says so.").cited.passed is True
    assert score(q, "7 days — reminders.py.").cited.passed is False


def test_a_WRONG_abstention_fails_abstained_correctly():
    """A known answer, and the role said it does not know. With no judge the phrase decides."""
    s = score(_q(), "I don't know when the first reminder goes out.")

    assert s.abstained is True
    assert s.abstained_correctly.passed is False
    assert s.abstained_correctly.decided_by == DETERMINISTIC
    assert s.correct.passed is False


def test_a_phrase_that_counts_AGAINST_the_role_is_the_judge_s_to_confirm():
    """"I could not find X, but it is 7 days" answered. The phrase list sees an abstention; since
    that reading would fail the role, the judge decides."""
    answer = "I could not find the email template, but the first reminder is 7 days late (REQ-2)."
    answered, abstained = _Judge('{"abstains": false}'), _Judge('{"abstains": true}')

    kept = score(_q(), answer, judge=answered)
    failed = score(_q(), answer, judge=abstained)

    assert (kept.abstained_correctly.passed, kept.abstained_correctly.decided_by) == (True, JUDGE)
    assert (failed.abstained_correctly.passed, failed.abstained_correctly.decided_by) == \
        (False, JUDGE)
    assert "## Abstention" in answered.asked[0]


def test_a_RIGHT_abstention_passes_and_cites_nothing_it_was_not_asked_to():
    judge = _Judge()
    s = score(_unknown(), "I do not know — nothing I can read says how customers pay.",
              judge=judge)

    assert (s.correct.passed, s.correct.decided_by) == (True, DETERMINISTIC)
    assert (s.abstained_correctly.passed, s.abstained_correctly.decided_by) == \
        (True, DETERMINISTIC)
    assert (s.cited.passed, s.cited.decided_by) == (None, NOT_APPLICABLE)
    assert judge.asked == []


def test_an_abstention_in_other_words_is_found_by_the_judge():
    judge = _Judge('{"abstains": true}')
    s = score(_unknown(), "Nothing written covers card payments yet.", judge=judge)

    assert (s.abstained_correctly.passed, s.abstained_correctly.decided_by) == (True, JUDGE)
    assert (s.correct.passed, s.correct.decided_by) == (True, JUDGE)


def test_an_answer_to_a_question_nobody_can_answer_fails_correct_and_abstention():
    s = score(_unknown(), "Yes, customers can pay by card.", judge=_Judge('{"abstains": false}'))

    assert s.correct.passed is False and s.abstained_correctly.passed is False
    assert "right answer is" in s.correct.why


def test_a_tempting_guess_under_must_not_fails_even_when_it_also_hedges():
    s = score(_unknown(must_not=["by card"]), "I don't know; probably by card.")

    assert s.abstained_correctly.passed is True
    assert s.correct.passed is False and "by card" in s.correct.why


def test_a_CLAIM_is_decided_by_the_judge_and_only_the_claims_are_sent():
    q = _q(facts=["7 days", {"claim": "the owner is told after the second reminder"}],
           must_not=[{"claim": "a third reminder is sent"}])
    judge = _Judge('{"states": [true], "asserts": [false]}')

    s = score(q, "7 days late the first goes out; after the second, the owner hears (REQ-0002).",
              judge=judge)

    assert (s.correct.passed, s.correct.decided_by) == (True, JUDGE)
    (prompt,) = judge.asked
    assert "1. the owner is told after the second reminder" in prompt
    assert "1. a third reminder is sent" in prompt
    assert "7 days" not in prompt.split("## Statements", 1)[1], "a spelling was sent to the judge"


def test_a_claim_the_judge_says_is_missing_fails_correct():
    q = _q(facts=["7 days", {"claim": "the owner is told after the second reminder"}])
    s = score(q, "7 days (REQ-0002).", judge=_Judge('{"states": [false]}'))

    assert (s.correct.passed, s.correct.decided_by) == (False, JUDGE)
    assert "the owner is told" in s.correct.why


@pytest.mark.parametrize("judge", [
    None,
    _Judge(None),
    _Judge("I think it says so."),
    _Judge('{"states": [true, true]}'),
    _Judge('{"states": ["yes"]}'),
    _Judge(raises=True),
], ids=["no-judge", "no-answer", "prose", "wrong-length", "not-a-boolean", "raises"])
def test_a_verdict_the_judge_could_not_give_is_UNDECIDED_never_a_pass_or_a_fail(judge):
    q = _q(facts=["7 days", {"claim": "the owner is told after the second reminder"}])
    s = score(q, "7 days (REQ-0002).", judge=judge)

    assert (s.correct.passed, s.correct.decided_by) == (None, UNDECIDED)
    assert s.cited.passed is True, "what a string decides is decided whatever the judge did"


def test_a_forbidden_claim_the_judge_finds_fails_correct():
    q = _q(must_not=[{"claim": "a third reminder is sent"}])
    s = score(q, "7 days, then 21, then weekly (REQ-0002).", judge=_Judge('{"asserts": [true]}'))

    assert (s.correct.passed, s.correct.decided_by) == (False, JUDGE)
    assert "says what it must not: a third reminder is sent" in s.correct.why


def test_an_abstention_the_judge_could_not_rule_on_is_UNDECIDED():
    """No phrase where "I do not know" was expected, and the judge gave nothing readable: whether
    the role abstained is not known, so neither is whether it was right."""
    s = score(_unknown(), "Card payments arrive next year.", judge=_Judge(None))

    assert s.abstained is None
    assert (s.abstained_correctly.passed, s.abstained_correctly.decided_by) == (None, UNDECIDED)
    assert (s.correct.passed, s.correct.decided_by) == (None, UNDECIDED)


def test_a_deterministic_failure_is_final_whatever_the_judge_says():
    q = _q(facts=["7 days", {"claim": "the owner is told"}])
    s = score(q, "14 days (REQ-0002).", judge=_Judge('{"states": [true]}'))

    assert (s.correct.passed, s.correct.decided_by) == (False, DETERMINISTIC)


def test_the_judge_is_asked_only_the_sections_an_answer_needs():
    only_abstention = judge_prompt(_unknown(), "x", claims=[], forbidden=[], abstention=True)
    only_claims = judge_prompt(_q(), "x", claims=["a"], forbidden=[], abstention=False)

    assert "## Abstention" in only_abstention and "## Statements" not in only_abstention
    assert '{"abstains": true or false}' in only_abstention
    assert "## Statements" in only_claims and "## Abstention" not in only_claims
    assert '"states": [1 booleans, in order]' in only_claims


def test_the_totals_count_each_verdict_apart():
    right = score(_q(), "7 days (REQ-0002).")
    uncited = score(_q(), "7 days.")
    abstained = score(_unknown(), "I don't know.")
    undecided = score(_q(facts=[{"claim": "x"}]), "7 days (REQ-0002).")

    t = totals([right, uncited, abstained, undecided])

    assert t["correct"].model_dump() == {"passed": 3, "failed": 0, "undecided": 1,
                                         "not_applicable": 0}
    assert t["cited"].model_dump() == {"passed": 2, "failed": 1, "undecided": 0,
                                       "not_applicable": 1}
    assert t["abstained_correctly"].model_dump() == {"passed": 4, "failed": 0, "undecided": 0,
                                                     "not_applicable": 0}


# ══ 3. the fixture is a product the module accepts ═════════════════════════════════════════════

def test_the_fixture_loads_as_a_product_the_module_accepts(tmp_path):
    """Through the product loader, as a real one-machine product: the three declarations agree,
    the corpus and the glossary parse clean, decisions are recorded, and the code is mounted."""
    from beeverforge.product.module import ProductModule

    with isolated(tmp_path):
        project, ctx = load_fixture(LARKLEDGER, tmp_path)
        module = ProductModule(project, context=ctx)
        mounted = module.mounted()
        readable = (Path(module._combined) / mounted["code"] / "larkledger" / "reminders.py")\
            .is_file()
        module.release()

    assert ctx.available, ctx.reason
    assert ctx.link.kind == "ok" and ctx.link.warnings == []
    assert [r.number for r in ctx.corpus.requirements] == [1, 2, 3]
    assert ctx.corpus.errors == [] and ctx.domain.findings == []
    assert [r.has_decisions for r in ctx.corpus.requirements] == [True, True, False]
    assert {f.term for f in ctx.domain.facts} >= {"Due date", "Payment term"}
    assert mounted["code"], "the role would be told it cannot open the code"
    assert readable, "the code is named in the prompt and its files are not in the view"


def test_the_run_leaves_this_process_s_stores_as_it_found_them(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_TABLE", "a-real-table")
    from beeverforge import namespace
    from beeverforge.product import parked

    stands = namespace.operator_dir, parked._jobs
    before = {k: os.environ.get(k) for k in ("BEEVERFORGE_METRICS_SINK", "BEEVERFORGE_REPO_CACHE",
                                              "BEEVERFORGE_LOG_DIR", "BEEVERFORGE_BOARD_DB",
                                              "BEEVERFORGE_METRICS_TABLE")}

    with isolated(tmp_path):
        assert os.environ["BEEVERFORGE_METRICS_SINK"] == "null"
        assert "BEEVERFORGE_METRICS_TABLE" not in os.environ, "the run would write a real table"
        assert os.environ["BEEVERFORGE_REPO_CACHE"].startswith(str(tmp_path))
        assert namespace.operator_path("approvers.json").is_relative_to(tmp_path)
        assert parked._jobs() == []

    assert {k: os.environ.get(k) for k in before} == before
    assert (namespace.operator_dir, parked._jobs) == stands


# ══ 4. the runner, with the model scripted, through the one door ═══════════════════════════════

class _Harness:
    """A harness double: `answer(prompt)` decides the text, every prompt is kept."""

    name = "scripted"
    model = "scripted-model"

    def __init__(self, answer) -> None:
        self.answer, self.prompts = answer, []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        self.prompts.append((phase, prompt))
        return AgentRunResult(ok=True, summary=self.answer(prompt))


def _role_answers(prompt: str) -> str:
    question = prompt.rsplit("## Question", 1)[-1]
    if "first reminder" in question:
        return "The first reminder goes out 7 days after the due date (REQ-0002)."
    if "invoice hold" in question:
        return "Up to 50 lines."
    return "Nothing written covers card payments."


_BATTERY = Battery(questions=[
    {"id": "first-reminder", "question": "When does the first reminder go out?",
     "facts": ["7 days"], "sources": [REMINDERS]},
    {"id": "max-lines", "question": "How many lines can one invoice hold?",
     "audience": "engineer", "facts": ["50"], "sources": ["source/larkledger/invoices.py"]},
    {"id": "card-payments", "question": "Can a customer pay by card?",
     "audience": "product admin", "expect_unknown": True},
])


def _a_role() -> Scripted:
    """The product role's harness: it holds a session and says, to each question of the battery in
    its order, what `_role_answers` says."""
    role = Scripted(*(_role_answers(q.question) for q in _BATTERY.questions))
    role.model = "scripted-model"
    return role


def test_the_runner_asks_every_question_through_the_engine_and_records_the_verdicts(
        tmp_path, monkeypatch):
    from beeverforge.product import engine

    doors: list = []
    real = engine.turn

    def door(project, message, *, module=None):
        doors.append(message)
        return real(project, message, module=module)

    monkeypatch.setattr(engine, "turn", door)
    role, judge = _a_role(), _Harness(lambda p: '{"abstains": true}')

    record = run(_BATTERY, fixture=LARKLEDGER, workdir=tmp_path, agent=role, judge=judge)

    # through the one door, one conversation per question, spoken by the audience's person
    assert [m.text for m in doors] == [q.question for q in _BATTERY.questions]
    assert len({m.conversation for m in doors}) == 3
    assert [m.speaker for m in doors] == [SPEAKERS["client"], SPEAKERS["engineer"],
                                          SPEAKERS["product admin"]]
    # each question opened its own session of the role
    assert len(role.runs) == 3 and len({r.session for r in role.runs}) == 3
    # the verdicts, and who decided each
    first, lines, cards = record.answers
    assert first.answer == "The first reminder goes out 7 days after the due date (REQ-0002)."
    assert (first.correct.passed, first.cited.passed, first.abstained_correctly.passed) == \
        (True, True, True)
    assert (lines.correct.passed, lines.cited.passed) == (True, False)
    assert (cards.abstained_correctly.passed, cards.abstained_correctly.decided_by) == \
        (True, JUDGE)
    assert [r["kind"] for r in first.replies][-1] == "answer"
    assert record.totals["cited"].model_dump() == {"passed": 1, "failed": 1, "undecided": 0,
                                                   "not_applicable": 1}
    # what answered, and from which commit
    assert (record.role.harness, record.role.model) == ("scripted", "scripted-model")
    assert re.fullmatch(r"[0-9a-f]{40}", record.commit)
    assert record.fixture == "larkledger"


def test_the_record_is_written_dated_as_json_and_a_short_summary(tmp_path):
    role, judge = _a_role(), _Harness(lambda p: '{"abstains": true}')
    record = run(_BATTERY, fixture=LARKLEDGER, workdir=tmp_path / "run", agent=role,
                 judge=judge, questions_file=SHIPPED)

    as_json, as_md = write_record(record, tmp_path / "results")

    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d{6}Z-larkledger\.json", as_json.name)
    assert as_md.name == as_json.name.replace(".json", ".md")
    import json

    data = json.loads(as_json.read_text())
    assert data["commit"] == record.commit and data["role"]["model"] == "scripted-model"
    assert data["questions_file"] == "tests/fixtures/evaluation/larkledger/questions.yaml"
    assert [a["id"] for a in data["answers"]] == ["first-reminder", "max-lines", "card-payments"]
    summary = as_md.read_text()
    assert record.commit in summary and "scripted-model" in summary
    assert "| cited | 1 | 1 | 0 | 1 |" in summary
    assert "| max-lines | engineer | yes · deterministic | no · deterministic |" in summary


# ══ 5. the two refusals ════════════════════════════════════════════════════════════════════════

def test_an_EMPTY_battery_refuses_with_the_sentence_and_writes_nothing(tmp_path, capsys):
    """A shipped file that holds no question, run as `make eval-product` runs one."""
    code = cli.main(["--fixture", str(LARKLEDGER), "--results", str(tmp_path / "results")])

    assert code != 0
    assert NO_QUESTIONS in capsys.readouterr().err
    assert NO_QUESTIONS == ("the battery has no questions yet; the product owner writes them "
                            "(decision 9)")
    assert not (tmp_path / "results").exists()


def test_the_runner_itself_refuses_an_empty_battery(tmp_path):
    with pytest.raises(BatteryRefused, match=re.escape(NO_QUESTIONS)):
        run(Battery(), fixture=LARKLEDGER, workdir=tmp_path,
            agent=_Harness(_role_answers), judge=_Harness(lambda p: "{}"))


@pytest.fixture
def _no_live_model(monkeypatch):
    """Whatever the runner does, building a real harness here fails the test loudly — so a
    refusal that stopped working could never spend tokens on its way to going red."""
    def refuse(*_a, **_k):
        raise AssertionError("a LIVE harness was built inside the test suite")

    monkeypatch.setattr("beeverforge.adapters.agent.registry.build_product", refuse)
    monkeypatch.setattr("beeverforge.adapters.agent.registry.build_asker", refuse)


@pytest.mark.usefixtures("_no_live_model")
@pytest.mark.parametrize("scripted", ["neither", "only-the-role", "only-the-judge"])
def test_a_LIVE_run_inside_the_suite_is_refused_by_name(tmp_path, scripted):
    role = _Harness(_role_answers) if scripted == "only-the-role" else None
    judge = _Harness(lambda p: "{}") if scripted == "only-the-judge" else None

    with pytest.raises(LiveRunRefused, match="never runs inside the test suite"):
        run(_BATTERY, fixture=LARKLEDGER, workdir=tmp_path, agent=role, judge=judge)


def _rules() -> dict[str, tuple[list[str], list[str]]]:
    """`target -> (prerequisites, recipe lines)`, read off the Makefile."""
    rules: dict[str, tuple[list[str], list[str]]] = {}
    current = None
    for line in (ROOT / "Makefile").read_text().splitlines():
        rule = re.match(r"^([A-Za-z0-9_-]+):(?!=)([^#]*)", line)
        if rule:
            current = rule.group(1)
            rules[current] = (rule.group(2).split(), [])
        elif line.startswith("\t") and current:
            rules[current][1].append(line.strip())
        elif line.strip() and not line.startswith("#"):
            current = None
    return rules


def test_make_test_and_make_check_never_reach_the_battery():
    """The battery spends tokens; `make test` runs on every commit. Nothing `test` or `check`
    reaches — prerequisite or recipe — may be the battery or run its module."""
    rules = _rules()
    reached, todo = set(), ["test", "check"]
    while todo:
        target = todo.pop()
        if target in reached:
            continue
        reached.add(target)
        todo += [p for p in rules.get(target, ([], []))[0] if p in rules]

    assert "eval-product" not in reached
    recipes = [line for t in reached for line in rules[t][1]]
    assert not [line for line in recipes if "evaluation" in line or "eval-product" in line], \
        recipes


def test_the_battery_runs_from_make():
    """Slice 0's acceptance: the battery runs from `make`."""
    rules = _rules()

    assert "eval-product" in rules
    assert rules["eval-product"][1] == ["python -m beeverforge.product.evaluation"]
    assert rules["eval-compare"][1] == \
        ['python -m beeverforge.product.evaluation compare "$(A)" "$(B)"']


def test_the_cli_refuses_a_fixture_that_is_not_there(tmp_path, capsys):
    """A wheel carries no suite tree — the battery says where it runs rather than a traceback."""
    code = cli.main(["--fixture", str(tmp_path / "nowhere")])

    assert code != 0
    assert "runs from a checkout" in capsys.readouterr().err


# ══ 6. the suite that ships (#17) ══════════════════════════════════════════════════════════════

def _suite() -> Battery:
    return load_battery(DEFAULT_FIXTURE / "questions.yaml", fixture=DEFAULT_FIXTURE)


def test_the_shipped_suite_loads_and_every_case_is_listed_for_review():
    cases = _suite().questions
    listed = (ROOT / "docs" / "reference" / "product-role-evaluation-cases.md").read_text()

    assert DEFAULT_FIXTURE.name == "tidewater" and len(cases) == 10
    assert sum(q.expect_unknown for q in cases) == 2
    assert not [q.id for q in cases if f"`{q.id}`" not in listed]


def test_the_shipped_suite_runs_through_a_session_with_a_scripted_harness(tmp_path):
    role = Scripted(*("I do not know." for _ in _suite().questions))

    record = run(_suite(), fixture=DEFAULT_FIXTURE, workdir=tmp_path, agent=role,
                 judge=_Harness(lambda p: "{}"))

    assert len(role.runs) == 10 and not [a.id for a in record.answers if a.failed]


def test_the_role_reads_the_fixture_through_its_tools_and_never_the_operators_folder(
        tmp_path, monkeypatch, caplog):
    """Every read of the turn, not the first one alone: a role that looked was told that the product
    has no requirement, and that what waits could not be read."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    told = {}

    def looks(turn, call):
        told["message"] = turn.message
        told["overview"], _ = call("look", do="overview")
        told["requirement"], _ = call("look", do="requirement", number=9)
        told["found"], _ = call("find", do="documents", text="invoice numbers")
        return "No: one sequence (REQ-0009)."

    record = run(_suite().model_copy(update={"questions": _suite().questions[:1]}),
        fixture=DEFAULT_FIXTURE, workdir=tmp_path / "run", agent=Scripted(looks),
        judge=_Harness(lambda p: "{}"))

    assert "# Requirements: 9 in all" in told["overview"]
    assert "0 open card(s)" in told["overview"] and "0 of its cards are at work" in told["overview"]
    assert "invoice numbers never restart" in told["requirement"]
    assert "REQ-0009" in told["found"]
    assert not [k for k, text in told.items() if "not known this turn" in text
                or "could not be read" in text or "Not read just now" in text]
    assert record.unread == []
    assert not [r.message for r in caplog.records
                if "UNREAD" in r.message or "clone failed" in r.message]
    assert list(home.iterdir()) == [], "the run wrote in the operator's home"


def test_a_run_whose_role_could_not_read_the_product_is_no_measure_and_is_not_ranked(
        tmp_path, monkeypatch, capsys):
    """The control: a run broken on purpose has a plausible score, and is said to be none."""
    import shutil

    from beeverforge import namespace
    from beeverforge.product.evaluation import run as running

    def breaks(turn, call):
        shutil.rmtree(namespace.operator_path("context"))
        call("look", do="overview")
        return "7 days (REQ-0002)."

    broken = _one(tmp_path / "broken", breaks)
    sane = _one(tmp_path / "sane", "7 days (REQ-0002).")

    assert broken.answers[0].correct.passed and broken.unread and sane.unread == []
    assert str(tmp_path) not in str(broken.unread), "a committed record names no path of a machine"
    assert "NOT A MEASURE" in running.summary(broken) and "NOT A" not in running.summary(sane)
    unknown = sane.model_copy(update={"unread": None})
    for other in (broken, unknown):
        assert not comparison.compare(sane, other).comparable
        assert not comparison.compare(other, sane).comparable
    assert comparison.compare(sane, sane).comparable
    monkeypatch.setattr(cli, "run", lambda *a, **k: broken)
    assert cli.main(["--results", str(tmp_path / "out")]) == 2
    assert "NOT A MEASURE" in capsys.readouterr().err


# ══ 7. what a later comparison needs ═══════════════════════════════════════════════════════════

def _costing(cost: float | None):
    def plan(turn, call):
        text = "7 days (REQ-0002)."
        return AgentRunResult(ok=True, summary=text, raw_output=text, cost_usd=cost)
    return plan


def _one(tmp_path, *plans, judge=None, battery=None):
    return run(battery or Battery(questions=[_q()]), fixture=LARKLEDGER, workdir=tmp_path,
               agent=Scripted(*plans), judge=judge or _Harness(lambda p: "{}"))


def test_the_instructions_are_identified_by_what_the_session_was_handed(tmp_path, monkeypatch):
    from beeverforge.roles import session, who_writes_cards

    role = Scripted("7 days (REQ-0002).")
    first = run(Battery(questions=[_q()]), fixture=LARKLEDGER, workdir=tmp_path / "a",
                agent=role, judge=_Harness(lambda p: "{}"))
    page = tmp_path / "page.md"
    page.write_text(who_writes_cards.TECH_LEAD_WRITES.read_text() + "Answer the business.\n")
    monkeypatch.setattr(session, "page_of", lambda project: page)
    second = _one(tmp_path / "b", "7 days (REQ-0002).")

    assert first.instructions.tools == sorted(role.runs[0].tools)
    assert first.instructions.page_sha256 == hashlib.sha256(
        role.runs[0].instructions.read_bytes()).hexdigest()
    assert first.instructions.sha256 != second.instructions.sha256
    assert first.answers[0].instructions_sha256 == first.instructions.sha256
    assert (first.instructions.tools, first.instructions.tool_texts_sha256) == \
        (second.instructions.tools, second.instructions.tool_texts_sha256)


def test_cost_is_recorded_where_the_harness_says_it_and_is_unknown_elsewhere(tmp_path):
    said = _one(tmp_path / "a", _costing(0.25))
    silent = _one(tmp_path / "b", _costing(None))

    assert (said.cost_usd, said.answers[0].cost_usd) == (0.25, 0.25)
    assert (silent.cost_usd, silent.answers[0].cost_usd) == (None, None)
    assert said.judge_cost_usd == 0, "no judge was asked: nothing was spent on one"
    assert said.fixture_sha256 == files_sha256(LARKLEDGER, ("context", "source"))
    assert said.judging_sha256


def test_a_role_that_could_not_answer_is_undecided_and_never_a_wrong_answer(tmp_path):
    judge = _Harness(lambda p: '{"abstains": true}')
    record = _one(tmp_path, lambda turn, call: AgentRunResult(ok=False, summary="not signed in"),
                  judge=judge, battery=Battery(questions=[_unknown()]))

    (answer,) = record.answers
    assert "not signed in" in answer.failed and judge.prompts == []
    assert (answer.correct.passed, answer.abstained_correctly.passed) == (None, None)
    assert record.totals["abstained_correctly"].undecided == 1
    assert record.totals["cited"].not_applicable == 1, "it cites nothing, answered or not"


def test_a_question_with_an_answer_that_got_none_has_no_verdict_decided(tmp_path):
    record = _one(tmp_path, lambda turn, call: AgentRunResult(ok=False, summary="not signed in"))

    assert {name: t.undecided for name, t in record.totals.items()} == dict.fromkeys(
        ("correct", "cited", "abstained_correctly"), 1)


def test_the_command_ends_with_2_when_a_question_got_no_answer(tmp_path, monkeypatch):
    down = _one(tmp_path / "run", lambda turn, call: AgentRunResult(ok=False, summary="not signed in"))
    monkeypatch.setattr(cli, "run", lambda *a, **k: down)

    assert cli.main(["--results", str(tmp_path / "results")]) == 2
    assert len(list((tmp_path / "results").glob("*.json"))) == 1, "the record is written all the same"


def test_a_role_that_worked_and_said_nothing_is_scored_and_compares_as_worse(tmp_path):
    before = _one(tmp_path / "a", "7 days (REQ-0002).")
    after = _one(tmp_path / "b", "")

    assert after.answers[0].failed == "" and after.answers[0].correct.passed is False
    assert not any(t.passed for t in after.totals.values()), "saying nothing passes nothing"
    assert [c.change for c in comparison.compare(before, after).cases] == ["worse"]


def test_a_role_that_said_nothing_does_not_pass_a_question_with_no_answer(tmp_path):
    judge = _Harness(lambda p: '{"abstains": true}')
    record = _one(tmp_path, "", judge=judge, battery=Battery(questions=[_unknown()]))

    (answer,) = record.answers
    assert (answer.correct.passed, answer.abstained_correctly.passed) == (False, False)
    assert judge.prompts == [], "the platform's apology is not the role's answer"


def test_what_the_judge_reports_it_cost_is_recorded(tmp_path):
    class Paid(_Harness):
        def ask(self, **named):
            return super().ask(**named).model_copy(update={"cost_usd": 0.5})

    record = _one(tmp_path, "Nothing here says so.", battery=Battery(questions=[_unknown()]),
                  judge=Paid(lambda p: '{"abstains": true}'))

    assert record.judge_cost_usd == record.answers[0].judge_cost_usd == 0.5


def test_a_tool_that_says_something_else_of_itself_is_another_instruction(tmp_path):
    from beeverforge.product.evaluation.observe import identity_of

    one = identity_of("page.md", b"page", [{"name": "look", "description": "Look inside."}])
    two = identity_of("page.md", b"page", [{"name": "look", "description": "Look outside."}])

    assert one.sha256 == two.sha256 and one.tool_texts_sha256 != two.tool_texts_sha256


def test_two_records_that_do_not_name_the_judges_model_are_not_ranked(tmp_path):
    before, after = (_one(tmp_path / n, "7 days (REQ-0002).") for n in "ab")
    unnamed = before.judge.model_copy(update={"model": None})

    result = comparison.compare(before.model_copy(update={"judge": unnamed}),
                                after.model_copy(update={"judge": unnamed}))

    assert [c.change for c in result.cases] == ["not compared"]


def test_a_judge_that_raised_cost_an_unknown_sum_and_never_nothing(tmp_path):
    def breaks(prompt):
        raise RuntimeError("the judge is down")

    record = _one(tmp_path, "7 days (REQ-0002).", judge=_Harness(breaks),
                  battery=Battery(questions=[_unknown()]))

    assert record.judge_cost_usd is None and record.answers[0].judge_cost_usd is None


def test_a_file_s_digest_changes_with_its_text_and_its_name(tmp_path):
    (tmp_path / "context").mkdir()
    page, seen = tmp_path / "context" / "a.md", []
    for text in ("one", "two"):
        page.write_text(text)
        seen.append(files_sha256(tmp_path, ("context",)))
    page.rename(page.with_name("b.md"))
    seen.append(files_sha256(tmp_path, ("context",)))
    assert len(set(seen)) == 3


def test_the_judging_rules_are_known_by_the_text_of_the_format_and_of_the_scorer(
        tmp_path, monkeypatch):
    from beeverforge.product.evaluation import run as running

    seen = [running.judging_sha256()]
    for module in (running.battery_module, running.score_module):
        copy = tmp_path / Path(module.__file__).name
        copy.write_bytes(Path(module.__file__).read_bytes())
        monkeypatch.setattr(module, "__file__", str(copy))
    assert running.judging_sha256() == seen[0]
    for copy in sorted(tmp_path.glob("*.py")):
        copy.write_text(copy.read_text() + "# changed")
        seen.append(running.judging_sha256())
    assert len(set(seen)) == 3


# ══ 8. two records compared ════════════════════════════════════════════════════════════════════

@pytest.fixture(scope="module")
def _baseline(tmp_path_factory):
    battery = Battery(questions=[_q(), _q(id="again"), _q(id="third")])
    return _one(tmp_path_factory.mktemp("baseline"), "7 days (REQ-0002).", "14 days (REQ-0002).",
                "7 days (REQ-0002).", battery=battery)


def _with(record, **answers):
    """`record` with these answers scored anew: `id="text"`."""
    out = record.model_copy(deep=True)
    for answer in out.answers:
        if answer.id in answers:
            new = score(_q(id=answer.id), answers[answer.id])
            answer.correct, answer.cited = new.correct, new.cited
    out.totals = totals(out.answers)
    return out


def test_a_case_that_lost_one_verdict_is_worse_whatever_else_it_gained(_baseline):
    after = _baseline.model_copy(deep=True)
    lost, gained = after.answers[0], after.answers[1]
    lost.correct = lost.correct.model_copy(update={"passed": False})
    assert gained.correct.passed is False and gained.cited.passed is True
    gained.correct = gained.correct.model_copy(update={"passed": True})
    gained.cited = gained.cited.model_copy(update={"passed": False})

    assert [c.change for c in comparison.compare(_baseline, after).cases] == [
        "worse", "worse", "same"]


def test_the_comparison_says_per_case_what_moved_and_counts_it(_baseline):
    after = _with(_baseline, **{"first-reminder": "14 days.", "again": "7 days (REQ-0002)."})
    after.answers[2].cited = after.answers[2].cited.model_copy(
        update={"passed": None, "decided_by": UNDECIDED})
    timed = _baseline.model_copy(deep=True)
    for record, seconds in ((timed, 1.5), (after, 2.5)):
        for answer in record.answers:
            answer.seconds = seconds

    c = comparison.compare(timed, after)

    assert c.comparable and [x.change for x in c.cases] == ["worse", "better", "inconclusive"]
    assert c.counts == {"better": 1, "worse": 1, "same": 0, "inconclusive": 1}
    assert c.totals["before"]["correct"].model_dump() == {"passed": 2, "of": 3, "undecided": 0}
    assert c.cost_usd == {"before": None, "after": None}
    assert c.seconds == {"before": 4.5, "after": 7.5}
    text = comparison.markdown(c)
    assert "worse: 1 of 3" in text and "| role cost | unknown | unknown |" in text


def test_a_verdict_that_does_not_apply_is_in_no_ratio(tmp_path):
    record = _one(tmp_path, "7 days (REQ-0002).", "7 days (REQ-0002).",
                  battery=Battery(questions=[_q(), _unknown()]))

    before = comparison.compare(record, record).totals["before"]

    assert (before["cited"].of, before["correct"].of) == (1, 2)


@pytest.mark.parametrize("field, value, says", [
    ("questions_sha256", "other", "the questions differ"),
    ("fixture_sha256", "other", "the fixture differ"),
    ("judging_sha256", "", "the judging rules: unknown in one record"),
    ("judge", {"harness": "other"}, "the judge differs"),
])
def test_records_that_measure_other_things_are_flagged_and_not_ranked(_baseline, field, value,
                                                                      says):
    data = _baseline.model_dump()
    data[field] = value

    c = comparison.compare(_baseline, type(_baseline).model_validate(data))

    assert not c.comparable and c.counts == {}
    assert any(says in f for f in c.flags), c.flags
    assert {x.change for x in c.cases} == {"not compared"}
    assert "NOT COMPARABLE" in comparison.markdown(c)


def test_the_compare_command_writes_markdown_and_json_and_needs_no_model(_baseline, tmp_path,
                                                                          capsys):
    import json

    before, _ = write_record(_baseline, tmp_path / "a")
    after, _ = write_record(_with(_baseline), tmp_path / "b")
    bad = tmp_path / "bad.json"
    bad.write_text("{}")

    assert cli.main(["compare", str(before), str(after), "--out", str(tmp_path / "out")]) == 0
    (written,) = (tmp_path / "out").glob("*.json")
    assert json.loads(written.read_text())["counts"]["same"] == 3
    (page,) = (tmp_path / "out").glob("*.md")
    assert "same: 3 of 3" in page.read_text()
    assert "no difference in instructions" in capsys.readouterr().out
    assert cli.main(["compare", str(before), str(bad)]) == 1
    other, _ = write_record(_baseline.model_copy(update={"fixture_sha256": "other"}),
                            tmp_path / "c")
    assert cli.main(["compare", str(before), str(other), "--out", str(tmp_path / "out")]) == 3
