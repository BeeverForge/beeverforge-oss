"""The plays: a CLOSED LIST the Tech Lead chooses from, never free action (#1294).

WHY A LIST AND NOT A SHELL. An agent with a shell and a goal resolves a stop the way a tired person
does at 3 a.m.: whatever makes the red go away. The factory's guarantees — no business hold crossed,
no check weakened, nothing done that cannot be undone — hold only if every act is one the platform
knows, checks and can undo. So the Tech Lead PROPOSES a play from this list; the platform checks the
play's precondition and the budget, and runs it through the same catalogue of acts people use
(`actions.perform`), under the Tech Lead's own name.

EACH PLAY STATES FOUR THINGS, and a play that cannot state them is not on the list:

    when            the stop it answers
    act             the catalogue rows it may call, and nothing else
    check           the objective fact that says it worked; a play with no passing check never
                    counts as resolved, whatever the model believed
    undo            how what it did is undone

BUILT IN LOTS, safest first, and each play says its lot. The second is here: plays that only READ
AGAIN or RUN AGAIN, and change neither the card, the code nor the trunk. The rest of the list is
named, with its lot, so a diagnosis may propose it and the loop can say "the right play is X, which
this factory does not run yet" — the honest sentence — instead of pretending a lesser play fits.

WHAT A PLAY MAY SPEND. One try may spend at most what one build of the card spends.
A play declares its spend in three words; a play declaring anything above a build is
refused by the platform, whatever the model asked for.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from beeverforge.contracts import tech_lead as authority
from beeverforge.techlead import stops
from beeverforge.techlead import tried as account

#: What a play spends, from nothing to one build of the card — never more.
NOTHING, A_READ, A_BUILD = "nothing", "a read", "a build"
SPENDS = (NOTHING, A_READ, A_BUILD)

#: THE CATALOGUE ROWS NO PLAY MAY EVER CALL — the "never" list, as acts. A merge (until the
#: merge play is built, under its own rule), a release or a promotion, abandoning or closing a card
#: (only a person does), editing what a card asks for, and every row that changes the deployment
#: itself: projects, people, the pickup, credentials, the environment. A guard holds every play's
#: `acts` against this set, so adding a forbidden row to a play fails a test before it ships.
NEVER = frozenset({
    "merge", "pr_merge", "approve_prod", "promote", "product_release", "product_promote",
    "skip", "discard", "dismiss", "card_close", "card_remove", "card_edit", "product_close_card",
    "product_withdraw_card", "product_drop", "product_accept", "product_accept_change",
    "product_correct_card", "reopen_acceptance", "product_refine_card", "start",
    "enable", "poller_pause", "poller_resume", "project_add", "project_update", "project_remove",
    "project_set_rounds", "project_set_model", "project_set_language", "project_set_box_image",
    "project_set_knowledge_control",
    "project_set_preview", "project_set_board_columns", "project_set_tracker_options",
    "project_board_columns", "project_tech_lead", "project_start_check", "product_who_answers",
    "pickup_priority", "pickup_requires_any", "people_invite",
    "people_name", "people_revoke", "product_people_set", "env_apply", "claim_release",
    "notice_answer", "settle_stranded", "end_refinement_parks",
})


@dataclass(frozen=True)
class Play:
    """One play of the closed list."""

    name: str
    lot: int
    title: str
    when: str
    check: str
    undo: str
    spends: str
    #: the catalogue rows it may call, and nothing else
    acts: tuple[str, ...] = ()
    #: whether this build runs it; a play not built is named, and never acts
    built: bool = False


PLAYS: dict[str, Play] = {p.name: p for p in (
    Play(authority.CHECK_DELIVERY, 2, "check a delivery again",
         when="a deploy watch ended with no verdict, or a card is held by its deploy",
         check="a green run contains the merge",
         undo="nothing to undo: it reads the deploy again and writes nothing; a green read "
              "delivers the card as the first watch would have",
         spends=NOTHING, acts=("recheck",), built=True),
    Play(authority.READ_AGAIN, 2, "run a read again",
         when="a review that judged nothing, a diff or a floor that could not be read",
         check="the read returns a verdict",
         undo="nothing to undo in the code: the verdict on the card is replaced by the new "
              "reading, and the old one stays in the card's record",
         spends=A_READ, acts=("review",), built=True),
    Play(authority.RUN_PIPELINE_AGAIN, 2, "run the pipeline again",
         when="a red check whose cause is passing (network, a busy agent, a timeout)",
         check="the run is green",
         undo="nothing to undo in the code: the same commit runs again, and a red run parks the "
              "job where it was",
         spends=A_BUILD, acts=("resume",), built=True),
    Play(authority.RESTART_JOB, 2, "start a stuck job again",
         when="a job that has not moved and holds nothing a person is deciding",
         check="the job moves",
         undo="the job is where it was before it stopped; a person ends it with `skip` or `stop` "
              "as before",
         spends=A_BUILD, acts=("resume",), built=True),
    Play(authority.CORRECT_CHANGE, 4, "correct the change",
         when="a check still red after the repairs; a criterion the review found unmet that names "
              "a file, a test or a check; a deploy red because of the change",
         check="the check or the review passes",
         undo="the correction is a commit on the card's branch, reverted like any commit",
         spends=A_BUILD),
    Play(authority.SETTLE_WAIT, 3, "settle a wait",
         when="words that match exactly one card; a circle a rule breaks; a person who may "
              "decide said it in a comment",
         check="the start door no longer holds the card",
         undo="the card's waits are written back as they were", spends=NOTHING),
    Play(authority.FILE_PART, 3, "file a missing part",
         when="a part of an accepted requirement recorded with no card",
         check="the card exists and carries the part",
         undo="the filed card is withdrawn", spends=A_READ),
    Play(authority.FREE_BRANCH, 3, "free the branch",
         when="a branch held by a workspace the factory itself left behind",
         check="the job starts", undo="nothing of a person's is touched; the workspace was the "
                                      "factory's own", spends=NOTHING),
    Play(authority.REBASE, 4, "rebase and resolve",
         when="a pull request behind its base with a textual conflict",
         check="the pull request is mergeable and its checks pass",
         undo="the branch is reset to the commit before the rebase", spends=A_BUILD),
    Play(authority.MERGE, 5, "merge",
         when="the merge policy is automatic, the checks are green, the independent review "
              "passed, and no business hold is left",
         check="the pull request is merged and the trunk stays green",
         undo="the merge is reverted (`revert_merge`)", spends=NOTHING),
    Play(authority.REVERT_MERGE, 5, "revert a merge",
         when="a merge of the factory's own turned the trunk red, the red run contains it and "
              "the run before it was green",
         check="the trunk is green again; the card goes back to be corrected",
         undo="the revert is reverted", spends=NOTHING),
    Play(authority.NAME_REPEATING_CAUSE, 5, "name a cause that repeats",
         when="the same passing failure seen a third time across cards within a week",
         check="one notice or one fix card for the cause exists",
         undo="the notice or card is withdrawn", spends=NOTHING),
)}


def play(name: str) -> Play | None:
    return PLAYS.get(str(name or ""))


# ── the platform's checks of a lot-2 play: preconditions, the act, the objective check ────────────

#: How long a parked job must have stood still before it is "a job that has not moved" — an hour:
#: a park younger than that is somebody's to answer, and the factory's own retries run inside it.
STILL_HOURS = 1.0

#: HOW A PRECONDITION SAYS "NOT YET" rather than "no": the stop is the Tech Lead's still, and is
#: read again on the next round — never escalated to a person for being young.
NOT_YET = "not yet: "

#: What a read the factory makes says when it gave no verdict (`Stop.facts["reading"]`).
NO_VERDICT_READINGS = frozenset({"judged-nothing", "diff-unreadable", "floor-unreadable",
                                 "no-verdict"})


def _f(facts: Mapping[str, object], name: str, default=None):
    return facts.get(name, default) if isinstance(facts, Mapping) else default


def precondition(name: str, stop: stops.Stop, facts: Mapping[str, object]) -> str:
    """"" when the play's precondition holds on `stop` as read now (`facts`), else WHY NOT, in plain
    words for the record and the report. Facts first, the stop's words only through the rules.
    A play this build does not run has no precondition that holds."""
    found = play(name)
    if found is None:
        return f"there is no play called {name!r}"
    if not found.built:
        return (f"the right play is to {found.title}, which this factory does not run yet "
                f"(lot {found.lot})")
    if name == authority.CHECK_DELIVERY:
        if _f(facts, "merged") is False:
            return "the change is not merged, so there is no deploy to read"
        # A NOTICE THAT NAMES A DEPLOY IS ENOUGH TO READ IT AGAIN: the act itself asks the forge
        # whether the change merged and refuses one that did not, and reading spends nothing
        if stop.where not in (stops.DEPLOY_RED, stops.DEPLOY_UNCONFIRMED) \
                and not _f(facts, "merged") and not stops.names_a_deploy(stop):
            return "nothing says the change merged, so there is no deploy to read"
        return ""
    if name == authority.READ_AGAIN:
        if _f(facts, "pr_open") is False:
            return "the pull request is not open, so there is nothing to read again"
        reading = str(_f(facts, "reading") or "")
        if stop.where != stops.READ_FAILED and reading not in NO_VERDICT_READINGS:
            return "the read gave a verdict; reading it again would only spend a pass"
        return ""
    if name in (authority.RUN_PIPELINE_AGAIN, authority.RESTART_JOB):
        cause = stops.passing(stop)
        if name == authority.RUN_PIPELINE_AGAIN and not cause:
            return ("nothing in what was read says the cause passes (a network drop, a busy "
                    "agent, a timeout); running the pipeline again would fail the same way")
        # TIME FIRST: a job that has not been still for long, or that the engine itself resumes,
        # is not yet anybody's — neither the Tech Lead's to start nor a person's to be told of
        if _f(facts, "wakes_at"):
            return f"{NOT_YET}the job resumes by itself at its own time"
        still = _f(facts, "hours_still")
        if name == authority.RESTART_JOB and isinstance(still, int | float) \
                and still < STILL_HOURS:
            return (f"{NOT_YET}the job has been still {still:.1f} h; a job is stuck when it has "
                    f"not moved for {STILL_HOURS:.0f} h")
        if _f(facts, "parked") is not True:
            return ("the job is not parked, and the catalogue has no act that starts a running "
                    "job again without crossing the start check: a person stops it and starts it")
        if name == authority.RESTART_JOB:
            if not cause and stop.where != stops.STUCK:
                return ("nothing in what was read says the cause passes, so starting it again "
                        "would stop it the same way")
        return ""
    return f"the play {name!r} has no precondition in this build"


def calls(name: str, stop: stops.Stop) -> list[tuple[str, dict]]:
    """The catalogue rows the play calls on `stop`, in order, each with its parameters. The card is
    ALWAYS the stop's own: no argument from what was read reaches an act."""
    if name == authority.CHECK_DELIVERY:
        return [("recheck", {"issue": stop.card})]
    if name == authority.READ_AGAIN:
        return [("review", {"issue": stop.card})]
    if name in (authority.RUN_PIPELINE_AGAIN, authority.RESTART_JOB):
        return [("resume", {"issue": stop.card})]
    return []


def verify(name: str, *, facts: Mapping[str, object], acted_at: str,
           outcome: Mapping[str, object] | None = None) -> str:
    """THE OBJECTIVE CHECK: `resolved`, `failed`, or `pending` while it has not answered — from the
    act's own outcome when it answered at once, else from the facts read NOW. Never from what the
    diagnosis believed.

        check a delivery again   a green run contains the merge: the recheck delivered it, or
                                 the card reads delivered
        run a read again         the read returns a verdict
        run the pipeline again   the run is green: the job moved on and did not stop again
        start a stuck job again  the job moves

    A STOP THAT CAME BACK AFTER THE PLAY ACTED IS A FAILED PLAY: `stopped_since` later than the act
    is the job stopped again, on the same evidence (the loop only verifies a pending try of the
    same stop)."""
    data = outcome or {}
    if name == authority.CHECK_DELIVERY:
        if data.get("delivered") or _f(facts, "delivered"):
            return account.RESOLVED
        if _f(facts, "deploy_red_after") and str(_f(facts, "deploy_red_after")) > acted_at:
            return account.FAILED
        return account.PENDING
    if name == authority.READ_AGAIN:
        if str(_f(facts, "reading") or "") == "verdict":
            return account.RESOLVED
        if str(_f(facts, "reading") or "") in NO_VERDICT_READINGS \
                and str(_f(facts, "read_at") or "") > acted_at:
            return account.FAILED
        return account.PENDING
    if name in (authority.RUN_PIPELINE_AGAIN, authority.RESTART_JOB):
        since = str(_f(facts, "stopped_since") or "")
        if _f(facts, "parked") and since and since > acted_at:
            return account.FAILED
        if _f(facts, "run_green") or _f(facts, "moved") or _f(facts, "parked") is False:
            return account.RESOLVED
        return account.PENDING
    return account.FAILED


#: The second play a stop may get when its first did not resolve it — two per stop at most. Only
#: where the second answers something the first did not: a deploy read again and still red, on a
#: passing cause, is a pipeline to run again. Never the same play again: that is the same thing
#: twice on the same evidence, which the loop refuses.
SECOND = {
    authority.CHECK_DELIVERY: authority.RUN_PIPELINE_AGAIN,
}


__all__ = ["A_BUILD", "A_READ", "NEVER", "NOTHING", "NOT_YET", "NO_VERDICT_READINGS", "PLAYS",
           "Play",
           "SECOND", "SPENDS", "STILL_HOURS", "calls", "play", "precondition", "verify"]
