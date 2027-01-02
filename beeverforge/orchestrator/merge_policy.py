"""PR merge policy (ADR-0001 D-12). Default is human-on-PR; `auto` merges only when
the review is not rejected, all validations pass, and nothing high-risk was touched.
Pure logic — the orchestrator applies the decision via the forge/tracker."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path

import beeverforge
from beeverforge.adapters.abilities import FORGE
from beeverforge.adapters.forge.base import GatesNotListed, ReviewEvent, merge_gates_of
from beeverforge.contracts import Manifest, ReviewResult, RunResult
from beeverforge.contracts.checks import verifies
from beeverforge.contracts.forge_capabilities import can, cannot
from beeverforge.contracts.review import finding_place, not_a_verdict, unread_words
from beeverforge.contracts.run import MergeHold
from beeverforge.policy.profiles import ProfileError, ResolvedProfile, resolve_profile

log = logging.getLogger(__name__)

#: Why a project's merge does not take the commit that was read: it keeps what it always had (the
#: merge armed on the forge, and a person after a correction).
HUMAN, NOT_WATCHED, CANNOT_NAME, QUEUE, UP_TO_DATE, NO_BUILD, NOT_LISTED = (
    "human", "not-watched", "cannot-name", "queue", "up-to-date", "no-build", "not-listed")
_ASKS = 3


class TheBaseWasNotRead(RuntimeError):
    """The forge did not say what stands between a commit and the base. Not "it cannot": the job
    stops here and is asked again, rather than merging by the other road on a guess."""


@dataclass(frozen=True)
class Takes:
    """Whether the merge takes exactly the commit that was read, and, when not, why."""

    yes: bool
    why: str = ""


def takes_the_commit_that_was_read(manifest: Manifest, forge: object, base: str, *,
                                   watched: bool = True, pause: float = 2.0) -> Takes:
    """THE ONE ANSWER to "does this project's merge take the commit that was read?", asked by
    every reader. With `merge_policy: auto` it does: nothing is armed, the job asks the forge to
    merge that commit once the checks the base requires have passed, and a correction is read
    again by a new review and goes in the same way. It cannot where nothing would say the commit
    passed (a base that requires no build), where the forge cannot name the commit it merges, where
    the branch merges through a queue, or when no job follows the run: there the project keeps
    what it had.

    A READ THAT FAILED IS ASKED AGAIN and, still failing, raises `TheBaseWasNotRead`; it is never
    taken for "cannot". A forge that says it cannot list the gates, or has no way to, is a known
    "cannot": it answers `NOT_LISTED`."""
    if manifest.merge_policy != "auto":
        return Takes(False, HUMAN)
    if not watched:
        return Takes(False, NOT_WATCHED)
    if not callable(FORGE.ask(forge, "complete_named")):
        return Takes(False, CANNOT_NAME)
    if not callable(FORGE.ask(forge, "merge_gates")):
        return Takes(False, NOT_LISTED)
    for attempt in range(_ASKS):
        rows = merge_gates_of(forge, base)
        if isinstance(rows, GatesNotListed):
            return Takes(False, NOT_LISTED)
        if isinstance(rows, list):
            rows = [r for r in rows if isinstance(r, dict)]
            for kind, why in (("queue", QUEUE), ("up-to-date", UP_TO_DATE)):
                if any(r.get("kind") == kind for r in rows):
                    return Takes(False, why)
            return (Takes(True) if any(verifies(r.get("blocking"), r.get("kind")) for r in rows)
                    else Takes(False, NO_BUILD))
        log.info("the gates of %s were not read (try %d of %d)", base, attempt + 1, _ASKS)
        if attempt + 1 < _ASKS:
            time.sleep(pause)
    raise TheBaseWasNotRead(f"the forge did not answer in time with what it requires of a merge "
                            f"into {base}")


def decided_with(manifest: Manifest, project_dir: Path | None = None) -> str:
    """A SHORT DIGEST OF WHAT A MERGE DECISION READS THAT IS NEITHER THE PULL REQUEST NOR ITS
    REVIEW: the product's version and the project's declaration, its manifest as loaded and the
    profile it resolves to. A merge held on what was computed from these is computed again when the
    digest changes (`JobWorkflow._a_held_merge_is_decided_again`). A profile that does not resolve
    is its name alone, which the manifest says."""
    try:
        profile = resolve_profile(manifest.profile, project_dir=project_dir)
    except ProfileError:
        profile = None

    def in_order(value):
        if isinstance(value, (set, frozenset)):
            return sorted(value, key=repr)      # the same digest in every process
        return value.value if isinstance(value, Enum) else str(value)

    read = [beeverforge.__version__, manifest.model_dump(),
            [one.model_dump() for one in profile.chain] if profile else []]
    said = json.dumps(read, sort_keys=True, default=in_order)
    return hashlib.sha256(said.encode()).hexdigest()[:16]


def rejects(review: ReviewResult | None) -> bool:
    """A review that rejects. The one definition: such a change never merges by itself when its
    commit is the one that was read, whatever the project's review mode."""
    return review is not None and review.decision == "rejected"


_EVENT: dict[str, ReviewEvent] = {
    "approved": "approve",
    "approved_with_findings": "comment",
    "rejected": "request-changes",
}


def review_event(review: ReviewResult | None, mode: str = "blocking") -> ReviewEvent:
    # ADR-0014: an ADVISORY review is INFORMATIONAL — always a plain PR comment, never a
    # request-changes that would block the merge (or an approve that reads as a gate passing).
    if mode != "blocking":
        return "comment"
    # A REVIEW THAT JUDGED NOTHING ASKS FOR NOTHING (#131): its `rejected` is the safe default,
    # not a finding, and a request-changes would ask for changes on a diff nobody read.
    if review is None or not_a_verdict(review):
        return "comment"
    return _EVENT.get(review.decision, "comment")


# Coverage pragmas are the codebase's convention for genuinely-untestable wiring (a 100%-cov
# repo has hundreds of them). The others — noqa / type: ignore / nosec — SILENCE a real lint /
# type / security error and are rare + suspicious. So they are treated differently at merge (#12,
# ADR-0011): a surviving coverage pragma may auto-merge once an independent review vets it; a hard
# suppression always stays human-gated.
_COVERAGE_SUPPRESSIONS = {"pragma: no cover", "nocov"}


def _hard_suppressions(kinds: list[str]) -> list[str]:
    """The suppressions that silence a real error (lint/type/security) — never auto-mergeable."""
    return sorted({k for k in kinds if k not in _COVERAGE_SUPPRESSIONS})


#: EVERY FACT THAT CAN HOLD A MERGE, AND THEREFORE EVERY FACT THE PULL REQUEST BODY MUST SAY.
#:
#: THIS EXISTS BECAUSE THE SAME DEFECT ARRIVED FOUR TIMES IN ONE REVIEW ROUND. `protected.reason`
#: and `census.reason` were written, tested, and called by nothing; a profile that could not be
#: resolved returned `False` here with no log and no message; and a surviving suppression still
#: says nothing. In every case `should_auto_merge` refused, the job took the ordinary
#: `request_reviewers` branch, and a human opened a pull request that looked exactly like one that
#: was simply ready for review. `policy/protected.py` names the cost in its own words — *"a gate
#: that refuses without naming what it refused is a gate nobody can argue with"* — and then shipped
#: one.
#:
#: A checklist item would have been the WEAK form of this rule, which is the form this platform
#: exists to distrust. So it is a declaration a guard reads:
#: `tests/test_a_gate_that_holds_says_so_where_the_person_decides.py` fails if a branch here holds
#: a merge on a fact that is not named below, and fails if a fact named below never reaches
#: `_pr_body`. Adding a gate now costs one line here and one line there, and forgetting either is
#: red rather than silent.
#: Read as: the fact on the LEFT can hold a merge in this function, and the name on the RIGHT is
#: what `_pr_body` must read in order to SAY so. Both halves are checked mechanically, so neither
#: is prose that can quietly stop being true.
#:
#: SCOPE, NAMED SO IT IS NOT ASSUMED WIDER THAN IT IS (review, #21): this declaration covers
#: `should_auto_merge` only. `machine.py`'s CI-repair path disarms an already-armed auto-merge on
#: its own (the "auto-merge disarmed, forcing human review" branch) — a second place that holds a
#: merge, invisible to the guard below.
HOLDS_THE_MERGE: dict[str, str] = {
    #  what gates here      what `_pr_body` must read to say it
    "all_passed":           "validations",
    "review":               "review",
    "added_suppressions":   "added_suppressions",
    "checks_loosened":      "checks_loosened",
    "needs_a_human":        "risk_of_attempt",
    "protected_hits":       "protected_hits",
    "floor_unreadable":     "floor_unreadable",
    "diff_unreadable":      "diff_unreadable",
    "test_census_before":   "test_census_before",
    "profile":              "profile",
    "knowledge_stance":     "knowledge_stance",
    "knowledge_unreadable": "knowledge_note",
    "preview_required":     "preview_required",
    "proofs":               "proofs",
}

#: The one condition here that holds a merge and owes the reader NOTHING, with the reason, because
#: an exemption nobody wrote down is indistinguishable from a gate somebody forgot.
SAYS_NOTHING_AND_WHY: dict[str, str] = {
    "merge_policy": "not a hold. `merge_policy: human` is the project's own standing decision, "
                    "made in its manifest before this ticket existed; announcing it on every "
                    "pull request would be the platform explaining the client's configuration "
                    "back to them, on every pull request, for ever.",
}

#: THE SECOND HALF OF A FACT THAT IS ALREADY DECLARED ABOVE — a qualifier a branch's condition
#: reads alongside the fact it belongs to, not a new thing `_pr_body` has to say on its own.
#:
#: EXISTS BECAUSE THE DECLARATION CHECK IS AN ALL-TEST, NOT AN ANY-TEST (review, #21). A branch
#: whose condition names two facts — one declared, one not — used to pass because only ONE name
#: needed to match: `if result.review is not None and result.deploy_window_closed: return False`
#: would have been accepted as `review`, silently promoting an undeclared `deploy_window_closed`
#: to a merge gate nobody is ever told about. Tightened to require every fact a branch's OWN
#: condition reads — off `result`/`manifest` directly, or off a local like `assessment` that was
#: itself built from them one hop earlier (review, #26: `assessment.level` was invisible to the
#: first version of that walk entirely) — to be accounted for: declared, exempt, or, for the names
#: below, the second half of something that already is. A name with no home here is
#: indistinguishable from a gate somebody forgot, the same reasoning `SAYS_NOTHING_AND_WHY`
#: already states above.
PART_OF_ANOTHER_FACT: dict[str, str] = {
    "okf_gate": "qualifies `knowledge_stance`, not a fact of its own. It selects WHETHER the "
                "stance holds a merge at all (ADR-0046: `advise` informs, `enforce` gates) — the "
                "reader is told the stance and every verdict behind it, and the mode is printed "
                "beside them under that row's name.",
    "review_mode": "qualifies `review`, not a fact of its own. It selects WHETHER a rejected "
                   "review blocks at all (ADR-0014: advisory is informational, blocking gates) — "
                   "the reader is told the review's verdict, and that selection is not a second "
                   "thing owed separately from the verdict itself.",
    "deferred": "qualifies `proofs`, not a fact of its own. It only takes out of the plan the "
                "criteria another card now carries, which the body lists among the proofs.",
    "check_settles": "qualifies `review`, not a fact of its own. It is the caller's statement that "
                     "the check the manifest names (`merge_verified_by`) passed on the head "
                     "commit, and it only lifts the NOT VERIFIED half of that verdict; the "
                     "verdict itself, NOT VERIFIED included, is already in the body under the "
                     "`review` row.",
    "merge_verified_by": "qualifies `review`, as `check_settles` does: it names the check whose "
                         "pass settles a NOT VERIFIED verdict, which the body already says.",
    "decision": "qualifies `review`, not a fact of its own. `result.review.decision` is the same "
               "review the `review` row already covers; `_pr_body`'s review section already "
               "reads the decision when it renders the verdict, under that row's name.",
    "test_census_after": "qualifies `test_census_before`, not a fact of its own. The two are one "
                         "comparison — before against after — and `_pr_body`'s census line "
                         "already reads both to render the delta a person sees.",
    "read_commit": "qualifies `review`, not a fact of its own. It only says that the verdict being "
                   "judged is a reading of a pull request that waited, of the commit it read; what "
                   "holds the merge there is the review's rejection, which the `review` row of the "
                   "body already tells, and the check that settles nothing over it is the "
                   "`check_settles` qualifier above.",
    "level": "qualifies `needs_a_human`, not a fact of its own. `assessment.level` is the same "
             "`RiskAssessment` `of_attempt` builds and `needs_a_human` already reads off; "
             "`_pr_body` already renders it — `assessment.level.value` — in the sentence "
             "explaining why the project's class strengthened this gate.",
}


def should_auto_merge(manifest: Manifest, result: RunResult, *,
                     profile: ResolvedProfile | None = None,
                     check_settles: bool = False) -> bool:
    """Whether the factory may merge this change by itself: nothing holds it (`first_hold`)."""
    return not first_hold(manifest, result, profile=profile, check_settles=check_settles)


def first_hold(manifest: Manifest, result: RunResult, *,
               profile: ResolvedProfile | None = None,
               check_settles: bool = False) -> str:
    """THE NAME OF THE FIRST THING THAT HOLDS THIS MERGE FOR A PERSON, or "": the one policy, asked
    by the factory's own merge and by a Tech Lead's session before its own. Each branch answers
    what it held on, so the reason is never worked out a second time (`hold_of`)."""
    if manifest.merge_policy != "auto":
        return "policy"
    if not result.all_passed:
        return "checks"
    # ADR-0014: only a BLOCKING review gates the merge. An advisory review informs a human via a
    # PR comment; the deterministic gates (validations, below) are the real merge floor.
    if (manifest.review_mode == "blocking"
            and result.review is not None and result.review.decision == "rejected"):
        return "rejected"
    # THE PLAN IS VERIFIED, NOT JUDGED (proof at the source). Each criterion's proof was fixed
    # before the card started, and the plan holds the merge only for what it says: a criterion
    # found not met, a proof that did not happen (no test for a `test`, a gate that did not run),
    # a declared `manual-verify`, a criterion nothing decided a proof for. `unknown` holds nothing,
    # and what is seen after the merge is the watch's (`review/plan.py`).
    #
    # THE ONE THING THAT MAY SETTLE IT (#1200): the check the project's manifest names as the one
    # that verifies a change, passing on the pull request's head — which the CALLER read, and says
    # with `check_settles`. It settles what the factory could not VERIFY, and nothing the plan
    # holds for a person whatever a check says (`the_plan_holds_for_a_person`): a criterion found
    # not met, a declared `manual-verify`. Everything below is still asked.
    # …AND NOTHING OF A REVIEW THAT REJECTED the commit that was read: a check does not undo it
    check_settles = check_settles and not (result.read_commit is not None
                                           and rejects(result.review))
    if result.proofs:
        if the_plan_holds(result) and not (check_settles and manifest.merge_verified_by
                                           and not the_plan_holds_for_a_person(result)):
            return "plan"
    # NOTHING EXECUTED WHAT THE CARD ASKED FOR (#447), and that holds WHATEVER the review mode —
    # for a result written before proofs, read as it always was. Advisory review leaves the
    # deterministic gates as the merge floor (ADR-0014) — and this is the case where the floor has
    # a hole: no gate ran the evidence for the acceptance criteria. A change nobody verified goes
    # to a person, who is told so (`review/verdict.headline`) — unless the named check settles it,
    # as above (#1200).
    elif (result.review is not None and _not_verified(result.review)
            and not verified_in_its_kind(result)
            and not (check_settles and manifest.merge_verified_by)):
        return "not-verified"
    # A REVIEW THAT JUDGED NOTHING (#131) is no review, and a review was asked for: the job holds
    # on one before it gets here (`JobRunner.run`), and this is the same answer in the policy,
    # whatever the review mode — advisory mode reads a rejection as information, and this one
    # carries none.
    reviewed = None if result.review is None or not_a_verdict(result.review) else result.review
    if result.review is not None and reviewed is None:
        return "review-unread"
    # Suppressions that SURVIVED the suppression-repair loop (ADR-0011). A HARD suppression
    # (noqa / type: ignore / nosec) always goes to a human. A coverage pragma may auto-merge —
    # but ONLY when an INDEPENDENT review has vetted it (the reviewer caught #207 and passed
    # #69's legit wiring); with no reviewer, ANY surviving suppression stays human-gated (#12).
    if result.added_suppressions:
        if _hard_suppressions(result.added_suppressions):
            return "suppression"
        if reviewed is None:  # an unread review vetted nothing (#131)
            return "suppression-unread"
    # A CHANGE THAT LOOSENS THE PROJECT'S OWN CHECKS (`policy/loosened.py`) — an ignore added, a
    # threshold lowered, a check tool moved back, a gate step removed or made soft — is the
    # suppression's configuration-sized sibling, and no review vets it: seen on a deployment, a
    # repair that put a lint rule on the ignore list merged because the review that flagged it is
    # advisory. A person decides, told exactly what moved.
    if result.checks_loosened:
        return "loosened"
    # RISK IS ASKED IN ONE PLACE NOW, and that place answers a wider question than this loop did.
    # The loop walked the components the diff MATCHED and looked for `high` — so a change matching
    # NO component walked an empty list, found nothing, and merged. A path the manifest never
    # described is the one this platform knows least about; reading the gate as "no component, no
    # objection" inverts it. `needs_a_human` keeps `high` exactly as it was and adds that case. A
    # project that declares no components at all is untouched: it has not failed to declare
    # anything, and gating it would be the fix doing more damage than the defect (`risk.py`).
    from beeverforge.orchestrator.risk import of_attempt

    assessment = of_attempt(manifest, result)
    if assessment.needs_a_human:
        return "risk"
    # THE THING BEING MEASURED CANNOT ALSO MOVE THE RULER. A change that edited the manifest naming
    # its own gates, the profile saying what the project is, or the CI configuration is human-gated
    # by definition — not refused, and nothing is lost: it is exactly the ticket a person signs off.
    # `roles/executor.md` asked for this in prose, which is the weak form of a rule.
    if result.protected_hits:
        return "protected"
    # AND THE OTHER HALF OF THE SAME QUESTION, WHICH IS NOT A FINDING ABOUT THIS CHANGE. A build
    # that cannot read its own protected-path floor cannot say which paths were protected, and the
    # honest answer to "may this merge by itself" is no. Read as its own field rather than smuggled
    # in as a list of paths: the record a human is shown must not claim the client's change touched
    # files it did not touch. `policy/protected.floor_unreadable` carries the reasoning.
    if result.floor_unreadable:
        return "floor"
    # AND THE READ THE OTHER THREE GATES DEPEND ON (#251). `risk_of_attempt`, `protected_hits` and
    # the per-component gate selection are all answers ABOUT THE DIFF, and with the diff unread
    # all three answer "nothing" — so this attempt reaches here looking cleaner than one that was
    # measured. It is the same shape as the floor above, one layer earlier: not a finding about
    # the change, and still no as the answer to "may this merge by itself".
    if result.diff_unreadable:
        return "diff"
    # THE CENSUS. A suite that stopped COLLECTING tests exits 0 exactly as convincingly as one that
    # passed them, and only the exit code was ever read (`policy/census.py`).
    #
    # THE THREE STATES ARE READ AS THREE. `before is None` is no census — the project declares no
    # inventory command, or it could not be read on the clean tree — and that gates nothing, or
    # every project on earth would be human-gated for a feature it never adopted. A census that
    # existed before the change and could not be taken after it is the agent having broken
    # enumeration, which is one of the failures this exists to catch, so it holds.
    before = result.test_census_before
    after = result.test_census_after
    if before is not None and (after is None or after < before):
        return "tests"
    # THE PROJECT'S CLASS MAY STRENGTHEN THIS GATE AND MAY NEVER WEAKEN IT. A profile declares
    # what a risk level COSTS in this kind of project — a regulated client sends `high` to a
    # person even where the manifest says `auto` — so it is asked after the checks above and can
    # only subtract from the answer, never add to it.
    if manifest.profile and profile is None:
        # A MANIFEST THAT NAMES A CLASS AND A CALLER THAT DID NOT RESOLVE IT IS A HOLD. Reading
        # the unresolved profile as "no extra opinion" would auto-merge a regulated project under
        # generic rules precisely when the wiring is wrong, which is the failure that must not be
        # silent. The direction is closed, the same way the floor's is.
        return "class-unresolved"
    if profile is not None and profile.requires_human(assessment.level):
        return "class"
    # THE KNOWLEDGE GATE (ADR-0046). `enforce` sends an amber change to a person and refuses a dark
    # one an unattended merge; `advise` informs and moves nothing — the stance is in the body.
    # A GATE THAT COULD NOT RUN IS NOT A PASSING GATE (#457): under `enforce` an unread change
    # holds the merge with the sentence `knowledge_note` carries, the same direction the unread
    # diff takes (#251); under `advise` it stays informational.
    if manifest.okf_gate == "enforce" and (
            result.knowledge_stance in {"amber", "dark"} or result.knowledge_unreadable):
        return "knowledge"
    # A LOOK BEFORE THE MERGE (ADR-0050 D9). The operator requires a person to see this project
    # running before a change lands, and the person who merges is that acknowledgement — so the
    # factory never merges it by itself. The pull request goes to a person like every hold above.
    if result.preview_required:
        return "look"
    return ""


def hold_of(manifest: Manifest, result: RunResult, *,
            profile: ResolvedProfile | None = None) -> MergeHold | None:
    """What holds this merge for a person, with what it names and the criteria counted; None when
    nothing does. WHICH hold is `first_hold`'s answer; this adds only what is in it."""
    kind = first_hold(manifest, result, profile=profile)
    if not kind:
        return None
    if kind == "plan":
        return _what_the_plan_holds_on(result).model_copy(
            update={"undeferred": result.not_deferred})
    if kind in ("rejected", "not-verified"):
        from beeverforge.review.verdict import criteria

        tally = criteria(result.review.model_dump())
        if kind == "rejected" and tally["failed"]:
            return MergeHold(kind="not-met", n=tally["failed"], total=tally["total"])
        return MergeHold(kind=kind, n=tally["unverified"], total=tally["total"],
                         what=[str(at) for at in tally["unverified_at"]]
                         if kind == "not-verified" else [])
    from beeverforge.orchestrator.risk import of_attempt

    risk = of_attempt(manifest, result)
    what = {
        "checks": [v.name for v in result.validations if not v.advisory and not v.passed],
        "suppression": _hard_suppressions(result.added_suppressions),
        "suppression-unread": sorted(set(result.added_suppressions)),
        "loosened": result.checks_loosened,
        "risk": risk.undeclared_paths if risk.undeclared else risk.driven_by,
        "protected": result.protected_hits,
        "class-unresolved": [manifest.profile],
        "class": [manifest.profile],
        "knowledge": [result.knowledge_stance],
    }.get(kind, ())
    return MergeHold(kind=kind, what=[str(w) for w in what])


def _what_the_plan_holds_on(result: RunResult) -> MergeHold:
    """Which of the plan's holds: a criterion not met first, then one a person verifies by hand,
    then one nothing proved. Its criteria by number, as the card lists them."""
    plan, total = plan_of(result), len(result.proofs)
    if plan.not_met:
        return MergeHold(kind="not-met", n=len(plan.not_met), total=total,
                         what=[str(i + 1) for i, _why in plan.not_met if i >= 0])
    if plan.by_hand:
        return MergeHold(kind="by-hand", n=len(plan.proven), total=total,
                         what=[str(i + 1) for i in plan.by_hand])
    open_ = sorted({i for i, _why in plan.not_proven} | {*plan.undecided, *plan.unread})
    return MergeHold(kind="not-proven", n=len(open_), total=total,
                     what=[str(i + 1) for i in open_])


def what_a_reading_after_a_pass_leaves_out(manifest: Manifest,
                                           result: RunResult) -> MergeHold | None:
    """What the policy reads of a change and a reading of a new head does not measure again: the
    project's tests counted, and the knowledge stance where it gates. Measured on the head before,
    they say nothing of this one, and unknown is a person's."""
    if result.test_census_before is not None:
        return MergeHold(kind="tests-uncounted")
    if manifest.okf_gate == "enforce":
        return MergeHold(kind="knowledge-unread")
    return None


def auto_but_for_the_look(manifest: Manifest, result: RunResult, *,
                          profile: ResolvedProfile | None = None) -> bool:
    """THE LOOK IS THE ONLY THING HOLDING THIS MERGE (#448 slice 3): `preview_required` holds it,
    and `should_auto_merge` with that one hold taken out would merge it.

    ASKED OF THE SAME FUNCTION, never a second list of the holds: every other reason a merge goes to
    a person — a rejected blocking review, nothing verified, a suppression, a protected path, the
    class, the knowledge gate — still answers no here. The requester's recorded acceptance of the
    head they tried then stands in for the look ADR-0050 D9 requires, and nothing else (#448, *Not
    the fix*: "the requester's recorded acceptance is what replaces it, nothing less")."""
    return bool(result.preview_required and should_auto_merge(
        manifest, result.model_copy(update={"preview_required": False}), profile=profile))


#: The extensions of a PROSE document: what is read, never run or loaded by anything.
PROSE_EXTENSIONS = (".md", ".markdown", ".rst", ".txt", ".adoc")


def prose_only(paths, folders) -> bool | None:
    """Whether a change touching `paths` touched ONLY prose documents under the project's
    documentation `folders` (`readiness.docs_folders`) — None when the diff could not be read, and
    False for a change that touched nothing (there is no document to have read). A file of
    configuration in a documentation folder (`docs/conf.py`, `mkdocs.yml`) is not prose (K8)."""
    if paths is None:
        return None
    touched = [str(p).lstrip("./") for p in paths if str(p).strip()]
    if not touched:
        return False
    roots = tuple(str(f).strip("/") + "/" for f in folders if str(f).strip("/"))
    return all(p.lower().endswith(PROSE_EXTENSIONS) and p.startswith(roots) for p in touched)


def _flat(text: str) -> str:
    return " ".join(str(text or "").split()).strip(" .;:").lower()


def verified_in_its_kind(result: RunResult) -> bool:
    """EVERY CRITERION VERIFIED IN ITS OWN KIND (K8 of the call of 2026-12-11): a CHECK by being
    executed (`executed_by`, settled by the platform, #447); a READING — declared so, or a prose
    document's content (`result.reading_criteria`) — by the independent review reading it and
    finding it met. Nothing executes a reading, and reading it against the criterion is its proof.
    No criterion unmet, unjudged or unmapped; a review that rejected, could not be read or judged
    nothing is no verification."""
    review = result.review
    if review is None or not_a_verdict(review) or review.decision == "rejected":
        return False
    if not review.acceptance:
        return False
    reading = {_flat(t) for t in result.reading_criteria}
    from beeverforge.review.plan import checks_by_criterion

    answered = checks_by_criterion(review, list(result.reading_criteria))
    readings = {id(c) for c in answered.values()}
    for check in review.acceptance:
        if check.status != "passed":
            return False
        if str(check.executed_by or "").strip():
            continue
        if _flat(check.criterion) not in reading and id(check) not in readings:
            return False
    # EVERY READING ANSWERED: a reading criterion the review left out was not read, and a
    # criterion nobody judged is no verification (proof at the source)
    return all(i in answered for i in range(len(result.reading_criteria)))


def plan_of(result: RunResult):
    """The plan of `result`, verified (`review/plan.py::verify`): its proofs against its review,
    its gates and the tests named for its criteria — or, on a result from before names, whether its
    change adds or changes a test."""
    from beeverforge.review.plan import verify

    plan = verify(result.proofs, criteria=result.criteria, review=result.review,
                  validations=result.validations, tests_changed=result.tests_changed,
                  named=result.named_tests, files_limited=result.files_limited,
                  gates=result.gates)
    # ANOTHER CARD VERIFIES WHAT WAS DEFERRED TO IT (#965): it is no longer this one's to prove
    there = {d.criterion - 1 for d in result.deferred}
    if not there:
        return plan
    return replace(plan, not_proven=tuple(x for x in plan.not_proven if x[0] not in there),
                   undecided=tuple(i for i in plan.undecided if i not in there),
                   unread=tuple(i for i in plan.unread if i not in there))


def the_plan_holds(result: RunResult) -> bool:
    """Whether the plan holds `result`'s merge for a person (`plan_of(...).holds`)."""
    return plan_of(result).holds


def the_plan_holds_for_a_person(result: RunResult) -> bool:
    """What in the plan no check settles (#1200): a criterion the review found NOT MET — a finding
    about the change, not a verification that could not be made — or one the requester declared
    to verify by hand (`manual-verify`). What is left — a proof that did not happen, a reading the
    review did not answer, a criterion nothing decided a proof for — is the plan's NOT VERIFIED,
    which the check the project names as its verifier may settle. A gate that failed never gets
    this far: `all_passed` holds it first."""
    plan = plan_of(result)
    return bool(plan.not_met or plan.by_hand)


def a_check_may_settle(result: RunResult) -> bool:
    """Whether `result` is held by NOT VERIFIED alone of what the result itself says, the one hold
    a named check may lift (#1200) — `should_auto_merge`'s own two branches, read without a
    manifest: a plan that holds for nothing a person must answer, or, on a result from before
    proofs, a review that could not verify and nothing verified in its kind.

    THE MERGE WATCH ASKS IT BEFORE IT HANDS ANY RESULT TO A POLL: a pull request waits on a person
    for up to the merge deadline, read every few minutes, and a poll that carried the result for a
    change no check can settle would grow the engine's history for nothing. Pure, of the result
    alone, so the watch asks it in the workflow. A True here settles nothing by itself: the poll
    still asks the manifest, the head and every other hold."""
    if result.proofs:
        return the_plan_holds(result) and not the_plan_holds_for_a_person(result)
    return (result.review is not None and _not_verified(result.review)
            and not verified_in_its_kind(result))


def named_check_unread(manifest: Manifest, result: RunResult, forge: object) -> str:
    """Why the check `merge_verified_by` names does not settle a change that is NOT VERIFIED: the
    forge cannot read it (#1299). "" when the forge can, or when no check could settle it."""
    if (manifest.merge_policy != "auto" or not manifest.merge_verified_by
            or not a_check_may_settle(result) or can(forge, "named_check")):
        return ""
    return f" ({cannot(forge, 'named_check')})"


def _not_verified(review: ReviewResult) -> bool:
    """The computed stance's own answer (`review/verdict.not_verified`), on the verdict itself."""
    from beeverforge.review.verdict import not_verified

    return not_verified(review.model_dump())


def format_review(review: ReviewResult) -> str:
    """The review posted on the pull request; the reviewer's words link nothing (#315) and carry
    no credential (#196)."""
    from beeverforge.contracts import rubric
    from beeverforge.orchestrator.machine import _review_withheld
    from beeverforge.orchestrator.machine import _without_reviewer_mentions as quiet

    # WITHHELD ON THE RAW WORDS, THEN QUIETED (review of #323): `quiet` rewrites `#N`, `@name` and
    # `&`, and a credential carrying one of them is no longer found once it has — the order the
    # pull request body already keeps (`_review_withheld` at the top of `_review_lines`)
    review = _review_withheld(review)

    # THE HEADING OF A REVIEW THAT JUDGED NOTHING SAYS SO (#131), with no score: `**rejected** —
    # score 0` is a judgement of the code nobody made, on the pull request's first line.
    heading = (f"**{unread_words(review).capitalize()}** — this diff has not been reviewed, and "
               "nothing here is a judgement about the code" if not_a_verdict(review)
               else f"**{review.decision}** — score {review.score}")
    lines = [heading, "", quiet(review.summary)]
    if seen := rubric.record(review):
        lines.append(f"Rubric: {rubric.said(seen)}")
    for f in review.findings:
        place = finding_place(f.file, f.line)
        loc = f" (`{place}`)" if place else ""
        lines.append(f"- **{f.severity}**{loc}: {quiet(f.description)}")
    return "\n".join(lines)
