# The Autonomous Flow — end to end, with timings

**What this document is for:** a single, explainable reference for how a ticket goes
from *"a card on the board"* to *"merged (and optionally released)"* with **no manual
trigger and no IDE**. It covers every stage, every timing, the safety gates, the
resilience behaviour, and the cost — so the system can be explained to anyone.

The north star: **you write the specification, everything else runs itself.** A human
only acts at one point by design — approving a production release — and even that is
optional per project.

---

## 1. The one thing a human does

Put a well-specified issue in the board's **TO-DO** column. That's it.

A "well-specified" issue carries, in its body:

```
---
base_branch: main
---

## Objective
<one clear sentence: what and why>

## Acceptance Criteria
- <verifiable outcome 1>
- <verifiable outcome 2>
```

Everything below happens without anyone watching. The only later human touch is an
optional **production approval** (§5), and you are *notified* when it's needed — you
never have to poll or check.

---

## 2. The end-to-end flow

```mermaid
sequenceDiagram
    autonumber
    participant Board as your board (TO-DO)
    participant Poller as the schedule<br/>(beeverforge-poller)
    participant Job as JobWorkflow<br/>(durable engine)
    participant Task as the box<br/>(ephemeral container)
    participant GH as your forge (PR)
    participant Human as You

    Poller->>Board: scan TO-DO (every 3 min)
    Board-->>Poller: issue #N
    Poller->>Job: start beeverforge-{project}-{N} (idempotent)
    Job->>Job: SPEC gate — objective + criteria?
    Note over Job: bad spec → NEEDS_REFINEMENT<br/>(no task, no cost, you're notified)
    Job->>Task: RunTask (clone → implement → validate → review → PR)
    Task->>GH: open PR
    Task-->>Job: BEEVERFORGE_RESULT_JSON
    Job->>GH: merge (auto if policy=auto, else human)
    Job->>Job: wait-for-merge (durable, poll 2 min for 1 h then 15 min, its ending every minute, ≤14 d)
    opt project declares environments
        Job->>Task: promote to staging (ephemeral task)
        Job->>Human: request prod approval (Telegram push)
        Human-->>Job: approve (signal) within 3 d
        Job->>Task: release to prod (ephemeral task)
    end
```

### Stage by stage

| # | Stage | State | Where it runs | What happens |
|---|---|---|---|---|
| 1 | **Pickup** | `todo` | Temporal Schedule | `beeverforge-poller` scans each project's TO-DO column every **3 min**. Overlap **SKIP** (a tick never starts if the previous is still running). |
| 2 | **Spec gate** | `spec_validation` → `ready` / `needs_refinement` | Worker | Checks the issue has objective + acceptance criteria. **Fails → `needs_refinement`, no box launched, zero cost, you're notified.** This is the guard that keeps junk out. |
| 3 | **Job start** | — | the engine | Deterministic workflow id `beeverforge-{project}-{issue}`. Starting the same issue twice is a **safe no-op** (idempotent). |
| 4 | **Clone** | `preparing` | the box | Ephemeral 2 vCPU / 4 GB ARM64 task starts, clones the repo into an isolated worktree sandbox. ~**<1 min**. |
| 5 | **Plan** | `planning` | the box | **Only with `planner_stage: true`** (default `false`: one agent plans and writes at step 6; size is judged at the door, before the card takes its lane — [configuration](configuration.md)). The read-only **planner** drafts a testable plan; its `SPLIT NEEDED` verdict → `needs_refinement` **before the executor runs** (ADR-0002). |
| 6 | **Implement** | `implementing` | the box | The **executor** implements the card with TDD in the sandbox, following the plan where there is one. Its brief names the project's own test command, and where the project's gates run `pytest` the whole suite is the gate's alone (#1125): a run the executor starts itself has to name its tests (`--tests-for <file or module>` finds those of a changed file), gets no more workers than the gate's command, one run at a time, and is ended after ten minutes (#639). **~5 min** for a small ticket; more for larger work. Bounded by the turn cap (a runaway disjuntor, default 200, `BEEVERFORGE_MAX_TURNS`) and the per-ticket cost ceiling (`max_cost_usd`). |
| 7 | **Validate** | `validating` | the box | Runs the project's own gates: `make lint` / `security` / `type` / `test`. Observed on a small ticket: **~15 s** for lint+security+type. |
| 8 | **Repair** | `repairing` | the box | If validation fails, a **bounded** repair loop (capped by `repair_max_attempts` and the `max_cost_usd` ceiling) — never infinite. After a repair that finishes and changes nothing the gates run once more; still red, no further repair is made. Where the red gate runs `pytest`, each repair is checked first on the tests that failed and the tests of the files it changed; green there, every gate runs in full, once, and that run is the verdict. Past the cost ceiling → `on_hold`. |
| 9 | **Review** | `reviewing` | the box | An automated review pass over the diff; its notes are posted to the PR. A criterion it reads as not met sends the change back for a repair and a new review, also in `advisory`, the default (`review_repair_max_attempts`, default 1; [`review_mode`](pipeline-stations.md#6-review--does-it-actually-solve-the-ticket-correctly-adr-0001-d-5)). (This is a second agent pass, so it adds a few minutes.) |
| 10 | **PR** | `pr_open` | GitHub | Find-or-create the PR (idempotent — re-runs reuse the same PR). On GitHub it carries the milestone of the card's issue, unless it already has one. |
| 11 | **Merge** | `merged` | GitHub | `merge_policy: auto` → **merge on the current base** (ADR-0003): rebase onto the latest base first; if it moved, **re-run every gate** on the rebased result + re-push, then squash-merge. A textual conflict or a failed re-validation → one builder pass, then `on_hold` for a human; it never crashes. **After any pass that pushed to the pull request since its review, the merge is a person's** and the card says so (ADR-0003, amended). Otherwise waits for a human merge. |
| 12 | **Wait-for-merge** | `pr_open` | Temporal | Durable poll of merge status every **2 min** for the first hour, then every **15 min** (`workflow.py`: `_CI_POLL`, `_CI_FAST_WINDOW`, `_CI_SLOW_POLL`). The hour **starts again** when something makes the pull request move soon: a pass pushed a new head, a merge was ordered (by a person or by the policy), the branch was updated. Whether the pull request was **completed or abandoned** is asked on its own, **every minute**, for as long as the job waits — in this watch or parked — so an ending on the forge needs no command here; an approval is not an ending, and a forge that cannot be read is said on the wait and asked again. Bounded by **`merge_deadline_days` = 14**. Not merged in time → `on_hold`. |
| 12b | **Knowledge refresh** | (no state — post-merge) | Worker | Only when the project sets `knowledge_map: true` (ADR-0017) AND has a context repository declared (`product.docs_repo`) — otherwise a no-op (`"no-context"`). Regenerates the module map from the base branch's new state and publishes one commit into the context repository's `.okf/repos/<source>/`. Started at the merge and run **on its own**: the job does not wait for it, so the lane is free at the next pickup. Bounded (**35 min**), tried again twice when it fails, and then said once to the operators — a merged ticket is never held or failed by it. Writes nothing when no source changed. |
| 12c | **Deploy watch** | (no state — post-merge) | Worker | Only when the project declares `post_merge_deploy:`. Follows YOUR deploy workflow's run on the merge commit and reports success/failure/timeout. It never gates: the ticket is already done. |
| 13 | **Promote** | `staging_deploying` / `staging_verifying` | Worker | Only if the manifest declares `environments:`. **The platform does not deploy** — your pipeline does, with your secrets. Each stage of `promote:` before the last is OBSERVED: the deployment status of its `deploy_ref`, then a probe of its `health_url`. A deploy still `pending` is waited for (up to 20 min for the whole walk) and then holds the stage as *not reached* — it is never a reached stage. A stage counts as reached only on an observation — a green deploy of this ref, or a `health_url` that answered healthy: a deploy nothing recorded (`unknown`) goes to the `health_url`, and with none the stage is held as *not reached* (#518). On a project with no CI (`ci: none`), where nothing reads a deploy, every stage of the chain must declare a `health_url` or the manifest is refused when it loads. A stage with neither `deploy_ref` nor `health_url`, and environments the chain does not walk at all (no `promote:`, and neither `staging` nor `prod`), are refused when the manifest loads (#501). |
| 14 | **Prod approval** | `awaiting_prod_approval` | Human | **The only mandatory human gate** (and only when prod is configured). You get a Telegram push; approve within **`approval_deadline_days` = 3**. |
| 15 | **Release prod** | `prod_releasing` / `prod_verifying` | Worker | On approval the platform creates the tag `<prod_tag_prefix><version>` on the base branch — your pipeline releases from it — and then observes production the same way as any other stage. |
| 16 | **Done** | `done` | — | Written by the promotion tail. **A project that declares no `environments:` reaches it at the merge instead** (step 11/12), with a ticket comment saying that the factory is not watching any deploy — see [ONBOARDING §13](ONBOARDING.md). |

> **Small-ticket wall-clock (observed on a real ticket, #207):** pickup latency
> (≤3 min) + clone (~1 min) + implement (~5 min) + validate incl. tests+migrations
> (~2–4 min) + review pass (~5–10 min, it's a second agent pass) + PR + merge. Ballpark
> **~15–25 min** from card-in-TO-DO to merged, for a small change. The review pass is the
> biggest single chunk after implement. Larger tickets scale with implement/review time,
> not the plumbing.

---

## 3. Timing reference (every cadence, deadline and timeout)

| Parameter | Value | Meaning | Where |
|---|---|---|---|
| **Poll cadence** | **3 min** | How often the board is scanned for new TO-DO items | `beeverforge-poller` schedule (`--every-minutes`) |
| Overlap policy | **SKIP** | A poll never overlaps a still-running poll | `schedule.py` |
| **A service that did not answer** | **2, 5, 10, 20 min, then every 30 min** | When the job tries again by itself: the forge, the network, a clone, the model's usage limit. The card is told once | `techlead.next_try` |
| How long it tries | **6 h** of waiting | Then `on_hold`, with the operators and what was tried. A limit that gives its date is waited for, and the 6 h begin there | `TRY_FOR_SECONDS` |
| **Any other stop a second run may not meet** | **once, after 10 min** | A branch in use elsewhere, the run's environment, no known cause, gates still red with the work kept. Then a person is called, with what was tried | `techlead.one_try` |
| **A waiting pull request that conflicts with its base** | **one builder pass** | Both sides kept, the gates run, the new head read; what it leaves is a person's | `_the_base_is_brought_in` |
| **Merge wait poll** | **3 min** | How often merge status is checked while waiting | `_MERGE_POLL` |
| **A stopped card** | **3 days** | How long it waits for a person's answer. They are told once before the end, with the date; then the job ends, the card stays with them and its work is kept | `stopped_days` (the project's, 1 to 18) |
| **Merge deadline** | **14 days** | Max durable wait for the PR to merge → else `on_hold` | `merge_deadline_days` |
| **Prod approval deadline** | **3 days** | When the approver is told once more that the release still waits; it goes on waiting | `approval_deadline_days` |
| Job activity timeout | **4 h** | Hard cap on a single job task | `start_to_close_timeout` |
| Job heartbeat timeout | **120 s** | Worker dead → Temporal re-runs the activity (self-heal) | `heartbeat_timeout` |
| Promotion activity timeout | **40 min** | Cap on a staging/prod deploy task | `start_to_close_timeout` |
| Validation timeout | **30 min** | Cap on each gate of the project. When every red gate only reached it, the card stops with no repair | `timeouts.gate_minutes` in the manifest |

All defaults; each is a one-line change.

---

## 4. Resilience — why nothing is lost

Every wait and every side-effect is designed so that a crash, a redeploy, or an expired
credential never loses work:

- **Durable timers.** Every "wait" (rate-limit backoff, merge wait, approval window) is a
  Temporal timer, not a running process. The worker can restart, be redeployed, or crash
  mid-wait — the job **resumes from the exact same point**. Nothing needs to stay open on
  your laptop.
- **A restarted worker.** An install ends the run the worker had in hand. The job goes on by
  itself: the run starts again with the session and the decision it had, and a job that was
  watching its open pull request goes back to it without running the builder, with the repairs it
  had left and the same deadline. Twice in a row, the card parks and names the cause
  (`BEEVERFORGE_JOB_GOES_ON` in the worker's log is the first of the two). A run that finished, a
  watch that ended by itself or one that had lasted an hour ends the row; a repair that finished
  inside a watch does not.
- **Zero cost while waiting.** A paused/waiting job has **no box running** — it's
  just a timer. You pay nothing for a job that's blocked on a rate limit or an approval.
- **Idempotent side-effects.** Re-running an issue reuses the same workflow id, the same
  PR, the same tags (find-or-create + force-push + reconcile). Re-runs are safe by
  construction — no duplicate PRs, no double-releases. A re-run of an issue whose PR is
  already **open** — a self-heal, a resume, a card moved back — runs no agent and leaves the
  branch alone: the open PR is the record that the work was delivered, and the job goes back
  to its merge (#302).
- **Self-heal.** If the worker dies mid-job, the activity stops heart-beating; after
  120 s the engine re-schedules it and the launcher **re-attaches** to the running
  task (or relaunches). Verified live by killing the worker mid-job.
- **The spec gate.** Ill-specified issues stop at `needs_refinement` **before** any
  compute is spent — no task, no cost — and you're told why. (Seen live: several
  under-specified backlog items bounced harmlessly here, no PRs, no spend.)

---

## 5. What a human does — and when you're told

| Situation | Who acts | How you find out |
|---|---|---|
| Normal ticket, `merge_policy: auto` | **Nobody** — it merges itself | — |
| Prod release configured | **You approve** (once) | **Telegram push** when approval is needed |
| Spec too weak | You refine the issue | Notified: `needs_refinement` + reason |
| Rate-limited | **Nobody** — resumes in ≤30 min | (only notified if it exhausts ~24 h → `on_hold`) |
| The forge did not open the pull request of a finished change | **Nobody** while the forge does not answer: the job tries again by itself. Any other refusal: you look, then Resume | Either way the change is on its branch, and Resume only opens the pull request: no agent, gate or review runs again |
| The base moved before the merge, and the gates fail on the rebased change | You look, then Resume | The pull request stays open with the commits that were reviewed. Resume rebases again on the base of now and runs the gates again: green merges, red parks again. If somebody pushed to the branch meanwhile, the gates run on what it holds, and its merge is a person's |
| Agent auth expired / real impediment | You rotate a secret / look | Notified: `on_hold` (loud) |

**The system notifies you; you never poll it.** The default posture is: you do nothing
unless a push tells you to.

---

## 6. Cost

**On your own machines the infrastructure cost is zero** — the worker, the boxes and the durable
engine are containers on hardware you already have. The only bill is the coding agent's, and on a
flat subscription that is a *quota*, not money:

| Item | Cost |
|---|---|
| Worker, boxes, engine, panel | **$0** — your own machine |
| Coding agent | **$0 per token** on a flat subscription; the constraint is usage *quota*, which self-pauses and resumes (§3). On a metered API key it is per token, and every pass is metered per ticket |

**If you add a cloud** — an add-on, never required — the shape above becomes a small always-on
task plus one ephemeral task per ticket. On the reference deployment that ships with the
`beeverforge-aws` add-on package (its `infra/`, not a directory of this tree) that measured
**~$15/month fixed and ~1¢ per ticket**: the part that scales with volume is the cheap part, and
the fixed part is small. Those are one provider's prices in one region, quoted so the order of
magnitude is honest, not as a rate card.

---

## 7. Where to watch a job

1. **The panel** — the floor, the job's own pipeline, and everything that needs a human, in one
   place. This is the reference surface; the rest are for digging.
2. **The job's log** — the box's full output, with `BEEVERFORGE_PHASE:` markers, the
   `BEEVERFORGE_EVENT:` journal and a final `BEEVERFORGE_RESULT_JSON:`. Locally the panel's **Logs**
   page reads it straight off disk; with a cloud it is wherever that cloud collects logs.
3. **The durable engine's own UI** → workflow `beeverforge-{project}-{issue}`: every step, retry,
   timer and result.
4. **The issue / pull request**: the state comments and the review the bot posted.

What a human is asked for, and what to do about each, is
[`architecture.md`](architecture.md) §7. Incident response on the reference cloud deployment —
secret expiry, rollback, stop-all — is the `beeverforge-aws` package's own `docs/runbook.md`.
