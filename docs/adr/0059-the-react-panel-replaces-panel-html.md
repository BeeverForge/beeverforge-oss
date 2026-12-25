# ADR 0059 — The panel is rebuilt in React in a repository of its own, and replaces `panel.html`

- **Status:** Accepted (decided on #547, 2026-11-16, 2026-11-17 and 2026-11-29; being built by the milestone "The new panel" in BeeverForge/beeverforge-panel; the core's compose file starts it by default since BeeverForge/beeverforge-panel#20, with D7's way back for one release, 0.4.0; that release over, the core serves no page: D7's note of 2026-12-25)
- **Date:** 2026-11-17; revised in review on 2026-11-29 (D4's release rules and D7's way back, decided on #547; counts measured again)
- **Implements:** #547, for BeeverForge/beeverforge-panel#2.
- **Relates to:** [ADR-0038](./0038-the-platform-is-complete-channels-are-add-ons.md) D1 (the reference
  surface; D9), [ADR-0043](./0043-the-distribution-is-a-published-image.md)
  (the distribution is a published image; D4 amends it, with dated notes there), #22 (the default
  front end is a module on the API contract; D4 answers how it ships), #272 (answered by
  [ADR-0069](./0069-the-reference-surface-is-the-actions-and-the-reads.md), which amends ADR-0038 D1), and the references to
  `panel.html` in [ADR-0039](./0039-the-action-layer.md),
  [ADR-0051](./0051-one-door-parallel-conversations-one-semaphore-on-work.md) and
  [ADR-0052](./0052-the-owners-view.md), which D9 leaves as they are.

- **Note (2026-12-24, #272):** ADR-0069 amends ADR-0038 D1, which this record left standing: the
  reference surface is the action catalogue and the typed read models, and this panel is their
  reference client. Nothing else here moves.

## Context

The default front end is one file in the core, `beeverforge/api/panel.html`: 6,218 lines and 411,723
bytes (about 133 KB gzip) at 8d9ae51, the commit this record is written against. Measured on one
simulated floor over a minute at rest, on 14 and 15 November 2026, it made 51 API requests on the
floor page and 23 on a line's page, because it re-reads on timers while two event streams and two
sockets are open. On the same days axe found serious problems on both pages, mostly colour contrast.
8d9ae51 (#583, 17 November) has since made the page's text meet AA contrast in both themes; what axe
finds on it now has not been re-measured.

A React panel was built on the public API only (the `/api/v1/` reads, the catalogued actions, the
two SSE streams and the two sockets). Measured the same days, it makes 2 requests a minute on both
pages, has no axe serious or critical finding on the floor, a line, the board or the product room,
and loads about 140 KB gzip of JavaScript on first load. It has only met a simulator.

The core is headless in what it owns: the action catalogue, the read models and their contract; a
front end is a client of that contract (#22). That was the reasoning of this record when it was
written, and is a decision on record since ADR-0069 (2026-12-24). A page served from the core's tree, and its source kept there, is what is left of the time the
panel was the product.

## Decision

**The React panel replaces `panel.html`, and it lives outside the core, in
[BeeverForge/beeverforge-panel](https://github.com/BeeverForge/beeverforge-panel).** The core keeps
`panel.html` until the switch, then for one release as the way back, then it goes.

### D1 — A repository of its own

The panel is `BeeverForge/beeverforge-panel`: public, Apache-2.0 like the core, starting from the
proof of concept's commits. From BeeverForge/beeverforge-panel#21 on, the core's tree holds no
front-end source, no Node toolchain and no npm dependency; until then `panel.html` is in the tree,
the wheel and the worker image. The panel uses the core's public contract only; nothing in the core
is written for it alone.

### D2 — Node 24 LTS and npm, pinned, in the panel's repository

`package.json` declares `engines`, `.nvmrc` names the version, and `package-lock.json` is committed.
The panel's own CI typechecks, lints, runs its unit tests and builds it. A contributor runs it from
that repository: `npm run setup`, then `npm start` beside the rig (D8), or `npm run dev:live` against
a deployment; its README has the steps.

### D3 — The dependency tree is held strictly

- Installs are `npm ci` from the lockfile, in CI and in the image.
- Install scripts are blocked, except an allowlist (esbuild today).
- CI fails on a high or critical `npm audit` finding.
- Every dependency's licence is compatible with Apache-2.0, and the panel's CI is to check it,
  because the core no longer sees that tree. Nothing checks it yet
  (BeeverForge/beeverforge-panel#13).
- A new runtime dependency states its reason in the pull request that adds it.

### D4 — It reaches a deployment as an image of its own

The panel's repository publishes an image that serves the built files and passes every other request
(`/api`, the streams, the sockets, the sign-in, the previews) to the core on the same origin, so the
`__Host-` credential cookie and the sockets work as they do today. The image has no Node at runtime.

**It carries what the core's pages carry by Host and by header.** The core never serves the panel on
a host under `BEEVERFORGE_PREVIEW_DOMAIN`, and it sends `frame-ancestors 'none'` on every page,
because a preview is a page on a sibling host running code nobody reviewed yet and the panel's
buttons merge pull requests and release to production. Neither is a split by path, so the image
holds both:

- The image routes by Host before path: a request whose Host is under `BEEVERFORGE_PREVIEW_DOMAIN`
  goes to the core whole, and the image serves its own files only on the deployment's host.
- Every response it serves carries `Content-Security-Policy: frame-ancestors 'none'` and
  `X-Frame-Options: DENY`, and it forwards `Host` and `X-Forwarded-Proto` as it received them (the
  core reads the second to tell whether a request is secure).
- The core's `test_a_host_under_the_preview_domain_never_reaches_the_panel` and
  `test_the_panel_refuses_to_be_framed` are carried to tests that run against the image, not the
  page. BeeverForge/beeverforge-panel#8 and BeeverForge/beeverforge-panel#13 carry both properties.

**It is pinned by digest.** The core's compose file names the image as
`ghcr.io/beeverforge/beeverforge-panel:<tag>@sha256:<digest>`, where the digest is that of its
multi-arch index (`linux/amd64` and `linux/arm64`), never one platform's. So the release's
`SHA256SUMS` covers what runs, and a core release is tested with the digest it names. The panel's
release publishes an SBOM and a build-provenance attestation, as ADR-0043 requires of every image. It is a fifth image and
the only one `release.yml` does not publish: ADR-0043 §1, §2 and §3 carry a dated note. The guards
that read the compose file's images (the image set, the version row, the services `up` starts, the
upgrade guide's list and `init` on PID 1) learn the fifth image in the pull request that adds it, and
the image-set guard names it as that one exception.

**It has an owner and a rule** (decided on #547, 2026-11-29). Only the panel's release workflow
publishes the image, run by the maintainers of that repository; the core's maintainers own which
digest the compose file names. When a core release is cut and no panel release has passed the core's
tests, the core release keeps the digest the previous release named and its notes say so. It does not
go out with a digest it did not test.

**It can fail to come up.** An image that cannot be pulled or does not start stops
`docker compose up` with the pull or start error, naming the image. The remedy is the way back (D7),
which needs no panel image.

The core's wheel and images carry no panel from BeeverForge/beeverforge-panel#21 on, and `install.sh`
needs nothing new.

### D5 — The contract is pinned to one commit of the core

The panel copies the core's `docs/reference/openapi.json` and `events.schema.json` into its
`contract/` at one commit, named in `contract/core-ref`. Its types are generated from them, and its
test bed installs the core at the same commit. A word or a read the panel needs and the core does
not publish is added in the core first, as a contract any front end may read
(BeeverForge/beeverforge-panel#7), then pulled.

### D6 — The promises the old page's guards hold leave with it

At cfaf329 (29 November), 81 test files in the core read or name `panel.html`, and 78 mutation plans
in `tools/mutations` name it. At 8d9ae51 they were 78 and 75: both grow while the page lives. They
keep holding it while it exists. Before BeeverForge/beeverforge-panel#21 deletes it, each promise is
one of three:

- **carried by the panel's own suite**: a Playwright test for what the page shows or does, a check
  over the panel's source for a rule about text (no vendor name, no former product name, no copy of
  a list the core owns);
- **carried by a test that runs against the image**: the routing and the response headers of D4,
  which a test that drives the page and a check over source text do not see;
- **retired**, with the reason in the pull request, where the new design cannot break it.

Each plan that cuts it goes with the guards it proves: its rows are retired with
`# RETIRED <date>: <why>`, or the plan is declared `SUPERSEDED_BY` the panel's own. Deleting
`panel.html` without that makes `test_every_mutation_plan_can_run` refuse 402 anchors in 75 plans
(measured in a scratch clone at cfaf329).

### D7 — One release of fallback, selected by four rows of `.env.compose`

At the switch (BeeverForge/beeverforge-panel#20) the compose file starts the panel's image on the
published port, with the core behind it and the core's page off, so one panel answers.

For one release there is a way back (decided on #547, 2026-11-29). It starts no panel image and pulls
none: the core's one service, the container the worker addresses, takes the published port with its
page on. The compose file reads it from four rows of `.env.compose`. Each has a default, so a file
that writes none of them gets the new panel:

| Row | What the compose file puts it in | Default | The way back |
|---|---|---|---|
| `BEEVERFORGE_PANEL_REPLICAS` | `deploy.replicas` of the panel image's service | `1` | `0` |
| `BEEVERFORGE_PANEL_PULL` | `pull_policy` of the panel image's service | `missing` | `never` |
| `BEEVERFORGE_CORE_PAGE` | `BEEVERFORGE_DEFAULT_FRONT_END`, in the core's `environment:` | `off` | `on` |
| `BEEVERFORGE_CORE_PORT` | the host port of the core's mapping, on the address `PANEL_BIND` | a port other than the panel's | the panel's published port, `PANEL_PORT` |

The first two go together. Measured with Docker Compose v5.7.1, over stand-in services and a panel
image that cannot be pulled: `deploy.replicas: 0` or `scale: 0` alone still pulls it, and with
`pull_policy: never` beside it, `up` and `pull` succeed and start the core only. On a running
deployment, the rows moved the published port from the panel to the core and back three times.

`environment:` wins over `.env.compose`, so the `BEEVERFORGE_DEFAULT_FRONT_END=on` that
`beeverforge init` writes there today decides nothing at the switch: `BEEVERFORGE_CORE_PAGE` does.
The setting itself keeps its meaning (`on` or `off`) and gains no value. The core's own default stays
`on` until BeeverForge/beeverforge-panel#21, so a core run without the compose file still serves its
page; what changes at the switch is the compose file. The pull request that makes the switch shows a
running deployment taking the way back and returning from it.

One release later `panel.html`, the code that serves it, the setting and the four rows are deleted
(BeeverForge/beeverforge-panel#21).

> **Amended (2026-12-25, BeeverForge/beeverforge-panel#21): D7 has run out.** The release that carried
> the way back is 0.4.0. From the release after it, `panel.html`, the code that served it, the setting
> `BEEVERFORGE_DEFAULT_FRONT_END`, the four rows and the core's second published port are gone, and the
> core serves no page. A row left in an `.env.compose` is not read: `beeverforge init` and the core's
> log name it, and nothing is refused. A deployment that used the rows to run no panel at all, for
> screens of its own, says so in a compose override
> (`docs/reference/building-a-front-end.md`, section 4). The way back to the old page is release 0.4.0.
> The rest of this section is as it was decided.

### D8 — The rig and the simulator are tooling, then they go

The rig (the core's API at `core-ref`, with a registry, board and home of its own, and no engine) and
the factory simulator (the routes only an engine and a worker can answer) live in the panel's
repository. Until the switch they are its development and CI tooling, held to the contract
(BeeverForge/beeverforge-panel#5). They are removed once its browser tests run against the real API
and a real engine in CI (BeeverForge/beeverforge-panel#22).

### D9 — This record does not move ADR-0038 D1; the three records that cite `panel.html` cite it as it was

This record left ADR-0038 D1 as it was; ADR-0069 amended it on 2026-12-24, and from the switch the
reference client it names is this panel. ADR-0039, ADR-0051 and ADR-0052 cite `panel.html` at a function, a line or a timer. Those are
citations of the page as it was when each was written, not decisions: nothing in them moves, so the
dated note `docs/adr/README.md` asks for when a decision moves does not apply, and none of the four
is edited. ADR-0043 is different, because D4 moves a decision in it, and it carries the dated notes.

### D10 — The work is tracked where it lands

The milestone "The new panel" is in the panel's repository. A change the core needs (a word it
publishes, the compose file, the fallback, deleting `panel.html`) is a pull request in the core that
names the panel's issue.

## What this does NOT mean

- **Not two panels for good.** Both exist only until BeeverForge/beeverforge-panel#21, and at the
  switch one answers: the compose file turns the core's page off (D7).
- **Not Node in the core.** It is needed only to work on the panel and to build its image.
- **Not #272.** The record that amends ADR-0038 D1 is ADR-0069, not this one.
- **Not a private interface.** The panel reads nothing another front end could not.

## Considered and rejected

- **`panel/` in this tree** (the 16 November decision). Dropped on 17 November: the core would carry
  a Node toolchain and an npm supply chain it does not otherwise have, and a change to the panel
  would wait for a core release.
- **A compose profile as the way back** (D7). A profile that adds a second service for the core only
  adds: the panel's image is still pulled and started. A profile on the panel's service fails in one
  of two ways, measured with Docker Compose v5.7.1: turned on by `COMPOSE_PROFILES`, a file that does
  not name it starts no panel at all; named by a row that is empty by default, `--profile build`
  drops the panel without saying so.
- **The value of `BEEVERFORGE_DEFAULT_FRONT_END` in `.env.compose` as the selector** (the 17 November
  decision, changed on 29 November). `beeverforge init` writes it as `on` into every file today, so
  the row says nothing about what a person chose, and a core setting cannot change what the image
  answers first.

## Consequences

**Good.** The core keeps one toolchain and no npm supply chain. The panel is released on its own
schedule, under the owner and the rule of D4. A complete front end built outside the core, on the
public contract alone, is the evidence `docs/reference/the-front-end-api.md` and #22 promise.

**Costs and open risks.**

- **The replacement was not at parity when this was decided.** The switch
  (BeeverForge/beeverforge-panel#20) waited on the parity audit
  (BeeverForge/beeverforge-panel#12), the security review
  (BeeverForge/beeverforge-panel#13) and the scenario run against a real deployment
  (BeeverForge/beeverforge-panel#19). **Amended (2026-12-24, BeeverForge/beeverforge-oss#1504):**
  all three are done, and the switch is made. The audit finds nothing of the old page missing. Four
  gaps were known at the decision, each with the issue that closed it:
  - the product room could not switch product (BeeverForge/beeverforge-panel#10);
  - a product-only credential got the product room instead of a read-only board
    (BeeverForge/beeverforge-panel#11);
  - the image did not yet serve the panel at every page address (BeeverForge/beeverforge-panel#8);
  - some server-owned words were still copied (BeeverForge/beeverforge-panel#7).
- **Two repositories move together.** A change to the contract lands in the core, then the panel
  pulls it; until then the panel reads the older contract. `core-ref` makes that lag visible.
- **One more image** to publish, pin by digest in the compose file at each core release, and test
  with it.
- **First load is heavier** than the page it replaces (about 140 KB gzip of JavaScript against about
  133 KB for the whole page, as measured above), and cached after the first visit. With its static
  imports counted, the panel's initial JavaScript was 157.9 KiB gzip on 28 November, under a budget
  of 165 KiB that its CI holds (BeeverForge/beeverforge-panel#6).
- **The core publishes a second port** from the switch until BeeverForge/beeverforge-panel#21. Its one
  mapping is what the way back moves, so beside the panel the core stays reachable on `PANEL_BIND` at
  another port, with its page off (D7).
- **Only proven against a simulator, at the decision.** Real failure modes are not reproduced there.
  **Amended (2026-12-24, BeeverForge/beeverforge-oss#1504):** it was run against a real deployment,
  scenario by scenario, before the switch (BeeverForge/beeverforge-panel#19). Two scenarios were not
  driven there: "address comments" at the merge gate (BeeverForge/beeverforge-panel#471) and a
  production approval (BeeverForge/beeverforge-panel#472).
- **81 guard files and 78 mutation plans to answer for** at cfaf329, before the old page can go (D6).
- **A core run without the compose file serves no page**, from BeeverForge/beeverforge-panel#21 on:
  `beeverforge serve` from a checkout or a pip install has the API, the streams, the sign-in and the
  previews, and no page. That is intended: the core is headless, and the panel's dev server is how a
  contributor gets a page.
