"""The requester's reading of a card's life — seven steps, read from its record (ADR-0055 D12,
#448 slice 6).

THE RECORD SAYS WHAT HAPPENED; THE PERSON WHO ASKED FOLLOWS SEVEN STEPS OF IT. A card's record is
every transition in order (`record.History`): filed, queued, a pull request, a pass, a merge, a
stage, a delivery, and the moves of the operator's columns between them. The person who asked for
the card follows only what is theirs to know — the change is ready to try, it is being adjusted,
they accepted it, it went in, it is on a stage, it was released, it is delivered — and before this
each surface derived that from comments, columns and journal lines, which disagreed.

PURE, AS THE TABLES ARE: no clock, no store, no tracker. Handed a card's history, `step` answers
the step the card is at and the steps it walked, in order; nothing else decides which transition
is which step.

    preview ready   a pull request a person decides (`pr_opened` with `needs_person`), and every
                    pass a person asked for, ready to try again (`adjusted`)
    adjusting       a pass sent back (`resumed`), and a "not yet" at a stage whose words become
                    the next pass (`stage_rejected`) — never a park sent back to work (`resumed`
                    with `gate: park`, #482), which leaves the card where its park left it
    accepted        the requester's "that's it" (`accepted`)
    merged          the change went in (`merged`)
    in staging      on a stage, before it reaches everyone (`staged`)
    released        the yes that put it in front of everyone (`released`)
    delivered       the last declared stage reached (`delivered`, or a close as delivered)

A CARD WHOSE WORK ENDED ANY OTHER WAY IS AT NO STEP: sent back to the backlog, taken off the
table, reopened, refused, parked — the steps are the loop's, and that card left it. A transition
that moves nothing of the loop (a filing, a queueing, an edit, a promise, a question) leaves the
card at the step it was at.

AND TWO QUESTIONS A PERSON'S ACT ASKS OF THE SAME RECORD (#979), pure like `step`: whether the
card's pull request merged (`its_pull_request_merged`, which a close asks before it records the
card as not delivered), and whether the watched deploy that was the card's last stage held it in
Needs Action and nothing has moved it since (`held_by_its_deploy`, which the one move into Done a
person makes asks).
"""

from __future__ import annotations

from dataclasses import dataclass

from beeverforge.lifecycle.table import MOVES_NOTHING

PREVIEW_READY = "preview ready"
ADJUSTING = "adjusting"
ACCEPTED = "accepted"
MERGED = "merged"
IN_STAGING = "in staging"
RELEASED = "released"
DELIVERED = "delivered"

#: The seven steps, in the order a card that goes the whole way walks them first.
STEPS: tuple[str, ...] = (PREVIEW_READY, ADJUSTING, ACCEPTED, MERGED, IN_STAGING, RELEASED,
                          DELIVERED)

#: The step each event of the loop is, where it is one regardless of its facts.
_BY_EVENT: dict[str, str] = {
    "adjusted": PREVIEW_READY,
    "resumed": ADJUSTING,
    "stage_rejected": ADJUSTING,
    "accepted": ACCEPTED,
    "merged": MERGED,
    "staged": IN_STAGING,
    "released": RELEASED,
    "delivered": DELIVERED,
}

#: The events that take a card out of the loop: its work ended, and no step is its.
_OUT_OF_THE_LOOP = frozenset({"discarded", "skipped", "stopped", "withdrawn", "removed",
                              "reopened", "refused", "parked"})


@dataclass(frozen=True)
class Reading:
    """Where the card is in its requester's loop (`now`, `""` at no step) and the steps it walked,
    each once where it was walked again straight after (`walked`)."""

    now: str = ""
    walked: tuple[str, ...] = ()


def step_of(event: str, facts: dict | None = None) -> str | None:
    """The step one transition is — `""` when it takes the card out of the loop, `None` when it
    leaves the card at the step it was at."""
    facts = facts or {}
    if event in _BY_EVENT:
        return _loop_step(event, facts)
    if event == "pr_opened":
        # A PERSON DECIDES IT: the change is theirs to try. An armed merge waits on a build
        return PREVIEW_READY if facts.get("needs_person") else None
    if event == "closed":
        return DELIVERED if facts.get("delivered") else ""
    if event in _OUT_OF_THE_LOOP:
        return ""
    return None


def _loop_step(event: str, facts: dict) -> str | None:
    """The step an event of the loop is — `None` for a park sent back to work (#482), which is not
    a pass of the requester's loop: the park took the card out of it, and the work restarting does
    not put it back."""
    if event == "resumed" and facts.get("gate") == "park":
        return None
    return _BY_EVENT[event]


def step(history) -> Reading:
    """The step `history`'s card is at, and the steps it walked — read from its rows alone."""
    now = ""
    walked: list[str] = []
    for row in getattr(history, "rows", ()) or ():
        said = step_of(str(getattr(row, "event", "") or ""), dict(getattr(row, "facts", {}) or {}))
        if said is None:
            continue
        now = said
        if said and (not walked or walked[-1] != said):
            walked.append(said)
    return Reading(now=now, walked=tuple(walked))


# ── what a merge left, read from the record (#979) ─────────────────────────────────────────────
#
# A MERGED CARD COULD BE RECORDED AS WITHDRAWN, AND A LIVE ONE NEVER DELIVERED. A project whose
# watched deploy is the card's last stage holds the card in Needs Action when that deploy fails or
# is never seen to finish (`DeployWatchWorkflow._the_last_stage`). Its change is merged and may be
# live all the same — measured on 2026-12-07: a start check that gave up during the platform's
# restart, and a CI trigger that never fired for the merge commit. A close then read only the
# column, and Needs Action is not finished, so the card was recorded as "should not be on my
# board" and its requester told it would not be built; and no act of a person could deliver it.
# Both questions are answered here, from the record alone, because the column cannot tell a merged
# card from one under review or parked before its merge (`table.READ_FROM_THE_RECORD`).

#: Who the record says settled a card from the durable workflow — the job's settle at the merge and
#: the deploy watch's settle at the last stage (`activities.settle_ticket`), never a box's hand-back
#: (`handed_back.BY`) and never a person.
BY_THE_WORKFLOW = "the workflow"

#: The transitions that say which pull request a card is on: a change opened, a change merged, and
#: the card's life started again after a close. The newest of them answers.
_WHICH_CHANGE = frozenset({"pr_opened", "merged", "reopened"})


def its_pull_request_merged(history) -> bool:
    """Whether the card's LATEST pull request merged, read from its record alone: the newest of its
    `pr_opened`, `merged` and `reopened` transitions is a `merged`.

    A later pull request that has not merged — a pass sent back from the last gate opens one — is
    the card's change now, and a card reopened after a close is a card whose work starts again. A
    park, a stage, a re-queue or a "not yet" after the merge changes nothing: the change is on the
    base whatever the card waits on. A card with no record says False, which a caller reads as "the
    record does not say so", never as "it did not merge"."""
    for row in reversed(getattr(history, "rows", ()) or ()):
        event = str(getattr(row, "event", "") or "")
        if event in _WHICH_CHANGE:
            return event == "merged"
    return False


def _a_telling(row) -> bool:
    """The job's telling that its pull request merged (`tell_the_requester_it_merged`): a `merged`
    that writes no column (`table.consequences`), and may be recorded before or after the deploy
    watch's settle — so it stands for where the card is in neither order."""
    return (str(getattr(row, "event", "") or "") == "merged"
            and "stages_follow" in dict(getattr(row, "facts", {}) or {}))


def _settled(row, event: str, job_state: str) -> bool:
    """Whether `row` is the workflow's settle of the card as `event`, from the job state it named
    (`settle_ticket`'s facts)."""
    facts = dict(getattr(row, "facts", {}) or {})
    return (str(getattr(row, "event", "") or "") == event
            and str(getattr(row, "by", "") or "") == BY_THE_WORKFLOW
            and str(facts.get("job_state") or "") == job_state)


def held_by_its_deploy(history) -> bool:
    """Whether the card is where its watched deploy left it, and that deploy was its LAST stage:
    the record's latest move is the watch's park (`parked`, `on_hold`, by the workflow) and the
    move before it is the job's settle at the merge (`merged`, by the workflow), which the job
    writes only when the watched deploy is the last stage the project declares (`deploy_is_last`).

    THE JOB'S TELLING IS STEPPED OVER: it writes no column, and it lands before or after the watch's
    park depending on which workflow the engine runs first. A promise moves nothing either
    (`MOVES_NOTHING`). Anything else since the park — a re-queue, a stop, a move made on the
    vendor's own screen, a delivery — means the card is no longer held there, and so does a merge
    that was not the job's settle: a box's own merge, or a promotion chain's, whose last stage is a
    production gate a person releases (`released`), never this."""
    moves = [row for row in getattr(history, "rows", ()) or ()
             if str(getattr(row, "event", "") or "") not in MOVES_NOTHING and not _a_telling(row)]
    if len(moves) < 2:
        return False
    merge, park = moves[-2], moves[-1]
    return _settled(merge, "merged", "merged") and _settled(park, "parked", "on_hold")
