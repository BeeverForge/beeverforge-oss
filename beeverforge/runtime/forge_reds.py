"""A forge build that went red after the box's gates were green — counted, with what it means.

THE NUMBER THAT SAYS WHETHER THE BOX RUNS WHAT THE FORGE RUNS. A pull request is opened on green
gates, so every red of its required build is a check the box did not make, made otherwise, or made
of something that moved. Each is said in the log by name (`BEEVERFORGE_FORGE_RED`), with the step
that failed and how the box stands to it (`onboarding/forge_steps.py`), and kept once per card,
pull request and attempt, beside the start check's escapes (`runtime/escapes.py`):

    undeclared   only the forge runs it, and nobody had said so: the one to drive to zero
    declared     only the forge runs it, and the project says why
    covered      the box ran the same check and it passed there: other versions, or chance
    maybe        a gate of the box may run it, and could not be read through
    unread       a task or a template no reader here can open
    unknown      the forge did not name the step, or the pipelines could not be read

`passed_again` IS READ, NOT WRITTEN: a red whose jobs were run again and that no later attempt of
the same pull request met was red by chance.

NEVER RAISES, and never decides: the repair goes on as it would have.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger("beeverforge.runtime.forge_reds")

RED = "BEEVERFORGE_FORGE_RED"
KIND = "forge_red"
_PREFIX = "forge-red#"
#: The most rows the floor shows; the counts are whole.
ROWS_SHOWN = 20
UNKNOWN = "unknown"


def classes_of(steps: list[str] | None, reading) -> list[dict[str, str]]:
    """Each failed step with how the box stands to it, and whether it is an audit or a secret scan.
    PURE. A step GitHub was given no name for is shown as `Run <command>`."""
    if not steps:
        return [{"step": "", "class": UNKNOWN, "kind": ""}]
    known = {" ".join(s.name.split()).lower(): s for s in getattr(reading, "steps", None) or ()}
    out = []
    for step in steps:
        words = " ".join(step.split()).lower()
        found = known.get(words) or known.get(words.removeprefix("run "))
        out.append({"step": step[:200], "class": found.state if found else UNKNOWN,
                    "kind": found.kind if found else ""})
    return out


def count(project: str, card: str, *, pr_url: str, attempt: int, steps: list[str] | None, reading,
          reran: bool) -> bool:
    """Say one red build and keep it, once per (card, pull request, attempt). True when it was kept
    now."""
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.runtime.escapes import _now, _sink

    try:
        found = classes_of(steps, reading)
        log.warning("%s %s %s attempt=%s%s — %s", RED, project, card, attempt,
                    " run again" if reran else "",
                    "; ".join(f"{f['step'] or 'a step nobody named'}: {f['class']}"
                              + (f" ({f['kind']})" if f["kind"] else "") for f in found))
        sink = _sink()
        if sink is None:
            return False
        number = re.sub(r"\D+", "", pr_url.rstrip("/").rpartition("/")[2]) or "0"
        at = _now()
        return bool(sink.record_if_absent(MetricRecord(
            project=project, ticket=str(card), ts=at, kind=KIND,
            extra={"card": str(card), "pr": number, "attempt": attempt, "steps": found,
                   "reran": reran, "at": at}), key=f"{_PREFIX}{card}#{number}#{attempt}"))
    except Exception as exc:  # a count is never the repair's price, and the log line stands
        log.warning("%s_UNRECORDED %s %s (%s)", RED, project, card, str(exc)[:160])
        return False


def counters_of(rows) -> dict:
    """How many builds were red, by the class of the steps that failed, and how many of them were
    run again and not met red since."""
    reds = [dict(r.get("extra") or {}) for r in rows or [] if isinstance(r, dict)
            and (r.get("kind") or KIND) == KIND]
    last: dict[tuple, int] = {}
    for red in reds:
        key = (red.get("card"), red.get("pr"))
        last[key] = max(last.get(key, 0), int(red.get("attempt") or 0))
    classes: dict[str, int] = {}
    for red in reds:
        for name in {str(s.get("class") or UNKNOWN) for s in red.get("steps") or [{}]}:
            classes[name] = classes.get(name, 0) + 1
    again = sum(bool(r.get("reran")) and int(r.get("attempt") or 0) == last[
        (r.get("card"), r.get("pr"))] for r in reds)
    reds.sort(key=lambda r: str(r.get("at") or ""), reverse=True)
    return {"red": len(reds), "classes": classes, "passed_again": again, "rows": reds[:ROWS_SHOWN]}


def counters(project) -> dict | None:
    """`project`'s red forge builds read from its store — None when they could not be read, which
    every reader says as unknown, never as zero."""
    from beeverforge.runtime.escapes import _sink

    name = str(getattr(project, "name", project) or "")
    sink = _sink()
    if sink is None:
        return None
    try:
        return counters_of(sink.records_under(name, _PREFIX))
    except Exception as exc:  # said as unknown by the reader
        log.warning("%s_UNREAD the red forge builds of %s could not be read (%s)", RED, name,
                    str(exc)[:160])
        return None
