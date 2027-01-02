"""Cost-dashboard bridge — read the metrics table (observability.metrics) and shape it for the
panel's PER-PROJECT cost dashboard: filterable rollups (period / model / harness / role) plus a
per-task table (with wall-clock time). Read-only + best-effort: any failure degrades to empty so
the panel still renders. Low volume (dozens of jobs/day) → a full Scan + in-process aggregation."""

from __future__ import annotations

import logging
from collections import defaultdict

from beeverforge.knowledge.experiment import BASELINE, CONTROLS, ENOUGH, TREATMENT
from beeverforge.lifecycle.record import KIND as _CARD_TRANSITION
from beeverforge.observability import cache_saving, cache_share
from beeverforge.onboarding.spend import BACKFILL_ROLE

log = logging.getLogger("beeverforge.metrics")


def _configured_sink(*, must_build: bool = False):
    """The sink this deployment WRITES to, so a reader asks the same place (audit, 2026-08-02).

    Both readers used to open with `os.environ.get("BEEVERFORGE_METRICS_TABLE")` and return `[]`
    when it
    was unset — which on a `docker compose` install is always, because the local answer is SQLite
    and that variable belongs to DynamoDB. So a perfectly configured local deployment wrote metrics
    to disk and every reader answered "nothing recorded": the cost dashboard, the tech-lead's
    memory of what it had already said, recurring-failure detection and the open-loop ledger, all
    silently blind. `SqliteMetricsSink` had the two matching read methods the whole time, tested,
    and called by nothing.

    Returns None when the sink cannot read, which every caller already treats as "no data" — and
    SAYS SO when that is a gap rather than a choice. The null sink dropped every record it was
    given, so "nothing to read" is its true answer; any other sink that is not a `ReadableSink`
    recorded rows nobody can read back, which is the cost dashboard, the tech-lead's memory and
    the open-loop ledger all silently blind, and that is logged as a WARNING rather than read as
    an empty store.

    THE CHECK IS ON THE PORT (`ReadableSink`), not `hasattr(sink, "scan")` — and the two readers no
    longer duck-type `table_name` as "this is DynamoDB". A third-party sink with an ordinary
    `table_name` attribute was starved to `[]` by one reader and routed to a vendor's client by
    the other (probes C/D, 2026-08-24).

    `must_build` IS THE CALLER SAYING IT GATES ON THE ANSWER (`query.records_of_kind`): a sink
    that was NAMED and cannot be built then raises `StoreUnreadable` rather than reading as "no
    store" — a typo in the kind, an add-on an image rebuild dropped. The dashboard keeps its
    degrade-to-empty; a door must not inherit it.

    THE FILE IS THE ONE THE WRITER WRITES (`registry.metrics_db_path`). This reader passed the
    variable raw, so `sqlite` with no `BEEVERFORGE_METRICS_DB` wrote to the default file and
    could never be built for a read (`Path(None)`) — every read of that deployment answered "no
    data" about rows that were on disk.
    """
    from beeverforge.observability.metrics import NullMetricsSink, ReadableSink
    from beeverforge.observability.registry import (
        build_metrics_sink,
        metrics_db_path,
        metrics_sink_kind,
    )

    kind = metrics_sink_kind()
    try:
        sink = build_metrics_sink(kind, path=metrics_db_path())
    except Exception as exc:  # noqa: BLE001 — an unreadable store is empty, never a 500
        if must_build:
            from beeverforge.observability.query import StoreUnreadable

            raise StoreUnreadable(
                f"the configured metrics sink {kind!r} could not be built for reading ({exc}) — "
                f"install the row that answers to that name, or set BEEVERFORGE_METRICS_SINK to "
                f"the sink this deployment really keeps its records in") from exc
        log.warning("metrics sink %r could not be built for reading (%s) — reporting no data",
                    kind, exc)
        return None
    if isinstance(sink, ReadableSink):
        return sink
    if not isinstance(sink, NullMetricsSink):
        log.warning("the configured metrics sink %r (%s) records and cannot be read back — the "
                    "dashboard and the agents' memory report nothing until a readable sink is "
                    "configured", kind, type(sink).__name__)
    return None


def _opt_int(value) -> int | None:
    """An int, or None when the value was never measured.

    NOT `int(x or 0)`, which is what every other numeric here does and is right for them: a cost of
    zero is a cost. A trajectory dimension of zero would say the agent called no tools, and the
    rows that carry None are the rows where nobody could read the stream at all. The two must not
    average together."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        # None and "" arrive here, and that is deliberate rather than lazy: an explicit
        # `if value is None` clause in front of this was DEAD — the mutation that removed it
        # changed nothing, because `float(None)` raises and lands in exactly this branch. One
        # spelling of "not a number", not two, one of which is never reached.
        return None


def scan_records(table_name: str | None = None, region: str | None = None) -> list[dict]:
    """Every metric item, numbers parsed back from their stored strings. [] on any trouble
    (table absent, no creds, scan error) — the dashboard shows 'no data yet', never an error.

    THE DEGRADING DOOR, and it stays that way. A cost dashboard that 500s because the store hiccuped
    is worse than one showing yesterday's shape; nobody decides anything from it in the next thirty
    seconds. `scan_all_or_raise` is the same read for callers that DO — see #126, where this
    function's `[]` reached the panel's human gates through three layers and told an operator their
    question had already been answered."""
    try:
        return scan_all_or_raise(table_name=table_name, region=region)
    except Exception as exc:  # noqa: BLE001 — the dashboard degrades to empty, never 500s
        log.warning("metrics scan failed for %s: %s", table_name or "the configured sink", exc)
        return []


def scan_all_or_raise(table_name: str | None = None, region: str | None = None, *,
                      must_answer: bool = False) -> list[dict]:
    """`scan_records`, but an unreadable store RAISES rather than reading as an empty one.

    `[]` here means the store answered and had nothing, or that no readable store is configured —
    which is a supported deployment shape, not a failure.

    `must_answer` is `query.records_of_kind`'s, for a caller that reports what it read as a fact
    (`beeverforge autonomy`, #85): a sink that was NAMED and cannot be built raises
    `StoreUnreadable` too, rather than reading as "no store configured".

    THE SINK THE REGISTRY BUILT IS THE ONLY DOOR. This used to fall through to
    `BEEVERFORGE_METRICS_TABLE` whenever that sink could not read, so a deployment on any other
    sink with the table variable set reached for one vendor's client. An explicit `table_name` is
    the operator's override, and it is registry-shaped: the CONFIGURED sink's kind, pointed at that
    table (`configured_metrics_sink`) — never a vendor's kind spelled here. Each sink parses its
    own stored numbers — the DynamoDB one stringifies and parses back; nothing here knows that."""
    if table_name:
        from beeverforge.observability.registry import configured_metrics_sink

        return configured_metrics_sink(table=table_name, region=region).scan()
    if must_answer:
        # asked with the keyword only here: doubles of this resolver take none (`query.py`)
        found = _configured_sink(must_build=True)
        return [] if found is None else found.scan()
    sink = _configured_sink()
    return [] if sink is None else sink.scan()


def _round_map(d: dict) -> dict:
    return {k: round(v, 4) for k, v in sorted(d.items(), key=lambda kv: -kv[1])}


def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    mid = len(s) // 2
    return s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2


def _stats(xs: list[float]) -> dict:
    """n / mean / median for one measure. Median matters as much as mean here: ticket sizes vary
    enormously, so one large ticket landing in a small arm moves the mean and proves nothing."""
    n = len(xs)
    return {
        "n": n,
        "avg": round(sum(xs) / n, 4) if n else None,
        "median": round(_median(xs) or 0.0, 4) if n else None,
    }


def _tokens(runs: list[dict]) -> dict:
    """The four token counts of some runs, the share of their input the cache served, and how many
    of them did not say.

    A run is MEASURED when it carries the input and both cache counts. An absent one is "the harness
    did not say", never zero: such a run is left out of the share, top and bottom, and counted in
    `cache_unmeasured_runs`. A cache count nobody reported is None, and so is the share of no
    measured run. `all_tokens` is the four counts added, and None unless every run is measured: a
    sum missing somebody's cache would read as the whole and be short of it. `cache_saving` is what
    the cache spared them (`observability/cache_saving.py::saving`)."""
    # Each run belongs to several rollups. Keep only totals, not a list per counter per
    # bucket. A partial report contributes to its own counter but never to the share.
    inputs = outputs = measured = served = total = 0
    read_total: int | None = None
    written_total: int | None = None
    for run in runs:
        raw_input = run.get("input_tokens")
        inputs += int(raw_input or 0)
        outputs += int(run.get("output_tokens") or 0)
        read = _opt_int(run.get("cache_read_tokens"))
        written = _opt_int(run.get("cache_creation_tokens"))
        if read is not None:
            read_total = (read_total or 0) + read
        if written is not None:
            written_total = (written_total or 0) + written
        incoming = _opt_int(raw_input)
        if incoming is not None and read is not None and written is not None:
            measured += 1
            served += read
            total += incoming + read + written

    out = {
        "input_tokens": inputs,
        "output_tokens": outputs,
        "cache_read_tokens": read_total,
        "cache_creation_tokens": written_total,
        "cache_share": round(served / total, 4) if total else None,
        "cache_unmeasured_runs": len(runs) - measured,
        "cache_saving": cache_saving.saving(runs),
        "read_again": _read_again(runs),
    }
    whole = runs and measured == len(runs)
    out["all_tokens"] = (out["input_tokens"] + out["output_tokens"] + out["cache_read_tokens"]
                         + out["cache_creation_tokens"]) if whole else None
    return out


def _read_again(runs: list[dict]) -> dict[str, int] | None:
    """What some runs sent again because the cache no longer had it, in tokens by why
    (`AgentRunResult.read_again`). None when none of them said, `{}` when none had to."""
    said = [r["read_again"] for r in runs if isinstance(r.get("read_again"), dict)]
    if not said:
        return None
    total: dict[str, int] = defaultdict(int)
    for one in said:
        for why, tokens in one.items():
            total[str(why)] += int(tokens or 0)
    return dict(sorted(total.items()))


def _tokens_by(runs: list[dict], name) -> dict:
    """`_tokens` of the runs under each name; a run `name` gives "" is in no bucket."""
    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in runs:
        if key := name(r):
            buckets[key].append(r)
    return {k: _tokens(buckets[k]) for k in sorted(buckets)}


def _saved_by_project(records: list[dict], only) -> dict:
    """What the cache saved on each project, its board's runs and its product role's, and on the
    whole deployment. `only` cuts the projects to a confinement's; the deployment's figure is then
    None, since a part of it under that name would be read as the whole."""
    runs: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        if r.get("kind") == "agent_run":
            runs[str(r.get("pk") or r.get("project") or "")].append(r)
    return {
        "basis": cache_saving.BASIS,
        "projects": {p: cache_saving.saving(runs[p]) for p in sorted(runs)
                     if p and (only is None or p in only)},
        "deployment": (cache_saving.saving([r for of in runs.values() for r in of])
                       if only is None else None),
    }


def _knowledge_ab(tasks: list[dict], map_passes: list[dict] = ()) -> dict:
    """The Knowledge Layer's A/B readout (ADR-0017's gate), grouped by which arm each ticket ran
    in. What each arm is, and its part in the comparison, is `knowledge/experiment.py`'s to say;
    a ticket whose job recorded none is the baseline's.

    `tokens` is input plus output, as it always was. `all_tokens` adds the cache to them; it and the
    two cache counts are taken over the tickets whose every run said what the cache did, so their
    `n` can be smaller, and `cache_unmeasured_tasks` counts the others.

    TOKENS ARE THE HEADLINE MEASURE, not cost. The claim being tested is that the map makes the
    agent read less to find the same code, and tokens measure that directly. Cost is a derived
    number that moves with per-model pricing and is simply absent for a harness that reports no
    price (Codex), so an experiment resting on cost alone would be unreadable the moment the arms
    ran on different engines.

    The `delta` is a plain arithmetic difference between the treatment and its control, NOT a
    verdict. Comparing arms is only valid if the ticket mix is comparable, and nothing here can
    know that — which is why every bucket reports its own n and the delta names the control it
    used. A human judges.

    `saving` sets against what the map spared its tickets what the map itself cost in the same days:
    `map_passes`, the passes that build it and renew it (`_saved_by_the_map`)."""
    arms: dict[str, dict] = {}
    for t in tasks:
        arm = t.get("knowledge") or BASELINE
        # The BASELINE is not an arm, and it is kept out of the comparison entirely. Most of
        # those tickets predate the experiment AND predate changes to what the platform counts
        # (review-repair started being counted 2026-07-26), so putting them beside a chosen arm
        # invites exactly the comparison that would be wrong. Reported separately, below.
        a = arms.setdefault(arm, {"cost": [], "wall": [], "turns": [], "tokens": [],
                                  "input": [], "output": [], "all": [], "read": [],
                                  "written": [], "unmeasured": 0})
        a["cost"].append(float(t.get("cost_usd") or 0.0))
        if t.get("wall_s"):
            a["wall"].append(float(t["wall_s"]))
        a["turns"].append(float(t.get("turns") or 0))
        if t.get("tokens"):
            a["tokens"].append(float(t["tokens"]))
            a["input"].append(float(t.get("input_tokens") or 0))
            a["output"].append(float(t.get("output_tokens") or 0))
        if t.get("all_tokens") is None:
            a["unmeasured"] += 1
        else:
            a["all"].append(float(t["all_tokens"]))
            a["read"].append(float(t["cache_read_tokens"]))
            a["written"].append(float(t["cache_creation_tokens"]))

    out: dict[str, dict] = {}
    for arm, a in arms.items():
        out[arm] = {
            "tasks": len(a["cost"]),
            "tokens": _stats(a["tokens"]),
            "input_tokens": _stats(a["input"]),
            "output_tokens": _stats(a["output"]),
            "cache_read_tokens": _stats(a["read"]),
            "cache_creation_tokens": _stats(a["written"]),
            "all_tokens": _stats(a["all"]),
            "cache_unmeasured_tasks": a["unmeasured"],
            "cost_usd": _stats(a["cost"]),
            "wall_s": _stats(a["wall"]),
            "turns": _stats(a["turns"]),
        }
    experiment = {k: v for k, v in out.items() if k != BASELINE}
    delta = _delta(experiment)
    compared = {delta["treatment"], delta["control"]} if delta else set()
    days = [t["date"] for t in tasks if t.get("knowledge") in compared and t.get("date")]
    return {"arms": experiment, "baseline": out.get(BASELINE), "delta": delta,
            "saving": _saved_by_the_map(experiment, delta, days, map_passes)}


def _delta(arms: dict) -> dict | None:
    """Treatment vs its control, per measure, as a signed percentage. `None` until both exist —
    a one-arm readout has nothing to compare, and inventing a baseline is how a number that means
    nothing ends up in a slide.

    TOO FEW TO SAY (`too_few`) under `ENOUGH` tickets on either side: `tasks` says how many there
    are, and no measure has a percentage. A measure some of whose tickets did not say it is held to
    the same number by itself."""
    t = arms.get(TREATMENT)
    # The baseline is deliberately NOT a candidate control: it is history, measured under another
    # platform, and a delta against it would be a before/after wearing an experiment's clothes.
    control_name = next((c for c in CONTROLS if arms.get(c)), None)
    if not t or not control_name:
        return None
    c = arms[control_name]
    counted = {"control": c["tasks"], "treatment": t["tasks"]}
    out = {"control": control_name, "treatment": TREATMENT, "tasks": counted, "enough": ENOUGH,
           "too_few": min(counted.values()) < ENOUGH, "measures": {}}
    for m in ("tokens", "input_tokens", "output_tokens", "cache_read_tokens",
              "cache_creation_tokens", "all_tokens", "cost_usd", "wall_s", "turns"):
        base, got = c[m].get("median"), t[m].get("median")
        if min(c[m]["n"], t[m]["n"]) < ENOUGH:
            continue
        if base:  # a zero or missing baseline yields no percentage, not a division by zero
            out["measures"][m] = {
                "control_median": base, "treatment_median": got,
                "pct": round((got - base) / base * 100, 1) if got is not None else None,
            }
    return out


def _saved_by_the_map(arms: dict, delta: dict | None, days: list[str],
                      map_passes: list[dict]) -> dict | None:
    """What the map spared the tickets that had it, what it cost in the same days, and the net: in
    tokens (the four counts) and in US dollars. None where the comparison has too few tickets.

    SPARED IS THE DIFFERENCE OF THE TWO MEDIANS, once for each ticket that had the map: an estimate,
    below zero where its tickets cost more. WHAT IT COST is every pass that built or renewed it from
    the first to the last day of a compared ticket; the part of the map the platform reads off the
    code costs no token. A figure one of them did not report is None, and so is the net of it."""
    if delta is None or delta["too_few"] or not days:
        return None
    first, last = min(days), max(days)
    passes = [p for p in map_passes if first <= str(p.get("ts") or "")[:10] <= last]
    priced = [p["cost_usd"] for p in passes if p.get("cost_usd") is not None]
    spent = {"tokens": _tokens(passes)["all_tokens"] if passes else 0,
             "usd": round(sum(priced), 4) if len(priced) == len(passes) else None}
    c, t = arms[delta["control"]], arms[TREATMENT]
    out: dict = {"from": first, "to": last, "map_passes": len(passes)}
    for name, measure in (("tokens", "all_tokens"), ("usd", "cost_usd")):
        was, got = c[measure]["median"], t[measure]["median"]
        # both zero is a harness that reports no price, and not a map that spared nothing
        unsaid = min(c[measure]["n"], t[measure]["n"]) < ENOUGH or not (was or got)
        spared = None if unsaid else round((was - got) * t["tasks"], 4)
        cost = spent[name]
        out[name] = {"spared": spared, "map_cost": cost,
                     "net": None if spared is None or cost is None else round(spared - cost, 4)}
    return out


# THE KINDS THE DASHBOARD READS, and so the only keys its selector lists (#209). The people store
# keeps its `person` and invitation rows under `_deployment_`, and listing every row's key put that
# "project" in the selector and opened the dashboard on it, showing nothing spent. An allow-list by
# kind, not an exclusion of `_deployment_`, so a future non-project kind stays out too.
#
# `card_transition` is one of them: the autonomy block `cost_dashboard` returns beside these
# numbers reads it (`observability/autonomy.py`), and it is written as cards move, while `job` and
# `agent_run` rows land only when a job ends. Without it a project whose first card is still in
# flight dropped out of the selector though its autonomy block had rows (#374's review).
DASHBOARD_KINDS = ("agent_run", "job", _CARD_TRANSITION)


BOARD, PRODUCT = "board", "product"


def run_kind(run: dict, jobs: dict) -> str:
    """Whether an `agent_run` is BOARD work or the PRODUCT role's (#605) — the one place that
    decides, read by the server's totals and sent on every run for the panel's re-aggregation.

    A ticket that ran as a job (`jobs` holds its `job` record) is board work, whatever its passes
    are called. Otherwise a run is the product role's when its role is (`product_answer`,
    `product_draft`, …) or its ticket is one of the pseudo-tickets that role records under
    (`_product_answer_`, …); anything else is a real card's pass."""
    if str(run.get("ticket")) in jobs:
        return BOARD
    if (str(run.get("role") or "").startswith("product")
            or str(run.get("ticket") or "").startswith("_product")):
        return PRODUCT
    return BOARD


def _product_section(calls: list[dict]) -> dict:
    """The product role's calls, apart from the board's: their count by kind, cost, tokens and the
    average cost of a call. Empty (`calls` 0) for a project whose product role never ran."""
    by_kind: dict[str, dict] = {}
    of_kind: dict[str, list[dict]] = defaultdict(list)
    for r in calls:
        kind = str(r.get("role") or str(r.get("ticket") or "").strip("_") or "unknown")
        of_kind[kind].append(r)
        k = by_kind.setdefault(kind, {"calls": 0, "cost_usd": 0.0, "tokens": 0})
        k["calls"] += 1
        k["cost_usd"] += r.get("cost_usd") or 0.0
        k["tokens"] += int(r.get("input_tokens") or 0) + int(r.get("output_tokens") or 0)
    cost = sum(k["cost_usd"] for k in by_kind.values())
    return {
        "calls": len(calls),
        "by_kind": {k: {**v, **_tokens(of_kind[k]), "cost_usd": round(v["cost_usd"], 4)}
                    for k, v in sorted(by_kind.items())},
        **_tokens(calls),
        "cost_usd": round(cost, 4),
        "tokens": sum(k["tokens"] for k in by_kind.values()),
        "avg_cost_per_call": round(cost / len(calls), 4) if calls else 0.0,
    }


def dashboard(records: list[dict], project: str | None = None, *, only=None) -> dict:
    """The panel's dashboard payload. `projects` lists every key holding a row of a kind the
    dashboard reads (`DASHBOARD_KINDS`, for the selector); everything else is scoped to `project`
    (or the first project if none given). Cost breakdowns come from `agent_run` items
    (model/harness/role + cost); the per-task table joins each ticket's agent_runs
    (cost/turns/models/harnesses) with its `job` record (wall-clock, state). `only` cuts the
    selector to a confinement's projects."""
    projects = sorted({str(r.get("pk") or r.get("project") or "") for r in records
                       if (r.get("pk") or r.get("project"))
                       and r.get("kind") in DASHBOARD_KINDS
                       and (only is None or str(r.get("pk") or r.get("project")) in only)})
    project = project or (projects[0] if projects else "")

    scoped = [r for r in records if str(r.get("pk") or r.get("project") or "") == project]
    runs = [r for r in scoped if r.get("kind") == "agent_run"]
    # THE ENDING ROW (#609) is the job's last word, not an attempt: it carries no wall clock, and
    # taken as the ticket's `job` it would blank the attempt's
    jobs = {str(r.get("ticket")): r for r in scoped
            if r.get("kind") == "job" and not (r.get("extra") or {}).get("ending")}

    kinds = [run_kind(r, jobs) for r in runs]
    board_runs = [r for r, k in zip(runs, kinds, strict=True) if k == BOARD]
    product_runs = [r for r, k in zip(runs, kinds, strict=True) if k == PRODUCT]

    def _sum_by(key: str) -> dict:
        out: dict[str, float] = defaultdict(float)
        for r in runs:
            out[str(r.get(key) or "unknown")] += r.get("cost_usd") or 0.0
        return _round_map(out)

    by_day: dict[str, float] = defaultdict(float)
    for r in runs:
        day = str(r.get("ts") or "")[:10]
        if day:
            by_day[day] += r.get("cost_usd") or 0.0

    # per-ticket rollup (the table). Group runs by ticket; join the job record for time/state.
    per: dict[str, dict] = defaultdict(lambda: {"cost": 0.0, "turns": 0, "models": set(),
                                                "harnesses": set(), "ts": "",
                                                "runs": [],
                                                "calls": 0, "repeats": 0, "refused": 0,
                                                "read": 0})
    for r in board_runs:
        tk = str(r.get("ticket"))
        p = per[tk]
        p["cost"] += r.get("cost_usd") or 0.0
        p["turns"] += int(r.get("num_turns") or 0)
        # tokens were recorded per invocation but never rolled up, so the measure the Knowledge
        # Layer exists to move was invisible on the dashboard that decides its fate
        p["runs"].append(r)
        # WHAT THE PASSES DID, summed across the ticket's invocations. `turns_to_first_edit` is
        # deliberately NOT here: it is a per-pass shape and adding two of them means nothing.
        # `read` counts the passes whose trajectory could be read at all, so a ticket whose
        # harness has no stream reader shows a dash rather than a confident zero.
        if r.get("tool_calls") is not None:
            p["read"] += 1
            p["calls"] += int(r.get("tool_calls") or 0)
            p["repeats"] += int(r.get("repeated_calls") or 0)
            p["refused"] += int(r.get("refused_calls") or 0)
        if r.get("model"):
            p["models"].add(str(r["model"]))
        if r.get("harness"):
            p["harnesses"].add(str(r["harness"]))
        p["ts"] = max(p["ts"], str(r.get("ts") or ""))
    tasks = []
    for tk, p in per.items():
        job = jobs.get(tk, {})
        spent = _tokens(p["runs"])
        tasks.append({
            "ticket": tk,
            "date": (p["ts"] or str(job.get("ts") or ""))[:10],
            "model": ", ".join(sorted(p["models"])) or "—",
            "harness": ", ".join(sorted(p["harnesses"])) or "—",
            "turns": p["turns"],
            **spent,
            "tokens": spent["input_tokens"] + spent["output_tokens"],
            "wall_s": job.get("wall_s"),
            "cost_usd": round(p["cost"], 4),
            # None, not 0, when no pass on this ticket had a readable stream — the panel renders a
            # dash, and an operator ranking tickets by waste is never handed a zero nobody measured.
            "tool_calls": p["calls"] if p["read"] else None,
            "repeated_calls": p["repeats"] if p["read"] else None,
            "refused_calls": p["refused"] if p["read"] else None,
            "state": job.get("state") or "",
            "title": job.get("title") or "",
            "knowledge": job.get("knowledge") or "",  # the A/B arm (ADR-0017)
        })
    tasks.sort(key=lambda t: (t["date"], t["ticket"]), reverse=True)

    total_cost = round(sum((r.get("cost_usd") or 0.0) for r in runs), 4)
    board_cost = round(sum((r.get("cost_usd") or 0.0) for r in board_runs), 4)
    product = _product_section(product_runs)
    walls = [j.get("wall_s") for j in jobs.values() if j.get("wall_s")]
    n = len(per) or len(jobs)
    # raw per-invocation rows so the panel can filter + re-aggregate client-side (instant, no
    # round-trip per filter change). Small (dozens/day).
    runs_out = [{
        "ticket": str(r.get("ticket")), "kind": kind, "ts": str(r.get("ts") or ""),
        "date": str(r.get("ts") or "")[:10], "role": str(r.get("role") or ""),
        "model": str(r.get("model") or ""), "harness": str(r.get("harness") or ""),
        "cost_usd": round(r.get("cost_usd") or 0.0, 4), "turns": int(r.get("num_turns") or 0),
        # a cost nobody reported is not a turn that cost nothing
        "cost_reported": r.get("cost_usd") is not None,
        "input_tokens": int(r.get("input_tokens") or 0),
        "output_tokens": int(r.get("output_tokens") or 0),
        # None where the harness did not say: a reader re-adding these must not count it as zero
        "cache_read_tokens": _opt_int(r.get("cache_read_tokens")),
        "cache_creation_tokens": _opt_int(r.get("cache_creation_tokens")),
        "cache_creation_1h_tokens": _opt_int(r.get("cache_creation_1h_tokens")),
        "read_again": _read_again([r]),
        "served_model": r.get("served_model"), "paid_by": r.get("paid_by"),
        "cache_saved_usd": cache_saving.saved_usd(r),
        # Per invocation these stay None where they were not measured, for the same reason: the
        # client-side re-aggregation must be able to skip them rather than average in zeros.
        "tool_calls": _opt_int(r.get("tool_calls")),
        "repeated_calls": _opt_int(r.get("repeated_calls")),
        "refused_calls": _opt_int(r.get("refused_calls")),
        "turns_to_first_edit": _opt_int(r.get("turns_to_first_edit")),
    } for r, kind in zip(runs, kinds, strict=True)]
    usual, low = cache_share.low_days(runs)
    return {
        "projects": projects,
        "project": project,
        "runs": runs_out,
        "knowledge_ab": _knowledge_ab(tasks, [r for r in runs if r.get("role") == BACKFILL_ROLE]),
        "by_day": {k: round(by_day[k], 4) for k in sorted(by_day)},
        "by_model": _sum_by("model"),
        "by_harness": _sum_by("harness"),
        "by_role": _sum_by("role"),
        # beside the spend maps above, which stay plain numbers: what the cache did, same names
        # a day far below the project's usual share is marked (`cache_share.low_days`)
        "cache_by_day": {day: {**of, "low": day in low} for day, of in
                         _tokens_by(runs, lambda r: str(r.get("ts") or "")[:10]).items()},
        "cache_usual_share": usual,
        "cache_by_model": _tokens_by(runs, lambda r: str(r.get("model") or "unknown")),
        "cache_by_harness": _tokens_by(runs, lambda r: str(r.get("harness") or "unknown")),
        "cache_by_role": _tokens_by(runs, lambda r: str(r.get("role") or "unknown")),
        "cache_saving": _saved_by_project(records, only),
        "tasks": tasks,
        "product": product,
        "totals": {
            # the board's, like `tokens`; the product role's are in `product`
            **_tokens(board_runs),
            "cost_usd": total_cost,
            "board_cost_usd": board_cost,
            "product_cost_usd": product["cost_usd"],
            "tokens": sum(t["tokens"] for t in tasks),
            "tasks": n,
            "avg_cost_per_task": round(board_cost / n, 4) if n else 0.0,
            "avg_wall_s": round(sum(walls) / len(walls), 1) if walls else 0.0,
            "agent_runs": len(runs),
        },
    }


def product_labels(language: str | None) -> dict:
    """The product section's headings, in the project's language (`voice.AUTONOMY`'s `label.*`)."""
    from beeverforge.techlead import voice

    keys = ("board", "product", "product_calls", "product_kind", "product_cost",
            "product_tokens", "product_avg", "per_message", "per_role", "per_product",
            "per_techlead", "per_messages", "per_median", "per_max", "per_unreported")
    return {k: voice.say(voice.AUTONOMY, f"label.{k}", language) for k in keys}


def cost_dashboard(project: str | None = None, table_name: str | None = None, *,
                   language_of=None, control_of=None, only=None) -> dict:
    """The full payload for GET /api/metrics — scan + per-project shape. Always returns a dict.

    AND THE AUTONOMY BLOCK (#85), from the same rows: how many of the project's cards reached
    their merge untouched, the passes they took, why cards parked (`observability/autonomy.py`).
    `language_of(project)` is the project's language, asked once the project is known — the
    dashboard picks the first one when none is named — so the block's sentences arrive in it.
    `control_of(project)` is asked the same way: one ticket in how many runs without the knowledge
    map, 0 when the map's saving is not being measured, None when nobody can say.

    THE SPEND DEGRADES AND THE AUTONOMY SAYS SO. An unreadable store still renders the cost view
    empty, as it always has; the autonomy block does not inherit that: "no card measured yet"
    over a store nobody could read is a claim about the factory nobody checked, so the block
    says the store would not answer instead (`autonomy.unread`)."""
    from beeverforge.observability import lane_history
    from beeverforge.observability.autonomy import autonomy, unread

    failed: Exception | None = None
    try:
        records = scan_all_or_raise(table_name)
    except Exception as exc:  # noqa: BLE001 — the dashboard degrades to empty, never 500s
        log.warning("metrics scan failed for %s: %s", table_name or "the configured sink", exc)
        records, failed = [], exc
    payload = dashboard(records, project=project, only=only)
    chosen = payload["project"]
    language = language_of(chosen) if (language_of is not None and chosen) else None
    payload["product"]["said"] = {"labels": product_labels(language)}
    one_in = control_of(chosen) if (control_of is not None and chosen) else None
    payload["knowledge_ab"].update(control_one_in=one_in,
                                   measuring=None if one_in is None else one_in > 0)
    history_reading = lane_history.reading(chosen or "", language=language)
    payload["autonomy"] = (unread(chosen, failed, language=language, lane_history=history_reading)
                           if failed is not None
                           else autonomy(records, chosen, language=language,
                                         lane_history=history_reading))
    payload["readiness"] = readiness_block(records, chosen, failed=failed)
    return payload


def readiness_block(records: list[dict], project: str, *, failed: Exception | None = None) -> dict:
    """THE DOOR BEFORE THE LANE, MEASURED (ready-before-the-lane §4): the two counters — ESCAPED, a
    run that ended without delivery for a cause the door should have caught, and FALSE HOLDS, a card
    refused, started by an admin's force unchanged and delivered — with their rows, newest first,
    how many verdicts of each kind the doors took, and THE PLANS: how many verified plans were
    recorded, how many were compared with the change their run made, and how many matched it
    (`ready.compared`), with the comparisons, newest first. `read: False` when the store would
    not answer: unknown, never zero."""
    from beeverforge.runtime import ready

    if failed is not None:
        return {"read": False, "escaped": None, "false_holds": None, "held": None,
                "would_have_held": None, "caught": None, "ended_unsaid": None,
                "plans_recorded": None,
                "plans_compared": None, "plans_matched": None, "rows": [], "plans": [],
                "verdicts": {}}
    out = ready.counters_of(records, project)
    verdicts: dict[str, int] = {}
    for r in records:
        if r.get("kind") != ready.KIND or str(r.get("pk") or r.get("project") or "") != project:
            continue
        extra = r.get("extra") or {}
        # `would-not`: taken in shadow — the door would have held the card, and did not
        said = ("ready" if extra.get("ready") else "would-not" if extra.get("shadow") else "not")
        key = f"{extra.get('kind') or ready.REHEARSED}:{said}"
        verdicts[key] = verdicts.get(key, 0) + 1
    return {"read": True, **out, "verdicts": verdicts}
