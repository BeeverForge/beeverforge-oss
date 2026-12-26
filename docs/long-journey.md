# The long journey

`make e2e-journey CANDIDATE=<tag or commit>` installs a candidate the way a user does and drives
the synthetic product `harbourline` through it, on a **real model**. It spends money and takes
hours. It is run by hand or by [its workflow](#in-a-workflow), and is never part of the test
suite. The plan is issue #21: all ten stages
are written and pass against doubles; none of 5 to 10 has run on a real model yet.

| stage | what happens | what is asserted |
|---|---|---|
| 1 install, configure, prove | the candidate's `install.sh`, the stack up, `preflight`, the five repositories registered and their rounds turned on, `box prove` for each source, the product's staging and production stood up, `preview prove`, `doctor` | preflight, both proofs and doctor are green; every failing finding has a remedy |
| 2 register and onboard | the product's people, `onboard --with-preview`, the proposed pull requests merged, the knowledge refreshed | every source onboarded; the system layer published and reading every source |
| 3 ask | the project's pickup is turned off; the requester asks, and says yes in the conversation to what is proposed | one requirement written, agreed by that yes, recording who asked |
| 4 break down | the cards follow the yes; the requester asks again for them | cards filed once, each after the ones it builds on; their work and its order told in the conversation; no second set |
| 5 start | the admin starts the first card of the web front end and of the booking service; where that card builds on a later card of the other repository it waits for it, so one repository may start alone | every card is in one of those two, and each has one, or the run ends before a card is started; each ran in the box, its tests passed, its pull request is in its repository |
| 6 preview | the requester opens the preview from the card | one preview holds the waiting changes at their heads; the web front end answers; they are told it is ready |
| 7 adjust | two changes asked for, one after the other | each is a new head and a rebuilt preview, and they are told |
| 8 accept the change | the requester says yes on each card; then each further card of a repository is started, previewed and accepted in turn | the yes names the head the preview was built from, and the merge follows; where the platform keeps the merge for the team because the change loosens the project's own checks, the operator merges that head |
| 9 release | staging deployed; the requester releases; production deployed | staging and then production **answer** with the merged commits; the release tagged them; delivery is said |
| 10 end state | | forge, engine, board and record agree; `doctor` green; no box, preview or zombie left; `certify deployment` writes a pack whose contents, schema and checksums hold |

A judge model reads what the person was shown against [the rubric](../tests/journey/long/rubric.md).
The first stage that fails ends the run. Nothing is retried.

## What holds after every stage

A breach fails the run, with the text, where it was read and when.

- Nothing a person reads carries a traceback, a command line or a forge's field id, and no message
  of the conversation carries delivery jargon (`product/voice.py::jargon_in`).
- Every refusal the run was given says why and what to do (judged).
- The board holds no two cards of one title.
- Board, card record and engine agree (`tests/journey/records.py`); a difference is a breach when
  it is still there three minutes later.
- No ERROR line of `core` or `worker` without one of the platform's `BEEVERFORGE_…` markers. The
  package keeps no list of them: the installed package is read for the markers its error calls
  carry.
- Every message a stage made owed (the cards, the preview being ready, delivery) reaches the
  requester's conversation or the product's room, in their language (judged).

## The product's pipeline

The local forge runs no CI and deploys nothing, so the run plays the product's pipeline: it deploys
staging once the jobs wait on the release, and production after it. The manifests declare both
environments by health address, so the platform checks that they answer, **not which commit they
run**; the run asks the running services that. The preview and staging are opened over HTTP, with
no browser. A card that builds on one not yet merged is started with `force=yes`, so the changes of
both repositories wait together.

The platform assembles no preview of two open changes to one repository, so a second card of a
repository is started only once the first is merged (stage 8). A start that is refused because the
deployment's places are all taken is asked again until one is free.

The requester's goal is one that `harbourline-web` cannot reach alone: they want a number of their
own on a booking, which the service does not keep. Stage 5 ends a breakdown that this run cannot
drive: one without a card in both `harbourline` and `harbourline-web`, or with a card in
`harbourline-pricing` or `harbourline-tracking`, which neither the preview nor the environments
are built from. It says which card.

## What the machine needs

- Docker with the Compose plugin and a running daemon, with room for the images and for several
  containers at once;
- a checkout of this repository set up as [CONTRIBUTING.md](../CONTRIBUTING.md) says
  (`make install`), with `git`, `curl` and `make`;
- network access to GitHub and `ghcr.io`, and to the model;
- for a **commit** candidate, also `sha256sum`, and time to build four images. Its `install.sh`
  runs unmodified, and its two network reads (release assets, `docker pull`) are answered from the
  build. A published release tag installs exactly as its release page says.

No coding agent is needed on the machine: the judge and the requester's wording run in the
installation's worker.

## Variables

| variable | |
|---|---|
| `JOURNEY_CLAUDE_CODE_OAUTH_TOKEN` | a subscription token (`claude setup-token`). Set this one or the next, not both |
| `JOURNEY_ANTHROPIC_API_KEY` | an API key, billed per token |
| `JOURNEY_LANGUAGE` | `en` (the default) or `pt-BR` |
| `JOURNEY_MODEL` | the model of every role, as `project set-model` takes it. Unset: the harness's own default for the credential. The report names it |
| `LONG_JOURNEY_RUNS` | where runs are kept. Default `~/.cache/beeverforge-journey`; Docker must be able to mount it |

The run reads no other credential, and passes nothing else of your shell to the installation.

## What it touches

Each run has its own folder, compose project (`bfj-…`), free ports, work and repository folders and
`HOME`. It leaves an existing installation alone. At the end, also after a failure, Ctrl-C or
SIGTERM, it removes its stack and volumes, the boxes and previews started from its folder, the
images it built, and the file holding the credential. Images pulled for a release stay in Docker's
cache. A process killed outright (`kill -9`) cleans up nothing: remove the `bfj-…` compose project
by hand (`docker compose -p bfj-… down -v`) and delete the run's folder.

## In a workflow

`.github/workflows/e2e-journey.yml` runs `make e2e-journey` on a runner of the project's own, on
the commit about to be tagged (a push to `main` that declares a new final version), on a `v*-rc*`
tag (which starts it on `main`), and on demand:

```bash
gh workflow run e2e-journey.yml --ref main -f candidate=<tag or commit>
```

A tag or a short sha starts a second run named for the whole commit, which is the one to follow. A
candidate is a commit on `main` or `release/*`; anything else is refused before the runner sees
it. The report is the run's artifact `long-journey-report-<sha>`, kept 90 days, and the run is
linked from the tracking issue `Release x.y.z`. **The repository is public, so whoever has a GitHub
account can download that artifact**: credentials are withheld from it, and the product is
synthetic. Whether a release is held on a green run is
[RELEASING.md](RELEASING.md#the-long-journeys-gate).

GitHub-hosted jobs stop at six hours and so does this one. The workflow ends the harness at 315
minutes, so that it takes its installation down and writes the report inside the job's 360; such a
run is red.

### Setting up the runner

1. **A virtual machine of the project's own**, Linux x64, used for nothing else and holding no
   other credential. What runs on it can use Docker, which is root on the machine: treat the whole
   machine as disposable. It needs what [the machine needs](#what-the-machine-needs), GNU `timeout`,
   and outbound network only.
2. **Keep other workflows off it.** A pull request from a fork can write a workflow that asks for
   any self-hosted runner. In the organisation, put the runner in a runner group of its own,
   allowed to this repository only and to the selected workflow
   `BeeverForge/beeverforge-oss/.github/workflows/e2e-journey.yml@refs/heads/main`. In the
   repository (Settings → Actions → General), require approval for the workflows of **all outside
   collaborators**. Do not register the runner until both are set.
3. **Register it** with the label `long-journey`, as a service of a user of its own.
4. **The environment `long-journey`** (Settings → Environments), deployed from `main` only, with no
   required reviewer (the night cannot wait for one). Put in it one secret,
   `JOURNEY_CLAUDE_CODE_OAUTH_TOKEN` or `JOURNEY_ANTHROPIC_API_KEY`. Make the environment before
   the variable: GitHub creates a missing one with no rule.
5. **`LONG_JOURNEY_RUNNER` = `true`** (Settings → Secrets and variables → Actions → Variables).
   Runs start from then on, and each one spends on the model. A runner that is off leaves a run
   queued until GitHub fails it after 24 hours.
6. **The cost cap.** Read the cost of the first two runs in their reports and set the cap from
   them (#21). **It is not built**: there is nothing to set yet, and it is written once those runs
   exist.
7. **`LONG_JOURNEY_GATE` = `true`**, once runs are green: from then on a final needs one.

A job cut off by a cancellation may leave its installation behind: see
[What it touches](#what-it-touches).

## Cost and time

The run fails after **6 hours**. The model's cost has not been measured yet: the first runs do
that, and a cost cap is set from them. The report gives what each source said it spent, and
`unknown` where a call said nothing.

## Reading the report

`<run folder>/report/index.html`, written for a failed run too: the verdict, each stage with its
duration and why it failed, every check, the cost, the conversation, the judge's verdicts with their
reasoning and the rubric's version, the platform's records, and the logs beside it (`logs/`).
`result.json` is the same outcome for a program. Credentials are withheld from every file.

The requester drives the panel's **API**, not a browser, until the browser layer of issue #28 is
in the repository. What the panel draws is not checked, and there are no screenshots.

## Adding a stage

A stage is an object with a `key`, a `title` and `run(run)`, added to `STAGES` in
`tests/journey/long/delivery.py`. It reads what earlier stages left in `run.state`, asserts with
`run.check` / `run.require`, and judges text with `platform.judge`. An invariant is a function of
the run that returns its breaches, listed in `INVARIANTS` of `invariants.py`.
