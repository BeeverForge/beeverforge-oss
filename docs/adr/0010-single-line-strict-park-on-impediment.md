# ADR 0010 — Single-line strict: the queue advances only on a clean merge (park on any impediment)

- **Status:** **Accepted; shipped.** **Partly superseded by
  [ADR-0065](0065-a-card-that-waits-for-a-person-holds-no-place.md):** an impediment still parks the
  job, but a job that waits for a person no longer holds its slot, and a park nobody answers is no
  longer skipped by a clock.
- **Date:** 2026-07-17
- **Supersedes** the part of [ADR-0007](0007-floor-frees-at-merge.md) that let `needs_refinement`
  / `on_hold` **free** the floor. Relates to ADR-0004 (CI-repair pause), ADR-0001 [D-12].

## Context

ADR-0007 made the floor hold until a PR **merges**, so the next ticket builds on a base that
includes the previous one. But it deliberately let the *impediment* outcomes —
`needs_refinement`, `on_hold`, `failed` — **complete and free the floor**, on the reasoning that
a ticket needing human re-scoping shouldn't freeze the whole queue.

That reasoning breaks the dependency guarantee. Observed live (2026-07-17): the operator dropped
a real backlog ticket (#69, "Plan 88.1") whose body had no `## Acceptance Criteria` → the spec
gate returned `needs_refinement` → the workflow completed → the floor freed → the poller would
have picked up the **next** TO-DO ticket. With a batch of dependent tickets in TO-DO, the next one
could start **without** the one before it. The operator had to move everything back to Backlog by
hand to stay safe. Their requirement: *"single line — if a ticket raised any requirement at all
it stays 'paused' waiting for an action, otherwise we overcomplicate this"* — and, on scope, *"you
have to think about EVERY pause scenario"* (the token running out being one).

A `depends_on` field exists on the ticket contract but is **not enforced** anywhere; pickup is
pure board order. Enforcing declared dependencies was the alternative — rejected as more moving
parts than the operator wants.

## Decision

**The queue advances ONLY on a clean merge. Every non-progressing outcome PARKS the job — holding
the floor — until the operator acts.** Because pickup counts RUNNING JobWorkflows, a parked
(still-RUNNING) workflow blocks the next ticket automatically. No `depends_on`: a ticket that
needs attention simply never lets the next one start, so ordering — and therefore dependencies —
is safe by construction.

A parked job exposes an `awaiting_action` query (`{kind, state, note}`); the operator resolves it
from the panel (where "Scan TO-DO" lives) with two actions delivered as a durable signal:

- **▶ Resume** — re-run the job **from the top** (it re-reads the now-fixed ticket). *Restart, not
  continue-from-where-it-stopped*: `run_job` is one coarse activity with no durable mid-point, and
  the impediment is usually fundamental (missing spec, red gate) — a fresh pass is the correct,
  robust behavior.
- **⏭ Skip** — complete the job, free the floor, leave the ticket for its owner (Backlog), or,
  when the job's pull request is still open, in the review column with that pull request left
  for a person (#938).

A forgotten block cannot jam the queue forever: after `impediment_deadline_days` (default 3) the
park auto-**skips**, freeing the floor.

### Every pause scenario is covered (the operator's ask)

The park is reached uniformly for **all** ways a job can stop making progress:

| Scenario | Reaches park as | Behavior |
|---|---|---|
| Spec gate (no objective / **no acceptance criteria** / scope overlap) | `needs_refinement` | park → Resume/Skip |
| Plan too big / SPLIT verdict | `needs_refinement` | park → Resume/Skip |
| Agent stopped, cost ceiling, validations red after repairs, a gate a later repair broke and one more pass did not mend | `on_hold` | park → Resume/Skip |
| e2e couldn't dispatch / didn't finish / RED | `on_hold` | park → Resume/Skip |
| Merge conflict / unmergeable / **PR closed unmerged** / unfixable CI / merge deadline | `on_hold` | park → Resume/Skip |
| CI-repair agent stopped / added a gate suppression | `on_hold` | park → Resume/Skip |
| **Token ran out — auth failed / revoked / expired** | `on_hold` (never auto-retried) | park → Resume/Skip |
| **Token ran out — usage/rate limit (transient)** | `paused` | auto-retries on a 30-min backoff (holds the floor); operator can **Retry-now** or **Skip**; after 48 auto-resumes (~24 h) it escalates to `on_hold` (park) |
| **Job crashed** (activity failed after its retries) | caught → `on_hold` "job errored…" | stop any lingering task, then park → Resume/Skip |

A rate-limit thus self-heals without a click when the cap resets, but the operator is never *stuck*
waiting on it — the panel shows the reason and offers Retry-now / Skip. A genuine crash no longer
silently frees the floor; it stops its Fargate task and parks like any other impediment.

### What is NOT caught

Temporal replay/determinism errors are handled by the SDK at the task level (the task retries; the
workflow does not complete), so they are intentionally not swallowed by the crash-park. Operator
**cancellation** of the workflow still propagates (frees the floor by intent). The prod-approval
gate is unchanged (its own signal/query).

## Consequences

- **Dependency-safe by construction**, with zero dependency bookkeeping: drop a whole batch in
  TO-DO; it runs strictly one-fully-done-at-a-time, and any snag stops the line until you act.
- **The floor can be *held* by a parked job** — that is the point. `available_slots` needs no
  change (a parked workflow stays RUNNING and is counted). The bounded `impediment_deadline_days`
  keeps a forgotten block from jamming the queue forever.
- **Resume re-runs the agent** (cost) — accepted: the ticket was fixed, a fresh pass is correct.
  *Narrowed 2026-09-09 (ADR-0049 slice 3d, PR #94):* except when the hold IS the merge — a
  person answered the merge gate and the forge refused. Nothing about the ticket was wrong
  there, the work is committed on the branch and the pull request is open, so a resume
  re-enters the merge watch and the agent does not run. The mark is a field on the result
  (`merge_refused`), never a reading of the park's prose, and the new command sequence is
  behind `workflow.patched("hold-resumes-into-merge")` so a job parked on the old build
  replays the old path.
- **Panel is the control surface**: the Resume/Skip controls sit where "Scan TO-DO" is; the button
  is hidden whenever the floor is occupied (running or parked). No card-dragging required.
- **Revises ADR-0007**: its floor-holds-until-merge stays; its impediment-frees-the-floor does not.

## Implementation

`JobWorkflow._lifecycle` runs the job in a loop: `_run_job_once` → on `PAUSED` a rate-limit park
(auto-resume on backoff, bounded), on `needs_refinement`/`on_hold` (or a caught crash) an
impediment park via `_wait_operator(kind, result, timeout, default)` — a `workflow.wait_condition`
on the `act_on_impediment` signal, `awaiting_action` exposing the reason. Resume → `continue`
(re-run); skip/deadline → complete. Panel: `POST /api/temporal/act/{project}/{issue}` `{action}`
→ `temporal_view.act_job`. `impediment_deadline_days` on `JobParams` (default 3). Tests cover
park→resume→merge, park→skip, deadline→auto-skip, and crash→stop-task→park.

### Consistency amendment (same day, pre-production audit)

Two divergences between this ADR's table and the code were found and closed:

1. **The CI-repair pause inside the merge watch was a blind `sleep`** — invisible to the panel
   (no `awaiting_action`) and not operator-actionable, while the table promises Retry-now/Skip
   for *every* rate-limit. It now parks via the same `_wait_operator`; a Skip there completes
   directly (`_skipped` flag) instead of re-parking outside.
2. **Skipping a rate-limited job completed with state `paused`** — misleading, since the ticket
   comment says "will resume automatically" and it never would. A rate-limit Skip now completes
   `on_hold` with note "rate-limited — skipped by operator".

Deliberate non-parks (NOT gaps): post-merge outcomes — a failed staging promotion or an elapsed
prod-approval window — complete without parking, because the dependency guarantee is already
satisfied at merge (the next ticket safely builds on a base containing this one). `PAUSED` has no
board column (the card stays "In progress" during a pause); the panel is the source of truth for
parked state.

## Amended 2026-12-09 (lot 3, slice S2; #874)

**"No `depends_on`" no longer stands.** The ordering between cards is now declared and enforced:
ordering across cards is declared (`depends_on`), written when the card is written, and the pickup
never starts a card before its prerequisites are delivered. A card that cannot start for readiness
reasons is returned with the reason and does not hold the floor.

What the code does today, and where this ADR's first reading was wrong:

- `scan_todo` honours `depends_on` since #874: a card waits while a card it depends on is in the
  pickup column or running as a job, on a floor of one slot or of several.
- The product role writes `depends_on` in the fence of every card of a breakdown that builds on a
  card it filed (`IssueDraft.builds_on`), beside the prose `## Waiting on`, which stays for a base
  that was not filed. A card written before that, which declares none, is held on the cards its
  acceptance criteria name (`#N`) — withdrawn on 2026-12-10 (#1025, ADR-0054 amended): a mention is
  not a wait. Such a card is decided once, by the Tech Lead's judgement in the sizing call, when it
  reaches the queue, and a person's `depends_on` decision sticks.
- **A person's decision also outranks the prose `## Waiting on` (2026-12-12).** The queue proposal
  and the board's arithmetic held a card whose `## Waiting on` named a base by a title no card on
  the board carried — after a person had decided the card waits on the card that is that base, by
  number: "#78 now waits on #123, but my list still left it out for a missing card title". The
  mark holds a card only while what it waits for was decided by the breakdown itself (the Tech
  Lead or the product role, written beside the mark); a person's decision is the last word. A title
  is compared as a person reads it — spacing and case aside — and a card with no title carries
  none. A queued card the Tech Lead's queue read could not read is listed by its reference, saying
  what is not known of it, never left out of the queue, the dependencies or the product owner
  role's board.
- A wait on a card closed without delivery, or not found, is reported on the card and never kept:
  the card starts.
- `correct_split` (the `product_correct_split` row) sets and corrects a card's dependencies without
  revising its requirement.

What does not change: a park still holds the floor until the operator acts (the single line above).
The readiness half of the sentence, that a card which cannot start for readiness reasons does not
hold the floor, is carried by ADR-0048's `SKIPPED` park and is the work of slice S1.

## Amended 2026-12-10 — a refinement ends the job; it never parks on the lane

**A run that finds the CARD needs refinement does not park.** Before, every non-progressing outcome
parked and held the floor and the project's lane until a person answered — including the ones whose
cause is the card itself: the run changed nothing, the card is not code, its spec or its size is
the card's own problem (`needs_refinement`). Measured on a deployment: a card whose source material
was not in the repository changed nothing and parked; skipped and queued again unchanged, it ran
again, parked again, and held its project's one lane for hours while five cards waited behind it.
Nothing a person could answer at that park would let the run succeed: the card had to change.

- A `needs_refinement` result with no decision to answer ENDS THE JOB (`JobWorkflow.
  _ends_for_refinement`, patched `refinement-ends-the-job`): the lane frees at once, the card goes
  back to the backlog awaiting refinement through its door (`refused`) with the run's own finding,
  and the product owner takes it to its requester in a needs-action conversation — to the product
  admins when it comes back twice unchanged. The ending is journalled `awaiting_refinement`, which
  is no park an operator answers, and the job's claim is released.
- **A park that is about the RUN stays a park**, exactly as above: a decision mid-run, the review,
  the merge, a check the builder can repair, a rate limit, a crash — and a pass that delivered
  nothing while the run was not lent the product's documents it should have had (the context
  repository could not be read, or the box cannot be lent it): its cause is the operators'
  (`contracts/refinement.py`), it parks `on_hold` with the builder's finding in its payload, and it
  is never sent to the product owner as a card to rewrite.
- **Whose an end is turns on its declared cause** (`RunResult.refinement_cause`,
  `refinement.goes_to_the_product_owner`), never on the note's prose: the card's content and a
  builder that gave no reason end the job; a capability the deployment lacks and a broken
  environment park, whatever state named them.
- A job a former build parked this way is ended once by `end_refinement_parks`, an operator
  command that lists what it did and changes nothing the second time.
- A card whose last run ended without delivering — a refinement, a skip, a stop — is not started
  again by any door while nothing on it changed (ADR-0054, amended 2026-12-10).

## Amended 2026-12-11 — readiness moves before the lane

A card the pre-flight does not verify never takes the lane: the check runs at every start door
before a job exists (ADR-0013 amended), and the job's own pre-flight reads its verdict. Not ready is
routed by cause — the card's content to the product owner with a proposed wording, a capability the
deployment lacks to the operators with the requester told, a true wait to a decision — and nothing
parks. A run that still ends without delivery for a cause the door should have caught is an
ESCAPE: routed by its cause as above, and counted (`ready.escaped`).

## Amended 2026-12-12 — a pull request a person holds says so while cards wait behind it

A job waiting at its merge gate for a person holds its project's lane, as a park does — seen live:
fourteen hours, five cards behind it, until an operator merged it by hand. Its requester was told
once, when the wait began, and the only other telling waited 48 hours and said nothing of the lane.
Now the Tech Lead's round, which sees every gate a person holds, tells the card's requester and the
operators when cards have waited behind it on the lane (`runtime/lanes.behind`, the poller's record)
for `BEEVERFORGE_LANE_HELD_TELL_AFTER_HOURS` (default 4, bounded 1 to 72) counted from the first round
that saw the gate (`events.lanes_held_at_the_gate`): the requester in the conversation they asked in
— how long, how many cards wait and the first three by reference, and the one thing they can do,
accept the change or say what to change — and the operators on the card, with `BEEVERFORGE_LANE_HELD`
in the log. Again every 24 hours while the wait lasts, at most 7 times per wait, the seventh saying
it is the last. A gate with no card behind it is said by the 48-hour telling alone, as before.

## Amended 2026-12-19 — the lane counts the jobs that work (ADR-0065)

The owner of the deployment decided it: what the strict line protected, the order between cards, is
declared since 2026-12-09, and what it cost was lanes held for days by cards nobody was building.
[ADR-0065](0065-a-card-that-waits-for-a-person-holds-no-place.md) replaces two sentences of this
record: "a parked workflow blocks the next ticket" and "the park auto-**skips**, freeing the floor".
The amendment of 2026-12-12 above is kept for a different end: a pull request that waits for a
person holds nobody up by its place any more, so what its requester hears is which cards DEPEND on
it.

## Amended 2026-12-19 — a park holds its lane, and not the other lanes' merges (#1324)

With more than one lane, a job that parks leaves its repository's line to merge (ADR-0064): its lane
stays held as decided here, and the cards on the other lanes go on merging. When it is answered, it
takes a new place at the end of the line.
