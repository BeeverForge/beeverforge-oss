"""A new gate starts as a witness: the door before the lane stands in SHADOW until the operator says
`gate` — it judges every card at every start, records the verdict it would have given, holds
nothing for it, and what then happens to the card is counted against the verdict
(ready-before-the-lane, measured and corrected).

WHY. The first door was replayed on one real project's history before it went live: it would have
refused three quarters of the cards the factory had delivered without a stop, and four of its five
"catches" were the same defects. A replay is a sample of the past, with labels somebody wrote
afterwards; the only measure of a gate on the work it will meet is that work. So the door ships
holding nothing, and is promoted when its numbers say so.

THE RULE THIS FILE HOLDS, on the real parts the door's own tests use:
  * a project that says nothing stands in shadow; `door: gate` in its registry entry lets the door
    hold; any other word is refused when the project loads;
  * in shadow a card the rehearsal or the contract's references find not ready STARTS: the verdict
    is recorded as one that held nothing, nothing is said on the card, nothing is routed, nobody is
    asked, and its job's pre-flight lets it by — with no plan, since none was verified;
  * a card it verifies starts too, AS THE RUN IT WOULD HAVE BEEN: the verified plan is recorded
    and counted, and handed to nobody — the builder's `## Plan` only at a gate. When the run ends
    with a change the worker compares it with the plan, per planned proof, present or not; a
    change nobody could read whole is neither;
  * a door that could not run holds nothing either;
  * what stopped a start before this door existed still stops it: what the card DECLARES against
    the start check, and the sizer's "cannot be sized";
  * the four cells are counted: WOULD HAVE HELD once per card and text; of those, FALSE HOLDS (it
    was delivered) and CAUGHT (it ended without delivery for the door's kind of cause); ESCAPED is a
    card the door would have started that ended so. In gate, HELD counts every refusal;
  * a verdict taken in shadow is not taken again for the same text and trees — and the day the
    project says `gate`, the same verdict holds the card and is routed, with no model asked.
Generic examples only.
"""

from __future__ import annotations

import pytest

from beeverforge.contracts import refinement
from beeverforge.runtime import ready
from tests import test_a_card_is_rehearsed_before_the_lane as the_doors_bed
from tests.test_a_card_is_rehearsed_before_the_lane import (
    NOT_THERE,
    _column,
    _tracker,
    answer,
    comments,
    door,
    not_ready,
    queued,
    step,
)

pytestmark = pytest.mark.the_door
#: The deployment the door's own tests bring up — its registry, board, store, trees and model.
world = the_doors_bed.world
git_bed = the_doors_bed.git_bed

#: THE CARD THE DOOR DOES NOT VERIFY, in every test below: it names a module no tree holds
#: (`not_ready`), and the rehearsal's plan changes it — the card's content, a person's to correct.


def standing(w, how: str | None):
    """The world's project with its door standing `how` (None: it says nothing)."""
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.remove("acme")
    registry.add(w.project.model_copy(update={"door": how}))
    w.project = registry.get("acme")
    return w.project


@pytest.fixture
def shadow(world):
    standing(world, "shadow")
    return world


# ── the setting ─────────────────────────────────────────────────────────────────────────────────


#: What the platform says on a card that starts, whatever the door's mode: its proofs and how it
#: will end (`criterion_kinds.written_on_the_card`, `activities._say_how_it_ends`).
_PROOFS = ("How each acceptance criterion is proven", "Before this card starts:")


def _the_doors(said: list[str]) -> list[str]:
    """What was said on a card, without the platform's line on its proofs."""
    return [c for c in said if not c.startswith(_PROOFS)]

def test_a_project_that_says_nothing_stands_in_shadow(the_door_as_it_ships):
    from beeverforge.contracts.project import Project

    assert the_door_as_it_ships == ready.SHADOW, "the default as the code ships it"
    said_nothing = Project(name="acme", repo_path="/work/acme")
    assert said_nothing.door is None and ready.mode_of(said_nothing) == ready.SHADOW
    assert ready.mode_of(Project(name="acme", repo_path="/w", door="gate")) == ready.GATE
    assert ready.mode_of(Project(name="acme", repo_path="/w", door=" Shadow ")) == ready.SHADOW


@pytest.mark.parametrize("word", ["gatee", "on", "true", "enforce", 1])
def test_any_other_word_is_refused_when_the_project_loads(word):
    """A typing mistake must become neither a gate nobody asked for nor a shadow somebody believes
    is a gate."""
    from pydantic import ValidationError

    from beeverforge.contracts.project import Project

    with pytest.raises(ValidationError, match="door must be `shadow`"):
        Project(name="acme", repo_path="/work/acme", door=word)


# ── in shadow the door holds nothing for what it finds ──────────────────────────────────────────

def test_in_shadow_a_card_the_rehearsal_finds_not_ready_starts_and_nothing_is_said(shadow, caplog):
    shadow.model.answer = answer(step(changes=[NOT_THERE]))
    ref = not_ready(shadow)

    with caplog.at_level("WARNING"):
        out = door(shadow, ref)

    assert out.ok and out.would_have_held and NOT_THERE in out.said
    verdict = ready.latest(shadow.project, ref)
    assert not verdict.ready and verdict.shadow and verdict.kind == ready.REHEARSED
    assert verdict.cause == refinement.CARD_CONTENT and NOT_THERE in verdict.said
    assert _column(shadow, ref) != "backlog", "not routed: the card stays where it was queued"
    # THE DOOR SAYS NOTHING IN SHADOW; the card that starts is told its proofs and how it will
    # end (proof at the source), which is not the door's judgement and is said in either mode
    assert _the_doors(comments(shadow, ref)) == [] and shadow.asked == [] and shadow.told == []
    assert any(c.startswith(_PROOFS) for c in comments(shadow, ref)), "its proofs are said"
    assert ready.WOULD_HAVE_HELD in caplog.text
    in_the_job = ready.in_the_job("acme", ref)
    assert in_the_job.verdict == "fit" and "in shadow" in in_the_job.reasons
    assert ready.plan_for(shadow.project, _tracker(shadow).get_ticket(ref)) == "", (
        "no plan was verified, so none is handed to the builder")
    counted = ready.counters(shadow.project)
    assert counted["would_have_held"] == 1 and counted["held"] == 0


def test_the_same_card_at_a_gate_is_held_and_counted_as_held(world):
    world.model.answer = answer(step(changes=[NOT_THERE]))
    ref = not_ready(world)

    out = door(world, ref)
    again = door(world, ref)

    assert not out.ok and not again.ok and not out.would_have_held
    assert not ready.latest(world.project, ref).shadow
    counted = ready.counters(world.project)
    assert counted["held"] == 1 and counted["would_have_held"] == 0, "once per card and text"


def test_in_shadow_a_verified_card_starts_with_its_plan_recorded_and_handed_to_nobody(shadow):
    """IN SHADOW A RUN IS THE RUN IT WOULD HAVE BEEN: the verified plan is recorded with the
    verdict, counted, and reaches nothing — not the door's answer, not the builder's brief."""
    ref = queued(shadow)

    out = door(shadow, ref)

    assert out.ok and not out.would_have_held and out.plan == ""
    had = ready.latest(shadow.project, ref)
    assert had.ready and "tests/test_rounding_1.py" in had.plan and len(had.steps) == 1
    assert ready.plan_for(shadow.project, _tracker(shadow).get_ticket(ref)) == ""
    counted = ready.counters(shadow.project)
    assert counted["would_have_held"] == 0
    assert (counted["plans_recorded"], counted["plans_compared"], counted["plans_matched"]) == (
        1, 0, 0)
    assert door(shadow, ref).plan == "", "nor from the verdict it recorded, at the next door"
    assert ready.counters(shadow.project)["plans_recorded"] == 1, "once per card and text"


def test_the_day_the_door_is_a_gate_the_plan_it_recorded_in_shadow_is_handed(shadow):
    ref = queued(shadow)
    assert door(shadow, ref).ok

    standing(shadow, "gate")
    out = door(shadow, ref)

    assert out.ok and "tests/test_rounding_1.py" in out.plan and len(shadow.model.prompts) == 1
    assert ready.plan_for(shadow.project, _tracker(shadow).get_ticket(ref)) == out.plan


def test_in_shadow_a_door_that_could_not_run_holds_nothing_either(shadow, caplog):
    shadow.model.down = "the model is not answering"
    ref = queued(shadow)

    with caplog.at_level("WARNING"):
        out = door(shadow, ref)

    assert out.ok and out.kind == ready.NOT_REHEARSED and "not answering" in out.could_not_run
    assert ready.COULD_NOT_RUN in caplog.text and "starts, not judged" in caplog.text
    assert _the_doors(comments(shadow, ref)) == [], (
        "nothing on the card says it was not started: it was")
    assert ready.in_the_job("acme", ref).verdict == "fit"


@pytest.mark.parametrize("how", ["gate", "shadow"])
def test_a_pre_flight_that_breaks_never_reaches_the_door_as_an_error(world, monkeypatch, how,
                                                                    caplog):
    """THE DOOR NEVER RAISES: a pre-flight that breaks outright (not one that says it could not
    check) starts nothing at a gate, said by name and tried again; in shadow the card starts
    unjudged, recorded as such, and its job's pre-flight lets it by."""
    from beeverforge.runtime.temporal import activities as acts

    def broken(project, tracker, issue):
        raise RuntimeError("the registry file is half written")

    standing(world, how)
    ref = queued(world)

    with monkeypatch.context() as while_it_is_broken, caplog.at_level("WARNING",
                                                                      logger="beeverforge.ready"):
        while_it_is_broken.setattr(acts, "_belongs_elsewhere_said", broken)
        out = door(world, ref)

    assert "the registry file is half written" in out.could_not_run
    assert ready.COULD_NOT_RUN in caplog.text and world.model.prompts == []
    if how == "gate":
        assert not out.ok and ready.latest(world.project, ref) is None
        assert ready.in_the_job("acme", ref).verdict != "fit"
    else:
        assert out.ok and out.kind == ready.NOT_REHEARSED
        assert ready.latest(world.project, ref).kind == ready.NOT_REHEARSED
        assert ready.in_the_job("acme", ref).verdict == "fit"


def test_in_shadow_a_reference_the_contract_cannot_resolve_is_recorded_and_holds_nothing(shadow):
    """What the door ADDED to the start check — a reference a criterion `needs` that no tree holds
    — is the new judgement: recorded, not held. AND SHADOW SWITCHES NOTHING OLDER OFF: the card
    starts, so it is sized as every card that starts is — its split, what it waits for and its
    criteria's kinds are decided before it runs, as they were before this door existed."""
    front = ('---\ndepends_on: []\ndepends_on_decided_by: "tech-lead"\n'
             'proves_with: ["new test: tests/test_archive.py"]\n'
             'needs: [["context:documents/archive-policy.md"]]\n---\n')
    ref = queued(shadow, "Archive the old invoices", ("The policy's invoices are archived.",),
                 front=front)

    out = door(shadow, ref)

    assert out.ok and out.would_have_held and "archive-policy.md" in out.said
    verdict = ready.latest(shadow.project, ref)
    assert verdict.shadow and verdict.kind == ready.CONTRACT
    assert len(shadow.model.prompts) == 1, "sized, as a card that starts always was"
    assert ready.in_the_job("acme", ref).verdict == "fit"
    assert door(shadow, ref).would_have_held and len(shadow.model.prompts) == 1, "judged once"


def test_in_shadow_a_card_the_contract_would_hold_that_is_too_large_is_still_split(shadow,
                                                                                  monkeypatch):
    """The sizer's split stopped a start before this door existed, and stops it in shadow — also
    for a card whose contract the door would have held."""
    from beeverforge.runtime.temporal import activities as acts

    split: list = []
    monkeypatch.setattr(acts, "_do_split", lambda inp: split.append(inp.issue) or "split in two")
    shadow.model.answer = answer(verdict="split", children=[
        {"title": "Archive", "objective": "a", "criteria": ["x"]},
        {"title": "Index", "objective": "b", "criteria": ["y"]}])
    front = ('---\ndepends_on: []\ndepends_on_decided_by: "tech-lead"\n'
             'proves_with: ["new test: tests/test_archive.py"]\n'
             'needs: [["context:documents/archive-policy.md"]]\n---\n')
    ref = queued(shadow, "Archive the old invoices", ("The policy's invoices are archived.",),
                 front=front)

    out = door(shadow, ref)

    assert not out.ok and out.split and split == [ref]


def test_in_shadow_what_the_start_check_always_stopped_still_stops(shadow):
    """A gate the card names that the project lacks; a person's verification nobody accepted:
    declared by the card, deterministic, older than this door. Shadow isolates the new judgement —
    it does not switch the older ones off."""
    named = queued(shadow, "Align the panels", ("The panels are aligned on the screen.",),
                   front='---\nproves_with: ["gate:e2e"]\n---\n')
    by_hand = queued(shadow, "Print the invoice", ("The printed invoice fits one page.",),
                     front='---\nproves_with: ["manual-verify"]\n---\n')

    for ref in (named, by_hand):
        out = door(shadow, ref)
        assert not out.ok and not out.would_have_held, ref
        assert not ready.latest(shadow.project, ref).shadow
        assert _column(shadow, ref) == "backlog"
    assert shadow.model.prompts == []
    counted = ready.counters(shadow.project)
    assert counted["held"] == 2 and counted["would_have_held"] == 0


@pytest.mark.parametrize("language", ["pt-BR", "pt-PT", "en"])
def test_what_the_start_check_stops_is_said_in_the_projects_language(shadow, language):
    """The start check has its own sentence for each thing it stops a card for, in the project's
    language (`readiness.said`), and it was what the card and its product owner were told before
    this door existed. Through the door a Portuguese project was told it in English, inside a
    Portuguese sentence: "Não pode começar ainda: Nothing can prove …"."""
    from beeverforge.product import readiness
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.remove("acme")
    registry.add(shadow.project.model_copy(update={"language": language}))
    shadow.project = registry.get("acme")
    criterion = "The panels are aligned on the screen."
    ref = queued(shadow, "Align the panels", (criterion,),
                 front='---\nproves_with: ["gate:e2e"]\n---\n')

    out = door(shadow, ref)

    theirs = readiness.said(readiness.Problem(kind=readiness.NO_CHECK, text="", refs=(criterion,)),
                            language)
    assert not out.ok and theirs in out.said, out.said
    [(_card, told, _kw)] = shadow.asked
    assert theirs in told, "and it is what the product owner is asked with"
    if language != "en":
        english = readiness.said(readiness.Problem(kind=readiness.NO_CHECK, text="",
                                                   refs=(criterion,)), "en")
        assert english not in out.said and "Nothing can prove" not in out.said, out.said


def test_material_pasted_on_a_card_is_filed_once_and_the_card_is_still_routed(shadow,
                                                                             monkeypatch):
    """A card the start check stops, whose requester pasted a table in its thread. The table is
    filed as a document and cited on the card ONCE; the door after it files nothing again and the
    card goes to its product owner. It was filed and cited again at every door — one more section
    on the card per door, for ever — and the product owner was never asked."""
    filed: list[str] = []

    def a_filer(project):
        def file(label: str, data: bytes, author: str) -> str:
            filed.append(label)
            return f"from-chat/2026-11-02-{label}"
        return file

    monkeypatch.setattr(ready, "_filer", a_filer)      # the documents' own door: the boundary
    ref = queued(shadow, "Print the invoice", ("The printed invoice fits one page.",),
                 front='---\nproves_with: ["manual-verify"]\n---\n')
    _tracker(shadow).say(f"#{ref}", "The page sizes, as agreed:\n\n| paper | margin |\n|---|---|"
                                    "\n| A4 | 20 mm |\n| Letter | 0.75 in |\n",
                         author=the_doors_bed.ASKER)

    first = door(shadow, ref)
    body = _tracker(shadow).get_ticket(ref).raw
    assert not first.ok and len(filed) == 1 and body.count("from-chat/") == 1
    assert shadow.asked == [], "the card changed: its next door checks it again"

    assert not door(shadow, ref).ok
    assert _column(shadow, ref) == "backlog" and len(shadow.asked) == 1, (
        "nothing left to file: the card is its product owner's")
    for _ in range(2):
        assert not door(shadow, ref).ok

    assert len(filed) == 1, f"filed again at a later door: {filed}"
    assert _tracker(shadow).get_ticket(ref).raw == body, "and one more section on the card"


def test_in_shadow_a_card_that_cannot_be_sized_is_still_the_product_owners(shadow):
    shadow.model.answer = answer(verdict="unclear")
    shadow.model.answer["questions"] = ["What does done mean for this card?"]
    ref = queued(shadow)

    out = door(shadow, ref)

    assert not out.ok and not out.would_have_held
    assert _column(shadow, ref) == "backlog" and len(shadow.asked) == 1


def test_what_a_card_needs_from_its_product_owner_is_said_in_the_projects_language(
        shadow, monkeypatch):
    """Two things stop a start in shadow and are the product owner's: a card that cannot be
    sized, and a card too large that the factory could not split. What each needs is one sentence
    of the door, and it was an English fragment inside the project's Portuguese: "o cartão
    precisa de an answer to: …"."""
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.remove("acme")
    registry.add(shadow.project.model_copy(update={"language": "pt-BR"}))
    shadow.project = registry.get("acme")
    shadow.model.answer = answer(verdict="unclear")
    shadow.model.answer["questions"] = ["O que significa pronto para este cartão?"]

    unclear = door(shadow, queued(shadow))

    assert "precisa de uma resposta a: O que significa pronto para este cartão?" in unclear.said
    assert "an answer to" not in unclear.said and "looked in" not in unclear.said

    def refuses(self, **kw):
        raise RuntimeError("a forja recusou o novo cartão")

    shadow.model.answer = answer(step(), verdict="split", children=the_doors_bed.TWO_CARDS)
    large = queued(shadow, "Round the tax line to two decimals")
    monkeypatch.setattr(LocalTracker, "create_ticket", refuses)
    answers = [door(shadow, large) for _ in range(ready.TRIES)]

    assert "precisa de ser dividido à mão em cartões menores" in answers[-1].said
    assert "to be split by hand" not in answers[-1].said, answers[-1].said


# ── counted against what then happened ──────────────────────────────────────────────────────────

def test_a_card_the_door_would_have_held_that_is_delivered_is_a_false_hold_forced_by_nobody(shadow):
    shadow.model.answer = answer(step(changes=[NOT_THERE]))
    ref = not_ready(shadow)
    assert door(shadow, ref).would_have_held

    assert ready.delivered(shadow.project, ref)
    assert not ready.delivered(shadow.project, ref), "once per card and text"

    counted = ready.counters(shadow.project)
    assert counted["false_holds"] == 1 and counted["caught"] == 0 and counted["escaped"] == 0
    [row] = counted["rows"]
    assert row["shadow"] is True and NOT_THERE in row["refused"]["said"]


def test_a_card_the_door_would_have_held_that_ends_without_delivery_was_caught(shadow):
    shadow.model.answer = answer(step(changes=[NOT_THERE]))
    ref = not_ready(shadow)
    assert door(shadow, ref).would_have_held

    assert ready.escaped(shadow.project, ref, cause=refinement.CARD_CONTENT,
                         reason="the builder changed nothing", cost_usd=1.5, once="run-1")

    counted = ready.counters(shadow.project)
    assert counted["caught"] == 1 and counted["escaped"] == 0 and counted["false_holds"] == 0
    [row] = counted["rows"]
    assert row["counter"] == ready.CAUGHT and row["verdict"]["shadow"] is True
    assert NOT_THERE in row["verdict"]["would_have_said"] and row["cost_usd"] == 1.5


def test_a_card_the_door_would_have_started_that_ends_without_delivery_escaped(shadow):
    ref = queued(shadow)
    assert door(shadow, ref).ok and not ready.latest(shadow.project, ref).shadow

    ready.escaped(shadow.project, ref, cause=refinement.CARD_CONTENT, reason="changed nothing",
                  once="run-1")

    counted = ready.counters(shadow.project)
    assert counted["escaped"] == 1 and counted["caught"] == 0


def test_the_costs_read_and_the_operators_view_say_how_the_door_stands_and_what_it_counted(shadow):
    from beeverforge.api.metrics_view import cost_dashboard
    from beeverforge.floor.ladder import FloorInputs, state
    from beeverforge.floor.reading import _projects

    shadow.model.answer = answer(step(changes=[NOT_THERE]))
    ref = not_ready(shadow)
    door(shadow, ref)
    ready.delivered(shadow.project, ref)

    costs = cost_dashboard(project="acme")["readiness"]
    assert costs["would_have_held"] == 1 and costs["false_holds"] == 1 and costs["held"] == 0
    assert costs["verdicts"] == {"rehearsed:would-not": 1}
    [mine] = [r for r in _projects() if r["name"] == "acme"]
    assert mine["readiness"]["door"] == "shadow"
    floor = state(FloorInputs(projects=[mine], jobs=[])).per_project["acme"]["readiness"]
    assert floor["door"] == "shadow" and floor["would_have_held"] == 1
    assert floor["false_holds"] == 1 and floor["caught"] == 0


def test_the_costs_read_and_the_operators_view_say_how_many_plans_were_recorded_and_matched(
        shadow, monkeypatch):
    from beeverforge.api.metrics_view import cost_dashboard, readiness_block
    from beeverforge.floor.ladder import FloorInputs, state
    from beeverforge.floor.reading import _projects

    first, second = queued(shadow), queued(shadow, "Round the tax line to two decimals")
    assert door(shadow, first).ok and door(shadow, second).ok
    _the_worker_ran(shadow, first, _ended(first, changed_paths=["tests/test_rounding_1.py"],
                                          changed_count=1), monkeypatch)
    _the_worker_ran(shadow, second, _ended(second, changed_paths=["src/a.py"], changed_count=1),
                    monkeypatch)

    costs = cost_dashboard(project="acme")["readiness"]
    assert (costs["plans_recorded"], costs["plans_compared"], costs["plans_matched"]) == (2, 2, 1)
    assert [p["matched"] for p in costs["plans"]] == [False, True], "newest first"
    [mine] = [r for r in _projects() if r["name"] == "acme"]
    floor = state(FloorInputs(projects=[mine], jobs=[])).per_project["acme"]["readiness"]
    assert (floor["plans_recorded"], floor["plans_compared"], floor["plans_matched"]) == (2, 2, 1)
    unread = readiness_block([], "acme", failed=RuntimeError("the store would not answer"))
    assert unread["plans_recorded"] is None and unread["plans_matched"] is None, (
        "unknown, never zero")


def test_a_card_the_gate_held_is_let_by_the_day_the_door_goes_back_to_shadow(world):
    """GATE, THEN SHADOW: an operator who turns the gate off turns it off. A refusal that held at
    the gate was reused for the same text and went on holding the card under a door that says it
    holds nothing — the card is judged again, as shadow judges, and it starts."""
    world.model.answer = answer(step(changes=[NOT_THERE]))
    ref = not_ready(world)
    assert not door(world, ref).ok and _column(world, ref) == "backlog"
    asked = len(world.asked)

    standing(world, "shadow")
    from tests.test_a_card_is_rehearsed_before_the_lane import _board
    _board(world).set_column(issue=f"#{ref}", issue_url="", name="TO-DO")
    out = door(world, ref)

    assert out.ok and out.would_have_held and NOT_THERE in out.said
    assert len(world.asked) == asked and _column(world, ref) == "todo", "nobody asked, not moved"
    assert ready.latest(world.project, ref).shadow
    assert ready.in_the_job("acme", ref).verdict == "fit", "and its job's pre-flight lets it by"


# ── the plan, measured without acting on it ─────────────────────────────────────────────────────

class _WritesTheTestToo(the_doors_bed._Builder):
    """A builder that writes its change and the test the plan named — knowing nothing of a plan."""

    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "tests").mkdir(exist_ok=True)
        (workspace.path / "tests" / "test_rounding_1.py").write_text(
            "def test_totals_round_to_two_places():\n    assert round(1.005, 2) >= 1.0\n")
        return super().execute(sandbox=sandbox, workspace=workspace, context=context)


def _a_real_run(w, ref: str, builder, git_bed, tmp_path, monkeypatch):
    """The card's real run — a real `JobRunner` in a real worktree box over a clone of the
    fixture's code — with `builder` as its agent. Returns its result."""
    import subprocess

    from tests import the_git_bed
    from tests.a_product_with_its_context import a_runner

    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    ticket = _tracker(w).get_ticket(ref)
    origin = the_git_bed.a_bare_origin(git_bed, the_doors_bed.FIXTURE / "code", tmp_path / "forge")
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "clone", "-q", str(origin), str(checkout)], check=True,
                   capture_output=True)
    result = a_runner(checkout, ticket, builder, tmp_path, project=w.project).run(ticket.id)
    assert result.pr_url, result.note
    return result


def _the_worker_ran(w, ref: str, result, monkeypatch):
    """`run_job` ITSELF — the worker's activity, its real heartbeat loop and tail — with its pass
    (`_do_run_job`: the run, on whatever box) answered by `result`. Returns what it returned."""
    import asyncio

    from temporalio.testing import ActivityEnvironment

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import RunJobInput

    async def no_preview(project, issue, result):
        return ""

    monkeypatch.setattr(acts, "_do_run_job", lambda inp, run_id=None, watch=None, stop=None: result)
    monkeypatch.setattr(acts, "_watch_for", lambda inp: None)
    monkeypatch.setattr(acts, "_a_preview_starts_on_its_own", no_preview)
    return asyncio.run(ActivityEnvironment().run(
        acts.run_job, RunJobInput(project=w.project.name, issue=ref, sandbox="worktree")))


def _plans(w) -> tuple[int, int, int]:
    counted = ready.counters(w.project)
    return counted["plans_recorded"], counted["plans_compared"], counted["plans_matched"]


def test_in_shadow_a_real_run_is_handed_no_plan_and_its_change_is_compared_with_the_plan(
        shadow, git_bed, tmp_path, monkeypatch):
    """The whole of it, on the real parts: the door verifies and records; the real run's builder
    is handed NO plan; the run's result says which files it changed; the worker's activity
    compares them with the plan's proofs — the test the plan named is not in the change."""
    ref = queued(shadow)
    assert door(shadow, ref).ok
    builder = the_doors_bed._Builder()

    result = _a_real_run(shadow, ref, builder, git_bed, tmp_path, monkeypatch)

    assert builder.plan == "", "in shadow the builder's brief carries no `## Plan`"
    assert result.changed_paths == ["src/invoices/rounding.py"] and result.changed_count == 1
    assert _the_worker_ran(shadow, ref, result, monkeypatch) is result
    assert _plans(shadow) == (1, 1, 0)
    [row] = ready.counters(shadow.project)["plans"]
    assert row["matched"] is False and row["door"] == "shadow" and row["planned"] == 1
    assert row["proofs"] == [{"criterion": 1, "file": "tests/test_rounding_1.py",
                              "present": False}]


def test_a_real_run_that_wrote_the_test_the_plan_named_matches_it(shadow, git_bed, tmp_path,
                                                                  monkeypatch):
    ref = queued(shadow)
    assert door(shadow, ref).ok

    result = _a_real_run(shadow, ref, _WritesTheTestToo(), git_bed, tmp_path, monkeypatch)
    _the_worker_ran(shadow, ref, result, monkeypatch)

    assert sorted(result.changed_paths) == ["src/invoices/rounding.py", "tests/test_rounding_1.py"]
    assert _plans(shadow) == (1, 1, 1)
    [row] = ready.counters(shadow.project)["plans"]
    assert row["matched"] is True and row["proofs"][0]["present"] is True


def _ended(ref: str, **what):
    """A run's result as the worker receives it: a pull request opened, unless `what` says."""
    from beeverforge.contracts.run import JobState, RunResult

    return RunResult(**{"ticket_id": ref, "state": JobState.PR_OPEN,
                        "pr_url": "https://forge.example/acme/pull/7", **what})


def test_at_a_gate_the_plan_is_handed_and_compared_the_same_way(world, monkeypatch):
    ref = queued(world)
    assert "tests/test_rounding_1.py" in door(world, ref).plan

    _the_worker_ran(world, ref, _ended(ref, changed_paths=["tests/test_rounding_1.py"],
                                       changed_count=1), monkeypatch)

    assert _plans(world) == (1, 1, 1)
    assert ready.counters(world.project)["plans"][0]["door"] == "gate"


def test_the_attended_driver_compares_the_plan_with_what_its_run_changed_too(shadow,
                                                                            monkeypatch):
    """`beeverforge run` and `poll` — the one-machine deployment's only scheduler — run a card
    with no worker activity around it: the plan its door recorded is compared there too."""
    from types import SimpleNamespace

    from beeverforge import cli

    ref = queued(shadow)
    assert door(shadow, ref).ok
    result = _ended(ref, changed_paths=["tests/test_rounding_1.py"], changed_count=1)
    monkeypatch.setattr(cli, "build_runner", lambda *a, **k: SimpleNamespace(
        run=lambda issue, **kw: result, tracker=_tracker(shadow)))
    monkeypatch.setattr("beeverforge.lifecycle.handed_back.apply", lambda *_a, **_k: [])
    for recorder in ("record_job", "record_job_ending", "record_ending"):
        monkeypatch.setattr(f"beeverforge.observability.job_record.{recorder}",
                            lambda *_a, **_k: None)

    cli._drive_one(shadow.project, ref, sandbox="worktree", image="")  # noqa: SLF001

    assert _plans(shadow) == (1, 1, 1)


@pytest.mark.parametrize(("what", "why"), [
    ({"changed_paths": [], "changed_count": None, "diff_unreadable": True},
     "the run could not read its own diff"),
    ({"changed_paths": ["src/a.py"], "changed_count": 900},
     "the list of changed files was cut, and the test is not in what was kept"),
    ({}, "a result from a box older than the list: nothing says what it changed"),
])
def test_a_change_nobody_could_read_whole_is_neither_matched_nor_unmatched(shadow, monkeypatch,
                                                                           what, why):
    ref = queued(shadow)
    assert door(shadow, ref).ok

    _the_worker_ran(shadow, ref, _ended(ref, **what), monkeypatch)

    assert _plans(shadow) == (1, 0, 0), why
    [row] = ready.counters(shadow.project)["plans"]
    assert row["matched"] is None and row["proofs"][0]["present"] is None, why


def test_a_file_found_in_a_cut_list_is_present_whatever_was_cut(shadow, monkeypatch):
    ref = queued(shadow)
    assert door(shadow, ref).ok

    _the_worker_ran(shadow, ref, _ended(ref, changed_paths=["tests/test_rounding_1.py"],
                                        changed_count=900), monkeypatch)

    assert _plans(shadow) == (1, 1, 1)


def test_a_run_that_ended_with_no_change_is_not_compared_and_the_one_that_made_it_is(shadow,
                                                                                    monkeypatch):
    from beeverforge.contracts.run import JobState

    ref = queued(shadow)
    assert door(shadow, ref).ok

    _the_worker_ran(shadow, ref, _ended(ref, pr_url="", state=JobState.ON_HOLD,
                                        changed_paths=["src/a.py"], changed_count=1), monkeypatch)
    assert _plans(shadow) == (1, 0, 0) and ready.counters(shadow.project)["plans"] == []

    _the_worker_ran(shadow, ref, _ended(ref, changed_paths=["tests/test_rounding_1.py"],
                                        changed_count=1), monkeypatch)
    _the_worker_ran(shadow, ref, _ended(ref, changed_paths=["src/a.py"], changed_count=1),
                    monkeypatch)
    assert _plans(shadow) == (1, 1, 1), "compared once per card and text: the first change"


def test_a_document_the_plan_named_is_looked_for_among_the_documents_the_run_delivered(
        shadow, monkeypatch):
    from beeverforge.contracts.run import DeliveredDocument, JobState
    from beeverforge.product.delivery import OUTBOX
    from tests.test_a_card_is_rehearsed_before_the_lane import _commit

    _commit(shadow.docs, "design-records/0001-totals.md", "# 1. Totals\n\nAccepted.\n",
            "the product keeps its design records in its documents")
    shadow.model.answer = answer(step(changes=[], check="manual-verify",
                                      creates=[f"{OUTBOX}/design-records/0002-rounding.md"]))
    ref = queued(shadow, "Write the design record for the rounding of totals",
                 ("The record says totals are rounded half up, and why.",))
    assert door(shadow, ref).ok

    _the_worker_ran(shadow, ref, _ended(
        ref, pr_url="", state=JobState.DOCUMENTS_READY, delivers="documents",
        documents=[DeliveredDocument(path="design-records/0002-rounding.md", text="# 2\n")]),
        monkeypatch)

    assert _plans(shadow) == (1, 1, 1)
    [row] = ready.counters(shadow.project)["plans"]
    assert row["proofs"] == [{"criterion": 1, "present": True,
                              "file": f"{OUTBOX}/design-records/0002-rounding.md"}]


def test_a_document_card_that_delivered_another_document_did_not_match(shadow, monkeypatch):
    from beeverforge.contracts.run import DeliveredDocument, JobState
    from beeverforge.product.delivery import OUTBOX
    from tests.test_a_card_is_rehearsed_before_the_lane import _commit

    _commit(shadow.docs, "design-records/0001-totals.md", "# 1. Totals\n\nAccepted.\n",
            "the product keeps its design records in its documents")
    shadow.model.answer = answer(step(changes=[], check="manual-verify",
                                      creates=[f"{OUTBOX}/design-records/0002-rounding.md"]))
    ref = queued(shadow, "Write the design record for the rounding of totals",
                 ("The record says totals are rounded half up, and why.",))
    assert door(shadow, ref).ok

    _the_worker_ran(shadow, ref, _ended(
        ref, pr_url="", state=JobState.DOCUMENTS_READY, delivers="documents",
        documents=[DeliveredDocument(path="notes/rounding.md", text="# notes\n")]), monkeypatch)

    assert _plans(shadow) == (1, 1, 0), "a documents delivery is its documents, whole"


def test_a_card_with_no_recorded_plan_is_compared_with_nothing(shadow, monkeypatch):
    """A card the door would have held has no verified plan: its run's change is compared with
    nothing, and nothing is counted."""
    shadow.model.answer = answer(step(changes=[NOT_THERE]))
    ref = not_ready(shadow)
    assert door(shadow, ref).would_have_held

    _the_worker_ran(shadow, ref, _ended(ref, changed_paths=["src/a.py"], changed_count=1),
                    monkeypatch)

    assert _plans(shadow) == (0, 0, 0) and ready.counters(shadow.project)["plans"] == []


def test_a_comparison_that_breaks_never_costs_the_job_its_result(shadow, monkeypatch, caplog):
    ref = queued(shadow)
    assert door(shadow, ref).ok
    result = _ended(ref, changed_paths=["src/a.py"], changed_count=1)

    def broken(project, card, result):
        raise RuntimeError("the store went away")

    monkeypatch.setattr(ready, "compared", broken)
    with caplog.at_level("WARNING"):
        assert _the_worker_ran(shadow, ref, result, monkeypatch) is result

    assert "BEEVERFORGE_PLAN_NOT_COMPARED" in caplog.text and "the store went away" in caplog.text


def test_the_files_a_plan_is_compared_by_are_the_ones_its_checks_name():
    """Pure: a step is compared by the file its check names — the test it adds, the document read
    — else by the files it creates; a step that names neither has nothing to look for."""
    steps = [{"criterion": 1, "check": "new test: tests/test_a.py", "creates": ["tests/test_a.py"],
              "changes": ["src/a.py"]},
             {"criterion": 2, "check": "reading", "creates": [".beeverforge-outbox/notes/b.md"]},
             {"criterion": 3, "check": "gate: unit", "creates": [], "changes": ["src/c.py"]},
             {"criterion": 4, "check": "tests/unit/test_d.py::test_it_rounds", "creates": []},
             "not a step"]

    assert ready.proofs_of(steps) == [(1, "tests/test_a.py"), (2, ".beeverforge-outbox/notes/b.md"),
                                      (4, "tests/unit/test_d.py")]


def test_a_result_carries_the_files_its_change_touched_bounded_with_the_true_number(
        shadow, git_bed, tmp_path, monkeypatch):
    """The list is cut for the payload; the count is the true number — a count from a cut list is
    not a count."""
    from beeverforge.contracts import run

    monkeypatch.setattr(run, "CHANGED_PATHS_MAX", 1)
    ref = queued(shadow)
    assert door(shadow, ref).ok

    result = _a_real_run(shadow, ref, _WritesTheTestToo(), git_bed, tmp_path, monkeypatch)

    assert len(result.changed_paths) == 1 and result.changed_count == 2


# ── the day the project says `gate` ─────────────────────────────────────────────────────────────

def test_a_verdict_taken_in_shadow_is_not_taken_again_and_holds_the_day_the_door_is_a_gate(shadow):
    shadow.model.answer = answer(step(changes=[NOT_THERE]))
    ref = not_ready(shadow)
    assert door(shadow, ref).would_have_held
    assert door(shadow, ref).would_have_held and len(shadow.model.prompts) == 1, (
        "the same text and trees: not rehearsed again, and still not held")
    assert ready.counters(shadow.project)["would_have_held"] == 1

    standing(shadow, "gate")
    out = door(shadow, ref)

    assert not out.ok and NOT_THERE in out.said and len(shadow.model.prompts) == 1
    assert _column(shadow, ref) == "backlog" and len(shadow.asked) == 1, "routed, the first time"
