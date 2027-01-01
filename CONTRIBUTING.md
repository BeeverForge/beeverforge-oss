# Contributing

Contributions are welcome, and the bar is the one the codebase already holds itself to.

## Setting up: from a clone to a green suite

On a clean machine, in this order:

```bash
git clone https://github.com/BeeverForge/beeverforge-oss.git
cd beeverforge-oss
python3.12 -m venv .venv     # any Python >= 3.12 (pyproject.toml's requires-python)
source .venv/bin/activate    # make calls whichever pip, python and ruff come first on PATH
make install                 # install .[dev] and any add-ons using constraints.txt
make lint                    # ruff check beeverforge/ tests/, then shellcheck over the scripts that ship
make test                    # python -m pytest -q
```

The same setup and gates, for a BeeverForge deployment that builds this repository, are in its own
manifest, `.beeverforge/project.yaml`; `beeverforge box prove` reads it from the checkout.

**The `[dev]` extra is not optional.** It carries the test tools (pytest, pytest-asyncio,
pytest-randomly, pytest-xdist, ruff) *and* `temporalio`, because the suite covers the durable
runtime. The suite does not skip what it cannot import: after a plain `pip install -e .`,
collection stops with `ModuleNotFoundError: No module named 'temporalio'` and pytest reports
`Interrupted: N errors during collection`. That is an install without the extra, not a broken
repository.

**What the suite uses besides Python.** None of these comes from pip:

| tool | what uses it | without it |
|---|---|---|
| `git` | the tests build real repositories (`git init -b main`, so git 2.28 or later) and the guards read `git ls-files` | needed |
| `make` | the three targets above, and the guards that run the Makefile to read what it does | needed |
| Docker CLI with Compose plugin | three tests run `docker compose config` over the deployment file; these do not need a daemon | those three tests skip without the CLI |
| Docker daemon running | the installer's end-to-end container and the container box streaming across `docker exec`; the latter also needs the box image built. The live preview tests also BUILD the S1 sample product, so they need `node:20-slim`, `python:3.12-slim` and `postgres:16` from a reachable registry. One test builds the CLI image with a throwaway root certificate in a copy of its context, so it needs `python:3.12-slim`, `docker:28-cli` and `docker/compose-bin:v5.8.1` from a reachable registry, PyPI, and `openssl` on the host | those tests skip when the daemon does not answer, and each names the images it runs: the preview test that a unit network reaches nothing of the host needs `alpine:3`, the installer's end-to-end container `debian:12-slim`, and a test whose image cannot be pulled skips naming it; the live preview tests skip when S1 cannot be built, each naming the image it could not get (CI sets `TEST_REQUIRE_DOCKER=1`, under which the live preview tests fail instead, on a missing daemon too, and so does the preview test that a unit network reaches nothing of the host, which shares their guard and fails with the sentence naming its image when that image cannot be pulled; the other daemon tests still skip). The test that brings up a preview of the long journey's synthetic product (`make journey-product` generates it) and deploys its staging needs `python:3.12-slim` and `postgres:16`, and skips naming the one it cannot have; under `TEST_REQUIRE_DOCKER=1` it fails instead. The CLI image build skips naming the image it could not pull, or `openssl`; under `TEST_REQUIRE_DOCKER=1` a missing daemon or an image it cannot pull fails it instead. One test builds the worker image's `toolbox` stage to read the pinned codex's own `--help`, so it needs `debian:bookworm-slim`, nodejs.org and the npm registry; without a daemon it skips, naming docker and `CODEX_PINNED_BIN` (a codex-cli of the pinned version it reads instead); under `TEST_REQUIRE_DOCKER=1` it fails instead, and a build or a run that fails fails it. The checks that the worker and sandbox images run every Node consumer on the pinned Node, and carry no bundled `tar` below the pinned one, are opt-in: they run the images named by `TEST_WORKER_IMAGE` and `TEST_SANDBOX_IMAGE`, and skip without them or without a daemon. So is the check that every tool and agent CLI starts in the sandbox image at its pinned version, which needs both variables. The check that a preview with a `build:` section builds through the worker image's compose and buildx is opt-in: it runs the image named by `TEST_WORKER_IMAGE` on this machine's daemon, needs `busybox:latest`, and skips without the variable or a daemon |
| Alpine's package repository, reachable from the daemon | the tests that run a job in a real container box and look at what its Python holds build small images on `alpine:3` with `apk add` | those tests skip, naming it |
| `shellcheck` | `make lint` checks `install.sh`, `docker/install-addons.sh`, `docker/install-node.sh`, `docker/replace-bundled-tar.sh` and `scripts/*.sh` with a local shellcheck if there is one, else with `koalaman/shellcheck:stable` in Docker | with neither, `make lint` refuses by name and exits non-zero — it does not skip |
| `sha256sum` | the tests that drive `install.sh` and assemble a release | those tests skip, naming the missing tool |
| Node.js (`node`) | the test that runs the example page of `docs/reference/building-a-front-end.md` | it skips, saying `node is not on PATH` |
| the network, once | the durable-runtime tests start a throwaway Temporal server of their own, and the first run per `temporalio` version downloads its binary (about 65 MB) into the temp directory | setup errors until the binary can be downloaded; this is a hard prerequisite, not a skip |

**Your shell's environment.** The suite deletes the variables that would let a test act on
something real — forge, chat, engine, harness and cloud credentials such as `GITHUB_TOKEN`,
`GH_TOKEN`, `ANTHROPIC_API_KEY` and `CLAUDE_CODE_OAUTH_TOKEN`, and the harness, model and endpoint
overrides — before collection and again before every test (`LIVE_CREDENTIALS` and
`_axis_overrides()` in `tests/conftest.py`). It refuses any connection to a Temporal server a test
did not start itself, so a local compose stack being up does no harm, and it commits under its own
git identity, so a machine with none, or with `commit.gpgsign` on, runs it the same. It also
names a temporary registry before collection and a separate one for every test, so the suite
never reads or writes the registry named by your `BEEVERFORGE_REGISTRY` or the default file in
your home directory. You do not need to unset it. A regression guard runs a known registry writer
and an import-time writer with a sentinel registry and verifies that the sentinel is unchanged.
Before collection it also points `HOME` at a directory of its own, deletes every
`BEEVERFORGE_*`, `TEMPORAL_*` and `OPENFACTORY_*` variable your shell carries, except the names the
platform sets in a box (`BEEVERFORGE_TEST_*`, `BEEVERFORGE_COMMAND_MARK`,
`BEEVERFORGE_JOB_MARK`), and runs every test
and every subprocess a test starts under `LC_ALL=C.UTF-8` with `LANGUAGE` cleared, so a tool's
message reads the same whatever your shell's locale. You do not need to export any of these.

**Running it.** `make test` is `python -m pytest -q`: the whole suite (`tests/`, and
`addons/*/tests` where the tree has them) in one process, in a random order — pytest-randomly
shuffles every run. The same suite across every core is `python -m pytest -q -n auto`; the fixed
order the house rules below also ask for is `python -m pytest -q -n auto -p no:randomly`; one file
is `python -m pytest -q tests/<the file>.py`. A worker holds the parsed package only while the test
module that asked for it runs (`tests/the_tree_read_once.py`: ~260 MB, dropped when the next test
is in another file), so a box running `-n 12` should budget that per worker at its peak, not for
the whole run.

**A test that never ends fails by name.** A test whose set-up, call or tear-down is still running
after ten minutes fails, saying its node id, how long it ran and where it waited, and the rest of the
run goes on. What follows of a test so cut gets a tenth of the limit. The limit is
`--test-limit=SECONDS`; `0` turns it off, which a debugger attached from outside needs
(`breakpoint()` and `--pdb` turn it off by themselves). It needs `SIGALRM`, so there is none on
Windows.

**The `whole_tree` marker.** A test that walks or parses this repository's own tree (`rglob`,
`os.walk` or `git ls-files` over the checkout, directly or through a helper) carries
`@pytest.mark.whole_tree`, or `pytestmark = pytest.mark.whole_tree` where every test in the module
does; a walk of a `tmp_path` or a fixture directory is not marked. A gate on a small box — few CPUs,
little memory — can add `-m "not whole_tree"` to leave those tests out, as the test gate in
`.beeverforge/project.yaml` does. CI still runs them (no job's selection mentions the marker), and a
human merges only after that. Nothing checks the marker itself: a tree-walking test without it
passes, and the small box runs it. So add it yourself when you write such a test.

**Each supported Python.** CI runs the unit tests of a pull request on every Python the classifiers of
`pyproject.toml` list, and the engine and Docker tests on 3.12, except a release's own `version/`
pull request, which runs the whole suite on each as a push to `main` does; the nightly release
starts only from a commit where all of it passed. A failing job names its Python: `unit (3.13, 2)`.
A version added to the classifiers is added to the matrices of `.github/workflows/ci.yml`, or
`tests/test_every_python_the_package_names_is_tested.py` fails.

**The shard table.** CI splits the unit run of each Python into four jobs with `--shard=k/4`
(`make test-unit TEST_SHARD=k TEST_SHARDS=4` runs one locally). A shard is whole test files, and a
shard never imports a file another shard owns. The files are balanced by
`tests/shard_durations.json`, the measured seconds of each test file. A file the table does not
list still runs in exactly one shard, picked by its path, so a stale table only costs balance.
The workflow `.github/workflows/refresh-shard-durations.yml` rebuilds it: weekly, and on demand
from the Actions tab (`workflow_dispatch`). It reads the four unit JUnit reports of the latest green
`main` run (each `unit` job writes one, `TEST_JUNIT`, and uploads it with its test ids), runs
`python -m tests.shard_durations --max-unlisted 0.1` on them, and when the table changed pushes it
to a branch `refresh-shard-durations/<run id>` (nothing when it did not). It fails, naming the
files, when more than 10% of the test files are still unlisted after its own rebuild. So do not
refresh the table by hand in a change that adds a test file; the workflow does it. A run that
pushed a branch is green with a warning naming it: open the pull request from the link in the
run's summary, which also gives its title and body, then add the label `no-release-note`. Locally,
from reports you wrote outside the tree: `python -m tests.shard_durations <junit.xml>…`.

**What green looks like.** pytest's last line reads `N passed, M skipped` and some warnings — no
`failed`, no `error` — and `make test` exits 0. Skips are normal and each says why: in this public
tree the tests of the add-on packages skip naming `beeverforge-aws`, the checks held to the
private tree's export list skip saying this is the public tree, and the Docker and Node rows above
skip where those are absent. No failure is known to depend on the machine: on a setup made this
way, a `failed` or an `error` is a finding.

## Reading the system first

The user-facing path (`docs/README.md`) deliberately calls everything else "internal". For a
contributor that is the wrong filter — those pages are your map:

| | |
|---|---|
| [README.md](README.md) §The shape | the package tree in one screen: contracts, adapters, orchestrator, runtime |
| [docs/architecture.md](docs/architecture.md) | how the pieces fit, and the vocabulary the code uses |
| the `beeverforge-aws` add-on package | the durable engine realised on one cloud — poller, workflow, activities, replay — is drawn in that package's own documents, outside this tree |
| [docs/adr/](docs/adr/) | **why** — 69 decision records. Read the one nearest your change before arguing with it |
| [docs/engineering-lessons.md](docs/engineering-lessons.md) | the defects this codebase has actually paid for, with their measurements |
| [docs/STATUS.md](docs/STATUS.md) | what is proven end to end and what is not |
| [docs/developer-guide.md](docs/developer-guide.md) | why an agent is given the instructions it is given — `beeverforge explain` and the cascade it prints — and where a developer or an AI engineer may change them |

The single most useful habit: before changing behaviour, find the test whose NAME states the
property you are about to change. Tests here are named as sentences
(`tests/test_a_secret_is_found_before_the_first_push.py`) precisely so that this search works.

## The house rules, short

- **Run `make lint` before the suite** — `ruff check beeverforge/ tests/`, then shellcheck. A
  lint error here is often a reachability defect (an undefined name is code no test ever ran).
- **Run the suite in both orders**: `python -m pytest -q -n auto` and
  `python -m pytest -q -n auto -p no:randomly` (`make test` is the first, without `-n auto`).
  A failure that depends on ordering is a state leak, not flake — find it, don't reroll.
  CI runs the random order only, so the fixed-order run is yours to make before you push.
  `-n auto` is pytest-xdist, which `make install` installed: the suite is large (the count lives
  in [`docs/STATUS.md`](docs/STATUS.md)) and drops from
  minutes to seconds. If a test passes alone and fails under `-n auto`, that is the same state
  leak, found earlier.
- **Failures speak by name.** Anything a user can hit must refuse with one sentence naming the
  cause and the remedy — never a raw traceback, never a silent no-op. `beeverforge doctor` is
  the bar.
- **Comments say WHY, with the measurement.** The codebase's comments carry dates, exit codes
  and the incident that earned them. Keep that: a claim without its measurement is a claim the
  next person has to re-earn.
- **A guard reads the THING, not text about the thing.** This rule is the price of the one above.
  Because our comments explain a defect at length beside its fix, a guard that greps a file is
  satisfied by the *explanation* of the very thing it forbids — and passes while measuring
  nothing. Six times between 2026-08-29 and 2026-09-03: a sandbox guard kept passing after the
  real `FROM` changed, because the new comment quoted the old line; `test_the_release_attaches_
  what_a_pinned_install_downloads` passed over a release attaching nothing, because the comment
  describing the 404 contained the asset name; two e2e assertions matched `8787` and `remedy` in
  prose; four guards kept reading a workflow step after its logic moved to a script, two of them
  then comparing against an empty set; and one was walked through by a comment written in the
  same session, by the same author, as the guard.

  So: **execute what you are checking, or parse it** — run the script and read its argv, load the
  YAML and read the key. Where you must search text, strip comments first, and prefer asserting
  against a value the code exports over a string you hope is unique. A guard that cannot fail is
  worse than no guard, because it also stops anyone looking.
- **A test gets its git repository from the bed, not from its own `git init`.** Building the
  same repository again for every test was half the suite's time: 2,058 s of 4,246 s summed in the
  2026-11-01 run, in files that run git. `tests/the_git_bed.py` builds each shape once per run,
  shared by every xdist worker, and hands each test a fresh copy. Register its fixture in your
  module (`git_bed = the_git_bed.git_bed`), then ask for `git_bed` and copy a shape:
  `a_served_tree(git_bed, src, dest)`, `a_card_repository(git_bed, dest)`, or your own through
  `git_bed.copy(name, dest, build)`, where `build(where, env)` makes it the first time. A copy is
  yours to commit, push and delete in. A template is never changed: the bed fingerprints every
  template and refuses, by name, one that a test changed in place, both at the next copy and when
  the session ends. `tests/test_a_test_gets_its_repository_from_the_bed.py` counts the bare
  `git init` calls under `tests/` and holds the count at its `BASELINE`. Lower the baseline when
  you move a file onto the bed; never raise it.

## Card ids in comments — `#137`, `C-22`, `#106 item 4`

You will meet these everywhere: about 900 in the package and 1,300 in the tests. They are the
ids of cards on the tracker this repository had before it was public (`C-NN` is the older
scheme, `#NNN` the later one), and they are kept as **provenance**, not as links: the sentence
around the id carries the reasoning and the measurement, the id says which incident earned it.
There is nothing to open, and nothing to update — do not strip them (a purge measured on
2026-08-24 would also have eaten `#189` and `#412` where they are FORMAT EXAMPLES inside prompts),
and do not add new ones from a tracker a contributor cannot see. What a user READS is a different
matter: `--help` screens, conformance findings and log lines carry no card id. No test checks that
today, so read what you write.

## Extending a provider axis

**The walkthrough is [docs/writing-an-addon.md](docs/writing-an-addon.md)** — the two files, the
four commands, the per-axis builder signature and the traps. What follows is the summary.

Every axis is an adapter behind a registry, and an add-on plugs in through the
`beeverforge.adapters` entry-point group without editing this repository: a package declares
`<axis>.<kind> = package:builder` (the role axis as `role.<name>`), its rows join the registry's
table at lookup time, a built-in row wins a collision, and an unknown kind still refuses by
name. The axis names an entry point may use are `beeverforge/plugins.py::AXES` (board,
board_setup, box, box_runner, channel, ci, credential, credential_store, document_source,
embed, event, extract, forge, harness, identity, knowledge_source, lock, metrics, notifier,
preview, role, session_store, token_pool, tracker, trigger), and
`tests/test_a_stranger_can_add_an_adapter.py` holds that list equal to what the registries ask
for — see [docs/core/07-extensibility.md](docs/core/07-extensibility.md), including §10's
ledger of what is core and what is vendor-owned. The core ships GitHub, Azure DevOps and Jira;
the maintainers' own cloud box and chat channel are add-on packages of exactly this shape
(`beeverforge-aws`, `beeverforge-slack`), and [docs/STATUS.md](docs/STATUS.md) says which paths
of this tree leave with them. Run your adapter against the
conformance suite: `beeverforge conformance-adapter <kind> <pkg.module:attr>`, where `<kind>`
is any row of `beeverforge/conformance/adapters.py::CHECKS` (every port has one — the
`--help` text lists them) and the target may be an instance, a class, or a zero-argument
factory function. An instance that does not satisfy its port is refused by name, listing the
methods it lacks — it is never called.

## Four ways to break a seam, none of which look wrong at the time

Each of these is a real failure mode this codebase is exposed to, and each has been proposed
here at least once.

**Stub adapters, written to "prove" agnosticism.** ADR-0022 refused to create an empty
`gitlab.py` precisely because *"an empty module nothing exercises is this repository's
signature defect."* The pressure is real — a shelf of half-adapters reads well in a README —
and two working providers beat eight stubs. The conformance suite is what makes the refusal
legible: no green run, no listing.

**Widening a port because a provider has a feature.** The channel port has three methods
because the core calls three things. When someone asks for reactions or message editing, the
question is not *does that provider support it* but *does the core call it*. A capability that
grows because a provider has a feature is a leak with a Protocol on it.

**Freezing a port's shape before its second implementation.** A port with one implementation is
that implementation's shape wearing a general name. An axis is agnostic when it is born with
two, which is the ADR-0022 bar — and it is why `beeverforge conformance-adapter` exists before
any interface here is called settled.

**Splitting a change across repositories so the split can be announced.** Two repositories
multiply the cost of every cross-cutting change. The add-on packages are separate because their
code belongs to one provider and the entry-point group already carries them, not because a
second URL reads as more modular.

## Issues and their priority

**Every open issue carries one priority label, `p0` to `p5`, and work is taken in that order.**
`p0` is every issue that blocks the BEP, the BeeverForge Enterprise Platform, and it is always
first. [docs/PRIORITIES.md](docs/PRIORITIES.md) says what each label means, the six questions that
choose one, and who may set `p0`. Label an issue when you open it, and give it no milestone: the
repository has none, because `main` is released every night. A finding that would be `p4` or `p5`
is a comment on #1336, not an issue, and an issue split into parts
is closed when its last part merges.

## Pull requests

Small and focused beats large and mixed. State what you measured, not just what you changed.
CI runs the same ruff + pytest you ran locally.

**Size and criteria.** One pull request is about 500 changed lines or fewer, tests included,
split by user-visible behaviour rather than by layer, and each part is releasable on its own. An
issue's criteria name its upgrade over existing data, its failure and cleanup paths, its real
conditions, proven by a test CI runs, and its release note, or say "n/a because ...", and each
child of a split carries its own. Real conditions means the criterion names a test CI runs in
which everything the project controls is real where the change touches it: git repositories (a
real base and branch), subprocess gates, files, the container box (skipped by name when no
daemon or image is available, like the real-daemon tests), and the poller, pre-flight and split
loop through `beeverforge/testing/local_flow.py`. Only third-party services (forge, tracker,
model) are faked, and only with fakes that pass the shared adapter contract tests,
`tests/test_every_forge_and_every_tracker_keeps_the_same_contract.py` and
`tests/test_every_forge_yields_the_same_change_request_and_release_fields.py`. The pull request
lists the platform actions or reads the change relies on and how each failure is handled. A
criterion never asks for a manual run, a run on a live lane or instance, or a run "recorded in the
pull request": a developer cannot produce one, so the card would wait for a person. Live behaviour is
watched on the project's own running instances after release. What a part leaves undone goes
into the next part's criteria, never a loose follow-up. A review finding inside the issue's
scope is fixed in the same pull request, not filed as a new issue. The factory's planner,
executor and product role read the whole of it in `.beeverforge/guidelines/stories.md` and
`.beeverforge/guidelines/review.md`.

**Every pull request targets `main`**, even a fix a released version needs: `main` is released as
the next patch every night, and a fix that cannot wait ships as a hotfix as soon as it is merged.
[docs/RELEASING.md](docs/RELEASING.md) is the whole process.

**A pull request that changes behaviour carries its release note**: the line a person installing
the release will read about it, in a file of its own, `changes/<issue>.<type>.md`. The reviewer
reads the line with the change, and the release assembles the lines into `CHANGELOG.md` and the
release page; nobody rewrites them later. For example, `changes/531.fix.md`:

```markdown
**A release candidate's page installs the candidate.** It printed the one-line install, which installs the latest final release, so its testers installed the previous version.
```

- `<issue>` is the issue the pull request closes. When it closes none: a builder that works from a
  card whose key is not a number of this forge (`ABC-12`) names the file by that key,
  `changes/ABC-12.fix.md`, which it knows before the pull request exists and which no other card
  uses. The release notes give that line the number of the pull request that merged it, and never
  print the key. A person who opens the pull request first may use its own number. **Never
  guess the number of a pull request that does not exist yet**: another takes it first, and the two
  conflict. The check `release-note` refuses a number that is neither the pull request's own nor an
  issue its description closes (`Closes #531`), and says which name to use.
- `<type>` is where a reader looks for it: `highlight`, `behaviour` (new or changed behaviour),
  `fix`, `security`, `upgrade` (what an existing installation must do or will notice) or
  `limitation` (what does not work yet, and the workaround).
- **One sentence or paragraph per line, however long**: the release page shows a line break inside
  a paragraph as a break. A `- ` line under it is a sub-item.
- **No number in the text**: the assembly adds `(#531)` from the file name, and the check refuses
  a line that ends with its own, which would read twice.
- **A pull request that changes only documents or tests carries no fragment**: ask for the label
  `no-release-note` instead.

The check `release-note` says which pull request carries neither, and names a fragment it cannot
read. `python3 scripts/release_notes.py preview <version>` shows the notes as they stand.
[docs/RELEASING.md](docs/RELEASING.md), "The release notes", has the whole of it.

**Your machine is not the reference.** Anything optional that lives outside the clone — a
directory of sample projects, a credential, a running daemon — must make a test SKIP at run
time, never change what is collected. A module that resolves such a thing at import can raise
during collection, and one module raising takes the whole suite with it: that happened here on
2026-08-06 and CI executed zero tests for fifteen days while every laptop stayed green.
`tests/test_ci_runs_what_we_run.py` is the guard, and `tests/demo_projects.py` is the pattern.
The identity guards follow it: they scan for synthetic shapes on every machine and union a
gitignored real list (`tests/.identity-forbidden.txt`) when a maintainer's machine has one — the
list is optional on every run, a fork never holds it, and writing it in CI from a repository
secret is a later, optional convenience rather than a gate.

## Semantic review

The BeeverForge Verification Lab (BVL) reviews every pull request that is not a draft, once CI's
`test` has passed on its head. It reads the change against what was agreed, and leaves one comment
with its findings and the check `BVL OSS Review` on the commit. Each push is reviewed again. While
`test` is running or red, the review waits.

What was agreed is a linked issue, or a comment on it, by somebody who can write to this repository
or by the BeeverForge factory app. Without one, the pull request's own description counts when its
author can write here, so say in it what the change has to do.

`test` and `BVL OSS Review` are required on `main` and on `release/*`, and the rulesets take `BVL
OSS Review` from the BVL's GitHub App alone. In January 2027 the reviews move from one App,
`bvl-beeverforge`, to another, `beeverforge-verification-lab`: the rulesets name the one that counts
now, and a check of the other does not let a merge through. Only a pass does: changes requested, an
inconclusive review and one that could not finish do not. The nightly
release's own pull requests are reviewed like any other ([docs/RELEASING.md](docs/RELEASING.md)).

A maintainer asks for another review in the BVL, on the repository's page, with **Review again**.
What the review checks is edited there too, with versions.

**The Opus review is off.** Its workflow, `.github/workflows/opus-semantic-review.yml`, is kept
disabled for a while so that there is a way back: enable the workflow, require
`opus/semantic-review` in both rulesets in place of `BVL OSS Review`, and revert the change that
made the nightly release wait for `BVL OSS Review`.

## Licensing, and why there is no CLA to sign

This project is Apache-2.0 (`LICENSE`), and **Apache-2.0 §5 already settles what happens to your
contribution**: unless you say otherwise in the pull request, anything you submit for inclusion is
under those same terms. That is the whole agreement — there is no contributor licence agreement to
sign here, and none is planned.

**You keep the copyright on what you write.** The line in `LICENSE` and `NOTICE` reads
*"Copyright 2026 The BeeverForge Authors"*, which is a collective label for everyone who has
written part of this — not a transfer to anybody. Nothing is assigned to a company, and there is
no company holding it.

Two things travel with the code and may not be dropped from a fork (§4(c) and §4(d)): the
copyright notices, and the `NOTICE` file. `NOTICE` is also where the name is reserved — the code
is free, the mark is not — and that split is deliberate rather than an oversight. A restrictive
licence would buy protection against a hyperscaler reselling this, which is a problem the
project does not have, at the cost of the adoption it is trying to buy. What is worth defending
is the mark, and the mark is only worth defending because the conformance suite gives it
meaning. So anyone may fork; only a build that passes the published suite
(`beeverforge conformance`, `beeverforge conformance-adapter`) may be called BeeverForge.
