# Bringing up BeeverForge Community

You have cloned the repository (or installed the package) and you have a codebase you want the
factory to work on. This document is that first session, in order — and a map of what becomes
YOURS at each step, because this is a tool for somebody who already ships with AI every day and
now wants to stop typing the code themselves: you will want to know where the prompts live,
where the model is chosen, and how the factory learns your product. All of that is below, at
the step where it becomes real.

| the moment | where | what you own after it |
|---|---|---|
| the deployment's environment | §0 | `.env.compose` — your vendors' rows and nothing else |
| the one credential you cannot postpone | §1 | the coding agent authenticated — a checkpoint, not a new task |
| the project | §2 | a registered project, its board, `doctor` green-or-named |
| **your stack** | §3 | `.beeverforge/project.yaml` — how to build and validate YOUR code |
| **your context** (the backfill) | §4 | the documents that say what the product IS |
| the proof | §5–§7 | the box proven, one composed verdict, a costed rehearsal |
| the first ticket | §8 | a reviewed pull request |
| the product role | §9 | requirements as reviewed documents, a human release gate |
| **your shape** — mono or multi-repo | §10 | back + front + e2e, nothing forced |
| **your agents and models** | §11 | the role prompts, the guidelines, `set-model` |
| **who merges** | §11b | `merge_policy`, and the conditions `auto` actually checks |
| **a look before the merge** — previews | §11c | a `preview:` block, proposed from what your repository says, and the change running before anyone merges it |
| **your surfaces** — logs, secrets, boxes | §12 | where everything is, free, with no account anywhere |
| **after the merge** — deploys, stages, who approves | §13 | `environments`, `promote`, `post_merge_deploy` — or the silence you chose |

> **What this document assumes about you: nothing about infrastructure.** No cloud account, no
> deployed anything, no credential somebody else holds. Every command below runs on a laptop and
> tells you what it could not do and why. When a step needs a credential, it is named at that
> step.
>
> **And the factory itself needs no laptop at all.** Once it is running — on this machine, a
> server, a cluster — taking a card, cloning your repository, writing code, running your gates
> and opening the pull request happens entirely there. The one authoring step that still wants a
> checkout on some machine (any machine: a laptop, a CI runner, a jump host) is §3, and §3 says
> why.

**It is not a config file, it is a session.** Most codebases a team wants automated are not
greenfield — they are years old, the person who named the modules has left, and the real test
command is one of four that only work on somebody's machine. So the platform's job in this hour
is to **propose and be corrected**, not to interrogate you. Read each report with the developers
who know the repository in the room; the questions it cannot answer are the agenda.

Nothing below writes to your repository without `--yes` — with one named exception:
`project init` scaffolds a starter manifest into a LOCAL checkout when none exists (it never
overwrites, and §3's session is the better way to get that file anyway).

---

## 0 · The floor

**There are two doors, and the first one needs almost nothing.** On ONE MACHINE — your own
repository, your terminal, the coding agent you already pay for — there is no account to open, no
token to fetch and no Docker to install: the forge is your repository, the board is a file beside
the registry, and the harness signs in with the login it already has. That door is walked in
[setup/one-machine.md](setup/one-machine.md), and it is the fastest way to see a card become a
merge.

This document walks the OTHER door: the compose stack, a hosted forge, a real board, several
people watching one panel. Everything below assumes it. If you are on the first door, read the
page above and come back here for the parts you grow into — §3's environment session, §4's
context, §11's agents and models — all of which work the same on both.

**Docker, and nothing else.** That is the whole prerequisite list for running the factory:

```bash
docker --version          # the box a job runs in — this door only; the one-machine door has none
```

```bash
curl -fsSL https://beeverforge.com/install.sh | sh
```

That resolves the newest release, fetches `docker-compose.yml` and verifies it against the
release's checksums, pulls the images, runs `beeverforge preflight` so you can see what is still
missing on this machine, walks you through `beeverforge init`, and starts the stack. It needs no
`sudo` and it sends nothing anywhere. The un-piped equivalent — the same steps, typed — is in
[the README](../README.md#the-un-piped-equivalent).

> **There used to be a page here about choosing a Python interpreter, and it has moved to §0b
> where it belongs.** Until 2026-08-30 the first four commands of this document built a virtualenv
> on the host, and most of a page went on the fact that stock Debian/Ubuntu and Homebrew macOS
> ship a `python3` older than 3.12 — a venv that builds happily and dies four commands later at
> `pip install`, on a version you thought you had just checked. That page was never about running
> the factory. It existed to run `beeverforge init`, whose entire output is a text file, and
> everything after it already ran *inside the worker*. `init` now runs in a container too, so the
> interpreter question left the first-run path entirely.

### 0b · The contributor's floor

Only if you are going to **change the platform's own code** — or if you are walking the
one-machine door, which runs the factory from this repository and therefore needs the same
interpreter. Running the COMPOSE door needs none of it.

```bash
python3 --version         # 3.12 or newer — if yours is older, read the note below FIRST
git --version
gh --version              # GitHub deployments ONLY — Azure DevOps and Jira never need it
```

Start in the root of your BeeverForge checkout, where the Makefile lives. If you haven't
cloned it yet, run these commands first.

```bash
git clone https://github.com/BeeverForge/beeverforge-oss.git
cd beeverforge-oss
```

Create `.venv` here with **one** of the following commands. Python 3.12 or newer is
required. If `python3` is older, use a versioned interpreter or let `uv` fetch one.
On macOS you can install Python with `brew install python@3.12`.
The `--seed` flag installs `pip` inside the environment so `make install` can use it.

```bash
python3 -m venv .venv               # if python3 is 3.12 or newer
python3.12 -m venv .venv            # or use the versioned Python executable
uv venv --python 3.12 --seed .venv  # if you use uv
```

If Debian or Ubuntu reports that `ensurepip` is missing, install the matching
`venv` package (for example, `python3.12-venv`) and repeat the creation step.

Activate the environment in the same directory. Check that Python is at least 3.12
and that `pip` points into this checkout's `.venv` before installing.

```bash
source .venv/bin/activate
python --version
command -v pip
make install
beeverforge --help
```

If you use Compose, create `.env.compose` as described in §0c before starting
the stack. You can use `make build` in place of the Compose command in that
section. Skip the Compose steps for the one-machine setup.

```bash
make build  # docker compose --env-file .env.compose --profile build up -d --build
```

The profile is not optional: `base-image`, `sandbox-image` and `cli` sit behind it precisely so a
USER's `docker compose up -d` pulls the box image instead of spending several minutes building it.
Without `--profile build` this would build the worker and the panel alone and leave the box image
absent, which surfaces at the first ticket rather than at `up`.

### 0c · Filling in the environment by hand

Give the stack its environment BEFORE starting it — compose bakes variables in at creation, so
a credential exported afterwards never reaches an already-created worker. Let the CLI write it:

```bash
beeverforge init      # a few questions; writes .env.compose (0600) with YOUR rows, nothing else
```

It asks where the code lives, where the tickets live, how the factory signs in there, which
coding agent writes the code and how it is paid for, whether the tech-lead should ALSO speak in
a Slack channel (the panel always works), and whether the panel will be reachable beyond this
machine. Then it fills in what it can obtain on its own (on GitHub, your `gh` login; a panel
secret when exposed) and prints, in order, the credentials only you can fetch — the one you
cannot postpone first — each with the page or command that produces it. Every answer is also a
flag (`--forge`, `--harness`, …) for a scripted install; without a terminal it refuses naming
the flag rather than waiting for an answer nobody can give.

Two of its answers have their own walkthrough — open it when the printed list points you there:

- a **GitHub App** is [docs/setup/github.md](setup/github.md), every screen to the
  smoke test;
- an **Azure DevOps** deployment is [docs/setup/azure-devops.md](setup/azure-devops.md). Do its
  **§§1–4 now** (the PAT, the two board states, the work-item type); **§2 of this document will
  send you to its §5** (registration) once the stack below is up — two visits, and that is the
  honest itinerary.

Prefer to do it by hand? `cp .env.compose.example .env.compose` and read the comments — the
template carries the same recipes, plus the rows for the vendors you did not choose.

The whole stack runs locally — Postgres, the durable engine, the worker and the panel. Budget
**~8 GB of disk**: the worker image carries all three harness CLIs and a Node runtime, plus the
box image.

```bash
docker compose --env-file .env.compose --profile build up -d --build
```

> **`--env-file .env.compose`, never `.env`, and it is not a style preference.** Docker Compose
> reads `.env` from the working directory automatically. On a machine that has ever run the CLI
> against a real deployment, that file holds live credentials — a client's App installation with
> write access to their repositories — and the local stack would inherit them. `--env-file`
> replaces `.env` outright, so the stack sees only what you meant to give it.

Seven containers come up; two of them build and exit on purpose (`base-image` and
`sandbox-image` produce the box your jobs run in — before that existed, the stack came up green
and every job died on "image not found", one layer away from its cause).

> **Updating later — `--build`, always.** The platform's code is **baked into the worker
> image**, not mounted from your checkout. So `git pull` changes your disk and nothing else:
> `docker compose … up -d` restarts the PREVIOUS build, and every command inside the worker
> keeps answering from it, identically, with no sign that anything is stale. The whole update
> is one line:
>
> ```bash
> git pull && docker compose --env-file .env.compose --profile build up -d --build
> ```
>
> To restart the stack as it is, without rebuilding, run `docker compose --env-file .env.compose up -d`.
>
> Your registered projects, journals and proofs live in a named volume and survive it. To check
> which code actually answered, `beeverforge doctor <project>` opens with the build it is
> running and when that build was made.

Then open http://localhost:8787 in a browser — the panel, the product's reference surface
(http://localhost:8080 is the durable engine's own UI, useful for debugging). On a fresh
install the panel is an **empty floor** with "New production line" — that is correct; §2 fills it.

<a id="the-new-panel"></a>
> **The new panel.** The panel is rebuilt in React, on the
> [front-end API](reference/the-front-end-api.md) alone, in a repository of its own:
> [BeeverForge/beeverforge-panel](https://github.com/BeeverForge/beeverforge-panel). It reaches a
> deployment as that repository's image, which `docker-compose.yml` names as the service `panel`,
> pinned by digest, in front of the core (the service `core`): it passes the API, the streams, the
> sign-in and the previews on. Every address and link you kept opens on it. The core serves no page
> and publishes no port on this machine; a script that calls the API uses the panel's address.
>
> | the floor | one line |
> |---|---|
> | ![The panel's floor: every production line with its live card and the station it has reached, the oldest ask a red plate with its answers, and what needs you beside them](assets/panel-floor.png) | ![One line on the panel: its stations with the time each took, the merge gate with the review's findings, its live log and the tech lead](assets/panel-line.png) |
>
> Its [parity audit](https://github.com/BeeverForge/beeverforge-panel/blob/main/docs/PARITY.md)
> says where each thing the old page did is now.

> **Nothing to do here about the job workspace, and there used to be.** Until 2026-08-30 this
> step was one `sudo` line on Linux — `sudo mkdir -p /var/lib/beeverforge-work && sudo chown
> $(whoami) …` — because the workspace defaulted to a path no ordinary user may create.
>
> That directory is where a job's files live while it runs. It has to be a real directory on
> the host — not a Docker volume — because the worker and the container it launches for the job
> are siblings on the same Docker daemon, and both must find the workspace at the *same path*.
> Skipping the line did not fail: Docker auto-created it **owned by root**, the stack started,
> and the ownership surprised you later (and rootless Docker cannot auto-create it at all).
>
> `beeverforge init` now writes `BEEVERFORGE_WORK_DIR` into `.env.compose` — pointing at
> `$HOME/.local/share/beeverforge/work`, which you already own — and creates it. If you are
> reusing an `.env.compose` written before that change, it carries no such row and keeps
> resolving to `/var/lib/beeverforge-work` exactly as it did, so nothing moves under a stack that
> is already running; the old `sudo` line is what that install still needs.

**Commands run in two places, and every step from here on tells you which.** Some run against
the stack you just started; some run on your laptop, against your own checkout. When a step
says *"Runs on: the WORKER"*, it means this prefix:

```bash
docker compose --env-file .env.compose exec worker beeverforge <command>
```

When it says *"Runs on: your LAPTOP"*, type the command plain. That is the whole rule — §2
explains what goes wrong if you mix them up, at the moment it can.

Everything so far ran on your own machine, and it stays that way: no cloud account is required,
now or later. Running this on AWS, Azure or a Kubernetes cluster is supported and is a choice
you make later, never a prerequisite.

---

## 1 · One credential, and what it buys — a checkpoint, not a new task

The platform runs a **coding agent** in a sandbox. That agent's credential is the only one you
cannot postpone — which is why `beeverforge init` already asked about it in §0 and put it at the
top of your "still yours to do" list. If you filled that list, there is nothing to do here.

If the row is still empty: fill it now (subscription: `CLAUDE_CODE_OAUTH_TOKEN` from
`claude setup-token`; or `ANTHROPIC_API_KEY`) and **recreate** the stack with `--env-file` as in
§0 — compose bakes the environment in at container creation, so editing the file alone changes
nothing.

### Which credential, for which door

Both rows make a job run. They are not the same choice once other people depend on the deployment.
This is what the project recommends:

| how you run it | the credential we recommend | why |
|---|---|---|
| [one machine](setup/one-machine.md), on your own work | the login your agent already has on that machine | the agent runs as you, and there is no token to copy or to lose |
| Docker, you alone, to try it | either row | nobody else depends on it yet; change it before somebody does |
| Docker, several people on one panel, jobs that start with nobody at the keyboard | an API key your organisation owns: `ANTHROPIC_API_KEY` for Claude Code | whoever runs the deployment is billed for it, and it does not stop with one person's plan or the day that person leaves |
| an organisation with a cloud account or a model gateway of its own | that route: Amazon Bedrock, Google Vertex AI, [Microsoft Foundry](setup/foundry.md) or the gateway | billing, access and network stay where the organisation already controls them; it is variables named in the project's `box.env`, not another build ([what Claude Code offers an organisation](https://code.claude.com/docs/en/third-party-integrations)) |

**What a plan allows for automated or shared use is your provider's to say, not ours, and it
changes.** Read your agent's row before you choose, for one machine too:

| agent | signing in, and what each way is for | the terms |
|---|---|---|
| `claude_code` | [authentication and credential use](https://code.claude.com/docs/en/legal-and-compliance#authentication-and-credential-use) | [commercial](https://www.anthropic.com/legal/commercial-terms), [consumer](https://www.anthropic.com/legal/consumer-terms) |
| `codex` | [authentication](https://learn.chatgpt.com/docs/auth) | [services agreement](https://openai.com/policies/services-agreement/), [terms of use](https://openai.com/policies/terms-of-use/) |
| `kimi` | [Kimi Code community guidelines](https://www.kimi.com/code/docs/en/kimi-code/community-guidelines.html) | [Kimi Open Platform](https://platform.kimi.ai/docs/agreement/modeluse) |
| `opencode` | [providers](https://opencode.ai/docs/providers/): it signs in to the provider your `model:` names, so that provider's terms apply too | [OpenCode](https://opencode.ai/legal/terms-of-service) |

### What else there is to choose

Four agents are supported behind one contract (`claude_code`, `codex`, `kimi`, `opencode`) and the
choice is a value in your registry entry, not a code change — and so is **which model** each one
runs (§11). If your security team requires model traffic to stay inside your own cloud account,
that is a route setting — same binary, same build.

Everything else — a forge token, a board, a Slack workspace — is needed only for the parts of the
loop you actually turn on, and each is named at the step that needs it.

---

## 2 · Register the project

**No code yet?** A product can start on its context repository alone — §9b.

**Runs on: the WORKER** — the §0 prefix, and here is why it matters: the list of projects lives
*inside* the stack, and the laptop CLI keeps a separate list of its own. Register only on the
laptop and the factory never sees the project; nothing errors, no ticket is ever picked up, and
there is nothing to read that would tell you why. (You will also register a laptop copy further
down, for §3 — different list, different job.)

On **GitHub**, one command registers the project, creates the board with the platform's
columns, and points at the manifest step:

```bash
docker compose --env-file .env.compose exec worker \
  beeverforge project init myapp ~/code/myapp      # a path registers as itself: your own
                                                   # repository is the forge, the board is
                                                   # a file beside the registry
  # …or a clone URL, which is this stack's own door:
  beeverforge project init myapp https://github.com/<owner>/myapp.git
# <owner> = your organisation or your username — both work
# --language pt-BR  · the human-facing voices speak English unless you name another
```

**The URL is only for the first time.** This command CONVERGES: each half runs only if its
result is missing, so if one half fails — the board, typically, when a credential is not in
place yet — you fix that and re-run with the name alone:

```bash
docker compose --env-file .env.compose exec worker beeverforge project init myapp
```

It says what it skipped (`· myapp is already registered`) and does what is left.

(`project add` is the variant when you already have a board — attach it with
`--board-owner`/`--board-number`, GitHub Projects coordinates — or want no board at all: the
factory still works, you just name tickets directly. On **Azure DevOps**, register with your
`dev.azure.com` clone URL instead — it carries the organisation/project/repository, and Azure
Boards ships with the project, so there is no board to create:
[docs/setup/azure-devops.md](setup/azure-devops.md) §5 is that step.)

A project added with `project add` is added with pickup **off**: it has no box image and no forge
identity yet. Once its box is proved (`beeverforge box prove <name>`), `beeverforge act enable -p <name>`
switches pickup on; `project add --enabled` does it at once.

A repository that moved, a different board or a different CI is not a new registration:
`project add` refuses a name that is registered differently, and removing then adding drops the
project's model, language, preview policy and attached board. `beeverforge project update <name>`
changes only where the repository, tracker or CI is — `--repo-path`, `--board-owner`/`--board-number`,
`--provider`, `--ci` — in one write, keeps everything else, and says `changed: false` when it was
already so. It refuses what `project add` would refuse for the same input. It writes the registry
only; it does not move the repository, its cards or its CI definition.

**The board's columns are the platform's vocabulary**: seven on GitHub Projects
(`Backlog · TO-DO · In progress · In review · Needs Review · Needs Tech Intervention · Done` — created for
you, in that order, by the command above; *Needs Review* is optional on a board you built
yourself), five states on Azure Boards (the guide's §3 table). Already have
a board, or want to build one by hand? [docs/setup/github.md](setup/github.md) §7.

**The forge credential.** The first real ticket (§8) needs the factory to write to your
repository. On the token path, `beeverforge init` already wrote the `BEEVERFORGE_BOT_TOKEN`
row. On the App path it wrote the App trio — and on a **personal account** the board
additionally needs the classic PAT in `BEEVERFORGE_TRACKER_TOKEN`
([github.md](setup/github.md) §6): that is the token the board creation above uses. On
Azure DevOps, the PAT from the guide's §1 is the whole story — there is no App equivalent.

Registering a project does **not** release it to pick up work. It cannot: the box has not been
proven yet, and §5 is what changes that.

Close the step with the diagnostic — now it has something to diagnose:

```bash
docker compose --env-file .env.compose exec worker beeverforge doctor <project>
```

One line per check, each with its remedy — the agent credential, the forge credential and the
box proof included. It is the cheapest failure in the whole sequence; run it before anything
that costs more.

**It will say NOT ready here, and that is the correct answer.** Everything derived from
`.beeverforge/project.yaml` — `manifest`, `quality_floor`, `merge_policy`, `post_merge`,
`ci_declared` — is red because §3 has not written that file yet, and `box_proof` is red because
§5 is what proves the box. What must be green at THIS point is everything registration can
settle: docker, the harness, the agent credential, forge access and the board's columns. The
command says so when those are the only red lines, and it names the next step rather than a
generic one — it is the same command you run after §3 and after §5, and it is what tells you
when you are actually ready.

**`api_budget` may be red here too, and it is in the same category.** It reports how much of
your tracker's API quota the board reads can still spend — a safety net for the poller, which
pauses pickups before the quota runs out. Until §5 releases pickup, nothing is scanning your
board and nothing is spending it, so a quota this machine cannot read is a fact about a step you
have not reached and the command says so. It becomes a real finding once the box is proven: at
that point the poller IS reading your board, and a budget nobody can read is a safety net that
is off. (A tracker that publishes no quota at all — Jira, Azure Boards — reads green and always
will; there is nothing to pause on.)

**`box_proof` is the check that decides whether work is picked up at all**, and it asks the
poller's own question rather than a second version of it: whatever it says here is exactly what
would hold a card in the pickup column. It says the commands ran green when the proof was taken,
not that they still do: a suite that has gone red since fails in the job's gate, and
`beeverforge box prove` again is how to find out first.

---

## 3 · Your STACK: let it read the repository, then correct it

This is the step that matters on a codebase nobody documented — where the factory learns how to
**build and validate** your code, whatever the stack.

**Three different things get written for three different readers, and mixing them up is the
usual confusion.** This step is only the first:

| | what it says | who reads it | where it lives |
|---|---|---|---|
| **the manifest** — `.beeverforge/project.yaml` | how to install and validate: `setup:`, `validate:`, the base branch, the merge policy | the platform, on every ticket | your repository — **this step** |
| **the context** — requirements, glossary, invariants | what the product *is* and *promises* | the product role (§4, §9), and the builder, which is lent it read only beside the code on every run | the context repository |
| **the module map** — `.okf/repos/<repo>/modules.yaml` | where things live in the code, so an agent jumps instead of hunting | the coding agents | the context repository, beside the concepts — generated, never proposed to your repository |

The manifest is the same shape for Python, .NET, TypeScript or Terraform, because the platform
runs the commands **you** declare and reads their exit codes — it knows no stack. Roughly:

```yaml
setup:
  - "uv sync"                              # how to get a working toolchain
validate:
  test: "uv run pytest tests/unit -q"      # how to know the code is good — no default exists
  security: "bandit -r . -ll -q"
base_branch: main
merge_policy: human
```

The **module map** is not yours to write: it is parsed from the code with no model call and no
token cost, refreshed automatically after every merge, and left one merge behind rather than
ever failing a job. `knowledge_map: true` is the default the manifest above carries, so this
step is where it gets switched ON.

### The recommended path: one command, everything above, MEASURED

**Runs on: the WORKER.** The factory does the whole first-time setup itself — and instead of
proposing a manifest it merely *read*, it **proves** it: the proposed `setup:` and `validate:`
are executed inside the real box (the same container your tickets will use, streamed live)
before the proposal ever reaches you. That box is built from the same settings as a ticket's box:
the image, its pull credential, the network, the cache, the size and the variables named in
`box.env`. A credential your `setup:` needs, such as one for a private package source, reaches
both boxes only through `box.env`.

```bash
docker compose --env-file .env.compose exec worker \
  beeverforge onboard myapp --yes
```

Per repository it opens **one pull request** carrying the manifest AND the module map, with
the proof's verdict in the body — "your proposed test command ran green in the box", or
exactly what failed — plus the questions only your team can answer. It also creates-or-uses
the context repository and proposes the backfill (§4's work) in the same run. A repository
that already declares its manifest is proven as-is, and only what is missing is proposed. A
manifest it already has is never rewritten: when it declares no gate the platform's floor requires,
the onboarding says which, and you declare it, or remove the file and onboard again to have one
proposed.

**Running it again is safe, and sometimes it is exactly what you want.** An open proposal is
FOUND, never duplicated — no second pull request, no second branch — and the box is re-proven
on the way, so a proof that failed for a reason you have since fixed (a missing tool, a
credential) clears without any other command. What re-running does not do is merge: that is
the next step, and it is yours.

**What you act on is at the top of the pull request.** The verdict, the questions and the
instruction come first; what failed comes last, one line for each command, with its first failing
line and how many lines repeat it. Where the forge limits a description (Azure DevOps accepts
4,000 UTF-16 units) the explanations give way first, then the evidence, and the questions last, and
each part that gave way says how much of it is shown. The whole of it is in the onboarding's
journal, `/api/jobs/<project>/onboard/events`.

### Then YOUR step: review and merge

**The factory never merges its own proposals, and that is the design, not a limitation.** The
manifest declares what this platform will run against your repository — the install commands,
the gates it reads exit codes from, the merge policy. Somebody who knows the codebase reading
that *before it is true* is the entire reason it arrives as a pull request instead of a commit.
The same holds for the module map and for the context backfill.

So nothing further happens until you merge, and the platform says so by name: **`beeverforge
doctor <project>` reports the manifest as PROPOSED, with the pull request's link**, and keeps
reporting it until the merge lands. What to look at while reviewing:

- `validate.test` — the one field with no safe default. A command that exits 0 having tested
  nothing is worse than none at all;
- `setup:` — the proof in the PR body says whether it ran green in the box;
- the questions in the body: they are the ones nothing in the repository could answer.

**A pipeline that extends a template is read through it.** Where an Azure pipeline's steps are in a
template, onboarding reads the template, with the parameters the pipeline passes. A template in
another repository is read when the product declares that repository: one of the same run, the
context repository, or one in the `sources:` of its declaration. What the product does not declare
is never cloned. Each template that was not read is a question in the pull request, with the reason.
Steps and templates under `${{ if … }}` or `${{ each … }}` are not read, and the pull request says
so: what they run depends on a value only the pipeline has. The steps a pipeline hands to a template
are read where the pipeline writes them. A command that still holds a `$(name)` or `${{ … }}` no file
gives a value to is left out, whether the project's own files or another repository's hold it, and
the pull request says how many were. A variable that a stage or a job sets again has that value
inside it alone, and one that a group, a template of variables, a condition or a matrix may set is
taken as given no value. So is one that two places give the same template different values.

**A command is proposed as the pipeline runs it, or not at all.** Where a script sets a variable on
the lines above a command, onboarding follows those lines when they only put plain words in
variables, under `if` tests between literal values, and writes the values into the command. Anything
else there (a command substitution, a loop, a test on a run-time value) makes the field a question
that names the file and the line. The literal values of the step's `env:` are written before the
command; a value the forge fills in at run time, or one whose name says it is a secret, is not, and
the note on the field says which.

**A pipeline you switched off is not proposed as a gate.** On disk a retired workflow is
byte-identical to a living one, so reading files alone cannot tell them apart — but `onboard` has
your forge and asks it which CI definitions are disabled (GitHub workflow `state`, Azure Pipelines
`queueStatus`). A command found only in a disabled file is not written into the manifest; it
becomes a question naming the file and its state, so re-adopting it stays your decision. If
another, living pipeline offers the same command, that one is taken and the swap is stated. A
template that only disabled pipelines include counts as disabled, unless the same command is also
read in a file that still runs. Where two pipelines give one template different values, the command
is the one that the living pipeline makes.

If your forge cannot answer — a provider without the read, a credential without the scope —
nothing is demoted and every command is taken at face value, which is exactly the behaviour that
existed before. "Could not find out" is never treated as "nothing is disabled".

Correct anything wrong in the pull request itself, then merge. Re-run `doctor` after it — it is
the same command all the way through, and it is what tells you when a ticket can run.

A product that spans repositories — front and back, say — names them once:

```bash
docker compose --env-file .env.compose exec worker \
  beeverforge onboard myapp --source <owner>/web --source <owner>/api --yes
```

Each repository gets its own manifest, its own proof, its own map, its own pull request —
which is exactly how the runtime treats them (§10).

Add `--with-preview` and each repository that already declares its manifest also gets a pull
request of its own proposing how a preview of it runs; one whose manifest this run only proposed
is told the command to run once that merges — §11c.

**The command is the `onboard` row**, so a screen of your own asks for the same onboarding with
`POST /api/act/onboard` and `{"params": {"project": "myapp", "sources": ["<owner>/web"]}}`
(`with_preview`, `sandbox` and `skip_context` are the command's flags). `beeverforge onboard`
runs it in place and answers each repository's steps: read, manifest, proof, map and
pull_request, plus preview with `with_preview`. Each step is `done`, `already`, `skipped` or
`failed`, and says why. The answer also carries the context repository's outcome, and `changed`.
Everybody else, `beeverforge act onboard -p myapp` included, gets the onboarding run on the worker.
The answer comes back at once with the run's `handle`, and a second ask while it runs gets the
same handle back. Either way each step is journaled as it ends, and
`GET /api/jobs/myapp/onboard/events` reads the journal, where each event carries its run's own
mark (`run`). Run it twice and the second run finds what the first left. Every pull request is
`already` open, `changed` is false, and the answer says nothing changed. The same holds once the
context's review has merged: the backfill is proposed again only when it has something new to
say, never for a later timestamp alone. A box proof recorded for the first time is a change, even
for a repository that already declares everything. A source that is not a repository reference
this project's forge can name is refused before anything starts, and so, on the worker, is a box
it cannot prove in: the box the ask names, or the deployment's own (`BEEVERFORGE_SANDBOX`) when it
names none. A provider that refuses a repository, its preview or the context repository makes
that the failed step, with the remedy, and the rest still run. Anything else stops the run, and
the journal's last line says where. A run where a repository or a preview failed and nothing
else changed says so, and never that everything was already there.
An onboarding on the worker has six hours. One that passes them, or is cancelled, ends the proof
or the agent pass it is in, starts nothing else, and its journal's last line says what it did not
reach.

**Going on from an onboarding that stopped.** Add `--resume` to the same command:

```bash
docker compose --env-file .env.compose exec worker \
  beeverforge onboard myapp --source <owner>/web --source <owner>/api --resume --yes
```

A repository whose onboarding pull request is open is skipped and named: it is not cloned, and not
proven again. When the context's pull request is open the backfill is skipped too, so its agent
passes are not paid for twice. One whose pull request merged, or could not be asked about, is
onboarded as usual. Without `--resume` a second run proves and backfills everything again, finds
the pull requests open, and opens none twice.

**What it costs, before it starts.** Writing the context takes agent passes, and they cost money.
Without `--yes` the command names the repositories it would open a pull request on and what the
passes may cost, and starts nothing. `--yes` approves both, so a script that gives it runs as it
did: the same line is printed first, and it is kept in the run's record with who approved it. The
range comes from the backfill passes this deployment recorded for the project, or for its other
projects when it is this one's first. With none on record it says the cost is unknown, never zero.
The number of passes is the most there can be: one for each repository's documents and five for
its concepts. A repository whose manifest sets `okf_concept_budget` gets that number instead. The
run's last word says what the passes cost in total.

**How it stands, from anywhere.** An onboarding of many repositories runs for hours. From any
terminal where the factory runs, and whoever started it:

```bash
docker compose --env-file .env.compose exec worker beeverforge onboard status myapp
```

It says how long it has run, what it is doing now, each repository with the step it is at, and
what the agent passes cost so far. It starts nothing. After the run ends, or its process is
killed, it says how it ended. The last 20 are kept: give an id to read an older one,
`beeverforge onboard status myapp <id>`. A screen asks the same of the `onboard_status` row.

### The manual session — when the developers are in the room

`onboard` reads the repository; it cannot ask the person who knows it. When you have a
checkout and the people, this is the richer form of the same step — it shows every field WITH
the file and line it was read from, and lets the room correct it before anything is written:

**Runs on: your LAPTOP**, against your own checkout — the worker cannot see your filesystem,
and this session belongs in a room with the developers anyway.

```bash
beeverforge env read ~/Projects/myapp     # LAPTOP — no docker prefix, just the path
```

**Why here and not in the stack:** the manifest is YOUR repository's file. It is written into
your checkout, read in your diff, and committed by you — the worker's copy of the repository is
a disposable cache, and a file written there would be reviewed by nobody and replaced by the
next fetch.

**No checkout anywhere?** That is the normal case for a project **registered by clone URL** —
the §2 shape, where you handed the factory a URL and it clones the code itself, so there is no
checkout on your laptop for `env read` to read. For that shape, `onboard` above IS this step.
The narrower worker-side form still exists when you only want to set one field without the
box run:

```bash
docker compose --env-file .env.compose exec worker \
  beeverforge env apply myapp --yes --pr --set validate.test="<the real command>"
```

It clones the repository, proposes the manifest, and opens a **pull request** on
`beeverforge/manifest` for you to correct and merge — the same review the local path gets from
your diff, in the place a team without a laptop in the loop can actually do it. Re-running is
safe: an existing proposal is found rather than duplicated.

It writes nothing. It reports every field it could work out, **with the file and line it read it
from and how sure it is**, in three blocks:

| block | what it means for you |
|---|---|
| `PROPOSED` | read out of your repository. Check it, it is usually right |
| `INFERRED` | a guess from your CI file. *"Right, or what is the real one?"* |
| `ONLY YOUR DEVELOPERS CAN ANSWER` | nothing in the repository decides these — **this is the agenda** |

It also names what it could not read at all, and what the platform's own schema cannot express
about your stack. Those are our gaps, stated as ours.

When the room agrees, write it — same machine, same path, and then you COMMIT the file, which
is how it reaches the worker's clones:

```bash
beeverforge env apply ~/Projects/myapp --yes                          # the observed fields
beeverforge env apply ~/Projects/myapp --yes --accept validate.test   # take an inferred one as-is
beeverforge env apply ~/Projects/myapp --yes --set validate.test="<the real command>"
```

That produces `.beeverforge/project.yaml` in **your** repository. Commit it — the sandbox clones the
repository fresh, so the manifest has to be on the branch. The one field with no default is
`test`: there is no command that runs every project's tests, and a guessed one that exits 0
having tested nothing is worse than none.

A repository that holds MORE than one stack — back-end and front-end side by side — declares
`components:` with a path each; a product split ACROSS repositories registers once and routes
by card. Both shapes are first-class and neither is forced: **§10**.

### The module map — STRONGLY recommended, and it is not the backfill

Two artefacts sound alike and are not. The **backfill** (§4) is prose about what the product
IS — written once, reviewed by humans, read by the product role. The **module map**
(`.okf/repos/<repo>/modules.yaml`, in the context repository) is an index of where things
LIVE in the code — parsed
deterministically, zero model calls, zero token cost, refreshed after every merge — and it is
what lets a coding agent jump to the right module instead of spending its first minutes (and
your tokens) hunting. Every project should have one before its first real ticket; without it
the first ticket still works, it just pays an exploring tax the map exists to remove.

If you ran `onboard`, the map is already published in the context repository, beside the
concepts, and nothing has to be merged for it — the source repository is never written to (D-2).
Otherwise, one command, in the form matching how the project is registered:

```bash
# registered by a local path — writes into the checkout; commit it like any file:
beeverforge knowledge build myapp

# registered by clone URL — the factory's own clone is disposable, so publish it
# to the repository's knowledge branch, where jobs actually read it:
docker compose --env-file .env.compose exec worker \
  beeverforge knowledge build myapp --publish
```

From then on it maintains itself: every merge refreshes it, and a refresh that fails leaves
the map one merge behind rather than ever failing a job.

---

## 4 · Your CONTEXT: create it or reuse it — the backfill

§3 settled how to *build* the project. This step is where the factory learns what the product
**IS** — its vocabulary, its entry points, the rules it enforces, the questions only somebody
who worked there can answer. Two halves: WHERE that knowledge lives, and the **backfill** that
writes the first version of it from your code.

**If you ran `onboard` (§3), this step already happened on the worker**: it used the context
repository you declared or created one (both cases below), ran the backfill there, and opened
a pull request carrying the declaration and the documents — the PR body says which backfill
mode ran and why. (A context repository born EMPTY — typically one just created — gets them
as its **first commit on the base branch** instead: no pull request can target a base with no
commits, and the command says so in those words.) Review and merge it, then read on only for what the documents mean and the
`docs:` wiring at the end of this section. The rest of this section is the LAPTOP form of the
same work, for when you want the room in the loop:

**Runs on: your LAPTOP** — `--ask` runs the coding agent on this machine (it needs the harness
CLI on PATH, beside your checkout).

**First, the place. Two cases:**

- **You already keep a documentation / context repository** — it is USED, not replaced.
  Declare it (**runs on: the WORKER**):

  ```bash
  docker compose --env-file .env.compose exec worker \
    beeverforge product declare myapp <owner>/docs-repo
  ```

  From then on `onboard` (or §9's `beeverforge product init myapp --write`) clones it, reads
  what is there, and proposes the declaration as a pull request on it. On Azure DevOps it may
  live in a different project of the same organisation — qualify it
  (`SharedDocs/product-context`) and every step follows the qualifier.
- **You do not** — `onboard` (§3) creates it for you, in your own organisation, and records it;
  `beeverforge product init myapp --create-context --write` is the same act on its own. One
  command, GitHub or Azure Repos.
- **You do not, AND your company does not let a bot create repositories** — the normal
  enterprise shape, and it is fully supported: create it however your company does (the portal,
  your provisioning process), then declare it with the command above. When the factory's
  credential is refused, that is exactly what it tells you to do — the provider's own refusal
  stays visible as the diagnosis, and the way forward is named. Nothing else about the
  onboarding changes.

**Declared is not the same as reachable, so `declare` reads it back** — with both credentials
that will ever open it (the onboarding one and the product role's own, which on some GitHub
setups are different). A name with a typo, an Azure qualifier pointing at the wrong project, or
a repository outside a GitHub App installation's selection all record perfectly and then go
silent hours later. The command says so while you are still watching, and the declaration
stands — fix the access, nothing needs re-declaring.

**Design records live in the context repository from the first day.** When the project has a
context repository — one you declared, or the one `project init` and `onboard` create — the
manifest they write says `docs: records: context` and declares no records folder in the code
repository, and the context repository gets its `design-records/` folder (`project init` seeds it;
`onboard` proposes it in the context's pull request). A card that asks for a design record is then
delivered there, numbered after the last one. A project WITHOUT a context repository keeps
`docs.constraints: docs/adr/**` in its manifest, and the output says so in one line. A project that
began earlier, with its records in the code repository, moves them with `beeverforge records move`;
`beeverforge records where` lists, for every project, where they are now and which dry run to read
— or, for a move half done, the card that finishes it.

A deployment normally has BOTH kinds of project at once; the difference is one flag, and the
command says whether it created a repository or found one. Until §9, writing the backfill into
any local folder is fine for reading it.

**And then the one line the platform will NOT write for you.** The declaration goes both ways:
the context repository lists the code it serves (`sources:`, proposed for you in that pull
request), and each SOURCE repository says where its requirements live. That second half is one
top-level line in the source repo's own `.beeverforge/project.yaml`:

```yaml
docs_repo: <owner>/<product>-context      # top level, beside `setup:` and `validate:`
```

Commit it on the base branch — the factory reads the repository, not your laptop, so any route
that lands it there is fine. It is deliberately yours rather than proposed with the rest: a
source repository that could point itself at any documentation repository is a client-isolation
breach, so the platform refuses to write the pointer that redirects it. `beeverforge onboard`
prints this as a named todo with the exact value; until it is committed the module still works
for your deployment, and anyone else cloning the repository has no way to find its requirements.

**Then, the backfill:**

```bash
beeverforge env context ~/Projects/myapp                       # deterministic, spends nothing
beeverforge env context ~/Projects/myapp --ask                 # + ONE read-only agent pass
beeverforge env context ~/Projects/myapp --write ~/ctx --yes   # write the documents
```

It produces five documents — a survey, an architecture overview, a glossary, the invariants,
and the open questions (named in the project's language — with `--language pt-BR`,
`docs/levantamento.md`,
`docs/arquitetura/visao-geral.md`, `docs/glossario.md`, `docs/invariantes.md`,
`docs/perguntas-abertas.md`; an English layout is adopted automatically when the target
directory already uses one). With `--ask`, every sentence the agent produces must carry a
`file:line` that is **checked against your filesystem before it is allowed to exist** — a claim
whose citation does not resolve is demoted into a question carrying both, so you can tell a
wrong belief from a mistyped path.

**It also reads your repository's own history**, and that is a separate input from the code: which
files the last year of work actually landed on, how many people touched each, and which work items
are named in those commits. It reaches the survey and the agent's evidence as *"where the work
actually lands"*, and the **module table is ordered by how much each module changes** rather than by
how big it is — on a long-lived codebase the biggest module is routinely the one nobody has opened
in years, and that table is capped, so its order decides which modules you ever see. Which ordering
is in force is printed above it.

Crossing the two gives you the section worth reading first: **areas that change and that no test
names**. Both halves were always in the survey and nothing joined them, so the most-changed
undefended part of a codebase read exactly like its quietest. Naming is not covering — this says
nobody could find those tests by looking, not that the code is unexercised — and the section says so
itself.

Reading a log needs more than one commit, so `beeverforge onboard` clones for history on purpose.
**A checkout that cannot answer says so by name** rather than reporting a repository that never
changes — point `env context` at a shallow clone and it prints exactly that, with the rest of the
survey unaffected.

Three facts about `--write`, so it never surprises you: it writes into a plain directory
(point it at a **checkout of the context repository** — it does not clone, create or verify
one); it **never commits or pushes** — reviewing the diff and pushing is deliberately yours;
and it **never overwrites** — an existing document is kept, so re-running refreshes nothing.

**The sentence that saves you an afternoon:** the context repository feeds the **product
role** (§9) — requirements, glossary, domain facts. The **coding agents** read only what your
SOURCE repository's manifest points them at: `docs.constraints` (ADRs — inlined newest first under the prompt budget, the rest named),
`docs.architecture`, `docs.guidelines`. If you want the executor to see the backfill's
invariants or overview, commit them (or a copy) in the source repo and name them there —
`.beeverforge/project.yaml`:

```yaml
docs:
  constraints: docs/adr/**
  architecture: docs/arquitetura/**
  guidelines: [docs/invariantes.md]
```

---

## 5 · Prove the box — and watch it

Nothing is picked up until the box is proven. The box is your image, your dependencies, your
gates. **Runs on: the WORKER** for the compose deployment (its Docker, its volumes):

```bash
beeverforge box prove myapp
```

It resolves the image to a digest, checks the agent toolbox can execute inside it, then runs your
own `setup:` and your own `validate:` against untouched `main` — **streaming each line as it
happens**. Green means *your tests passed inside the factory*. No agent is given work. The harness
is **asked one real question** inside the box, one word on the planner model tier, stopped after
two minutes: a few tokens, recorded as spend, for the one fact nothing else here can see. The
credential can be present in the box and still be refused by the harness that runs there, and
then the first card dies on its first pass. A refused credential fails the proof with the
harness's own words; a rate limit, a vendor or network failure, or no answer in time is a warning
and leaves the proof standing.

The passes that judge — the one that sizes a card first — run the **worker's own** copy of the
harness, not the box's, and the two are updated apart. So the proof asks that copy the same word and
names its path and version (`judging harness`). It is a warning when it does not answer, never a
failure: your box is fine, and the cards would go unsized.

**The command is the `box_prove` row**, so a screen of your own asks for the same proof with
`POST /api/act/box_prove` and `{"params": {"project": "myapp"}}` (`repo`, `image` and `sandbox`
are the command's flags). `beeverforge box prove` proves in place and answers the proof document:
what passed, what failed, and each finding by its name. Everybody else — the panel's API, and
`beeverforge act box_prove -p myapp` too, which may be a laptop whose proof no worker would read —
gets the proof run on the worker, and the answer comes back at once with the running proof's
`handle`. A second ask while that proof runs gets the same handle back. `beeverforge doctor myapp`'s
`box_proof` line says what the proof found once it ends. A `ref` is measured and never recorded, so
it is `beeverforge box prove`'s only: anywhere else it is refused before anything starts.

**It also says what only your forge runs.** The proof reads the pipelines a pull request runs and
names each step that none of your gates runs, because a card meets those after its review, with the
pull request already open. Add the ones a box can run to `validate:` (a dependency audit, a secret
scan) and declare the others under `forge_only:` with their reason. Until each is one or the other
the command and the certificate warn, and **your cards keep running**: the proof stands, and both
answer as the proof does. A gate that only names what it runs (`make
lint`, a package script, a script of yours) is read through, and one that cannot be is named as
what may run the step. A step it could not read, a task or a template in another repository, is said
as not read. It also lists the packages your image already carries when your `setup:` installs into
its Python; `setup_environment: clean` starts `setup:` from none.

**On the one-machine door there is no image**, so the proof pins what there is instead: your own
`setup:` and `validate:` run in a worktree box, the harness's version is recorded the way a
toolchain is, and the harness is asked the same one question. There the credential is the login
on the machine: a variable check cannot see a login and `claude --version` answers without one, so
a signed-out agent used to prove the box and then die on the first card's first pass, with the
pass already paid for.

**If you ran `onboard`, each repository was already proven** — that is the verdict in each
pull request's body — and the proof was saved, so a green onboard means this step is done.
Note the freshness contract below still applies: if the reviewer edits `setup:`/`validate:`
before merging, the commands' hash changes and the proof expires with it — re-prove after
merging in that case.

The result is a fact with a lifetime, not a checkbox: it expires when the world it was taken
against moves — your `setup:` or `validate:` change, the harness toolbox changes, or the box image
changes **in a way your commands can feel**. `beeverforge box status myapp` says what changed, and
the panel carries the same verdict beside every project.

**An expired proof is proven again by the worker.** When the hold is an *expiry* — a proof that
passed, against a world that has since moved — the worker starts one `box_prove` itself (the same
row as above, so the same single flight and the same proof lock), once per hold reason, and only
when the floor has a free job slot; it holds that slot while it runs, so a box sized for N lanes
never runs a proof beside N jobs. When the proof passes, the next tick clears the hold, picks cards
up, and tells the channel once that the box was proven again and why. When it fails, pickup stays
held and the hold's sentence becomes the proof's own failure with its remedy; the worker does not
prove that reason again, so run `beeverforge box prove myapp` once you have fixed it. A box that
was *never* proven, or whose last proof *failed*, is never proven by the worker. To keep the proof
by hand as before, set `BEEVERFORGE_BOX_REPROVE=off` (`0`, `false` and `no` say the same) on the
worker; unset, it is on.

> **Updating the platform does NOT expire your proof, and that is worth knowing before you update
> often.** A local install builds its own box image, so every `up -d --build` gives it a new
> content id — including builds that carry nothing but a newer version of BeeverForge. What your
> commands actually depend on is the TOOLCHAIN, so the image writes it down and the proof records
> it: python, node, git, gh, uv and the OS. Same toolchain after a rebuild → the proof stands, no
> hold, no re-prove. `box status` prints exactly what it is pinned to:
>
> ```
> podbeam: proven at 2026-08-15T20:56 on beeverforge-python:sandbox (sha256:3a3e990bff79…)
>   toolchain os="debian 13" · python=Python 3.12.14 · node=v20.19.2 · git=git version 2.47.3 …
>   a rebuild that leaves these unchanged does NOT expire this proof
> ```
>
> A box image that carries no such line — your own toolbox image, for instance — has only its
> digest to compare, so any rebuild of it does expire the proof. `box status` says which case you
> are in.

### When the proof fails on a command you need to CHANGE

This is a normal step, not a detour — the first proof is often what shows a declared command
does not fit the box (the pilot's first: an install read from a CI job that runs in a
subdirectory, proposed at the root). **The manifest is your file, in your repository**: edit
`.beeverforge/project.yaml`, commit to the base branch, and re-run the proof — it notices the
new commands by their hash and runs against them; nothing else needs re-declaring. When
choosing replacements, take lines your own CI already runs (that is where the proposal read
them from) rather than inventing new ones. The review ceremony is available when you want it —
`beeverforge env apply <name> --yes --pr --set validate.test="…"` proposes the change as a
pull request instead — but a manifest already merged is yours to edit directly.

**One proof per repository.** A product that spans repositories (§10) proves each on its own
manifest — the default repository with the bare command above, every other one by name:

```bash
beeverforge box prove myapp --repo <owner>/web
beeverforge box status myapp --repo <owner>/web
```

A card on a repository whose box was never proven is **held, by name**, while cards on proven
repositories keep flowing — the hold message is exactly the command above.

---

## 6 · One verdict before anybody waits on it

**Runs on: the WORKER.**

```bash
beeverforge env check myapp
```

One composed verdict — Docker, the agent's credential, the manifest, forge access, board columns, the quality floor,
the role prompts, the auth route — composed into a single answer, and it tells you **where it was
measured**: a laptop is not the machine that runs your tickets, and a credential can differ there.

Exit code 0 only when pickup is genuinely unblocked.

```bash
beeverforge env check myapp --restore      # also runs your `setup:` in the box, now
```

The box proof says how your `setup:` went on the day it was taken, and a package feed can stop
answering after that. With `--restore` the check runs it again, in the same box a job gets, and
names a NuGet feed it could not read, or one that refused the box. It takes as long as your install
does, records nothing, and hands the box nothing it does not already have. Without it, a failed
proof's first reason is in the report.

---

## 7 · The rehearsal

**Runs on: the WORKER.** The first round is about the **environment**, not about a ticket:

```bash
beeverforge env rehearse myapp             # prints what it would cost, runs nothing
beeverforge env rehearse myapp --yes       # the whole loop, for real
```

A box, an agent pass, a diff, your own gates and an independent reviewer — on a synthetic ticket
the platform owns, in a throwaway clone with every git remote removed. It touches no tracker, no
branch, no pull request and no board. When it fails it tells you **where a real ticket would have
died**.

If your test suite must not run on this machine (a fifteen-year-old suite that talks to a shared
database will truncate that database), say so and the round still runs:

```bash
beeverforge env rehearse myapp --yes --no-gates
```

---

## 8 · The first real ticket

Write an issue with an **objective** and **acceptance criteria** — a ticket with neither is
refused by the spec gate before an agent is paid, and it says so on the card. Headings are
matched by meaning, English or Portuguese (`## Objetivo`, `## Critérios de aceite` work), at level
2 only (Heading 2 in Jira's or Azure's editor), and a refusal names the headings it DID find, the
ones at another level included:

```markdown
## Objective
Users can export their report as CSV.

## Acceptance criteria
- a `GET /reports/{id}/export` endpoint returns text/csv
- the export respects the report's current filters
```

Move it to the pickup column: **`TO-DO`** on the platform's GitHub board, **`To Do`** on Azure
Boards (each vendor's own spelling; `columns:` in the registry if yours differ).

The poller takes it from there. Watch it in the panel: spec → box → code → your gates → pull
request → an independent review by a *second* agent that never saw the author's reasoning.

`merge_policy: human` opens the pull request and waits. `auto` merges when the gates are green
and no high-risk component was touched; the independent review blocks an auto-merge only if you
set `review_mode: blocking` — by default it is **advisory** and lands as a comment on the
PR. Production promotion always requires a human action.

---

## 9 · The product role, when you bring a product owner

Everything above is the ENGINEERING loop. The product role — requirements written in a context
repository, a surface at `/product/<name>` on the panel for the person who owns WHAT gets built —
is switched on separately, and its whole chain (context repo, `beeverforge product init`,
per-person product tokens, who may accept and release) is one page:
[docs/reference/product-role.md](reference/product-role.md).

Two honest notes from the live runs: `product init --create-context --write` creates the repo,
records it in the registry and opens the PR — the **source repo's** `docs_repo:` pointer is
printed as a todo, not written, so that one line is yours to commit. And a legacy corpus of
existing requirements is adopted with `beeverforge product baseline` — everything it writes
arrives as `observed`, and a human flipping entries to `accepted` **is** the deliverable, not a
formality.

---

## 9b · A product that starts before its code

A product whose requirements and design come first — written with its product owner, imported, or
brought in by any client — has no code repository yet, and does not need one to start. Do not
create an empty repository so a command has something to point at: register the product on its
**context repository** alone.

```bash
beeverforge product start myapp <owner>/myapp-context      # GitHub
beeverforge product start myapp https://dev.azure.com/<org>/<project>/_git/myapp-context
beeverforge product start myapp myapp-context              # one machine: created if missing
```

It registers the project with no code repository, reads the context back with every credential
that will open it, and says whether the product role is on. It is an action row
(`product_start`), so a front end of your own reaches it at `POST /api/act/product_start`; run
again, it finds the product it started rather than refusing it.

**Where the context comes from — three ways, one command:**

- **Created.** On one machine `product start` creates it, as `project init` does there: it is a
  directory the installation owns, seeded with `.beeverforge/product.yaml` naming the product and
  `sources: []`. On a hosted forge it is your organisation's to create — the portal, your
  provisioning process — and then started on; `product start` never creates a repository in an
  organisation from a name it was handed. The product's first CODE repository is created by
  `product first-source --create`, below.
- **Reused.** A context repository that already exists — written before the factory, with its own
  structure — is started on as it is, and nothing in it is replaced. When it does not declare the
  product yet, `product start` says so, and `beeverforge product init myapp --write` proposes the
  declaration (with `sources: []`) as a pull request on it.
- **Brought in.** Requirements imported or written by another tool or client land in a context
  repository that tool fills; started on, it is read like any other. `sources: []` is a product
  that has not started, not an error.

**A context that already lists sources is a product that has started.** A project with no code
can vouch for nothing in it, so the product role stays off for it, saying why, until its first
source is one of the listed repositories. A GitHub context counts as the project's organisation
while it has no code: on a deployment of one organisation, `product start` refuses a context in
another, as `project add` refuses code there.

**What works, and what waits.** The product owner's conversation, writing and accepting
requirements, the documents, decisions and facts — everything that lives in the context — work at
once. Breaking a requirement into cards **waits for a source**: an acceptance records the promise
and says, in the project's language, that its tasks wait for the code. Everything else that needs
code refuses the project by name with the one way through — every action row that needs it
(reason `no_code_yet`), pickup (the poller leaves it off its list), `onboard`, `box prove`, `run`,
`poll` and `project init` — and `beeverforge doctor myapp` says it once, as its `code` line, instead of a
red line per reader of the code. The readiness check (`beeverforge env check myapp`, the
`env_check` row) answers too: NOT ready, held on that same line.

**The first source.** When the code repository exists — made by hand, or by any scaffold — one
act gives it to the product, on the forge its context is on:

```bash
beeverforge product first-source myapp https://github.com/<owner>/myapp.git
```

It asks the registry first (a code repository is given once, and one deployment is one GitHub
organisation), then adds the repository to `sources:` in the context, then records it in the
registry — in that order, so a refusal comes before anything is pushed and an interrupted run is
finished by running it again. A scaffold that already listed it is found, not written twice. A
context that lists **other** repositories and not this one is refused, with nothing written: a
repository joins a product that has sources by its context listing it, so list it there first
(or start the product on a context of its own).

When the code repository does **not** exist yet, `--create --dry-run` returns the plan — which
repository, where, and from what — and makes nothing; `--create --yes` makes it in the product's
forge organisation — empty, or from the template named with `--template` — and carries the
person's yes, as `--create-context` does for the context. Without `--yes` the creation is refused
with the plan and nothing is made:

```bash
beeverforge product first-source myapp myapp --create --dry-run
beeverforge product first-source myapp myapp --create --yes
beeverforge product first-source myapp myapp --create --yes --template acme/service-template
```

What the repository is to hold — its language, framework and build — is read from a document in
the product's context when one says so, and is shown in the plan the dry run returns (`data.plan`;
`data.holds` names each value and where it came from). Nothing is guessed: with no such document
the person names them with `--language`, `--framework` and `--build`. Onboarding then runs on the
new repository — its manifest, its box proof on this deployment, its module map — and the
`context` is left as it is. **Breaking a requirement into cards waits until its box is proven**,
and until then the product owner is told which onboarding step is missing (the manifest or the box
proof). A second run finds the repository and says so without creating it twice; a credential that
cannot create a repository in that organisation is refused by name. Both this and `product start`
are action rows (`product_start`, `product_first_source`), the same on `POST /api/act/{name}`.

Breaking a requirement into cards then needs no other step, and every
acceptance files its own. The answer names the requirements accepted while the product waited;
each is one `beeverforge product break-down myapp <number> --yes` away, asked by its product
owner. A board is attached as for any project (`beeverforge project init myapp`).

---

## 10 · Your SHAPE: one repo, many repos — nothing is forced

Back-end and front-end, with e2e that needs both? Both shapes below are first-class today;
pick the one your team already lives in.

**Monorepo** — one repository, `components:` with a path each. Diffs map back to components,
each can carry its own gates and `risk:` level, and a `risk: high` component stays human-gated
even on `merge_policy: auto`. Your e2e is simply a `validate:` command — everything is in one
checkout:

```yaml
components:
  api: { path: api/,  stack: python }
  web: { path: web/,  stack: node }
  infra: { path: terraform/, stack: terraform, risk: high }
```

A component's `stack` brings the gates that ship for it: `python`, `node`, `terraform`, `dotnet`
(and `security-oss`). They run at the repository's root, and a gate the component or the repository
declares wins over the one that ships. **`dotnet`** restores, builds, runs the tests and checks the
format (`dotnet format --verify-no-changes`). Its tests leave out the categories `Integration`,
`E2E`, `EndToEnd` and `External`, which need what the box does not have, and an older target runs on
the next newer runtime the box carries. Declare the gate yourself when:

- the solution is not at the root. `onboard` proposes the gates with the path of each area's own
  solution, or of the one that holds its projects, and asks when it cannot tell which. A `dotnet`
  command your pipeline already runs for the area stays the gate; another stack's does not stand
  for it;
- a project targets the .NET Framework (`net48`), which does not run on Linux: pass `--framework`;
- the tests run on Microsoft.Testing.Platform, whose filter is written another way.

**Multi-repo, one product** — register ONCE (the "main" repository is the default) and put all
the repos' cards on the same board. **The card carries its repository**: on GitHub Projects a
card IS an issue in a repo, and the factory follows it — clone, box, branch, PR, CI watch, all
against the card's repo (on Azure Boards the card's **Area Path** names the repo — leaf name by
default, or the `areas:` map in the guide's §7). On the platform's own board the card keeps its
number and the board keeps its repository beside it; the repository has to be one the context
repo's `sources:` list names, spelled as it is there, and the card's branch is
`beeverforge/<project>--<number>` so that two boards never meet on one. Each repository carries
its own manifest, so each declares its own gates. Tickets named directly are qualified the same
way: `owner/web#123` (on the platform's own board, by the number). The product's membership is
declared once, in the context repo's `sources:` list (§9's `product init` infers it; add
`--source` for the rest).

The whole first-time setup for this shape is the §3 command with the repositories named:

```bash
docker compose --env-file .env.compose exec worker \
  beeverforge onboard myapp --source <owner>/web --source <owner>/api --yes
```

— one registration, one board, one context repository; per repository its own manifest, its
own box proof, its own module map, its own pull request. The proof gate is per repository too:
a card on a repo whose box was never proven is held by name (§5's `--repo` command is the
remedy) while every proven repo's cards keep flowing — front never waits on back's paperwork.

**e2e that needs BOTH repos** — the supported shape is an **e2e-labelled ticket**:
the factory does not implement it; it dispatches YOUR OWN e2e workflow (which may check out as
many repositories as it likes), watches the run, and reports pass/fail on the card. Declare
`e2e_label:` and `e2e_workflow:` in the manifest.

**Named limits, so you plan around them instead of discovering them:** merge ORDERING between
repositories does not exist — nothing stops a front-end card merging before the API it depends
on — it is designed and not built, so sequence dependent cards yourself with Backlog vs
TO-DO.
The one-job-at-a-time floor is **deployment-wide** (`BEEVERFORGE_MAX_CONCURRENT_JOBS`, default
1), which incidentally serializes across repos today. Promotion chains (`promote:`) are per
repository.

---

## 11 · Your AGENTS: the prompts, the guidelines, the models

You already tune agents — here is exactly where this factory's live:

**Every job, every project** reads `beeverforge/org_defaults/engineering.md` and `tdd.md` —
the deployment's engineering standards, injected into the coding agent's context ahead of the
project's own. Edit them and every job inherits it.

**Each role's prompt** is a file in `beeverforge/org_defaults/roles/`; the product role and the tech
lead's sessions read `beeverforge/roles/instructions/`. (The independent REVIEWER deliberately has no
file here — its instructions live in the reviewer adapter, so a deployment cannot soften the
one voice that judges the work.)

> **The compose trap, same as §0's:** these files are **baked into the worker image**. Editing
> them changes nothing until `docker compose --env-file .env.compose --profile build up -d --build` rebuilds it
> — an edit that "did nothing" is a rebuild you skipped.

**Per project, additively**: the manifest's `docs.guidelines` (and per-component `guidelines:`)
append YOUR rules after the deployment's — a project can add, never silently remove, the
baseline. Each file is truncated at 8,000 characters, and all of them share one prompt budget
with the card and the plan (`BEEVERFORGE_PROMPT_BUDGET`, 160,000 bytes unless you set another
number, or `off`). The project's own guidelines are kept first. Every file left out or cut is
named by path in the prompt, under *Declared and not inlined here*, and `beeverforge doctor`'s
`documents` line says how many a blank card keeps. A named guideline missing from the
checkout, or a `docs.constraints`/`docs.architecture` glob matching nothing, logs one warning
and the agent runs without it — worth grepping the worker's log for `docs.` after a rename.

**The model each role runs** is a registry value with a CLI — no YAML editing inside the
worker:

```bash
docker compose --env-file .env.compose exec worker \
  beeverforge project set-model myapp claude-fable-5                    # every role
docker compose --env-file .env.compose exec worker \
  beeverforge project set-model myapp gpt-5 --role executor             # per role
```

(Also `project add --model` at registration.) The string is the harness's own — a Bedrock
inference profile ARN is a legitimate value — and takes effect on the next job; the registry is
read per run.

**The box and the forge have their own verbs too, so no registry file is ever edited by hand:**

```bash
beeverforge project set-box-image myapp ghcr.io/acme/box:1.2
beeverforge project set-box-options myapp network=beeverforge-egress cpus=4 env=ACME_SCANNER_TOKEN
beeverforge project set-forge-options myapp token_env=ACME_FORGE_TOKEN
beeverforge project add myapp https://github.com/acme/myapp.git \
  --option forge.token_env=ACME_FORGE_TOKEN --option box.cpus=4            # one command at registration
```

The three option verbs (`set-box-options`, `set-forge-options` and `set-tracker-options`) accept
`--dry-run` to print the old and new value of every option they would change and write nothing;
on Azure DevOps the forge and tracker also take `identity=workload` and `identity_client_id`
([the Azure guide](setup/azure-devops.md)). A value of `null` clears an option
(`token_env=null` switches an axis's credential without an edit). `project show myapp` reads back
what the registry holds, and `beeverforge doctor myapp` names any option the model does not know
and where each option in effect comes from.

**The command asks your harness about the name, and answers in one of three ways.** It never
refuses: what you type is passed through verbatim, because the platform cannot know your route.

| what you see | what it means |
|---|---|
| nothing after the `✓` | the harness read the name and did not object |
| `⚠ the harness does not recognise …` | **a warning, not a verdict.** A typo looks exactly like a Bedrock inference-profile ARN or a gateway alias from here — both are names the harness's own catalogue has never heard of. Nothing is blocked |
| `· the model was not checked …` | it could not be asked (no CLI on this machine, a harness that has no such capability — `codex`, `kimi` and `opencode` do not — or one that would not start). **Not the same as approval**, which is why it is said out loud |

The authority is the first job either way: a model your harness will not run fails the ticket
naming that model and this command, rather than looking like an agent that produced nothing. One precedence warning: the `BEEVERFORGE_*_MODEL` environment variables **beat**
the registry for the whole worker — a stale one in `.env.compose` silently overrides every
per-project choice.

---

## 11b · WHO MERGES: the decision is yours, the execution is the factory's

The default is `merge_policy: human` — every pull request waits for you. That is right for a
pilot and wrong for most teams after it, so the policy is one line in
`.beeverforge/project.yaml`:

```yaml
merge_policy: auto      # "human" (default) | "auto"
```

**`auto` is not "merge whatever comes out."** It lands a PR only when ALL of these hold, and each
is a line of code in `orchestrator/merge_policy.py` rather than an intention:

| the condition | what it stops |
|---|---|
| every gate passed | your own `test`, `lint`, `types`, `security` — a red gate is never merged |
| the review did not reject | only when `review_mode: blocking`; an `advisory` review informs and does not block |
| no HARD suppression survived | a `noqa` / `type: ignore` / `nosec` the repair loop could not remove always goes to a human — silencing a real error never merges itself |
| a coverage pragma was VETTED | `pragma: no cover` may pass, but only if an independent review looked at it; with no reviewer, any surviving suppression stays human-gated |
| nothing high-risk was touched | a component declared `risk: high` always waits for a person, whatever the policy says |

So the useful shape is usually not all-or-nothing: leave `merge_policy: auto` and mark the areas
you want your eyes on — authentication, billing, migrations — as `risk: high` in `components:`.

**With `merge_policy: auto`, a change the factory corrected after its review is read again, and goes in with nobody.** The factory repairs a red build, mends a conflict with the base, or settles a criterion the review found not met. Then a new automatic review reads exactly the commit the correction left. If it approves it, that commit goes in and nobody is asked; what is pushed after it does not. Nothing is armed: once the checks your base requires are green, the factory asks the forge to merge the commit that was read, and the forge refuses any other. There is no setting for this.

**A change somebody asks for at the merge is the factory's work too.** When a person, or the Tech Lead's session, asks in words for one more change on a card that waits at its merge, the factory makes it, and the same new review reads all of it again, told what was asked. If it approves it, it goes in and nobody is asked. A pass on the comments left on the pull request is not this: the review is not told what the comments asked, so that merge stays a person's. The same holds when a change asked for in words was also handed comments that somebody left open on the pull request: with none open, which is the usual case, it goes in by itself.

A person is still asked for what is theirs: high risk, a protected file, a check or a test the correction loosened, a suppression it added, a criterion somebody verifies by hand, a push by somebody else, a change they asked for that was not made, and a card whose merge they decided at its gate themselves (a Merge they gave, a review they asked for, an answer they took back). The card says which, once.

**It stays as it was where it cannot be done:** a base that requires no build, a forge that cannot merge a commit it is told, a branch with a merge queue, a base that requires the branch to be up to date (the forge refuses a commit otherwise), a credential that may not read the base's rules, or a run nobody follows. There the merge is armed on the forge, which takes what the branch holds, and after a correction a person merges. `beeverforge doctor` says on its `merge_gates` line which of the two a project gets and what to change to get the first (for example, make the project's build required on the base). With `merge_policy: human` a person merges, as always.

**A card that waited for a red main line is read again.** When the product's main line is red for something that is not the card's, the card waits, and a merge the factory had armed is withdrawn when the wait begins. When the line is green again the card takes it in, its tests are counted again against the line as it is then, and a new automatic review reads the commit the card held. If it approves it (with or without findings; a rejection never goes in), the factory asks the forge for exactly that commit, once its checks pass. A commit somebody else pushed meanwhile is a person's, even if a later review approves it. Where the commit that was read cannot be merged (above), a person merges, whatever the review said; who asked for the card and the operators are told once, with what the review said.

A card whose repository cannot be named, or a project without a reviewer, is a person's merge too.

**A correction that switches a test off is always a person's.** When a correction the factory made adds one of the lines below to a test file, the merge is left to a person and the card says which line, in the project's language. This list is a help, not the rule: the new review's own reading of the whole change is the rule, and it also reads what no row names.

| Spelling added | What a person reads (en) | O que a pessoa lê (pt-BR) |
|---|---|---|
| `pytest.skip(` | a correction switched off the test: it skips it with `pytest.skip(` | a correção desligou o teste: mandou pular com `pytest.skip(` |
| `@pytest.mark.skip` | a correction switched off the test: it marked it `@pytest.mark.skip` | a correção desligou o teste: marcou com `@pytest.mark.skip` |
| `@pytest.mark.skipif` | a correction switched off the test: it marked it `@pytest.mark.skipif` | a correção desligou o teste: marcou com `@pytest.mark.skipif` |
| `@pytest.mark.xfail` | a correction switched off the test: it made a failure of it expected (`xfail`) | a correção desligou o teste: tornou a falha dele esperada (`xfail`) |
| `pytestmark = pytest.mark.skip…` | a correction switched off every test of the file with `pytestmark = pytest.mark.skip…` | a correção desligou todos os testes do arquivo com `pytestmark = pytest.mark.skip…` |
| `pytest.importorskip(` | a correction switched off the test: `pytest.importorskip(` skips it when a module is missing | a correção desligou o teste: `pytest.importorskip(` pula quando falta um módulo |
| `raise SkipTest` | a correction switched off the test: it raises `SkipTest` | a correção desligou o teste: levanta `SkipTest` |
| `unittest.skip` | a correction switched off the test: it marked it `unittest.skip` | a correção desligou o teste: marcou com `unittest.skip` |
| `self.skipTest(` | a correction switched off the test: it calls `self.skipTest(` | a correção desligou o teste: chama `self.skipTest(` |
| `return` | a correction switched off the test: it added a bare `return`, so the test ends before it checks anything | a correção desligou o teste: acrescentou um `return` solto, e o teste termina antes de verificar qualquer coisa |
| `[Ignore…]` | a correction switched off the test: it marked it `[Ignore…]` | a correção desligou o teste: marcou com `[Ignore…]` |
| `[Fact(Skip = …)]` | a correction switched off the test: it gave `[Fact(Skip = …)]` | a correção desligou o teste: colocou `[Fact(Skip = …)]` |
| `[Theory(Skip = …)]` | a correction switched off the test: it gave `[Theory(Skip = …)]` | a correção desligou o teste: colocou `[Theory(Skip = …)]` |
| `Assert.Inconclusive(` | a correction switched off the test: `Assert.Inconclusive(` ends it without a verdict | a correção desligou o teste: `Assert.Inconclusive(` o encerra sem veredito |
| `Assert.Ignore(` | a correction switched off the test: it calls `Assert.Ignore(` | a correção desligou o teste: chama `Assert.Ignore(` |
| `Skip.If(` | a correction switched off the test: it calls `Skip.If(` | a correção desligou o teste: chama `Skip.If(` |
| `it.skip(` | a correction switched off the test: it wrote `it.skip(` | a correção desligou o teste: escreveu `it.skip(` |
| `test.skip(` | a correction switched off the test: it wrote `test.skip(` | a correção desligou o teste: escreveu `test.skip(` |
| `describe.skip(` | a correction switched off a group of tests: it wrote `describe.skip(` | a correção desligou um grupo de testes: escreveu `describe.skip(` |
| `xit(` | a correction switched off the test: it wrote `xit(` | a correção desligou o teste: escreveu `xit(` |
| `xdescribe(` | a correction switched off a group of tests: it wrote `xdescribe(` | a correção desligou um grupo de testes: escreveu `xdescribe(` |
| `test.todo(` | a correction switched off the test: it turned it into `test.todo(` | a correção desligou o teste: transformou em `test.todo(` |
| assertion removed or commented out | a correction took an assertion out of the test, or turned it into a comment | a correção tirou uma verificação do teste, ou a transformou em comentário |

A word inside a string or a comment is not a spelling, and a bare `return` is read only in a test file that was there before the correction.

**And with `human`, saying so counts.** The panel's attention bar carries `Merge`, `Adjust…` and
`Discard` for a job that is waiting, and the tech-lead chat reaches the SAME rows: typing
"pode fazer o merge" (or `merge`, `descarta`, `ajusta: <what to change>`) performs them, through
the same credential check the buttons go through. A QUESTION never acts — "posso mergear?" is
answered, not executed — and if two jobs are waiting it asks which one rather than choosing.

**When the reading you have is out of date, ask for a new one.** A repair pass rewrites the pull
request the reviewer read, so the verdict on the card says it is out of date rather than pretending
otherwise. `Re-review` reads the pull request as it stands and REPLACES that verdict — it changes
no code, and it costs one model pass, so the platform never spends it for you. Typing works too:
"review it again", "revisa de novo". It appears only where it can run: this job reviewed, a
reviewer answered, and the per-job limit is not spent.

---

## 11c · A LOOK BEFORE THE MERGE: previews

Once a pull request merges, your own pipeline takes it from there, and nothing here can take it
back. So a card whose pull request waits for a person can be **started as a preview**: the whole
product — every service your compose file runs, the ones the change touched built from the change,
the rest as they are on your base branch, with fresh data — and each service a person may open on
an address of its own. It is started from the card (*start a preview*), takes minutes, lives for
the hours the operator allows (24 unless they say otherwise), and ends when its time is up, when
the pull request merges or closes, or when somebody stops it. One click on the card opens every
service it exposes.

**What your repository declares** is one block in `.beeverforge/project.yaml`, beside a compose file
you already have:

```yaml
preview:
  compose: [docker-compose.yml]        # one file or several, merged the way compose merges them
  expose: {web: 3000, api: 8000}       # what a person may open: service -> its port in its container
  data:                                # run once it is up, into fresh volumes — never production data
    api: "python manage.py migrate && python manage.py loaddata demo"
  exclude: [mailhog]                   # services a preview does not run
  entry: web                           # optional: the exposed service a person lands on
```

- **Read from your base branch, never from the change.** The agent edits this repository, so the
  change's own compose file never runs; a change that edits the shape is previewed with the base's,
  and the card says so.
- **Nothing says which service is "from the change".** It is worked out from what each service is
  built and mounted from, against the change's own diff.
- **Your file is admitted key by key.** `ports:` and `container_name:` are dropped, `privileged:`
  and `network_mode:` refuse the preview by name, limits and capabilities are the operator's, and
  a mount must stay inside your repository. The card lists what was dropped.
- **Declare nothing, and nothing changes** — no block, no preview and no button. One thing does
  apply to every project: a change to a compose file at the root of your repository (`compose.yaml`,
  `compose.yml`, `docker-compose.yaml`, `docker-compose.yml`) is never merged by the factory on its
  own, even under `merge_policy: auto`, because it decides what a preview would run.

A product of several repositories declares the block once, in the context repository's
`.beeverforge/product.yaml`, with `compose: {repository: <owner>/web, paths: [docker-compose.yml]}`
naming which member holds the compose file (the context repository itself when only paths are
given) and `dirs:` when a `../<dir>` the file reaches is not a repository's short name. A
requirement's preview then holds every card of it that has a pull request open, each built from its
own repository, and says which parts still run the current version.

### The preview proposal — when your repository cannot say how it runs

Most repositories have no compose file that could run the product, or have one that only names
images your CI publishes. The factory drafts one **from what the repository says**, and proposes it.
First, see what it would propose — it writes nothing and builds nothing:

```bash
beeverforge preview draft ~/Projects/myapp      # LAPTOP, your checkout
beeverforge preview draft myapp                 # a registered project (by URL: a clone, then removed)
```

Every line comes with its tier and the file and line it was read from, in three tiers, as in
§3: **observed** (read), **inferred** (a guess worth checking), **unknown** (a question only your
team answers). Then propose it:

```bash
docker compose --env-file .env.compose exec worker \
  beeverforge preview propose myapp --yes
```

**Runs on: the WORKER** for a project registered by clone URL: it opens **one pull request of its
own**, on the branch `beeverforge/preview`, never part of the manifest's. For a project registered
by a local path, the files are written into your checkout instead, and you commit them. What it
drafts depends on what it finds:

| the repository has | the proposal carries |
|---|---|
| a compose file | the `preview:` block for it; where a service only names a published image and a Dockerfile here builds it, an override adding the `build:` (asked, when which service it is is not clear), so the change can be in the preview |
| Dockerfiles, no compose file | `.beeverforge/preview.compose.yml`: one service per Dockerfile at the root or one directory down, its port from `EXPOSE`, a database, cache or queue read from your dependencies with its own healthcheck, and the block |
| no Dockerfile | `.beeverforge/preview/<service>.Dockerfile` and its ignore file — **only** when a start command is written in a file it read (a `Procfile`, `package.json`'s `start`, a `Makefile` target, `manage.py`); otherwise no draft at all, only the questions |

Observed lines are written. The rest is yours to settle, on the command or in the pull request:

| flag | what it does |
|---|---|
| `--accept` | write the **inferred** lines too |
| `--set preview.expose.app=8000` | answer a field yourself, by its dotted path (repeatable) |
| `--as-card` | file the questions as a card on your board instead of opening a pull request |
| `--prove` | build the base branch with the draft applied, once, on the deployment's own preview runtime, take it down, and say how it went in the pull request — run it inside the worker, where that runtime is. Without it the pull request says *"Not built"* |
| `--source <owner>/<name>` | another repository of the project (repeatable); the registry's own by default |
| `--product` | a product of several repositories: draft its shape into the **context repository** — a compose file building each source from beside it, and the block in `.beeverforge/product.yaml` — on a pull request of its own. Hosted repositories only, and not with `--prove`, `--source` or `--as-card` |

`beeverforge onboard myapp --with-preview --yes` does the same for each repository §3 onboards.

**Nothing in a draft is built or run before a person merges it** unless `--prove` asks for it, and
then only on the deployment's own preview runtime — never on the machine you typed on. The pull
request says, service by service, **what merging it lets the factory do**: what is built from where,
what image is pulled, which port is opened at which address, and that anyone the panel lets into
the project can start it on the factory's daemon. Values that are secrets are never written into a
file: the application's secret names go to a list *for the registry, not this file*, and a literal
that looks like a credential is flagged by name, never quoted. The files live under `.beeverforge/`
so they never collide with yours; move them and repoint `preview.compose` if you prefer.

**The factory never merges this pull request, and never opens one from a card.** Until it merges,
a card whose base declares no `preview:` says so and names the proposal — *"merge it (edit it first
if it is wrong) and press start here"* — or the command that opens one. `beeverforge env read` shows
the same draft under PREVIEW; `env apply` never writes it.

### What the operator decides, and where

Everything that grants something is the **operator's**, in the registry, never your repository's
file — the agent edits that file:

```bash
docker compose --env-file .env.compose exec worker \
  beeverforge project set-preview myapp --required --hours 8 \
    --env api=DATABASE_URL=MYAPP_PREVIEW_DATABASE_URL
docker compose --env-file .env.compose exec worker beeverforge project show myapp
```

- **`--required`**: a pull request of this project is never merged by the factory on its own; a
  person looks at the preview and merges. On a deployment that runs no previews, `doctor` and every
  card say those pull requests wait for somebody who can never look.
- **`--hours`**: how long a preview lives, from 1 to 168.
- **`--env svc=NAME=WORKER_NAME`**: the names a service may receive, and which of the worker's own
  variables holds the value — a non-production one, since a person clicking through a preview can
  trigger whatever it is wired to. `*` as the service means every service. Add the value itself to
  `.env.compose` and restart the worker. `--build-arg` is the separate, empty-by-default list of
  names a *build* may read: an unmerged Dockerfile could print it, and it stays in the image.
- **`--network`**: a preview reaches nothing outside itself unless the operator names a network for
  it — [setup/previews.md](setup/previews.md) §1.
- `--cpus` and `--memory` per service. The factory's own credentials, and every name a harness
  route requires, are refused as names, whatever the command is given.

### The preview itself

The card's *start a preview* is the way in; its buttons open each exposed service, the one the
change did not touch first — it is usually the screen a person opens. The same doors from a shell,
inside the worker on the compose stack:

```bash
beeverforge preview start myapp 12      # a card number, or a requirement as req0012
beeverforge preview read myapp 12       # state, what each service is built from, the notes
beeverforge preview logs myapp 12 api   # kept before every stop, so a failed one still says why
beeverforge preview restart myapp 12    # rebuild from the pull request's head, fresh data
beeverforge preview stop myapp 12
beeverforge preview ls                  # every preview on this deployment
```

When the pull request moves past what the preview was built from, the card and the merge gate say
it is **stale** — rebuild it before you merge on the strength of it.

**What the deployment needs** — which runtime runs previews, the domain they are served under, and
what a preview can reach — is [setup/previews.md](setup/previews.md): on the compose stack previews
are on; a server reached by name needs a wildcard DNS record and certificate; one machine is off
until you opt in.

---

## 12 · Your SURFACES: logs, secrets, boxes — all free, none of them a cloud

A default deployment costs nothing beyond the harness credential and runs entirely on your
machine. Every operational thing you would go to a cloud console for has a local answer here,
and the cloud is an **addition** you may never make:

| you want to see | free, and already running | if you later add a cloud |
|---|---|---|
| **every job's log** | the **Logs** button on the project bar opens a page of its own (`/logs`, or `/logs/<project>`): every run this deployment has made, read from the journals on this machine — including runs the engine has already forgotten. Filter by project, by the state a run ended in, or by text; each run has its own address (`/logs/<project>/<ticket>`) you can send to somebody, and its log has its own search | the button opens the cloud's log console instead |
| **what one job did** | click the job on the floor. A running one streams live; a finished one shows the same log in its briefing, replayed from the journal | the run's output goes to the cloud's log service |
| **the whole stack's output** | `docker compose --env-file .env.compose logs -f worker` — the services are `worker`, `core`, `temporal`, and `panel` once `.env.compose` turns the new panel on (the poller is a schedule inside the worker, not its own container) | unchanged — the stack still logs where it runs |
| **the engine's own history** | the Temporal UI — every workflow, every retry, every activity. The panel's **Temporal** button opens it; it is published on `TEMPORAL_UI_PORT` (default `http://localhost:8080`) | Temporal Cloud, optional |
| **parameters & secrets** | one file: `.env.compose`, `chmod 600`, git-ignored. Nothing leaves the machine | a parameter store (AWS SSM today) |
| **where the work runs** | throwaway Docker containers here — `BEEVERFORGE_SANDBOX=container`, `docker ps` while a job runs | declare it: `BEEVERFORGE_SANDBOX=fargate` plus the add-on's cluster coordinates (the coordinates alone change nothing — the box is never inferred from them) |
| **the board** | your tracker — GitHub Projects, Azure DevOps Boards or Jira, whichever you registered | unchanged |
| **a paused job continuing** | it already does. When the agent hits its usage limit the job pauses, and the resumed run continues the same session instead of replanning — the session is kept in `BEEVERFORGE_RESUME_DIR` on this machine for 7 days (a stale one is refused and deleted, exactly as the cloud twin's bucket expires it) | the session crosses through an object store instead, because the box runs where this worker cannot reach it |

The panel shows a button only for what **this** deployment can actually honour, so a local
install has no cloud buttons — not because it lost anything, but because a link to a console you
do not have is a 404 with your name on it. Its own `how to change any of this` block repeats this
table beside each fact.

Journals live under `BEEVERFORGE_LOG_DIR` (a named volume by default, so they survive
`docker compose down`), one file per job.

---

## 13 · AFTER THE MERGE: what the factory does next, and what it will not do

**The factory never deploys anything.** It merges, it tags, and it *watches* — your pipeline
does the deploying, with your secrets, exactly as it does today. That is deliberate: the deploy
credential for your production is the last thing an autonomous system should hold.

**And by default it does not even watch.** A project whose manifest says nothing about
environments is finished at the merge: the card moves to Done and the ticket says, in as many
words, that the factory is not watching any deploy, so it cannot say whether the change is live. That
sentence exists because the alternative is worse than a missing feature — a factory that quietly
does nothing looks exactly like a factory whose next step has not arrived yet, and you would sit
waiting for a validation request that was never coming.

Three levers turn the post-merge half on. Each is independent, and each is one block in
`.beeverforge/project.yaml`:

### a) Watch my deploy and tell me how it went — `post_merge_deploy:`

```yaml
post_merge_deploy:
  workflow: deploy.yml       # YOUR CI workflow, by file name or display name
  env: staging               # what to call it in the message ("staging deploy ok")
  timeout_minutes: 30        # it says "timeout" rather than hanging for ever
  url: https://stg.example.com   # where a PERSON looks once it is green
```

The factory finds that workflow's run **on the merge commit**, follows it, and reports
`success` / `failure` / `timeout` on the panel and to your notifier. It never blocks the floor:
the job ends at the merge and the next card starts. Use this when you deploy on push to main and
you only want to know.

**The card, though, waits for the deploy** when this is the only stage you declare (no
`environments:`): that deploy is the last stage the change has to reach, so the card stays *In
review* after the merge and becomes Done — and whoever asked for it hears it is ready and is asked
whether it worked — only when the deploy is green. A deploy that fails, or is never seen to finish
within `timeout_minutes`, delivers nothing: the card goes to *Needs Tech Intervention* saying so. Once the
deploy is green, or you have seen the change live, moving it to Done is what delivers it — drag it
there on the board, or run the command its comment names,
`beeverforge act card_move -p <project> -i <card> -P column=done`. That move is accepted for this
card only (its pull request merged, and the watched deploy is what holds it), and it does what a
green deploy does: Done, the person who moved it named on the card, and whoever asked for it told.
The factory also looks by itself, every hour: a later green run that contains the change delivers
the card. Closing such a card instead records it as delivered too, never as withdrawn. (On GitHub,
the pull request then names its card without `Closes #N`, so the forge does not close it at the
merge either.)

**A criterion that names what the run publishes is checked inside the run.** A card whose criterion
is "seen after the merge" and names an artefact (`after-merge: refunds.json`) is not delivered by a
green run alone: the factory lists what that run published and looks for that name, as an artefact
or as a file in one. Not there, the card says exactly what is missing and what the run did publish,
and the people who run the factory are told; when the forge cannot be asked, the card says it could
not be read, and nothing is assumed. Either way a later run that has it delivers the card. GitHub
Actions and Azure Pipelines can be asked, with the credential that already reads their runs; only
names are read, a GitHub artefact over 20 MB is not opened, and package versions are not looked at.

**`url:` is what turns the report into a request.** With it, a green deploy asks somebody to look
— on the panel, and, if the project has a product channel (§9), in the client's own words and
their own language. Without it the deploy is still reported and nobody is sent anywhere: a message
saying "it's in the test environment, go and have a look" with no address costs the reader a reply
to find out where, which is worse than saying nothing.

This is the lever most repositories can actually use, and it is the honest one to try first. The
promotion chain below observes **deployments the provider recorded** — a GitHub environment, an
Azure Pipelines environment — and a repository that simply deploys from a workflow records none of
those, however real its deploys are.

### b) Walk my stages and stop at production — `environments:` + `promote:`

```yaml
environments:
  dev:      { deploy_ref: dev, health_url: https://dev.example.com/health,
              url: https://dev.example.com }
  qa:       { deploy_ref: qa,  health_url: https://qa.example.com/health,
              url: https://qa.example.com, validate_with: product }
  producao: { deploy_ref: producao }

promote: [dev, qa, producao]     # in order; the LAST one is production, whatever you call it
```

`health_url` is where a **machine** checks — probed with a GET, only the status code is read.
`url` is where a **person** looks. They are usually different pages and the difference matters:
sending somebody to `/api/v1/health` to confirm a feature is sending them to the wrong screen.

`validate_with: product` marks **the stage a person is asked to confirm**. You rarely need to
write it: with nothing declared it is the last stage before production, which is what most teams
mean by "the test environment". Write it when the stage you want somebody to look at is not that
one — a `dev` you demo from, a `qa` that is really the client's.

After the merge the chain is walked in the order you wrote it. Each stage before the last is
**observed** — the deployment status of `deploy_ref`, then a GET on `health_url` if you gave one
— and a red stage parks the ticket with the stage's name on it. The last name is production **by
definition**, and it is never automatic: the job parks at a human gate, the panel shows it, and
somebody approves with a version. The approval tags `<prod_tag_prefix><version>`, and production
is observed the same way.

Your names are yours: `[dev, qa, producao]` works exactly like `[staging, prod]`. **Every stage
of the chain, production included, declares `deploy_ref`, `health_url`, or both.** A stage with
neither would count as reached with nothing seen, and the delivery would be announced about it —
so the manifest is refused when it loads, naming the stage (#501). An environment the chain does
not walk may carry only a `url:`; it is named as unwatched in the log and loads.

A deploy still **pending** is not a reached stage. The walk reads it again every minute — up to
20 minutes for the whole walk — and a deploy still pending then holds the ticket saying the stage
was *not reached*, which is a different sentence from a red one.

**A stage counts as reached only on what was observed** (#518): a deploy of this change that
finished green, or a `health_url` that answered healthy (both, when both are declared). A
`deploy_ref` that nothing recorded a deploy of this change against — your provider answers
*unknown* — is handed to the `health_url` when there is one; when there is not, the stage is held
as *not reached*, and the ticket asks you to check the name or declare a probe. **On a project
with no CI (`ci: none`, which is what a `forge: local` project gets by default)** nothing reads a deploy at all, so
`deploy_ref` alone observes nothing there: every stage of the chain, production included, needs a
`health_url`, and the manifest is refused when it loads until it has one — or until the registry
names a CI that reads deploys in `forge.options.ci`.

**No production at all?** Omit `promote:` and call the stage you do have `staging`: with no
`promote:` the chain is derived from the two fixed names, `staging` observed and `prod` gated. The
ticket then finishes once `staging` is observed, saying this project declares no production
environment, so there is no release step — a state this platform treats as ordinary, not as a
misconfiguration. Something under construction has nowhere to release to yet. Environments with
no `promote:` and **neither** fixed name are refused when the manifest loads: that chain walks
nothing, and the delivery would be announced at the merge (#501). A `promote:` always ends at
production, so a name of your own goes there in order.

You are still **asked to confirm** the last stage. There is no gate behind it, so a person saying
the change is right is the whole of what is left — the ticket names the stage and its `url:`, and
the panel shows it as needing action. Skipping that ask was the older behaviour and it had the
shape backwards: the shops with the shortest pipelines were the only ones never asked to look at
anything (#122).

**On any box.** A remote box runs the promotion as a task of its own; every other box — `worktree`
and `container` among them — runs it on the worker, which holds the forge credential and reads the
manifest from the repository the card belongs to. The walk runs no command of the
manifest and no agent: it reads each stage's deploy status and `health_url`, creates the production
tag on an approval, and writes the card. Before #1438 only a remote box could, and
`beeverforge doctor` failed `post_merge` for a manifest that declared `environments:` on a local
box; it no longer does, and a job there reaches the production gate and is released from the panel
as on any other box.

### c) Ask a person to try it — the product role

Declare a `url:` above and a green deploy asks somebody to look at it. The **operator** is always
asked — on the panel, whatever else is configured. If the project also has a product channel (§9),
the **client** is asked too, in their own language, naming what changed rather than a ticket
number, and carrying the same address. One event, two readings.

That second half is silent when there is nobody to tell: no product module, no channel, no client
— no message, and the operator still gets theirs.

**With no `url:` declared, nothing pretends there is a place to look.** The stage is reported
green, the ticket says plainly that nobody can be sent to it, and it names the field that would
fix that. A message telling somebody to go and try something, with nowhere to go, is worse than
one that admits the project never said where.

When a job reaches the **production gate** the client is asked to confirm before the release, and
that ask now carries the same address: the stage's own `url:`, read from your manifest. The
deployment-wide `product.staging_url` still works if you already set it — it is the fallback, it
is **deprecated**, and it cannot name more than one stage, which is why an address belongs in the
manifest beside the environment it is about.

### What each lever costs you if you skip it

| you declare | after a merge you get | you do NOT get |
|---|---|---|
| nothing | the card reaches Done and the ticket says nothing is watching | any deploy signal at all |
| `post_merge_deploy:` | your deploy run followed and its outcome reported | stages, gates, or an approval |
| `environments:` + `promote:` | every stage observed in order, production human-gated in the panel | a deploy — your pipeline still does that |
| a product channel too | the client asked to look before the release | a validation ask for a flow that ends before production |

---

## Where the platform's opinions live, and how to make them yours

Three layers, in the order they win:

| | |
|---|---|
| **the framework floor** | non-negotiable: every project runs a `test` and a `security` gate. `test` is yours to declare — there is no default that tests nothing; `security` is inherited from the deployment when you don't declare your own. There is no switch |
| **the deployment's defaults** | `beeverforge/org_defaults/` — §11: engineering standards, the role prompts, and the inherited advisory secret-scan above |
| **your project** | `.beeverforge/project.yaml` — your gates, your components, your guidelines. Yours always wins |

The escape hatch for a noisy gate is `advisory: true` — it runs, it reports, it never blocks a
merge. It is never an absent gate: a job whose gates are empty reports green having proven
nothing.

---

## If something does not work

**Runs on: the WORKER** — prefix each with the §0 `exec worker` form. Typed on the laptop they
answer for THIS machine: the laptop's registry entry without the worker's box proofs, Docker or
credentials — a green or red there says nothing about the machine that runs your tickets.

Every refusal in this platform is meant to name one cause and one thing to do about it. If you hit
one that does not, that is a defect worth reporting — it is the bar the whole product is held to.

- `beeverforge doctor <project>` — prerequisites, one line each
- `beeverforge env check <project>` — the composed verdict, and where it was measured
- `beeverforge box status <project>` — whether the box proof is still valid, and what moved
- `beeverforge conformance <project>` — whether the manifest satisfies the contract

(`beeverforge env read` is the exception — a LAPTOP command, §3, against your checkout.)

Deploying this onto your own infrastructure — a cloud, a cluster, your own machines — starts
from the same `docker compose` stack you just ran; a cloud reference deployment, with its worked
walkthrough, ships with the `beeverforge-aws` add-on package rather than in this tree
([`STATUS.md`](STATUS.md) lists what that package carries). The full annotated manifest reference is
[`docs/project.yaml.example`](project.yaml.example).
