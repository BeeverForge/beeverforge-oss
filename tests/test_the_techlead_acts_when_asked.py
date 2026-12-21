"""The Tech Lead acts when asked, within what the person may do, and says what it did (#1027).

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


# -- 3. refused, naming who may --------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_refused_instruction_names_who_may(monkeypatch):
    from beeverforge import actions

    async def deny(row, *, by, **params):
        return refused(DENIED, "ana is not allowed to skip - ask somebody listed as an admin.")

    class Proj:
        language = "en"
        name = "podbeam"

        # who may make the tech lead act: `Project.admins`, which the floor's actors are made from
        admins = ["ana", "bruno"]

        class product:  # noqa: N801
            admins = ["a-client-admin"]     # the product's, who record requirements: not these

    monkeypatch.setattr(actions, "perform", deny)
    monkeypatch.setattr(catalog, "_project", lambda name: (Proj, None))
    out = await catalog._floor_say_as_an_intent("skip #56", project="podbeam",
                                                by=Actor(id="ana"), confirm_first=True)
    assert out is not None and not out.ok and out.code == DENIED
    assert "ana" in out.message and "bruno" in out.message
    assert "a-client-admin" not in out.message, "the product's admins did not refuse this"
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
    # two orders in verbs `_VERB_WORDS` has no word for: put back, check, review, a bare stop
    "put #56 back in the queue and resume #57",
    "check the deploy of #56 again and skip #57",
    "stop #56, skip #57",
    "re-review #56 and merge #57",
    "volta o #56 pra fila e pula o #57",
]


@pytest.mark.parametrize("said", WORDINGS)
def test_a_negated_or_ambiguous_sentence_never_maps_to_a_verb(said):
    assert match_floor_intent(said) is None, f"{said!r} would have acted"
    assert doubt_of(said) is not None, f"{said!r} was left to be guessed instead of asked"


@pytest.mark.parametrize("said", ["why did #56 fail?", "should I skip #56 or resume it?",
                                  "what is #56 waiting for", "o #56 ainda esta parado?"])
def test_a_question_is_not_a_doubt_it_goes_to_the_tech_lead(said):
    assert doubt_of(said) is None


@pytest.mark.parametrize("said", ["não preciso do resumo do #56 agora",
                                  "manda o resumo do #56, não o log inteiro"])
def test_a_summary_in_portuguese_is_not_the_verb_resume(said):
    """`resumo` is a summary in Portuguese, and `resume` is `retomar` there: a sentence about a
    summary of a card, with a refusal word in it, got the fixed question instead of an answer
    (review of #1084)."""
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


# -- the recheck row runs, not only its matcher ----------------------------------------------------

class _Forge:
    def __init__(self, pr="https://x/pr/9", merged=True, raises=None):
        self.pr, self.merged, self.raises = pr, merged, raises

    def pr_for_head(self, head):
        if self.raises:
            raise self.raises
        return self.pr

    def pr_merged(self, *, pr):
        return self.merged


def _recheck_world(monkeypatch, forge, *, deploy=True, environments=None):
    from types import SimpleNamespace

    started: list = []

    class _Client:
        async def start_workflow(self, run, params, **kw):
            started.append((params, kw))

        async def list_workflows(self, query):
            for _ in ():
                yield _

    async def connected():
        return _Client(), None

    watch = SimpleNamespace(workflow="deploy.yml", env="dev", timeout_minutes=30, url="")
    monkeypatch.setattr(catalog, "_forge_and_manifest", lambda project: (
        SimpleNamespace(name="podbeam"),
        SimpleNamespace(post_merge_deploy=watch if deploy else None, environments=environments),
        forge))
    monkeypatch.setattr(catalog, "_connected", connected)
    return started


@pytest.mark.asyncio
async def test_recheck_starts_a_fresh_watch_on_a_merged_card(monkeypatch):
    started = _recheck_world(monkeypatch, _Forge())

    out = await catalog._recheck(project="podbeam", issue="56", by=BY)

    assert out.ok, out.message
    [(params, kw)] = started
    assert (params.project, params.issue, params.pr_url) == ("podbeam", "56", "https://x/pr/9")
    assert params.workflow == "deploy.yml" and params.env == "dev" and params.delivers is True
    assert "-recheck-" in kw["id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("forge,deploy,code", [
    (_Forge(pr=""), True, "not_found"),
    (_Forge(merged=False), True, "conflict"),
    (_Forge(raises=RuntimeError("rate limited")), True, "unavailable"),
])
async def test_recheck_refuses_by_name_and_starts_nothing(monkeypatch, forge, deploy, code):
    started = _recheck_world(monkeypatch, forge, deploy=deploy)

    out = await catalog._recheck(project="podbeam", issue="56", by=BY)

    assert not out.ok and out.code == code and started == []


@pytest.mark.asyncio
async def test_recheck_of_a_project_with_a_chain_after_the_merge_is_refused_by_name(monkeypatch):
    """No deploy to watch AND a promotion chain: the merge is not the delivery, so nothing is
    delivered here and nothing is started (a project with neither has the merge for its delivery:
    `test_a_card_whose_change_merged_with_no_job_is_finished_by_the_round`)."""
    started = _recheck_world(monkeypatch, _Forge(), deploy=False, environments={"staging": 1})

    out = await catalog._recheck(project="podbeam", issue="56", by=BY)

    assert not out.ok and out.code == INVALID and started == []


# -- the watch round never fails for a queue it cannot read ----------------------------------------

@pytest.mark.parametrize("where", ["tracker_for", "queue_not_ready"])
def test_a_queue_the_watch_cannot_judge_announces_nothing_and_does_not_fail_the_round(
        monkeypatch, caplog, where):
    from types import SimpleNamespace

    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.techlead import conversation, sight

    def boom(*a, **kw):
        raise RuntimeError("the tracker would not answer")

    monkeypatch.setattr(sight, "_readiness_module", lambda: object())
    monkeypatch.setattr(sight, "todo_cards", lambda project: (["a card"], ""))
    monkeypatch.setattr(sight, "queue_not_ready", boom if where == "queue_not_ready"
                        else lambda *a, **kw: [])
    monkeypatch.setattr(conversation, "tracker_for", boom if where == "tracker_for"
                        else lambda project: object())

    with caplog.at_level("WARNING"):
        out = acts._queued_cards_that_will_stop(SimpleNamespace(name="podbeam", language="en"))

    assert out == []
    assert any("could not judge the queue" in r.getMessage() for r in caplog.records)


# -- review of #1050: two orders past the doubt's length, and who may on the staged path -----------

_CONTEXT = ("We had a long day on the floor and the export work is finally moving again after the "
            "review was fixed by the team this afternoon, so here is what I want now, with all of "
            "the context you may need to act. ")


@pytest.mark.parametrize("said", [
    _CONTEXT + "resume #56. skip #57",
    _CONTEXT + "merge #56. discard #57",
    _CONTEXT + "resume #56. resume #57",
    "why did #55 fail? resume #56. skip #57",
])
def test_two_orders_in_a_long_message_or_beside_a_question_are_never_one_of_them(said):
    assert match_floor_intent(said) is None, f"{said!r} would have performed one order of two"
    assert doubt_of(said) == "ambiguous"


@pytest.mark.parametrize("said", [_CONTEXT + "resume #56", _CONTEXT + "merge #56",
                                  "why did #55 fail? resume #56"])
def test_one_order_after_a_long_context_is_still_an_order(said):
    assert match_floor_intent(said) is not None
    assert doubt_of(said) is None


@pytest.mark.asyncio
async def test_two_orders_in_a_long_message_get_the_fixed_question_and_nothing_is_done(performed):
    out = await catalog._floor_say_as_an_intent(_CONTEXT + "resume #56. skip #57",
                                                project="podbeam", by=BY)
    assert out is not None and not out.ok and performed == []
    assert out.message == floor_intents.FIXED_QUESTION["en"]


class _Admins:
    language = "en"
    name = "podbeam"
    admins = ["ana", "bruno"]


@pytest.mark.asyncio
@pytest.mark.parametrize("said", ["merge #87", "discard #87", "stop #87"])
async def test_someone_who_may_not_is_refused_at_once_naming_who_may_and_nothing_is_staged(
        said, monkeypatch, performed):
    staged: list = []
    monkeypatch.setattr(catalog, "_remember", lambda project, text, **kw: staged.append(kw))
    monkeypatch.setattr(catalog, "_project", lambda name: (_Admins, None))

    async def waiting(project):
        return [{"issue": "87", "pr_url": ""}]

    monkeypatch.setattr(catalog, "_waiting_on_a_human", waiting)
    out = await catalog._floor_say_as_an_intent(said, project="podbeam", by=Actor(id="carla"))
    assert out is not None and not out.ok and out.code == DENIED
    assert "ana" in out.message and "bruno" in out.message
    assert staged == [] and performed == [], "a person who may not was asked to say yes"


@pytest.fixture
def thread(monkeypatch):
    from tests.the_sink_door import SINK_DOOR

    rows: list = []

    class Sink:
        def record(self, rec) -> bool:
            rows.append({"kind": rec.kind, "pk": rec.project, "ts": rec.ts,
                         "extra": dict(rec.extra)})
            return True

    monkeypatch.setattr(SINK_DOOR, lambda: Sink())
    monkeypatch.setattr(
        "beeverforge.observability.query.records_of_kind",
        lambda project, kind, limit=500, **kw: sorted(
            [r for r in rows if r["kind"] == kind and r["pk"] == project],
            key=lambda r: str(r["ts"]))[-limit:])
    return rows


@pytest.mark.asyncio
async def test_the_yes_to_a_staged_merge_goes_through_run_staged_with_the_yes_sayers_credential(
        thread, monkeypatch):
    from beeverforge import actions

    calls: list = []

    async def gate(row, *, by, **params):
        calls.append((row, by, params))
        if not by.admin:
            return refused(DENIED, f"{by} is not allowed to {row}.")
        return done(f"{row} done")

    monkeypatch.setattr(actions, "perform", gate)
    monkeypatch.setattr(catalog, "_project", lambda name: (_Admins, None))

    async def waiting(project):
        return [{"issue": "87", "pr_url": ""}]

    monkeypatch.setattr(catalog, "_waiting_on_a_human", waiting)
    asked = await catalog._floor_say_as_an_intent("merge #87", project="podbeam", by=BY)
    assert asked.ok and asked.data["staged"] and calls == []

    refused_ = await catalog.run_staged(project="podbeam", by=Actor(id="carla"))
    assert not refused_.ok and refused_.code == DENIED
    assert "ana" in refused_.message and "bruno" in refused_.message, (
        "a yes refused on the staged path does not say who may")
    assert [(c[0], c[2]["issue"]) for c in calls] == [("merge", "87")]

    again = await catalog._floor_say_as_an_intent("merge #87", project="podbeam", by=BY)
    assert again.ok and again.data["staged"]
    accepted = await catalog.run_staged(project="podbeam", by=BY)
    assert accepted.ok and calls[-1][1] is BY and calls[-1][0] == "merge"


# -- review of #1084, third round: the list that refused is the list named --------------------------

def _a_project_with_two_lists(product=("carla",), project=("ana", "bruno"), enabled=True):
    """`ana` and `bruno` may make the Tech Lead act; `carla` alone approves for the product."""
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project

    return Project(name="podbeam", repo_path="/t", language="en", channel_id="C0OPS",
                   admins=list(project),
                   product=ProductConfig(docs_repo="a/b", channel_id="C0PROD", agent_name="Nina",
                                         admins=list(product), enabled=enabled))


@pytest.mark.asyncio
async def test_a_reorder_the_product_refuses_names_the_products_people_and_no_others(monkeypatch):
    """Through the real door, the real row and the real module: a project admin who is not a
    product admin types `reorder`, and `ProductModule.reorder` refuses by `product.admins`."""
    project = _a_project_with_two_lists()
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))

    out = await catalog._floor_say_as_an_intent("reorder #5 #3 #9", project="podbeam", by=BY,
                                                confirm_first=True)

    assert out is not None and not out.ok and out.code == DENIED
    assert out.data["refusal"] == "not_yours", "the module refused, not the door"
    assert out.message.startswith("I did not reorder #5 #3 #9: ")
    assert "carla" in out.message, "the people who may reorder are the product's"
    assert "bruno" not in out.message and "Who may" not in out.message, (
        "the project's admins were named for a refusal the product made: the row refuses them too")


async def _refused_at_the_door(monkeypatch, said: str, *, by: str = "dani", **lists):
    """What a person who is no admin of the project is told when the door refuses what they
    typed, through the real door."""
    project = _a_project_with_two_lists(**lists)
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))
    out = await catalog._floor_say_as_an_intent(said, project="podbeam", by=Actor(id=by),
                                                confirm_first=True)
    assert out is not None and not out.ok and out.code == DENIED
    assert "refusal" not in out.data, "the door refused: the row never ran"
    return out.message


@pytest.mark.asyncio
async def test_a_reorder_the_door_refuses_names_the_people_who_can_really_reorder(monkeypatch):
    """Review of #1084, fourth round. `reorder` is decided twice: the door asks for an admin of
    the project and the row asks the product's own list. `ana` and `bruno` pass the door and are
    refused by the row (the test above), so naming them sends the person to somebody who cannot
    do it either. `carla` is the one the row accepts."""
    said = await _refused_at_the_door(monkeypatch, "reorder #5 #3 #9")

    assert said.endswith("Who may: carla."), said
    assert "ana" not in said.replace("dani", "") and "bruno" not in said, (
        "a project admin the row refuses was named")


@pytest.mark.asyncio
async def test_somebody_on_both_lists_is_the_one_named_for_a_product_row(monkeypatch):
    """`bruno` passes the door and the row, on every surface. `ana` is refused by the row; `carla`
    by the door wherever an admin is somebody on the project's list."""
    said = await _refused_at_the_door(monkeypatch, "reorder #5 #3 #9",
                                      product=("carla", "bruno"))

    assert said.endswith("Who may: bruno."), said


@pytest.mark.asyncio
async def test_a_product_admin_the_door_refuses_is_not_sent_to_themselves(monkeypatch):
    """`carla` is the product's only approver and no admin of the project, and the product role
    is disabled: the door refuses her, and nobody is on both lists. Naming her would send her to
    herself."""
    said = await _refused_at_the_door(monkeypatch, "reorder #5 #3 #9", by="carla", enabled=False)

    assert "Who may: carla" not in said
    assert said.endswith("Who may: nobody yet. It takes an admin of this project who is also "
                         "one of the product's approvers."), said


@pytest.mark.asyncio
async def test_a_product_with_no_approver_says_nobody_may_yet(monkeypatch):
    said = await _refused_at_the_door(monkeypatch, "reorder #5 #3 #9", product=())

    assert "ana" not in said.replace("dani", "") and "bruno" not in said
    assert "Who may: nobody yet." in said


@pytest.mark.asyncio
@pytest.mark.parametrize("said", ["skip #56", "resume #56", "requeue #56", "recheck #56",
                                  "stop #56"])
async def test_a_floor_row_the_door_refuses_still_names_the_projects_admins(said, monkeypatch):
    told = await _refused_at_the_door(monkeypatch, said)

    assert told.endswith("Who may: ana, bruno."), told
    assert "carla" not in told, "the product's approver decides nothing on the floor"


def test_who_may_is_decided_by_the_scope_of_the_row_refused(monkeypatch):
    """BY THE ROW'S SCOPE, for every row the chat performs and not for `reorder` by name: a row
    of the product names nobody its own list refuses, a row of the floor names the project's
    admins. A row added to the chat later is read off the catalogue here."""
    from beeverforge.actions.base import FLOOR, PRODUCT
    from beeverforge.actions.floor_intents import FLOOR_ROWS

    project = _a_project_with_two_lists()
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))
    rows = sorted(set(FLOOR_ROWS.values()))
    scopes = {row: catalog.CATALOG[row].scope for row in rows}
    assert {PRODUCT, FLOOR} == set(scopes.values()), "the chat performs rows of both areas"

    for row, scope in scopes.items():
        named = catalog._who_may("podbeam", row)
        if scope == PRODUCT:
            assert named == "Who may: carla.", (row, named)
        else:
            assert named == "Who may: ana, bruno.", (row, named)
    assert catalog._who_may("podbeam") == "Who may: ana, bruno.", "no row named: the floor's"
    assert catalog._who_may("podbeam", "no-such-row") == "Who may: ana, bruno."


def test_only_a_refusal_the_door_made_gets_the_projects_admins():
    assert catalog._door_refused(refused(DENIED, "dani is not allowed to skip."))
    assert not catalog._door_refused(refused(DENIED, "ask carla.", refusal="not_yours"))
    assert not catalog._door_refused(refused(INVALID, "say which tickets."))
    assert not catalog._door_refused(done("skip done"))


# -- review of #1084, third round: an order beside the production words is said --------------------

@pytest.mark.asyncio
async def test_an_order_beside_a_production_release_is_not_done_and_the_reply_says_so(performed):
    out = await catalog._floor_say_as_an_intent(
        "resume #56, the release to production waits on it", project="podbeam", by=BY,
        confirm_first=True)

    assert out is not None and not out.ok and out.code == DENIED and performed == []
    assert out.data["read_as"] == "production"
    assert out.message.startswith("I did not approve anything: ")
    assert "I did not resume #56 either" in out.message
    assert "Say `resume #56` by itself" in out.message


NEVER_PRODUCTION = ("I did not approve anything: a production release is approved by a person, "
                    "on the panel, and never by me for somebody else.")


@pytest.mark.asyncio
@pytest.mark.parametrize("said", ["approve production for #87", "release #87 to production",
                                  "promote #87 to prod"])
async def test_a_production_sentence_that_names_no_other_verb_says_only_that(said, performed):
    out = await catalog._floor_say_as_an_intent(said, project="podbeam", by=BY,
                                                confirm_first=True)

    assert out is not None and not out.ok and performed == []
    assert out.message == NEVER_PRODUCTION


@pytest.mark.asyncio
@pytest.mark.parametrize("said", ["merge #87 before the release to prod",
                                  "skip #56 and release it to production",
                                  "pode fazer o merge do #87 antes da liberação em produção"])
async def test_a_verb_beside_a_production_release_is_told_that_nothing_else_was_done(
        said, performed):
    """Review of #1084, fourth round. The matcher reads no order in these (`match_floor_intent`
    answers None), so no card can be named; but the sentence names one of the floor's verbs, and
    the person who wrote "merge #87 before the release to prod" was told about the release alone.
    They are told nothing else was done, never which order, which nothing here read."""
    assert match_floor_intent(said) is None
    out = await catalog._floor_say_as_an_intent(said, project="podbeam", by=BY,
                                                confirm_first=True)

    assert out is not None and not out.ok and performed == []
    assert out.message == NEVER_PRODUCTION + (
        " Nothing else in that sentence was done either: I do nothing in a sentence that names "
        "a production release. Say the order by itself and I will take it.")


def test_the_order_beside_is_said_with_its_cards():
    assert catalog._the_order_beside(None) == ""
    assert "`reorder #5 #3 #9`" in catalog._the_order_beside(
        ("reorder", {"numbers": ["5", "3", "9"]}))
    assert "`resume #56`" in catalog._the_order_beside(("resume", {"ref": "#56"}))


@pytest.mark.asyncio
async def test_a_staged_row_of_the_product_the_door_refuses_names_the_products_people_too(
        thread, monkeypatch):
    """The yes to a staged proposal goes through the same rule, by the scope of the row that was
    staged: a product row with a card (`product_release`), said yes to by somebody the door
    refuses, through the real door."""
    project = _a_project_with_two_lists()
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))
    assert catalog.CATALOG["product_release"].scope == "product"
    catalog._remember("podbeam", "Release #12", factory=True, suggestion=("product_release", "12"))

    out = await catalog.run_staged(project="podbeam", by=Actor(id="dani"))

    assert not out.ok and out.code == DENIED and "refusal" not in out.data
    assert out.message.endswith("Who may: carla."), out.message
