"""The rehearsal — a grounded plan the platform VERIFIES before a card takes the lane
(ready-before-the-lane §3).

WHY. An LLM asked "is this card ready?" is inspection by opinion: uncalibrated, and it fails
silently in both directions. A card nobody built by contract — written by hand, changed since its
verdict, or whose verdict was taken against commits that moved — is REHEARSED instead: the planner,
read only, with exactly the builder's reach (the code checkout, the product's documents lent at the
commit the run would be lent, the requirement's text in its brief, the card's own body, and what
people said on the card since its last run ended, which the builder is handed as its instruction —
never the rest of its comment thread) and a small fixed budget, writes a plan. Per criterion: the
inputs it will read,
the files it will change or create, the check that will prove it — or, for a criterion it cannot
plan, a `missing` item: what is needed, where it looked, who can supply it.

GENERATE, THEN VERIFY. The platform does not trust the plan (`verify`): every FILE it cites must
be one the builder can open (`product/contract.py::resolve`, the one resolver — in the code
repository or the product's documents, whichever word the plan used), every file it changes must
exist, every file it creates must have a place a run may write, and every check must be one this
project can execute. A file the plan relies on that is nowhere is a `missing` item. A hallucinated
"ready" can not pass, because nothing the model says is taken as a fact about the trees.

WHAT IS VERIFIED IS WHAT CAN BE ABSENT. A section of the requirement and a passage of the card are
labels inside what the builder is handed whole; a plan that words one differently from the text
plans nothing that is missing, and is not held for it (measured: 55 such labels refused 17
delivered cards whose every file was there). And a `missing` item HOLDS the card only for one of
three things (`HOLDS`, decided here and not by the prompt's words): MATERIAL nobody supplied, a
DEPENDENCY on a card not delivered yet, a criterion nothing can PROVE. A detail the builder must
settle — a term, a choice, a version — is a DECISION: a `Note` handed to the builder with the plan
and recorded with the verdict, never a hold (measured: eight of ten such holds were delivered
anyway). What does not exist in the code yet is the card's work, or another card's, and what the
rehearsal notices below that bar rides with the plan as a `note` (`Step.notes`), for the builder.

A CRITERION'S KIND IS THE CARD'S, AND IS TAKEN AS GIVEN (`contracts/criteria.py`). What proves a
criterion — a READING of what the card delivers, or a CHECK something executes — is declared by its
writer or decided by the start check before the card runs, and written on the card. For a criterion
that is a reading the plan's own check is not asked to be executable, is never "a person must
verify" and never missing; the plan handed to the builder says the card's kind. The kinds are read
by the one rule the start check writes by (`readiness.kinds_of`), never decided again here.

BLAME FOLLOWS THE NAME. A path that does not hold is THE CARD'S NEED when the card itself names it
— it points at a module nobody wrote, a document nobody filed, a folder no run may write — and a
person can correct the card. A path only the plan named is THE REHEARSAL'S OWN FAILURE, as a
criterion it left unplanned or a check it worded in free words is: nobody can "supply" it, and
sending it to the product owner asks a person to rewrite a card that was never the problem. A file
the plan merely READS is then dropped and counted, and the step stands on its other inputs; a
step that does not hold is the factory's (`ITS_OWN`): the operators are told, the requester is told
it is not the card, and the card is rehearsed again when its text or the trees move.

ONE CALL. The sizer's INVEST question and the waits question (`runtime/waits.py`) ride in the same
call: one pre-flight model call per card, not three (`org_defaults/roles/sizer.md`). This module
parses the plan's half of that answer and verifies it; the call itself is `ask`.

A VERIFIED PLAN IS HANDED TO THE BUILDER as its `## Plan` WHERE THE DOOR IS A GATE (`render`,
`ready.handed`; the executor's role follows a plan when one is given): the rehearsal's cost is the
builder's investigation, done once, cheaply. In shadow it is recorded and compared with what the
run changed (`ready.compared`), and the builder never sees it.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from beeverforge.adapters.agent.base import REHEARSAL_TIMEOUT_VARIABLE, REHEARSAL_TURNS_VARIABLE
from beeverforge.adapters.sandbox.timeouts import timed_out
from beeverforge.contracts import criteria, refinement
from beeverforge.contracts.handover import in_the_file, may_be_a_test, the_cards_tests
from beeverforge.observability import limits
from beeverforge.product import contract
from beeverforge.product.config import repo_match
from beeverforge.product.contract import Missing, Reach

log = logging.getLogger("beeverforge.rehearsal")

#: The bounds of what is read from one answer. Not settings: they are only there for an answer that
#: does not end, and no card has that many criteria to plan. EVERY CRITERION KEEPS ITS FIRST STEP
#: before any gets a second (`_within`): a plan cut at its twentieth step planned nothing for the
#: criteria after it, and the door refused the card as the factory's own failure, every time.
STEPS_MAX = 200
ITEMS_MAX = 30
MISSING_MAX = 60
TEXT_MAX = 600

#: What a missing item the rehearsal could not verify, or a criterion it did not plan, is called.
UNVERIFIED = "unverified_citation"
NO_PLAN = "no_plan"
#: THE REHEARSAL'S OWN FAILURES — its plan did not hold, and the card named none of it — are the
#: factory's: this cause, these people. Never the card's content, never the product owner's.
ITS_OWN = (refinement.PLATFORM_CAPABILITY, contract.OPERATORS)

# ── what may hold a card ────────────────────────────────────────────────────────────────────────
#
# MEASURED IN SHADOW: of ten cards the rehearsal would have held, eight were delivered anyway and
# none was ever shown right. Most were "the builder would have to decide a detail" — what becomes
# of a folder the card does not name, what an undecided term means, which version of a set of
# rules — and each time the builder settled it within the card's scope and delivered. A hold costs
# a person's time and a day of the card's; a detail costs the builder a sentence. So THE DOOR
# HOLDS ON THREE THINGS ONLY, and the rule is code, not the prompt's words:
#
#   MATERIAL     input the card needs that no tree holds and a person must supply — a file, a
#                data set, a table, a value nobody wrote down; and, its own case, what this
#                deployment cannot reach (CAPABILITY, the operators');
#   DEPENDENCY   another card's delivery is this card's input, and it is not delivered yet;
#   UNPROVABLE   nothing — no test, no gate, no reading, no person — can show a criterion is met.
#
# Everything else the rehearsal says is MISSING is a DECISION: a detail the builder settles within
# the card's scope. It is a NOTE — handed to the builder with the plan, and recorded with the
# verdict on the card's record — never a hold. An entry that says no category is not shown to be
# one of the three, and is a note too. A DEPENDENCY on a card already delivered is no longer one
# (`verify`): the delivery it waited for is there.
#
# THE OLDER WORDS an answer recorded before these categories may carry are read as they meant:
# `content` ("the card or its material") as MATERIAL, `wait` as DEPENDENCY. A replay of recorded
# answers judges them as the door that recorded them did.
MATERIAL = "material"
DEPENDENCY = "dependency"
UNPROVABLE = "unprovable"
CAPABILITY = "capability"
DECISION = "decision"
#: The categories that hold a card. Nothing else does.
HOLDS = frozenset({MATERIAL, DEPENDENCY, UNPROVABLE, CAPABILITY})
_SAID_AS = {MATERIAL: MATERIAL, DEPENDENCY: DEPENDENCY, UNPROVABLE: UNPROVABLE,
            CAPABILITY: CAPABILITY, DECISION: DECISION, "detail": DECISION,
            "content": MATERIAL, "wait": DEPENDENCY}


def category_of(raw: dict) -> str:
    """The category of one `missing` entry of the answer — one of `HOLDS`, or `DECISION`. Its
    `kind` as the answer says it (the older words read as they meant); the operators as who can
    supply it make it a CAPABILITY; anything else, or nothing, is a DECISION: an entry is held
    only for what it shows it is."""
    kind = _text(raw.get("kind"), 20).lower()
    said = _SAID_AS.get(kind, DECISION)
    if said != DECISION and _text(raw.get("who"), 40).lower() == contract.OPERATORS:
        # WHAT ONLY THE PEOPLE WHO RUN THE FACTORY CAN SUPPLY is what it cannot reach — when the
        # answer says what KIND of thing it is, and does not call it a decision or a detail: an
        # entry of no known kind holds nothing, whoever it names
        return CAPABILITY
    return said


@dataclass(frozen=True)
class Note:
    """A detail the builder settles within the card's scope, as the rehearsal said it — for
    criterion `criterion` (0: the card as a whole). Handed to the builder with the plan and kept
    with the verdict; never a reason to hold the card."""

    criterion: int
    text: str

    def as_dict(self) -> dict:
        return {"criterion": self.criterion, "text": self.text}


@dataclass(frozen=True)
class Step:
    """The plan for one criterion (1-based): what it reads, changes and creates, and its check."""

    criterion: int
    reads: tuple[str, ...] = ()
    changes: tuple[str, ...] = ()
    creates: tuple[str, ...] = ()
    check: str = ""
    #: what the step takes as given or leaves to another card — said to the builder with the plan,
    #: and never a reason to hold the card
    notes: str = ""

    def as_dict(self) -> dict:
        return {"criterion": self.criterion, "reads": list(self.reads),
                "changes": list(self.changes), "creates": list(self.creates), "check": self.check,
                "notes": self.notes}


@dataclass(frozen=True)
class Plan:
    """What the rehearsal answered: its steps, the items it said are missing that may hold the
    card (`HOLDS`), and the details it left to the builder (`notes`). `said` is whether the answer
    carried a plan at all — an answer with neither half plans nothing."""

    steps: tuple[Step, ...] = ()
    missing: tuple[Missing, ...] = ()
    said: bool = False
    notes: tuple[Note, ...] = ()


@dataclass(frozen=True)
class Verified:
    """The plan as the platform verified it: the steps that hold, everything missing — what the
    rehearsal said is missing and what the platform could not verify — and the notes the builder
    is handed. Verified iff nothing is missing and something was planned: a criterion whose only
    word is a detail the builder settles is planned by that note."""

    steps: tuple[Step, ...] = ()
    missing: tuple[Missing, ...] = ()
    checked: dict = field(default_factory=dict)
    notes: tuple[Note, ...] = ()

    @property
    def ok(self) -> bool:
        """A plan with AT LEAST ONE STEP and nothing missing. Notes (details the builder settles)
        ride with the plan and hold nothing, but they are not a plan: an answer made only of notes
        planned no criterion, and is not verified (`NO_PLAN`)."""
        return bool(self.steps) and not self.missing

    @property
    def routed(self) -> tuple[Missing, ...]:
        """WHAT A CARD THAT IS NOT VERIFIED IS ROUTED BY AND TOLD: what THE CARD needs, when it
        needs anything — a person then reads only what a person can supply; else the rehearsal's
        own failures (`ITS_OWN`), which are the factory's."""
        needs = tuple(m for m in self.missing if not its_own(m))
        return needs or self.missing


def its_own(item: Missing) -> bool:
    """Whether `item` is the rehearsal's own failure — a part of its plan that did not hold and
    the card never named, a criterion it left unplanned — and not something the card lacks."""
    return (item.kind in (UNVERIFIED, NO_PLAN, contract.CHECK_NOT_EXECUTABLE,
                          *contract.UNSEEN_TESTS)
            and (item.cause, item.who) == ITS_OWN)


def _text(value: object, limit: int = TEXT_MAX) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _items(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return ()
    return tuple(t for t in (_text(x, 300) for x in value) if t)[:ITEMS_MAX]


def _number(value: object) -> int:
    try:
        number = float(str(value).strip().lstrip("#"))
    except (TypeError, ValueError):
        return 0
    return int(number) if number.is_integer() and number > 0 else 0


#: The needs that another repository of the product may hold: what the answer calls `capability`,
#: `material`, or work no card is named for. A wait for a card, and a criterion nothing can prove,
#: are what they are wherever the code is.
_MAY_BE_ELSEWHERE = (contract.NEED_OUT_OF_REACH, contract.NEED_UNRESOLVED)


def _missing_said(raw: dict) -> Missing | Note | None:
    """One `missing` entry of the answer: a `Missing` when its category holds the card
    (`category_of`, one of `HOLDS`), with the cause it is routed by and who can supply it; a `Note`
    when it is a DECISION the builder settles. A dependency that names no card is the card's
    content — work it relies on that no card of the board is named for, which nobody can decide a
    wait about; it still holds, since no builder can build on what nobody delivers."""
    needed = _text(raw.get("needed"))
    if not needed:
        return None
    category = category_of(raw)
    criterion = _number(raw.get("criterion"))
    if category not in HOLDS:
        return Note(criterion=criterion, text=needed)
    who = _text(raw.get("who"), 40).lower()
    who = who if who in contract.WHO else contract.PRODUCT_OWNER
    card = _text(raw.get("card"), 40)
    cause, kind = refinement.CARD_CONTENT, contract.NEED_UNRESOLVED
    if category == CAPABILITY:
        cause, kind, who = refinement.PLATFORM_CAPABILITY, contract.NEED_OUT_OF_REACH, \
            contract.OPERATORS
    elif category == DEPENDENCY and card:
        from beeverforge.product.readiness import ref_key

        cause, kind, card, who = (refinement.WAIT, contract.WAIT_UNDECIDED, ref_key(card),
                                  contract.TECH_LEAD)
    elif category == UNPROVABLE:
        kind = contract.NEED_UNPROVABLE
    return Missing(needed=needed, looked=_items(raw.get("looked"))[:8], who=who, cause=cause,
                   kind=kind, criterion=criterion, proposed=_text(raw.get("proposed")),
                   card=card if cause == refinement.WAIT else "",
                   # whatever the answer called it: the page asks for the repository of any need
                   repository=(_text(raw.get("repository"), 200)
                               if kind in _MAY_BE_ELSEWHERE else ""))


def in_another_repository(missing: Iterable[Missing], *, here: str,
                          declared: Callable[[str], str]) -> tuple[Missing, ...]:
    """WHAT IS IN A REPOSITORY OF THE PRODUCT IS NOT OUT OF THE FACTORY'S REACH (#1609). In ANOTHER
    one than the card was rehearsed in: the card does not say where it belongs, so it is the card's
    content, its writer's, with the repository to give it. In THE VERY ONE it was rehearsed in:
    nothing is out of reach at all, and what stood in the way is what the card says, its writer's
    too, with what was found. `here` is the repository the card was rehearsed in; `declared` gives
    the product's own spelling of the repository a name means, `""` when a card given it would not
    run there. Read from the `repository` the answer gave, never from its sentences: an entry with
    none, or with one the product does not declare, is as it was."""
    out = []
    for item in missing:
        there = (declared(item.repository)
                 if item.kind in _MAY_BE_ELSEWHERE and item.repository else "")
        here_too = bool(there and repo_match(there, here))
        # what a person must supply is not found by reading again the repository it was missed in
        if there and (item.kind == contract.NEED_OUT_OF_REACH or not here_too):
            found = replace(item, repository=there, cause=refinement.CARD_CONTENT,
                            who=contract.TECH_LEAD,
                            kind=(contract.NEED_WHERE_IT_WAS_READ if here_too
                                  else contract.NEED_IN_ANOTHER_REPOSITORY),
                            what=(("repository", there), ("found", item.needed)),
                            proposed=(f"The card has `{there}` and was read in it. Correct on the "
                                      f"card what the check found in the way." if here_too
                                      else f"Give the card the repository `{there}`."))
            item = replace(found, needed=contract.in_words(found))
        out.append(item)
    return tuple(out)


def _within(entries: list, most: int, limit: str, project: str, what: str) -> tuple[tuple, str]:
    """`(the entries kept, the words for the rest)`: all of them, or `most` — the first of each
    criterion before a second of any, in the order the answer gave them."""
    if len(entries) <= most:
        return tuple(entries), ""
    named: set[int] = set()
    order: list[tuple[bool, int]] = []
    for at, entry in enumerate(entries):
        order.append((entry.criterion in named, at))
        named.add(entry.criterion)
    kept = sorted(at for _again, at in sorted(order)[:most])
    return (tuple(entries[at] for at in kept),
            limits.reached(limit, project, shown=most, of=len(entries), what=what))


def parse(answer: object, *, project: str = "") -> Plan:
    """The plan half of the pre-flight answer (`plan` and `missing`, beside the sizing and the
    waits). TOLERANT, NEVER RAISING: an entry that is not one is left out, and an answer with
    neither key plans nothing (`said=False`), which verifies to every criterion missing its plan.
    What a bound left out (`_within`) is a note of the plan, so the builder reads that there was
    more."""
    if not isinstance(answer, dict):
        return Plan()
    raw_steps = answer.get("plan")
    raw_missing = answer.get("missing")
    said = isinstance(raw_steps, list) or isinstance(raw_missing, list)
    steps: list[Step] = []
    for entry in raw_steps if isinstance(raw_steps, list) else []:
        if not isinstance(entry, dict):
            continue
        n = _number(entry.get("criterion"))
        if not n:
            continue
        steps.append(Step(criterion=n, reads=_items(entry.get("reads")),
                          changes=tuple(contract.relative(p)
                                        for p in _items(entry.get("changes"))),
                          creates=tuple(contract.relative(p)
                                        for p in _items(entry.get("creates"))),
                          check=_text(entry.get("check"), 300),
                          notes=_text(entry.get("notes"), 400)))
    entries = [_missing_said(e) for e in (raw_missing if isinstance(raw_missing, list) else [])
               if isinstance(e, dict)]
    missing = [e for e in entries if isinstance(e, Missing)]
    notes = [e for e in entries if isinstance(e, Note)]
    (steps_, more), (missing_, more_missing), (notes_, more_notes) = (
        _within(steps, STEPS_MAX, "rehearsal.steps", project, "steps of this plan"),
        _within(missing, MISSING_MAX, "rehearsal.missing", project, "things said to be missing"),
        _within(notes, MISSING_MAX, "rehearsal.notes", project, "details left to the builder"))
    named = [entry.get(key) for entry in (raw_steps if isinstance(raw_steps, list) else [])
             if isinstance(entry, dict) for key in ("reads", "changes", "creates")]
    over = [files for files in named if isinstance(files, list) and len(files) > ITEMS_MAX]
    more_files = limits.reached("rehearsal.files", project, shown=len(over) * ITEMS_MAX,
                                of=sum(map(len, over)),
                                what="files named by steps of this plan") if over else ""
    return Plan(steps=steps_, missing=missing_, said=said, notes=(
        *notes_, *(Note(criterion=0, text=said_)
                   for said_ in (more, more_missing, more_notes, more_files) if said_)))


# ── the platform verifies ───────────────────────────────────────────────────────────────────────

def _short(commit: str) -> str:
    return (commit or "")[:12] or "its head"


def _the_card_names(cited: str, card, reach: Reach) -> bool:
    """Whether the card itself — its body, or the requirement it executes — names the file a plan
    cites: by its path, or by its file name. What the card names and no tree holds is material
    somebody can file; what only the plan named is the plan's."""
    path = contract.read_reference(cited).target.strip().strip("/")
    if not path:
        return False
    name = path.rsplit("/", 1)[-1]
    said = " ".join([str(getattr(card, "raw", "") or ""), str(getattr(card, "title", "") or ""),
                     str(reach.requirement or "")]).lower()
    return path.lower() in said or ("." in name and name.lower() in said)


def _kinds_of(card, reach: Reach) -> list[str]:
    """Each criterion's kind, in order, BY THE RULE THE START CHECK WRITES BY (`readiness.kinds_of`
    and, for what it fixes as a `reading`, `readiness.proofs_of`, over `contracts/criteria.py`):
    what the card declares, else what its own words ask for, else what that rule decides. So a
    replay, which writes nothing, and a door that could
    not write the kinds read the same answer as a card they were written on. `[]` for a card the
    rule cannot read: every criterion is then held to its plan's check, as before."""
    try:
        kinds = contract.readiness.kinds_of(card, reach.docs_folders)
        return [criteria.READING if d.proof is not None and d.proof.kind == criteria.READING
                else kind for kind, d in zip(
                    kinds, contract.readiness.proofs_of(card, reach.docs_folders), strict=True)]
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.info("the kinds of %s could not be read (%s): its plan's checks are verified as "
                 "written", getattr(card, "id", "?"), str(exc)[:120])
        return []


def _the_tests_proofs(card, reach: Reach) -> set[int]:
    """The criteria (from 1) a test proves, by the rule the start check writes by
    (`readiness.proofs_of`) — none for a card the rule cannot read."""
    try:
        return {n for n, d in enumerate(contract.readiness.proofs_of(card, reach.docs_folders), 1)
                if d.proof is not None and d.proof.kind == criteria.TEST}
    except Exception as exc:  # noqa: BLE001 — see `_kinds_of`
        log.info("the proofs of %s could not be read (%s): no test of its plan is judged",
                 getattr(card, "id", "?"), str(exc)[:120])
        return set()


def unseen_by_the_end(card, steps: Iterable[Step], reach: Reach,
                      listed: Callable[[str], bool | None] = lambda test: None) -> list[Missing]:
    """THE TESTS NAMED FOR A CRITERION THAT THE END COULD NEVER COUNT, asked before the run with
    the end's own rule (`contract.unseen_test`): the one the card names, and the one a step of the
    plan names as its check. `listed` is what the project's list of its tests at the base says of
    a test already there (None: it says nothing). A test only the plan names is the factory's."""
    proven = _the_tests_proofs(card, reach)
    named = the_cards_tests(card)
    wanted = [(n, test) for n, test in named.items() if test]
    for step in steps:
        path = contract.checked_file(step.check)
        if step.criterion in proven and may_be_a_test(path) \
                and criteria.proof_is_reading(step.check) is not True:
            wanted.append((step.criterion, path))
    out: list[Missing] = []
    for n, test in dict.fromkeys(wanted):
        theirs = named.get(n) == test or _the_card_names(test, card, reach)
        item = contract.unseen_test(test, reach.gates, criterion=n, listed=listed(test),
                                    theirs=theirs)
        if item is not None:
            out.append(item)
    return out


def the_run_may_answer(test: str, steps: Iterable[Step], card, reach: Reach, *,
                       declaration: str, lists_by: str) -> bool:
    """Whether the run itself may change what the list of tests says of `test`, so that the list at
    the base answers nothing yet: the plan creates or changes its file, or the plan or the card
    change what the list is made from — the project's `declaration`, or a file the command that
    lists (`lists_by`) names. Read from the plan's own fields and from paths, never from prose."""
    def path(of: str) -> str:
        return in_the_file(of)[0].strip().removeprefix("./")

    touched = {path(p) for step in steps for p in (*step.changes, *step.creates)}
    made_from = {path(declaration)} | {path(w) for w in re.findall(r"[\w./-]+", lists_by or "")
                                       if re.search(r"\w\.\w+$", w)}
    made_from.discard("")
    return (path(test) in touched or bool(made_from & touched)
            or any(_the_card_names(f, card, reach) for f in made_from))


def verify(plan: Plan, card, reach: Reach) -> Verified:
    """THE PLATFORM VERIFIES THE PLAN, IT DOES NOT TRUST IT. Deterministic, against the trees the
    builder will have (`reach`): every file cited is one the builder can open, every file changed
    exists, every file created has a place a run may write, every check is executable
    (`contract.executable`), and every criterion has a step or a missing item. What does not hold
    is a `missing` item, said with where it was looked for. A reach that was not read verifies
    nothing: a file that cannot be checked is missing, never assumed.

    A LABEL IS NOT A FILE (`contract.LOCATORS`): `requirement:<section>` and `body:<passage>`
    point inside what the builder is handed whole, and are counted, never held against the card.
    A PATH THAT DOES NOT HOLD IS THE CARD'S NEED ONLY WHEN THE CARD NAMES IT (`_the_card_names`):
    the card points at a file nobody filed, and a person can supply it or correct the card. What
    the plan READS that the card never mentions and the builder cannot open — a file it
    misspelled, an address — is the plan's own slip: dropped from the plan handed to the builder
    and counted (`unlocated`), and the card is not held for it. A step that does not hold for what
    only the plan named — it changes a
    file that is not there, creates one where no run may write, its check names nothing the
    project runs — and a criterion left unplanned are THE REHEARSAL'S OWN FAILURE (`ITS_OWN`): the
    card is not verified, and it is the factory's to say so, never the product owner's.
    A TEST FILE THE CARD LEAVES NO ROOM FOR IS NOT IN THE PLAN
    (`criteria.leaves_no_room_for_a_test`): the plan is handed on to be followed, and a card that
    limits which files change would be broken by the one it creates. The criterion is then proven
    by the project's tests as they are.
    A PERSON'S VERIFICATION the plan asks for (`manual-verify`) with no acceptance on the card is
    that question, to the person who asked for the work — in its own words, not "nothing can run
    it"."""
    criteria_ = list(getattr(card, "acceptance_criteria", None) or [])
    created = {p for s in plan.steps for p in s.creates}
    changed = {p for s in plan.steps for p in s.changes}
    kept: list[Step] = []
    slips: set[str] = set()
    code_where = f"the code repository at {_short(reach.code_commit)}"
    checked = {"reads": 0, "labels": 0, "unlocated": 0, "changes": 0, "creates": 0, "checks": 0,
               "readings": 0, "delivered": 0}
    missing: list[Missing] = []
    notes: list[Note] = list(plan.notes)
    for item in plan.missing:
        if item.cause == refinement.WAIT and item.card and contract.delivered(reach, item.card):
            # A DEPENDENCY ON A CARD ALREADY DELIVERED IS NONE: the rehearsal reads the card and
            # the code, never the board, and a delivery made since the card was written is
            # exactly what it cannot see. The board answers (`Reach.delivered`); what it said
            # rides with the plan as a note, and holds nothing
            checked["delivered"] += 1
            notes.append(Note(criterion=item.criterion,
                              text=f"{item.needed} ({item.card} is delivered: build on it)"))
            continue
        missing.append(item)
    kinds = _kinds_of(card, reach)
    no_room = criteria.leaves_no_room_for_a_test(card) if criteria_ else False

    def unverified(n: int, needed: str, looked: Iterable[str], *, named: str = "",
                   proposed: str = "", kind: str = UNVERIFIED) -> None:
        """What does not hold in the plan for criterion `n`. `named`: the path it is about — the
        CARD's need when the card names it, with the correction proposed to its writer; else, and
        for what names no path, the rehearsal's own failure (`ITS_OWN`)."""
        theirs = bool(named) and _the_card_names(named, card, reach)
        cause, who = (refinement.CARD_CONTENT, contract.TECH_LEAD) if theirs else ITS_OWN
        missing.append(Missing(needed=needed, looked=tuple(looked), who=who, cause=cause,
                               kind=kind, criterion=n, proposed=proposed if theirs else ""))

    for step in plan.steps:
        n = step.criterion
        before = len(missing)
        if n > len(criteria_):
            unverified(n, f"a criterion {n}, which the plan names and the card does not have",
                       ["the card's acceptance criteria"], kind=NO_PLAN)
            continue
        for cited in step.reads:
            if contract.read_reference(cited).scheme in contract.LOCATORS:
                checked["labels"] += 1
                continue
            checked["reads"] += 1
            resolved = contract.resolve(cited, card, reach, criterion=n, creates=created)
            if resolved.ok:
                continue
            if not _the_card_names(cited, card, reach):
                # ONLY THE PLAN NAMED IT — a file it misspelled, an address, words that are no
                # reference: the step stands on its other inputs, and this one is dropped
                checked["unlocated"] += 1
                slips.add(cited)
            elif resolved.missing is not None:
                missing.append(resolved.missing)
            else:
                unverified(n, f"`{cited}`, which the plan reads and the platform could not "
                              f"verify", resolved.looked or ("the builder's reach",), named=cited)
        for path in step.changes:
            checked["changes"] += 1
            if path in created and not contract.no_place(path):
                continue        # a file one step creates is there for the steps after it
            if reach.code is None:
                unverified(n, f"`{path}`, which the plan changes and the platform could not "
                              f"verify", [code_where], named=path)
            elif contract.no_place(path) or not reach.code(path):
                unverified(n, f"`{path}`, which the plan changes and "
                              f"{contract.no_place(path) or 'the code repository does not hold'}",
                           [code_where], named=path,
                           proposed=f"Name the file the card changes, or say that it creates "
                                    f"`{path}`.")
        for path in step.creates:
            checked["creates"] += 1
            # A PLACE A RUN MAY WRITE, and nothing else: the folder of a new file is the card's
            # work, as the file is
            if contract.no_place(path):
                unverified(n, f"`{path}`, which the plan creates and {contract.no_place(path)}",
                           [code_where], named=path,
                           proposed=f"Name a place a run may write instead of `{path}`.")
        says = step.check
        if n <= len(kinds) and kinds[n - 1] == criteria.READING:
            # THE CARD SAYS THIS CRITERION IS PROVEN BY READING what it delivers — declared, or
            # decided by the start check: taken as given. The plan's own check for it is not
            # asked to run, and the plan handed on says the card's kind unless it already names
            # what is read (`read: <path>`)
            checked["readings"] += 1
            ok = True
            if not (criteria.proof_is_reading(says) is True and not contract.is_manual(says)):
                says = (str(getattr(criteria_[n - 1], "verified_by", "") or "").strip()
                        or criteria.READING)
        else:
            checked["checks"] += 1
            ok = contract.executable(step.check, card, reach, creates=created, changes=changed)
        if ok is not True and contract.is_manual(step.check):
            text = _text(str(getattr(criteria_[n - 1], "text", "")), 160)
            missing.append(Missing(
                needed=(f"“{text}” can only be verified by a person — the rehearsal found nothing "
                        f"the project runs or reads that proves it — and no person has accepted "
                        f"that yet: the card does not start before one does. A person accepts it "
                        f"by writing `manual_verify_accepted_by: <name>` in the card's front "
                        f"matter, or the criterion is reworded so a test or a reading proves it."),
                looked=(text,), who=contract.REQUESTER, cause=refinement.CARD_CONTENT,
                kind=contract.readiness.MANUAL_UNACCEPTED, criterion=n))
        elif ok is not True:
            # THE PLAN'S CHECK DOES NOT HOLD: the card's, when it is a file the card names (a
            # test where no run may write, a document that is not there); else the rehearsal's
            unverified(n, (f"a check that can prove it — “{step.check}” names nothing this "
                           f"project can run" if step.check else "a check that can prove it — "
                                                                 "the plan names none"),
                       contract._looked_for_checks(reach), named=contract.checked_file(step.check),
                       proposed="Name a gate the project declares, the test the card adds, or "
                                "the document read against it.",
                       kind=contract.CHECK_NOT_EXECUTABLE)
        if no_room and any(criteria.is_a_test_path(p) for p in step.creates):
            if criteria.is_a_test_path(contract.checked_file(says)):
                says = criteria.TEST
            step = replace(step, creates=tuple(p for p in step.creates
                                               if not criteria.is_a_test_path(p)))
        if len(missing) == before:
            kept.append(replace(step, check=says,
                                reads=tuple(r for r in step.reads if r not in slips)))
    missing += unseen_by_the_end(card, kept, reach)
    # A CRITERION IS PLANNED by a step, by what it lacks, or by a detail the builder settles: the
    # rehearsal said something of it, and only silence is its own failure
    planned = ({s.criterion for s in plan.steps} | {m.criterion for m in plan.missing}
               | {n.criterion for n in plan.notes})
    for n in range(1, len(criteria_) + 1):
        if n not in planned:
            unverified(n, "a plan for it: the rehearsal planned nothing for this criterion and "
                          "said nothing was missing", ("the rehearsal's answer",), kind=NO_PLAN)
    if criteria_ and not kept and not missing:
        # DETAILS ARE NOT A PLAN: an answer of notes alone planned no criterion
        unverified(0, "a plan: the rehearsal gave only details left to the builder, and not one "
                      "step for any criterion", ("the rehearsal's answer",), kind=NO_PLAN)
    if not criteria_:
        missing.append(Missing(needed="acceptance criteria that say when the card is done",
                               looked=("the card",), who=contract.PRODUCT_OWNER,
                               cause=refinement.CARD_CONTENT, kind=NO_PLAN))
    return Verified(steps=tuple(kept), missing=tuple(contract._unique(missing)), checked=checked,
                    notes=tuple(dict.fromkeys(notes)))


# ── the builder's `## Plan` ─────────────────────────────────────────────────────────────────────

def render(steps: Iterable[Step], card, notes: Iterable[Note] = ()) -> str:
    """The verified plan as the builder's `## Plan`: per criterion, what to read, change and
    create, and the check that proves it — each verified by the platform before the card took the
    lane — and THE DETAILS LEFT TO THE BUILDER (`notes`): beside the step of their criterion, and
    the rest after the steps, so a detail the door did not hold the card for reaches the one who
    settles it. `""` for nothing planned."""
    steps = sorted(steps, key=lambda s: s.criterion)
    notes = [n for n in notes if isinstance(n, Note) and n.text]
    if not steps and not notes:
        return ""
    criteria_ = list(getattr(card, "acceptance_criteria", None) or [])
    beside: dict[int, list[str]] = {}
    for note in notes:
        beside.setdefault(note.criterion, []).append(note.text)
    stepped = {s.criterion for s in steps}
    lines = ["Rehearsed before this card took the lane, and verified by the platform: every file "
             "below is one you can open, every file you change exists, every file you create has "
             "a place, and every check can run. Follow it; adapt only where it is clearly wrong "
             "for the criterion.", ""]
    for step in steps:
        text = (_text(getattr(criteria_[step.criterion - 1], "text", ""), 300)
                if 0 < step.criterion <= len(criteria_) else "")
        lines.append(f"{step.criterion}. {text}".rstrip())
        if step.reads:
            lines.append("   - read: " + ", ".join(f"`{r}`" for r in step.reads))
        if step.changes:
            lines.append("   - change: " + ", ".join(f"`{p}`" for p in step.changes))
        if step.creates:
            lines.append("   - create: " + ", ".join(f"`{p}`" for p in step.creates))
        if step.check:
            lines.append(f"   - proven by: {step.check}")
        if step.notes:
            lines.append(f"   - note: {step.notes}")
        for text in beside.get(step.criterion, ()):
            lines.append(f"   - yours to settle: {text}")
    rest = [(n, text) for n, texts in sorted(beside.items()) if n not in stepped for text in texts]
    if rest:
        lines += ["", "Left to you to settle within the card's scope (the card was not held for "
                      "them; say in the change what you chose):"]
        lines += [f"- criterion {n}: {text}" if n else f"- {text}" for n, text in rest]
    return "\n".join(lines)


# ── the one pre-flight call ─────────────────────────────────────────────────────────────────────

#: The sentence that tells the rehearsal what it is judging, beside the card (the sizer's INVEST
#: sentence, now with the plan beside it).
_PLAN_EACH = ("Then plan each numbered acceptance criterion from what you can open — the code "
              "checkout and the product's documents named below — with the builder's bar: what is "
              "not there yet is work; only material nobody supplied, a delivery not made yet, or a "
              "criterion nothing can prove is missing — a detail the builder can settle is a "
              "decision, never missing.")
JUDGE = ("Judge size by INVEST (one cohesive, independent, testable outcome), never by counting "
         "files. " + _PLAN_EACH)
#: …and for a project that declares a size rule (#1146): the rule is rendered ahead of everything
#: in the brief (`ctx.size_rule`), and the built-in "never by counting files" is not said beside
#: it — it would be the later text, and the later text wins.
JUDGE_BY_THE_RULE = "Judge size by the project's size rule above. " + _PLAN_EACH


def _delivery_for_the_brief(ticket, material):
    """What the rehearsal is told of the card's delivery into the product's context repository —
    the section the builder's brief carries (`DocumentsDelivery`) — or None for a card that
    delivers code, a project that names no context repository, or documents that could not be
    lent."""
    from beeverforge.adapters.agent.base import DocumentsDelivery
    from beeverforge.product.delivery import OUTBOX, delivery_of

    if material is None or getattr(material, "unread", ""):
        return None
    decided = delivery_of(ticket, context=True,
                          records_dir=str(getattr(material, "records_dir", "") or ""))
    if not decided.files_documents:
        return None
    return DocumentsDelivery(kind=decided.kind, why=decided.why,
                             repo=str(getattr(material, "docs_repo", "") or ""),
                             records_dir=decided.records_dir, outbox=OUTBOX,
                             named=list(decided.named))


#: How many seconds one rehearsal may take before it is stopped. `BEEVERFORGE_REHEARSAL_TIMEOUT`
#: sets it, for a product whose cards are read long — never past `SECONDS_AT_MOST`, which is what
#: the door waits for one card (`poller._READY_PER_CARD`) with room to say what happened. It had no
#: clock of its own: the door stopped waiting, and nobody was told why the card did not start.
SECONDS = 18 * 60
SECONDS_AT_MOST = 40 * 60


def seconds() -> int:
    return min(limits.setting(REHEARSAL_TIMEOUT_VARIABLE, SECONDS), SECONDS_AT_MOST)


class _OnTheClock:
    """The box of a rehearsal, every run of which ends at the rehearsal's own clock, whichever
    harness runs in it: each passes the builder's hours."""

    def __init__(self, box, seconds: int) -> None:
        self._box, self._seconds, self.ended = box, seconds, False

    def __getattr__(self, name: str):
        return getattr(self._box, name)

    def run(self, **kw):
        kw["timeout"] = min(kw.get("timeout") or self._seconds, self._seconds)
        rc, out = self._box.run(**kw)
        self.ended = self.ended or timed_out(rc, out)
        return rc, out


def at_its_limit(why: str) -> bool:
    """Whether a check that did not finish names the limit it reached: the same card reaches it
    again."""
    return REHEARSAL_TURNS_VARIABLE in why or REHEARSAL_TIMEOUT_VARIABLE in why


def _each_document_once(ctx, size_rule: str | None) -> list:
    """`ctx.documents`, no file of them twice (#1008). The manifest may name one file under two keys
    (a guideline of the project and of a component, a guideline a constraints glob also finds): the
    later copy stays, the one with the last word. And the size rule's document may stay listed
    among the guidelines (docs/configuration.md): its words are already first in the prompt, so it
    is not said again — unless the rule was cut, when the guideline is the only whole copy. A
    constraint that is the same file is never dropped as the rule: it stays under Constraints as
    before, unless a kept guideline copy of the same path already replaced it."""
    import posixpath

    from beeverforge.adapters.agent.base import is_project_guideline

    rule = posixpath.normpath(size_rule) if size_rule else None
    kept, seen = [], set()
    for d in reversed(ctx.documents):
        at = posixpath.normpath(d.open_at) if d.open_at and not d.cited else None
        if at and (at in seen or (at == rule and not d.truncated
                                  and is_project_guideline(d.source)
                                  and d.text.strip() in ctx.size_rule)):
            continue
        seen.add(at)
        kept.append(d)
    return kept[::-1]


def ask(project, ticket, *, checkout: Path | None, manifest, material=None, waits_to_judge=(),
        waits_unread=None, waits_not_looked_up=(), explore: bool = True, said_since=(),
        published=(), other_repositories=()):
    """THE ONE PRE-FLIGHT MODEL CALL: the sizing, the waits question and the plan, read only, with
    exactly the builder's reach — the code `checkout` (the tree a run checks out), the product's
    documents `material` lent read only at the commit the run would be lent (None: the project
    names none), the requirement's text in the brief, the card's own body, and `said_since`: what
    people said on the card since its last run ended without delivering, which the builder's brief
    carries as its instruction (`endings.instruction_for`, read by the door through the function
    the run reads it through). A rehearsal that is not handed it calls missing what the builder
    will read — on exactly the card a person has just answered. `published` is what the cards it
    waited for published in other repositories (`runtime/published.py`), for the same reason.
    Returns the harness's result; RAISES on a harness that cannot be asked, which the caller says
    and retries — never a silent start. `explore=False` (`preflight.code_check: false`, or a
    `checkout` that is not there: None) tells the model to judge from the card alone; the platform
    still verifies every citation against the checkout. A PROJECT THAT DECLARES A SIZE RULE (#1146)
    has it first in the brief, and is told to judge size by it."""
    import tempfile

    from beeverforge.adapters.agent import build_techlead
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.registry import judging_worktree
    from beeverforge.orchestrator import operator_guidelines
    from beeverforge.orchestrator.context import build_context
    from beeverforge.policy.profiles import resolve_profile
    from beeverforge.runtime import product_material

    sandbox = _OnTheClock(judging_worktree(
        project, root=Path(tempfile.gettempdir()) / "beeverforge-preflight"), seconds())
    # THE BUILDER'S REACH, NO MORE: the documents a run of this card would be lent, opened from
    # this worker's own path (the rehearsal's box is a worktree on the host) — said before the
    # context is built, which reads the product's design records from there
    if material is not None and material.host_dir is not None and not material.unread:
        material.in_box = str(material.host_dir)
    ctx = build_context(manifest, checkout, ticket,
                        profile=resolve_profile(manifest.profile, project_dir=checkout),
                        operator_root=operator_guidelines.guidelines_root(
                            sandbox, operator_guidelines.gather()),
                        # THE DESIGN RECORDS FROM WHERE THEY LIVE, as the run is handed them: the
                        # cited whole, the others named. A card was judged without the decisions
                        # its builder must follow
                        records=product_material.lent_records(material, ticket))
    ctx.documents = _each_document_once(ctx, manifest.docs.size_rule)
    # THE EFFORT BUDGET THE SIZE BUCKETS ARE SHARES OF (#509): the sizer states a size bucket and
    # an expected range of turns, and both are read against the project's `effort_budget_turns`
    ctx.effort_budget_turns = getattr(manifest, "effort_budget_turns", None)
    ctx.guidelines.append(
        ("Working directory: a read-only checkout of the repo. " if explore
         else "No code checkout was provided — judge from the ticket text alone. ")
        + (JUDGE_BY_THE_RULE if ctx.size_rule else JUDGE))
    ctx.waits_to_judge = list(waits_to_judge)
    ctx.waits_not_looked_up = list(waits_not_looked_up)
    if waits_unread:
        # …AND WHAT IT WAITS FOR IN WORDS THAT NAME NO CARD, with the cards they can mean
        # (`waits.Unread`)
        ctx.waits_unread = list(waits_unread.entries)
        ctx.waits_can_mean, ctx.waits_not_shown = waits_unread.shown(), waits_unread.more
    # THE CRITERIA ARE NUMBERED AS THE PLATFORM COUNTS THEM, so "criterion N" is one thing on both
    # sides: a list read as bullets was counted differently by the plan and by its verification
    ctx.number_the_criteria = True
    # WHAT LIFTED THE CARD'S HOLD IS IN THE BUILDER'S BRIEF, so it is in the rehearsal's: each
    # comment as the door read it (`{author, body, created_at}`), fenced as data by the brief
    from beeverforge.adapters.agent.base import CardComment

    ctx.said_since = [c if isinstance(c, CardComment) else CardComment.of(c)
                      for c in said_since or () if isinstance(c, (dict, CardComment))]
    ctx.published = [str(x) for x in published or ()]
    ctx.other_repositories = [str(x) for x in other_repositories or ()]
    # WHERE A CARD THAT DELIVERS DOCUMENTS INTO THE PRODUCT'S CONTEXT REPOSITORY WRITES THEM is in
    # the builder's brief (its outbox), so it is in the rehearsal's: decided by the one rule
    # (`delivery.delivery_of`) from the card and from what the run is lent. A plan that put the
    # document in the code repository would be handed to a builder told to change nothing there
    ctx.delivery = _delivery_for_the_brief(ticket, material)
    if material is not None:
        ctx.product = material.for_the_brief()
    agent = build_techlead(project)
    if not hasattr(agent, "size"):
        raise NotImplementedError("the Tech Lead's harness has no pre-flight call")
    ws = Workspace(path=Path(checkout) if explore and checkout is not None
                   else Path(tempfile.gettempdir()),
                   branch=manifest.base_branch, base_branch=manifest.base_branch)
    res = agent.size(sandbox=sandbox, workspace=ws, context=ctx)
    if sandbox.ended and not res.ok:
        res.summary = (f"it was stopped after {seconds() // 60} minutes, the longest one check of "
                       f"a card may take (`{REHEARSAL_TIMEOUT_VARIABLE}`, in seconds)")
    if not res.ok and at_its_limit(res.summary):
        name = str(getattr(project, "name", "") or "")
        if sandbox.ended:
            limits.reached("rehearsal.time", name, shown=0, said=res.summary)
        else:
            limits.reached("rehearsal.turns", name, shown=0, said=res.summary)
    return res
