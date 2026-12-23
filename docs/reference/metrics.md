# The metrics rows: what a consumer counts, and by which field

Everything the factory measures lands as rows in one metrics store, told apart by `kind`. Two of
them are easy to count wrongly.

## `job` rows

A `job` row says what happened to a ticket's job. There are two sorts:

- **A per-attempt row** is written when an attempt of the job finishes: its state at that point, its
  wall clock, its cost, its knowledge arm. A job that is retried or resumed writes one per attempt.
- **An ending row** is written once, when the job ends: its final state (for example `merged` or
  `done`), its pull request and its platform stamp (`extra.platform`: the version and the build that
  ran). It is marked `extra.ending: true`. Pick it by that field, never by guessing from
  timestamps. It carries no wall clock and no cost: those are the attempts'.

Both drivers write it — the durable workflow's `record_outcome` and the attended driver (`beeverforge
run`, `beeverforge poll`) — through one function, `observability/job_record.record_job_ending`. It
holds whether the pull request was merged by the factory, by an operator's merge action or by a
person on the forge. A job that only parks (`on_hold`, `paused`: it can resume and will end again)
writes no ending row, so a job is counted when it ends and not when it is parked; `failed` is an
ending. It is written once per job, state and pull request: a replay writes nothing
again, and a job that ends `merged` and later `done` has one row for each.

To count the jobs that ended past the merge, count the ending rows whose `state` is in
`contracts/state.PAST_THE_MERGE`. To count attempts, skip the ending rows.

A per-attempt `job` row also carries the numbers of what the attempt went through and the context
it ran in, so no reader replays the journal for them: `repair_passes` (every `repair` and
`*_repair` pass, never `recovery`), `review_rounds` (`review` passes), `recoveries` (`recovery`
passes), `turns_total` (the ticket-wide turns used, carried across resumes),
`effort_budget_turns` (the budget those turns are read against), `lanes` (the project's lane) and
`queue_position` (the card's 1-based place among every card waiting in the pickup column when it
was picked up). A count is always a number: a job that never had a repair pass records `0`, not an
absent field. `queue_position` is the one that may be absent (`null`): a start by name has no
place, and neither has a card whose queue could not be read as it started. An ending row carries
none of these numbers: they are the attempts'. The fields are additive: a row written before them keeps working
and readers take a default.

## `card_transition` rows

A card's record (ADR-0055). Two sorts share the kind:

- **A transition row** carries an `event` (`merged`, `closed`, `delivered`…), who, why and the facts.
  Its key is `card#<ref>#<seq>`.
- **An effect outcome** has no `event`: it records what applying one effect of a transition came to.
  Its key is `card#<ref>#<seq>#effect#<n>#<try>`.

Count transitions by key — the rows with no `#effect#` in it — never by counting rows of the kind.

A `sized` transition records what the pre-flight sizer judged, as numbers and codes only:
`facts.verdict` (`fit`, `split` or `unclear`), `facts.touches_count` (how many paths it expected
to touch), `facts.components` (the names of the manifest's `components` those paths fall in),
`facts.criteria_count`, and `facts.from_parent` (the parent's ref for a split child, else null).
When the sizer stated them validly, `facts.size` (`xs`, `s`, `m` or `l`) and
`facts.expected_turns` (`low` and `high`, in agent turns) ride beside them. These keys are
additive: a reader ignores a key it does not know, and a card never sized has no `sized` row and
none of these keys.

A `merged` transition is keyed by the pull request (`handed_back.merged_event`), so it is recorded
once per pull request. It is recorded even when the forge closed the issue before the workflow saw
the merge, as a pull request merged by hand does: that row has `facts.late: true`, and writes
nothing to the card, which the forge already did.

## Forwarded rows

A deployment may forward `job`, `agent_run` and `card_transition` rows to an external collector
([the `otel` sink](../operations.md#exporting-telemetry-to-opentelemetry)).
`observability/forwarding.py::forward_rows` builds what crosses that boundary from an explicit
allowlist of fields per kind (`JOB_FIELDS`, `AGENT_RUN_FIELDS`, `CARD_RECORD_FIELDS`), never by copying the local row:
a field added to a local row later is not forwarded until somebody adds it to the allowlist, and
any other kind of row is not forwarded at all. The local store, the panel and the card record's
readers are untouched: they still hold and show `title` and `why`.

The forwarded `job` row carries `project`, `ticket`, `ts`, `kind`, `state`, `wall_s`,
`total_cost_usd`, `knowledge`, the seven numbers above and, on the row of a job's ending,
`ending: true`: to count attempts, skip those, as in the local store. A number the local row does
not hold is left out of the payload. The forwarded `agent_run` row carries `project`, `ticket`,
`ts`, `kind`, `role`, `model`, `harness`, `wall_s`, `cost_usd` and the turns, tokens and tool-call
counts of the pass. The forwarded `card_transition` row carries `project`,
`ticket`, `ts`, `kind`, `event`, `before`, `after` and `effects`. The job's `title`, the card
record's `why`, the actor `by`, the effect outcome rows and the card's free-form `facts` (which
include the ticket's title) are never forwarded; neither is `pr_url`.
