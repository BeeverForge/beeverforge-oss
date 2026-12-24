# ADR 0007 — The floor frees at merge, not at agent-done (dependency safety)

- **Status:** **Accepted; shipped** (the human-review path now runs the durable wait-for-merge + CI-repair loop). Live-log streaming is still separate/pending. **Partly superseded by [ADR-0010](0010-single-line-strict-park-on-impediment.md):** the "floor holds until merge" decision stands, but the "`needs_refinement`/`on_hold` FREE the floor" part is replaced — those now PARK and hold the floor until the operator resumes/skips (strict single-line). **And by [ADR-0065](0065-a-card-that-waits-for-a-person-holds-no-place.md):** a pull request a person has to merge no longer holds the floor; one the factory merges does.
- **Date:** 2026-07-16
- **Relates to:** the floor-aware pickup (one-at-a-time), ADR-0003 (merge on the current base),
  ADR-0006 (review-repair loop — the mitigation), ADR-0001 [D-12].

## Context

The floor-aware pickup starts at most `max_concurrent_jobs` (default 1) **new** tickets per
tick, counting **RUNNING JobWorkflows**. But a JobWorkflow **completes** the moment it reaches
a terminal state — including `pr_open` on the human-review path (a rejected review, a high-risk
component, or `merge_policy: human`). So the floor frees while that ticket's PR is **still
open and unmerged**, and the next ticket starts off a `main` that does **not** contain it.

Observed live on a production client: #235 (Plan 95.5) was rejected by review → `pr_open`
(handed to human) → the floor freed → #238 (Plan 95.6) started immediately, branching off a
`main` without #235. For a series that builds on itself (the 95.x widget epic — all touching
the same widget area), this is the wrong default: **inter-ticket dependencies are very
common**, and building the next ticket on a base missing the previous one invites rework and
conflicts.

ADR-0003 (rebase onto the current base + re-validate at merge time) is a real safety net — it
prevents *silently* merging a stale/conflicting branch — but it reconciles **text**, not
**intent**: #238 was still planned and implemented against a `main` without #235.

## Decision

**The floor is held until the previous ticket's PR actually MERGES, not just until its agent
work is done.** A ticket that opened a PR keeps the floor occupied (so no new ticket starts)
until that PR merges or is closed. Concretely: the human-review path should **durably wait for
the merge** (like the auto-merge path's `_ci_merge_loop` / the promotion path's
`_wait_for_merge` already do) instead of completing at `pr_open` — so the RUNNING-workflow
count the pickup already uses naturally blocks the next ticket.

- **Applies to** tickets that reached a PR (`pr_open` / awaiting human merge). The workflow
  parks durably (no compute) until merge or the `merge_deadline_days` bound.
- **Does NOT apply to** `needs_refinement` / `on_hold` (no PR, returned to the owner for
  re-scoping) — those free the floor; blocking the whole queue on a ticket that isn't going to
  merge soon would be worse than the dependency risk.

### The stall, and its mitigation

The obvious cost: a ticket **stuck** waiting for a human (e.g. a rejected review) now **stalls
the queue** behind it. That is accepted **because** ADR-0006 (the bounded **review-repair
loop**, 1 attempt) mitigates the most common stall: a rejection with an actionable finding gets
one autonomous fix → re-review → merge → the queue flows again, no human needed. Floor-at-merge
and review-repair are designed together: the first makes the ordering safe for dependencies,
the second keeps it from stalling on the common case.

## Consequences

- **Dependency-safe by default** — the next ticket always builds on a `main` that includes the
  previous one. No planning/testing against a base that's about to change under it.
- **Serial on the *merge* chain**, not just agent execution — matches the intuition that a
  batch dropped in TO-DO is worked "one fully-done at a time, in order".
- **A stuck ticket blocks the queue** — mitigated by ADR-0006, and bounded by
  `merge_deadline_days`; a genuinely stuck PR still needs a human, as today. Operators can
  always re-order the board (move a blocker to Backlog) to unblock.
- **Throughput trade** — accepted: correctness-for-dependencies over max parallel-ish churn.
  The floor is one agent token anyway (v1), so the "lost" throughput is small.

## Implementation sketch (for when it's built)

- Machine/workflow: on the human-review path, instead of returning `pr_open` and completing,
  **park in a durable wait-for-merge** (reuse `_wait_for_merge`) → complete only when merged
  (→ `MERGED` + deploy-watch) or the deadline elapses (→ `on_hold`).
- `available_slots` needs no change if the workflow stays RUNNING until merge (the running
  count already gates pickup). Verify the deploy-watch child still spawns on the eventual merge.
- Pairs with ADR-0006 so a rejected review self-heals instead of parking for a human.

## Amended 2026-12-09 (#1031; #473, #479, #480)

**The lane is where "one at a time" is decided per project, and it is the project's own.** The
floor above counts jobs across every project; #473 added a lane so one project cannot take every
slot and so cards that build on each other do not start together. This amendment changes three
things:

- **The lane is set in the project's own registry entry** (`lane`), else `BEEVERFORGE_JOBS_PER_PROJECT`
  for a deployment that wants one value, else **ONE**. The default used to be no lane, the floor
  alone: a project's cards ran together whenever the floor had room. That was the wrong default for
  the reason this ADR gives, and it is **deliberately changed**. A value of `0` or below is refused
  when the project loads and is never "unlimited"; unlimited is a large number, bounded by the floor.
- **No path starts a card beyond its lane.** The poller, the manual scan and a start by name keep
  to it (the start by name used to read neither the floor nor the lane). A start by name past the
  lane waits and says which card it waits behind; an admin may force it with `force=yes`, which is
  recorded (`BEEVERFORGE_LANE_FORCED`). A forced start does not lift the floor. A parked job holds
  its slot and its lane, as ADR-0010 decides, and the board says so.
- **With a lane above one, only cards that do not depend on each other run together**: `depends_on`
  (lot 3, S2) holds a card while the card it waits on is open, so the lane never starts a
  prerequisite and its dependent side by side.

What does not change: the floor frees at merge, and a park holds the floor.


## Amended 2026-12-10 — the roles are told the lane, and the floor only as the ceiling

**What a live or parked job costs is said as its project's lane.** The product owner role was told
only the floor — "it holds one of this deployment's N job slots" — and asked why nothing moved it
said "the other two slots are free" about a project whose one lane a parked card held. Whatever
describes a live or parked job to the product owner role (`now.md`, `product/model.py`) and to the
Tech Lead (`holds.md`, `techlead/sight.py`) now says, from one place (`runtime/lanes.py::told`):
how many cards the project builds at a time, how many run, which card holds the lane and since when,
the cards waiting behind it, and what frees it (an answer, `resume`, `skip`, or the running card's
own end). The floor is said as the deployment's ceiling, and as full only when it is; no sentence
counts its other slots as room for a project whose lane is full. A card awaiting refinement with the
product owner holds no lane and is said as that.


## Amended 2026-12-18 — a card waits while a running card touches the same areas (#1163)

**With a lane above one, only cards that change different areas run together.** A card whose areas
(#1162) overlap those of a card that runs, or is parked with its pull request open, waits, and the
next card that does not overlap takes the free place; it starts by itself once that pull request is
merged or closed. A card with unknown areas overlaps every card, and a card whose areas cannot be
read never starts beside another card on a guess, and none starts beside it. Both doors that start
cards from the queue, the poller and the panel's "Scan TO-DO now", ask the same hold
(`activities.not_beside_an_overlapping_card`), so neither starts a card the other would hold. A
start by name is not a pick from the queue and is not held for an overlap. A project turns the hold
off with `hold_overlap: false`; it has no effect with a lane of one.


## Amended 2026-12-19 — with more than one lane, the merges have an order (#1324)

**The lane still frees at the merge, and the merges of one repository go one at a time.** A job whose
change is ready waits for its repository's turn, and holds its lane while it waits. The next card
builds on a base that includes every change merged before it. The rules are in ADR-0064.

## Amended 2026-12-20 — the hold compares paths (#1304, part a)

**With a lane above one, the hold compares the paths a card is predicted to touch, not only the
areas a top-level directory gives it** (ADR-0062). With no `areas:` map a card is compared by its
predicted paths: the sizer's paths recorded for its digest (which outlive a move of the code and
context commits), else the paths its text and contract name; a running card also by the paths its
branch has changed. A declared `areas:` map widens a path to its area, and a card with `areas:` in
its front matter is compared by those. A directory in a prediction meets other directories named,
never every file beneath it; a card with no predicted path overlaps everything, as `unknown` did;
and a forge or a record that cannot be read counts as unknown with the reason said. A project with
one lane, or with `hold_overlap: false`, is unchanged and reads and computes nothing new.
Each wait for an overlap is a lifecycle record with the paths that held it, and one function over
the cards' records measures the hold for the panel and `beeverforge autonomy` (ADR-0062,
*Measurement of the hold*).


## Amended 2026-12-20 — the factory learns a repository's hot paths (#1304, part c)

**A card is taken to touch the hot paths of the directories it predicts** (ADR-0063). With the
knowledge refresh (after a merge and on its six-hourly schedule) the factory records the paths
changed in at least the share of the last N kept changes of the base branch that the history
reading already uses (`BEEVERFORGE_LANE_HISTORY_CHANGES` 150, `BEEVERFORGE_LANE_HOT_SHARE` 0.10,
and the reading's other settings): deterministic, no model, any language, nothing to declare. A
directory the card predicts adds its hot paths to its predicted paths, so two cards predicting
different files there meet on the file most changes pass through. A history too short has none, and
a history that cannot be read gives none and says so; neither is a refusal, and the hold compares
predicted paths alone. A path the project declared in its manifest's `derived_files` (#1303) holds
no card at the start, hot or not. The board's lane reading carries the hot paths and how many
cards waited behind each, and the panel's board shows them. A project with one lane, or with
`hold_overlap: false`, reads and computes
nothing new.
