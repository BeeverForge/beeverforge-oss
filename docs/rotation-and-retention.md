# Rotation & retention — the exact rules

> **§2 drives `infra/`, which is not in this tree.** The image registry and its lifecycle
> policies belong to the reference deployment on one cloud, which ships with the
> `beeverforge-aws` **add-on package** ([STATUS.md](STATUS.md) lists what leaves with it); every
> `infra/…` path here is a path inside that package's checkout. §1, §3 and §4 are the platform's
> own and hold on any deployment, cloud or none.

Four things that expire, and each must be unambiguous, because getting one wrong either drains
credits, deletes an image that is still in use, or loses the record of what shipped. This is the
authoritative reference; ADR-0012 records *why* the pause/resume rules exist.

- [1. Token-pool rotation & pauses](#1-token-pool-rotation--pauses) — how a rate limit is handled
- [2. Image retention & prune](#2-image-retention--prune) — what deletes which images, and what is protected
- [3. The conversation and its staged decisions](#3-the-conversation-and-its-staged-decisions) — how long a thread and a proposed action last
- [4. The engine's memory, and the record that outlives it](#4-the-engines-memory-and-the-record-that-outlives-it) — how long a finished job is answerable for

---

## 1. Token-pool rotation & pauses

The coding-agent adapter (e.g. Claude Code) is given a **credential pool** — a JSON
array in `BEEVERFORGE_AGENT_TOKENS` (`[{id, token, type}]`), falling back to a single
`CLAUDE_CODE_OAUTH_TOKEN` / `ANTHROPIC_API_KEY`. The pool exists so one exhausted or
revoked credential doesn't halt a job.

The pool is **provider-agnostic to the core**: the orchestrator never sees a token. It
only round-trips two opaque values the adapter fills — `credential` (which one is live,
for the panel) and `resume_handle` (how to continue a paused session). All Claude
specifics live in the adapter.

### The rules

**R1 — Failover is CYCLIC, not linear.** On a rate-limit/auth stop the active index
advances **wrapping around** (`i → (i+1) mod N`). A job whose sticky index sits on the
last token still comes back to the first. (The old behaviour stopped at the end of the
array and gave up — a bug.)

**R2 — Rotation CONTINUES the session; it never replans.** When we move to the next
token we hand it the just-failed **session id** (`--resume`), so it picks up where the
previous one stopped — e.g. at 80% — instead of running `claude -p` cold and redoing
work. Redoing would drain the fresh token repeating what's already done. The session
transcript is still in the box that just ran, so same-run rotation needs **no store at
all** (a store only backs the *cross-box* durable resume — R6).

**R3 — One lap, then pause.** Each token is tried **at most once per lap** (`attempts <
N`). Retrying a token that was rate-limited 200 ms ago is pointless — its window hasn't
reset. So when a full lap finds **every** token exhausted, the failover stops and the
outcome survives:
- **any** token in the lap was rate-limited → **PAUSED** (auto-resumes durably) — even if
  another token failed auth. A revoked token seen last must not turn a job that would
  self-heal on the other token's reset into a human-only hold (mixed-lap rule);
- **every** failure in the lap was auth → **ON_HOLD** (a human must fix the tokens;
  auto-retrying revoked credentials is futile).

**R3b — A pause is only believed from an ERROR.** Limit/auth detection runs **only on
error envelopes** (`is_error` / non-zero exit). The result text of a *successful* run is
the agent's own summary — a ticket about rate limiting legitimately says "429" there, and
classifying that as a pause would lap the pool and park a healthy job.

**R4 — "Come back to the first" happens across the pause, with a wait.** The meaningful
return to token 0 is **after the backoff**, not inside a lap: the durable resume starts a
fresh lap later, when a token's limit window may actually have reset. Waiting happens in
the **durable pause** (zero compute), never by sleeping inside a Fargate task.

**R5 — A limit is asked again soon, and for six hours.** The resume waits `2, 5, 10, 20` minutes,
then every `30`, on the job's main path, and past six hours the job is the operators'
(`techlead.next_try`). A reset time the agent reports WITH ITS DATE is waited for when it is later
than the next try, and the six hours begin there; "3 pm" is shown on the panel and never waited on
(no day, no clock). A CI-repair pass that hits the limit, and a job that paused before this, keep
the older pace: `30 → 60 → 90 → 120 min`, capped at 2 h (`JobWorkflow._pause_backoff`).

**R6 — Perfect resume across the pause (C2).** When a rate-limit pause finally parks the
job, the work is preserved so the resume *continues* instead of restarting:
- the **partial code** is committed and the branch pushed; the resumed run rebuilds its
  worktree from that branch (`checkout_existing`),
- the **agent session** is taken out of the box that wrote it, kept in the deployment's
  session store, and continued with `--resume` on resume (phase-scoped: an `execute`
  session is only resumed into an `execute` call).
The store is **free by default** — a directory on this machine (`BEEVERFORGE_RESUME_DIR`,
swept after 7 days). A deployment whose boxes run where the worker cannot reach them sets
`BEEVERFORGE_RESUME_BUCKET` and the session crosses through S3 instead. Neither is a switch:
**a pause costs a free deployment exactly what it costs a paid one** (#118).
Every part **degrades safely**: no box to take it from / push fails / restore fails / the
transcript is not in the box afterwards / foreign handle → a fresh restart, never a new
failure mode.

**R7 — Panel visibility.** The panel shows the **active token** as `index/N (id·fp)` — e.g.
`1/2 (secondary·a1b2c3)` — and flags `↻` when a failover happened (proof the pool rotates).
`fp` is a non-reversible fingerprint (last 6 hex of `sha256(token)`) so two tokens with
similar ids stay distinguishable **without ever exposing the secret** — the credential is
computed by the adapter (which holds the token); the core only surfaces the opaque dict. The
tile updates at **phase boundaries** (plan/execute complete), not mid-phase. A paused job shows
`⏸ paused (usage limit) — resumes after …` and holds its place: nothing is asked of a person
(ADR-0065).

### One picture

```
execute on token 1 ─ 80% done ─ rate limit
        │  R1 cyclic + R2 continue (--resume, no redo)
        ▼
token 2 continues @80% ─ rate limit ─┐
        │  R1 wrap                    │ R3: one lap, all tried
        ▼                             │
token 0 continues ─ rate limit ──────┘ → whole lap exhausted
        │  R3 → PAUSED, R6 preserves code+session
        ▼
   durable pause ─ R5 backoff 30→60→90→120m (R4: token windows reset here)
        │
        ▼
   resume: fresh lap from token 0, R6 --resume → continues where it stopped
```

### Where it lives

- `beeverforge/adapters/agent/claude_code.py` — `_invoke` (cyclic failover + continue),
  `_snapshot_session`/`_restore_session`/`_encode_handle` (C2), `_detect_pause` (regex).
- `beeverforge/runtime/temporal/workflow.py` — `_pause_backoff`, the `_lifecycle` pause loop.
- `beeverforge/orchestrator/machine.py` — `_paused`, `_preserve_partial`, `_emit_credential`.

---

## 2. Image retention & prune

Every deploy pushes a new immutable-sha image, and without a lifecycle policy they accumulate
until something fails on a full disk. Two counts bound that, and the difference between them is
arithmetic rather than taste.

| repository | keeps the last | why that number |
|---|---|---|
| `<prefix>-python` — the box image | **20** | one push per deploy, so 20 images is 20 deploys of history |
| `<prefix>-worker` — worker **and** panel | **30** | TWO images per deploy (worker `sha` + panel `sha-amd64`), so 30 is 15 deploys |

`prefix` is the terraform variable that names every resource of a deployment; it is `beeverforge`
unless that deployment's `deployment.tfvars` pins another (an installation made before 2026-08-24
pins the platform's former name, and that pin is the only place it survives).

**Why the slack matters, and why a keep-10 was raised.** `deploy.sh` pushes **before**
`terraform apply`, so consecutive failed applies leave the live pins — the worker's task
definition, the panel's service — on aging tags, and a pruned pinned tag is a
`CannotPullContainerError` on the next task start (audit finding). Ten images was five deploys of
slack for a repository that holds two per deploy. The operator's local Docker gets a
dangling-only `docker image prune -f` at the end of each deploy.

**Where a reader checks these, since they are not in this tree.** Each is a `countNumber` on an
`aws_ecr_lifecycle_policy` in `infra/terraform/alerting.tf` — one for `sandbox`, one for
`worker` — which ships with the `beeverforge-aws` add-on package rather than with the core
(`docs/STATUS.md`'s table). What is actually live is a different question from what is declared,
and during an incident it is the one that matters:

```
aws ecr get-lifecycle-policy --repository-name <prefix>-worker
```

**The rule that outlives the numbers: a retention rule must match how images are TAGGED.** A
count rule acts only on its **own** tag filter, and a registry ranks by recency — so a catch-all
"keep last N" over a repository whose tags have different cadences ranks the rare ones as old and
evicts them. Scope each rule to a tag prefix that can only select the cadence it is for, and
**preview before changing one**:

```
aws ecr start-lifecycle-policy-preview --repository-name <repo>
aws ecr get-lifecycle-policy-preview   --repository-name <repo> \
  --query "previewResults[].imageTags[]"     # <-- must NOT list a tag you release from
```

That preview is what caught a catch-all policy marking release tags for expiry before the
registry acted on it.

### Where it lives

- the add-on package's `infra/terraform/alerting.tf` — both lifecycle policies and their counts.
- the add-on package's `infra/deploy.sh` — the push, the local dangling prune, and the ordering
  the slack above exists for.

---

## 3. The conversation and its staged decisions

The tech-lead thread on the panel — what a person asked, what the factory answered, and what it
proposed doing about it — is kept in the **same store as everything else the factory says**
(`beeverforge/memory/messages.py`, through the metrics sink: on a deployment that runs `sqlite`,
the file `BEEVERFORGE_METRICS_DB` names). No database to
provision, no account, no cloud: a deployment that buys nothing keeps its conversation.

Before this, the thread lived in a JavaScript array in whichever browser tab produced it. A
refresh lost it; a second screen never had it; and a **staged suggestion** — the one concrete
action the tech-lead proposes, which a person approves by pressing it — vanished with it. That is
a wait ending in nothing, the one shape this platform is not allowed to have.

### The rules

| what | how long | why |
|---|---|---|
| a thread's messages | the **last 500 rows per project** (`messages.READ_LAST`) | it is an operator's inbox, not an archive. Older turns are still in the metrics store; they are simply not part of the conversation any more. |
| a **staged suggestion** | **12 hours** (`messages.SUGGESTION_TTL_HOURS`) | it is advice about a floor, and floors move. Long enough to survive a refresh, a second screen and stepping away; short enough that nobody presses a button whose reasoning was about yesterday. |

A suggestion also retires **before** its clock runs out, in two other ways — both folds over the
same append-only rows, decided server-side in `messages.staged`:

- **superseded** — the tech-lead has proposed something newer. Only the latest can be live: two
  buttons in one thread is a person choosing between two pieces of advice, one of which was
  written first and is therefore about a floor that has since changed.
- **answered** — somebody already pressed it. A second click on a stale page is refused rather
  than read as a second decision.

**A retired suggestion is shown with its reason, never removed.** A button that silently stops
working teaches the same wrong lesson as one that disappears — the person concludes the platform
forgot, when in fact it decided. `expired` says to ask again so the tech-lead can look at the
floor as it is now.

### Who can read the store

The store is one sqlite file (`BEEVERFORGE_METRICS_DB`), and it holds clients' messages and the
audit trail, so it is **created mode `0600`**: its owner reads and writes it, nobody else does,
whatever the process's umask (`SqliteMetricsSink._connect`). SQLite gives its `-wal` and `-shm`
files the same mode. A file that already exists keeps the mode it has; that is the operator's.

The copy `forget` takes first, under `backups/forget-*/metrics.db`, holds the same rows and is
created the same way: `0600`, whatever the umask (`SqliteMetricsSink.backup`). A symbolic link
at the store's path or the backup's is refused, naming the path, rather than followed.

Both hold on every open, not only the first: a store deleted while the panel or worker runs is
made again `0600`, and a link put at its path later is refused just the same.

On compose the worker writes the file and the panel reads it, through the one volume they both
mount (`beeverforge_state`), and both run as **one user**: root, since neither service sets
`user:` and the worker image they share has no `USER`. A deployment that runs them as two users
locks the panel out of a `0600` store; give the two the same user.

### When an expired row leaves the file

A row written with a period (a message kept under ADR-0024, an invitation, a staged suggestion)
carries `expires_at`, and every read hides it once that has passed. **Hiding is not deleting**, so
a deployment-wide schedule, `beeverforge-metrics-purge`, deletes those rows from the `sqlite` store
**every six hours** (#201): a row outlives its period on disk by at most that long. The delete
zeroes what it frees and the write-ahead log is checkpointed after it, so the row's text is in
neither `BEEVERFORGE_METRICS_DB` nor its `-wal` file afterwards, whether or not SQLite was built to
zero deleted bytes by itself. **One exception:** when another connection is reading at that moment
(the panel, mid-request), SQLite refuses the checkpoint. The rows are gone from every read, but
their text stays in the file until a later checkpoint. The purge then logs
`BEEVERFORGE_METRICS_PURGE_PENDING`, and every purge checkpoints again, even one that deletes
nothing new, so the next run that finds no reader finishes it. Each run writes one line to the
worker's log:
`BEEVERFORGE_METRICS_PURGED kind=sqlite rows=<n>`. A store with no purge of its own (`null` keeps
nothing; a table with its own TTL deletes by itself) is said as `BEEVERFORGE_METRICS_PURGE kind=…`.

The worker creates the schedule at boot, with the others (`schedule.ensure_all`), and the
durable engine's UI lists it beside the poller.

### Audit records are kept for a year

Every call to an action — allowed or refused — writes one append-only row of kind `audit` in the
deployment's metrics store (`beeverforge/observability/audit.py`), under one deployment-wide
partition. The row carries the actor, identity provider and transport, action, redacted
parameters, outcome, reason, correlation id, deployment, project and product when there is one,
and time. The local
default is the shared sqlite file (`BEEVERFORGE_METRICS_SINK=sqlite` on compose), so `beeverforge
audit` and `GET /api/v1/audit` read it without a shell; a deployment with no store configured
drops the row and behaves as it did. **A row is kept for 365 days** (`audit.RETENTION_DAYS`):
every read shows it until then, and the store's ordinary purge removes it after that. A backup
taken while it is live carries it with the rest of the metrics store, for the same keep window.

### Product conversations are kept for good

The rows of the product role's conversations (`kind="message"`) used to expire 180 days after they
were said. **They no longer expire**: a conversation is kept until a person deletes it (the panel's
delete, `product/sessions.delete`) or until the operator's bound says otherwise. The bound is
`BEEVERFORGE_CONVERSATION_RETENTION_DAYS`, a positive whole number; unset, or anything else (said
once in the log), is for good. Every place that forgot on the old constant reads the same
`transcript.retention_days()` now: the row's own stamp, the recall index, the product index
(`_forget`) and the search record. **Only conversation rows change** - invitations, staged
suggestions, `person` events and previews keep their period and this purge.

**Setting a bound later.** A bound applies to the rows written while it is set. Rows written before it
carry no expiry and stay in the metrics store and in the backups; the recall index, the product index
and the search record forget them by their date at once. To take the old rows out of the store as
well, delete the conversations, or let the bound run for its period before the rows that matter are
written again. Said here so nobody reads the bound as a purge of what was kept for good.

**The upgrade.** Rows written by an earlier build carry an `expires_at`. At the head of every purge
(`purge_expired_records`) `transcript.keep_forever()` takes it off the conversation rows, in the
column and in the row's JSON, once and idempotently: the first purge after the upgrade deletes none of
them, and logs `BEEVERFORGE_CONVERSATIONS_KEPT_FOR_GOOD rows=<n>`. If it cannot, the purge does not
run. Rows already purged cannot come back. While a bound is set the migration does nothing and the old
rows keep the period they were written with.

**Reading a table that never shrinks.** The recall rebuild pages through the table from the index's
last line (no 32,000-row ceiling) and deleting a conversation deletes its rows by the conversation's
key (no 100,000-row window); each is complete however large the table is.

**What a deletion erases.** One delete removes the conversation's rows outright from the metrics
store, every item of the product index that carries it (the lines and the distillate), its lines in
the recall index and its searches in the search record. The metrics file and the product index are
zeroed where they freed pages, merged and vacuumed, and their logs are checkpointed, so the text is in
no file afterwards (`BEEVERFORGE_METRICS_DELETE_PENDING` / `BEEVERFORGE_INDEX_SCRUB_PENDING` say when a
reader held the checkpoint off).

### Backing up what cannot be rebuilt

With conversations kept for good a lost disk is a lost memory, so a deployment that names a directory
gets a backup. `BEEVERFORGE_BACKUP_DIR` is that directory; **unset, nothing is scheduled and nothing
is written.** Set, the schedule `beeverforge-metrics-backup` (created by the worker at boot, deleted
when the variable goes) runs `back_up_product_state` once a day, and `beeverforge backup` does the
same by hand. Each run writes `beeverforge-backup-YYYY-MM-DD.tar.gz` (`0600`; a second run on the same
day replaces it) holding:

- `metrics.sqlite` - the metrics store through `SqliteMetricsSink.backup` (WAL-safe), with every
  conversation row, the people and the audit trail;
- `products/<slug>/...` - each product's state that nothing rebuilds: `shared_conversations.json`,
  the names of conversations (`sessions/`), attachments, documents, imports and the rest of the
  directory;
- `memory/<project>/...` - each project's memory directory without its derived files (the plans
  the role laid out stay).

**The keys that open sealed conversations are not in it** (`keys/` beside the registry, or
`BEEVERFORGE_KEYS_DIR`; [what rests sealed](reference/configuration.md#what-a-person-says-rests-sealed)).
Back that folder up apart, with a short life, and keep a copy of a vault or store key elsewhere:
without them the conversations and files of an archive do not open.

**Not in it, because they are rebuilt from it in minutes:** the product index (`index/`), the search
record (`searches.jsonl`) and the recall index (`recall-index.json`). A deployment whose store is not
sqlite is told in the run's line that the store's own point-in-time backup is the operator's.

`BEEVERFORGE_BACKUP_KEEP_DAYS` (default 30) is how long an archive is kept: each run deletes the
archives it named older than that, and says so. **That number is also the keep window of a deletion: a deleted conversation can still exist in a backup for up to that many days, and no longer.** Tell
whoever asks that. Copy the directory off the machine (a disk snapshot or an object-store copy in
another region); the run does not.

### Restoring a backup

1. Stop the worker and the panel.
2. Unpack the archive you chose in a scratch directory: `tar -xzf beeverforge-backup-2026-12-09.tar.gz`.
3. Put `metrics.sqlite` where `BEEVERFORGE_METRICS_DB` points (remove its `-wal` and `-shm` first).
4. Copy `products/<slug>/` over the product's state directory and `memory/<project>/` over the
   project's memory directory (under `BEEVERFORGE_LOG_DIR`); the slug is the one in the existing
   `_products/` directory.
   Put the keys folder back from its own backup, and keep the installation's key configured as it
   was.
5. Delete the product index, `searches.jsonl` and `recall-index.json` if they are there: the next
   sync and the next turn rebuild them from the restored rows.
6. **Delete again what was deleted since the archive was taken.** A restore brings back a
   conversation a person deleted after that day. The operator re-runs the deletions that were asked
   for since (the panel's delete, or `beeverforge project forget-conversations`); that is the
   price of a backup older than the keep window.
7. Start the worker and the panel.

### Where it lives

- `beeverforge/memory/messages.py` — `READ_LAST`, `SUGGESTION_TTL_HOURS`, and the `staged` fold.
- `beeverforge/observability/sqlite_metrics.py` — `purge_expired`;
  `beeverforge/runtime/temporal/schedule.py` — `METRICS_PURGE_SCHEDULE_ID`,
  `METRICS_PURGE_EVERY_HOURS`, `METRICS_BACKUP_SCHEDULE_ID`; `beeverforge/backup.py` — the archive;
  `beeverforge/memory/transcript.py` — `retention_days`, `keep_forever`, `scan`, `erase`.
- `beeverforge/api/app.py` — `GET /api/messages/{project}` serves the thread and whether the
  suggestion may still be pressed; `POST /api/messages/{project}/suggestion` performs it through
  the action layer, with the credential that pressed the button, and records the decision.

---

## 4. The engine's memory, and the record that outlives it

Two places remember a job, and only one of them forgets.

| what | how long | where |
|---|---|---|
| the **engine's** history (Temporal) | `BEEVERFORGE_ENGINE_RETENTION_DAYS`, **30 days** by default | the namespace's `WorkflowExecutionRetentionTtl` |
| the **journal** — every event a run emitted, and how it ended | until the volume is deleted | `BEEVERFORGE_LOG_DIR/<project>/<issue>-events.jsonl` |

**The image's own default is 24 hours, and that is what this section exists to correct.**
`temporalio/auto-setup` creates the namespace with a one-day retention. The pilot ran two tickets
on 2026-08-16, opened the panel ~26h later, and the floor said **"nothing shipped yet"** — a
claim, and a false one, about a day on which it shipped two. A history that evaporates overnight
cannot answer the question a floor exists to answer.

`DEFAULT_NAMESPACE_RETENTION` in `docker-compose.yml` sets it **when the namespace is created**;
auto-setup will not change one that already exists. So the worker **reconciles** it at boot
(`runtime/temporal/schedule.ensure_retention`) — a value the deployment declares and the platform
makes true, the same shape the schedules use. It only ever **raises**: an operator who set a longer
window, or a Temporal Cloud namespace under somebody's retention policy, must not have it cut by a
default they never asked for, and a boot-time reconciler must never delete history. A namespace
this credential may not administer logs `BEEVERFORGE_RETENTION_NOT_RAISED` and the worker starts.

### The journal is the answer after the window closes

`GET /api/jobs` and the **Logs** page read the journals, not the engine — which is why they still
had both of the pilot's runs when the engine had neither. For that to be worth anything the record
has to include **how a job ended**, and until #131 it did not: the journal is written by the
in-box orchestrator, while the terminal state is decided by the workflow after that box is gone.
`#89`'s file stopped at `reviewing`, so a parked job read as still-reviewing for ever. Every exit
of `JobWorkflow.run` now records its outcome (`record_outcome`), appended — the run's own states
stay true, and what it became is added after them.

### What a job that ended with no answer had done

A card whose stop nobody answered keeps what its job had done (ADR-0065). Two small files in
`BEEVERFORGE_STATE_DIR` belong to it and to the count of the places:

| what | how long | where |
|---|---|---|
| the question, its options, the documents and the branch, for the card's next job | until a new job takes it up or a person sets the card aside | `kept/<project>/<card>.json`, readable by its owner only |
| the places just given to a job, so that two doors do not give the same one | three minutes each | `lane-places.json` |

The documents are also put on a branch of the product's context repository
(`beeverforge/<card>-kept-<time>`), for a person to read. Nothing deletes that branch, nor the
card's own branch on the forge: delete them when the card is done with.

### Where it lives

- `docker-compose.yml` — `DEFAULT_NAMESPACE_RETENTION` on the `temporal` service.
- `beeverforge/runtime/temporal/schedule.py` — `RETENTION_DAYS`, `ensure_retention`.
- `beeverforge/runtime/temporal/workflow.py` — `JobWorkflow._journal_outcome`, at the one exit.
- `beeverforge/runtime/temporal/activities.py` — `record_outcome`, the append itself.
