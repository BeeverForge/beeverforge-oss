"""A card held by a red main line goes on by itself, once that line is green.

WHAT IT WAITED FOR IS ASKED OF THE CARD'S OWN WORK. Today's main line is taken into a checkout of
the pull request, the project is set up and its gates run there, and what they say is one of three
things: the line is red still, and the card waits on; everything passes, and the merge is decided as
it would have been had the line been green on the day; or what fails is the card's own, which its
other failures hid until now.

NOTHING IS PUSHED FROM HERE AND NO AGENT IS PAID. The change is the one its review read, so the
review stands and is held against the gates that ran now. What the forge ran before is of the line
as it was: whoever asked for this runs the checks again and never reads that result.

THE PROJECT'S ONE HOLD IS CLEARED BY THE LINE ITSELF, never by a card: the gates that were red are
run again on the line alone, because a card may be the very one that mends it.
"""

from __future__ import annotations

import logging
import shlex
from dataclasses import dataclass, field

from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import JobState, ReviewResult, RunResult, ValidationResult
from beeverforge.contracts.run import FAILS_ALONE, GOES_ON, IN_CONFLICT, MainLine
from beeverforge.orchestrator import (
    base_red,
    base_red_hold,
    check_base,
    gate_on_base,
    merge_conflict,
)
from beeverforge.orchestrator.errors import SetupFailed
from beeverforge.orchestrator.validation import applicable_validations, as_gate

log = logging.getLogger("beeverforge.after_main")


@dataclass
class OnMain:
    """The gates of a change with today's main line taken in."""

    #: "" when it could not be measured; "conflict"; else "measured"
    status: str = ""
    commit: str = ""
    touched: list[str] = field(default_factory=list)
    gates: list[ValidationResult] = field(default_factory=list)
    compared: base_red.BaseComparison | None = None
    #: whether the project's setup was run on it, so that a pass which goes on in this workspace
    #: without that line needs its own again
    set_up: bool = False
    #: whether that line has something the branch had not
    moved: bool = False

    @property
    def still_red(self) -> bool:
        """Nothing but the main line's own failures is left."""
        return bool(self.compared and self.compared.settled)


def todays(runner, ws: Workspace, base: str) -> str:
    """The commit of `base`, as the forge holds it now, that the workspace's branch stands on, or
    ""."""
    return base_red.normalised_commit(merge_conflict.latest_base(
        runner.sandbox, ws, base, runner.forge.push_remote()).under)


def take_it_in(runner, ws: Workspace, base: str) -> tuple[str, str]:
    """`(how it went, the commit)` of taking today's `base` into the workspace's branch, which is
    then measured from that commit. The branch is moved in the workspace and nowhere else."""
    status = check_base.rebase(runner.sandbox, ws, base=base,
                               remote_url=runner.forge.push_remote())
    latest = merge_conflict.latest_base(runner.sandbox, ws, base, runner.forge.push_remote())
    # THE COMMIT THE BRANCH STANDS ON NOW, not one that landed since; in conflict it stands on none
    commit = base_red.normalised_commit(latest.tip if status == "conflict" else latest.under)
    if status == "rebased" and commit:
        ws.base_commit = commit
    return status, commit


def _installs_something_else(runner, ws: Workspace, at: str) -> bool:
    """Whether the main line, at `at`, installs something else than the one the workspace was set up
    on, which git keeps as where the branch stood before that line came in."""
    setup = list(getattr(runner.manifest, "setup", None) or ())
    if not setup:
        return False
    was = gate_on_base.ask(runner.sandbox, ws, f"git merge-base ORIG_HEAD {shlex.quote(at)}")
    return was is None or gate_on_base.installs(runner.sandbox, ws, was.strip(), setup, to=at)


def gates_failed_on(runner, ticket, ws: Workspace, base: str, validations: list[ValidationResult],
                    *, at: str) -> tuple[list[ValidationResult], base_red.BaseComparison | None]:
    """The gates of a workspace that failed once today's main line came in, held against that line
    alone. FIRST WITH WHAT THE LINE INSTALLS, when it asks for something else than what is there: a
    library that is missing here fails the same tests on the line too, and it would be said to be
    red."""
    from beeverforge.orchestrator.machine import _all_passed

    if at and _installs_something_else(runner, ws, at):
        try:
            runner._run_setup(ticket, ws)
        except SetupFailed as exc:
            log.warning("BEEVERFORGE_MAIN_NOT_SET_UP today's main line could not be prepared for "
                        "%s (%s)", ticket.id, str(exc)[:160])
            runner._why_not_compared = gate_on_base.SETUP
            return validations, None
        _, validations = runner._validate(ws, ticket)
        if _all_passed(validations):
            return validations, None
    return validations, runner._compare_with_base(ticket, ws, base, validations, False, at=at)


def measured(runner, ticket, ws: Workspace, base: str, *, set_up: bool) -> OnMain:
    """Today's main line taken in, and the gates run on it. `set_up` runs the project's setup
    first, for a workspace that has not had it; one that has gets it again where that line installs
    something else."""
    from beeverforge.orchestrator.machine import _all_passed, _never_ran

    status, commit = take_it_in(runner, ws, base)
    got = OnMain(status="conflict" if status == "conflict" else "", commit=commit,
                 moved=status == "rebased")
    if status == "conflict" or not commit:
        return got
    if set_up or (status == "rebased" and _installs_something_else(runner, ws, commit)):
        got.set_up = True
        try:
            try:
                runner._run_setup(ticket, ws)
            except SetupFailed as once:
                # A SETUP THAT FAILS ONCE (a feed that did not answer) IS RUN AGAIN before it is
                # anybody's fault: only the second failure is read as the card's or the line's
                log.warning("BEEVERFORGE_MAIN_SETUP_RETRIED %s (%s)", ticket.id, str(once)[:160])
                runner._run_setup(ticket, ws)
        except SetupFailed as exc:
            log.warning("BEEVERFORGE_MAIN_NOT_SET_UP today's main line could not be prepared for "
                        "%s (%s)", ticket.id, str(exc)[:160])
            if _setup_passes_on_main_alone(runner, ws, commit, exc):
                # THE LINE IS NOT RED: what fails is this card's change with it, the card's own
                got.status, got.gates = "measured", [ValidationResult(
                    name="setup", command=exc.command, exit_code=exc.exit_code or 1, passed=False,
                    output_tail="\n".join((exc.output or "").splitlines()[-40:]))]
            return got
    got.touched, got.gates = runner._validate(ws, ticket)
    if _never_ran(got.gates):
        return got
    got.status = "measured"
    if not _all_passed(got.gates):
        got.compared = runner._compare_with_base(ticket, ws, base, got.gates, False, at=commit)
    return got


def _setup_on_main_alone(runner, ws: Workspace, commit: str, failed: SetupFailed):
    """What the setup command that failed with the card's change does on the line without it:
    `(exit code, output)`, or None when that could not be said (which is never read as green)."""
    command = getattr(failed, "command", "") or ""
    if not command:
        return None
    seconds = runner.manifest.timeouts.setup_minutes * 60
    try:
        ran, _why = gate_on_base.run(runner.sandbox, ws, commit, command, timeout=seconds)
    except gate_on_base.TreeNotPutBack:
        raise
    except Exception as exc:  # noqa: BLE001 — not said is not "green"
        log.warning("BEEVERFORGE_MAIN_SETUP_NOT_ASKED the setup could not be run on the line "
                    "alone (%s)", str(exc)[:160])
        return None
    return ran


def _setup_passes_on_main_alone(runner, ws: Workspace, commit: str, failed: SetupFailed) -> bool:
    """Whether the setup command that failed with the card's change passes on the line without it;
    False when that could not be said, which leaves the card waiting as it did."""
    ran = _setup_on_main_alone(runner, ws, commit, failed)
    return ran is not None and ran[0] == 0


def setup_fails_on_main_alone(runner, ws: Workspace, commit: str,
                              failed: SetupFailed) -> str | None:
    """The last lines of the setup command failing on the line without the card, when it fails
    there too (the setup is main's, not the card's); None when it passes there or could not be
    said. THE SAME QUESTION `measured` asks, answered the other way."""
    ran = _setup_on_main_alone(runner, ws, commit, failed)
    if ran is None or ran[0] == 0:
        return None
    return "\n".join((ran[1] or "").splitlines()[-40:])


def _the_line_alone(runner, ticket, ws: Workspace, commit: str,
                    gates: list[ValidationResult]) -> None:
    """The gates the project's hold is about, run on the main line without the card, and what they
    say written on the hold; the project is told once when it goes. A gate the project declares no
    more, or with another command, has nothing red any more."""
    from beeverforge import box_prove

    name = base_red_hold.key_of(runner.project, getattr(runner, "_card_ref", "") or ticket.id)
    hold = base_red_hold.load(name) if name else None
    ran_here = {base_red.gate_key(g.name, g.command): g for g in gates}
    declared = {base_red.gate_key(n, as_gate(raw).command)
                for touched in ([], *([c] for c in runner.manifest.components))
                for n, raw in applicable_validations(touched, runner.manifest).items()}
    for key in sorted({r.gate for r in hold.reds}) if hold is not None else ():
        red: list[str] = []
        if gate := ran_here.get(key):
            ran = vars(runner).get("_the_base_said", {}).get((commit, key)) or gate_on_base.run(
                runner.sandbox, ws, commit, gate.command, timeout=gate_on_base.LONGEST,
                prepare=runner._installs_what_it_stands_on(ticket, ws, commit))[0]
            if ran is None:
                continue
            red = [] if ran[0] == 0 else (box_prove._failing_ids(gate.command, ran[1])
                                          or list(gate_on_base.failures_named(gate.name, ran[1])))
        elif key in declared:
            continue        # another component's, which this card did not touch
        _stands, went = base_red_hold.measured(name, at=commit, gate=key, red=red)
        if went:
            runner._emit(ticket, "note", "project hold lifted — main is green again")
            runner._notify(runner._say("main.green.notice", project=name), "info")


def go_on(runner, ticket, ws: Workspace, base: str, branch: str, pr_url: str,
          decided: dict) -> RunResult:
    """What becomes of the waiting card. `decided` is what its merge was decided on
    (`RunResult.what_the_policy_reads`) with what it waits for (`waits_for_main`), whether it is
    landing already (`auto_merge`) and whether a pass wrote to it (`pushed_after_review`)."""
    from beeverforge.orchestrator.machine import _failing_gates

    waited = MainLine.model_validate(decided.get("waits_for_main") or {})
    back = RunResult(ticket_id=ticket.id, state=JobState.PR_OPEN, branch=branch, pr_url=pr_url,
                     code_changed=False)
    got = measured(runner, ticket, ws, base, set_up=True)

    def ends(then: str, said: str = "", **more: object) -> RunResult:
        back.waits_for_main = waited.model_copy(update={
            "then": then, "commit": got.commit or waited.commit})
        if said:
            runner._say_on_ticket(ticket.id, runner._say(said, pr=pr_url, **more))
        return back

    if got.status == "conflict":
        return ends(IN_CONFLICT, "main.moved.card.conflict")
    if not got.status or got.still_red:
        if got.still_red:
            waited.tests = list(got.compared.base_red)[:TESTS_KEPT]
            back.validations, back.base_red = got.gates, list(got.compared.base_red)
            _the_line_alone(runner, ticket, ws, got.commit, got.gates)
        return ends("")
    back.validations, back.touched_components = got.gates, got.touched
    if failing := _failing_gates(got.gates):
        own = (got.compared.owed if got.compared is not None
               else [f"{gate_on_base.WHOLE}{v.name}" for v in failing])
        back.base_red = list(got.compared.base_red) if got.compared is not None else []
        waited.tests = list(own)[:TESTS_KEPT]
        ends(FAILS_ALONE, "main.green.card.alone", tests=runner._several(own))
    elif decided.get("read_after"):
        # NO REVIEW FROM BEFORE THE WAIT DECIDES ANYTHING: whatever the forge holds now is read by a
        # new review, which the job asks for, and its verdict decides by the ordinary road
        runner._the_tests_after_a_wait(ticket, ws, got.commit, back)
        runner._set_state(ticket, JobState.PR_OPEN, needs_person=False)
        ends(GOES_ON, "main.green.card.reading")
    else:
        _decided_now(runner, ticket, ws, base, back, decided)
        # WHO MERGES IT, AS THE JOB WILL DO IT: an order that stands lands it, and after a pass that
        # wrote to it the policy does not
        lands = bool(decided.get("auto_merge")
                     or (back.auto_merge and not decided.get("pushed_after_review")))
        runner._set_state(ticket, JobState.PR_OPEN, needs_person=not lands)
        ends(GOES_ON, "main.green.card" if lands else "main.green.card.yours")
    _the_line_alone(runner, ticket, ws, got.commit, got.gates)
    return back


#: How many of what is red the card keeps the names of.
TESTS_KEPT = 50


def _decided_now(runner, ticket, ws: Workspace, base: str, back: RunResult,
                 decided: dict) -> None:
    """THE MERGE DECIDED AS IT WOULD HAVE BEEN on a green line: the policy's own question, on the
    review that read this change, settled against the gates that ran now."""
    diff = runner._pr_diff(ws, base)
    if diff is None:
        return          # nothing says what would be merged: a person's
    head = runner._what_the_head_is(ticket, ws, base, diff, runner._take_census(ws))
    review = decided.get("review")
    if review is not None:
        back.review = review = runner._settled(ticket, ReviewResult.model_validate(review),
                                               back.validations)
    read = {**decided, "validations": [v.model_dump(mode="json") for v in back.validations]}
    back.auto_merge = runner._merges_again(
        read, review=review, head=head, ticket=ticket,
        # after a pass wrote to it, and with no order standing, a person merges
        may_defer=bool(decided.get("auto_merge") or not decided.get("pushed_after_review")))
    back.held_by, back.deferred = runner._held_again, runner._deferred_again


def put_back(runner, ticket, ws: Workspace, tip: str, commit: str | None, *,
             set_up: bool = False) -> None:
    """The workspace as it was before the main line was taken in, for a pass that goes on in it.
    `set_up`: with what the branch installs put in again."""
    if not merge_conflict.put_back(runner.sandbox, ws, tip):
        raise gate_on_base.TreeNotPutBack(
            f"the branch could not be stood back on {tip[:12]} after the main line was read in it, "
            f"so nothing goes on from it")
    ws.base_commit = commit
    if set_up:
        try:
            runner._run_setup(ticket, ws)
        except SetupFailed as exc:
            raise gate_on_base.TreeNotPutBack(
                "what the branch installs could not be put in again after the main line was read "
                "in it, so nothing goes on from it") from exc
