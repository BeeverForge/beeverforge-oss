"""What a finished job SPENT — written by whichever driver finished it.

ONE DEFINITION, TWO DRIVERS, and the second one had none. The durable path records a ticket's
spend from `record_job_metrics`, a Temporal activity: one `agent_run` row per pass, one `job` row
for the attempt. The ATTENDED path — `beeverforge run` and `beeverforge poll` — records nothing,
and `poll` is the only scheduler a one-machine deployment has. So on the door with no operations
team, the door whose whole promise is that a solo developer can see the factory work, a card ran
to Done and the cost dashboard, `metrics_view`, and every measurement built on those rows saw a
day with no jobs and no spend (measured end to end on 2026-09-11: a real card, a real merge, one
row in the metrics database and it was a channel message).

That is the same defect `deployment_metrics_sink` was written to end, one caller over — *"a
second spender could not build a second sink"* — and it is repeated here as its own sentence: a
second driver must not have a second answer to what a job cost. Both call this.

BEST-EFFORT, ALWAYS. Telemetry is additive: a sink that cannot be built or written must never
change what happened to the job. The sinks already swallow their write errors; this also shields
building one and serialising the rows.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable

log = logging.getLogger("beeverforge.metrics")


def record_one_pass(*, project: str, ticket: str, role: str, result: object) -> None:
    """One agent invocation made OUTSIDE a job, recorded the way a job's passes are.

    THE SAME DOOR, AND THE SAME ROW SHAPE. A ticket's passes are recorded by `record_job` above;
    the ones made outside a ticket — the backfill's semantic passes, the knowledge gate's
    authoring, and now the single question `box prove` asks the harness — are this. They differ in
    what the `role` and `ticket` say, never in where they go: `deployment_metrics_sink` exists so
    a second spender cannot keep its own books, and a spend nobody can see is the defect the first
    live onboarding shipped (six paid passes, a dashboard showing a day with no spend).

    NONE IS "NOT MEASURED", NEVER ZERO — a harness that reports no cost leaves the field empty,
    because a free-looking harness would silently win every comparison the dashboard makes.

    BEST-EFFORT, like every other write on this axis: telemetry must never change what happened
    to the work it measures."""
    from datetime import UTC, datetime

    from beeverforge.contracts.run import cache_facts
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink

    try:
        deployment_metrics_sink().record(MetricRecord(
            project=project, ticket=ticket, ts=datetime.now(UTC).isoformat(),
            kind="agent_run", role=role,
            model=getattr(result, "model", None) or "",
            harness=getattr(result, "harness", None) or "",
            cost_usd=getattr(result, "cost_usd", None),
            num_turns=getattr(result, "num_turns", None),
            input_tokens=getattr(result, "input_tokens", None),
            output_tokens=getattr(result, "output_tokens", None),
            **cache_facts(result)))
    except Exception as exc:  # noqa: BLE001 — telemetry is additive; never fail the work
        log.info("the %s pass for %s was not recorded (%s)", role, project, str(exc)[:160])


#: The roles a `job` row counts as a REPAIR PASS: the platform's repair roles
#: (`autonomy.REPAIR_ROLES` beside `proof_repair`, `setup_repair` and `conflict_repair` that
#: `machine.py::_count` tags), and never `recovery`, which has its own number. A job that never had
#: one records 0, not absent.
def _is_repair_pass(role: str) -> bool:
    return role == "repair" or role.endswith("_repair")


def job_numbers(agent_runs: Iterable[dict], *, spent_turns: int | None = None) -> dict[str, int]:
    """The four numbers a job's row carries about its effort: repair passes, review rounds,
    recoveries, and turns used against the job's budget.

    Counts come from the passes the attempt recorded (`agent_runs`: `executor`, `repair`,
    `review_repair`, `review`, `recovery`, …); a role never run is 0. `spent_turns` is the
    ticket-wide effort counter the job already carries across resumes (`RunResult.spent_turns`),
    so its row says how many turns it used against `effort_budget_turns`; without it, the turns
    of the runs handed in are summed. Pure, so both drivers' rows are one shape."""
    runs = [entry if isinstance(entry, dict) else entry.model_dump() for entry in agent_runs]
    roles = [str(run.get("role") or "") for run in runs]
    turns = sum(_whole(run.get("num_turns")) for run in runs)
    return {
        "repair_passes": sum(1 for role in roles if _is_repair_pass(role)),
        "review_rounds": sum(1 for role in roles if role == "review"),
        "recoveries": sum(1 for role in roles if role == "recovery"),
        "turns_total": _whole(spent_turns) if spent_turns is not None else turns,
    }


def _whole(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _deployment_context(project: str) -> tuple[int | None, int]:
    """`(effort_budget_turns, lanes)` for `project`'s row, best effort from the registry and the
    project's manifest. The value a driver already holds (`RunResult.effort_budget_turns`) wins at
    the caller; this is for a caller that has only the project's name. Never raises and never makes
    a telemetry write wait on a remote read: a project whose manifest is not readable gets the
    platform's default budget and lane, which are numbers the row still carries."""
    view = None
    try:
        from beeverforge.registry import ProjectRegistry

        view = ProjectRegistry().get(project)
    except Exception as exc:  # noqa: BLE001 — telemetry is additive
        log.info("the project %s could not be read for its job row (%s)", project,
                 str(exc)[:160])
        view = None
    try:
        from beeverforge.runtime import lanes as lane_rules

        lane = lane_rules.lane_of(view)
    except Exception as exc:  # noqa: BLE001
        log.info("the lane of %s could not be read for its job row (%s)", project,
                 str(exc)[:160])
        lane = 1
    budget: int | None = None
    if view is not None:
        try:
            from pathlib import Path

            from beeverforge.contracts.manifest import Manifest
            from beeverforge.loader import load_manifest

            raw = str(getattr(view, "repo_path", "") or "")
            if raw and "://" not in raw and not raw.startswith("git@"):
                budget = int(load_manifest(view, repo_root=Path(raw)).effort_budget_turns)
            else:
                budget = int(Manifest().effort_budget_turns)
        except Exception as exc:  # noqa: BLE001 — an unread manifest leaves the default
            log.info("the effort budget of %s could not be read for its job row (%s)", project,
                     str(exc)[:160])
            budget = None
    return budget, lane


def record_job(*, project: str, issue: str, ts: str, state: str = "", title: str = "",
               wall_s: float | None = None, total_cost_usd: float | None = None,
               pr_url: str = "", knowledge: str = "",
               agent_runs: Iterable[object] = (),
               spent_turns: int | None = None,
               effort_budget_turns: int | None = None,
               lanes: int | None = None,
               queue_position: int | None = None) -> None:
    """Persist one attempt: a row per agent invocation, then the job summary.

    `agent_runs` takes either `AgentRunMetric`s (what a `RunResult` carries) or the dicts an
    activity boundary hands over — the durable path serialises them to cross it and the attended
    path never leaves the process, and neither should have to know what the other does.

    THE JOB ROW CARRIES ITS NUMBERS (#507): `repair_passes`, `review_rounds`, `recoveries` and
    `turns_total` are counted from `agent_runs` and `spent_turns`, and `effort_budget_turns`,
    `lanes` and `queue_position` say what context the job ran in. The counts are always numbers
    (a job that never had a repair pass records 0); `queue_position` is the card's 1-based place
    among every card waiting in the pickup column when it was picked up, and None for a start by
    name — absent on a forwarded row, never a made-up 0."""
    from beeverforge.contracts.run import cache_facts
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink

    try:
        sink = deployment_metrics_sink()
        runs = [entry if isinstance(entry, dict) else entry.model_dump()
                for entry in agent_runs]
        numbers = job_numbers(runs, spent_turns=spent_turns)
        if effort_budget_turns is None or lanes is None:
            default_budget, default_lanes = _deployment_context(project)
            effort_budget_turns = (default_budget if effort_budget_turns is None
                                   else effort_budget_turns)
            lanes = default_lanes if lanes is None else lanes
        if effort_budget_turns is None:
            from beeverforge.contracts.manifest import Manifest

            effort_budget_turns = int(Manifest().effort_budget_turns)
        passes: Counter[str] = Counter()
        for run in runs:
            role = run.get("role", "")
            passes[role] += 1
            sink.record(MetricRecord(
                project=project, ticket=issue, ts=ts, kind="agent_run",
                role=role, nth=passes[role] if passes[role] > 1 else None,
                model=run.get("model", ""),
                harness=run.get("harness", ""),
                cost_usd=run.get("cost_usd"), num_turns=run.get("num_turns"),
                input_tokens=run.get("input_tokens"), output_tokens=run.get("output_tokens"),
                **cache_facts(run),
                # `.get` and not `.get(..., 0)`: an absent dimension stays absent all the way to
                # the row, because a pass nobody could read must not average as a pass that did
                # nothing.
                tool_calls=run.get("tool_calls"), repeated_calls=run.get("repeated_calls"),
                refused_calls=run.get("refused_calls"),
                turns_to_first_edit=run.get("turns_to_first_edit")))
        sink.record(MetricRecord(
            project=project, ticket=issue, ts=ts, kind="job", role="_job_",
            state=state, title=title, wall_s=wall_s, total_cost_usd=total_cost_usd,
            pr_url=pr_url, knowledge=knowledge, extra={"platform": platform_stamp()},
            **numbers, effort_budget_turns=int(effort_budget_turns), lanes=int(lanes),
            queue_position=None if queue_position is None else int(queue_position)))
    except Exception as exc:  # noqa: BLE001 — telemetry is additive; never fail the job
        log.info("job telemetry for %s#%s was not recorded (%s)", project, issue, str(exc)[:160])


def record_gate_runs(*, project: object, issue: str) -> None:
    """One `gate_run` row per measured run of a check in the job's journal on this host: every
    `validation` event that holds `seconds`, repairs included. `wall_s` is the time it took, and
    `extra` its limit, how it ended and the tests it counted.

    THE JOURNAL, because it holds every run, and a job's result only the ones it ends with. A row
    has its event's time and is keyed by it, so reading the journal again writes nothing twice. A
    store that cannot write by key is given no rows: it would take the earlier runs again at each
    reading. A line that cannot be read is skipped.

    `project` is a `Project`, whose journal is read, or a registered project's name. BEST-EFFORT."""
    import json

    from beeverforge.observability.metrics import KeyedSink, MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink, metrics_sink_kind
    from beeverforge.paths import events_file
    from beeverforge.registry import ProjectRegistry

    try:
        found = ProjectRegistry().get(project) if isinstance(project, str) else project
        journal = events_file(found, issue)
        if not journal.is_file():
            return
        sink = deployment_metrics_sink()
        if not isinstance(sink, KeyedSink):
            log.info("the checks of %s#%s have no rows: the metrics store %r cannot write a row "
                     "only if its key is absent; the job's journal holds every run",
                     found.name, issue, metrics_sink_kind())
            return
        for line in journal.read_text(errors="replace").splitlines():
            try:
                event = json.loads(line)
                data, ts = event["data"], event["ts"]
                if event["kind"] != "validation" or not isinstance(data["seconds"], (int, float)):
                    continue
            except (ValueError, TypeError, KeyError):
                continue
            gate = data.get("gate", "")
            row = MetricRecord(
                project=found.name, ticket=issue, ts=ts, kind="gate_run", role=f"_gate_{gate}_",
                wall_s=data["seconds"],
                extra={"gate": gate, "limit_seconds": data.get("limit_seconds"),
                       "exit_code": data.get("exit_code"), "passed": bool(data.get("passed")),
                       "advisory": bool(data.get("advisory")), "tests": data.get("tests")})
            sink.record_if_absent(row, key=f"gate_run#{issue}#{ts}#{gate}")
    except Exception as exc:  # noqa: BLE001 — telemetry is additive; never fail the job
        log.info("the checks of %s#%s were not recorded (%s)",
                 getattr(project, "name", project), issue, str(exc)[:160])


def record_conflicts(*, project: str, issue: str, conflicts: Iterable[object],
                     event_id: str) -> None:
    """Each conflict with the base that this attempt met, as a row of its own (#1303), for the
    project's panel to count (`autonomy`). Keyed by `event_id`, the attempt's own, so an attempt
    recorded again writes nothing twice. BEST-EFFORT, like every write on this axis."""
    from datetime import UTC, datetime

    from beeverforge.observability.metrics import KeyedSink, MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink

    try:
        for n, entry in enumerate(conflicts):
            met = entry if isinstance(entry, dict) else entry.model_dump()
            row = MetricRecord(
                project=project, ticket=issue, ts=datetime.now(UTC).isoformat(), kind="conflict",
                role=f"_conflict_{n}_", state=met.get("ended", ""), cost_usd=met.get("cost_usd"),
                wall_s=met.get("seconds"), extra=met)
            sink = deployment_metrics_sink()
            if isinstance(sink, KeyedSink):
                sink.record_if_absent(row, key=f"conflict#{issue}#{event_id}#{n}")
            else:
                sink.record(row)
    except Exception as exc:  # noqa: BLE001 — telemetry is additive; never fail the job
        log.info("the conflicts of %s#%s were not recorded (%s)", project, issue, str(exc)[:160])


#: The outcomes that PARK a job rather than end it: it can resume, and will end again.
PARKED = frozenset({"on_hold", "paused"})


def record_job_ending(*, project: str, issue: str, state: str, pr_url: str = "") -> bool:
    """A job's ENDING as ONE `job` row — its final state, its pull request and its platform stamp,
    marked `extra.ending` so a consumer picks it without guessing from timestamps (#609). Returns
    whether a row was written NOW.

    WHY A ROW OF ITS OWN. The attempt's row is written when an attempt ends, and a job that ends at
    a merge somebody else made — a person on the forge, an operator's merge action — has no attempt
    ending there: the row it wrote said `awaiting_merge` or nothing, and no row of the metrics said
    the job ended merged. Both drivers write the ending, from the one place each knows the job is
    over (the workflow's `record_outcome`, the attended driver's `_drive_one`), through here, so a
    second one cannot grow a second shape of it. The per-attempt rows are unchanged.

    ONCE PER JOB, STATE AND PULL REQUEST: the row is keyed by them, so a replayed activity or a
    second driver writes nothing again, while a job that ends `merged` and later `done` says both.
    A store that cannot write by key is written as an ordinary row, and a second one is possible.

    ONLY AN OUTCOME THAT ENDS THE JOB IS AN ENDING. A job that parks (`on_hold`: an impediment, an
    operator's cancel, a terminated workflow; `paused`: a usage limit) can be resumed and will end
    again, so a row for the park would count a job that has not ended and a second one when it
    does. Those write nothing (`PARKED`); the journal's own line still records the park. `failed`
    is an ending: the job stopped, and a retry that ends differently writes its own row.

    BEST-EFFORT, like every write on this axis: it never raises and never changes the job."""
    import hashlib
    from datetime import UTC, datetime

    from beeverforge.observability.metrics import KeyedSink, MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink

    if state in PARKED:
        return False
    try:
        sink = deployment_metrics_sink()
        row = MetricRecord(
            project=project, ticket=issue, ts=datetime.now(UTC).isoformat(), kind="job",
            role="_job_", state=state, pr_url=pr_url or "",
            extra={"platform": platform_stamp(), "ending": True})
        if not isinstance(sink, KeyedSink):
            return bool(sink.record(row))
        seal = hashlib.sha256(f"{state}\n{pr_url or ''}".encode()).hexdigest()[:20]
        return sink.record_if_absent(row, key=f"job#{issue}#ending#{seal}")
    except Exception as exc:
        log.info("the ending of %s#%s was not recorded (%s)", project, issue, str(exc)[:160])
        return False


def platform_stamp() -> dict[str, str]:
    """WHICH PLATFORM RAN THE ATTEMPT: the package's version and the image's build code (`""`
    outside a built image), on every `job` row (#356).

    NOTHING RECORDED IT. A deployment that stays current is one of the partner program's
    thresholds, and "which versions ran here over the last ninety days" was answerable only from
    the operator's memory: the build stamp lived in one file the image writes, read by whoever
    asked at that moment, and no row of what a job did said which code did it. The outcome
    aggregates read this back (`query.outcomes`); a row written before it carries none and is
    counted as UNSTAMPED, never as some version."""
    from beeverforge import __version__, namespace

    code, _built = namespace.build_stamp()
    return {"version": __version__, "build": code}


#: Who signs a job's ending when the attended driver ran it — `beeverforge run` or `beeverforge
#: poll`, a one-machine deployment's scheduler (#551). The workflow signs `the workflow`.
BY_THE_ATTENDED_DRIVER = "the attended driver"

#: Who signs an ending the attention list settles for a job whose workflow ended without one (#652).
BY_THE_PLATFORM = "the attention list"


def record_ending(project, issue: str, state: str, *, by: str, note: str = "",
                  pr_url: str = "") -> str:
    """Append a job's ENDING to its card's journal — a `state` line that carries `by` — and return
    the state written. RAISES what the journal raises: each caller decides what a failure means.

    THE ONE WRITER OF THE LINE `query.outcomes` READS AS AN ENDING (#551), for the same reason
    `record_job` is one function: two drivers, and the second one had none. The workflow wrote it
    from `record_outcome` at the job's one exit; the attended driver — `beeverforge run` and
    `beeverforge poll`, the only scheduler a one-machine deployment has — wrote nothing. So there
    every job read as "without a recorded ending", `jobs` was 0, and an evidence pack's activity
    threshold failed however much work the deployment did. Both drivers write through here, so a
    second one cannot grow a second shape of the line.

    APPENDS, NEVER REWRITES: the box's own `state` lines say how far the job got, and carry a
    `reason`, never a `by` (`machine._set_state`); this adds what it became. A `pr_url` is written
    as its own field, so a reader compares it for equality instead of searching the `reason`."""
    from beeverforge.observability.events import JobEvent, now_iso
    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file

    journal_for(events_file(project, issue)).emit(JobEvent(
        ts=now_iso(), job_id=f"#{issue}", ticket_id=f"#{issue}", kind="state", message=state,
        data={"reason": (note or "").strip() or None, "by": by,
              **({"pr_url": pr_url} if pr_url else {})}))
    return state
