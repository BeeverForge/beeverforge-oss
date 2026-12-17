"""What the factory itself writes on a card never moves the cut of "what people said since".

WHAT HAPPENED. What a person says on a card since it last ran is the instruction for its next run:
it is in the builder's brief, and the door before the lane reads it too. For a card that never
ran, the cut was "the last time its text was written" — and the start check's own writes are
writes of its text: each criterion's kind, what the card delivers, what it waits for. So a person
commented on a card that had never run, the start check annotated it a moment before the run, and
the run was handed nothing: the instruction was lost exactly on the cards the factory writes on.

THE RULE PINNED HERE — DECIDED BY WHO WROTE, never by a flag each write must remember to set:

  1. an edit of a card's text by the platform's own hand is not a person's edit and moves no cut:
     after each of the start check's three writes, and after all three, what the person said still
     reaches the run — through the real functions, with no double for the cut or the instruction;
  2. a person's edit still moves it, as it did, and so does a role's edit made on a person's
     confirmed word, which the record keeps under that person's name;
  3. the door before the lane and the card's run read one answer;
  4. every name the platform writes under is classed — its own hand, or standing for a person —
     and every place that writes a card's text through its door is walked: a new one that would
     move the cut fails here.
"""

from __future__ import annotations

import ast
import pathlib
from types import SimpleNamespace

import pytest

from beeverforge.product import voice
from beeverforge.runtime import endings, ready
from tests import test_a_card_is_rehearsed_before_the_lane as the_doors_bed
from tests.test_a_card_is_rehearsed_before_the_lane import (
    ASKER,
    _board,
    _commit,
    _tracker,
    answer,
    door,
    history,
    queued,
    step,
)
from tests.test_a_card_note_names_the_platform_in_the_project_s_language import (
    DOOR,
    _actors_the_code_passes,
    _resolved,
)
from tests.the_tree_read_once import parsed

pytestmark = pytest.mark.the_door
world = the_doors_bed.world
git_bed = the_doors_bed.git_bed

ROOT = pathlib.Path(__file__).resolve().parent.parent
SAID = "Use the half-up rule the finance team wrote down, and name the file it is in."
RECORD = "The record says totals are rounded half up, and why."


def _handed_to_the_run(w, ref: str) -> list[str]:
    """What the card's next run is handed of what people said — by the function the worker's
    `run_job` calls for it (`activities._said_since`), over the real record and the real thread."""
    from beeverforge.runtime.temporal import activities as acts

    return [c["body"] for c in acts._said_since(w.project, ref, _tracker(w))]


def _a_card_that_never_ran(w, *, names: str = "", in_the_code_repository: bool = False) -> str:
    """A card that delivers a design record, queued and never run, on a product that keeps its
    design records in its documents — with `names`, one whose text names another card; with
    `in_the_code_repository`, one whose document is a file of the code repository's docs (a
    document card whatever it is said to deliver)."""
    _commit(w.docs, "design-records/0001-totals.md", "# 1. Totals\n\nAccepted.\n",
            "the product keeps its design records in its documents")
    if in_the_code_repository:
        return queued(w, "Record the rounding decision",
                      ("`docs/decisions/0001-rounding.md` says totals are rounded half up.",))
    criteria = (RECORD, f"It keeps the wording of {names}.") if names else (RECORD,)
    return queued(w, "Write the design record for the rounding of totals", criteria)


# ── the three writes of the start check, through the functions that make them ──────────────────

def _its_kinds(w, ref: str) -> None:
    from beeverforge.product import criterion_kinds

    assert criterion_kinds.written_on_the_card(w.project, ref, tracker=_tracker(w)), (
        "the kinds were not written: this test would prove nothing")


def _what_it_delivers(w, ref: str) -> None:
    from beeverforge.runtime.temporal import activities as acts

    kind = acts._say_what_it_delivers(w.project, _tracker(w), _tracker(w).get_ticket(ref),
                                      lang="en")
    assert kind == "documents" and _tracker(w).get_ticket(ref).delivers == "documents", (
        "what it delivers was not written: this test would prove nothing")


def _what_it_waits_for(w, ref: str, other: str) -> None:
    from beeverforge.runtime.temporal import activities as acts

    acts._decide_the_waits(w.project, _tracker(w), _tracker(w).get_ticket(ref),
                           [(f"#{other}", f"It keeps the wording of #{other}.")], [],
                           f"It keeps the wording of #{other}.", lang="en")
    assert _tracker(w).get_ticket(ref).waits_decided is not None, (
        "what it waits for was not written: this test would prove nothing")


@pytest.mark.parametrize("writes", [("kinds",), ("delivers",), ("waits",),
                                    ("delivers", "waits", "kinds")])
def test_after_the_start_checks_own_writes_what_a_person_said_still_reaches_the_run(world,
                                                                                   writes):
    other = queued(world, "Word the invoice footer", ("The footer says how to pay.",))
    _board(world).set_column(issue=f"#{other}", issue_url="", name="Backlog")
    ref = (_a_card_that_never_ran(world, in_the_code_repository=True) if writes == ("kinds",)
           else _a_card_that_never_ran(world, names=f"#{other}"))
    _tracker(world).say(f"#{ref}", SAID, author=ASKER)
    assert _handed_to_the_run(world, ref) == [SAID], "before any write: the instruction is there"
    before = len(history(world, ref).rows)

    for write in writes:
        {"kinds": lambda: _its_kinds(world, ref),
         "delivers": lambda: _what_it_delivers(world, ref),
         "waits": lambda: _what_it_waits_for(world, ref, other)}[write]()

    written = [r for r in history(world, ref).rows[before:] if r.event == "edited"]
    assert len(written) == len(writes), "each write went through the card's door, as an edit"
    assert all(voice.platforms_own_hand(r.by) for r in written), [r.by for r in written]
    assert _handed_to_the_run(world, ref) == [SAID], (
        "the factory wrote on the card, and the person's instruction no longer reaches its run")
    assert [c["body"] for c in endings.instruction_for(world.project, ref,
                                                       tracker=_tracker(world))] == [SAID]


# ── a person's edit still moves the cut ─────────────────────────────────────────────────────────

def test_a_persons_edit_after_the_comment_still_moves_the_cut(world):
    """What was said before a PERSON rewrote the card is in the card they wrote: it is not handed
    again. What is said after it is."""
    from beeverforge.lifecycle import CardEvent, transition

    ref = _a_card_that_never_ran(world)
    tracker = _tracker(world)
    tracker.say(f"#{ref}", SAID, author=ASKER)
    body = tracker.get_ticket(ref).raw

    moved = transition(world.project, ref, CardEvent.EDITED, by=ASKER, tracker=tracker,
                       act=lambda: tracker.update_body(ref, body + "\nIt names the file.\n"),
                       facts={"note": "edited by its requester"})

    assert not moved.refused and not voice.platforms_own_hand(ASKER)
    assert _handed_to_the_run(world, ref) == [], "said before the person's own edit: in the card"
    tracker.say(f"#{ref}", "And keep it to one page.", author=ASKER)
    assert _handed_to_the_run(world, ref) == ["And keep it to one page."]


def test_a_roles_edit_on_a_persons_confirmed_word_moves_it_as_that_persons(world):
    """The product role writes a person's instruction on the card on their word: the record keeps
    it under that person's name (`shared_files.instruct_card`), so it is a person's edit."""
    from beeverforge.product import shared_files

    ref = _a_card_that_never_ran(world)
    _tracker(world).say(f"#{ref}", SAID, author=ASKER)

    done = shared_files.instruct_card(world.project, f"#{ref}", "Write it in English.", by=ASKER)

    assert done.ok, done.why
    [row] = [r for r in history(world, ref).rows if r.event == "edited"]
    assert row.by == ASKER and not voice.platforms_own_hand(row.by)
    assert SAID not in _handed_to_the_run(world, ref), (
        "said before the card was rewritten on the person's word: it is in the card now")


# ── after a run, the next one is handed what was said SINCE it ──────────────────────────────────

def _a_run_delivered(w, ref: str) -> None:
    """A run of the card as the record keeps one: its pull request, its merge, its delivery —
    written through the card's door, by the names the worker writes them under."""
    from beeverforge.lifecycle import CardEvent, transition

    for event, facts in ((CardEvent.PR_OPENED, {"pr": "https://forge.example/acme/pull/7"}),
                         (CardEvent.MERGED, {"pr": "https://forge.example/acme/pull/7"}),
                         (CardEvent.DELIVERED, {})):
        moved = transition(w.project, ref, event, by="the job", tracker=_tracker(w), facts=facts)
        assert not moved.refused, (event, moved.refused)


@pytest.mark.parametrize("ended_before", [True, False])
def test_a_run_after_a_delivered_run_is_handed_what_was_said_since_it_never_before(world,
                                                                                  ended_before):
    """Comment A; a run that is delivered; comment B; a second run. THE SECOND RUN IS HANDED B,
    NEVER A: the first run read A and acted on it.

    WHAT HAPPENED, on a card that had once ended without delivering (`ended_before`): the cut was
    taken from the newest ending anywhere in the card's record, though a whole run had been
    delivered after it — so every later run was handed everything said since that old ending,
    stale words, some of them already acted on."""
    if ended_before:
        world.model.answer = answer(step(changes=[the_doors_bed.NOT_THERE]))
        ref = the_doors_bed.not_ready(world)
        assert not door(world, ref).ok and endings.streak(history(world, ref)), (
            "the card ended without delivering: the case this test is for")
    else:
        ref = queued(world)
    said_a = "A: the module is src/export/writer.py, take that one."
    said_b = "B: after the delivery — the footer still shows three decimals."
    _tracker(world).say(f"#{ref}", said_a, author=ASKER)
    if ended_before:
        from beeverforge.lifecycle import CardEvent, transition

        back = transition(world.project, ref, CardEvent.PROMOTED, by=ASKER, tracker=_tracker(world))
        assert not back.refused, back.refused      # its requester queues it again
    assert _handed_to_the_run(world, ref) == [said_a], "the first run is handed A"

    _a_run_delivered(world, ref)
    assert _handed_to_the_run(world, ref) == [], "nothing was said since the run"
    _tracker(world).say(f"#{ref}", said_b, author=ASKER)

    assert _handed_to_the_run(world, ref) == [said_b], (
        "the second run is handed what the first one already read")
    assert [c["body"] for c in endings.instruction_for(world.project, ref,
                                                       tracker=_tracker(world))] == [said_b]


def test_an_ending_nothing_ran_after_is_still_where_the_next_run_reads_from(world):
    """The rule the fix must not move: a card that ended without delivering, a person's comment,
    then a person's correction of the card (which lifts the ending). No run happened since the
    ending — what was said after it is what the next run is handed."""
    from beeverforge.lifecycle import CardEvent, transition

    world.model.answer = answer(step(changes=[the_doors_bed.NOT_THERE]))
    ref = the_doors_bed.not_ready(world)
    assert not door(world, ref).ok
    tracker = _tracker(world)
    tracker.say(f"#{ref}", SAID, author=ASKER)
    body = tracker.get_ticket(ref).raw
    moved = transition(world.project, ref, CardEvent.EDITED, by=ASKER, tracker=tracker,
                       act=lambda: tracker.update_body(ref, body + "\nIt names the file.\n"),
                       facts={"note": "corrected by its requester"})

    assert not moved.refused and not endings.streak(history(world, ref)), "the ending is lifted"
    assert _handed_to_the_run(world, ref) == [SAID]


def test_a_job_a_person_stopped_is_an_ending_the_next_run_reads_from(world):
    """An ending is a trace of a run WHOEVER RECORDED IT: a person who stopped the card's job
    writes no row of the job's own. What was said after the stop — and a correction that lifts it
    — is what the next run is handed; what was said before it is not."""
    from beeverforge.actions import catalog
    from beeverforge.lifecycle import CardEvent, transition

    ref = queued(world)
    tracker = _tracker(world)
    tracker.say(f"#{ref}", "Before the stop: use the old module.", author=ASKER)
    stopped = transition(world.project, ref, CardEvent.STOPPED, by="po-admin-7", tracker=tracker,
                         facts=catalog._ended(world.project, ref, tracker, endings.STOPPED,
                                              by="po-admin-7", why="the wrong module"))
    assert not stopped.refused, stopped.refused
    tracker.say(f"#{ref}", SAID, author=ASKER)
    body = tracker.get_ticket(ref).raw
    moved = transition(world.project, ref, CardEvent.EDITED, by=ASKER, tracker=tracker,
                       act=lambda: tracker.update_body(ref, body + "\nIt names the file.\n"),
                       facts={"note": "corrected by its requester"})

    assert not moved.refused and not endings.streak(history(world, ref)), "the stop is lifted"
    assert [r.event for r in history(world, ref).rows if r.event in endings._A_RUN_WROTE] == [], (
        "no row of a job's own: the stop is the only trace of the run")
    assert _handed_to_the_run(world, ref) == [SAID]


# ── the door and the run read one answer ───────────────────────────────────────────────────────

def test_the_door_and_the_run_read_the_same_answer(world):
    """The door makes the start check's writes itself. What the rehearsal was handed, what the
    verdict is recorded with and what the run is handed afterwards are one answer: the person's
    instruction — and the next door finds its verdict."""
    from beeverforge.product.delivery import OUTBOX

    world.model.answer = answer(step(changes=[], check="manual-verify",
                                     creates=[f"{OUTBOX}/design-records/0002-rounding.md"]))
    ref = _a_card_that_never_ran(world)
    _tracker(world).say(f"#{ref}", SAID, author=ASKER)

    assert door(world, ref).ok

    card = _tracker(world).get_ticket(ref)
    assert card.delivers == "documents" and card.acceptance_criteria[0].verified_by == "reading", (
        "the door wrote on the card: the case this test is for")
    assert SAID in world.model.prompts[0], "the rehearsal was handed the instruction"
    assert _handed_to_the_run(world, ref) == [SAID], "and so is the run, after the door's writes"
    handed = endings.instruction_for(world.project, ref, tracker=_tracker(world))
    assert ready.latest(world.project, ref).instruction == ready.spoken(handed) != ""
    assert door(world, ref).ok and len(world.model.prompts) == 1, "the same card: judged once"


# ── who wrote: every name the platform writes under, and every place it writes a card's text ───

#: The actor of the paths that have no subject, in each form a record keeps it.
def _nobodys_word() -> list[str]:
    from beeverforge.actions.base import SYSTEM

    return [str(SYSTEM), SYSTEM.id, ""]


@pytest.mark.whole_tree
def test_every_name_the_platform_passes_to_a_cards_door_is_classed():
    """Read off the package, as the note guard reads it: every literal the code passes as `by=`.
    Each is the platform's own hand, or one of the two that stand for a person nobody named."""
    passed = _actors_the_code_passes()
    assert {"the workflow", "tech-lead", "observed"} <= set(passed), "the walk reads nothing"
    assert voice.STANDS_FOR_A_PERSON == {"observed", "a person"} <= set(voice._PLATFORM_ACTORS)
    unclassed = {who: where for who, where in passed.items()
                 if not voice.platforms_own_hand(who) and who not in voice.STANDS_FOR_A_PERSON}
    assert not unclassed, (
        f"these names are written on a card's record and are neither the platform's own hand nor "
        f"a person's stand-in — an edit under one would hide what people said: {unclassed}")


@pytest.mark.parametrize("who", sorted(voice._PLATFORM_ACTORS) + _nobodys_word())
def test_an_edit_under_any_name_of_the_platform_moves_no_cut_and_a_persons_stand_in_does(world,
                                                                                         who):
    """THE BEHAVIOUR, for every name in the platform's own register and for the actor of the paths
    with no subject: a real `edited` row under it, through the card's door, on a card a person
    commented. The platform's own hand hides nothing; a stand-in for a person is a person."""
    from beeverforge.lifecycle import CardEvent, transition

    ref = queued(world)
    tracker = _tracker(world)
    tracker.say(f"#{ref}", SAID, author=ASKER)
    body = tracker.get_ticket(ref).raw

    moved = transition(world.project, ref, CardEvent.EDITED, by=who, tracker=tracker,
                       act=lambda: tracker.update_body(ref, body + "\nA line somebody added.\n"),
                       facts={"note": "a line was added"})

    assert not moved.refused, moved.refused
    own = who not in voice.STANDS_FOR_A_PERSON
    assert voice.platforms_own_hand(who) is own
    assert _handed_to_the_run(world, ref) == ([SAID] if own else []), who


#: WHO WROTE, for every way a record names a writer: `(the name, who it is)`. The platform's own
#: names (the register's, the Tech Lead's actor id, its posting identity, a bot's login, the actor
#: of the paths with no subject, nobody at all); the two that stand for a person nobody named; and
#: people — by login, or through an action's transport.
WRITERS = [("the workflow", "platform"), ("the factory", "platform"), ("the job", "platform"),
           ("tech-lead", "platform"), ("techlead", "platform"), ("TechLead", "platform"),
           ("the platform", "platform"), ("the product role", "platform"),
           ("beeverforge[bot]", "platform"), ("some-app[bot]", "platform"),
           ("system", "platform"), ("the factory (via internal)", "platform"), ("", "platform"),
           ("observed", "somebody"), ("a person", "somebody"),
           ("ana", "person"), ("ana (via api)", "person"), ("po-admin-7 (via chat)", "person")]


@pytest.mark.parametrize(("who", "is_"), WRITERS)
def test_who_wrote_is_one_rule_for_the_cut_and_for_what_settles_a_question(who, is_):
    """TWO READERS, ONE RULE (`voice.who_wrote`). What people said on a card is cut at a write of
    its text unless the platform's own hand made it; a needs-action question is settled by an
    edit only when a person the record names made it. They were two lists of names, and each
    knew names the other did not: an edit by a bot's login cut what people had said, and an edit
    by "the workflow" settled a question nobody had answered."""
    from beeverforge.product import action_sessions

    assert voice.who_wrote(who) == {"platform": voice.PLATFORM, "somebody": voice.SOMEBODY,
                                    "person": voice.PERSON}[is_]
    assert voice.platforms_own_hand(who) is (is_ == "platform")
    row = SimpleNamespace(event="edited", by=who, facts={}, ts="2026-11-02T10:00:00+00:00")
    assert endings._a_person_wrote_its_text(row) is (is_ != "platform"), (
        "the cut: anybody's write but the platform's own")
    assert (action_sessions.moved_on("edited", {}, by=who) == "corrected") is (is_ == "person"), (
        "what settles a question: only a person the record names")


#: THE PLACES THAT WRITE A CARD'S TEXT THROUGH ITS DOOR UNDER A NAME THEIR CALLER GIVES THEM — the
#: person who acted or confirmed, or the actor of the paths with no subject (which the cases above
#: prove moves no cut). `file:function`, read off the package below: a place that is not here, and
#: passes no name of the platform's own, fails the walk — class it, or write under the platform's
#: name.
UNDER_THE_CALLERS_NAME = {
    "beeverforge/actions/catalog.py:_card_create",
    "beeverforge/actions/catalog.py:_card_edit",
    "beeverforge/product/shared_files.py:_edited",
    "beeverforge/product/module.py:ProductModule._filed_through_the_door",
    "beeverforge/product/module.py:ProductModule.correct_card",
    "beeverforge/product/module.py:ProductModule.correct_split",
    "beeverforge/product/module.py:ProductModule.write_the_instruction",
}
#: The events that write a card's text, and the calls that take one to the door.
TEXT_EVENTS = {"EDITED", "FILED"}
THROUGH_THE_DOOR = DOOR | {"_through_the_door"}


def _named(name: str, path: pathlib.Path, tree: ast.Module) -> str:
    """The string a module-level name stands for — its own constant, one it imports, or another
    name it is assigned (`BY = TECH_LEAD`) — or `""` when it is a value its caller gives."""
    found = _resolved(name, path, tree)
    if found:
        return found
    for node in tree.body:
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Name)
                and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)):
            return _resolved(node.value.id, path, tree) or ""
    return ""


def _writes_of_a_cards_text() -> dict[str, list[str]]:
    """`{file:function: [the names it writes under, "" for one its caller gives]}` for every call
    that takes `CardEvent.EDITED` or `CardEvent.FILED` to a card's door."""
    found: dict[str, list[str]] = {}
    for path in sorted((ROOT / "beeverforge").rglob("*.py")):
        tree = parsed(path)
        scopes: list[tuple[str, ast.AST]] = []

        def walk(node, prefix="", scopes=scopes):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    name = f"{prefix}{child.name}"
                    if not isinstance(child, ast.ClassDef):
                        scopes.append((name, child))
                    walk(child, f"{name}." if isinstance(child, ast.ClassDef) else prefix)
                else:
                    walk(child, prefix)

        walk(tree)
        for name, scope in scopes:
            for call in ast.walk(scope):
                if not isinstance(call, ast.Call):
                    continue
                called = getattr(call.func, "id", None) or getattr(call.func, "attr", None)
                if called not in THROUGH_THE_DOOR or not any(
                        isinstance(a, ast.Attribute) and a.attr in TEXT_EVENTS
                        and getattr(a.value, "id", "") == "CardEvent" for a in call.args):
                    continue
                by = next((kw.value for kw in call.keywords if kw.arg == "by"), None)
                literal = ""
                if isinstance(by, ast.Constant) and isinstance(by.value, str):
                    literal = by.value
                elif isinstance(by, ast.Name):
                    literal = _named(by.id, path, tree)
                found.setdefault(f"{path.relative_to(ROOT)}:{name}", []).append(literal)
    return found


@pytest.mark.whole_tree
def test_every_place_that_writes_a_cards_text_is_walked_and_none_of_the_platforms_moves_the_cut():
    writes = _writes_of_a_cards_text()
    assert "beeverforge/product/criterion_kinds.py:written_on_the_card" in writes, (
        f"the walk no longer sees the start check's own writes — it reads nothing: "
        f"{sorted(writes)}")
    would_move = {where: names for where, names in writes.items()
                  if any(n and not voice.platforms_own_hand(n) for n in names)}
    assert not would_move, (
        f"these write a card's text under a name that is not the platform's own: what a person "
        f"said before it would no longer reach the card's run: {would_move}")
    unclassed = sorted(where for where, names in writes.items()
                       if "" in names and where not in UNDER_THE_CALLERS_NAME)
    assert not unclassed, (
        f"these write a card's text under a name their caller gives and nobody classed them: "
        f"write under the platform's own name, or add them to UNDER_THE_CALLERS_NAME once the "
        f"name is the person's who acted or confirmed: {unclassed}")
    gone = sorted(UNDER_THE_CALLERS_NAME - set(writes))
    assert not gone, f"classed, and no longer there: {gone}"
