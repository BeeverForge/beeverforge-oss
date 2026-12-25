# The long journey

`make e2e-journey CANDIDATE=<tag or commit>` installs a candidate the way a user does and drives
the synthetic product `harbourline` through it, on a **real model**. It spends money and takes
hours. It is run by hand, and is never part of the test suite. The plan is issue #21: all ten stages
are written and pass against doubles; none of 5 to 10 has run on a real model yet.

| stage | what happens | what is asserted |
|---|---|---|
| 1 install, configure, prove | the candidate's `install.sh`, the stack up, `preflight`, the five repositories registered, `box prove` for each source, the product's staging and production stood up, `preview prove`, `doctor` | preflight, both proofs and doctor are green; every failing finding has a remedy |
| 2 register and onboard | the product's people, `onboard --with-preview`, the proposed pull requests merged, the knowledge refreshed | every source onboarded; the system layer published and reading every source |
| 3 ask | the requester asks; a proposal staged for them is confirmed | one requirement written, proposed, recording who asked |
| 4 accept and break down | the requester accepts, then asks again for the card | cards filed once, each after the ones it builds on, each named in the conversation; no second set |
| 5 start | the admin starts cards until pull requests wait in the web front end and the booking service | each ran in the box, its tests passed; a pull request is open in both repositories |
| 6 preview | the requester opens the preview from the card | one preview holds both changes at their heads; the web front end answers; they are told it is ready |
| 7 adjust | two changes asked for, one after the other | each is a new head and a rebuilt preview, and they are told |
| 8 accept the change | the requester says yes on each card | the yes names the head the preview was built from, and the merge follows |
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
no browser. A card that builds on one not yet merged is started with `force=yes`, so both changes
wait together.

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
| `LONG_JOURNEY_RUNS` | where runs are kept. Default `~/.cache/beeverforge-journey`; Docker must be able to mount it |

The run reads no other credential, and passes nothing else of your shell to the installation.

## What it touches

Each run has its own folder, compose project (`bfj-…`), free ports, work and repository folders and
`HOME`. It leaves an existing installation alone. At the end, also after a failure, Ctrl-C or
SIGTERM, it removes its stack and volumes, the boxes and previews started from its folder, the
images it built, and the file holding the credential. Images pulled for a release stay in Docker's
cache. A process killed outright (`kill -9`) cleans up nothing: remove the `bfj-…` compose project
by hand (`docker compose -p bfj-… down -v`) and delete the run's folder.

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
