# The factory's health — what a monitor reads, and what to do when it alarms

`GET /api/v1/health` answers the factory's state in one JSON a monitor can poll and alarm on: an
overall status, the factory's own checks, and the same checks for every registered project. This
page is enough to configure an alarm: every check's name, what it means, its threshold and what to
do when it fires.

`/healthz` and `/readyz` stay what they are — whether the process serves and whether the panel can
work, asked without a credential by a container's healthcheck
([the front-end API](the-front-end-api.md#outside-api-what-a-supervisor-asks)). This is the other
question: whether the factory is doing its work.

## Asking it

It is a read of the floor, with the panel's credential, like every `/api/v1/` read:

```sh
curl -fsS -H "Authorization: Bearer $BEEVERFORGE_PANEL_TOKEN" https://<panel>/api/v1/health
```

A board credential (`BEEVERFORGE_BOARD_TOKEN`, `beeverforge people invite --board`) reads it too,
and a product credential is refused (403). There is no read-only monitor credential yet: the
credentials that reach the floor may also act on it, so give a monitor the narrowest one you have
— a board credential of its own — and keep it where the monitor's other secrets are.

It answers **200 whenever the answer could be made**, whatever the factory's state: the status is
in the body, and that is what to alarm on. A monitor that only reads HTTP codes alarms on the panel
being down, which `/readyz` already covers.

## The shape

```json
{
  "shape": "beeverforge.health/1",
  "status": "warn",
  "at": "2026-12-16T21:04:05+00:00",
  "counts": {"ok": 30, "warn": 1, "fail": 0, "unknown": 2},
  "factory": {
    "status": "ok",
    "checks": [
      {"name": "factory.poller", "status": "ok",
       "value": {"state": "live", "fired_ago_s": 42, "every_s": 180},
       "threshold": {"paused_warn_minutes": 30, "paused_fail_minutes": 120},
       "since": "2026-12-16T18:38:10+00:00",
       "said": "the poller runs and fires on its schedule"}
    ]
  },
  "projects": [
    {"name": "shop", "status": "warn",
     "checks": [
       {"name": "project.knowledge_map", "status": "warn",
        "value": {"built_on": "3f9a1c0e2b7d", "head": "8d2e4410aa01", "behind": 3,
                  "trusted": false, "cause": "code-moved",
                  "map_at": "2026-12-14T06:00:12+00:00",
                  "read_at": "2026-12-16T18:00:03+00:00", "read_age_s": 10942,
                  "stale_s": 101233},
        "threshold": {"warn_hours": 24, "fail_hours": 72, "reading_hours": 13},
        "since": "2026-12-15T16:56:52+00:00",
        "said": "the code map does not match the code (code-moved) since 28.1 h ago, 3 commit(s) behind; its readers are not given it until a refresh rebuilds it"}
     ]}
  ]
}
```

- `status` is the worst status of every check. Worst last: `ok`, `unknown`, `warn`, `fail` — a
  known problem outranks a check that could not be read, and `fail` outranks everything. Each
  scope (`factory`, each project) has the worst of its own checks.
- Every check has the same six keys. `name` is stable: configure alarms on it. `value` is what was
  read (each check's own object, below), `threshold` what it was judged against, `since` when it
  entered its status — from the fact itself where the factory records it (when the poller was
  paused, when the code map stopped matching, when the oldest notice was raised), otherwise the
  first time this core saw the check in that status, which a restart of the core starts again.
  `said` is one plain sentence.
- **`unknown` is never `ok`.** A source that raised, or did not answer within the deadline, makes
  every check built on it `unknown`.
- A check that does not apply to a project — no board, no product role, no code map kept — is `ok`
  and says "does not apply", so every project carries the same checks.
- Times are ISO-8601 in UTC; ages are seconds (`_s`).

**What it never carries:** a credential, a person's words (not even the note an operator left on a
paused poller), a card's title or text, a path in a client's code, or the text of an error — the
cause of a failed read is in the core's log, on a line beginning `BEEVERFORGE_HEALTH_UNREAD`.

## What asking costs

Nothing changes when it is asked: no write, no clone, no fetch, no model call. Each source is read
by one caller at a time and kept for a window, so a dozen monitors polling cost each source one
read per window; the whole answer waits at most the deadline, and a source still reading then is
`unknown` in this answer and lands in the window for the next one.

| variable | default | what it is |
|---|---|---|
| `BEEVERFORGE_HEALTH_WINDOW` | 60 | seconds an answer of a local source (the engine, the registry, the records, the metrics) is kept |
| `BEEVERFORGE_HEALTH_REMOTE_WINDOW` | 300 | seconds an answer that asked a forge or a board over the network is kept |
| `BEEVERFORGE_HEALTH_DEADLINE` | 5 | seconds the whole answer may wait |
| `BEEVERFORGE_HEALTH_THRESHOLDS` | — | the thresholds below that differ from their default, as `key=value` pairs separated by commas, e.g. `disk_warn_percent=75,todo_warn_hours=24` |

Poll it once a minute; faster buys nothing inside the window. A key the variable names that is not
below, or a value that is not a number, is said once in the log and ignored.

## Thresholds

An age is how long the thing has been so. A threshold of `0` turns that level off. The four
`product_search_*` keys are not ages: a share of the index, a window, and two counts of searches
made inside that window ([below](#search-by-meaning)).

| key | default | the check it judges |
|---|---|---|
| `knowledge_map_warn_hours` | 24 | `project.knowledge_map` — warn once the map has not matched the code for this long |
| `knowledge_map_fail_hours` | 72 | `project.knowledge_map` — fail once it has not matched for this long |
| `knowledge_map_reading_hours` | 13 | `project.knowledge_map` — warn when no refresh has read the map for this long (two scheduled refreshes and an hour) |
| `context_index_warn_hours` | 13 | `project.context_index` — warn when the product's documents and index were last brought up this long ago |
| `context_index_fail_hours` | 48 | `project.context_index` — fail past this |
| `product_memory_warn_hours` | 24 | `project.product_memory` — warn when the oldest conversation line past the quiet time that the role's memory has not read is this old |
| `product_memory_fail_hours` | 72 | the same — fail past this |
| `product_memory_unmeasured_hours` | 26 | `project.product_memory` — warn when the pass that reads conversations for the role's memory has not measured for this long |
| `poller_paused_warn_minutes` | 30 | `factory.poller` — warn once paused this long |
| `poller_paused_fail_minutes` | 120 | `factory.poller` — fail once paused this long |
| `worker_unseen_fail_seconds` | 120 | `factory.worker` — fail when no worker has polled the job queue for this long |
| `job_running_warn_hours` | 4 | `factory.lanes` — warn when the oldest running job (not waiting on a person) started this long ago |
| `job_running_fail_hours` | 10 | `factory.lanes` — fail past this (the Tech Lead's own long-running bound) |
| `waiting_warn_hours` | 24 | `factory.waiting` — warn when the oldest job waiting on a person started this long ago |
| `waiting_fail_hours` | 72 | `factory.waiting` — fail past this |
| `model_route_warn_hours` | 48 | `factory.model_routes` — warn when the newest model answer is this old |
| `disk_warn_percent` | 80 | `factory.disk` — warn at this share used |
| `disk_fail_percent` | 90 | `factory.disk` — fail at this share used |
| `memory_warn_percent` | 85 | `factory.memory` — warn at this share used |
| `memory_fail_percent` | 95 | `factory.memory` — fail at this share used |
| `notices_warn_hours` | 24 | `factory.notices`, `project.notices` — warn when the oldest unanswered operator notice is this old |
| `notices_fail_hours` | 72 | the same — fail past this |
| `todo_warn_hours` | 48 | `project.todo` — warn when the oldest card in the poller's column was last updated this long ago, while pickup is on |
| `todo_fail_hours` | 0 | `project.todo` — off by default: a long queue behind one lane is normal |
| `needs_action_warn_hours` | 24 | `project.needs_action` — warn when the oldest card handed back to a person was last updated this long ago |
| `needs_action_fail_hours` | 72 | `project.needs_action` — fail past this |
| `product_search_unembedded_warn_percent` | 20 | `project.product_search` — warn when this share of the product's index, or more, has no vector yet (those items are found by their words only) |
| `product_search_window_hours` | 1 | `project.product_search` — how far back the searches are counted. Not a level: with `0` no search is in the window, and only the newest search decides between `ok` and `warn` |
| `product_search_degraded_warn` | 1 | `project.product_search` — warn when at least this many searches of the window ran without the meaning stage |
| `product_search_degraded_fail` | 3 | `project.product_search` — fail when every search of the window ran without it, and there were at least this many |
| `product_memory_warn_hours` | 24 | `project.product_memory` — warn when the oldest conversation line past the quiet time that the role's memory has not read is this old |
| `product_memory_fail_hours` | 72 | the same — fail past this |
| `limits_warn_count` | 1 | `project.limits` — warn when the limits that held, stopped or lost something were reached at least this many times since yesterday, all of them together; `0` never warns |
| `product_memory_unmeasured_hours` | 26 | `project.product_memory` — warn when the pass that reads conversations for the role's memory has not measured for this long |

## The factory's checks

| name | what it reads | `value` | when it alarms, and what to do |
|---|---|---|---|
| `factory.engine` | `/readyz`'s engine check: the durable engine answers its health check | `answers` | **fail**: the engine is down or unreachable — nothing runs. Check the engine's containers (`docker compose ps`), then `/readyz`. |
| `factory.worker` | the engine's list of workers polling the job queue and the queues of long work, and when the worker last started (the build it announced to the shared state directory) | `pollers`, `last_seen_s`, `started_at`, `unpolled` | **fail**: no worker polls the queue — jobs are accepted and never run. Restart the worker; its log says why it stopped. `started_at` moving often means it restarts: read its log. **warn**: nothing takes from a queue of `unpolled` — an older worker still runs alone, or every slot of that queue is busy. |
| `factory.version` | the installed version, and the builds the core and the worker announced | `version`, `core_build`, `worker_build`, `agree` | **warn**: the two run different builds — one was not restarted after an install. Restart the one that is behind. |
| `factory.registry` | the registered projects | `projects`, `refused` | **warn**: a project is not run because its entry holds [a word this version does not know](../configuration.md#a-word-this-version-does-not-know); `refused` names it and the message says the command that puts it right. **unknown**: the registry cannot be read — every project check is missing. Check the registry file the core reads. |
| `factory.poller` | the poller's schedule: switched on, firing on time, or paused, and since when ([below](#the-poller)) | `state` (`live`, `starting`, `paused`, `late`, `dead`, `never-fired`, `no-interval`, `unread`), `fired_ago_s`, `every_s`; while paused `paused_s` and `paused_from` (`note`, `last-tick` or null); after a resume `resumed_s` | **warn/fail** paused past its threshold: no card is picked up; `beeverforge poller status` shows the note, `beeverforge poller resume` resumes it. **unknown** paused, and nothing says since when. **warn** late, **fail** dead: the schedule fires into nothing — check the worker. |
| `factory.lanes` | the jobs at work against the deployment's job ceiling (one that waits for a person holds no slot, ADR-0065), and the oldest running one | `in_use`, `ceiling`, `oldest_running_s` | **warn/fail** a job has run past its threshold, or **fail** one is wedged: open it on the panel's floor, stop or skip it. **warn** ceiling 0: `BEEVERFORGE_MAX_CONCURRENT_JOBS` is 0. **unknown** a running job did not answer, so the oldest running one is not known. |
| `factory.waiting` | jobs waiting on a person (a decision, a merge, an approval, a park) | `jobs`, `oldest_s` (since the job started), `stops` (`{code: how many}` of the running jobs that have stopped, the ones the factory tries again by itself included; [what each code is](stops.md)) | **warn/fail**: somebody's answer is overdue — the panel's inbox lists each with its question. |
| `factory.model_routes` | the newest answered model pass of each harness and model, from the metrics store | `routes`: `{harness/model: {last_success, age_s}}` | **warn**: no model has answered for that long — on a busy factory, the model route or its credential is failing (`beeverforge doctor <project>`, the agent credential line); on a quiet one, raise the threshold. **unknown**: nothing recorded yet, or the deployment keeps no readable metrics store. |
| `factory.search_by_meaning` | whether the product's search can run by meaning here: the embedding row's own readiness, the answer `beeverforge doctor` gives — the model's folder, its files and their pinned digests, then a toy model of three tokens run through the installed library ([below](#search-by-meaning)) | `mode` (`semantic`, `broken`, `words`, `off`, `add-on`), `reason` (`runs`, `library-cannot-run`, `model-unusable`, `unknown-row`, `not-configured`, `turned-off`, `add-on`), `configured`, `versions` (`model2vec`, `tokenizers`, `safetensors`) | **fail**: a model is configured and cannot be used — every product search answers by exact words; `beeverforge doctor <project>` says why. **warn** `not-configured`: no model at all — set `BEEVERFORGE_EMBED_MODEL`, or `BEEVERFORGE_EMBED=none` to choose words only, which is `ok`. |
| `factory.disk` | the filesystem of the state directory | `used_percent`, `used_bytes`, `total_bytes` | **warn/fail**: free space before the stores and the repository cache stop writing — `docker system prune`, old previews, the log volume. |
| `factory.memory` | the host's memory, as the core sees it (`/proc/meminfo`) | `used_percent`, `used_bytes`, `total_bytes` | **warn/fail**: the host is short of memory — agents and previews are the large users; fewer at once, or a larger host. |
| `factory.notices` | every project's unanswered operator notices | `unanswered`, `oldest_s` | **warn/fail**: a role told the operators of something only they can fix, and nobody answered — the panel's messages of the project. |

## Each project's checks

| name | what it reads | `value` | when it alarms, and what to do |
|---|---|---|---|
| `project.knowledge_map` | the code map (OKF) against the code's default branch, as the last refresh found it ([below](#the-code-map)) | `built_on`, `head`, `behind`, `trusted`, `cause`, `map_at`, `read_at`, `read_age_s`, `stale_s` | **warn/fail**: the map has not matched the code for longer than its threshold — its readers get no map. Run `beeverforge knowledge build <project> --publish`, or read why the refresh fails in the worker's log (`BEEVERFORGE_KNOWLEDGE`). **warn** "not running": no refresh read it for `knowledge_map_reading_hours` — the project's scheduled rounds (`beeverforge act enable -p <project>`). **unknown**: no refresh has recorded it yet. |
| `project.context_index` | the product's documents and search index, as its last pass recorded them | `refreshed_at`, `age_s`, `outcome`, `degraded` (how many things the pass did not bring up) | **warn/fail**: the product role searches an index that old — `product_refresh`, and the worker's log for the pass. **warn** the last pass `failed` or `degraded`: `product_status` says what. |
| `project.product_search` | what the product's own searches and syncs recorded beside its index: whether each search ran by meaning, and how much of the index has a vector ([below](#search-by-meaning)) | `product`, `meaning` (`on`, `off`, `no-model`: whether the process that wrote last had a model), `indexed`, `without_vector`, `without_vector_percent`, `indexed_at`, `searches` and `degraded` (in the window), `newest_search_at`, `newest_degraded_at`, `newest_degraded_why` (`no-model`, `stage-failed`) | **fail**: every search of the window was made by words — the product owner finds only what is worded like the question; read `factory.search_by_meaning`, then the worker's log (`BEEVERFORGE_EMBED`, `BEEVERFORGE_PRODUCT_INDEX_SEARCH`). **warn**: some were, or the newest one was and none came since, or too much of the index has no vector yet (`product_refresh` embeds the rest). **unknown**: nothing recorded yet. No product role, or words chosen on purpose: `ok`, "does not apply". |
| `project.product_memory` | how far the role's memory of its people and product stands behind the conversations: the age of the oldest line past the quiet time (half an hour) that no reading covered, as the last pass of `product/remember.py` measured it | `product`, `unread_lines`, `unread_chars`, `conversations`, `behind_s`, `oldest_unread_at`, `measured_at` - numbers and times, never a line said | **warn**/**fail**: the role does not remember what people said in those lines, and once they are past the prompt's window the role reads them only by its search; the knowledge tick runs the memory pass again while it has lines left, so read the worker's log for `BEEVERFORGE_PRODUCT_REMEMBER_UNREAD` (a conversation the model could not read) and whether the model is paused or out of usage. Past `product_memory_warn_hours` the operators are also told by a notice, once for as long as the backlog lasts (the record keeps that they were told and forgets it when the memory has caught up); it carries lines, characters, conversations and the oldest moment, never a word said. Also **warn** when the pass has not measured for `product_memory_unmeasured_hours`. **unknown**: no pass has measured yet. No product role: `ok`, "does not apply". |
| `project.board` | one read of the board: its columns and its open cards | `board`, `readable`, `columns`, `whole` (only when false) | **fail**: the board cannot be read — almost always the tracker credential; `beeverforge doctor <project>` names it. **warn**: it was read in part, and the sentence says how far. A board is read to its last card, page by page; a read stops after 20,000 cards, or where the tracker names no way on. What needs every card (a title already there, what a card waits for, the queue, the counts) is then not judged, and says so: give the project a smaller slice of its tracker (`scope_epic`, `scope_jql`). |
| `project.limits` | how often a limit of the factory was reached for this project today and yesterday, as each one counted itself ([below](#the-limits)) | `times`, `limits` (`{name: times}`) | **warn**: something was held, stopped or lost by a number and not by a decision; the limits marked * [below](#the-limits) warn, the others are counted. The worker's log says what each left out (`BEEVERFORGE_LIMIT_REACHED limit=<name>`), and [below](#the-limits) which of them are settings. |
| `project.forge_access` | the doctor's forge check: the forge answers with the credential this project resolves | `ok` | **fail**: no branch can be pushed and no pull request opened — `beeverforge doctor <project>`. |
| `project.pickup` | whether the poller takes this project's cards | `on` | never alarms; read it beside `project.todo`. |
| `project.todo` | the cards in the column the poller takes work from | `cards`, `oldest_s` (since the card was last updated — a board does not record when a card entered a column) | **warn** while pickup is on: the queue does not move — `factory.lanes` and `project.box_proof` say why. |
| `project.needs_action` | the cards handed back to a person (the board's Needs Action stage) | `cards`, `oldest_s` (as above) | **warn/fail**: a card waits on a person — the card says what it needs. |
| `project.deploy` | the after-merge deploy watch of the newest merged job that has one, among the recent jobs — and, when that watch ended red, what the card's record says became of the card since ([below](#a-deploy-that-ended-red)) | `last` (`deploying`, `deployed`, `deploy_failed`, `deploy_timeout`), `age_s` (since its merge); for a red one `delivered` (true, false, or null when the record could not be read) and, once delivered, `run`, `run_sha`, `delivered_at` | **fail** red and not delivered: the change merged and its deploy failed or never finished — the project's pipeline. A later green run that contains the merge delivers the card and turns the check `ok` (`beeverforge act recheck_held -p <project>` looks now; the hourly round does it by itself). |
| `project.box_proof` | whether the box the project's jobs run in is proven: the proof the poller's gate reads, and the hold the poller last announced for it (the freshness against the manifest is the poller's own check; a hold it announced shows here as `expired`) | `state` (`proven`, `expired`, `failed`, `unproven`, `not-gated` — a box this deployment does not gate on a proof), `at` | **fail** (pickup on) / **warn** (pickup off): no card of the project is taken — `beeverforge box prove <project>`. |
| `project.readiness` | the readiness door's counters | `door`, `held`, `would_have_held`, `escaped`, `false_holds`, `caught`, `plans_recorded`, `plans_compared`, `plans_matched` | never alarms; the counters only grow — alarm on a change of `escaped` or `false_holds` if you want one. |
| `project.notices` | the project's unanswered operator notices | `unanswered`, `oldest_s` | as `factory.notices`, for this project. |

### The poller

A pause is judged by its age, so the age has to be true. The engine keeps a schedule's switch and
its note and no time for either, so `beeverforge poller pause` and `resume` (and the panel's and
the API's `poller_pause` and `poller_resume`) write the moment at the end of the note they leave:
`rolling to the next version [since 2026-12-16T21:04:05Z]`. Every reader here takes it off again,
and `beeverforge poller status` shows the words alone.

- `paused_from: "note"` — `paused_s` and `since` are that moment, exactly.
- `paused_from: "last-tick"` — the pause recorded no time (it was made on the engine's own screen,
  or by a version before this one). The schedule's last tick still bounds it: `paused_s` counts
  from the first tick the schedule missed, one interval after its last, so the poller has been
  paused for that long **at least** (the truth is less than one interval more). The sentence says
  "at least".
- `paused_from: null`, status `unknown` — paused, never fired, and no time on its note. Nothing can
  date it: `beeverforge poller resume` it, and pause it again with `beeverforge poller pause` if
  the hold is still wanted, which records one.

A pause shorter than `poller_paused_warn_minutes` is `ok` and says "paused": a pause for an install
does not alarm. A poller left paused reaches `warn`, then `fail`.

After a resume the poller cannot have fired while it was paused, so whether it is firing is judged
from the resume (`resumed_s`), not from the last round before the pause (`fired_ago_s`, which may
be hours): `live` until it has been on for longer than two intervals without a tick, then `late`,
then `dead`. A resume made on the engine's own screen records no time and is judged from the last
tick: after a long pause it can read `dead` until the next round fires.

### The limits

The factory holds its work inside numbers. One that cuts something, or stops it, says so to whoever
judges with the rest, writes `BEEVERFORGE_LIMIT_REACHED limit=<name> project=<project>` in the
worker's log with how much was left out, and is counted for the project and the day; a week of
counts is kept (`<state directory>/limits/<project>.json`). `project.limits` reads today's and
yesterday's.

| limit | what it means, and what to do |
|---|---|
| `board` * | the project's tracker was read in part: see `project.board`. |
| `review.criterion` * | a criterion was not judged, and waits for a person, because the document it needs was shown to the review in part or not at all: raise `BEEVERFORGE_REVIEW_DOCUMENTS_MAX`, or cite the part that matters in a shorter document. |
| `review.document`, `review.documents` | a document a card cites was shown to its review in part, or not at all. The review was told, and nothing is held while no criterion needs the rest. |
| `product.documents` * | a document a person gave was not used whole when a requirement was drafted or broken into cards: more than eight parts of it, or a part no call could read. The person was told which and by how much. Raise `BEEVERFORGE_PRODUCT_DOCUMENTS_MAX` where the model takes more. |
| `review.records`, `review.guidelines` | a decision record or a guideline of the code repository reached a review cut, for want of room in `BEEVERFORGE_PROMPT_BUDGET`. |
| `review.time` * | a review was stopped at `BEEVERFORGE_REVIEW_TIMEOUT`. |
| `size.rule` | the project's size rule (`docs.size_rule`) is longer than 20,000 characters, and whoever sizes a card was told it was cut: name the rule, not the handbook. |
| `rehearsal.steps`, `rehearsal.missing`, `rehearsal.notes`, `rehearsal.files` | a card's plan was longer than what is kept of one: the card is too large. |
| `rehearsal.turns` *, `rehearsal.time` * | the check of a card before its job was stopped at `BEEVERFORGE_REHEARSAL_MAX_TURNS` or `BEEVERFORGE_REHEARSAL_TIMEOUT`, so the card was not judged: raise it, or split the card. |
| `conversation.turn` * | a turn of the product role reached its fifteen minutes and was ended: the person was told, with what it had already written. |
| `project.inventory` | the command that lists the project's tests (`test_inventory`) was stopped at its time, so a card that lost tests is not seen by it: give it more with `timeouts.inventory_minutes`. |
| `card.criteria` * | a card has more than 200 criteria: the ones past them wait for a person at the merge. Split it. |
| `build.log` | a red build's log was cut for its repair, around its errors: `BEEVERFORGE_CI_LOG_MAX`. |
| `techlead.job`, `techlead.verdict`, `techlead.notes`, `product.comment` | what a continuing session read of a job, of a review, of its own notes or of a comment was cut: nothing to do, the session was told. |
| `operators.notices` * | a notice reached no inbox, and the log alone holds it. |

### A deploy that ended red

A merged job's row keeps the word its first deploy watch ended with. What became of the card
afterwards is on the card's own record: the factory reads the pipeline's later runs each hour
(`recheck_held`), and a green run whose commit contains the card's merge delivers the card, with
that run as the proof; a person moving the card into Done delivers it too. So when the newest
watched merge of a project is red, the check reads that one card's record:

- delivered since — `ok`, `delivered: true`, and `run` and `run_sha` name the run that delivered it
  (both null when a person did);
- not delivered — `fail`, `delivered: false`, `since` the merge;
- the record could not be read, or this deployment's store keeps none — `fail`, `delivered: null`,
  and the sentence says it could not be read.

### The code map

The question is whether the code map — the OKF knowledge its roles read — describes the code on the
project's default branch. It is answered by the readers' own test: the files the map was made from
are the files on the branch, byte for byte, and every link it holds resolves. A map that fails it is
never given to a reader, so a stale map costs the factory its knowledge, not its correctness.

The core does not hold the checkouts this needs, and the health answer never clones. So every
knowledge refresh — after each merge the factory makes, and on its schedule every six hours —
records what it found, in `knowledge-map.json` in the project's journal directory, which the worker
and the core share: once at its start, before it rebuilds anything (a merge made outside the factory
shows here), and once at its end. A refresh that dies in between leaves the first reading, which is
the truth: the map stayed behind.

- `trusted` decides. `behind` is how many commits of the branch came after the commit the map was
  built on (`built_on`) up to the one read (`head`); it is provenance, not the test — a refresh that
  finds nothing it maps has moved publishes nothing, so a trusted map can be some commits "behind".
- `cause`, when not trusted: `code-moved` (files it was made from changed, appeared or went),
  `links-broken`, `older-generator` (after an upgrade, until the next refresh), `no-map`, or
  `unjudged`.
- `since` is when the map stopped matching: when the oldest commit it lacks landed on the branch, or,
  with no such commit, the first reading that found it so.
- A project that keeps no map (no context repository, no code yet, or `knowledge_map` off in its
  manifest) is `ok`, "does not apply".

### Search by meaning

The product owner answers people's questions about their product by searching its index: by exact
words, and by meaning, with a model that runs on the deployment's own machine
(`BEEVERFORGE_EMBED_MODEL`). Without the meaning stage it still answers — by words, metadata and
time — and a question worded differently from the document that answers it then finds nothing. A
model that stopped loading once left every search of every product by words for days, while the
doctor said "on" and nothing a monitor polls could say otherwise. These two checks are that alarm.

**`beeverforge doctor <project>`** also measures, for a project with a product role, whether search
still finds the right source ([below](#does-search-still-find-the-right-source)).

**`factory.search_by_meaning`** is asked in the core, which serves this answer, through the
embedding row's own readiness — the answer `beeverforge doctor` gives. It never loads the model: it
checks the model's folder, its files and their pinned digests (the weights are hashed once per
process), then runs a toy model of three tokens through the installed library. On compose that is
the worker's answer too: the core runs the worker's image (the same `image:` in
`docker-compose.yml`), the model is baked into that image under `/opt/beeverforge-models/` and named
there by `BEEVERFORGE_EMBED_MODEL`, and both halves take the whole `.env.compose`. Where a deployment
runs the two apart and they differ, `project.product_search` is the worker's own verdict. The first
answer after the core starts may be `unknown` here while the weights are hashed; the next has it.

| `reason` | status | what it means |
|---|---|---|
| `runs` | ok | the model is there, verified, and the installed library runs it |
| `turned-off` | ok | `BEEVERFORGE_EMBED=none` — **the setting for a deployment that searches by words on purpose**: this check is `ok`, and `project.product_search` says "does not apply" |
| `add-on` | ok | `BEEVERFORGE_EMBED` names an add-on's row, which this answer does not build (it may be an API that charges per call); `project.product_search` says whether its searches ran by meaning |
| `not-configured` | warn | no model, and nobody chose words only |
| `library-cannot-run` | fail | a model is configured and verified, and the installed library cannot run it; `versions` says what is installed, and the `embed` extra pins the set that works |
| `model-unusable` | fail | `BEEVERFORGE_EMBED_MODEL` names a folder that is not there, lacks one of its files, holds a model nobody pinned or declared (`BEEVERFORGE_EMBED_MODEL_SHA256`), or the `embed` extra is not installed |
| `unknown-row` | fail | `BEEVERFORGE_EMBED` names a row nobody ships |

The answer never carries the model's folder or the library's own error: `beeverforge doctor
<project>` says them, at a terminal. While the library cannot run, its traceback is in the core's
log once per installed set, not once per poll.

```json
{"name": "factory.search_by_meaning", "status": "fail",
 "value": {"mode": "broken", "reason": "library-cannot-run", "configured": true,
           "versions": {"model2vec": "0.4.1", "tokenizers": "1.0.0", "safetensors": "0.5.3"}},
 "threshold": null, "since": "2026-12-17T09:12:44+00:00",
 "said": "search by meaning is configured, and the installed embedding library cannot run it (model2vec 0.4.1, tokenizers 1.0.0, safetensors 0.5.3): every product search answers by exact words, metadata and time only — `beeverforge doctor <project>` says why; reinstall the `embed` extra's pinned set"}
```

**`project.product_search`** is what the product's own searches found. Every search of the product
— the product owner's before each turn, its own, "done before?", and a client's read of the
product's knowledge — and every sync of its index write it down in `search-by-meaning.json`, beside
the index in the product's state directory (`<BEEVERFORGE_LOG_DIR>/_products/<product>/index/`),
which compose mounts into the worker and the core. The record holds times, counts and one word —
never a query, a hit, a person or a path — for the newest 200 searches and the last sync: a few
kilobytes. A write waits at most a second for the file's lock and is skipped after; one that fails
is said once in the searching process's log (`BEEVERFORGE_PRODUCT_SEARCH_MEANING_UNRECORDED`) until
a write succeeds again, and never costs the search.

- **The index.** The share of its items with no vector yet warns at
  `product_search_unembedded_warn_percent`: those are found by their words only until a pass embeds
  them (a turn embeds up to 2,000; `product_refresh` embeds the rest). After a change of model every
  vector is made again, so this warns for a while on purpose.
- **The searches.** A search that ran without the meaning stage is counted, with why: `no-model` (no
  model could be used where it ran — `factory.search_by_meaning` says why) or `stage-failed` (the
  model failed on the query, or the index's vectors were another model's and are being made again).
  In the last `product_search_window_hours`: `warn` at `product_search_degraded_warn` of them,
  `fail` when every search of the window was one and there were `product_search_degraded_fail` at
  least. A search that ran by meaning over an index whose newest items have no vector yet ran by
  meaning: the share above counts those.
- **No search in the window** — a quiet night: the newest search decides, `warn` when it ran without
  the meaning stage (since then) and `ok` when it ran with it. The last thing known stands until a
  search says otherwise.
- **Words chosen on purpose.** Searches made while `BEEVERFORGE_EMBED=none` are counted for neither,
  and while it is set the check is `ok`, "does not apply".
- **`unknown`**: no search and no sync recorded yet. A project with no product role is `ok`, "does
  not apply".

```json
{"name": "project.product_search", "status": "fail",
 "value": {"product": true, "meaning": "no-model", "indexed": 1840, "without_vector": 212,
           "without_vector_percent": 11.5, "indexed_at": "2026-12-17T08:58:02+00:00",
           "searches": 4, "degraded": 4, "newest_search_at": "2026-12-17T09:40:19+00:00",
           "newest_degraded_at": "2026-12-17T09:40:19+00:00", "newest_degraded_why": "no-model"},
 "threshold": {"unembedded_warn_percent": 20, "window_hours": 1, "degraded_warn": 1,
               "degraded_fail": 3},
 "since": "2026-12-17T09:02:51+00:00",
 "said": "every search of the last 1.0 h (4) ran without the meaning stage — no model could be used where it ran: the product owner finds only what is worded like the question; 212 of the 1840 items of the index have no vector yet (11.5%)"}
```

**When either alarms.** `docker compose exec worker beeverforge doctor <project>` says why on its
`product_search` line, with the remedy; the worker's log has `BEEVERFORGE_EMBED_UNAVAILABLE` with
the reason, and `BEEVERFORGE_PRODUCT_INDEX_SEARCH … degraded=yes` for each search. A worker that
could not build its model keeps that answer until it restarts, so restart the worker once the cause
is fixed. To prove both alarms without touching the image, break one container's library and
restore it by recreating the containers from the image:

```sh
docker compose exec core pip uninstall -y tokenizers     # and the same for `worker`
docker compose restart core worker                       # the container keeps the change
# ask the product owner something: project.product_search warns, then fails at three searches
# back to the image, as it was; the file holds the ports and rows this stack runs with
docker compose --env-file .env.compose up -d --force-recreate core worker
```

### Does search still find the right source

A set of questions ships with the platform, in `beeverforge/product/index/measure_set/`: a made-up
product's context repository (`context/`) and `questions.yaml`, each question with the file that
answers it and, for a long file, the heading the answer sits under. The measure builds that
product's index with the product's own code, asks every question of the product's own search and
counts two things among the first 3 results and the first 8, and keeps them apart:

- **by source**: the file that answers is there, wherever the result opens in it;
- **at the place**: that file's result also opens at the question's heading. A long file found at a
  neighbouring section counts by source and not at the place.

A question with no heading counts the same in both. No model writes anything and nothing judges an
answer.

It runs on every pull request (`python scripts/search_measure.py`, with the model the
worker image carries) and in `beeverforge doctor`, where the line is `search_measure`. It loads the
model, so the doctor takes a few seconds longer and, with the multilingual model, about 1.5 GB of
memory while it does.

**The floors** are in `product/index/measure.py`, per pinned model and for each of the two counts,
each two questions under what was measured when the set was written. They are not a promise about your product: the
questions are deliberately worded unlike the headings over the text that answers them. What a floor catches is a change: the same questions, over the
same text, finding fewer sources than before. A run in which search did not run by meaning fails
whatever it counted.

**Adding a question after a real miss:** add to `context/` a made-up text that reproduces what was
missed (no name, number or sentence of a real product), then an entry in `questions.yaml` with a new
`id`, the `question` as the person worded it, its `source` and, if the file is long, its `section`.
Do not reuse the heading's words in the question. Run the measure and move the floors to two under
the new counts, in the same change.
