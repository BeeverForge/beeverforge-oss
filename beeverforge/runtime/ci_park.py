"""What a card parked on a failing pipeline says about it (#1022).

THE CASE SEEN (a card, 2026-12-06). The merge watch read its checks typed — a name, a link and the
failure log each — repaired twice, and parked the card with `CI still failing after 2 repair
attempt(s) — needs a human` and nothing else. The evidence it had in hand was dropped at the one
line that wrote the note, so a person (and the Tech Lead) had to go and find which check, which
step and which lines said why.

THE NOTE'S FIRST LINE IS THE OLD SENTENCE, UNCHANGED: the classifier, the board's summary line and
several tests key on it. What follows it is one block per failing check — its name (the stage the
forge reports it under), the step that failed, where to read it, and a few lines of the log — and a
count of the checks left out. Bounded, because the note is a card comment, a banner and a channel
message, and none of them is a log viewer.

PURE: the same decision always gives the same note, which is what a workflow needs of anything it
puts in a result.
"""

from __future__ import annotations

import re

from beeverforge.adapters.forge.base import ERROR_TOKEN, error_anchored_excerpt
from beeverforge.contracts.checks import FINDINGS_HEADING, CiDecision, carries_findings
from beeverforge.util.cut import at_a_word, line_of

#: How many failing checks the note shows whole; the rest are counted.
MOST_CHECKS = 3
#: How many lines of one check's log the note shows when the log has no error line: its last ones.
EXCERPT_LINES = 4
#: AND WHEN IT HAS ERROR LINES: how many of them, each with the line before it (`failure_evidence`).
ERROR_LINES = 12
#: What the log is cut to before the lines are chosen (the helper's own budget).
_LOG_CHARS = 6000
#: HOW MANY OF A REVIEW'S FIRST LINES the note shows for a check whose findings the project declared
#: (#1206), each cut: the review is read from its top, where its findings are numbered.
FINDINGS_LINES = 6
_FINDINGS_LINE_CHARS = 200
#: The label that opens a check's block, which `short` and the screen find it by.
LABEL = "Failing check:"


def first_line(attempts: int) -> str:
    return f"CI still failing after {attempts} repair attempt(s) — needs a human"


def failing_step(log: str) -> str:
    """The step the log's first error is in: gh's own step column, or Azure's `### <step>` heading
    above it. "" when the log names none — the note then says only what it knows."""
    lines = log.split("\n")
    at = next((i for i, line in enumerate(lines) if ERROR_TOKEN in line), None)
    if at is None:
        return ""
    parts = lines[at].split("\t")
    if len(parts) >= 3 and parts[1].strip():
        return parts[1].strip()
    for line in reversed(lines[:at]):
        if line.startswith("### "):
            return line[4:].strip()
    return ""


def excerpt(log: str) -> list[str]:
    """The lines of the log that say why (`failure_evidence.telling_lines`): its error lines, up to
    `ERROR_LINES` of them with the line before each, and the log's last `EXCERPT_LINES` lines when
    it has none. A pipeline's own `##[error]` lines come first of all: the heading lines Azure
    writes (`### <step>`) are not part of it. NOT SCRUBBED HERE — this runs in the workflow, which
    must replay the same; the log was scrubbed where it was read (`read_ci_checks`)."""
    from beeverforge.runtime import failure_evidence as ev

    lines = [line for line in error_anchored_excerpt(log, _LOG_CHARS).split("\n")
             if line.strip() and not line.startswith("### ")]
    told = ev.telling_lines("\n".join(lines), most_lines=ERROR_LINES, most_chars=1800,
                          scrub=False)
    has_errors = ev.has_error_line("\n".join(lines))
    return told if has_errors else told[-EXCERPT_LINES:]


SAME_LOG = "  same log as above"


def _block(check, *, shared: bool = False) -> list[str]:
    """One failing check's block. `shared`: its log is the one an earlier block already shows —
    `checks.read` attaches the one failed-run log to every check it cannot read apart — so the
    step and the lines are not said again under a name the log does not place them in."""
    review = carries_findings(check.evidence)
    step = "" if shared or review else failing_step(check.evidence)
    head = f"{LABEL} '{check.name}'" + (f" — step '{step}'" if step else "")
    head += f" — {check.url}" if check.url else ""
    if shared:
        return [head, SAME_LOG]
    if review:
        # A REVIEW'S FINDINGS, FROM THEIR FIRST LINE: a log's excerpt keeps the lines around its
        # errors or its last ones, which for a review is the part a person needs least
        said = [line_of(line.strip(), _FINDINGS_LINE_CHARS, "this line")
                for line in check.evidence.split("\n")
                if line.strip() and not line.startswith(FINDINGS_HEADING)]
        more = len(said) - FINDINGS_LINES
        return ([head] + [f"  {line}" for line in said[:FINDINGS_LINES]]
                + ([f"  … {more} more line(s) of its findings: the first {FINDINGS_LINES} are "
                    f"shown here"] if more > 0 else []))
    return [head] + [f"  {line}" for line in excerpt(check.evidence)]


#: What differs between two runs of one check on one commit: ids, commits, clocks, durations.
_VARIES = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|\b[0-9a-f]{7,40}\b|\d+", re.I)


def same_failure(then: CiDecision | None, now: CiDecision | None) -> bool:
    """Whether the checks are red NOW for what they were red for THEN: the same checks, and the same
    lines in their failing logs whatever their order, the numbers and ids of a run aside.

    A FAILURE WITH NO LOG IS THE SAME AS NOTHING, and so is a decision from before they were typed:
    "could not compare" never takes a repair away."""
    def told(decision: CiDecision | None) -> tuple[set[str], set[str]]:
        lines = decision.evidence.split("\n") if decision is not None else []
        return (set(decision.checks) if decision is not None else set(),
                {_VARIES.sub("0", line).strip() for line in lines if line.strip()})

    (names, lines), again = told(then), told(now)
    return bool(names and lines) and (names, lines) == again


def note(attempts: int, decision: CiDecision | None, *, answer: str = "") -> str:
    """The park's note: the old first line, then what failed and where to read it, then what the
    last repair pass said when it changed nothing (`answer`): the reason a person now decides.

    EACH FAILING CHECK: the ones the repair was about first, with their step and lines, then the
    blocking ones beside them that no repair could act on (`CiDecision.unrepaired`), named with
    their link and given no line — and every one left out is counted, whichever kind it is."""
    out = [first_line(attempts)]
    failing = list(decision.failing) if decision is not None else []
    unrepaired = list(decision.unrepaired) if decision is not None else []
    typed = failing + unrepaired
    seen: set[str] = set()
    for check in typed[:MOST_CHECKS]:
        evidence = check.evidence or ""
        out += _block(check, shared=bool(evidence) and evidence in seen)
        seen.add(evidence)
    # `checks` names every repaired check, `failing` only the first `MOST_KEPT` of them
    names = (list(decision.checks) if decision is not None else []) or [c.name for c in failing]
    names += [c.name for c in unrepaired]
    shown = min(MOST_CHECKS, len(typed))
    left = names[shown:]
    if left and shown:
        said = ", ".join(f"'{n}'" for n in left[:MOST_CHECKS])
        out.append(f"and {len(left)} more failing check(s): {said} — read them on the forge")
    if answer:
        out.append(f"The last repair pass changed nothing, and said: {answer}")
    return "\n".join(out)


def short(text: str) -> str:
    """The note as a channel message carries it: its first line and the first failing check's
    line (name, step, link), where a plain cut at 200 characters kept neither."""
    lines = (text or "").split("\n")
    head = [lines[0]] if lines else []
    found = next((line for line in lines[1:] if line.startswith(LABEL)), "")
    if not found:
        return at_a_word(text or "", 200)
    return at_a_word("\n".join(head + [found]), 400)
