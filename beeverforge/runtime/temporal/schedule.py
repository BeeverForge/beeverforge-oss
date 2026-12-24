"""Create/refresh the poller Schedule — the heartbeat of full autonomy (A1).

    python -m beeverforge.runtime.temporal.schedule [--every-minutes 3] [--sandbox fargate]

The same command also creates or refreshes the per-project schedules: for each project whose
rounds are on (`Project.rounds`, whatever its pickup says) the tech-lead watch, the knowledge
refresh and the card-question sweep, and the product sweep for each project with the product
module. The history retention, the previews' reaper, the
retirement of orphaned schedules and of OpenFactory 0.7's are not reconciled by this command; the
worker reconciles them, with everything above, at boot (`ensure_all`).

Idempotent: updates the schedule if it already exists. Overlap policy SKIP — a tick
that fires while the previous one still runs is dropped (the next one catches up),
so a slow scan can never pile up. Pause/resume any time in the Temporal UI.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from temporalio.api.workflowservice.v1 import (
    DescribeNamespaceRequest,
    UpdateNamespaceRequest,
)
from temporalio.client import (
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleIntervalSpec,
    ScheduleOverlapPolicy,
    SchedulePolicy,
    ScheduleSpec,
    ScheduleUpdate,
)

from beeverforge import former_names
from beeverforge.namespace import operator_path
from beeverforge.runtime.temporal import TASK_QUEUE
from beeverforge.runtime.temporal.connection import (
    EngineNotDeclared,
    EngineNotListening,
    connect,
    connect_at_birth,
)
from beeverforge.runtime.temporal.deadlines import read_deadline
from beeverforge.runtime.temporal.io import PollInput
from beeverforge.runtime.temporal.vocabulary import (
    PRODUCT_SCHEDULE_PREFIX,
    WATCH_SCHEDULE_PREFIX,
)

log = logging.getLogger("beeverforge.schedule")

SCHEDULE_ID = "beeverforge-poller"

#: The product role's board sweep. Its own schedule, per project, because its cadence is a
#: judgement about people rather than about throughput: a poll every three minutes keeps the floor
#: busy, while a report every three minutes trains everyone to ignore it.

#: WEEKLY. Every finding this sweep reports is rot — a ticket nobody can finish because nobody wrote
#: what "done" means, a decision nobody made, work that ended and nobody closed. That decays over
#: weeks, not hours, so a daily pass would mostly be the same list again. It reports only what is
#: NEW and summarises the rest as counts, which makes even this cadence quiet most weeks.
PRODUCT_EVERY_HOURS = 24 * 7

#: The tech-lead's rounds. HOURLY, not weekly: a park costs what depends on it
#: every hour it sits — #478 cost eighteen — while a rotting backlog costs over weeks. Two watchers,
#: two cadences, because they watch things that decay at different speeds.
WATCH_EVERY_HOURS = 1

#: The answers to the questions the factory asked on cards (ADR-0048 §6). Hourly like the watch —
#: a person who answered should not wait for the weekly product sweep — and its own schedule
#: because registering an activity is not scheduling it (`ensure_all`'s own lesson).
CARD_QUESTION_SCHEDULE_PREFIX = "beeverforge-card-questions"
CARD_QUESTION_EVERY_HOURS = 1

#: The knowledge bundle, brought current against the base branch. SIX-HOURLY, and the number is
#: chosen by what it costs rather than by how fast a repository moves: a tick over a repository
#: nobody pushed to clones, walks, finds `derived_key` unchanged and publishes NOTHING
#: (`knowledge/bundle.py`), so the cost of being wrong about the cadence is a clone, not a commit.
#: The map only has to be current before the NEXT ticket reads it, and a ticket every six hours is
#: already a busy floor for a single-line deployment.
OKF_SCHEDULE_PREFIX = "beeverforge-okf-refresh"
OKF_EVERY_HOURS = 6


#: The card previews' end (ADR-0050 D5). One deployment-wide schedule, not one per project: the
#: daemon holds every project's previews and one `docker ps` reads them all. TEN MINUTES is how
#: late a preview may outlive its merged pull request — a look before the merge does not need the
#: same second, and a tick is one `docker ps` plus one forge read per live preview.
PREVIEW_REAP_SCHEDULE_ID = "beeverforge-preview-reaper"
PREVIEW_REAP_EVERY_MINUTES = 10

#: The metrics store's expired rows, deleted from the file (#201). One deployment-wide schedule:
#: the store is the deployment's. SIX HOURS is how long a row may outlive its period on disk —
#: the shortest period kept there is a staged suggestion's twelve hours, and every read already
#: hides an expired row, so the purge keeps a promise about the file, not about an answer.
METRICS_PURGE_SCHEDULE_ID = "beeverforge-metrics-purge"
METRICS_PURGE_EVERY_HOURS = 6

#: The product state's daily backup (lot 6): ONE ARCHIVE A DAY of what cannot be rebuilt, into
#: `BEEVERFORGE_BACKUP_DIR`, and no schedule at all while that is unset - a deployment that named no
#: directory has no backup and says so (`ensure_metrics_backup`). A day is the most a conversation
#: written since the last archive can be missing from a restore.
METRICS_BACKUP_SCHEDULE_ID = "beeverforge-metrics-backup"
METRICS_BACKUP_EVERY_HOURS = 24

#: Each project's work-item history (#934), and its merged change requests and releases (#935),
#: published through the sink. One deployment-wide schedule, not one per project, and NOT the
#: poller's: the pickup read stays what it was. FIFTEEN MINUTES is how stale a consumer's chart may
#: be — history and delivery are counted by the day and the week — and each round reads only what
#: the tracker's and the forge's budgets can spare (`publication.pages_allowed`).
WORK_HISTORY_SCHEDULE_ID = "beeverforge-work-history"
WORK_HISTORY_EVERY_MINUTES = 15

#: What people wrote on the cards (`runtime/temporal/card_comments.py`). One deployment-wide
#: schedule, as the history's is, and EVERY MINUTE: a person is waiting for each one. A look costs
#: what was written since the last — one indexed read of the platform's own board, one request of a
#: hosted one — and never the board's size. A comment the platform itself wrote for a person does
#: not wait for the minute (`read_the_comments_now`).
COMMENTS_SCHEDULE_ID = "beeverforge-card-comments"
COMMENTS_EVERY_MINUTES = 1

#: What stopped, told to each project's tech lead where it is a session (`roles/wakes.py`). A
#: schedule of its own and never a step of the poller's round: a board that does not answer would
#: end the round before a card of any project started. THREE MINUTES, the poller's own pace: a stop
#: it is not told of keeps the place of every card behind it. The round holds no limit; each
#: project's look has its own (`techlead_session.LOOK_LIMIT`), and an idle project costs one
#: listing of jobs and one read of the board, no model.
TECH_LEAD_WAKE_SCHEDULE_ID = "beeverforge-techlead-wake"
TECH_LEAD_WAKE_EVERY_MINUTES = 3

#: OPENFACTORY 0.7'S SCHEDULES, RETIRED AT BOOT UNTIL 1.0 (#264). A 0.7 deployment upgraded in
#: place against the same engine still has them, each firing onto 0.7's task queue — which the
#: worker polls until 1.0 (`FORMER_TASK_QUEUE`) — beside the `beeverforge-*` schedules above: every
#: board scanned twice a tick, every sweep and every round reported twice, two reapers. The names
#: are 0.7's own, read at its tag v0.7.0: the poller and the reaper by their exact ids, the four
#: per-project schedules as `<prefix>-<project>`. 0.7 had no metrics purge. Nothing else is
#: considered (`retire_former_schedules`). Removed in 1.0.
FORMER_SCHEDULE_IDS = ("openfactory-poller", "openfactory-preview-reaper")
FORMER_SCHEDULE_PREFIXES = ("openfactory-product-sweep", "openfactory-techlead-watch",
                            "openfactory-card-questions", "openfactory-okf-refresh")


def _schedule(every_minutes: int, sandbox: str | None) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "PollWorkflow",
            # None → PollInput's own default_factory reads BEEVERFORGE_SANDBOX, so a
            # deployment configures its box in ONE place instead of here as well.
            PollInput(**({"sandbox": sandbox} if sandbox else {})),
            id="beeverforge-poll",
            task_queue=TASK_QUEUE,
            # A poll is a quick board scan (seconds). Cap the whole run below the tick
            # interval so a poll that HANGS (or repeatedly fails its workflow task —
            # e.g. an unregistered type after a bad deploy) times out and lets the next
            # tick run fresh, instead of a stuck run blocking every future poll under the
            # SKIP overlap policy. (engineering.md #8 — bound every wait.)
            execution_timeout=timedelta(minutes=2),
        ),
        spec=ScheduleSpec(
            intervals=[ScheduleIntervalSpec(every=timedelta(minutes=every_minutes))]
        ),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def ensure_poller(*, every_minutes: int = 3, sandbox: str | None = None) -> str:
    """The poller schedule, CREATED IF MISSING and otherwise left exactly as it is.

    Deliberately not create-or-update like the other two. The poller's interval is a live
    operational dial somebody may have turned in the Temporal UI during an incident, and a worker
    boot silently resetting it to the source default is how a deploy undoes a decision nobody
    remembers making. A fresh deployment still self-provisions; a running one is not touched."""
    client = await connect()
    try:
        await client.create_schedule(SCHEDULE_ID, _schedule(every_minutes, sandbox))
        return f"created {SCHEDULE_ID}"
    except ScheduleAlreadyRunningError:
        return f"kept {SCHEDULE_ID}"


#: WHEN THE SWITCH WAS MOVED, WRITTEN WHERE THE SWITCH IS. The engine keeps a schedule's `paused`
#: and its note, and no time for either: `info.last_updated_at` is not moved by a pause (seen on a
#: deployment: None on a schedule paused for minutes, so a monitor could never tell a two-minute
#: pause from a two-day one). The note is the one thing the pause and the resume write in the
#: same call that moves the switch, so the time goes at its end, in a form a person reads on the
#: engine's own screen too, and `read_note` takes it off again for every reader here. A switch
#: moved anywhere else carries no stamp: nobody recorded when, and a reader is told so (`None`),
#: never a guess.
_SINCE = re.compile(r"\s*\[since (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)\]\s*$")


def stamped(note: str, at: datetime) -> str:
    """`note` with the moment the switch was moved at its end (`_SINCE`). A stamp the words already
    end with is replaced: a note read back and handed in again says one time, the new one."""
    words = read_note(note)[0]
    stamp = f"[since {at.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}]"
    return f"{words} {stamp}" if words else stamp


def read_note(note: object) -> tuple[str, datetime | None]:
    """`(the words, when the switch was moved)` of a schedule's note: the words without the stamp
    `stamped` wrote, and the stamp's time — None for a note that carries none."""
    text = str(note or "")
    found = _SINCE.search(text)
    if not found:
        return text, None
    try:
        at = datetime.strptime(found.group(1), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return text, None       # shaped like a stamp and no date: a person's words, left whole
    return text[:found.start()], at


async def hold_poller(*, on: bool, note: str) -> dict:
    """Pause or resume the poller, and say what the state WAS.

    THE LEVER EXISTED AND NOTHING COULD PULL IT. `floor/ladder.py` has reported `poller_paused`
    since it was written, with the remedy *"there is no button for this yet — resume the schedule
    on the engine"* — a state the product can see, name and explain, reachable only by somebody
    with the engine's credentials and the Temporal UI open. `view.intake` even reads the note back.

    IT IS THE ONLY REAL HOLD. `view.intake` says so in as many words: *"pausing this schedule is
    the ONLY real way to hold the queue (emptying TO-DO does not, because auto-split refills
    it)"*. Per-project `enabled: false` is a different lever with a different blast radius and no
    memory — turning six projects off and back on restores what an operator remembers, not what
    was running.

    THE NOTE IS NOT DECORATION. Temporal carries it on the live schedule and `intake` reads it, so
    it is the only record of WHY the queue is held; the ladder prints it beside the paused state.
    An unexplained pause is indistinguishable from an outage to the next person who looks.

    AND IT SAYS SINCE WHEN (`stamped`): the engine records no time for a pause or a resume, so
    the one this call makes is written at the end of the note it leaves. The health answer judges
    a pause by its age from it, and a resumed poller's silence from the resume, not from the last
    round before the pause (`view.intake`, `ladder.poller_evidence`).

    Returns `{changed, was_on, note}`, the note as a person wrote it, without the stamp.
    `changed=False` on a no-op — pausing what is already paused is a sentence, not an error, and
    the caller reports it without pretending to have acted."""
    client = await connect()
    handle = client.get_schedule_handle(SCHEDULE_ID)
    desc = await handle.describe()
    was_on = not desc.schedule.state.paused
    if was_on == on:
        return {"changed": False, "was_on": was_on,
                "note": read_note(desc.schedule.state.note)[0]}
    left = stamped(note, datetime.now(UTC))
    if on:
        await handle.unpause(note=left)
    else:
        await handle.pause(note=left)
    return {"changed": True, "was_on": was_on, "note": note}


async def ensure_all(former: FormerInstall | None = None) -> list[str]:
    """Every schedule this codebase expects to exist, reconciled at worker boot.

    THIS FUNCTION EXISTS BECAUSE OF A REAL DEFECT CLASS. `ensure_techlead_watch` and
    `ensure_product_sweeps` were written, tested, registered as workflows — and called by nothing,
    so the tech-lead's rounds and the product sweep would simply never have fired. A capability
    nobody can reach is indistinguishable from a capability that does not exist, and it is worse,
    because the tests are green. Reconciling at boot ties every schedule's existence to a deploy,
    which is the one event guaranteed to happen.

    `former` is the boot's decision about OpenFactory 0.7's install (`decide_former`), made once
    by the worker; without it, this decides on its own listing after every `ensure_*`."""
    out: list[str] = []
    out.append(await ensure_retention())
    out.append(await ensure_poller())
    out += await ensure_techlead_watch()
    out += await ensure_product_sweeps()
    out += await ensure_okf_refresh()
    out += await ensure_card_question_sweeps()
    out.append(await ensure_preview_reaper())
    out.append(await ensure_work_history())
    out.append(await ensure_card_comments())
    out.append(await ensure_techlead_wake())
    out.append(await ensure_metrics_backup())
    out.append(await ensure_metrics_purge())
    # After every `ensure_*` above and never before: a boot that could not create BeeverForge's
    # schedules raised out of this function, and 0.7's poller is then the only one there is.
    out += await retire_former_schedules(former)
    out += await retire_orphan_schedules()
    out += await retire_disabled_rounds()
    out += await retire_metrics_backup()
    return out


#: How long the engine must remember a finished job, in days. A DEPLOYMENT DECLARES IT and this
#: module makes it true — the same shape every schedule here uses, and for the same reason: a
#: value that is only set at creation time is a value that is wrong on every deployment that
#: already exists.
RETENTION_DAYS = int(os.environ.get("BEEVERFORGE_ENGINE_RETENTION_DAYS") or 30)


async def ensure_retention() -> str:
    """Raise the namespace's history retention to what this deployment declares. Never lowers it.

    THE DEFECT THIS CLOSES (pilot, 2026-08-17). `temporalio/auto-setup` creates the namespace with
    a **24-hour** retention. Two tickets ran on the 16th; the operator opened the panel ~26h later
    and the floor said *"nothing shipped yet"* — a claim, and a false one, about a factory that had
    shipped both. The engine had genuinely forgotten them; the journals on disk had not.

    RAISES, NEVER LOWERS. An operator who deliberately set a longer window on their own namespace
    (or a Temporal Cloud namespace governed by somebody's retention policy) must not have it cut
    by a platform default they never asked for — and a shorter number here would be this code
    deleting history, which is not a thing a boot-time reconciler should ever do.

    BEST-EFFORT AND SAID OUT LOUD. A namespace this credential may not administer — Temporal Cloud
    with a read-only role — is a legitimate deployment, not a failure; it returns the sentence and
    the worker starts. What it must never do is fail silently, because the symptom is a floor that
    quietly forgets a day later and reports the forgetting as "nothing shipped".
    """
    from temporalio.service import RPCError

    want = timedelta(days=max(1, RETENTION_DAYS))
    client = await connect()
    try:
        described = await client.service_client.workflow_service.describe_namespace(
            DescribeNamespaceRequest(namespace=client.namespace))
        current = described.config.workflow_execution_retention_ttl.ToTimedelta()
    except (RPCError, Exception) as exc:  # noqa: BLE001 — an unreadable namespace is not a crash
        log.warning("could not read %s's retention (%s) — leaving it alone", client.namespace, exc)
        return f"retention unread on {client.namespace}"
    if current >= want:
        return f"retention {current.days}d on {client.namespace} (>= the declared {want.days}d)"
    try:
        request = UpdateNamespaceRequest(namespace=client.namespace)
        request.config.workflow_execution_retention_ttl.FromTimedelta(want)
        await client.service_client.workflow_service.update_namespace(request)
    except Exception as exc:  # noqa: BLE001 — a namespace we may not administer is a real shape
        log.warning(
            "BEEVERFORGE_RETENTION_NOT_RAISED %s keeps %sh of history and this deployment asked "
            "for %sd (%s) — finished jobs will vanish from the floor that soon; the Logs page "
            "reads the journals on disk and still has them",
            client.namespace, int(current.total_seconds() // 3600), want.days, str(exc)[:160])
        return f"retention {current.days}d on {client.namespace} — could NOT raise to {want.days}d"
    log.warning("raised %s's history retention from %sh to %sd", client.namespace,
                int(current.total_seconds() // 3600), want.days)
    return f"retention raised to {want.days}d on {client.namespace}"


def _is_former(sid: str) -> bool:
    """Whether `sid` is one of OpenFactory 0.7's schedules: an exact id, or a per-project prefix
    followed by `-` and a project. `openfactory-poller-copy` and a bare prefix are not."""
    return sid in FORMER_SCHEDULE_IDS or any(
        sid.startswith(f"{prefix}-") for prefix in FORMER_SCHEDULE_PREFIXES)


def _former_owner(sid: str) -> str | None:
    """The project a per-project 0.7 schedule id names, or None for any other id."""
    for prefix in FORMER_SCHEDULE_PREFIXES:
        if sid.startswith(f"{prefix}-"):
            return sid[len(prefix) + 1:]
    return None


@dataclass(frozen=True)
class FormerInstall:
    """What this boot decided about the OpenFactory 0.7 install on its engine (#739): whether it
    is the one this deployment upgrades, and so which of 0.7's schedules are this deployment's to
    retire and whether 0.7's task queue is its to poll.

    A 0.7 per-project schedule names a project; this deployment's registry says whether that
    project is its own. One that is not is ANOTHER install's — a neighbour sharing the engine —
    and then the global ones and the former queue are that install's too."""

    #: the engine's schedules were listed and the registry read; False retires and polls nothing
    listed: bool = False
    #: per-project 0.7 ids whose project this registry holds, disabled ones included
    ours: tuple[str, ...] = ()
    #: per-project 0.7 ids whose project this registry does not hold: another install's
    neighbours: tuple[str, ...] = ()
    #: the `FORMER_SCHEDULE_IDS` on the engine
    globals: tuple[str, ...] = ()

    @property
    def to_retire(self) -> tuple[str, ...]:
        if not self.listed:
            return ()
        if self.neighbours:
            return self.ours
        return self.ours + self.globals

    @property
    def poll_former(self) -> bool:
        return self.listed and not self.neighbours


async def decide_former() -> FormerInstall:
    """Decide, once per boot, whether the 0.7 install on the engine is this deployment's: one
    listing of the engine's schedules and one read of the registry. NEVER RAISES: a listing or a
    read that failed retires nothing and polls nothing, and says so as an ERROR. An empty registry
    is a registry with no projects, so every per-project 0.7 schedule is then a neighbour's."""
    from beeverforge.registry import ProjectRegistry

    try:
        client = await connect()
        former = sorted({sid async for sid in _schedule_ids(client) if _is_former(sid)})
    except Exception as exc:  # a boot that ensured the new ones must go on
        _could_not_decide("list the engine's schedules", exc)
        return FormerInstall()
    try:
        known = set(ProjectRegistry().names())   # one this version refuses is not gone
    except Exception as exc:  # an unreadable registry is never read as "no projects"
        _could_not_decide("read the project registry", exc)
        return FormerInstall()
    decided = _split(former, known)
    _say_neighbours(decided)
    return decided


def _split(former: list[str], known: set[str]) -> FormerInstall:
    """0.7's schedule ids on the engine, split by whose they are against the registry's names."""
    owned = [(sid, _former_owner(sid)) for sid in former]
    return FormerInstall(
        listed=True,
        ours=tuple(sid for sid, owner in owned if owner is not None and owner in known),
        neighbours=tuple(sid for sid, owner in owned if owner is not None and owner not in known),
        globals=tuple(sid for sid, owner in owned if owner is None))


def _say_neighbours(decided: FormerInstall) -> None:
    """One warning, when another install's 0.7 schedules share the engine, naming every one left."""
    if decided.neighbours:
        log.warning("another OpenFactory install shares this engine: its 0.7 schedules name "
                    "projects this deployment's registry does not have, so %s are left to it and "
                    "its queue openfactory-jobs is not polled here — register the project if it "
                    "is this deployment's, or delete them in the Temporal UI if nothing runs them",
                    ", ".join(sorted(decided.neighbours + decided.globals)))


def _could_not_decide(what: str, exc: BaseException) -> None:
    log.error("could not %s to decide which OpenFactory 0.7 schedules are this deployment's (%s) "
              "— 0.7's schedules were not retired and its queue openfactory-jobs is not polled "
              "until a boot that can %s", what, exc, what)


async def retire_former_schedules(former: FormerInstall | None = None) -> list[str]:
    """Delete this deployment's own OpenFactory 0.7 schedules, which fire onto a queue this worker
    polls until 1.0 (`FORMER_SCHEDULE_IDS`). Returns one line naming every schedule it deleted, or
    none.

    ONLY WHAT THE BOOT'S DECISION SAYS IS OURS (`decide_former`, made here when `former` is not
    given): 0.7's names (`_is_former`), for projects this registry holds, and the global ones only
    when no other install's schedules share the engine. A schedule this code did not create is not
    this code's to delete, so `retire_orphan_schedules`' rule holds here too.

    NEVER RAISES, NEVER QUIET. It runs after the new schedules are ensured, and a failure here
    must not undo that boot; but a 0.7 schedule left in place keeps doubling the work, so each one
    that could not be deleted is an ERROR naming it, and so is a decision that could not be made.
    A schedule already gone when its delete arrives — deleted by a person, or by a second worker
    booting beside this one — is the state this wants, and says nothing."""
    from temporalio.service import RPCError, RPCStatusCode

    if former is None:
        former = await decide_former()
    if not former.to_retire:
        return []
    try:
        client = await connect()
    except Exception as exc:  # the boot's other clean-ups still run
        _could_not_retire(", ".join(former.to_retire), exc)
        return []
    retired: list[str] = []
    for sid in former.to_retire:
        try:
            await client.get_schedule_handle(sid).delete()
        except RPCError as exc:
            if exc.status == RPCStatusCode.NOT_FOUND:
                continue
            _could_not_retire(sid, exc)
            continue
        except Exception as exc:  # noqa: BLE001 — one schedule's failure must not keep the rest
            _could_not_retire(sid, exc)
            continue
        retired.append(sid)
    if not retired:
        return []
    return [f"retired OpenFactory 0.7's {', '.join(retired)} — BeeverForge's schedules do "
            f"their work now"]


async def _schedule_ids(client):
    """Every schedule id on the engine, as `client.list_schedules()` yields them."""
    async for sched in await client.list_schedules():
        yield str(getattr(sched, "id", ""))


def _could_not_retire(sid: str, exc: BaseException) -> None:
    log.error("could not retire OpenFactory 0.7's schedule %s (%s) — it keeps firing beside "
              "BeeverForge's own until the next boot retires it, or it is deleted in the "
              "Temporal UI", sid, exc)


async def retire_orphan_schedules() -> list[str]:
    """Delete our per-project schedules whose project is no longer registered.

    RECONCILE MEANS BOTH DIRECTIONS, and this half was missing: `ensure_*` creates and updates,
    and nothing ever removed. So a project renamed, removed, or moved to another deployment left
    its watch and its sweep running for ever — each firing on schedule, each failing with
    `KeyError: project not registered`, each a red line in the log that means nothing and is
    indistinguishable from one that does.

    Found live: a `beeverforge-product-sweep-<project>` schedule for a client project that had been
    removed, firing hourly on a stack whose registry holds six fixture projects and not that one.

    NARROW ON PURPOSE. Only ids carrying our own per-project prefixes are ever considered, and
    only when the project behind the id is absent from the registry — a schedule this code did not
    create is not this code's to delete, and an unreadable registry deletes nothing rather than
    everything.
    """
    from beeverforge.registry import ProjectRegistry

    try:
        known = set(ProjectRegistry().names())   # one this version refuses is not gone
    except Exception as exc:  # noqa: BLE001 — an unreadable registry must not look like "no
        log.warning("could not read the registry; retiring no schedule (%s)", exc)  # projects"
        return []
    if not known:
        return []  # the same reasoning: an empty answer is not evidence of absence

    client = await connect()
    retired: list[str] = []
    for prefix in (WATCH_SCHEDULE_PREFIX, PRODUCT_SCHEDULE_PREFIX, OKF_SCHEDULE_PREFIX,
                   CARD_QUESTION_SCHEDULE_PREFIX):
        async for sched in await client.list_schedules():
            sid = str(getattr(sched, "id", ""))
            if not sid.startswith(f"{prefix}-"):
                continue
            owner = sid[len(prefix) + 1:]
            if owner in known:
                continue
            try:
                await client.get_schedule_handle(sid).delete()
                retired.append(f"retired {sid} (no project {owner!r})")
                log.warning("BEEVERFORGE_ORPHAN_SCHEDULE %s fired for a project this deployment "
                            "does "
                            "not have — deleted", sid)
            except Exception as exc:  # noqa: BLE001 — a failed delete is a log line, not an outage
                log.warning("could not retire the orphan schedule %s (%s)", sid, exc)
    return retired


def _round_ids(project_name: str, *, product: bool = False) -> list[str]:
    """The schedules that are a project's rounds: the tech-lead's watch, the knowledge refresh and
    the card-question sweep, and with `product` the product sweep too."""
    prefixes = [WATCH_SCHEDULE_PREFIX, OKF_SCHEDULE_PREFIX, CARD_QUESTION_SCHEDULE_PREFIX]
    if product:
        prefixes.append(PRODUCT_SCHEDULE_PREFIX)
    return [f"{prefix}-{project_name}" for prefix in prefixes]


async def schedule_project_rounds(project_name: str) -> list[str]:
    """Create or update the rounds of ONE project, now. Idempotent.

    THE SWITCH MUST NOT WAIT FOR A DEPLOY. `ensure_all` reconciles at worker boot, so a project
    switched afterwards had no rounds until the worker next restarted. Scoped to the one project:
    switching `a` never touches `b`'s schedules.

    WHICH ROUNDS: none when the project's `rounds` is `off`; otherwise the three per-project
    rounds, and the product sweep when the project declares a product role. THE PICKUP IS NOT
    READ (2026-12-13): a project whose pickup was off got no watch, so a comment on its held card
    was never answered and its card questions were never swept, whatever `rounds: on` said."""
    from beeverforge.registry import ProjectRegistry

    project = ProjectRegistry().get(project_name)
    if project.rounds == "off":
        return []
    wanted: list[tuple[str, Schedule]] = list(zip(_round_ids(project_name), (
        _watch_schedule(project_name, WATCH_EVERY_HOURS),
        _okf_schedule(project_name, OKF_EVERY_HOURS),
        _card_question_schedule(project_name, CARD_QUESTION_EVERY_HOURS)), strict=True))
    declared = getattr(project, "product", None)
    if declared is not None and getattr(declared, "enabled", True):
        wanted.append((f"{PRODUCT_SCHEDULE_PREFIX}-{project_name}",
                       _product_schedule(project_name, PRODUCT_EVERY_HOURS)))
    if not wanted:
        return []
    client = await connect()
    made: list[str] = []
    for sid, schedule in wanted:
        try:
            await client.create_schedule(sid, schedule)
            made.append(f"created {sid}")
        except ScheduleAlreadyRunningError:
            handle = client.get_schedule_handle(sid)
            await handle.update(lambda _, sch=schedule: ScheduleUpdate(schedule=sch))
            made.append(f"updated {sid}")
    return made


async def retire_project_rounds(project_name: str, *, product: bool = False) -> list[str]:
    """Delete the rounds of ONE project; the rounds stop. Idempotent: a schedule already gone is
    the state this wants. Any other failure raises, for the caller to say. `product` retires the
    product sweep with them — the `rounds: off` case."""
    from temporalio.service import RPCError, RPCStatusCode

    client = await connect()
    retired: list[str] = []
    for sid in _round_ids(project_name, product=product):
        try:
            await client.get_schedule_handle(sid).delete()
        except RPCError as exc:
            if exc.status != RPCStatusCode.NOT_FOUND:
                raise
            continue
        retired.append(sid)
    return retired


def rounds_of(project_name: str) -> list[str]:
    """Every schedule this codebase makes for one project, by id."""
    return _round_ids(project_name, product=True)


async def retire_removed_rounds(project_name: str) -> list[str]:
    """Delete all the rounds of a project that is not registered any more, within the deadline
    every read of the engine has (#695). Raises in words: an engine that took the connection and
    answered nothing would hold the person removing the project for as long as it stays silent."""
    bound = read_deadline()
    try:
        return await asyncio.wait_for(retire_project_rounds(project_name, product=True), bound)
    except TimeoutError as exc:
        raise TimeoutError(str(exc) or f"it did not answer within {bound:g}s") from exc


async def retire_the_rounds_of_a_project_not_held(project_name: str) -> bool:
    """Whether this deployment holds no such project — and then its rounds are deleted, by the
    round that found out (#695).

    A ROUND THAT FIRES FOR NOBODY ENDS ITSELF. A removal used to leave all four, and each logged an
    error on every run for the life of the namespace. The boot retires them too
    (`retire_orphan_schedules`), but only at the next deploy, and never on a deployment whose
    registry lists nothing, which is what removing the only project leaves.

    ONLY A REGISTRY THAT SAYS SO IS EVIDENCE (`ProjectRegistry.holds`): a worker whose volume was
    not mounted would delete the rounds of every project it has. So a file that is missing, blank or
    unreadable, or an entry that does not build, answers False: the round goes on and says it in its
    own words, as it did."""
    from beeverforge.registry import ProjectRegistry

    try:
        if ProjectRegistry().holds(project_name) is not False:
            return False
    except Exception as exc:  # unknown is never "gone": the round goes on and reads it again
        # THE KIND AND NOT THE WORDS: YAML quotes the line it stopped at
        log.warning("could not read whether project %r is still registered (%s) — its rounds are "
                    "kept", project_name, type(exc).__name__)
        return False
    try:
        retired = await retire_removed_rounds(project_name)
    except Exception as exc:  # the engine keeps them, so the next run is the retry
        log.warning("BEEVERFORGE_ORPHAN_SCHEDULE project %r is not registered here and its rounds "
                    "could not be deleted (%s) — tried again at their next run", project_name, exc)
        return True
    if retired:
        log.warning("BEEVERFORGE_ORPHAN_SCHEDULE project %r is not registered here — its rounds "
                    "were deleted: %s", project_name, ", ".join(retired))
    return True


async def retire_disabled_rounds() -> list[str]:
    """Delete the rounds every REGISTERED project's `rounds` switch says it must not have — the
    boot's half of the switch, converging the other way like `retire_orphan_schedules` does for
    unregistered ones. A project with `rounds: off` loses all four, the product sweep included.
    ITS PICKUP IS NOT READ (2026-12-13): a project whose pickup is off keeps its rounds.

    A project switched while the engine was down, or by hand-editing the registry, still has its
    schedules, firing onto a deployment that does not run them. NEVER RAISES: an unreadable
    registry retires nothing, and one project's failed delete is a log line."""
    from beeverforge.registry import ProjectRegistry

    try:
        held = [p.name for p in ProjectRegistry().list() if p.rounds == "off"]
    except Exception as exc:  # an unreadable registry must not retire anything
        log.warning("could not read the registry; retiring no project's rounds (%s)", exc)
        return []
    out: list[str] = []
    for name in held:
        try:
            retired = await retire_project_rounds(name, product=True)
        except Exception as exc:  # one project's failure must not keep the rest
            log.warning("could not retire the rounds of project %s (%s)", name, exc)
            continue
        out += [f"retired {sid} (project {name!r} has rounds off)" for sid in retired]
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--every-minutes", type=int, default=3)
    ap.add_argument("--sandbox", default=None,
                    help="box kind; defaults to $BEEVERFORGE_SANDBOX, else container")
    args = ap.parse_args()

    # #863: only the working directory's own `.env`, never one found by searching upwards from
    # the package (a bare `load_dotenv()`), nor from the working directory (`find_dotenv(usecwd=
    # True)` still walks to the root); then the operator file, which only fills what is unset.
    load_dotenv(Path.cwd() / ".env")
    load_dotenv(operator_path("env"))
    former_names.warn(former_names.carry_over())  # an OpenFactory 0.7 `.env` too (#264)
    # Dialled as the worker is born (#73): the bare `connect()` ended an unreachable engine in a
    # traceback; this waits a bounded time for it to listen, then says so in one sentence. An
    # engine nobody declared is refused at once, and its message is the sentence too.
    from beeverforge.observability import logs

    try:
        client = await connect_at_birth()
    except (EngineNotListening, EngineNotDeclared) as exc:
        raise logs.exiting(log, f"schedule: {exc}") from None
    sched = _schedule(args.every_minutes, args.sandbox)
    try:
        await client.create_schedule(SCHEDULE_ID, sched)
        print(f"schedule {SCHEDULE_ID!r} created — every {args.every_minutes}min")
    except ScheduleAlreadyRunningError:
        handle = client.get_schedule_handle(SCHEDULE_ID)
        await handle.update(lambda _: ScheduleUpdate(schedule=sched))
        print(f"schedule {SCHEDULE_ID!r} updated — every {args.every_minutes}min")
    for line in (await ensure_techlead_watch() + await ensure_product_sweeps()
                 + await ensure_okf_refresh() + await ensure_card_question_sweeps()):
        print(line)


def _product_schedule(project_name: str, every_hours: int) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "ProductSweepWorkflow",
            project_name,
            id=f"{PRODUCT_SCHEDULE_PREFIX}-{project_name}",
            task_queue=TASK_QUEUE,
            # Bounded for the same reason as the poller's (lines above): a run whose workflow
            # task cannot complete (unregistered type after a bad deploy, non-determinism) stays
            # open FOREVER by Temporal default, and under SKIP every later tick is dropped — the
            # whole proactive layer stops, silently, because a healthy sweep is also quiet. The
            # sweep is one activity, start_to_close 10m, no retry; 15m bounds the run with room
            # for scheduling latency while never letting it eat a second tick's slot.
            execution_timeout=timedelta(minutes=15),
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(hours=every_hours))]),
        # SKIP, like the poller: a sweep that fires while the previous one is still reading a large
        # board must be dropped rather than queued, or a slow read becomes a backlog of reports.
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def ensure_product_sweeps(every_hours: int = PRODUCT_EVERY_HOURS) -> list[str]:
    """One schedule per project that has the product module, created or updated. Idempotent.

    Projects without the module get nothing — no schedule to notice, no schedule to pause.

    HAVING THE MODULE IS THE CONDITION; HAVING SLACK IS NOT. This also required `cfg.channel_id`,
    so a product module on a deployment that runs the panel alone got no sweep at all — the same
    ADR-0038 violation `ensure_techlead_watch` carried, in the function directly below it, found
    when the panel showed `watcher unknown: beeverforge-product-sweep-fx-dsk` for a project whose
    product
    module is configured and whose Slack channel is not. Slack is a channel the voice travels on,
    never the reason the voice exists; the panel is the reference surface and needs no channel id.

    Fixing one and leaving its neighbour is how a defect class survives being found."""
    from beeverforge.registry import ProjectRegistry

    client = await connect()
    made: list[str] = []
    for project in ProjectRegistry().list():
        cfg = getattr(project, "product", None)
        if cfg is None or not getattr(cfg, "enabled", True) or project.rounds == "off":
            continue
        sid = f"{PRODUCT_SCHEDULE_PREFIX}-{project.name}"
        schedule = _product_schedule(project.name, every_hours)
        try:
            await client.create_schedule(sid, schedule)
            made.append(f"created {sid}")
        except ScheduleAlreadyRunningError:
            handle = client.get_schedule_handle(sid)
            # bound as a default, not captured: the lambda outlives one iteration of the loop and
            # would otherwise update every project's schedule to whatever the last one was
            await handle.update(lambda _, sch=schedule: ScheduleUpdate(schedule=sch))
            made.append(f"updated {sid}")
    return made


def _okf_schedule(project_name: str, every_hours: int) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "KnowledgeRefreshWorkflow",
            project_name,
            id=f"{OKF_SCHEDULE_PREFIX}-{project_name}",
            task_queue=TASK_QUEUE,
            # The same reasoning as its two neighbours, for THREE activities — the map, with its
            # tries (`knowledge/rounds.ROUND_CEILING`, three times, and the waits between), then
            # the product's quiet conversations distilled and its documents (#269), 10m each, and
            # the role's memory read again while it is behind (up to 45 minutes). At a six-hour
            # cadence a stuck tick still never eats the next one's slot under SKIP.
            execution_timeout=timedelta(hours=3, minutes=30),
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(hours=every_hours))]),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def ensure_okf_refresh(every_hours: int = OKF_EVERY_HOURS) -> list[str]:
    """One knowledge-refresh schedule per project that asked for a map. Idempotent.

    WHY A SCHEDULE AND NOT A MERGE HOOK, which is what this codebase had. The published bundle
    describes the BASE BRANCH — `KnowledgeRefreshInput` says so itself — and the only thing that
    refreshed it was a step of `JobWorkflow`, called from `result.state ==
    JobState.MERGED` and nowhere else. On `merge_policy: human` (the default) a job ends at
    `PR_OPEN`, so the map went stale exactly on the deployments most likely to be new, and stayed
    stale until somebody merged something. Tying a description of `main` to one ticket's outcome
    was the defect; a schedule is what unties it.

    THE OPT-IN IS NOT CHECKED HERE, DELIBERATELY, and this is a layering decision rather than an
    omission. `knowledge_map` lives in the project's MANIFEST, in the client's repository, so
    reading it at boot would mean a forge round-trip per project inside a reconciler that must
    stay cheap and offline-safe — and a credential that happened to be expired at boot would then
    decide, silently, that a project gets no schedule at all. The activity already answers the
    question at the only place the manifest is legitimately in hand: `_do_refresh_knowledge`
    returns `"off"` when the project did not ask for a map and `"no-context"` when it has no
    context repository, both BEFORE it clones anything. So an unwanted tick costs a registry read
    and a word in the log, and the gate stays where the fact is.

    A PROJECT WHOSE ROUNDS ARE OFF GETS NONE, and that one IS decidable from the registry alone.
    Its pickup is not read (2026-12-13): the rounds follow `rounds`, whatever `enabled` says."""
    from beeverforge.registry import ProjectRegistry

    client = await connect()
    made: list[str] = []
    for project in ProjectRegistry().list():
        if project.rounds == "off":
            continue
        sid = f"{OKF_SCHEDULE_PREFIX}-{project.name}"
        schedule = _okf_schedule(project.name, every_hours)
        try:
            await client.create_schedule(sid, schedule)
            made.append(f"created {sid}")
        except ScheduleAlreadyRunningError:
            handle = client.get_schedule_handle(sid)
            # bound as a default, never captured — the same loop-variable trap the sweep above
            # documents: the lambda outlives the iteration and would update every project's
            # schedule to the last one's.
            await handle.update(lambda _, sch=schedule: ScheduleUpdate(schedule=sch))
            made.append(f"updated {sid}")
    return made


def _preview_reap_schedule(every_minutes: int) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "PreviewReapWorkflow",
            id=PREVIEW_REAP_SCHEDULE_ID,
            task_queue=TASK_QUEUE,
            # one 5m activity, no retry — capped below the tick so a stuck run never eats the next
            execution_timeout=timedelta(minutes=8),
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(minutes=every_minutes))]),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


def _metrics_purge_schedule(every_hours: int) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "MetricsPurgeWorkflow",
            id=METRICS_PURGE_SCHEDULE_ID,
            task_queue=TASK_QUEUE,
            # one 10m activity, no retry — the next tick is the retry
            execution_timeout=timedelta(minutes=15),
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(hours=every_hours))]),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def ensure_metrics_purge(every_hours: int = METRICS_PURGE_EVERY_HOURS) -> str:
    """The metrics store's purge (#201), created or brought to this build's definition.
    Idempotent."""
    client = await connect()
    schedule = _metrics_purge_schedule(every_hours)
    try:
        await client.create_schedule(METRICS_PURGE_SCHEDULE_ID, schedule)
        return f"created {METRICS_PURGE_SCHEDULE_ID}"
    except ScheduleAlreadyRunningError:
        handle = client.get_schedule_handle(METRICS_PURGE_SCHEDULE_ID)
        await handle.update(lambda _: ScheduleUpdate(schedule=schedule))
        return f"updated {METRICS_PURGE_SCHEDULE_ID}"


def _metrics_backup_schedule(every_hours: int) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "MetricsBackupWorkflow",
            id=METRICS_BACKUP_SCHEDULE_ID,
            task_queue=TASK_QUEUE,
            # one 30m activity, no retry - tomorrow's run is the retry
            execution_timeout=timedelta(minutes=45),
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(hours=every_hours))]),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def ensure_metrics_backup(every_hours: int = METRICS_BACKUP_EVERY_HOURS) -> str:
    """The daily backup's schedule - created or brought to this build's definition while
    `BEEVERFORGE_BACKUP_DIR` is set, and NOT CREATED when it is not (`retire_metrics_backup` takes a
    stale one away). Idempotent."""
    from beeverforge import backup

    if backup.backup_dir() is None:
        return f"no backup scheduled: {backup.BACKUP_DIR_ENV} is not set"
    client = await connect()
    schedule = _metrics_backup_schedule(every_hours)
    try:
        await client.create_schedule(METRICS_BACKUP_SCHEDULE_ID, schedule)
        return f"created {METRICS_BACKUP_SCHEDULE_ID}"
    except ScheduleAlreadyRunningError:
        handle = client.get_schedule_handle(METRICS_BACKUP_SCHEDULE_ID)
        await handle.update(lambda _: ScheduleUpdate(schedule=schedule))
        return f"updated {METRICS_BACKUP_SCHEDULE_ID}"


async def retire_metrics_backup() -> list[str]:
    """Delete the daily backup's schedule when `BEEVERFORGE_BACKUP_DIR` is no longer set - a
    directory removed from the environment must not leave a schedule firing at nothing. Run at the
    end of the boot, after every `ensure_*`. NEVER RAISES: an engine that cannot be listed retires
    nothing and says so."""
    from beeverforge import backup

    if backup.backup_dir() is not None:
        return []
    try:
        client = await connect()
        async for listed in await client.list_schedules():
            if str(getattr(listed, "id", "")) == METRICS_BACKUP_SCHEDULE_ID:
                await client.get_schedule_handle(METRICS_BACKUP_SCHEDULE_ID).delete()
                return [f"retired {METRICS_BACKUP_SCHEDULE_ID} "
                        f"({backup.BACKUP_DIR_ENV} is not set)"]
    except Exception as exc:  # noqa: BLE001 - a failed retirement is a log line, not an outage
        log.warning("could not retire %s (%s)", METRICS_BACKUP_SCHEDULE_ID, exc)
    return []


def _work_history_schedule(every_minutes: int) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "WorkHistoryWorkflow",
            id=WORK_HISTORY_SCHEDULE_ID,
            task_queue=TASK_QUEUE,
            # NO ROUND LIMIT, on purpose: one activity per project, each under its own limit and
            # heartbeat (`WorkHistoryWorkflow`), so the round ends when its slowest project has.
            # A round limit fixed here would take the later projects' rounds from them whenever
            # a few early trackers are slow. The schedule skips a tick that would overlap it.
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(minutes=every_minutes))]),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def ensure_work_history(every_minutes: int = WORK_HISTORY_EVERY_MINUTES) -> str:
    """The work-item history's publication (#934), created or brought to this build's definition.
    Idempotent."""
    client = await connect()
    schedule = _work_history_schedule(every_minutes)
    try:
        await client.create_schedule(WORK_HISTORY_SCHEDULE_ID, schedule)
        return f"created {WORK_HISTORY_SCHEDULE_ID}"
    except ScheduleAlreadyRunningError:
        handle = client.get_schedule_handle(WORK_HISTORY_SCHEDULE_ID)
        await handle.update(lambda _: ScheduleUpdate(schedule=schedule))
        return f"updated {WORK_HISTORY_SCHEDULE_ID}"


def _comments_schedule(every_minutes: int) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "CardCommentsWorkflow",
            id=COMMENTS_SCHEDULE_ID,
            task_queue=TASK_QUEUE,
            # bounded like the poller's, for its reason: a look that cannot complete must not stop
            # every later one under SKIP. One activity of three minutes
            execution_timeout=timedelta(minutes=5),
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(minutes=every_minutes))]),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def ensure_card_comments(every_minutes: int = COMMENTS_EVERY_MINUTES) -> str:
    """The look at what people wrote on the cards, created or brought to this build's definition.
    Idempotent."""
    client = await connect()
    schedule = _comments_schedule(every_minutes)
    try:
        await client.create_schedule(COMMENTS_SCHEDULE_ID, schedule)
        return f"created {COMMENTS_SCHEDULE_ID}"
    except ScheduleAlreadyRunningError:
        handle = client.get_schedule_handle(COMMENTS_SCHEDULE_ID)
        await handle.update(lambda _: ScheduleUpdate(schedule=schedule))
        return f"updated {COMMENTS_SCHEDULE_ID}"


def _techlead_wake_schedule(every_minutes: int) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "TechLeadWakeWorkflow",
            id=TECH_LEAD_WAKE_SCHEDULE_ID,
            task_queue=TASK_QUEUE,
            # NO ROUND LIMIT, on purpose: one activity per project, each under its own limit
            # (`TechLeadWakeWorkflow`). The schedule skips a tick that would overlap it.
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(minutes=every_minutes))]),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def ensure_techlead_wake(every_minutes: int = TECH_LEAD_WAKE_EVERY_MINUTES) -> str:
    """The look that tells each tech lead what stopped, created or brought to this build's
    definition. Idempotent."""
    client = await connect()
    schedule = _techlead_wake_schedule(every_minutes)
    try:
        await client.create_schedule(TECH_LEAD_WAKE_SCHEDULE_ID, schedule)
        return f"created {TECH_LEAD_WAKE_SCHEDULE_ID}"
    except ScheduleAlreadyRunningError:
        handle = client.get_schedule_handle(TECH_LEAD_WAKE_SCHEDULE_ID)
        await handle.update(lambda _: ScheduleUpdate(schedule=schedule))
        return f"updated {TECH_LEAD_WAKE_SCHEDULE_ID}"


async def read_the_comments_now() -> None:
    """Look at once: somebody has just written one. A look already running is followed by one more,
    so a comment written while it read is not left for the minute."""
    client = await connect()
    await client.get_schedule_handle(COMMENTS_SCHEDULE_ID).trigger(
        overlap=ScheduleOverlapPolicy.BUFFER_ONE)


async def ensure_preview_reaper(every_minutes: int = PREVIEW_REAP_EVERY_MINUTES) -> str:
    """The previews' reaper, created or brought to this build's definition. Idempotent."""
    client = await connect()
    schedule = _preview_reap_schedule(every_minutes)
    try:
        await client.create_schedule(PREVIEW_REAP_SCHEDULE_ID, schedule)
        return f"created {PREVIEW_REAP_SCHEDULE_ID}"
    except ScheduleAlreadyRunningError:
        handle = client.get_schedule_handle(PREVIEW_REAP_SCHEDULE_ID)
        await handle.update(lambda _: ScheduleUpdate(schedule=schedule))
        return f"updated {PREVIEW_REAP_SCHEDULE_ID}"


def _card_question_schedule(project_name: str, every_hours: int) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "CardQuestionSweepWorkflow",
            project_name,
            id=f"{CARD_QUESTION_SCHEDULE_PREFIX}-{project_name}",
            task_queue=TASK_QUEUE,
            execution_timeout=timedelta(minutes=15),  # one 10m activity, no retry — as the rest
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(hours=every_hours))]),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def ensure_card_question_sweeps(every_hours: int = CARD_QUESTION_EVERY_HOURS) -> list[str]:
    """One card-question sweep per project whose rounds are on, whatever its pickup says
    (2026-12-13). Idempotent.

    THE OPT-IN IS NOT CHECKED HERE, for the reason `ensure_okf_refresh` gives: `preflight.gather`
    lives in the manifest, in the client's repository, and a boot-time reconciler must stay cheap
    and offline-safe. The activity answers in a registry read when the project has no open
    question, which is the state of every project that never opted in."""
    from beeverforge.registry import ProjectRegistry

    client = await connect()
    made: list[str] = []
    for project in ProjectRegistry().list():
        if project.rounds == "off":
            continue
        sid = f"{CARD_QUESTION_SCHEDULE_PREFIX}-{project.name}"
        schedule = _card_question_schedule(project.name, every_hours)
        try:
            await client.create_schedule(sid, schedule)
            made.append(f"created {sid}")
        except ScheduleAlreadyRunningError:
            handle = client.get_schedule_handle(sid)
            await handle.update(lambda _, sch=schedule: ScheduleUpdate(schedule=sch))
            made.append(f"updated {sid}")
    return made


def _watch_schedule(project_name: str, every_hours: int) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            "TechLeadWatchWorkflow",
            project_name,
            id=f"{WATCH_SCHEDULE_PREFIX}-{project_name}",
            task_queue=TASK_QUEUE,
            # Same bound, same reason as the product sweep's: one stuck run + SKIP would stop the
            # rounds permanently and indistinguishably from a quiet floor. One 10m activity, no
            # retry → 15m caps the run inside the hourly interval.
            execution_timeout=timedelta(minutes=15),
        ),
        spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(hours=every_hours))]),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def ensure_techlead_watch(every_hours: int = WATCH_EVERY_HOURS) -> list[str]:
    """One rounds schedule per project whose rounds are on. Idempotent.

    NO CHANNEL REQUIRED — that gate (`if not project.channel_id`) was Slack as a precondition
    for a capability, the exact shape ADR-0038 forbids: a deployment with no Slack had no
    on-call rounds at all, silently. The rounds speak through whatever notifier the project
    resolves — which, since the panel became the default voice, is never nothing.

    THE PICKUP IS NOT READ (2026-12-13). Disabled projects got none, and a held card of a project
    whose pickup was off was never answered: the watch answers people's comments on cards and
    applies what the cards' doors recorded, not only the floor. Its idle-floor finding is the one
    that reads the pickup (`FloorState.pickup_on`)."""
    from beeverforge.registry import ProjectRegistry

    client = await connect()
    made: list[str] = []
    for project in ProjectRegistry().list():
        if project.rounds == "off":
            continue
        sid = f"{WATCH_SCHEDULE_PREFIX}-{project.name}"
        schedule = _watch_schedule(project.name, every_hours)
        try:
            await client.create_schedule(sid, schedule)
            made.append(f"created {sid}")
        except ScheduleAlreadyRunningError:
            handle = client.get_schedule_handle(sid)
            await handle.update(lambda _, sch=schedule: ScheduleUpdate(schedule=sch))
            made.append(f"updated {sid}")
    return made


# Last, because `-m` runs the module top to bottom: at line 300, above the per-project `ensure_*`
# definitions, `main()` reached `ensure_techlead_watch` before its `def` had run (NameError, #744).
if __name__ == "__main__":
    asyncio.run(main())
