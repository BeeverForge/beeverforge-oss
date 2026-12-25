"""A change the factory corrected is read again, as whole as the first time, and that one decides.

WHEN. The factory itself wrote to a change that had been reviewed: it repaired a red build, mended a
conflict with the base, settled a criterion that was not met. A person used to merge every such
change. Now a new review reads exactly the commit the correction left, and if it approves it, on a
project that merges by itself, that commit goes in with nobody (`JobWorkflow._the_reading_is_in`).

A READING DECIDES ONLY ON WHAT IT MEASURED ITSELF (`measured`), on the commit it names: the
project's gates are run again on it, its tests are counted on clean trees, its named tests looked
for, its files, its risk and its protected paths read off it. Of the first decision it is handed
one thing, the names the builder gave its tests, and it looks for those too. A first build of this
carried the gates and the count of the old commit over, and a card a person held could merge.

A CORRECTION DOES NOT BUY ITS OWN APPROVAL. What the passes took from the tests and the checks, or
touched of the protected files, is read off their OWN difference (`policy/a_pass.py`), from the
commit the change was first read at: it leaves the merge to a person whatever the review says.

ANYTHING NOT MEASURED IS LEFT TO A PERSON, BY NAME (`contracts.run.LeftToAPerson`), and the card and
the gate say the name (`review/left.py`).
"""

from __future__ import annotations

import logging
import shlex
from collections.abc import Callable
from dataclasses import dataclass, field

from beeverforge.adapters.sandbox.base import SandboxAdapter, Workspace
from beeverforge.contracts import Manifest, RunResult, ValidationResult
from beeverforge.contracts.review import not_a_verdict
from beeverforge.contracts.run import LeftToAPerson
from beeverforge.orchestrator import after_main
from beeverforge.orchestrator.errors import SetupFailed
from beeverforge.policy import a_pass
from beeverforge.policy import census as census_policy
from beeverforge.runtime import broken_setup

log = logging.getLogger(__name__)

#: No renames, so that a test renamed out of sight is one taken away; the rest, so that the
#: checkout's own configuration does not decide what is shown of the change.
_DIFF = ("git -c core.quotePath=false diff --no-renames --no-ext-diff --no-textconv --no-color "
         "--src-prefix=a/ --dst-prefix=b/")
#: How many of what it leaves to a person a reading names; the rest are counted.
_NAMED = 12


@dataclass
class Measured:
    """What a reading after a correction measured itself, and what it leaves to a person."""

    commit: str
    left: list[LeftToAPerson] = field(default_factory=list)
    #: whether the gates were run here; they are not when the change is a person's already
    gates: list[ValidationResult] = field(default_factory=list)
    touched: list[str] = field(default_factory=list)
    inventory: tuple[str, ...] | None = None
    #: the count of the project's tests, as `RunResult` carries it
    census: dict = field(default_factory=dict)

    def leave(self, why: str, what=()) -> None:
        self.left.append(_named(why, what))


def _named(why: str, what=()) -> LeftToAPerson:
    """One thing left to a person, with the first of what it names and no credential in any: a line
    of a check's configuration is quoted on the card."""
    from beeverforge.orchestrator.machine import _without_credentials

    every = [str(w) for w in what]
    return LeftToAPerson(why=why, n=len(every),
                         what=[_without_credentials(w)[:200] for w in every[:_NAMED]])


def _ask(sandbox: SandboxAdapter, ws: Workspace, command: str) -> str | None:
    """What git answers in the box, or None when it did not: never an answer of its own."""
    try:
        rc, out = sandbox.run(workspace=ws, command=command, timeout=120)
    except Exception as exc:  # noqa: BLE001 — a box that cannot answer measured nothing
        rc, out = 1, str(exc)
    if rc != 0:
        log.warning("BEEVERFORGE_CORRECTION_UNREAD `%s` did not answer in the box (%s)",
                    command[:120], " ".join((out or "").split())[:160])
    return out if rc == 0 else None


def _forks(sandbox: SandboxAdapter, ws: Workspace, first: str,
           base: str) -> tuple[str, str] | None:
    """Where the change stood on its base when it was first read, and where it stands now. None
    when that commit is not in this checkout (a pass rewrote it), or git could not say."""
    if _ask(sandbox, ws, f"git cat-file -e {shlex.quote(first + '^{commit}')}") is None:
        return None
    then, now = (_ask(sandbox, ws, f"git merge-base {shlex.quote(base)} {commit}")
                 for commit in (shlex.quote(first), "HEAD"))
    return (then.strip(), now.strip()) if then and now else None


def written_since(sandbox: SandboxAdapter, ws: Workspace, first: str,
                  forks: tuple[str, str]) -> a_pass.Since | None:
    """What was written since `first`, for `a_pass.taken`; None when git could not show it all."""
    then, now = forks
    asked = [f"{first}..HEAD"]
    if then != now:
        asked += [f"{then}..{now}", f"{then}..{first}", f"{now}..HEAD"]
    shown = [_ask(sandbox, ws, f"{_DIFF} {which}") for which in asked]
    return None if None in shown else a_pass.Since(*shown)


def _counted(sandbox: SandboxAdapter, ws: Workspace, commit: str, first: str,
             forks: tuple[str, str], here: tuple[str, ...] | None,
             count: Callable[[], tuple[str, ...] | None]):
    """`(the tests of the base, the tests the corrections had to keep)`, each tree stood on in turn
    with the environment this commit set up; None when one of them could not be counted. The
    checkout stands on `commit` again afterwards, or the caller finds that it does not."""
    def at(where: str) -> tuple[str, ...] | None:
        stood = _ask(sandbox, ws, f"git checkout -q -f --detach {shlex.quote(where)}")
        return None if stood is None else count()

    then, now = forks
    try:
        read, on_the_base = at(first), at(now)
        before = on_the_base if then == now else at(then)
    finally:
        _ask(sandbox, ws, f"git checkout -q -f --detach {shlex.quote(commit)}")
    if here is None or read is None or on_the_base is None or before is None:
        return None
    return on_the_base, census_policy.a_merge_must_keep(old_base=before, tip=read,
                                                        new_base=on_the_base)


def _project_of(runner) -> str:
    return str(getattr(getattr(runner, "project", None), "name", "") or "")


def measured(runner, ticket, ws: Workspace, base: str, diff: str, first: str,
             decided_from: dict) -> Measured:
    """THE GATES, THE TESTS AND THE CORRECTIONS' OWN DIFFERENCE, measured on the commit `ws` stands
    on. Asked cheapest first, and it stops at what makes the merge a person's: a build and a test
    run would change nothing then, and the project's line waits for them."""
    from beeverforge.orchestrator.machine import _added_suppressions, _all_passed
    from beeverforge.orchestrator.validation import scope_explosion
    from beeverforge.policy.profiles import ProfileError, resolve_profile
    from beeverforge.policy.protected import violations

    manifest, sandbox = runner.manifest, runner.sandbox
    got = Measured(commit=runner._head(ws))
    if manifest.merge_policy != "auto":
        got.leave("policy")
    if decided_from.get("delivers"):
        got.leave("documents")      # it lives outside the pull request, and this reads that only
    forks = _forks(sandbox, ws, first, base)
    since = written_since(sandbox, ws, first, forks) if forks else None
    if since is None:
        got.leave("pass-unread")
        return got
    taken = a_pass.taken(since)
    silenced = _added_suppressions("\n".join(f"+{line}" for line in taken.added))
    for why, what in (("pass-tests", taken.tests), ("pass-switched-off", taken.switched),
                      ("pass-checks", taken.checks),
                      ("pass-protected", violations(list(taken.paths), manifest)),
                      ("pass-suppression", sorted(set(silenced)))):
        if what:
            got.leave(why, what)
    try:
        runner._profile = resolve_profile(manifest.profile, project_dir=runner.repo_path)
    except ProfileError:
        got.leave("class-unresolved", [manifest.profile])
    if got.left:
        return got
    try:
        runner._run_setup(ticket, ws)
    except SetupFailed as exc:
        # A SETUP THAT FAILS ON THE MAIN LINE ALONE IS MAIN'S, and no person is asked about it
        # (`after_main.measured` asks the same question): the broken setup is told once as a stop
        # of its own, and this card goes by what its review and the forge's checks say
        tail = after_main.setup_fails_on_main_alone(runner, ws, base, exc)
        if tail is None:
            got.leave("no-setup", [exc.command])
            return got
        if broken_setup.note(_project_of(runner), exc.command, tail) and not (
                runner._its_lead_is_a_session()):
            # NO SESSION TO TELL IT: the operators are, once, with the command and what it said
            runner._notify(runner._say("setup.broken.notice", project=_project_of(runner),
                                       command=exc.command[:200]), "warning")
        got.touched, got.gates = [], []
        return got
    broken_setup.clear(_project_of(runner))
    got.touched, got.gates = runner._validate(ws, ticket)
    runner._account_for_gates_that_could_not_run(got.gates)
    if scope_explosion(got.touched, diff, manifest):
        got.leave("scope")
    if not _all_passed(got.gates) or census_policy.inventory_command(manifest) is None:
        return got
    got.inventory = runner._take_census(ws)
    counted = _counted(sandbox, ws, got.commit, first, forks, got.inventory,
                       lambda: runner._take_census(ws))
    if counted is None:
        got.leave("tests-uncounted")
        return got
    on_the_base, kept = counted
    gone = census_policy.vanished(kept, got.inventory)
    if gone:
        got.leave("pass-tests-gone", gone)
    got.census = {"test_census_before": len(on_the_base),
                  "test_census_after": len(got.inventory),
                  "test_census_gone": list(gone[:census_policy.MAX_SHOWN]),
                  "test_census_gone_count": len(gone)}
    return got


def decided(manifest: Manifest, got: Measured, result: RunResult, read_commit: str | None,
            profile) -> bool:
    """Whether this reading lets the project's policy merge the commit it read; what holds it is
    added to `got.left`. `result` is the change as this reading found it, its review among it.

    AN APPROVAL IS ASKED FOR HERE, whatever the review mode: on an advisory project a first
    rejection informs whoever reads it, but nobody reads this change unless it is left to them."""
    from beeverforge.orchestrator.merge_policy import rejects, should_auto_merge

    if got.left:
        return False                # a person's already, and nothing else of it was measured
    if not read_commit or read_commit != got.commit:
        got.leave("commit")         # what was measured and what was read are not known to be one
    # a criterion found not met is a rejection already (`review/evidence.py::settle`)
    if (not should_auto_merge(manifest, result, profile=profile)
            or rejects(result.review)):
        got.left.append(_what_holds_it(manifest, result))
    return not got.left


def _what_holds_it(manifest: Manifest, result: RunResult) -> LeftToAPerson:
    """What holds `result` for a person, named: the first of these that does."""
    from beeverforge.orchestrator.merge_policy import (
        _not_verified,
        plan_of,
        rejects,
        verified_in_its_kind,
    )
    from beeverforge.orchestrator.risk import of_attempt

    plan, review, risk = plan_of(result), result.review, of_attempt(manifest, result)
    if review is None or not_a_verdict(review):
        return _named("review-unread")
    open_ = sorted({i for i, _why in plan.not_proven} | {*plan.undecided, *plan.unread})
    # a rejected review whose only open criteria are another card's: the rejection is what holds
    only_elsewhere = rejects(review) and set(open_) <= {i for i, _card in plan.elsewhere}
    for why, held, what in (
            ("checks", not result.all_passed,
             [v.name for v in result.validations if not v.advisory and not v.passed]),
            ("not-met", plan.not_met, [i + 1 for i, _why in plan.not_met if i >= 0]),
            ("by-hand", plan.by_hand, [i + 1 for i in plan.by_hand]),
            ("not-proven", not only_elsewhere and open_ if result.proofs else
             _not_verified(review) and not verified_in_its_kind(result), [i + 1 for i in open_]),
            ("not-approved", rejects(review), ()),
            ("suppression", result.added_suppressions, sorted(set(result.added_suppressions))),
            ("loosened", result.checks_loosened, result.checks_loosened),
            ("risk", risk.needs_a_human, risk.undeclared_paths or risk.driven_by),
            ("protected", result.protected_hits, result.protected_hits),
            ("unread", result.floor_unreadable or result.diff_unreadable, ()),
            ("knowledge", manifest.okf_gate == "enforce"
             and (result.knowledge_stance in {"amber", "dark"} or result.knowledge_unreadable), ()),
            ("look", result.preview_required, ())):
        if held:
            named = _named(why, what)
            if why == "not-proven":
                named.undeferred = result.not_deferred
            return named
    return _named("rules")
