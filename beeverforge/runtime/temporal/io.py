"""Serializable inputs for the Temporal workflow and its activities.

Everything crossing the workflow/activity boundary must be data (Temporal
persists it in history). These are plain Pydantic models; the worker uses
Temporal's Pydantic data converter, so they pass through directly.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from beeverforge.adapters.sandbox.registry import DEFAULT_BOX_IMAGE, BoxTraits, box_traits
from beeverforge.contracts.project import ADJUST_PASSES, STOPPED_DAYS
from beeverforge.contracts.review import ReviewResult
from beeverforge.contracts.review_threads import ThreadAnswer
from beeverforge.contracts.run import (
    DeliveredDocument,
    ExpectedArtefact,
    FinishedChange,
    KeptWork,
    LeftToAPerson,
    MainLine,
    PassAccount,
    RunResult,
    SetupRepair,
)
from beeverforge.preview.plan import Layout, PreviewPlan

#: The box a deployment gets when it says nothing: the local container, the reference path.
DEFAULT_SANDBOX = "container"


#: Which box this DEPLOYMENT runs jobs in: `BEEVERFORGE_SANDBOX`, else the local container.
#:
#: IT USED TO INFER A VENDOR'S BOX FROM A VENDOR'S VARIABLE — `fargate` whenever
#: `BEEVERFORGE_FARGATE_CLUSTER` was set — on the reasoning that a knob nobody has to turn cannot be
#: wrong. The reasoning was fine and the knob was not: the core answering the name of a box it does
#: not implement, from a variable only that box's add-on reads, is the core knowing one connector
#: by heart. A deployment that runs its boxes remotely says so in the one variable every other
#: box already uses (`BEEVERFORGE_SANDBOX=fargate`), and a deployment that says nothing gets the
#: box the open distribution ships (ADR-0040 D2). The same answer `api/app.py::_boxes_are_remote`
#: now reads off the box's TRAITS rather than off a cluster name.
#:
#: UNTIL C-13 NONE OF THIS WAS CONFIGURABLE AT ALL. The compose file set `BEEVERFORGE_SANDBOX:
#: container` and nothing read it; the models split three ways — `JobParams` and `RunJobInput`
#: defaulted to `container`, `PollInput` and friends to `fargate`, and the cloud worked only
#: because `api/app.py` passed `sandbox="fargate"` by hand. A configuration that looks configured
#: and is ignored is this repository's signature defect.
def default_sandbox() -> str:
    import os

    explicit = (os.environ.get("BEEVERFORGE_SANDBOX") or "").strip().lower()
    return explicit or DEFAULT_SANDBOX


#: The preview runtime a deployment gets when it says nothing: none. A deployment runs agent-
#: written code on its daemon for a preview only when it said so (ADR-0050 D11).
DEFAULT_PREVIEW_RUNTIME = "none"


def default_preview_runtime() -> str:
    """Which runtime runs this DEPLOYMENT's previews: `BEEVERFORGE_PREVIEW_RUNTIME`, else `none`.

    Deployment-shaped like the box, and for the box's reason: the runtime decides which daemon
    agent-written code runs on, so it is the operator's to name and never a file's. Read on the
    activity side and carried to a workflow as data; the row itself is built by an activity
    (`adapters/preview/registry.py`)."""
    import os

    explicit = (os.environ.get("BEEVERFORGE_PREVIEW_RUNTIME") or "").strip().lower()
    return explicit or DEFAULT_PREVIEW_RUNTIME


class RatePauseInput(BaseModel):
    """Why the poller is standing still, said to a human.

    A SEPARATE INPUT rather than the budget dict: a workflow's activity arguments are part of
    its history, so a loose dict here would be replayed forever with whatever keys the probe
    happened to carry that day."""

    resource: str
    remaining: int
    reset_epoch: int
    #: WHOSE budget, as the adapter names itself (`"GitHub"`) — the announcement used to spell
    #: the vendor as a literal in the activity, which was right for exactly one tracker.
    vendor: str = ""
    #: The tracker KIND the budget belongs to (`github`, a stranger's `gitlab`) — the registry's
    #: key, distinct from the display name above. The once-per-window marker is keyed by it: two
    #: vendors exhausted in one reset window are two announcements, not one. Empty is the
    #: pre-per-vendor shape and keeps the marker name that shape had.
    kind: str = ""
    #: The projects on the exhausted vendor — the only ones the pause is ABOUT. Empty means every
    #: project (the shape before budgets were read per tracker), so an in-flight history replays
    #: with the meaning it had.
    projects: list[str] = Field(default_factory=list)


class JobParams(BaseModel):
    """The workflow input: one ticket, plus how to run it."""

    project: str
    issue: str
    sandbox: str = Field(default_factory=default_sandbox)
    image: str = Field(default_factory=lambda: DEFAULT_BOX_IMAGE)
    review: bool = True
    # Run the post-merge staging→prod path after the PR (only where a live
    # pipeline exists; a production client's prod is OFF in dev). Default: stop at the PR.
    promote: bool = False
    approval_deadline_days: int = 3
    merge_deadline_days: int = 14  # how long to durably wait for the PR merge (A2)
    # HOW LONG A STOPPED JOB WAITS FOR AN ANSWER (ADR-0065) — the project's `stopped_days`, stamped
    # by whoever starts the job. The people who can answer are told a day before; then the job ends,
    # the card stays with them and its work is kept (`takes_up`). No clock skips a card.
    impediment_deadline_days: int = STOPPED_DAYS
    #: WHETHER THAT DEADLINE ENDS THE JOB (#1294): stamped False by whoever starts the job when
    #: the project's Tech Lead's loop is ON (`contracts/tech_lead.py`), where a technical stop is
    #: the Tech Lead's to try by its kind and then to escalate WITH ITS REPORT. Then the park waits
    #: until somebody answers, as a decision does, for as long as a job may live. A history that
    #: predates the field reads True: a job in flight replays the timer it started with.
    deadline_skips: bool = True
    #: WHAT AN EARLIER JOB OF THE CARD LEFT when it ended with no answer (`runtime/kept.py`), for
    #: this one to go on from. None is every other job.
    takes_up: KeptWork | None = None
    #: When the job's first run began (ISO), for one that went on as a new run: the engine counts
    #: the job's whole life from there. "" reads the run's own beginning.
    began: str = ""
    #: The language this project's UNPROMPTED messages are written in (#124).
    #:
    #: A FIELD, NOT A LOOKUP, and the distinction is a replay one. The park announcement is
    #: composed inside the workflow, which may not do IO — and fetching the language would be a
    #: NEW COMMAND in the sequence, so every job in flight would diverge (TMPRL1100). A field with
    #: a default deserialises fine on a history that predates it: an old job renders English,
    #: which is the same answer it would have given if nobody had configured anything.
    #:
    #: Stamped by every door that starts a job (`stamp.stamped_at_the_start`).
    language: str = ""
    #: The box's TRAITS, stamped by every door that starts a job — the same replay argument as
    #: `language`, one field up, applied to the box axis being open to add-ons. The workflow asks
    #: `remote` (must a stop be sent when the job ends abnormally?) and `idempotent` (may a failed
    #: attempt be retried?), and `box_traits` answers from the BUILT-IN table alone because it
    #: runs in the workflow body: an add-on's traits come from `importlib.metadata`, which is
    #: I/O, and from a package that may not be installed on the worker doing the replay. So the
    #: door that starts the job looks the box up with the add-ons in view and writes the
    #: answer here, as data.
    #:
    #: `None` MEANS "NOT STAMPED" AND NOTHING ELSE: a history that predates this field, or a caller
    #: that built the params by hand. Then the built-in table answers, which for every box the
    #: platform ships is the same answer — and for an add-on's box it RAISES, naming the built-ins,
    #: rather than guessing whether a job it cannot see must be stopped.
    box: BoxTraits | None = None
    #: HOW MANY MORE PASSES this job may be sent back for at its merge gate — the project's
    #: `adjust_passes` (#448), stamped by whoever starts the job, for `language`'s reason one field
    #: up: the workflow may not read the registry. A history that predates the field deserialises
    #: it as today's hard-coded 2, so a job in flight replays and refuses exactly as it did.
    adjust_passes: int = ADJUST_PASSES
    #: THE CARD'S NEXT CHANGE, ASKED FOR AT THE LAST GATE (#448 slice 4). A job parked before the
    #: product's users, its change merged, is told "not yet" by the person who asked for the card
    #: (`JobWorkflow.not_yet`), and continues as new with these three: what is still wrong — the
    #: words its brief carries beside the card, whose criteria were corrected first; how many
    #: passes the job had spent by then, so the project's one budget (`adjust_passes`) is counted
    #: across both runs and never starts again; and which change of the card this run builds,
    #: which names its branch (`namespace.job_branch`) so it never pushes over the merged one.
    #: Defaults are a first run, so a history that predates them reads exactly what it did.
    another_pass: str = ""
    passes_spent: int = 0
    #: of those, the ones a person asked for; None when the run before counted them all together
    passes_asked: int | None = None
    #: passes a product admin granted the card beyond `adjust_passes`, kept with what was spent:
    #: a run that forgot them would count them spent against the project's number alone
    passes_granted: int = 0
    change: int = 0
    #: WHERE THE PICKUP PLACED THE CARD when a poller scan started it (#507): the row's
    #: `queue_position`, its 1-based place among every card waiting in the pickup column when it
    #: was picked up. None for a start by name, or a card no queue numbered — absent from the
    #: forwarded row, never a made-up 0. Stamped by the activity that starts the job, as data, for
    #: the replay reason `language` states: the workflow may not read the queue.
    queue_position: int | None = None
    #: WHETHER THIS JOB CLAIMS ITS CARD before it moves or writes anything (#749): the project's
    #: `shared_board`, stamped by whoever starts the job, for `language`'s reason — the workflow may
    #: not read the registry. ONLY THE FLAG: the deployment the claim names is decided by the
    #: worker that runs the claim (`claim_card`), never by the process that started the job, whose
    #: environment may name another. A history that predates the field reads False, and replays
    #: without a claim, as it ran.
    shared_board: bool = False
    #: WHETHER THE PROJECT'S TECH LEAD IS A SESSION, stamped by whoever starts the job for the same
    #: reason. It pushes with its own hands, also when no job holds the card, so a pull request this
    #: job finds already open is read before anything is decided on it. A history that predates the
    #: field reads False, and is asked nothing more.
    lead_is_a_session: bool = False
    #: WHETHER THE STOPS THIS JOB'S WORKFLOW MAKES CARRY THEIR CODE (`contracts/stop.py`), stamped
    #: by whoever starts the job: what a stop is read as decides what the job does next. A history
    #: that predates the field reads False, and is read by its words as it was.
    stops_have_codes: bool = False
    #: WHAT NAMES THE BRANCH OF THE CARD'S CHANGES when its ref alone does not (#1288): a card of
    #: another repository, on a board that numbers its cards for its project
    #: (`card_repo.branch_id`). Stamped by whoever starts the job, for `language`'s reason. "" is
    #: the ref itself, for every other card and for every history that predates the field.
    branch_id: str = ""
    #: THE PREFIX OF THIS JOB'S BRANCH (#742), stamped by whoever starts the job
    #: (`job_branch.for_a_new_job`), for `language`'s reason: the workflow may not read the
    #: environment, and a setting changed while this job's pull request is open must not move the
    #: branch its repairs push to. "" is the product's own, which is what a history that predates
    #: the field worked under. Handed to every pass, beside `change`.
    branch_prefix: str = ""
    #: THE CORRELATION ID OF THE ACTION THAT STARTED THIS JOB (#43): carried into `RunJobInput`
    #: and the job's events so a record of who asked for what leads to the journal of what it
    #: started. Empty on a job no action started, and on a history recorded before it.
    correlation_id: str = ""

    def traits(self) -> BoxTraits:
        """What the WORKFLOW may ask about this job's box, with no I/O: the stamped traits, else the
        built-in table. Read the field's comment for why the two are not the same lookup."""
        if self.box is not None:
            return self.box
        return box_traits(self.sandbox)


class RunJobInput(BaseModel):
    project: str
    issue: str
    sandbox: str = Field(default_factory=default_sandbox)
    image: str = Field(default_factory=lambda: DEFAULT_BOX_IMAGE)
    review: bool = True
    # C2 (perfect resume): an OPAQUE token from a prior PAUSED attempt. When set, the run
    # RESUMES that attempt (restore the partial worktree from its pushed branch + hand the
    # handle to the agent so it continues its session) instead of starting fresh — so a
    # rate-limit pause doesn't replan/re-implement. The core never interprets it. None → fresh.
    resume_handle: str | None = None
    # Which lifecycle-loop iteration this is (0-based). Folded into the launcher's idempotency
    # scope so an operator "Resume" after an impediment launches a FRESH task instead of
    # reconciling the PREVIOUS iteration's stale (still-STOPPED, ≤1h in ECS) pr_open result —
    # same fix shape as CiRepairInput.attempt (audit MED).
    attempt: int = 0
    # Cumulative agent turns already spent on this ticket (prior attempts) — feeds the
    # ticket-wide effort budget (ADR-0013 D4).
    spent_turns: int = 0
    # A human's answer to a DecisionRequest this ticket parked on, already resolved to injectable
    # text ("DECISION A — Trust only configured proxies"). Carried into the box so the agent
    # proceeds with the chosen option instead of re-asking. Empty on a normal run.
    decision: str = ""
    #: What the card's requester said is still wrong with its last change, which merged — and
    #: which change of the card this run builds (#448 slice 4, `JobParams`). Empty and 0 on every
    #: first run.
    another_pass: str = ""
    change: int = 0
    #: `JobParams.branch_prefix` (#742): with `change`, the name of the branch this run works on
    branch_prefix: str = ""
    #: WHAT AN EARLIER ATTEMPT OF THIS JOB WROTE IN ITS OUTBOX (T7): the documents the card
    #: delivers into the context repository, carried by a pause or a hold and written back into
    #: the next attempt's outbox before its builder runs — a pause loses none of them. Empty on a
    #: first attempt, and for a card that delivers code.
    outbox: list[DeliveredDocument] = Field(default_factory=list)
    #: THE BUILDER NAMES THE TEST THAT PROVES EACH CRITERION, and the end looks for each (proof at
    #: the source). Set by the workflow of a job that began after the rule (`_NAMES_ITS_TESTS`);
    #: False is every job recorded before it, whose builder was never asked: read per card.
    names_tests: bool = False
    #: A PASS OF THIS JOB'S IS OUT AND NOBODY KNOWS HOW IT ENDED (a restart cut it): a walk that
    #: finds the card's pull request open then calls nobody, for the job reads the change again
    #: first and says itself whose the merge is (ADR-0003, "Who is told").
    a_pass_is_out: bool = False
    #: HOW MANY TIMES THIS JOB ALREADY TRIED A SERVICE THAT DID NOT ANSWER AGAIN, and that it does
    #: so by itself: the box then calls no person about such a stop and says a usage limit once
    #: (`JobRunner._the_job_tries_again`). None is a run nothing tries again for: one of a job
    #: begun before this, or by hand.
    tried_again: int | None = None
    #: THE CAUSES THIS JOB ALREADY RAN AGAIN FOR, once each, before anybody is asked (ADR-0065): the
    #: box stays quiet about a stop the job is about to try (`techlead.one_try`). None is a job that
    #: tries none, as above.
    tried_once: list[str] | None = None
    #: THE JOB WAITED SINCE `image` WAS STAMPED ON IT (#694): it was parked and goes on, or this is
    #: a later change of its card. The activity then asks again which image the deployment uses
    #: (`activities._image_of_the_pass`). False is the pass that follows the launch.
    resumed: bool = False
    #: THE CHANGE AN EARLIER ATTEMPT FINISHED AND COULD NOT OPEN A PULL REQUEST FOR (#952), as its
    #: park carried it (`RunResult.finished`): the run opens it instead of building it again. None
    #: on every other attempt.
    finished: FinishedChange | None = None
    #: THE CARD IS BUILT AGAIN FROM THE CURRENT BASE under its open pull request, whose conflict the
    #: merge step's passes did not settle (#1303), and whether this run may ask for that itself
    #: (`RunResult.starts_over`): once a job. False is every job recorded before it.
    starts_over: bool = False
    may_start_over: bool = False
    #: whether the job waits for its repository's turn to merge (#1324): with more than one lane
    #: the run then opens its pull request and merges nothing. False is every job recorded before.
    merges_in_turn: bool = False
    #: THE CORRELATION ID OF THE ACTION THAT STARTED THIS JOB (#43), so every event the pass
    #: writes into the journal carries the id in the action's audit record. Empty on a job no
    #: action started.
    correlation_id: str = ""


class PreflightInput(BaseModel):
    """The pre-Fargate sizing gate's input (ADR-0013 D2) — runs on the WORKER."""

    project: str
    issue: str
    #: THE CORRELATION ID OF THE ACTION OR JOB THAT ASKED FOR THIS PASS (#43); empty for none.
    correlation_id: str = ""
    #: ONLY THE CARD'S PATHS ARE ASKED FOR, AND NOTHING STARTS BY THE ANSWER (`ready.THE_SCAN`):
    #: a check that could not run does not write on the card when it is started without one.
    paths_only: bool = False


class PreflightVerdict(BaseModel):
    """The sizer's parsed verdict. Degrade-safe by construction: anything that goes wrong
    (cache, agent, parsing) yields verdict='fit' with `degraded` set — the job then runs
    exactly as it would have without preflight; the gate can only ever help, never block — but for
    `undecided`, a card nobody can tell yet whether it waits for another."""

    #: fit | split | unclear | not_ready | asked | waits | undecided (reasons: the one plain
    #: sentence). `waits`: the Tech Lead decided the card waits for a card not delivered yet, and
    #: it stays in its queue; `undecided`: what it waits for could not be decided yet (#1025).
    verdict: str = "fit"
    #: The sizer's size bucket (`xs`, `s`, `m`, `l`) and expected range of agent turns (`low`,
    #: `high`), when it stated them validly; None when absent or refused (never defaulted).
    size: str | None = None
    expected_turns: dict[str, int] | None = None
    estimated_files: int | None = None
    reasons: str = ""
    children: list[dict] = []  # [{title, objective, criteria:[...]}] — only for split
    questions: list[str] = []  # only for unclear
    #: the files or directories the sizer expects the change to touch — [] when it could not
    #: tell. Not a sizing input: it is what lets the plan ask how much the bundle already knows
    #: about that area before anything is spent (issue #33, decision 2).
    touches: list[str] = []
    #: WHAT THE TECH LEAD DECIDED THE CARD WAITS FOR (#1025), when it was asked: one entry per
    #: open card the card's text names, `{"card", "waits": bool, "because": the sentence}`, and one
    #: per wait written in words that name no card, `{"wait": N, "cards": [...], "because"}`
    #: (`waits.meant`). [] when nothing was asked, which is every card whose waits are cards.
    waits: list[dict] = []
    #: a `split` of a project that declares a size rule must give every child its own criteria
    #: (upgrade, failure paths, real conditions, release note — `orchestrator/child_criteria.py`).
    #: False for a verdict from before this field, and for every project that declares no rule.
    child_criteria_required: bool = False
    degraded: str | None = None  # why the gate fell back to fit (None = clean judgment)
    #: THE REHEARSAL'S PLAN (ready-before-the-lane §3): its steps as the answer gave them (one per
    #: criterion: `reads`, `changes`, `creates`, `check`), the items it said are missing, and
    #: whether the answer carried either — parsed by `runtime/rehearsal.py`, verified by the
    #: platform before anything is taken from them. Empty for an answer before the plan.
    steps: list[dict] = []
    missing: list[dict] = []
    planned: bool = False
    #: the verified plan, rendered as the builder's `## Plan` ("" when there is none)
    plan: str = ""
    #: what took the verdict (`ready.KINDS`), and the cause a card that is not ready was routed by
    kind: str = ""
    cause: str = ""
    #: IN SHADOW (`ready.mode_of`): the sentence the door WOULD have refused the card with — the
    #: verdict is `fit`, the card starts, and this is why it would not have. "" on every other.
    would_have_held: str = ""


class ReadyInput(BaseModel):
    """The cards the pickup would start, asked BEFORE THE LANE whether each is verified
    (ready-before-the-lane): the door runs on the worker, between the scan and the start, and
    answers the ones that may start, in order."""

    project: str
    issues: list[str] = []


class GatherInput(BaseModel):
    """The gather after the sizing (ADR-0048 §1) — runs on the WORKER, in its own activity, with
    the sizer's `touches` as the only thing it knows about the change."""

    project: str
    issue: str
    touches: list[str] = []
    #: THE CORRELATION ID OF THE ACTION OR JOB THAT ASKED FOR THIS GATHER (#43); empty for none.
    correlation_id: str = ""


class GatherVerdict(BaseModel):
    """What the gather did. `proceed` is every path that ends in the job running as before — the
    gather was off, nothing was dark, everything was established, nobody the tracker knows could
    be asked, or the gather itself failed (`degraded` says why, never silently). `asked` means the
    question is on the card, the card is parked and a loop is open: the job ends `skipped`.
    `closed` means the card was closed while the gather ran: the job ends `skipped`, no pass run."""

    verdict: str = "proceed"  # proceed | asked | closed
    note: str = ""            # one line for the journal and the operator
    authored: int = 0         # concepts written and published before the plan
    established: int = 0      # questions the product role settled from the context
    asked: int = 0            # questions left for the requester
    degraded: str | None = None


class SplitInput(BaseModel):
    """Create the .a/.b children for an oversized parent (ADR-0013 D3)."""

    project: str
    issue: str
    children: list[dict]  # the sizer's proposed decomposition
    reasons: str = ""
    #: refuse a child without its own criteria (#1148). False on an input written before this
    #: field, so a split already in flight is carried out as it was proposed.
    child_criteria_required: bool = False
    #: THE CORRELATION ID OF THE ACTION OR JOB THAT CAUSED THIS SPLIT (#43); empty for none.
    correlation_id: str = ""


#: What `pr_mergeable_state` answers, in place of `clean`/`unstable`, for a pull request the
#: project's named check settles for the merge (#1200). The decision rides on an activity the loop
#: already asks, so a history recorded before it replays the word it recorded.
SETTLED_BY_THE_NAMED_CHECK = "settled"


def settled_at(word: str) -> str:
    """The head SHA of a `settled@<sha>` answer of `pr_mergeable_state` — the commit the named
    check passed on, which the merge is pinned to (#1200) — or "" for any other word. A `settled`
    with no SHA is not settled: a merge it cannot pin is not made."""
    said, _, sha = word.partition("@")
    if said != SETTLED_BY_THE_NAMED_CHECK:
        return ""
    return sha if re.fullmatch(r"[0-9a-fA-F]{7,64}", sha) else ""


def mergeable_state_at(word: str) -> tuple[str, str]:
    """`(state, head)` from `pr_mergeable_state`'s answer — `clean@<sha>` and `unstable@<sha>`
    carry the commit the state was read on (a state asked with `with_head`), and any plain word
    from before has no head in it. `settled@<sha>` is the named check's word, kept as its state
    with its head."""
    state, _, sha = word.partition("@")
    if sha and re.fullmatch(r"[0-9a-fA-F]{7,64}", sha):
        return state, sha
    return word, ""


#: ...and for a poll handed no result, when the project names a check and it passed on the head:
#: ask again with the result, which the holds a check cannot settle are read off (#1200).
THE_NAMED_CHECK_PASSED = "passed"
#: ...and when the result is held by something a check cannot settle: the watch stops asking.
HELD_WHATEVER_A_CHECK_SAYS = "held"


class RerunCheckInput(BaseModel):
    """Run a declared check of a pull request again (`rerun_declared_check`, #1206)."""

    project: str
    pr_url: str
    name: str


class MergeCheckInput(BaseModel):
    project: str
    pr_url: str
    #: The merge watch's word that this job's result is held by NOT VERIFIED alone, which the
    #: project's named check may settle (`merge_policy.a_check_may_settle`, #1200). False
    #: elsewhere, and on every poll of a history from before it.
    may_settle: bool = False
    #: Ask `pr_mergeable_state` to carry the head commit in its `clean@<sha>` / `unstable@<sha>`
    #: answer, so the self-heal merge is pinned to the commit it read (a plain state from a
    #: history written before this field has no head). False elsewhere and defaulted for replay.
    with_head: bool = False
    #: The job's own result, handed to `pr_mergeable_state` alone, and only on the one ask made
    #: after it answered `THE_NAMED_CHECK_PASSED` (#1200): a pull request waits on a person for up
    #: to the merge deadline, read every few minutes, and the history keeps every poll's input.
    result: RunResult | None = None
    #: The head commit a merge is pinned to (`force_merge_pr`, #1200): the one the named check
    #: passed on. A merge with a head is made at that head or not at all. "" elsewhere.
    #: The same field carries the commit a person's or the Tech Lead's merge was checked at ("" is
    #: the branch as it stands). A DEFAULT, because a job that began before it existed replays its
    #: recorded input.
    head: str = ""


class WhoseCommitsInput(BaseModel):
    """Whether a pass a restart cut may be taken for a correction (`activities.only_the_factorys`,
    #1303, F2): the pull request's commits the walk that found it open names, and what the factory
    already knows it pushed itself. Also what `activities.a_commit_from_outside` is asked with:
    the commit the standing review read, and what the factory left on the branch since ("" for a
    commit the forge could not name)."""

    project: str
    pr_url: str
    first_read: str
    known: list[str] = Field(default_factory=list)


class OutsideCommit(BaseModel):
    """The newest commit on a pull request that is not the factory's, after the one the review read
    (`activities.a_commit_from_outside`): that commit, and who made it
    (`only_the_factory_pushed.made_by`)."""

    commit: str
    author: str


class MergeAskedInput(BaseModel):
    """The project's merge policy, asked for a merge the Tech Lead wants to make
    (`activities.what_holds_the_merge`): what the job last read of the change, and whether a pass
    was made on it since the walk."""

    project: str
    result: RunResult
    after_a_pass: bool = False


#: What `complete_the_commit` answers when the forge says the head is another commit.
THE_HEAD_MOVED = "moved"


class PrEndingInput(BaseModel):
    """The question a job asks of its open pull request, on its own, until the answer changes:
    has it ended? `known` is the last answer (`open` | `unreadable`); `only_the_end` stops telling
    the two apart, for a forge that answers one minute and not the next for days."""

    project: str
    pr_url: str
    known: str = "open"
    only_the_end: bool = False


class StopEndsInput(BaseModel):
    """A stop nobody answered, said to the people who can answer it (ADR-0065): that its job ends
    (`ended` False, with the moment in `until`), or that it has. `run` and `stop` name which stop of
    which job, so each is said once. What the job had done travels with the second, to be kept."""

    project: str
    issue: str
    run: str
    stop: int = 0
    ended: bool = False
    until: str = ""
    #: what it stopped on, in the job's own words, and the state it stopped in
    note: str = ""
    state: str = "on_hold"
    #: an end nobody but the operators can do anything about: the requester is not told
    operators_only: bool = False
    #: the engine ended the job at its ceiling, whatever it was doing
    by_time: bool = False
    #: the pull request it had open; one that merged already and only its release was not answered
    pr_url: str = ""
    released: bool | None = None
    work: KeptWork | None = None


class PlaceInput(BaseModel):
    """A job that a person answered asks for a place in its project's lane (ADR-0065), and since
    when it waits for one: the one that waited longest is first."""

    project: str
    issue: str
    since: str = ""


class PrSeen(BaseModel):
    """What the forge says of a pull request now: `merged` | `closed` | `open` — or `unreadable`,
    with why, which is none of the three."""

    status: str
    why: str = ""


class CiRepairInput(BaseModel):
    """One CI-repair pass on an open PR (ADR-0004): the durable loop calls it when CI is red."""

    project: str
    issue: str
    pr_url: str
    sandbox: str = Field(default_factory=default_sandbox)
    # Which repair attempt this is (0-based). Folded into the launcher's idempotency scope so
    # a SECOND attempt launches a fresh task instead of reconciling the FIRST attempt's stale
    # (still-STOPPED, ≤1h in ECS) result — otherwise the repair cap of 2 collapses to 1.
    attempt: int = 0
    #: how many steps of the job were done again because their worker went away (#1125), folded in
    #: beside `attempt`: the pass done again is the same attempt, and must not be answered with the
    #: stopped task of the first. 0 for a history from before it, which names its tasks as it did.
    done_again: int = 0
    #: which change of the card the pull request is (#448 slice 4) — it names the branch
    change: int = 0
    #: whether the job may have the build run again instead, when it is red only on the main line as
    #: it was. False in an input written before it.
    may_be_old: bool = False
    #: whether the pass begins by taking today's main line into the branch: the card waited for a
    #: red main line and nothing was pushed since. False in an input written before it.
    main_in: bool = False

    #: `JobParams.branch_prefix` (#742), the other half of that name
    branch_prefix: str = ""
    #: THE CORRELATION ID OF THE ACTION THAT STARTED THE JOB (#43): every event this pass writes
    #: carries it. Empty on a history recorded before this field or a job no action started.
    correlation_id: str = ""

class MainLookInput(BaseModel):
    """Whether the main line moved since a card that waits for it was last held against it."""

    project: str
    issue: str
    waits: MainLine


class MainLook(BaseModel):
    """Where the main line stands now ("" when the forge did not say), and whether the card's own
    work is worth running on it: false when the line stands where it was red, for this card or for
    another one of the project."""

    commit: str = ""
    go: bool = False


class AfterMainInput(BaseModel):
    """A card that waits for the main line, run on today's (`orchestrator/after_main.py`)."""

    project: str
    issue: str
    pr_url: str
    sandbox: str = Field(default_factory=default_sandbox)
    #: which run of it this is, in the launcher's idempotency scope, as a repair's attempt is
    attempt: int = 1
    change: int = 0
    branch_prefix: str = ""
    #: what its merge is decided on (`RunResult.what_the_policy_reads`), and what it waits for
    decided: dict = Field(default_factory=dict)


class ConflictPassInput(CiRepairInput):
    """One pass on an open pull request the forge reports in conflict with its base (#1303)."""

    #: whether the machine merges this pull request, and what its first decision read
    #: (`RunResult.decision_inputs`): a pass rewrites the change, so the merge is decided again
    auto: bool = False
    decided_from: dict | None = None
    #: whether the job runs with a reviewer, as its first attempt did
    review: bool = True
    #: as `RunJobInput.may_start_over`
    may_start_over: bool = False
    #: the job has its repository's turn (#1324): the change is merged on the base it was checked
    #: on, also when that base had not moved
    in_turn: bool = False
    #: the pass before this one ended with its worker, and may have pushed what no review read
    unread: bool = False


class PassGrantedInput(BaseModel):
    """The job took a product admin's grant of one more pass: the card's door records
    `pass_granted` with who and why."""

    project: str
    issue: str
    by: str
    reason: str


class AdjustedInput(BaseModel):
    """A person's adjust pass rewrote the pull request (#413, #448): the card's door records
    `adjusted`, the live preview is rebuilt from the new head, and the requester is told the pass
    is ready — once per pass, keyed by its number, never folded into the first pass's telling."""

    project: str
    issue: str
    pr_url: str = ""
    pass_number: int = 1
    by: str = ""
    instruction: str = ""
    #: what the pass changed, and the files among them it put back as the base has them
    #: (`RunResult.pass_changed`, `pass_restored`) — said on the card's record
    changed: list[str] = Field(default_factory=list)
    restored: list[str] = Field(default_factory=list)
    #: whether the pass's changes were measured at all: an empty `changed` is then "changed no file"
    measured: bool = False
    #: THE PASS CHANGED NOTHING, and what the builder answered instead (`RunResult.asked_answer`):
    #: there is no new head to try, so the person is told that and not that a pass is ready
    unchanged: bool = False
    answer: str = ""


class AdjustInput(BaseModel):
    """One repair pass on an open PR driven by a HUMAN's own words (#68, C-32).

    The same shape as `CiRepairInput` plus the instruction, and it reaches the same machinery —
    `machine.repair_ci` checks out the EXISTING branch, runs one agent pass, and pushes to the
    same PR. The only difference is what fills the prose slot: a CI log when the build is red, a
    person's sentence when they read the diff and want something changed. Keeping the branch and
    the PR means the review history and the ticket's thread stay in one place, which is what the
    card asks for.
    """

    project: str
    issue: str
    pr_url: str
    sandbox: str = Field(default_factory=default_sandbox)
    #: which adjust pass this is (1-based), folded into the launcher's idempotency scope for the
    #: same reason `CiRepairInput.attempt` is — otherwise a second pass reconciles the first's
    #: stale result and the cap of 2 collapses to 1.
    attempt: int = 1
    #: `CiRepairInput.done_again`, for the same reason
    done_again: int = 0
    #: what the human asked for, verbatim and already bounded by the caller.
    instruction: str = ""
    #: where the pass's words come from (#330): `""`, a person's own instruction above; or
    #: `REVIEW_THREAD`, the comments people left on the pull request, read by the worker when
    #: the pass starts. A history from before this field carries `""` and means what it meant.
    source: str = ""
    #: who asked for the pass, for the note the pull request carries about it.
    by: str = ""
    #: which change of the card the pull request is (#448 slice 4) — it names the branch
    change: int = 0
    #: as `CiRepairInput.main_in`
    main_in: bool = False
    #: `JobParams.branch_prefix` (#742), the other half of that name
    branch_prefix: str = ""
    #: THE CORRELATION ID OF THE ACTION THAT STARTED THE JOB (#43): every event this pass writes
    #: carries it. Empty on a history recorded before this field or a job no action started.
    correlation_id: str = ""


class AnswerThreadsInput(BaseModel):
    """The review threads of one pull request that a pass answered (#1273)."""

    project: str
    pr_url: str
    answers: list[ThreadAnswer] = Field(default_factory=list)


#: `AdjustInput.source` for a pass whose words are the pull request's review comments (#330).
REVIEW_THREAD = "review_thread"
#: …and for the pass that brings the moved base into a pull request it conflicts with (ADR-0065).
THE_BASE_MOVED = "the_base_moved"
#: Whose name a pass the factory sends by itself is made in: `AdjustInput.by`, `AdjustedInput.by`.
#: One a person asked the Tech Lead for carries the person's name beside it.
THE_TECH_LEAD = "the Tech Lead"


class ReviewPassInput(BaseModel):
    """One re-read of an open PR by the independent reviewer, asked for by a person (#181).

    NEITHER `CiRepairInput` NOR `AdjustInput`, and the difference is the point: this pass writes
    nothing. It checks the branch out, reads the diff and publishes a verdict — so it carries no
    prose slot, and the `attempt` below exists for the same idempotency reason theirs do rather
    than to bound a repair.
    """

    project: str
    issue: str
    pr_url: str
    sandbox: str = Field(default_factory=default_sandbox)
    #: which re-review this is (1-based), folded into the launcher's idempotency scope — without
    #: it a second ask would reconcile the first one's stale STOPPED task and return its verdict.
    attempt: int = 1
    #: `CiRepairInput.done_again`, for the same reason
    done_again: int = 0
    #: which change of the card the pull request is (#448 slice 4) — it names the branch
    change: int = 0
    #: `JobParams.branch_prefix` (#742), the other half of that name
    branch_prefix: str = ""
    #: WHAT THE FIRST MERGE DECISION READ (`RunResult.decision_inputs`, K8 of the call of
    #: 2026-12-11): handed to the re-review so it asks the same `should_auto_merge` on its new
    #: verdict. `None` — a history from before it — decides nothing again.
    decided_from: dict | None = None
    #: THE CORRELATION ID OF THE ACTION THAT STARTED THE JOB (#43): every event this pass writes
    #: carries it. Empty on a history recorded before this field or a job no action started.
    correlation_id: str = ""
    #: THE COMMIT THE CHANGE WAS FIRST READ AT, when the factory corrected it since and this reading
    #: decides its merge (`orchestrator/read_again.py`). "" on every other reading.
    first: str = ""
    #: WHAT PEOPLE ASKED FOR ON THE PULL REQUEST, in their words, by the passes that made it: the
    #: reviewer is told, so it does not find unasked what a person asked for
    asked: list[str] = Field(default_factory=list)
    #: THE REVIEW THAT STANDS, where only the merge is to be decided again: no reviewer is called.
    #: With `kept_commit`, the commit it is of; another one at the tip decides nothing.
    kept: ReviewResult | None = None
    kept_commit: str = ""


class ReReviewSaidInput(BaseModel):
    """What a re-review came to, to be said on the card (K8): the new verdict and whether the
    policy now merges it, or — `review` None — the reason nothing was read again."""

    project: str
    issue: str
    pr_url: str
    review: ReviewResult | None = None
    merges: bool = False
    #: the merge was decided again by the factory on the review that stood, and is made
    decided_again: bool = False
    reason: str = ""
    #: WHY THE MERGE IS A PERSON'S FROM HERE, one of `contracts.run.WHY_A_PERSON_MERGES`: with no
    #: `review`, the one telling a card gets; with one, the reading says what it did not look at.
    #: "" elsewhere, and in every input recorded before it.
    after_a_pass: str = ""
    #: What its sentence names: the commit the head is no longer at, or the forge's last refusal.
    detail: str = ""
    #: …and what people had given to the head the pass may have replaced, taken back: `order`, a
    #: Merge the forge had taken; `answer`, one that came while the pass ran.
    taken_back: list[str] = Field(default_factory=list)
    #: The card was told whose merge it is already, so the reading's comment does not say it again.
    told: bool = False
    #: No verdict stands from before, so the comment of a reading that came to nothing names none.
    no_verdict: bool = False
    #: Why a change asked for at the gate was not pushed (`review` None). "" elsewhere.
    not_pushed: str = ""
    #: Why a merge the Tech Lead asked for by itself was not made (`review` None). "" elsewhere.
    not_merged: str = ""
    #: THE TECH LEAD'S SESSION LOOKS AT THIS MERGE NEXT, before any person is asked: the reading's
    #: comment says so in place of whose merge it is. False elsewhere.
    lead_next: bool = False
    #: A NEW REVIEW OF A CHANGE THE FACTORY CORRECTED: what it leaves to a person
    #: (`review/left.py`), `[]` when it merges; None for every other reading, and on an input
    #: recorded before it.
    left: list[LeftToAPerson] | None = None
    #: …the commit it read, and whether the Tech Lead sends the change back once more first.
    commit: str = ""
    sent_back: bool = False


class PrDescriptionInput(BaseModel):
    """What a pull request's description must say now (`activities.refresh_pr_description`): the
    latest verdict, the setup repair the change carries, and the passes it has had. The loosening
    paragraph is not carried here: it is read from the pull request's diff as it stands."""

    project: str
    issue: str
    pr_url: str
    review: ReviewResult | None = None
    setup_repair: SetupRepair | None = None
    passes: list[PassAccount] = Field(default_factory=list)
    #: The card's result as the job holds it, WITHOUT its long texts: what "how each criterion is
    #: proven" is composed from, with the latest review in place of the first.
    proof_of: RunResult | None = None


class WhoActsInput(BaseModel):
    """Who acts on a stopped card now, to be said on it (`voice.NARRATION`, key `said`): the
    factory trying a service again, the operators once it stopped trying, a person after the Tech
    Lead's pass settled nothing."""

    project: str
    issue: str
    said: str
    #: what did not answer, in the classifier's word (`voice.DETAIL`)
    detail: str = ""
    #: …or what a job stopped on, in its own words
    why: str = ""
    minutes: int = 0
    hours: int = 0
    tries: int = 0


class PromoteInput(BaseModel):
    project: str
    issue: str
    #: WHICH BOX RUNS THE PROMOTION. Neither promotion input carried one, and the activity behind
    #: them launched a vendor's task unconditionally — so a deployment on any other box reached the
    #: promotion tail and died on that vendor's missing environment. A field with a default
    #: deserialises on the histories in flight.
    #:
    #: `""` AND NOT `default_factory=default_sandbox`, unlike its siblings above, because THESE TWO
    #: ARE CONSTRUCTED INSIDE THE WORKFLOW BODY, where a factory that reads the environment runs
    #: under replay — measured: the promotion tests hung at the first
    #: `execute_activity(promote_staging, …)` when the factory was tried. The workflow names the
    #: JOB'S box here (`JobWorkflow._promotion_box`, behind `patched("promotion-box-kind")`);
    #: `""` is what a history from before that marker sends, and means "the deployment's box",
    #: which the ACTIVITY resolves (`_run_promotion`) — where the worker's environment was being
    #: read implicitly all along.
    sandbox: str = ""
    #: THE CORRELATION ID OF THE ACTION THAT STARTED THE JOB (#43): every event this promotion
    #: writes carries it. Empty on a history recorded before this field or a job no action started.
    correlation_id: str = ""
    #: How many minutes the workflow has waited for its deploys, when it looks again for as long as
    #: one still runs (`PromotionRunner.waited`); None from a workflow that looks once.
    waited: int | None = None


class ReleaseInput(BaseModel):
    project: str
    issue: str
    version: str
    approver: str
    comment: str = ""
    #: see `PromoteInput.sandbox`
    sandbox: str = ""
    #: see `PromoteInput.correlation_id`
    correlation_id: str = ""
    #: see `PromoteInput.waited`
    waited: int | None = None


class GateSealInput(BaseModel):
    """One human gate's answer, as the worker must check it before acting on it (`gate_seal`).
    The workflow id is NOT a field: the activity reads it from its own context, so an answer
    sealed for one job can never be presented as another's."""

    kind: str
    fields: list[str]
    seal: str = ""


class TicketRef(BaseModel):
    """A project + issue reference — for cheap read-only lookups (e.g. the ticket title
    the workflow stamps into its memo so the panel can show it next to the number)."""

    project: str
    issue: str


class ClaimId(BaseModel):
    """The id a worker claims cards as, and whether it is configured (#749) — the live worker's own
    answer to `doctor` run elsewhere (`DeploymentProbeWorkflow`)."""

    deployment: str
    configured: bool = False


class ClaimInput(BaseModel):
    """A job's claim on its card (#749): the card and the job's run. NO DEPLOYMENT: the worker
    that runs the claim names itself (`runtime/claims.deployment_id`), the one place it is
    decided."""

    project: str
    issue: str
    run: str = ""


class AskInput(BaseModel):
    """A human's free-text question for the tech-lead, dispatched to the WORKER.

    Exists because `ask` used to execute in whichever process served the request — and the
    panel's process has (correctly) no harness credential, so the tech-lead's "answer" was the
    CLI's own "Not logged in · Please run /login". The agent runs where agents run."""

    project: str
    question: str
    #: The catalogue rows the ASKER may perform, decided at the door by `actions.proposable(by)`
    #: and carried as data (#121). The worker has no actor and must not build one: a tech-lead that
    #: resolved authority for itself would be granting it.
    #:
    #: DEFAULTS TO EMPTY, which `conversation.answer` reads as resume/skip — the pair that was
    #: hardcoded before this field existed. An AskWorkflow already in flight therefore deserialises
    #: into exactly the behaviour it was started with.
    can: list[str] = []
    #: THE CONVERSATION SO FAR, rendered at the door (#168). Every question used to be turn one:
    #: `_remember` wrote both halves of the thread on every turn and nothing under `techlead/` ever
    #: read them, so the tech-lead could not know what it had said two hours earlier — which is
    #: half of #159 (it re-dictated a command it had already been told was unexecutable) and the
    #: reason it read as a stranger each time.
    #:
    #: RENDERED AT THE DOOR AND CARRIED AS DATA, exactly like `can` one field up: the store lives
    #: where the question arrived and the worker must not acquire a second way to reach it.
    #: BOUNDED at the door too — token-efficiency is one of the three promises, so this is a
    #: character budget, not a turn count.
    thread: str = ""
    #: whether each comment of a parked card is handed up to what the prompt's budget leaves
    #:: set by `AskWorkflow` behind its own marker, so a question begun before it is
    #: answered with the comments cut as they were
    whole: bool = False


class ProductAskInput(BaseModel):
    """A human's request for the PRODUCT role to draft, dispatched to the WORKER.

    KEPT FOR THE WORKFLOWS ALREADY IN FLIGHT, and for nothing else (#266 slice 2). `product_ask`
    is gone — the panel's box and the conversation are one row, `product_say`, on the one turn
    engine — but a `ProductAskWorkflow` started before a deploy still replays with this payload,
    and its activity answers "ask again" (`activities.product_role_ask`). Remove both after one
    release.

    THE SAME DEFECT AS `AskInput` ONE CLASS UP, and it was already live here — the row shipped
    drafting in whichever process served the request, behind a check that the harness BINARY was
    on this process's PATH.

    THAT CHECK PASSES ON THE PANEL. Measured in the running container rather than read off the
    docstring: `docker-compose.yml` builds the panel from `docker/worker.Dockerfile`, which ends
    in `npm install -g @anthropic-ai/claude-code`, so `claude` is at `/usr/local/bin/claude` on
    exactly the process the guard was written to stop. What the panel has not got is the docker
    socket and, on a cloud deployment, the CREDENTIAL (`CLAUDE_CODE_OAUTH_TOKEN` is unset there, by
    design; on compose it holds the row of `.env.compose`, #409) — neither of which was being
    measured. So the guard would have waved the request through to an
    unauthenticated agent and returned its "Not logged in · Please run /login" as the product
    role's own answer, which is the LATEST-48 defect verbatim, in a new capability.

    Dispatching makes it impossible rather than detected: the agent runs where agents authenticate.

    `asked_by` TRAVELS because the role records who asked in the requirement it drafts, and an
    activity that inferred it from the worker's own identity would attribute every client's
    requirement to the bot."""

    project: str
    question: str
    asked_by: str = ""
    #: Which conversation this turn belongs to (#33) — `person:<id>` or `visitor:<cookie>` from
    #: the panel, a chat thread from a channel, "" for the project-wide one. The row's answer is
    #: recorded under it and its earlier turns are handed to the role, so the web's free-text box
    #: is a conversation and not a sequence of first questions.
    thread: str = ""


class ProductBreakdownInput(BaseModel):
    """One accepted requirement, to be turned into units of work ON THE WORKER.

    THE CARD'S OWN ACCEPTANCE TEST RAN THROUGH SLACK AND NOWHERE ELSE. #98 states it as *"a
    deployment without slack_sdk can propose a requirement, accept it and see the card born on the
    board"*, and the last third of that was unreachable: `ProductModule.accept` writes the
    agreement and stops, and the accept→`break_down` chain existed only in
    `runtime/slack/product_channel.py`. Measured: `break_down` and `file_issues` had no production
    caller anywhere else in the tree.

    ON THE WORKER because `file_issues` runs an agent — `_role().issues_for(sandbox=…)` — so this
    is the same constraint `product_ask` has, reached by the same route rather than a second one.
    """

    project: str
    number: int
    actor: str = ""
    #: whether a PERSON asked for this breakdown (the `product_break_down` row) rather than an
    #: acceptance chaining into it. FALSE BY DEFAULT, and the direction matters: a payload from an
    #: older panel carries no field, and reading that as "asked for" would turn every automatic
    #: chain into an explicit request — the one thing that lets `ProductModule.break_down` file
    #: work for a requirement that describes what the code already does (#182).
    asked_for: bool = False
    #: THE CONVERSATION THAT STARTED IT, when one did (#563 slice 18b, ADR-0051 D18 items 1 and 3).
    #: A conversation does not wait minutes on a breakdown, so it is told what was filed when the
    #: breakdown ends, and the delivery loop is announced there too (#267 slice 3). `room` is where
    #: that conversation is held and `requester` who asked. EMPTY for the panel's and the command
    #: line's doors, which wait on the result as before; a payload from an older caller carries
    #: none, and is told to nobody.
    conversation: str = ""
    room: str = ""
    requester: str = ""
    #: the language that conversation speaks, which the sentence it is told is written in — the
    #: project's when empty (#432: a conversation is answered in its own language)
    language: str = ""
    #: HOW MANY ROUNDS OF THE BREAKDOWN FOLLOW THIS ONE — set by `ProductBreakdownWorkflow` on each
    #: round it runs, never by a door. A card only its writer can mend is asked for again on the
    #: next round while one is left, and told to the operators when none is. 0 by default, so a
    #: workflow started before rounds existed, which runs no other, never promises one.
    rounds_left: int = 0
    #: how many rounds of this breakdown went on with the cards the one before had no time for: each
    #: round's telling is its own
    gone_on: int = 0
    #: WHAT THE PRODUCT ROLE FOUND WHILE IT LOOKED (where this lives, what exists), handed to the
    #: Tech Lead who writes the cards of a project whose role is a session (`roles/breakdown.py`);
    #: never laid in the chat. A payload of an older caller carries none.
    for_the_tech_lead: str = ""
    #: WHETHER THE YES THAT AGREED THE REQUIREMENT ALSO HAD ITS WORK BUILT: the cards this
    #: breakdown writes new go in the queue when it ends, and none else. False by default, so a
    #: breakdown a page or a command line asks for puts nothing in the queue.
    build: bool = False


class TechLeadCardsInput(BaseModel):
    """What the product role handed to the Tech Lead: a fault, a small change, or a card to correct
    (`roles/handed_cards.py`), to be written ON THE WORKER, in the background, whoever asked.

    `order` is the hand-over whole (what the person said in their words, what the role found,
    whether it is a fault, the requirement or the card it is about, whether they asked to have it
    built); `conversation`, `room` and `requester` are where it was asked and who asked, and that
    conversation is told what became of it when it ends."""

    project: str
    order: dict
    conversation: str = ""
    room: str = ""
    requester: str = ""
    actor: str = ""
    language: str = ""


def techlead_cards_workflow_id(project: str, order_id: str) -> str:
    """The one execution a hand-over runs as: asked again for the same turn, it is the same one,
    so nothing is written twice."""
    return f"beeverforge-techlead-cards-{project}-{order_id}"


#: THE MOST ROUNDS ONE BREAKDOWN RUNS: the first, and one more for the cards only their writer can
#: mend (`ProductBreakdownWorkflow`). Each round decomposes the requirement again, handed the cards
#: the first filed as the ones the requirement already has (`carrying`): a front one of them carries
#: is reused (`_reused_card`), and one of the same title is found (`title_exists`), rather than
#: filed twice. So the bound is the cost of a second decomposition, once. Past it, the operators
#: are told.
BREAKDOWN_ROUNDS = 2
#: …AND THE MOST THAT GO ON WITH THE CARDS A ROUND HAD NO TIME FOR, beside those: a large
#: requirement is broken down to its end, where a person was asked to ask again. Each follows a
#: round that filed a card, so one that files none ends as before.
BREAKDOWN_GOES_ON = 6
#: HOW MANY TIMES A ROUND OF THE BREAKDOWN IS RUN AGAIN BECAUSE ITS WORKER WENT AWAY — restarted by
#: an install, or silent past the heartbeat — beyond its first run. A round run again is the SAME
#: round (the same `rounds_left`), not the next one, and it files nothing twice: the cards it filed
#: before are on the board, read as the requirement's own, and a front of the same title is found
#: rather than written again. Past this the person is told the breakdown did not finish.
BREAKDOWN_RE_RUNS = 3


def breakdown_workflow_id(project: str, number: int) -> str:
    """The one execution a requirement's breakdown runs as, whichever door starts it (ADR-0051
    D18, #563). The engine holds one RUNNING execution per id, on every host, and refuses a
    second start while it runs; after it ends, a new start runs again — a retry is allowed."""
    return f"beeverforge-product-breakdown-{project}-{number}"


def parse_breakdown_id(wf_id: str) -> tuple[str | None, int | None]:
    """`(project, requirement)` of a breakdown's execution id (`breakdown_workflow_id`), and
    OpenFactory 0.7's prefix read the same until 1.0. `(None, None)` for an id of another shape.

    THE REQUIREMENT IS WHAT FOLLOWS THE LAST DASH and the project everything between: a project
    name may carry dashes, the number never does. The id is spelled here and nowhere else."""
    from beeverforge.runtime.temporal import FORMER_WORKFLOW_ID_PREFIX

    own = breakdown_workflow_id("", 0)[:-len("-0")]
    for prefix in (own, FORMER_WORKFLOW_ID_PREFIX + own.removeprefix("beeverforge-")):
        if wf_id.startswith(prefix):
            project, _, number = wf_id[len(prefix):].rpartition("-")
            if project and number.isdigit():
                return project, int(number)
    return None, None


def breakdown_re_runs() -> int:
    """How many times a round of the breakdown is run again when its worker went away, as THIS
    build knows it: the workflow's bound `BREAKDOWN_RE_RUNS` where the workflow runs a round again,
    and 0 where it does not (a restart then ends the breakdown). Read by name, so what a restart
    report promises is what the workflow in the same tree does, never more."""
    return int(globals().get("BREAKDOWN_RE_RUNS", 0))


class ProductQueueInput(BaseModel):
    """What should start next, proposed ON THE WORKER.

    `propose_queue` reads the client's board and then runs an agent pass to ORDER it — the
    readiness is arithmetic and true whatever the model says, the ordering is the judgement — so
    it carries the same constraint `product_ask` and the breakdown do, and reaches the worker by
    the same route rather than a third one."""

    project: str
    limit: int = 20  # `product.queue.PROPOSED_AT_ONCE`


class ProductCardInput(BaseModel):
    """One card rewritten by the product role, ON THE WORKER.

    ONE MODEL FOR TWO VERBS, and only because they are genuinely the same shape: `refine` and
    `align_card` both check `may_act`, read the board, run ONE agent pass over a single card and
    then write the ticket body. Same timeout, same reason not to retry — rewriting a client's
    ticket twice is not idempotent. A third verb that differed in any of those would get its own
    model rather than a wider `verb`, because the moment the field stops meaning "which of two
    identical things" it stops documenting anything.

    `requirement` is only read for `align`; `refine` ignores it. Kept explicit rather than
    optional-by-convention so a caller that forgot it is refused by name."""

    project: str
    number: str
    verb: str
    requirement: int = 0
    actor: str = ""


class ProductBaselineInput(BaseModel):
    """The brownfield first pass — the whole codebase read and written up, ON THE WORKER.

    IT WRITES. `ProductModule.baseline` runs one whole-repository agent survey and opens a pull
    request on the client's documentation repo (branch `product/baseline`). Idempotent by asking
    the forge first: a second run finds the open proposal and reports `existed`, which is what
    makes the bounded retry below safe.

    `actor` IS CARRIED BECAUSE THE MODULE CANNOT ASK. `baseline` is one of four verbs documented
    as writing without checking `may_act` — its gate is "one layer up" — so the row asks, and this
    field is what the row's answer travels on."""

    project: str
    actor: str = ""
    via: str = ""
    areas: list[str] | None = None


class ProductNeedsActionInput(BaseModel):
    """What is parked and WHOSE PROBLEM IT IS, classified on the worker.

    IT LOOKS LIKE A READ AND SPENDS LIKE A WRITE, which is the whole reason this input exists.
    `review_needs_action` composes a git worktree of both repositories and then runs ONE MODEL
    CALL PER PARKED TICKET (`product/module.py`) — up to `limit` of them. Its sibling
    `triage_board` spends nothing and is answered in-process, so copying that row's shape here
    would run an agent inside the panel container: a place that has the harness binary and
    neither its token nor the docker socket. That failure passes every test in this repository
    and appears only in production.

    `limit` IS THE BUDGET, not a page size. It is what stands between a board with three hundred
    parked tickets and three hundred model calls."""

    project: str
    limit: int = 10
    #: WHERE THE REQUEST CAME FROM, carried rather than defaulted. `ProductModule`'s default was a
    #: chat vendor's name, and is `"api"` — either one is a false statement the day the
    #: row is reached from the other surface, in the record that says who asked for a pass that
    #: spends money.
    via: str = ""


class ProductSayInput(BaseModel):
    """One message to the product role, as `ProductSayWorkflow` carried it — KEPT FOR THE
    WORKFLOWS ALREADY IN FLIGHT, and for nothing else (#266 slice 3). Remove after one release.

    The row no longer starts a workflow per message: every message goes through the door
    (`product/door.py`) onto its conversation's workflow (`Arrival`, `ConversationWorkflow`). A
    `ProductSayWorkflow` started before the deploy still replays with this payload, and its
    activity now answers "ask again" (`activities.product_role_say`), as `ProductAskInput`'s did
    one slice earlier.

    WHAT IT WAS (#266 slice 2). It was the conversational half of two — `product_ask`
    drafted without settling, this settled without drafting — and both halves are now the engine's
    one turn: it settles, reads the intents, answers, and stages what the role heard as work, so a
    typed "sim" confirms what the panel staged.

    `thread` IS THE CONVERSATION'S IDENTITY, and it travels rather than being derived: the Slack
    package keys history by thread, the panel by project, and a row that invented one would split
    a single conversation across two memories or merge two clients into one."""

    project: str
    message: str
    thread: str = ""
    asked_by: str = ""
    #: the transport the message arrived through — provenance for every gate the turn reaches
    #: (`may_act`), so a "funcionou" typed in the panel is recorded as the panel's and not as the
    #: channel's. Empty means "the row did not say", and the worker reads that as `api`.
    via: str = ""
    #: the message's own id, minted by the row, so each reply names the message it answers and
    #: the workflow id names one message rather than a hash of its words (ADR-0051 D1). Empty for
    #: an input written before it existed; the engine mints one then.
    id: str = ""


# ── the one door and the conversations behind it (#266 slice 3, ADR-0051 D1–D6) ────────────────

class Arrival(BaseModel):
    """One message admitted to a conversation — the payload of the signal the door sends.

    FLAT, AND THE ENGINE'S `Message` IS NOT IMPORTED HERE: this module is read inside the
    workflow's sandbox, and what crosses into a workflow's history is data a replay reads back,
    never a class whose import pulls in the product role. The door builds it from the `Message`
    and the workflow hands it back to the worker as a `TurnInput`.

    `id` IS THE DEDUPLICATION KEY: a transport that sends the same message twice — a retry, a
    double click — is one turn, answered once (`ConversationWorkflow` keeps the ids it has seen).
    `fast` is the door's reading that the message only asks to be shown something
    (`engine.reads_only`): decided at the door, where the word list is, so a replay never re-reads
    a regex that changed under it. `replies` is non-empty only for an INTERNAL EVENT — the outcome
    of an asynchronous task, already recorded, published without a turn. `language` and
    `agent_name` are the project's, for the few sentences the conversation says in its own voice
    (the hand-off at the bound, the apology when a turn could not be run at all)."""

    id: str
    project: str
    conversation: str
    room: str = ""
    speaker: str = ""
    text: str = ""
    in_reply_to: str = ""
    source: str = ""
    fingerprint: str = ""
    via: str = ""
    language: str = ""
    agent_name: str = ""
    fast: bool = False
    #: the project's role is a session: the conversation writes none of its own sentences (hand-off
    #: at the bound), the role speaks. Absent in an old history: False, as it was
    session: bool = False
    replies: list[dict] = Field(default_factory=list)
    #: What the speaker was looking at (#266 slice 5) — the page context the row ADMITTED
    #: (`product/page.py::admit`), carried to the turn as data, never re-read from a browser.
    context: dict[str, str] = Field(default_factory=dict)
    #: The files the message carries (#336) — `{id, name, type, size}`, never their bytes.
    attachments: list[dict] = Field(default_factory=list)
    #: WHAT THE DOOR KNOWS OF WHO THE MESSAGE IS FOR (#266 slice 6, ADR-0051 D14): the conversation
    #: is a `direct` one with the role; the transport detected the role mentioned
    #: (`mentions_role`); the product's memory holds the role speaking in this conversation before
    #: (`took_part`, read only for a reply that neither of the others made addressed). The
    #: conversation adds the one thing only it knows — whether the role has been addressed in it
    #: since — and asks `product/addressing.py::why_addressed`. `mentions_role` DEFAULTS TO YES for
    #: one reason only: an arrival admitted before this existed was always turned, and a replay of
    #: its history must read it the same way; the door always says it.
    direct: bool = False
    mentions_role: bool = True
    took_part: bool = False
    #: The conversation is one THE PLATFORM OPENED TO ASK this speaker something — a needs-action
    #: conversation — so the message is for the role whatever it mentions (ADR-0051 D14 as
    #: amended). The door reads it from the conversation's registry (`action_sessions.asks`).
    #: Defaults to no, so an arrival admitted before it existed is read as it always was.
    asked: bool = False
    #: WHAT KIND OF ITEM THIS IS in the conversation's line (#267 slice 3). "" is a message — or,
    #: with `replies`, the answer to one, published the moment it arrives. `EVENT_KIND` is
    #: something that HAPPENED, which the role announces (`door.announce`): it carries its replies
    #: like an answer, answers nobody, and waits its turn behind the turn in progress. Defaults to
    #: a message, so a history written before this reads every arrival as it always did.
    kind: str = ""
    #: WHEN IT WAS SAID (#394) — the door's moment, stamped on the message where it came in
    #: (`engine.Message.at`) and carried to the worker, which records the person's line under it:
    #: a turn run again after its worker died writes the same row, never a second one. Empty for
    #: an arrival admitted before this existed; the worker's clock stands in, as it always did.
    at: str = ""


#: The kind of an arrival that is an event the role announces, not a message (`Arrival.kind`).
EVENT_KIND = "event"


class OverheardInput(BaseModel):
    """A message NOT addressed to the role, to be kept — and nothing else (#266 slice 6, D14).

    Recorded in the product's memory, marked as overheard, so it can be searched and is never put
    in a turn's prompt. No model, no ceiling, no reply: `ConversationWorkflow` hands it here
    instead of to a turn."""

    project: str
    conversation: str
    room: str = ""
    speaker: str = ""
    text: str
    id: str
    in_reply_to: str = ""
    #: When it was said (#394): the row it is kept under, so a retried keep is one row.
    at: str = ""


class ConversationInput(BaseModel):
    """What one conversation's workflow starts with — and what it carries across continue-as-new.

    `product` is the PRODUCT's key (`product/key.py`), never a registry project's: two registry
    projects of one product share one conversation key space, so the same conversation reached
    from either page is one workflow and one queue (ADR-0051 D2, D3). `debounce_seconds` and
    `bound_seconds` are the door's configuration at the moment it started the conversation
    (`door.Settings`), carried rather than read, because a workflow may not read its environment.

    `seen`, `outbox` and `pending` are the state a continue-as-new hands to the next run: the
    message ids already admitted (so a retry arriving after the new run began is still one
    message), the replies published recently (so a waiter that asked just before the move still
    finds its answer), and — only if a message was admitted in the same instant — what was not
    yet turned. `seq` is the number the last thing heard or published was given, so the panel's
    socket, which reads the conversation by that number (`ConversationWorkflow.watch`), is never
    handed a count that started again under its cursor. `joined` is whether the role takes part
    in the conversation yet — addressed in it, or published in it (#266 slice 6, ADR-0051 D14) —
    so a reply written after the move is still read as one; `overheard` is what was kept and not
    yet recorded when the run moved on."""

    product: str
    conversation: str
    debounce_seconds: float = 3.0
    bound_seconds: float = 90.0
    seen: list[str] = Field(default_factory=list)
    outbox: list[dict] = Field(default_factory=list)
    pending: list[Arrival] = Field(default_factory=list)
    seq: int = 0
    joined: bool = False
    overheard: list[Arrival] = Field(default_factory=list)


class TechLeadStopInput(BaseModel):
    """One stop told to a project's tech lead, where the tech lead is a session (#1294): what
    stopped, in the factory's words, and how many times it was told before."""

    project: str
    key: str
    text: str
    card: str = ""
    before: int = 0


class TurnInput(BaseModel):
    """One turn of a conversation, handed to the worker: the messages ONE speaker sent while the
    role was busy or still hearing them out, as one message (ADR-0051 D5's coalescing).

    `id` is the last of them — the one the answer answers — and `ids` all of them, so each is
    marked answered by the one reply. `product` travels for the concurrency cap, which is keyed by
    product (`product/cap.py`); `project` is the registry project the speaker was on, which is the
    module the turn answers with."""

    product: str
    project: str
    conversation: str
    room: str = ""
    speaker: str = ""
    text: str
    id: str
    ids: list[str] = Field(default_factory=list)
    in_reply_to: str = ""
    source: str = ""
    fingerprint: str = ""
    via: str = ""
    language: str = ""
    #: The page the LAST of the turn's messages was written on (#266 slice 5): the one the answer
    #: answers, and so the one "why did this stop?" was asked beside.
    context: dict[str, str] = Field(default_factory=dict)
    #: The files the turn's messages carried (#336), in the order they were sent.
    attachments: list[dict] = Field(default_factory=list)
    #: When the LAST of the turn's messages was said (#394) — the one `id` names, and the moment
    #: the person's line is recorded under, however many attempts the turn takes.
    at: str = ""


class TurnProgress(BaseModel):
    """WHAT A RUNNING TURN IS DOING NOW, told by the worker to its own conversation (#395).

    `turn` is the turn's id (`TurnInput.id`, the last message it answers); `stage` one of
    `product.progress.STAGES`; `words` the stage in the person's language, composed on the worker
    by `voice.stage_text` — so the conversation shows it and names it in the hand-off without
    composing anything itself. PRESENCE, not a reply: the conversation keeps the latest one per
    working turn, shows it to the transports watching, and forgets it when that turn is answered —
    it is never published, recorded or read back to the model."""

    turn: str
    stage: str
    words: str = ""
    #: THE TEXT THE TURN HAS WRITTEN SO FAR (#1030), whole, and how many times it has been told:
    #: a signal that arrives out of order is read as the older one it is. Presence like the stage —
    #: shown to the transports watching, never published, recorded or read back to the model, and
    #: gone with the turn's answer. "" and 0 for a stage told alone.
    partial: str = ""
    n: int = 0


class StopAsk(BaseModel):
    """A PERSON ENDED A TURN (#1016): `turn` is the turn's id (`TurnInput.id`), `by` who asked —
    the door has checked that they may (`door.stop`). The conversation records it; the worker
    running the turn asks for it on its own short clock and ends the harness."""

    turn: str
    by: str = ""


class ReportInput(BaseModel):
    """A result coming BACK through the door: the answer of a turn that outlived its bound
    (ADR-0051 D6), sent as an internal event onto the conversation it belongs to.

    `id` is the event's own, derived from the turn's (`<turn id>:late`), so a retried report is the
    same event and is published once."""

    project: str
    conversation: str
    room: str = ""
    id: str
    in_reply_to: str
    replies: list[dict] = Field(default_factory=list)


class ProductAnswerInput(BaseModel):
    """A staged proposal ANSWERED by token, resolved ON THE WORKER (#105).

    IT IS ON THE WORKER BECAUSE OF WHAT A YES CAN BE. Most confirmations are cheap — a fact, a
    decision, a drop — but two of the nine kinds spend an agent: `accept` chains into
    `break_down` (`file_issues` runs a pass) and `align` ends in `_role().ask_json`. Which one a
    token names is not knowable until the staged entry is read, and the entry may only be read
    once, by the compare-and-swap that performs it. So the process is chosen by the WORST case,
    not the common one — a CLI on somebody's laptop or the panel's container would otherwise run
    an agent with no credential for it, which passes every test here and breaks only in
    production.

    `via` TRAVELS because it is the provenance of a write in a client's documentation: an answer
    given on the panel recorded as a Slack one is a lie in the one record that says who
    authorised the change."""

    project: str
    token: str
    approved: bool
    actor: str = ""
    via: str = ""
    #: The click's own id, minted by the page that drew its answer (#402) — the person's line is
    #: recorded under it and the answer as the reply to it, so the page finds that answer in the
    #: transcript by identity. Empty from a caller with none: the gate mints one.
    message_id: str = ""


class HoldSyncInput(BaseModel):
    """The WORKFLOW reconciling the board to a parked state. Normally the in-job orchestrator
    sets the tracker status, but a crashed/timed-out job dies before it can — leaving the ticket
    reading 'In progress' while it actually needs a human. The workflow calls this so the board
    tells the truth. `state` is a JobState value; every impediment state maps to Needs Action."""

    project: str
    issue: str
    state: str = "on_hold"
    note: str = ""
    #: Who merged the pull request by hand, for the `merged` row's `by` ("" when the job did).
    merged_by: str = ""
    #: THE JOB'S BOX, for a job that ends skipped: its kind and which change of the card it built,
    #: so one a dead worker left on the host goes with the card (`settle_ticket`). `""` for an input
    #: recorded before this field: nothing is looked for.
    sandbox: str = ""
    change: int = 0
    #: The job's pull request, for the ending row `record_outcome` writes (#609). `""` for an input
    #: recorded before this field, or a job that opened none.
    pr_url: str = ""
    #: THE SKIPPED JOB'S PULL REQUEST (`pr_url`) IS STILL OPEN FOR A PERSON (#938): the card waits
    #: in the review column and its comment says so, instead of returning to Backlog. False for a
    #: skip with no open pull request, for a discard (which closed it) and for an input recorded
    #: before this field.
    pr_left_open: bool = False
    #: THE PARK THE WORKER ALREADY APPLIED, when the box handed it back (ADR-0055 D7, #414): the
    #: id of its transition in the card's record, so this reconcile is answered from that row and
    #: the card is not parked a second time. `""` — a park the workflow made itself (a crash, a
    #: timeout, the merge watch), or an input recorded before this field — decides afresh. A SKIP
    #: carries its own (`JobWorkflow._skip_event`, #938), which the action row may have applied.
    event_id: str = ""
    #: The card's own branch, for the diagnosis to read the code the pull request holds and not the
    #: main line (#1022). `""` for an input recorded before this field: the base, as before.
    branch: str = ""
    #: THE CORRELATION ID OF THE ACTION THAT STARTED THE JOB (#43), for the ending line written
    #: into its journal; empty on a history recorded before this field or a job no action started.
    correlation_id: str = ""
    #: THE WHOLE CAUSE of a job that failed past its retries (`RunResult.failure`), for the
    #: diagnosis to read after the note, which is the short sentence. `""` for an input recorded
    #: before this field and for every park that has none.
    failure: str = ""
    #: The declared review checks the park is about (`RunResult.declared_checks`, #1206), for the
    #: diagnosis to say their findings are in the declared comment and never to suggest `skip`.
    #: Empty for every other park, and on an input recorded before this field.
    declared_checks: list[str] = []
    #: THE CONFLICT'S QUESTION this park asks (#1303), for the diagnosis to recommend one of its
    #: answers: `resume` answers it on no surface. `""` for every other park.
    asks: str = ""
    #: WHAT THE BUILDER SAID IT LACKED, part by part (`RunResult.refinement_finding`, as a mapping),
    #: and WHY THE RUN DELIVERED NOTHING (`refinement.cause_of`) — for the end of a run that found
    #: its card needs refinement (`end_for_refinement`), which routes it by that cause and builds
    #: the product owner's question from those parts, never from `note`'s prose. None and `""` for
    #: an input recorded before these fields, or an end with no finding: the note is what is said.
    finding: dict | None = None
    cause: str = ""
    #: WHAT THE RUN COST, for the ESCAPED counter (ready-before-the-lane §4): a run that ended
    #: without delivery for a cause the door should have caught is counted with its cost. None for
    #: an input recorded before this field, or a run that reported none.
    cost_usd: float | None = None
    #: THE WATCHED DEPLOY'S OWN FACTS, for a park its failure made (T3): `{status, run, run_url,
    #: stage}` — the run that failed, where to read it and the stage that failed — kept on the
    #: card's record (`facts["deploy"]`), where the roles read why a deploy failed. None for any
    #: other park, and for an input recorded before this field.
    deploy: dict | None = None
    #: THE PARK IS THE TECH LEAD'S SESSION'S before any person's: the card says so, stays in its
    #: column and nobody is told. False for every other park and every input before this field.
    lead: bool = False
    #: WHAT THE STOP IS, AS DATA (`contracts.stop.told`): its code for the card's record, and the
    #: whole entry for the diagnosis. None for a stop made before stops had a code.
    stop: dict | None = None


class ReadyForYouInput(BaseModel):
    """A pull request a PERSON must decide just entered the merge watch (#401): the product role
    tells the card's requester, in the conversation they asked in. `verdict` is the reviewer's
    reading as the workflow holds it (`JobWorkflow._verdict`), or None when there was none."""

    project: str
    issue: str
    pr_url: str
    verdict: dict | None = None
    #: the pull request's reviewers are asked on the forge too: nobody asked them while the Tech
    #: Lead's session looked at it
    ask_reviewers: bool = False


class MergedInput(BaseModel):
    """A card's pull request merged, whoever merged it (#448 slice 3): the product role tells the
    card's requester, once per card and pull request. `stages_follow` is whether the job promotes
    the change through declared stages next — the delivery is then announced only after them, so
    the requester hears this now; with none, the delivery says it at the job's end instead."""

    project: str
    issue: str
    pr_url: str
    stages_follow: bool = False
    #: Who the merge is credited to: the person who made it by hand while the job waited, who asked
    #: for it at the job's own gate, or the Tech Lead ("" when nobody of these did, or an account
    #: nobody can place). It is the row's `by`, never "the workflow" for such a merge. Only
    #: `merged_by_hand` says that it was made by hand.
    merged_by: str = ""
    #: The merge was made by hand on the forge, outside the job, and `note` says so with the commits
    #: that went in: the `merged` row of the card carries both.
    merged_by_hand: bool = False
    note: str = ""


class FileDocumentsInput(BaseModel):
    """THE DOCUMENTS A CARD DELIVERS INTO THE PRODUCT'S CONTEXT REPOSITORY, handed to the worker to
    file (T7): as the run wrote and the review read them (`RunResult.documents`), what the card
    delivers (`documents` or `both`), its pull request for `both`, and the title the commit names
    beside the card. Filing them twice files nothing twice
    (`authoring.file_delivered_documents`)."""

    project: str
    issue: str
    documents: list[DeliveredDocument]
    delivers: str = "documents"
    pr_url: str = ""
    title: str = ""


class FiledDocuments(BaseModel):
    """What filing a card's documents came to: `ok`, the commit they are on, their paths, the link
    to each where a person reads it (`delivery.document_link`), whether they were all there
    already, and — when not `ok` — why, in one sentence."""

    ok: bool
    commit: str = ""
    paths: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    existed: bool = False
    repo: str = ""
    detail: str = ""


class DeployWatchInput(BaseModel):
    """The abandoned post-merge deploy-watch child workflow's input (ADR-0005). Carries the
    merged PR so the watcher resolves the merge commit SHA itself, plus the deploy workflow to
    observe and a label for the notification. Watching only NOTIFIES; it never gates."""

    project: str
    issue: str
    pr_url: str
    workflow: str  # the deploy workflow to observe (`gh run list --workflow`)
    env: str = "dev"
    timeout_minutes: int = 30
    #: Where a person looks once it is green (`post_merge_deploy.url`). Defaulted so an in-flight
    #: watch started before #122 keeps deserialising.
    url: str = ""
    #: WHETHER THIS DEPLOY IS THE CARD'S LAST STAGE (#448 slice 5): the project declares the watch
    #: and no `environments:`, so the job left the card In review at the merge and the watch is
    #: what settles it — Done and announced when green, held for a person when not. False for a
    #: watch that only informs, and for every watch started before this field.
    delivers: bool = False
    #: WHAT THE GREEN RUN MUST HAVE PUBLISHED for the card's criteria that name it
    #: (`RunResult.expected_artefacts`): the watch looks inside the run before it says anything.
    #: Empty for a card that names none, and for every watch started before this field.
    expects: list[ExpectedArtefact] = Field(default_factory=list)
    #: THE CORRELATION ID OF THE ACTION OR JOB THAT STARTED THIS WATCH (#43), for the ending line
    #: it writes into the card's journal; empty on a watch started before this field.
    correlation_id: str = ""
    #: THE PROJECT'S TECH LEAD IS A SESSION (`JobParams.lead_is_a_session`): a deploy that did not
    #: go green goes to it before any person, and nobody's channel hears of it. False for every
    #: watch started before this field.
    lead_first: bool = False


class RunContentsInput(BaseModel):
    """What the green run the watch saw published, against what the card's criteria name."""

    project: str
    issue: str
    run_url: str | None = None
    env: str = "dev"
    expected: list[ExpectedArtefact] = Field(default_factory=list)


class DeployStatusInput(BaseModel):
    """One deploy-status probe: read the deploy workflow's run on a merge commit (ADR-0005)."""

    project: str
    #: The card, whose repository the pipeline is of (C-18): a watch started before this field names
    #: none, and reads the project's own as it did.
    issue: str = ""
    pr_url: str
    workflow: str


class DeployFailureInput(BaseModel):
    """Why the watched deploy on a card's merge commit failed (T3): read once, by the watch that saw
    it fail, for the card's record and for the one telling of the operators."""

    project: str
    issue: str
    pr_url: str
    workflow: str
    env: str = "dev"
    #: What the watch saw: "failure", "timeout" (never seen to finish), or "" from a watch older
    #: than this field — so a deploy never seen to finish is never recorded or told as failed.
    watched: str = ""


class DeployNotifyInput(BaseModel):
    """Emit the deploy-watch's outcome via the project's notifier (ADR-0005)."""

    project: str
    issue: str
    status: str  # "success" | "failure" | "timeout"
    env: str = "dev"
    run_url: str | None = None
    #: Where a PERSON looks, from the manifest's `post_merge_deploy.url` (#122). Carried on the
    #: input rather than read inside the activity so the WORKFLOW's history records the address
    #: that was actually announced — a manifest edited mid-watch cannot rewrite what was said.
    url: str = ""
    #: THE WATCH DELIVERS THE CARD (its deploy is the card's last stage): a failure is then the
    #: park of a merged card, and the one telling of the operators carries the failing stage, its
    #: link and the end of its log (`later_deploy.for_operators`) — said by this activity, once, and
    #: by no other
    delivers: bool = False
    #: A GREEN RUN THAT DOES NOT CONFIRM THE CARD (`run_contents`): what the operators are told in
    #: place of "green", and — for a watch that does not settle the card — what the card is told.
    #: `""` for any other outcome.
    told: str = ""
    note: str = ""


class PollInput(BaseModel):
    """One poller tick: which sandbox new jobs run on."""

    sandbox: str = Field(default_factory=default_sandbox)


class ScanInput(BaseModel):
    project: str
    board_owner: str
    board_number: str
    pickup_status: str = "TO-DO"


class StartJobsInput(BaseModel):
    project: str
    issues: list[str]
    #: The column the cards wait in, read again as they start for each one's place in it (#507).
    pickup_status: str = "TO-DO"
    sandbox: str = Field(default_factory=default_sandbox)


class CoordinatorItem(BaseModel):
    """A parked decision handed to the project's tech-lead coordinator for a humanized take.
    Carries the JobWorkflow id so the coordinator can signal its advice back to that job."""

    project: str
    issue: str
    job_id: str
    kind: str = ""  # plan | merge | impediment | rate_limit …
    question: str = ""
    context: str = ""
    options: list[dict] = []  # [{key,label,consequence,recommended}]
    note: str = ""
    #: The declared checks (`checks:` in the manifest) the park is about, whose findings are in the
    #: comment the project declared for them (#1206). Empty for every other park, and on every
    #: item recorded before it.
    declared_checks: list[str] = []


class CoordinatorSayInput(BaseModel):
    """A one-line update the coordinator narrates (a ticket picked up, a merge, a deploy). Shown
    as a panel toast now; the SAME data is what a Slack/PO bot will post later (API-first)."""

    project: str
    text: str
    kind: str = ""  # pickup | merge | deploy | ...


class CoordinatorInput(BaseModel):
    """The always-alive coordinator's input — one per project. `seq0`/`recent` carry the message
    log across continue-as-new so ids stay monotonic and the panel doesn't lose recent toasts."""

    project: str
    seq0: int = 0
    recent: list[dict] = []


class JobMetricsInput(BaseModel):
    """Cost/effort telemetry the workflow persists on completion (observability.metrics → the
    cost dashboard). Carries the per-invocation breakdown (agent_runs, from the RunResult) plus
    the job summary — final state, wall-clock seconds, total cost, PR. `ts` is the ISO completion
    time the workflow stamps (deterministic: workflow.now()), reused as each record's sort key."""

    project: str
    issue: str
    ts: str
    state: str = ""
    title: str = ""
    wall_s: float | None = None
    total_cost_usd: float | None = None
    pr_url: str = ""
    # which A/B arm the run was in (off | injected | unavailable) — ADR-0017's gate dimension
    knowledge: str = ""
    # each: {role, model, harness, cost_usd, num_turns, input_tokens, output_tokens}
    agent_runs: list[dict] = []
    #: THE JOB'S OWN NUMBERS (#507): its cumulative turns and the budget they are read against,
    #: and the lane/queue context it ran in. Defaults keep a payload written before them valid;
    #: an absent `spent_turns` stays None so the row sums the runs rather than reading 0.
    spent_turns: int | None = None
    effort_budget_turns: int | None = None
    lanes: int | None = None
    queue_position: int | None = None


class KnowledgeRefreshInput(BaseModel):
    """The post-merge Knowledge Pipeline run for one project (§11 / §22). `issue` is carried for
    the log line only — the refresh is about the BASE BRANCH's new state, not about one ticket."""

    project: str
    issue: str = ""


class KnowledgeBehindInput(BaseModel):
    """A refresh of the code map that failed every try: the project, the merge it was for (`""` for
    the schedule's), why — the last real cause the tries ended with, `""` when every try was
    interrupted — how many times it was tried, and whether the last try was INTERRUPTED (its worker
    stopped answering, as when it is restarted) with the step it was on. The defaults keep a
    payload written before the last two existed valid."""

    project: str
    issue: str = ""
    why: str = ""
    tries: int = 1
    interrupted: bool = False
    step: str = ""


class BoxProveInput(BaseModel):
    """One project's box proof asked through the `box_prove` row, run on the worker (#237): the
    row's own values, so the worker proves exactly what was asked and resolves the box and the
    image where the proof runs."""

    project: str
    repo: str = ""
    ref: str = ""
    image: str = ""
    sandbox: str = ""


class OnboardInput(BaseModel):
    """One project's onboarding asked through the `onboard` row, run on the worker (#237): the
    repositories the row resolved and its own values, and WHO ASKED — the context step performs
    `product_init` as them, so a credential that may not change the installation is refused there
    on the worker exactly as it would be in the request."""

    project: str
    sources: list[str] = Field(default_factory=list)
    with_preview: bool = False
    sandbox: str = "container"
    skip_context: bool = False
    #: skip what an earlier onboarding left open (#215)
    resume: bool = False
    asked_by: str = ""
    display: str = ""
    via: str = ""
    #: the asker's areas, or None for an unscoped caller — `Actor.scopes`' own distinction
    scopes: list[str] | None = None


class ReviewLoopInput(BaseModel):
    """A merged ticket whose independent review rejected it or raised something critical.

    Carried as its own input rather than the whole ReviewResult: the workflow already decided this
    is worth following up, and shipping the full review through an activity boundary would move a
    lot of text to re-derive a judgement that has been made."""

    project: str
    #: `str`, like every other `issue` in this file (#69). It was the ONE `int` among eighteen,
    #: and it is constructed from `JobParams.issue`, which is a `str` — so on a Jira/ADO
    #: deployment pydantic REFUSED to build this input, the workflow's `except Exception` around
    #: the call swallowed it, and the review finding was announced once and never chased. The
    #: whole open-loop mechanism (ADR-0021) could not start on those deployments, and the log line
    #: said only "could not record the review finding for follow-up".
    issue: str
    decision: str
    score: int = 0
    detail: str = ""
    pr_url: str = ""


# ── a preview of the product, on demand (ADR-0050 D6; the design on #265, §5.5) ─────────────────


class PreviewWatching(BaseModel):
    """A unit that is UP and being watched, carried across the workflow's own continue-as-new: a
    preview lives up to a week, and a history that grew by a watch every minute for a week would
    outgrow what the engine keeps. The new run picks up the watch; it does not start anything."""

    expires_at: int


class PreviewParams(BaseModel):
    """The input of `PreviewWorkflow` — one unit of one project (`preview--<project>--<unit>`).

    `runtime` IS STAMPED, NOT LOOKED UP, for the box's reason (`JobParams.sandbox`): the kind
    decides which daemon agent-written code runs on, so it is the deployment's, read where the
    params are built and carried to the workflow as data; the row itself is built by an activity
    (`adapters/preview/registry.py`'s two-lookup rule). `start_timeout_minutes` is the operator's
    (`PreviewPolicy`), read by the row that starts the workflow, because the workflow sets its
    activities' timeouts and may not read a registry."""

    project: str
    unit: str
    started_by: str = ""
    runtime: str = Field(default_factory=default_preview_runtime)
    start_timeout_minutes: int = 30
    #: How often a live unit is looked at. A crashed exposed service is `failed` within this.
    watch_seconds: int = 60
    watching: PreviewWatching | None = None


class PreviewStepInput(BaseModel):
    """What every preview activity is told: which unit, on which runtime, on whose behalf — and,
    for the ends, why."""

    project: str
    unit: str
    runtime: str
    started_by: str = ""
    start_timeout_minutes: int = 30
    why: str = ""
    #: False on a rebuild's down: the unit is about to start again, and an `ended` record in
    #: between would be a card that says it is over while it is being rebuilt.
    record: bool = True


class PreviewPlanInput(BaseModel):
    step: PreviewStepInput
    layout: Layout


class PreviewUpInput(BaseModel):
    step: PreviewStepInput
    plan: PreviewPlan


class PreviewStepResult(BaseModel):
    """What a bring-up step answered. `ok` False has already been recorded, with every reason, by
    the step itself; the workflow only needs to know it is over."""

    ok: bool
    why: str = ""
    layout: Layout | None = None
    plan: PreviewPlan | None = None
    expires_at: int = 0


class CardTestsRun(BaseModel):
    """The project's pipeline a person asked to run for a card's tests, and where its result is
    told (`runtime/temporal/card_tests.py`)."""

    project: str
    card: str
    pipeline: str
    branch: str
    by: str = ""
    display: str = ""
    #: the conversation it was asked in; "" for the Tech Lead's, whose thread is the project's
    conversation: str = ""
    language: str = ""


class CardTestsTold(CardTestsRun):
    """That run as it goes: whether it was asked for, the run there was before, and its own id
    once it ended."""

    asked: bool = False
    before: str = ""
    run: str = ""


class CardComment(BaseModel):
    """One person's comment, by where it is: its words stay on the card."""

    project: str
    card: str
    comment: str
    #: the minutes a comment started before 2026-12-17 was handed to wait for its turn; none is
    #: started with any now — the turn is taken in the worker's line (`techlead/comment_room.py`)
    wait: int = 0
    #: for the note that its answer is delayed: how many answers come first
    ahead: int = 0
    #: whether the Tech Lead is handed the comment whole while the prompt has room: set
    #: by the workflow behind its own marker, so a comment begun before it is quoted as it was
    whole: bool = False


class CardCommentReply(CardComment):
    """What the Tech Lead answers that comment, worked out and not posted yet."""

    text: str = ""
    outcome: str = ""


class CardCommentMerge(CardComment):
    """The merge that comment authorised for what the pass it asked for leaves: the passes the job
    has `left` then, and whether this look is the last (`comments.the_authorised_merge`)."""

    left: int = -1
    last: bool = False
