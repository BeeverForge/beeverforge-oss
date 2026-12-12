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
from beeverforge.contracts.checks import CiDecision

#: How many failing checks the note shows whole; the rest are counted.
MOST_CHECKS = 3
#: How many lines of one check's log the note shows.
EXCERPT_LINES = 4
#: The most a shown line keeps — a minified bundle's one line is not an excerpt.
LINE_CHARS = 200
#: What the log is cut to before the lines are chosen (the helper's own budget).
_LOG_CHARS = 6000
#: The label that opens a check's block, which `short` and the screen find it by.
LABEL = "Failing check:"

_STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z\s*")


def first_line(attempts: int) -> str:
    return f"CI still failing after {attempts} repair attempt(s) — needs a human"


def _text(line: str) -> str:
    """One log line without the `<job>\\t<step>\\t<timestamp>` gh puts before it."""
    parts = line.split("\t")
    if len(parts) >= 3:
        line = "\t".join(parts[2:])
    return _STAMP.sub("", line).strip()[:LINE_CHARS]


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
    """At most `EXCERPT_LINES` lines of the log that say why: its error lines, with the lines
    before the first one when there are few, or the log's last lines when it has no error line."""
    lines = [line for line in error_anchored_excerpt(log, _LOG_CHARS).split("\n") if line.strip()]
    lines = [line for line in lines if not line.startswith("### ")]
    errors = [i for i, line in enumerate(lines) if ERROR_TOKEN in line]
    if not errors:
        return [_text(line) for line in lines[-EXCERPT_LINES:]]
    shown = errors[:EXCERPT_LINES]
    before = max(0, EXCERPT_LINES - len(shown))
    start = max(0, shown[0] - before)
    keep = list(range(start, shown[0])) + shown
    return [_text(lines[i]) for i in keep]


SAME_LOG = "  same log as above"


def _block(check, *, shared: bool = False) -> list[str]:
    """One failing check's block. `shared`: its log is the one an earlier block already shows —
    `checks.read` attaches the one failed-run log to every check it cannot read apart — so the
    step and the lines are not said again under a name the log does not place them in."""
    step = "" if shared else failing_step(check.evidence)
    head = f"{LABEL} '{check.name}'" + (f" — step '{step}'" if step else "")
    head += f" — {check.url}" if check.url else ""
    if shared:
        return [head, SAME_LOG]
    return [head] + [f"  {line}" for line in excerpt(check.evidence)]


def note(attempts: int, decision: CiDecision | None) -> str:
    """The park's note: the old first line, then what failed and where to read it.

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
    return "\n".join(out)


def short(text: str) -> str:
    """The note as a channel message carries it: its first line and the first failing check's
    line (name, step, link), where a plain cut at 200 characters kept neither."""
    lines = (text or "").split("\n")
    head = [lines[0]] if lines else []
    found = next((line for line in lines[1:] if line.startswith(LABEL)), "")
    if not found:
        return (text or "")[:200]
    return "\n".join(head + [found])[:400]
