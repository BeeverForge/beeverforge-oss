"""The factory's state in one answer a monitor can poll and alarm on: `GET /api/v1/health`.

WHAT WAS MISSING. `/healthz` says the process serves, `/readyz` that the panel can work, and
`beeverforge doctor` checks one project at a time for a person at a terminal. Nothing gathered the
factory's state where a monitor could read it: a paused poller, a code map that stopped matching the
code, unanswered operator notices or a filling disk were found by somebody looking.

THE SHAPE IS THE CONTRACT, AND IT DOES NOT MOVE WITH WHAT IS FOUND. One overall `status`, the
factory's checks, and the SAME checks for every registered project, each:

    {"name": "project.knowledge_map", "status": "ok|warn|fail|unknown", "value": …,
     "threshold": …, "since": "<ISO>" | null, "said": "<one plain sentence>"}

`name` is stable and dotted, so an alarm is configured on it once. `status` is the check's verdict
against `threshold`, and the overall status is the worst of them, in `RANK`'s order: a known
problem outranks an unknown one, and `fail` outranks everything. A check that does not apply to a
project is `ok` and says so, so the list of checks is the same for every project.

UNKNOWN IS NEVER OK. A source that raised, or did not answer within the deadline, makes every
check built on it `unknown` — never `ok`, and never the last value it had.

WHAT ASKING COSTS: LITTLE, BOUNDED, AND NOTHING CHANGES. Every source is read by one caller at a
time and kept for a window (`WINDOW_VARIABLE`, 60 s; a read that asks a forge or a board over the
network, `REMOTE_WINDOW_VARIABLE`, 300 s), the mechanism `/readyz` uses (`health._Slot`): a dozen
monitors polling cost each source one read per window. The whole answer waits at most the deadline
(`DEADLINE_VARIABLE`, 5 s); a source still reading then is `unknown` for this answer and keeps
reading for the next one. A blocking read runs on a daemon thread of its own, never on the
executor the gate needs (`health._off_the_loop`). Nothing here writes, clones, fetches, pauses or
asks a model: the knowledge map is read from what the refresh recorded (`knowledge/freshness.py`),
the board from one listing of it, the jobs and the poller from the engine reads the floor already
shares (`floor/reading.py`), the box from the proof and the hold the poller keeps, what became
of a card whose deploy ended red from that one card's record (`lifecycle/record.py`), whether the
product's searches ran by meaning from what they recorded beside its index
(`product/index/meaning_record.py`), and whether a model could run here from the embed row's own
readiness, which runs a toy of three tokens through the installed library and loads no model.

SAFE TO HAND A MONITOR. The answer carries counts, ages, states, commits, versions and the names of
checks and projects. No credential, no person's words (not even the note an operator left on a
paused poller), no card's title or text, no path of a client's code, and no exception's text — the
cause of a failed read goes to the log, as `/readyz` does it.

THRESHOLDS ARE SETTINGS. `THRESHOLDS_VARIABLE` holds `key=value` pairs over `DEFAULTS`; every key,
its meaning and what to do when its check alarms are in `docs/reference/health.md`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from beeverforge.contracts import stop as stops
from beeverforge.contracts.in_part import why_in_part
from beeverforge.observability import health, limits
from beeverforge.runtime.lanes import HELD, place_of
from beeverforge.util.single_flight import _OneAtATime

log = logging.getLogger("beeverforge.health.factory")

#: Where the answer is served, behind the panel's credential.
PATH = "/api/v1/health"
#: The answer's shape, said in it so a reader can tell a later shape apart.
SHAPE = "beeverforge.health/1"

OK, WARN, FAIL, UNKNOWN = "ok", "warn", "fail", "unknown"
#: Worst last. A known problem outranks a check that could not be read; `fail` outranks both.
RANK = {OK: 0, UNKNOWN: 1, WARN: 2, FAIL: 3}

WINDOW_VARIABLE = "BEEVERFORGE_HEALTH_WINDOW"
REMOTE_WINDOW_VARIABLE = "BEEVERFORGE_HEALTH_REMOTE_WINDOW"
DEADLINE_VARIABLE = "BEEVERFORGE_HEALTH_DEADLINE"
THRESHOLDS_VARIABLE = "BEEVERFORGE_HEALTH_THRESHOLDS"

WINDOW_S = 60.0
REMOTE_WINDOW_S = 300.0
DEADLINE_S = 5.0

#: Every threshold, with its default. Hours and minutes are of AGE (how long something has been
#: so); a `0` turns that level off. Documented, key by key, in `docs/reference/health.md`.
DEFAULTS: dict[str, float] = {
    "knowledge_map_warn_hours": 24, "knowledge_map_fail_hours": 72,
    # two scheduled refreshes (every six hours) and an hour more
    "knowledge_map_reading_hours": 13,
    "context_index_warn_hours": 13, "context_index_fail_hours": 48,
    "poller_paused_warn_minutes": 30, "poller_paused_fail_minutes": 120,
    "worker_unseen_fail_seconds": 120,
    "job_running_warn_hours": 4, "job_running_fail_hours": 10,
    "waiting_warn_hours": 24, "waiting_fail_hours": 72,
    "model_route_warn_hours": 48,
    "disk_warn_percent": 80, "disk_fail_percent": 90,
    "memory_warn_percent": 85, "memory_fail_percent": 95,
    "notices_warn_hours": 24, "notices_fail_hours": 72,
    "todo_warn_hours": 48, "todo_fail_hours": 0,
    "needs_action_warn_hours": 24, "needs_action_fail_hours": 72,
    # THE PRODUCT'S SEARCH BY MEANING (`project.product_search`). Not ages: a share of the index,
    # a window, and two counts of searches made inside it. The window is how far back searches are
    # counted; a `0` on either count turns that level off.
    "product_search_unembedded_warn_percent": 20,
    "product_search_window_hours": 1,
    "product_search_degraded_warn": 1, "product_search_degraded_fail": 3,
    # THE ROLE'S MEMORY OF ITS PEOPLE AND PRODUCT (`project.product_memory`): how old the oldest
    # conversation line still unread is - the pass reads up to half an hour ago, so a day is
    # four ticks missed - and how old the pass's own measure may be (four ticks and two hours).
    "product_memory_warn_hours": 24, "product_memory_fail_hours": 72,
    "product_memory_unmeasured_hours": 26,
    # THE LIMITS REACHED (`project.limits`) that held, stopped or lost something: how many times
    # since yesterday, all of them together.
    "limits_warn_count": 1,
}

#: The checks, in the order they are answered. Stable: an alarm is configured on these names.
FACTORY_CHECKS = ("factory.engine", "factory.worker", "factory.version", "factory.registry",
                  "factory.poller", "factory.lanes", "factory.waiting", "factory.model_routes",
                  "factory.search_by_meaning", "factory.disk", "factory.memory",
                  "factory.notices")
PROJECT_CHECKS = ("project.knowledge_map", "project.context_index", "project.product_search",
                  "project.product_memory", "project.board", "project.limits",
                  "project.forge_access", "project.pickup", "project.todo",
                  "project.needs_action", "project.deploy", "project.box_proof",
                  "project.readiness", "project.notices")


# ── settings ────────────────────────────────────────────────────────────────────────────────────

def _seconds(variable: str, default: float) -> float:
    raw = (os.environ.get(variable) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = -1.0
    if value > 0:
        return value
    log.warning("%s=%r is not a positive number of seconds — using %g", variable, raw, default)
    return default


def window() -> float:
    return _seconds(WINDOW_VARIABLE, WINDOW_S)


def remote_window() -> float:
    return _seconds(REMOTE_WINDOW_VARIABLE, REMOTE_WINDOW_S)


def deadline() -> float:
    return _seconds(DEADLINE_VARIABLE, DEADLINE_S)


#: What the log already said about the thresholds variable, so a bad key is said once per value.
_SAID_ABOUT: set[str] = set()


def thresholds() -> dict[str, float]:
    """`DEFAULTS`, with what `THRESHOLDS_VARIABLE` overrides: `key=value` pairs, comma-separated.
    An unknown key or a value that is not a number is said in the log and ignored, never guessed."""
    out = dict(DEFAULTS)
    raw = (os.environ.get(THRESHOLDS_VARIABLE) or "").strip()
    for pair in (p.strip() for p in raw.split(",") if p.strip()):
        key, _, value = pair.partition("=")
        key = key.strip()
        try:
            number = float(value)
        except ValueError:
            number = None
        if key not in DEFAULTS or number is None or number < 0:
            if pair not in _SAID_ABOUT:
                _SAID_ABOUT.add(pair)
                log.warning("%s: %r is not a known threshold with a number — ignored (the keys "
                            "are in docs/reference/health.md)", THRESHOLDS_VARIABLE, pair)
            continue
        out[key] = number
    return out


# ── reading the sources, bounded and kept ───────────────────────────────────────────────────────

class Unread:
    """A source that gave no answer: `late` (not within the deadline) or `broken` (it raised).

    `said` is a sentence that is SAFE TO SHOW, and is set for one cause only: the engine's client
    is not installed. What to install is a fact about the product, not about the deployment, and
    `/readyz` already says it in its body; every other raise stays in the log (it may hold a
    path or a host), and the check says only that it could not be read."""

    def __init__(self, why: str, said: str = "") -> None:
        self.why = why
        self.said = said

    def __repr__(self) -> str:
        return f"Unread({self.why!r})"


LATE, BROKEN = Unread("late"), Unread("broken")


def _clock() -> float:
    """The clock the windows run on. A function so a test can move it, not sleep."""
    return time.monotonic()


class _Source:
    """One source's read in flight and its last answer, kept for a window — `health._Slot`'s rule:
    one read at a time, shared by every caller that arrives while it is in flight, and an answer
    that lands after its callers gave up still fills the window for the next one.

    A READ THAT RAISED IS KEPT TOO, for the same window, as `/readyz`'s slot keeps a failure:
    a monitor polling every few seconds while the engine or the forge is down must not turn each
    poll into one more question to the thing that is already failing. A read that was only LATE
    is not kept: its answer may still land and fill the window."""

    def __init__(self, read: Callable[[], Awaitable[Any]], window_s: Callable[[], float]) -> None:
        self.read = read
        self.window_s = window_s
        self.flight = _OneAtATime()
        self.kept: tuple[float, Any] | None = None

    async def get(self, budget: float) -> Any:
        kept = self.kept
        if kept is not None and _clock() - kept[0] < self.window_s():
            return kept[1]
        try:
            return await asyncio.wait_for(self.flight.shared(self._ask), max(budget, 0.01))
        except TimeoutError:
            return LATE
        except Exception as exc:  # noqa: BLE001 — the cause goes to the log, never the answer
            log.warning("BEEVERFORGE_HEALTH_UNREAD a health source could not be read (%s: %s)",
                        type(exc).__name__, str(exc)[:200])
            from beeverforge.runtime.host import CLIENT_MISSING

            unread = (Unread("broken", said=CLIENT_MISSING)
                      if isinstance(exc, RuntimeError) and str(exc) == CLIENT_MISSING else BROKEN)
            self.kept = (_clock(), unread)
            return unread

    async def _ask(self, flight) -> Any:
        answer = await self.read()
        if self.flight.holds(flight):
            self.kept = (_clock(), answer)
        return answer

    def forget(self) -> None:
        self.kept = None
        self.flight.forget()


#: Every source this process reads, by key — bounded by the sources and the registered projects.
_SOURCES: dict[str, _Source] = {}


def _source(key: str, read: Callable[[], Awaitable[Any]], *, remote: bool = False) -> _Source:
    found = _SOURCES.get(key)
    if found is None:
        found = _SOURCES[key] = _Source(read, remote_window if remote else window)
    else:
        found.read = read
    return found


async def _on_a_thread(read: Callable[[], Any]) -> Any:
    """`read()` on a daemon thread of its own (`health._off_the_loop`), its answer returned."""
    held: list[Any] = []

    def run() -> None:
        held.append(read())

    run.__name__ = getattr(read, "__name__", "health")
    await health._off_the_loop(run)
    return held[0]


def forget() -> None:
    """Drop every kept answer and the statuses seen. A seam for the suite."""
    for source in _SOURCES.values():
        source.forget()
    _SOURCES.clear()
    _SEEN.clear()


# ── the sources ─────────────────────────────────────────────────────────────────────────────────

async def _read_engine() -> dict:
    """`/readyz`'s own engine check, kept by its own window."""
    return await health._verdict("engine")


async def _read_floor() -> dict:
    """The jobs, the job ceiling and the poller, as the floor reads them (shared with the panel)."""
    from beeverforge.floor import reading
    from beeverforge.runtime.host import CLIENT_MISSING, the_client

    # WITHOUT THE ENGINE'S CLIENT the floor's reader answers with empty jobs and no error the
    # checks could show; raising the sentence every surface says makes the poller, lanes,
    # waiting and deploy checks `unknown` WITH what to install, as the engine and worker checks.
    if not the_client():
        raise RuntimeError(CLIENT_MISSING)
    got = await reading.gather(want=("jobs", "intake"))
    return {"connected": got.connected, "jobs": got.jobs, "slots": got.slots,
            "intake": got.intake}


def _no_reader(exc: ImportError) -> RuntimeError:
    """What a read of the engine raises where the engine's reader cannot be imported — an install
    without the `runtime` extra: the sentence every surface says about it (`runtime.host`), which
    `_Source.get` puts in the log while the check answers `unknown`. Never a raw
    `ModuleNotFoundError`."""
    from beeverforge.runtime.host import why_the_engine_cannot_be_read

    return RuntimeError(why_the_engine_cannot_be_read(exc))


async def _read_worker() -> dict:
    """The workers polling the job queue, as the engine last saw them, and the queues of each kind
    of work (#1297) that nothing is taking from."""
    try:
        from temporalio.api.enums.v1 import TaskQueueType
        from temporalio.api.taskqueue.v1 import TaskQueue
        from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest

        from beeverforge.runtime.temporal import TASK_QUEUE, view
        from beeverforge.runtime.temporal.queues import KIND_QUEUES
    except ImportError as exc:
        raise _no_reader(exc) from exc

    client = await view.connect()
    _, namespace = view.temporal_config()
    asked = await client.workflow_service.describe_task_queue(DescribeTaskQueueRequest(
        namespace=namespace, task_queue=TaskQueue(name=TASK_QUEUE),
        task_queue_type=TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW))
    seen = [p.last_access_time.ToDatetime(tzinfo=UTC) for p in asked.pollers
            if p.HasField("last_access_time")]
    return {"pollers": len(asked.pollers),
            "last_seen": max(seen).isoformat() if seen else None,
            "unpolled": [queue for queue in KIND_QUEUES if not (await client.workflow_service
                         .describe_task_queue(DescribeTaskQueueRequest(
                             namespace=namespace, task_queue=TaskQueue(name=queue),
                             task_queue_type=TaskQueueType.TASK_QUEUE_TYPE_ACTIVITY))).pollers]}


def _worker_started_at() -> str | None:
    """When the worker last booted: the time it announced its build to the shared state directory
    (`namespace.announce_build`). None outside a built image, where nothing announces."""
    from beeverforge import namespace

    try:
        stamp = namespace._state_dir() / namespace.BUILD_FILE.format(role="worker")
        return datetime.fromtimestamp(stamp.stat().st_mtime, UTC).isoformat()
    except OSError:
        return None


def _read_version() -> dict:
    from beeverforge import namespace

    agreement = namespace.build_agreement()
    others = agreement.get("others") or {}
    return {"version": health.version().get("version"),
            "core_build": agreement.get("stamp") or None,
            "worker_build": (others.get("worker") or {}).get("stamp") or None,
            "agree": agreement.get("agree"), "worker_started_at": _worker_started_at()}


def _read_registry() -> list:
    from beeverforge.registry import ProjectRegistry

    return list(ProjectRegistry().list())


def _read_refused() -> dict[str, str]:
    from beeverforge.registry import ProjectRegistry

    return ProjectRegistry().refused()


def _box_of(project) -> dict:
    """The box proof the poller's gate reads (`box_prove.load`) and the hold the poller last
    announced for it (`box_prove.announce_gate`'s marker, cleared when pickup opens again).

    NOT `box_prove.health`, WHICH THE FLOOR ASKS: that re-derives the proof's freshness from the
    project's manifest, and reading the manifest syncs the repository cache — a fetch, and on a
    core that never held the checkout a clone. Asking the health answer changes nothing, so it
    reads the two facts the poller itself keeps: a proof that is missing, failed or marked stale,
    and a hold the poller announced because the image or the commands moved since."""
    from beeverforge import box_prove, own_work
    from beeverforge.adapters.sandbox.registry import box_traits
    from beeverforge.runtime.temporal.io import default_sandbox

    sandbox = default_sandbox()
    try:
        gated = box_traits(sandbox).honours_image or own_work.declared()
    except ValueError:
        gated = False        # an unknown box is the registry's to report (`gate_reason`)
    if not gated:
        return {"state": "not-gated", "sandbox": sandbox}
    proof = box_prove.load(project.name)
    held = box_prove._announced_file(project.name).exists()
    state = ("unproven" if proof is None else "failed" if not proof.ok
             else "expired" if (proof.stale or held) else "proven")
    return {"state": state, "sandbox": sandbox, "at": getattr(proof, "at", "") or ""}


def _read_project_row(project) -> dict:
    """Pickup, the box and the readiness door's counters of one project — each read from what the
    registry, the proof directory and the metrics store hold, never through a checkout."""
    from beeverforge.runtime import ready

    counted = ready.counters(project)
    return {"name": project.name,
            "enabled": bool(project.enabled) if getattr(project, "enabled", None) is not None
            else None,
            "box": _box_of(project),
            "readiness": None if counted is None else {**counted,
                                                       "door": ready.mode_of(project)}}


def _read_host() -> dict:
    """The disk of the state directory and the memory of the host, as this process sees them."""
    from beeverforge import namespace

    # THE FILESYSTEM THE STATE DIRECTORY IS ON — or, before anything created it, the one it will be
    # created on: its nearest directory that exists
    where = namespace._state_dir()
    while not where.exists() and where != where.parent:
        where = where.parent
    disk = shutil.disk_usage(where)
    memory: dict[str, int] = {}
    try:
        with open("/proc/meminfo", encoding="ascii") as held:
            for line in held:
                key, _, rest = line.partition(":")
                if key in ("MemTotal", "MemAvailable"):
                    memory[key] = int(rest.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        memory = {}
    return {"disk_total": disk.total, "disk_used": disk.used,
            "memory_total": memory.get("MemTotal"), "memory_available": memory.get("MemAvailable")}


def _read_models(projects: list) -> dict[str, str]:
    """`{route: last success}` across every project: the newest pass of each harness and model that
    the metrics store recorded with an answer (tokens or a cost)."""
    from beeverforge.observability.registry import deployment_metrics_sink

    sink = deployment_metrics_sink()
    read = getattr(sink, "records_of_kind", None)
    if not callable(read):
        raise RuntimeError("this deployment's metrics store cannot be read back")
    last: dict[str, str] = {}
    for project in projects:
        for row in read(project.name, "agent_run", limit=200):
            answered = (row.get("output_tokens") or 0) > 0 or (row.get("cost_usd") or 0) > 0
            route = "/".join(x for x in (str(row.get("harness") or ""),
                                         str(row.get("model") or "")) if x) or "unnamed"
            at = str(row.get("ts") or "")
            if answered and at > last.get(route, ""):
                last[route] = at
    return last


def _read_delivery(project, card: str) -> dict:
    """What the card's own record (`lifecycle/record.py`) says became of `card` since its merge:
    `{"card", "delivered", "at", "run", "run_sha"}`. `delivered` is True when the card's latest
    step is its delivery — by a later green run of the watched pipeline that contains its merge
    (`runtime/later_deploy.py`: then `run` and `run_sha` name it) or by a person's move into Done
    — False when the record holds no delivery after the merge, and None on a deployment whose
    store keeps no such record (nothing can say). Read from the metrics store, as the model routes
    and the readiness counters are; the run's link stays out: it names the client's forge."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import reading, record

    out = {"card": card, "delivered": None, "at": None, "run": None, "run_sha": None}
    try:
        sink = record.keyed_sink()
    except record.Unrecordable:
        return out
    history = record.read(sink, project.name, canonical_ref(card))
    if reading.step(history).now != reading.DELIVERED:
        return {**out, "delivered": False}
    row = next(r for r in reversed(history.rows)
               if reading.step_of(r.event, r.facts) == reading.DELIVERED)
    proof = row.facts.get("deploy") if isinstance(row.facts.get("deploy"), dict) else {}
    return {**out, "delivered": True, "at": row.ts or None,
            "run": str(proof.get("run") or "") or None,
            "run_sha": str(proof.get("run_sha") or "")[:12] or None}


def _read_notices(project) -> list[str]:
    """When each unanswered operator notice of `project` was raised — the times only."""
    from beeverforge.ops import notice

    return [str(n.get("at") or "") for n in notice.unanswered(project)]


def _read_knowledge_map(project) -> dict | None:
    from beeverforge.knowledge import freshness

    return freshness.read(project)


def _read_context_index(project) -> dict | None:
    """The product's last documents-and-index pass (`product/refresh.py`), None for no product."""
    product = getattr(project, "product", None)
    if product is None or not getattr(product, "enabled", True):
        return None
    from beeverforge.product import refresh

    said = refresh.state(project)
    # the sentences name what was not brought up; only how many reaches the answer
    return {"refreshed_at": said.get("refreshed_at"), "outcome": said.get("outcome"),
            "finished_at": said.get("finished_at"), "degraded": len(said.get("degraded") or []),
            "running_since": said.get("running_since")}


#: What `registry.readiness` answers, as the one word the check and a monitor read: why the
#: product's search does or does not run by meaning here. `words` splits three ways below.
_READINESS_REASON = {"semantic": "runs", "broken": "library-cannot-run", "off": "turned-off",
                     "add-on": "add-on"}


def _read_search_by_meaning() -> dict:
    """Whether THIS process can search a product by meaning: the embed row's own readiness
    (`registry.readiness` — the model's folder, its files and their pinned digests, then a toy
    model of three tokens run through the INSTALLED library, `LocalRow.library_works`), the same
    answer `beeverforge doctor` gives. It loads no model and asks none: the weights are hashed once
    per process (`local._digest` keeps it by size and time), and the library check takes
    milliseconds.

    ASKED IN THE CORE, AND THAT IS THE WORKER'S ANSWER TOO, ON COMPOSE. The searches run in the
    worker, and the core serves this answer; but the core is the worker's own image
    (`docker-compose.yml`: the same `image:`), the model is baked into that image
    (`/opt/beeverforge-models/…`, `docker/worker.Dockerfile`) and named there by
    `BEEVERFORGE_EMBED_MODEL`, and both halves take the whole `.env.compose` while neither's own
    `environment:` names an embedding variable. So the folder, the library and the setting the core
    reads are the worker's, byte for byte. Where a deployment runs the two apart and they differ,
    `project.product_search` — what the worker's own searches recorded — is the one that tells.

    The sentence `readiness` returns stays out: it carries the model's folder and the library's own
    exception text. What leaves is the mode, one word for why, and the versions installed."""
    from beeverforge.adapters.embed import local, registry

    mode, _why = registry.readiness()
    reason = _READINESS_REASON.get(mode, "unknown")
    if mode == "words":
        # NOT RUNNING BY MEANING, AND THREE DIFFERENT FACTS: a row nobody ships was named, a model
        # was named that cannot be used here (its folder, files, digest or the extra), or nothing
        # was named at all — the first two a configuration that does not work, the last a choice
        # nobody made
        named = bool((os.environ.get(local.MODEL_ENV) or "").strip())
        reason = ("unknown-row" if registry.kind() != registry.DEFAULT_KIND
                  else "model-unusable" if named else "not-configured")
    return {"mode": mode, "reason": reason,
            "versions": {name: local._version(name) for name in local.LIBRARIES}}


def _read_product_search(project) -> dict | None:
    """What the product's own searches and syncs recorded about searching by meaning
    (`product/index/meaning_record.py`), read where the worker wrote it — None for a project with
    no product role, `{}` when nothing was recorded yet."""
    product = getattr(project, "product", None)
    if product is None or not getattr(product, "enabled", True):
        return None
    from beeverforge.product.index import meaning_record
    from beeverforge.product.key import product_key

    return meaning_record.read(product_key(project)) or {}


def _read_product_memory(project) -> dict | None:
    """How far behind the conversations the role's memory stands, as the last pass measured it
    (`product/remember.py::note_lag`), read where the worker wrote it - None for a project with no
    product role, `{}` when no pass has measured yet."""
    product = getattr(project, "product", None)
    if product is None or not getattr(product, "enabled", True):
        return None
    from beeverforge.product import remember

    return remember.read_lag(project) or {}


def _read_limits(project) -> dict[str, int]:
    return limits.counted(project.name)


def _read_forge(project) -> bool:
    """The doctor's own forge check (`doctor._forge`): whether the forge answers with the
    credential this project resolves. Its sentence names coordinates, so only the verdict leaves."""
    from beeverforge import doctor

    return bool(doctor._forge(doctor.probes_for(project)).ok)


def _read_board(project) -> dict:
    """One read of the board, as the panel's board read makes it: which column each open card is in
    and when it was last updated. `{"board": False}` for a project with no board; `columns: None`
    for a board that could not be read; `part` says why when it was read and not to its end."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board.base import _polled_column, shown_columns, stage_key
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for

    token = tracker_token_for(project) or deployment_tracker_token(project)
    board = build_board(project, token=token)
    if board is None:
        return {"board": False}
    placed = shown_columns(board)
    names = board.column_names()
    summaries = build_tracker(project, token=token).list_tickets(state="open")
    if names == []:
        # A BOARD WITH NO COLUMNS IS NOT AN EMPTY BOARD (#689): nothing can be placed on it
        return {"board": True, "columns": None, "columnless": True}
    if placed is None or names is None or summaries is None:
        return {"board": True, "columns": None}
    stages = {name: stage_key(board, name) for name in names}
    queue = _polled_column(project, board)
    updated = {s.ref: str(s.updated_at or "") for s in summaries}
    todo = [updated.get(ref, "") for ref, column in placed.items() if column == queue]
    needs = [updated.get(ref, "") for ref, column in placed.items()
             if stages.get(column) == "needs_action"]
    part = "; ".join(w for w in (why_in_part(summaries), why_in_part(placed)) if w)
    return {"board": True, "columns": len(names), "todo": todo, "needs_action": needs,
            **({"part": part} if part else {})}


# ── the checks ──────────────────────────────────────────────────────────────────────────────────

@dataclass
class Check:
    name: str
    status: str
    said: str
    value: Any = None
    threshold: Any = None
    since: str | None = None

    def as_dict(self) -> dict:
        return {"name": self.name, "status": self.status, "value": self.value,
                "threshold": self.threshold, "since": self.since, "said": self.said}


def _unknown(name: str, source: Unread, what: str, threshold: Any = None) -> Check:
    said = (f"{what} did not answer within the deadline" if source is LATE or source.why == "late"
            else f"{what} could not be read: {source.said}" if getattr(source, "said", "")
            else f"{what} could not be read — the core's log says why")
    return Check(name, UNKNOWN, said, threshold=threshold)


def _age(when: object, now: datetime) -> float | None:
    from beeverforge.knowledge.freshness import utc

    at = utc(when)
    return None if at is None else max(0.0, (now - at).total_seconds())


def _by_age(age: float | None, warn_s: float, fail_s: float) -> str:
    """`fail` past `fail_s`, `warn` past `warn_s` (a bound of 0 is off), else `ok`."""
    if age is None:
        return OK
    if fail_s and age >= fail_s:
        return FAIL
    if warn_s and age >= warn_s:
        return WARN
    return OK


def _hours(seconds: float | None) -> str:
    if seconds is None:
        return "an unknown time"
    if seconds < 3600:
        return f"{seconds / 60:.0f} min"
    if seconds < 3 * 86400:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 86400:.1f} days"


def _oldest(times: list[str], now: datetime) -> tuple[float | None, str | None]:
    """The age and the time of the oldest of `times` (ISO), ignoring any that does not parse."""
    from beeverforge.knowledge.freshness import utc

    parsed = sorted(at for at in (utc(t) for t in times) if at is not None)
    if not parsed:
        return None, None
    return (now - parsed[0]).total_seconds(), parsed[0].isoformat()


def engine_check(source: Any) -> Check:
    name = "factory.engine"
    if isinstance(source, Unread):
        return _unknown(name, source, "the durable engine's check")
    if source.get("ok"):
        return Check(name, OK, "the durable engine answers", value={"answers": True})
    from beeverforge.runtime.host import CLIENT_MISSING

    # WITHOUT THE CLIENT NOTHING IS KNOWN ABOUT THE ENGINE, so it is `unknown`, never `fail`: an
    # install that left out the `runtime` extra is told what to install, and a monitor does not
    # page anybody about an engine that may well be running.
    if source.get("detail") == CLIENT_MISSING:
        return Check(name, UNKNOWN, CLIENT_MISSING, value={"answers": None})
    return Check(name, FAIL, str(source.get("detail") or health.SAID["engine"]),
                 value={"answers": False})


def worker_check(source: Any, version: Any, t: dict, now: datetime) -> Check:
    name = "factory.worker"
    limit = t["worker_unseen_fail_seconds"]
    started = version.get("worker_started_at") if isinstance(version, dict) else None
    threshold = {"unseen_fail_seconds": limit}
    if isinstance(source, Unread):
        return _unknown(name, source, "the engine's list of workers", threshold)
    seen = _age(source.get("last_seen"), now)
    value = {"pollers": source.get("pollers", 0), "last_seen_s": seen, "started_at": started}
    if not source.get("pollers"):
        return Check(name, FAIL, "no worker is polling the job queue: nothing runs a job",
                     value, threshold)
    # A LIMIT OF 0 TURNS THE LEVEL OFF, as every other threshold here (docs/reference/health.md):
    # `_age` is never below 0, so without the guard a 0 would make the check fail for ever.
    if limit and seen is not None and seen >= limit:
        return Check(name, FAIL, f"no worker has polled the job queue for {_hours(seen)}",
                     value, threshold)
    if source.get("unpolled"):
        value["unpolled"] = source["unpolled"]
        # A WARNING: a worker whose slots are all busy stops asking for work too
        return Check(name, WARN, f"nothing is taking work from {', '.join(source['unpolled'])}: "
                                 "no worker serves it, or every slot of it is busy",
                     value, threshold)
    return Check(name, OK, "a worker polls the job queue"
                 + (f"; it started {_hours(_age(started, now))} ago" if started else ""),
                 value, threshold, since=started)


def version_check(source: Any) -> Check:
    name = "factory.version"
    if isinstance(source, Unread):
        return _unknown(name, source, "the version")
    value = {k: source.get(k) for k in ("version", "core_build", "worker_build", "agree")}
    if source.get("agree") is False:
        return Check(name, WARN, "the worker and the core run different builds — one of them was "
                                 "not restarted after the last install", value)
    return Check(name, OK, f"version {source.get('version')}"
                 + (", the same build on the worker and the core" if source.get("agree") else ""),
                 value)


def registry_check(source: Any, refused: Any = None) -> Check:
    """`refused` is `ProjectRegistry.refused`'s: a project this version does not run has no line of
    its own in this answer, so it is named here."""
    name = "factory.registry"
    if isinstance(source, Unread):
        return _unknown(name, source, "the project registry")
    if isinstance(refused, dict) and refused:
        return Check(name, WARN, "; ".join(refused.values()),
                     {"projects": len(source), "refused": sorted(refused)})
    return Check(name, OK, f"{len(source)} project(s) registered", {"projects": len(source)})


def _paused_since(intake: dict, now: datetime) -> tuple[str | None, float | None, str | None]:
    """`(since, age in seconds, where from)` of a paused poller, from the two things that can say:

    `note`: the moment the pause itself recorded, at the end of the note it left on the schedule
    (`schedule.stamped`, read by `view.intake` as `switched_at`). Exact.

    `last-tick`: a pause that recorded nothing (made on the engine's own screen, or before the
    stamp existed) still leaves the schedule's last tick, and the pause is no older than that
    tick. One interval after it is the first tick the schedule missed: the poller has picked
    nothing up since then at least, and that is the age judged. It may be short of the truth by
    less than one interval, never over it for a schedule that was firing until it was paused.

    `(None, None, None)` when neither is there — a paused schedule that never fired, or whose
    history could not be read. Never the schedule's `last_updated_at`: the engine does not move it
    for a pause (seen on a deployment: None after minutes paused, so the age was never known, the
    check warned the second the poller was paused and never reached `fail`)."""
    from beeverforge.knowledge.freshness import utc

    at = utc(intake.get("switched_at"))
    if at is not None:
        return at.isoformat(), max(0.0, (now - at).total_seconds()), "note"
    fired, every = utc(intake.get("fired_at")), intake.get("every_s")
    if fired is None or not every:
        return None, None, None
    missed = fired + timedelta(seconds=float(every))
    return missed.isoformat(), max(0.0, (now - missed).total_seconds()), "last-tick"


def poller_check(floor: Any, t: dict, now: datetime) -> Check:
    from beeverforge.floor.ladder import poller_evidence

    name = "factory.poller"
    threshold = {"paused_warn_minutes": t["poller_paused_warn_minutes"],
                 "paused_fail_minutes": t["poller_paused_fail_minutes"]}
    if isinstance(floor, Unread):
        return _unknown(name, floor, "the poller's schedule", threshold)
    seen = poller_evidence(floor.get("intake"))
    intake = floor.get("intake") or {}
    value = {"state": seen["verdict"], "fired_ago_s": intake.get("fired_ago_s"),
             "every_s": intake.get("every_s")}
    verdict = seen["verdict"]
    if verdict == "unread":
        return Check(name, UNKNOWN, "the poller's schedule could not be read", value, threshold)
    if verdict == "paused":
        since, age, where = _paused_since(intake, now)
        value["paused_s"], value["paused_from"] = age, where
        why = ("no card is picked up — why is the note on its schedule "
               "(`beeverforge poller status`)")
        if age is None:
            # PAUSED, AND NOTHING SAYS SINCE WHEN: `unknown`, which is never `ok` — not a `warn`
            # that no length of pause could ever turn into `fail`
            return Check(name, UNKNOWN, f"the poller is paused and nothing says since when (its "
                                        f"note carries no time, and it has no tick to count "
                                        f"from): {why}", value, threshold)
        status = _by_age(age, 60 * t["poller_paused_warn_minutes"],
                         60 * t["poller_paused_fail_minutes"])
        said = (f"the poller is paused ({_hours(age)})" if where == "note" else
                f"the poller is paused, for {_hours(age)} at least (the pause recorded no time; "
                f"counted from the first tick it missed)")
        return Check(name, status, f"{said}: {why}", value, threshold, since=since)
    # SWITCHED ON AGAIN AFTER ITS LAST TICK: the silence was judged from the resume
    # (`ladder.poller_evidence`), and the value says so beside the age of that tick
    resumed, fired = intake.get("switched_ago_s"), intake.get("fired_ago_s")
    if resumed is not None and (fired is None or resumed < fired):
        value["resumed_s"] = resumed
    if verdict in ("live", "starting"):
        return Check(name, OK, "the poller runs and fires on its schedule", value, threshold)
    if verdict == "late":
        return Check(name, WARN, "the poller is switched on and has not fired on time",
                     value, threshold)
    return Check(name, FAIL, "the poller is switched on and does not fire: no card is picked up",
                 value, threshold)


def _running(floor: dict) -> list[dict]:
    return [j for j in (floor.get("jobs") or []) if j.get("status") == "running"]


def lanes_check(floor: Any, t: dict, now: datetime) -> Check:
    from beeverforge.floor.ladder import waits_on_a_person

    name = "factory.lanes"
    threshold = {"job_running_warn_hours": t["job_running_warn_hours"],
                 "job_running_fail_hours": t["job_running_fail_hours"]}
    if isinstance(floor, Unread):
        return _unknown(name, floor, "the job list", threshold)
    if floor.get("jobs") is None:
        return Check(name, UNKNOWN, "the job list could not be read", threshold=threshold)
    running = _running(floor)
    # THE SLOTS IN USE ARE THE JOBS' THAT WORK (ADR-0065); what waits for a person is counted beside
    # them, by `factory.waiting` too
    held = [j for j in running if place_of(j) == HELD]
    # A JOB NOBODY COULD ASK IS NOT KNOWN TO WORK (#145): it may be parked or at a gate.
    working = [j for j in held if not waits_on_a_person(j) and not j.get("unread")]
    age, at = _oldest([str(j.get("start_time") or "") for j in working], now)
    value = {"in_use": len(held), "ceiling": floor.get("slots"), "oldest_running_s": age,
             "without_a_place": len(running) - len(held)}
    if floor.get("slots") == 0:
        return Check(name, WARN, "this deployment runs no job at once "
                                 "(BEEVERFORGE_MAX_CONCURRENT_JOBS=0)", value, threshold)
    if any(j.get("wedged") for j in held):
        return Check(name, FAIL, "a job runs that nothing can advance (wedged): it holds a lane",
                     value, threshold)
    silent = sum(1 for j in held if j.get("unread"))
    if silent and age is None:
        return Check(name, UNKNOWN, f"{silent} running job(s) did not answer, so the oldest "
                                    f"running job is not known", value, threshold)
    status = _by_age(age, 3600 * t["job_running_warn_hours"], 3600 * t["job_running_fail_hours"])
    said = (f"{len(held)} of {floor.get('slots')} job slots in use"
            + (f"; the oldest running job started {_hours(age)} ago" if age is not None else "")
            + (f"; {len(running) - len(held)} more wait for a person or for their turn, and hold "
               f"none" if len(running) > len(held) else ""))
    return Check(name, status, said, value, threshold, since=at if status != OK else None)


def waiting_check(floor: Any, t: dict, now: datetime) -> Check:
    from beeverforge.floor.ladder import waits_on_a_person

    name = "factory.waiting"
    threshold = {"warn_hours": t["waiting_warn_hours"], "fail_hours": t["waiting_fail_hours"]}
    if isinstance(floor, Unread):
        return _unknown(name, floor, "the job list", threshold)
    if floor.get("jobs") is None:
        return Check(name, UNKNOWN, "the job list could not be read", threshold=threshold)
    waiting = [j for j in floor["jobs"] if waits_on_a_person(j)]
    age, at = _oldest([str(j.get("start_time") or "") for j in waiting], now)
    # WHAT THE STOPPED JOBS STOPPED ON, by code, the ones the factory tries again included
    value = {"jobs": len(waiting), "oldest_s": age, "stops": stops.counted(floor["jobs"])}
    silent = sum(1 for j in floor["jobs"] if j.get("unread"))
    if not waiting and silent:
        return Check(name, UNKNOWN, f"{silent} running job(s) did not answer, so whether one waits "
                                    f"on a person is not known", value, threshold)
    if not waiting:
        return Check(name, OK, "no job waits on a person", value, threshold)
    status = _by_age(age, 3600 * t["waiting_warn_hours"], 3600 * t["waiting_fail_hours"])
    return Check(name, status, f"{len(waiting)} job(s) wait on a person; the oldest started "
                               f"{_hours(age)} ago", value, threshold, since=at)


def model_routes_check(source: Any, t: dict, now: datetime) -> Check:
    name = "factory.model_routes"
    threshold = {"warn_hours": t["model_route_warn_hours"]}
    if isinstance(source, Unread):
        return _unknown(name, source, "the metrics store", threshold)
    routes = {route: {"last_success": at, "age_s": _age(at, now)}
              for route, at in sorted(source.items())}
    if not routes:
        return Check(name, UNKNOWN, "no model answer is recorded yet", {"routes": {}}, threshold)
    age, at = _oldest([max(source.values())], now)
    status = _by_age(age, 3600 * t["model_route_warn_hours"], 0)
    return Check(name, status, f"the newest model answer was {_hours(age)} ago, over "
                               f"{len(routes)} route(s)", {"routes": routes}, threshold,
                 since=at if status != OK else None)


#: The reasons a model was named and cannot be used here — `fail`: the deployment asked for search
#: by meaning and every product search answers by words.
_CANNOT = ("library-cannot-run", "model-unusable", "unknown-row")


def search_by_meaning_check(source: Any) -> Check:
    """Whether the product's search can run by meaning on this deployment.

    `ok` when it runs, and when the deployment chose words only (`BEEVERFORGE_EMBED=none`) or an
    add-on's row this process does not build; `warn` when no model is configured at all — the
    search works, by words, and a person worded differently from a document does not find it;
    `fail` when a model IS configured and cannot be used: the deployment was told it has search by
    meaning and has not, which is the defect that ran for days with nothing to alarm on."""
    name = "factory.search_by_meaning"
    if isinstance(source, Unread):
        return _unknown(name, source, "the embedding row's readiness")
    reason = source.get("reason")
    versions = source.get("versions") or {}
    value = {"mode": source.get("mode"), "reason": reason,
             "configured": reason in ("runs", "add-on", *_CANNOT), "versions": versions}
    installed = ", ".join(f"{k} {v}" for k, v in versions.items()) or "versions unknown"
    words = "every product search answers by exact words, metadata and time only"
    if reason == "runs":
        return Check(name, OK, f"the product's search runs by meaning as well as by words "
                               f"({installed})", value)
    if reason == "turned-off":
        return Check(name, OK, "does not apply: search by meaning is turned off on purpose on this "
                               "deployment (BEEVERFORGE_EMBED=none) — the product's search runs "
                               "by words, as chosen", value)
    if reason == "add-on":
        return Check(name, OK, "the product's search uses an add-on's embedding row, which is not "
                               "built here — `project.product_search` says whether each product's "
                               "searches ran by meaning", value)
    if reason == "not-configured":
        return Check(name, WARN, f"no embedding model is configured, so {words}: a question worded "
                                 f"differently from a document does not find it — set "
                                 f"BEEVERFORGE_EMBED_MODEL (the published worker image does), or "
                                 f"BEEVERFORGE_EMBED=none to choose words only", value)
    if reason == "library-cannot-run":
        return Check(name, FAIL, f"search by meaning is configured, and the installed embedding "
                                 f"library cannot run it ({installed}): {words} — `beeverforge "
                                 f"doctor <project>` says why; reinstall the `embed` extra's "
                                 f"pinned set", value)
    if reason == "model-unusable":
        return Check(name, FAIL, f"search by meaning is configured, and the model cannot be used "
                                 f"here — its folder, its files, their pinned digests or the "
                                 f"`embed` extra: {words} — `beeverforge doctor <project>` says "
                                 f"which", value)
    if reason == "unknown-row":
        return Check(name, FAIL, f"BEEVERFORGE_EMBED names an embedding row nobody ships: {words} "
                                 f"— `beeverforge doctor <project>` names the rows there are",
                     value)
    return Check(name, UNKNOWN, "the embedding row answered a readiness this answer does not know",
                 value)


def _percent_check(name: str, used: float | None, total: float | None, warn: float, fail: float,
                   what: str) -> Check:
    threshold = {"warn_percent": warn, "fail_percent": fail}
    if not total or used is None:
        return Check(name, UNKNOWN, f"the {what} could not be measured", threshold=threshold)
    percent = round(100.0 * used / total, 1)
    status = FAIL if fail and percent >= fail else WARN if warn and percent >= warn else OK
    return Check(name, status, f"the {what} is {percent:g}% used",
                 {"used_percent": percent, "used_bytes": int(used), "total_bytes": int(total)},
                 threshold)


def disk_check(source: Any, t: dict) -> Check:
    if isinstance(source, Unread):
        return _unknown("factory.disk", source, "the disk")
    return _percent_check("factory.disk", source.get("disk_used"), source.get("disk_total"),
                          t["disk_warn_percent"], t["disk_fail_percent"],
                          "disk of the state directory")


def memory_check(source: Any, t: dict) -> Check:
    if isinstance(source, Unread):
        return _unknown("factory.memory", source, "the memory")
    total, available = source.get("memory_total"), source.get("memory_available")
    used = (total - available) if total and available is not None else None
    return _percent_check("factory.memory", used, total, t["memory_warn_percent"],
                          t["memory_fail_percent"], "memory of the host")


def _notices(name: str, sources: list[Any], t: dict, now: datetime, what: str) -> Check:
    threshold = {"warn_hours": t["notices_warn_hours"], "fail_hours": t["notices_fail_hours"]}
    read = [s for s in sources if not isinstance(s, Unread)]
    unread = [s for s in sources if isinstance(s, Unread)]
    times = [at for s in read for at in s]
    age, at = _oldest(times, now)
    value = {"unanswered": len(times), "oldest_s": age}
    if unread and not read:
        return _unknown(name, unread[0], what, threshold)
    status = _by_age(age, 3600 * t["notices_warn_hours"], 3600 * t["notices_fail_hours"])
    if unread and status == OK:
        status = UNKNOWN
    said = (f"{len(times)} operator notice(s) unanswered; the oldest was raised {_hours(age)} ago"
            if times else "no operator notice waits for an answer")
    if unread:
        said += f" ({len(unread)} project(s) could not be read)"
    return Check(name, status, said, value, threshold, since=at if times else None)


def knowledge_map_check(source: Any, project, t: dict, now: datetime) -> Check:
    from beeverforge.knowledge.freshness import NOT_KEPT

    name = "project.knowledge_map"
    threshold = {"warn_hours": t["knowledge_map_warn_hours"],
                 "fail_hours": t["knowledge_map_fail_hours"],
                 "reading_hours": t["knowledge_map_reading_hours"]}
    if isinstance(source, Unread):
        return _unknown(name, source, "the record of the code map", threshold)
    if source is None:
        return Check(name, UNKNOWN, "no refresh of the code map has recorded what it found yet",
                     threshold=threshold)
    if source.get("round") in NOT_KEPT:
        return Check(name, OK, f"does not apply: this project keeps no code map "
                               f"({source.get('round')})", {"kept": False}, threshold)
    read_age = _age(source.get("read_at"), now)
    value = {"built_on": str(source.get("built_on") or "")[:12] or None,
             "head": str(source.get("head") or "")[:12] or None,
             "behind": source.get("behind"), "trusted": source.get("trusted"),
             "cause": source.get("cause") or None, "map_at": source.get("map_at") or None,
             "read_at": source.get("read_at"), "read_age_s": read_age}
    trusted = source.get("trusted")
    if trusted is None:
        return Check(name, UNKNOWN, "the last refresh could not judge the code map",
                     value, threshold)
    if trusted:
        status, since = OK, None
        said = (f"the code map matches the code at {value['head'] or 'its branch'}"
                + (f" ({source.get('behind')} commit(s) since it was built, none moving what it "
                   f"maps)" if source.get("behind") else ""))
    else:
        since = source.get("stale_since")
        age = _age(since, now)
        status = _by_age(age, 3600 * t["knowledge_map_warn_hours"],
                         3600 * t["knowledge_map_fail_hours"])
        value["stale_s"] = age
        behind = source.get("behind")
        said = (f"the code map does not match the code ({source.get('cause') or 'unjudged'}) "
                f"since {_hours(age)} ago"
                + (f", {behind} commit(s) behind" if behind else "")
                + "; its readers are not given it until a refresh rebuilds it")
    rounds_on = str(getattr(project, "rounds", "on") or "on") != "off"
    reading_s = 3600 * t["knowledge_map_reading_hours"]
    if rounds_on and reading_s and read_age is not None and read_age >= reading_s:
        if RANK[status] < RANK[WARN]:
            status = WARN
        said += f"; it was last read {_hours(read_age)} ago — the scheduled refresh is not running"
    return Check(name, status, said, value, threshold, since=since)


def context_index_check(source: Any, t: dict, now: datetime) -> Check:
    name = "project.context_index"
    threshold = {"warn_hours": t["context_index_warn_hours"],
                 "fail_hours": t["context_index_fail_hours"]}
    if isinstance(source, Unread):
        return _unknown(name, source, "the product's knowledge record", threshold)
    if source is None:
        return Check(name, OK, "does not apply: this project has no product role",
                     {"product": False}, threshold)
    age = _age(source.get("refreshed_at"), now)
    value = {"refreshed_at": source.get("refreshed_at"), "age_s": age,
             "outcome": source.get("outcome"), "degraded": source.get("degraded")}
    if source.get("refreshed_at") is None:
        return Check(name, UNKNOWN, "no pass has brought the product's index up to date yet",
                     value, threshold)
    status = _by_age(age, 3600 * t["context_index_warn_hours"],
                     3600 * t["context_index_fail_hours"])
    said = f"the product's documents and index were brought up to date {_hours(age)} ago"
    if source.get("outcome") in ("failed", "degraded") and status == OK:
        status = WARN
        said += f"; the last pass ended {source.get('outcome')}"
    return Check(name, status, said, value, threshold,
                 since=source.get("refreshed_at") if status != OK else None)


#: Why a search did not run by meaning, as a sentence — from the record's one word.
_WHY_SAID = {"no-model": "no model could be used where it ran",
             "stage-failed": "the model failed on the query, or the index's vectors were made by "
                             "another model and are being made again"}


def product_search_check(source: Any, t: dict, now: datetime) -> Check:
    """What the product's own searches found, from the record they keep beside its index
    (`product/index/meaning_record.py`) — the worker's verdict, where `factory.search_by_meaning`
    is the core's.

    TWO QUESTIONS. How much of the index has no vector yet (`warn` at
    `product_search_unembedded_warn_percent`): those items are found by their words only. And
    whether the searches ran by meaning: `warn` when `product_search_degraded_warn` of the searches
    in the window (`product_search_window_hours`) did not, `fail` when every one of them did not and
    there were `product_search_degraded_fail` at least. When no search was made in the window, the
    newest search decides between `ok` and `warn`: the last thing known stands until a search says
    otherwise. A search made while the deployment chose words only is counted for neither."""
    from beeverforge.knowledge.freshness import utc
    from beeverforge.product.index.meaning_record import OFF

    name = "project.product_search"
    warn_percent = t["product_search_unembedded_warn_percent"]
    window_s = 3600 * t["product_search_window_hours"]
    warn_n, fail_n = t["product_search_degraded_warn"], t["product_search_degraded_fail"]
    threshold = {"unembedded_warn_percent": warn_percent,
                 "window_hours": t["product_search_window_hours"],
                 "degraded_warn": warn_n, "degraded_fail": fail_n}
    if isinstance(source, Unread):
        return _unknown(name, source, "the record of the product's searches", threshold)
    if source is None:
        return Check(name, OK, "does not apply: this project has no product role",
                     {"product": False}, threshold)
    index = source.get("index") if isinstance(source.get("index"), dict) else None
    searches = [s for s in (source.get("searches") or []) if isinstance(s, dict)]
    if index is None and not searches:
        return Check(name, UNKNOWN, "no search and no sync of the product's index has recorded "
                                    "yet whether it runs by meaning", {"product": True},
                     threshold)
    if source.get("meaning") == OFF:
        return Check(name, OK, "does not apply: search by meaning is turned off on purpose on this "
                               "deployment (BEEVERFORGE_EMBED=none)",
                     {"product": True, "meaning": OFF}, threshold)

    # ── how much of the index can be found by meaning
    items = without = percent = None
    if index is not None:
        items = max(0, int(index.get("items") or 0))
        without = max(0, items - int(index.get("with_vector") or 0))
        percent = round(100.0 * without / items, 1) if items else 0.0
    unembedded = WARN if warn_percent and percent is not None and percent >= warn_percent else OK

    # ── whether the searches ran by meaning: a search made while words were chosen is neither
    dated = sorted(((at, s) for s in searches if s.get("why") != OFF
                    for at in (utc(s.get("at")),) if at is not None), key=lambda pair: pair[0])
    recent = [(at, s) for at, s in dated if (now - at).total_seconds() < window_s]
    degraded = [(at, s) for at, s in recent if not s.get("ran")]
    by_words = [(at, s) for at, s in dated if not s.get("ran")]
    newest = dated[-1] if dated else None
    searched, since = OK, None
    if recent:
        if fail_n and len(degraded) == len(recent) and len(recent) >= fail_n:
            searched = FAIL
        elif warn_n and len(degraded) >= warn_n:
            searched = WARN
        if searched != OK:
            since = degraded[0][0].isoformat()
    elif newest is not None and not newest[1].get("ran") and warn_n:
        searched, since = WARN, newest[0].isoformat()

    value = {"product": True, "meaning": source.get("meaning"),
             "indexed": items, "without_vector": without, "without_vector_percent": percent,
             "indexed_at": index.get("at") if index else None,
             "searches": len(recent), "degraded": len(degraded),
             "newest_search_at": newest[0].isoformat() if newest else None,
             "newest_degraded_at": by_words[-1][0].isoformat() if by_words else None,
             "newest_degraded_why": by_words[-1][1].get("why") if by_words else None}

    window = _hours(window_s)
    why = _WHY_SAID.get(str(by_words[-1][1].get("why")), "why is in the worker's log") \
        if by_words else ""
    if recent and degraded and len(degraded) == len(recent):
        said = (f"every search of the last {window} ({len(recent)}) ran without the meaning "
                f"stage — {why}: the product owner finds only what is worded like the question")
    elif recent and degraded:
        said = (f"{len(degraded)} of the {len(recent)} searches of the last {window} ran without "
                f"the meaning stage — {why}")
    elif recent:
        said = f"the {len(recent)} search(es) of the last {window} ran by meaning"
    elif newest is not None:
        age = _hours(max(0.0, (now - newest[0]).total_seconds()))
        said = (f"no search in the last {window}; the newest, {age} ago, ran "
                + (f"without the meaning stage — {why} — and none was made since"
                   if not newest[1].get("ran") else "by meaning"))
    else:
        said = "no search recorded yet"
    if index is None:
        said += "; no sync of the index recorded yet"
    elif without:
        said += (f"; {without} of the {items} items of the index have no vector yet ({percent:g}%)"
                 + (" — found by their words only until the scheduled pass embeds them"
                    if unembedded != OK else ""))
    return Check(name, _worst([unembedded, searched]), said, value, threshold, since=since)


def product_memory_check(source: Any, t: dict, now: datetime) -> Check:
    """Whether the role's memory of its people and its product is up to date with the
    conversations (`product/remember.py`): the age of the oldest line past the quiet time that no
    reading covered. A memory that stood ten days behind was found out by a person ("it does not
    remember"); this says it first, in numbers - lines, characters, conversations, hours - and
    never a word anybody said. `warn` past `product_memory_warn_hours`, `fail` past the fail
    hours; a measure older than `product_memory_unmeasured_hours` is at least `warn`: a pass that
    stopped running says nothing else."""
    name = "project.product_memory"
    threshold = {"warn_hours": t["product_memory_warn_hours"],
                 "fail_hours": t["product_memory_fail_hours"],
                 "unmeasured_hours": t["product_memory_unmeasured_hours"]}
    if isinstance(source, Unread):
        return _unknown(name, source, "the record of the role's memory", threshold)
    if source is None:
        return Check(name, OK, "does not apply: this project has no product role",
                     {"product": False}, threshold)
    if not source.get("at"):
        return Check(name, UNKNOWN, "no pass has measured how far behind the role's memory is "
                                    "yet", {"product": True}, threshold)
    lag = _age(source.get("oldest"), now) if source.get("oldest") else 0.0
    measured = _age(source.get("at"), now)
    value = {"product": True, "unread_lines": int(source.get("lines") or 0),
             "unread_chars": int(source.get("chars") or 0),
             "conversations": int(source.get("conversations") or 0),
             "behind_s": lag, "oldest_unread_at": source.get("oldest") or None,
             "measured_at": source.get("at")}
    status = _by_age(lag, 3600 * t["product_memory_warn_hours"],
                     3600 * t["product_memory_fail_hours"])
    if status == OK and measured is not None and t["product_memory_unmeasured_hours"] \
            and measured >= 3600 * t["product_memory_unmeasured_hours"]:
        return Check(name, WARN, f"the role's memory was last measured {_hours(measured)} ago: "
                                 f"the pass that reads conversations for it has not run since",
                     value, threshold, since=source.get("at"))
    if not value["unread_lines"]:
        return Check(name, status, "the role's memory has read every conversation up to the quiet "
                                   "time", value, threshold)
    said = (f"the role's memory is {_hours(lag)} behind: {value['unread_lines']} line(s), "
            f"{value['unread_chars']} characters, in {value['conversations']} conversation(s) "
            f"are not read yet - the role's memory does not hold what was said in them")
    return Check(name, status, said, value, threshold,
                 since=source.get("oldest") if status != OK else None)


def board_check(source: Any) -> Check:
    name = "project.board"
    if isinstance(source, Unread):
        return _unknown(name, source, "the board")
    if not source.get("board"):
        return Check(name, OK, "no board configured: cards are named directly", {"board": False})
    if source.get("columnless"):
        return Check(name, FAIL, "the board has no columns, so no card can be placed on it "
                                 "(`beeverforge project init <project>` creates them)",
                     {"board": True, "readable": True, "columns": 0})
    if source.get("columns") is None:
        return Check(name, FAIL, "the board could not be read — almost always its credential "
                                 "(`beeverforge doctor <project>` says which)",
                     {"board": True, "readable": False})
    value = {"board": True, "readable": True, "columns": source.get("columns")}
    if source.get("part"):
        return Check(name, WARN, f"the board is read in part: {source['part']}. What needs every "
                                 f"card (a title already there, what a card waits for, the queue, "
                                 f"the counts) is not judged until the project reads a smaller "
                                 f"slice of its tracker", {**value, "whole": False})
    return Check(name, OK, "the board reads, to its last card", value)


def limits_check(source: Any, t: dict) -> Check:
    """The limits reached for this project today and yesterday (`observability/limits.py`)."""
    name = "project.limits"
    threshold = {"warn_count": t["limits_warn_count"]}
    if isinstance(source, Unread):
        return _unknown(name, source, "the count of the limits reached", threshold)
    times = sum(source.values())
    value = {"times": times, "limits": dict(sorted(source.items()))}
    if not times:
        return Check(name, OK, "no limit cut or stopped anything since yesterday", value, threshold)
    named = ", ".join(f"{limit} ({n})" for limit, n in
                      sorted(source.items(), key=lambda kv: (-kv[1], kv[0])))
    pressing = sum(n for limit, n in source.items() if limit in limits.PRESSING)
    warn = 0 < t["limits_warn_count"] <= pressing
    return Check(name, WARN if warn else OK,
                 f"limits reached since yesterday, with how often: {named}. The log says what each "
                 f"left out ({limits.REACHED})", value, threshold)


def forge_check(source: Any) -> Check:
    name = "project.forge_access"
    if isinstance(source, Unread):
        return _unknown(name, source, "the forge")
    if source:
        return Check(name, OK, "the forge answers with the configured credential", {"ok": True})
    return Check(name, FAIL, "the forge credential is missing or refused — no branch can be pushed "
                             "and no pull request opened (`beeverforge doctor <project>` says "
                             "why)", {"ok": False})


def pickup_check(row: Any) -> Check:
    name = "project.pickup"
    if isinstance(row, Unread):
        return _unknown(name, row, "the project list")
    if row is None or row.get("enabled") is None:
        return Check(name, UNKNOWN, "whether pickup is on could not be read")
    on = bool(row["enabled"])
    return Check(name, OK, "pickup is on" if on else "pickup is off: no card of this project is "
                                                     "taken", {"on": on})


def _cards(name: str, source: Any, key: str, warn_h: float, fail_h: float, now: datetime,
           what: str, *, judged: bool = True) -> Check:
    threshold = {"warn_hours": warn_h, "fail_hours": fail_h}
    if isinstance(source, Unread):
        return _unknown(name, source, "the board", threshold)
    if not source.get("board"):
        return Check(name, OK, "does not apply: no board configured", {"cards": None}, threshold)
    if source.get("columns") is None:
        return Check(name, UNKNOWN, "the board could not be read", threshold=threshold)
    cards = source.get(key) or []
    age, at = _oldest(cards, now)
    value = {"cards": len(cards), "oldest_s": age}
    # WHAT IS OLD IN A PART IS OLD; a part with nothing old in it says nothing of the rest
    part = source.get("part")
    rest = " — in the part of the board that was read" if part else ""
    well = UNKNOWN if part else OK
    if not cards:
        return Check(name, well, f"no card {what}{rest}", value, threshold)
    status = _by_age(age, 3600 * warn_h, 3600 * fail_h) if judged else OK
    return Check(name, well if status == OK else status,
                 f"{len(cards)} card(s) {what}; the oldest was last updated {_hours(age)} "
                 f"ago{rest}", value, threshold, since=at if status != OK else None)


def todo_check(source: Any, pickup: Any, t: dict, now: datetime) -> Check:
    """Judged only while pickup is on: a project whose pickup is off is not expected to move it."""
    on = isinstance(pickup, dict) and pickup.get("enabled") is True
    return _cards("project.todo", source, "todo", t["todo_warn_hours"], t["todo_fail_hours"], now,
                  "waiting in the column the poller takes work from", judged=on)


def needs_action_check(source: Any, t: dict, now: datetime) -> Check:
    return _cards("project.needs_action", source, "needs_action", t["needs_action_warn_hours"],
                  t["needs_action_fail_hours"], now, "handed back to a person (Needs Action)")


#: A deploy watch's terminal words that are red.
_RED = ("deploy_failed", "deploy_timeout")


def _newest_watched(floor: Any, project: str) -> dict | None:
    """The newest merged job of `project` whose after-merge deploy is watched, among the recent
    jobs — None when there is none, or the job list was not read."""
    if not isinstance(floor, dict) or floor.get("jobs") is None:
        return None
    watched = sorted((j for j in floor["jobs"] if j.get("project") == project and j.get("deploy")),
                     key=lambda j: str(j.get("close_time") or j.get("start_time") or ""))
    return watched[-1] if watched else None


def _red_card(floor: Any, project: str) -> str:
    """The card whose watched deploy is the project's newest and red — `""` when there is none:
    the one card whose record the answer then reads (`_read_delivery`)."""
    last = _newest_watched(floor, project)
    if last is None or last.get("deploy") not in _RED:
        return ""
    return str(last.get("issue") or "")


def deploy_check(floor: Any, project: str, now: datetime, delivery: Any = None) -> Check:
    """The project's newest watched merge. RED ONLY WHILE ITS CARD IS RED AND UNDELIVERED.

    A job's row keeps the word its FIRST watch ended with, for good (`view._deploy_state`). A card
    that watch left red is delivered later — by a later green run of the same pipeline that
    contains its merge (`runtime/later_deploy.py`, the hourly round's `recheck_held`), or by a
    person — and that is written on the card's record, never on the job's row. Read from the row
    alone the check stayed `fail` until another card of the project merged and deployed (seen on a
    deployment: still red a quarter of an hour after the card was in Done with its proof), an
    alarm with nothing left to fix. `delivery` is what the record says of that card
    (`_read_delivery`); a record that could not be read leaves the red watch standing, and says
    so."""
    name = "project.deploy"
    if isinstance(floor, Unread):
        return _unknown(name, floor, "the job list")
    if floor.get("jobs") is None:
        return Check(name, UNKNOWN, "the job list could not be read")
    last = _newest_watched(floor, project)
    if last is None:
        return Check(name, OK, "no after-merge deploy is watched among the recent jobs",
                     {"last": None})
    at = str(last.get("close_time") or last.get("start_time") or "") or None
    age = _age(at, now)
    value = {"last": last["deploy"], "age_s": age}
    if last["deploy"] not in _RED:
        return Check(name, OK, f"the last after-merge deploy is {last['deploy']} "
                               f"({_hours(age)} since its merge)", value)
    told = delivery if isinstance(delivery, dict) else {}
    value["delivered"] = told.get("delivered")
    if told.get("delivered"):
        value.update(run=told.get("run"), run_sha=told.get("run_sha"),
                     delivered_at=told.get("at"))
        how = (f"a later green run delivered its card (run {told['run']}, which contains the "
               f"merge)" if told.get("run") else "its card was delivered since")
        return Check(name, OK, f"the last after-merge deploy was red ({last['deploy']}) and "
                               f"{how}", value)
    said = (f"the last after-merge deploy is red ({last['deploy']}), {_hours(age)} after its "
            f"merge")
    if told.get("delivered") is None:
        said += "; whether its card was delivered since could not be read"
    return Check(name, FAIL, said, value, since=at)


def box_check(row: Any) -> Check:
    name = "project.box_proof"
    if isinstance(row, Unread):
        return _unknown(name, row, "the project list")
    box = (row or {}).get("box") or {}
    state = box.get("state")
    if not state or state == "unknown":
        return Check(name, UNKNOWN, "the box proof could not be read")
    value = {"state": state, "at": box.get("at") or None}
    if state == "proven":
        return Check(name, OK, "the box is proven", value)
    if state == "not-gated":
        return Check(name, OK, "does not apply: this deployment's box is not gated on a proof",
                     value)
    status = FAIL if (row or {}).get("enabled") else WARN
    return Check(name, status, f"the box is {state}: the poller takes no card of this project "
                               f"until it is proven again (`beeverforge box prove <project>`)",
                 value)


def readiness_check(row: Any) -> Check:
    name = "project.readiness"
    if isinstance(row, Unread):
        return _unknown(name, row, "the project list")
    counted = (row or {}).get("readiness")
    if not isinstance(counted, dict):
        return Check(name, UNKNOWN, "the readiness door's counters could not be read")
    keys = ("door", "held", "would_have_held", "escaped", "false_holds", "caught",
            "plans_recorded", "plans_compared", "plans_matched")
    value = {k: counted.get(k) for k in keys}
    return Check(name, OK, f"the readiness door ({counted.get('door') or 'shadow'}) held "
                           f"{counted.get('held', 0)}, let {counted.get('escaped', 0)} escape and "
                           f"held {counted.get('false_holds', 0)} for nothing", value)


# ── since when ──────────────────────────────────────────────────────────────────────────────────

#: `scope:check → (status, first seen)`: when this process first saw each check in its status.
#: Bounded by the checks and the registered projects.
_SEEN: dict[str, tuple[str, str]] = {}


def _with_since(scope: str, check: Check, now: datetime) -> Check:
    """`since` from the fact itself where the check knows it; otherwise the first time this process
    saw the check in its status (a restart of the core starts that count again)."""
    key = f"{scope}:{check.name}"
    seen = _SEEN.get(key)
    if seen is None or seen[0] != check.status:
        seen = _SEEN[key] = (check.status, now.isoformat())
    if check.since is None:
        check.since = seen[1]
    return check


def _worst(statuses) -> str:
    return max(statuses, key=lambda s: RANK[s], default=OK)


# ── the answer ──────────────────────────────────────────────────────────────────────────────────

async def report(*, now: datetime | None = None) -> dict:
    """The whole answer, within `deadline()`. Never raises: a part that cannot be read is
    `unknown`, and so is everything built on it."""
    now = now or datetime.now(UTC)
    t = thresholds()
    ends = _clock() + deadline()

    def left() -> float:
        return ends - _clock()

    registry = await _source("registry", lambda: _on_a_thread(_read_registry)).get(left())
    projects = [] if isinstance(registry, Unread) else registry

    async def factory() -> dict[str, Any]:
        keys = {
            "engine": _source("engine", _read_engine),
            "floor": _source("floor", _read_floor),
            "worker": _source("worker", _read_worker),
            "version": _source("version", lambda: _on_a_thread(_read_version)),
            "host": _source("host", lambda: _on_a_thread(_read_host)),
            "refused": _source("refused", lambda: _on_a_thread(_read_refused)),
            "models": _source("models", lambda: _on_a_thread(lambda: _read_models(projects))),
            "meaning": _source("meaning", lambda: _on_a_thread(_read_search_by_meaning)),
        }
        got = await asyncio.gather(*(s.get(left()) for s in keys.values()))
        return dict(zip(keys, got, strict=True))

    async def per_project(p) -> dict[str, Any]:
        name = p.name
        keys = {
            "knowledge_map": _source(f"okf:{name}",
                                     lambda: _on_a_thread(lambda: _read_knowledge_map(p))),
            "context_index": _source(f"context:{name}",
                                     lambda: _on_a_thread(lambda: _read_context_index(p))),
            "product_search": _source(f"search:{name}",
                                      lambda: _on_a_thread(lambda: _read_product_search(p))),
            "product_memory": _source(f"memory:{name}",
                                      lambda: _on_a_thread(lambda: _read_product_memory(p))),
            "notices": _source(f"notices:{name}", lambda: _on_a_thread(lambda: _read_notices(p))),
            "limits": _source(f"limits:{name}", lambda: _on_a_thread(lambda: _read_limits(p))),
            "board": _source(f"board:{name}", lambda: _on_a_thread(lambda: _read_board(p)),
                             remote=True),
            "forge": _source(f"forge:{name}", lambda: _on_a_thread(lambda: _read_forge(p)),
                             remote=True),
            "row": _source(f"project:{name}", lambda: _on_a_thread(lambda: _read_project_row(p))),
        }
        got = await asyncio.gather(*(s.get(left()) for s in keys.values()))
        return dict(zip(keys, got, strict=True))

    read, *each = await asyncio.gather(factory(), *(per_project(p) for p in projects))
    floor = read["floor"]

    async def delivery(p) -> Any:
        """What the card's record says of the card whose watched deploy is `p`'s newest and red
        (`_read_delivery`); None when no watch of `p` is red, and nothing is read. Kept under the
        project's name: a kept answer about another card — the project's newest watched merge
        moved on — is dropped and read again."""
        card = _red_card(floor, p.name)
        if not card:
            return None
        source = _source(f"delivery:{p.name}",
                         lambda: _on_a_thread(lambda: _read_delivery(p, card)))
        got = await source.get(left())
        if isinstance(got, dict) and got.get("card") != card:
            source.forget()
            got = await source.get(left())
        return got

    delivered = await asyncio.gather(*(delivery(p) for p in projects))

    factory_checks = [
        engine_check(read["engine"]),
        worker_check(read["worker"], read["version"], t, now),
        version_check(read["version"]),
        registry_check(registry, read["refused"]),
        poller_check(floor, t, now),
        lanes_check(floor, t, now),
        waiting_check(floor, t, now),
        model_routes_check(read["models"], t, now),
        search_by_meaning_check(read["meaning"]),
        disk_check(read["host"], t),
        memory_check(read["host"], t),
        _notices("factory.notices", [one["notices"] for one in each], t, now,
                 "the operators' inbox"),
    ]
    factory_checks = [_with_since("factory", c, now) for c in factory_checks]

    scopes = []
    for p, got, told in zip(projects, each, delivered, strict=True):
        row = got["row"]
        checks = [
            knowledge_map_check(got["knowledge_map"], p, t, now),
            context_index_check(got["context_index"], t, now),
            product_search_check(got["product_search"], t, now),
            product_memory_check(got["product_memory"], t, now),
            board_check(got["board"]),
            limits_check(got["limits"], t),
            forge_check(got["forge"]),
            pickup_check(row),
            todo_check(got["board"], row, t, now),
            needs_action_check(got["board"], t, now),
            deploy_check(floor, p.name, now, told),
            box_check(row),
            readiness_check(row),
            _notices("project.notices", [got["notices"]], t, now, "the project's inbox"),
        ]
        checks = [_with_since(p.name, c, now) for c in checks]
        scopes.append({"name": p.name, "status": _worst(c.status for c in checks),
                       "checks": [c.as_dict() for c in checks]})

    every = [c.status for c in factory_checks] + [c["status"] for s in scopes
                                                  for c in s["checks"]]
    return {
        "shape": SHAPE,
        "status": _worst(every),
        "at": now.isoformat(),
        "counts": {s: every.count(s) for s in (OK, WARN, FAIL, UNKNOWN)},
        "factory": {"status": _worst(c.status for c in factory_checks),
                    "checks": [c.as_dict() for c in factory_checks]},
        "projects": scopes,
    }


__all__ = ["DEADLINE_VARIABLE", "DEFAULTS", "FACTORY_CHECKS", "FAIL", "OK", "PATH",
           "PROJECT_CHECKS", "RANK", "REMOTE_WINDOW_VARIABLE", "SHAPE", "THRESHOLDS_VARIABLE",
           "UNKNOWN", "WARN", "WINDOW_VARIABLE", "Check", "Unread", "deadline", "forget",
           "remote_window", "report", "thresholds", "window"]
