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
absent field. `queue_position` is the one that may be absent (`null`) for a start by name, or a
card the pickup did not number. The fields are additive: a row written before them keeps working
and readers take a default.

## `gate_run` rows

One row per run of a check (a `validate:` command of the manifest), repairs included. The rows are
read from the job's journal, from its `validation` events: when an attempt ends, by the same two
drivers that write the `job` row, and when the job ends (`record_outcome`), which takes in the
runs of the passes made after the last attempt. A run is written once however many times it is
read. Only a store that can write a row only if its key is absent keeps these rows: `sqlite`,
`memory`, and an add-on's store that implements `record_if_absent`. `otel`, `null` and any other
keep none; the journal holds every run. `ts` is
the event's, `wall_s` is how long the command took as the factory saw it, and `extra` holds
`gate`, `limit_seconds`, `exit_code`, `passed`, `advisory` and `tests`: the counts read from the
tool's own summary (`collected`, `passed`, `failed`, `skipped`, `errors`, `deselected`, `tool`, for pytest,
`dotnet test`, jest and vitest), or `null` when the output had none. A count the output did not
give is left out, never `0`. A check that was not timed, or could not run, writes no row. These
rows are not forwarded.

The pull request shows the time, the limit and the counts on each check's line under
`## Validations`.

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

### Project events in the same record

The record also says when the factory itself stood still, under the same kind and its own key
`project#<seq:08d>`, apart from every card's history (`cards` and `histories` skip them):

| event | when | `by` |
|---|---|---|
| `pickup_off` | a project's pickup is turned off | the person's id who did it, as the panel shows it |
| `pickup_on` | a project's pickup is turned on | the person's id who did it |
| `paused` | a vendor's quota pauses the poller for a project | `quota` |
| `resumed` | that quota is no longer low for the project | `quota` |

A repeated call that changes nothing records no `pickup_off` or `pickup_on`, and a quota episode
records `paused` and `resumed` once each however many ticks it spans. A `paused` row's `facts.kind`
names the tracker kind whose quota paused the project; no title or free text is added to either
event. An event outside a reader's own table is ignored by it, as every unknown event already is.

## `requirement_accepted` rows

A requirement's record (`product/requirement_acceptance.py`): the requirement's status, the revision
of its file that was accepted (the SHA-256 of its text), who and when. Rows are append-only and
newest wins per requirement; a row with `extra.marker: "migrated"` closes the one-time migration of
existing files; a row with `extra.awaits_revision` changes nothing until the file it names is in
the base at that revision. The corpus reads a requirement's status from these rows when the deployment has a
metrics store, and reports a file whose status line disagrees with the record.

## Forwarded rows

A deployment may forward `job` and `card_transition` rows to an external collector. It is off
until `BEEVERFORGE_FORWARD_ENDPOINT` names one ([the settings](configuration.md#the-environment)).
`observability/forwarding.py::forward_rows` builds what crosses that boundary from an explicit
allowlist of fields per kind (`JOB_FIELDS`, `CARD_RECORD_FIELDS`), never by copying the local row:
a field added to a local row later is not forwarded until somebody adds it to the allowlist, and
any other kind of row is not forwarded at all. The local store, the panel and the card record's
readers are untouched: they still hold and show `title` and `why`.

The forwarded `job` row carries `project`, `ticket`, `ts`, `kind`, `state`, `wall_s`,
`total_cost_usd`, `knowledge`, `ending` (on an ending row only) and the seven numbers above. A
number the row holds no value for is left out of the payload: an ending row has none of them, and
`queue_position` is absent when it could not be read. The forwarded `card_transition` row carries `project`,
`ticket`, `ts`, `kind`, `event`, `before`, `after` and `effects`. The job's `title`, the card
record's `why`, the actor `by`, the effect outcome rows and the card's free-form `facts` (which
include the ticket's title) are never forwarded; neither is `pr_url`.

The `otel` metrics sink is a separate export (`BEEVERFORGE_METRICS_SINK=otel`); it does not send
a job's `title` either.

### The wire format

```
POST <BEEVERFORGE_FORWARD_ENDPOINT>
Authorization: Bearer <BEEVERFORGE_FORWARD_TOKEN>
Content-Type: application/json

{"version": 1,
 "rows": [{"id": "0f4b…32 hex characters", "row": {"project": "acme", "ticket": "7",
           "ts": "2026-01-02T03:04:05+00:00", "kind": "job", "state": "merged", …}}]}
```

- A batch holds at most 100 rows, oldest first. `doctor` posts an empty `rows` list to ask whether
  the collector answers; accept it with a `2xx`.
- Any `2xx` takes the whole batch. Anything else keeps all of it, to be sent again after 5 s,
  doubling to 300 s. A redirect is not followed. Each request has a 5 s timeout.
- A row of the outbox that cannot be decoded is not sent and holds back no other: it stays in the
  file, and each process that meets it says so once (`BEEVERFORGE_FORWARD_ROW_SET_ASIDE`).
- Delivery is **at least once**: the worker and the panel may both send a waiting row, and a reply
  lost on the way repeats a batch. A row keeps its `id` every time, so drop duplicates by it.
- Only a row the deployment's metrics store accepted is forwarded, so with the `null` sink nothing
  is. Rows recorded before forwarding was switched on are not sent.
- A command that exits (`run`, `poll`) sends what waits when its work is done; what is still
  waiting after a failure is sent by the next process that runs.

## Published read models

A deployment whose metrics/event sink declares `takes(model)` publishes a read model through
`publish(publication)`: one row per key, carrying the hash of its body, only when it changed. An
unreadable source is the publication's `unreadable` marker with no rows, never an empty model; a
sink that does not take the model is given nothing and the model is not read for it. The published
models are `work_history`, `board`, `change_requests`, `releases` and `requirements`. A
`work_history` item carries the release it is planned for in `release`, in the tracker's own
spelling — a GitHub milestone title, a Jira fix version, an Azure Boards iteration path — and
omits the field where the tracker keeps none.

`requirements` has one row per requirement of a project, keyed by its number: `number`, `title`
(cut to 200 characters), `status` verbatim, `live`, `superseded_by` and `filed`. `filed` carries
`cards` — `ref`, `stage` and `closed` for each card citing the requirement — and `not_filed`, the
count of breakdown fronts left out. The publication's `meta` holds the `accepted` and `observed`
counts. The requirement's own text, its decisions, `evidence`, `asked_by`, `dropped_reason` and
the fronts left out are withheld. A requirement lists at most 200 cards, with `more` naming how
many follow; a row over 16 KiB is published without `cards` and with `more` as the total card
count. A board that cannot be read publishes each requirement with `filed.cards: null`, never
`[]`. A requirement that leaves the corpus is published with `removed: true`, once for each
`source`.

Every `requirements` row, a removal included, carries `source`, the context repository it was read
from, and so does the publication's `meta`, with or without rows and on the `unreadable` marker
where the repository asked is known. It is the forge's host and the repository's path, as in
`forge.example/owner/name`, with no scheme, user, token or query. A repository that is a directory
on the deployment's machine is named by its path. A project with no context repository has no
`source`, and neither does an address whose credential cannot be told apart from the rest (a
password typed without its scheme, a path with an `@` in it) or that cannot be parsed. The
row's hash covers `source`: after a change of repository, and in the first round after upgrading
from a release that did not publish it, every requirement is published again, and so is each
removal published before.
