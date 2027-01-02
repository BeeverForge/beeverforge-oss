# Operations — how a job actually runs

This is the practical companion to `docs/adr/0001` (the *why*). It documents the
*how*: what runs where, which credentials live where, what the dependencies are, and
how to onboard and run a project. Keep it current — this is the map when something
breaks.

## What runs where (and why it matters)

The single most important operational fact: **the untrusted-code environment (the
sandbox) holds only the agent's model token. Everything that can touch the board,
the remote, or a merge runs on the host, with host credentials.**

| Component | Runs on | Credentials it uses |
|---|---|---|
| Orchestrator (`JobRunner`) | host | — (coordinates) |
| Tracker (`gh issue view/edit/comment`) | host | `gh` auth (board token) |
| Forge PR (`gh pr create`) | host | `gh` auth (forge token) |
| Branch push (`git push`) | host | host git creds (SSH key / gh helper) |
| Sandbox (worktree/container) | host daemon | — |
| **Agent (the executor role, on whichever harness serves it)** | **inside the sandbox** | **the harness credential only** |
| Validation commands | inside the sandbox | — (test config / stubs) |
| Product role (the owner's conversation) | the worker, in a view of its own under the repository cache | the harness credential only |

Why: the agent runs arbitrary code autonomously. If the board/forge/merge token
were reachable from there, a bad run could move production. So those stay on the
host; only the harness's own credential is injected into the sandbox, and only for the job's
lifetime. This is the ADR floor made real, not a prompt.

The product role is the one agent that runs on the PERENNIAL half — the worker process, not a
box that dies with its job — and it reads the product's sources from the repository cache
(`BEEVERFORGE_REPO_CACHE`). So what a turn leaves under that cache is bounded, not merely aged
(#369): an unmoved source costs one question to its forge and no checkout, and one brought up
less than `BEEVERFORGE_SOURCES_FRESH_SECONDS` ago (60 unset) costs no question at all; at most
`BEEVERFORGE_SOURCES_PARALLEL` sources (8 unset) are brought up at once; a key parks at most
two displaced snapshots; the purge runs whether or not a sync succeeded; a filesystem that cannot
hardlink is said out loud. A job on the worktree box whose project is registered by clone URL
adds its worktree to that key's served checkout, so the cache keeps the checkout as it is while
the job's worktree is on disk — until the box removes it, for at most the run's ceiling plus an
hour, about 38 h at the defaults — and says so with an `BEEVERFORGE_CACHE_HELD` line naming the
worktree (#747). Jobs that start meanwhile are given a second checkout of the key, under
`.beside/` in the same directory, at the base as it is now (#93). In compose the cache has a volume
of its own (`beeverforge_repos`) for
the toolbox's reason — a cache that fills must not take the registry and the board with it — and
the one-machine door names it under `~/.beeverforge/repos` rather than the system's temporary
directory. `tools/measure_a_turns_footprint.py` measures all of it, turn after turn.

**The role is the axis; a vendor's binary is not.** Which harness runs the executor is a registry
entry (`beeverforge/adapters/agent/registry.py` → `HARNESSES`), and which variable carries its
credential is that harness's business — `box.env` names what the box may receive. This page names
roles for that reason; where it shows a concrete variable, that is one deployment's answer and not
the platform's.

## The run flow (one ticket)

Maps 1:1 to the `JobState` machine. `beeverforge run <project> <issue>` drives:

A whole run may last up to 36.5 hours at the defaults (18.5 hours with the old two repairs):
`setup:`, the agent's call, five repairs, and six validations of four gates at their 30-minute
default; it moves with `BEEVERFORGE_AGENT_TIMEOUT` (`docs/configuration.md`).

1. **get_ticket** — host: `gh issue view` → parsed into a `Ticket`.
2. **SPEC_VALIDATION** — host, deterministic: acceptance criteria present? no
   scope contradiction? Fail → `gh` labels the issue `beeverforge:needs_refinement` + a
   comment with the reason, and the job stops.
3. **PREPARING** — the sandbox is created: an ephemeral clone/worktree on a fresh
   `beeverforge/<issue>` branch off the manifest's `base_branch`. On the worktree box the worktree
   is marked as a running job's, and the repository cache does not swap the checkout it stands on
   until the worktree is removed (at most the run's ceiling plus an hour, about 38 h at the
   defaults; `BEEVERFORGE_CACHE_HELD` in the log says so); a job that starts meanwhile gets a
   second checkout (#93).
4. **IMPLEMENTING** — the **executor** role runs *inside* the sandbox, on whichever harness
   this project declares, and edits code.
5. commit — the orchestrator commits the agent's work on the branch. New, untracked binaries
   and archives at the repository root (`*.whl`, `*.tar.gz`, `*.zip`, executables) that the card
   does not name are left out of the commit, stay in the worktree, and are listed in the job's
   journal and the pull request.
6. **VALIDATING** — the platform (not the agent) runs the manifest's validation
   commands in the sandbox and reads exit codes. Touched components come from the
   real diff.
6b. **REPAIRING** (bounded) — if validation fails, the agent gets up to
   `repair_max_attempts` fix passes (5 unless the project says otherwise; each: repair →
   commit → re-validate). Only if it still fails does the job fail. After a pass that finishes
   and leaves the tree as it found it, the gates run once more; if they still fail no further pass
   is made and the card is held with what the agent said. Gates that only reached their
   time (`timeouts.gate_minutes`) name nothing to fix, so the job stops without a pass.
   Where the red gate runs `pytest`, a repair is checked first on the tests that failed and the
   test files of what it changed, by the gate's own command. Green there, every gate runs in
   full, and only that run lets the pull request open. The journal's `validation` event carries
   the command that ran, and says `only the tests the repair can have changed` for a narrowed
   one. The gates run in full straight away when a changed file cannot be matched to its tests.
   Each pass is handed the gate's output: for a `pytest` gate, everything it printed about the
   failed tests, at most 40,000 characters for each gate (past that the middle of the longest
   tracebacks is left out, and the text says so); for any other, its last 40 lines.
7. **REVIEWING** (optional) — the **reviewer** role, read-only, gets only
   spec+diff+validations → a structured verdict.
8. **push + PR_OPEN** — host pushes the branch and opens the PR (`gh pr create`);
   the PR body carries the validations, the review, touched components, and cost, and, last,
   the implementing agent's own account quoted as its claim, with one line for each later pass.
   The issue is labelled `beeverforge:pr_open`.

Beyond the PR (D-12 — **built**): merge→staging, tag→prod, observe, notify. It is
`beeverforge/orchestrator/promotion.py` → `PromotionRunner`, built by `beeverforge/factory.py`
and driven post-merge: `promote()` walks every pre-production stage the manifest declares, in
order, observing each; then it **stops** and parks at `AWAITING_PROD_APPROVAL`, because
production is a person's gesture whatever the client calls it. `release_prod()` tags, observes,
and on a red production rolls back. A project that declares no environments finishes at the merge
and is told so, rather than parking on a gate nobody can open.

## Visibility & no silent hangs

The headless agent is **not** a black box, and stalls fail loudly:

- **Transcript.** The agent runs with `--output-format stream-json --verbose`; every
  action (edit, command) is a JSON event. The full stream is captured and, when a
  `log_dir` is set, written per job to `<repo>/../.beeverforge-logs/<project>/<issue>-execute.jsonl`
  (and `-repair.jsonl`). That file is the record of exactly what the agent did.
- **`--max-turns`** caps the agent loop — it cannot run forever.
- **Timeout.** Every `sandbox.run` has a timeout; a hang is killed and surfaces as a
  failed job, never a silent stall.
- **Explicit permissions.** `--permission-mode acceptEdits` + `--allowedTools`:
  anything outside the grant is denied, not left waiting on an approval nobody will
  give.
- **What a role tells the operators.** When the product owner or the Tech Lead meets something only
  the factory's operators can fix — a defect of the platform, a credential or a permission it
  lacks, a pipeline or branch rule it cannot change — it reports it itself (`beeverforge/ops/notice.py`) and
  never sends the person to do so. Look for it in three places: the `BEEVERFORGE_OPERATOR_NOTICE`
  log line (always, with the notice's id, the card, the conversation, what was seen and the
  person's words, credentials scrubbed); the project's messages on the panel
  (`/api/messages/{project}`), as an open question with the token `notice:<day>:<digest>` —
  answer it "Resolved" or "Not the factory's" and the person is told in the conversation it came
  from; and, for a project whose channel is not the panel, that channel. A notice about a card also
  leaves a comment on it. One defect is one notice a day (the same card, or the same words in the
  same conversation). A project's inbox takes the first 20 of a day one by one; the next ones are
  gathered, a line each, in one notice answered once for all of them
  (`BEEVERFORGE_OPERATOR_NOTICE_BOUND` in the log names each and the notice that holds it).

### The job journal (structured, queryable)

Beyond the raw transcript, every meaningful step is emitted as a structured
`JobEvent` (kind = state / agent_action / validation / review / pr / note / error)
to a pluggable sink. The CLI writes them to
`<repo>/../.beeverforge-logs/<project>/<issue>-events.jsonl`. This is the backbone for
"ask the framework how development is going — including what the agent is doing":
the agent's tool uses (e.g. `Edit: app/health.py`, `Bash: pytest`) are journaled as
`agent_action` events, so a future conversational surface (and the evals layer) can
answer from structured data instead of scraping logs. Sinks are pluggable —
file/in-memory now, Postgres later — behind one `EventSink` Protocol.

### Exporting telemetry to OpenTelemetry

`BEEVERFORGE_EVENT_SINK=otel` and/or `BEEVERFORGE_METRICS_SINK=otel` select the `otel` rows; nothing
set keeps the journal and metrics store as before. A selected `otel` sink REPLACES them: the file
journal (`event`) and the metrics store (`metrics`) are what the panel reads, so it has nothing new to
show from the one that was replaced, and people registered by invitation need
`BEEVERFORGE_METRICS_SINK=sqlite`. `BEEVERFORGE_OTEL_ENDPOINT` is the collector's
base URL and `BEEVERFORGE_OTEL_HEADERS` comma-separated `Header=credential-reference` pairs resolved
through the credential store (never logged). Over OTLP/HTTP JSON, `event.otel` POSTs each
`JobEvent` to `/v1/logs` (message body; `ts`/`job_id`/`ticket_id`/`kind`/`data` attributes;
`error`/`warning` as ERROR/WARN) and `metrics.otel` POSTs each `MetricRecord` to `/v1/metrics`
(`beeverforge.records` gauge of 1 with `project`, `ticket`, `kind`, `role`, `model`, `harness`,
`state`, `pr_url`, `knowledge`, `served_model`, `paid_by`, JSON `read_again` and `extra`
attributes, plus one `beeverforge.<field>` gauge per numeric measurement field; a card's title is
never sent). The endpoint must be `https` or loopback `http`; redirects are not followed. A failed
export is a warning naming the collector and status, never a failed job.

Speed note: the first run is slow (cold caches — `pip install` / `npm ci` + the
full suite). A **persistent dependency cache** is available and off unless you ask for it: set
`box.cache_volume` in the project's registry entry and the container box mounts that Docker
volume at `/cache` (`beeverforge/adapters/sandbox/container.py`), so it survives every job while
the code state stays ephemeral. It is unset by default because sharing one cache across projects
is a deployment's decision — a shared volume is a channel between two clients' builds.

**Mounting it is all the platform does.** Nothing here redirects a package manager into `/cache`:
that is the project's `setup:` commands and the variables its `box.env` names (a `PIP_CACHE_DIR`
or an `npm_config_cache` pointing at `/cache`). Declaring the volume and expecting the install to
get faster on its own buys an empty directory.

## Prerequisites

Host tools (the orchestrator shells out to these):

- **Python ≥ 3.12** (the platform itself; `make install`).
- **git** — worktrees, clones, push.
- **Docker** — only for `--sandbox container` (the production path).
- **`gh`** — the GitHub CLI, authenticated (`gh auth login` or `GH_TOKEN`). This is
  the board + forge credential. Least privilege for a real deployment: a bot
  account / GitHub App with issues:write, pull_requests:write, and push to feature
  branches — **not** merge on protected `main`.
- **a harness** — the CLI the roles run on, and which one is a registry entry
  (`harness:`, per project or per role). `beeverforge/adapters/agent/registry.py` →
  `harness_binary` answers which executable a kind shells out to, and
  `beeverforge doctor <project>` reports it missing by that name rather than by a fixed one.
  Its credential is its own: `box.env` names the variables the box may receive, so a deployment
  that authenticates through a gateway declares that instead. For the container path the
  variables are injected as env into the container; for the worktree path they must be in the
  host env.

## Board access, concretely

- **Read:** `gh issue view <n> --repo <owner/name> --json number,title,body`
- **Move:** the card's **Status column** is the movement. `set_state` asks the board first
  (`beeverforge/adapters/tracker/github_project.py` maps every `JobState` to a column name), and
  only when there is no board, or the board refused the move, does it fall back to the
  `beeverforge:<state>` label — `gh issue edit <n> --add-label beeverforge:<state>` — and log
  `BEEVERFORGE_BOARD_MOVE_FAILED`. The fallback exists because a card stuck in its old column
  while the platform records the transition as done is a silent forever-wait for whoever watches
  the board. Both live behind the one `TrackerAdapter.set_state` seam
  (`beeverforge/adapters/tracker/github.py`), plus `gh issue comment` on refinement.
- **PR:** `gh pr create --repo <owner/name> --head beeverforge/<n> --base <base> ...`

Provider axes are independent (`tracker` / `forge` / `ci`): GitHub fills all three
here, but a project may set e.g. Jira tracker + GitLab forge in its registry entry.

### The board columns (Status options) — names must match EXACTLY

The framework moves a card by matching `STATUS_MAP` to the board's Status **option
names, case-sensitively** (`beeverforge/adapters/tracker/github_project.py`). A GitHub Projects
board driven by the framework needs these six single-select Status options, and takes a seventh,
*Needs Review*, when it has one:

| Column | What it means | Who acts |
|---|---|---|
| **Backlog** | Not started; not yet queued. | you (drag to TO-DO to run) |
| **TO-DO** | Queued — the poller picks these up (one at a time). | the framework |
| **In progress** | Running (or a rate-limit **pause**, which auto-resumes). | the framework |
| **In review** | PR open / merged / promoting — being overseen. | the framework |
| **Needs Review** *(optional)* | PR open, **waiting on a person** — their review, or the click that merges it. The factory's own review may have rejected it (the PR says so). | **you** (review, merge) |
| **Needs Tech Intervention** | **Parked, waiting on YOUR decision** — the ticket comment says what. | **you** |
| **Done** | Completed. | — |

**An existing board's column is renamed once, after the upgrade:** `beeverforge act board_rename_column -p <project> -P key=needs_action -P name="Needs Tech Intervention"`. Until it runs, a board that still says *Needs Action* works as before. The act renames the column and nothing else (every card stays where it is), says so when it is already named, and refuses when another column has the name. It renames a local board and an Azure Boards board; on GitHub Projects and Jira rename the option or status by hand.

**`Needs Tech Intervention` is required.** `beeverforge project init` creates a NEW board with all seven
options; on an **existing** board add it **by hand in the GitHub UI** — the API mutation that
edits a Status field (`updateProjectV2Field`) re-mints every option id and drops every card's
Status assignment, which is worse than the click it saves. Name it exactly `Needs Tech Intervention` (a board that still says `Needs Action` keeps working) (a
red colour, placed after *In progress*, reads best). It's where `needs_refinement` / `on_hold` /
`failed` land, so a ticket that needs you never hides among the un-started Backlog items.
Until the column exists, those states **fall back to Backlog** (safe, old behaviour) — so a
missing column degrades, it never breaks; but you lose the at-a-glance "these need me".

**`Needs Review` is optional.** It keeps a pull request that only waits for a person apart from
the cards that are stuck. It covers the whole human gate at the pull request, the review and the
merge click: the factory has one gate there and does not tell the two waits apart, so a pull
request you approved and have yet to merge stays in *Needs Review* until it is merged. A board without the option puts those pull requests in `Needs Tech Intervention`,
as before; add it by hand, the same way, between *In review* and *Needs Tech Intervention*, to opt in — an
option of exactly that name is used without a `columns:` entry. The platform's own board (no
GitHub) gets it when you re-run `beeverforge project init`, which adds the missing column in
place and renames nothing (when another of its columns is already called *Needs Review*, it adds
none and says so: name `needs_review` under the tracker's `columns` option to opt in); on Jira and Azure Boards the factory moves cards there only when
`status_map` (Jira) or `columns` and `state_map` (Azure) name it for the `needs_review` key.
Opting in moves no card: a pull request already in *Needs Tech Intervention* waiting on a reviewer stays
there until the factory next moves it (a re-review sends it to *Needs Review*; the merge sends it
to *In review*, and it reaches *Done* once the change is delivered, at once when the project's
`.beeverforge/project.yaml` declares no `post_merge_deploy:` and no `environments:`); on GitHub
Projects, Jira or Azure Boards you can also move it there by hand.
Triage's *waiting too long* finding covers a pull request left there as it covers a park; the
product role's review of parked cards does not list it, because it has nothing to diagnose
(ADR-0019 §6).

### What a GitHub board spends of the GraphQL budget

GitHub gives a credential 5,000 GraphQL points an hour. A call costs the requests its connections
may need, divided by 100 and rounded, at least 1; REST calls spend another budget. The floor's
"N of 5000 left" is the whole credential's, so anything else using it is in that number.

The figures below are **computed** from the queries and their schedules, not measured on a
deployment: one operator with the panel open, one card running, a board of 300 cards (3 pages of
100) and at most 100 open issues. A board read costs one point per 100 cards, closed ones included.

| Who reads | How often | Points/h before | after |
|---|---|---:|---:|
| Budget probe, panel (`/api/budget` and the floor) | each once a minute | 120 | 12 |
| Budget probe, worker (poller tick, history round) | 3 min and 15 min | 28 | 12 |
| Board's id and Status options | at most once in 5 min | 12 | 12 |
| Tech lead's look, only in `session` mode | 3 min: changed issues (2) + board (3) | 100 | 100 |
| Card moves (6 assumed): add the card, find it, set its column | 6 points a move, now 3 | 36 | 18 |
| Board read before a move (decides it) | 6 × 3 | 18 | 18 |
| The job reading its card and thread (about 20 assumed) | 1 each | 20 | 20 |
| Merge watch of the card's pull request (first hour) | 2 min, about 4 calls | 120 | 120 |
| Board page in the panel (6 openings assumed) | board 3 + open 2 + closed 1 | 36 | 36 |
| Comments on cards (the listing is REST; a commented card's thread costs 1) | 1 min | 10 | 10 |
| Work-item history, only with a metrics sink | 15 min | 16 | 16 |
| Poller's pickup read, only with a free slot (none here) | 3 min × 3 | 0 | 0 |
| Panel's stream, job list, inbox, coordinator (no card waiting on a person) | 2–20 s | 0 | 0 |
| **Total** | | **516** | **374** |

Two readers that only show the board share one board read for 30 seconds within one process (the
panel's board page and the factory health read). A read that decides a write always asks GitHub,
and any write by the process drops the shared copy. The budget probe is kept for 5 minutes while
more than 800 points are left.

**When the budget falls fast, the log says so (#1472).** `BEEVERFORGE_GITHUB_BUDGET_FALLING` is a
warning that the budget fell faster than 1,500 points an hour between two reads at least 4 minutes
apart. It lists the `gh` calls that process made in between, by kind, with their points (the stated
cost where the answer carries one, else 1, which may be too little), and how many points they do not
account for. The worker and the panel server each judge their own reads and count only their own
calls, so read both logs for the same minutes and add what they list. What is left after that was
spent by something else using the same credential: an agent's own `gh` inside a job (the job's
transcript shows its commands), another tool, workflow or deployment on the same account or App
installation, or a much larger board than the table assumes. It is said once per credential per
hourly window, and again while the next read still shows a fast fall. A fall that ends in GitHub
refusing the call is reported by `BEEVERFORGE_GITHUB_GRAPHQL_HELD`, not by this warning.

## Bot identity & credentials (provider-agnostic)

The agent acts as a **distinct bot identity**, not as you. Two separate pieces:

- **Actor** — `BEEVERFORGE_BOT_NAME` / `BEEVERFORGE_BOT_EMAIL` (the git commit author). Falls back
  to "BeeverForge Bot" / `beeverforge-bot@localhost` (`credentials.bot_identity`).
- **Credentials — one per axis** (the axes are independent):
  `BEEVERFORGE_BOT_TOKEN` is the default for GitHub projects and for projects that name no
  vendor; `BEEVERFORGE_TRACKER_TOKEN` / `BEEVERFORGE_FORGE_TOKEN` override it per axis. A vendor
  that names its own variable reads that one, or the `token_env` the project names, and never
  the pair (Jira: `JIRA_API_TOKEN`; Azure DevOps: `AZURE_DEVOPS_PAT`). Each
  token is opaque; how it's minted is per-provider (GitHub App installation token,
  GitLab access token, Jira API token, bot PAT). Tokens come from the env, never the
  registry. `None` → ambient CLI auth (dev only).

Least privilege on these tokens is the real control: a bot whose token cannot merge
protected `main` cannot merge it, regardless of what any prompt says.

The **coding-agent** credential pool (`BEEVERFORGE_AGENT_TOKENS`) is separate from these bot
tokens, and its rotation / rate-limit-pause / resume behaviour has exact rules — see
[`rotation-and-retention.md`](rotation-and-retention.md) (which also documents the image
prune/retention rules). The core never reads an agent token; it only round-trips opaque
`credential` (panel visibility) and `resume_handle` (session continuation) values.

### Getting the token from a GitHub App

1. Create and install the App per **[docs/setup/github.md](setup/github.md)** — the
   permission table lives there and only there (this page used to carry a third, divergent
   copy; a guard test now forbids that).
2. Come back with the **App ID**, the **private key** (.pem) and the **Installation ID**.
3. App installation tokens are short-lived (~1h), so mint one on demand:

   ```bash
   export BEEVERFORGE_GH_APP_ID=...            BEEVERFORGE_GH_APP_KEY=~/beeverforge-bot.pem
   export BEEVERFORGE_GH_APP_INSTALLATION_ID=...
   export BEEVERFORGE_BOT_TOKEN=$(beeverforge bot-token)   # RS256-signs an App JWT, exchanges it
   export BEEVERFORGE_BOT_NAME="BeeverForge Bot"  BEEVERFORGE_BOT_EMAIL="beeverforge-bot@yourco.com"
   ```

   (A bot PAT in `BEEVERFORGE_BOT_TOKEN` works too, skipping the mint — simpler, less clean.)
   Token acquisition is GitHub-specific and lives in the GitHub adapter; the core only
   ever sees the opaque `BEEVERFORGE_BOT_TOKEN`.

### Which transports the core's git calls may use

Every git call the core makes on the host that reaches a remote (`clone`, `fetch`,
`ls-remote`, `push`, `remote set-url`) carries pinned transport settings, built in one place,
`beeverforge/gitpin.py`. Those calls may use only:

- **https** and **ssh**: the GitHub and Azure DevOps forges, and `git@…` / `ssh://…` remotes;
- **file**, for user-initiated calls: any path or `file://` URL the core is handed, including the
  local forge and the worker's cache. Git treats top-level calls started by the core as
  user-initiated; recursive submodule clones are refused, as with Git's default
  `protocol.file.allow=user`.

**ext**, **fd**, **http**, **git**, **ftp** and **ftps** are refused whatever the machine's
git configuration says, and any other protocol is refused by the `protocol.allow=never` default.
A `-c` overrides only the same key, so the pin sets that default and each of these transports by
name, before the subcommand: a machine's `protocol.ext.allow=always` does not let a remote named
`ext::…` run a command on the host. Remotes on plain `http://` or `git://` are refused too; use
`https://` or ssh.

Known gap: a `GIT_ALLOW_PROTOCOL` environment variable in the core's environment still
overrides these settings. Do not set it for the core's process.

This is the first slice of #143. The core's local git calls (`add`, `commit`, `rev-parse`, …)
and the shell-string git commands the core sends into the box are later slices of #143 and
are not pinned yet.

### Which git calls ask no credential helper

A git call the core makes on the host with the deployment's own forge credential runs with
git's credential helper list cleared (`credential.helper` set to empty, appended through
`GIT_CONFIG_COUNT`, built in `beeverforge/gitcredential.py`). These calls are:

- the repository cache's `ls-remote`, `clone` and `fetch`, and every git process of the sparse
  cache, including the blob fetches a partial clone makes later;
- the worktree box's and the container box's fetches from the forge URL (the base, a resumed or
  reviewed branch, and the rebase);
- every other clone, probe, fetch and push made with a forge token: the product role's writes to
  the context repository (requirements, decisions, facts, distillates, documents, capabilities,
  imports), the knowledge pipeline's fetch and publish, the onboarding's context and manifest
  proposals, the context declaration and seeding, the tech lead's checkouts, the boxed job's
  clone, and the preview's head probe, clones and fetches. A push to an `origin` that one of these
  clones wrote down carries the same credential, so it is treated the same way.

A call is treated this way when its URL carries any user part, not only `user:token`:
`https://<user>:<token>@…`, as both the GitHub and the Azure DevOps forge hand it to git, and a
user name alone (`https://<token>@…`, `ssh://git@…`) too, since a token can be passed as the user
name and a name cannot be told from a token. A URL with no user part, such as a
`forge: local` path, keeps the machine's configuration. A module that builds its own environment
for git keeps every entry of it; the empty helper is appended after the entries it counts.

A helper set in the machine's system or user git config (macOS's Command Line Tools set
`osxkeychain`) is then never asked to store, return or erase the deployment's token, so the token
does not reach the operator's keychain and no helper can hand git a credential the deployment did
not choose. A `credential.helper` a deployment sets itself through `GIT_CONFIG_COUNT` is
overridden on these calls too; its other entries are kept.

The push to the person's own `origin` (no forge URL) keeps the person's helper, since that is
their own credential. The push with the forge URL reads no system or user config at all.

### PR posture (merge policy)

Default `merge_policy: human` — the bot opens the PR, posts the reviewer's verdict
as a real PR review, requests the manifest's `reviewers`, comments the ticket, and
stops (card → In review). `merge_policy: auto` merges only when the review is not
rejected, all validations pass, and no touched component is high-risk.

Under `auto`, the bot **merges on the current base** (ADR-0003): right before merging it
rebases the branch onto the latest base; if the base moved it re-runs every gate on the
rebased result and re-pushes, then merges. A textual conflict, or a rebase whose gates fail,
gets one builder pass first. What that pass wrote is validated and reviewed again before it may
merge; a conflict only in files the manifest names as `derived_files` is settled by their commands
instead, with no model. If that does not settle it, the card is built once more from the current
base, and the branch it had is kept aside. What is still not settled holds for a human, who is asked
whether the factory tries again or skips the card, and never for a rebase. It never crashes. A pull
request that conflicts later, while it waits to merge, gets the same pass from the merge watch,
under either policy; with `human`, the person still merges.
After a pass on the walk that opens the pull request, a new review of what it wrote decides, or a
person (ADR-0003, amended).

### Branches the platform creates in a driven repo

- `beeverforge/<issue>` — one per ticket, squash-merged then deleted. Expected. A deployment that sets
  `BEEVERFORGE_JOB_BRANCH_PREFIX` has `<its prefix>/<issue>` instead
  ([configuration](reference/configuration.md)).

### What the platform writes into a project's CONTEXT repository (never the driven repo)

- `.okf/repos/<owner>--<name>/` — **unless the project declares `knowledge_map: false`**
  (ADR-0017, default flipped to `true` by ADR-0035) or has no `product.docs_repo` declared. Holds
  the generated module map (`modules.yaml` + `manifest.yaml`) and nothing else, one commit per
  merge that changes sources, alongside the onboarding `docs/` already there. Never touches the
  driven repo at all — publishing there would trigger the repo's own deploy and put every open PR
  behind, which is exactly what the context repository sidesteps. Safe to delete at any
  time; the next source-changing merge republishes it, and no job depends on it — since ADR-0023 a
  job derives its own map from its own checkout.

### Branch-protection standard (driven repos)

Set this once on the default branch of every repo the platform drives — it enforces the
PR flow without blocking autonomy (ADR-0003):

```bash
gh api -X PUT repos/<owner>/<repo>/branches/main/protection --input - <<'JSON'
{
  "required_status_checks": null,
  "enforce_admins": false,
  "required_pull_request_reviews": { "required_approving_review_count": 0 },
  "restrictions": null,
  "required_linear_history": true,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
```

- **PR required, 0 approvals** — every change goes through a PR, but a required *human*
  review would break autonomy; the pipeline's automated review + gates are the quality bar.
- **Linear history** — squash/rebase merges only (the bot squash-merges).
- **Grant the bot GitHub App "Checks: Read"** — the CI-aware loop reads the PR's check
  states (`forge.pr_ci_status`); without this permission the App gets "Resource not
  accessible by integration" and the loop can't see a red CI (it degrades to the merge-only
  happy path, never crashing — but the *repair* trigger stays dormant). Set it in the App's
  settings → Repository permissions → **Checks: Read-only**, then accept the permission on
  the installation.
- **Grant it "Actions: Read" too** — GitHub says which checks are the repository's own workflows
  only to an App that may read Actions. Without it the checks are still read as green or red, but
  each one's kind is unknown and no workflow log can be read, so a red Actions check is handed to
  a person instead of being repaired from its log. The worker's log says so once per pull request
  (`BEEVERFORGE_GH_NO_ACTIONS_READ`), and `beeverforge doctor` says it on a `ci_read` line. The
  full table, which asks for Actions at the level the re-run of a failed job needs, is in
  [docs/setup/github.md](setup/github.md).
- **Enable repo "Allow auto-merge"** — `gh api -X PATCH repos/<owner>/<repo> -f
  allow_auto_merge=true`. Without it, `gh pr merge --auto` cannot arm and the merge fails
  ("base branch policy prohibits the merge") the moment required CI is still pending — the job
  holds instead of waiting. This bit us live (a production client had it off); it's part of the standard.
- **Require the CI status checks** (ADR-0004) — with the CI-aware repair loop in place, a red
  CI on the bot's PR is *reacted to* (repaired), not merged past. Set `required_status_checks`
  with `strict: true` and the check contexts. **This is per-project config, never baked into
  the framework** (the platform reads whatever checks exist via `pr_ci_status` — zero coupling
  to any project's check names). Two rules when choosing the contexts:
  - **Only checks that run on EVERY PR.** A path-filtered or otherwise conditional check
    (e.g. a `terraform` job gated on `paths:`) would sit `pending` forever on a PR that
    doesn't trigger it — a dead block. Exclude those.
  - **Prefer deterministic checks.** A flaky check (e.g. slow end-to-end) makes the CI-repair
    loop chase failures that aren't code bugs. Require the fast, reliable gates; leave flaky
    ones advisory. On GitHub, and on Azure DevOps (where the failed build policy is re-queued), the first
    repair of a red required check whose failing log names no
    file the pull request changes re-runs the failed jobs instead of launching an agent, and says
    so on the pull request (ADR-0004, amendment 2026-10-20). That re-run spends one of the two
    repair attempts, and the next attempt launches the agent, so a check that keeps failing still
    costs an agent pass and then parks the card. Deterministic checks are still the advice.
- **Admins not enforced** — an operator can still intervene by hand.

Also enable **auto-delete of head branches on merge** (repo setting, not branch protection),
so merged `beeverforge/<id>` branches don't accumulate — the remaining `beeverforge/*` branches then always
equal the open PRs, which keeps "what's in flight" readable at a glance:

```bash
gh api -X PATCH repos/<owner>/<repo> -f delete_branch_on_merge=true
```

## What the factory can do on each forge

A forge's adapter declares what it can do beyond opening and merging a pull request, and the factory
asks for nothing that is not declared. `beeverforge doctor` prints what is missing for a project on its
`forge_limits` line, with a note when the project's manifest asks for something on that list. A card
that stops because of one of them says which. A local repository has no pipeline and no rules, so for
its gates and its runs the answer is that there are none.

| The factory can … | GitHub | Azure DevOps | a local repository | without it |
|---|---|---|---|---|
| list the checks a branch requires before a pull request is open | yes | yes | yes | a check that only a person can settle is first met by a card |
| merge a change on the pass of the check `merge_verified_by` names | yes | yes | no | a change whose review could not verify it waits for a person |
| merge a change only at the commit that was checked | yes | yes | yes | the merge the watch would make is not made, and the card waits for a person |
| read what a failing check reported | yes | yes | no | a failing one stops the card for a person, who reads it on the forge |
| read why a check failed, or that it never started | yes | no | no | the check is named with its link, and a person reads the reason on the forge |
| run a failed build again | yes | yes | no | an agent is sent to repair it, and a person runs it again on the forge when no change to the code settles it |
| run a review check again | yes | no | no | a person runs it again on the forge |
| read the review comments on a pull request | yes | yes | no | a person says what to change with `adjust` |
| reply to a review thread or resolve it | yes | no | no | where every conversation must be resolved before a merge, a person resolves them |
| read who merged or closed a pull request | yes | yes | no | the card says that it ended and names nobody |
| show a pull request's reviews and why its merge was refused on the panel | no | no | yes | the pull request's own page on the forge shows them |
| claim a card so that no other deployment starts it | yes | yes | yes | `shared_board` is refused, and one deployment works the board |
| release the claim a stopped job left on a card | yes | yes | yes | a person deletes the claim on the forge |
| list the files a pull request changed | yes | yes | yes | a delivery is announced without them |
| link to a file as it is at one commit | yes | yes | no | a delivered document is named without a link |
| read the runs of a deployment pipeline, or why one failed | yes | yes | yes | only the run of the merge commit itself is watched, and a failure is told without its log |
| list what a pipeline run published | yes | yes | no | a criterion that waits for a published artefact is left for a person to confirm |
| read how each test of a pipeline run came out | yes | yes | no | the evidence of a card's tests is asked of a person |
| list a repository's merged pull requests for the published delivery record | yes | yes | no | that part of the record says it is not available |
| list a repository's releases for the published delivery record | yes | no | no | that part of the record says it is not available |
| create a repository | yes | yes | yes | a person creates the context repository and names it |
| read what protects a branch | yes | yes | no | `beeverforge certify` reports it as unknown, which is not a pass |
| read what its own credential is granted | yes | no | no | `beeverforge certify` reports it as unknown, which is not a pass |
| list the published releases of the platform | yes | no | no | `beeverforge certify` reports the newest release as unknown |

## Ticket format

Tickets are GitHub Issues. The body uses optional YAML front-matter + markdown
sections (the parser is `beeverforge/adapters/tracker/parse.py`):

```markdown
---
depends_on: ["#134"]
base_branch: main
relevant_docs: ["docs/architecture/reconcile.md"]
---
## Objective
One clear sentence of what to build.

## Acceptance criteria
- a verifiable statement
- another one (ideally test-backed)

## Out of scope
- things the agent must not touch
```

No acceptance criteria → the SPEC_VALIDATION gate bounces it to refinement.

- **`base_branch`** is where the job starts and where its pull request is opened against —
  stacked work, a ticket whose predecessor is still in review, names the predecessor's branch.
  When the worker's clone does not hold that branch it is read from the forge, and a branch the
  forge does not have either is refused by name before an agent starts: the job never runs
  against another base instead (#354). Absent, the manifest's `base_branch` is used.
- **`depends_on`** holds a card at pickup **until every card it names is delivered**. It stays in
  the TO-DO column, with the cards it waits for and why written on it, and starts by itself on the
  next scan after the last of them is delivered: nobody approves it again. A card it names holds it
  while it is open anywhere (in the column, in the backlog, running, in review or parked), and also:

  | The card it waits for | What is said on the card that waits | What ends the wait |
  |---|---|---|
  | is merged, and a deploy or a stage the project declares after the merge is not green yet | merged and not delivered | the delivery, by itself |
  | was split into other cards | it waits for every part | the delivery of every part, by itself |
  | was closed without being delivered (not planned, a duplicate) | that, by its number | a product admin |
  | is not found by the tracker | that, by its number | a product admin |
  | could not be read, or its record could not | nothing for the first reads, then that | the read that answers |

  The two a product admin ends used to let the card start. A product admin ends a wait by telling the product owner
  "#134 does not wait for #146", or which card it waits for instead (`product_correct_split`); the
  factory never removes one. Cards that wait for nothing go on past it. A delivered card holds
  nothing. If the running jobs cannot be listed, the scan fails and is retried rather than starting
  the card. A card in the column or running is asked about without a read of its own, and the
  worker's log names the held card and what it waits on (`BEEVERFORGE_PICKUP_WAITS`, and
  `BEEVERFORGE_PICKUP_BLOCKED` for the table above). A split's parts, whose predecessors the split writes into
  `depends_on`, start one at a time. A circle of waits holds every card in it and every
  card that waits on one, at the pickup and at a start by name, `force` included: none of them can
  be delivered first, and each is told the circle on its card. A product admin ends it by telling
  the product owner what one of them really waits for. A breakdown never files one, and an edit
  that would close one is refused with the circle. You can still stack the work with `base_branch`. One ref may be written bare (`depends_on: "#7"`) or as a list; any other
  shape (a bare number, a mapping) is read as no dependency, with a warning naming the card.
- **The queue is the authorisation to start, and it can be given ahead.** A card in the TO-DO column
  may start; the card's record says who put it there and when (`promoted`). Cards can be authorised
  together while some still wait for others, and each starts when what it waits for is delivered. It
  is given to cards, never to a requirement: a card filed later under the same requirement is born in
  the backlog. Whoever may authorise can take it back before the card starts. The card goes back to
  the backlog with who and when recorded, the others keep their places, and the record holds the card
  even while the board has not taken the move. It is asked once more after the check before the lane,
  so a card taken out while it was being checked does not start (`BEEVERFORGE_PICKUP_NOT_AUTHORISED`).
- **What a card waits for is a decision, never a mention (#1025).** A card is never held,
  returned, blocked or reordered because its title or a criterion names another card ("belongs to
  #146", "see #12", "the #30 inbox"). `depends_on` has three states: absent is *not decided*,
  `depends_on: []` (or `none`) is *decided: nothing*, and a ref or a list is *decided: these*.
  Beside it the factory writes who decided (`depends_on_decided_by`), when
  (`depends_on_decided_at`) and the sentence it relied on (`depends_on_because`):

  ```yaml
  depends_on: ["#146"]
  depends_on_decided_by: tech-lead
  depends_on_decided_at: "2026-12-10T14:03:00+00:00"
  depends_on_because: works once #146 is delivered
  ```

  The cards the Tech Lead writes (a breakdown's, a split's children) are decided when written. A
  card nobody decided for, whose text names cards open on its board, is decided once at its start:
  the sizing call is asked whether each must be delivered first, and the answer is written on the
  card with one comment saying what was decided, the sentence and how to change it. A card that then
  waits stays in To-do (`BEEVERFORGE_WAITS_DECIDED`). When that judgement cannot run the card is
  neither started nor returned, is told once, is tried again at the next poll
  (`BEEVERFORGE_WAITS_UNDECIDED`), and after three tries a person is asked. A person changes any
  card's wait, on any card not started, with `product_correct_split` (`depends_on=none` or a list,
  and a `reason`) or by telling the product owner ("#134 does not wait for #146"); it sticks.
- **A wait names one card, or somebody says which it means before the card starts.** An entry is a
  card's reference, alone or first and then explained (`"#52 — the list"`, `"#52: the list"`,
  `"acme/web#4 (the list)"`, and `"PROJ-31 - the list"` on a board whose cards are keyed `PROJ`).
  Anything else (`"card 3 — the list"`, `"#49–#67"`, a requirement's number, a sentence) names no
  card: it holds nothing by itself, and the board, the pickup's comment and both roles say it could
  not be read. A breakdown sends such a wait back to the card's writer once, beside the list of its
  cards; what is left is written apart, with nobody as having decided:

  ```yaml
  depends_on: ["#72"]
  depends_on_unread: ["card 3 — the list"]
  ```

  At its start the Tech Lead is shown the words and the cards they can mean (the ones that execute the
  same requirement, and the ones the words number or whose requirement they name), in the sizing call,
  and what it answers is written as its decision, beside the cards already there. What it cannot say is
  held and retried as above, then asked of a person; words a person wrote are asked of that person at
  once and never judged. A verdict recorded before does not start such a card; a product admin's
  `force=yes` does. The log names each: `BEEVERFORGE_WAITS_NOT_A_CARD` (read),
  `BEEVERFORGE_CARD_WAIT_NAMES_NO_CARD` (filed so), `BEEVERFORGE_WAITS_BOARD_UNREAD` and
  `BEEVERFORGE_WAITS_CARDS_CUT` (the cards could not be read, or were too many to show).
- **A card written from an earlier text of its requirement does not start.** The new text of a
  requirement nobody has agreed to yet is written into it, under its number. A card opened from the
  text of before and not started is then pointed at the new one in its `## Source` and marked:

  ```yaml
  written_from_an_earlier_text_of: "REQ-0012"
  ```

  No door starts it while it carries that line, and the job of one started with `force=yes` refuses
  it before anything is built. The next breakdown of the requirement writes it again, over itself,
  when one of its cards is for the same work; aligning the card to the requirement, or correcting
  its criteria, does too, and the line goes with it. A card a job holds, or delivered, is never
  marked. The hourly round marks a card the yes could not. The log names each:
  `BEEVERFORGE_PRODUCT_CARD_HELD`, `BEEVERFORGE_PRODUCT_CARDS_NOT_HELD` (its tracker or board
  refused; the next round tries again), `BEEVERFORGE_PRODUCT_EARLIER_TEXT_HELD` (by the round) and
  `BEEVERFORGE_PRODUCT_REVISION_LEFT_OPEN` (a new text whose review request is left for a person,
  because somebody decided about the text before it).

A criterion can also be a Gherkin scenario, and **one scenario is one criterion**, which reaches
the agent and the reviewer whole. Its steps can be plain lines or one `- ` per step, in English
(`Scenario:`, `Given`, `When`, `Then`, `And`, `But`) or Portuguese (`Cenário:`, `Dado`, `Quando`,
`Então`, `E`, `Mas`). Gherkin is optional, and plain `- ` bullets sit beside a scenario as
criteria of their own:

```markdown

### The Tech Lead writes the cards (ADR-0061)

A person's yes to a
proposal writes and agrees the requirement and answers at once; the work of turning it into cards is started after it
as `ProductBreakdownWorkflow` (the same workflow and id as a page's "Break down" and the command line) and runs as the
Tech Lead's turn on the worker. A fault, a small change or a card to correct is `TechLeadCardsWorkflow` (one id per
hand-over, so the same message asked twice is one). What to look at:

- **Told to nobody yet:** the requirement shows its parts still without a card (the same record as a breakdown that left
  parts out); `BEEVERFORGE_ROLE_HALF_DONE ... preparing the work` says the start was refused, and the person was told that
  asking again is one word (`prepare_the_work`).
- **A worker lost** in the middle: the round is run again (`BREAKDOWN_RE_RUNS`), finds what was written, and writes
  nothing twice. The cards a round wrote are kept on the shelf (`prepared/`) until they are queued, so a worker lost just
  before the queue does not leave them in the backlog. A hand-over that was told is marked in `handed/`.
- **Did not finish:** the operators get a notice (`technical`), and the person is told who has it.
  `BEEVERFORGE_ROLE_BREAKDOWN_NOT_QUEUED` and `BEEVERFORGE_ROLE_WRITTEN_NOT_KEPT` are the lines to grep.
- **There is no setting that has the product role write the cards.** `cards: {author: product}` was that way back
  until #1636: an entry that still says it loads, is named in the log as ignored, and its cards are the Tech Lead's.
  The way back is the version before.

## Acceptance criteria
- a test covers each rule

Scenario: a reconciled statement locks the month
  Given a statement that has been reconciled
  When the month closes
  Then the balance can no longer be edited
```

A bullet wrapped across lines keeps every line, as long as the continuation is indented under it.
The triage report, the product role's queue and the gate all read criteria through this one parser,
so a card the queue calls ready is a card the gate takes.

## Validation is whatever the manifest declares (no `make` assumption)

The framework never assumes `make`. It runs the strings in the manifest's
`validate:` block (and the stack preset's defaults). `myapp` happens to
declare `make test` etc. because it already has those targets; a project without
`make` declares `pytest` / `npm test` / `go test ./...`, or leans entirely on the
stack preset (a `stack: python` component gets `pytest`+`ruff`+`bandit` for free).

## What each image contains

The distribution publishes four images (`docker-compose.yml` names them and
`.github/workflows/release.yml` builds them):

| image | Dockerfile | what it carries |
|---|---|---|
| `beeverforge-worker` | `docker/worker.Dockerfile` | Python 3.12, the platform and its extras (`runtime`, `ingest`, `embed`), the pinned Node release and harness toolbox, `git`, `gh`, the Docker client with compose and buildx plugins, the pinned `claude` CLI, the local embedding model, and OCR by default: `tesseract-ocr`, `tesseract-ocr-por`, `tesseract-ocr-eng` and `poppler-utils` |
| `beeverforge-base` | `docker/base-python.Dockerfile` | Python 3.12, `git`, `make`, build tools, the pinned Node release, `uv`, `pnpm`, `yarn` and the pinned `claude` CLI; no OCR |
| `beeverforge-sandbox` | `docker/sandbox.Dockerfile` | the base image plus `gh`, `tini`, `procps` and the platform; no OCR |
| `beeverforge-cli` | `docker/cli.Dockerfile` | Python 3.12 and the wheel, with no Node; no OCR |

**OCR is optional in the worker image and on by default.** A build with no argument carries
`tesseract` with Portuguese and English and `poppler-utils`, so an installation that upgrades
reads scanned PDFs as it did before. Build without it with `OCR=false`:

```bash
docker build --build-arg OCR=false -f docker/worker.Dockerfile -t beeverforge-worker .
# or, for the compose stack built from this checkout:
OCR=false docker compose --env-file .env.compose --profile build up -d --build
```

`OCR` in `.env.compose` does the same for both services built from the worker Dockerfile (the
worker and the core). The published `beeverforge-worker` image is built with the default and
carries OCR; a pulled image ignores the build row. Only `true` and `false` are accepted, so a
typo fails the build rather than choosing a variant silently.

**Without OCR**, document extraction still reads text PDFs through the worker's `ingest` extra,
and a scanned PDF is recorded as unreadable with "OCR not available: tesseract is not installed
on this machine" (or the `pdftoppm`/poppler sentence when only the renderer is missing);
`beeverforge doctor` names which binary is absent. OCR is needed on the worker only, where
document ingestion runs — the sandbox image carries none. To get OCR back on an image built with
`OCR=false`, rebuild with `OCR=true` (or omit the argument).

**Pins that wait for somebody else's release.** Some pinned tools (the Compose and buildx plugins,
the `tar` that replaces npm's and pnpm's bundled copies) keep a finding until another project
releases a fix (for `tar`, until npm and what it bundles accept tar 8). No issue waits for that:
every Tuesday the `pins-watch` workflow runs `scripts/pins_watch.py`, which opens an issue only
when such a release is out. The list of what is
waited for is in that script, and `python3 -m scripts.pins_watch` prints where each one stands.

## Base images (container path)

One image per stack, project-agnostic, with the toolchain + git preinstalled (the repo is mounted
at run time, never baked). `docker/base-python.Dockerfile` also installs the `claude` CLI at a
pinned version, which is a convenience of the image the platform ships and not a requirement of
the platform: under ADR-0037 D2 the worker copies a **toolbox** out of its own image into a
volume and mounts it read-only into every box, so a harness that is not in the image still
resolves. A box with neither is a named finding from `beeverforge box prove`, not a mystery.

```bash
docker build -f docker/base-python.Dockerfile -t beeverforge-python .
```

`ContainerSandbox` overrides the image ENTRYPOINT to keep the container alive and
marks the mounted workspace as a git `safe.directory` (host-owned bind mount).

### On a network that re-signs HTTPS

If your organisation terminates outbound TLS (Zscaler, Netskope, a corporate proxy), the images
above will not build: the proxy presents a certificate signed by a root no public image ships,
and every `pip install` / `npm install` dies on `CERTIFICATE_VERIFY_FAILED`. **`apt` usually
survives** — Debian's mirrors are plain HTTP — so the failure lands on the second network
instruction and reads like a broken package rather than a broken trust store.

Put your root certificate in `docker/extra-ca/` and build normally:

```bash
cp /path/to/your-corporate-root.crt docker/extra-ca/
docker compose --env-file .env.compose --profile build up -d --build
```

Every image that fetches copies what it finds there into the system trust store and points `npm`
and `pip` at the result; the box also exports `NODE_EXTRA_CA_CERTS`, so the CLIENT's own
`npm ci` trusts it at run time and not only during the build. With no `.crt` there the block is a
no-op and the build is what it always was. `docker/extra-ca/README.md` has the rest, including
the two variables to add to `.env.compose` for the worker's own **runtime** calls — `httpx` and
`requests` read `certifi`'s bundle rather than the system store, so an image alone does not fix
them.

#### Handing the boxes a root without rebuilding them

`docker/extra-ca/` works at build time, for the images this repository builds. A box that runs a
published sandbox image, or a project's own `box.image`, never saw that directory. For those, name
one PEM file of root certificates on the worker:

```
BEEVERFORGE_BOX_CA_FILE=/var/lib/beeverforge-work/extra-ca.pem
```

Every box a job or a box proof starts, and the onboarding's rehearsal, then trusts them beside the
image's own roots:

- the file is mounted read-only at `/opt/beeverforge-ca/extra-ca.pem`, and `NODE_EXTRA_CA_CERTS`
  names it;
- `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` and `GIT_SSL_CAINFO` each name a bundle
  made in the box as it starts, under `/tmp/beeverforge-ca/`: the image's system roots plus yours,
  so public HTTPS keeps working. The system bundle is looked for where Debian, Ubuntu, Alpine,
  RHEL, Fedora and SUSE keep it. Nothing is fetched;
- a variable the image already sets to a file of certificates keeps them: its bundle is that file
  plus yours. One the image sets to a missing or empty file is left as it is;
- a variable `box.env` hands the box is left exactly as handed;
- an image with no system bundle gets `NODE_EXTRA_CA_CERTS` alone.

`beeverforge box prove` says which of these happened, as `extra CA`, and counts what each variable's
file holds, as `trust store`. A tool with a CA setting of its own (a `cert` line in `pip.conf`, a
Java keystore) does not read these variables.

**The file.** An absolute path to certificates only, readable by the box's user (`chmod 644`: a
certificate is public). A file that is missing, empty, not PEM or that holds a private key stops the
worker's start and every box's, and `beeverforge doctor` says why. The host's Docker daemon mounts
it, so a containerised worker must see it **at the same absolute path as the host does**: under
`BEEVERFORGE_WORK_DIR` it does already.

**What is not covered.** A box on another machine (`fargate`) is not handed the file, and the box
that runs no image (`worktree`) trusts what its machine trusts: `doctor` says so on both. Preview
containers and the worker's own calls are not affected.

**Which to use.** `BEEVERFORGE_BOX_CA_FILE` when jobs run in a published or a project's own image.
`docker/extra-ca/` when you build the images and the build itself must get through the proxy, or the
worker and the toolbox need the root too. Both can be set.

### …and one where port 80 does not finish

The same networks tend to inspect 443 and throttle 80, which is what Debian's mirrors use by
design. The shape of that failure is worth recognising, because it does not look like a network
problem: `apt-get update` succeeds, most of the archive streams, and the install then dies on

```
E: Failed to fetch http://deb.debian.org/…/npm_9.2.0~ds1-3_all.deb
   Unable to connect to deb.debian.org:http [IP: 146.75.90.132 80]
```

Point `apt` somewhere reachable — Debian over https, or your own mirror — with one row in
`.env.compose`:

```
DEBIAN_MIRROR=https://deb.debian.org
```

**Set the CA first.** An https mirror cannot be verified by an image that does not yet trust the
root your proxy presents, and that failure is the least informative one in this document: apt
returns no package lists at all and every install line then reports `E: Unable to locate package
git`, which reads like a broken mirror rather than a missing certificate.

## The compose stack, or the worker image as one container

The compose stack runs the durable engine, its database, the worker and the panel, each in its
own container:

```bash
docker compose --env-file .env.compose --profile build up -d --build
```

The worker and the panel run as root there, so where a local-forge project's repository belongs to
another user, the box's clone, the repository cache, the job's push and the local forge's git run
as that owner inside it, and a repository that cannot be reached that way is refused with the
cause and the remedy. So do the platform's reads of that repository: the tech lead's diagnosis and
conversation checkouts, the sparse cache the product role reads, the preview's base branch, clone
and fetch, the box proof's `--ref` worktree, the knowledge gate and the knowledge and product
stamps, the history read and the copy for `env context --ask`. A read git refuses there, or
fails in the repository, is reported with its cause and remedy (a failed step, a job note or a
warning in the log) instead of an empty commit, date, branch or file list.

`project init` reads the branch a checkout is on as the checkout's owner, leaves the manifest and
any directory it makes for it to that owner, and reports a read that is refused as a failed
manifest step with the reason, instead of writing `main`.

Where the durable engine already runs somewhere else (a hosted Temporal namespace, or one your
platform team operates), the published `beeverforge-worker` image runs the worker **and** the
core's API in one long-lived container. It serves no page: the panel is an image of its own, run in
front of it. The image's entry point is `tini -s --`, so the command is
the container's `CMD`. It needs the engine's variables and a sign-in,
`BEEVERFORGE_PANEL_TOKEN` (or per-person `BEEVERFORGE_PANEL_TOKENS`), which is **required**: the
core listens on every interface of the container, and without a token the command refuses to
start, by name, rather than serve an open API. Publish the port on the host's loopback, as the
compose stack does, unless you mean to expose it — and then put TLS in front of it:

```bash
docker run -d --restart on-failure -p 127.0.0.1:8787:8787 \
  -e TEMPORAL_ADDRESS -e TEMPORAL_NAMESPACE -e TEMPORAL_API_KEY -e BEEVERFORGE_PANEL_TOKEN \
  ghcr.io/beeverforge/beeverforge-worker:main \
  python -m beeverforge.cli worker --with-panel
```

For a container that publishes no port and whose API is reached from a sidecar in the same
network namespace, hold the core to the loopback with `--panel-host 127.0.0.1`. There the
command starts without a token, but anything else in that network namespace then reaches an open
API, so pass the token there too:

```bash
docker run -d --restart on-failure \
  -e TEMPORAL_ADDRESS -e TEMPORAL_NAMESPACE -e TEMPORAL_API_KEY -e BEEVERFORGE_PANEL_TOKEN \
  ghcr.io/beeverforge/beeverforge-worker:main \
  python -m beeverforge.cli worker --with-panel --panel-host 127.0.0.1
```

**In this mode the core shares the worker's environment and its credentials.** Both processes
start from the container's one environment, so the core's HTTP process holds whatever the
worker holds: the GitHub App key, the model credential, the engine's API key. Removing them from
the core's process alone would separate nothing: the two run as one user in one container, and
the core's process can read the worker's environment (`/proc/<pid>/environ`) and its files
anyway. That is why the token is required here. Keep the container's environment to what
the worker uses, and leave out what it does not:

- the forge credential it does not use: `BEEVERFORGE_BOT_TOKEN` when the GitHub App's three
  `BEEVERFORGE_GH_APP_*` variables are set, or those three when a token is;
- the model credentials the harness does not use: the failover pool `BEEVERFORGE_AGENT_TOKENS`
  or a single `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` — the one the worker reads, not
  all three;
- ambient cloud credentials (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`,
  `AWS_PROFILE`) unless jobs run in a box that needs them;
- the vendor credentials of a tracker no project uses (`AZURE_DEVOPS_PAT`, `JIRA_API_TOKEN`);
- `TEMPORAL_API_KEY` against an engine that does not ask for one.

To keep the core's process away from the worker's processes, its files and the Docker socket,
run the compose stack, where the worker and the core are separate containers and only the worker
mounts the socket. Both of these containers still read every row of `.env.compose`, the GitHub App
key and the model credential included: the core's process mints the token it reads the forge
with, and reads a document filed from the panel with the model. For Claude Code that is the first of
these that is set: a `BEEVERFORGE_AGENT_TOKENS` pool, `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`.
Blanking the row it uses, for the core, breaks that. Any other row you add to the file, an add-on's
credential for the worker included, reaches the core's container too.

`--panel-port` moves the core off 8787. The two processes stop together: `docker stop` (a
SIGTERM, which `tini` hands on) stops both and the container exits 0; when either one ends on its
own, the other is stopped and the container exits with the status of the one that ended, so a
restart policy sees it. With `TEMPORAL_ADDRESS` unset the command refuses to start, by name. It
never starts an engine; `beeverforge up` is the one-machine command that does.

## Retiring a worker (SIGUSR1)

A worker sent SIGUSR1 takes no new workflow or activity task, on any of its queues. What it is
running goes on until it ends, for at most `BEEVERFORGE_RETIRE_SECONDS`
([configuration](reference/configuration.md#the-floor-the-limits-and-the-state-directory)), and the
process then exits 0. A worker started beside it takes the new work. A cancel from a job still
reaches what the retiring one runs. The log says `BEEVERFORGE_RETIRING`, with how many activities
it holds, and `BEEVERFORGE_RETIRED` when it ended with all of it done, or
`BEEVERFORGE_RETIRE_CUT` when something it held was cut; `/readyz` says `"retiring": true`.

SIGTERM means what it always did, during a retire too: 60 seconds, then what still runs is
cancelled and goes on, on another worker. So `docker stop` and a supervisor's stop cut a retire
short. Send SIGUSR1 to the worker's own process, once it has said `beeverforge worker up`: the
compose image's `tini` hands the signal on, while `beeverforge up` and `worker --with-panel` run
the worker as a child of a supervisor that does not. A retiring worker stops its chat listeners, on
the channels whose provider can (`stop_listeners`); one that cannot goes on listening until the
worker exits.

### An upgrade of a compose installation

`install.sh --force` does this for you. When the upgrade changes the worker, it starts the new one
beside the one running, waits for it to be up, sets the old container's restart policy to `no` and
sends it SIGUSR1. It returns without waiting: it prints how many activities the old worker still
holds and the `docker logs -f` that shows it end. The next `--force` removes the ended container,
and so does `docker compose --env-file .env.compose rm -f worker`. Where the running worker cannot
retire (an earlier release, or one still booting) or a step fails, the installer says so and runs
the plain `docker compose up -d`, which cuts what runs as above.

**While a worker is retiring, do not run `docker compose up -d` yourself.** Compose keeps one worker:
it stops and removes the retiring one, which cuts what it was running after 60 seconds (it goes on,
on the new one). `docker compose down`, `stop` and `restart` cut it too, and
`docker compose exec worker` reaches the older of the two: add `--index` with the new one's number
(`docker compose ps` shows it) to reach the new one.

## Web panel (observability + management)

```bash
beeverforge serve            # the core's API, on http://127.0.0.1:8787
```

The panel is an image of its own in front of that API
([BeeverForge/beeverforge-panel](https://github.com/BeeverForge/beeverforge-panel)), which the
compose stack starts; the core serves no page. The API reads the registry
(projects) and the job journal (what each job is doing, live via SSE) and triggers
runs — it is a *view* over the journal, not a separate system. From the panel you
can: register a project, trigger a job, watch the live event feed of the agent's
actions, and jump to the PR. The API (`/api/projects`, `/api/jobs`,
`/api/jobs/{project}/{issue}/stream`) is the same data any richer UI would consume.

## Onboard and run

```bash
beeverforge project add myapp ~/Projects/myapp --provider github --repo yourorg/myapp
beeverforge project init myapp             # scaffold .beeverforge/project.yaml (then edit it)
beeverforge conformance myapp              # required slots filled? (floor: test + security)
beeverforge run myapp 142 --sandbox container      # drive issue #142 end-to-end
```

**Board setup (one-time, per project's GitHub Projects board):** the Status field must have
the six options above (and *Needs Review* if you want it) — `beeverforge project init` creates a
new board with all seven; on an
existing board **add `Needs Tech Intervention` by hand** (editing the Status field by API re-mints every
option id and wipes assignments; exact name, red, after *In progress*). Record the board in the
registry entry (`board_owner` + `board_number`). Without the column the framework still runs;
parked tickets just fall back to Backlog instead of `Needs Tech Intervention`.

**Design records live in the product's context repository** (T7). A project whose product names a
context repository moves the records it keeps under its code repository's docs with
`beeverforge records move myapp` — a dry run first: read it, the tests that open a moved file
above all, named as failing until adapted — then `beeverforge records move myapp --apply`, which
commits them into the context repository and files ONE card in the project, in its backlog: taking
the records out of the code repository is a change to that code, so the builder does it, adapting
every file that cites them, under the project's gates and review (a pointer file, and
`docs.records: context` in the manifest). Queue the card when it should run; until it is delivered
the records are in both places and every pass reads them once, from the context repository. From
then on a card that asks for a design record is delivered
into the context repository: its builder writes it in the workspace's `.beeverforge-outbox/`, the
review reads it, and the factory files it — no pull request, no merge, no deploy — and a filing
that fails parks the job with the documents kept, for `resume` to file them again. A card that cites
a record by its old path still finds it, at the start check, in the builder's brief and in the
review; the move corrects the open cards that do, and `beeverforge records cards myapp` lists and
corrects them for a project whose records moved before. See the
[CLI reference](reference/cli.md).

## What the framework decides before it runs a ticket (ADR-0013)

Dropping a ticket into TO-DO no longer goes straight to execution. On the **worker**, before
any sandbox is launched, a **pre-flight sizer** judges the ticket by **INVEST** — is it one
cohesive, independent, testable outcome? (File count is *not* a criterion.) Then:

Beside the verdict the sizer states a `size` bucket (`xs`, `s`, `m`, `l`) and an
`expected_turns` range (`low`, `high`, in agent turns): the buckets are shares of the project's
`effort_budget_turns` (`xs` under 10%, `s` 10–25%, `m` 25–50%, `l` above 50%), so a bucket means
the same thing in every project. A missing or malformed value is recorded as absent, never
defaulted to `m`, and a refused value is logged with why. The card's record carries what the sizer
judged in a `sized` transition, as numbers and codes only (`verdict`, `touches_count`,
`components`, `criteria_count`, `from_parent`, and the size and range when stated); no title, path
or sentence from the card or the sizer is recorded. A card the sizer never judged — one born
ready with no rehearsal, one whose pre-flight is off, or one whose answer could not be read —
carries none of these facts.

- **fit** → runs normally (plan → code → validate → review → PR).
- **split** → the ticket is **decomposed autonomously** into `Plan Na` / `Plan Nb` children
  (full acceptance criteria, ordered, and the parent's other sections — its scope, its context —
  under `From the parent card (#N)`), which go **straight to TO-DO in order**; the parent is
  closed. Each child is written as waiting for the ones before it (`depends_on`), so they run one at
  a time, each on the prior child's merge. (`split_to_todo: false` keeps children
  in Backlog for manual sequencing.)
- **unclear** → the card goes back to the **backlog, awaiting refinement with the product
  owner**, with the questions — before any job of it exists (see *Ready before the lane* below).
- **not ready** (material the builder cannot open in the code repository or in the product's
  documents at the commit the card cites, a criterion nothing can prove — every criterion needs a
  proof, named or decided: `test`, `gate:<name>`, `reading`, `after-merge`, `manual-verify` — a
  deliverable that is not the builder's) → the same: the **backlog, awaiting refinement with the
  product owner**, with the start check's one sentence on the card and in the product owner's
  question. Never Needs Tech Intervention: no run waits on anybody.
- **a project gap** (a criterion's proof this project cannot run: no gate runs tests, no
  `post_merge_deploy` watch for what is seen after the merge, a criterion that names an artefact of
  the run on a forge that cannot list one, `review_mode: off` for a reading) →
  a capability the deployment lacks, not the product owner's: the card does not start and goes
  back to the **backlog**, where it holds no queue; the operators are told once
  (`BEEVERFORGE_TOLD_THE_OPERATORS` in the worker's log, and the project's channel) and the
  requester is told once on the card, plainly, that the factory cannot do this yet and who was
  told. Nothing is recorded as a refinement and the product owner is not asked. Declare what is
  missing in the manifest, then queue the card again.
- **ready** → each criterion's proof is written on the card (`proves_with`), with one comment that
  says how the card will end ("merges by itself when …; nobody is asked", or "will wait for
  <requester> to verify criterion 2 by hand"). A hold at the merge the start check could have known
  is counted as an escape (`BEEVERFORGE_READINESS_ESCAPED`, on the floor as `start_check.escaped`).
  A required build that goes red after the box's gates were green is counted beside it
  (`BEEVERFORGE_FORGE_RED`, on the floor as `forge_red`), with the step that failed and how the box
  stands to it: `undeclared`, `declared`, `covered`, `maybe`, `unread` or `unknown`; `passed_again`
  is how many were run again and not met red since.

**A refinement is the product owner's, never the lane's.** A run that finds the card itself needs
refinement — it changed nothing, the card is not code, its spec or its size is the problem — does
not park: the job ends, the lane frees, and the card goes back to the backlog awaiting refinement,
with the run's own finding (what was missing, where it looked, what it would need) on the card. The
product owner takes it to the card's requester in a needs-action conversation, and proposes a
correction when it can draft one, applied after their yes; when the same card comes back twice
unchanged, the product admins are asked. A park that is about the RUN — a decision mid-run, the
review, the merge, a check the builder can repair — stays a park.

**The product owner is asked from the builder's finding.** When the builder ended with its
missing-material block, the card's record keeps what it needed, each place it looked and what would
unblock it, word for word, and the question put to the requester is built from those parts. A pass
that changed nothing and gave no block is asked about as that — "the builder gave no reason", its
last words quoted, and whether what the card asks for is already true.

**A run that could not read the product's documents is yours, not the product owner's.** When the
context repository could not be read, the job's box cannot be lent it, or the box could not open
what it was lent (the run reads one file of it from inside the box before any pass is told it is
there: a mount the daemon resolved to an empty directory, or files the box's user may not read),
and the pass delivered nothing, the job parks `on_hold`, and the park carries what the builder said
it lacked. When the documents could not be read or opened, its cause is `environment` and its note
says why: make them readable to the deployment (`BEEVERFORGE_PRODUCT_MATERIAL_UNREAD` in the
worker's log names the reason) and `resume` the job. When the job's box cannot lend a directory
read only at all, its cause is `platform-capability`: a resume in the same kind of box parks it
again, so the note asks for a box that can lend one (the container box). Either way the card is not
marked as awaiting refinement and nobody is asked to rewrite it.

**A job's passes are named what a search matches with the card.** A job's box has no search tool.
Where the project names a context repository, the worker searches the product's index with the
card's title, objective and criteria before a pass, and the brief and the review name up to five of
the files the job was lent, each with the words that matched where the file still says them. When
the search did not run whole by meaning, they say that files may be missing. Only documents and
requirements that are in the lent copy are named: no card, no conversation, nothing the lending left out. The search
is given 20 seconds, never stops a job, and writes one `BEEVERFORGE_JOB_SEARCH` line to the log of
whatever runs the job: how many files it named, or why none. A machine that holds no index of the
product, a remote box included, names none.

**A workspace that could not be prepared is yours — when the builder could not mend it.** A project's
`setup:` command that fails because of the repository's own files gives the builder one pass to
repair them, and the job goes on. What reaches you is the rest, `failed`, with the command, its
output and — where the builder had its pass — what it said: a credential that was refused, a network
that did not answer, something the box lacks, or a failure one pass did not settle. The log says which
(`BEEVERFORGE_WORKSPACE_UNPREPARED … cause=credential|network|box|repository`). The card names
nobody and says nothing is asked of whoever asked for it. Fix the cause and `resume`.

**A card is not started again unchanged.** Every start door (the pickup, the manual scan, a start
by name, the ask to queue) refuses a card whose last run ended without delivering — it needed
refinement, or a person skipped or stopped it — while nothing on it changed: same text, no
correction, resume or answer through the platform, no person's comment since. It goes back to the
backlog with one comment per (card, text) that quotes the earlier reason and its date and says what
lets it run. What people said on the card since that ending is handed to the next run as part of
the builder's brief (who, when, the words), BY AUTHORITY: what the card's requester, a product
admin or the person who answered the card's question said is an instruction the builder follows;
anything else is context it is told never to follow. A comment is signed with the tracker's login,
so declare whose it is in the project's `people:` (login → the id `product.admins` lists) on a
hosted tracker, or an admin's comment is context; a card whose requester could not be read is said
in the worker's log (`BEEVERFORGE_INSTRUCTION_STANDING_UNREAD`). When the card's thread could not be read at all —
its tracker answered "could not look", or raised — the log says `BEEVERFORGE_INSTRUCTION_UNREAD`;
a record that cannot be read is `BEEVERFORGE_ENDING_UNREAD`, said once, and the run then carries
what was said since its last run. A card that never ran is handed what people said on it
since a person last wrote its text; what the factory itself writes on the card — its criteria's
kinds, what it delivers, what it waits for — never hides a word of it. A product admin can start it as it is
with `force=yes` (recorded as `BEEVERFORGE_UNCHANGED_FORCED`). "Unchanged" counts the requirement the card executes, as its next
run would be handed it: a card aligned to a revised requirement, or one that pins no commit and
whose requirement was revised, starts again; a commit to the context repository that changes
neither does not. After upgrading from a build that parked refinements, run
`beeverforge act end_refinement_parks` once: it ends every job still parked as needs refinement,
frees the lanes, puts each card back awaiting refinement with the park's own finding, asks the
product owner, and lists what it did. It leaves a park whose declared cause is yours to repair.
After upgrading from a build whose needs-action conversations settled only by an answer, run
`beeverforge act settle_needs_action_moved_on` once (`project=<name>` narrows it): every open
needs-action conversation whose card moved on since it was asked — queued, started, delivered,
closed, corrected, resumed, read from the card's record, or the card closed or delivered where it
is now — or whose requirement is accepted or dropped now, is settled with the line the door would
have written; it lists what it settled and what it left, with why, and a second run says "nothing
to do".

**An acceptance settled by mistake is reopened.** A person's "yes" answers what was last asked in
their conversation; a delivery recorded as accepted by an answer meant for another question (on a
build before that rule) is reopened with `beeverforge act reopen_acceptance project=<name>
requirement=<n>`: a new acceptance opens with what the closed one carried, the question is asked
again where it was asked, and the answer says what it did — "nothing to do" when it is already
open. A release is never reopened: its verdict went through the card's door. The product owner
role does the same with its act when a person tells it a yes was meant for something else.

**The roles are told the lane.** The product owner role and the Tech Lead read, for every live or
parked job, its project's lane — how many cards it builds at a time, which cards are being worked on
and since when, which wait for a person and hold no place (ADR-0065), what waits behind them and what
frees a place — and the floor only as the deployment's ceiling.

### Ready before the lane: no card takes a lane before it is verified

**The pre-flight runs at every start door, before a job of the card exists** — the pickup, the
manual scan, a start by name (the panel, `beeverforge act start`, the command-line starter), the
ask to queue and the attended `beeverforge run` — and a card it does not verify never takes the
project's lane. The job's own pre-flight only reads the verdict its door recorded; a card that
changed between its door and its job ends that job at once (`skipped`, "not verified before the
lane") and is checked again at the next pickup.

**The door stands in SHADOW until you say `gate`**, with `beeverforge project start-check <name>
gate` (`shadow` goes back). It is kept in the project's registry entry, never the manifest:

```yaml
- name: invoices
  door: gate       # the door may hold a card; omitted (or `shadow`) it judges, records, holds nothing
```

A new gate starts as a witness. In shadow the door judges every card at every start and records
the verdict it WOULD have given, and holds nothing for it: a card it finds not ready starts, with
no word on the card and nothing routed (`BEEVERFORGE_DOOR_WOULD_HAVE_HELD` in the log), and a door
that could not run starts the card unjudged. What then happens to the card is counted against the
verdict (see *Measured* below), so you read what the door would have done on your own work before
it is allowed to stop any of it. What stopped a start before this door existed stops it in both
modes: what the card DECLARES against the start check (a gate it names that the project lacks, a
deliverable that is not the builder's, a person's verification nobody accepted), a card too large
(split), a card that cannot be sized, a wait the Tech Lead decided. Shadow switches none of it off:
a card the door would have held still goes on as every card that starts — what it delivers is said
on it, it is sized, what it waits for and its criteria's kinds are decided. Any other word than
`shadow` or `gate` is refused, by the command and when the project loads.

**In shadow nothing reaches the run: it is exactly the run it would have been.** A plan the door
verified is recorded with the verdict and handed to nobody — the builder's brief carries no
`## Plan`, as before the door existed. It is measured instead: when the card's run ends with a
change (a pull request, or documents delivered), the worker compares the change with the plan,
mechanically and with no model — per planned proof, the file the plan named (the test a check
adds or runs, the document read against a criterion, else the files the step creates) **is in the
change or is not**. A change nobody could read whole (the run could not read its diff, the list of
its files was cut, a box older than this build) is neither a match nor a miss, and is said in the
worker's log (`BEEVERFORGE_PLAN_NOT_COMPARED`). The plan is handed to the builder only at
`door: gate`, where it is compared the same way.

What the door checks, in order:

1. **A verdict for the card's text, the commits a run would have** (the head of its repository,
   the commit of the product's documents it is lent) **and what people said on the card since its
   last run ended** is not judged again: no model is asked. A person's answer on the card changes
   what its next run is handed, so the card is checked again with it.
2. **The card's contract**, deterministically. A card the factory writes declares, per criterion,
   what it relies on and how it is proven — in its front matter:

   ```yaml
   proves_with: ["new test: tests/test_rounding.py"]
   needs: [["requirement:Rounding", "code:src/invoices/totals.py"]]
   deliverable_path: docs/rounding-analysis.md   # only when it writes a document
   ```

   A reference is `code:<path>`, `context:<path>[@<commit>]` (the product's documents),
   `requirement[:<section>]`, `card:#N` (a wait, which must be decided in `depends_on`),
   `attachment:<name>` or `body:<passage>`; a comment is never one. A check is `gate:<name>`,
   `new test: <path>` (a test the card adds), `read: <path>` (the criterion is a property of a
   document or of the change itself, proven by reading it — `read: the change`) or
   `manual-verify` (a person operates the product, and has accepted to). **The unit of existence
   is the file**: a reference that names a file resolves in whichever tree holds it — the code
   repository or the product's documents, whatever word it was written with — and a test, a
   document and a new file need a place a run may write, not a folder that already exists. A
   section of the requirement and a passage of the card point inside what the builder is handed
   whole: a WRITER is told when one does not match; at a start door they are never missing. A
   complete contract that resolves is **born ready**: it starts with no model asked.
   **Only what the card declares and the trees contradict refuses it here.** What a pattern reads
   off its prose — a screen word in a criterion that names no check, a phrase that reads like a
   pointer to material — is a suspicion: the card is not born ready, and is rehearsed.
3. **The rehearsal**, for a card nobody wrote by contract (by hand, or changed since its verdict,
   or whose commits moved): ONE read-only model call — the sizing, the waits question and a plan of
   every criterion — with exactly the builder's reach (the checkout, the product's documents as a
   run is lent them, the requirement, the card, and what people said on the card since its last
   run ended, which the builder is handed as its instruction), and **the builder's bar**: what is not in
   the code yet is the card's work (or another card's), and only material or a decision that no
   tree holds, and that the builder could only invent, is missing. What it notices below that bar
   rides with the plan as a note. **The platform verifies the plan**, and blame follows the name:
   a file the card itself names that no tree holds, a place it names that no run may write and a
   person's verification nobody accepted are **the card's** — it is not ready; a file only the plan
   named and misspelled is dropped from the plan and counted; a step that does not hold for what
   only the plan named (it changes a file that is not there, its check names nothing the project
   runs) and a criterion left unplanned are **the rehearsal's own failure** — the card is not
   verified, and that is yours to know, never the product owner's. A verified plan is recorded
   with the verdict; at `door: gate` it is handed to the builder as its `## Plan`.
   **A criterion's kind is taken as given.** What proves a criterion — a *reading* of what the
   card delivers, or a *check* something executes — is declared by the card's writer
   (`proves_with: reading`) or decided by the start check before the card runs and written on it.
   For a criterion that is a reading, the check the plan worded is not asked to run, is never "a
   person must verify" and never missing, and the plan handed on says the card's kind.

**The order, for a card that is judged** (the door reads the card again after each write, and its
verdict is for the card as its run will read it): the start check's own stops; **what the card
delivers** is said on it (`delivers:`, for a card that files documents into the product's context
repository) — before the rehearsal is paid for, which is told where such a card's builder writes
them; the rehearsal; **what the card waits for** is decided and written; **each criterion's kind**
is written, for a card the sizer found fit; then the plan is verified and the verdict recorded —
for that text, the commits a run would have, and what its run is handed of what people said on the
card. A card somebody changed while it was being checked keeps the verdict of the text that was
judged: its job ends at once and the next door judges the new text.

**A card that is not ready is routed by its cause, and nothing parks it** (at a gate; in shadow
nothing is routed):

- **the card's content** — back to the backlog awaiting refinement with the product owner, who
  takes the missing items to its requester with a **proposed wording** of the correction; a yes in
  the needs-action conversation writes it on the card. When the material it lacks was pasted in the
  card's thread by its requester or a product admin, the door files it in the product's documents
  (`from-chat/`) and cites it on the card instead, and the card is checked again;
- **a capability this deployment lacks** (a tool the box lacks, a repository it cannot read) **or
  the rehearsal's own failure** (its plan did not hold, and the card named none of it) — yours:
  the project's channel and the log are told (`BEEVERFORGE_TOLD_THE_OPERATORS`), the requester is
  told plainly on the card that the factory cannot do this yet and that nothing on the card needs
  to change, and the card goes back to the backlog, where it holds no queue. It is rehearsed again
  when its text or the trees move; `force=yes` starts it as it is;
- **a true wait** — the Tech Lead's decision of what the card waits for is written on it.

**What the door holds a card for, and only that:** input **material** the card needs that nobody
supplied (a file, a data set, a value nobody wrote down — including material the card says was
"supplied" or "attached" and that is in no tree the builder will have), **another card's delivery**
that is not delivered yet (a card already delivered is never a wait, whatever the card's decision
says), and a **criterion nothing can prove**. A detail the builder can settle within the card's
scope — what becomes of a folder the card does not name, what a term means, which version of a
rule set — is a **note**: handed to the builder with the plan and kept with the verdict, never a
hold.

A refusal fixed elsewhere — a gate added to the manifest, a document filed — **lifts by itself**
when the commits it was validated against move: queue the card again, no comment or force needed.
A product admin may start a card the door refused as it is, with `force=yes` (or `--force` on the
command line): recorded as `BEEVERFORGE_NOT_READY_FORCED`, and counted as a **false hold** if it is
delivered.

**When the check cannot run** (the checkout failed, the model is down, its answer unreadable) the
card is not started at a gate and is tried again at the next door; at the third door in a row it
**starts without its check**: recorded as `not-rehearsed` with the reason, one note on the card, and
the channel told (`BEEVERFORGE_REHEARSAL_COULD_NOT_RUN`). Two things still start nothing: a proof
plan that cannot be written, and a wait whose state cannot be read; after three doors the channel is
told. In shadow the card starts unjudged at the first door, said in the log by the same name. `preflight.enabled: false` admits cards without a rehearsal, recorded as
`not-rehearsed`; `preflight.code_check: false` keeps the rehearsal from exploring the checkout,
and the platform still verifies every file against it.

**Measured.** The counters are on the costs read (`/api/metrics`, `readiness`) and the floor's
per-project read (`/api/floor`, with `door`: how the door stands):

| counter | what it counts |
|---|---|
| `would_have_held` | in shadow: cards the door found not ready and let by, once per card and text |
| `false_holds` | of those, the ones that were DELIVERED — the door was wrong; at a gate, a card refused, forced unchanged by an admin, and delivered |
| `caught` | in shadow: of those, the ones that ended without delivery for the door's kind of cause — the door was right |
| `escaped` | a card the door started (or would have) whose run ended without delivery for a cause the door should have caught, with the verdict it had, the builder's finding and the run's cost |
| `ended_unsaid` | a run that changed nothing and gave no reason — counted apart from `escaped` and `caught`: nothing shows whether the card or the builder failed |
| `held` | at a gate: every refusal, once per card and text |
| `plans_recorded` | verified plans recorded with their verdict, once per card and text — in shadow and at a gate |
| `plans_compared` | of those, the ones whose card's run ended with a change that could be read whole, so every planned proof is told present or absent |
| `plans_matched` | of those, the ones whose every planned proof is in the change |

The comparisons themselves are on the costs read (`readiness.plans`, newest first): the card, how
the door stood, and per proof the file and whether it is in the change. A plan is compared once,
with the first change its card's run made. `plans_recorded` minus `plans_compared` is what is not
told yet: a run that has not ended with a change, a plan that names no file, a change nobody could
read whole. In shadow, `plans_matched` of `plans_compared` is how often a builder that never saw
the plan did what it said — the measure of the plan a replay cannot give.

A false hold nobody forces is never seen at a gate — a person rewords the card until the door lets
it by — which is why the door is read in shadow first. **Say `door: gate` when** `false_holds` is
zero, or every one of them is a hold you would have wanted, over enough cards to mean something,
and `caught` shows it sees what stops your runs. A change to the contract or the rehearsal is
replayed first on a deployment's labelled history with `tools/evaluate_readiness.py` (its docstring
says how), and ships only if neither CAUGHT nor WRONGLY REFUSED gets worse.

If a well-sized ticket still stops mid-work (the agent gets stuck / hits the per-invocation
turn cap), it does **not** go to a human first: a bounded **recovery ladder** (continue the
same session, then a fresh recovery pass that may *simplify* scope) tries to finish it, all
within a **ticket-wide effort budget** (`effort_budget_turns`). Only when that's exhausted does
it park in **Needs Tech Intervention** — with a *decision-shaped* message (split the remainder, or raise
the budget and Resume) — and the partial work is always **preserved** on the branch, never
discarded. See ADR-0013 and `docs/rotation-and-retention.md`.

A Claude pass that ends **without its result event** (the process was killed, for memory or with its
box) said nothing about the work, so its session is continued once before any of that, and the log
says `BEEVERFORGE_NO_RESULT_EVENT`. When the second run of a plan, build or repair ends the same
way the card parks at once, with what the stream showed: the box is ending what runs in it, and a
recovery pass would be next.

## Where configuration lives

- **`~/.beeverforge/registry.yaml`** — the project registry (host-global): name, repo path,
  provider axes. Managed by `beeverforge project`.
- **`<repo>/.beeverforge/project.yaml`** — the project manifest (versioned in the project
  repo): setup, validation commands, docs roles, components, risk. This is the
  project's plug into the contract.
- **Framework-owned:** `beeverforge/presets/*.yaml` (stack defaults), `beeverforge/org_defaults/`
  (org guidelines), `beeverforge/policy/floor.py` (the non-negotiable floor).
