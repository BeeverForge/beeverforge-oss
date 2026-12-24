# ADR 0006 — Bounded review-repair loop (react to a rejection, once)

- **Status:** **Accepted; shipped** (the machine's review-repair loop). Live-log streaming is
  still separate/pending.
- **Date:** 2026-07-16
- **Relates to:** ADR-0004 (CI-aware autonomous repair — the objective-failure analog),
  ADR-0001 [D-5] (independent reviewer) & [D-12] (bounded repair / merge posture), and the
  standing rule *react and fix, don't just block*.

## Context

Today a `rejected` review does **not** loop back to the executor. `should_auto_merge`
(`merge_policy.py`) treats the reviewer's **decision** as a gate: `rejected` → the PR is handed
to a human (posted as `request-changes`, reviewers requested, ticket commented) and parks at
`PR_OPEN`. The **score is not a threshold** — only the decision matters; `approved` and
`approved_with_findings` both auto-merge (findings are non-blocking comments).

> **Amended 2026-09-30 (#447).** The decision word no longer decides alone. The platform checks
> each acceptance criterion's evidence against the gates that actually ran
> (`review/evidence.py`), and the stance is computed from that (`review/verdict.headline`): a
> change whose criteria no gate executed is **not verified** — never auto-merged, whatever the
> review mode, and never announced as approved. `approved` / `approved_with_findings` auto-merge
> only when every criterion passed on a gate that ran; a failed criterion is a rejection even
> under an `approved` word. The repair loop below still reacts to `rejected` only.

> **Amended 2026-12-24 (#965).** One exception to "never auto-merged": a criterion this card
> cannot execute because ANOTHER card builds what it needs. When the review names that card, and
> the platform finds that it exists, is another one, is open and has not started, the criterion is
> written into that card's acceptance criteria and recorded on this one, and it no longer holds the
> merge here (`orchestrator/deferred.py`). It is not counted as verified: the other card verifies
> it. If any of that is not so, or a write fails, the merge waits for a person, who is told why. A
> criterion that could have been executed here and was not still holds it.

The autonomous repair loops we *do* have — the gate/validation loop (Test) and the CI-repair
loop (ADR-0004) — react to **objective** failures (exit codes). The review verdict is
**subjective** (an LLM's judgement), so it was left as a human-escalation, not a repair trigger.

But a rejection is exactly the "a failure happened — react and fix it like a developer would"
situation the standing rule is about. A developer whose review is rejected reads the findings
and fixes them; they don't stop. The platform should be able to do the same — **carefully**.

## Decision

Add a **bounded review-repair loop**, modelled on the CI-repair loop:

1. On a `rejected` review, feed the reviewer's **findings** (severity + `file:line` +
   description — the same structured `ReviewResult`) to the **executor** as the fix input,
   re-run it on the *existing* branch, then run an **independent re-review** (a fresh reviewer
   pass, same context-independence as the first).
2. **Default: exactly 1 attempt** (`review_repair_max_attempts: 1`, per-project, opt-in-tunable).
   The review is subjective, so more than one round risks the executor and reviewer
   **ping-ponging** (the executor tweaking to satisfy a moving target, or superficial
   "fixes"). One honest attempt, then stop.
3. Still `rejected` after that one attempt → **hand to a human**, exactly as today (no worse
   than the current behaviour — the loop only ever *adds* one autonomous fix chance).

> **Amended 2026-12-19 (#1222, #1250).** A review repair that breaks a gate no longer parks at
> once: the executor gets one pass from what the gate printed, counted in `repair_max_attempts`
> with the passes of the build, and the gates run again before the re-review. If a gate is still
> red, or that budget, the cost ceiling or the effort budget is used up, the job parks and the note
> names the gate, the failing tests and why no further pass was made.

> **Amended 2026-12-20 (#1300).** A criterion the review reads as not met earns one builder pass
> with its finding whatever the review mode, not only under `blocking`: the acceptance gate holds
> the merge for it anyway. What is still not met after it opens for the Tech Lead's pass. Advisory
> review of findings that are not criteria still triggers no repair pass.

### Guards (why this won't degrade into ping-pong or gaming)

- **Bounded at 1 by default** — the whole point. The cap is the anti-ping-pong mechanism.
- **React to the *decision*, not the score** — never loop to chase a higher number; only a
  `rejected` verdict triggers a repair. `approved_with_findings` still merges (findings are
  advisory).
- **Only actionable findings** — if a rejection carries no concrete `file:line` findings (just
  a vague verdict), don't repair; escalate — there's nothing precise to fix.
- **Suppression guard still wins** — a repair that silences a gate (`# noqa`, `type: ignore`,
  …) is forced to human review regardless (existing rule, engineering #12).
- **Fresh independent re-review** — the second review is a new context, not the same reviewer
  "grading its own feedback".

## Consequences

- **More tickets clear autonomously** — a rejection with a clear, fixable finding gets one
  real fix attempt instead of always waiting for a human.
- **No new failure mode** — worst case is identical to today (still rejected → human), plus one
  executor run's cost. The 1-attempt cap makes the extra cost predictable.
- **Consistent philosophy** — the same shape everywhere: fail → one bounded autonomous fix →
  escalate only when still stuck. Review joins gates and CI as a signal the loop reacts to.
- **Deliberately conservative** — 1 attempt, decision-only, actionable-findings-only. If real
  usage shows it helps, the cap is already a per-project knob to raise; we do **not** start
  high.

## Implementation sketch (for when it's built)

- Manifest: `review_repair_max_attempts: int = 1` (0 disables — today's behaviour).
- Machine: after `REVIEWING`, if `decision == "rejected"` and attempts remain and findings are
  actionable → `REPAIRING` with the findings as input (reuse the executor-on-existing-branch
  path from CI-repair) → re-validate gates → re-review → re-evaluate `should_auto_merge`.
- Journal a `review_repair` event so the panel shows the extra round (and the live-log work
  makes it visible in real time).
