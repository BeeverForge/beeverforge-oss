"""The door before the lane holds a card only for what truly blocks it — and a run that ended with
no reason is not counted as its miss (ready-before-the-lane, the second reading in shadow).

WHAT THE READING SAID. In two days the door judged 37 cards in shadow. It would have held 6, and 4
of those were delivered anyway by the builder; over the two readings, 10 would-holds, 8 delivered,
none ever shown right. Two cards it passed stopped for refinement. Three defects:

  * A STALE WAIT. A card was held as "criteria 1 and 2 need the delivery of #N, and the card's
    decision says it does not wait for it" — the day after #N was delivered, and again when judged
    later. The contract's resolver read "not in `depends_on`" as a contradiction and never asked
    the board, and the decision is written without the cards already delivered.
  * SUPPLIED MATERIAL NOBODY SUPPLIED. A card worked from "the supplied LG-07 CSV files", which were
    on no card and in no tree. Its contract was complete, so the door let it by with no model; the
    builder changed nothing and the card bounced.
  * HOLDS FOR DETAILS. The other would-holds were details the builder had to decide — the fate of a
    folder the card does not name, an undecided term, which version of a rule set — and the builder
    settled each and delivered.

THE RULE THIS FILE HOLDS, on the door's own bed (a deployment's registry, its local board, its
SQLite store, the card's code repository and the product's documents, the model faked):
  * A CARD ALREADY DELIVERED IS NEVER A WAIT — at the contract, in the rehearsal's answer, and for a
    verdict taken before the delivery, which is judged again on the board as it is;
  * INPUT MATERIAL A CARD SAYS IT WAS SUPPLIED is looked for where the builder will look; named
    and nowhere, it holds the card, saying what is missing and that its requester supplies it; not
    named, the card is rehearsed;
  * THE DOOR HOLDS ON THREE THINGS ONLY — material nobody supplied, a delivery not made yet, a
    criterion nothing can prove (and what the deployment cannot reach, the operators'). A detail
    the builder settles is a NOTE, handed with the plan and kept with the verdict, never a hold;
  * A RUN THAT CHANGED NOTHING AND GAVE NO REASON is counted apart — not an escape, not a catch;
  * THE SHAPES OF THE READING, replayed: each gives the verdict it should.
Generic examples only.
"""

from __future__ import annotations

import json

import pytest

from beeverforge.contracts import refinement
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket, WaitsDecision
from beeverforge.product import contract
from beeverforge.runtime import ready, rehearsal
from tests import test_a_card_is_rehearsed_before_the_lane as the_doors_bed
from tests.test_a_card_is_rehearsed_before_the_lane import (
    _column,
    _tracker,
    answer,
    door,
    queued,
    step,
)
from tests.test_a_new_gate_starts_as_a_witness import standing
from tests.test_readiness_is_measured_like_a_classifier import FIXTURE, _tool

pytestmark = pytest.mark.the_door
world = the_doors_bed.world
git_bed = the_doors_bed.git_bed


@pytest.fixture
def shadow(world):
    standing(world, "shadow")
    return world


# ── pure: a card and the trees a run would have ───────────────────────────────────────────────

TREE = ["src/invoices/totals.py", "tests/test_totals.py"]
FOLDERS = {"src", "src/invoices", "tests"}


def a_card(*texts: str, needs=("code:src/invoices/totals.py",), decided: bool = True,
           body: str = "") -> Ticket:
    """A card whose contract is complete: every criterion declares what it relies on and its
    check, and what it waits for is decided (nothing)."""
    return Ticket(id="#7", title="Reconcile the totals", objective="The totals agree.",
                  repo="acme/shop", raw=body,
                  acceptance_criteria=[AcceptanceCriterion(
                      text=t, needs=list(needs), verified_by="new test: tests/test_ledger.py")
                      for t in texts],
                  waits_decided=WaitsDecision(by="tech-lead") if decided else None)


def a_reach(*, code=TREE, docs=("requirements/0007-show-the-invoice-totals.md",),
            delivered=None, requirement: str | None = None) -> contract.Reach:
    """What a run would have: a code tree, the product's documents, the board's word on
    deliveries. `code=None` / `docs=None`: a tree nobody could list."""
    return contract.Reach(
        code=lambda p: p in TREE or p in FOLDERS, code_commit="c0ffee", gates=("test: pytest -q",),
        context_repo="acme/invoices-context", context_commit="d0c5",
        context=lambda p: False, requirement=requirement, delivered=delivered,
        code_files=(lambda: list(code)) if code is not None else (lambda: None),
        context_files=(lambda: list(docs)) if docs is not None else (lambda: None))


# ── a card already delivered is never a wait ───────────────────────────────────────────────────

def test_a_criterion_that_needs_a_card_already_delivered_has_what_it_needs():
    """THE STALE WAIT, AT ITS ROOT: the card's decision says it waits for nothing (the card it
    names was delivered, so nobody asked), and the criterion `needs` that card's delivery. The
    resolver asks the board; a yes is the need met. Not known, a no, or a board that breaks: the
    need is judged as it always was."""
    decided = a_card("Each total shows the credit notes of #12.", needs=["card:#12"])
    undecided = a_card("Each total shows the credit notes of #12.", needs=["card:#12"],
                       decided=False)

    for card in (decided, undecided):
        assert contract.resolve("card:#12", card, a_reach(delivered=lambda c: c == "#12")).ok
        assert contract.validate(card, a_reach(delivered=lambda c: c == "#12")).missing == ()

    def broken(card: str) -> bool:
        raise RuntimeError("the tracker is rate limited")

    for board in (None, lambda c: None, lambda c: False, broken):
        [item] = contract.validate(decided, a_reach(delivered=board)).missing
        assert item.kind == contract.WAIT_CONTRADICTED and item.card == "#12", board
    [item] = contract.validate(undecided, a_reach(delivered=lambda c: False)).missing
    assert item.kind == contract.WAIT_UNDECIDED


def test_a_wait_delivered_after_the_card_was_written_holds_nothing_and_the_verdict_is_retaken(
        shadow):
    """ON THE BED, AS IT HAPPENED: card B `needs` card A, and the Tech Lead decided B waits for
    nothing. While A is open the door would hold B for that contradiction — right for that board.
    A is delivered; B's text, its code and its documents are exactly as they were, so its verdict
    would be reused as it stands: the door judges it again because the delivery it was held for is
    made, and B is ready — born ready, no model asked."""
    first = queued(shadow, "Record the credit notes", ("Each credit note is recorded.",))
    front = ('---\ndepends_on: []\ndepends_on_decided_by: "tech-lead"\n'
             'proves_with: ["new test: tests/test_credit_notes.py"]\n'
             f'needs: [["card:#{first}", "code:src/invoices/totals.py"]]\n---\n')
    then = queued(shadow, "Show the credit notes beside the totals",
                  (f"Each total shows the credit notes card #{first} records beside it.",),
                  front=front)

    held = door(shadow, then)
    assert held.ok and held.would_have_held and "does not wait for" in held.said
    asked = len(shadow.model.prompts)

    _tracker(shadow).close_ticket(first, "delivered", delivered=True)
    again = door(shadow, then)

    assert again.ok and not again.would_have_held, again.said
    verdict = ready.latest(shadow.project, then)
    assert verdict.ready and verdict.kind == ready.CONTRACT
    assert len(shadow.model.prompts) == asked, "born ready: no model was asked again"


def test_a_wait_the_rehearsal_names_on_a_card_already_delivered_is_a_note():
    """THE REHEARSAL READS THE CARD AND THE CODE, NEVER THE BOARD: a dependency it names on a card
    already delivered is checked against the board by the platform, and rides with the plan as a
    note. Not delivered, it holds the card as a wait."""
    card = a_card("Each invoice shows its triage summary row.")
    said = rehearsal.parse({
        "plan": [{"criterion": 1, "reads": ["code:src/invoices/totals.py"],
                  "changes": ["src/invoices/totals.py"], "creates": ["tests/test_summary_row.py"],
                  "check": "new test: tests/test_summary_row.py"}],
        "missing": [{
            "criterion": 1, "needed": "the triage table, which #121 creates",
            "kind": "dependency", "card": "#121", "who": "tech-lead"}]})

    delivered = rehearsal.verify(said, card, a_reach(delivered=lambda c: c == "#121"))
    assert delivered.ok and delivered.missing == ()
    [note] = delivered.notes
    assert note.criterion == 1 and "#121 is delivered" in note.text
    assert delivered.checked["delivered"] == 1

    waits = rehearsal.verify(said, card, a_reach(delivered=lambda c: False))
    [item] = waits.missing
    assert not waits.ok and item.cause == refinement.WAIT and item.card == "#121"


# ── input material the card says it was supplied ──────────────────────────────────────────────

SUPPLIED = "The totals match the supplied LG-07 CSV files row by row."


def test_supplied_material_the_card_names_and_no_tree_holds_is_missing_and_the_requesters():
    """THE ESCAPE: a complete contract whose criterion works from files nobody supplied. Missing,
    saying what (the card's own words), what was looked for, where, and who supplies it."""
    found = contract.validate(a_card(SUPPLIED), a_reach())

    [item] = found.missing
    assert not found.complete
    assert item.kind == contract.NEED_NOT_SUPPLIED and item.criterion == 1
    assert item.who == contract.REQUESTER and item.cause == refinement.CARD_CONTENT
    assert "the supplied LG-07 CSV files" in item.needed and "“LG-07”" in item.needed
    assert any("code repository" in w for w in item.looked)
    assert any("attached to the requirement" in w for w in item.looked)
    assert "LG-07" in item.proposed and "context:" in item.proposed
    said = contract.sentence(found.missing, "en")
    assert "criterion 1 needs" in said and "LG-07" in said


@pytest.mark.parametrize("where", [
    {"code": [*TREE, "tests/data/lg_07/rows.csv"]},
    {"docs": ["requirements/attachments/LG-07-ledger.csv"]},
    {"body": "| LG-07 | 10.00 |\n|---|---|\n"},
    {"requirement": "## Rules\n\n```\nLG-07,10.00\n```\n"},
])
def test_supplied_material_that_is_where_the_builder_looks_is_not_missing(where):
    """In the code tree, in the product's documents (where a file attached to the requirement is
    filed), quoted in the card's body or in the requirement — each is material the builder has."""
    reach = a_reach(code=where.get("code", TREE),
                    docs=where.get("docs", ("requirements/0007-x.md",)),
                    requirement=where.get("requirement"))
    found = contract.validate(a_card(SUPPLIED, body=where.get("body", "")), reach)

    assert found.missing == () and found.complete


def test_a_file_of_another_type_than_the_card_says_is_not_the_material():
    found = contract.validate(a_card(SUPPLIED), a_reach(code=[*TREE, "docs/LG-07.pdf"]))
    assert [m.kind for m in found.missing] == [contract.NEED_NOT_SUPPLIED]


@pytest.mark.parametrize("text", [
    "The totals match the supplied CSV files.",
    "The totals match the supplied 12 files.",
])
def test_supplied_material_the_card_does_not_name_is_rehearsed_never_held(text):
    """"The supplied CSV files" cannot be told apart from what the card's own feature receives:
    the card is not born ready, and the rehearsal opens the trees. Nothing is called missing."""
    found = contract.validate(a_card(text), a_reach())
    assert found.missing == () and not found.complete
    assert contract.supplied(a_card(text), a_reach()).suspected


@pytest.mark.parametrize("text", [
    "The importer reads the CSV file supplied by the user and rejects rows without an id.",
    "The export files provided to the client carry the Q3 totals.",
    "The rates as provided in the file are applied.",
    "The totals are summed per line.",
])
def test_what_the_feature_receives_or_hands_over_is_no_material_to_supply(text):
    found = contract.validate(a_card(text), a_reach())
    assert found.missing == () and found.complete, text


def test_supplied_material_in_a_tree_nobody_could_list_is_rehearsed_never_held():
    for reach in (a_reach(code=None), a_reach(docs=None)):
        found = contract.validate(a_card(SUPPLIED), reach)
        assert found.missing == () and not found.complete


def test_supplied_material_is_looked_for_at_the_door_and_never_refuses_a_card_being_written():
    assert contract.validate(a_card(SUPPLIED), a_reach(), writing=True).missing == ()


def test_supplied_material_is_read_in_portuguese_too():
    text = "Os totais batem com os ficheiros CSV do LG-07 fornecidos pela área financeira."
    [item] = contract.validate(a_card(text), a_reach()).missing
    assert item.kind == contract.NEED_NOT_SUPPLIED and "LG-07" in item.needed


@pytest.mark.parametrize("how", ["shadow", "gate"])
def test_a_born_ready_card_that_works_from_files_nobody_supplied_is_caught_by_its_contract(
        world, how):
    """ON THE BED: the card declares its whole contract. In shadow the door records that it would
    have held it, for its content; at a gate it is held and goes to its product owner, who takes
    it to the requester with the missing files named."""
    standing(world, how)
    front = ('---\ndepends_on: []\ndepends_on_decided_by: "tech-lead"\n'
             'proves_with: ["new test: tests/test_ledger.py"]\n'
             'needs: [["requirement:Rules", "code:src/invoices/totals.py"]]\n---\n')
    ref = queued(world, "Reconcile the totals against the ledger", (SUPPLIED,), front=front)

    out = door(world, ref)

    verdict = ready.latest(world.project, ref)
    assert not verdict.ready and verdict.kind == ready.CONTRACT
    assert verdict.cause == refinement.CARD_CONTENT and "LG-07" in verdict.said
    if how == "shadow":
        assert out.ok and out.would_have_held and "LG-07" in out.said
    else:
        assert not out.ok and _column(world, ref) == "backlog"
        [(card, reason, _kw)] = world.asked
        assert card.lstrip("#") == ref and "LG-07" in reason


# ── three things hold; a detail is a note ──────────────────────────────────────────────────────

@pytest.mark.parametrize("kind, who, card, holds, cause, missing_kind", [
    ("material", "requester", "", True, refinement.CARD_CONTENT, contract.NEED_UNRESOLVED),
    ("dependency", "tech-lead", "#121", True, refinement.WAIT, contract.WAIT_UNDECIDED),
    # work it relies on that no card is named for: nobody can decide a wait about it
    ("dependency", "tech-lead", "", True, refinement.CARD_CONTENT, contract.NEED_UNRESOLVED),
    ("unprovable", "product-owner", "", True, refinement.CARD_CONTENT, contract.NEED_UNPROVABLE),
    ("capability", "product-owner", "", True, refinement.PLATFORM_CAPABILITY,
     contract.NEED_OUT_OF_REACH),
    # the operators as who supplies it: what the deployment cannot reach
    ("material", "operators", "", True, refinement.PLATFORM_CAPABILITY, contract.NEED_OUT_OF_REACH),
    # THE OLDER WORDS of an answer recorded before the categories, read as they meant
    ("content", "requester", "", True, refinement.CARD_CONTENT, contract.NEED_UNRESOLVED),
    ("wait", "tech-lead", "#121", True, refinement.WAIT, contract.WAIT_UNDECIDED),
    # A DETAIL THE BUILDER SETTLES, and anything not shown to be one of the three
    ("decision", "product-owner", "", False, "", ""),
    ("detail", "requester", "", False, "", ""),
    ("decision", "operators", "", False, "", ""),
    ("", "product-owner", "", False, "", ""),
    ("an opinion", "product-owner", "", False, "", ""),
])
def test_what_the_rehearsal_says_is_missing_holds_only_in_one_of_three_categories(
        kind, who, card, holds, cause, missing_kind):
    said = rehearsal.parse({"plan": [], "missing": [{
        "criterion": 1, "needed": "what the criterion relies on", "looked": ["src/"],
        "who": who, "kind": kind, "card": card}]})

    if holds:
        [item] = said.missing
        assert said.notes == () and item.cause == cause and item.kind == missing_kind
        assert item.card == (card if cause == refinement.WAIT else "")
    else:
        [note] = said.notes
        assert said.missing == () and note == rehearsal.Note(1, "what the criterion relies on")
    assert rehearsal.HOLDS == {"material", "dependency", "unprovable", "capability"}


def test_a_detail_left_to_the_builder_never_holds_the_card_and_rides_with_the_plan():
    """A criterion planned with a step and a detail beside it, and one whose only word is a detail:
    the plan is verified, nothing is missing, and the builder is handed both details — beside the
    step, and after the steps."""
    card = a_card("Every draft older than a year is archived.", "The archive is listed.")
    said = rehearsal.parse({
        "plan": [{"criterion": 1, "reads": ["code:src/invoices/totals.py"],
                  "changes": ["src/invoices/totals.py"], "creates": ["tests/test_drafts.py"],
                  "check": "new test: tests/test_drafts.py"}],
        "missing": [
            {"criterion": 1, "needed": "whether a draft with a pending credit note is archived",
             "kind": "decision"},
            {"criterion": 2, "needed": "which order the archive is listed in", "kind": "decision"}]})

    checked = rehearsal.verify(said, card, a_reach())
    plan = rehearsal.render(checked.steps, card, notes=checked.notes)

    assert checked.ok and checked.missing == () and len(checked.notes) == 2
    assert "yours to settle: whether a draft with a pending credit note is archived" in plan
    assert "criterion 2: which order the archive is listed in" in plan


def test_on_the_bed_a_detail_is_recorded_with_the_verdict_and_handed_to_the_builder_at_a_gate(
        world):
    """In shadow the card is READY — not a would-hold — and its verdict keeps the detail on the
    card's record. The day the door is a gate, the builder's `## Plan` carries it."""
    standing(world, "shadow")
    world.model.answer = answer(step(), missing=[{
        "criterion": 1, "needed": "whether a total of exactly half a cent rounds up or to even",
        "kind": "decision", "who": "product-owner"}])
    ref = queued(world)

    out = door(world, ref)

    assert out.ok and not out.would_have_held
    verdict = ready.latest(world.project, ref)
    assert verdict.ready and verdict.notes == ({
        "criterion": 1, "text": "whether a total of exactly half a cent rounds up or to even"},)
    assert ready.counters(world.project)["would_have_held"] == 0

    standing(world, "gate")
    assert "yours to settle: whether a total of exactly half a cent" in door(world, ref).plan


def test_a_material_the_rehearsal_finds_still_holds_and_its_details_are_kept_beside_it(shadow):
    shadow.model.answer = answer(step(), missing=[
        {"criterion": 1, "needed": "the rounding table finance keeps", "kind": "material",
         "who": "requester", "looked": ["documents/"]},
        {"criterion": 1, "needed": "where the rounding helper lives", "kind": "decision"}])
    ref = queued(shadow)

    out = door(shadow, ref)

    assert out.ok and out.would_have_held and "the rounding table" in out.said
    assert "rounding helper" not in out.said, "a detail is never a reason given for a hold"
    verdict = ready.latest(shadow.project, ref)
    assert verdict.notes == ({"criterion": 1, "text": "where the rounding helper lives"},)


# ── a run that ended with no reason is counted apart ───────────────────────────────────────────

def test_a_run_that_changed_nothing_and_gave_no_reason_is_neither_an_escape_nor_a_catch(shadow):
    """It may be the builder's failure as well as the card's: counted under its own name, beside
    the door's cells, for a card the door started and for one it would have held alike."""
    started = queued(shadow)
    assert door(shadow, started).ok and not door(shadow, started).would_have_held
    shadow.model.answer = answer(step(), missing=[{
        "criterion": 1, "needed": "the rounding table finance keeps", "kind": "material"}])
    would_hold = queued(shadow, "Round the totals by the table", ("Totals round by the table.",))
    assert door(shadow, would_hold).would_have_held

    for ref in (started, would_hold):
        assert ready.escaped(shadow.project, ref, cause=refinement.NO_REASON,
                             reason="changed nothing", once=f"run-{ref}")

    counted = ready.counters(shadow.project)
    assert counted["ended_unsaid"] == 2
    assert counted["escaped"] == 0 and counted["caught"] == 0
    assert {r["counter"] for r in counted["rows"]} == {ready.ENDED_UNSAID}

    ready.escaped(shadow.project, started, cause=refinement.CARD_CONTENT, reason="no table",
                  once="run-again")
    assert ready.counters(shadow.project)["escaped"] == 1, "the card's content still escapes"


# ── the shapes of the reading, replayed ────────────────────────────────────────────────────────

#: Each shape the reading measured, as a generic card: what the door it replaced said, what this
#: door says, and what it should say. `ref: (old, new, expected)`.
SHAPES = {
    "#116": ("refuse", "start", "start"),    # a wait on a card delivered before it was judged
    "#117": ("start", "refuse", "refuse"),   # files the card says were supplied, nowhere
    "#118": ("refuse", "start", "start"),    # a detail the builder settles
    "#119": ("refuse", "refuse", "refuse"),  # a table another card makes, not delivered yet
    "#122": ("refuse", "start", "start"),    # the same table, delivered when it was judged
    "#123": ("start", "start", "start"),     # a CSV the feature receives: no material to supply
}


def test_the_shapes_of_the_reading_replayed_give_the_verdict_each_should(capsys):
    """THE REPLAY THE DESIGN ASKS FOR BEFORE GOING LIVE, on the shapes of the reading as generic
    cards (`fixtures/ready_before_the_lane/shadow/`), the model's answers recorded: every card is
    judged as it should be, and the reasons say what blocks and what was left to the builder."""
    shapes = FIXTURE / "shadow"
    assert _tool().main(["--cards", str(shapes / "cards.json"),
                         "--labels", str(shapes / "labels.json"),
                         "--code", str(FIXTURE / "code"), "--context", str(FIXTURE / "context"),
                         "--answers", str(shapes / "answers.json"), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    by = {c["ref"]: c for c in report["cards"]}

    assert {ref: by[ref]["verdict"] for ref in SHAPES} == {
        ref: new for ref, (_old, new, _expected) in SHAPES.items()}
    assert all(new == expected for _old, new, expected in SHAPES.values())
    assert report["totals"]["caught"] == 2 and report["totals"]["missed"] == 0
    assert report["totals"]["wrongly_refused"] == 0
    assert by["#116"]["kind"] == "contract", "born ready once the board says #120 is delivered"
    assert by["#117"]["kind"] == "contract" and by["#117"]["cause"] == "card-content"
    assert "LG-07" in by["#117"]["missing"][0]
    assert by["#118"]["notes"] and "pending credit note" in by["#118"]["notes"][0]
    assert by["#119"]["cause"] == "wait"
    assert by["#122"]["notes"] and "#121 is delivered" in by["#122"]["notes"][0]


# ── what a round of review asked ──────────────────────────────────────────────────────────────

def test_a_listing_cut_at_its_bound_is_unknown_never_a_tree_the_material_is_missing_from(
        tmp_path, monkeypatch):
    """The checkout holds more files than the bound lists, and the card's material sits past the
    cut: the tree is UNKNOWN, so the card is rehearsed and not held for files that exist."""
    from types import SimpleNamespace

    from beeverforge.contracts import Manifest
    from beeverforge.runtime import product_material
    from beeverforge.runtime.temporal.activities import _the_builders_reach

    for n in range(6):
        (tmp_path / f"f{n}.txt").write_text("x")
    (tmp_path / "zz").mkdir()
    (tmp_path / "zz" / "LG-07-totals.csv").write_text("a,b")
    ticket = Ticket(id="#1", title="t", objective="o", repo="acme/app")
    project = SimpleNamespace(name="acme", product=None)

    monkeypatch.setattr(product_material, "FILES_MAX", 4)
    cut = _the_builders_reach(project, ticket, Manifest(), tmp_path)
    assert cut.code_files() is None
    found = contract.supplied(a_card(SUPPLIED), cut)
    assert found.missing == () and found.suspected, "a cut listing called the material missing"

    monkeypatch.setattr(product_material, "FILES_MAX", 20_000)
    whole = _the_builders_reach(project, ticket, Manifest(), tmp_path)
    assert "zz/LG-07-totals.csv" in whole.code_files()


def test_the_listing_of_the_products_documents_cut_at_its_bound_is_unknown(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.runtime import product_material

    for n in range(5):
        (tmp_path / f"d{n}.md").write_text("x")
    project = SimpleNamespace(name="acme", product=SimpleNamespace(enabled=True,
                                                                   docs_repo="acme/docs"))
    monkeypatch.setattr(product_material, "_served", lambda project, cache=None: (tmp_path, ""))
    monkeypatch.setattr(product_material, "_tree_to_lend", lambda served: "")

    monkeypatch.setattr(product_material, "FILES_MAX", 5)
    assert product_material.files_for(project) is None
    monkeypatch.setattr(product_material, "FILES_MAX", 6)
    assert sorted(product_material.files_for(project)) == [f"d{n}.md" for n in range(5)]


def test_an_answer_of_details_alone_is_no_plan_and_the_card_is_not_verified():
    card = a_card("Every draft older than a year is archived.")
    said = rehearsal.parse({"plan": [], "missing": [
        {"criterion": 1, "needed": "which order the archive is listed in", "kind": "decision"}]})

    checked = rehearsal.verify(said, card, a_reach())

    assert not checked.ok and len(checked.notes) == 1
    assert [m.kind for m in checked.missing] == [rehearsal.NO_PLAN]


@pytest.mark.parametrize("kind", ["", "an opinion", "unknown"])
def test_an_entry_of_no_known_kind_holds_nothing_even_when_it_names_the_operators(kind):
    said = rehearsal.parse({"plan": [], "missing": [{
        "criterion": 1, "needed": "what the criterion relies on", "who": "operators",
        "kind": kind}]})

    assert said.missing == () and len(said.notes) == 1


def test_material_nobody_supplied_is_said_in_the_language_of_the_project():
    [item] = contract.validate(a_card(SUPPLIED), a_reach()).missing

    portuguese = contract.sentence([item], "pt-BR")
    english = contract.sentence([item], "en")

    assert "nenhum arquivo" in portuguese and "LG-07" in portuguese
    assert "no file the builder will have" not in portuguese
    assert "no file the builder will have" in english
    wording = contract.proposed_wording([item], a_card(SUPPLIED), "pt-BR")
    assert "Anexe" in wording and "Attach" not in wording
