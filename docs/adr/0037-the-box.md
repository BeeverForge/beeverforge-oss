# ADR 0037 — The box: the client's image, an injected toolbox, and a proof before any pickup

- **Status:** **Accepted** (D1–D5 decided; two options left open are named in §7)
- **Note (2026-11-06, #1):** this record says `sdlc …` for the command and `sdlc/`, `.sdlc/` for the package and the repository folder, as they were named when it was written. The command is `beeverforge` (`beeverforge box prove`, `beeverforge approver add`, `beeverforge act`, `beeverforge actions`), the package `beeverforge/`, the folder `.beeverforge/`.
- **Date:** 2026-08-02
- **Relates to:** ADR-0001 D-17 (the sandbox), ADR-0018 (unknown kinds raise), ADR-0022 (an axis is
  agnostic when it is born with two), ADR-0034 (extension model), C-13 (`SDLC_SANDBOX` read by
  nothing), C-16 (`init` that acts), C-29 (#65, the container box cannot obtain the repository).

## Context

The box is where a client's code is built and tested and where the agent runs. It is the one
component that must simultaneously satisfy **the client's stack** and **the framework's harness**,
and it is the only part of the onboarding with no step of its own: it first appears at the first
ticket, which is the worst possible moment to discover it is wrong.

The product owner named the stakes: *"every client will have its own specificity… this is the
heart of this product and it has to be very, VERY well done and relatively easy to configure, or
nobody will manage to use it."* Two prospects are in view — one serverless on AWS, one C#/.NET on
Azure — and neither runs Python.

**Today there is exactly one box image and it is not configurable.** `docker/base-python.Dockerfile`
is `python:3.12-slim` plus a pinned `@anthropic-ai/claude-code`; `docker/sandbox.Dockerfile` adds
`gh` and the platform. The image name is a literal in **six** places
(`adapters/sandbox/registry.py:62`, `runtime/temporal/io.py:42`, `:59`,
`runtime/temporal/activities.py:783`, and the two Dockerfiles), and `SDLC_SANDBOX_IMAGE` — set by
`docker-compose.yml` — is read by nothing. So the OSS distribution already runs an image different
from the one it declares.

`Manifest` has **no field about the box at all**. The client declares *what commands to run*
(`validate: {test: pytest}`) and nothing anywhere declares *where they run* — two things that are
inseparable in reality, because `pytest` needs Python installed, and completely unlinked in the
model. `docs/architecture.md:158-161` and `docs/core/00-vision.md:70-75` claim C#/Java/PHP work
"with nothing new". That is true of the *calling surface* — validation is a shell string and only
the exit code is read — and false of the *contents of the box*.

## Decision

### D1 — The base image belongs to the client, but the onboarding does not open with it

`deploy/registry.yaml` gains a `box:` block per project:

```yaml
box:
  image: mycorp.azurecr.io/ci-base:2026.7   # what the client's own CI already runs on
```

The framework never builds per-stack images. Stack presets may *suggest* one as an `init`-time
default; they never produce one.

**The onboarding question is not "which image does your CI use?".** That was the first draft and it
is inverted for the exact segment this decision exists for: a .NET shop on Azure Pipelines hosted
agents has **no container image at all**, so the opening question dead-ends where it matters most.
`init` detects the stack from the repository (`.csproj`, `package.json`, `go.mod`), leads with the
preset's suggested image, and offers *"or point at your own"* as the secondary path. The promise is
**"you may bring your image"**, never "you must have one".

**`box.image` is DEPLOYMENT configuration, not project configuration, and that is a security
boundary rather than a filing preference.** `.sdlc/project.yaml` lives inside the repository the
executor edits. An agent able to write `box.image` chooses its own root filesystem — it turns "the
agent wrote the wrong code" into "the agent picked the machine". The registry is operator-owned and
the agent cannot reach it. (`Manifest.permissions` already exists and is read by nothing; this ADR
does not rely on it.)

**The image contract is written down, because "any image" is false.** `prepare()` runs
`--entrypoint sleep`, every command runs through a shell, `git config --global` needs a writable
HOME, and the mounted clone must be writable by the image's uid. A distroless image has neither a
shell nor `sleep`. The contract — POSIX shell, a keep-alive, git, writable HOME, writable
`/workspace` — is checked **by name, each with its own remedy**, by D3.

**CORRECTED, 2026-08-02.** This paragraph asserted that `mcr.microsoft.com/dotnet/sdk` ships
without `git`, and concluded that the toolbox must therefore carry a static one. The claim came
from the adversarial panel and I wrote it down without checking. It is false: `8.0`, `9.0` and
`10.0` all carry git (2.39.5, 2.39.5, 2.43.0). Verified by running them.

What survives is the contract itself — a box genuinely cannot work without git, and a distroless or
scratch image has neither git nor a shell. What does not survive is the motivating example, and
with it the settled conclusion: whether the toolbox should carry a fallback `git` is now an OPEN
question, to be decided by what D3 actually finds failing rather than by an image that turned out
to be fine. Carrying one is cheap; carrying one for a reason that is not true is how a toolbox
grows without anybody being able to say why.

### D2 — The harness never lives in the client's image

It is delivered as a **toolbox**: a read-only directory of framework-owned, version-pinned binaries
— `claude`, `codex`, `kimi`, `gh`, `git` — mounted into every box.

**CORRECTED, 2026-08-02.** The first version of this section said all three ship as self-contained
native executables and none needs Node. That was measured on `claude` and *assumed* for the other
two, and the assumption is wrong. What a real `npm install -g` produces:

| harness | what the package delivers | needs Node? |
|---|---|---|
| `claude` | `bin/claude.exe`, a 260 MB native ELF (glibc) | **no** — runs under `env -i` |
| `codex`  | `bin/codex.js`, a `#!/usr/bin/env node` shim, plus a native binary hidden at `@openai/codex-linux-<arch>/vendor/<triple>-musl/bin/codex` | the shim does; the vendored binary does not |
| `kimi`   | `dist/main.mjs`, a 39 MB ESM bundle | **yes, always** |

So the toolbox carries **a Node runtime as well**, and that is the design rather than a
concession: at ~50 MB beside three harnesses it is noise, and going through Node uniformly removes
a per-harness branch about which one can be executed directly. `kimi` has no other option, and
choosing per harness would mean the toolbox works for two and silently not the third.

The entry the box executes is therefore a **wrapper** for the Node-based harnesses:

```sh
#!/bin/sh
exec /opt/sdlc-toolbox/runtime/bin/node /opt/sdlc-toolbox/pkg/.../codex.js "$@"
```

Absolute on both halves, so neither the harness nor its runtime is found through `PATH` — which is
the whole point of D2a. It needs `/bin/sh`, already part of D1's image contract.

**Measured again inside the image, 2026-08-02, and the second measurement changed the plan for the
better.** `npm install -g @anthropic-ai/claude-code@2.1.219` — which `base-python.Dockerfile:20`
already runs — does not install a Node script. It installs `claude.exe`, a **260 MB native ELF
binary**, and it runs under `env -i` with no Node anywhere:

```
$ ldd claude.exe        → linux-vdso, librt, libc.so.6, ld-linux-aarch64.so.1, libpthread, libdl, libm
$ env -i ./claude --version   → 2.1.219 (Claude Code)
```

So the toolbox is assembled from **the package the build already pins**, in a builder stage — no
second distribution source, no new version to track, no installer script to trust. That is what
makes the v1 "baked into the worker image" option cheap enough to be obviously right.

The same measurement confirms the variant key. Those dependencies are **glibc**
(`ld-linux-aarch64.so.1`), so an Alpine or musl-based client image cannot exec this binary at all —
the failure being the dynamic loader's `no such file or directory`, which names the wrong thing. A
per-arch toolbox would have shipped that; `<os>-<arch>-<libc>` is what the fact requires.

**Why not one image per harness:** that is stack × harness. Three harnesses and five stacks is
fifteen images somebody maintains. Injection makes `harness: {executor: codex, reviewer: claude_code}`
pure configuration — **rotating between harnesses, or mixing them per role, never touches an
image**, which is the property the product is sold on.

Three mechanics, each of which the first draft got wrong:

- **A named volume, not a path.** The compose worker is itself a container using
  docker-out-of-docker, so a `-v /var/lib/sdlc/toolbox:…` it issues is resolved by the **host**
  daemon against the host filesystem, where that path does not exist — Docker would create an empty
  directory and the box would get an empty toolbox, silently. A dedicated `beeverforge_toolbox` volume is
  owned by the daemon and mounts identically from a containerised or a bare-metal worker. It is
  **its own** volume, never `sdlc_state`: that one holds `registry.yaml` and `metrics.db`, whose
  loss turns every job into a `KeyError`.
- **Absolute paths, never `PATH`.** `container.py` execs through a shell, and a login shell sources
  the image's `/etc/profile`, which on Debian and Alpine reassigns `PATH` unconditionally. A
  prepended `PATH` is discarded by an ordinary, entirely benign client image. The adapters emit
  `/opt/sdlc-toolbox/<ver>/<variant>/claude` — the login shell itself is removed separately
  (see §5).
- **Keyed to the IMAGE, not the host.** A glibc binary cannot exec under musl, and an amd64 image
  emulated on an arm64 host needs amd64 binaries. The variant is `<os>-<arch>-<libc>`, resolved from
  `docker image inspect` plus a libc probe, and a missing variant is a **named failure at prove
  time**, not a dynamic-loader `ENOENT` at the first ticket.

**For v1 the toolbox is baked into the worker image and copied to the volume at boot.** A
standalone, checksummed distribution channel is phase 2. This buys the whole property — client
image, harness rotation, no per-stack builds — without building an artifact-distribution pipeline
first.

**What the checksum can and cannot mean**, stated so nobody reads more into it: it is verified
**host-side by the worker at populate time**, over an artifact from the framework's own channel. A
box-side check would be the client's `sha256sum`. Read-only protects the bytes at rest; the box runs
as a process that can copy a binary out and run a patched copy. The toolbox is an **integrity**
measure against drift and tampering at rest, not a containment boundary.

### D3 — `sdlc box prove`: the box is proven before any agent runs

Pull the image (resolving the tag to a `sha256:` digest), mount the toolbox, check the image
contract item by item, then run the client's own `setup:` followed by `validate:` **against
untouched `main`** — no ticket, no agent, **zero harness tokens**.

Green here means: *your 47 tests passed inside the factory*. It is the first moment a client sees
their own work succeed inside our machine, and it costs nothing.

*Amended by the addendum below (2026-12-02): the proof asks the harness one one-word question,
which is its only call to a model and costs a few tokens.*

Two things the first draft under-specified:

- **A tag is not an image.** `docker run` passes no `--pull`, so a proven tag can be repointed
  between the proof and the job. `prove` records the **digest**, and the job path launches by
  digest.
- **`--version` proves the wrong layer.** It opens no TLS connection, so a corporate proxy, an
  intercepting CA, or an egress policy all pass the proof and kill the first real agent call. The
  proof includes a TLS handshake against the harness endpoint **from inside the box** — still zero
  tokens — and `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` join the box's env pass-through.

The failure taxonomy is explicit — image-pull/auth, daemon, contract, setup, validate,
harness-smoke, network — each with its own remedy line, to `doctor`'s standing bar: **one cause, one
actionable line**.

`box.env: [NAMES]` (names only, values resolved from the worker's environment, never stored) carries
the client's *build* secrets — Azure Artifacts, private npm — which their CI injects at runtime and
which are therefore **not** baked into the CI image. Without it, `prove` fails at step one for every
private-feed enterprise.

### D4 — The image is resolved in exactly one place

Six literals and one env var that nothing reads collapse into a single resolver:
CLI `--image` > registry `box.image` > stack preset suggestion > framework default.

The resolution happens **on the activity/CLI side of the workflow boundary** and the result is
stamped into the job input. Resolving inside a workflow body would replay differently on a worker
started with different configuration — the determinism rule `adapters/sandbox/registry.py` already
states.

**A job that waited asks again** (2026-12-19, #694). The stamp is what the pass after the launch
runs. A pass that starts after the job was parked, or that builds a later change of its card,
resolves the image again in the activity that runs it, by the same precedence, and runs in the
answer: a job parked for a tool its box lacked otherwise resumed in the box that lacked it. The
resume act cannot decide it, because the panel is not given the worker's environment. Each pass
writes the image it runs in into the job's journal, and one line names both when they differ.

**Defaults preserve the pilot exactly**: no `box:` declared → today's image, today's behaviour, zero
migration.

**`box.image` on a Fargate deployment FAILS LOUDLY.** The task definition's image is baked, and both
live deployments are Fargate. Accepting a field the deployment ignores would mint a fresh instance
of C-13 in the same release that fixes it. Until phase 2, `box.image` is container-path-only and
saying so is the whole guard.

### D5 — The proof is a precondition of pickup, and it expires

The product owner asked whether there should be a per-client box pre-configuration before pulling
from TO-DO. There should be something stronger: **configuration is a declaration, a proof is a
fact.**

The poller checks, before picking a ticket up, that the project has a **valid proof**. A proof is
valid for one `(image digest, toolbox version, hash of setup: + validate:)`. Any of the three
changing — the client republishes their image, we pin a new harness, they edit `setup:` — expires
it. That is what separates an onboarding checkbox from an invariant: a checkbox ages silently.

**The gate is never mute.** Without a valid proof the poller does not pick up **and says so once**,
in the channel and the panel, with the exact command. A gate that blocks without speaking is the
platform's headline failure wearing a new hat.

**Amended 2026-12-19 — a harness change is re-checked, not re-proven (#497).** The harness can
break only what its own stations check: it answers from inside the box, it signs in, and it reaches
its provider (`harness`, `harness auth`, `harness answer`, `network`). A version line cannot say
what it broke — 2.1.219 was refused by current models and 2.1.309 refused a valid token — so the
answer is to ask those stations again, not to trust a version bump or re-run the client's
`setup:` and `validate:`. When the ONLY fact that moved is the harness (the host proof's
`toolchain` line, or the toolbox's recorded harness versions on an image proof), the freshness
check re-runs only those four stations and keeps the recorded `box`, `setup`, `validate` and
component-gate results:

- all harness stations pass: the proof is refreshed in place with the new harness line and `at`,
  logged with old and new versions, and pickup is not held;
- any harness station fails: the proof expires naming the station and its remedy, and nothing is
  recorded: the worker proves the box again as it does for any expiry, which a proof saved as
  failed would have kept for a person;
- the re-check cannot start a box: today's expiry stands, never a fabricated pass;
- any other moved fact — toolbox platform, `setup:`/`validate:` hash, or an image digest whose
  toolchain also moved — expires the whole proof unchanged;
- an unreadable harness version on either side keeps today's "cannot say" behaviour;
- the re-check runs at most once per new harness version, not on every tick, and a tick that
  found a proof of the box running made no attempt;
- only the poller (and the attended `poll`, which is the poller of a one-machine deployment)
  re-checks: the doctor, `box status`, the panel and `env check` start no box, and say that the
  stations are re-checked the next time the factory looks for work.

`box prove` still records the toolbox harness versions in the proof so a later freshness check can
tell that the harness, and only the harness, moved.

## Consequences

**Good.** Harness rotation and per-role mixing become configuration, with no image work. A client
brings the image they already trust, with their CA bundle and private-registry access in it. The
most common onboarding failure — a toolchain that is not there — is discovered by a command that
costs nothing, before any credential or any spend, instead of by a confusing test failure inside a
paid agent pass. And a fleet of clients cannot silently drift, because the proof expires when the
ground moves.

**Costs and open risks.**

- **The image contract is a real constraint and some CI images will fail it.** Distroless and
  scratch images cannot host a box. That is honest and checkable, which the status quo was not.
- **Who pulls, and with whose credential, is only half-answered.** `prove` performs the
  authenticated pull so the failure names the registry — but a *hosted* deployment would have to
  hold every client's registry credential, and under docker-out-of-docker they share one
  `~/.docker/config.json`. See §7.
- **The proof can become a new way to stall** if the announcement is ever dropped. ADR-0020's
  staleness treatment applies: a project blocked on a missing proof for long enough is forgotten,
  not waiting.
- **Fargate keeps a baked image until phase 2**, so the cloud deployments get D3/D4/D5 and not D1's
  freedom. The guard makes that visible rather than silent, but it is a real gap for exactly the
  deployments that are live today.
- **The toolbox is large** (~245 MB × harnesses × variants). D2 keeps current + previous per
  variant and prunes on populate, on its own volume, so its growth can never starve the registry.

## §7 — Left open, deliberately

1. **Toolbox delivery in phase 2**: baked into the worker image (v1, no new infrastructure, but a
   harness bump means a worker rebuild) versus a checksummed artifact channel (independent
   versioning, but a distribution pipeline to run and secure).
2. **Who holds the pull credential in a hosted deployment**: the framework authenticating outward to
   N client registries with one shared docker config, or the inverse — clients pushing into a
   per-tenant repository in the framework's own registry. The second is better isolated and worse
   for onboarding friction; it needs a decision before the first hosted multi-tenant client.
   *The stored half is answered by the addendum below (2026-10-18): no shared configuration.*

## §8 — Objections raised and answered

An adversarial panel (ops, supply-chain security, product) attacked the draft; all three returned
*amend*, none returned *breaks*. Recorded so they are not relitigated:

- *"One extra `-v` in the existing `docker run`"* — **false** under docker-out-of-docker; became the
  named volume in D2.
- *"Per-arch toolbox"* — **one dimension short and keyed to the wrong machine**; became
  `<os>-<arch>-<libc>` off the image in D2.
- *"`PATH` prepend"* — **destroyed by an ordinary Debian `/etc/profile`**; became absolute paths.
- *"Which image does your CI use?"* — **dead-ends for hosted-agent CI**, the target persona; became
  stack detection first in D1.
- *"`box.image` in the manifest"* — **agent-writable**; moved to the registry in D1.
- *"`--version` smoke"* — **proves the wrong layer**; became a TLS probe in D3.
- *"Private registry access is baked into the CI image"* — **conflates the app's dependencies with
  the image pull, and ignores runtime-injected build secrets**; became `box.env` and the pull
  credential question in §7.
- *"Any image your CI uses"* — **assumes an unstated contract**; became the written contract in D1,
  checked by D3.

## Addendum (2026-10-18): the stored half of §7.2 is answered

Issue #742 gave every stored secret one seam, the credential store: a reference (`env:<NAME>`,
`file:<name>`, or an installed store's `<kind>:<name>`) resolved at the moment it is used. The box
image's pull credential is one of those references, and that answers the half of §7.2 that is
about a credential the deployment stores:

- **Per project, never shared.** `box.pull_credential` names the registry's secret in the
  project's registry entry, beside the image it pulls, and `box.pull_username` the user name. Nothing
  is written to the worker's own client configuration, so one project's login is never readable
  by another project's pull: the shared `~/.docker/config.json` this ADR's costs named is not used.
- **For the pull, and never for the box.** When the image is not already on the daemon, the worker
  resolves the secret, writes it into a client configuration made for that one pull, pulls, and
  deletes the configuration. The daemon keeps the image and not the login, and the box, which runs
  agent-written code, sees neither. `beeverforge box prove` pulls the same way, so a proof obtains
  the image the way a job will.
- **Only when absent**, which is exactly when `docker run` would have pulled. A project that
  declares a credential runs the image it ran before, and the digest a proof was taken against
  (D5) does not move under it.
- **Into the daemon the box uses** (review of #822). Which daemon a docker client talks to lives
  in its configuration (`currentContext`, resolved through `contexts/`), so a fresh one meant the
  default socket while the box's `docker run` kept the person's own context. The pull's
  configuration carries the person's current context and links their contexts, and nothing else
  of theirs — no `auths`, no credential helper.

A **remote** box's launcher carries the launch environment to another machine, where it may be
kept where others can read it, so there a stored secret is handed only as a reference, and only to
a launcher that declares it resolves references itself (`resolves_references = True`, issue #903):
that launcher resolves the reference on its own side, and a launcher that declares nothing is
handed short-lived minted tokens only and is refused a stored secret by name before anything is
launched. The `fargate` row declares nothing. The declaration lives on the launcher, not in
`BoxTraits`, because the traits are stamped into workflow histories;
`docs/core/07-extensibility.md` §10.1 says why.

What stays open is the other option §7.2 names, where clients push into a repository the platform
runs for them. That is a choice about who operates a registry, not about where a stored secret
comes from, and nothing here forecloses it. A credential the machine's own identity provides,
with nothing stored, is the other half of the credential question and is not decided here.

## Addendum (2026-11-16): the minted credential and the proof box

Issue #191 asked that the proof box receive the credential the platform mints from the
machine's identity, as the job's box does. Measured on `main`, the premise holds only for a remote
box: `credentials.box_launch_credentials` is called from `_remote_launch` alone, and a local
`container` or `worktree` job box is built by `factory.build_runner` with no minted token (the
worktree box also strips `BEEVERFORGE_BOX_FORGE_TOKEN` and `BEEVERFORGE_BOX_TRACKER_TOKEN` by
name). A proof is taken only in a local box: `gate_reason` exempts a remote one, and the rehearsal
refuses to build one. So in every box a proof runs in, the job's box receives no minted token
either.

- **The proof box is the job's box.** Both are built from `factory.box_knobs`: the registry's
  `box:` knobs, the `box.env` names and the image's pull credential. A test fails if the proof's
  knobs drift from the job's (#468).
- **The rehearsal gets the same minted credential as the job.** For a local box that is none.
  It does not get the job's other credentials: its box is built in `onboarding/firstrun.py`, not
  from `factory.box_knobs`. It withholds `box.env`, for the reason `firstrun.py` states under
  "THE CREDENTIAL IS THE GUARANTEE". It also passes no pull credential for the image. A rehearsal
  runs only after a passing proof, and that proof pulled the image with the credential, so the
  rehearsal's box finds the image already present unless it was removed in between. That gap
  is left open (#581).
- **A local box is not handed a minted token for `setup:`.** The same box runs agent-written
  code, and the identity's token reaches the forge and the tracker. A private package source on
  a deployment that stores no token is a question about how far a credential reaches, for
  `SECURITY.md`, and is not decided here. (Decided since: the addendum of 2026-12-19 allows it,
  for `setup:` alone, where a project turns it on.)

## Addendum (2026-12-02): the proof asks the harness one question

D3 says the proof runs with "no ticket, no agent, **zero harness tokens**". Issue #740 measured
what that leaves unproven. On a box that runs an image, `box prove` reported "the anthropic route
is complete" and `PROVEN`, and the first job failed at once, before any work, because the harness
in the box could not authenticate ("Unable to verify organization for the current authentication
token"). The token was present and valid: Claude Code 2.1.326 accepted it under the same
organisation requirement, and 2.1.309, the version in that worker image's toolbox, refused it.

D3's checks could not see it. The route station reads which of the route's variables are present
inside the box. The TLS handshake shows that the endpoint answers `curl`. `--version` runs the
harness without its credential. None of them runs the harness with the credential, and only that
shows whether the harness accepts it. So D3 is amended, on both box kinds:

- **One question, inside the box.** After the route station, the proof asks the project's harness
  one read-only, one-word question, through the adapter and the box the job uses
  (`box_prove.box_probes`). The box that runs no image has been asked since 2026-09-11 (#109),
  because its credential is a login that no variable shows. A box that runs an image is now asked
  too, unless the route station already found the route's variables missing: that finding names
  the cause, and there is nothing to ask with. Read-only is each adapter's `ask`: enforced on
  Claude Code, Codex and OpenCode, and by instruction only on Kimi Code.
- **Everything else in D3 still costs zero harness tokens.** "No ticket, no agent" stands: the
  harness is given no work. The TLS handshake stays as the network check that costs nothing. The
  question is the proof's only call to a model.
- **The smallest model tier.** The question runs on the planner tier, the smaller of the two tiers
  a deployment sets (`BEEVERFORGE_PLANNER_MODEL`); `ask` runs that tier on each of the four
  harnesses the core ships. The core names no model of its own. Where a deployment sets no
  planner model, Claude Code answers with its own default and the other three with the model the
  project's tickets run.
- **A short wall.** The harness is stopped after 120 seconds (`box_prove.ONE_WORD_SECONDS`), on
  both box kinds and through any harness that runs its command in the box. Until this addendum the
  question had the wall of a coding pass, four hours.
- **Its cost is recorded as spend**, under the role `prove`, where every other agent call is
  recorded (`observability.job_record.record_one_pass`).
- **Only a refused credential fails the proof.** An authentication failure fails it, with the
  harness's own words and a remedy for the box it is: the sign-in on the machine where the box
  runs no image, the credential and the harness version where it runs one. A rate limit, a vendor
  or network failure, and a harness that does not answer within the wall are advisory: the finding
  is recorded and the proof stands.

A proof is not taken per ticket. It is taken by `beeverforge box prove` and the `box_prove`
action, by onboarding, and by the worker once for each expired proof that holds a pickup
(`BEEVERFORGE_BOX_REPROVE`). That is how often the question is paid for.

`beeverforge box answer` (#129) stays a separate command. It asks with the model the tickets run
and reads a computed answer back, once after an install or an upgrade.

Not decided here: a setting that pins or upgrades the harness version separately from the worker
image, which #740 also asked for.

### Amended 2026-12-19: the worker's own copy is asked too

The question above is asked inside the box, and the passes that judge do not run there: the
pre-flight's sizer, the tech lead, the product role and the judge of its cards run the worker's own
CLI, in a host worktree. The two copies are upgraded apart. Issue #247 measured a deployment whose
toolbox had been upgraded and whose worker still had 2.1.219, which refuses the project's model: the
proof passed and 23 of 23 cards went unsized.

- **The `judging harness` station** asks the worker's copy the same word, through the sandbox and the
  adapter those passes use (`runtime/judging_harness.py`), and names its path and version. It is
  asked once for each harness and model those roles run, with the same 120 seconds and the same
  record of spend.
- **It is always advisory.** A pickup is held by what a job needs. Where the sizer cannot run, the
  door before the lane already decides whether a card waits or starts unsized
  ([ADR-0013](0013-preflight-sizing-effort-budget-recovery.md)).

## Amended 2026-12-13 — a preparation the repository's own files break is the builder's, once

A failing `setup:` stopped the job for a person whatever failed. D3's reason stands — an agent must not
write a change against an environment that does not work — but for one kind of failure the repair IS a
change to the repository: a lockfile out of step with its manifest stopped every card of a project for
a one-line commit.

- **Whose it is comes from the command, its exit code and its output**
  (`orchestrator/setup_failure.py::whose`), never from a model: a refused credential, the network and
  the box say so in words of their own. What cannot be placed is the repository's, because the pass
  that follows is bounded and checked.
- **One pass, then the setup again from its first command.** The pass may change nothing and say the
  cause is elsewhere. Its commit is part of the change, so the gates, the protected paths, the review
  and the pull request see it like any other, and a card whose builder then does nothing has still
  delivered nothing.
- **What stops, stops at the operators** (`RunResult.operators_only`): the park's notice goes out as
  before and names no creator. Its declared cause is the project's when the files are, so nothing
  retries it by itself.
- **The test inventory's baseline** is still the base's after a pass that touched no test, and is not
  taken after one that did.

Not chosen: letting the builder change `setup:` itself. The manifest is what checks the builder, and
the protected paths keep it so.

## Addendum (2026-12-19): `setup:` alone may be handed the machine's identity

The addendum of 2026-11-16 left a repository with a private package source with no way to be
installed in a local box on a deployment that stores no token. The product owner decided (#570): a
local box may receive a credential minted from the machine's identity, for `setup:` only.

- **Off by default, turned on by name.** `box.setup_identity_env` in the operator's registry names
  the variable, and not the repository's manifest: what a credential reaches is the operator's to
  decide. It is refused unless the forge declares `identity: workload`, and for a project with
  `box.cache_volume`: an agent's pass writes into that volume, which every later box mounts, and a
  `setup:` that holds the token could run what it wrote, which nobody merged.
- **The narrowest token the vendor can mint.** A credential row may declare `packages`, a token for
  its package service alone, and then that is the only one handed. None of the shipped rows does, so
  the identity's own short-lived token is handed, which also reaches the forge and the tracker.
- **It lives while `setup:` runs.** One function, `setup_credential.lent`, mints it, hands it to the
  `setup:` commands and then looks for it in the box's files and processes. What it finds, or a look
  it could not make, stops the job before any agent pass. The container box is looked through from a
  container of the platform's own that shares its process namespace, because the box's own tools may
  have been replaced by what `setup:` ran. Any process left running is a find, because it was started
  with the token, so a project that turns this on cannot start a service for its gates in `setup:`.
- **The proof and the job.** `factory.box_knobs` builds both boxes with it and both run `setup:`
  inside `lent`, and so does the readiness check's restore (#1289). The rehearsal, whose box is not built from that function, is handed none, and
  neither is a remote box, whose launcher has its own path.
- **A job hands it over on merged code only**: one that starts fresh from the project's base branch. A
  job resumed after a stop, a CI repair and a card stacked on another check out commits an agent wrote
  and nobody merged, and `setup:` runs what the repository's files say, so they run it without the
  token and the journal says so. The product owner decided this too, with its cost: on a project whose
  `setup:` needs the private source, those attempts fail there and go to the operators. For the same
  reason a `setup:` that fails with the token goes to the operators, not to the builder's one pass
  (the amendment of 2026-12-13): the run after that pass could not be handed it again.
- **The proof is different by the decision itself**: it hands the token to the `setup:` it is asked to
  prove, which during onboarding, or with `box prove --ref`, nobody has merged yet.

**The risk accepted.** `setup:` runs commands the repository declares, so whoever can change them can
read the token while it lives, and a token sent away stays valid until it expires. `SECURITY.md` says
what else can read it and what the check cannot see.

**Not measured.** Whether a given vendor's package service accepts the identity's token. The tests mint
a synthetic one, and nothing here claims it works with any vendor.
