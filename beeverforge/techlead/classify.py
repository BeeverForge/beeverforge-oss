"""What kind of failure this is, and therefore what resolves it (ADR-0020).

Today's factory classifies by SYMPTOM and mostly by accident: a rate-limited token pauses, a
recognised auth string rotates, and everything else — every shape of infrastructure hiccup — becomes
an impediment for a human. On 2026-07-26 that turned GitHub throttling, the most trivially
self-healing failure a system can have, into eighteen hours of held floor and nothing running.

So the taxonomy here is the REMEDY:

    transient   wait and try again          the factory's own
    credential  rotate, then escalate       the factory's, until the pool is exhausted
    environment a human, named              infrastructure is wrong and no retry changes it
    requirement the product role            the ticket is the problem (ADR-0019 §6)
    code        a human engineer            the change is genuinely wrong
    policy      a rule held, on purpose     the org refused a write it is DESIGNED to refuse —
                                            say the rule and the way around it, never "unknown"
    project     the client's own config     their setup:/manifest/validate is broken; the fix is
                                            in THEIR repo, and the message must say exactly where
    unknown     a human, told so plainly    nobody could tell

DETERMINISTIC, ON PURPOSE. Whether a message says GitHub throttled us is a fact about a string, not
a judgement — and a classifier that costs a model call cannot run on the path where the model is the
thing that failed. The agent's diagnosis still writes the human-facing explanation; this only
decides who acts.

UNKNOWN NEVER DEGRADES TOWARD RETRY. Retrying a failure nobody understood is how a token pool burns
on something structurally broken and a loop looks like progress. The bias is always toward
escalation — the same asymmetry as `observed` never becoming `accepted`. ONE TRY IS NOT A LOOP
(ADR-0065): a stop a second run may well not meet is run again once, and then it is a person's, told
what was tried (`one_try`).
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field

from beeverforge import namespace
from beeverforge.contracts import stop as stops
from beeverforge.techlead import voice

TRANSIENT, CREDENTIAL, ENVIRONMENT, REQUIREMENT, CODE, UNKNOWN = (
    "transient", "credential", "environment", "requirement", "code", "unknown")
#: C-27: the two classes a human used to resolve BY HAND, both previously "unknown". They are the
#: box/IO boundary's own shapes: a rule the org enforces on purpose, and a client repo whose own
#: commands are broken. Neither is the factory's to retry, and neither needs somebody who knows
#: this codebase — provided the message says what actually happened.
POLICY, PROJECT = "policy", "project"

#: ADR-0049 D4: the person's OWN working copy is in the way, and only they can move it.
#:
#: A NINTH CAUSE RATHER THAN A NINTH DETAIL, because every existing one gives this the wrong
#: sentence. It is not infrastructure (`environment` says "no attempt fixes it" — one `git stash`
#: does), not the project's own commands (`project`), not a rule the org enforces (`policy`), and
#: emphatically not `unknown`: the factory knows exactly what happened, because git said so and
#: named the file. Measured on the three sentences git actually produces — every one landed on
#: `unknown`, whose remedy is "I could not identify the cause from the error alone", said to
#: somebody standing in the repository one command away from the fix.
#:
#: It arrives with a local forge (the merge writes the person's own tree) and is not local-only: a
#: hosted deployment whose worker shares a checkout can reach it too.
#:
#: SECOND SHAPE (#623): the card's branch checked out in another working tree, a review tree or
#: the person's own checkout. The worktree box refuses it by name (`branch_held`) and the machine
#: declares the hold TREE; git's own sentence, which still reaches a park through the race window,
#: is matched too. Its remedy is to free the branch, not to commit or stash (`why.tree-held`).
TREE = "tree"

#: #184's merge watch: a check that blocks the pull request and no change to the code settles —
#: a required review, a linked work item, a CLA — or one failing with no log to act on. A person
#: settles it ON THE FORGE, and no retry of any kind helps.
#:
#: A TENTH CAUSE RATHER THAN A DETAIL ON ANOTHER, for the reason `TREE` is a ninth: every existing
#: one says the wrong sentence. `policy` is about the org refusing a WRITE and its way out is to
#: take `.github/workflows` out of scope; `environment` says infrastructure is wrong; `code` blames
#: a change that is fine; `unknown` says "I could not identify the cause" about a hold whose cause
#: the platform knows exactly, and prints it in the note one line above.
GATE = "gate"

#: EVERY CLASS, in the order the dashboards' tables read them — the ONE list of the taxonomy. The
#: autonomy table (`observability/autonomy.py`) and the outcomes' `parks` (`observability/query.py`)
#: each kept a copy, equal to it by hand (reviews of #545 and #554); a tenth class reached neither
#: until somebody remembered. They read this now, and a guard holds that every rule and every
#: declaration names a class in it.
CLASSES = (TRANSIENT, CREDENTIAL, ENVIRONMENT, REQUIREMENT, CODE, POLICY, PROJECT, TREE, GATE,
           UNKNOWN)

#: What a HOLD MAY SAY IT IS, and the short phrase that names it — the vocabulary a machine-made
#: park may put in `RunResult.hold_cause` instead of leaving the cause to be re-derived from its
#: own prose. A cause outside this map is not a declaration and is ignored, so a stranger's string
#: (or a test double's) can never invent a class or a remedy.
#:
#: NOT EVERY CAUSE IS HERE. A producer declares a class only where it KNOWS it: the merge watch
#: knows a gate is a gate and that a suite still red after N repair passes is the change's
#: problem. The hold that carries a FORGE'S OWN ERROR — "the checks could not be read (…)" —
#: knows nothing more than that sentence, so it declares nothing and the rules below read it, as
#: they always have.
_DECLARED: dict[str, str] = {
    GATE: "the-forge-gate",
    CODE: "the-change",
    REQUIREMENT: "the-ticket",
    TRANSIENT: "throttled",
    CREDENTIAL: "credential",
    ENVIRONMENT: "permission-or-infra",
    POLICY: "policy-rule",
    PROJECT: "project-config",
    TREE: "an edit in the way",
    UNKNOWN: "",
}

#: Where the failure happened, because it decides what a retry COSTS. A box that died during setup
#: has burned no agent tokens; one that died mid-execution has, and re-running it pays again.
SETUP, AGENT, UNPLACED = "setup", "agent", "unplaced"

#: A card's branch checked out in another working tree (#623): git's two wordings (2.34.1 "is
#: already checked out at", 2.43.0 "is already used by worktree at", measured 2026-10-17), and the
#: worktree box's own sentences (`branch_held`, and `branch_mid_operation` for a branch
#: mid-rebase or mid-bisect elsewhere, #54). One pattern, read by the rule below AND by
#: `remedy_for`, so the class and the sentence the park says cannot disagree.
_BRANCH_HELD = re.compile(
    r"is already (?:checked out at|used by worktree at)|"
    r"is (?:checked out|being rebased|being bisected) in (?:another working tree|your repository)",
    re.I)

#: A conflict with the base that was not finished in the box (`JobRunner._a_conflict_gets_a_builder_
#: pass`'s hold). A `code` stop, and read by `remedy_for` too, as the pattern above is: nothing is
#: wrong with the change, and its sentence must not say there is.
_CONFLICT = re.compile(r"conflicts with .* cannot be auto-rebased", re.I)

#: A merge somebody else set on the forge, which keeps a pass from pushing
#: (`forge.base.withdraw_before_a_push`). Read by `remedy_for` alone.
_SOMEBODY_ELSES_MERGE = re.compile(r"set .+ to merge by itself once its checks pass, so nothing "
                                   r"was pushed", re.I)


def _throttled(status_429: str) -> re.Pattern[str]:
    """The throttling rule, with `status_429` as its reading of a bare HTTP 429."""
    return re.compile(
        r"rate.?limit(?:ed|ing)?\b|api rate limit|secondary rate limit|abuse detection|"
        r"was submitted too quickly|" + status_429 + r"|too many requests|quota exceeded", re.I)


_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    # ---- the tracker's own credential sentences, read before throttling ------------------------
    # `different accounts`, `no api token reached` and `no email reached` are the Jira tracker's
    # own refusal (#749): an email and a token of different accounts, no token, or no email, which
    # Jira answers as an anonymous 404 (measured 2026-10-19). Without them the job's park line
    # `ticket: <first 120 characters>` read as `unknown`. They name the email and the card key,
    # either of which can carry a `429` (`ops429@acme.ai`, `DAR-429`); the refusal is a credential
    # whatever its arguments say.
    (CREDENTIAL, re.compile(r"different accounts|no api token reached|no email reached", re.I),
     "credential"),

    # ---- transient: time alone fixes these -----------------------------------------------------
    # The 429 counts only where the park lines put the HTTP status — Jira `failed: 429`, Azure
    # DevOps `→ 429`, gh `HTTP 429`, a line that starts with it, `status`/`code` 429, and an agent
    # harness's `API Error: 429` (codex reads only stderr for a pause, so its stream's refusal can
    # park as prose). A bare `429` read card `DAR-429`'s 404 and `ops429@acme.ai`'s refusal as
    # throttling. `status`/`code`/`error` need a separator before it, or `code429@acme.ai` is a
    # status too.
    (TRANSIENT, _throttled(r"(?:(?:^|failed:|→|->|\bhttp)[\s:=]*|"
                           r"(?:\bstatus(?: code)?|\bcode|\berror)[\s:=]+)429\b"), "throttled"),
    (TRANSIENT, re.compile(
        r"connection reset|connection refused|temporary failure in name resolution|"
        r"timed? ?out (?:while )?(?:connecting|reading)|network is unreachable|"
        r"tls handshake timeout|eof occurred|502 bad gateway|503 service unavailable|"
        r"504 gateway", re.I), "network"),
    (TRANSIENT, re.compile(
        r"capacityproviderexception|insufficient capacity|throttlingexception|"
        r"request limit exceeded|resource is not in the state", re.I), "cloud-capacity"),
    # A merge that lost a race, and a check that was still running. Both look like a hard failure
    # in the note and are neither: the branch moved because somebody else merged first, and CI that
    # overran its window has not failed, it is slow. Escalating either asks a person to press the
    # same button the factory could press itself.
    (TRANSIENT, re.compile(
        r"base branch was modified|head branch was modified|"
        r"pull request is not mergeable|merge already in progress|"
        r"didn'?t finish in the watch window|still (?:running|pending|queued)", re.I),
     "race"),

    # ---- credential: this token is bad; another may not be -------------------------------------
    (CREDENTIAL, re.compile(
        r"bad credentials|401 unauthorized|invalid.{0,12}(api key|token)|expired.{0,12}token|"
        r"authentication failed|disabled claude subscription|subscription access|"
        r"use an anthropic api key|please (run )?/?login|credit balance", re.I), "credential"),

    # ---- policy: the org refused a write it is DESIGNED to refuse (C-27) -----------------------
    # BEFORE environment, deliberately: the workflow-file rejection also says "permission", and
    # reading it as infrastructure sends a person to fix a rule that is working exactly as
    # intended. Lived here on 2026-08-01: the push rejection on `.github/workflows/**` is the
    # guardrail (CI/CD is human-only), and the escalation must carry the way AROUND it — take CI
    # out of the change — never a request to grant the bot the permission.
    (POLICY, re.compile(
        r"refusing to allow a github app to (?:create|update) workflow|"
        r"without `?workflows`? permission|"
        r"\.github/workflows.{0,80}(?:rejected|refused|denied)|"
        r"(?:rejected|refused|denied).{0,80}\.github/workflows|"
        r"push declined due to repository rule violations|"
        r"protected branch hook declined", re.I), "policy-rule"),

    # ---- project: the client's own configuration is broken (C-27) ------------------------------
    # `setup:`/`validate:` are the CLIENT's commands and the manifest is the CLIENT's file. These
    # used to land as "não consegui identificar a causa" — false, and the person it escalated to
    # then needed to know this codebase to discover the fix was never here at all.
    (PROJECT, re.compile(
        r"setup: .{0,120}exited \d|no manifest at |manifest: |"
        r"is not valid yaml|command not found|"
        r"validate .{0,40}(?:not found|unknown command)", re.I), "project-config"),

    # ---- environment: no retry changes this ----------------------------------------------------
    (ENVIRONMENT, re.compile(
        r"resource not accessible by integration|must have admin rights|403 forbidden|"
        r"permission denied|not authorized to perform|no such image|manifest unknown|"
        r"pull access denied|no space left on device", re.I), "permission-or-infra"),

    # ---- requirement: the ticket is the problem, and that belongs to the product role -----------
    (REQUIREMENT, re.compile(
        r"ticket too large|proposed no options|decision needed|needs? refinement|"
        r"acceptance criteria", re.I), "the-ticket"),

    # ---- code: the change is wrong -------------------------------------------------------------
    (CODE, re.compile(
        r"gate-suppression|suite is RED|validations then failed|" + _CONFLICT.pattern
        + r"|validations? failed after \d+ repair", re.I), "the-change"),

    # ---- the shapes a real park actually takes (C-27, measured 2026-08-05) ----------------------
    # Ten notes from this platform's own incident log were run through this classifier and SIX
    # came back `unknown` — which is the honest measure of the gap C-27 names. Each rule below is
    # one of those notes, and the `detail` is what its sentence gets to say.
    (REQUIREMENT, re.compile(
        r"no commits between .* and |nothing to commit|produced no diff", re.I),
     "empty-branch"),
    # ---- the person's own working copy, which only they can move (ADR-0049 D4) -----------------
    # GIT'S OWN WORDS, matched as git writes them. The two shapes are the whole of it: something
    # the merge would write is dirty, and something is half-done in the tree. Both are cleared by
    # the person in one command, and both are then `resume`.
    # FIRST OF THE TREE RULES: the box's own sentence also says "is checked out in", which the
    # half-done rule below matches, and the remedy differs (free the branch, not commit or stash).
    (TREE, _BRANCH_HELD, "another tree holds the branch"),
    (TREE, re.compile(
        r"your local changes to the following files would be overwritten|"
        r"please commit your changes or stash them|"
        r"local changes.{0,40}would be overwritten by (?:merge|checkout)", re.I),
     "an edit in the way"),
    (TREE, re.compile(
        r"(?:merge|rebase|cherry-pick|revert) in progress|"
        r"you have unmerged paths|fix conflicts and run|"
        r"not possible to fast-forward|is checked out in", re.I),
     "something half-done in the tree"),
    (ENVIRONMENT, re.compile(
        r"couldn'?t find remote ref|could not find remote ref|does not appear to be a git "
        r"repository|could not read username|authentication failed for", re.I),
     "forge-repo-or-credential"),
    (REQUIREMENT, re.compile(
        r"not merged within \d+d|merge deadline", re.I),
     "undecided-pr"),
    (REQUIREMENT, re.compile(
        r"agent stopped: turn cap|effort budget|cost ceiling", re.I),
     "ticket-too-big"),
)


#: WHAT A SERVICE THAT DID NOT ANSWER LEAVES BEHIND, in the words of what asked it: our own forge
#: adapters ("could not be reached", "did not answer in"), the forge's command line, git over the
#: network, the resolver, and a model service that is full. A status counts only where a status is
#: written (`HTTP 502`, `→ 503`, `API Error: 529`), for the reason the 429 above does: a card
#: called `SHOP-503` is not an outage.
#:
#: READ AFTER EVERY RULE ABOVE, so a sentence one of them knows keeps its class, and only by whoever
#: asks for it (`classify(services=…)`): a workflow's verdict drives its commands.
_NO_ANSWER_RE = re.compile(
    r"could not be reached|could not reach|did not (?:answer|respond) in|"
    r"could not resolve host|no such host|name or service not known|getaddrinfo|"
    r"failed to connect to|error connecting to|could not connect to server|"
    r"(?:connection|operation|read operation|request) timed out|i/o timeout|"
    r"context deadline exceeded|unexpected eof(?! while)|early eof|connection aborted|"
    r"remote end (?:hung up|closed connection)|"
    r"(?:^|failed:|→|->|\bhttp|\berror:|\bstatus(?: code)?|\bcode)[\s:=]*(?:500|502|503|504|529)\b|"
    r"\boverloaded(?:_error)?\b", re.I)


def _bare_429(rules: tuple[tuple[str, re.Pattern[str], str], ...]
              ) -> tuple[tuple[str, re.Pattern[str], str], ...]:
    """`rules` as they read before the 429 was anchored, for `classify(anchored_429=False)`: a
    bare `429` is throttling, and the tracker's credential sentences sit with the other credential
    words, after throttling, as one alternation did. Same cause and detail, so the same verdict."""
    sentences, rest = rules[0], rules[1:]
    out: list[tuple[str, re.Pattern[str], str]] = []
    for cause, pattern, detail in rest:
        if cause == CREDENTIAL and sentences not in out:
            out.append(sentences)
        out.append((cause, _throttled(r"429\b") if detail == "throttled" else pattern, detail))
    return tuple(out)


_BARE_429_RULES = _bare_429(_RULES)

#: How long to wait before trying a transient failure again, when the failure itself did not say.
#: GitHub's primary limit resets hourly, so a first attempt well inside that is wasted; a second
#: after it is usually enough.
_BACKOFF_SECONDS: tuple[int, ...] = (15 * 60, 45 * 60, 90 * 60)

#: How many times each class may be retried by the factory. Not one number, because the two kinds of
#: retry do not cost the same: waiting out a throttle consumes nothing, while re-running an agent
#: pays for a whole pass. Anything not listed is never retried.
_ATTEMPTS: dict[str, int] = {TRANSIENT: 3, CREDENTIAL: 2}

#: …and the cheap budget shrinks when the retry is expensive. A remedy that has not worked twice is
#: not a remedy; it is a loop with a good story.
_ATTEMPTS_IF_COSTLY: dict[str, int] = {TRANSIENT: 1, CREDENTIAL: 1}


#: LEGACY ONLY: a note whose PROSE says the automatic attempts are spent.
#:
#: The number is data now — `RunResult.attempts_spent`, carried into the park payload and handed
#: to `remedy_for` as `already_spent` (#124). This pattern remains for one reason and it is not
#: belt-and-braces: a job that parked BEFORE that field existed has a note and no number, and its
#: escalation must keep working. It reads notes the platform wrote in English and must not be
#: extended — matching our own emitted sentences is what coupled this module to its own wording
#: and made a translation card into a silent-disarm risk.
#:
#: The pt-BR alternative is deliberately GONE: it matched `remedy_for`'s own output ("já tentei N
#: tentativas e o problema continua"), so the module recognised its own voice as evidence.
_EXHAUSTED_LEGACY = re.compile(
    r"still .{0,24}after \d+ auto-resumes?|after \d+ (?:auto-)?(?:resumes?|retries|attempts)",
    re.I)


@dataclass(frozen=True)
class Verdict:
    cause: str = UNKNOWN
    stage: str = UNPLACED
    #: what matched, in the terms of the taxonomy — for the message a human reads
    detail: str = ""
    #: seconds the failure ITSELF asked us to wait, when it said so
    retry_after: int | None = None
    #: the note this verdict was read FROM. `remedy_for` needs it to see an exhaustion the note
    #: states in prose and no counter carries — kept on the verdict rather than passed separately
    #: so the two can never be given different strings.
    detail_source: str = ""
    #: the stop's own code, when it carries one (`contracts/stop.py`): then nothing here was read
    #: out of a sentence, and `spent` says whether anything is left to try
    code: str = ""
    spent: bool = False

    @property
    def costly(self) -> bool:
        """Whether retrying pays for an agent pass again. A setup failure has burned nothing."""
        return self.stage == AGENT


#: The two commands every human-facing refusal ends with. ONE string, so an escalation cannot be
#: written without them — the alternative is what the audit found: five different classes, five
#: sentences, and no way for the reader to act on any of them.
# `_WAYS_OUT` moved to `techlead/voice.py::WAYS_OUT` (#124): the two verbs a channel
# reply may carry are prose now, per language, and a guard feeds every rendered
# sentence's backticked verbs to the real parser.


@dataclass(frozen=True)
class Remedy:
    """What to do about it — and, when the answer is a person, why nothing else was tried."""

    action: str                      # "retry" | "rotate" | "escalate" | "product"
    wait_seconds: int = 0
    attempts_left: int = 0
    reason: str = ""
    say: str = ""                    # what to tell the channel while doing it
    #: Whether `say` ALREADY tells the reader which verbs to type, so a caller does not append the
    #: generic line and say them twice.
    #:
    #: A FLAG, BECAUSE THE CALLER WAS MATCHING THE PROSE (#124). `workflow.py` decided this with
    #: `"resume" not in steer and "skip" not in steer` — a substring test against the very sentence
    #: a translation card was about to rewrite. In Portuguese it happened to work; the first
    #: rendering of `say` in any other language would have started printing the verbs twice, or
    #: dropping them entirely, depending on which way the wording fell. What the sentence CONTAINS
    #: is knowledge its author has and nobody downstream should have to infer.
    teaches_the_verbs: bool = False
    notes: list[str] = field(default_factory=list)


#: The states a job stops in to ask somebody: they say more of a stop than words no rule knows.
_ASKED_OF_PEOPLE = ("needs_refinement", "blocked")

_STAGE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (AGENT, re.compile(r"agent stopped|agent errored|ci-repair agent|no result event", re.I)),
    (SETUP, re.compile(r"box failed|could not clone|clone:|checkout|setup", re.I)),
)


def _stage_of(text: str) -> str:
    for stage, pattern in _STAGE_RULES:
        if pattern.search(text or ""):
            return stage
    return UNPLACED


_RETRY_AFTER = re.compile(r"retry[- ]after[:= ]+(\d+)", re.I)


#: The ENGINE died under the job — a worker restart (a deploy), an OOM kill, an infrastructure
#: reap. Measured on the pilot (#159): a rebuild SIGTERMed the worker fifteen seconds into
#: `implementing`, the activity heartbeat timed out, and the park read "I could not identify the
#: cause" — while the tech-lead's own diagnosis, minutes later, identified it precisely and
#: recommended resume. Nothing is wrong with the ticket or the code; one retry is what a dev does.
_ENGINE_RE = re.compile(r"activity task timed out|heartbeat timed? ?out", re.I)


def _by_its_code(stop: object, note: str, state: str) -> Verdict | None:
    """What the registry says of a stop that carries a code (`contracts/stop.py`), None for one that
    carries none, or one this process does not know: those are read by their words."""
    entry = stops.heard(stop)
    kind = stops.kind_of(entry)
    if entry is None or kind is None:
        return None
    cause = entry.cause if kind.cause == stops.AS_SAID else kind.cause
    if cause not in _DECLARED:
        return None
    if cause == UNKNOWN and (state or "").lower() in _ASKED_OF_PEOPLE:
        cause = REQUIREMENT         # as a sentence nobody knows is read in such a state
    return Verdict(cause=cause, stage=kind.stage or entry.stage or UNPLACED,
                   detail=kind.detail or entry.detail or _DECLARED[cause],
                   retry_after=entry.retry_after, detail_source=note, code=kind.code,
                   spent=entry.spent or kind.may_try == stops.NOTHING)


def typed(stop: stops.Stop | None, note: str, *, cause: str = "") -> stops.Stop | None:
    """`stop` with the class of what the tool that failed said, for a kind whose cause is that
    (`stops.AS_SAID`): read here, where the stop is made, and by nobody after. `cause` is what the
    place that stops declares of it. Any other stop is as it was."""
    kind = stops.kind_of(stop)
    if stop is None or kind is None or kind.cause != stops.AS_SAID or stop.cause:
        return stop
    said = classify(note, cause=cause)
    return stop.model_copy(update={
        "cause": said.cause, "detail": said.detail,
        "stage": "" if said.stage == UNPLACED else said.stage,
        "retry_after": said.retry_after, "spent": bool(_EXHAUSTED_LEGACY.search(note or ""))})


def classify(note: str, *, state: str = "", engine: bool = True, cause: str = "",
             anchored_429: bool = True, services: bool = True, stop: object = None) -> Verdict:
    """What this failure is. Pure, and never raises: it reads a string.

    THE STOP'S OWN CODE FIRST (`stop`: the entry, or what a park publishes of it), and then no word
    of the sentence is read. The rest is for a stop made before stops had one.

    `cause` IS THE PARK'S OWN DECLARATION, AND IT WINS. A hold a machine made knows what it is —
    the merge watch parks on a check it has already typed — and having the classifier re-derive
    that from the hold's own prose made the verdict depend on words a vendor or a team chose. A
    blocking check a team named "rate-limit tests" matched the throttling rule, came back
    `transient`, and the workflow auto-resumed it three times at a full agent pass each before
    escalating (measured 2026-09-19, on the real workflow). Only a cause in `_DECLARED` counts, so
    a string nobody recognises — or a test double's — is not a declaration and the rules below
    still run. A hold with only prose is read exactly as it always was.

    Order matters — the first rule that matches wins, and they are ordered so that a message
    carrying both a credential word and a throttling word is read as throttling. A throttled call
    mentioning "token" is common; a revoked token that also says "rate limit exceeded" is not.

    `engine` gates the engine-death rule (#159), and exists for REPLAY, not for taste: this is
    called from inside a workflow, and a job parked under the old classification replays this
    very call — a different verdict there is a different command sequence, which is TMPRL1100.
    The workflow passes `workflow.patched(...)`; every other caller takes the default.
    `anchored_429` gates the status-anchored 429 for the same reason: a job parked on `DAR-429`'s
    404 was read `transient` (nap and re-run), and now reads `unknown` (escalate). False keeps the
    bare `429` and the rule order before it. `services` gates `_NO_ANSWER_RE`, the same way: a job
    parked on "could not be reached" was read `unknown`, and asked a person."""
    if (coded := _by_its_code(stop, note or "", state)) is not None:
        return coded
    text = note or ""
    stage = _stage_of(text)
    after = _RETRY_AFTER.search(text)
    retry_after = int(after.group(1)) if after else None

    declared = cause if isinstance(cause, str) and cause in _DECLARED else ""
    if declared:
        return Verdict(cause=declared, stage=stage, detail=_DECLARED[declared],
                       retry_after=retry_after, detail_source=text)

    if engine and _ENGINE_RE.search(text):
        return Verdict(cause=TRANSIENT, stage=stage, detail="engine-interrupted",
                       retry_after=retry_after, detail_source=text)

    for cause, pattern, detail in _RULES if anchored_429 else _BARE_429_RULES:
        if pattern.search(text):
            return Verdict(cause=cause, stage=stage, detail=detail, retry_after=retry_after,
                           detail_source=text)

    if services and _NO_ANSWER_RE.search(text):
        return Verdict(cause=TRANSIENT, stage=stage, detail="network", retry_after=retry_after,
                       detail_source=text)

    # A state the pipeline itself chose tells us more than an unmatched string.
    if (state or "").lower() in _ASKED_OF_PEOPLE:
        return Verdict(cause=REQUIREMENT, stage=stage, detail="the-ticket",
                       detail_source=text)
    return Verdict(cause=UNKNOWN, stage=stage, detail="", retry_after=retry_after,
                   detail_source=text)


# ── a service that did not answer: the factory tries again before anybody is asked ───────────────

#: The details of `TRANSIENT` that are a SERVICE NOT ANSWERING: the model's limit, the network or
#: the forge, a cloud with no room. NOT `engine-interrupted` (this platform's own machine, whose
#: retry runs a whole pass again) nor `race` (the forge answered, and said what it was).
_A_SERVICE = frozenset({"throttled", "network", "cloud-capacity"})

#: When it is tried again: soon at first, because most outages are minutes, then every half hour.
TRY_AGAIN_SECONDS: tuple[int, ...] = (2 * 60, 5 * 60, 10 * 60, 20 * 60)
THEN_EVERY_SECONDS = 30 * 60
#: For how long, before it is the operators': past this it is no longer something passing.
TRY_FOR_SECONDS = 6 * 3600


def _its_tries_are_spent(verdict: Verdict) -> bool:
    """Whether nothing is left to try: by the stop's code, or in the words of one without."""
    return verdict.spent if verdict.code else bool(
        _EXHAUSTED_LEGACY.search(verdict.detail_source or ""))


def unanswered(note: str, *, cause: str = "", spent: int = 0,
               stop: object = None) -> Verdict | None:
    """The verdict on a stop made because A SERVICE DID NOT ANSWER, or None for any other stop.

    None also for one whose tries are already spent, by number or in its own words: passing the
    six hours twice is a loop, not patience. Pure, like `classify`."""
    verdict = classify(note, cause=cause, stop=stop)
    if spent > 0 or _its_tries_are_spent(verdict):
        return None
    return verdict if verdict.cause == TRANSIENT and verdict.detail in _A_SERVICE else None


def next_try(made: int, waited: float) -> int | None:
    """Seconds until the next try, after `made` of them and `waited` seconds between them: None
    when the time is over. The last one falls on the end of it, never past it."""
    left = int(TRY_FOR_SECONDS - waited)
    if left <= 0:
        return None
    return min(TRY_AGAIN_SECONDS[made] if made < len(TRY_AGAIN_SECONDS) else THEN_EVERY_SECONDS,
               left)


#: THE STOPS A SECOND RUN MAY WELL NOT MEET, tried once by the factory before a person is asked: the
#: card's branch out in another tree, the machine's own state, a cause nobody could tell (a review
#: that did not finish is one), and a change whose gates stayed red, gone on from where it stopped.
#: NOT HERE, because no second run settles them: a ticket to rewrite, a rule of the organisation,
#: the project's own commands, a check only a person settles. A service, a credential and the engine
#: have tries of their own.
_ONE_TRY = frozenset({TREE, ENVIRONMENT, UNKNOWN, CODE})
ONE_TRY_SECONDS = 10 * 60


def one_try(verdict: Verdict, *, state: str, tried: Collection[str] = (),
            carries_on: bool = False) -> int:
    """Seconds until a stop is run once more by the factory, or 0 when it is a person's now.
    `tried` is the causes this job already ran again for, and `carries_on` whether a run would go on
    from what this one wrote: a change whose gates are red is not built a second time from nothing.
    THE ONE ANSWER the job acts on and the box stays quiet by (`JobRunner._the_job_tries_again`)."""
    cause = verdict.cause
    if cause in tried or (state or "").lower() not in ("on_hold", "failed"):
        return 0
    kind = stops.kind_of(verdict.code)
    if kind is not None and kind.may_try != stops.BY_ITS_CAUSE:
        again = kind.may_try == stops.ONCE or (
            kind.may_try == stops.ONCE_FROM_THE_WORK and carries_on)
        return ONE_TRY_SECONDS if again else 0
    return ONE_TRY_SECONDS if cause in _ONE_TRY and (cause != CODE or carries_on) else 0


def given_up(verdict: Verdict, *, tries: int, language: str | None = None) -> Remedy:
    """The tries of a service that did not answer are over: the operators', with what was tried."""
    said = voice.say(voice.REMEDY, "service.over", language, tries=tries,
                     detail=voice.say(voice.DETAIL, verdict.detail or "network", language),
                     hours=TRY_FOR_SECONDS // 3600)
    return Remedy(action="escalate", reason=said, teaches_the_verbs=True,
                  say=f"{said} {voice.pick(voice.WAYS_OUT, language)}")


def _its_own_reason(verdict: Verdict) -> str:
    """The reason a kind of stop has of its own (`contracts/stop.py`), "" for its class's."""
    kind = stops.kind_of(verdict.code)
    return kind.why if kind is not None else ""


def remedy_for(verdict: Verdict, *, already_tried: int = 0, already_spent: int = 0,
               language: str | None = None) -> Remedy:
    """What the factory should do — and `escalate` whenever that is the honest answer.

    `already_tried` is how many times this SAME ticket has been remedied for this cause, so an
    exhausted budget escalates instead of quietly resetting.

    `already_spent` is what SOMEBODY ELSE already burned before the park — the pause ladder's own
    auto-resumes. It arrives as a number (`RunResult.attempts_spent`) rather than being recovered
    from the note's wording, which is what it was until #124: the platform wrote "still
    rate-limited after 3 auto-resumes" and this module read the count back out with a regex, so
    the escalation depended on nobody rewording either sentence.

    `language` is the PROJECT's — this function only ever speaks first, so it never has a question
    whose language to follow (#124). Absent, it renders English: a caller that does not know the
    project is better served by a sentence it can read than by one in a language it did not
    choose."""
    cause = verdict.cause

    if cause == REQUIREMENT:
        # "MANDEI PARA O PRODUTO" WAS A CLAIM OF AN ACTION NOBODY PERFORMS (pilot, 2026-08-16).
        # `action="product"` is produced here and consumed NOWHERE — every reader of `.action`
        # tests it against `"retry"` — so the ticket went to no module, no queue and no person,
        # while the channel said, in the first person and the past tense, that it had been sent.
        # The pilot read it and answered "não entendi", which is the only honest reaction: he was
        # told a thing had happened and there was nothing to look at.
        #
        # This module already learned this once, on the retry path: *"SAYS WHAT HAPPENED, NOT WHAT
        # IT MEANT TO DO … once somebody learns the messages are aspirational, they stop trusting
        # all of them."* Routing a re-scope to the product role is a real feature and it does not
        # exist yet; until it does, the sentence describes the SITUATION and names who must act.
        return Remedy(action="product",
                      reason=voice.say(voice.REMEDY, "requirement.reason", language),
                      say=voice.say(voice.REMEDY, "requirement.say", language),
                      teaches_the_verbs=True)

    if cause == POLICY:
        # THE RULE IS RIGHT AND THE MESSAGE SAYS SO. The one wrong escalation here is "grant the
        # bot the permission" — the guardrail exists because CI/CD is human-only by design
        # (ADR: never-grant-bot-workflows). The executable way out is to take the refused files
        # out of the change's scope and hand THAT part to a person.
        return Remedy(
            action="escalate",
            reason=voice.say(voice.REMEDY, "policy.reason", language),
            say=voice.say(voice.REMEDY, "policy.say", language), teaches_the_verbs=True,
            # `notes` reaches no channel — nothing consumes `Remedy.notes` (measured #124) — so
            # it stays an English note to whoever reads this code, not a message to translate.
            notes=["the policy is the guardrail working; permission is never the answer"])

    if cause == PROJECT:
        # THE FIX LIVES IN THE CLIENT'S REPO. Saying "unknown" here sent people into THIS
        # codebase to discover the failing command was theirs all along — the exact "requires
        # someone who knows this codebase" failure C-27 exists to end. The note already carries
        # the command and its exit (the setup ground fix), so the sentence points there.
        return Remedy(
            action="escalate",
            reason=voice.say(voice.REMEDY, "project.reason", language),
            say=voice.say(voice.REMEDY, "project.say", language,
                          manifest=namespace.MANIFEST), teaches_the_verbs=True)

    if cause == TREE:
        # THE SENTENCE IS THE REMEDY HERE, more than anywhere else on this list: the person is
        # standing in the repository, the fix is one command, and the note above already carries
        # git's own words naming the file. So this says what to do and gets out of the way.
        #
        # A BRANCH ANOTHER TREE HOLDS (#623) is not an edit to commit or stash: the note names the
        # tree and the command that frees it. Replay: only the sentence changes, and both arms
        # escalate with the same verbs, so the workflow issues the same commands — the class
        # itself was `unknown` for this note before, which escalates too.
        why = _its_own_reason(verdict) or (
            "why.tree-held" if not verdict.code and _BRANCH_HELD.search(verdict.detail_source or "")
            else "why.tree")
        return Remedy(
            action="escalate",
            reason=voice.say(voice.REMEDY, why, language),
            say=voice.say(voice.REMEDY, "escalate.say", language,
                          why=voice.say(voice.REMEDY, why, language),
                          ways_out=voice.pick(voice.WAYS_OUT, language)),
            teaches_the_verbs=True)

    # GATE JOINS THEM RATHER THAN GETTING A BRANCH: the act is the same (a person, with the two
    # verbs), and what differs is one sentence — `why.gate`, which sends the reader to the note
    # above and to the forge. A retry is never offered, at any budget: no number of passes settles
    # a required review.
    if cause in (CODE, ENVIRONMENT, UNKNOWN, GATE):
        # A CONFLICT IS NOT A WRONG CHANGE: the operators read "the change itself is wrong" about
        # one that only could not be finished. Only the sentence changes, so a replay issues the
        # same commands.
        words = "" if verdict.code else verdict.detail_source or ""
        conflict = cause == CODE and _CONFLICT.search(words)
        # NOR IS A MERGE SOMEBODY ELSE SET A MYSTERY: "I could not identify the cause" was read
        # beside the sentence that named who had set it. The sentence only, for the same reason
        held = cause == UNKNOWN and _SOMEBODY_ELSES_MERGE.search(words)
        why = voice.say(voice.REMEDY, _its_own_reason(verdict) or (
            "why.conflict" if conflict else "why.gate" if held else f"why.{cause}"), language)
        # EVERY ESCALATION CARRIES A WAY OUT. Measured on this platform's own incident log
        # (C-27, 2026-08-05): these three classes covered six of ten real park notes and their
        # sentence was "Preciso de vocês: <why>." — true, and a dead end. Somebody who does not
        # know this codebase reads it and has no next move, which is precisely the gap C-27
        # exists to close: an escalation without an executable option is a silent wait with a
        # paragraph attached.
        return Remedy(action="escalate", reason=why,
                      say=voice.say(voice.REMEDY, "escalate.say", language, why=why,
                                    ways_out=voice.pick(voice.WAYS_OUT, language)),
                      teaches_the_verbs=True)

    # THE NOTE MAY ALREADY SAY THE RETRIES ARE SPENT. `already_tried` counts what THIS workflow
    # remedied, and a park can arrive carrying somebody else's exhaustion: "still rate-limited
    # after 3 auto-resumes" is the pause ladder giving up, and it matched the throttling rule and
    # came back `retry` — the platform proposing the very thing whose failure the sentence
    # describes. Measured on the real incident log (C-27, 2026-08-05).
    if already_spent > 0 or _its_tries_are_spent(verdict):
        return Remedy(
            action="escalate", attempts_left=0,
            reason=voice.say(voice.REMEDY, "exhausted.reason", language),
            say=voice.say(voice.REMEDY, "exhausted.say", language,
                          ways_out=voice.pick(voice.WAYS_OUT, language)),
            teaches_the_verbs=True)

    cap = (_ATTEMPTS_IF_COSTLY if verdict.costly else _ATTEMPTS).get(cause, 0)
    left = cap - already_tried
    if left <= 0:
        spent = (voice.say(voice.ATTEMPTS, "one", language) if cap == 1
                 else voice.say(voice.ATTEMPTS, "many", language, n=cap))
        return Remedy(
            action="escalate", attempts_left=0,
            reason=voice.say(voice.REMEDY, "spent.reason", language, spent=spent),
            say=voice.say(voice.REMEDY, "spent.say", language, spent=spent))

    if cause == CREDENTIAL:
        # The adapter already laps the pool WITHIN a run, so reaching here means every credential
        # failed once. Waiting is still worth one attempt: a subscription limit resets, and a
        # revoked token that was rotated by an operator in the meantime now works.
        wait = verdict.retry_after or _BACKOFF_SECONDS[0]
        return Remedy(action="retry", wait_seconds=wait, attempts_left=left,
                      reason=voice.say(voice.REMEDY, "credential.reason", language),
                      say=voice.say(voice.REMEDY, "credential.say", language,
                                    minutes=wait // 60))

    wait = verdict.retry_after or _BACKOFF_SECONDS[min(already_tried, len(_BACKOFF_SECONDS) - 1)]
    what = voice.say(voice.DETAIL, verdict.detail, language)
    return Remedy(
        action="retry", wait_seconds=wait, attempts_left=left,
        reason=voice.say(voice.REMEDY, "transient.reason", language, detail=what),
        say=voice.say(voice.REMEDY, "transient.say", language, detail=what,
                      minutes=wait // 60))
