# ADR 0005 — Post-merge deploy watch (observe & notify, never block)

- **Status:** Accepted; shipped (forge deploy-status reads + the abandoned `DeployWatchWorkflow`
  + JobWorkflow spawn + per-project opt-in). Enabled for a production client (`deploy.yml` → dev).
- **Date:** 2026-07-16
- **Relates to:** ADR-0001 [D-12] (the pipeline deploys; the platform observes), ADR-0004
  (react to CI), the floor model (one job at a time, v1).

## Context

The driven repo deploys **itself**: on push to `main`, its own GitHub Actions `Deploy`
workflow ships to its own dev environment. Until now the platform's involvement ended
at the merge — it never looked at whether that deploy actually succeeded. A broken dev deploy
was invisible to the autonomy loop; you found out by checking the environment or your email.

Two forces shape the fix:

1. **We must know the deploy's outcome.** A merge that ships a broken dev is not "done" in any
   useful sense — someone needs to be told. This is the same resilience rule as ADR-0004:
   don't be blind to a failure downstream of us.
2. **Watching must not cost throughput.** v1 runs **one job at a time** (a single Claude token
   → serialized floor). A deploy takes minutes. If the job stayed alive watching the deploy,
   the floor would sit idle for the whole deploy on every ticket. The user's rule (verbatim):

   > Watch the deploy and notify, but block nothing — once the merge is done, free the floor
   > for the next task.

## Decision

**The merge completes the job. A separate, abandoned durable child watches the deploy.**

- When a job reaches **MERGED** and the project opts in (`post_merge_deploy` in its manifest),
  the JobWorkflow starts a **`DeployWatchWorkflow`** child with
  **`ParentClosePolicy.ABANDON`** and returns immediately. The parent completing **frees the
  floor** for the next ticket at the instant of merge — the watch is not on the critical path.
- The child **durably polls** the project's deploy run **on the merge commit**
  (`forge.deploy_run_status(sha, workflow)`, matched by `headSha` so a later unrelated run
  can't fool it) and, on a terminal outcome, **notifies** via the project's notifier:
  - **success** → `✅ dev deploy success` (info)
  - **failure** → `❌ dev deploy failure` + the run URL (error)
  - **timeout** (deploy stuck past `timeout_minutes`) → `⏱️ dev deploy timeout` (error) — a
    stuck deploy still produces a notification; the watch never hangs.
- The watch **can only notify** — it never merges, gates, or reopens the ticket. Worst case is
  a late or missed notification, never a stuck pipeline.
- **Opt-in per project.** No `post_merge_deploy` in the manifest → no watch is started. The
  framework stays provider-neutral: it observes *a* deploy workflow named in config, and knows
  nothing about what that workflow does.

### Why an abandoned child, not inline polling or an external poller

- **Inline** (the job polls the deploy before completing) would pin the floor for the whole
  deploy — the exact cost we're refusing.
- **An external scheduler** watching deploys is the silent-stall failure mode ADR-0004 already
  rejected: if it isn't running, the watch is silently lost.
- **An abandoned Temporal child** is durable (survives worker restarts), self-contained (its
  own timers, no compute while sleeping), and outlives its parent by design — exactly the
  "fire it and forget, but reliably" shape this needs. It runs on the **same task queue** as
  the parent (inherited), so it needs no separate worker or deployment.

## Consequences

- **Throughput unchanged.** A ticket is done at merge; the next one starts immediately. The
  deploy is watched "for free" on the side.
- **Deploy failures surface.** A red dev deploy now pings the team with the run link, instead
  of being invisible to the loop.
- **Watch ≠ repair (yet).** v1 only *notifies* a failed deploy. Auto-repairing a broken deploy
  (re-run, or open a fix ticket) is a deliberate follow-up — it would reintroduce work onto the
  floor and needs its own budget/gate design. The notification is the honest v1 boundary.
- **One more workflow type** (`DeployWatchWorkflow`) + two activities (`check_deploy_status`,
  `notify_deploy`) registered on the worker; proven against the time-skipping test env
  (success / failure / none→pending→success / timeout, and the JobWorkflow spawn-and-return).

## Implementation status

- **Shipped:** `forge.merge_commit_sha()` + `forge.deploy_run_status()` (GitHub via `gh run
  list --workflow`, matched on `headSha`; unit-tested). `DeployWatchInput`/`DeployStatusInput`/
  `DeployNotifyInput`. The `check_deploy_status` + `notify_deploy` activities. The
  `DeployWatchWorkflow` (durable poll → notify). JobWorkflow `_spawn_deploy_watch` on MERGED
  (abandoned child, best-effort start — a failed start never fails a merged job). Manifest
  `PostMergeDeploy` + `RunResult.post_merge_deploy` carried from the machine. Worker registers
  the new workflow + activities.
- **Enabled:** a production client's `.sdlc/project.yaml` →
  `post_merge_deploy: { workflow: deploy.yml, env: dev, timeout_minutes: 30 }`.
- **Not done (by design):** deploy auto-repair; prod-deploy watch (prod is tag-gated + human-
  approved, a different path).

## Amended 2026-12-11 — a later green deploy that contains the merge delivers the card

A card whose watched deploy failed, or was never seen to finish, waited in Needs Action until a
person moved it, and its note asked "someone who runs the project's pipeline" to check the deploy
and move the card. A later run of the same pipeline that carried the change went unnoticed, and a
business requester was told to check an environment by hand.

- **The platform checks.** For a card its watched deploy holds (`reading.held_by_its_deploy`), the
  platform reads the pipeline's latest runs on the manifest's base branch and asks the forge, for
  each green run, whether the run's commit contains the card's merge commit — ancestry, through
  the forge port's optional `DeployHistoryForge` (`deploy_runs`, `contains`, `deploy_failure`;
  GitHub's compare, Azure Repos' commit diff, git on the local forge). The first that does is the
  proof: the card is delivered through its door (`delivered`, by the platform), the requester is
  told, and the run, its commit and "contains the merge of this card" are on the card and its
  record. A green run that does not contain the merge ends the look; a forge that cannot tell
  delivers nothing.
- **When.** In the Tech Lead's hourly round, in `recheck` on demand (asked first), when the product
  owner role or the Tech Lead is asked about the project (at most every ten minutes), and once for
  all by the operator row `recheck_held`, which lists what it found and did and is idempotent.
- **Held by the record, or by the facts** (amended 2026-12-12: two cards merged before the record
  existed were invisible to it). `recheck_held` also reads every card a needs-action column holds,
  and every card named in `cards` wherever it sits, whose record holds no merge and whose real
  state the facts say is merged (`card_state.of`); its own merged pull request stands for the
  record's merge. The door delivers such a card from the Backlog or the queue only with the proof —
  a later green run's commit that contains its merge (`card._proven`); a person's move never
  carries one.
- **Nobody is asked to verify a deployment.** The card says the change is merged, the deploy is
  being looked at, and the factory delivers it itself. While the deploy keeps failing it is the
  operators' problem: the failing watch tells them once with the failing stage, its link and the
  end of its log (`deploy_failure_detail`); the card's record keeps the run, its link and the stage
  (`facts["deploy"]`), never the raw log. A person's move into Done (#979) still delivers the card,
  and the note names that act for whoever runs the factory only (after `after_merge.OPERATOR`): a
  change can go live by a route no pipeline run shows, and then no later green run will deliver it.
- **What the watch saw, never more.** A deploy never seen to finish is said as that — on the card,
  to the operators (`for_operators(seen=…)`) and on the card's record (`DeployFailureInput.watched`)
  — and is never recorded or told as failed, even when the forge could not be read.
