"""Local flow harness — run the REAL poller → pre-flight → split loop offline.

The cloud loop (Temporal schedule → PollWorkflow → JobWorkflow → _preflight → split) is slow
and heavy to test against: a big repo, a real board, Fargate spin-ups, 3-minute ticks. This
harness drives the SAME `_do_preflight` / `_do_split` code against an in-memory tracker and a
throwaway tiny git repo, with a SCRIPTED sizer (no LLM) — so a full flow runs in well under a
second. It catches emergent bugs the unit tests miss, like the split CASCADE (pre-flight
re-sizing its own children into ever-smaller tickets): here that shows up instantly as the
ticket count exploding, and `run_flow` flags it.

    from beeverforge.testing.local_flow import run_flow, always_split
    run = run_flow(seed_title="Plan 92 — big bundle", sizer=always_split(4))
    run.print_trace()          # what the poller did, tick by tick
    assert not run.cascaded    # the split-child guard held

Swap `sizer` for your own `(number, title, body) -> verdict-dict` to model any sizing decision.
"""

from __future__ import annotations

import asyncio
import subprocess
import zlib
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from unittest import mock

from beeverforge import gitpin, namespace
from beeverforge.contracts import AcceptanceCriterion, AgentRunResult, JobState, Ticket

# a full run should terminate quickly; blow past this and something is recursing (cascade)
_CASCADE_LIMIT = 40


class InMemoryTracker:
    """A faithful, in-memory TrackerAdapter — no GitHub. Tickets, board columns, and native
    parent/child links all live in dicts, so the split flow runs with zero network."""

    def __init__(self) -> None:
        self._tickets: dict[str, dict] = {}   # bare number -> {title, body, open, column}
        self._links: dict[str, list[str]] = {}  # parent bare -> [child refs '#N']
        self._n = 100
        self.comments: list[tuple[str, str]] = []

    # -- helpers ------------------------------------------------------------------------
    @staticmethod
    def _bare(ref: str) -> str:
        return str(ref).lstrip("#")

    def create(self, title: str, body: str = "", column: str = "Backlog") -> str:
        self._n += 1
        num = str(self._n)
        self._tickets[num] = {"title": title, "body": body, "open": True, "column": column,
                              "labels": [], "delivered": False}
        return f"#{num}"

    def all_open(self) -> list[str]:
        return [n for n, t in self._tickets.items() if t["open"]]

    # -- TrackerAdapter port ------------------------------------------------------------
    def get_ticket(self, ref: str) -> Ticket:
        # WHAT THE CARD WAITS FOR IS READ FROM ITS FRONT MATTER, as a real tracker reads it: a split
        # writes its children's decided waits there (#1025), and a card read without them is asked
        # about its siblings again — a re-sized child (#1147) would be held on a question the split
        # already answered.
        from beeverforge.adapters.tracker.parse import (
            _depends_on,
            _waits_decided,
            front_matter_of,
            parse_ticket_body,
        )

        #
        # …AND HOW A CLOSED CARD WAS CLOSED, as a real row says it (`state`, `state_reason`): a
        # split closes its card as not delivered, and the pickup's waits read that word.
        t = self._tickets[self._bare(ref)]
        fm = front_matter_of(t["body"] or "")
        closed_as = ("" if t["open"] else "completed" if t.get("delivered") else "not_planned")
        parsed = parse_ticket_body(id=f"#{self._bare(ref)}", title=t["title"],
                                   body=t["body"] or "", repo="testbed/app")
        return Ticket(id=f"#{self._bare(ref)}", title=t["title"], repo="testbed/app",
                      objective=t["body"] or "x",
                      acceptance_criteria=parsed.acceptance_criteria
                      or [AcceptanceCriterion(text="c")],
                      labels=list(t.get("labels") or []), raw=t["body"],
                      depends_on=_depends_on(fm, f"#{self._bare(ref)}"),
                      waits_decided=_waits_decided(fm),
                      state="open" if t["open"] else "closed", state_reason=closed_as)

    def set_state(self, ref: str, state: JobState, reason: str | None = None, *,
                  needs_person: bool | None = None) -> bool:
        # `reason` is not written, as on every row (ADR-0055 D6): the comment is the card's door's
        col = {JobState.TODO: "TO-DO"}.get(state, state.value)
        self._tickets[self._bare(ref)]["column"] = col
        return True

    def comment(self, ref: str, body: str) -> None:
        self.comments.append((ref, body))

    def update_body(self, ref: str, body: str) -> None:
        self._tickets[self._bare(ref)]["body"] = body

    def assignees(self, ref: str) -> list[str]:
        return []

    def set_assignees(self, ref: str, logins: list[str]) -> None:
        pass

    def create_ticket(self, *, title: str, body: str) -> str:
        return self.create(title, body, column="Backlog")

    def find_ticket(self, *, title: str) -> str | None:
        for num, t in self._tickets.items():
            if t["open"] and t["title"].strip() == title.strip():
                return f"#{num}"
        return None

    def close_ticket(self, ref: str, reason: str, *, delivered: bool = True) -> None:
        t = self._tickets[self._bare(ref)]
        t["open"], t["column"], t["delivered"] = False, "Done", delivered
        self.comments.append((ref, reason))

    def coded(self, ref: str) -> None:
        """The stubbed coding pipeline's end: the card's change merged, its issue closed as
        delivered — so what waits on it starts at the next scan, as it does on a real board."""
        t = self._tickets[self._bare(ref)]
        t["open"], t["column"], t["delivered"] = False, "Done", True

    def link_child(self, parent_ref: str, child_ref: str) -> None:
        self._links.setdefault(self._bare(parent_ref), [])
        if child_ref not in self._links[self._bare(parent_ref)]:
            self._links[self._bare(parent_ref)].append(child_ref)

    def children_of(self, parent_ref: str) -> list[str]:
        return list(self._links.get(self._bare(parent_ref), []))

    def grandchildren(self) -> list[str]:
        """A parent may have children, and grandchildren only where the project's size rule split
        a child once more (`too_deep` is the invariant then). Returns any ref that is BOTH
        someone's child AND has children of its own; empty for a project with no rule."""
        is_a_child = {self._bare(c) for kids in self._links.values() for c in kids}
        return [f"#{p}" for p, kids in self._links.items() if p in is_a_child and kids]

    def too_deep(self) -> list[str]:
        """The INVARIANT of a project with a size rule: a re-split child has children, its own
        children have none. Returns any card at depth three or more — a split that recursed past
        the one allowed re-size. Must always be empty."""
        is_a_child = {self._bare(c) for kids in self._links.values() for c in kids}
        grand = {self._bare(c) for p, kids in self._links.items() if p in is_a_child
                 for c in kids}
        return [f"#{p}" for p, kids in self._links.items() if p in grand and kids]

    # -- board scan (what the poller's scan_todo reads) ---------------------------------
    def items_in_status(self, status: str) -> list[str]:
        return [n for n, t in self._tickets.items() if t["open"] and t["column"] == status]

    def items_in_status_with_labels(self, status: str) -> list[tuple[str, list[str]]]:
        """The same queue with each card's labels, as a board that reads them answers it."""
        return [(n, list(t.get("labels") or [])) for n, t in self._tickets.items()
                if t["open"] and t["column"] == status]

    def add_label(self, ref: str, label: str) -> None:
        held = self._tickets[self._bare(ref)].setdefault("labels", [])
        if label and label not in held:
            held.append(label)

    # -- the board the cards are placed on: this tracker's own, as a local row's is --------
    #
    # THE SPLIT'S CHILDREN ARE PLACED THROUGH THEIR DOOR (ADR-0055, #414), by the board's own
    # write, and a project with no board has nowhere to place a card — so the board this harness
    # scans is the one the door is handed (`activities._board_beside`).
    @property
    def board(self) -> InMemoryTracker:
        return self

    def add_item(self, *, issue_url: str) -> None:
        return None

    def set_status(self, *, issue: str, issue_url: str, state: JobState,
                   needs_person: bool | None = None) -> bool:
        return self.set_state(issue, state)


class _ScriptedSizer:
    """Stands in for ClaudeCodeAdapter. `verdict_fn(number, title, body) -> dict` decides the
    sizing verdict with no LLM — its fenced-JSON form is what the REAL _parse_verdict reads."""

    def __init__(self, tracker: InMemoryTracker, verdict_fn) -> None:
        self._tracker = tracker
        self._verdict_fn = verdict_fn
        self.calls: list[str] = []  # titles the sizer was actually asked to judge
        self.prompts: list[str] = []  # the whole prompt each of those calls was handed

    def ask(self, *, sandbox, workspace, prompt, phase="ask") -> AgentRunResult:
        import json
        import re

        # the sizer's prompt carries the ticket header the fake keys off — every judging role
        # now flows through the one read-only primitive, so the fake reads what it was asked
        m = re.search(r"# Ticket #?(\S+): (.+)", prompt)
        num, title = (m.group(1).lstrip("#"), m.group(2).strip()) if m else ("", "")
        self.calls.append(title)
        self.prompts.append(prompt)
        body = self._tracker._tickets.get(num, {}).get("body", "")
        verdict = self._verdict_fn(num, title, body)
        # THE ONE PRE-FLIGHT CALL ALSO PLANS THE CARD (ready-before-the-lane): a script that says
        # nothing of a plan gets one any tree verifies — each criterion proven by a new test at
        # the repository's root — so the harness measures the sizing it scripts. ONE STEP PER
        # CRITERION THE PLATFORM COUNTS: the card as this board reads it back (`get_ticket`), never
        # a second reading of its body — a child that carries its own criteria (#1148) has more
        # lines under the heading than this board's card has criteria
        if "plan" not in verdict and "missing" not in verdict:
            count = (len(self._tracker.get_ticket(num).acceptance_criteria)
                     if num in self._tracker._tickets else 0) or 1
            verdict = {**verdict, "missing": [], "plan": [
                {"criterion": n, "creates": [f"test_criterion_{n}.py"],
                 "check": f"new test: test_criterion_{n}.py"} for n in range(1, count + 1)]}
        text = "Assessment.\n```json\n" + json.dumps(verdict) + "\n```"
        return AgentRunResult(ok=True, summary=text, raw_output="")


# ---- ready-made sizer scripts ---------------------------------------------------------
def always_split(n: int = 4):
    """A sizer that judges EVERY ticket too large and splits it into n children — the worst
    case for the cascade guard: without the split-child skip this recurses forever."""
    def _fn(number, title, body):
        return {"verdict": "split", "reasons": "bundles several outcomes",
                "children": [{"title": f"part {i + 1}", "objective": "o", "criteria": ["c"]}
                             for i in range(n)]}
    return _fn


def split_once_then_fit(n: int = 4):
    """Split only the seed 'Plan' parent; judge everything else fit — the intended shape."""
    def _fn(number, title, body):
        if "[auto-split of #" in title:  # already a child
            return {"verdict": "fit", "reasons": "one change"}
        return {"verdict": "split", "reasons": "bundles several outcomes",
                "children": [{"title": f"part {i + 1}", "objective": "o", "criteria": ["c"]}
                             for i in range(n)]}
    return _fn


@dataclass
class FlowRun:
    tracker: InMemoryTracker
    trace: list[tuple] = field(default_factory=list)   # (tick, issue, verdict, detail)
    cascaded: bool = False
    sizer_calls: list[str] = field(default_factory=list)
    #: the prompts those calls were handed, and the repository the job's checkout was cloned from
    sizer_prompts: list[str] = field(default_factory=list)
    origin: Path | None = None
    #: the children the split created that were in the queue (TO-DO) the moment it returned
    queued_children: list[str] = field(default_factory=list)
    #: the cards whose split was run a second time (`repeat_splits`), as a retried activity would
    repeated: list[str] = field(default_factory=list)
    #: what the `code` step returned for each card it was run for (`run_flow(code=...)`)
    coded: dict[str, object] = field(default_factory=dict)

    def print_trace(self) -> None:
        print(f"\n=== local flow ({len(self.trace)} ticks) ===")
        for tick, issue, verdict, detail in self.trace:
            print(f"  tick {tick:>2} · #{issue:<4} → {verdict:<8} {detail}")
        open_tickets = self.tracker.all_open()
        print(f"--- open tickets: {len(open_tickets)} {['#'+n for n in open_tickets]}")
        print(f"--- sizer was called {len(self.sizer_calls)} time(s)")
        gk = self.tracker.grandchildren()
        print(f"--- grandchildren (none unless the project's size rule split a child once more): "
              f"{gk or 'none'}")
        deep = self.tracker.too_deep()
        print("--- below the grandchildren (must be none): "
              f"{deep or 'none ✓ — one re-size at most'}")
        if self.cascaded:
            print("  ⚠️  CASCADE DETECTED — ticket count exploded (a child was re-split)")
        else:
            print("  ✓ no cascade — the flow converged")


def _tiny_repo(manifest_extra: str = "", files: dict[str, str] | None = None) -> Path:
    """A throwaway git repo with a valid manifest — what RepoCache.sync clones from.

    `manifest_extra` is YAML appended to the manifest (a project that declares a `docs:` block) and
    `files` are committed beside it, so a project can be one that really declares its rule."""
    d = Path(mkdtemp(prefix="beeverforge-localflow-"))

    def git(*a):
        subprocess.run(["git", *a], cwd=d, check=True, capture_output=True)

    git("init", "-b", "main")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (d / "app.py").write_text("def add(a, b):\n    return a + b\n")
    (d / namespace.DIR).mkdir()
    (d / namespace.MANIFEST).write_text(
        "version: 1\nbase_branch: main\npreflight:\n  enabled: true\n  code_check: true\n"
        + manifest_extra)
    for name, text in (files or {}).items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(text)
    git("add", "-A")
    git("commit", "-m", "init")
    return d


def _the_waits_written(refs: list[str]) -> dict[str, list[tuple[str, dict]]]:
    """For each card of `refs`, the `held_behind` and `hold_lifted` rows its record holds, read
    from the store the harness runs on (the ones of #1323)."""
    from beeverforge.lifecycle import record as card_record

    sink = card_record.keyed_sink()
    ours = {"held_behind", "hold_lifted"}
    return {ref: [(r.event, dict(r.facts)) for r in card_record.read(sink, "testbed", ref).rows
                  if r.event in ours] for ref in refs}


class _NoPullRequests:
    """The forge as this harness has it: no card ever opened a pull request."""

    def pr_for_head(self, head: str, *, repo: str = "") -> str:
        return ""


class _NoJobsRunning:
    """The engine the pickup asks for running jobs: in this harness one card runs at a time, and
    it is done before the next scan, so none is running when the queue is read."""

    async def list_workflows(self, query: str):
        for _ in ():
            yield _


def run_flow(*, seed_title: str, sizer, seed_body: str = "A big bundle of work.",
             max_ticks: int = _CASCADE_LIMIT, manifest_extra: str = "",
             files: dict[str, str] | None = None, repeat_splits: bool = False,
             extra_seeds: list[tuple[str, str]] | None = None,
             code: Callable[[str], object] | None = None,
             registered_repo_path: str | None = None) -> FlowRun:
    """Drive the REAL pre-flight + split loop offline. Seeds one ticket in TO-DO, then, tick by
    tick (single-line: one ticket at a time in board order), runs `_do_preflight`; on `split`
    runs `_do_split`; on `fit`/degraded closes it as delivered (stub: coded); on `unclear` parks
    it. Stops when TO-DO drains, when every card left in it waits on another, or when a cascade is
    detected. Returns the full trace.

    THE QUEUE IS READ AS THE POLLER READS IT: what each card waits for (`depends_on`, the split's
    own order) holds it, through the REAL `_not_while_a_prerequisite_is_open` — so a card started
    ahead of the work it waits for shows up here as the wrong order in the trace.

    `extra_seeds` are more `(title, body)` cards put in TO-DO beside the seed. `code`, when given,
    is the coding pipeline a card sized `fit` goes through, called with its bare number — a test
    hands it the real job runner — and what it returns is kept in `FlowRun.coded`; without it the
    card is stubbed as coded, as before."""
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import PreflightInput, SplitInput

    origin = _tiny_repo(manifest_extra, files)
    tracker = InMemoryTracker()
    sizer_adapter = _ScriptedSizer(tracker, sizer)
    tracker.create(seed_title, seed_body, column="TO-DO")  # the one seed ticket, in TO-DO
    for title, body in extra_seeds or []:
        tracker.create(title, body, column="TO-DO")
    run = FlowRun(tracker=tracker, origin=origin)

    import beeverforge.credentials as bot_mod
    import beeverforge.factory as factory_mod
    from beeverforge.adapters.forge import registry as forge_registry

    # REGISTERED BY THE PATH OF ITS CHECKOUT, as a local project is: the pre-flight reads its own
    # cached clone, and the split reads the project's policy (`split_to_todo`, the switch of the
    # unmeetable-criteria check) from the manifest at this path, as it does on a deployment.
    # `registered_repo_path` is a worker's placeholder, which names no checkout.
    project = Project(name="testbed", repo_path=registered_repo_path or str(origin),
                      tracker=ProviderRef(kind="github", repo="testbed/app"))
    with ExitStack() as st:
        st.enter_context(mock.patch.object(acts, "_tracker_for", lambda p: tracker))
        st.enter_context(mock.patch.object(acts.ProjectRegistry, "get",
                                           lambda self, name: project))
        st.enter_context(mock.patch.object(acts.ProjectRegistry, "list",
                                           lambda self: [project]))
        # THE SEAM THE ACTIVITIES USE. This patched `entrypoint.clone_url`, and when the clone
        # URL became a forge question the patch went inert: the local flow started asking the real
        # registry for a real URL and every split silently produced zero children. A monkeypatch
        # that no longer intercepts anything does not fail — it quietly changes what the test
        # covers, which is how a green suite stops meaning anything.
        st.enter_context(mock.patch.object(forge_registry, "clone_url_for",
                                           lambda project, repo="", *, token=None: str(origin)))
        st.enter_context(mock.patch.object(bot_mod, "forge_token", lambda: None))
        # THE FORGE THE PICKUP ASKS whether a closed part's pull request was merged (#1160): this
        # harness delivers a card by closing its issue (`coded`) and opens no pull request, so it
        # answers that no card ever had one
        st.enter_context(mock.patch.object(acts, "_forge_for", lambda project: _NoPullRequests()))
        st.enter_context(mock.patch.object(factory_mod, "github_app_token_from_env", lambda: None))
        # Patch where the class is DEFINED, not the package re-export: the harness resolver
        # imports it from `agent.claude_code` at call time, so a patch on the re-export would
        # silently miss and this local flow would run the real agent.
        st.enter_context(mock.patch.dict(
            "beeverforge.adapters.agent.registry.HARNESSES",
            {"claude_code": lambda **kw: sizer_adapter}))

        for tick in range(max_ticks):
            todo = tracker.items_in_status("TO-DO")
            if not todo:
                break
            read: dict[str, object] = {ref: tracker.get_ticket(ref) for ref in todo}
            startable = asyncio.run(acts._not_while_a_prerequisite_is_open(
                "testbed", todo, todo, read, tracker=tracker, engine=_NoJobsRunning()))
            if not startable:
                run.trace.append((tick, ",".join(todo), "held", "every card left waits"))
                break
            issue = startable[0]  # single-line strict: the first startable card in board order
            v = acts._do_preflight(PreflightInput(project="testbed", issue=issue))
            if v.degraded:
                tracker.coded(issue)  # degraded → run as-is (stub: coded)
                run.trace.append((tick, issue, "degraded", v.degraded))
            elif v.verdict == "split" and v.children:
                # THE INPUT THE WORKFLOW BUILDS: the verdict's own flag rides into the split
                split = SplitInput(project="testbed", issue=issue, children=v.children,
                                   reasons=v.reasons,
                                   child_criteria_required=v.child_criteria_required)
                try:
                    acts._do_split(split)
                except acts.ApplicationError as refused:
                    if refused.type != "SplitRefused":
                        raise
                    # THE WORKFLOW PARKS A REFUSED SPLIT (NEEDS_REFINEMENT, with the sentence), and
                    # tests/test_temporal_workflow.py proves it; this harness does not decide it. It
                    # records the refusal and stops, so the next tick does not take the card again.
                    run.trace.append((tick, issue, "refused", str(refused)))
                    break
                if repeat_splits:  # the activity retried after it finished: nothing new is made
                    acts._do_split(split)
                    run.repeated.append(issue)
                kids = tracker.children_of(f"#{issue}")
                run.queued_children += [k for k in kids
                                        if tracker._tickets[tracker._bare(k)]["column"] == "TO-DO"]
                run.trace.append((tick, issue, "split", f"→ {', '.join(kids)}"))
            elif v.verdict == "not_ready":
                # HELD WITH ITS REASON, OUT OF THE QUEUE BY PRE-FLIGHT ITSELF (`_return_unready`),
                # never moved here: a held card that stayed in TO-DO is picked again next tick,
                # which this harness then shows as the same card held twice
                run.trace.append((tick, issue, "not_ready", v.reasons))
            elif v.verdict == "unclear":
                tracker.set_state(issue, JobState.NEEDS_REFINEMENT)
                run.trace.append((tick, issue, "unclear", "parked"))
            else:  # fit
                if code is not None:
                    run.coded[issue] = code(issue)
                tracker.coded(issue)  # the card's change is merged, or stubbed as it
                run.trace.append((tick, issue, "fit", "coded" if code else "coded (stub)"))

            if len(tracker._tickets) > _CASCADE_LIMIT:
                run.cascaded = True
                break

    run.sizer_calls = sizer_adapter.calls
    run.sizer_prompts = sizer_adapter.prompts
    return run


# ── the queue: a lane of two, cards that touch the same areas (#1163) ───────────────────────────

class _AlreadyStartedError(Exception):
    """What the engine answers a second start of a running job with — matched, as the real
    `WorkflowAlreadyStartedError` is, by its class name (`start_jobs` reads `AlreadyStarted`)."""


class _EngineWithJobs:
    """The engine, as the poller's tick asks it: the list of running jobs (`available_slots`, the
    lane's own read) and the start of a job (`start_jobs`). A job it was asked to start runs from
    then on, and a second start of it is refused as the real engine refuses it."""

    def __init__(self, running: list[str], launched: list[str]) -> None:
        self.running = running
        self.launched = launched

    async def list_workflows(self, query: str):
        for ref in list(self.running):
            yield type("Job", (), {"id": f"beeverforge-testbed-{ref}"})()

    def get_workflow_handle(self, wf_id: str, run_id: str | None = None):
        """A running job answers the query of its place as a job at work does."""
        class _Handle:
            async def query(self, name: str):
                return {"place": "held", "since": ""} if name == "place" else None

        return _Handle()

    async def start_workflow(self, workflow_type, params, *, id, task_queue,  # noqa: A002
                             **_options):
        if params.issue in self.running:
            raise _AlreadyStartedError(id)
        self.launched.append(id)
        self.running.append(params.issue)


@dataclass
class QueueRun:
    """What `run_queue` saw, tick by tick: the cards each tick started (what `start_jobs`
    answered), the jobs the engine was asked to start, the cards the tick left waiting
    (`lanes.recorded`) and the area each waited on."""
    tracker: InMemoryTracker
    started: list[list[str]] = field(default_factory=list)
    launched: list[list[str]] = field(default_factory=list)
    waiting: list[dict[str, list[str]]] = field(default_factory=list)
    holds: list[dict] = field(default_factory=list)
    #: the number of each card, in the order given
    refs: list[str] = field(default_factory=list)
    #: with `record=True`, after each tick: for each card, the facts of its `held_behind` and
    #: `hold_lifted` rows as `(event, facts)`, read from the deployment's real metrics store
    waits: list[dict[str, list[tuple[str, dict]]]] = field(default_factory=list)


def run_queue(*, cards: list[tuple[str, str]], lane: int = 2,
              manifest_extra: str = "areas:\n  api: ['api/**']\n  web: ['web/**']\n",
              hold_overlap: bool | None = None, scans: int = 3,
              record: bool = False) -> QueueRun:
    """Drive the REAL poller tick over a real project of `lane` places and a real manifest
    declaring its areas, with `cards` (title, body) in TO-DO in that order. Each tick is the
    poller's own sequence of activities (`PollWorkflow.run`): the floor's free slots
    (`available_slots`), the queue (`scan_todo`: the order, the overlap hold, the lane and the
    floor), cut to the free slots, then the start (`start_jobs`), which asks the engine for each
    job. What `start_jobs` answers is what started; its cards leave TO-DO as a job moves them.

    The door before the lane (`ready_to_start`) is not run: it rehearses each card in a box, and
    the cards here are not what this harness proves. After every tick but the first, the OLDEST
    running job ends — its change merged, its card closed as delivered, as `FlowRun`'s stub does —
    so what it held starts at the next tick. Only the forge's answers, the tracker, the engine (its
    list and its start) and the box's proof are doubles: a durable job runs in a box that bounds
    it (`durable_refusal`), and such a box is proven before anything is picked up (ADR-0037 D5) —
    by `beeverforge box prove`, which runs the box and is not what this harness proves.

    `record=True` keeps the cards' record in a real store (sqlite, in the harness's state dir) and
    reads, after each tick, the waits written on it (`QueueRun.waits`) — the serial paths' proof
    (#1323): the second card waits, and starts after the first merges."""
    import os

    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import ScanInput, StartJobsInput

    origin = _tiny_repo(manifest_extra)
    tracker = InMemoryTracker()
    run = QueueRun(tracker=tracker)
    run.refs = [tracker.create(title, body, column="TO-DO").lstrip("#") for title, body in cards]
    extra = {} if hold_overlap is None else {"hold_overlap": hold_overlap}
    project = Project(name="testbed", repo_path=str(origin), lane=lane,
                      tracker=ProviderRef(kind="github", repo="testbed/app"), **extra)
    running: list[str] = []
    launched: list[str] = []
    engine = _EngineWithJobs(running, launched)
    state = TemporaryDirectory(prefix="beeverforge-queue-state-")
    env = {"BEEVERFORGE_STATE_DIR": state.name, "BEEVERFORGE_SANDBOX": "container",
           "BEEVERFORGE_MAX_CONCURRENT_JOBS": "8"}
    if record:
        env["BEEVERFORGE_METRICS_SINK"] = "sqlite"
        env["BEEVERFORGE_METRICS_DB"] = str(Path(state.name) / "metrics.db")

    from beeverforge.runtime import lane_places, lanes

    async def tick() -> list[str]:
        slots = await acts.available_slots()
        issues = await acts.scan_todo(ScanInput(
            project="testbed", board_owner="", board_number="", pickup_status="TO-DO"))
        if slots <= 0 or not issues:
            return []
        return await acts.start_jobs(StartJobsInput(project="testbed", issues=issues[:slots],
                                                    sandbox="container"))

    with ExitStack() as st:
        st.enter_context(state)
        st.enter_context(mock.patch.dict(os.environ, env))
        st.enter_context(mock.patch.object(acts, "_tracker_for", lambda p: tracker))
        st.enter_context(mock.patch.object(acts.ProjectRegistry, "get",
                                           lambda self, name: project))
        st.enter_context(mock.patch.object(acts.ProjectRegistry, "list",
                                           lambda self: [project]))
        st.enter_context(mock.patch("beeverforge.adapters.board.build_board",
                                    lambda *_a, **_kw: tracker))
        st.enter_context(mock.patch("beeverforge.box_prove.gate_reason",
                                    lambda *_a, **_kw: None))  # the box is proven
        st.enter_context(mock.patch.object(acts, "engine_client", lambda: engine))
        st.enter_context(mock.patch.object(acts, "_forge_for", lambda p: _NoPullRequests()))
        for n in range(scans):
            before = len(launched)
            started = asyncio.run(tick())
            for ref in started:
                tracker._tickets[ref]["column"] = "In Progress"  # the job moves its card
            run.started.append(list(started))
            run.launched.append(launched[before:])
            run.waiting.append(lanes.recorded("testbed"))
            run.holds.append(lanes.recorded_overlaps("testbed"))
            if record:
                run.waits.append(_the_waits_written(run.refs))
            if n >= 1 and running:
                ended = running.pop(0)
                tracker.coded(ended)
                # the place its start was given stands for a few minutes, and a test does not wait
                # them out: its job has ended, so it is taken off, as the passing of that time would
                lane_places.give_back(f"beeverforge-testbed-{ended}")
    return run


# ── two lanes: two cards run side by side and merge one at a time (#1324) ───────────────────────

class _WritesOneFile:
    """The builder as this harness has it: each card adds the one file it is about."""

    def __init__(self, changes: dict[str, str]) -> None:
        self.changes = changes

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        path = workspace.path / self.changes[context.ticket.id.lstrip("#")]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{context.ticket.id}\n")
        return AgentRunResult(ok=True, summary=f"added {path.name}", num_turns=1)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return AgentRunResult(ok=True, summary="nothing to repair", num_turns=1)


class _ListsItsJobs:
    """The engine's client, with the one read a test server does not answer: the list of running
    jobs (`available_slots`, the lane's own read). Everything else is the server's own."""

    def __init__(self, client) -> None:
        self.client = client
        self.jobs: dict = {}

    def __getattr__(self, name):
        return getattr(self.client, name)

    async def list_workflows(self, query: str = ""):
        for handle in self.jobs.values():
            if (await handle.describe()).status.name == "RUNNING":
                yield handle

    async def start_workflow(self, workflow_type, *args, **options):
        handle = await self.client.start_workflow(workflow_type, *args, **options)
        if workflow_type == "JobWorkflow" or getattr(workflow_type, "__qualname__", "").startswith(
                "JobWorkflow"):
            self.jobs[options["id"]] = handle
        return handle


@dataclass
class LanesRun:
    """What `run_lanes` saw: the cards the one tick started, how each job ended, the files each run
    of the project's gates found, in order, and the files the base holds at the end."""
    started: list[str] = field(default_factory=list)
    ended: dict[str, JobState] = field(default_factory=dict)
    gates: list[set[str]] = field(default_factory=list)
    base: set[str] = field(default_factory=set)


async def run_lanes(*, cards: list[tuple[str, str]], lane: int = 2) -> LanesRun:
    """Run `cards` (title, the one file it adds) on a real project of `lane` places, from TO-DO to
    the base: the poller's own tick starts them (`available_slots`, `scan_todo`, `start_jobs`), the
    real `JobWorkflow` and `MergeTurnWorkflow` drive them on a test server that skips time, and each
    run and each merge is the real `JobRunner` on real git: a bare origin, a worktree box, the local
    forge, gates that write down the files they found.

    Doubles: the builder (it writes the file), the tracker, the box's proof, and the activities that
    only tell somebody, which are left out: a job goes on without them."""
    import os

    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    from beeverforge.adapters.forge.local import LocalForge
    from beeverforge.adapters.sandbox import WorktreeSandbox
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.loader import load_manifest
    from beeverforge.observability import NullEventSink
    from beeverforge.orchestrator import JobRunner
    from beeverforge.runtime.temporal import TASK_QUEUE
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import ScanInput, StartJobsInput
    from beeverforge.runtime.temporal.merge_turn import MERGE_TURN_ACTIVITIES, MergeTurnWorkflow
    from beeverforge.runtime.temporal.sealing import data_converter
    from beeverforge.runtime.temporal.workflow import JobWorkflow, KnowledgeRefreshWorkflow

    run, tracker = LanesRun(), InMemoryTracker()
    refs = [tracker.create(title, "", column="TO-DO").lstrip("#") for title, _ in cards]
    builder = _WritesOneFile({ref: path for ref, (_, path) in zip(refs, cards, strict=True)})
    with TemporaryDirectory(prefix="beeverforge-lanes-") as tmp:
        state = Path(tmp)
        found = state / "gates.log"
        seed = _tiny_repo("merge_policy: auto\nareas:\n  api: ['api/**']\n  web: ['web/**']\n"
                          # one write for a line: two jobs' gates can run at the same moment
                          f"validate:\n  test: echo $(git ls-files api web) >> {found}\n")
        origin, repo = state / "origin.git", state / "repo"
        for argv in (gitpin.argv(["clone", "-q", "--no-local", "--bare", "--",
                                  str(seed), str(origin)]),
                     gitpin.argv(["clone", "-q", "--no-local", "--", str(origin), str(repo)])):
            subprocess.run(argv, check=True, capture_output=True)
        project = Project(name="testbed", repo_path=str(repo), lane=lane, hold_overlap=False,
                          tracker=ProviderRef(kind="github", repo="testbed/app"))
        forge = LocalForge("testbed", str(origin), db_path=state / "board.db")

        def runner(_view, issue, **_options):
            return JobRunner(tracker=tracker, forge=forge, agent=builder, repo_path=repo,
                             sandbox=WorktreeSandbox(root=state / "boxes" / issue.lstrip("#")),
                             manifest=load_manifest(project, repo_root=repo),
                             events=NullEventSink(), project=project)

        env = await WorkflowEnvironment.start_time_skipping(data_converter=data_converter())
        engine = _ListsItsJobs(env.client)

        async def tick() -> list[str]:
            slots = await acts.available_slots()
            issues = await acts.scan_todo(ScanInput(
                project="testbed", board_owner="", board_number="", pickup_status="TO-DO"))
            return await acts.start_jobs(StartJobsInput(
                project="testbed", issues=issues[:slots], sandbox="container"))

        with ExitStack() as st:
            st.enter_context(mock.patch.dict(os.environ, {
                "BEEVERFORGE_STATE_DIR": str(state), "BEEVERFORGE_SANDBOX": "container",
                "BEEVERFORGE_MAX_CONCURRENT_JOBS": "8"}))
            for name, double in (
                    ("_tracker_for", lambda p: tracker), ("_forge_for", lambda p: forge),
                    ("build_runner", runner), ("engine_client", lambda: engine),
                    ("_resolved_image", lambda *_a, **_kw: "")):
                st.enter_context(mock.patch.object(acts, name, double))
            st.enter_context(mock.patch.object(acts.ProjectRegistry, "get",
                                               lambda self, name: project))
            st.enter_context(mock.patch.object(acts.ProjectRegistry, "list",
                                               lambda self: [project]))
            st.enter_context(mock.patch("beeverforge.adapters.board.build_board",
                                        lambda *_a, **_kw: tracker))
            st.enter_context(mock.patch("beeverforge.box_prove.gate_reason",
                                        lambda *_a, **_kw: None))  # the box is proven
            async with env, Worker(
                    env.client, task_queue=TASK_QUEUE,
                    workflows=[JobWorkflow, MergeTurnWorkflow, KnowledgeRefreshWorkflow],
                    activities=[acts.run_job, acts.settle_conflict, acts.check_pr_status,
                                acts.read_ci_checks, acts.pr_mergeable_state,
                                *MERGE_TURN_ACTIVITIES]):
                run.started = await tick()
                for workflow_id, handle in engine.jobs.items():
                    result = await asyncio.wait_for(handle.result(), 240)
                    run.ended[workflow_id.rsplit("-", 1)[-1]] = JobState(result["state"])
        run.gates = [set(line.split()) for line in found.read_text().splitlines()]
        listed = subprocess.run(["git", "ls-tree", "-r", "--name-only", "main"], cwd=origin,
                                check=True, capture_output=True, text=True).stdout
        run.base = {name for name in listed.split() if name.startswith(("api/", "web/"))}
    return run


# ── the merge watch's forge: a `gh` stand-in, and its CI running a real gate on every push ───────

#: WHAT REAL `gh` ANSWERS, recorded from gh 2.102.0 on 2026-12-18: the fields `gh pr checks
#: --json` accepts (its "Available fields"), and the keys of one entry of `gh pr view --json
#: comments`. A comment carries no `updatedAt`: an edit in place keeps its `createdAt`. The fake
#: answers these and refuses any other field, as `gh` does; `tests/test_a_required_review_check_
#: is_repaired_from_its_findings.py` holds it to a recorded answer.
GH_CHECK_FIELDS = frozenset({"bucket", "completedAt", "description", "event", "link", "name",
                             "startedAt", "state", "workflow"})
GH_COMMENT_FIELDS = frozenset({"author", "authorAssociation", "body", "createdAt", "id",
                               "includesCreatedEdit", "isMinimized", "minimizedReason",
                               "reactionGroups", "url", "viewerDidAuthor"})
#: The `gh pr view --json` fields the fake answers (real `gh` accepts more; none is read here).
GH_VIEW_FIELDS = frozenset({"headRefOid", "headRefName", "comments"})


def _asked(args: list[str]) -> list[str]:
    return args[args.index("--json") + 1].split(",") if "--json" in args else []


class FakeGh:
    """The `gh` CLI as `GitHubForge._gh` meets it, for the reads the merge watch makes: the pull
    request's checks (`--required` or not) and its head commit with its comments, each answered
    with exactly the `--json` fields asked. State is plain attributes a test moves — a push moves
    `head`, a review rewrites `comments` and `checks` — or `on_read`, called before every answer,
    moves for it (`ChecksOnPush`). `calls` is every argument list, so a test can count the reads."""

    def __init__(self, *, head: str, required: tuple[str, ...] = ()) -> None:
        self.head = head
        self.required = set(required)
        self.checks: list[dict] = []
        self.titles: dict[str, str] = {}
        self.comments: list[dict] = []
        self.calls: list[list[str]] = []
        self.unreadable = ""  # a sentence: every read then fails with it
        #: `gh workflow run <file> --repo R -f key=value` and `gh run rerun <id> --repo R` as the
        #: forge was asked, in order, and the sentence a refusal of either says (`gh` exits 1 with
        #: it, e.g. "HTTP 403: …"): "" accepts
        self.dispatched: list[list[str]] = []
        self.refuses_dispatch = ""
        self.on_read: Callable[[], None] | None = None

    def set_check(self, name: str, bucket: str, *, workflow: str = "",
                  description: str = "", title: str = "") -> None:
        """`description` is a commit status's own; `title` is a check run's, which `gh pr checks`
        leaves out (its description is then empty) and the GraphQL rollup answers."""
        run = zlib.crc32(name.encode()) % 10**6
        state = {"pass": "SUCCESS", "fail": "FAILURE", "pending": "PENDING"}.get(bucket,
                                                                               bucket.upper())
        row = {"name": name, "bucket": bucket, "state": state, "description": description,
               "event": "" if not workflow else "pull_request",
               # vendor-url-ok: the shape `gh pr checks` answers, which this fake stands in for
               "link": f"https://github.com/testbed/app/actions/runs/{run}",
               "workflow": workflow, "startedAt": "2026-12-17T10:00:00Z",
               "completedAt": "2026-12-17T10:05:00Z"}
        self.titles[name] = title
        self.checks = [c for c in self.checks if c["name"] != name] + [row]

    def comment(self, body: str, *, login: str = "github-actions") -> None:
        n = len(self.comments)
        self.comments.append({
            "author": {"login": login}, "authorAssociation": "NONE", "body": body,
            "createdAt": f"2026-12-17T10:{n:02d}:00Z", "id": f"IC_fake{n}",
            "includesCreatedEdit": False, "isMinimized": False, "minimizedReason": "",
            "reactionGroups": [],
            # vendor-url-ok: the shape `gh pr view --json comments` answers
            "url": f"https://github.com/testbed/app/pull/1#issuecomment-{n}",
            "viewerDidAuthor": False})

    def __call__(self, args: list[str], timeout: int = 120) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(args))
        if self.on_read is not None:
            self.on_read()
        done = subprocess.CompletedProcess(args, 0, "", "")
        if self.unreadable:
            done.returncode, done.stderr = 1, self.unreadable
            return done
        import json

        if args[:2] in (["workflow", "run"], ["run", "rerun"]):
            self.dispatched.append(list(args))
            if self.refuses_dispatch:
                done.returncode, done.stderr = 1, self.refuses_dispatch
            return done
        if args[:2] == ["api", "graphql"] and "statusCheckRollup" in " ".join(args):
            nodes = [{"name": c["name"], "detailsUrl": c["link"], "title": self.titles[c["name"]],
                      "completedAt": c["completedAt"]} for c in self.checks]
            rollup = {"commit": {"statusCheckRollup": {"contexts": {"nodes": nodes}}}}
            done.stdout = json.dumps(
                {"data": {"repository": {"pullRequest": {"commits": {"nodes": [rollup]}}}}})
            return done
        fields = _asked(args)
        known = GH_CHECK_FIELDS if args[:2] == ["pr", "checks"] else GH_VIEW_FIELDS
        unknown = [f for f in fields if f not in known]
        if unknown:
            done.returncode, done.stderr = 1, f'Unknown JSON field: "{unknown[0]}"'
            return done
        if args[:2] == ["pr", "checks"]:
            rows = [c for c in self.checks
                    if "--required" not in args or c["name"] in self.required]
            if not rows:
                done.returncode, done.stderr = 1, "no checks reported"
            else:
                done.stdout = json.dumps([{f: c[f] for f in fields} for c in rows])
        elif args[:2] == ["pr", "view"]:
            view = {"headRefOid": self.head, "headRefName": "beeverforge/12",
                    "comments": self.comments}
            done.stdout = json.dumps({f: view[f] for f in fields})
        return done


def run_the_gate(root: Path, gate: str) -> int:
    """The gate command, really run in `root` as a subprocess: its exit code."""
    import shlex

    return subprocess.run(shlex.split(gate), cwd=root, capture_output=True).returncode


class ChecksOnPush:
    """THE FORGE'S CI FOR ONE BRANCH, as `FakeGh.on_read`: before every read it looks at the
    branch's tip on `origin` (a real bare repository), and on a tip it has not seen it extracts
    that head's tree, runs `gate` in it as a subprocess, sets `check` to pass or fail, and
    publishes `review(sha, passed)` as the check's comment. `runs` is every `(head, passed)` it
    ran, in order."""

    def __init__(self, gh: FakeGh, *, origin: Path, branch: str, check: str, gate: str,
                 review: Callable[[str, bool], str]) -> None:
        self.gh, self.origin, self.branch = gh, Path(origin), branch
        self.check, self.gate, self.review = check, gate, review
        self.runs: list[tuple[str, bool]] = []

    def __call__(self) -> None:
        tip = subprocess.run(["git", "--git-dir", str(self.origin), "rev-parse", "--verify", "-q",
                              f"refs/heads/{self.branch}"], capture_output=True, text=True
                             ).stdout.strip()
        if not tip or tip == self.gh.head:
            return
        # THE HEAD'S TREE, NOT A CLONE: `git archive` reads the bare repository's own objects and
        # reaches no remote, so the gate runs on exactly the files the tip holds
        tree = subprocess.run(["git", "--git-dir", str(self.origin), "archive", "--format=tar",
                               tip], check=True, capture_output=True).stdout
        with TemporaryDirectory(prefix="checks-on-push-") as where:
            import io
            import tarfile

            with tarfile.open(fileobj=io.BytesIO(tree)) as tar:
                tar.extractall(where, filter="data")
            passed = run_the_gate(Path(where), self.gate) == 0
        self.gh.head = tip
        self.gh.set_check(self.check, "pass" if passed else "fail")
        self.gh.comment(self.review(tip, passed))
        self.runs.append((tip, passed))
