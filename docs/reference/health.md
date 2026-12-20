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

An age is how long the thing has been so. A threshold of `0` turns that level off.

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

## The factory's checks

| name | what it reads | `value` | when it alarms, and what to do |
|---|---|---|---|
| `factory.engine` | `/readyz`'s engine check: the durable engine answers its health check | `answers` | **fail**: the engine is down or unreachable — nothing runs. Check the engine's containers (`docker compose ps`), then `/readyz`. |
| `factory.worker` | the engine's list of workers polling the job queue, and when the worker last started (the build it announced to the shared state directory) | `pollers`, `last_seen_s`, `started_at` | **fail**: no worker polls the queue — jobs are accepted and never run. Restart the worker; its log says why it stopped. `started_at` moving often means it restarts: read its log. |
| `factory.version` | the installed version, and the builds the core and the worker announced | `version`, `core_build`, `worker_build`, `agree` | **warn**: the two run different builds — one was not restarted after an install. Restart the one that is behind. |
| `factory.registry` | the registered projects | `projects` | **unknown**: the registry cannot be read — every project check is missing. Check the registry file the core reads. |
| `factory.poller` | the poller's schedule: switched on, firing on time, or paused, and since when ([below](#the-poller)) | `state` (`live`, `starting`, `paused`, `late`, `dead`, `never-fired`, `no-interval`, `unread`), `fired_ago_s`, `every_s`; while paused `paused_s` and `paused_from` (`note`, `last-tick` or null); after a resume `resumed_s` | **warn/fail** paused past its threshold: no card is picked up; `beeverforge poller status` shows the note, `beeverforge poller resume` resumes it. **unknown** paused, and nothing says since when. **warn** late, **fail** dead: the schedule fires into nothing — check the worker. |
| `factory.lanes` | the jobs running against the deployment's job ceiling, and the oldest running one | `in_use`, `ceiling`, `oldest_running_s` | **warn/fail** a job has run past its threshold, or **fail** one is wedged: open it on the panel's floor, stop or skip it. **warn** ceiling 0: `BEEVERFORGE_MAX_CONCURRENT_JOBS` is 0. **unknown** a running job did not answer, so the oldest running one is not known. |
| `factory.waiting` | jobs waiting on a person (a decision, a merge, an approval, a park) | `jobs`, `oldest_s` (since the job started) | **warn/fail**: somebody's answer is overdue — the panel's inbox lists each with its question. |
| `factory.model_routes` | the newest answered model pass of each harness and model, from the metrics store | `routes`: `{harness/model: {last_success, age_s}}` | **warn**: no model has answered for that long — on a busy factory, the model route or its credential is failing (`beeverforge doctor <project>`, the agent credential line); on a quiet one, raise the threshold. **unknown**: nothing recorded yet, or the deployment keeps no readable metrics store. |
| `factory.disk` | the filesystem of the state directory | `used_percent`, `used_bytes`, `total_bytes` | **warn/fail**: free space before the stores and the repository cache stop writing — `docker system prune`, old previews, the log volume. |
| `factory.memory` | the host's memory, as the core sees it (`/proc/meminfo`) | `used_percent`, `used_bytes`, `total_bytes` | **warn/fail**: the host is short of memory — agents and previews are the large users; fewer at once, or a larger host. |
| `factory.notices` | every project's unanswered operator notices | `unanswered`, `oldest_s` | **warn/fail**: a role told the operators of something only they can fix, and nobody answered — the panel's messages of the project. |

## Each project's checks

| name | what it reads | `value` | when it alarms, and what to do |
|---|---|---|---|
| `project.knowledge_map` | the code map (OKF) against the code's default branch, as the last refresh found it ([below](#the-code-map)) | `built_on`, `head`, `behind`, `trusted`, `cause`, `map_at`, `read_at`, `read_age_s`, `stale_s` | **warn/fail**: the map has not matched the code for longer than its threshold — its readers get no map. Run `beeverforge knowledge build <project> --publish`, or read why the refresh fails in the worker's log (`BEEVERFORGE_KNOWLEDGE`). **warn** "not running": no refresh read it for `knowledge_map_reading_hours` — the project's scheduled rounds (`beeverforge act enable -p <project>`). **unknown**: no refresh has recorded it yet. |
| `project.context_index` | the product's documents and search index, as its last pass recorded them | `refreshed_at`, `age_s`, `outcome`, `degraded` (how many things the pass did not bring up) | **warn/fail**: the product role searches an index that old — `product_refresh`, and the worker's log for the pass. **warn** the last pass `failed` or `degraded`: `product_status` says what. |
| `project.product_memory` | how far the role's memory of its people and product stands behind the conversations: the age of the oldest line past the quiet time (half an hour) that no reading covered, as the last pass of `product/remember.py` measured it | `product`, `unread_lines`, `unread_chars`, `conversations`, `behind_s`, `oldest_unread_at`, `measured_at` - numbers and times, never a line said | **warn**/**fail**: the role's memory does not hold what people said in those lines (the prompt keeps only a short summary of what is older than its recent turns, and the search before a turn can find the lines themselves); the knowledge tick runs the memory pass again while it has lines left, so read the worker's log for `BEEVERFORGE_PRODUCT_REMEMBER_UNREAD` (a conversation the model could not read) and whether the model is paused or out of usage. Past `product_memory_warn_hours` the operators are also told by a notice, once for as long as the backlog lasts (the record keeps that they were told and forgets it when the memory has caught up); it carries lines, characters, conversations and the oldest moment, never a word said. Also **warn** when the pass has not measured for `product_memory_unmeasured_hours`. **unknown**: no pass has measured yet. No product role: `ok`, "does not apply". |
| `project.board` | one read of the board: its columns and its open cards | `board`, `readable`, `columns` | **fail**: the board cannot be read — almost always the tracker credential; `beeverforge doctor <project>` names it. |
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
