"""The plan is verified, not judged: how each criterion was proven at the end (proof at source).

A CARD WAS HELD AT ITS END ON A MODEL'S OPINION. Whether a criterion "was executed" was decided by
the reviewing model reading the diff, and `unknown` held the merge for a business person: two
readings of one unchanged pull request gave 3 of 5 and 5 of 5. Each criterion now carries the proof
fixed before the card started (`contracts/criteria.py`), and the end checks THAT PLAN:

  test           the gates' result decides, and the platform checks mechanically that the test
                 the builder NAMED for it exists at this head and that a gate that passed runs
                 it; the reviewer may still find the test does not test the criterion — a finding,
                 not an `unknown`. A job begun before names were asked for is read per card: its
                 change adds or changes a test
  gate:<name>    that gate ran and passed
  reading        the review read it met, or not met, with where it read it — answered by the
                 review by its number; a reading it left out is NOT READ, never a pass
  after-merge    not asked at the merge: the watch confirms it after (`after_merge`)
  manual-verify  the requester verifies it by hand — a hold declared before the start

`unknown` ABOUT EXECUTION HOLDS NOTHING. What may still hold: a criterion found not met, a proof
that did not happen (no test named for a `test`, or one that is not there; a gate that did not
run), a reading the review did not answer, a declared `manual-verify`, a criterion nothing decided a
proof for (an ESCAPE of the start check) — and, outside this module, a project whose policy is
human, a rejected review and the risk rules.

PURE: proofs, the review, the gates and what was found of the tests in; a `Verified` out.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from beeverforge.contracts.criteria import (
    AFTER_MERGE,
    GATE,
    MANUAL_VERIFY,
    READING,
    TEST,
    Proof,
    gates_named,
    gates_that_prove,
    parse,
)
from beeverforge.contracts.criteria import test_gates as criteria_test_gates
from beeverforge.contracts.handover import in_the_file

#: WHY A PROOF DID NOT HAPPEN.
NO_TEST = "no-test"              # a `test` proof, and the change adds or changes no test
TESTS_UNREAD = "tests-unread"    # whether the change adds a test could not be read
GATES_FAILED = "gates-failed"    # a gate failed, or none ran
GATE_NOT_RUN = "gate-not-run"    # the named gate did not run
GATE_FAILED = "gate-failed"      # the named gate ran and failed
NO_TEST_GATE = "no-test-gate"    # a `test` proof, and no gate that ran runs tests
NOT_NAMED = "not-named"          # nobody named the test that proves it
NAMED_MISSING = "named-missing"  # the test named for it is not at this head, or is no test
NAMED_NOT_RUN = "named-not-run"  # …it is there, and no gate that passed runs it
#: What one more pass of the builder can put right; anything else is a gate's, or the platform's.
REPAIRABLE = frozenset({NO_TEST, NOT_NAMED, NAMED_MISSING, NAMED_NOT_RUN})


@dataclass(frozen=True)
class Verified:
    """What the plan says at the end, criterion by criterion (`index` from 0, with what settled it
    or why not)."""

    proven: tuple[tuple[int, str], ...] = ()
    #: the review found it NOT MET — a finding about the change, never an escape
    not_met: tuple[tuple[int, str], ...] = ()
    #: its proof did not happen: `NO_TEST`, `GATE_NOT_RUN`, …
    not_proven: tuple[tuple[int, str], ...] = ()
    #: seen after the merge, by the watch — `what` is seen
    after_merge: tuple[tuple[int, str], ...] = ()
    #: the requester verifies it by hand
    by_hand: tuple[int, ...] = ()
    #: nothing decided its proof before the start: what the start check could have known
    undecided: tuple[int, ...] = ()
    #: a reading the review did not answer (left out, or `unknown`): NOT READ — one more review
    #: pass reads it, and it never passes
    unread: tuple[int, ...] = ()
    #: the review says another card builds what it needs, and nothing here executed it (#965):
    #: `(index, that card)`
    elsewhere: tuple[tuple[int, str], ...] = ()

    @property
    def holds(self) -> bool:
        """Whether the plan holds the merge for a person."""
        return bool(self.not_met or self.not_proven or self.by_hand or self.undecided
                    or self.unread)

    @property
    def repairable(self) -> tuple[int, ...]:
        """The criteria a builder's pass can prove: a `test` proof with no test (`REPAIRABLE`)."""
        waits = {i for i, _card in self.elsewhere}
        return tuple(i for i, why in self.not_proven if why in REPAIRABLE and i not in waits)


#: How much of a criterion's text matches the review's check to it: a result keeps the text
#: clipped (`RunResult.criteria`).
_KEY = 120


def _flat(text: object) -> str:
    return " ".join(str(text or "").split()).strip(" .;:").lower()


#: A check that names its criterion BY ITS NUMBER: `1.`, `(2)`, `#3:`, `criterion 4 —`.
_NUMBERED = re.compile(r"^\s*(?:(?:criterion|crit[ée]rio)\s+#?(\d{1,3})\b"
                       r"|[#(]?(\d{1,3})(?:[.):]|\s+[—-]))", re.IGNORECASE)


def checks_by_criterion(review, criteria: Sequence[str]) -> dict[int, object]:
    """The review's per-criterion checks, by the index of the card's criterion each is about: by
    its NUMBER (the reviewer is asked to answer each by it), else by its text; only when NO check
    could be placed and the review answered as many as the card has, by position. A criterion no
    check answers is absent — never answered by a neighbour's check."""
    checks = list(getattr(review, "acceptance", None) or []) if review is not None else []
    if not checks:
        return {}
    # A BEGINNING TWO CRITERIA SHARE PLACES NEITHER: the one that kept it was answered by the
    # other's check, in silence
    begins = [_flat(t)[:_KEY] for t in criteria]
    wanted = {b: i for i, b in enumerate(begins) if begins.count(b) == 1}
    wanted.update({_flat(t): i for i, t in enumerate(criteria)})
    found: dict[int, object] = {}
    for check in checks:
        said = str(getattr(check, "criterion", "") or "")
        numbered = _NUMBERED.match(said)
        i = int(numbered.group(1) or numbered.group(2)) - 1 if numbered else None
        if i is None or not 0 <= i < len(criteria):
            for text in (_flat(said), _flat(_NUMBERED.sub("", said, count=1))):
                i = wanted.get(text, wanted.get(text[:_KEY]))
                if i is not None:
                    break
        if i is not None and i not in found:
            found[i] = check
    if not found and len(checks) == len(criteria):
        found = dict(enumerate(checks))
    return found


def _gates(validations) -> tuple[dict[str, bool], bool]:
    """Each blocking gate that ran, and whether it passed; and whether every blocking gate passed
    and there was one (`RunResult.all_passed`'s rule)."""
    ran: dict[str, bool] = {}
    for v in validations or ():
        if getattr(v, "advisory", False):
            continue
        ran[str(v.name).lower()] = bool(v.passed) and not getattr(v, "unrunnable", False)
    return ran, bool(ran) and all(ran.values())


#: How a `test` proof reads on a card that limits its files: its gates passed, and no test was asked
#: for, because the card itself allows no file for one.
NO_ROOM = "{gates} — no test was added: the card limits the files it changes"


def no_room_for_one(files_limited: bool, named, criterion: int) -> bool:
    """Whether nothing may be asked of `criterion`'s test: its card leaves no room for one
    (`criteria.leaves_no_room_for_a_test`) and the builder named none that is already there."""
    return files_limited and not any(n.criterion == criterion + 1 for n in named or ())


def the_named_test(named, criterion: int, gates: Sequence[str]) -> tuple[str, str]:
    """`(why it is not proven, what proved it)` for criterion `criterion` (from 0) by the tests
    named for it (`contracts.run.NamedTest`) and the gates that passed (`name: command`) — one of
    the two empty. EVERY test named for it must be there and be run: a criterion is proven by what
    was named for it, not by the half of it that exists."""
    mine = [n for n in named if n.criterion == criterion + 1]
    if not mine:
        return NOT_NAMED, ""
    if any(n.found is False for n in mine):
        return NAMED_MISSING, ""
    if any(n.found is None for n in mine):
        return TESTS_UNREAD, ""
    by: list[str] = []
    for n in mine:
        runs = gates_that_prove(in_the_file(n.test)[0], n.collected, gates)
        if not runs:
            return NAMED_NOT_RUN, ""
        by += [g for g in runs if g not in by]
    return "", (f"{', '.join(n.test for n in mine)} "
                f"({', '.join(f'gate:{g}' for g in by[:3])})")


def the_gate(name: str, validations, declared: Sequence[str] | None = None
             ) -> tuple[str, list[str]]:
    """`(why it is not proven, the gates that proved it)` for the proof `gate:<name>`, by the
    blocking gates of `validations` — one of the two empty. WHICH GATES THE NAME MEANS IS READ OVER
    THE PROJECT'S OWN (`declared`, `name: command`), as the start read it: another gate that runs a
    browser proves nothing of a card that names `e2e` where the project has one and it did not
    run. None — a result from before they were carried — reads it over the ones that ran. AN
    ADVISORY GATE CALLED SO is the one the card named, and proves nothing."""
    ran, _ = _gates(validations)
    if any(getattr(v, "advisory", False) and str(v.name).lower() == name.lower()
           and str(v.name).lower() not in ran for v in validations or ()):
        return GATE_NOT_RUN, []
    called = {str(v.name).lower(): str(v.name) for v in validations or ()}
    means = gates_named(name, declared if declared is not None else [
        f"{v.name}: {v.command}" for v in validations or ()
        if not getattr(v, "advisory", False)])
    here = [called[g.lower()] for g in means if g.lower() in ran]
    if not here:
        return GATE_NOT_RUN, []
    return (GATE_FAILED, []) if not all(ran[g.lower()] for g in here) else ("", here)


def verify(proofs: Sequence[str], *, criteria: Sequence[str] = (), review=None,
           validations=(), tests_changed: bool | None = None,
           test_gates: Sequence[str] = (), named=None,
           files_limited: bool = False, gates: Sequence[str] | None = None) -> Verified:
    """THE PLAN, VERIFIED: each criterion's proof (`proofs`, as its card spells it) against what
    happened. `criteria` are the card's texts, in the same order, to find the review's check of
    each; `named` the tests named for them, as they were found (`the_named_test`); None — a job
    begun before names were asked for — and a `test` is read per card, by `tests_changed`, proven
    by `test_gates`, the gates that run tests (`contracts.criteria.test_gates`).

    `files_limited`: THE CHECK NEVER CONTRADICTS THE CARD. A card that limits which files change and
    lists no test leaves no room for one, so a `test` nobody named a test for is proven by its
    gates; a name that was given is still checked. `gates` are the project's own (`the_gate`)."""
    by_index = checks_by_criterion(review, criteria)
    ran, all_passed = _gates(validations)
    # THE GATES THAT RAN AND RUN TESTS — by name or by runner — or the test proof did not happen,
    # whatever else went green (`contracts.criteria.test_gates`)
    passed_gates = [f"{v.name}: {v.command}" for v in validations or ()
                    if not getattr(v, "advisory", False) and ran.get(str(v.name).lower())]
    tested = criteria_test_gates(passed_gates)
    out: dict[str, list] = {k: [] for k in ("proven", "not_met", "not_proven", "after_merge",
                                            "by_hand", "undecided", "unread", "elsewhere")}
    # A FINDING THE REVIEW DID NOT TIE TO A CRITERION STILL HOLDS: it found something not met, and
    # not knowing which criterion is no reason to merge (index -1)
    mapped = {id(c) for c in by_index.values()}
    for check in (getattr(review, "acceptance", None) or []) if review is not None else []:
        if id(check) not in mapped and str(getattr(check, "status", "")) == "failed":
            out["not_met"].append((-1, str(getattr(check, "evidence", "") or "")))
    for i, spelled in enumerate(proofs):
        proof = parse(spelled)
        if proof is None and str(spelled or "").strip().lower() in ran:
            proof = Proof(GATE, str(spelled).strip())   # a gate named by its bare name
        check = by_index.get(i)
        status = str(getattr(check, "status", "") or "")
        where = str(getattr(check, "evidence", "") or "")
        if (getattr(check, "needs_card", None) and status != "failed"
                and not getattr(check, "executed_by", None)):
            out["elsewhere"].append((i, check.needs_card))
        if proof is None:
            out["undecided"].append(i)
        elif proof.kind == MANUAL_VERIFY:
            out["by_hand"].append(i)
        elif proof.kind == AFTER_MERGE:
            out["after_merge"].append((i, proof.what or "run"))
        elif status == "failed":
            # A FINDING: the review read the change and found it does not do what was asked
            out["not_met"].append((i, where))
        elif proof.kind == READING:
            (out["proven"].append((i, where or "read")) if status == "passed"
             else out["unread"].append(i))
        elif proof.kind == GATE:
            why, by = the_gate(proof.what, validations, gates)
            (out["not_proven"].append((i, why)) if why else
             out["proven"].append((i, ", ".join(f"gate:{g}" for g in by))))
        elif proof.kind == TEST:
            if not all_passed:
                out["not_proven"].append((i, GATES_FAILED))
            elif not tested:
                out["not_proven"].append((i, NO_TEST_GATE))
            elif no_room_for_one(files_limited, named, i):
                out["proven"].append((i, NO_ROOM.format(
                    gates=", ".join(f"gate:{g}" for g in tested[:3]))))
            elif named is not None:
                why, how = the_named_test(named, i, passed_gates)
                (out["not_proven"].append((i, why)) if why else out["proven"].append((i, how)))
            elif tests_changed is None:
                out["not_proven"].append((i, TESTS_UNREAD))
            elif not tests_changed:
                out["not_proven"].append((i, NO_TEST))
            else:
                by = [g for g in test_gates if g.lower() in ran] or tested
                out["proven"].append((i, ", ".join(f"gate:{g}" for g in by[:3])))
    return Verified(**{k: tuple(v) for k, v in out.items()})
