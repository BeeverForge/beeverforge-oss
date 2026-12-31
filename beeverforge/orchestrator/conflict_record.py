"""What each conflict with the base became (#1303): the files, whose change it met, the steps that
were tried, the one that ended it, the gates, the cost and the time.

A CONFLICT THE FACTORY SETTLES LEAVES NOBODY A QUESTION, so without this nobody would know how often
it happens or what it costs. The record is opened where the merge step meets the conflict, closed
when that step is over, whatever way out it took, said in the card's journal, and travels on the
result (`RunResult.conflicts`). The worker writes it to the metrics store
(`observability/job_record.record_conflicts`), where the project's panel counts it.
"""

from __future__ import annotations

import functools
import logging
import time
from typing import TYPE_CHECKING

from beeverforge.contracts import ConflictRecord, JobState

if TYPE_CHECKING:
    from beeverforge.contracts import RunResult
    from beeverforge.orchestrator.machine import JobRunner

log = logging.getLogger(__name__)

#: How the job ends when a person merged or closed its pull request while the step was at work.
THE_PULL_REQUEST_IS_OVER = (JobState.MERGED, JobState.DONE, JobState.SKIPPED)


def opened(job: JobRunner, kind: str, files: list[str] | None = None) -> ConflictRecord:
    """A record of this conflict, kept on the job from here on."""
    met = ConflictRecord(kind=kind, files=list(files or []))
    vars(job).setdefault("_conflicts", []).append(met)
    return met


def closes(onto_the_base):
    """`JobRunner._onto_the_current_base`, with the records it opened closed by what it answered:
    None is the branch on the latest base, green and read; anything else is the way it stopped."""
    @functools.wraps(onto_the_base)
    def kept(job: JobRunner, ticket, *args, **kwargs):
        before = len(vars(job).setdefault("_conflicts", []))
        began, spent = time.monotonic(), job._reported_cost()
        held, raised = None, False
        try:
            held = onto_the_base(job, ticket, *args, **kwargs)
        except BaseException:
            raised = True
            raise
        finally:
            for met in job._conflicts[before:]:
                met.ended = "failed" if raised else _ended(met, held)
                met.seconds = round(time.monotonic() - began, 1)
                cost = job._reported_cost()
                met.cost_usd = None if cost is None else round(cost - (spent or 0.0), 4)
                job._emit(ticket, "note", _in_words(met), conflict=met.model_dump())
        return held
    return kept


def _ended(met: ConflictRecord, held: RunResult | None) -> str:
    if held is None:
        return met.steps[-1] if met.steps else "merge"
    if held.state == JobState.PAUSED:
        return "stopped"
    if held.state in THE_PULL_REQUEST_IS_OVER:
        return "over"
    return "again" if held.starts_over else "person"


def _in_words(met: ConflictRecord) -> str:
    """The record as one line of the card's journal."""
    what = ("a conflict with the base" + (f" in {', '.join(met.files)}" if met.files else "")
            if met.kind == "conflict" else "gates that failed on the new base")
    tried = ", then ".join(met.steps) or "nothing"
    return (f"{what}: tried {tried}; gates {met.gates}; ended by {met.ended}"
            + (f"; ${met.cost_usd:.2f}" if met.cost_usd is not None else "")
            + f"; {met.seconds:.0f} s")
