"""WHAT A STOP IS: one registry of the kinds, and the entry a job that stopped carries (#1285).

A stop used to be a sentence, and whoever had to act on it read the sentence back: a check a team
called "rate-limit tests" was taken for a service out of breath. The place that stops a job knows
what happened, so it says it as data, beside the sentence people read.

`KINDS` is the registry: each kind with what happened, who acts on it first, what the factory may
try by itself, what becomes of the job's place in the lane, and how the job goes on. `Stop` is the
entry: the kind's code, its cause as data, and what was already tried. The sentence is no part of
it, and nothing here is said to a person.

A RESULT FROM BEFORE THIS CARRIES NO STOP, and its words are read as they always were
(`techlead/classify.py`). An unknown code (a newer box beside an older worker) is read that way too.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from pydantic import BaseModel, Field, ValidationError

# ── who acts first, once what the factory may try by itself is over ─────────────────────────────

FACTORY, TECH_LEAD, PERSON, OPERATORS = "factory", "tech_lead", "person", "operators"
WHO = (FACTORY, TECH_LEAD, PERSON, OPERATORS)

# ── what the factory may try by itself before that ──────────────────────────────────────────────

NOTHING = "nothing"
#: the same run once more, ten minutes later
ONCE = "once"
#: the same, only where it goes on from what this run wrote
ONCE_FROM_THE_WORK = "once_from_the_work"
#: it passes by itself: waited out and run again, a few times
WAIT_AND_AGAIN = "wait_and_again"
#: as long as it takes
UNTIL_IT_PASSES = "until_it_passes"
#: what the tool that failed said decides (`Stop.cause`)
BY_ITS_CAUSE = "by_its_cause"
TRIES = (NOTHING, ONCE, ONCE_FROM_THE_WORK, WAIT_AND_AGAIN, UNTIL_IT_PASSES, BY_ITS_CAUSE)

# ── the job's place in the lane (ADR-0065) ──────────────────────────────────────────────────────

KEPT, KEPT_UNTIL_SOMEBODY_IS_ASKED, GIVEN_UP, ENDED = (
    "kept", "kept_until_somebody_is_asked", "given_up", "ended")

# ── how the job goes on ─────────────────────────────────────────────────────────────────────────

#: nobody has to do anything
BY_ITSELF = "by_itself"
#: somebody says `resume`, and it runs again as it is
RESUME = "resume"
#: something outside the card is put right first, then `resume`
MEND_THEN_RESUME = "mend_then_resume"
#: the question it asks is answered
ANSWER = "answer"
#: the card is rewritten or split, and taken again from the queue
REFINE = "refine"
#: the pull request is settled on the forge, merged, or sent back for another pass
THE_PULL_REQUEST = "the_pull_request"
#: the release is approved
APPROVE = "approve"
#: the job is over: the card is queued again if it is still wanted
QUEUE_AGAIN = "queue_again"
WAYS_ON = (BY_ITSELF, RESUME, MEND_THEN_RESUME, ANSWER, REFINE, THE_PULL_REQUEST, APPROVE,
           QUEUE_AGAIN)

#: The class of a kind whose cause is what a tool said: read once, where the stop is made
#: (`techlead.classify.typed`), and carried on the stop.
AS_SAID = "as_said"

#: What `Stop.data` may hold, and what `Stop.tried` may count.
DATA = frozenset({"base", "branch", "check", "command", "commit", "criterion", "exit",
                  "file", "limit", "pull_request", "question", "run", "stage", "step", "value",
                  "was"})
TRIED = frozenset({"auto_resume", "pass", "read", "repair", "run_again", "update", "wait"})
#: The most of one value a stop carries.
CHARS = 300


@dataclass(frozen=True)
class Kind:
    """One kind of stop. `cause` is the class the remedies go by, in `techlead/classify.py`'s words:
    `unknown` is a kind whose remedy tells people that the cause was not identified."""

    code: str
    what: str
    first: str
    goes_on: str
    cause: str = "unknown"
    may_try: str = ONCE
    #: the job does not wait: it is over
    ends: bool = False
    #: where it failed, when that decides what a second run costs: "agent" | "setup"
    stage: str = ""
    #: the remedy's own phrase and its reason, where the class's are not the ones
    detail: str = ""
    why: str = ""

    @property
    def lane(self) -> str:
        if self.ends:
            return ENDED
        if self.may_try == UNTIL_IT_PASSES:
            return KEPT
        return GIVEN_UP if self.may_try == NOTHING else KEPT_UNTIL_SOMEBODY_IS_ASKED


KINDS: dict[str, Kind] = {}


def _kind(code: str, what: str, first: str, goes_on: str, **rest) -> str:
    KINDS[code] = Kind(code, what, first, goes_on, **rest)
    return code


# ── before any work ─────────────────────────────────────────────────────────────────────────────

NOT_CHECKED = _kind("not-checked", "the card reached its job without the check made at the door",
                    FACTORY, BY_ITSELF, may_try=NOTHING, ends=True)
NOT_READY = _kind("not-ready", "the check at the start found that the card cannot start",
                  PERSON, REFINE, may_try=NOTHING, ends=True)
WAITS_FOR_A_CARD = _kind("waits-for-a-card", "the card waits for a card not delivered yet",
                         FACTORY, BY_ITSELF, may_try=NOTHING, ends=True)
WAITS_UNDECIDED = _kind("waits-undecided", "nobody could decide what the card waits for",
                        TECH_LEAD, BY_ITSELF, may_try=NOTHING, ends=True)
ASKED_FIRST = _kind("asked-first", "a question was asked before the work starts",
                    PERSON, ANSWER, may_try=NOTHING, ends=True)
NOT_SIZED = _kind("not-sized", "the card could not be sized as it is written",
                  PERSON, REFINE, cause="requirement", may_try=NOTHING, ends=True)
SPLIT_FAILED = _kind("split-failed", "the card is too large, and splitting it by itself failed",
                     TECH_LEAD, REFINE, cause="requirement", may_try=NOTHING, ends=True)
REQUIRED_GATE_MISSING = _kind(
    "required-gate-missing", "the project runs no validation of a kind the floor requires",
    OPERATORS, MEND_THEN_RESUME)
PROFILE_UNREAD = _kind("profile-unread", "the profile the manifest names does not resolve",
                       OPERATORS, MEND_THEN_RESUME)
PROFILE_GATE_MISSING = _kind("profile-gate-missing",
                             "the project's profile asks for a gate that nothing defines",
                             OPERATORS, MEND_THEN_RESUME)
PROMPT_BUDGET_UNREAD = _kind("prompt-budget-unread",
                             "the deployment's prompt budget is not a number",
                             OPERATORS, MEND_THEN_RESUME)
OPEN_CHANGE_UNREAD = _kind("open-change-unread",
                           "the forge did not say whether the card has an open pull request",
                           OPERATORS, RESUME, cause=AS_SAID, may_try=BY_ITS_CAUSE)
NOT_A_SPEC = _kind("not-a-spec", "the card does not read as something that can be built",
                   PERSON, REFINE, cause="requirement", may_try=NOTHING, ends=True)

# ── the workspace ───────────────────────────────────────────────────────────────────────────────

BRANCH_HELD = _kind("branch-held", "the card's branch is checked out in another working tree",
                    TECH_LEAD, MEND_THEN_RESUME, cause="tree", why="why.tree-held")
BOX_HOST_SILENT = _kind("box-host-silent", "the host that starts the box did not answer in time",
                        OPERATORS, RESUME)
WORKSPACE_UNPREPARED = _kind("workspace-unprepared", "the project's setup commands failed",
                             OPERATORS, MEND_THEN_RESUME, cause=AS_SAID, may_try=BY_ITS_CAUSE)
DELIVERY_UNDECIDED = _kind(
    "delivery-undecided", "what the card delivers could not be decided: the product's context "
    "repository could not be read", OPERATORS, MEND_THEN_RESUME, cause="environment")
WORKSPACE_UNREAD = _kind("workspace-unread", "git could not be asked about the workspace",
                         OPERATORS, MEND_THEN_RESUME, cause="environment")

# ── the plan ────────────────────────────────────────────────────────────────────────────────────

PLANNER_BROKE_THE_WORKSPACE = _kind(
    "planner-broke-the-workspace", "the workspace could not be read after the planner's pass",
    OPERATORS, MEND_THEN_RESUME)
PLANNER_WROTE = _kind("planner-wrote", "the planner wrote to the workspace it may only read",
                      OPERATORS, MEND_THEN_RESUME)
PLANNER_OVER_TIME = _kind("planner-over-time", "the planner was ended at its time limit",
                          OPERATORS, RESUME)
PLANNER_GAVE_NO_OPTION = _kind("planner-gave-no-option",
                               "the planner was blocked and proposed no way on",
                               PERSON, REFINE, cause="requirement", may_try=NOTHING, ends=True)
TOO_LARGE = _kind("too-large", "the card is more than one change", PERSON, REFINE,
                  cause="requirement", may_try=NOTHING, ends=True)
DECISION_NEEDED = _kind("decision-needed", "the work needs a decision, and the options are given",
                        PERSON, ANSWER, cause="requirement", may_try=NOTHING)

# ── the build ───────────────────────────────────────────────────────────────────────────────────

USAGE_LIMIT = _kind("usage-limit", "the model's usage limit was reached", FACTORY, BY_ITSELF,
                    cause="transient", detail="throttled", may_try=UNTIL_IT_PASSES)
LIMIT_OUTLASTED = _kind("limit-outlasted", "the usage limit did not clear while it was waited for",
                        OPERATORS, RESUME, cause="transient", detail="throttled",
                        may_try=NOTHING)
AGENT_REFUSED = _kind("agent-refused", "the model's service refused the factory's credential",
                      OPERATORS, MEND_THEN_RESUME)
AGENT_STOPPED = _kind("agent-stopped", "the agent stopped before it finished", TECH_LEAD, RESUME,
                      cause=AS_SAID, may_try=BY_ITS_CAUSE, stage="agent")
AGENT_STILL_RUNNING = _kind("agent-still-running",
                            "a pass returned, and what it had started could not be ended",
                            OPERATORS, MEND_THEN_RESUME, cause="environment", may_try=NOTHING)
EFFORT_SPENT = _kind("effort-spent", "the card used all the turns it may", TECH_LEAD,
                     MEND_THEN_RESUME, cause="requirement", detail="ticket-too-big",
                     may_try=NOTHING)
COST_CEILING = _kind("cost-ceiling", "the card reached the most it may cost", TECH_LEAD,
                     MEND_THEN_RESUME, cause="requirement", detail="ticket-too-big",
                     may_try=NOTHING)
NOTHING_CHANGED = _kind("nothing-changed", "the run changed nothing, and gave no reason",
                        PERSON, REFINE, cause="requirement", may_try=NOTHING, ends=True)
MATERIAL_MISSING = _kind("material-missing", "the builder said what the card does not give it",
                         PERSON, REFINE, cause="requirement", may_try=NOTHING, ends=True)
PRODUCT_DOCUMENTS_UNREAD = _kind(
    "product-documents-unread", "the run was not lent the product's documents, so nobody can tell "
    "whether the card lacks anything", OPERATORS, MEND_THEN_RESUME, cause="environment")
SCOPE_TOO_WIDE = _kind("scope-too-wide", "the change is wider than the project lets one card be",
                       PERSON, REFINE, cause="requirement", may_try=NOTHING, ends=True)

# ── the gates ───────────────────────────────────────────────────────────────────────────────────

GATES_RED = _kind("gates-red", "the project's gates are red after the repairs", TECH_LEAD, RESUME,
                  cause="code", may_try=ONCE_FROM_THE_WORK)
GATE_DID_NOT_RUN = _kind("gate-did-not-run", "a gate's command is missing where the gates run",
                         OPERATORS, MEND_THEN_RESUME, cause=AS_SAID, may_try=BY_ITS_CAUSE)
GATE_OUT_OF_TIME = _kind(
    "gate-out-of-time", "a gate reached its time without saying what it found, and a repair did "
    "not change that", TECH_LEAD, MEND_THEN_RESUME, cause="project", may_try=NOTHING)
SECRET_ON_THE_FORGE = _kind("secret-on-the-forge", "a secret is in commits the forge already has",
                            OPERATORS, MEND_THEN_RESUME, cause="gate", may_try=NOTHING)
SECRET_IN_THE_COMMITS = _kind(
    "secret-in-the-commits", "a secret is in the commits, so they were not pushed", TECH_LEAD,
    RESUME)
PASS_BROKE_A_GATE = _kind("pass-broke-a-gate", "a pass that mended one thing turned a gate red",
                          TECH_LEAD, RESUME)
NEEDS_A_WORKFLOW_CHANGE = _kind(
    "needs-a-workflow-change", "the card needs a pipeline file changed, which the factory may not "
    "push", OPERATORS, MEND_THEN_RESUME, cause="requirement", may_try=NOTHING)

# ── the review, the knowledge and the documents ─────────────────────────────────────────────────

REVIEW_UNFINISHED = _kind("review-unfinished", "the independent review judged nothing", TECH_LEAD,
                          RESUME, cause=AS_SAID, may_try=BY_ITS_CAUSE)
AREA_UNKNOWN = _kind("area-unknown", "nobody wrote what the code the change touches does", PERSON,
                     ANSWER)
DOCUMENTS_NOT_CARRIED = _kind("documents-not-carried",
                              "the documents the card delivers are too many, too large or no prose",
                              TECH_LEAD, RESUME)
DOCUMENT_NOT_WRITTEN = _kind("document-not-written", "a card that delivers a document wrote none",
                             TECH_LEAD, RESUME)
DOCUMENT_OUT_OF_PLACE = _kind("document-out-of-place",
                              "a document was written where the product keeps none", TECH_LEAD,
                              RESUME)
DOCUMENTS_UNPROVEN = _kind("documents-unproven",
                           "nothing found that the documents meet every criterion", TECH_LEAD,
                           RESUME)
DOCUMENTS_UNFILED = _kind("documents-unfiled", "the context repository did not take the documents",
                          OPERATORS, RESUME, cause="environment")

# ── the push, the rebase and the merge ──────────────────────────────────────────────────────────

BRANCH_MOVED = _kind("branch-moved", "the branch on the forge has commits this run did not start "
                     "from", TECH_LEAD, RESUME)
MERGE_SET_BY_SOMEBODY = _kind("merge-set-by-somebody",
                              "somebody set the pull request to merge by itself, so nothing is "
                              "pushed to it", PERSON, THE_PULL_REQUEST, why="why.gate")
PUSH_HELD_BACK = _kind("push-held-back", "nobody could tell that a push would not be merged unread",
                       TECH_LEAD, RESUME, cause=AS_SAID, may_try=BY_ITS_CAUSE)
REBASE_FAILED = _kind("rebase-failed", "the branch could not be brought onto its base", TECH_LEAD,
                      RESUME, cause=AS_SAID, may_try=BY_ITS_CAUSE)
CONFLICT = _kind("conflict", "the change and its base changed the same lines", TECH_LEAD,
                 THE_PULL_REQUEST, cause="code", may_try=ONCE_FROM_THE_WORK, why="why.conflict")
CONFLICT_WHILE_IT_WAITED = _kind(
    "conflict-while-it-waited", "the base moved onto the lines of a pull request that waits",
    TECH_LEAD, THE_PULL_REQUEST, cause=AS_SAID, may_try=BY_ITS_CAUSE)
RED_ON_THE_NEW_BASE = _kind("red-on-the-new-base", "the gates turned red once the base came in",
                            TECH_LEAD, RESUME, cause="code", may_try=ONCE_FROM_THE_WORK)
MERGE_REFUSED = _kind("merge-refused", "the forge refused the merge", TECH_LEAD, THE_PULL_REQUEST,
                      cause=AS_SAID, may_try=BY_ITS_CAUSE)

# ── an open pull request ────────────────────────────────────────────────────────────────────────

CHECKS_UNREAD = _kind("checks-unread", "the pull request's checks could not be read", OPERATORS,
                      RESUME, cause=AS_SAID, may_try=BY_ITS_CAUSE)
CHECKS_RED = _kind("checks-red", "the pull request's checks are red after the repairs", TECH_LEAD,
                   RESUME, cause="code", may_try=ONCE_FROM_THE_WORK)
CHECK_NO_PASS_SETTLES = _kind("check-no-pass-settles",
                              "a check blocks the merge and no change to this code settles it",
                              PERSON, THE_PULL_REQUEST, cause="gate", may_try=NOTHING)
NO_LOG_TO_ACT_ON = _kind("no-log-to-act-on", "a repair was asked for and no failing log was found",
                         TECH_LEAD, RESUME)
NO_COMMENT_TO_ACT_ON = _kind("no-comment-to-act-on",
                             "a correction was asked for and no open comment was found", PERSON,
                             THE_PULL_REQUEST)
SUPPRESSION_ADDED = _kind("suppression-added", "a repair silenced a check instead of mending it",
                          TECH_LEAD, THE_PULL_REQUEST, cause="code", may_try=ONCE_FROM_THE_WORK)
CHECKS_WEAKENED = _kind("checks-weakened", "a repair loosened what checks the change", TECH_LEAD,
                        THE_PULL_REQUEST)
CORRECTION_RED = _kind("correction-red", "the correction somebody asked for fails the gates",
                       TECH_LEAD, THE_PULL_REQUEST)
MERGE_HELD_BY_A_CHECK = _kind("merge-held-by-a-check",
                              "a check that only a person settles holds the merge, and it is asked",
                              PERSON, ANSWER, may_try=NOTHING)
BEHIND_ITS_BASE = _kind("behind-its-base", "the base moves faster than the pull request lands",
                        TECH_LEAD, ANSWER, may_try=NOTHING)
FORGE_WILL_NOT_MERGE = _kind("forge-will-not-merge",
                             "the forge says the pull request cannot merge as it stands", TECH_LEAD,
                             ANSWER, may_try=NOTHING)
NOT_MERGED_IN_TIME = _kind("not-merged-in-time", "nobody merged the pull request in its time",
                           PERSON, THE_PULL_REQUEST, cause="requirement", detail="undecided-pr",
                           may_try=NOTHING)

# ── the job itself ──────────────────────────────────────────────────────────────────────────────

JOB_FAILED = _kind("job-failed", "the job's own code raised, every retry spent", TECH_LEAD, RESUME,
                   cause=AS_SAID, may_try=BY_ITS_CAUSE)
BOX_FAILED = _kind("box-failed", "the box raised before the job could end", TECH_LEAD, RESUME,
                   cause=AS_SAID, may_try=BY_ITS_CAUSE, stage="setup")
WORKER_LOST = _kind("worker-lost", "the worker running the job went away twice in a row", OPERATORS,
                    MEND_THEN_RESUME, cause="environment", may_try=NOTHING)
PASS_OVER_TIME = _kind("pass-over-time", "the agent's pass was ended at its time limit", TECH_LEAD,
                       RESUME, may_try=NOTHING)
MERGE_UNANSWERED = _kind("merge-unanswered", "the job's time ended while its pull request waited",
                         PERSON, THE_PULL_REQUEST, may_try=NOTHING, ends=True)
NO_PLACE_IN_TIME = _kind("no-place-in-time", "the job's time ended while it waited for a place",
                         PERSON, QUEUE_AGAIN, may_try=NOTHING, ends=True)
CLOSED_OUTSIDE = _kind("closed-outside", "somebody closed the pull request without merging it",
                       PERSON, QUEUE_AGAIN, may_try=NOTHING, ends=True)
SET_ASIDE = _kind("set-aside", "somebody set the card aside", PERSON, QUEUE_AGAIN,
                  may_try=NOTHING, ends=True)

# ── an end-to-end run, and after the merge ──────────────────────────────────────────────────────

END_TO_END_NOT_STARTED = _kind("end-to-end-not-started", "the end-to-end run could not be started",
                               OPERATORS, RESUME, cause=AS_SAID, may_try=BY_ITS_CAUSE)
END_TO_END_UNREAD = _kind("end-to-end-unread", "the end-to-end run could not be read", OPERATORS,
                          RESUME, cause=AS_SAID, may_try=BY_ITS_CAUSE)
END_TO_END_LATE = _kind("end-to-end-late", "the end-to-end run did not end while it was watched",
                        TECH_LEAD, RESUME, cause="transient", detail="race",
                        may_try=WAIT_AND_AGAIN)
END_TO_END_RED = _kind("end-to-end-red", "the end-to-end run is red", TECH_LEAD, RESUME,
                       cause="code", may_try=ONCE_FROM_THE_WORK)
STAGE_UNVERIFIED = _kind("stage-unverified", "a stage did not verify after its deploy", TECH_LEAD,
                         QUEUE_AGAIN, may_try=NOTHING, ends=True)
RELEASE_NEEDS_APPROVAL = _kind("release-needs-approval", "the release waits to be approved",
                               PERSON, APPROVE, may_try=NOTHING)
RELEASE_UNANSWERED = _kind("release-unanswered", "nobody approved the release in its time", PERSON,
                           APPROVE, may_try=NOTHING, ends=True)
RELEASE_TAKEN_BACK = _kind("release-taken-back",
                           "production did not verify, and the release was rolled back", OPERATORS,
                           QUEUE_AGAIN, may_try=NOTHING, ends=True)


# ── the entry a job carries ─────────────────────────────────────────────────────────────────────

class Stop(BaseModel):
    """One stop: its kind's code, its cause as data, and what was tried before it."""

    code: str
    data: dict[str, str] = Field(default_factory=dict)
    tried: dict[str, int] = Field(default_factory=dict)
    #: What the tool that failed said, read once into the classifier's words: for a kind whose
    #: cause is `AS_SAID`, and "" for every other.
    cause: str = ""
    detail: str = ""
    stage: str = ""
    retry_after: int | None = None
    #: the tool said that its own tries are spent
    spent: bool = False


def of(code: str, *, tried: Mapping[str, int] | None = None, **data: object) -> Stop:
    """The entry for a stop of the kind `code`. What is empty is left out, and a long value is cut:
    a stop rides in the job's history, and its place is never the one that fails."""
    return Stop(code=code, tried={k: int(n) for k, n in (tried or {}).items() if n},
                data={k: said for k, v in data.items() if (said := _in_a_line(v))})


def _in_a_line(value: object) -> str:
    if isinstance(value, Iterable) and not isinstance(value, str | bytes | Mapping):
        value = ", ".join(str(v) for v in value)
    said = " ".join(("" if value is None else str(value)).split())
    return said if len(said) <= CHARS else said[:CHARS - 1] + "…"


def kind_of(stop: object) -> Kind | None:
    """The registry's row for `stop` (an entry, or a code), None for one it does not know."""
    code = stop.code if isinstance(stop, Stop) else stop
    return KINDS.get(code) if isinstance(code, str) else None


def code_of(stop: object) -> str:
    """`stop`'s code, "" for a job that stopped before stops had one. `stop` is an entry, or what
    `told` made of it."""
    if isinstance(stop, Mapping):
        stop = stop.get("code")
    return str((stop.code if isinstance(stop, Stop) else stop) or "") \
        if isinstance(stop, Stop | str) else ""


def told(stop: object, *, tried: Mapping[str, int] | None = None) -> dict | None:
    """The entry whole, as whoever acts on the stop is handed it: the code with what the registry
    says of its kind, the data, and what was tried, the job's own tries since (`tried`) included.
    None for a job that stopped before stops had a code."""
    if not isinstance(stop, Stop):
        return None
    counted = dict(stop.tried)
    for name, n in (tried or {}).items():
        if n:
            counted[name] = counted.get(name, 0) + n
    kind = kind_of(stop)
    known = {} if kind is None else {
        "what": kind.what, "acts_first": kind.first, "may_try": kind.may_try, "lane": kind.lane,
        "goes_on": kind.goes_on}
    typed = {name: value for name, value in (
        ("cause", stop.cause), ("detail", stop.detail), ("stage", stop.stage),
        ("retry_after", stop.retry_after), ("spent", stop.spent)) if value}
    return {"code": stop.code, **known, "data": dict(stop.data), "tried": counted, **typed}


def kept(stop: object) -> dict | None:
    """The entry as the card's record keeps it: what `heard` reads back, and nothing the registry
    says already. None for a stop made before stops had a code."""
    entry = heard(stop)
    return None if entry is None else entry.model_dump(exclude_defaults=True)


def heard(value: object) -> Stop | None:
    """The entry back from what `told` or `kept` made of it, None for anything else. Never raises: a
    park that says nothing readable is read by its words."""
    if isinstance(value, Stop):
        return value
    if not isinstance(value, Mapping) or not code_of(value):
        return None
    try:
        return Stop.model_validate({k: v for k, v in value.items() if k in Stop.model_fields})
    except ValidationError:
        return None


#: What a job says it waits on (`action.kind`) when it stopped. A pull request that waits for its
#: merge, and a job that waits for its turn, have not.
WAITS_OF_A_STOP = ("impediment", "rate_limit", "self_healing")
#: What a stop made before stops had a code is counted under.
NO_CODE = "no-code"


def counted(rows: Iterable[Mapping]) -> dict[str, int]:
    """`{code: how many}` of the jobs on `rows` (`view.list_jobs`) that run and have stopped, the
    most frequent first. One with no code is counted as that, so the numbers add up."""
    out: dict[str, int] = {}
    for row in rows:
        action = row.get("action")
        if row.get("status") != "running" or not isinstance(action, Mapping) \
                or action.get("kind") not in WAITS_OF_A_STOP:
            continue
        code = code_of(action.get("stop")) or NO_CODE
        out[code] = out.get(code, 0) + 1
    return dict(sorted(out.items(), key=lambda one: (-one[1], one[0])))


__all__ = ["AS_SAID", "BY_ITS_CAUSE", "DATA", "KINDS", "NOTHING", "NO_CODE", "ONCE",
           "ONCE_FROM_THE_WORK", "TRIED", "TRIES", "UNTIL_IT_PASSES", "WAIT_AND_AGAIN", "WAYS_ON",
           "WHO", "Kind", "Stop", "code_of", "counted", "heard", "kept", "kind_of", "of", "told"]
