"""The Tech Lead acts when asked, within what the person may do, and says what it did (PBI 76580).

The five cases of the card: at once, confirmed once, refused naming who may, production never,
and a sentence that is negated or ambiguous (the exact wording of issue #966) that is never
guessed. The matcher cases are pure; the routing cases go through `perform` with a fake.
"""

from __future__ import annotations

import pytest

from beeverforge.actions import catalog, floor_intents
from beeverforge.actions.base import DENIED, INVALID, Actor, done, refused
from beeverforge.actions.floor_intents import doubt_of, match_floor_intent

BY = Actor(id="ana", admin=True)


# -- 1. at once ------------------------------------------------------------------------------------

@pytest.mark.parametrize("said,intent,ref", [
    ("resume #56", "resume", "56"),
    ("retoma o #56", "resume", "56"),
    ("skip #56", "skip", "56"),
    ("pula o 56", "skip", "56"),
    ("requeue #56", "requeue", "56"),
    ("put #56 back in the queue", "requeue", "56"),
    ("volta o #56 pra fila", "requeue", "56"),
    ("recheck #56", "recheck", "56"),
    ("re-check the deploy of #56", "recheck", "56"),
    ("verifica o deploy do #56 de novo", "recheck", "56"),
    ("reorder #5 #3 #9", "reorder", None),
    ("reordena 5, 3, 9", "reorder", None),
])
def test_a_typed_verb_and_ticket_is_read_as_that_verb(said, intent, ref):
    got = match_floor_intent(said)
    assert got is not None and got[0] == intent, f"{said!r} -> {got}"
    if ref:
        assert got[1].get("ref") == ref
    assert doubt_of(said) is None


def test_the_order_asked_for_is_the_order_carried():
    assert match_floor_intent("reorder #5 #3 #9")[1]["numbers"] == ["5", "3", "9"]
    assert match_floor_intent("reordena 5, 3, 9")[1]["numbers"] == ["5", "3", "9"]


@pytest.fixture
def performed(monkeypatch):
    from beeverforge import actions

    calls: list[tuple[str, dict]] = []

    async def fake(row, *, by, **params):
        calls.append((row, {"by": by, **params}))
        return done(f"{row} done")

    monkeypatch.setattr(actions, "perform", fake)
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize("said,row,params", [
    ("resume #56", "resume", {"issue": "56"}),
    ("skip #56", "skip", {"issue": "56"}),
    ("requeue #56", "card_move", {"issue": "56", "column": "todo"}),
    ("recheck #56", "recheck", {"issue": "56"}),
    ("reorder #5 #3 #9", "product_reorder",
     {"numbers": ["5", "3", "9"], "yes": True}),
])
async def test_an_instruction_is_performed_at_once_with_the_askers_credential(
        said, row, params, performed):
    out = await catalog._floor_say_as_an_intent(said, project="podbeam", by=BY,
                                                confirm_first=True)
    assert out is not None and out.ok
    assert len(performed) == 1
    got_row, got = performed[0]
    assert got_row == row and got["by"] is BY and got["project"] == "podbeam"
    for key, value in params.items():
        assert got[key] == value
    assert out.message.startswith("I did "), "the result is not said as what was done"
    assert row in out.message or "done" in out.message


# -- 2. confirmed once ------------------------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("said,row", [("merge #87", "merge"), ("discard #87", "discard"),
                                      ("stop #87", "stop")])
async def test_what_cannot_be_undone_is_confirmed_once_in_one_sentence(said, row, monkeypatch,
                                                                       performed):
    staged: list[tuple] = []
    monkeypatch.setattr(catalog, "_remember", lambda project, text, **kw: staged.append(
        (text, kw)))

    async def waiting(project):
        return [{"issue": "87", "pr_url": ""}]

    monkeypatch.setattr(catalog, "_waiting_on_a_human", waiting)
    out = await catalog._floor_say_as_an_intent(said, project="podbeam", by=BY,
                                                confirm_first=True)
    assert out is not None and out.ok and performed == [], "it acted before the person said yes"
    assert len(staged) == 1 and staged[0][1]["suggestion"] == (row, "87")
    sentences = [s for s in out.message.replace("?", ".").split(".") if s.strip()]
    assert len(sentences) <= 2, "the confirmation is more than one sentence and its question"
    assert "yes" in out.message.lower() and "#87" in out.message


@pytest.mark.asyncio
async def test_the_yes_is_the_existing_staged_flow(monkeypatch):
    """`run_staged` is the door a yes goes through; the confirmation only stages the proposal."""
    import inspect

    stage = inspect.getsource(catalog._confirm_once)
    assert "suggestion=(intent, ref)" in stage and "_remember(" in stage
    assert "confirm_first=False" not in inspect.getsource(catalog._ask), (
        "the Tech Lead's own door does not ask before what cannot be undone")


# -- 3. refused, naming who may --------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_refused_instruction_names_who_may(monkeypatch):
    from beeverforge import actions

    async def deny(row, *, by, **params):
        return refused(DENIED, "ana is not allowed to skip - ask somebody listed as an admin.")

    class Proj:
        language = "en"
        name = "podbeam"

        class product:  # noqa: N801
            admins = ["roberto", "gonzalo"]

    monkeypatch.setattr(actions, "perform", deny)
    monkeypatch.setattr(catalog, "_project", lambda name: (Proj, None))
    out = await catalog._floor_say_as_an_intent("skip #56", project="podbeam",
                                                by=Actor(id="ana"), confirm_first=True)
    assert out is not None and not out.ok and out.code == DENIED
    assert "roberto" in out.message and "gonzalo" in out.message
    assert out.message.startswith("I did not"), "a refusal is not said as a result"


# -- 4. production, never ----------------------------------------------------------------------------

@pytest.mark.parametrize("said", ["approve production for #87", "aprova a producao do #87",
                                  "release #87 to production", "promote #87 to prod"])
def test_production_is_never_a_verb_the_floor_matches(said):
    assert match_floor_intent(said) is None
    assert floor_intents.names_production(said)


def test_no_row_the_floor_performs_is_the_production_approval():
    from beeverforge import actions

    assert "approve_prod" not in set(floor_intents.FLOOR_ROWS.values())
    assert "approve_prod" not in actions.proposable(Actor(id="a", admin=True))


@pytest.mark.asyncio
async def test_asked_to_approve_production_it_says_it_never_does(performed):
    out = await catalog._floor_say_as_an_intent("approve production for #87", project="podbeam",
                                                by=BY, confirm_first=True)
    assert out is not None and not out.ok and performed == []
    assert "production" in out.message and "person" in out.message


# -- 5. negated and ambiguous: never a verb ---------------------------------------------------------

WORDINGS = [
    "Do not resume, skip, merge or discard #56",          # the exact incident, issue #966
    "do not resume, skip, merge or discard #56.",
    "Não retome, pule, faça merge ou descarte o #56",
    "don't skip #56",
    "never discard #56",
    "nao faca merge do #56",
    "resume #56 and skip #57",
    "skip #56 or resume #56",
    "merge #56, discard #57",
    "retoma o #56 e pula o #57",
]


@pytest.mark.parametrize("said", WORDINGS)
def test_a_negated_or_ambiguous_sentence_never_maps_to_a_verb(said):
    assert match_floor_intent(said) is None, f"{said!r} would have acted"
    assert doubt_of(said) is not None, f"{said!r} was left to be guessed instead of asked"


@pytest.mark.parametrize("said", ["why did #56 fail?", "should I skip #56 or resume it?",
                                  "what is #56 waiting for", "o #56 ainda esta parado?"])
def test_a_question_is_not_a_doubt_it_goes_to_the_tech_lead(said):
    assert doubt_of(said) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("said", WORDINGS)
async def test_a_doubt_is_answered_with_the_fixed_question_and_nothing_is_done(said, performed):
    out = await catalog._floor_say_as_an_intent(said, project="podbeam", by=BY,
                                                confirm_first=True)
    assert out is not None and not out.ok and out.code == INVALID and performed == []
    assert out.message == floor_intents.FIXED_QUESTION["en"]
    assert out.data["read_as"] == "doubt"


def test_the_fixed_question_exists_in_both_languages_and_names_what_it_needs():
    for language in ("en", "pt-BR"):
        text = floor_intents.FIXED_QUESTION[language]
        assert "#" in text and text.count("?") == 1


# -- the safe path is the default, for every caller ----------------------------------------------

@pytest.mark.asyncio
async def test_a_caller_that_passes_no_flag_still_gets_the_confirmation(monkeypatch, performed):
    staged: list[tuple] = []
    monkeypatch.setattr(catalog, "_remember", lambda project, text, **kw: staged.append(
        kw["suggestion"]))

    async def waiting(project):
        return [{"issue": "87", "pr_url": ""}]

    monkeypatch.setattr(catalog, "_waiting_on_a_human", waiting)
    for said, row in (("merge #87", "merge"), ("discard #87", "discard"), ("stop #87", "stop")):
        out = await catalog._floor_say_as_an_intent(said, project="podbeam", by=BY)
        assert out is not None and out.ok and out.data["staged"], said
        assert staged[-1] == (row, "87")
    assert performed == [], "an irreversible verb ran because a caller forgot a flag"

    again = await catalog._floor_say_as_an_intent("resume #56", project="podbeam", by=BY)
    assert again.ok and [c[0] for c in performed] == ["resume"], "an at-once verb was held back"

    refused_ = await catalog._floor_say_as_an_intent("approve production for #87",
                                                     project="podbeam", by=BY)
    assert not refused_.ok and len(performed) == 1


def test_the_default_is_the_confirmation_and_no_caller_turns_it_off():
    import inspect
    import pathlib

    sig = inspect.signature(catalog._floor_say_as_an_intent)
    assert sig.parameters["confirm_first"].default is True
    src = pathlib.Path(catalog.__file__).read_text(encoding="utf-8")
    assert "confirm_first=False" not in src, (
        "a caller switches the confirmation off; none has already obtained it")
