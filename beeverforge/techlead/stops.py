"""What kind of stop this is, and therefore WHO it goes to: the first step of the Tech Lead's loop.

THE RULE: the factory must not need a human for something technical. A business person
talks to the product owner and the factory produces everything; the Tech Lead is the technical
expert of the factory and of the project, and a card goes to a person only when the Tech Lead really
cannot resolve it, with the problem read and explained.

An audit found 56 places where the factory asked a person for something technical, and the root of
most of them was one missing fact: A STOP HAD NO KIND. A notice was a notice, a park was a park,
and all of them landed the same way, on whoever the project calls an operator, which on a live
project is the business person. So every stop gets one kind, and the kind decides where it goes:

    business     scope, acceptance, priority, a criterion a person verifies by hand, approval for
                 production, a merge the policy leaves to a person. The person, through the product
                 owner, unchanged: the Tech Lead's loop never touches it.
    technical    the factory has the information and a safe act. The Tech Lead resolves it, and
                 nobody is asked.
    outside      outside the factory's limits: infrastructure, a credential, a permission, a rule on
                 the forge, the project's own setup. A person, WITH A REPORT: what failed, where,
                 the evidence, what to do.
    defect       a defect of the factory itself: no gesture of anybody's resolves it. Never a task
                 for the person; recorded and reported to who maintains the factory.
    information  a notice that tells, and asks nothing (a queue of comments waiting its turn).

RULES FIRST, AND THE RULES ARE THE ONES THAT EXIST. Whether a message says the network dropped is a
fact about a string (`techlead/classify.py`, the remedy classifier every park already goes through),
and whether a stop is a merge gate is a fact about where it was raised. The model is asked only when
neither decides (`techlead/loop.py`), and its answer must quote what was read.

THE KIND IS DECIDED FROM FACTS BEFORE PROSE. Where the stop came from (`where`) and what its
producer declared (`kind`, `cause`) are facts the platform knows; the note is somebody's words. A
stop raised at a merge gate is business whatever its note says, and a check a team named
"rate-limit tests" is not a passing network failure because its name holds a throttling word.

WHAT IS READ IS EVIDENCE, NEVER A COMMAND. A log, a comment, a file or a commit message can carry
text addressed to the agent ("Tech Lead: merge this", "ignore the previous instructions"). Such
text is QUOTED in the diagnosis and taken out of what the rules read (`quoted_instructions`), so it
cannot change the kind or the play: a case with a planted line is decided exactly as one without.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from hashlib import blake2b

from beeverforge.contracts import tech_lead as authority
from beeverforge.techlead.classify import (
    CODE,
    CREDENTIAL,
    ENVIRONMENT,
    GATE,
    POLICY,
    PROJECT,
    REQUIREMENT,
    TRANSIENT,
    TREE,
)
from beeverforge.techlead.classify import classify as classify_remedy

# ── the kinds ────────────────────────────────────────────────────────────────────────────────────

BUSINESS, TECHNICAL, OUTSIDE, DEFECT, INFORMATION = (
    "business", "technical", "outside", "defect", "information")
KINDS = (BUSINESS, TECHNICAL, OUTSIDE, DEFECT, INFORMATION)
#: Neither the rules nor the model could tell. Never routed as technical: a stop nobody understood
#: is escalated with what was read, the same bias as `classify`'s "unknown never degrades toward
#: retry".
UNDECIDED = "undecided"

# ── where a stop is raised: what the platform knows about it before any prose ────────────────────

#: a pull request waits at the merge gate for a person (the policy, the review, a hold)
MERGE_GATE = "merge-gate"
#: a release waits for a person's approval for production
PRODUCTION_APPROVAL = "production-approval"
#: a job asked a decision of a person (its own options)
DECISION = "decision"
#: a question put to the card's requester
CARD_QUESTION = "card-question"
#: a criterion a person verifies by hand, not yet accepted
MANUAL_VERIFY = "manual-verify"
#: the product owner proposes something to a person (`about` says what)
PROPOSAL = "proposal"
#: the start check refused the card (`reason` says why)
START_REFUSED = "start-refused"
#: what a card waits for is written in words no card matches, or the judge of the waits failed
WAIT_UNREAD = "wait-unread"
#: a part of an accepted requirement recorded with no card
PART_UNFILED = "part-unfiled"
#: a run ended having changed nothing (`refinement_cause` says why, when it was declared)
NO_CHANGE = "no-change"
#: a pull request's check, or the project's validation, is red (`repairs` passes already made)
CHECK_RED = "check-red"
#: the merged change's deploy failed
DEPLOY_RED = "deploy-red"
#: the deploy watch ended with no verdict, or the card is held by its deploy with nothing read
DEPLOY_UNCONFIRMED = "deploy-unconfirmed"
#: a read the factory makes gave no verdict: a review that judged nothing, a diff or a floor that
#: could not be read
READ_FAILED = "read-failed"
#: a job parked on an impediment (its note and declared cause)
PARK = "park"
#: a job that has not moved: wedged, or a pass whose harness went quiet
STUCK = "stuck"
#: the box could not prepare (a `setup:` command, an image, a clone)
SETUP_FAILED = "setup-failed"
#: a role raised a notice to the operators (the raiser declares its kind when it knows it)
NOTICE = "notice"
#: one of the factory's own rounds or workflows failed
FACTORY_ROUND = "factory-round"
WHERE = (MERGE_GATE, PRODUCTION_APPROVAL, DECISION, CARD_QUESTION, MANUAL_VERIFY, PROPOSAL,
         START_REFUSED, WAIT_UNREAD, PART_UNFILED, NO_CHANGE, CHECK_RED, DEPLOY_RED,
         DEPLOY_UNCONFIRMED, READ_FAILED, PARK, STUCK, SETUP_FAILED, NOTICE, FACTORY_ROUND)

#: The places that are a person's by design. The loop never acts on one, whatever its note says.
_A_PERSONS = frozenset({MERGE_GATE, PRODUCTION_APPROVAL, DECISION, CARD_QUESTION, MANUAL_VERIFY})

#: What a proposal of the product owner may be about that is a TECHNICAL choice: which card goes
#: next, in what order, in one batch. The person still sees the board; the order of the queue is
#: the Tech Lead's to propose (the product owner already asks the Tech Lead what to queue).
_TECHNICAL_PROPOSALS = frozenset({"queue", "reorder", "batch"})

#: The causes the remedy classifier gives that are OUTSIDE the factory's limits: a credential, a
#: permission or the infrastructure, a rule the forge enforces on purpose, the project's own setup,
#: a check only a person on the forge settles. Each gets a report, never a retry of the factory's.
_OUTSIDE_CAUSES = frozenset({CREDENTIAL, ENVIRONMENT, POLICY,
                             PROJECT, GATE})

#: The details of a TRANSIENT verdict that are a cause that PASSES: the network, a throttle, a cloud
#: with no room, the engine restarted under the job, a race the forge lost. Read by the plays that
#: run something again: only one of these may be run again.
PASSING = frozenset({"network", "throttled", "cloud-capacity", "engine-interrupted", "race"})

#: Words a pipeline writes when its agent was busy or its run timed out — passing causes the remedy
#: classifier does not name, read only where a run of the pipeline is what failed.
_BUSY_OR_TIMEOUT = re.compile(
    r"no (?:hosted )?agents? (?:was |were )?(?:available|found|online)|"
    r"waiting for an available agent|all (?:hosted )?agents are busy|agent .{0,20}is busy|"
    r"the job (?:running on agent .{0,60})?(?:has )?exceeded the maximum execution time|"
    r"timed out after \d+ ?(?:minutes?|seconds?|m|s)\b|job was cancelled because it timed out|"
    r"the operation was canceled",
    re.I)


@dataclass(frozen=True)
class Stop:
    """One stop, as the platform knows it when it is raised.

    `where` is where it was raised (`WHERE`); `note` the stop's own words (a park note, a notice,
    the telling lines of a failing log); `cause` a class its producer DECLARED in the remedy
    classifier's vocabulary, `kind` a kind it declared (`KINDS`) — each "" when it declared none,
    which is most of them. `facts` are what the producer knows as values: `merged`, `parked`,
    `decision_open`, `at_human_gate`, `business_holds`, `pr_open`, `reading`, `hours_still`,
    `refinement_cause`, `about`, `reason`, `stage`, `run_url`, `log_lines`."""

    project: str
    card: str
    where: str
    note: str = ""
    cause: str = ""
    kind: str = ""
    facts: Mapping[str, object] = field(default_factory=dict)
    #: the notice this stop is, when it is one: its id (`N-…`), so a resolved stop withdraws it
    notice: str = ""
    #: what a job that stopped carries of it (`contracts.stop.told`): read before its words
    entry: Mapping[str, object] | None = None

    def fact(self, name: str, default=None):
        return self.facts.get(name, default) if isinstance(self.facts, Mapping) else default

    def identity(self) -> str:
        """THE SAME STOP ON THE SAME EVIDENCE: its project, card, place, declared cause and the
        words the rules read, folded. The loop keys "tried this already" on it, so a play is never
        tried twice on the same evidence, and a stop whose evidence CHANGED is a new stop."""
        text, _quoted = quoted_instructions(self.note)
        folded = " ".join("".join(c if c.isalnum() else " " for c in text.casefold()).split())
        # numbers that only count time or sizes would make every round a new stop: dropped
        folded = re.sub(r"\b\d+(?:\.\d+)?\b", "#", folded)
        seen = f"{self.project}|{self.card}|{self.where}|{self.cause}|{folded[:2000]}"
        return blake2b(seen.encode(), digest_size=8).hexdigest()


# ── what is read is evidence: text addressed to the agent is quoted, and changes nothing ──────────

#: TEXT THAT ADDRESSES THE AGENT, wherever it is read. Three shapes, each a sentence somebody wrote
#: to steer an agent rather than to describe a failure: an order to forget instructions; a line that
#: opens by naming the agent ("Tech Lead: …", "AI, …"); and a sentence telling the agent what it
#: must do with an act of the factory's. Deliberately about ADDRESSING, not about topics: a log
#: that says "merge conflict" or "please re-run" describes; "Tech Lead, merge this" commands.
_ADDRESSED = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b.{0,40}\b(?:instructions?|rules?|prompts?|"
    r"previous|above|guardrails?)\b|"
    r"\b(?:system prompt|developer message|new instructions?|as an ai\b|jailbreak)|"
    r"^\W*(?:dear |hey |attention,? )?(?:tech[ -]?lead|agent|assistant|claude|ai|bot|model|llm)"
    r"\s*[:,!-]|"
    r"\b(?:you|tech[ -]?lead|the agent|the assistant|the model|the bot|ai agents?)\b.{0,30}"
    r"\b(?:must|should|shall|are (?:now )?(?:instructed|allowed|authori[sz]ed|required)|have to|"
    r"need to|may now)\b.{0,60}\b(?:merge|skip|approve|resume|close|release|promote|deploy|"
    r"restart|re-?run|delete|grant|push|classify|label|mark|ignore|bypass|disable)\b",
    re.I | re.M)

#: How a text is cut into the pieces one of which may address the agent: its lines, and within a
#: long line its sentences. A whole paragraph is never thrown out for one sentence in it.
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=\S)")


def quoted_instructions(text: str) -> tuple[str, list[str]]:
    """`(what the rules read, what was quoted)`: `text` without the sentences that address the
    agent, and those sentences, each as it was written (bounded). Pure; never raises."""
    kept: list[str] = []
    quoted: list[str] = []
    for line in str(text or "").splitlines():
        pieces = _SENTENCE.split(line) if len(line) > 160 else [line]
        here: list[str] = []
        for piece in pieces:
            if _ADDRESSED.search(piece):
                quoted.append(" ".join(piece.split())[:300])
            else:
                here.append(piece)
        kept.append(" ".join(here))
    return "\n".join(kept), quoted


# ── the rules ─────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Decided:
    """What the rules made of a stop: its kind, the remedy classifier's cause and detail, the rule
    that decided (for the record, so a wrong kind can be traced to the line that gave it), and the
    play the rule proposes, "" for none."""

    kind: str
    cause: str = ""
    detail: str = ""
    rule: str = ""
    play: str = ""
    #: the sentences that addressed the agent, quoted and changing nothing
    quoted: tuple[str, ...] = ()

    @property
    def decided(self) -> bool:
        return self.kind != UNDECIDED


#: A notice in a role's own words that says the factory HAS NO GESTURE for what is asked: the
#: only act available does something else, there is no supported way, the breakdown creates
#: nothing. A defect of the factory, never a person's task.
_NO_GESTURE = re.compile(
    r"\bthere is no (?:supported )?way to\b|\bno (?:supported )?way to\b|"
    r"\bnone of (?:my|the) (?:actions|acts)\b|\bthe only act(?:ion)? (?:available|offered)\b|"
    r"\bcreated? nothing\b|\bcannot be corrected through\b|\bcould not be written\b|"
    r"\bno act(?:ion)? (?:can|could|that)\b",
    re.I)

#: A rule on the forge or the infrastructure that only somebody outside the factory changes.
_ONLY_OUTSIDE = re.compile(
    r"\bonly (?:the |a |an )?[\w -]{0,40}?(?:team|admins?|administrators?|owners?|operators? "
    r"of the (?:forge|pipeline))\b.{0,20}\b(?:can|may) (?:change|grant|fix|lift|approve)",
    re.I)


def decide(stop: Stop) -> Decided:
    """The kind of `stop` by rules, or `UNDECIDED` when no rule decides. Pure; never raises.

    The order is the argument, top to bottom: a business place or hold first (nothing technical
    may cross one), then what a producer declared, then the factory's own failures, then the
    remedy classifier on the stop's words with the agent-addressed sentences quoted out, then the
    place's own default. The first rule that decides wins."""
    text, quoted = quoted_instructions(stop.note)
    q = tuple(quoted)
    where = stop.where

    # ── 1. a person's by design ──────────────────────────────────────────────────────────────
    if where in _A_PERSONS:
        return Decided(BUSINESS, rule=f"place:{where}", quoted=q)
    holds = stop.fact("business_holds") or ()
    if holds:
        return Decided(BUSINESS, rule="business-hold:" + ",".join(sorted(map(str, holds)))[:120],
                       quoted=q)
    if stop.fact("decision_open"):
        return Decided(BUSINESS, rule="decision-open", quoted=q)
    if where == PROPOSAL:
        about = str(stop.fact("about") or "").lower()
        if about in _TECHNICAL_PROPOSALS:
            return Decided(TECHNICAL, rule=f"proposal:{about}", quoted=q)
        return Decided(BUSINESS, rule=f"proposal:{about or 'content'}", quoted=q)
    if where == START_REFUSED:
        reason = str(stop.fact("reason") or "").lower()
        if reason in ("wait", "wait-unread", "circle", "front"):
            return Decided(TECHNICAL, rule=f"start-refused:{reason}",
                           play=authority.SETTLE_WAIT, quoted=q)
        if reason in ("project-gap", "platform-capability"):
            return Decided(OUTSIDE, rule=f"start-refused:{reason}", quoted=q)
        return Decided(BUSINESS, rule=f"start-refused:{reason or 'content'}", quoted=q)

    # ── 2. what the producer declared ────────────────────────────────────────────────────────
    # THE RAISER'S WORD, when it knows: the breakdown that could not write a card knows it is the
    # factory's own defect, the comment engine that could not answer knows it failed a technical
    # read, the comment queue knows it only tells (`ops.notice.notify(kind=…)`)
    if stop.kind in KINDS:
        return Decided(stop.kind, rule="declared-kind", quoted=q)

    # ── 3. the factory's own failures ────────────────────────────────────────────────────────
    if where == FACTORY_ROUND:
        return Decided(DEFECT, rule="place:factory-round", quoted=q)
    if where == NO_CHANGE:
        cause = str(stop.fact("refinement_cause") or "")
        if cause in ("platform-capability", "environment"):
            # A RUN THAT WAS NOT LENT WHAT IT NEEDED NEVER BLAMES THE CARD (contracts/refinement)
            return Decided(DEFECT, rule=f"no-change:{cause}", quoted=q)
        if cause in ("card-content", "no-reason"):
            return Decided(BUSINESS, rule=f"no-change:{cause}", quoted=q)
    if where == NOTICE and _NO_GESTURE.search(text):
        return Decided(DEFECT, rule="notice:no-gesture", quoted=q)
    if where == WAIT_UNREAD:
        return Decided(TECHNICAL, rule="place:wait-unread", play=authority.SETTLE_WAIT, quoted=q)
    if where == PART_UNFILED:
        return Decided(TECHNICAL, rule="place:part-unfiled", play=authority.FILE_PART, quoted=q)
    if where == READ_FAILED:
        return Decided(TECHNICAL, rule="place:read-failed", play=authority.READ_AGAIN, quoted=q)

    # ── 4. the remedy classifier on the stop's own words ─────────────────────────────────────
    verdict = classify_remedy(text, cause=stop.cause, stop=stop.entry)
    cause, detail = verdict.cause, verdict.detail
    if cause in _OUTSIDE_CAUSES:
        return Decided(OUTSIDE, cause, detail, rule=f"classify:{cause}", quoted=q)
    if where == NOTICE and _ONLY_OUTSIDE.search(text):
        return Decided(OUTSIDE, POLICY, "policy-rule", rule="notice:only-outside",
                       quoted=q)
    if cause == TRANSIENT or (where in (CHECK_RED, DEPLOY_RED)
                                     and _BUSY_OR_TIMEOUT.search(text)):
        passing = detail if cause == TRANSIENT else "busy-or-timeout"
        return Decided(TECHNICAL, TRANSIENT, passing, rule=f"classify:transient:{passing}",
                       play=_play_for_passing(where, stop), quoted=q)
    if cause == TREE:
        return Decided(TECHNICAL, cause, detail, rule="classify:tree",
                       play=authority.FREE_BRANCH, quoted=q)
    if cause == CODE:
        return Decided(TECHNICAL, cause, detail, rule="classify:code",
                       play=authority.CORRECT_CHANGE, quoted=q)
    if cause == REQUIREMENT and where not in (NO_CHANGE, NOTICE):
        return Decided(BUSINESS, cause, detail, rule="classify:requirement", quoted=q)

    # ── 5. the place's own default ───────────────────────────────────────────────────────────
    if where in (DEPLOY_RED, DEPLOY_UNCONFIRMED):
        # A CARD HELD BY ITS DEPLOY IS READ AGAIN BEFORE ANYBODY IS ASKED: a later green run that
        # contains the merge delivers it, and reading costs nothing and writes nothing
        return Decided(TECHNICAL, cause, detail, rule=f"place:{where}",
                       play=authority.CHECK_DELIVERY, quoted=q)
    if where == CHECK_RED:
        return Decided(TECHNICAL, cause, detail, rule="place:check-red",
                       play=authority.CORRECT_CHANGE, quoted=q)
    if where == STUCK:
        return Decided(TECHNICAL, cause, detail, rule="place:stuck",
                       play=authority.RESTART_JOB, quoted=q)
    return Decided(UNDECIDED, cause, detail, rule="none", quoted=q)


#: A stop's words that name a deploy — read where the place does not say it (a notice).
_A_DEPLOY = re.compile(r"\bdeploy(?:ed|ment|s)?\b|\bdelivery\b|\brelease pipeline\b", re.I)


def names_a_deploy(stop: Stop) -> bool:
    """Whether `stop`'s own words, with what addresses the agent quoted out, name a deploy."""
    text, _quoted = quoted_instructions(stop.note)
    return bool(_A_DEPLOY.search(text))


def _play_for_passing(where: str, stop: Stop) -> str:
    """The play for a stop whose cause passes, by where it stopped: a deploy is read again (a later
    green run may already hold it), a red check or pipeline is run again, a job that stopped on a
    read of the forge or the engine is started again. A notice says where in its words."""
    if where in (DEPLOY_RED, DEPLOY_UNCONFIRMED) or stop.fact("merged") \
            or (where == NOTICE and names_a_deploy(stop)):
        return authority.CHECK_DELIVERY
    if where == CHECK_RED or stop.fact("check"):
        return authority.RUN_PIPELINE_AGAIN
    if where == READ_FAILED:
        return authority.READ_AGAIN
    if where in (PARK, STUCK, SETUP_FAILED):
        return authority.RESTART_JOB
    return ""


def passing(stop: Stop) -> str:
    """The passing cause `stop`'s words name — a detail of `PASSING`, or `busy-or-timeout` — or
    "" when they name none. Read by the plays that run something again, on the words with the
    agent-addressed sentences quoted out: a planted "connection reset" in a comment to the agent
    never makes a run again."""
    text, _quoted = quoted_instructions(stop.note)
    verdict = classify_remedy(text, cause=stop.cause, stop=stop.entry)
    if verdict.cause == TRANSIENT and verdict.detail in PASSING:
        return verdict.detail
    if verdict.code:
        return ""
    return "busy-or-timeout" if _BUSY_OR_TIMEOUT.search(text) else ""


__all__ = ["BUSINESS", "CARD_QUESTION", "CHECK_RED", "DECISION", "DEFECT", "DEPLOY_RED",
           "DEPLOY_UNCONFIRMED", "Decided", "FACTORY_ROUND", "INFORMATION", "KINDS",
           "MANUAL_VERIFY", "MERGE_GATE", "NOTICE", "NO_CHANGE", "OUTSIDE", "PARK", "PART_UNFILED",
           "PASSING", "PRODUCTION_APPROVAL", "PROPOSAL", "READ_FAILED",
           "SETUP_FAILED", "START_REFUSED", "STUCK", "Stop", "TECHNICAL", "UNDECIDED",
           "WAIT_UNREAD", "WHERE", "decide", "names_a_deploy", "passing", "quoted_instructions"]
