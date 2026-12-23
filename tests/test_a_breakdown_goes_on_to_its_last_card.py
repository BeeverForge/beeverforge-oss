"""A requirement with more cards than one round of its breakdown has time for is broken down to its
last card, and a person is never asked to ask again for what the platform can go on with (#1270).

THE DEFECT. Past forty-five minutes a round started no new card and told the person to ask for the
breakdown again. The one that runs inside a person's turn had no thought for the turn's own fifteen
minutes: the turn was ended from outside with the requirement written and nothing asked about it.
"""

# ruff: noqa: F811 — the fixtures are imported to be used by name
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.worker import Worker

from beeverforge.observability import limits
from beeverforge.product import cards, confirm, stop
from beeverforge.product import module as module_
from beeverforge.product.voice import breakdown_said
from beeverforge.runtime.temporal.io import (
    BREAKDOWN_GOES_ON,
    BREAKDOWN_ROUNDS,
    ProductBreakdownInput,
)
from tests.test_a_card_only_its_writer_can_mend_is_never_the_persons_task import (  # noqa: F401
    env,
)
from tests.test_the_tech_lead_writes_a_requirements_cards import (
    REQUIREMENT,
    _front,
    _Harness,
    _issues,
    _module,
)


def _broken_down(tmp_path, monkeypatch, *, seconds_each: float, fronts: int = 3, **kw):
    """`fronts` cards, each taking `seconds_each` of a clock the test owns."""
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    techlead = _Harness("tl", _issues(*(_front(f"Parte {n}") for n in range(1, fronts + 1))))
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"), techlead=techlead)
    now = [0.0]
    monkeypatch.setattr(module_.time, "monotonic", lambda: now[0])
    real = mod._file_one

    def filed(*a, **k):
        now[0] += seconds_each
        return real(*a, **k)

    monkeypatch.setattr(mod, "_file_one", filed)
    turn = stop.TurnStop()
    if kw.get("turn"):
        turn.ends_within(kw.pop("turn"))
    with stop.holding(turn):
        return mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None, **kw)


def test_a_round_with_another_after_it_hands_on_what_it_had_no_time_for(tmp_path, monkeypatch):
    results = _broken_down(tmp_path, monkeypatch, seconds_each=1500, rounds_left=1)

    assert [r.ok for r in results] == [True, True, False]
    assert [(r.retry, r.unreached) for r in results] == [(False, False)] * 2 + [(True, True)]
    assert "conta própria" in results[2].because and "peça" not in results[2].detail
    from tests.test_card_maintenance import _project

    assert limits.counted(_project().name)["breakdown.time"] == 1


def test_the_last_round_says_who_goes_on_with_it(tmp_path, monkeypatch):
    [*_, last] = _broken_down(tmp_path, monkeypatch, seconds_each=1500)

    assert (last.retry, last.unreached) == (False, True)
    assert last.detail == breakdown_said("out_of_time", title="Parte 3", language="pt-BR")


def test_a_breakdown_in_a_persons_turn_ends_inside_it_and_says_what_opens_the_rest(tmp_path,
                                                                                   monkeypatch):
    results = _broken_down(tmp_path, monkeypatch, seconds_each=200, turn=600, asked_for=False)

    assert [r.ok for r in results] == [True, True, False], "its last card ends past the turn"
    assert results[2].detail == breakdown_said("out_of_time_agreed", title="Parte 3",
                                               language="pt-BR")
    assert "aprovado" in results[2].because
    asked = _broken_down(tmp_path, monkeypatch, seconds_each=200, turn=600)
    assert asked[2].detail == breakdown_said("out_of_time", title="Parte 3", language="pt-BR"), (
        "the agreement starts no breakdown somebody asked for")


def test_a_card_takes_less_than_what_a_turn_keeps_back_for_it():
    assert cards.A_CARD_SECONDS > 234, "the longest measured on a deployment"
    assert cards.A_CARD_SECONDS * 2 < stop.TURN_SECONDS


@pytest.mark.parametrize("language", ["pt-BR", "en"])
def test_each_way_it_is_gone_on_with_is_said_in_the_persons_language(language):
    said = {then: breakdown_said(f"out_of_time{then}", title="Parte 3", language=language)
            for then in ("", "_next", "_agreed")}
    assert len(set(said.values())) == 3 and all("“Parte 3”" in s for s in said.values())
    why = {breakdown_said(f"because_out_of_time{then}", language=language) for then in said}
    assert len(why) == 3


# ── the rounds, on the engine ───────────────────────────────────────────────────────────────────

ROUNDS: list = []
_CARD = {"ok": True, "ref": "#41", "existed": False, "front": "Parte 1"}
_LEFT = {"ok": False, "ref": "", "existed": False, "front": "Parte 2", "retry": True}


def _round_of(answer):
    @activity.defn(name="product_role_break_down")
    async def round_(inp: ProductBreakdownInput) -> list[dict]:
        ROUNDS.append(inp)
        return answer(len(ROUNDS), inp)
    return round_


async def _run(env, answer) -> list[dict]:
    from beeverforge.runtime.temporal.workflow import ProductBreakdownWorkflow

    ROUNDS.clear()
    async with Worker(env.client, task_queue="goes-on", workflows=[ProductBreakdownWorkflow],
                      activities=[_round_of(answer)]):
        return await env.client.execute_workflow(
            ProductBreakdownWorkflow.run,
            ProductBreakdownInput(project="acme", number=66, actor="bia", asked_for=True),
            id=f"breakdown-{uuid.uuid4()}", task_queue="goes-on")


@pytest.mark.owns_its_engine
async def test_a_requirement_that_takes_four_rounds_is_broken_down_in_four(env):
    def answer(n, _inp):
        return [_CARD] if n == 4 else [_CARD, {**_LEFT, "unreached": True}]

    assert await _run(env, answer) == [_CARD]
    assert [r.rounds_left for r in ROUNDS] == [BREAKDOWN_ROUNDS - 1] * 4, (
        "the writer's own round was spent on a card nobody had tried to write")
    assert [r.gone_on for r in ROUNDS] == [0, 1, 2, 3], "two rounds' tellings are one item"


@pytest.mark.owns_its_engine
async def test_the_rounds_that_go_on_are_bounded(env):
    await _run(env, lambda n, inp: [_CARD, {**_LEFT, "unreached": True,
                                            "retry": inp.rounds_left > 0}])
    assert len(ROUNDS) == BREAKDOWN_GOES_ON + BREAKDOWN_ROUNDS


@pytest.mark.owns_its_engine
@pytest.mark.parametrize("rows", [
    [{**_LEFT, "unreached": True}], [_CARD, _LEFT],
    [{**_CARD, "existed": True}, {**_LEFT, "unreached": True}],
    [{"ok": True, "ref": ""}, {**_LEFT, "unreached": True}]])
async def test_a_round_that_filed_nothing_or_left_nothing_unreached_is_the_writers_own(env, rows):
    await _run(env, lambda n, inp: [{**r, "retry": bool(r.get("retry")) and inp.rounds_left > 0}
                                    for r in rows])
    assert len(ROUNDS) == BREAKDOWN_ROUNDS


async def test_each_rounds_telling_is_an_item_of_its_own(monkeypatch):
    from beeverforge.runtime.temporal import activities as acts

    ids = []

    async def announce(_project, *, id, **_kw):
        ids.append(id)

    async def nothing(*_a):
        return ""

    monkeypatch.setattr("beeverforge.product.door.announce", announce)
    monkeypatch.setattr(confirm, "breakdown_told", lambda *a, **k: "x")
    monkeypatch.setattr(acts, "_asked_about_what_a_person_verifies", nothing)
    for gone_on in (0, 1, 2):
        await acts._tell_the_breakdown(SimpleNamespace(), ProductBreakdownInput(
            project="acme", number=6, conversation="C", rounds_left=1, gone_on=gone_on), [])
    assert ids == ["breakdown-acme-6-left1", "breakdown-acme-6-left1-more1",
                   "breakdown-acme-6-left1-more2"]


def test_the_row_the_rounds_are_decided_by_says_what_was_not_reached():
    from beeverforge.product.authoring import WriteResult
    from beeverforge.runtime.temporal.activities import _breakdown_row

    assert _breakdown_row(WriteResult(ok=False, unreached=True))["unreached"] is True
    assert _breakdown_row(WriteResult(ok=False))["unreached"] is False


# ── a card its two drafts could not write ───────────────────────────────────────────────────────

def test_a_card_given_up_after_its_drafts_is_counted_and_the_operators_read_how_many(tmp_path,
                                                                                     monkeypatch):
    from beeverforge.product import voice

    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    for _ in range(2):
        cards._drafts_spent("shop")
    assert limits.counted("shop") == {"card.drafts": 2}
    assert "up to 2 times" in voice.breakdown_said("operators_seen", title="T", why="w",
                                                   number="REQ-0001", drafts=2, language="en")


def test_both_ways_a_card_is_written_count_the_one_they_give_up(tmp_path, monkeypatch):
    from tests.test_a_card_is_drafted_and_judged_before_the_yes import ISSUE, _vet

    spent = []
    monkeypatch.setattr(cards, "_drafts_spent", spent.append)
    _vet({**ISSUE, "acceptance_criteria": []}, lambda p: "{}", lambda p: None)
    cards.compose(draft=lambda p: None, judge=None, rubric=SimpleNamespace(id="r", version=1),
                  template="", conversation="", request="x", project_name="shop")
    assert len(spent) == 2 and spent[1] == "shop"
