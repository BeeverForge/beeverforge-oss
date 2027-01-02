"""Results of running the platform's own steps.

Key ADR-0001 principle (D-11): the *platform* runs the validation commands and
reads their exit codes. It does not believe the agent that claims it ran them.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import (
    BaseModel,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
)

from beeverforge.contracts.decision import DecisionRequest
from beeverforge.contracts.manifest import PostMergeDeploy
from beeverforge.contracts.refinement import RefinementFinding
from beeverforge.contracts.review import ReviewResult
from beeverforge.contracts.review_threads import ThreadAnswer
from beeverforge.contracts.state import JobState
from beeverforge.contracts.stop import Stop


class AgentRunResult(BaseModel):
    """What a CodingAgentAdapter reports back after an execution/repair pass."""

    ok: bool
    #: THE JOURNAL'S SHORT FORM of the agent's final message, not the message: Claude's adapter
    #: caps it at ~1000 characters with no marker. Whatever must carry the WHOLE message — the pull
    #: request's `AGENT_ACCOUNT_HEADING` section (#627) — reads `agent.base.final_text(res)`.
    summary: str = ""
    cost_usd: float | None = None  # from `claude -p --output-format json`
    # Human-readable trace of what the agent did (e.g. "Edit app/health.py",
    # "Bash: pytest") — parsed from the stream so the orchestrator can journal it
    # without knowing which agent produced it.
    actions: list[str] = Field(default_factory=list)
    # an infra pause (not a code failure): the agent hit a usage limit or an auth
    # problem. reason ∈ {"rate_limit", "auth"}; retry_at set only for rate limits.
    pause_reason: str | None = None
    retry_at: str | None = None
    # How many agent turns this invocation consumed — the agnostic effort currency feeding the
    # ticket-wide budget (ADR-0013 D4). None when the adapter doesn't report turns.
    num_turns: int | None = None
    # Cost-telemetry dimensions (observability.metrics): which model tier + harness produced this
    # result, and the token usage. Agnostic strings/ints any adapter can fill; None when unknown.
    model: str | None = None          # opus | sonnet | haiku | …
    harness: str | None = None        # the adapter identity, e.g. "claude_code"
    input_tokens: int | None = None
    output_tokens: int | None = None
    # What the prompt cache served and wrote, where the harness says (lot 6): `input_tokens` is only
    # the input that was neither. None when the harness does not report it.
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    #: of what it wrote, how much was written to live an hour (the rest lives five minutes), the
    #: model that answered, by the id it answers with, and whether a `subscription` or the `api`
    #: paid; None where nobody can say (`observability/cache_saving.py` reads the three)
    cache_creation_1h_tokens: int | None = None
    served_model: str | None = None
    paid_by: str | None = None
    #: what it sent that the provider had kept once and had to read again from the beginning, in
    #: tokens by why: a session went on after its cache `expired`, on another `credential`, after a
    #: pass was `paused`, or with what is sent first `changed`; or a `tool_call` inside the run
    #: outlasted the cache. {} when nothing was; None where the harness does not say
    read_again: dict[str, int] | None = None
    # Which credential of the pool produced this result — AGNOSTIC telemetry any adapter with
    # a credential pool can fill ({index, total, id, rotated}). The core just surfaces it (panel
    # token visibility + proof that failover happens); it never reads the actual token. None for
    # a keyless/single adapter. (Claude fills it from its token pool — the detail stays there.)
    credential: dict | None = None
    # OPAQUE resume token an adapter emits on a resumable pause and consumes on resume (C2):
    # the core round-trips it without interpreting it, so a Claude session id or a Codex handle
    # both work. None → nothing to resume (fresh run). Adapter-private meaning; core-agnostic.
    resume_handle: str | None = None
    raw_output: str = ""
    # THE BOX STOPPED THIS PASS AT ITS WALL (#980). Set only by `agent.base.wall_result`. The box
    # kills only the shell it started, so the harness and whatever it spawned may still be running
    # and writing. Read here rather than from `TIMEOUT_MARKER` in `raw_output`, which keeps only
    # the tail.
    walled: bool = False
    # HOW OFTEN IN A ROW THE HARNESS ENDED WITHOUT SAYING IT HAD (#1125): 0 for a run that reported
    # its end; 1 for a stream with no result event, the shape of a process that was killed; 2 when
    # its session was continued once and ended the same way. The adapter that can continue the
    # session does; at 2 nothing continues it again by itself.
    missed_results: int = 0


class ConflictRecord(BaseModel):
    """One time the merge step met a change that did not fit its base (#1303): what it tried and
    how it ended (`orchestrator/conflict_record.py`)."""

    #: "conflict": the same lines; "red": a clean rebase whose gates then failed
    kind: str = "conflict"
    files: list[str] = Field(default_factory=list)
    #: the cards whose change was merged to the base in those files, where a commit names its card
    cards: list[str] = Field(default_factory=list)
    #: what was tried, in order: "derived" (the files' own command), "pass" (the integrator's),
    #: "repair" (a red gate's), "merge" (git alone)
    steps: list[str] = Field(default_factory=list)
    #: the gates on the result: "green", "red", or "not run"
    gates: str = "not run"
    #: the step that settled it, or what came after: "again" (the card is built again), "stopped"
    #: (a usage limit; it is taken up again), "person" (one was asked), "over" (the pull request
    #: was merged or closed meanwhile), or "failed" (the step raised, and the job ended or held as
    #: it would have)
    ended: str = ""
    cost_usd: float | None = None
    seconds: float = 0.0


#: What one invocation says of the prompt cache, and what working out its saving needs. Carried
#: together, from the harness's result to the stored row.
CACHE_FACTS = ("cache_read_tokens", "cache_creation_tokens", "cache_creation_1h_tokens",
               "served_model", "paid_by", "read_again")


def cache_facts(said: object) -> dict[str, Any]:
    """`CACHE_FACTS` of a result, a review or a stored run; None for each it does not say."""
    read = said.get if isinstance(said, dict) else lambda name: getattr(said, name, None)
    return {name: read(name) for name in CACHE_FACTS}


class AgentRunMetric(BaseModel):
    """The cost/effort of ONE agent invocation within a job — the per-model / per-harness detail
    the orchestrator collects so the telemetry sink can persist spend by dimension. Kept in the
    contract layer (no observability dependency) so machine.py can fill it as it runs each pass."""

    role: str  # planner | executor | repair | recovery | review | diagnose | chat
    model: str = ""
    harness: str = ""
    cost_usd: float | None = None
    num_turns: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    #: None is "the harness did not say", never zero; so is a pass recorded before these existed.
    #: They are `AgentRunResult`'s, by the same names (`CACHE_FACTS`)
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    cache_creation_1h_tokens: int | None = None
    served_model: str | None = None
    paid_by: str | None = None
    read_again: dict[str, int] | None = None

    # -- what the pass DID, not only what it cost (observability.trajectory) ---------------------
    # Cost and turns say how much was spent; these say on what. They are the instruments for the
    # two questions an operator asks about a factory and that nothing here could answer — is it
    # fast, is it cheap — and their raw material was already being parsed on every pass and thrown
    # away.
    #
    # NONE IS "NOT MEASURED", NEVER "ZERO". A harness with no stream reader, and a pass whose
    # output was not captured, both leave these None — because a recorded 0 would say the agent
    # called no tools, which is a measurement nobody took and the exact failure the trajectory
    # module exists to avoid.
    tool_calls: int | None = None
    #: calls whose key had already been seen. NOT automatically waste — re-reading a file after
    #: editing it is correct — but a run whose repeats dominate its calls is one to look at.
    repeated_calls: int | None = None
    #: calls for a tool this invocation never granted; the CLI denied them, so they are pass spent
    #: asking for something that was never going to arrive
    refused_calls: int | None = None
    #: model steps before the first edit — the exploration tax. None also when the pass edited
    #: nothing, which is why it is never summed across passes: it is a per-pass shape.
    turns_to_first_edit: int | None = None


class FailingTests(BaseModel):
    """The tests a failed gate's WHOLE output names, for a tool whose last lines do not
    (`orchestrator/dotnet_tests.py`). `unread` is why they could not be told, and then there is no
    name here: a list that might be partial is never read as the whole of it."""

    names: list[str] = Field(default_factory=list)
    unread: str = ""


class CountedTests(BaseModel):
    """How many tests a check ran and how they ended, as its tool's own summary said it
    (`orchestrator/tests_counted.py`). None is "the output did not say", never 0."""

    #: the tests the run was to execute: pytest's `selected` figure when it prints one
    collected: int | None = None
    passed: int | None = None
    failed: int | None = None
    skipped: int | None = None
    errors: int | None = None
    #: tests left out by a selection (`-k`, `-m`), which `collected` does not count
    deselected: int | None = None
    #: whose summary was read: "pytest", "dotnet", "jest", "vitest"
    tool: str = ""


class ValidationResult(BaseModel):
    """One declared validation command, run by the platform (not the agent)."""

    name: str  # e.g. "test", "lint", "security"
    command: str
    exit_code: int
    passed: bool
    output_tail: str = ""  # last N lines, for the PR/report
    #: What a red gate said about each failed test (`failed_tests_said`, #1124), for the pass that
    #: repairs it. NOT SERIALIZED: it is read in the process that ran the gate, and the result
    #: crosses the engine, which keeps every copy of what crosses it. The journal keeps its own.
    failures: str = Field(default="", exclude=True, repr=False)
    #: The tests and test files it ran, when it was not the whole gate: the check of a repair on
    #: what the repair can have changed (`scoped_gate`, #1124). `command` stays the gate's own.
    #: PASSED WITH THIS SET IS NO VERDICT: the whole gate is run before anything is opened.
    ran_only: list[str] = Field(default_factory=list)
    #: Reported, never blocking (C-37). The field is on the RESULT and not only on the manifest
    #: because everything downstream — the merge decision, the repair loop, the PR body, the panel
    #: — reads results, and a consumer that had to re-derive the policy from the manifest is a
    #: consumer that will forget one branch. Default False: a gate that quietly stopped blocking
    #: is the dangerous direction of this change.
    advisory: bool = False
    #: The shell's own line when the command never RAN — the tool is not in the box, or is there
    #: and not executable. Empty for every gate that ran, whatever it then said about the code.
    #:
    #: `passed` STAYS FALSE, and that is deliberate: an unrun gate has proven nothing, and reading
    #: "could not run" as "fine" is the one direction this codebase never takes. What changes is
    #: who is asked to act. A failing gate is a diff to repair; a gate that could not run is a box
    #: to fix, and no agent can install `ruff` — three paid attempts later the job parked as
    #: "validations failed after 3 repair attempt(s)", a sentence about code, for a missing tool.
    unrunnable: str = ""
    #: How long it had and what gives it more, when it was stopped at its time (`gate_time`): it
    #: says nothing of the code, neither good nor bad. `passed` stays false. NOT SERIALIZED, as
    #: `failures`: it is read where the gate ran, and `output_tail` says it to everybody else.
    out_of_time: str = Field(default="", exclude=True, repr=False)
    #: Which tests failed, for a gate whose tool says so above the lines that are kept. None for
    #: every other gate, whose `output_tail` is read.
    failing: FailingTests | None = None
    #: EVERYTHING IT PRINTED, for whoever is in the same walk: what is red on the base is cut out of
    #: it and held against it, and the last lines may not have the failure. It travels nowhere.
    whole: str = Field(default="", exclude=True, repr=False)
    #: How long the command took as the factory saw it, on the wall the limit is applied to; None
    #: when not measured, and so are the two below for a check that could not run. NOT SERIALIZED,
    #: as `failures`, nor are they: a measurement is a record, kept by the job's journal, and no
    #: part of a brief.
    seconds: float | None = Field(default=None, exclude=True, repr=False)
    #: The time it had.
    limit_seconds: int | None = Field(default=None, exclude=True, repr=False)
    #: The tests its output counted; None when it counted none.
    tests: CountedTests | None = Field(default=None, exclude=True, repr=False)

    def __eq__(self, other: object) -> bool:
        """Two of them are one by what travels, so one that came back from a run's history is the
        one that went in."""
        return isinstance(other, ValidationResult) and self.model_dump() == other.model_dump()

    @model_serializer(mode="wrap")
    def _as_it_was_without_them(self, dump: SerializerFunctionWrapHandler) -> dict[str, object]:
        """A gate with no such list is written as it was before there were any: what a reviewer is
        shown, and what a run's history holds, do not change for it."""
        out: dict[str, object] = dump(self)
        if self.failing is None:
            out.pop("failing", None)
        return out


class Suppression(BaseModel):
    """A gate-suppression the diff ADDED (pragma: no cover, noqa, type: ignore, nosec) —
    with where it lives, so the panel can show the human exactly what to review instead of a
    bare "forcing human review" (engineering #12). Populated for jobs run after this shipped."""

    kind: str  # normalized type, e.g. "pragma: no cover"
    file: str = ""  # path the '+' line landed in, from the diff's `+++ b/…` header
    snippet: str = ""  # the added line's text (trimmed), e.g. the function it exempts


class KnowledgeVerdict(BaseModel):
    """One file of the change as the knowledge gate judged it (ADR-0046)."""

    path: str
    verdict: str
    reason: str = ""


class HandedBack(BaseModel):
    """An OUTCOME the box reached on the card and did not write: the worker applies it through
    the card's door (ADR-0055 D7, #414).

    THE BOX'S OWN VOCABULARY, NOT THE DOOR'S. It says which state it reached and what only it
    knew about it — whether a person is the blocker (#166), and why — and the worker reads that as
    the card's event (`lifecycle/handed_back.py`). So the box needs no lifecycle of its own, and
    the contract layer names no card event.

    `event_id` IS THE WORKER'S, written once the door recorded the transition: a later activity
    applying the same outcome — the workflow reconciling a park (`mark_needs_action`) — hands it
    to the door and is answered from the card's record, never parked a second time (D5)."""

    state: JobState
    needs_person: bool | None = None
    reason: str = ""
    event_id: str = ""
    #: the stop this outcome is (`RunResult.stop`), for the card's record. None when it is none, and
    #: from a box before stops had a code.
    stop: Stop | None = None


#: WHAT THE IMPLEMENTING AGENT SAYS IT DID, ON THE PULL REQUEST (#627). Each of these has ONE
#: spelling, for `_REVIEW_HEADING`'s reason (`orchestrator/machine.py`): the body's writer and the
#: reader that amends it on every later pass must agree, and a copy that drifts fails silently —
#: the amendment never lands. The heading is never translated: it is parsed.
AGENT_ACCOUNT_HEADING = "## What the agent says it did"
#: THE CHANGE NOTES (#1196): the platform's own section of the pull request body, rewritten whole
#: by every pass that pushes from the file the pass leaves in its workspace. ONE SPELLING each,
#: for the reason above. The file is never committed (`_commit` leaves it out).
PR_NOTES_HEADING = "## Change notes"
PR_NOTES_FILE = ".beeverforge/out/pr-notes.md"
#: The notes' quoted block, counted as written in the body like `AGENT_ACCOUNT_MAX`. The forge's own
#: description ceiling can cut it further.
PR_NOTES_MAX = 4000
#: The executor's quoted block, counted AS WRITTEN IN THE BODY — after neutralising, escapes
#: included, with every `> ` prefix — because a message of short lines would otherwise roughly
#: double in size. The cut line counts differently, as the reader sees the quote.
AGENT_ACCOUNT_MAX = 2000
#: The most characters of a failure's whole text a result carries (`RunResult.failure`): its END.
FAILURE_MAX = 6000
#: One later pass's own words, flattened to one line: the cut the `agent finished:` note uses.
AGENT_PASS_WORDS_MAX = 200
#: Later passes listed; the older ones are counted, and the count accumulates across republishes.
AGENT_PASSES_SHOWN = 10
#: Every kind of later pass a line can name. A label is followed by its ordinal where a run can
#: hold several (`gate repair 2`); any other kind is refused — an unknown kind raises.
PASS_KINDS = ("recovery", "gate repair", "suppression repair", "review repair", "adjust",
              "CI repair", "adjust gate repair", "proof repair", "setup repair", "conflict repair")


class PassAccount(BaseModel):
    """One later pass's line under `AGENT_ACCOUNT_HEADING`: what kind it was, its own words (already
    one line and cut), and the head commit it pushed — "" for a pass that committed nothing of its
    own (a recovery). A pass is identified by `(kind, head)`, so the same pass republished twice
    adds its line once."""

    kind: str
    words: str
    head: str = ""

    @field_validator("kind")
    @classmethod
    def _a_known_kind(cls, kind: str) -> str:
        if re.sub(r" \d+$", "", kind) not in PASS_KINDS:
            raise ValueError(f"{kind!r} is not a pass kind this platform writes ({PASS_KINDS})")
        return kind


class SetupRepair(BaseModel):
    """THE BUILDER'S ONE TURN ON A WORKSPACE THE REPOSITORY'S OWN FILES KEPT FROM BEING PREPARED,
    as the change's record carries it: the command that failed and its exit code, the files the
    turn changed and its commit. Its commit is part of the change, so it is said wherever the
    change is: the pull request's body and the card's record, which the product owner reads.

    SEEN ON A DEPLOYMENT: a repair like this put a lint rule on the ignore list and moved the
    linter back, and asked what had happened, the product owner could not say — the repair was a
    line in a job's journal, and it cannot read the change."""

    command: str
    exit_code: int = 0
    #: the paths the turn's commit changed, as git names them, at most `SETUP_REPAIR_FILES`
    changed: list[str] = Field(default_factory=list)
    #: how many more it changed than are named here
    more: int = 0
    head: str = ""

    def _files(self) -> str:
        files = ", ".join(f"`{p}`" for p in self.changed) or "no file git could name"
        if self.more:
            files += f" and {self.more} more (only {SETUP_REPAIR_FILES} are named)"
        return files

    def said(self, *, pr_url: str = "") -> str:
        """The repair in one paragraph: what failed, what was changed, which pull request."""
        files = self._files()
        commit = f" (commit `{self.head[:12]}`)" if self.head else ""
        where = f"part of {pr_url}" if pr_url else "part of this pull request"
        return (f"The card's workspace could not be prepared: `{self.command}` failed (exit "
                f"{self.exit_code}) before any work began. The builder's one repair pass changed "
                f"{files}{commit}, and those changes are {where}.")

    def said_undone(self, *, pr_url: str = "") -> str:
        """The same paragraph once a later pass put those files back as the base has them."""
        files = self._files()
        commit = f" (commit `{self.head[:12]}`)" if self.head else ""
        where = pr_url or "this pull request"
        return (f"The card's workspace could not be prepared: `{self.command}` failed (exit "
                f"{self.exit_code}) before any work began. The builder's one repair pass changed "
                f"{files}{commit}; a later pass undid that, and none of those files differs "
                f"from the base in {where} now.")


#: How many of a repair's files its record names.
SETUP_REPAIR_FILES = 20


class DeliveredDocument(BaseModel):
    """One document a card delivers INTO THE PRODUCT'S CONTEXT REPOSITORY (T7): where it goes there
    and its text, as the builder wrote it in its workspace's outbox (`product/delivery.OUTBOX`).
    Carried by the run's result to the worker, which files it through the Documents door once the
    card's review passed; the builder never writes the context repository itself. Bounded where it
    is collected (`delivery.collect`)."""

    path: str
    text: str


class KeptWork(BaseModel):
    """WHAT A JOB THAT ENDED WITH NO ANSWER LEFT, for the job a person's answer starts (ADR-0065):
    what it stopped on, where its work is, what it had written for the product, what it had spent,
    and the answer once there is one. Kept by `runtime/kept.py`, handed to the new job as
    `JobParams.takes_up`."""

    at: str = ""
    stopped_on: str = ""
    branch: str = ""
    resume_handle: str | None = None
    documents: list[DeliveredDocument] = Field(default_factory=list)
    delivers: str = ""
    spent_turns: int = 0
    decision: DecisionRequest | None = None
    #: the answer to `decision`, in the words the next run is told it
    answer: str = ""
    #: which change of the card it was building, what was asked of it, and the passes spent
    change: int = 0
    another_pass: str = ""
    passes_spent: int = 0
    #: of those, the ones a person asked for; None when they were all counted together
    passes_asked: int | None = None
    #: passes a product admin granted beyond the project's number
    passes_granted: int = 0


#: The handle a hold carries when Resume must start from the forge's copy of the branch and not
#: continue the agent's session (#11): the work on the branch is not the work that session did.
#: Truthy, so `prepare` restores the branch; it decodes to nothing in any adapter (cold session).
#: HERE, so the runner's holds and the workflow's own park of a timed-out attempt (#259) carry the
#: one spelling.
FROM_THE_FORGE = "worktree-only"

#: The handle a resume carries when the park it resumes was written before a finished change was
#: recorded (#574): a park whose gates failed after a rebase and that names only its pull request.
#: Truthy, so the run restores the branch; it is never handed to an agent as a session handle.
OLD_RED_REBASE_PARK = "old-red-rebase-park"


#: How much of a criterion's text a result keeps beside its proof — enough to match the review's
#: check to it (`review/plan.py::checks_by_criterion` reads the first 120 characters).
CRITERION_KEPT = 300
#: The most criteria a result keeps the plan of. Not a setting: a result travels in the engine's
#: payload, two hundred of them are some 80 KB of it, and a card with more is not one cohesive
#: change. Past it the rest are one more criterion that nobody proved, which a person decides.
CRITERIA_KEPT = 200
#: How many of a change's paths a result carries (`RunResult.changed_paths`), and how long one may
#: be: a result travels in the engine's payload, and a change may touch thousands of files.
CHANGED_PATHS_MAX = 300
CHANGED_PATH_MAX = 300


def changed_of(paths) -> tuple[list[str], int | None]:
    """`(the paths a result carries, the true number)` for a change's `paths` as its diff read
    them — `([], None)` for a diff nobody could read (None)."""
    if paths is None:
        return [], None
    every = [str(p) for p in paths if str(p).strip()]
    return [p for p in every if len(p) <= CHANGED_PATH_MAX][:CHANGED_PATHS_MAX], len(every)


def tests_changed_of(paths) -> bool | None:
    """Whether a change touching `paths` adds or changes a test (`criteria.is_a_test_path`) — what a
    `test` proof needs (proof at the source). Read off THE SAME paths `changed_of` carries, before
    they are cut, so one read of the diff answers both; None for a diff nobody could read."""
    from beeverforge.contracts.criteria import is_a_test_path

    if paths is None:
        return None
    return any(is_a_test_path(p) for p in paths)


class NamedTest(BaseModel):
    """One test the builder's hand-over names for one criterion (`contracts/handover.py`), and what
    the platform found of it at the head of the change — a claim until it was looked for."""

    criterion: int  # from 1, as the card lists them
    test: str  # `file` or `file::test`
    #: it is a test of the repository at this head; None: nobody could look
    found: bool | None = None
    #: the project's own inventory of its tests lists it; None: it declares none that could say
    collected: bool | None = None
    #: the card itself names it, beside what the builder handed over: it may stand for a handed
    #: name that is gone, and it is never read back as a name the builder handed over
    by_the_card: bool = False


class ExpectedArtefact(BaseModel):
    """What one criterion seen after the merge expects of the watched run
    (`criteria.expected_artefacts`): the artefacts it names, or `[]` for "something"."""

    criterion: int  # from 1, as the card lists them
    names: list[str] = Field(default_factory=list)


#: WHY THE MERGE OF A CARD IS A PERSON'S FROM HERE: what pushed, or may have pushed, to its pull
#: request after its last review. KEYS, NOT SENTENCES: a person reads the reason on the card in the
#: project's language (`techlead.voice`, `job.after-a-pass.because.<key>`).
#:
#: passes of the job's watch: the repair of a red check, a change somebody asked for at the merge
A_REPAIR_PASS = "repair"
A_CHANGE_ASKED_FOR = "asked"
#: a builder pass of the walk that opened the pull request: it resolved a conflict with the base, or
#: repaired a check the new base turned red
A_PASS_AT_THE_MERGE = "at-the-merge"
#: this walk found the pull request already open (a resume after a park, a worker restart, a job
#: started again): what was pushed to it since its review is not known to this job
THE_PULL_REQUEST_WAS_ALREADY_OPEN = "already-open"
#: …and of a project that takes the commit that was read (read-commit): the forge said the head is
#: another commit, under the factory's own merge or under one a person had asked for
PUSHED_SINCE_IT_WAS_READ = "pushed-since"
#: the Tech Lead's session mended it on its own bench and pushed (`techlead_tools.hand_in`)
MENDED_BY_HAND = "by-hand"
#: the card waited for the main line, was told the factory goes on by itself, and what it came back
#: to is not that: its own checks failed once the line was green and no pass was left to mend them
THE_CARD_WAITED = "waited"
#: the main line it waited for is green again and the new review of what the forge holds left the
#: merge to a person (or there is no review to be had)
AFTER_THE_WAIT = "after-the-wait"
#: …the pass the Tech Lead sent to settle what the review found not met, and a new review of what
#: the factory corrected, which left the merge to a person (`LeftToAPerson` says what for)
A_CRITERION_SETTLED = "settled"
THE_NEW_REVIEW_LEFT_IT = "read-again"
#: THE FACTORY'S OWN CORRECTIONS of a change that had been reviewed. Where the project takes the
#: commit that was read, a new review of what one left decides its merge, and so does the review of
#: a change somebody asked for at the merge, which the factory makes too (ADR-0003, amended
#: 2026-12-28: the job keeps which of its asked changes are under that rule). Anything else that
#: writes to the change, and anything else a person did at its gate, leaves the merge theirs.
THE_FACTORYS_CORRECTIONS = (A_REPAIR_PASS, A_PASS_AT_THE_MERGE, A_CRITERION_SETTLED)
#: WHY THE FACTORY STOPPED ASKING FOR A MERGE NOBODY PUSHED TO: the forge refused it each time, the
#: base requires no build any more, or its checks could not be read.
THE_FORGE_REFUSED = "forge-refused"
NOTHING_VERIFIES_IT = "nothing-verifies"
ITS_CHECKS_ARE_UNREAD = "checks-unread"
WHY_IT_WAS_NOT_MERGED = (THE_FORGE_REFUSED, NOTHING_VERIFIES_IT, ITS_CHECKS_ARE_UNREAD)


class Deferred(BaseModel):
    """A CRITERION ANOTHER CARD VERIFIES (#965): its number on this card (from 1) and that card's.
    `why` is empty once it was written there and recorded here; else why it could not be: `same`,
    `closed`, `started`, `unknown` (whether it started), `missing` or `unwritten`."""

    criterion: int
    card: str
    why: str = ""


class LeftToAPerson(BaseModel):
    """One thing a new review of a corrected change leaves to a person: a KEY (`review/left.py` has
    its words, in each language), what it names, and how many there were: the names are cut, for
    this rides in the job's history."""

    why: str
    what: list[str] = Field(default_factory=list)
    n: int = 0
    #: why a criterion another card builds was not deferred to it (#965), written only when said
    undeferred: Deferred | None = None

    @model_serializer(mode="wrap")
    def _undeferred_only_when_said(self, handler: SerializerFunctionWrapHandler) -> dict:
        said = handler(self)
        if self.undeferred is None:
            said.pop("undeferred", None)
        return said


class MergeHold(BaseModel):
    """WHAT HOLDS A MERGE FOR A PERSON, named where it was decided
    (`orchestrator/merge_policy.py::hold_of`) and worded in one place (`review/holds.py::said`)."""

    kind: str  # one of `review/holds.py::KINDS`
    #: what it names: the paths, the checks, the criteria's numbers, the level
    what: list[str] = Field(default_factory=list)
    #: how many of its criteria it is about, or passed (`by-hand`), and how many the card has
    n: int = 0
    total: int = 0
    #: why a criterion the review says another card builds was not deferred to it (#965). Written
    #: only when there is one: every other hold is written as it was before the field.
    undeferred: Deferred | None = None

    @model_serializer(mode="wrap")
    def _undeferred_only_when_said(self, handler: SerializerFunctionWrapHandler) -> dict:
        said = handler(self)
        if self.undeferred is None:
            said.pop("undeferred", None)
        return said


#: What a look at the main line came to, for a card that waits for it (`MainLine.then`).
GOES_ON, FAILS_ALONE, IN_CONFLICT = "goes-on", "fails-alone", "in-conflict"


class MainLine(BaseModel):
    """THE MAIN LINE IS RED, AND THIS CARD IS NOT WHAT BROKE IT: what fails there too, since when it
    has been seen, and the commit of it that was last found so. Nobody has anything to do on the
    card, which goes on by itself once that line is green."""

    tests: list[str] = Field(default_factory=list)
    since: str = ""
    commit: str = ""
    base: str = ""
    #: "" while the card waits; else how the wait ended: the card goes on, its own checks fail now
    #: that the line's are green, or what went into the line meanwhile changes the same lines.
    then: str = ""


class RunResult(BaseModel):
    """The full outcome of one job attempt, assembled by the orchestrator."""

    ticket_id: str
    state: JobState  # the terminal state this attempt reached
    branch: str = ""
    note: str | None = None  # e.g. the NEEDS_REFINEMENT reason
    #: WHO THE MERGE IS CREDITED TO: the person who made it by hand while the job waited, as the
    #: forge named them ("" when it could not), who asked for it at the job's own gate, or the Tech
    #: Lead; and, apart from it, that it was made by hand. The panel says a hand merge from
    #: `merged_by_hand`, not from the sentence it has for a merge the job made itself.
    merged_by: str = ""
    merged_by_hand: bool = False
    #: THIS PARK IS THE OPERATORS' ALONE: a workspace that could not be prepared, which nobody who
    #: asked for the card can settle. The notice of a park goes out as it always does, and it names
    #: no creator; the card says nothing is asked of whoever asked for it.
    operators_only: bool = False
    #: How many automatic attempts were ALREADY spent before this park — 0 when none were.
    #:
    #: A NUMBER, BECAUSE IT WAS ONE (#124). The pause ladder knew `rate_resumes` exactly and threw
    #: it away into prose — `note="still rate-limited after 3 auto-resumes"` — which
    #: `techlead/classify.py` then recovered with a REGEX OVER OUR OWN SENTENCE. So the escalation
    #: that stops the platform proposing the very thing whose failure the note describes was
    #: wired to the wording, in two languages, one of which matched a sentence `remedy_for`
    #: itself emits. Translating either would have disarmed it silently, and #124 is a
    #: translation card.
    attempts_spent: int = 0
    # When state is PAUSED (rate-limited): the reset time the agent reported, if any — surfaced
    # on the panel ("resumes after …") and used to pace the resume. Often absent (a vague/absent
    # limit message) → the workflow falls back to a growing backoff. Agnostic string telemetry.
    retry_at: str | None = None
    # OPAQUE resume token carried from the agent through to the resumed run (C2) — the workflow
    # round-trips it without interpreting it (Claude session id / Codex handle both fit).
    resume_handle: str | None = None
    # Cumulative agent turns this ticket has consumed across ALL attempts (executor + repairs +
    # recoveries + resumes) — the workflow carries it into each resume so the effort budget
    # (ADR-0013 D4) governs the TICKET, not one invocation.
    spent_turns: int = 0
    #: THE RUN FOUND, BEFORE ANY PASS, THAT THE CARD COULD NOT HAVE STARTED, for a reason of the
    #: factory's own: what it lacks (`contract.Missing.as_dict`). The worker records it as the start
    #: check's own refusal (`activities._refused_as_a_start`). Empty on every other result
    not_ready_missing: list[dict] = Field(default_factory=list)
    #: THE BUDGET THOSE TURNS ARE MEASURED AGAINST, stamped from the manifest the run was sized
    #: by (`JobRunner._charged`), so the job row says `turns_total` beside `effort_budget_turns`
    #: without the metrics writer re-reading the project's manifest (#507). None on a result from
    #: before the field, or one built without a manifest; the row then falls back to the default.
    effort_budget_turns: int | None = None
    # Source of truth for which components were touched is the DIFF, not any label
    # (ADR-0001 D-6). Resolved after execution by mapping the diff to component paths.
    touched_components: list[str] = Field(default_factory=list)
    # THE OTHER HALF OF THE SAME QUESTION, and the half nothing recorded. `touched_components` holds
    # the components the diff MATCHED; these are the diff paths that matched none of them. Without
    # them the merge gate loops over an empty list, finds no high-risk component and permits a
    # change to a part of the repository the manifest never described — "no concept, no objection",
    # inverted, in the gate that decides whether a person sees the merge at all. Capped for the
    # pull request body a human reads; `undeclared_count` carries the true number.
    undeclared_paths: list[str] = Field(default_factory=list)
    undeclared_count: int = 0
    # THE VERIFIER'S OWN INPUTS, if this change edited any (`policy/protected.py`). Resolved from
    # the same diff, at the same moment, for the same reason the field above exists: the gate holds
    # a RunResult and not a diff, so a question nobody recorded is a question the gate cannot ask.
    #
    # An attempt from before this field existed carries `[]`, which reads as "nothing protected was
    # touched" — and that IS what the platform used to believe. It is not silently upgraded to
    # "unknown": an old result cannot answer a question nobody asked it, and inventing a gate for
    # it would refuse merges on evidence that does not exist.
    protected_hits: list[str] = Field(default_factory=list)
    #: the TRUE number of them. `protected_hits` is truncated for a person reading a pull request
    #: body; this is not. Split for the same reason `undeclared_paths`/`undeclared_count` above is
    #: split, and learned the same way: a change touching forty protected files reported twelve
    #: and the real number was gone, because a count taken from a truncated list is not a count.
    protected_count: int = 0
    #: THIS DEPLOYMENT COULD NOT READ ITS OWN FLOOR — a different fact from a violation, and the
    #: gate reads both. Kept apart because the sentence a human is shown differs: a violation names
    #: the client's own change, and this names OUR install. The first revision answered an
    #: unreadable floor with an arbitrary sample of changed paths, which gated correctly and told
    #: the durable record a falsehood about which files were touched.
    #:
    #: An attempt from before this field existed carries `False`, which reads as "the floor was
    #: readable" — the same rule as the fields above: an old result cannot answer a question nobody
    #: asked it, and inventing a gate for it would refuse merges on evidence that does not exist.
    floor_unreadable: bool = False
    #: THE SANDBOX COULD NOT READ THIS CHANGE'S DIFF (#251) — and that is a third fact again,
    #: beside a violation and an unreadable floor. `sandbox.diff_paths` answered `[]` for a `git`
    #: that failed, a missing base ref, a `docker exec` that did not run and a timeout, and three
    #: questions read that as "nothing changed": the risk assessment, the protected-path check and
    #: the per-component gate selection. All three then reported nothing to find, so an attempt
    #: nobody could measure arrived at the merge gate looking exactly like a clean one.
    #:
    #: An attempt from before this field existed carries `False`, by the rule the fields above
    #: state: an old result cannot answer a question nobody asked it.
    diff_unreadable: bool = False
    #: THE FILES THIS CHANGE TOUCHED, as the run read them off its diff — for what is compared
    #: with the change once the run is over (the plan a door verified before the lane:
    #: `runtime/ready.py::compared`), which holds a result and not a diff. CUT for the payload
    #: (`CHANGED_PATHS_MAX` paths, none longer than `CHANGED_PATH_MAX`); `changed_count` is the
    #: true number, and a count from a cut list is not a count.
    #:
    #: `changed_count` None is NOT zero: nothing says what this change touched — the diff could
    #: not be read (`diff_unreadable`), or the result is from before this field or from a box
    #: older than the worker. A reader says "could not tell", never "touched nothing".
    changed_paths: list[str] = Field(default_factory=list)
    changed_count: int | None = None
    # THE TEST CENSUS (`policy/census.py`), taken on the clean workspace after `setup:` and again
    # after the agent's edits. `None` is NOT zero and the distinction is the whole gate: None means
    # no census was taken — the project declares no inventory command, or it could not be read —
    # and 0 means the command ran and collected nothing. Collapsing them would read a project with
    # no census as a project whose suite just emptied.
    test_census_before: int | None = None
    test_census_after: int | None = None
    #: identifiers present before and absent after — the reason, capped for a human to read
    test_census_gone: list[str] = Field(default_factory=list)
    #: how many there really were. The cap above is for a reader; this is the measurement, and it
    #: is NOT recoverable from the count drop — a rename is minus-one-plus-one by this design's own
    #: argument, so the two numbers answer different questions. Same split as `undeclared_count`.
    test_census_gone_count: int = 0
    validations: list[ValidationResult] = Field(default_factory=list)
    #: THE COMMIT `validations` RAN ON (#818), set where a run or a person's pass pushes it: a
    #: re-review of that same commit reads those results, and one of any other reads none. "" on
    #: a result from before it, and where git could not say.
    validated_head: str = ""
    repair_attempts: int = 0
    total_cost_usd: float | None = None
    # per-invocation cost telemetry (observability.metrics): one entry per agent pass this attempt
    # ran, each tagged with model/harness/role/cost/turns/tokens. The workflow persists these on
    # completion so the cost dashboard can slice by model and harness. Empty for pre-telemetry jobs.
    agent_runs: list[AgentRunMetric] = Field(default_factory=list)
    #: each conflict with the base this attempt met, and how it ended (#1303)
    conflicts: list[ConflictRecord] = Field(default_factory=list)
    # WHICH A/B ARM this attempt ran in (ADR-0017's gate). Deliberately records what the agent
    # actually SAW, not what was configured:
    #   ""            — pre-instrumentation run (unknown; excluded from the comparison)
    #   "off"         — left out on purpose: by the project, or by the A/B for this ticket
    #   "injected"    — the module map was in the agent's context
    #   "unavailable" — opted in, but nothing was injected (no bundle, or it was stale/orphaned)
    # The third value is why this isn't a boolean: a flag-on job whose map was stale belongs in
    # the CONTROL arm, and a high "unavailable" rate means the pipeline isn't keeping up and the
    # experiment is measuring noise rather than the map.
    knowledge: str = ""
    #: ADR-0046 — the knowledge gate's stance on this change (`green`/`amber`/`dark`, "" when it
    #: did not run), the question a dark stance asks, one line for the body, and the verdicts.
    knowledge_stance: str = ""
    #: THE KNOWLEDGE GATE COULD NOT RUN (#457): `git diff` failed or the gate raised, so no
    #: stance was recorded. Under `okf_gate: enforce` that holds the merge — an enforcing gate
    #: that passes whenever it cannot run enforces nothing — and `knowledge_note` says why.
    #: Under `advise` it stays informational.
    knowledge_unreadable: bool = False
    knowledge_question: str = ""
    #: ADR-0050 D9 — the operator requires a person to look at a preview of this project before a
    #: merge (`preview.required` in the registry), so the factory never merges it on its own.
    preview_required: bool = False
    #: THE LOOK IS THE ONLY THING HOLDING THIS MERGE (#448 slice 3). `merge_policy: auto`, every
    #: other hold of `merge_policy.should_auto_merge` passed, and `preview_required` alone sent it
    #: to a person — judged by the machine, which holds the manifest and the profile, with the one
    #: hold taken out. The workflow publishes it on its merge wait, and the requester's recorded
    #: acceptance of the head they tried is then what lets the factory merge (ADR-0055 D1,
    #: `accepted`): the look ADR-0050 D9 requires, given by the person who asked for the change.
    #: False on every result written before it, which reads as today's hard block.
    auto_but_for_the_look: bool = False
    #: ADR-0050 §8 — when this change edits the product's SHAPE (a compose file, `.beeverforge/
    #: preview/**`, the manifest's `preview:`), every file a preview would read after it merges, as
    #: `<path> <sha256 prefix>` (or `<path> absent`), so the person merging sees what the lines
    #: point at, not only that they changed.
    preview_shape: list[str] = Field(default_factory=list)
    knowledge_note: str = ""
    knowledge_verdicts: list[KnowledgeVerdict] = Field(default_factory=list)
    #: how many concepts the factory authored for this change's undescribed files before judging
    #: it again (ADR-0046, decided 2026-09-06) — 0 when it did not, or did not need to
    knowledge_authored: int = 0
    review: ReviewResult | None = None  # independent reviewer's verdict (D-5)
    #: WHY THE CARD'S DELIVERABLE IS A DOCUMENT IN THE REPOSITORY
    #: (`readiness.document_in_the_repository`), "" for a card that delivers code; whether the
    #: change touched ONLY prose documents (`merge_policy.prose_only`; None when the diff could not
    #: be read); and THE CRITERIA WHOSE PROOF IS A READING (`readiness.reading_criteria`): declared
    #: so (manual verification, a document read), or a prose document's content. A reading is
    #: verified by the review reading it and finding it met; a check only by being executed (K8).
    document: str = ""
    prose_only: bool | None = None
    reading_criteria: list[str] = Field(default_factory=list)
    #: THE PLAN THE MERGE VERIFIES (proof at the source): each criterion's PROOF as the card
    #: carries it (`contracts.criteria.PROOFS`, spelled; `""` for one nothing decided), its text
    #: clipped to `CRITERION_KEPT` (what the review's checks are matched against, bounded: this
    #: rides in the job's history), and whether the change adds or changes a test (None: the diff
    #: could not be read). Empty on a result written before proofs, which the merge reads the old
    #: way. `after_merge` is what is still to be seen after the merge, `N. text`, said on the card
    #: until the watch confirms it.
    proofs: list[str] = Field(default_factory=list)
    criteria: list[str] = Field(default_factory=list)
    tests_changed: bool | None = None
    #: THE TEST THAT PROVES EACH CRITERION, as the builder named it and the platform found it at
    #: this head: a `test` proof with none, or with one that is not there, did not happen. None is
    #: a result from before the rule (or of a job begun before it, whose builder was never asked),
    #: which the merge reads per card, by `tests_changed`; `[]` is a builder that named none.
    named_tests: list[NamedTest] | None = None
    #: THE CARD LIMITS WHICH FILES ITS CHANGE TOUCHES and lists no test among them
    #: (`criteria.leaves_no_room_for_a_test`): a `test` proof nobody named a test for is then the
    #: gates' alone, and no pass is sent to add a file the card does not allow.
    files_limited: bool = False
    #: THE PROJECT'S BLOCKING GATES, `name: command`, as this head's manifest has them
    #: (`readiness.gates_of`): which gate a proof `gate:<name>` means is read over them, as at the
    #: card's start. None on a result from before they were carried.
    gates: list[str] | None = None
    after_merge: list[str] = Field(default_factory=list)
    #: WHAT THE WATCHED RUN MUST HAVE PUBLISHED for those of them that name an artefact: the watch
    #: looks inside the green run for it, and a green run alone confirms none of these. Empty on a
    #: result from before the rule, whose watch confirms them as it did.
    expected_artefacts: list[ExpectedArtefact] = Field(default_factory=list)
    #: WHAT THE CARD DELIVERS (T7): `code`, `documents` (into the product's context repository, no
    #: pull request) or `both` — decided from the card before it started (`delivery.delivery_of`);
    #: "" on a result that decided nothing, which is code, as every result before it was.
    delivers: str = ""
    #: THE DOCUMENTS IT DELIVERS INTO THE CONTEXT REPOSITORY, as the builder wrote them in its
    #: outbox — filed by the worker through the Documents door once the review passed (a
    #: `documents` card) or once its pull request merged (`both`). Empty for a code card. Kept on a
    #: hold too, so a filing that failed loses nothing and a resume files them again.
    documents: list[DeliveredDocument] = Field(default_factory=list)
    #: THIS HOLD IS A FILING THAT FAILED (T7): the documents are written and reviewed, and the
    #: context repository did not take them. A resume files them again, never runs the builder.
    documents_unfiled: bool = False
    #: WHAT THE IMPLEMENTING AGENT SAYS IT DID (#627) — A CLAIM, and only a claim. The executor's
    #: whole final message (`final_text`), raw, kept to 4 × `AGENT_ACCOUNT_MAX` so the activity
    #: payload stays bounded (the rendered bound is applied when the body is written); its true
    #: length; and one line per later pass. They reach the pull request under
    #: `AGENT_ACCOUNT_HEADING` for the person deciding, and nothing else: `merge_policy` never
    #: reads them, no gate does, and the reviewer is never handed them (ADR-0001 D-5, D-11).
    #: Empty on a result from before them, which the body says as "wrote nothing" — nothing was
    #: carried. RAW HERE, credentials and all: a credential in them is withheld when they are
    #: quoted into the body (`_quoted`, `_pass_words`, #885), not on this payload. DELIBERATELY
    #: (#197, the maintainer's choice of 2026-11-04): `_pr_body` is composed from these fields,
    #: and withholding here would make the body's withholding depend on the payload. The payload
    #: is kept in the workflow history, which only an operator reads; every place the agent's
    #: words are quoted for a person (the body, the journal and panel events, the ticket's hold
    #: notes) withholds credentials itself (ADR-0001, D-5). `agent_account` and `agent_passes`
    #: are the raw ones: `decision` below is NOT raw (#197).
    agent_account: str = ""
    agent_account_chars: int = 0
    #: THE CHANGE NOTES the first pass left (#1196): the file's text with credentials withheld, kept
    #: to 4 × `PR_NOTES_MAX`, and its true length. `None`: the pass left no notes file.
    pr_notes: str | None = None
    pr_notes_chars: int = 0
    agent_passes: list[PassAccount] = Field(default_factory=list)
    #: WHAT BECAME OF EACH REVIEW THREAD A PUSHING PASS WAS GIVEN (#1273): the merge watch leaves
    #: the replies and resolves what may be resolved. Empty for a pass that was given none or
    #: pushed nothing, and on every result from before it, so an old history answers no thread.
    threads: list[ThreadAnswer] = Field(default_factory=list)
    #: THE WORKSPACE'S REPAIR BEFORE ANY WORK BEGAN, when there was one (`SetupRepair`): what
    #: failed, what it changed, its commit — said in the pull request's body and on the card's
    #: record. None for a run that needed none, and for a result written before it.
    setup_repair: SetupRepair | None = None
    #: The failing tests that are red on the base commit too (#1143): the gate failed on them and
    #: so does `main`, so they spent no repair and the pull request names them. `[]` on a result
    #: from before this field — which reads as "none were compared", and is what that job did.
    base_red: list[str] = Field(default_factory=list)
    #: WHAT THE CARD WAITS FOR, when nothing but the main line keeps it from going on, and there is
    #: a job that watches for it. None on every other result, and on one from before the field: its
    #: merge is a person's, as it was.
    waits_for_main: MainLine | None = None
    #: Did THIS PASS change the pull request? Measured, on the checkout the pass had in hand: the
    #: diff against the base before the agent ran, against the diff after it committed and pushed.
    #:
    #: THE VERDICT'S STALENESS IS A STATEMENT ABOUT CODE, so it has to be answered by code (#179).
    #: A repair pass that could not act, a formatter that reformatted nothing, an amend, a rebase
    #: that replays identically — each of those used to demote the platform's own review to "out of
    #: date, go read the diff yourself" and take the finding a person was standing there to read
    #: off the screen. What moved was a commit sha; what the reviewer read did not move at all.
    #:
    #: `None` IS THE CONSERVATIVE ANSWER, not a missing one: git could not be asked, so the marker
    #: stays up. The expensive direction is the other one — presenting a rejected review as current
    #: about code it never saw — which is why an unknown never clears it.
    #:
    #: AND NOT `False` FOR A PASS THAT PUSHED, whatever its difference reads: `False` is also what
    #: lets a merge the platform armed go on landing, and after a push the merge is a person's.
    #:
    #: SCOPE, SO THE FIELD IS NOT READ FOR MORE THAN IT MEASURES: this is about the pass, not about
    #: the world. Somebody else pushing to the branch between the review and this pass is not
    #: detected here — it never was anywhere, since only our own passes ever raised the marker.
    code_changed: bool | None = None
    #: WHAT A REPAIR OF A RED CHECK ANSWERED, on one line with credentials withheld: the merge watch
    #: hands it to the person when the check comes back red as it was (`ci_park.same_failure`). ""
    #: when no agent ran (the jobs were only run again), and on a result from before the field:
    #: then nothing was answered, and the next attempt is paid for as it was.
    repair_answer: str = ""
    #: WHAT THE BUILDER ANSWERS A PERSON WHO ASKED FOR A PASS, on one line with credentials
    #: withheld: said to them when the pass changed nothing. "" for every other pass.
    asked_answer: str = ""
    #: THE FILES THIS PASS CHANGED, and the ones among them it put back as the base has them (a
    #: file an earlier commit of the pull request had changed — a workspace repair's — and this
    #: pass undid): measured on the pass's own checkout, at most `SETUP_REPAIR_FILES` each, and
    #: said on the card's record (`adjusted`), where the product owner reads what a pass did.
    #: Empty for a pass that pushed nothing, and for a result from before them.
    pass_changed: list[str] = Field(default_factory=list)
    pass_restored: list[str] = Field(default_factory=list)
    #: THE COMMIT A PASS THAT TOOK THE MAIN LINE IN BEGAN FROM, so that a push made by somebody else
    #: between the last reading and the pass is seen as theirs. "" for any other pass.
    pass_began_at: str = ""
    pr_url: str | None = None
    # True when the PR was opened under merge_policy=auto and auto-merge was ARMED but the
    # PR is not yet merged (waiting on required CI). The durable workflow then owns the
    # CI-watch/repair/merge loop (ADR-0004): react to a red CI instead of leaving it armed
    # forever. False when the machine already merged (CI green / no required checks) or on
    # the human-review path.
    auto_merge: bool = False
    #: WHY THE MERGE IS A PERSON'S FROM HERE, when the walk itself knows (`A_PASS_AT_THE_MERGE`,
    #: `THE_PULL_REQUEST_WAS_ALREADY_OPEN`). Nothing was armed, and the job arms, completes and
    #: merges nothing by itself on this card again; the person is told once. "" on every other
    #: result, and on one written before the field.
    pushed_after_review: str = ""
    #: THE COMMIT THE REVIEW READ, the one a merge of this pull request may take, or "" when it is
    #: not known. None: the merge takes the branch, and
    #: so it was in every result written before the field.
    read_commit: str | None = None
    #: THE COMMIT THE REVIEW READ, for a project whose Tech Lead is a session (`tech_lead.mode:
    #: session`), which merges no other. "" on every other project, and when it is not known.
    read_at: str = ""
    #: WHAT HOLDS ITS MERGE FOR A PERSON, when the policy left it to one. None when nothing does,
    #: and on a result written before the field.
    held_by: MergeHold | None = None
    #: THE CRITERIA DEFERRED TO THE CARDS THAT BUILD WHAT THEY NEED (`orchestrator/deferred.py`):
    #: the plan holds no merge for them. And why one could not be, which holds it.
    deferred: list[Deferred] = Field(default_factory=list)
    not_deferred: Deferred | None = None
    #: WHAT A NEW REVIEW OF A CORRECTED CHANGE LEAVES TO A PERSON (`orchestrator/read_again.py`):
    #: `[]` when it measured everything and nothing does. None on every other result, and on one of
    #: a worker or a box from before the field: that reading decides nothing.
    left_to_a_person: list[LeftToAPerson] | None = None
    #: THE WALK MADE A PASS AT THE MERGE (`pushed_after_review`) AND SAID THAT A NEW REVIEW DECIDES
    #: IT. False on every other, and on a walk from before the field, whose card was told that the
    #: merge is a person's.
    a_reading_decides: bool = False
    #: WHY WHAT THIS PASS WROTE WAS NOT PUSHED: the push door found a merge it could not take out
    #: of the way, or the checkout off its branch. The pull request is as it was. "" elsewhere.
    not_pushed: str = ""
    #: THE COMMIT THE JOB'S OWN MERGE WAS CHECKED AT, when the forge cannot hold an armed merge
    #: to it and the merge watch must land that commit itself (#1303). "" on a result from before
    #: it, or on a forge that arms the merge directly, which replays as it ran.
    merge_head: str = ""
    #: THE FORGE REFUSED THIS MERGE, and the pull request is still open (ADR-0049 D4). Set in the
    #: one place the refusal happens — a person answered the merge gate and the forge said no —
    #: and read in one place: the resume path, which re-enters the MERGE rather than the agent
    #: when it is True.
    #:
    #: A FIELD, NOT A READING OF `note`. The note is prose for a person, it carries the forge's
    #: own sentence verbatim, and a translation card is exactly the change that rewrites it — the
    #: `attempts_spent` lesson above (#124), where an escalation was wired to a regex over our own
    #: wording in two languages. Whether a resume costs a full agent pass must not depend on which
    #: words the forge chose.
    #:
    #: An attempt from before this field existed carries `False`, which reads as "no merge was
    #: refused" — the rule `floor_unreadable` states above: an old result cannot answer a question
    #: nobody asked it, and re-running the agent is what those jobs already replay.
    merge_refused: bool = False
    #: WHAT KIND OF FAILURE THIS HOLD IS, in the classifier's own vocabulary
    #: (`techlead/classify.py`) — set only where the code that parked KNOWS the class, "" where it
    #: does not.
    #:
    #: A FIELD, FOR THE REASON `attempts_spent` AND `merge_refused` ARE ONES, and it was measured:
    #: the merge watch's holds carry a forge CHECK'S NAME and a vendor's remedy inside their note,
    #: and the classifier reads that note as prose. A check a team called "rate-limit tests" was
    #: read as throttling, and the job auto-resumed three times at a full agent pass each — the
    #: loop that burns passes on something no retry can settle (measured 2026-09-19 on the real
    #: workflow). What a hold IS cannot depend on the words a vendor or a team chose.
    #:
    #: "" ON AN OLD RESULT, which reads as "this hold did not say", and the note is classified as
    #: it always was. The same rule as every field above: an old result cannot answer a question
    #: nobody asked it.
    hold_cause: str = ""
    #: WHAT THIS STOP IS, AS DATA (`contracts/stop.py`): its code, its cause and what was tried. Who
    #: acts on it and what may be tried are the code's, read in the registry; `note` is the sentence
    #: people read and nothing else. None on a result that is no stop, and on one written before it,
    #: whose words are read as they were.
    stop: Stop | None = None
    #: THE DECLARED REVIEW CHECKS THIS HOLD IS ABOUT (#1206): the merge watch spent its CI repairs
    #: on their findings, which are in the comment the project declared for them (`checks:`), and
    #: they are still red. Carried to the tech lead's diagnosis of the park, which is told where the
    #: findings are and never suggests `skip` for it. Empty on every other hold, and on every
    #: result recorded before this field.
    declared_checks: list[str] = Field(default_factory=list)
    #: THE MERGE STEP'S PASSES DID NOT SETTLE IT, and the job was asked to build the card again from
    #: the current base before a person is called (#1303): nobody was called about this hold. False
    #: on every other, and on one whose job was not asked (`JobRunner.run(may_start_over=…)`).
    starts_over: bool = False
    #: THIS PULL REQUEST WAS ALREADY OPEN AND NO DECISION WAS READ OF THIS ATTEMPT (#1303): the
    #: run found it open and handed it back without a gate or a review (`_already_delivered`), so
    #: `decision_inputs` answers nothing and nothing may merge on it by itself.
    no_decision: bool = False
    #: THIS CHANGE MERGES IN ITS TURN (#1324): the project runs more than one card, so the run left
    #: the rebase and the merge to the job, which does them when its repository's turn is its own.
    #: False for a lane of one, whose run merges by itself, and for a run not told to wait.
    merges_in_turn: bool = False
    # the manifest's declared environments (e.g. ["staging","prod"]) — lets the workflow
    # decide POST-PR promotion from the project's CONFIG, not a start-time flag (A2)
    environments: list[str] = Field(default_factory=list)
    #: The stage a PERSON is asked to confirm, and the address they open to do it (#122). Filled
    #: by `PromotionRunner` — which runs in a box with the manifest checked out — so the answer
    #: travels back to the worker, which has no checkout and would otherwise have to guess.
    #:
    #: `look_stage` set with `look_at` EMPTY is a real and different state: the project declares a
    #: stage worth confirming and no address for it. The messages say exactly that rather than
    #: sending somebody to a place nobody named.
    look_stage: str = ""
    look_at: str = ""
    #: WHETHER `look_stage` WAS OBSERVED, or is only where a person looks: a chain that gates
    #: production and walks no stage before it still names one. `None` from a run recorded before
    #: the result said, which is not a "no".
    look_verified: bool | None = None
    #: THE STAGE WHOSE DEPLOY STILL RUNS, when whoever called the promotion looks again
    #: (`PromotionRunner.waited`): nothing was held, and the next look goes on from there.
    stage_pending: str = ""
    # the manifest's post-merge deploy-watch config (ADR-0005), carried so the durable
    # workflow can spawn an abandoned watcher AFTER merge without re-reading config. None
    # when the project doesn't opt in — then no watch is started.
    post_merge_deploy: PostMergeDeploy | None = None
    # gate-suppression comments the diff ADDED (pragma: no cover, noqa, type: ignore,
    # nosec). An agent must not pass a quality gate by silencing it; detected
    # deterministically from the diff and always forced to human review (never
    # auto-merged), independent of the LLM reviewer. (engineering.md #12)
    added_suppressions: list[str] = Field(default_factory=list)
    # the same suppressions WITH their location (file + line text) — for the panel's
    # "why is this waiting for me" briefing. added_suppressions stays the type-list the
    # merge guard keys off; this is the display detail. Empty for pre-existing jobs.
    suppression_details: list[Suppression] = Field(default_factory=list)
    #: WHAT THE CHANGE LOOSENS OF THE PROJECT'S OWN CHECKS, one sentence each, naming the file and
    #: what moved (`policy/loosened.py`): an entry added to an ignore list, a threshold lowered, a
    #: check tool moved back or removed, a CI gate step removed or made non-blocking. Read from the
    #: diff, like the suppressions, and it holds the merge for a person whatever the merge policy.
    #: Empty for a change that loosens nothing, and for a result written before it.
    checks_loosened: list[str] = Field(default_factory=list)
    # When a stage parks needing a HUMAN CHOICE (a planner blocker, an unclear ticket), the
    # question + concrete options travel here so the workflow can surface them (panel/API) and
    # inject the picked option back on resume. None on a normal outcome. "No park without
    # options" (owner) — a bare state is never enough. See beeverforge/contracts/decision.py.
    # WITHHELD, NOT RAW (#197): the agent writes the question, the context and each option's
    # label and consequence, and from here they reach the impediment payload, the panel's
    # needs-you API and the coordinator's channel item. `_decision_withheld` shows a credential
    # in each as `[credential withheld]` before the hold; the keys and `default` stay as written,
    # so an answer still matches.
    decision: DecisionRequest | None = None
    #: THE CARD'S REFINEMENT FINDING: set when the run ended
    #: because the builder said, in its missing-material block, what it lacked — what it needed,
    #: where it looked and what would unblock it, in its own words, and `text`, the sentence
    #: `note` and the card's comment carry. Whatever routes the end reads it HERE, never out of
    #: `note`'s prose (the `attempts_spent` lesson, #124): the card's record keeps its parts and
    #: the product owner's question is built from them (`runtime/endings.py::route`); a park about
    #: the run that carries one shows it in its payload (`refinement_finding`). None on every other
    #: end — a run that changed nothing and gave no block included: its note says the builder gave
    #: no reason. WITHHELD, NOT RAW: a credential in the builder's words is shown as
    #: `[credential withheld]` before the hold, as `decision` is (#197). None on a result written
    #: before it, which reads as "no finding".
    refinement_finding: RefinementFinding | None = None
    #: WHY THE RUN DELIVERED NOTHING, CLASSIFIED (`contracts/refinement.py::classify`, the one
    #: place it is decided): the card's content, a capability this deployment lacks, something
    #: broken around the run, or a builder that gave no reason. Declared by whatever ends the run
    #: that way; read through `refinement.cause_of`, which takes an end that declares none — a
    #: result written before this field, an older box — as the card's content. It decides WHOSE
    #: the end is (`refinement.owner_of`): the product owner's ends the job and frees the lane,
    #: the operators' stays a park about the run.
    refinement_cause: str = ""
    #: THE WHOLE CAUSE OF A FAILURE, for whoever diagnoses it (`util/causes.py::describe_whole`):
    #: `note` is the sentence people are shown and stays short, and a tool's reason comes LAST in
    #: its output, so what a diagnosis needs is not in the front of it. Set by the end that parked
    #: because the job's own code raised (`workflow._the_park_of_a_failed_run_job`); bounded to
    #: `FAILURE_MAX`, the END kept and a cut text begun with "…". It rides in the park's payload to
    #: the Tech Lead's rounds (`techlead/watch.py::Parked.failure`) and to the diagnosis of a park
    #: asked for on demand, and the job's detail gives it to who may read the job
    #: (`view.job_detail`), held or ended: a skip keeps it. RAW, as `agent_account` is: whoever
    #: reads it first outside the engine scrubs it. "" on every other end, and on a result written
    #: before it.
    failure: str = ""
    #: THE OUTCOMES THE BOX REACHED ON THE CARD, IN ORDER, AND DID NOT WRITE (ADR-0055 D7, #414):
    #: a pull request opened, a merge, a delivery, a refusal, a park. The worker that receives this
    #: result applies each through the card's door, so the board, the record, the promise and the
    #: requester hear an outcome however far from them the box ran. What the box still writes
    #: itself is only its progress marks (`contracts/state.py::PROGRESS_MARKS`).
    #:
    #: `None` IS A BOX FROM BEFORE THIS FIELD, and it means something: that box wrote its outcomes
    #: on the card itself, so the worker applies NOTHING and does what it did — a result in a job's
    #: history, or from a box image older than the worker, parses and is answered as it always
    #: was. `[]` is a box that reached no outcome (a re-review with no reviewer to run).
    handed_back: list[HandedBack] | None = None
    #: THE CHANGE WAS READY AND ITS PULL REQUEST COULD NOT BE OPENED (#952): what the Resume of
    #: this park opens, with no agent pass, gate or review run again. None on every other end.
    finished: FinishedChange | None = None
    #: WHAT THE MERGE DECISION WAS MADE WITH, besides the change and its review
    #: (`merge_policy.decided_with`). "" is unknown — a result written before the field, or one no
    #: decision was made on — and unknown counts as changed.
    decided_with: str = ""

    def decision_inputs(self) -> dict:
        """WHAT THE MERGE DECISION READ of this attempt, besides its verdict and what the change is
        (K8 of the call of 2026-12-11): the gates and whether each passed, the suppressions, the
        risk, the protected paths and the floor, an unread diff, the census, the knowledge stance,
        the look, and the tests named for its criteria, which are looked for again at the head the
        re-review reads. A re-review is handed these, so the decision it asks again on its new
        verdict is `should_auto_merge` with every input the first one had. The gates' logs are left
        out. A card that also delivers documents says so: a reading of the pull request does not
        read them. A result no decision was made on — an open pull request handed back without its
        gates, as `_already_delivered` hands one back — answers no inputs at all: nothing read is
        not the same fact as everything clean."""
        if self.no_decision:
            return {}
        read = self.model_dump(mode="json", include={
            "ticket_id": True, "added_suppressions": True, "checks_loosened": True,
            "touched_components": True,
            "undeclared_paths": True, "undeclared_count": True, "protected_hits": True,
            "floor_unreadable": True, "diff_unreadable": True, "test_census_before": True,
            "test_census_after": True, "knowledge_stance": True,
            "knowledge_unreadable": True, "preview_required": True,
            "named_tests": True,
            "validated_head": True,
            "validations": {"__all__": {"name", "command", "exit_code", "passed", "advisory",
                                        "unrunnable"}}})
        return {**read, "delivers": self.delivers} if self.documents else read

    def what_the_policy_reads(self) -> dict:
        """EVERYTHING `orchestrator/merge_policy.py` READS OF THIS RESULT, so that the same question
        asked of it elsewhere has the same answer: `decision_inputs`, the verdict, and what the
        change is. Enough to make a `RunResult` of."""
        return {**self.decision_inputs(), **self.model_dump(mode="json", include={
            "state", "review", "proofs", "criteria", "reading_criteria", "tests_changed",
            "files_limited", "gates", "read_commit", "deferred", "not_deferred"})}

    @property
    def all_passed(self) -> bool:
        """Every BLOCKING gate passed, and there was at least one.

        TWO DEFECTS LIVED IN `all(v.passed for v in self.validations)`, and both were about
        claiming a green nobody earned.

        ADVISORY WAS COUNTED. `machine._all_passed` learned to exclude advisory gates (C-37) and
        this property — the one `merge_policy.should_auto_merge` actually reads — did not, so an
        advisory security scan reporting a finding blocked the merge and parked the job with
        "validations failed". That is the exact opposite of what advisory means, and it would have
        made the free security preset the first thing a client turned off.

        `all([])` IS TRUE. A project registered with an empty `validate:` block ran the agent,
        passed every gate vacuously, and was eligible for auto-merge — its entire quality floor
        being `all([]) == True`. The floor (`policy/floor.py`) names `test` and `security` as
        non-negotiable, and its only reader was a CLI command nothing in the job path calls.

        Requiring at least one blocking gate is the safety net, not the fix: a project with no
        gates is refused before pickup, where refusing costs nothing (`policy/conformance.py`).
        This is what stops a green being reported if that ever fails to hold.
        """
        blocking = [v for v in self.validations if not v.advisory]
        return bool(blocking) and all(v.passed for v in blocking)


class FinishedChange(BaseModel):
    """A change that was committed, validated, reviewed and pushed, and whose pull request the
    forge did not open (#952). It travels from the attempt that built it to the one that resumes
    the job, which opens it only if the branch and the card are still what was reviewed
    (`JobRunner._still_as_reviewed`)."""

    #: the commit that was reviewed, which is the tip of the job's branch
    head: str
    #: the card as that attempt read it (`endings.digest`)
    card: str
    #: the pull request's text, written by the attempt that spent the money it states
    body: str
    #: what the ticket had been charged through the attempt that made this change, for the pull
    #: request's `Cost:` line: `result` holds that attempt's own rows and total (each attempt
    #: reports only its own spend). None on one made before this field, whose body or result
    #: answers instead.
    spent_usd: float | None = None
    #: what that attempt found, as the merge decision reads it: the gates without their logs
    result: RunResult


RunResult.model_rebuild()
