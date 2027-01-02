"""What a pull request's checks ARE — typed by the forge's row, decided on in one table (#184).

THE CORE HAD ONE BIT FOR "THE PR'S CHECKS", AND IT DROVE AN AGENT. The port answered a four-valued
aggregate (`pr_ci_status` → success | failure | pending | none) and the durable merge watch turned
`failure` straight into a code repair (ADR-0004). Found on a live Azure DevOps deployment,
2026-09-18: a pull request whose only evaluations were two NON-blocking repository policies — one
of them *Work item linking*, which that team never satisfies, so it is `rejected` on every pull
request — read `failure` one second after it opened. No build had run, on the source branch or on
the merge ref. The repair pass fetched the failing logs (empty: there was no build), launched the
executor anyway with a brief that asserted a failure it could not show, did it again, and parked
the card `CI still failing after 2 repair attempt(s)`. Every card on that repository would have
taken the same path, at two paid agent passes each, over a reviewed diff.

"A CHECK FAILED" IS THREE QUESTIONS, and each has a different right answer:

    does it BLOCK the merge?      an advisory check that fails is information
    is it about the CODE?         a build can be fixed by editing files; a linked work item, a
                                  resolved comment, a required reviewer, a CLA cannot — ADR-0004's
                                  own rule: "whatever needs a human, ask"
    is there EVIDENCE to act on?  a repair with no failure log is a guess

The port carried none of the three, so each adapter answered whichever it had been bitten by: the
GitHub row learned *blocking* (`--required`) after an advisory e2e triggered repairs, then learned
that "no REQUIRED checks" means `none` (F-02); the Azure row learned that empty evaluations mean
`none`. One cell at a time, and the next forge — or the next kind of check — started over.

SO THE ROW SAYS WHAT EACH CHECK IS, AND THE CORE DECIDES ONCE. `pr_checks` rows grew three answers
(`blocking`, `kind`, and where the vendor has one a `remedy` and a `url`); `read` turns them into
`Check`s and attaches the failure log; `decide` is the only place a check becomes an act:

    a blocking CODE check failing, with evidence      → repair
    a blocking code check failing, WITHOUT evidence   → ask a person, naming the check
    a blocking PROCESS check failing                  → ask a person, with the check's remedy
    a NON-blocking check, whatever it says            → never changes the job's path; shown advisory

`unknown` is a kind, and an honest one: a status posted by an app this core has never heard of may
be a build or a CLA. It is repaired only when there is a failure log to act on — which is the one
fact that makes it about code — and asked about otherwise.

A ROW THAT HAS NEVER HEARD OF THIS KEEPS WORKING. A forge add-on written against the old port
answers `{name, bucket, state}` rows and the aggregate. It does not declare `checks_are_typed`, so
its aggregate is taken as its own statement about what blocks, the kind is `unknown`, and the same
table applies: a repair needs the log, and without one a person is asked. Nothing is widened on
the `ForgeAdapter` Protocol — the declaration is an attribute asked through `FORGE`, the way #179's
`item_space` is — and a test double is not a declaration: only a literal `True` counts.

"NOTHING GATES THIS MERGE" WAS STILL TWO FACTS IN ONE WORD. `none` answered both a pull request
nothing had looked at and one whose checks all ran and none of them blocks — the case this issue
was found on. The first is not a green pull request, and the merge watch's self-merge read it as
one. So the verdict says which of the four it is:

    failure    a check that BLOCKS the merge is failing (the rows say what it is about)
    advisory   checks ran, and not one of them can stop the merge — said, never acted on
    none       nothing ran: no row, or only optional rows the forge skipped — waited on, then
               said, except on a forge that declares no check ever runs on it
    pending    a blocking check is still running
    success    every blocking check passed, or was skipped by the repository's own rules

A SKIPPED BLOCKING CHECK IS SATISFIED (review of #320). A required workflow a path filter leaves
out of this diff did not run, and the repository's own rules say it had nothing to verify here:
GitHub's branch protection reads it as satisfied and says `clean`. Reading it as `none` withheld
the self-merge from every such pull request, for ever — a fully autonomous deployment turning
person-gated on one of the commonest setups there is. `none` is for a pull request nothing was
asked of, and a forge that KNOWS nothing is ever asked of one (`checks_never_run`, the local
forge) is not waited on for it either.

AND THE LOG IS THE BUILDS'. A forge that types its rows answers `failed_ci_logs` from its own
failing blocking builds (`forge/base.py`), so that log is evidence about its `code` rows only. It
was attached to every blind check a repair could be about, `unknown` included — so a required
status another app posted, red beside some failed build, was "repaired" from the build's log.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from pydantic import BaseModel, Field

from beeverforge.adapters.abilities import FORGE
from beeverforge.contracts.forge_capabilities import can, cannot
from beeverforge.contracts.forge_capabilities import declared as says_what_it_can_do

log = logging.getLogger("beeverforge.checks")

#: What a check is ABOUT. `code` can be fixed by editing files; `process` is settled by a person on
#: the forge; `unknown` is a row that cannot tell — and says so rather than guessing.
CODE, PROCESS, UNKNOWN = "code", "process", "unknown"
KINDS = (CODE, PROCESS, UNKNOWN)

#: How a check stands, in the port's own four buckets (the `bucket` a row always carried).
PASS, FAIL, PENDING, SKIP = "pass", "fail", "pending", "skip"

#: Vendor spellings of the four buckets that already reach the panel through `pr_checks`. `cancel`
#: is a failure on purpose: a cancelled required check must never read as green.
_BUCKETS = {"pass": PASS, "fail": FAIL, "cancel": FAIL, "pending": PENDING,
            "skip": SKIP, "skipping": SKIP}

#: What `decide` can conclude. `wait` is every answer that leaves the job on its path.
REPAIR, ASK, WAIT = "repair", "ask", "wait"

#: The two verdicts "nothing gates this merge" splits into: nothing RAN, or what ran is ADVISORY.
NOTHING_RAN, ADVISORY = "none", "advisory"

#: Why a person is asked.
NO_EVIDENCE = "no-evidence"
#: …a declared check's findings are of a head the pull request has left: the review of the head a
#: repair just pushed is still to come, and the watch waits for it (#1206).
STALE = "stale-findings"
#: …a declared check ended with a verdict that has no findings ("Inconclusive", "Review
#: unavailable"): it is re-run once, and then a person is asked (#1206).
INCONCLUSIVE = "inconclusive"
#: THE CLAUSE A FORGE SAYS WHEN THE COMMENT IT FOUND NAMES AN OLDER HEAD — written once, here,
#: because the table tells that cause from every other by it (`_findings_of`).
OLDER_HEAD = "names an older commit than the pull request's head"

#: Why a failing check has no `reason`, in a word a front end branches on: the forge was asked and
#: gives none; the platform cannot ask this forge; it was asked and could not be read; and, on the
#: panel's read alone, its answer had not come yet (`view._pr_checks`).
NOT_GIVEN, NOT_SUPPORTED, UNREAD, NOT_YET = "not-given", "not-supported", "unread", "not-yet"
#: The most of a forge's words about one check that is kept: a line in a note the board cuts at 400.
REASON_CHARS = 160
#: How many different reasons one sentence quotes. Every check is still named.
REASONS_SAID = 3

#: THE FIRST LINE OF THE EVIDENCE OF A CHECK THAT DECLARES WHERE ITS FINDINGS LIVE. The platform
#: writes it, ahead of the findings, so the repair pass is told it is acting on a review's
#: findings and not on a build log (`orchestrator/machine.py::repair_ci`), and so the re-run that
#: stands in for an agent when a log names no changed file is not taken for a review.
FINDINGS_HEADING = "Findings published by the required check"


def carries_findings(evidence: str) -> bool:
    """Whether `evidence` holds a declared check's findings ANYWHERE, not only first: with a build
    log and the declared check both failing, `decide` joins the evidence in the forge's row order
    and the build's log can come first (#1205's review). A line that starts with
    `FINDINGS_HEADING` is the platform's own, written by `_findings_of`."""
    return any(line.startswith(FINDINGS_HEADING) for line in evidence.splitlines())


class Check(BaseModel):
    """One check on a pull request, as its forge's row describes it."""

    name: str = "check"
    bucket: str = PENDING
    #: The vendor's own word for the state, kept for display only — never decided on.
    state: str = ""
    #: Whether this check can stop the merge. True when a row does not say: a gate nobody can
    #: read is not an advisory one, and the table never repairs or asks on a non-failure anyway.
    blocking: bool = True
    kind: str = UNKNOWN
    #: The failure log an agent could act on, or "". Attached by `read`; a row may bring its own.
    evidence: str = ""
    #: Where a person reads this check on the forge, or "".
    url: str = ""
    #: For a check a person settles: what they do, in the vendor's words. "" when the row has none.
    remedy: str = ""
    #: Which of its results expired when the base moved, with nothing running in its place
    #: (`<head>..<what it ran on>`); "" for every other check.
    expired: str = ""
    #: For a check that declared where its findings live and gave none: why, in a clause a person
    #: can act on ("no comment starts with its marker"). "" for every other check.
    cause: str = ""
    #: The project declared where this check's findings live (#1205): the row says so.
    declared: bool = False
    #: A declared check whose status says it ended without a verdict (`checks.<name>.inconclusive`).
    inconclusive: bool = False
    #: A declared check whose findings are of an older head than the pull request's.
    stale: bool = False
    #: WHY A FAILING CHECK FAILED, in the forge's own words, one line (`say_why`, `as_said`). ""
    #: when there is none, and then `no_reason` says which kind of none; both are "" for a check
    #: that is not failing, for one whose log is `evidence`, and for one nobody asked about.
    reason: str = ""
    no_reason: str = ""
    #: A failing check that never ran: the forge ended it before its first step, so nothing about
    #: the change was looked at. False also when the forge does not say.
    never_started: bool = False

    @property
    def failing(self) -> bool:
        return self.bucket == FAIL

    @property
    def advisory(self) -> bool:
        return not self.blocking


def from_row(row: object) -> Check | None:
    """One `pr_checks` row as a `Check`, or None for something that is not a row.

    LENIENT ABOUT WHAT IS MISSING, STRICT ABOUT WHAT IS SAID. A row from before #184 carries
    `{name, bucket, state}` and reads as blocking and `unknown`; a `blocking` that is not a bool or
    a `kind` outside the three is a row that did not say, not a value to act on."""
    if not isinstance(row, dict):
        return None
    blocking = row.get("blocking")
    kind = row.get("kind")
    return Check(
        name=str(row.get("name") or "check"),
        bucket=_BUCKETS.get(str(row.get("bucket") or "").lower(), PENDING),
        state=str(row.get("state") or ""),
        blocking=blocking if isinstance(blocking, bool) else True,
        kind=kind if kind in KINDS else UNKNOWN,
        evidence=str(row.get("evidence") or ""),
        url=str(row.get("url") or ""),
        remedy=str(row.get("remedy") or ""),
        expired=row["expired"] if isinstance(row.get("expired"), str) else "",
        declared=row.get("declared") is True,
        inconclusive=row.get("inconclusive") is True,
    )


def verifies(blocking: object, kind: object) -> bool:
    """Whether a gate of the base verifies the change itself: it stops the merge, and it is not a
    rule only a person settles. What a read-commit merge requires of a base: without one,
    nothing on the forge would stand between a commit and its merge."""
    return blocking is True and kind != PROCESS


class CiDecision(BaseModel):
    """What the merge watch does about a pull request's checks, and what it says while doing it."""

    #: The port's aggregate: `failure` | `pending` | `success` over the BLOCKING checks; when none
    #: blocks, `advisory` if checks ran and `none` if nothing did.
    verdict: str = NOTHING_RAN
    action: str = WAIT
    #: The blocking checks the action is about, by name.
    checks: list[str] = Field(default_factory=list)
    #: Why a person is asked: `process` or `no-evidence`. "" otherwise.
    why: str = ""
    #: One sentence a person can act on, when the action is `ask`.
    note: str = ""
    #: The failure statement a repair pass is given, when the action is `repair`.
    evidence: str = ""
    #: Non-blocking checks that are failing — shown, never acted on.
    advisory: list[str] = Field(default_factory=list)
    #: The sentence about them (`advisory_note`), with why each failed. Written with the decision,
    #: because only its reader has the reasons; "" in a history recorded before it, whose wait is
    #: worded from the names, as it was.
    advisory_said: str = ""
    #: The forge declares that no check ever runs on it (`declares_no_checks`): `none` is then its
    #: whole answer, not a pull request nobody has looked at yet, and the merge watch does not
    #: wait on it. False on every other forge, and in every history recorded before it existed.
    nothing_expected: bool = False
    #: The result of a blocking check that expired when the base moved, while nothing runs in its
    #: place (`Check.expired`): pending for ever unless somebody asks for it again. "" otherwise,
    #: and in every decision recorded before it.
    expired: str = ""
    #: Whether a check that verifies the change stands before this merge (`verifies`). Read by a
    #: job whose project takes the commit that was read; False in every older decision.
    verified_on_the_forge: bool = False
    #: The checks a repair is about, typed — name, link and failure log — so a park can say WHICH
    #: check, WHICH step and WHY (#1022). Bounded (`MOST_KEPT`, and each one's evidence to
    #: `MOST_EVIDENCE_CHARS`): `checks` still names every one.
    #: Empty on every decision recorded before it, which then parks with its first line alone.
    failing: list[Check] = Field(default_factory=list)
    #: THE DECLARED CHECKS THIS DECISION IS ABOUT (#1206): the ones a repair reads its findings
    #: from, or the ones a person is asked about. Their findings are in the comment the project
    #: declared, so the tech lead's take on a park about them — the park of a CI repair budget
    #: spent on those findings included — is never to skip them.
    declared: list[str] = Field(default_factory=list)
    #: The head the pull request had when `why` is `stale-findings`, so the watch can tell a head
    #: that moved from one still waiting for its review. "" otherwise, and in every older history.
    head: str = ""
    #: THE BLOCKING CHECKS FAILING BESIDE THEM THAT NO REPAIR IS ABOUT: one with no log (a status
    #: another app posted, red beside a failed build) or one a person settles. A park names EACH
    #: failing check, not only the ones a repair could read, so these travel too — their name, link
    #: and remedy, WITHOUT evidence: a line each in the history, never a log. Filled beside a
    #: repair only; empty on every decision recorded before it.
    unrepaired: list[Check] = Field(default_factory=list)
    #: What the project declares, and the product's version, as they stand at this look
    #: (`merge_policy.decided_with`). "" where it was not asked for or could not be read, and in
    #: every older history, which replays as it recorded.
    decided_with: str = ""


#: How many failing checks a decision carries, typed: the history stores them.
MOST_KEPT = 6
#: THE MOST A KEPT CHECK'S EVIDENCE HOLDS. The decision lands in the workflow's history, and the
#: whole failure statement the repair pass reads already travels in `CiDecision.evidence`; what a
#: kept check is for is the park note (`runtime/ci_park.py`): the check, the STEP of the log's
#: first error and four lines that say why. A few kilobytes keep all of that.
MOST_EVIDENCE_CHARS = 4096
#: THE MOST OF A DECLARED CHECK'S FINDINGS THE REPAIR PASS IS HANDED, through the same
#: `bounded_evidence`. A review is read from the top, and the cut keeps a long text's last lines:
#: under `MOST_EVIDENCE_CHARS` the review this check published on #1205's own pull request (7,830
#: characters, 2026-12-18) reached the agent as its eight closing lines. This bound holds a review
#: of that length whole; the history keeps only the kept check's excerpt either way (`failing`).
MOST_FINDINGS_CHARS = 16_000
#: What survives of a log, in lines: the heading of the step the first error is in, the lines
#: before that error (the note shows them when the errors are few), the first errors, or the log's
#: last lines when it has no error line. Each line is cut: a minified bundle is one line.
_LINES_BEFORE, _ERRORS_KEPT, _TAIL_KEPT, _LINE_CHARS = 8, 12, 8, 300
_ERROR_TOKEN = "##[error]"
_STEP_HEADING = "### "


def bounded_evidence(log: str, *, limit: int = MOST_EVIDENCE_CHARS) -> str:
    """`log` as a kept check holds it: the log itself when it fits, else the lines the park note
    reads (see `MOST_EVIDENCE_CHARS`) and a line saying how much was left out, within `limit`.
    The note written from this is the note the whole log writes."""
    if len(log) <= limit:
        return log
    lines = log.split("\n")
    errors = [i for i, line in enumerate(lines) if _ERROR_TOKEN in line]
    if errors:
        first = errors[0]
        heading = next((i for i in range(first - 1, -1, -1)
                        if lines[i].startswith(_STEP_HEADING)), None)
        keep = sorted(({heading} if heading is not None else set())
                      | set(range(max(0, first - _LINES_BEFORE), first))
                      | set(errors[:_ERRORS_KEPT]))
    else:
        keep = list(range(max(0, len(lines) - _TAIL_KEPT), len(lines)))
    kept = [lines[i][:_LINE_CHARS] for i in keep]
    left_out = len(log) - sum(len(lines[i]) + 1 for i in keep)
    marker = f"[{left_out} characters of the log left out]"
    text = "\n".join([marker, *kept])
    while len(text) > limit and len(kept) > 1:
        kept.pop(len(kept) // 2)          # the middle goes first: the heading and the errors stay
        text = "\n".join([marker, *kept])
    return text[:limit]


#: The characters of room given up so a review ends at the end of a line.
_MOST_LEFT_FOR_A_WHOLE_LINE = 1_000
_NOT_READ = re.compile(r"^\W*not read\b", re.IGNORECASE)


def _without_the_extras(text: str, *, footer: bool, not_read: bool) -> str:
    """`text` without its footer (from the last `---` line) and/or its "Not read" block (its line
    and what follows, up to the next heading). What neither names is kept as it is."""
    lines = text.split("\n")
    if footer:
        rules = [i for i, line in enumerate(lines) if line.strip() == "---"]
        if rules:
            lines = lines[:rules[-1]]
    if not_read:
        out: list[str] = []
        skipping = False
        for line in lines:
            if _NOT_READ.match(line):
                skipping = True
                continue
            if skipping and line.startswith("#"):
                skipping = False
            if not skipping:
                out.append(line)
        lines = out
    return "\n".join(lines).rstrip("\n") + ("\n" if text.endswith("\n") else "")


def kept_review(text: str, *, limit: int, pr: str = "") -> str:
    """A REVIEW'S FINDINGS WITHIN `limit`, by their own rule and not a build log's: `text` itself
    when it fits; else kept from the top at a line boundary, the footer dropped first, then the
    "Not read" block, and only then findings from the end, with a last line saying how many
    characters were left out and where the whole review is (`pr`). Never the tail, never the
    middle: the findings are read from the first one, and the repair pass and every harness use
    this one bound, so nothing cuts the text again."""
    if len(text) <= limit:
        return text
    where = f", the pull request {pr}" if pr else " of the pull request"

    def said(body: str) -> str:
        return (f"{body.rstrip()}\n\n[{len(text) - len(body.rstrip()):,} characters of the review "
                f"were left out from the end; the whole of it is in its comment{where}]")

    for footer, not_read in ((True, False), (True, True)):
        body = _without_the_extras(text, footer=footer, not_read=not_read)
        if len(said(body)) <= limit:
            return said(body)
    body = _without_the_extras(text, footer=True, not_read=True)
    room = max(0, limit - len(said("")) - 12)   # 12: the digits of a count
    cut = body.rfind("\n", 0, room + 1)
    kept = body[:cut] if cut > 0 and room - cut <= _MOST_LEFT_FOR_A_WHOLE_LINE else body[:room]
    return said(kept)[:limit]


def for_the_history(decision: CiDecision) -> CiDecision:
    """THE DECISION AS THE WORKFLOW'S HISTORY KEEPS IT: `failing` is already an excerpt per check,
    and `evidence` - which the table fills with the WHOLE log of every fixable check, for a repair
    pass that reads it where it was decided - is cut to those excerpts. Nothing in the workflow
    reads `evidence` back: the repair pass reads the forge's checks again where it runs."""
    if not decision.evidence:
        return decision
    kept = ("\n\n".join(dict.fromkeys(c.evidence.strip() for c in decision.failing))
            if decision.failing else bounded_evidence(decision.evidence))
    return decision.model_copy(update={"evidence": kept})


def _kept(evidence: str) -> str:
    """What the history and the park's note keep of one check's evidence: a log keeps the lines
    that say why, and a review's findings keep their FIRST lines — a review is read from the top,
    and the cut a log gets would keep only its closing lines (#1206)."""
    if not carries_findings(evidence):
        return bounded_evidence(evidence)
    if len(evidence) <= MOST_EVIDENCE_CHARS:
        return evidence
    return evidence[:MOST_EVIDENCE_CHARS].rsplit("\n", 1)[0]


def _names(checks: list[Check]) -> str:
    return ", ".join(f"'{c.name}'" for c in checks)


def _how(checks: list[Check]) -> str:
    """How failing checks stand, those with one reason together: `'a', 'b' did not start ("...")`.
    A check that never started is not called failing: it said nothing about the change."""
    quoted = list(dict.fromkeys(c.reason for c in checks if c.reason))[:REASONS_SAID]
    alike: dict[tuple[bool, str], list[Check]] = {}
    for c in checks:
        alike.setdefault((c.never_started, c.reason if c.reason in quoted else ""), []).append(c)
    return ", ".join(
        f"{_names(these)} "
        + ("did not start" if never else "is failing" if len(these) == 1 else "are failing")
        + (f' ("{reason}")' if reason else "")
        for (never, reason), these in alike.items())


def decide(checks: list[Check]) -> CiDecision:
    """THE table. Pure: the same checks always give the same act, and no forge is named here."""
    required = [c for c in checks if c.blocking]
    blocking = [c for c in required if c.bucket != SKIP]
    advisory = [c.name for c in checks if c.advisory and c.failing]
    failing = [c for c in blocking if c.failing]
    if not failing:
        if not blocking and required:
            # EVERY BLOCKING CHECK WAS SKIPPED, by the repository's own rules: nothing it asks of
            # this change is left undone, which is how the forge's branch protection reads it.
            verdict = "success"
        elif not blocking:
            # NOTHING GATES THIS MERGE, AND THAT IS TWO FACTS: checks ran and none can stop it, or
            # nothing ran at all. A skipped optional check did not run.
            verdict = ADVISORY if any(c.bucket != SKIP for c in checks) else NOTHING_RAN
        elif any(c.bucket == PENDING for c in blocking):
            verdict = "pending"
        else:
            verdict = "success"
        stands = any(verifies(c.blocking, c.kind) for c in checks)
        return CiDecision(verdict=verdict, advisory=advisory, verified_on_the_forge=stands,
                          advisory_said=advisory_note([c for c in checks
                                                       if c.advisory and c.failing]),
                          expired=next(
            (c.expired for c in required if c.expired), ""))

    # WHAT THE FACTORY CAN DO COMES FIRST. With a build and a process check both red, the repair
    # costs the machine's time and the question costs a person's — so the person is asked once,
    # afterwards, about whatever is still in the way.
    fixable = [c for c in failing if c.kind != PROCESS and c.evidence.strip()]
    if fixable:
        unrepaired = [c.model_copy(update={"evidence": ""}) for c in failing
                      if c.kind == PROCESS or not c.evidence.strip()]
        return CiDecision(
            verdict="failure", action=REPAIR, checks=[c.name for c in fixable],
            unrepaired=unrepaired,
            evidence="\n\n".join(dict.fromkeys(c.evidence.strip() for c in fixable)),
            advisory=advisory,
            failing=[c.model_copy(update={"evidence": _kept(c.evidence)})
                     for c in fixable[:MOST_KEPT]],
            declared=[c.name for c in fixable if c.declared])

    process = [c for c in failing if c.kind == PROCESS]
    blind = [c for c in failing if c.kind != PROCESS]
    said: list[str] = []
    if process:
        remedies = list(dict.fromkeys(c.remedy.strip() for c in process if c.remedy.strip()))
        said.append(
            f"{_names(process)} must pass before this pull request can merge, and no change to "
            f"the code settles {'it' if len(process) == 1 else 'them'} — a person does, on the "
            f"forge" + (f": {' '.join(remedies)}" if remedies else "."))
    explained = [c for c in blind if c.cause]
    blind = [c for c in blind if not c.cause]
    for c in explained:
        if c.inconclusive:
            said.append(f"'{c.name}' ended without a verdict ({c.cause}), so there are no "
                        f"findings to repair. Read it on the forge"
                        + (f" ({c.url})" if c.url else "") + " and run it again.")
            continue
        said.append(f"'{c.name}' is failing and its findings are not readable: {c.cause}. "
                    f"Read it on the forge" + (f" ({c.url})" if c.url else "")
                    + " and fix or re-run what is behind it.")
    if blind:
        where = next((c.url for c in blind if c.url), "")
        said.append(
            f"{_how(blind)} and the forge has no "
            f"failure log for {'it' if len(blind) == 1 else 'them'}, so there is nothing a repair "
            f"pass could act on — read {'it' if len(blind) == 1 else 'them'} on the forge"
            + (f" ({where})" if where else "") + " and fix or re-run what is behind "
            f"{'it' if len(blind) == 1 else 'them'}.")
    # WHY, WHEN THE ONLY CHECKS LEFT ARE DECLARED ONES WITH ONE CAUSE (#1206): a verdict with no
    # findings is re-run, and findings of a head that is gone are waited for. Anything else — a
    # build with no log beside them, a missing comment — is the old ask.
    why = NO_EVIDENCE
    if process:
        why = PROCESS
    elif explained and not blind:
        if all(c.inconclusive for c in explained):
            why = INCONCLUSIVE
        elif all(c.stale for c in explained):
            why = STALE
    return CiDecision(
        verdict="failure", action=ASK, checks=[c.name for c in failing], why=why,
        note=" ".join(said), advisory=advisory,
        declared=[c.name for c in failing if c.declared])


def declares_no_checks(forge: object) -> bool:
    """Whether `forge` says no check EVER runs on it — `checks_never_run = True` on the row, a
    literal `True` and nothing else, as with `checks_are_typed`. The local forge is a directory on
    this machine: its `[]` is the whole answer, the way its `merge_gates` `[]` is "asked, and
    nothing gates a merge here", and not a pull request no check has reported on yet."""
    return FORGE.ask(forge, "checks_never_run", False) is True


def declares_typed_checks(forge: object) -> bool:
    """Whether `forge`'s `pr_checks` rows say what each check is. A literal `True` on the row and
    nothing else: a `MagicMock` answers every attribute with a truthy mock, and a test double is
    not a declaration (#179's rule, for the same reason)."""
    return FORGE.ask(forge, "checks_are_typed", False) is True


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_TAG = re.compile(r"<!--.*?-->|<[^<>]*>", re.DOTALL)
_LINK = re.compile(r"!?\[([^\[\]]*)\]\([^()\s]*\)")
#: The emphasis, the code marks and the quote of Markdown; not `_`, which names are written with.
_MARKS = re.compile(r"[`*~|]+|^\s*>+")
_SENTENCE_END = re.compile(r"[.!?](?= )")
#: How much of a text its one line is looked for in: an app may write 65,535 characters.
_LOOKED_AT = 4000


def as_said(text: str, clean: Callable[[str], str]) -> str:
    """One line of what a forge says of a check, fit for a note, or "" (`Check.reason`).

    IT IS SOMEBODY ELSE'S TEXT: any workflow prints an annotation and any app writes a summary, and
    a note is a card's comment, a channel's message and a page. What a terminal or a browser acts on
    goes first, so that it cannot hide a credential from `clean`, which reads the text whole: a cut
    could leave half of one. Then the markup, and the `@` that would call somebody."""
    text = _ANSI.sub("", text)
    text = "".join(c for c in text if c in "\n\t " or unicodedata.category(c)[0] != "C")
    text = _LINK.sub(r"\1", _TAG.sub("", clean(text)[:_LOOKED_AT])).replace("<", "‹")
    lines = [" ".join(_MARKS.sub("", line).split()) for line in text.split("\n")]
    # A SUMMARY OFTEN OPENS WITH ITS HEADING, which names it and says nothing
    said = next((line for line in lines if line and not line.startswith("#")),
                next((line.lstrip("# ") for line in lines if line.strip("# ")), ""))
    if len(said) > REASON_CHARS:
        whole = [m.end() for m in _SENTENCE_END.finditer(said) if m.end() <= REASON_CHARS]
        said = said[:whole[-1]] if whole else said[:REASON_CHARS - 1].rstrip() + "…"
    return said.replace("@", "@\u200b")


def unexplained(checks: list[Check]) -> list[Check]:
    """The failing checks nobody can say the reason of yet: no reason, and no log to read it in."""
    return [c for c in checks if c.failing and not c.reason and not c.evidence.strip()]


def say_why(forge: object, pr: str, checks: list[Check], clean: Callable[[str], str]) -> None:
    """Write on each failing check why it failed, where `forge` can say (`Check.reason`), and which
    kind of nothing it is where it cannot (`Check.no_reason`).

    ASKED ONLY WHEN SOMETHING FAILED AND NO LOG SAYS WHY, and once for all of them: on GitHub that
    is one more request. NEVER RAISES: a check whose reason could not be read is still a check that
    failed, and what the watch does about it does not wait for its reason.

    A ROW ANSWERS `check_reasons(pr=, checks=[(name, url), ...])` with `{(name, url): (the reason in
    its own words or "", whether the check never started)}`. One it leaves out it could not tell.

    `clean` takes the credentials out (`runtime/failure_evidence.scrubbed`). Handed in, because the
    contracts import nothing that reads this process's secrets."""
    blank = unexplained(checks)
    if not blank:
        return
    ask = FORGE.ask(forge, "check_reasons")
    if not callable(ask):
        for c in blank:
            c.no_reason = NOT_SUPPORTED
        return
    said: dict[tuple[str, str], tuple[str, bool]] = {}
    try:
        said = {of: (as_said(str(text or ""), clean), never is True) for of, (text, never) in
                dict(ask(pr=pr, checks=[(c.name, c.url) for c in blank])).items()}
    except Exception as exc:  # noqa: BLE001 - the reason is a courtesy; the checks stand
        log.warning("could not read why %s failed on %s (%s)", _names(blank), pr, str(exc)[:160])
    for c in blank:
        c.reason, c.never_started = said.get((c.name, c.url), ("", False))
        c.no_reason = ("" if c.reason else
                       NOT_GIVEN if (c.name, c.url) in said else UNREAD)


def read(forge: object, pr: str, *, clean: Callable[[str], str] | None = None) -> list[Check]:
    """The pull request's checks, typed, with the failure log attached where one is needed — and,
    for a caller that says them to somebody and hands in `clean`, why each one failed (`say_why`).

    RAISES WHAT THE FORGE RAISES. An unreadable gate is not an absent one — the caller degrades
    (the merge watch treats it as pending and says so), it does not get an empty list that reads
    as "nothing gates this merge".

    THE LOG IS READ ONLY WHEN A BLOCKING CHECK THAT COULD BE ABOUT CODE IS RED, and once. It is the
    expensive read on every forge, and it is the fact the table turns on: `failed_ci_logs` empty
    is exactly "there is nothing a repair could act on".

    AND IT IS ATTACHED ONLY WHERE IT IS EVIDENCE. A typed row answers the log of its failing
    blocking BUILDS, so on such a forge it describes the `code` rows and no other: an `unknown`
    one — a status another app posted — keeps only what its own row brought. A row that only
    answers the aggregate cannot say which red check its log is about, so there it goes to every
    blind check, as its aggregate is its own statement."""
    typed = declares_typed_checks(forge)
    if typed:
        checks = [c for c in map(from_row, forge.pr_checks(pr=pr) or []) if c is not None]
    else:
        checks = _from_the_aggregate(forge, pr)
    blind = [c for c in checks
             if c.blocking and c.failing and not c.evidence.strip()
             and (c.kind == CODE if typed else c.kind != PROCESS)]
    declared = declared_checks(forge)
    ordinary = [c for c in blind if c.name not in declared]
    if typed and says_what_it_can_do(forge) is not None and not can(forge, "check_findings"):
        # A STATUS ANOTHER APP POSTED, on a forge that cannot read what it found (#1299): the stop
        # names what is missing, not only that there is no log
        for c in checks:
            if (c.blocking and c.failing and c.kind == UNKNOWN and not c.evidence.strip()
                    and not c.cause):
                c.cause = cannot(forge, "check_findings", instead=False)
    for c in blind:
        if c.name in declared:
            c.declared = True
            if c.inconclusive:
                # A VERDICT WITH NO FINDINGS: its comment, if any, requested no change, so none is
                # read and none is handed to an agent
                c.cause = "its status says the review did not reach a verdict"
                continue
            c.evidence, c.cause = _findings_of(forge, pr, c.name)
            c.stale = OLDER_HEAD in c.cause
    if ordinary:
        logs = str(forge.failed_ci_logs(pr=pr) or "")
        for c in ordinary:
            c.evidence = logs
    if clean is not None:
        say_why(forge, pr, checks, clean)
    return checks


def declared_checks(forge: object) -> dict:
    """The checks the project declared a place for the findings of, `{name: CheckDecl}`. A dict
    and nothing else counts: a `MagicMock` answers every attribute, and a test double is not a
    declaration."""
    got = FORGE.ask(forge, "declared_checks")
    return got if isinstance(got, dict) else {}


def reads_findings(forge: object) -> bool:
    """Whether `forge` can read what a failing check reported. Its class is asked too, because a
    `MagicMock` answers every attribute and a test double can read nothing."""
    return (callable(getattr(type(forge), "check_findings_why", None))
            and can(forge, "check_findings"))


def tell_declared_checks(forge: Any, manifest: object) -> Any:
    """`forge`, told which checks `manifest` declared a place for the findings of — the one door
    both readers of the checks go through, the worker's (`read_ci_checks`, the repair gate) and
    the remote box's (`boxed_job.run_ci_repair`), which builds a forge of its own.

    ONLY A FORGE THAT CAN READ FINDINGS (`check_findings_why`) IS TOLD, and only when the manifest
    declares one: every other forge, and every project with no `checks:`, is handed back exactly
    as it came, so its decisions are what they were."""
    if not reads_findings(forge):
        return forge
    declared = {name: d for name, d in (getattr(manifest, "checks", None) or {}).items()
                if getattr(d, "findings", "") == "comment"}
    if declared:
        forge.declared_checks = declared
    return forge


def _findings_of(forge: object, pr: str, name: str) -> tuple[str, str]:
    """`(the findings, "")` of a declared check, or `("", why there are none)`.

    A forge that cannot read them answers `""` with no cause (Azure DevOps, the local forge), and
    the decision stays an ask. A forge READ THAT FAILS is not "no findings": it is said as what
    it is, so the card names the cause."""
    reader = FORGE.ask(forge, "check_findings_why")
    if not callable(reader):
        return "", ""
    try:
        text, why = reader(pr=pr, name=name)
    except Exception as exc:  # any failed read is the same answer: no findings
        log.warning("could not read the findings of '%s' on %s (%s)", name, pr, str(exc)[:160])
        return "", f"the forge could not be read for its findings ({str(exc)[:120]})"
    text = kept_review(str(text or ""), limit=MOST_FINDINGS_CHARS, pr=pr)
    if not text.strip():
        return "", str(why or "")
    return f"{FINDINGS_HEADING} '{name}':\n\n{text}", ""


def _from_the_aggregate(forge: object, pr: str) -> list[Check]:
    """A row that only answers the old aggregate, read for what it can honestly say.

    Its `pr_ci_status` is its own statement about what blocks the merge, so that is kept; WHAT the
    red check is about it cannot say, so the kind is `unknown` and the table decides on the log.
    Its per-check rows, when it has them, only lend the failing names to the sentence."""
    verdict = str(forge.pr_ci_status(pr=pr) or "")
    bucket = {"success": PASS, "failure": FAIL, "pending": PENDING}.get(verdict)
    if verdict == NOTHING_RAN:
        return []
    if verdict == ADVISORY:
        # Checks ran and none of them gates the merge — which ones, this row cannot say.
        return [Check(name="the forge's checks", bucket=PASS, state=verdict, blocking=False)]
    if bucket is None:
        # A word outside the port's four (an add-on answering "unknown") is a gate that could not
        # be read — pending, which waits, and never green.
        return [Check(name="the forge's checks", bucket=PENDING, state=verdict)]
    if bucket == FAIL:
        try:
            rows = [c for c in map(from_row, forge.pr_checks(pr=pr) or []) if c is not None]
        except Exception as exc:  # noqa: BLE001 — the names are a courtesy; the verdict stands
            log.info("could not read the failing checks' names for %s (%s)", pr, str(exc)[:120])
            rows = []
        red = list(dict.fromkeys(c.name for c in rows if c.failing))
        if red:
            return [Check(name=name, bucket=FAIL, state=verdict) for name in red]
    return [Check(name="the forge's required checks", bucket=bucket, state=verdict)]


def advisory_note(checks: list[Check] | list[str]) -> str:
    """What the card says about checks that failed and cannot stop the merge — "" for none. A name
    alone is a check of a decision recorded before `CiDecision.advisory_said`.

    SAID, because a red chip nobody explains reads as a gate the factory is about to act on or
    has missed; and NEVER ACTED ON, which the sentence says too."""
    if not checks:
        return ""
    return (f"{_how([c if isinstance(c, Check) else Check(name=c) for c in checks])} and cannot "
            f"stop this merge — advisory, so nothing is repaired for "
            f"{'it' if len(checks) == 1 else 'them'}")


def nothing_ran_note(quiet: timedelta, bound: timedelta) -> str:
    """What the card says while no check has reported on the pull request (`none`).

    Inside `bound` it is waited on, because a pull request a second old has had no time to be
    looked at. Past it, the sentence is the fact a person merging needs: nothing on the forge has
    verified this change."""
    if quiet < bound:
        return "no check has reported on this pull request yet"
    seconds = int(bound.total_seconds())
    span = f"{seconds // 60} minutes" if seconds >= 60 else f"{seconds} seconds"
    return (f"no check has run on this pull request in {span} — nothing on the forge has "
            f"verified it, so the factory will not merge it on its own")


def as_rows(checks: list[Check]) -> list[dict]:
    """The checks as the panel's rows: what `pr_checks` always answered, plus what each one is.
    The log is left out — it is a repair's input, and the panel draws chips."""
    return [{"name": c.name, "bucket": c.bucket, "state": c.state, "blocking": c.blocking,
             "advisory": c.advisory, "kind": c.kind, "url": c.url, "remedy": c.remedy,
             "reason": c.reason, "no_reason": c.no_reason, "never_started": c.never_started}
            for c in checks]
