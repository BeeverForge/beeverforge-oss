"""A card of a requirement that only its writer can mend is never handed to the person: the next
round of the breakdown asks for it again, with a bound, and when it keeps failing the operators are
told. The person reads, in their language and with no word of the factory's, which card could not
be written yet, what happens next, and that they need do nothing.

THE DEFECT. A requirement is broken into cards by the Tech Lead; each card passes the floor
(`cards.vet_issue`, `readiness`) and a refused one gets one redraft. When the redraft was refused
too, the person who asked for the breakdown read `voice`'s `not_vetted` sentence, seen in a pt-BR
test as "the front (“frente”) “Add the review queue” did not pass the automatic review … its
proof: 1 “[ ] c”": an internal word ("frente"), the criterion quoted with its markup, a gap only
the card's writer can fill handed to the person as theirs, and no next step. A title still too long after its rewrites
was told the same way: "ask for the breakdown again so it comes back with a shorter title".

WHO MENDS WHAT (`cards.the_requesters`). Only the requester can answer what the requirement itself
leaves open (the judge's `decides_open_question`), and that is still asked of them, plainly. Every
other refusal — a criterion that names no proof, a title still too long, a judge that could not be
read — is the writer's.

Every outcome, each through the real `file_issues`, the real `_vetter` over the real floor, and
the real notice to the operators (`ops/notice.py`): written; rewritten and written; retried;
told to the operators; refused for the person's reason. And the rounds themselves, on this file's
own engine: the real `ProductBreakdownWorkflow` runs the next round when a front asks for it, and
never more than `BREAKDOWN_ROUNDS`.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.memory import messages
from beeverforge.product import cards, confirm
from beeverforge.product.authoring import NOT_VALID
from beeverforge.product.role import IssueDraft
from beeverforge.runtime.temporal.io import ProductBreakdownInput
from tests.test_a_refused_front_files_its_dependents_as_waiting import _module, _Tracker

TITLE = "Add the review queue"
#: A title over `cards.TITLE_LIMIT`, which the floor refuses until a rewrite fits.
LONG = ("Add the review queue where every delivered version of the monthly report waits for the "
        "person who signs it off")
#: Words of the factory a person must not read about a card it could not write.
INTERNAL = {"en": ("[ ]", "front", "automatic review", "proof", "Tech Lead", "floor", "criterion",
                   "breakdown again"),
            "pt-BR": ("[ ]", "frente", "revisão automática", "prova", "Tech Lead", "critério",
                      "quebra de novo")}
NOTHING_TO_DO = {"en": "nothing you need to do", "pt-BR": "você não precisa fazer nada"}
RETRYING = {"en": "trying again", "pt-BR": "tentar de novo"}


def _front(title: str = TITLE, *, proven: bool = True) -> IssueDraft:
    return IssueDraft(title=title, objective="Every delivered version waits for its sign-off.",
                      acceptance_criteria=["The delivered version is listed for its sign-off"],
                      proves_with=["test"] if proven else [], cites=66, depends_on=[])


def _redrafts(*answers):
    """The redraft's engine, scripted: each call answers the next draft (a dict as JSON, None as
    no answer at all)."""
    queue = list(answers)

    def in_a_room(project, harness, phase):
        def ask(prompt):
            answer = queue.pop(0) if queue else None
            return "" if answer is None else json.dumps(answer, ensure_ascii=False)
        return ask

    return in_a_room


def _break_down(tmp_path, monkeypatch, front, *redrafts, language="en", rounds_left=0):
    """The real `file_issues`, with the real vet over the real floor, a decomposition answering
    `front` and the redraft answering `redrafts`."""
    tracker = _Tracker()
    mod, requirement = _module(tmp_path, monkeypatch, tracker, [front])
    mod.project = mod.project.model_copy(update={"language": language, "channel": "panel"})
    monkeypatch.setattr(cards, "in_a_room", _redrafts(*redrafts))
    results = mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None,
                              conversation="C1", rounds_left=rounds_left)
    return results, tracker, mod


def _told(results, language="en", *, asked_for=True) -> str:
    return confirm.breakdown_told(SimpleNamespace(name="books", language=language), 66, results,
                                  asked_for=asked_for, module=SimpleNamespace(),
                                  language=language)


def _notices() -> list:
    return [m for m, _closed in messages.asked("books") if m.token.startswith("notice:")]


class _Sink:
    """The deployment's records, in memory: where the operators' inbox keeps its notices."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, rec) -> bool:
        self.rows.append({"project": rec.project, "kind": rec.kind, "ts": rec.ts,
                          "extra": dict(rec.extra)})
        return True

    def of_kind(self, project: str, kind: str, limit: int) -> list[dict]:
        rows = [r for r in self.rows if r["project"] == project and r["kind"] == kind]
        rows.sort(key=lambda r: str(r["ts"]))
        return rows[-limit:]


@pytest.fixture(autouse=True)
def _the_inbox_is_this_tests(monkeypatch):
    from beeverforge.ops import notice
    from tests.the_sink_door import SINK_DOOR

    s = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: s)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: s.of_kind(project, kind, limit))
    notice._reset_for_tests()
    yield
    notice._reset_for_tests()


def _plain(text: str, language: str) -> None:
    for word in INTERNAL[language]:
        assert word not in text, (word, text)


# ── 1. written, and rewritten and written ────────────────────────────────────────────────────────

def test_a_card_the_floor_accepts_is_written(tmp_path, monkeypatch):
    results, tracker, _ = _break_down(tmp_path, monkeypatch, _front())

    assert tracker.created == [TITLE] and [r.ok for r in results] == [True]
    assert not results[0].retry and not results[0].notice and _notices() == []


def test_a_card_rewritten_once_is_written_and_nobody_is_asked(tmp_path, monkeypatch):
    results, tracker, _ = _break_down(tmp_path, monkeypatch, _front(proven=False),
                                      {"proves_with": ["test"]})

    assert tracker.created == [TITLE] and [r.ok for r in results] == [True]
    assert not results[0].retry and not results[0].notice and _notices() == []
    assert _told(results).startswith("Requirement 66 became"), _told(results)


# ── 2. retried: a round is left ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_a_card_only_its_writer_can_mend_is_asked_again_and_the_person_need_do_nothing(
        tmp_path, monkeypatch, language):
    results, tracker, _ = _break_down(tmp_path, monkeypatch, _front(proven=False), None,
                                      language=language, rounds_left=1)

    [result] = results
    assert tracker.created == [] and not result.ok and result.refusal == NOT_VALID
    assert result.retry is True and result.notice == "", "the next round is not asked for it"
    assert _notices() == [], "the operators were told while a round was still left"
    for said in (result.detail, _told(results, language)):
        assert f"“{TITLE}”" in said or f"'{TITLE}'" in said, said
        assert RETRYING[language] in said and NOTHING_TO_DO[language] in said, said
        _plain(said, language)


def test_a_title_still_too_long_after_its_rewrites_is_filed_shortened_and_asks_nobody(
        tmp_path, monkeypatch):
    """Nothing is left for the person or the writer to mend: the card is filed, cut at a word, with
    its whole title on it."""
    assert len(LONG) > cards.TITLE_LIMIT
    results, tracker, _ = _break_down(tmp_path, monkeypatch, _front(LONG), None, rounds_left=1)

    [result] = results
    assert result.ok and result.retry is False
    [title] = tracker.created
    assert len(title) <= cards.TITLE_LIMIT and title.endswith("…")
    assert LONG.startswith(title[:-1].rstrip())


# ── 3. told to the operators: no round is left ───────────────────────────────────────────────────

@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_when_no_round_is_left_the_operators_are_told_and_the_person_reads_so(
        tmp_path, monkeypatch, language):
    from beeverforge.ops.notice import id_of
    from beeverforge.product.voice import operators_told

    results, tracker, _ = _break_down(tmp_path, monkeypatch, _front(proven=False), None,
                                      language=language, rounds_left=0)

    [result] = results
    assert tracker.created == [] and not result.ok and result.retry is False
    (row,) = _notices()
    assert result.notice == id_of(row.token)
    # WHAT THE OPERATORS READ: the card, its requirement and what the review found
    assert TITLE in row.text and "66" in row.text and "1 “" in row.text, row.text
    told = operators_told(result.notice, language=language)
    for said in (result.detail, _told(results, language)):
        assert TITLE in said and told.rstrip(".") in said, said
        _plain(said, language)


def test_the_same_card_failing_again_the_same_day_is_one_notice(tmp_path, monkeypatch):
    _break_down(tmp_path, monkeypatch, _front(proven=False), None)
    again, _, _ = _break_down(tmp_path, monkeypatch, _front(proven=False), None)

    assert len(_notices()) == 1
    assert again[0].notice and "already" in again[0].detail, again[0].detail


# ── 4. refused for the person's reason: still asked, plainly ─────────────────────────────────────

QUESTION, PROPOSED = "Should archived reports wait for a sign-off too?", "No, only new ones"


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_a_question_the_requirement_leaves_open_is_still_asked_of_the_person(
        tmp_path, monkeypatch, language):
    from beeverforge.product.module import ProductModule

    rubric = cards.load_rubric("")
    answer = json.dumps({
        "scores": {c.id: rubric.high for c in rubric.criteria},
        "evidence": {c.id: "the card says it" for c in rubric.criteria},
        "critical": ["decides_open_question"],
        "findings": ["the card decides whether archived reports wait"],
        "told": ["the card decides whether archived reports wait"],
        "ask": QUESTION, "proposed": PROPOSED})
    monkeypatch.setattr(ProductModule, "_card_judge", lambda self, harness: (lambda p: answer))

    results, tracker, _ = _break_down(tmp_path, monkeypatch, _front(), language=language,
                                      rounds_left=1)

    [result] = results
    assert tracker.created == [] and not result.ok and result.refusal == NOT_VALID
    assert result.retry is False and result.notice == "" and _notices() == [], (
        "a question only the person can answer was taken away from them")
    assert f"“{TITLE}”" in result.detail, result.detail
    said = _told(results, language)
    assert QUESTION in said and PROPOSED in said, said
    assert "frente" not in result.detail and "[ ]" not in said, said


# ── 5. the acceptance's own breakdown is not asked to be asked again ─────────────────────────────

def test_an_acceptance_whose_card_is_retried_is_not_told_to_ask_again(tmp_path, monkeypatch):
    results, _, _ = _break_down(tmp_path, monkeypatch, _front(proven=False), None,
                                rounds_left=1)

    said = _told(results, asked_for=False)

    assert RETRYING["en"] in said and NOTHING_TO_DO["en"] in said, said
    assert "ask me" not in said, said


# ── 6. the sentences, in every language ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("reason", ["rewriting", "because_rewriting", "operators_told",
                                    "because_operators_told", "not_vetted"])
def test_each_sentence_is_said_in_portugal_through_the_rewrite(reason):
    from beeverforge.language.pt_pt import to_pt_pt
    from beeverforge.product.voice import breakdown_said

    values = {"title": TITLE, "why": "w", "told": "T"}
    brazil = breakdown_said(reason, language="pt-BR", **values)

    assert breakdown_said(reason, language="pt-PT", **values) == to_pt_pt(brazil)
    assert breakdown_said(reason, language="en", **values) != brazil


# ── 7. the rounds, on the engine ─────────────────────────────────────────────────────────────────

TQ = "test-a-card-only-its-writer-can-mend"
#: What each round of the breakdown was handed, in order.
ROUNDS: list = []
#: How many rounds answer with a front to ask for again.
RETRYING_ROUNDS = {"n": 0}


@activity.defn(name="product_role_break_down")
async def _a_round(inp: ProductBreakdownInput) -> list[dict]:
    ROUNDS.append(inp)
    again = len(ROUNDS) <= RETRYING_ROUNDS["n"] and inp.rounds_left > 0
    return [{"ok": not again, "ref": "" if again else "#41", "front": TITLE, "retry": again,
             "detail": "", "existed": False, "nothing_to_build": False}]


@pytest.fixture
async def env():
    """This file's own ephemeral engine (`conftest.OWNS_ITS_ENGINE`)."""
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _rounds(env, retrying: int) -> list[dict]:
    from beeverforge.runtime.temporal.workflow import ProductBreakdownWorkflow

    ROUNDS.clear()
    RETRYING_ROUNDS["n"] = retrying
    async with Worker(env.client, task_queue=TQ, workflows=[ProductBreakdownWorkflow],
                      activities=[_a_round]):
        return await env.client.execute_workflow(
            ProductBreakdownWorkflow.run,
            ProductBreakdownInput(project="acme", number=66, actor="bia", asked_for=True),
            id=f"breakdown-{uuid.uuid4()}", task_queue=TQ)


@pytest.mark.owns_its_engine
async def test_a_front_asked_for_again_gets_the_next_round_and_its_answer_is_the_last(env):
    from beeverforge.runtime.temporal.io import BREAKDOWN_ROUNDS

    filed = await _rounds(env, retrying=1)

    assert len(ROUNDS) == 2 <= BREAKDOWN_ROUNDS
    assert [r.rounds_left for r in ROUNDS] == [BREAKDOWN_ROUNDS - 1, BREAKDOWN_ROUNDS - 2]
    assert [r["ok"] for r in filed] == [True], filed


@pytest.mark.owns_its_engine
async def test_the_rounds_stop_at_the_bound_and_the_last_has_none_left(env):
    from beeverforge.runtime.temporal.io import BREAKDOWN_ROUNDS

    filed = await _rounds(env, retrying=99)

    assert len(ROUNDS) == BREAKDOWN_ROUNDS
    assert ROUNDS[-1].rounds_left == 0, "the last round was told another one follows"
    assert [r["retry"] for r in filed] == [False], filed


@pytest.mark.owns_its_engine
async def test_a_breakdown_with_nothing_to_ask_again_runs_one_round(env):
    await _rounds(env, retrying=0)

    assert len(ROUNDS) == 1


# ── 8. the round reaches the module, and each round is told ─────────────────────────────────────

async def test_the_worker_hands_the_round_to_the_breakdown(monkeypatch):
    from beeverforge.product.module import ProductModule
    from beeverforge.runtime.temporal import activities

    asked: list[dict] = []

    def break_down(self, number, **kw):
        asked.append(kw)
        return []

    monkeypatch.setattr(activities, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda _n: SimpleNamespace(name="acme")))
    monkeypatch.setattr(ProductModule, "__init__", lambda self, project, **kw: None)
    monkeypatch.setattr(ProductModule, "break_down", break_down)

    await activities.product_role_break_down(ProductBreakdownInput(
        project="acme", number=66, actor="bia", asked_for=True, rounds_left=1))

    assert [kw.get("rounds_left") for kw in asked] == [1], asked


async def test_each_round_is_told_to_the_conversation_under_its_own_id(monkeypatch):
    from beeverforge.product import door
    from beeverforge.runtime.temporal import activities

    ids: list[str] = []

    async def _announce(project, *, id, conversation, text, room="", client=None):
        ids.append(id)
        return SimpleNamespace(accepted=True)

    monkeypatch.setattr(door, "announce", _announce)
    monkeypatch.setattr(confirm, "breakdown_told", lambda *a, **k: "said")
    project = SimpleNamespace(name="acme", language="en")
    for left in (1, 0):
        await activities._tell_the_breakdown(project, ProductBreakdownInput(
            project="acme", number=66, actor="bia", asked_for=True, conversation="C1",
            rounds_left=left), [])

    assert len(ids) == 2 and len(set(ids)) == 2, (
        f"the second round's telling would be dropped as the first's repeat: {ids}")


def test_the_row_the_panel_and_the_workflow_read_carries_the_retry_and_the_notice():
    from beeverforge.product.authoring import WriteResult
    from beeverforge.runtime.temporal.activities import _breakdown_row

    asked = _breakdown_row(WriteResult(ok=False, refusal=NOT_VALID, front=TITLE, retry=True))
    told = _breakdown_row(WriteResult(ok=False, refusal=NOT_VALID, front=TITLE, notice="N-1a"))

    assert (asked["retry"], asked["notice"]) == (True, "")
    assert (told["retry"], told["notice"]) == (False, "N-1a")


@pytest.mark.parametrize("reason", ["unbroken", "out_of_time", "already_carried", "not_vetted",
                                    "carried_meanwhile", "rewriting", "because_rewriting",
                                    "operators_told", "because_operators_told"])
def test_no_sentence_of_a_breakdown_names_a_card_by_the_factorys_word_for_it(reason):
    """"Frente" is the factory's word for a part of a requirement; a person reads "cartão"."""
    from beeverforge.product.voice import breakdown_said

    said = breakdown_said(reason, language="pt-BR", title=TITLE, why="w", told="T", ref="#1")

    assert "frente" not in said.lower(), said


def test_the_breakdown_a_person_asks_for_hands_its_round_to_the_filing(tmp_path, monkeypatch):
    """`break_down`, the module's door the worker calls, is what hands the round on."""
    from beeverforge.product.module import ProductModule

    tracker = _Tracker()
    mod, requirement = _module(tmp_path, monkeypatch, tracker, [_front(proven=False)])
    mod.project = mod.project.model_copy(update={"channel": "panel"})
    monkeypatch.setattr(cards, "in_a_room", _redrafts(None))
    monkeypatch.setattr(ProductModule, "_board_or_default", lambda self, board: None)
    requirement.is_promise, requirement.came_from_the_code = True, False

    [result] = mod.break_down(66, actor="<@U1>", asked_for=True, rounds_left=1)

    assert result.retry is True and _notices() == [], result
