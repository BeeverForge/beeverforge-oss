# The CLI

`beeverforge` is the whole control surface. The panel is the other one — the reference surface,
always present — and a chat bot is a third where a deployment installed that connector as an
add-on package. All of them are views onto the same thing; anything you can do from them you can
do here, and a few things only exist here.

Everything takes a **project handle** — the name you registered. The framework drives many projects
and adding one is data, not code.

In a compose deployment the same commands run inside the worker:

```bash
docker compose --env-file .env.compose exec worker python -m beeverforge.cli <command>
```

**The former name, until 1.1.** OpenFactory 0.7 installed this command as `openfactory`, and
`openfactory` still runs it: the same commands, the same output on stdout and the same exit codes,
with one warning on stderr that names `beeverforge`. An add-on written for 0.7 can still
`import openfactory` and `from openfactory.<module> import …`, which give it the `beeverforge`
package and its modules, with a `FutureWarning` naming the new import. Both old names are removed
in BeeverForge 1.1: change scripts to call `beeverforge`, and add-ons to import `beeverforge`.

---

## Running work

### `beeverforge run <project> <issue>`

Drive one ticket through the state machine, right now, in this process. This is the direct path —
no durable engine, no queue.

| option | default | |
|---|---|---|
| `--sandbox` | `worktree` | `worktree` \| `container` |
| `--image` | *unset* | the box image; unset → the project's `box.image`, then `BEEVERFORGE_SANDBOX_IMAGE`, then the framework's |
| `--review` / `--no-review` | on | the independent reviewer |
| `--correlation-id` | *generated* | the id the audit record and this job's events carry; a detached `start` passes its own |

Exits non-zero unless the job ends in `PR_OPEN`, `MERGED` or `DONE`, so it composes in a script.

### `beeverforge poll <project>`

Resume any rate-limit-paused tickets whose reset has passed, then take the board's TO-DO column —
**one at a time**, stopping when one pauses or parks. This is the scheduler's shape; run it on a
cron or a loop. There is no parallelism by design: the floor frees at merge, so the next ticket
builds on a base containing the last one.

---

## Finding out what is wrong

### `beeverforge doctor <project>`

One line per check, each **distinct and actionable**, among them: Docker, the harness on PATH, where
the code is (`repo_path`: a registered path that does not exist, or is no git repository, fails,
because every job starts by cloning it; in a container, one that is not on a mounted volume is a
warning), the manifest, forge access, the deployment's installation scope (`installation_scope`: the registry
names one GitHub organisation, and the configured App installation is on it — see
[one deployment, one GitHub organisation](../configuration.md#one-deployment-one-github-organisation)),
the board's columns, the repository's merge gates only a person settles (a required review among
them — a failure under `merge_policy: auto`, which can then never land a pull request on its own),
and the product-module link.

Run this first. Before the first ticket there is no invariant protecting you — a mis-named board
column, an App without Projects permission and a missing harness all produce the same symptom,
which is nothing happening.

`--json` prints the same report as a versioned document (`beeverforge.doctor/1`): one object per
check with its `id`, `result` (`ok` or `fail`), `detail` and `remedy`, the closing `verdict`
(`ok`, `expected`, `not_ready`) and the build that answered. Nothing else is printed, and the exit
code is the report's. A check that does not apply to this deployment reads `result: ok` with a
`detail` that begins `not applicable — `: `installation_scope` with no GitHub App configured, or
with an App that no GitHub project uses because a static token wins over it, for one, verifies
nothing and says so. The document is the `doctor` action's, so `POST /api/act/doctor` answers the
same one to a front end of one's own — about the process that answered it, which its `build` names.

### `beeverforge explain <checkout> [--language en|pt-BR] [--full]`

Why an agent is given the instructions it is given: every block a planner or executor pass of the
project at that checkout carries, one line each, in the order the job inlines them — the role
prompt and the file it comes from, the constraints, each framework guideline with what the
project's profile did to it (kept, waived, replaced), the operator's directory when
`BEEVERFORGE_GUIDELINES_DIR` is set, the project's own guidelines by the key that names them, and
the index. A path the job refuses or cannot find is a row too. `--full` prints each block's text
under its line, as the prompt carries it; `--language pt-BR` writes every label and refusal in
Portuguese.

The rows are the record the job's own `build_context` keeps while it assembles a context, so this
cannot disagree with what a job inlines. It writes nothing: no harness is called, no card is
touched, and the card's own words are never printed. For a checkout that is a registered project's,
the design records its product keeps in its context repository are read from there and named, as a
job is lent them; for any other checkout whose manifest says `docs.records: context`, a row says
where they are. A missing
manifest, a profile that does not resolve and an address instead of a path are each refused in one
sentence, exit 1. Walked in [the developer's guide](../developer-guide.md).

### `beeverforge handoff check <source>`

Check a handoff folder or `.zip` against the contract ([the handoff contract](handoff.md)). The
verdict is `take`, `refuse` or `unreadable`; the command exits 0, 1 or 2 by verdict, 3 when the
command is used wrongly and 4 when the check itself fails. Every finding names its file in one
sentence. `--json` prints the verdict, its findings and any notes as one JSON document.

### `beeverforge seal [<project>] [--apply]`

Seals what was written before [what a person says rests sealed](configuration.md#what-a-person-says-rests-sealed).
Without `--apply` it only counts. Exit 1 when something could not be sealed, or when it refused.

### `beeverforge conformance <project>`

Whether the **manifest** is complete: the floor requires `validate.test` and `validate.security`.

> Note: this is a command somebody runs, **not a gate on the job path**. A project that skips it and
> declares no `validate:` block will run and pass every gate vacuously. That is a known gap, not a
> feature.

### `beeverforge conformance-client <address>`

Whether a **front end** and the API at `<address>` agree: every route, field and event kind the
client's `--manifest` names is one the API has, the event stream keeps its envelope, order and resume, and every typed read it names answers a status the
description names, a body in the release's model, or a refusal with its sentence. It only reads.
`--token-env` names the variable holding the credential and `--param name=value` fills a route's
parameters. Exit 0 conformant, 1 with the findings, 2 for a manifest, an option or a credential it
cannot use (none given to a deployment that asks for one, or one the API refuses with 401); a 503
from `whoami` is a dependency that cannot answer, exit 1.
Walked in [the client contract suite](the-client-contract-suite.md).

---

## Projects

| | |
|---|---|
| `beeverforge project add <name> <path-or-url>` | register one. **A bare filesystem path registers as itself** — `local` on every axis, no owner to name and no board to number; give it `--repo owner/name` and it stays a checkout of that hosted repository. GitHub: `--repo owner/name` (inferred from a clone URL), `--board-owner`, `--board-number`. Azure DevOps: a `dev.azure.com` clone URL carries the coordinates ([the guide](../setup/azure-devops.md)); `--work-item-type`, `--token-env`. Cards on a tracker of another kind than the code: `--tracker jira` beside a GitHub address writes a GitHub forge and CI and a Jira tracker and board, and `--token-env` is then the tracker's credential; its options are set with `project set-tracker-options`. **Pickup is off** until the box is proved: the project has no box image and no forge identity yet, so it says `beeverforge act enable -p <name>` as the command that switches it on once `box prove` passes; `--enabled` switches it on at once. Safe to run again: a name already registered as asked changes nothing (switching pickup on since is no difference), and one registered differently is refused (exit 1), naming what differs — a project is changed by its own verbs, or removed first. The same act is the `project_add` action, which the panel's `POST /api/projects` maps onto too ([the front-end API](the-front-end-api.md)) |
| `beeverforge project update <name>` | change where a registered project's repository, tracker or CI is, in one write: `--repo-path` (the axes its host says are written with it), `--provider`, `--repo`, `--board-owner` and `--board-number`, `--organization`, `--ado-project`, `--repository`, `--work-item-type`, `--token-env`, `--ci`, `--tracker` (a tracker of another kind than the forge; the forge's own kind brings the cards back, and a tracker of another kind stays when it is not named). Only what is named changes — the model, language, previews, `enabled` and the attached board stay. It refuses what `project add` refuses for the same input (exit 2), answers a call that matches what is held as unchanged without rewriting the file, and says the fields it changed. The same act is the `project_update` action |
| `beeverforge project set-tracker-options <name> <key=value>… [--dry-run]` | set the tracker options the project's tracker reads — on Jira `site`, `api_base` (the gateway its REST calls go through when that is not the site), `email`, `project_key`, `scope_jql`, `status_map`, `not_delivered_status`, `not_delivered_resolution` and the rest of its row's — merged into what is held, a `status_map` stage by stage. A credential is named only by `token_env`; anything with a credential's shape is refused and never repeated, and so are an option the tracker does not read, an address that is not plain https, a key that is not an upper-case key, an unbalanced `scope_jql` and a `status_map` that is not an object of the core's stages or puts two on one status (exit 2, nothing written). `beeverforge doctor <name>` then reads the board with them. A value of `null` removes an option and `--dry-run` prints the diff and writes nothing. The same act is the `project_set_tracker_options` action |
| `beeverforge project set-forge-options <name> <key=value>… [--dry-run]` | set the forge options its row reads — `identity=workload`, `identity_client_id=<client-id>`, `token_env=<NAME>` — merged into what is held; `null` removes an option. An unknown key, an identity that is not `workload`, a `token_env` beside one or a value with a credential's shape is refused naming it, and nothing is written. `--dry-run` prints the diff and writes nothing. The same act is the `project_set_forge_options` action |
| `beeverforge project set-box-options <name> <key=value>… [--dry-run]` | set the box options besides `image` — `env=NAME1,NAME2`, `cache_volume`, `network`, `cpus`, `memory`, `privileges` (`reduced`, the default, or `docker`), `pull_credential`, `pull_username`, `setup_identity_env` — merged into what is held; an empty value or `null` clears the option. An unknown key, a wrong type, a value with a credential's shape, or `setup_identity_env` on a forge without `identity: workload` or beside `cache_volume` or a `box.env` naming the same variable is refused naming the key, and nothing is written. `--dry-run` prints the diff and writes nothing. The same act is the `project_set_box_options` action |
| `beeverforge project list` | what this deployment drives |
| `beeverforge project init <name> <path-or-url>` | register + create the board with the platform's columns + scaffold `.beeverforge/project.yaml` (converges; each half runs only if missing). On a **path** the board is created in the file beside the registry and the closing lines name the one thing left to do: commit that manifest on your base branch. On a hosted row the board half is GitHub-only — other trackers bring their own board. The same act is the `project_init` action, whose `data.steps` says what each step came to: a step that fails leaves the ones before it done, the command exits 1 when the board or the manifest failed, and running it again does only what is missing |
| `beeverforge project set-model <name> <model> [--role r]` | which model the coding agent runs, per project — no YAML editing inside the worker. Passed to the harness verbatim; the command asks it about the name and WARNS when it does not recognise it, never refuses ([ONBOARDING §11](../ONBOARDING.md)) |
| `beeverforge project tech-lead <name> [off\|shadow\|on\|session] [--why …]` | how the project's stopped cards are handled: by a person, by its tech lead's plays first, or by its tech lead as one continuing session; with no mode it says which is in use. [What each needs and how to go back](../configuration.md#what-the-tech-lead-may-do-by-itself-tech_lead) |
| `beeverforge project start-check <name> [shadow\|gate] [--why …]` | whether a card that is not ready is held: at `gate` it goes back to the product role with the reason, in place of starting; with no mode it says which is in use. [When to say `gate`](../operations.md#ready-before-the-lane-no-card-takes-a-lane-before-it-is-verified) |
| `beeverforge project remove <name>` | unregister, and delete the project's scheduled rounds from the engine; a name that is not registered is refused (exit 2) with the roster. When the engine does not answer, the project is removed all the same and the command says the rounds are still there: each deletes itself the next time it runs |
| `beeverforge project forget-conversations <name>` | delete every recorded conversation turn — a data-deletion request. Irreversible, asks first, and touches only the client's conversation, never the platform's operational memory. Conversations belong to the PRODUCT, so the other registry projects of the same product are named before it asks, and theirs go too — the rows recorded before memory was keyed by product included. What was derived from them goes with them (the product's index lines, its search record, each recall index), and so do the files sent in them and the names people gave them. It is the `conversations` layer of `project forget`, through the same function — and, like its `engine` layer, it closes the product's conversation runs in the durable engine that no turn is at work in, so the engine's retention expires the messages and replies they held (an open run's history is never retained away) |
| `beeverforge project forget <name> [--yes] [--with-context] [--keep-closed-cards] [--no-backup]` | forget EVERYTHING the product role remembers about a project — to run it again as new, or to answer a request that it be forgotten. Layer by layer, each through its own store's deletion: `conversations` (as above), `engine` (the product's conversation runs and the project's tech-lead run in the durable engine, closed — a run with a turn at work is left open and said — so the engine's retention, which the line names, expires what they held; the next message starts a new run), `loops` (the project's loop ledger), `records` (card verdicts, preview records, the panel's messages, the card's record of its transitions, and who allowed a change to preview with its own shape), `intake` (the intake cases, the record of what the role told and the plans it laid out in the conversations), `closed cards` (removed from a board that removes cards — refused by name on one that has no removal of its own; `--keep-closed-cards` keeps them), `context` (only with `--with-context`: the conversations' distillates leave the context repository in one commit; the requirements the role wrote are named and kept — a requirement is retired with `product_drop`, not deleted) and `processes` (this process's copies; restart the worker and the panel after). Refused while a job or a conversation turn runs on the project, or while the engine that would say cannot be read. Says what it keeps before it asks; backs up the metrics store and the board through SQLite's own backup, the memory directories and the product's files into `backups/` beside the registry first (`--no-backup` for a deletion request, where a backup keeps what was asked to be deleted); ends with one line per layer — forgotten, kept, refused or failed — and exits 1 when any was refused or failed. The deployment's people, the cost rows, the rounds' marks and every other project's rows are never touched |

`project add` also takes `--option axis.key=value` (repeatable) for the tracker, forge or box options at registration — the same keys `set-tracker-options`, `set-forge-options` and `set-box-options` take, so a first registration is one command.

The registry is **operator-owned**; the agent cannot reach it. That is why the harness choice, the
credentials and the box configuration live there rather than in the manifest inside the repository
the agent edits.

**First-time setup** — `beeverforge onboard <name> --yes` (worker) does the whole of it,
measured: per repository it reads the manifest out of the code, **proves it in the real box**,
generates the module map, and opens one pull request carrying all three with the proof's
verdict in the body; then creates-or-uses the context repository and proposes the backfill the
same way (a context repository born empty gets the declaration as its first commit instead —
no pull request can target a commitless base). Creating one is the `product_init` action, as
`product init --create-context` is: like every command that changes the installation, `onboard`
changes it only through an action. `--source owner/repo` (repeatable) names the repositories of a multi-repo product —
N repositories, N proofs, N pull requests; `--skip-context` leaves the context half out. A
failing proof does not withhold the pull request — it is quoted in it. Walked in [ONBOARDING §3](../ONBOARDING.md).
`beeverforge onboard status <name> [<id>]` says how an onboarding stands, while it runs and after:
each repository with its step, what is being done now, how long it has taken and what the agent
passes cost. It reads the record the run keeps, for a run in any shell or on the worker, and starts
nothing. It exits 0 whenever it could answer, whatever the run's own end was. A project that is
itself named `status` is onboarded with an option first: `beeverforge onboard --yes status`.
Without `--yes`, `beeverforge onboard <name>` names the repositories it would open a pull request
on and what the agent passes may cost, starts nothing and exits 2: `--yes` approves both.
`--resume` goes on from an onboarding that stopped: what already has its pull request open, the
context repository included, is skipped and named.

**Where the design records live** — `beeverforge records where [<name>]` is read only: for every registered project (or the one named) it says whether its design records are in the context repository (`docs.records: context`, with how many there), in the code repository (with how many, and the `beeverforge records move <name>` dry run to read — a project with no registered context repository says there is nothing to move instead), in BOTH — a move **half done**: the records are in the context repository and the card that takes them out of the code repository is not delivered, so it names that card and prints no move command — none, or **could not be read**, with why: a repository that does not clone, a manifest that does not load or is not there. A project nobody could read is never counted as having none, and the command then exits 1. Two shallow clones per project, removed afterwards; nothing is written, no card is filed. A NEW project starts in the context repository: `project init` and `onboard` write `docs.records: context` when the project has one (see [ONBOARDING §4](../ONBOARDING.md)).

**Moving the design records** — `beeverforge records move <name>` takes a project's design records
from its code repository to its product's context repository, where design records live (T7). A
DRY RUN BY DEFAULT: every record, where it goes — the folder the context repository's
`.beeverforge/product.yaml` declares (`records_dir`, `design-records/` by default) — and what cites
it, in both repositories; the card `--apply` will file; and every file of the code repository that
cites them and stays, grouped — **the tests that open a moved file first, named as failing until
adapted**, then the tests that only mention one (in a comment, a docstring or a sentence), source
files, documents and configuration. A test OPENS a file when its code holds the path in a string
used as a path; a document is never listed as a test. Nothing is written.
Read it, then `--apply`: one commit in the context repository by the factory (ids and file names
kept, each record saying where it came from in a `moved_from:` front-matter key), then **one card
in the project**, filed through its door into the backlog. Taking records out of a code repository
is a change to that code, so the builder does it under the project's gates and review: the card
is the Tech Lead's, says it delivers code, lists the files to remove, gives the pointer file's
words (`README.md` in their folder) and the manifest's one edit (`docs.constraints` gives way to
`docs.records: context`), names every citing file grouped, and carries three criteria, each with
its proof (`proves_with`): the test suite passes (the project's suite gate), no file refers to a
moved path that is gone, and the pointer is there (both by a new test the card names). The command
pushes nothing to the code repository; a person queues the card. Safe to run again: a record
already there as it is is not written twice, the card is named and never filed twice, and once it
is delivered there is nothing to move. Until then the project holds its records in both places:
the dry run says HALF DONE and names the card that finishes it, and every pass — and the Documents
area — reads each record once, from the context repository. A record whose id or file name the
context repository holds with other words is a conflict: `--apply` writes nothing until a person
reconciles it, and the write asks again, so one pushed there after the dry run is never written
over. Only numbered records move: the folder's index (`README.md`, which the pointer replaces), a
template or an unnumbered note is left where it is, and the dry run says why. A record that is a
symbolic link, or a records folder of the context repository that is one, is never followed: the
move stops on it, by name. A card the tracker created without its words is written whole through
its door on the next `--apply`. So does a tracker that cannot be reached, or a board on which a new card would be
born in the column the factory picks work up from. A move whose context half is written and whose
card could not be filed ends by saying what was written where and what is not done, and exits 1;
`--apply` again files the card without writing anything twice. A project with no context
repository, or whose forge is this machine, is refused in one sentence. The open cards that cite a
record by its former path are listed by the dry run and corrected by `--apply`, each through its door
with one comment that says every path and what it became; a card being worked on is left and said.

**The cards that cite a moved record** — `beeverforge records cards <name>` lists the open cards that
name a design record by the path it had before it moved, for a project whose records moved before, read
from what each record says of where it came from (`moved_from:`). Nothing is written without
`--apply`, which corrects them as the move does. A card not corrected is held for nothing: every
reader follows a record's former path to where it is now. A board or a context repository that could
not be read is said and exits 1, never "no card cites them".

**Cards that wait on a title** — `beeverforge waits repair <name>`. A breakdown files a card that
builds on a part it could not file waiting on that part's title, because the part has no number yet.
The next breakdown of the requirement files what is missing and writes its number on the cards behind
it; this command does the same for cards already on a board whose part was filed some other way. A DRY
RUN BY DEFAULT: every title open cards wait on, the cards, and the card it is — the one card of the
same requirement that carries the title. A title no card carries, or that two do, is listed with the
cards it could be and never guessed: `--is "12=34"` (repeatable) says that the part #12 waits on is
#34, for every card waiting on it. `--apply` writes the known ones, each through its card's door with
one comment. A card a person decided for is left as it is, a wait that would close a circle is not
written, and running it again writes nothing twice. It exits 1 when a card could not be written.

**Renaming the former folder** — `beeverforge migrate <name> --yes` proposes renaming
`.openfactory/`, the platform's folder under its former name, to `.beeverforge/`:
one pull request per repository, on `beeverforge/migrate-folder`, for a person to merge. It looks
at the project's code repository, the ones named with `--source owner/repo` (repeatable) and its
context repository, each from a throwaway clone of the base branch. A repository that carries only
`.openfactory/` gets the folder moved with `git mv`, and the `.openfactory/` paths written in the
moved files (a `preview.compose: .openfactory/preview.compose.yml`) rewritten, line endings kept;
nothing outside the folder is edited, and the pull request names the files a path was rewritten
in. Files OUTSIDE the folder that still mention `.openfactory/` (a `.gitignore` line, a CI step, a
document) are named in the pull request and in the line printed, for you to update: they are not
changed, and once the rename is merged they point at a folder that is gone. One already on
`.beeverforge/`, or with neither, is left alone; one that carries both gets no pull request, and
the line says `.beeverforge/` is the one read and `.openfactory/` is yours to reconcile and remove.
Safe to run again: an open pull request is named, never opened twice, and after the merge the run
does nothing. A `beeverforge/migrate-folder` branch with no open pull request (an interrupted run,
or a proposal you closed) is named and never reopened: delete it to propose the rename afresh. One line per repository; a repository that could not be cloned, asked or pushed to is
one sentence with the cause and the remedy, the others still run, and the command exits 1. Nothing
is written into a checkout — a project whose forge is this machine is refused (exit 2), with the
`git mv` to run there yourself.

**The environment session** — `env read <path-or-name>` proposes the manifest and writes
nothing; `env apply <path-or-name> --yes` writes it into that checkout (`--accept`, `--set`,
`--force`, `--out`). With **no checkout anywhere**, `env apply <name> --yes --pr` has the worker
clone the repository and propose the manifest as a pull request instead — the whole session is
walked in [ONBOARDING §3](../ONBOARDING.md).

**The product's people** — `product people set <name> <person:role>… [--file <path>] [--yes]` (the role is `admin` or `engineer`; a file holds one `person:role` per line) shows what it would add and remove and writes only with `--yes`; it sets the whole list of who may approve (`admin`) or act (`engineer`) on the product in one registry write: a person left out is removed, naming nobody is refused and never empties the lists, and the rest of the product's entry stays. A call that matches what is held answers unchanged without rewriting the file; a malformed entry or a second role for one person is refused (exit 2) and nothing is written; a project with no `product:` section is refused naming `product declare`. `product people list <name>` reads the list with its digest. They are the `product_people_set` and `product_people_list` actions.

**The context repository** — `product declare <name> <repo>` names one the client ALREADY has
(GitHub `owner/repo`; Azure `repo`, or `Project/repo` across projects) and reads it back with
both credentials that will open it. `product init <name> --create-context --write` creates one
where the credential may. `product init` is the `product_init` action: its `data.steps` say what
the context and the declaration came to, and running it again creates nothing twice and finds a
review it already opened. A credential that may NOT create says so and names `declare` — the
enterprise shape where repository creation is somebody else's process.

**A product before its code** — `product start <name> <context-repository>` registers a project
with its context repository and NO code repository (GitHub `owner/repo`, the Azure DevOps clone
URL, or on one machine a short name, created when it does not exist), and reads the context back.
Its product owner's conversation, its requirements and its context work at once; everything that
needs code refuses it by name — the action rows that do (`no_code_yet`), pickup, `box prove`,
`run`, `poll`, `project init` — and the doctor says the state in one `code` line, which `env
check` holds on. A context that already lists sources leaves its product role off until its first
source is one of them. `product first-source <name> <path-or-url>` gives it its code repository,
on the forge its context is on: the registry's checks first, then the first entry of `sources:` in
the context, then the registry — and the breakdown needs no other step. With `--create --dry-run`
it returns the plan of the repository it would create — which repository, where, and from what
— and makes nothing; only `--create --yes` creates it in the product's forge organisation when
it does not exist, empty or from the `--template` named. Without `--yes` the creation is refused
with the plan and nothing is made. What it is to hold (language, framework, build) is read from
a document in the product's context or from `--language`, `--framework` and `--build`, never
guessing. A second run finds the repository and says `data.found`, and a credential that cannot
create a repository in that organisation is refused by name. Onboarding then runs on the new
repository (`skip_context`), and the breakdown waits until its box is proven, saying whether the
manifest or the box proof is missing. A context
that lists other repositories and not this one is refused, with nothing written. Both are action
rows (`product_start`, `product_first_source`), the same on `POST /api/act/{name}`. Walked in
[ONBOARDING §9b](../ONBOARDING.md).

**The box proof** — `box prove <name>` runs the project's own `setup:` and `validate:` inside
the real box and saves the verdict; `box status <name>` says whether it still holds, what moved
if not, and **what the proof is pinned to** (the box's toolchain — a rebuild that leaves it
unchanged does not expire the proof). Both take `--repo owner/repo` for a multi-repo product's
other repositories — the proof and the pickup gate are per repository
([ONBOARDING §5](../ONBOARDING.md)). `box status --json` prints the same answer as a versioned
document (`beeverforge.box-status/1`): the proof's `digest`, its `toolchain` pins one per entry,
its `state` (`valid`, `expired`, `failed`, `unproven`) and the remedy, with the same exit code.
The proof is pinned to the commands — `setup:`, `validate:`, the toolchain — and records that
they ran green when it was taken; it is not re-run per ticket. A suite that goes red afterwards
(a machine that lost its registry, a test added since) fails in the job's gate, not in the proof:
a valid proof is not a green suite, and `box prove` again is how to find out.
On every box kind, the proof also asks the project's harness one read-only question inside the
box (a few tokens, recorded as spend); on a box that runs an image it is asked once the route's
variables are present there. It runs on the planner model tier (`BEEVERFORGE_PLANNER_MODEL`) and
the harness is stopped after 120 seconds. A credential the harness itself refuses fails the proof
with the harness's own words; a rate limit, a vendor or network failure, or no answer within those
120 seconds is advisory and leaves the proof standing. The worker's own copy of the harness, which
sizes cards and runs the other judging passes, is asked the same question on the model those roles
run; its line (`judging harness`) names its path and version and is always advisory.
Each project is proven on a branch and in a working tree of its own, so two projects proved at
once never meet. A second `box prove` or `box answer` of a project while a proof of it is running
(onboarding's included, from this process or any other on the machine) is refused with one
sentence and exit 1 before it touches the checkout or the box (a `--ref` proof's own checkout
included), and records nothing: run it again when that one ends.

---

## Previews

A change running as the whole product before its pull request merges. Walked in [ONBOARDING
§11c](../ONBOARDING.md); what the deployment needs is [setup/previews.md](../setup/previews.md). On
the compose stack every one of these runs inside the worker, where the daemon, the registry and
the records are.

| | |
|---|---|
| `beeverforge preview draft <project-or-path>` | what a proposal would contain, every line with its tier and the file it was read from. Writes nothing, builds nothing |
| `beeverforge preview propose <project> --yes` | draft how the project runs and open it as a pull request of its own, on `beeverforge/preview` (on a local path: write it into the checkout). `--accept` writes inferred lines, `--set preview.<field>=<value>` answers one, `--as-card` files the questions as a card, `--prove` builds the base with the draft applied once on the deployment's runtime, `--source` names another repository, `--product` drafts a product's shape into its context repository |
| `beeverforge onboard <project> --with-preview --yes` | §3's onboarding, and the preview proposal after each manifest |
| `beeverforge preview prove <project>` | bring the base product up once on this deployment's runtime, wait until it is ready, take it down. Refused where no runtime is named |
| `beeverforge preview login <registry> -u <user>` | store a registry login for previews only, in `BEEVERFORGE_PREVIEW_DOCKER_CONFIG` |
| `beeverforge preview start \| stop \| restart <project> <unit>` | the card's buttons: `<unit>` is a card number, or a requirement as `req0012`. `restart` rebuilds from the pull request's head |
| `beeverforge preview read <project> <unit>` | what the worker last recorded: state and why, each service and what it is built from, notes, where the logs are |
| `beeverforge preview logs <project> <unit> [service]` | the logs a preview kept — each service's and the build's, kept before every stop |
| `beeverforge preview ls` | every preview on this deployment's runtime, exited ones included, with who started it, when it ends and its disk |
| `beeverforge project set-preview <name>` | the operator's policy: `--required/--no-required`, `--hours`, `--env svc=NAME[=WORKER_NAME]`, `--build-arg`, `--network`, `--cpus`, `--memory`, `--clear-env`. `project show <name>` reads it back |

---

## Partner certification

`beeverforge certify deployment --partner <slug> --profile <light|standard|enterprise>
--practitioner "<name>"` gathers an evidence pack from the deployment it runs on, for the
implementation partner program: one entry per control (pass, fail, `n/a` where the profile does
not require it, `unknown` where it could not be read), the box proof of every repository, the
sanitised `preflight`, `doctor` and `box status` diagnostics, and `redactions.json`. Every
organisation, repository, project and person is a pseudonym from a per-pack salt; URLs, hosts,
e-mail addresses, paths and credentials are dropped; the practitioner is the one name kept.
`--dry-run` prints every file and writes nothing; without `--yes` nothing is written. `pack.json`
validates against `beeverforge/certify/pack.schema.json` (`beeverforge.certify/1`). `certify verify`
also reads a pack and a thresholds file OpenFactory 0.7 wrote, as `openfactory.certify/1` and
`openfactory.certify.thresholds/1`, until 1.1.

The pack's `outcomes` cover `--window-days` (90 by default): jobs run and how each ended (read
from the line the workflow writes in the job's journal when it ends, never from the job's last
progress), parks by the tech-lead's classes, the median and p90 cost per merged ticket, the median
time from pickup to `pr_open`, review rejections and repair passes per job, the oldest card in
Needs Action, the platform versions the jobs ran on, and the `box prove` runs. Counts and medians
only; a measure that cannot be read (no metrics store, no journals where certify ran, a card
record that began inside the window) is `null`, and `outcomes.not_measured` says why.

Three controls ask the forge, read-only, through the project's own forge row: C-BRANCH (the base
branch requires a pull request, keeps history linear, blocks force pushes and allows auto-merge),
C-WORKFLOWS (the credential a job holds cannot write the CI definitions) and C-VERSION (the running
version is the latest published release or the one before). What the forge cannot answer — a
credential without the scope to ask, a vendor that does not publish it, no network — reads
`unknown`, never `pass`.

`beeverforge certify verify <pack.tgz> [--profile <p>] [--thresholds <file>]` checks a pack
offline, the way the submissions bot does: every member a regular file, `pack.json` against its
schema, `SHA256SUMS` and `pack.json`'s own checksums against the files, the signature, and every
threshold in `beeverforge/certify/thresholds.yaml` (or the `--thresholds` file, which replaces it
whole), each reported by id. Exit 0 when everything holds, 1 with one finding per failure, 2 when
the pack or the thresholds file cannot be read. An `unknown` control is never a pass, and an
outcome the pack did not measure fails its threshold as "not measured", never as zero.
`--allow-unsigned` stops an unsigned pack being a finding, for a rehearsal; the submissions bot
never passes it.

Not built yet, and said in every pack: the signature, so every pack is a `signature` finding
without `--allow-unsigned`.

---

## The rest

| | |
|---|---|
| `beeverforge autonomy <project> [--days N] [--json]` | how many of the project's cards reached their merge with no repair pass and nobody stepping in, read from the card's record — beside it the code-writing passes per card, how many repair passes each card took (0, 1, 2, 3+) and why cards parked, classified from the recorded note. **Measurement starts with cards promoted from 0.5.0 on**: older cards are listed as *before the record* and never enter a rate, so do not quote a yield over them. Beside them, `lane_history` reads the repository's history for what a second and a third lane would have given: how many neighbouring pairs of changes share a file, how often a second lane would have waited, and how often a third one would have waited, with hot paths left out too (`docs/configuration.md`, *How many cards of a project run at once*). A history shorter than the configured minimum (40 changes by default) or one that cannot be read says so and is never an error. Beside it, `lane_measure` reads the cards' records for what the overlap hold did: what share of cards with a recorded prediction had a usable one, how often a card changed a path nobody predicted, and what share of the time cards waited for a lane was a lane free for an overlap (overlap waits with a free lane over every wait of both causes `overlap` and `lane_full`; no wait gives no share and says no card waited); `--days` narrows it too, and fewer cards than the configured minimum (8 by default) says so instead of a percentage. Writes nothing. `--json` is the `autonomy` block of `GET /api/metrics`, which the cost dashboard shows; a store that cannot be read exits 2 with the cause and what to check |
| `beeverforge audit` | list the durable audit records: who asked the factory to do what, allowed or refused. `--actor` matches an id or display, `--action` one action, `--project` one project, `--outcome` `ok`, `refused` or a refusal code or reason, `--since`/`--until` inclusive ISO-8601 bounds, `--limit` 1 to 1000 (default 100, newest matching records in chronological order) and `--json`. The same filters and bound are `GET /api/v1/audit`; records live in the deployment's metrics store under kind `audit` and are kept for 365 days ([rotation and retention](../rotation-and-retention.md)) |
| `beeverforge serve` | the core's API, its streams, the sign-in and the previews, and no page, `--host`/`--port`. An unset `BEEVERFORGE_PANEL_TOKEN` means **open** — fine on a laptop, wrong for anything reachable |
| `beeverforge worker [--with-panel [--panel-host H] [--panel-port P]]` | the durable worker in the foreground. `--with-panel` also serves the core's API, with no page (on `0.0.0.0` unless `--panel-host` says otherwise, e.g. `127.0.0.1` for a sidecar) and supervises both: the worker image's command for one long-lived container against a remote engine. It needs `TEMPORAL_ADDRESS` (plus `TEMPORAL_NAMESPACE`/`TEMPORAL_API_KEY` for a hosted engine) and refuses without it. The core shares the worker's environment, credentials included, so off the loopback it also refuses to start with no sign-in: set `BEEVERFORGE_PANEL_TOKEN` or `BEEVERFORGE_PANEL_TOKENS` (anything else that closes it, such as single sign-on, counts too). SIGTERM stops both, and when either ends it exits with that one's status ([operations](../operations.md)) |
| `beeverforge bot-token` | mint a GitHub App installation token (~1h). On the onboarding path this is **the App smoke test** and nothing else: a printed `ghs_…` proves App ID, key and Installation ID agree, and there is nothing to save — the factory mints its own per job ([the guide](../setup/github.md) §5). The `export BEEVERFORGE_BOT_TOKEN=$(beeverforge bot-token)` form is for a shell that needs a token for a one-off `gh` command. Reads the key from `BEEVERFORGE_GH_APP_KEY` (a path) or `BEEVERFORGE_GH_APP_KEY_CONTENT` (the PEM itself); `--key-path <file>`, with `--app-id` and `--installation-id`, wins over both, so a newly downloaded key can be proven before it is deployed. A `--key-path` that is empty or cannot be read is refused by name (exit 1) and the environment's key is not used instead |
| `beeverforge knowledge build \| check` | build and inspect the Knowledge Layer bundle — a module map the agents are handed. On by default ([ADR-0035](../adr/0035-knowledge-layer-on-by-default.md)). For a project the factory cloned itself, `build --publish` pushes the map to the repository's knowledge branch — without it the map lands in a disposable clone and the command says so. `--repo owner/repo` targets a multi-repo product's other repositories |
| `beeverforge knowledge system PATH…` | the system layer of a product, derived from local checkouts of its sources (`NAME=PATH` names one): its components, the APIs, events and databases between them, and — first — what could not be derived. No model, no network, and nothing in the checkouts is run. `--out DIR` writes the five files the knowledge refresh publishes at `.okf/system/` in the context repository ([the knowledge layer](../knowledge-layer.md) §9; ADR-0052 D17, #268) |
| `beeverforge approver add \| list \| remove` | manage the legacy approver store, whose entries are people holding the `approver` role until BeeverForge 1.1. Production is never released from chat ([ADR-0016](../adr/0016-slack-actions-authorization.md)). `add` (password prompt; stored as salted scrypt, a legacy SHA-256 hash still accepted) and `remove` print a deprecation notice naming where the role is granted next (the registry's `roles:` or the identity provider's group map) and are safe to repeat; a write is atomic, so a step stopped halfway leaves the old store whole and a rerun completes it. `list` says on stderr which store it read. While `BEEVERFORGE_APPROVERS` is set it is the store, so `add` and `remove` refuse (exit 2) instead of editing a file nothing reads |
| `beeverforge people invite \| revoke \| name \| list` | the people this deployment names by invitation (the `local` identity row). `invite <id> [--display] [--product] [--board]` prints a one-time link — once; the store keeps its hash — that registers the person with a name and a password of their choosing and records who vouched for them: the login that runs the command, always (`--by`, which named somebody else, is refused); `revoke <id>` takes them off the deployment — their registration, every session they hold and any link still open for them — and records who did it, refusing the last person registered while no credential is configured, since the panel would then open to whoever arrives; `list` shows who is registered and which links are still open. `name <login> <display>` says what a login is called (a tracker account nobody registered here, or one registered under the login itself), so a sentence that sends somebody to the approvers or the operators names each person once, by that name; two logins given the same name are one person, and a login nobody named is said as it is. The same acts are the `people_invite`, `people_revoke` and `people_name` actions on the panel ([configuration](../configuration.md)) |

---

## One thing that is not obvious

`beeverforge` is not on your `PATH` after a plain clone — it lives in the virtualenv
(`.venv/bin/beeverforge`). Every document, including this one, writes `beeverforge <command>` as though it were
installed. It is the first command a new adopter runs and the first one that fails, and it is
listed here because saying so costs a line and discovering it costs an evening.
