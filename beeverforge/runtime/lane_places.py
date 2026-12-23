"""Which running jobs hold a place, and who takes the next one (ADR-0065).

A PLACE IS HELD BY A JOB THAT WORKS. A job that waits for a person gives its place up
(`JobWorkflow.place`), so the next card starts; when the person answers, the job asks for a place
again and takes the next one free, before any new card. Every door that starts a card and every
waiting job that goes back to work asks here, so a lane and the floor are never run over.

THE JOB ITSELF SAYS WHETHER IT HOLDS ONE, by a query. Nothing is written in its history for it, so a
job that was already waiting when this was installed is counted the same way. A job that does not
answer is counted as holding its place: a lane run over is worse than a lane left empty.

TWO DOORS AT ONCE. A place just given is not yet what the engine answers (a job that began a moment
ago is not on its list, a job told to go on has not heard), so a place is written down as it is
given, in one small file of the deployment's state directory, under a lock both of its halves see.
It stands until the job itself answers that it holds the place, and for `GIVEN_FOR` at the most.

Pure but for `floor`, which asks the engine, and for the file.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from beeverforge.runtime.temporal.vocabulary import ASKED, HELD, WAITING

log = logging.getLogger("beeverforge.lane_places")

#: How long a place just given is counted on this file's word: longer than one count takes and
#: than the engine's list lags a job that began.
GIVEN_FOR = 180.0
#: How long one job is waited for before it is counted as holding its place, and how many are
#: asked together.
_ANSWERS_WITHIN = 10.0
_ASKED_TOGETHER = 8
_LOCK_WAIT = 20.0
#: How old a place just given must be before a count that sees its job at work takes it off the
#: file: a count older than the place may still be under way (each job is waited for up to
#: `_ANSWERS_WITHIN`), and it would give the place again.
_A_COUNT_TAKES = 90.0


@dataclass(frozen=True)
class Job:
    """One running job, as a door counts it: whose card, and where its place stands."""

    id: str
    project: str = ""
    ref: str = ""
    place: str = HELD
    since: str = ""
    #: False when the job did not answer and is counted as holding its place by default
    said: bool = True


@dataclass(frozen=True)
class Floor:
    """What runs on the deployment now: the jobs, and the box proofs, which hold a slot each."""

    jobs: tuple[Job, ...] = ()
    proofs: int = 0

    def of(self, project: str) -> list[Job]:
        return [j for j in self.jobs if j.project == project]


# ── the count ───────────────────────────────────────────────────────────────────────────────────

def _holding(floor: Floor, given: Mapping[str, dict]) -> dict[str, str]:
    """`{job id: project}` of every place taken: the jobs that hold one, and the places given since
    that the engine does not show yet."""
    taken = {j.id: j.project for j in floor.jobs if j.place == HELD}
    for job, said in given.items():
        taken.setdefault(job, str(said.get("project") or ""))
    return taken


def next_turns(floor: Floor, lanes: Mapping[str, int], slots: int,
               given: Mapping[str, dict] | None = None) -> list[Job]:
    """The answered jobs that may go back to work now, the one that has waited longest first, each
    within its project's lane and the deployment's floor. A floor of 0 pauses the pickup of cards,
    not a job a person answered, so it is not read here."""
    taken = _holding(floor, given or {})
    out: list[Job] = []
    for job in sorted((j for j in floor.jobs if j.place == ASKED and j.id not in taken),
                      key=lambda j: (j.since, j.id)):
        mine = sum(1 for p in taken.values() if p == job.project)
        if mine >= lanes.get(job.project, 1):
            continue
        if slots >= 1 and floor.proofs + len(taken) >= slots:
            break
        taken[job.id] = job.project
        out.append(job)
    return out


def used(floor: Floor, lanes: Mapping[str, int], slots: int,
         given: Mapping[str, dict] | None = None) -> int:
    """How many of the deployment's slots a NEW card finds taken: the jobs at work, the proofs, and
    the places the answered jobs take first."""
    return (floor.proofs + len(_holding(floor, given or {}))
            + len(next_turns(floor, lanes, slots, given)))


def ahead(floor: Floor, project: str, given: Mapping[str, dict] | None = None) -> list[str]:
    """The cards of `project` a new card of it waits behind: the ones at work, the ones just
    started, then the answered ones that wait for their turn."""
    given = given or {}
    mine = floor.of(project)
    known = {j.id for j in mine}
    return list(dict.fromkeys(
        [j.ref for j in mine if j.place == HELD or j.id in given]
        + [str(g.get("ref") or "") for job, g in given.items()
           if g.get("project") == project and job not in known]
        + [j.ref for j in sorted(mine, key=lambda j: (j.since, j.id))
           if j.place == ASKED and j.id not in given]))


# ── what the engine answers ─────────────────────────────────────────────────────────────────────

async def floor(client, query: str, *, names: list[str] | None = None) -> Floor:
    """The jobs `query` lists, each asked whether it holds a place. Raises when the list cannot be
    read; a job that does not answer holds its place."""
    from beeverforge.runtime.temporal.view import parse_job_id

    listed, proofs = [], 0
    async for wf in client.list_workflows(query):
        if str(getattr(wf, "workflow_type", "") or "") == "BoxProveWorkflow":
            proofs += 1
        else:
            listed.append(str(wf.id))
    room = asyncio.Semaphore(_ASKED_TOGETHER)

    async def one(wf_id: str) -> Job:
        async with room:
            said = await place_of(client, wf_id)
        project, ref = parse_job_id(wf_id, known_projects=names)
        return Job(id=wf_id, project=project or "", ref=ref or "", place=said[0], since=said[1],
                   said=not isinstance(said, _Unsaid))

    jobs = tuple(await asyncio.gather(*(one(i) for i in listed)))
    # A PLACE GIVEN LONG ENOUGH AGO to a job SEEN at work (it said so itself) is off the file, or a
    # job that gives it up or ends a minute later would be counted for the rest of `GIVEN_FOR`. A
    # younger one stays: a count older than the place may still be under way
    if shown := [j.id for j in jobs if j.place == HELD and j.said]:
        await asyncio.to_thread(give_back, *shown, older_than=_A_COUNT_TAKES)
    return Floor(jobs=jobs, proofs=proofs)


class _Unsaid(tuple):
    """The place of a job that did not say it: counted as held, but never SEEN at work."""


async def place_of(client, wf_id: str, *, run_id: str | None = None) -> tuple[str, str]:
    """`(place, since)` as the job says it. NEVER RAISES: one that does not say holds its place."""
    try:
        said = await asyncio.wait_for(
            client.get_workflow_handle(wf_id, run_id=run_id).query("place"),
            timeout=_ANSWERS_WITHIN)
        place = str((said or {}).get("place") or "")
        if place in (HELD, WAITING, ASKED):
            return place, str(said.get("since") or "")
        why = f"it answered {said!r}"
    except Exception as exc:  # noqa: BLE001 — counted as holding its place, and said
        why = str(exc)[:120] or type(exc).__name__
    log.info("BEEVERFORGE_PLACE_UNREAD %s did not say whether it holds a place (%s): it is "
             "counted as holding one", wf_id, why)
    return _Unsaid((HELD, ""))


# ── the places just given ───────────────────────────────────────────────────────────────────────

def _path() -> Path:
    from beeverforge.namespace import _state_dir

    return _state_dir() / "lane-places.json"


def given(now: float | None = None) -> dict[str, dict]:
    """The places given in the last `GIVEN_FOR` seconds, `{job id: {project, ref, at}}`."""
    now = time.time() if now is None else now
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("BEEVERFORGE_PLACES_UNREAD the places just given could not be read (%s): the "
                    "engine's own list is counted alone", exc)
        return {}
    return {str(job): said for job, said in (data if isinstance(data, dict) else {}).items()
            if isinstance(said, dict) and now - float(said.get("at") or 0) < GIVEN_FOR}


def take(job: str, project: str, ref: str, *, allowed: Callable[[dict[str, dict]], str],
         now: float | None = None) -> str:
    """Give `job` a place when `allowed` says it may, and write it down: "" when it was given, else
    why not. `allowed` is asked under the lock, with the places given by every other door. A job
    that was given one already has it: the same question asked again is the same answer."""
    from beeverforge.util.filelock import Waited, lock_beside, replace_atomically

    now = time.time() if now is None else now
    try:
        with lock_beside(_path()).held(timeout=_LOCK_WAIT):
            held = given(now)
            if job in held:
                return ""
            if why := allowed(held):
                return why
            held[job] = {"project": project, "ref": ref, "at": now}
            replace_atomically(_path(), json.dumps(held))
            return ""
    except Waited:
        return "the places of the lanes are being counted by another door"
    except OSError as exc:
        # A STATE DIRECTORY THAT CANNOT BE WRITTEN is said, and the count decides alone, as before
        log.warning("BEEVERFORGE_PLACES_UNWRITTEN the place given to %s could not be written down "
                    "(%s)", job, exc)
        return allowed({})


def give_back(*jobs: str, older_than: float = 0.0, now: float | None = None) -> None:
    """Take the places of `jobs` off the file: one was given and did not start (`older_than` 0), or
    its job was seen at work (only a place given `older_than` seconds ago goes). The file is read
    again under its lock, and no lock is asked for when it names none of them."""
    from beeverforge.util.filelock import Waited, lock_beside, replace_atomically

    if not set(jobs) & set(given()):
        return
    now = time.time() if now is None else now
    try:
        with lock_beside(_path()).held(timeout=_LOCK_WAIT):
            replace_atomically(_path(), json.dumps(
                {job: said for job, said in given(now).items()
                 if job not in jobs or now - float(said.get("at") or 0) < older_than}))
    except (OSError, Waited) as exc:
        log.warning("BEEVERFORGE_PLACES_UNWRITTEN the place of %s could not be given back (%s): "
                    "it is free in %.0f s", ", ".join(jobs), exc, GIVEN_FOR)


# ── the two questions a door asks ───────────────────────────────────────────────────────────────

def for_a_new_card(floor: Floor, project: str, *, lanes: Mapping[str, int],
                   slots: int) -> Callable[[dict[str, dict]], str]:
    """`allowed` for a card that starts: room in its project's lane and on the floor, after the jobs
    that wait for their turn."""
    def allowed(held: dict[str, dict]) -> str:
        before = ahead(floor, project, held)
        if len(before) >= lanes.get(project, 1):
            return f"{project}'s lane is taken by {_named(before)}"
        if slots >= 1 and used(floor, lanes, slots, held) >= slots:
            return f"all {slots} of the deployment's places are taken"
        return ""
    return allowed


def for_its_turn(floor: Floor, job: str, project: str, *, lanes: Mapping[str, int],
                 slots: int) -> Callable[[dict[str, dict]], str]:
    """`allowed` for a job that was answered: it is its turn."""
    def allowed(held: dict[str, dict]) -> str:
        if any(j.id == job for j in next_turns(floor, lanes, slots, held)):
            return ""
        before = [ref for ref in ahead(floor, project, held)
                  if ref not in {j.ref for j in floor.jobs if j.id == job}]
        return (f"{project}'s lane is taken by {_named(before)}"
                if len(before) >= lanes.get(project, 1) else
                f"all {slots} of the deployment's places are taken")
    return allowed


def _named(refs: list[str]) -> str:
    return ", ".join(r if "#" in r else f"#{r}" for r in refs if r) or "another card"
