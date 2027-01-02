"""When the prompt cache stops serving what it used to: after an update, and on a day.

A cache is lost by one byte. A date in the instructions, a list in another order, or a new version
of a harness makes the provider read a whole prompt again, every check still passes, and the first
sign is a bill. The cost read has the share the cache served (`api/metrics_view.py`); this compares
it with the same project's own past.

ONLY RUNS THE CACHE COULD HAVE SERVED are compared (`could_be_served`). A cached prompt lives an
hour at most, so a conversation nobody wrote in all morning is read whole again with nothing broken,
and a quiet day would look like a fault.
"""

from __future__ import annotations

import logging
import os
from collections import defaultdict
from datetime import UTC, datetime
from statistics import median
from typing import NamedTuple

log = logging.getLogger("beeverforge.cache_share")

#: How many points of share (0 to 1) the cache must serve less for it to be said; 0 says nothing.
ENV_DROP = "BEEVERFORGE_CACHE_SHARE_DROP"
DEFAULT_DROP = 0.15
#: The fewest runs on each side, and in a day, that are compared. Fewer say nothing.
ENOUGH = 10
#: How many runs of a role, back from the update, say what its share was: enough for versions that
#: follow each other within a day, and recent enough to be of the prompts the update found.
BEFORE = 50
#: How many runs and ended jobs of a project are read for the doctor's line. Past them the update is
#: old and nothing is said, so they are far more than a deployment makes between two updates.
RUNS_READ, JOBS_READ = 20_000, 5_000
#: How long the provider keeps a cached prompt at most.
LIFETIME_S = 3600.0


class Fall(NamedTuple):
    """One role whose share fell with an update: what it was, what it is, over how many runs."""

    role: str
    was: float
    now: float
    runs_before: int
    runs_now: int


def drop() -> float:
    raw = (os.environ.get(ENV_DROP) or "").strip()
    if not raw:
        return DEFAULT_DROP
    try:
        value = float(raw)
    except ValueError:
        value = -1.0
    if not 0 <= value < 1:
        log.warning("%s=%r is not a number from 0 to under 1 — %s is used", ENV_DROP, raw[:40],
                    DEFAULT_DROP)
        return DEFAULT_DROP
    return value


def _when(row: dict) -> datetime | None:
    try:
        said = datetime.fromisoformat(str(row.get("ts") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return said if said.tzinfo else said.replace(tzinfo=UTC)


def _counts(run: dict) -> tuple[float, float] | None:
    """(what the cache served, the whole input) of a run, or None where its harness did not say."""
    said = [run.get(k) for k in ("input_tokens", "cache_read_tokens", "cache_creation_tokens")]
    if None in said:
        return None
    whole = sum(float(n) for n in said)
    return (float(said[1]), whole) if whole else None


def _share(runs: list[dict]) -> float:
    counted = [_counts(run) for run in runs]
    return sum(read for read, _ in counted) / sum(whole for _, whole in counted)


def could_be_served(runs: list[dict]) -> list[dict]:
    """The measured runs that began within a cache's life of another run of the same card of the
    same project, oldest first. A run of the product role has no card on its row: it is held to the
    last run of the same kind (`role.meter`), whoever it spoke with. A row is written when its run
    ends (`ts`), so it began `wall_s` before.

    A PASS OF A JOB SAYS NO DURATION, and every pass of a job has the job's one time, so when it
    began is not known. It is taken when it made more than one call: those follow each other, and
    they are most of what it sent, whatever it found in the cache when it began."""
    ended: dict[tuple[str, str], datetime] = {}
    out = []
    timed = [(at, run) for run in runs if (at := _when(run)) is not None]
    for at, run in sorted(timed, key=lambda one: one[0]):
        card = str(run.get("project") or ""), str(run.get("ticket") or "")
        before, ended[card] = ended.get(card), at
        if _counts(run) is None:
            continue
        if run.get("wall_s") is None:
            served = (run.get("num_turns") or 0) > 1
        else:
            served = (before is not None
                      and (at - before).total_seconds() - float(run["wall_s"]) < LIFETIME_S)
        if served:
            out.append(run)
    return out


def _last_update(jobs: list[dict], running: str) -> tuple[datetime, datetime] | None:
    """(when the last job of the version before `running` ended, when the first of `running` did),
    from the version every ended job is stamped with. None when only one ever ran, and until a job
    has ended under `running`: what was said since would be put down to the version before it."""
    stamped = sorted(
        (at, version) for job in jobs if (at := _when(job)) is not None
        and (version := str(((job.get("extra") or {}).get("platform") or {}).get("version") or "")))
    if not stamped or stamped[-1][1] != running:
        return None
    first = stamped[-1][0]
    for at, ran in reversed(stamped):
        if ran != running:
            return at, first
        first = at
    return None


def falls_after_an_update(runs: list[dict], jobs: list[dict], running: str) -> list[Fall]:
    """The roles of one project the cache serves less of since the version `running` came: by
    `drop()` points or more, over `ENOUGH` runs on each side. [] when nothing can be said.

    EACH ROLE IS HELD TO ITS OWN PAST: a project that had more of one role and less of another
    would otherwise fall with no role having changed. The runs between the two versions' jobs are
    on neither side, for nothing says which of them wrote those."""
    threshold, update = drop(), _last_update(jobs, running)
    if not threshold or update is None:
        return []
    old_until, new_since = update
    by_role: dict[str, tuple[list[dict], list[dict]]] = defaultdict(lambda: ([], []))
    for run in could_be_served(runs):
        at = _when(run)
        if at <= old_until:
            by_role[str(run.get("role") or "unknown")][0].append(run)
        elif at >= new_since:
            by_role[str(run.get("role") or "unknown")][1].append(run)
    falls = []
    for role, (before, after) in sorted(by_role.items()):
        before = before[-BEFORE:]
        if min(len(before), len(after)) < ENOUGH:
            continue
        was, now = _share(before), _share(after)
        if was - now >= threshold:
            falls.append(Fall(role, was, now, len(before), len(after)))
    return falls


def low_days(runs: list[dict]) -> tuple[float | None, set[str]]:
    """(the project's usual share, the days far below it): the median of the days with `ENOUGH`
    runs, and the days among them that are `drop()` points or more under it. (None, set()) with
    fewer than three such days, where no day is usual."""
    days: dict[str, list[dict]] = defaultdict(list)
    for run in could_be_served(runs):
        days[str(run.get("ts") or "")[:10]].append(run)
    shares = {day: _share(of) for day, of in days.items() if len(of) >= ENOUGH}
    if len(shares) < 3:
        return None, set()
    usual, threshold = median(shares.values()), drop()
    return round(usual, 4), {day for day, share in shares.items()
                             if threshold and usual - share >= threshold}


def doctor_line(project: str) -> tuple[str, str]:
    """(what the doctor says, what to do): both "" when no role's share fell, when there are too
    few runs to say, and when the store does not answer, which other lines say."""
    from beeverforge.observability.job_record import platform_stamp
    from beeverforge.observability.query import StoreUnreadable, records_of_kind

    running = platform_stamp()["version"]
    try:
        falls = falls_after_an_update(
            records_of_kind(project, "agent_run", limit=RUNS_READ),
            records_of_kind(project, "job", limit=JOBS_READ), running)
    except StoreUnreadable as exc:
        log.info("the share of %s the cache serves was not read (%s)", project, str(exc)[:160])
        return "", ""
    if not falls:
        return "", ""
    said = "; ".join(f"{f.role} {f.was:.0%} → {f.now:.0%} ({f.runs_before} and {f.runs_now} runs)"
                     for f in falls)
    return (f"since {running} the prompt cache serves less of what is sent: {said}",
            "what is sent first changes from one run to the next, or the harness that came with "
            "the update sends it differently, so it is paid for again each time: compare the two "
            "versions' release notes, and see `cache_by_role` in the cost read "
            f"({ENV_DROP} sets how far it must fall to be said)")
