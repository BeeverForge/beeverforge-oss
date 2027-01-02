# Configuration

Three places, and **which one a thing lives in is a decision, not an accident**:

| | who owns it | why |
|---|---|---|
| **the manifest** — `.beeverforge/project.yaml`, in your repository | the client's team | it describes the *work*: how to install, how to validate, what the components are |
| **the registry** — `registry.yaml`, on the deployment | the operator | it describes the *installation*: credentials, which board, which harness, which box |
| **the environment** — `.env`, SSM, Secrets Manager | the operator | secrets, and only secrets — or where a store reads them from ([the credential store](#the-credential-store)) |

The boundary between the first two is a **security boundary**. The manifest lives in the repository
the agent edits, so anything an agent could rewrite to its own advantage belongs in the registry.
`box.image` is the sharpest case: an agent able to set it would be choosing its own root filesystem,
turning *"the agent wrote the wrong code"* into *"the agent picked the machine"*.

---

## The manifest

**The folder has two names.** BeeverForge's is `.beeverforge/`; OpenFactory 0.7 called it
`.openfactory/`, and a repository that keeps that folder is read there — the manifest, the
product's `product.yaml`, the profiles, a preview's compose file — and what BeeverForge writes into
it (`env apply`, `onboard`, `preview propose`, an import's record) lands there too. Nothing renames
it for you. A repository that has neither gets `.beeverforge/`. When a repository has both,
`.beeverforge/` is read, nothing under `.openfactory/` is, and `beeverforge doctor` names the stale
one. The floor protects both.

48 fields, **all optional** — an empty file loads. The ones that matter:

```yaml
version: 1
base_branch: main
merge_policy: human          # human | auto

setup:
  - "pip install -e '.[dev]'"

validate:                    # the REAL quality floor: the platform runs these
  test: "pytest -q"          # and reads the exit codes. It does not trust the
  security: "bandit -r . -ll -q"   # agent to have run them.
  lint: "ruff check ."
  type: "mypy ."

docs:
  constraints: docs/adr/**   # the constitution — inlined newest first, the rest named by path

components: {}               # only if polyglot or with risk zones
  # backend: { path: app/, stack: python, risk: normal }
  # infra:   { path: terraform/, stack: terraform, risk: high }
```

**`merge_policy: human`** is the recommended first setting: the bot opens the PR, a person merges.
`auto` merges when gates are green, review did not reject, and no high-risk component was touched.

**A `risk: high` component stays human-gated even on `auto`.**

**The gates see what `setup:` installs from the committed files.** What the box's Python holds is
read when `setup:` ends and again before the gates. A package added, removed or changed since, by
the builder's own `pip install` for one, is taken out (with `setup_environment: clean` the
environment is made again) and `setup:` runs once more before any gate runs (where the Python has no
`pip`, each package is removed by its own record of its files); a red gate then names
what was taken out. An older version is put back from the index `pip` is configured with in the box,
not from one a `setup:` command names with `--index-url`. So a package the code needs is declared in
the project's own files. When nothing changed, `setup:` is not run again. Only the `python3` first on `PATH` is read, and what a
`validate:` command itself installs with a bare `pip install` is the project's. A box that shares the
machine's Python, the `worktree` box for one, is left alone unless the project asks for
`setup_environment: clean`.

**`validate` is the whole integration.** Commands are shell strings and only the exit code is read.
That is what makes any stack work at the calling surface — and it is also the entire extent of the
stack knowledge, so a language the presets do not know still works, it just brings its own commands.

**A command that picks its tests from the change reads `BEEVERFORGE_BASE_COMMIT`.** It is the full id
of the commit the job's branch is based on: the one it was cut from, where a reopened pull request
left the base, and, after the platform rebased the branch or merged the base in, the base's new
commit. The commit is in the workspace, so `git diff "$BEEVERFORGE_BASE_COMMIT"` is the change alone.
Do not measure from `origin/<base>`: the platform moves no ref in the workspace, so after a rebase
that name still means the old base, and the base's own new commits read as part of the change.

```sh
# scripts/test-the-change, run by `test: "sh scripts/test-the-change"`
if [ -n "$BEEVERFORGE_BASE_COMMIT" ]; then
  # both names of a moved file, and the new files nobody added yet
  changed=$(git diff --name-only --no-renames "$BEEVERFORGE_BASE_COMMIT" &&
            git ls-files --others --exclude-standard) || exit 1
  echo "$changed" | grep -qv '^docs/' || exit 0   # only documents changed
fi
exec pytest -q
```

Every `validate:` command of a job has it, and so has the coding agent, so that the command it runs
picks the tests the check will. **When it is not set, run everything**: it is not set where there is
no change to measure (`beeverforge box prove`, and a check run on the base to see whether the base
fails it too), in `setup:` and `test_inventory:`, or when the base is not known (a box from an add-on
that does not say it). A command that ignores it runs as it always did.

The floor (`beeverforge conformance`) requires `test` and `security`. Note that it is a command somebody
runs, not a gate on the job path — see [05](../STATUS.md).

**A field name typo is fatal here** (`extra="forbid"`), deliberately: the manifest is in your
repository, in your diff, in your review. The one trap is that `validation:` is silently accepted as
a synonym for `validate:`.

**The promotion chain is yours to name** (#109). `environments:` declares the deploy targets the
platform observes after a merge; `promote: [dev, qa, producao]` declares the order it walks them,
and the LAST entry is production — a human approves it from the panel, always, whatever your shop
calls it, so the manifest agrees with your change-management document instead of renaming a stage
to satisfy ours. A chain step with no matching environment is refused with both sides named; an
environment declared but absent from the chain is warned as unwatched, never silently accepted.
Omit `promote:` and the two fixed names apply — `staging` observed if declared, `prod` gated if
declared; environments with neither name and no `promote:` are refused, because that chain walks
nothing and the delivery would be announced at the merge. Every stage the chain walks, production
included, declares `deploy_ref`, `health_url`, or both — a stage with neither is refused rather
than counted as reached with nothing seen — and a deploy still pending is waited for, never
passed (#501). A stage counts as reached only on what was observed (#518): a green deploy of this
change, or a `health_url` that answered healthy. A `deploy_ref` nothing recorded this change
against (*unknown*) goes to the `health_url`, and with none the stage is held as not reached. On a
project with no CI (`ci: none`, which a `forge: local` project gets by default), nothing reads a
deploy, so every stage of the chain needs a `health_url`; the manifest is refused when it loads
until it has one, or until the registry names a CI that reads deploys (`forge.options.ci`).

**Measured limitation — one base branch.** `base_branch` is both where the factory's PRs land and
where the release tag is cut. A two-branch flow (integration `develop` + release `main`) cannot be
expressed: with the integration branch as base the release tag lands on the integration tip, and
with the release branch as base the factory's PRs bypass integration. If your shop runs two
branches, point the factory at the branch releases actually cut from and let your own CI carry
integration — and raise it during onboarding rather than discovering it at the first release.

**`preview:` says how the product runs for a preview** of a change before it merges ([ONBOARDING
§11c](../ONBOARDING.md)): `compose` (one file or several, merged the way compose merges them, read
from the base branch and never from the change), `expose` (service → the port it listens on inside
its container), `data` (per service, a shell command or an argument list, run into fresh volumes)
and `exclude`. Nothing in it grants anything: which names a preview may receive, whether one is
required before a merge, how long it lives and what it may reach are the operator's, in the
registry below. `env apply` never writes it; `beeverforge preview propose` proposes it on a pull
request of its own. A product of several repositories declares the same block, plus where its
compose file lives (`compose: {repository, paths}`) and `dirs:`, in the context repository's
`.beeverforge/product.yaml` instead.

---

## The registry

```yaml
projects:
  acme:
    name: acme
    repo_path: /var/lib/beeverforge/repos/acme      # local path
    tracker: { kind: github, repo: acme/api,
               options: { board_owner: acme, board_number: "3" } }
    harness: codex                            # or per role, below
    language: pt-BR                           # when an agent SPEAKS FIRST (unset: en)
    box:
      image: mycorp.azurecr.io/ci-base:2026.7 # what your CI already runs on
      pull_credential: file:acme-registry     # a REFERENCE to the registry's secret, never the secret
      pull_username: ci-bot                   # the registry user it belongs to
      env: [ACME_PACKAGE_TOKEN]               # NAMES the box may receive, never their values
      network: beeverforge-egress                    # bound what agent code can reach
      # cache_volume: beeverforge_cache              # not beside setup_identity_env below
      feeds: {identity: workload, identity_client_id: "…"}   # who reads the private NuGet feeds: never the identity a forge merges with (docs/setup/azure-devops.md)
      cpus: "4"
      memory: "8g"
      # privileges: docker                    # what the box starts with (unset: reduced, see below)
      setup_identity_env: ACME_FEED_TOKEN     # what `setup:` alone reads a minted token from (unset: nothing)
```

**Every option above is written through a verb; the file stays readable and is never edited by
hand.** `beeverforge project set-box-options <name> <key=value>…` sets the box options besides
`image` (an empty value or `null` clears one; `env` and `pull_credential` never name a factory,
forge or tracker credential or the worker's own cloud keys, and `cache_volume` and `network` are docker names, not `host` nor the deployment's own); `beeverforge project set-forge-options <name>
identity=workload [identity_client_id=<client-id>] [token_env=<NAME>]` sets the forge's workload
identity and credential variable; `beeverforge project set-tracker-options <name> <key=value>…`
sets the tracker's; and `project add --option axis.key=value` takes the same keys at registration.
`set-box-options`, `set-forge-options` and `set-tracker-options` have `--dry-run` to print the old
and new value of every changed option and write nothing; `null` clears an option, so a credential
switches between a token and the workload identity without an edit. `beeverforge doctor <name>` names any key the model does
not know and where each option in effect comes from.

**`box.privileges` is what a container box starts with.** Unset or `reduced`, it drops every Linux
capability but `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `KILL`, `SETGID`, `SETUID` and
`NET_BIND_SERVICE` (enough to install packages, start a database as its own user and signal it), and
no process in it can gain more (`no-new-privileges`). So for an image whose user is not root,
`sudo` and every other set-uid program give it nothing. `docker` starts the box with Docker's own
defaults: choose it for an image whose user is not root and whose `setup:` uses `sudo`, or for a
`setup:` that needs a dropped capability. It is the operator's to set, never the repository's; any
other value is refused. A box that runs no image of
its own ignores it. A proof already taken does not expire when this changes, so run
`beeverforge box prove <name>` after you change it or upgrade into it.

**`box.setup_identity_env` hands `setup:`, and nothing else in the box, a token minted from the
machine's identity**, for a private package source on a deployment that stores no token. It names the
variable your `setup:` reads. It needs a forge that declares `identity: workload` and is refused by
name otherwise, as it is when `box.env` lists the same variable or `box.cache_volume` is set (an agent's
pass writes into that volume, and a later `setup:` that holds the token could run what it wrote). Read what it reaches in
[SECURITY.md](../../SECURITY.md) ("Credential reach") before you turn it on: on Azure DevOps the token
also reaches the repositories and the boards.

- **`setup:` has to leave nothing behind.** When it ends, the platform looks for the token in the box:
  in a process `setup:` left running and in the files it wrote, a `.npmrc` or a credentials file
  included. The job stops before any agent pass and names what it found, so have `setup:` remove the
  file, or end the build server it started, as its last step. Any process counts, because it was
  started with the token: a `setup:` that starts a service your gates need (a database, say) cannot be
  handed it. On a worktree box the file stays until somebody removes it, and the next job stops there
  too.
- **A job hands it over on merged code only**, when it starts fresh from the project's base branch. A
  job resumed after a stop, a CI repair and a card stacked on another run `setup:` without it, because
  their checkout holds commits an agent wrote and nobody merged. **What that costs you:** when your
  `setup:` cannot do without the private source, those attempts fail at `setup:` and go to the
  operators. If the tool's error only says that a package was not found, the builder gets its one pass
  at it first.
- **A proof hands it to the `setup:` it is asked to prove**, which during onboarding, or with
  `beeverforge box prove --ref`, is not merged yet. `beeverforge env check --restore` hands it to the
  base branch's. The rehearsal of onboarding runs `setup:` without
  it, and so does a remote box, which says so in the worker's log.
- **It works in the container box, and in the worktree box on Linux.**
- **Whether your package service accepts such a token was not measured.** `beeverforge box prove` runs
  your `setup:` with it and shows the answer.

**The box image's pull credential is a reference, used for the pull and never handed to the box.**
`box.pull_credential` names the registry's secret the way `token_env` names an axis's
([the credential store](#the-credential-store)), and `box.pull_username` the registry user it
belongs to. When the image is not already on the worker's daemon, the worker resolves the secret, writes it
into a client configuration made for that one pull, pulls, and deletes the configuration; the
daemon keeps the image and never the login, and nothing of it reaches the box, whose environment
holds only `box.env` and the harness's own token. `beeverforge box prove` pulls the same way. Unset,
the image is pulled as before, with whatever the daemon's client already holds. A container box
honours it; a box that runs no image of its own says it is ignored, as it does for every image
setting.

**A project on ONE MACHINE names no vendor at all**, which is what `beeverforge project init
<name> <path>` writes:

```yaml
projects:
  myapp:
    name: myapp
    repo_path: /home/me/code/myapp          # the person's own checkout — this IS the forge
    tracker: { kind: local, repo: myapp }   # the board and the cards, in a file beside this one
    forge:   { kind: local, repo: myapp }   # branches, pull requests and the merge, in git
    ci:      { kind: none,  repo: myapp }   # there is no pipeline to observe, and that is a row
```

Every axis is spelled, deliberately: an axis left unwritten inherits the model's `github` default
and would be handed a credential belonging to somebody else's system. `local` and `none` need no
credential at all, and `beeverforge doctor` reports them as needing none rather than as missing
one.

**The registry NAMES a credential; it never HOLDS one.** Every axis takes an `options.token_env`
(the channel takes `bot_token_env` / `app_token_env`) naming the environment variable that
carries the secret — or any reference [the credential store](#the-credential-store) resolves,
such as `token_env: file:acme-ado-pat` for a secret mounted as a file:

```yaml
    tracker: { kind: azure_devops, repo: Deskline,     # the ADO PROJECT — work items live here
               options: { organization: acme, token_env: ACME_ADO_PAT } }
    forge:   { kind: azure_devops, repo: dsk-api,          # the git repository inside it
               options: { organization: acme, project: Deskline, token_env: ACME_ADO_PAT } }
```

(`beeverforge project add` writes exactly this shape from a `dev.azure.com` clone URL — the
complete ADO walkthrough, `work_item_type`, `state_map` and the multi-repo `areas` map included,
is [docs/setup/azure-devops.md](../setup/azure-devops.md).)

**An Azure Boards project can be limited to one Epic** with `scope_epic: "70133"` in the tracker's
options, the id of the Epic whose work items are this project's: the pickup queue, the board and
the search for an already filed card then read only the work items under it, at any depth, and an
Epic that cannot be resolved reads as an unreadable board, never as no scope. It is the Azure
counterpart of Jira's `scope_jql` (below), and
[docs/setup/azure-devops.md](../setup/azure-devops.md) §8 says what it limits, what it costs, and
the three limits to plan around.

**A Jira tracker names the site's own words**, because every Jira project has its own workflow and
its administrator named — and localised — everything in it:

```yaml
    tracker: { kind: jira, repo: DAR,                        # the Jira PROJECT KEY
               options: { site: "https://acme.atlassian.net", email: bot@acme.ai,
                          token_env: ACME_JIRA_TOKEN,
                          issue_type: Tarefa,                # default `Task`
                          status_map: '{"backlog": "A Fazer", "todo": "Pronto", "in_progress": "Em andamento", "done": "Concluído"}',
                          intake_status: "A Fazer",          # where Jira creates a new issue
                          scope_jql: 'labels = "bf-api"',    # this project's slice of DAR
                          not_delivered_resolution: "Won't Do" } }
```

**The same row is written through the actions, with no edit of the registry file.** A project whose
code is on GitHub and whose cards are in Jira is registered with the tracker's kind beside the
address, and its options are set by `project_set_tracker_options`, which takes only the options
the tracker's row reads and refuses an unknown key, an unbalanced `scope_jql`, a `status_map` that
is not an object of the lifecycle keys below or puts two of them on one status, a `site` or
`api_base` that is not a plain https address (no user-info, query or fragment: the account's
credential is sent there), a `project_key` that is not an upper-case key, and anything with a
credential's shape, which it never repeats (only `token_env` names one); nothing is written when
it refuses. A `status_map` it is given is merged into the one held, stage by stage, as
`project_set_board_columns` merges it. The tracker itself refuses to be built on an `http://` or
`file://` address, an address with user-info, or a project key with anything but letters, digits
and `_` in it, so a hand-edited entry is held to the same line:

```bash
beeverforge project add web https://github.com/acme/web.git --tracker jira --token-env ACME_JIRA_TOKEN
beeverforge project set-tracker-options web site=https://acme.atlassian.net email=bot@acme.ai \
    project_key=DAR 'scope_jql=labels = "bf-api"' 'status_map={"todo": "Pronto", "done": "Concluído"}'
beeverforge doctor web     # reads the board with the named token and lists its columns
```

The forge and its CI stay GitHub's; `project update web --tracker github --board-owner …
--board-number …` brings the cards back to a GitHub board, keeping the project's model, language,
box image, previews and rounds.

**`api_base` is where the REST calls go when that is not the site.** An Atlassian service
account's scoped API token is honoured only through Atlassian's gateway,
`https://api.atlassian.com/ex/jira/<cloudId>`, and not at the site's own address. Set
`api_base` to that and every REST call is made there, the account check included; `site` stays the
address of the links a person opens (`<site>/browse/<KEY>`). Unset, both are the site.

**`email` and the token `token_env` names must be one account's**: the token is created at
id.atlassian.com by the account whose address `email` holds. Jira Cloud does not refuse a token of
another account, nor an empty one; it answers as if nobody had signed in, a 404 on every card that
exists (measured 2026-10-19). The tracker tells that apart by asking Jira who is signed in, and
refuses by name: *"the email … and the API token belong to different accounts, or the token was
revoked"*, *"no API token reached this tracker"*, or *"no email reached this tracker for the API
token — set tracker.options.email"* — never "not found". The first sentence names
a revoked token too, because nothing tells the two apart; a revoked token was not measured. A card
that is really missing still reads as missing.

`status_map` says which status each lifecycle key (`todo`, `in_progress`, `in_review`,
`needs_review`, `needs_action`, `done`, `backlog`) means; an unmapped key leaves the card where it
is, with a warning — except `needs_review`, which is optional: it is where a pull request waiting
on a person (their review, or the click that merges it) goes, and while the map does not name it that pull request goes to
`needs_action`'s status, as it did before the key existed. A site status already called
`Needs Review` is read back as that key, but the factory moves a card there only when
`status_map` names it — and the name `Needs Review` is that key's only while `status_map` gives
it to no other key: a park already called `Needs Review` (`"needs_action": "Needs Review"`) is
still read as a park. Two keys mapped to one status (`"in_review"` and `"needs_review"` both
`"In Review"`, or both `"In review"`) are read back as `in_review`, the factory's own review: a shared status cannot tell
the two apart, so give the wait a status of its own to have it read as a wait. It is also what the platform READS the board back with — a Jira project's statuses ARE
its columns, so `status_map` is how it knows a card in `Concluído` is delivered work and one in
`A Fazer` has not been picked up yet. A status it names nowhere is reported as such, by name, when
somebody tries to edit or close that card. **`columns` is not read on a Jira row**: it is the
option the GitHub, Azure Boards and local rows take (below), and the two maps are never both
consulted — each board answers for its own columns.

**Several projects can share one Jira project** with `scope_jql`, a JQL condition that selects this
project's issues out of it. Without it every registry project on `DAR` reads all of `DAR` as its
queue, and a deployment of about nineteen repositories on one Jira project had one ticket picked up
by three of them in one night (v0.6.0-rc.2). The condition is ANDed, in parentheses, onto every
search of the project's issues: the pickup queue, the board the panel, the product role and
`beeverforge forget` read, and the search for an open ticket of the same title that keeps an
impediment or a product filing from being filed twice. So `labels = "bf-api" OR labels = "bf-web"`
reads `project = "DAR" AND (labels = "bf-api" OR labels = "bf-web")` and cannot widen the read past
the project. It does **not** narrow what is read or moved by key (a card, its transitions, its
children by parent), the workflow's statuses, or the check that the project exists: a slice with
nothing in it reads as an empty board, and a project that is not there still reads as unreadable.
Single-quote it in YAML, because JQL quotes with `"`. Unset, or blank, the queries are exactly
those of a project without it.

**The cockpit's Board link opens the panel's own board for a project with `scope_jql`**, so it
shows that project's scoped slice. An Azure Boards project with `scope_epic` follows the same
rule. Every other project opens its provider's board.

**Every project on a shared Jira project needs its own `scope_jql`, and no issue may be in two
scopes.** The scope narrows only the project that declares it: one project left without a scope
still reads all of `DAR` as its queue and picks up every other project's tickets. Nothing compares
one project's scope with another's, so two scopes that both select an issue — two labels on one
issue, or `labels = "bf-api" OR component = "Web"` beside `component = "Web"` — put that issue in
both slices: each project's pickup reads it in its queue, as three did in the incident above, and
each project may edit, close, remove, queue or rank it. Pick a field that takes one value per issue (a component
the issue has only one of, or a single label of a set), and give every project on the Jira project
its own.

**A scoped project refuses to start, edit, close, remove, reopen, comment on, queue or rank a card
outside its slice, and its product role refuses to refine or align one.**
Editing, closing, removing, reopening or queueing a card first asks where it sits, and a card outside the
slice is not on this project's board; a comment, and a rank in the product role's order, write by key. So
the factory asks Jira once more, `project = "DAR" AND (<scope>) AND key = "<card>"`, and refuses a
card that is not in the slice by name: it is another project's card, or one this project filed
that the scope does not select, and only from inside a slice can the factory tell whether a job is
on it — act on it from the project whose slice it is in, or put it in this one's scope. If that
search cannot be made, the action is refused as for an unreadable board. A project without
`scope_jql` makes no extra scope query. A manual start also reads the card to check which
repository it belongs to.

A condition that would escape its parentheses is refused when the tracker is built, naming the
scope: a `)` it never opened, which would close the `AND (...)` and widen the read past the
project, and a string it never closes, which the quotes after it would close. A condition Jira
cannot parse otherwise — an `ORDER BY` inside it — is answered `400`
(measured on Jira Cloud 2026-10-19): the board and the ticket list read as unreadable, never as
empty, the pickup queue picks up nothing, and the warning names the `scope_jql` it searched with.
A condition that parses but selects nothing is an empty queue, and nothing says so yet.

**The factory's own new tickets land inside the scope with `scope_labels` and `scope_component`.**
Its create writes the project, the summary, the description and the issue type, and nothing the
scope selects — so a split's children, the product role's cards and an impediment it files would
carry no label of yours, and outside the scope the poller never picks them up, the panel and the
product role do not see them, and the search for an earlier filing does not find them, so each
retry files another. Two tracker options say what a created ticket carries:

```yaml
scope_jql: 'labels = "bf-api"'
scope_labels: '["bf-api"]'     # a JSON list of labels, written to `fields.labels` on create
scope_component: "API"         # a component, written to `fields.components` on create
```

Declare the ones your `scope_jql` selects by: `scope_labels` for a label scope, `scope_component`
for a component scope. Options are strings, so the labels are a JSON list, single-quoted in YAML. A
label may contain no space, because Jira refuses one, so a value that is not a list of non-empty
strings without spaces is refused when the tracker is built, naming the option. Unset, the create is
what it was. `beeverforge doctor` compares `scope_jql` with what a created ticket carries: its
labels, its component, and a `project` clause against the tracker's `project_key` (compared without
regard to case, as Jira compares keys), since the scope is ANDed after `project = "<project_key>"`.
A scope that does not select it — a `labels` or `component` clause with neither option declared, a
label copied from a sibling project, a `project` clause naming another project or the project's
name instead of its key — fails
the check in one line, so the doctor does not say "OK — can run a ticket". A scope the doctor cannot
read (anything but `labels`, `component` and `project` clauses with `=` or `in`, joined by `AND` and
`OR`) is a note asking you to check one ticket. This is the Jira counterpart of the area path an
Azure Boards create writes (`docs/setup/azure-devops.md`). A scope that selects by something else —
a field a Jira automation rule sets, say — still needs that rule, since the factory writes only
labels and a component.

**The queue needs a status of its own.** Jira creates a new issue in its workflow's first status,
and its create cannot be told another — so where `todo` names that status (`To Do`, `A Fazer`, on
the templates a project starts from), every card the factory files would be picked up and built,
and paid for, with nobody queueing it. Nothing files a card there: the product role, the board's
own `card_create`, a split that keeps its children in the backlog, the factory's impediment and
`preview propose --as-card` each refuse and say why, and `beeverforge doctor` fails `board_intake`
with the line that repairs it — add a status of the To Do category for the queue (`Pronto` above)
and map the first status as `backlog`, as the example does.

**Where a new issue starts is read, never guessed.** It is read off the project's statuses for the
`issue_type` only where it cannot be a guess: the type's one status of the To Do category. Jira
publishes a workflow's initial status only to its administrator and documents no order for the
statuses it lists, so a workflow with several — the example's, once `Pronto` is added — says which
with `intake_status`: the status the workflow starts a new issue in. Undeclared there, or declared
as a status the type does not have, nothing is filed and `beeverforge doctor` fails `board_intake`
naming the statuses; the line it hands over for the queue declares `intake_status` with it.

`not_delivered_resolution` is the **resolution** this site gives a card that was closed
*without* the work being done — a duplicate, a withdrawn request. With it, such a close carries
that resolution and reads back as not delivered. It has **no default**: the list of resolutions
is the site's, and a literal would be a name most sites do not have. Without it — or where the
closing transition's screen has no Resolution field, as Atlassian documents for team-managed
projects — the card is still closed, a note on it says the work was withdrawn, the log line
`BEEVERFORGE_JIRA_WITHDRAWN_READS_AS_DELIVERED` names this option, and **the card counts as
delivered** in everything that reads the board: Jira then holds nothing that says otherwise.

A site that says "withdrawn" with a **status** instead — `Cancelled`, `Won't do`, a column of its
own in the Done category, which is the only way a team-managed project has — names that:

```yaml
                          not_delivered_status: "Cancelado"
```

The withdrawn close is then the plain transition into that status, with no field a screen could
refuse; a closed card sitting in it reads as not delivered whoever put it there, and a card moved
back out of it stops reading that way by itself. It has **no default** either. Name both and the
status is tried first; the resolution is what is left for a card whose workflow has no move into
that status from where it is, and the degraded close above is what is left after that. A status
the site files *outside* its Done category is not used — moving a card there would not close it —
and the same log line says so. The board needs nothing: on Jira the column is the status, so the
card shows in the site's own column and never in the pickup queue.

That is what lets ONE deployment drive projects on different vendors — and it is not a
refinement, it is a correctness fix: with a single process-wide token, a worker serving a GitHub
project and a Jira project authenticated both with whichever one the environment happened to
carry, and the Jira board came back with an empty queue (found live, fx-jira 2026-08-05). Name
nothing and the axis falls back to the deployment-wide default (`BEEVERFORGE_BOT_TOKEN`,
`AZURE_DEVOPS_PAT`…), which is correct exactly while one vendor exists. The registry is also
often gitignored and baked into a worker image — a token written here is a token in an image
layer.

**`harness`** takes one value for everything, or one per role:

```yaml
harness: { executor: codex, reviewer: claude_code, techlead: claude_code }
```

The keys are the shipped roles (`executor`, `reviewer`, `techlead`, `product`), `default` for
every role not named, and any role a deployment installed as an add-on (a `role.<name>` entry
point — [configuration §11](../configuration.md)). A key that is none of these is **warned by
name** when the registry loads; it configures nothing.

**`model`** — which model that harness runs — takes the same two shapes, in the harness's OWN
naming (each CLI names models differently; a Bedrock inference profile ARN is a legitimate
value). You never have to edit this by hand: `beeverforge project add --model <m>` sets the
blanket form at registration, and `beeverforge project set-model <name> <m> [--role executor]`
changes it later — per role too — from the CLI.

Keeping an *independent* reviewer on a different engine from the one that wrote the code is what
makes the review prompt's *"you did NOT write this code"* structurally true. Rotating between
harnesses never touches an image — they are mounted, not baked ([ADR-0037](../adr/0037-the-box.md)).

**`box`** is only honoured by the container box. On a Fargate deployment `box.image` **raises**
rather than being ignored, and the other four warn — a setting that looks configured and is not is
this codebase's most expensive recurring defect, and refusing loudly is cheaper than a silent lie.
The verbs above are the documented way to change every option; a registry that already holds a tag
in `box.image` keeps resolving as it did until that project sets one by digest.

**`preview`** — what the OPERATOR decides about a project's previews, written with `beeverforge
project set-preview <name>` and read back with `beeverforge project show <name>`:

```yaml
    preview:
      required: true            # the factory never merges this project on its own; a person looks
      hours: 24                 # how long a preview lives, 1–168
      env:                      # per service ("*" = every one): container name → WORKER variable
        api: {DATABASE_URL: MYAPP_PREVIEW_DATABASE_URL}
      build_args: {}            # names a BUILD of a changed service may also read; empty by default
      network: ""               # an operator network for egress; "" = nothing outside
      cpus: "2"                 # per service
      memory: 2g                # per service
```

`set-preview` has no flag for the rest, which keep their defaults unless this block says
otherwise: `memory_total` (8g, what one preview's services may reserve together), `max_services`
(12), `pids_limit` (512), `tmpfs_size` (256m), `caps` (what is left after dropping every
capability), `start_timeout_minutes` (30), `upstream_timeout_seconds` (180) and
`keep_failed_minutes` (30). A name that is one of the factory's own credentials — `BEEVERFORGE_*`,
`TEMPORAL_*`, `ANTHROPIC_*`, `CLAUDE_*`, the known vendor tokens, any project's `token_env`, and
every name a harness route requires (`OPENAI_API_KEY`, `AZURE_API_KEY`, `AZURE_RESOURCE_NAME`,
`AWS_REGION`, `AWS_DEFAULT_REGION`, `CLOUD_ML_REGION`, `VERTEX_REGION`) — is refused on either side
of a mapping, and said; `bridge` and `host` are refused as the network. The same policy is the
`project_set_preview` action, so any credential that is the installation's administrator on the
panel sets it too, within the same refusals.

**`channel`** — where the factory speaks to *this project's* humans. It is deliberately absent
from the example above: unset means **the panel**, the one surface that always exists, and that
is the shape a stranger should copy. `channel: <kind>` names a row on the channel axis, and
nothing else does (#266 slice 6): a chat add-on's own settings — the room it posts to under
`channel`, the variables naming its secrets — go in `channel_options`, opaque to the core, and
never imply a kind. A kind no installed package declares is **refused by name** when the channel is
built, naming the package that carries the row. Declare the kind in the registry of a deployment
that installed that add-on; the worker keeps serving every other project through the panel either
way. The old coordinate keys (`channel_id`, and `slack_channel` before it) are still read into
`channel_options.channel`, with a deprecation warning that names them, until 0.5.0 — and a
project that carried one without declaring its kind is on the panel now, which that warning says.

**`language`** is a default, not a hard setting, and the difference matters: it only governs an
agent SPEAKING FIRST — an announcement, a diagnosis, a question nobody prompted. A reply always
mirrors whatever language the human just wrote in, regardless of this. It lives here rather than
in the manifest because it is about how the factory talks to *this project's humans* — the same
axis as `channel`, not the code — and it reaches every human-facing role (tech-lead and
product); the coding phases are untouched. `beeverforge project add --language <code>` sets it from the
CLI too. The code is resolved by its variant, the same way by everything that reads it: the
platform's fixed sentences (the product role's and the tech lead's templates, card and impediment
notices, confirmations, buttons) and the dialect rule given to the model. In order: the code itself
in any spelling (`pt-br`, `pt_BR`); its language's own entry; for a code that names no region, the
product's variant — a bare `pt` is Brazilian Portuguese, whatever order a table is written in; then
another region of the same language, so `pt-PT` reads its own wording where there is one and
Brazilian Portuguese where there is not; then English. The dialect rule stops before "another
region": a `pt-AO` product is told neither "write Brazilian" nor "write
European". A model is told to write in `pt-BR` for a bare `pt`.

**`portuguese`** (`pt-PT` or `pt-BR`, optional) says which Portuguese a person is answered in when
their message is Portuguese and does not say which — "Olá, preciso de ajuda" has no word only one
variant uses. A message whose words do say decides first. Otherwise: the variant the conversation
last showed; then this key; then the environment's `BEEVERFORGE_PORTUGUESE`; then what it always
was (the project's own `language` when it is `pt-PT`/`pt-BR`, else Brazilian). Any other value is
refused when the registry is loaded. It only chooses between the two variants: it never turns an
English message into Portuguese.

```yaml
portuguese: pt-PT   # an installation in Portugal: a plain Portuguese message gets European forms
```

**An unknown key here is IGNORED and reported by name**, not fatal — the opposite of the manifest,
and for a concrete reason: this file is often gitignored and baked into a worker image, so nobody
reviews it, and one stale line becoming an outage is a failure the operator could not have caught.

---

## The credential store

**Every secret the core reads comes through one seam**, the credential store: the per-axis tokens,
the generic pair, the GitHub App key, the harness tokens, the panel's tokens and keys, the engine's
key, a `box.env` name the box passes through, and the box image's pull credential. The readiness
report and `beeverforge certify` also measure an environment or audit `.env.compose`, and ask the
store beside it; the stack preflight, which runs before the stack and its store exist, reads
`.env.compose` alone, and when `BEEVERFORGE_CREDENTIAL_STORE` declares a store other than `env` it
sends a missing agent credential to that store, not to `.env.compose`, and names `beeverforge
doctor` as the check once the stack is up; the doctor's own remedy for that missing credential
names the same store (and, for `file`, the directory `BEEVERFORGE_CREDENTIAL_DIR` names), not
`.env.compose`. `tests/test_every_stored_credential_is_read_through_the_store.py`
holds every module of the package to that: a credential read by a name the code spells (a
literal, a constant, a table of them), from the environment or through any other mapping, fails it
outside the store unless the function says what its mapping is. A name computed while running is
beyond such a scan, and each reader of that kind has a test of its own.

**A reference is `<store>:<name>`**: `env:ACME_JIRA_TOKEN` is a variable, `file:acme-jira` is a file
in the credential directory, and an installed add-on's store reads its own (`credential_store.<kind>`
in the `beeverforge.adapters` group, the axis [writing an add-on](../writing-an-addon.md) lists). A
**bare name** — every `token_env` written before references existed — is a deployment credential by
that name.

**A deployment credential is asked of the store the deployment declares, then of the
environment.** `BEEVERFORGE_CREDENTIAL_STORE` names that store, and unset it is `env`: one lookup,
the variable, exactly as before references existed — nothing changes for an installation that
declares nothing. Set it to `file` and the credential `CLAUDE_CODE_OAUTH_TOKEN` is the file
`CLAUDE_CODE_OAUTH_TOKEN` in the credential directory when there is one, and the variable when there
is not, so secrets move into files one at a time. A file holds the value its variable would have
held: the PEM for `BEEVERFORGE_GH_APP_KEY_CONTENT`, a path for `BEEVERFORGE_GH_APP_KEY`.

**The file store**, for secrets mounted into the worker the way container platforms deliver them:

- `BEEVERFORGE_CREDENTIAL_DIR` is the directory, `/run/secrets` for a compose stack's `secrets:`
  and a mounted cluster secret volume alike. A reference names one file in it, never a path.
- **Read when it is asked for, kept by nobody.** A rotated file is the next read's. The one
  reader that holds what it read is a GitHub forge and tracker: a job reads their token when its
  runner is composed and, when a store other than the environment holds it, again every five
  minutes, so a push made after a rewrite carries the new token within five minutes of it.
  Nothing is read more often than that, however many calls the job makes; a read that fails is
  tried again at most once a minute. When a re-read fails, the token read before it is used until
  `BEEVERFORGE_STORED_TOKEN_TTL` (an hour unset) has passed since it was read, and then the push
  refuses by name — after waiting up to `BEEVERFORGE_CREDENTIAL_STORE_WAIT` when the store could
  not be reached. A GitHub PAT, and another vendor's token, are read once, when the runner is
  composed.
- **Refused by name**, and never replaced by the variable, when:
  - a directory on the name's way may be written by anyone but its owner, on a mount that accepts
    writes. Those directories are the credential directory, the directory the file is in, each
    directory one of the name's links is in, and every directory between one of those and the
    credential directory;
  - on a mount that refuses writes, such a directory belongs to anyone but root or the worker's
    user — and then every file read through it must belong to root or the worker's user too;
  - a link on the name's way, the one under the name or one further along, was made by anyone but
    root or the worker's user. The name is followed one link at a time (`readlink`), and it is
    refused when it leads through more than 40 links or ends outside the directory;
  - the file is not a regular file, is larger than a credential (64 KB), or is not text;
  - on a mount that accepts writes, the file may be written by anyone but its owner, or it has
    more than one name (a hard link).

  Each refusal ends with its repair. A cluster's secret volume, mounted read-only and owned by
  root, is read as it is mounted.
- **Except on a mount that refuses writes.** Compose mounts a `secrets:` file read-only with the
  mode it has on the host, and on a host whose umask is `0002` (Ubuntu's, for users) a file made
  with `echo … >` is `0664`. Nobody who sees a read-only mount can write through it, so its write
  bits are not asked; what guards the file is its mode **on the host**, where it is created: make
  it `chmod 600` there (`640` or `644` work as well — the read bits are the container's
  business). On a writable mount the rule stands: `chmod go-w` the file, or mount it read-only.
  What is asked is the mount the file is read through: a volume mounted writable at another
  path is writable there, whatever this path says, so mount a secrets volume read-only
  everywhere it is mounted.
- Its content, with the surrounding whitespace and a byte-order mark removed, is the secret; an
  empty file holds nothing, and the variable of the same name answers then, as where there is
  no file — to revoke a secret, remove the file and unset the variable.
- The worktree box withholds the directory's path from the workload, but the files are on the
  worker's filesystem, readable by the worker's user — [SECURITY.md](../../SECURITY.md).

**A refusal is final.** A credential the store refuses is not replaced: not by the variable of the
same name, not by the next name a credential falls back to (`BEEVERFORGE_TRACKER_TOKEN`, then
`BEEVERFORGE_BOT_TOKEN`), not by a mint, a login or a generated key. A refused panel token keeps the
panel closed — every request is answered "identity provider unavailable" (503) until it is fixed,
and the log and `beeverforge doctor` name the variable and the reason. A refused harness
credential stops the agent rather than letting it run on the next one, and a refused `box.env`
name crosses into neither box. A declared store that cannot be read at all, or a kind nobody
installed, refuses every credential in the same way. With no token, the GitHub forge, tracker,
board, CI observer and `beeverforge project init`'s board creation do not run `gh` on the
machine's own login in its place either.

**A remote box** cannot read the worker's files, and what its launcher is handed for a stored
secret depends on what the launcher declares. A launcher that declares nothing is handed values:
short-lived minted tokens only (the machine's own identity, minted on the worker), because a
launcher may keep its launch environment where others can read it, and a stored secret lives as
long as its owner keeps it. So an axis whose secret a store other than the environment holds is
refused for it, by name, before anything is launched: "the `fargate` box's launcher does not
declare that it resolves credential references itself, so it is handed only short-lived minted
tokens and the store's secret is not put into its launch environment". The core's `fargate` row
declares nothing, so it receives minted tokens only. A launcher that declares
`resolves_references = True` is handed references to stored secrets and resolves them on its own
side: it receives the reference (`file:<name>`, or `<kind>:<name>`), never the value, and the box
reads that axis from the variable the launcher fills. For a box whose launcher declares nothing,
hold such a secret in a variable the box reads for itself (`env:<NAME>`), which is handed over by
name only, or declare the machine's own identity (`identity: workload`). The doctor's
`launcher_credentials` line says, for each remote box, whether its launcher is handed references
or values (or that its runner is not installed here, so what it declares cannot be seen), and fails
before the first job when this deployment's box is remote, its launcher declares nothing, and one
of the project's secrets is held in the store.

**`beeverforge doctor` says where each credential comes from, never its value**: the
`credential_store` line names the store the deployment declares and every reference the project
names, with the store that answers for it — and fails a store nobody installed, a directory it
cannot read, a reference that can never answer, a pull credential with no user name or no
secret, and every deployment credential the store refuses, whether a reader names it or the store
merely holds it, each with its repair. The forge line says which reference answered, and the
agent credential line says which reference the harness token came from; when the store refused
one, the forge, board and agent credential lines say that instead of "not configured", and never
ask for a variable that is already set.

---

## What a person says rests sealed

What a person writes to the product role, and what it answers, is sealed where it rests
([ADR-0070](../adr/0070-what-a-person-says-rests-sealed.md)). Sealed today: each line of the record
of a conversation (with the names of the files, documents and acts a line carries), its running
summary, the files people send with their names, and what the durable engine keeps; a role's session
rests packed and sealed between two messages. Who said a line, when and in which conversation stay
readable.

**The words are kept in no other file of the search.** The lines of a conversation are not items of
the product's search index and have no vectors; `searches.jsonl` keeps what a search found, not
what was searched for; there is no `recall-index.json`. What was said in an intake case
(`product_cases`) rests in `cases.json` sealed with its conversation's key. Looking inside a conversation opens its record and searches it in memory, by
words. **What this gives up:** a line is no longer found by its meaning, only by words it holds
(distillates and what the role remembers are still found by meaning); and the search record no
longer says what was searched for. Each look reads the whole record, so it takes longer as the record
grows. Files an earlier version wrote are cleaned at their next use.

**In the engine**, what a person says and what the role answers are sealed with their conversation's
key before they enter, and every other payload (inputs, results, signals, memo values, failures) is
sealed with a key derived from the installation's. Ids, type names, task queues, memo keys and the
reason a run was terminated stay readable. What was in the engine before stays readable until the
engine's retention ends it. The engine's web page and the `temporal` command line show sealed
payloads, while the factory's own reads (the panel, `beeverforge` commands) still show what they
showed. **Every process that talks to the engine** (the worker, the panel, a `beeverforge` command,
a chat add-on) therefore needs the same installation key and keys folder. A worker that cannot have
the key does not start: it says why and exits, and the work waits for it in the engine. A
`beeverforge` command run where the keys folder is empty makes a key of its own, and the worker
cannot open what that command sends to the engine: run it where the keys are.

Each conversation has a key of its own, kept wrapped by the installation's key in the keys folder.
**Deleting a conversation deletes its key**, so no copy of what it sealed opens again.
Deleting or sharing a private one also takes any summary made of it out of the product's context
repository: the next round that writes summaries does it, in a commit that names nobody, and asks
again until the repository takes it. The history of that repository keeps the summary, and the
person is told so.

**A proposal waiting for its yes is sealed too.** What the role proposes to record is still the
conversation until somebody says yes to it. Then it is the requirement, the fact or the card: the
work, which rests readable for whoever does it.

**A role's session.** Between two messages its files (the harness's transcript, the message's notes)
rest packed in `session.sealed` in the conversation's home. A turn opens them in memory, a private
folder under `/dev/shm`, and packs them again however it ends; the harness's temporary files, the
files people sent and the files of the calls that read a conversation or a document are there too.
The compose file gives the worker 512 MB (`BEEVERFORGE_SHM_SIZE`; Docker's own is 64 MB). The
system may swap memory to disk. The start-up log says which is in use (`BEEVERFORGE_OPEN_FILES while a
turn is answered …`). **Where there is no memory filesystem, or it is too full, the same files are on
the disk, readable, while the turn runs**, and are removed when it ends. A worker that dies in the
middle of a turn leaves them open: the next turn of that conversation, or the next start, packs them.
Where they were in memory and the container started again, they are gone and the last pack is what is
opened: the role has lost what it read and said in the turn that was cut, and still finds what its
tools had already done.

Readable in the session's home all the same: the record of the calls is sealed line by line, and the
Tech Lead's bench, its notes there and its record of stops are not sealed. A harness other than
`claude_code` may keep its own transcript of the calls that read a conversation or a document.

**The installation's key** is looked for in this order:

1. the Azure Key Vault secret whose whole address `BEEVERFORGE_SEAL_VAULT_URL` names
   (`https://<vault>.vault.azure.net/secrets/<name>`), read once per process with a token of the
   machine's own identity, which needs to be allowed to read that secret;
2. else `BEEVERFORGE_SEAL_KEY`, in [the credential store](#the-credential-store) or the
   environment;
3. else a key the factory makes at its first start, in `installation.key` in the keys folder. It
   rests on the same disk as what it seals, and the start-up log and `beeverforge doctor` say so.

**The secret you name (1 or 2) must be random.** Make one with:

```sh
openssl rand -hex 32
```

Under 16 characters it is refused. Above that it is taken as it is: a short or guessable value
protects no better than it is hard to guess.

**While a configured vault or store does not answer**, nothing sealed is read and nothing is written
readable in its place. In the panel, a person who opens a conversation is told
"something broke on our side — nothing was sent; try again in a moment.", and so is a message they
write then: nothing is acknowledged until the page is subscribed again.
Lines said meanwhile are not kept in the record (the log says `could not record a turn`), and
sending a file fails. Restore the source, or check `beeverforge doctor`, which names what failed.

**The worker and the panel must mount the same keys folder at the same path.** If they do not, each
keeps its own conversation keys and neither reads what the other wrote, which looks like
conversations with no lines. To check, compare the `BEEVERFORGE_SEALING` line each writes at its
start (or `beeverforge doctor` run in each): the `key id` **and** the `keys folder id` must be the
same in both.

**The installation's key cannot be changed for another once lines are sealed.** The keys folder
remembers which key wrapped the conversation keys, and any other one is refused, so changing the
value of the secret, or naming another vault or secret with a different value, stops sealing and
reading until the old value is back. The one change that moves by itself is from the factory's own
file to a vault or a secret you name: name it for **both** the worker and the panel, and at their
next start the conversation keys are wrapped again and `installation.key` is removed. The former key
stays in the keys folder, wrapped by the new one, because the engine still holds what it sealed.
Restart every process that was running with it.

**What was written before is sealed by one command.** An upgrade seals what is written from then on;
what was already there stays readable until this is run:

```sh
beeverforge backup          # first: the run removes readable copies
beeverforge seal            # counts, changes nothing
beeverforge seal --apply    # seals, removes the readable copies, counts before and after
```

`beeverforge seal <project>` looks at that project's product alone; with no name, at every
registered project. Stop the worker and the panel for the run, and give the command the same key and
keys folder they have. The worker has to have started once since the upgrade: `--apply` refuses
beside a keys folder that neither the worker nor the panel started with, because the worker could
not read what it sealed there. Its first line shows the key id and the keys folder id, which must be
those of the worker's `BEEVERFORGE_SEALING` line. In a compose deployment, where `exec` needs a
worker that is running, use a container of the worker's own for the run:

```sh
docker compose --env-file .env.compose stop worker core panel
docker compose --env-file .env.compose run --rm --no-deps worker python -m beeverforge.cli seal --apply
docker compose --env-file .env.compose start worker core panel
```

For each product it says, place by place, how many things rest **readable**
and how many **sealed**: lines of the record, running summaries, proposals waiting for a yes, drafts
the role keeps for a yes, the terms of proposals, questions a card was held on by an earlier
version, files sent (one for each conversation that was sent a file), session homes, copies of sent
files an earlier version left beside a session, conversation lines in the search index, searches
recorded with their words, `recall-index.json` files and intake cases. The last three of search only
remove: nothing is sealed there, except in the cases.

A thing is removed only after its sealed copy was read back, except what nothing reads any more: a
line of a proposal that a crash cut in half is deleted. What cannot be sealed stays as it is, is
named, and the command exits 1; run it again once the cause is gone. A file or a session whose
conversation the installation no longer knows cannot be sealed, because there is no key to seal it
with: it stays readable until you delete it. With `BEEVERFORGE_SEAL=off`, or with the key not
available, `--apply` refuses and changes nothing.

**What the run cannot scrub.** The metrics database is rewritten without its free pages, unless
something else is reading it (the command says so; run it again). Removed and replaced files are not
overwritten on the disk. Backups and disk snapshots taken before, the `backups/` a
`project forget` left, exports, and what the engine already held keep the words until they are
deleted or their time ends. Rows of a project that is no longer registered are not looked at, and a
metrics store other than the built-in one is not scrubbed. Delete the backup taken above once the
run is confirmed.

**What is not protected:**

- Whoever holds the running machine **and** the installation's key reads everything. Only keeping
  the two with different people prevents that.
- The text still goes to the model's provider when the role answers.
- Losing the installation's key loses every conversation. Keep a copy of it somewhere else.
- A backup that holds both the sealed text and the keys folder still opens a deleted conversation,
  until that backup is gone. Back up the keys folder apart from the rest, with a short life.

| Variable | What it does |
|---|---|
| `BEEVERFORGE_SEAL` | unset → **on**. `off` writes conversations readable, as before; what is already sealed is still read. A version older than sealing cannot read a sealed line |
| `BEEVERFORGE_SEAL_VAULT_URL` | the whole address of the vault secret that holds the installation's key |
| `BEEVERFORGE_SEAL_KEY` | the installation's key, asked of the credential store under this name. Withheld from a worktree workload |
| `BEEVERFORGE_KEYS_DIR` | another folder for the keys. Unset → `keys/` beside the registry. The worker and the panel must reach the same one |
| `BEEVERFORGE_OPEN_DIR` | where a session's files are while a turn is answered. Unset → `/dev/shm` when it is a memory filesystem, else `_open/` under the journal root. A path → that folder (counted as memory only if it is one); `disk` → the disk |
| `BEEVERFORGE_SHM_SIZE` | read by the compose file: the worker's shared memory. Unset → `512m` |

## The environment

Secrets and deployment coordinates. The ones you will actually set:

**Two files, in precedence order.** The command line's own environment load, `serve`,
`beeverforge worker`, the starter and the schedule read the `.env` in the working directory, and
then `~/.beeverforge/env`, which fills in only what is still unset. Each reads only the working
directory's own `.env`: never one in a directory above it, and never one above the installed
package, so a clone inside a larger workspace does not pick up another project's `.env` through
them.

**An OpenFactory 0.7 deployment's `OPENFACTORY_*` variables are read until BeeverForge 1.1.** Each
process reads an `OPENFACTORY_<NAME>` as `BEEVERFORGE_<NAME>` when that name is unset, after loading
`.env` and `~/.beeverforge/env`, and removes the old name from its environment, so no box receives
it. When both are set, the `BEEVERFORGE_*` value wins. One warning line names the old variables it
read or ignored, never their values; rename them to `BEEVERFORGE_*` before 1.1, which reads none.

| | |
|---|---|
| `BEEVERFORGE_EVENT_SINK` | the event sink: `file` (unset), `tee`, `stdout`, `memory`, `null`, `otel` to an OpenTelemetry collector, or an installed `event.<kind>` row |
| `BEEVERFORGE_OTEL_ENDPOINT` | the OTLP/HTTP collector's base address for `event.otel` and `metrics.otel` (`/v1/logs` and `/v1/metrics` appended; select them with `BEEVERFORGE_EVENT_SINK=otel` and `BEEVERFORGE_METRICS_SINK=otel`): `https`, or `http` to loopback alone, no credentials, query or fragment. Unset → the `otel` row refuses naming this variable |
| `BEEVERFORGE_OTEL_HEADERS` | comma-separated `Header=credential-reference` pairs (`authorization=file:otel-auth`) for each export; values resolve through the credential store and are never logged |
| `BEEVERFORGE_FORWARD_ENDPOINT` | the external collector `job` and `card_transition` rows are posted to, as given (nothing is appended): `https`, or `http` to loopback alone, no credentials, query or fragment. Unset → **off**: no row is kept or sent. Set it for the worker and the panel alike ([wire format](metrics.md#forwarded-rows)) |
| `BEEVERFORGE_FORWARD_TOKEN` | the collector's credential, sent as `Authorization: Bearer <secret>`, read from this variable through the credential store (`file` or installed store first, then the environment); never logged, and withheld from a worktree workload. Unset or refused → rows wait and nothing is sent |
| `BEEVERFORGE_FORWARD_OUTBOX` | the SQLite file of rows that wait for the collector. Unset → `beeverforge-forward.db` beside `BEEVERFORGE_METRICS_DB`, on the state volume of a compose install |
| `BEEVERFORGE_FORWARD_MAX_ROWS` | the most rows that wait. Unset → `10000`. Past it the oldest are dropped, and the count is logged (`BEEVERFORGE_FORWARD_ROWS_DROPPED`) and shown by `beeverforge doctor` |
| `BEEVERFORGE_TRIGGER` | the project-change trigger row: `poll` (unset — today's three-minute poller schedule) \| `http` (adds the authenticated `POST /hooks/project-changed` receiver for `{"project": "P"}`, keeping polling as fallback) \| an installed `trigger.<kind>` row. An unknown kind refuses by name |
| `BEEVERFORGE_TRIGGER_TOKEN` | the `http` receiver's `Authorization: Bearer <secret>`, through the credential store (`file:<name>` or a variable); unset refuses every caller and the value is never logged |
| `CLAUDE_CODE_OAUTH_TOKEN` / `ANTHROPIC_API_KEY` | the harness. Irreducible |
| `BEEVERFORGE_GH_APP_ID` · `BEEVERFORGE_GH_APP_KEY` *(path)* or `BEEVERFORGE_GH_APP_KEY_CONTENT` *(the PEM)* · `BEEVERFORGE_GH_APP_INSTALLATION_ID` | the GitHub App |
| `BEEVERFORGE_BOT_TOKEN` | a static forge/tracker token instead of the App, for GitHub projects and projects that name no vendor. `BEEVERFORGE_TRACKER_TOKEN` / `BEEVERFORGE_FORGE_TOKEN` override per axis. A vendor that names its own variable (`JIRA_API_TOKEN`, `AZURE_DEVOPS_PAT`) never reads these |
| `BEEVERFORGE_BOT_NAME` · `BEEVERFORGE_BOT_EMAIL` · `BEEVERFORGE_BOT_LOGIN` | who the factory commits as |
| *(the chat channel's variables)* | **not read by the core.** The rows that read them ship in the `beeverforge-slack` add-on package and declare their own names (`plugins.environment`); the package's README lists them. Setting them on a core without the package switches nothing on — the channel is the panel and the notifier is the panel's |
| `BEEVERFORGE_PANEL_TOKEN` | **unset means the panel is OPEN** — and it is the SHARED token; approvals recorded under it have no name |
| `BEEVERFORGE_PANEL_TOKENS` | per-person panel identity, `token:id:display,...` — the only way "who approved that release" has an answer |
| `BEEVERFORGE_PRODUCT_TOKEN` / `BEEVERFORGE_PRODUCT_TOKENS` | the product-owner surface (`/product/<name>`), and the board of a project with a product role, read only (`/p/<name>/board`; its cards, never a pull request's diff). The shared form is read-only in practice — writes check `product.admins` against the per-person `id` ([06](product-role.md)) |
| `BEEVERFORGE_BOARD_TOKEN` / `BEEVERFORGE_BOARD_TOKENS` | the board and the rest of the floor, and nothing of the product owner's area, which refuses it by name (#562). The panel token stays the administrator's |
| `BEEVERFORGE_PRODUCER_TOKENS` | a machine that hands a product over the API (#263): the four handoff steps and nothing else of the deployment ([handoff](handoff.md#handing-a-handoff-over-the-api)) |
| `BEEVERFORGE_IDENTITY` | which identity provider the panel asks: `local` (the token variables above, the default) or `oidc` (log in through your own OpenID Connect provider — Entra ID, Okta, Keycloak, Google, Auth0). Never inferred; an unknown kind refuses every request |
| `BEEVERFORGE_OIDC_ISSUER` · `BEEVERFORGE_OIDC_CLIENT_ID` · `BEEVERFORGE_OIDC_CLIENT_SECRET` | the provider's issuer URL and the client it registered for the panel (callback `https://<panel>/auth/callback`). The secret is optional — PKCE is used either way |
| `BEEVERFORGE_OIDC_REDIRECT_URL` · `BEEVERFORGE_OIDC_SCOPES` · `BEEVERFORGE_OIDC_ID_CLAIM` · `BEEVERFORGE_OIDC_GROUPS_CLAIM` | the callback as the provider knows it (set it behind a TLS-terminating proxy), the scopes asked for (`openid profile email`), which claim is a person's id (`email`), which claim carries their groups (`groups`) |
| `BEEVERFORGE_OIDC_GROUPS` | `<provider group>=<platform group>` rows, comma-separated — `product` scopes its members to the product surface; a group not named passes through so `admins` may name it |
| `BEEVERFORGE_OIDC_TRUST_UNVERIFIED_EMAIL` | `1` to accept an `email` id the provider did not mark verified — for a provider emitting no `email_verified`. Default refuses: an address nobody verified is not an identity an allowlist may spell |
| `BEEVERFORGE_OIDC_THEME_CLAIM` | which claim of the `id_token` holds the theme a person chose (`system`, `light`, `dark`), for the panel to open in. Unset → no theme is read: OpenID Connect has no claim for one. Their language is read from the standard `locale` claim and needs no setting |
| `BEEVERFORGE_PANEL_NOT_OFFERED` | the features this deployment does not offer, comma-separated: `preview`, `register_project`, `engine_link`, `shell_remedy`. The panel draws none of their controls. **Presentation only**: it takes no permission away, and the API still answers whoever may ask. A value the core does not know is not served, and `beeverforge doctor` names it. This and the four below are read where the core serves the panel, so run the doctor there; what each becomes is in [the front-end API](the-front-end-api.md#1-credentials) |
| `BEEVERFORGE_PANEL_SHELL_REMEDY` | the sentence people read in place of a remedy that names a command, once `BEEVERFORGE_PANEL_NOT_OFFERED` lists `shell_remedy`. Unset → `Only the people who run this server can fix this. Tell them what this page says.` |
| `BEEVERFORGE_PANEL_DEPLOYMENT_NAME` | what people call this deployment (`Acme · staging`), to tell two open panels apart. Not `BEEVERFORGE_PLATFORM_NAME`, the panel's title, nor `BEEVERFORGE_DEPLOYMENT`, the id in the logs and on claimed cards |
| `BEEVERFORGE_PANEL_RETURN_TO` | the page the panel is opened from, for a way back: one absolute `http://` or `https://` address. Anything else (a relative one, `javascript:`, one with a password in it) is not served, and the doctor names the setting |
| `BEEVERFORGE_PANEL_LOGOUT_ENDS` | what Sign out ends, `this_session` or `everywhere`. Unset → `this_session`, which is what the core's `/auth/logout` does with every identity provider. **The core cannot check `everywhere`**: set it only where something in front of the core answers `/auth/logout` itself and ends the person's session everywhere, or people are told they are signed out where they are not |
| `BEEVERFORGE_PROD_APPROVERS` | deployment-wide release allowlist (the manifest's `prod_approvers` is the per-project form) |
| `BEEVERFORGE_APPROVAL_STEP_UP_SECONDS` | how recently, in seconds, a production approver must have proved who they are before `approve_prod` or `promote` counts. Unset: `300` (five minutes); `0` turns the step-up off. With the local provider the approver sends their own password again, as `proof` or in the panel's approval dialog under their own name; with `oidc` their sign-in must be no older than this, and `/auth/login?step_up=1` asks the issuer for `max_age` equal to it. An approval by the approver store's name and password is accepted until BeeverForge 1.1 whatever the window: with nobody signed in, or from a signed-in person under their own id once their own step-up did not pass, as for a person signed in with a `BEEVERFORGE_PANEL_TOKENS` row, who has no password to step up with. A value that is not a whole number of seconds refuses every approval, by name, until it is corrected |
| `BEEVERFORGE_PROD_FOUR_EYES` | whether a production release requires four eyes: `on` (`1`, `true`, `yes`) refuses an approval by the card's requester, by name, with `data.reason: four_eyes`, and refuses a card with no recorded requester the platform can compare with `data.reason: requester_unknown` (a card opened by hand, or before the record existed), saying so instead of guessing. The comparison is between the signed-in person's identity and the requester the core recorded when it opened the card, never the card's editable text or a display name or e-mail spelling. `off` (`0`, `false`, `no`) or unset leaves today's behaviour. Unset → `off`. A value that is neither refuses every production approval by name until it is corrected |
| `BEEVERFORGE_APPROVERS` / `BEEVERFORGE_APPROVERS_FILE` | the legacy approver store, when `~/.beeverforge/approvers.json` cannot be mounted: its entries are people holding the `approver` role until BeeverForge 1.1 (salted scrypt hashes; legacy unsalted SHA-256 still accepted). `BEEVERFORGE_APPROVERS` (JSON, login → hash) wins: while it is set the file is neither read nor written, and a value that is not a JSON object means nobody can approve — the log and a signed-in approval name the reason, and `beeverforge approver list` says which. While the store in force is corrupt or cannot be read, `approve_prod` and `promote` are refused with its reason for everybody, also for who holds the role by the registry, `BEEVERFORGE_PROD_APPROVERS` or a group. Mint an entry with `BEEVERFORGE_APPROVERS= beeverforge approver add <login>` and copy it from the file; the verb is deprecated and prints where the role is granted next (the registry's `roles:` or the identity provider's group map) |
| `BEEVERFORGE_JOB_BRANCH_PREFIX` | what the branch of every JOB starts with, for a repository whose CI accepts only names of its own convention: `feature` gives `feature/<card>`, and `feature/<card>-2` for a later change of the card. Unset → `beeverforge`. One lower-case word of up to 40 letters, digits, `-` and `_` that starts with a letter; with any other value no job starts, and each door that would start one, the worker's log and `beeverforge doctor` (`job_branches`) name this variable. **Set it for the worker and the panel alike**: each reads its own environment when it starts a job. The job then keeps the prefix it started under, in its repairs, its resumes and a remote box, whatever the variable says later. A NEW job of a card whose pull request is still open also goes on from that pull request's branch, which the card's record names (a pull request opened before the record kept it, or on a deployment that keeps no record, is looked for under `beeverforge` alone). When the forge cannot say whether it is open, the card is not started. Choose a prefix nobody else in the repository uses with a card's bare number: `feature/12` is the factory's branch for card 12, and it pushes there. The platform's other branches (box proof, onboarding, rehearsal) stay under `beeverforge/` |
| `BEEVERFORGE_SANDBOX` | which box every job runs in: `worktree` \| `container` \| the kind an installed box add-on registers (`fargate`, from the AWS add-on). Unset → `container`. **Never inferred** — a cloud deployment DECLARES `BEEVERFORGE_SANDBOX=fargate`; setting only the add-on's cluster coordinates leaves every job in a local container |
| `BEEVERFORGE_CREDENTIAL_STORE` | which store the deployment's own credentials are asked of before the environment: `env` (unset means this — the environment alone) \| `file` \| the kind an installed add-on registers. Never inferred; a kind nobody installed refuses every credential by name rather than falling back ([the credential store](#the-credential-store)). An installed add-on's kind is a supported value: its package registers `credential_store.<kind>` in the `beeverforge.adapters` entry-point group, the store is asked before the environment, and its refusal is final — nothing falls back to the variable. What a worker asks for at start is the engine's credential: `TEMPORAL_API_KEY`, and `TEMPORAL_TLS_KEY` beside it or in its place; the forge's `BEEVERFORGE_FORGE_TOKEN` / `BEEVERFORGE_BOT_TOKEN` and the harness's `BEEVERFORGE_AGENT_TOKENS` / `CLAUDE_CODE_OAUTH_TOKEN` / `ANTHROPIC_API_KEY` are asked of the same store when a job or a check needs them |
| `BEEVERFORGE_CREDENTIAL_DIR` | the file store's directory, where the deployment's secret files are mounted (`/run/secrets`). A reference `file:<name>` names one file in it. Withheld from a worktree workload |
| `BEEVERFORGE_CREDENTIAL_STORE_WAIT` | how many seconds a job waits for a credential store that cannot be reached: one whose row raises anything but a refusal, as while it restarts. The job asks again after 1, 2, 4, 8 and then every 15 seconds, uses nothing in the credential's place meanwhile, and goes on when the store answers; when the time runs out it stops, saying that the store could not be reached. A store that refuses the credential ends the read at once, and only a job waits: the panel, the poller and `beeverforge doctor` are answered at once. Unset → `300`; `0` waits for nothing; a value that is not a number from 0 to an hour (`3600`) is said and `300` used |
| `BEEVERFORGE_STORED_TOKEN_TTL` | how many seconds a GitHub forge or tracker token answered by a store other than the environment (`file`, an installed one) may still be used after it was read while the store answers nothing better; past it the push and the `gh` call refuse by name. The store is read again every five minutes, or every half of this lifetime when it is under ten minutes. Unset → `3600`, the hour a GitHub App installation token lives, since GitHub carries no expiry in the token; a value that is not a finite number of seconds above zero and at most a day (`86400`) is said and the hour used. A re-read that fails is tried again at most once a minute, said once each time in one sentence. A GitHub PAT (`ghp_…`, `github_pat_…`), a token from the environment, and the token of a vendor whose credential row names its own variable or resolves its own credential (Jira, Azure DevOps, an add-on that declares one) are read once, when the job's runner is composed. It is also how long the durable engine's `TEMPORAL_API_KEY` is still presented after the store last answered it, while the store answers nothing; a store that refuses it ends it at once (`TEMPORAL_AUTH_REFRESH_SECONDS`) |
| `BEEVERFORGE_TOKEN_POOL_SOURCE` | where the panel reads the agent-token pool from (count and ids, never a value): `env` (the default — this process's environment) \| the kind an installed add-on registers (`ssm`, from the AWS add-on). Unset → `env`. Never inferred — the reference cloud deployment declares `ssm` |
| `BEEVERFORGE_SANDBOX_IMAGE` | deployment-wide box image; a project's `box.image` wins. A job resumed after it changed runs in the new one, and its journal names both |
| `BEEVERFORGE_BOX_CA_FILE` | one PEM file of extra root certificates, as an absolute path on the worker: every box a job, a box proof or the rehearsal starts has it mounted read-only and trusts it beside the image's own roots, whatever the image ([operations](../operations.md#handing-the-boxes-a-root-without-rebuilding-them)). The host's daemon mounts it, so a containerised worker must see it at the same path as the host. A file that is missing, empty, not PEM or holding a private key stops the worker's start. Not handed to a box on another machine or to one that runs no image. Unset → a box trusts its image's roots alone |
| `BEEVERFORGE_BOX_IMAGE_NAMESPACES` | comma-separated registry namespaces an image may be named from by `project_set_box_image`, `project_add` (`box.image`) and `box_prove` (`image`): `ghcr.io/acme`, `registry.local:5000`, `docker.io/library` (which holds `python:3.12`). Matched by whole host (with its port) and whole path components, the path by case. Unset → any. A refusal never repeats the value. It does not reach the deployment's own default, a `--image` in the host's shell, or a `box.image` already in the registry |
| `BEEVERFORGE_METRICS_SINK` · `BEEVERFORGE_METRICS_DB` | `sqlite` locally, `dynamodb` in the cloud, `null` for neither, `memory` for this process, `otel` to an OpenTelemetry collector |
| `BEEVERFORGE_CONVERSATION_RETENTION_DAYS` | how many days a product conversation row is kept. Unset → **for good**: a conversation is kept until a person deletes it. A positive whole number bounds it (the recall index, the product index and the search record forget on it too); anything else is refused in the log, once, and read as for good. Only conversation rows carry it: invitations, staged suggestions, previews and every other kind keep their own periods. Rows written before conversations were kept for good are re-stamped at the head of the next purge ([rotation and retention](../rotation-and-retention.md#product-conversations-are-kept-for-good)) |
| `BEEVERFORGE_CONVERSATION_PAUSE_MINUTES` | how many minutes of a person's gap between the PO's answer and their next message still count as work, when the time spent in the conversation is measured (`product_time`, `product_conversation_time`). Unset → `30`; a longer gap is a **pause** and counts as nothing (it is not capped). The PO's answering time is always counted. A value that is not a positive whole number is refused in the log, once, and read as `30`. The rule is stated in every answer (`rule.says`); [ADR-0024](../adr/0024-conversational-memory.md) |
| `BEEVERFORGE_BACKUP_DIR` | where `beeverforge backup` and the daily `beeverforge-metrics-backup` schedule write their dated archive of what cannot be rebuilt (the metrics store, the product state, the shared-conversations registry). Unset → no backup and no schedule; the worker says so at boot |
| `BEEVERFORGE_BACKUP_KEEP_DAYS` | how many days an archive is kept. Unset → `30`; a value that is not a positive whole number is said in the log and `30` is used. It is also the longest a deleted conversation can still exist in a backup |
| `BEEVERFORGE_NOTIFIER_FALLBACK` | the deployment-wide fallback notifier, as a KIND on the notifier axis — where speech goes when a project's own channel cannot carry it, and where a project with no channel is spoken to. Unset → the panel. `telegram` is the row the `beeverforge-slack` package declares (it reads `BEEVERFORGE_TELEGRAM_BOT_TOKEN` and `BEEVERFORGE_TELEGRAM_CHAT_ID`; the core reads neither). A declared kind nobody installed, or a row that cannot post, is a warning naming what is missing — never silently the panel |
| `BEEVERFORGE_OPERATORS_NOTIFIER` | where the deployment's operators are told of each new notice outside the panel, as a KIND on the notifier axis that can post without a project's own channel (`telegram`, or a `notifier.<kind>` add-on). One channel for every project. Unset or `panel` → the inbox, the log and the card only. A kind nobody installed, or a row that cannot post, is a warning naming what is missing |
| `BEEVERFORGE_GUIDELINES_DIR` | the DEPLOYMENT's own guidelines (#318): a directory whose `*.md` are inlined into every job **after** the framework baseline and **before** the project's own `docs.guidelines`, and whose `reference/*.md` are INDEXED and read on demand. An OPERATOR setting, read from the environment and nowhere else — never a manifest, never an add-on, because it decides what every job on the deployment reads. Paths are contained: a symlink leading out of it is ignored with a warning. On a box that ISOLATES, the directory is mounted read-only into the box and the index names that mount; on compose it must ALSO be visible to the worker **at the same absolute path as on the host** (like `BEEVERFORGE_WORK_DIR`), because the worker reads the documents and the host's daemon resolves the bind |
| `BEEVERFORGE_GATE_OVERLAY` | the DEPLOYMENT's gate overlay: an operator-owned `gates.yaml` merged between the shipped `org_defaults/floor.yaml` and every project. It may only tighten the floor — add a `validate:` gate (filed as `deployment.<role>`, which no project, component or preset may name), add a `protected_paths:` glob, or promote a shipped advisory baseline role to blocking with `advisory: false`. Any other key, any attempt to replace, weaken or drop a baseline gate or path, is refused. Read from the environment only, never from a manifest or an add-on. Unset: installations are unchanged. Unreadable or refused: workers, the panel and the CLI stop before starting, `doctor` reports the `gate_overlay` line, and `explain` refuses; the stamp is in the log as `BEEVERFORGE_GATE_OVERLAY_APPLIED` |
| `BEEVERFORGE_GATE_OVERLAY_KIND` | how `BEEVERFORGE_GATE_OVERLAY` is read: `dir` (unset means this) names a read-only mounted directory holding `gates.yaml` — group/other write bits are refused (`BEEVERFORGE_GATE_OVERLAY_WRITABLE`), a link outside the directory is refused (`BEEVERFORGE_GATE_OVERLAY_UNREADABLE`), and the stamp carries the file's SHA-256 and checkout commit — or `bundle` names a `.tar.gz` pinned as `<reference>#sha256=<64 hex>`: required and verified (`BEEVERFORGE_GATE_OVERLAY_UNVERIFIED`), unpacked without links or paths that leave its directory, cached by digest, and stamped with its `version` file and digest. An unknown kind refuses by name (`known: bundle, dir`) |
| `BEEVERFORGE_PROMPT_BUDGET` | how many BYTES of the brief a pass is handed may take beside its role prompt — the card, the plan, the knowledge map, a repair's failure log, the reference index and every declared document together (ADR-0056). Unset → 160,000 bytes; `off` → no bound, every document inlined. The project's own guidelines are kept first, then the decision records newest first, then the operator's, and every document left out or cut is named in the prompt by the path the agent can open it at. An OPERATOR setting, read from the worker's environment and never from a manifest. Any other value is refused by name: `beeverforge doctor` fails its `documents` line and every job holds before a pass |
| `BEEVERFORGE_ROLE` | what `beeverforge doctor` calls the container it runs in, on its `pid_headroom` line: the compose stack's file sets `worker` and `panel`. Unset → `container <hostname>` |
| `BEEVERFORGE_LOG_DIR` | where the job journals are written and read — the panel's **Logs** button, and the free counterpart of a cloud log group. The worker and the panel must agree |
| `BEEVERFORGE_LOG_LEVEL` | the level the platform's own log lines are kept from, in the worker's and the panel's log (`DEBUG`, `INFO`, `WARNING`, `ERROR`). Unset, or not a level → `INFO`. Every line carries its UTC time, its level and its logger's name; the libraries' own lines stay at `WARNING`, the panel's request lines at `INFO`. At any level, and in either format, a credential that arrived in an address (`?token=`, an invitation's link, a sign-in on its way back, a preview's link) or, at `DEBUG`, in a socket's `Cookie` or `Authorization` header is written `***` |
| `BEEVERFORGE_LOG_FORMAT` | `json` makes the worker and the panel write one JSON object per line, on stderr and on stdout alike. What either would print for a person is logged rather than printed: the line each prints when it starts, the sentence a worker that cannot start ends with, and what the work a worker runs says (a pre-flight that could not size, a leftover box removed, a resumed session, a token failed over), at its level. So are the live feed's `BEEVERFORGE_EVENT:` envelopes, each the `message` of an INFO line from `beeverforge.journal`, Python's own warnings (`py.warnings`), and an exception nobody caught, in any thread (`beeverforge.uncaught`, its traceback in `exception`, written whatever `BEEVERFORGE_LOG_LEVEL` says, as Python's own report is). A box's own program keeps its stdout as it was. The fields: `ts` (UTC, to the millisecond), `level`, `logger`, `message`, `exception` when the record carries one, `stack` when it was logged with `stack_info`, `deployment` when `BEEVERFORGE_DEPLOYMENT` is set, and `project` and `product` when the record concerns one — every record a worker activity or a panel route about a project writes, the body of a stream it answers with included. The product is what the registry said at this process's last read of it, at most a few seconds old; a line written before the first read leaves it out. The durable engine client's own lines come through the same format; each client is made on a runtime of its own, so a connect first asks whether anything listens at the engine's address, and an attempt that fails after that leaves the address alone for `BEEVERFORGE_ENGINE_UNREACHABLE_FOR` seconds, then twice that after each attempt that fails again, up to a minute. Unset, or any other value → the readable line above, unchanged |
| `BEEVERFORGE_LOCK` · `BEEVERFORGE_LOCK_STORE` | which kind every lock the deployed processes take uses: `file` (unset means this — `flock`, exclusive on one host) or `shared` (a lease in a directory every host of the deployment sees, named by `BEEVERFORGE_LOCK_STORE`; the product semaphore passes its product key, so two hosts with separate journals share one lock). An unknown kind refuses by name; `shared` without a store directory refuses by name |
| `BEEVERFORGE_DEPLOYMENT` | a name for this deployment, written as `deployment` on every JSON log line, for a log store several deployments write to, and the id this deployment claims cards as on a project with `shared_board` on ([two deployments on one board](../configuration.md#two-deployments-on-one-board-shared_board)). Unset → no `deployment` key, and the claim id is `<TEMPORAL_NAMESPACE>/beeverforge-jobs`, which `doctor` refuses for a shared board. The worker's value is the one a claim names: set it in `.env.compose`, which both halves read. `doctor` asks the live worker for it wherever it runs, and prints it on its `deployment` line |
| `BEEVERFORGE_HEALTH_PORT` | the port the WORKER answers `/healthz` and `/readyz` on — it serves no other HTTP — once its boot's own steps are done (a first boot copies the harness toolbox first). The compose file sets `8788` and its healthcheck asks it there, from inside the container, every 15 seconds. The panel's healthcheck asks the panel's port as often, and each of those asks is a `uvicorn.access` line in the panel's log. Unset → the worker answers nothing and opens no port. The panel answers both on its own port, always (`docs/reference/the-front-end-api.md`) |
| `BEEVERFORGE_HEALTH_HOST` | the address the worker answers `/healthz` and `/readyz` on, when `BEEVERFORGE_HEALTH_PORT` is set. Unset → `127.0.0.1`, the default `beeverforge serve` binds the panel to: only this machine (or this container) can ask. Set `0.0.0.0` where a supervisor probes from outside, such as an orchestrator's probe of a container; the compose file needs neither, because its healthcheck runs inside the container. The probe asks `127.0.0.1`, which `0.0.0.0` includes; where this names one other address, give the probe that address with `--host` |
| `BEEVERFORGE_HEALTH_WINDOW` | how long, in seconds, `/api/v1/health` keeps the answer of a local source (the engine, the registry, the records, the metrics) before it reads it again. Unset → `60` ([the factory's health](health.md)) |
| `BEEVERFORGE_HEALTH_REMOTE_WINDOW` | the same, for a source `/api/v1/health` reads from a forge or a board over the network. Unset → `300` |
| `BEEVERFORGE_HEALTH_DEADLINE` | how long, in seconds, `/api/v1/health` waits for its whole answer; a source still reading then is `unknown` in that answer. Unset → `5` |
| `BEEVERFORGE_HEALTH_THRESHOLDS` | the thresholds of `/api/v1/health` that differ from their defaults, as `key=value` pairs separated by commas (`disk_warn_percent=75,todo_warn_hours=24`); every key and its default is in [the factory's health](health.md). Unset → every default |
| `BEEVERFORGE_ENGINE_DEADLINE` | how long the worker and the panel wait for the durable engine to answer one read, and to take a connection, in seconds (a worker being born waits for its first connection as long as `BEEVERFORGE_ENGINE_STARTS_IN` allows instead). Unset, or not a positive number → `3`. A question to a running job, which the job's worker answers, has a third of that: a job that does not answer is listed as `running` with `unread` true, and the engine is not taken for unreachable because of it. `/readyz` waits twice that and one second more for any one check (7 s by default), and the probe a healthcheck runs (`python -m beeverforge.observability.health`) waits two seconds more than `/readyz` (9 s), so a deployment that raises it raises its healthchecks' `timeout:` with it, above twice the deadline plus three seconds: the compose file's is `10s`, which holds the default. A timeout shorter than that kills the probe before it prints which check failed |
| `BEEVERFORGE_ENGINE_UNREACHABLE_FOR` | how long the panel leaves the durable engine alone after a read it did not answer in time, in seconds: reads in that window are answered at once with the engine unreachable, instead of each waiting `BEEVERFORGE_ENGINE_DEADLINE` again. With `BEEVERFORGE_LOG_FORMAT=json` it is also the first wait after a connect that failed once the address had taken it, which doubles after each attempt that fails again, up to a minute. Unset, or not a positive number → `3` |
| `BEEVERFORGE_PROJECTS_DEADLINE` | how long a floor read waits for the projects' box read (git per project, then the image or harness check) before reporting the projects as not read, in seconds; floor reads asking together share one box read. Unset, or not a positive number → `20` |
| `BEEVERFORGE_IMAGE_DIGEST` | the digest of the image this process runs from, as the deployment that pulled it by digest names it; `/api/v1/version` answers it as `image.digest`. An image cannot carry its own digest (writing it in would change it), so only its deployment can say it. Unset → `null`, beside the build stamp the image wrote itself |
| `BEEVERFORGE_SESSION_STORE` · `BEEVERFORGE_RESUME_DIR` | where a paused agent session waits so the next run continues it instead of replanning: `file` (the default — a directory on this machine) or `s3`. Unset → `s3` if `BEEVERFORGE_RESUME_BUCKET` is set, else `file` |
| `BEEVERFORGE_REGISTRY` · `BEEVERFORGE_REGISTRY_SEED` | where the registry is read and what seeds it on first boot |
| `BEEVERFORGE_TOOLBOX` · `BEEVERFORGE_TOOLBOX_VOLUME` | the harness toolbox: where the worker keeps it, and the docker volume name it mounts into boxes |
| `TEMPORAL_ADDRESS` · `TEMPORAL_NAMESPACE` | the durable engine. Compose sets these to its own container |
| `TEMPORAL_API_KEY` | the key the engine connection sends as its bearer token (Temporal Cloud's API key, or a JWT a self-hosted server's authorizer reads), over TLS. Read through the credential store, like every deployment credential. Unset → no key is sent |
| `TEMPORAL_TLS_CERT` · `TEMPORAL_TLS_KEY` | the paths of the client certificate and its private key the engine connection presents (mutual TLS). `TEMPORAL_TLS_KEY` is read through the credential store. A file either names that cannot be read refuses the connection in one sentence naming the setting and the path, as an unreadable `TEMPORAL_TLS_SERVER_CA_CERT` does. With `TEMPORAL_API_KEY` set as well, the connection presents the certificate **and** sends the key — a self-hosted server with mutual TLS and a JWT authorizer asks for both. Either alone is used alone |
| `TEMPORAL_TLS_SERVER_CA_CERT` | the path (a path only, not a credential-store reference: a CA is not a secret) of the CA the engine's server certificate is checked against, for the engine connection alone: the rest of the process keeps its own trust store. Set, it **replaces** the system's trust store for this connection rather than adding to it, so a server certificate any other CA signed is refused at the handshake, a public CA's included (temporalio's client core hands this CA to its TLS connector as the only root, and asks for the system's roots only when none is set). Unset → the system's trust store, as before. Used with any of the three settings above, or with none of them for a server that asks for no credential but speaks TLS |
| `TEMPORAL_AUTH_REFRESH_SECONDS` | how often the worker and the panel read `TEMPORAL_API_KEY` again from where it is stored (a file rewritten in place, a store that answers a fresh token). A key that changed is handed to the client they already hold: no reconnect, no restart. Set it below a short-lived token's lifetime. A re-read the store refuses drops the key at once: the client presents no key from that read on, as a new connection would be refused. A re-read that answers nothing — the key gone from the store, or the store not answering (unreachable, a timeout) — keeps the key the client has for `BEEVERFORGE_STORED_TOKEN_TTL` after the store last answered one, then the client presents no key; either way the engine then refuses what needs one. Each change of state is said once in the log, a refusal apart from a store that did not answer and from a key nobody holds, by name and never by value. Read when the client is made: a changed interval applies to the next client, not to the one already held. Unset, or not a finite number of seconds above zero → `60` |
| `BEEVERFORGE_MAX_CONCURRENT_JOBS` · `BEEVERFORGE_MAX_CONCURRENT_BUILDS` · `BEEVERFORGE_MAX_CONCURRENT_CONVERSATIONS` · `BEEVERFORGE_MAX_CONCURRENT_ROUNDS` · `BEEVERFORGE_JOBS_PER_PROJECT` · `BEEVERFORGE_MAX_TURNS` · `BEEVERFORGE_AGENT_TIMEOUT` | the floor, the lane per project and the job's limits: [below](#the-floor-the-limits-and-the-state-directory), with their defaults |
| `BEEVERFORGE_LANE_HELD_TELL_AFTER_HOURS` | how long cards that depend on a pull request a person has to merge may wait for it before the card's requester (in their conversation) and the operators (on the card, and `BEEVERFORGE_LANE_HELD` in the log) are told — how many cards wait, the first three, and what to do; said again every 24 hours while it lasts, at most 7 times per wait, the seventh saying it is the last. A gate with no card behind it waits for the 48-hour telling alone. Unset, or not a number → `4`; bounded `1` to `72` |
| `BEEVERFORGE_STUCK_AFTER_HOURS` | how many hours a job may run at no gate and in no park before it is called stuck: the panel's floor then marks it **Stuck** and offers **Stop…**, its inbox item says so, the health read's `factory.lanes` check (`GET /api/v1/health`) fails on it, and the tech lead's rounds mention an armed auto-merge that has waited this long for its build. The hours count from when the job last went back to work: a wait for a person, a pause and the watch of its merge are not in them, and a job at the production gate is never stuck. While an approved release runs, `stop` is refused until the release has run longer than this. One number for all of them, read on every call by the panel and by the worker, **each from its own environment**: set it for both, or the two disagree about the same job. Fractions are values (`0.01` is 36 seconds). Nothing stops a job for this setting: Stop is offered, and a person answers it. Set it above the longest pass your jobs make (`BEEVERFORGE_AGENT_TIMEOUT`, four hours unset), or a job in one long pass is offered Stop while it works. Unset → `10`. A value that is not a number of hours above zero (`0`, a negative number, `inf`, text) is refused by name in the log, once, and `10` is used: it is never read as `0`, which would call every job stuck as it starts |
| `BEEVERFORGE_LANE_MEASURE_MIN_CARDS` | the fewest cards a project's `lane_measure` block measures before it gives a share: fewer says so and gives no percentage. A deployment setting beside the lane history's own, the smallest sample of the prediction table. Unset → `8`. A value that is not a whole number of zero or more is the default, said in the log |
| `BEEVERFORGE_LANE_HISTORY_CHANGES` | how many kept changes of the base branch's history `lane_history` reads for what a second and a third lane would give, and the frozen number of changes the factory's hot-path record reads. Unset → `150`. A value that is not a positive whole number is the default, said in the log |
| `BEEVERFORGE_LANE_HISTORY_LOOK_BACK` | how many first-parent commits of the base branch are examined to find those changes. Unset → `400`. A value that is not a positive whole number is the default, said in the log |
| `BEEVERFORGE_LANE_HISTORY_MAX_FILES` | the largest change kept: a change of more files is left out. Unset → `40`. A value that is not a positive whole number is the default, said in the log |
| `BEEVERFORGE_LANE_HISTORY_MIN_CHANGES` | the least history that is not too short: fewer changes than this says so and is never an error. Unset → `40`. A value that is not a whole number of zero or more is the default, said in the log |
| `BEEVERFORGE_CACHE_SHARE_DROP` | how far the share of a role's input the prompt cache serves must fall after an update for `beeverforge doctor` to say so (the `prompt_cache` line), and how far under the project's usual share a day must be for the cost read to mark it: a number from 0 to under 1, where `0.15` is 15 points and `0` says nothing. Unset → `0.15`. A value that is not one is the default, said in the log |
| `BEEVERFORGE_LANE_HOT_SHARE` | the share of the changes a file must be in to be a hot path, in `lane_history` and in the factory's hot-path record. Unset → `0.10`. A value that is not a number between 0 and 1 is the default, said in the log |
| `BEEVERFORGE_PREVIEW_RUNTIME` | which runtime runs a preview: `compose` \| `none` \| the kind an installed add-on registers. Unset → `none`; the compose stack's file sets `compose`. The deployment's to name, never a repository's ([setup/previews.md](../setup/previews.md)) |
| `BEEVERFORGE_PREVIEW_REACH` · `BEEVERFORGE_PANEL_CONTAINER` · `BEEVERFORGE_PREVIEW_PORTS` | how the panel reaches a preview: `network` (unset means this) — the worker joins the panel's container, `beeverforge-panel` on the compose stack, to each preview's own network — or `loopback`, one machine: exposed services on 127.0.0.1 at ports within `lo-hi` |
| `BEEVERFORGE_PREVIEW_DOMAIN` | the domain previews are served under; the worker and the panel must agree. Unset → no preview is served; the compose stack's file sets `preview.localhost`. Sharing a plain-http panel's registrable domain fails `beeverforge doctor` |
| `BEEVERFORGE_PREVIEW_SECRET` | the key preview links are signed with; `init` generates it. Unset → one per panel process |
| `BEEVERFORGE_FILING_KEY_SECRET` | the deployment secret a keyed `product_file_defect` or `product_file_ticket` card's `filing_key` proof is computed with, read through the credential store ([keyed filing](../configuration.md#filing-a-card-again-a-key-its-bounds-and-its-secret-1170-1171)). Unset → `filing.key` beside the registry is made on first use, 0600 |
| `BEEVERFORGE_PREVIEW_DOCKER_CONFIG` | the registry logins previews pull with (`beeverforge preview login`). Unset → `~/.docker`; the compose stack's file sets `/var/lib/beeverforge/docker` |
| `BEEVERFORGE_PREVIEW_MAX` | how many previews run at once: [below](#the-floor-the-limits-and-the-state-directory) |
| `BEEVERFORGE_SOURCES_PARALLEL` | how many of a product's sources are brought up at once — for a turn of the product role and for the system layer's refresh. Each is one git process talking to its forge. Unset → `8`; a value that is not a positive number is 8, said once in the log |
| `BEEVERFORGE_LIST_CONCURRENCY` | how many recent jobs the job list asks the engine about at once — the list the panel, the floor and the tech-lead read. Each running job is a describe plus up to three queries a worker answers by replaying its history; readers asking the same question together share one scan. Unset → `8`; a value that is not a positive number is 8, said once in the log |
| `BEEVERFORGE_SOURCES_FRESH_SECONDS` | how long a source brought up for the product role is served again without asking its forge, so a conversation's back-and-forth costs one question per source per window instead of per message. Unset → `60`; `0` asks on every turn; a value that is not a number of seconds is 60, said once. A commit pushed inside the window reaches the role on the first turn after it. Never applied to the system layer's refresh, which publishes the map right after a merge |
| `BEEVERFORGE_BOX_REPROVE` | whether the worker proves an *expired* box proof itself, once per hold reason and only when the floor has a free job slot ([prove the box](../ONBOARDING.md#5--prove-the-box--and-watch-it)). Unset → on; `off`, `0`, `false` or `no` turns it off, and a person runs `beeverforge box prove` by hand. A box never proven, or whose last proof failed, is never proven by the worker either way |
| `BEEVERFORGE_EMBED` · `BEEVERFORGE_EMBED_MODEL` · `BEEVERFORGE_EMBED_MODEL_SHA256` | the product's search by meaning (#337). `local` (unset means this) reads a model from the folder `BEEVERFORGE_EMBED_MODEL` names — the worker image carries `minishlab/potion-multilingual-128M` at a pinned revision and names it — and loads only a model whose weights' SHA-256 the platform pins or `…_SHA256` declares. Nothing is downloaded and no text leaves the machine. `none` turns it off on purpose; the search then runs by exact words, metadata and time, and `beeverforge doctor` says so |
| `BEEVERFORGE_PORTUGUESE` | which Portuguese a person is answered in when their words do not say: `pt-PT` or `pt-BR`. Below the conversation's last variant and the project's `portuguese`; unset → the project's own language when it is Portuguese, else Brazilian. A value that is neither is ignored and said once in the log |
| `BEEVERFORGE_OCR_LANGS` · `BEEVERFORGE_EXTRACT_ROWS` | how the product's documents are read: the languages OCR reads a scanned PDF in (`por+eng` unset; only those installed are asked for), and which row reads each document type as `type=row` pairs — images are described by the product role's model unset (charged per image), `image=ocr` reads them by OCR |

There are around seventy `BEEVERFORGE_*` variables in total; the rest are per-job values the runtime sets
for itself inside a box, or cloud-only coordinates (`BEEVERFORGE_FARGATE_*`, `BEEVERFORGE_RESUME_BUCKET`,
`BEEVERFORGE_*_LOG_GROUP`) that a local deployment never reads — a cloud-only *coordinate*, never a
cloud-only *capability*: every one of them has a free counterpart above, because a deployment with no
cloud may cost you a vendor and must never cost you a feature.

### The floor, the limits and the state directory

Every variable the worker reads for its floor, its limits and its state directory, with what it
falls back to (#365). A tool that writes a worker container's environment can take this table as the
whole set: `tests/test_the_floor_the_limits_and_the_state_directory_are_documented.py` fails when a
name here is not read by the code, when the code reads one of these that is not here, or when a
default here is not the code's.

**Each old spelling is read until 1.1.** The last column names the `OPENFACTORY_*` variable an
OpenFactory 0.7 deployment set; it is read as the `BEEVERFORGE_*` name when that is unset ([the
environment](#the-environment)).

| variable | what it sets | unset | a value it cannot read | `OPENFACTORY_*` spelling |
|---|---|---|---|---|
| `BEEVERFORGE_MAX_CONCURRENT_JOBS` | the floor: how many jobs may be at work at once, the ones that wait for a person not counted. The poller and a manual scan start at most this many minus those at work. `0` pauses pickup | `1` | not a whole number → `1`; below `0` → `0` | `OPENFACTORY_MAX_CONCURRENT_JOBS`, until 1.1 |
| `BEEVERFORGE_MAX_CONCURRENT_BUILDS` | how many activities of `beeverforge-builds` one worker runs at once: long work on a card or a repository (a pass of the agent, a breakdown, a box proof, an onboarding, a preview's build). The others wait in that queue and hold no other kind back. Read when the worker starts | `8` | not a whole number → `8`; below `1` → `1` | none |
| `BEEVERFORGE_MAX_CONCURRENT_CONVERSATIONS` | how many activities of `beeverforge-conversations` one worker runs at once: answers a person is waiting for (a turn of a conversation, a question to the tech lead, a card comment). The others wait in that queue and hold no other kind back. Read when the worker starts | `8` | not a whole number → `8`; below `1` → `1` | none |
| `BEEVERFORGE_MAX_CONCURRENT_ROUNDS` | how many activities of `beeverforge-rounds` one worker runs at once: what the schedules start (sweeps, the tech lead's rounds, knowledge and memory refreshes). The others wait in that queue and hold no other kind back. Read when the worker starts | `4` | not a whole number → `4`; below `1` → `1` | none |
| `BEEVERFORGE_RETIRE_SECONDS` | how long a worker sent SIGUSR1 lets the activities it is running go on before it cancels them as a stop does ([retiring a worker](../operations.md#retiring-a-worker-sigusr1)). Read when the worker starts. A SIGTERM still waits 60 seconds, a retiring worker included | the longest the engine waits for any run of a build: 37 hours at the default agent limit, and it follows `BEEVERFORGE_AGENT_TIMEOUT` | not a whole number above `0` → the default, said in the log | none |
| `BEEVERFORGE_JOBS_PER_PROJECT` | the lane a project has when its registry entry sets none of its own (`lane:`): how many of ONE project's cards run at once, inside the floor. The poller, a manual scan and a start by name all keep to it: while that many of a project's cards are being worked on (one that waits for a person does not count, and takes the next free place when it is answered, before new cards), its other cards wait their turn in TO-DO, in the order the project picks cards up, and other projects' cards still start. A start by name past the lane is refused with the card it waits behind; an admin may force it with `force=yes`, which is said in the answer and in the log (`BEEVERFORGE_LANE_FORCED`), and the floor still holds. A card whose `depends_on` card is open does not start beside it. The board's floor read carries each project's lane, its running count and, for a waiting card, the card it waits behind | `1` (one card at a time; it was no lane, the floor alone, before the project's own lane) | not a whole number above `0` → `1`, said in the log (`BEEVERFORGE_LANE_REFUSED`); a project's own `lane: 0` or below is refused when the project loads. Many at once is a large number, bounded by the floor | `OPENFACTORY_JOBS_PER_PROJECT`, until 1.1 |
| `BEEVERFORGE_MAX_TURNS` | how many turns one pass of the `claude_code` harness may take (`--max-turns`) | `200` | must be a whole number: anything else raises when the harness is built | `OPENFACTORY_MAX_TURNS`, until 1.1 |
| `BEEVERFORGE_AGENT_TIMEOUT` | how many seconds one pass may run, on every harness, before it is stopped | `14400` (four hours) | must be a whole number of seconds: read once, when the sandbox code loads, and anything else raises there | `OPENFACTORY_AGENT_TIMEOUT`, until 1.1 |
| `BEEVERFORGE_REHEARSAL_MAX_TURNS` | how many turns the one check of a card before its job may take on the `claude_code` harness, never more than `BEEVERFORGE_MAX_TURNS`. A check that reached it says so to the operators after three tries, and is then tried once an hour | `40` | not a positive whole number → `40` | `OPENFACTORY_REHEARSAL_MAX_TURNS`, until 1.1 |
| `BEEVERFORGE_REHEARSAL_TIMEOUT` | how many seconds that check may run, on every harness, before it is stopped; it says so the same way. Never more than 2400 | `1080` (eighteen minutes) | not a positive whole number → `1080` | `OPENFACTORY_REHEARSAL_TIMEOUT`, until 1.1 |
| `BEEVERFORGE_PREVIEW_MAX` | how many previews run at once | `4` | not a positive whole number → `4`, said once in the log | `OPENFACTORY_PREVIEW_MAX`, until 1.1 |
| `BEEVERFORGE_REVIEW_DOCUMENT_MAX` | the most characters of ONE product document a review is handed. Unset, the documents a card cites are shown whole while they fit together, and when they do not the longest are cut, never under the default; set, every one is cut there. A review is told by how much one was cut, and a criterion that needs it is `unknown` | `40000` | not a positive whole number → `40000` | `OPENFACTORY_REVIEW_DOCUMENT_MAX`, until 1.1 |
| `BEEVERFORGE_REVIEW_DOCUMENTS_MAX` | the most characters of ALL the documents a card cites a review is handed together; past it a document is said as not read, and a criterion that needs it is `unknown` | `240000` | not a positive whole number → `240000` | `OPENFACTORY_REVIEW_DOCUMENTS_MAX`, until 1.1 |
| `BEEVERFORGE_REVIEW_TIMEOUT` | how many seconds one review may run before it is stopped; the stop names this setting. Never longer than `BEEVERFORGE_AGENT_TIMEOUT` | `1200` (twenty minutes) | not a positive whole number → `1200` | `OPENFACTORY_REVIEW_TIMEOUT`, until 1.1 |
| `BEEVERFORGE_CI_LOG_MAX` | the most characters of a red build's log its repair and its diagnosis are handed: the lines around each error, then its end. Never more than 100000 | `20000` | not a positive whole number → `20000` | `OPENFACTORY_CI_LOG_MAX`, until 1.1 |
| `BEEVERFORGE_PRODUCT_TURNS_PER_PRODUCT` | how many turns of one product's role run at once, across its conversations | `2` | not a positive whole number → `2`, logged as an error | `OPENFACTORY_PRODUCT_TURNS_PER_PRODUCT`, until 1.1 |
| `BEEVERFORGE_PRODUCT_TURNS_PER_DEPLOYMENT` | how many product turns run at once on a worker, across every product | `4` | not a positive whole number → `4`, logged as an error | `OPENFACTORY_PRODUCT_TURNS_PER_DEPLOYMENT`, until 1.1 |
| `BEEVERFORGE_TECHLEAD_TURNS` | how many tech leads' turns run at once on a worker, where a project's [`tech_lead.mode`](../configuration.md#what-the-tech-lead-may-do-by-itself-tech_lead) is `session`; a turn that finds them full is told its stop at a later look. Read when the worker starts | `2` | not a positive whole number → `2`, logged as an error | `OPENFACTORY_TECHLEAD_TURNS`, until 1.1 |
| `BEEVERFORGE_STATE_DIR` | the directory the halves of a deployment share: each half writes the build it runs there, and `beeverforge doctor` on the worker reads the others' to say when they differ. The worker and the panel must agree | `/var/lib/beeverforge` | empty → `/var/lib/beeverforge`. A directory a half cannot write is logged, and that half's build goes unrecorded | `OPENFACTORY_STATE_DIR`, until 1.1 |

The product turn ceilings are explained with the rest of the conversation's settings in
[`docs/configuration.md`](../configuration.md#conversations-the-door-the-turn-and-the-ceiling).

**Precedence, where it exists**, is always most-specific-wins: an explicit CLI flag, then the
project's registry entry, then a deployment-wide environment variable, then the framework's default.
