# ADR 0013 — Pre-flight sizing gate, autonomous split, ticket effort budget, and stuck-recovery

- **Status:** **Accepted; shipped (Phases 1–4). Phase 5 retirement of the in-run gate awaits live catches.**
- **Date:** 2026-07-19
- **Supersedes** the *sizing* role of `max_turns` and (once proven) the in-run plan gate of
  ADR-0002. Relates to ADR-0010 (single-line strict), ADR-0012 (perfect resume / preserve),
  and the dark-factory principle: **humans decide; agents debug.**

## Context — the #37 case study

A production client's **#37 "Plan 92 — Guest-surface security hardening + rate limits"** ran on
the fixed pipeline and exposed a design incoherence end-to-end:

1. The ticket is **two features** (guest-surface hardening AND rate limiting) — it fails
   INVEST on its *text* alone. Nothing looked at that.
2. The sizing gate (ADR-0002) runs **inside the already-paid Fargate task**, *after* clone +
   setup + a planner pass — and it is only the **planner's self-estimate** (`files:`/`steps:`
   lines or a `SPLIT NEEDED` verdict it writes about itself). The planner under-estimated;
   the gate believed it; the executor ran.
3. The executor did **130 actions across ~15 files ($14)** and hit the **120-turn cap** —
   which returned `is_error` + empty result → `ON_HOLD` "agent stopped:" (blank), and the
   ephemeral container died **discarding all of it**. No branch, no PR, nothing to resume.
4. The escalation target was a **human reading code** — which breaks the lights-out essence.

Three separate defects: sizing checked **too late and too credulously**; `max_turns` acting
as a **size limit** when it can only ever be an **anti-runaway backstop**; and a stop path
that **discards work** instead of preserving and continuing (the exact sin ADR-0012 was
built to end, but only wired for rate-limit pauses).

## Decisions

### D1 — Preserve on ANY stop, not just rate-limit pauses

`_preserve_partial` (commit + push branch + session snapshot + opaque `resume_handle`)
extends to **every executor-side stop that leaves work in the tree**: turn-cap stop,
agent-stopped-empty, cost/effort-ceiling holds. A hold that carries a `resume_handle`
becomes a **resumable hold**: the operator's (or recovery's) Resume **continues** the
attempt; a hold without a handle keeps today's fresh-restart semantics (spec refinement
etc.). The handle's presence is the signal — no new state enum, no vendor leakage.

> **Amended 2026-12-19 (#449).** The holds behind a repair pass keep the work too: the cost ceiling
> reached in the gate repairs, a later repair that left a gate red, and a refused agent credential.
> A pass on an open pull request that did not finish pushes nothing: the pull request stays the
> commit its checks and its reviewer read, and the card says so.

### D2 — Pre-flight sizing gate on the WORKER, before any Fargate

A new **preflight** step runs on the long-lived worker (cheap, no task spin-up) before
`run_job` ever launches Fargate. Two layers, both read-only:

- **Text layer (INVEST):** an LLM judges the *ticket text* — one outcome? small?
  independent? estimable? testable acceptance criteria? Catches "hardening + rate limits"
  (= two features) for the cost of one short prompt, with no repo at all.
- **Code layer (reality check):** using the worker's **cached checkout** (D6), a read-only
  sizer role explores the repo and estimates the real blast radius (files/steps) against the
  manifest budget (`max_plan_files`/`max_plan_steps`). Catches "sounds small, touches 15
  files" — the failure the text layer structurally cannot see.

Verdict ∈ `fit` | `split` (with a proposed decomposition) | `unclear` (→ needs_refinement
with questions). **Only a confident, both-layers-agree oversize** triggers a split; doubt
lets the ticket run — the effort budget (D4) is the backstop for gate mistakes. The
existing in-run plan gate **stays during transition** as a second net and is retired once
preflight has caught real oversizes live.

### D3 — Autonomous splitter (`.a`/`.b` nomenclature)

On a `split` verdict the platform **acts, not asks**: it creates child tickets via the
tracker — titled with the plan-suffix convention already in use (`Plan 92a — …`,
`Plan 92b — …`, mirroring the manual #72 → 88.4a/88.4b split) — each with a full INVEST
body (objective, acceptance criteria, out-of-scope, explicit ordering/dependency note),
comments on the original linking the children, and closes the original as an epic.

**Amended (2026-10-17, #624):** the children were built from the sizer's output alone, so every
section of the parent other than its objective and criteria — its Scope, its Context, anything
else its author wrote — was gone once the parent closed. Each child now also carries those
sections, as written and one heading level down, under `## From the parent card (#N)`, bounded by
the tracker row's `body_limit` (`activities.CARD_BODY_LIMIT` for a row that declares none) and cut
with a line linking the parent when they do not fit. The job's brief and the reviewer's prompt
render them (`Ticket.from_parent`). The decision stands; this is what a child's body holds.

**Amended (2026-12-13, #1147):** the depth is no longer always one. A child of a project that
declares a size rule (`docs.size_rule`) is sized again against it; one over the rule is split once
more, into at most three cards, and those grandchildren are never sized (each card says
`Split generation: N`; a child created before this has no generation and counts as spent). A
re-size that wants more cards is held for a person, one that gives no verdict goes to code with a
note. A parent counts as delivered when every child is, and a child split once more when its own
children are. A project with no rule keeps depth one.

**Amended (2026-12-14, #1148):** under a size rule, every child states its upgrade over existing
data, failure paths, real conditions and release note, each or "n/a because ...", and what a child
leaves undone is written into the next one's criteria. A split whose child lacks one is refused
before anything is created and the card is held for a person; the refusal is not retried. A project
with no rule is not asked for them, and its children are written as before.

**Conservative default:** children land in **Backlog + a notification** — the operator
drags them to TO-DO in the order they want (sequencing is a *decision*, so it stays human
by default). A manifest flag (`split_autorun: true`) can later drop the first child
straight into TO-DO for full lights-out. Requires a new `create_ticket` on the
`TrackerAdapter` Protocol (GitHub impl: `gh` issue create + board add + status column).

### D4 — `max_turns` demoted; a ticket-wide EFFORT BUDGET replaces its sizing role

- The per-invocation `max_turns` stops being a size limit: it rises to a loose
  **anti-runaway backstop** (default 200) whose only job is "the agent is spinning".
  Hitting it is no longer a bare hold — it flows into D5 recovery, with D1 preservation.
- A new **cumulative effort budget per ticket** (`effort_budget_turns`, manifest, default
  ~400) sums turns across executor + repairs + recoveries + resumes (turn counts come from
  the result envelope's `num_turns`; the workflow carries the running total across
  attempts). Breaching it is the real "this ticket is consuming too much" signal →
  preserve + hold with an explicit reason ("effort budget exhausted after N turns /
  M recoveries — the preflight gate under-sized this; split the remainder"). On
  subscriptions cost-USD is notional, so *turns* are the honest effort currency.

### D5 — Stuck → autonomous RECOVERY, humans only for decisions

When the executor stops without finishing (turn-cap, empty stop) the job does **not** go
to a human. Bounded recovery ladder, all inside the effort budget:

1. **Attempt 1 — continue:** resume the same session (`resume_handle`) with a "you were
   cut off — continue and finish" brief. Cheapest; the in-flight reasoning survives.
2. **Attempt 2 — fresh recovery agent:** a new `recovery` role with clean context: the
   diff so far, the last N actions, the failure shape — instructed to *assess, then finish
   or simplify* (it may cut scope to reach a mergeable state, noting what it cut).
3. **Exhausted → resumable hold (D1)** whose message is **decision-shaped** ("finished 80%,
   preserved on branch `sdlc/37`; remaining: X — split remainder or raise budget?") — never
   "go read the code".

Recovery reuses the existing repair-loop shape (CI-repair / review-repair / suppression-
repair) — same bounded-attempts pattern, one new role file. `recovery_max_attempts`
(manifest, default 2, 0 disables).

### D6 — Worker repo cache (clone once, sync per use)

The worker keeps **one cached checkout per project** for read-only work (preflight's code
layer): clone on first touch, then `git fetch origin <base> && git reset --hard
origin/<base> && git clean -fdx` per use (reset, never pull — a cache must be identical to
base, not merged into). Corrupt cache → delete + reclone; reclone fails → **skip the code
layer** and gate on text alone (degrade, never block). Worker restarts (deploys) simply
re-clone on first touch — acceptable; no EFS until proven needed. The **executor's fresh
isolated clone in Fargate is unchanged** — the cache is only ever read.

**Amended (2026-10-19, #747):** the cache is not only read. On the worktree box a project
registered by clone URL is prepared from the cache's served checkout, and the box runs `git
worktree add` in it, so a running job's admin directory, branch and objects live in the served
`.git`; a sync that swapped the served tree for a fresh snapshot left the job's worktree pointing
at nothing (`fatal: not a git repository`, exit 128) and its push failed. The box now marks the
worktree it adds, and a sync keeps the served tree as it is while a marked worktree stands on disk,
for at most a day, logging `BEEVERFORGE_CACHE_HELD`. The decision stands; this is what a sync
respects.

**Amended (#92):** a product turn marks the worktrees of its views the same way, when it composes
them, and takes the marks back when it ends, well or not. Each turn writes a marker of its own
(`beeverforge-job.turn-<holder>`) beside the job's, so two turns over the same views each hold the
tree until their own end, and a sync keeps it while any marker is live. A turn's marker lasts 30
minutes when nothing removes it, twice the longest a product turn runs, so a source's refresh waits
for the turns standing on it, and for half an hour at most behind a turn nobody released, never the
day a job's marker lasts.

**Amended (2026-12-19, #93):** each hold above ends, and the holds of overlapping jobs together did
not: with two jobs running at once and more waiting, the served tree, and the manifest and the
sizing read from it, stayed at the commit it had when the work began. Measured with 40 jobs of 10 to
60 minutes waiting (`tools/measure_how_long_a_key_is_held.py`: virtual time, the real cache and
worktree box), the oldest tree a new job was handed was behind the base by:

| jobs at once | one served place | two served places |
|---|---|---|
| 2 | 587 min | 0 min |
| 3 | 375 min | 25 min |
| 8 | 125 min | 31 min |

With one place the figure grows with the queue. So a key now has a second place,
`<root>/.beside/<key>`, published and answered when jobs stand on the first. With jobs on both, new
ones all go to the newer, so the other is free as soon as the jobs already on it end: a tree is
behind for at most as long as the longest of those runs, or, behind a job that died without
removing its worktree, for the day its marker lasts. The second place is made the first time a key
is overlapped on, costs directory entries and no second copy of the files, and stays. The sparse
cache of the product's sources keeps one place: a product turn's hold is minutes.

### D8 — A degraded gate must be LOUD (live lesson from #37)

The gate is degrade-safe by design (D7-1) — any failure runs the ticket as before. But the
first live run exposed the flip side: **the worker ran the sizer's agent with no credential**
(the worker task-def carried the Temporal + bot-key secrets but not the agent token pool — the
worker never ran the agent before this ADR), so every pre-flight silently DEGRADED to `fit` and
`#37` ran unsized. Degrade-safe hid a broken gate.

Fix, two parts: (1) the worker task-def now injects the same agent credentials as the sandbox
(`CLAUDE_CODE_OAUTH_TOKEN` + `SDLC_AGENT_TOKENS` from SSM) and the planner model, and its
execution role can read those params. (2) **A FAILURE to size is no longer silent:** an
error-degrade (missing token, clone/sizer error, unparseable verdict) posts a ⚠️ warning
*comment on the ticket* ("pre-flight sizing did not run (<reason>) — this ticket proceeds
UNSIZED") and logs it; only *intentional* skips (`enabled: false`, e2e tickets) stay quiet.
So a broken gate is always visible, never a silent "ran as fit." General rule: degrade-safe
must be paired with degrade-VISIBLE, or a broken safety net looks identical to a working one.

**Amended 2026-12-19 (#247): a harness that cannot run is said once, where an operator looks.** A
failed pass used to be parsed as an answer, so an unsupported model read "unparseable verdict" on
every card and nothing said the gate was off. A pass that failed without a pause reason now degrades
as `harness failed: <first line of the error>`, and is never parsed. One failed pass does not show
that the harness is broken (the turn cap fails one card), so the pre-flight then asks the same
harness one word, as `box prove` does. Only when that fails too is the impediment
`harness-cannot-run` filed for the project (`ops/impediment.py`); the next sizing that succeeds
closes it.

### D7 — Implementation invariants (binding for the implementer)

1. **Degrade-safe everywhere:** preflight activity error → log + run the ticket anyway
   (today's path); splitter error → needs_refinement with the reason; cache error →
   text-only verdict; recovery error → next rung of the ladder. **No new step may become a
   new way to block the pipeline.**
2. **Agnostic:** sizer/recovery are roles behind `CodingAgentAdapter`; the core sees
   verdicts and opaque handles, never vendor specifics. The preflight verdict is a plain
   Pydantic model.
3. **Single-line strict (ADR-0010) preserved:** a split completes the epic's workflow only
   after children exist + the original is closed/commented — the floor frees deliberately,
   never silently. Every non-progressing outcome still parks.
4. **Never discard work:** preservation (D1) runs before ANY terminal report.
   *Amended 2026-12-19 (#952):* what the gates and the review found is work too. When the forge
   does not open the pull request of a finished change, the hold carries them with the commit they
   read, and Resume opens the pull request and runs nothing again, while the branch and the card
   are still what was reviewed and nobody who may instruct the run has said anything since.
5. **Temporal determinism:** all LLM/git/API work in activities; the workflow only routes
   on returned values. Turn totals accumulate as workflow-local state from activity results.
6. **Bounded:** every loop has a cap; the effort budget caps the sum of all of them.
7. **Secrets:** the worker's agent invocations use the same pool/scrub machinery as the
   sandbox (`SDLC_AGENT_TOKENS` never reaches child processes; only the active token env).

---

## Implementation plan (phased — each phase ships alone, tested, deployable)

> Verified starting facts: `TrackerAdapter` has **no** `create_ticket`;
> `docker/worker.Dockerfile` has git+gh but **no node/claude CLI** (the base sandbox image
> pins `@anthropic-ai/claude-code@2.1.219`); the in-run plan gate reads the planner's
> self-reported `files:/steps:`; turn counts are available as `num_turns` in the CLI's
> result envelope (already parsed file: `claude_code.py::_parse_stream`).

### Phase 1 — Preserve-on-any-stop (stop the bleeding first)
*Small, uses existing ADR-0012 machinery, kills the "#37 lost $14" failure mode.*

- `machine.py`: on executor `not ok` with work in tree (diff non-empty) and on
  cost/effort-ceiling holds → call `_preserve_partial` before `_hold`; carry the returned
  handle on the hold's `RunResult.resume_handle`.
- `workflow.py::_lifecycle`: impediment Resume threads `result.resume_handle` when present
  (resumable hold) instead of always clearing it; absent → today's fresh restart.
- `claude_code.py`: (already shipped) turn-cap stops surface a readable reason.
- **Tests:** stop-with-partial pushes the branch + carries the handle; resume continues
  (worktree restored + handle to agent); spec-refinement hold still restarts fresh.
- **Risk:** pushing a broken tree — acceptable: it's a work branch, CI/gates rerun on
  resume; never merged un-validated.

### Phase 2 — Worker repo cache + pre-flight gate (text + code)
- New `sdlc/runtime/repo_cache.py` (`RepoCache.sync(project) -> Path`) with the D6
  semantics + a lock per project (two pollers must not fetch concurrently).
- `docker/worker.Dockerfile`: add nodejs/npm + the **same pinned** claude CLI as the base
  image (worker now runs read-only agent calls).
- New role `sdlc/org_defaults/roles/sizer.md`: INVEST text judgment + (when a checkout is
  provided) read-only blast-radius estimate; output a strict structured verdict
  (`verdict: fit|split|unclear`, `estimated_files`, `children:[{title,objective,criteria}]`,
  `reasons`). Parsing must tolerate prose around the block (regex the fenced YAML/JSON).
- `io.py`: `PreflightInput{project,issue}` / `PreflightVerdict` models.
  `activities.py`: `preflight_check` (worker-side; RepoCache + sizer via the existing
  adapter on a `WorktreeSandbox` over the cache — read-only tools only).
- `workflow.py`: call `preflight_check` before the first `run_job` **only** (never on
  resumes/repairs); route: `fit` → run_job as today; `unclear` → needs_refinement park with
  the questions; `split` → Phase 3 activity (until Phase 3 lands: park as needs_refinement
  with the proposed decomposition in the comment — still a strict improvement).
- Manifest: `preflight: {enabled: bool = true, code_check: bool = true}`.
- **Tests:** cache clone-once/reset/corrupt-reclone/fallback; verdict parsing (all three +
  garbage → `fit` with a warning, degrade-safe); workflow routing per verdict; preflight
  activity failure → job runs anyway; no preflight on attempt > 0.
- **Risk:** worker image grows (node) — one-time; gate false-positives — mitigated by
  "confident-only splits" + effort budget as the backstop + `preflight.enabled` kill-switch.

### Phase 3 — Splitter
- `TrackerAdapter.create_ticket(title, body, labels?) -> ref` + GitHub impl (issue create,
  add to board, set column Backlog).
- `activities.py`: `split_ticket` — derive `Plan Na/Nb` titles from the parent's plan
  number, create children with full INVEST bodies + ordering note, comment on + close the
  parent, notify. Idempotent: re-running must not duplicate children (search-first by
  title).
- `workflow.py`: `split` verdict → `split_ticket` → workflow completes (floor frees; the
  panel shows "split into #Xa #Xb" as the final state note).
- Manifest: `split_autorun: bool = false` (reserved; not wired in this phase).
- **Tests:** idempotent creation; parent closed + commented; children in Backlog; failure →
  needs_refinement park (degrade); nomenclature (`92a`, `92b`) derived correctly including
  when the parent title has no `Plan N` (fallback: `#37a`).

### Phase 4 — Effort budget + recovery ladder
- `manifest.py`: `effort_budget_turns: int = 400`, `recovery_max_attempts: int = 2`;
  `SDLC_MAX_TURNS` default raised to 200 (backstop only).
- `claude_code.py`: surface `num_turns` on `AgentRunResult` (agnostic int).
- `machine.py`: accumulate turns across plan/execute/repairs; on executor stop-without-
  finish → recovery ladder (continue-session, then `recovery` role) while under budget;
  budget breach → preserve + resumable hold with the decision-shaped message.
  `workflow.py`: carry the cumulative total across resumes (input field, like
  `resume_handle`).
- New role `sdlc/org_defaults/roles/recovery.md` (assess → finish or simplify; may cut
  scope, must say what it cut; never widen scope).
- **Tests:** turn accounting sums across phases/attempts; ladder order + caps; budget
  breach preserves + holds with reason; recovery disabled (=0) reproduces today's path;
  a recovery that finishes proceeds to validate/PR normally.

### Phase 5 — Retirement + docs + live validation
- After ≥2 live oversize catches by preflight: remove the in-run plan gate (ADR-0002 note),
  and drop `max_turns` mentions as a sizing device everywhere
  (`rotation-and-retention.md`, `operations.md`, role files).
- Live validation checklist: (a) an obvious épico in TO-DO → split to `.a/.b` in Backlog,
  floor freed, no Fargate launched; (b) a fit ticket → preflight `fit` note in the feed,
  normal run; (c) a turn-cap stop → recovery continues and lands the PR; (d) budget breach
  → resumable hold, Resume continues from the preserved branch.

### Immediate actions (independent of the phases)
- Deploy the two pending commits (`2fbca5d` fp tile, `1982105` readable turn-cap reason) —
  held back to not disturb #37's live run, which is now parked.
- **#37 disposition (owner decision):** redo it — the operator skipped it to free the floor;
  re-dropping it into TO-DO makes it the splitter's first live case (the preflight gate will
  judge it `split` and emit Plan 92a/92b autonomously).

## Consequences

- Sizing moves to the **cheapest possible point** (worker, pre-Fargate) and becomes
  two-layered (text + code) instead of one self-estimate inside a paid task.
- `max_turns` stops masquerading as a size policy; effort is governed by a **ticket-wide
  budget** that preserves instead of discarding.
- Humans exit the debug loop: oversize → **split** (autonomous), stuck → **recovery**
  (autonomous); a person is consulted only for *decisions*, keeping the factory dark.
- The worker gains read-only agent duties (node + CLI in its image; repo cache on disk) —
  a deliberate erosion of "worker = pure orchestrator" traded for killing per-ticket
  Fargate spin-up on the cheap path.
- New failure surfaces (cache, splitter, recovery) are all degrade-safe by construction
  (D7-1): their worst case is today's behavior.

## Amended 2026-12-11 — the pre-flight runs BEFORE THE LANE, and it verifies a plan

**The owner's rule.** "A card must never enter the factory needing something from the product owner
or the Tech Lead. For a card written by hand, the pre-flight must catch the need and never get to
execute and 'discover' that it needs refinement." The pre-flight of D2 ran inside the job: the job
had started, and the project's lane was held while it checked. On one project, of 144 cards, 12
stopped for a person — and each was found by a run that had already taken the lane.

- **Every start door asks it before a job exists** (`runtime/ready.py::before_the_lane`): the
  pickup (the poller's `ready_to_start`, between `scan_todo` and `start_jobs`, patched
  `ready-before-the-lane`), the manual scan, a start by name (the panel, `beeverforge act start`,
  the command-line starter), the ask to queue and the attended `beeverforge run`. A card it does not
  verify never takes a lane and never starts a job. The job's own pre-flight (`preflight_check`)
  only reads the verdict its door recorded (`ready.in_the_job`): no model and no checkout while
  the lane is held; a card that changed since is `unverified`, and its job ends `skipped` with no
  pass, the card left in its queue for the next door.
- **The order** (`activities._do_preflight`): a verdict recorded for the card's digest and the
  commits a run would have (the code head, the context commit it is lent) is not judged again;
  else the card's CONTRACT is validated, deterministically (`product/contract.py`, ADR-0054
  amended) — what is missing is routed by cause, and a complete contract that resolves is ready
  with no model asked; else the card is REHEARSED.
- **The rehearsal is ONE call** carrying D2's INVEST question, the waits question (#1025) and a
  PLAN: per criterion, what it reads, what it changes or creates, and the check that proves it — or
  a `missing` item (what is needed, where it looked, who can supply it, its kind). Read only, with
  exactly the builder's reach (the code checkout, the product's documents lent at the commit a run
  would be lent, the requirement's text, and what people said on the card since its last run, as
  the run itself is handed it — amended below) and a small fixed budget (`REHEARSAL_MAX_TURNS`).
- **The platform verifies the plan, it does not trust it** (`runtime/rehearsal.py::verify`): every
  cited input resolves, every changed file exists, every created file has a place a run may write
  (its folder is the card's work — amended below), every check is executable, every criterion is
  planned. An unverifiable citation is a `missing` item. A verified
  plan is recorded with the verdict and handed to the builder as its `## Plan` (`JobRunner.
  _rehearsed_plan`) — at a gate only, see the amendment of 2026-12-12 below; a split child is
  still rehearsed and never split again.
- **D7-1 is reversed for this gate**: a pre-flight that cannot run (a clone that failed, a model
  that is down, a verdict nobody can read) starts NOTHING where the door is a gate (in shadow,
  its default since the amendment below, the card starts unjudged). The card is tried again at the
  next door, and after `ready.TRIES` doors in a row the operators are told
  (`BEEVERFORGE_REHEARSAL_COULD_NOT_RUN`) — and, since the amendment of 2026-12-24 below, the card
  then starts. `preflight.enabled: false` — the operator's own switch —
  and an e2e card are still admitted without a rehearsal, recorded as `not-rehearsed`.
- **A split is taken at the door**, before any job of the card exists (`_do_split`).
- **Nothing the pre-flight finds parks a card**: an `unclear` sizing is the card's content, routed to
  the product owner (ADR-0048 amended). No Needs Action before a job exists.

## Amended 2026-12-11 (second) — measured, and corrected: a new gate starts as a witness

**What was measured.** Before it went live, the door above was replayed on one real project's
history with the real model (`tools/evaluate_readiness.py`): 57 cards, 6 that had stopped for a
person and 51 delivered without a stop. It caught 5 of the 6 and **refused 38 of the 51** — three
quarters of the work the factory had delivered. Read one by one, not one of the 38 was refused for
something the card lacked and a person had to supply: 33 were defects of the verification or rules
wrong in principle, 5 were true observations about cards the builder then delivered by its own
judgement. And four of the five catches were the same defects, catching by accident. The plans
themselves were grounded — of some 1,100 citations that named a file, every one named a file that
was there; what failed verification was labels.

**What was wrong in principle, and what replaces it.**

- **The door asked the wrong question.** It asked "can every criterion be fully planned and proven
  now, as worded?". The builder asks "is there material or a decision I could only invent?" — and
  builds everything else. The door predicts the BUILDER's stop, so the rehearsal judges with the
  builder's bar (`org_defaults/roles/sizer.md`): what does not exist in the code yet is this card's
  work, or another card's (a wait only when NOTHING of the criterion can be built before it);
  only material or a decision no tree holds is `missing`. What it notices below that bar is a
  `notes` line of the step, handed to the builder, holding nothing.
- **What is verified is what can be absent: files.** A section of the requirement and a passage of
  the card are locators inside what the builder is handed whole; a plan that words one
  differently plans nothing that is missing (55 such labels had refused 17 delivered cards). A
  file resolves in whichever tree holds it, whatever word it was cited with. A test, a document
  and a created file need a place a run may write; their folder is the card's work.
- **A criterion about a document is proven by reading** (`read: <path>`, `read: the change`). The
  door had no word for it, the rehearsal used `manual-verify`, and the verification read that as
  "needs a person" (12 delivered cards). `manual-verify` keeps its meaning — a person operates the
  running product — and in a plan with no acceptance on the card it is that question, to the
  requester, in its own words.
- **Blame follows the name** (`rehearsal.verify`, `Verified.routed`). A path that does not hold is
  the CARD's need when the card itself names it, and a person can correct the card. What only the
  plan named is the REHEARSAL's own failure: a misspelled file it reads is dropped from the plan
  and counted; a step that does not hold (it changes a file that is not there, its check names
  nothing the project runs) and a criterion left unplanned leave the card not verified — routed
  as the factory's (the operators told, the requester told that nothing on the card needs to
  change), never to the product owner, and rehearsed again when the text or the trees move. When
  the card ALSO needs something, a person reads only that.
- **The criteria are numbered for the rehearsal as the platform counts them**
  (`AgentContext.number_the_criteria`): a criterion with sub-bullets was one to the reader and
  several to the parser, and "criterion 5" meant different things on each side.
- **A card too large is seen from the repository's decision records**: when a record gives part of
  what the card asks to a separate mechanism, the card asks for more than one outcome (the one
  card the first door missed).

**D9 — the door stands in SHADOW until the operator says `gate`** (`Project.door`,
`ready.mode_of`; the registry, never the manifest). In shadow the door judges every card at every
start and records the verdict it would have given (`Verdict.shadow`), and HOLDS NOTHING for it:
nothing is said on the card, nothing is routed, the card starts, and a door that could not run
starts it unjudged. What stopped a start before this door existed stops it in both modes — what
the card declares against the start check, a split, a card that cannot be sized, a decided wait:
shadow isolates the NEW judgement, it does not switch older ones off.

- *Why a default of shadow.* A replay is a sample of the past with labels written afterwards, and
  the set held two cards whose stopped text was known and whose cause was the card. Recall cannot
  be proven on that; it can only be disproven. And the costs are asymmetric: a false refusal stops
  good work and costs a person's time on most cards, a miss costs one run and frees the lane at
  once (ADR-0010 amended). A default of `gate` would have put the first door, as measured, in front
  of every lane the day it was deployed.
- *What shadow counts that a gate cannot.* At a gate a false hold nobody forces is never seen: a
  person rewords the card until the door lets it by. In shadow every card runs, and the four cells
  are counted whole (`ready.held`, `ready.delivered`, `ready.escaped`): WOULD HAVE HELD (once per
  card and text), of those FALSE HOLDS (delivered) and CAUGHT (ended without delivery for the
  door's kind of cause), and ESCAPED (a card it would have started that ended so). At a gate, HELD
  counts every refusal. On the costs read and the floor, with how the door stands.
- *Promotion is the operator's decision, per project*, read off those counters. A verdict taken in
  shadow is not taken again for the same text and trees, and the day the project says `gate` the
  same verdict holds the card and is routed, with no model asked.

**After the correction**, the same history replayed (one more run of the real model): the two
stopped cards whose cause was the card are caught; the two that had stopped because the builder
could not open the product's documents start (the cause was removed, and the replay counts them
apart as MADE DELIVERABLE); 50 of the 51 delivered cards start. The one refused carries a true
contradiction between two of its own sentences, which the builder had resolved by a decision of
its own. The replay's set, its labels and its per-card reading are the deployment's, never this
repository's; the generic fixture under `tests/fixtures/ready_before_the_lane/` carries one card
per class.

## Amended 2026-12-11 (third) — the rehearsal reads everything the builder is handed

"Exactly the builder's reach" gained two parts the same day, from another line of work, and the
door follows both:

- **What lifted a card's hold reaches the builder** (ADR-0055 amended): what people said on the
  card since its last run ended without delivering is in the builder's brief — since 2026-12-13
  as an instruction only where its author may instruct the card, as context otherwise.
  The door reads it through the function the run reads it through (`endings.instruction_for`),
  hands it to the rehearsal (`rehearsal.ask(said_since=)`, rendered by the same section of the
  brief on every harness), and the role is told that this part of the thread — and no other
  comment — is in the builder's reach. Without it the door was STRICTER than the builder on
  exactly the card a person had just answered: it called missing what the builder would read.
- **A verdict holds for what was said, as for the text and the trees** (`Verdict.instruction`,
  `ready.spoken`): one taken before a person answered is not the verdict of the run that will read
  the answer, and the card is rehearsed again. A refusal that holds is recorded after its routing —
  it may itself be an ending, after which what was said before is no longer handed to the next
  run — so the next door reads the refusal and pays for no second answer to the same card.
- **The pin fixes the requirement, not the library** (ADR-0056 amended): a run is lent the
  documents' head as it starts, so the door's reach is the head — a document filed after the card
  was written resolves — and the requirement is read at the commit the card pins.

## Amended 2026-12-12 — a criterion's kind is taken as given, and the door reads the card after the start check wrote on it

The start check now decides, before a card runs, what proves each criterion — a READING of what the
card delivers or a CHECK something executes (ADR-0054 amended, `contracts/criteria.py`) — and what
the card delivers (ADR-0055 amended), and writes both on the card through its door. The door before
the lane runs the same pre-flight, so the two had to be put in one order.

- **The kind is the card's, and the door takes it as given.** A declared reading names its proof:
  `contract.executable` answers True for it, at writing and at a door, and None for a bare `check`
  (the kind, and no check named: the card is rehearsed, never refused). In `rehearsal.verify` the
  check a plan worded for a criterion that is a reading is not asked to be executable, is never
  `manual-verify` and never missing, and the step handed to the builder says the card's kind. The
  same class as `read:`: a door that asked a document's sentence for something to run refused
  delivered cards. The kinds are read by the rule the start check writes by (`readiness.kinds_of`),
  never decided again: a replay, which writes nothing, and a door that could not write them read
  the answer a written card carries.
- **The order in the pre-flight.** A recorded verdict for the card as it reads; the contract; what
  the card delivers, said on it before the rehearsal is paid for; the rehearsal — told, by the one
  rule that decides it (`delivery.delivery_of`), where a card that delivers documents into the
  product's context repository writes them, or its plan would send the builder to the code
  repository against its own brief; what the card waits for; its criteria's kinds, for a card the
  sizer found fit; then the plan verified and the verdict recorded.
- **The card is read again after each write** (`_read_again`): the writes go through the card's
  door and the card reads differently, so the plan is verified against the card as its run will
  read it and the verdict carries THAT digest — the one the job's own pre-flight compares — and
  what its run is handed of what people said, read again through the function the run reads it
  through. The platform's writes never change a criterion's text: a card whose criteria read
  differently was changed by somebody meanwhile, keeps the verdict of the text that was judged,
  and is judged again at its next door.
- **Shadow switches nothing older off.** A card whose contract the door would have held used to
  start, in shadow, without the sizer's pass: no split, no decision of what it waits for, no kinds.
  It goes on now as every card that starts does, and what the contract found is recorded at the
  end as what the door would have held it for.

## Amended 2026-12-12 — in shadow a plan is measured, never handed

Shadow was agreed as "measure, hold nothing, change nothing", and the door handed a verified plan
to the builder in both modes: a run in shadow was not the run it would have been, and nothing said
whether the plans were any good.

- **The plan leaves the record only at a gate** (`ready.handed`, the one place: the door's answer,
  the pre-flight's, the builder's `## Plan`). In shadow the builder's brief is what it was before
  the door existed.
- **A recorded plan is counted** where every verdict is recorded (`ready.record`), once per card
  and text, in both modes.
- **At the end of the run the plan is compared with the change** (`ready.compared`, called by the
  worker's `run_job` inside its heartbeat): per planned proof — the file a step's check names,
  else the files it creates — present in the change or not. Mechanical, no model. The run's result
  carries the files its change touched (`RunResult.changed_paths`, cut for the payload, with the
  true number in `changed_count`; None is "nothing says", never zero), and a documents delivery is
  its documents. A proof found is present whatever else is unknown; one not found is absent only
  when the change is known whole; otherwise the plan is neither matched nor unmatched, and the log
  says so by name.
- **Three counters** on the costs read and the floor: plans recorded, compared, matched. A
  comparison never costs a job its result.

The alternative — handing the plan in shadow and comparing anyway — measures a builder following
instructions, not a plan: only a builder that never saw the plan says whether the plan was the work.

## Amended 2026-12-24 — a check that cannot run holds a card for three doors, then the card starts (#965)

At a gate, a pre-flight that could not run started nothing, was tried again at every door, and after
`ready.TRIES` doors the operators were told while the card kept waiting. A card whose check was
broken therefore waited on the people who run the factory, for as long as it took them to look: the
wait the door exists to prevent, moved to another desk.

- **After `ready.TRIES` doors in a row the card starts, not checked.** It is recorded as
  `not-rehearsed` with why the check could not run, the log says it by name, and the card carries
  one note, in the project's language, that it started without its check and why.
- **The operators are still told, once.** That the check does not run is theirs to mend, and nobody
  waits for them.
- **What the check would have caught is caught where it was caught before the door existed**: the
  builder stops on a card it cannot build, and such a card goes back to who wrote it.
- **Two things still start nothing**, because neither is the check failing to run: a proof plan
  that cannot be written (a start has nothing to prove against), and a card that waits for another
  whose state could not be read (a card does not start before what it depends on is done).
- Shadow is unchanged: there the card starts unjudged at the first door.
