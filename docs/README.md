# The documentation, and which page is for you

**One path, a set of references, and the design rationale behind them**, for BeeverForge
Community, the open-source edition of BeeverForge. There used to be three
places that looked like a beginning — this README, a quickstart and an "onboarding a project"
page — and a reader had to guess which one was current. There is now exactly one.

## The path

| | |
|---|---|
| **[ONBOARDING.md](ONBOARDING.md)** | **start here.** The guided session: the deployment's environment, the project, your stack, your context, the box proof, the first ticket — and where the agents, the models and the multi-repo shape become yours |
| [setup/github.md](setup/github.md) | the GitHub side, when the path sends you there: the App screen by screen, a personal account's board token, a board by hand |
| [setup/azure-devops.md](setup/azure-devops.md) | the all-Microsoft side: the PAT, the board states, registration by clone URL |
| [setup/foundry.md](setup/foundry.md) | Claude Code on Microsoft Foundry with no API key anywhere: the worker's identity, the role, the registry names, turning key access off |
| [setup/previews.md](setup/previews.md) | a change running before it merges: what the compose stack runs, what a server reached by name needs (a wildcard record, TLS, the domain rule), and how one machine opts in |

## The references — read when you need one, not in order

| | |
|---|---|
| [STATUS.md](STATUS.md) | **what works today**, and what does not. Read before deciding anything |
| [upgrading-from-openfactory.md](upgrading-from-openfactory.md) | **upgrading an OpenFactory 0.7 deployment** in place: what changes, what keeps working and until when, the steps for a compose and a one-machine deployment, and going back |
| [reference/cli.md](reference/cli.md) | every command, what it does, when you need it |
| [reference/configuration.md](reference/configuration.md) | the manifest, the registry, the environment — who owns which setting |
| [reference/health.md](reference/health.md) | `/api/v1/health` for a monitor: every check of the factory and of each project, its threshold, and what to do when it alarms |
| [reference/stops.md](reference/stops.md) | what a stopped job stopped on: every code, who acts on it first, what the factory tries by itself, and how the job goes on |
| [reference/limits.md](reference/limits.md) | every fixed bound that cuts a text or stops work: its value, what happens when it is reached, who is told, and the setting if there is one |
| [reference/metrics.md](reference/metrics.md) | the `job` rows (attempt or ending) and the `gate_run` rows (one run of a check) and the `card_transition` rows (transition or effect): what to count, and by which field |
| [reference/the-client-contract-suite.md](reference/the-client-contract-suite.md) | checking a front end of your own against a release: the manifest, the command, a CI job |
| [reference/product-role.md](reference/product-role.md) | switching on the product owner: context repo, per-person tokens, the release gate |
| [reference/handoff.md](reference/handoff.md) | a producer hands a product to a deployment: the handoff folder, its manifest and answers, the limits, and `beeverforge handoff check` |
| [reference/product-role-evaluation.md](reference/product-role-evaluation.md) | the product role's evaluation battery: writing its cases, running it, reading a score, comparing two runs |
| [reference/product-role-evaluation-cases.md](reference/product-role-evaluation-cases.md) | the evaluation suite's cases, what each one expects and the evidence for it |
| [reference/the-front-end-api.md](reference/the-front-end-api.md) | screens of your own: the credentials, the refusals, every route and the streams a front end may rely on, and the panel ([BeeverForge/beeverforge-panel](https://github.com/BeeverForge/beeverforge-panel)), built on them alone |
| [reference/building-a-front-end.md](reference/building-a-front-end.md) | build your own screens: from the contract to a working example page |
| [reference/integration-contract.md](reference/integration-contract.md) | each release's machine-readable integration contract: the actions, read models, checks, names, addressing rules and GET paths it ships, how to check it, and how to ask what a release has |
| [project.yaml.example](project.yaml.example) | the annotated manifest |
| the `beeverforge-aws` add-on package | putting this on a cloud: the reference deployment and its walkthrough ship with that package, outside this tree — [STATUS.md](STATUS.md) lists what it carries |
| [RELEASING.md](RELEASING.md) | how `main` is released as a patch every night and a hotfix as soon as it is merged, verified and published: optional candidates, release branches, security releases, and the agent that runs it |
| [PRIORITIES.md](PRIORITIES.md) | which issue is worked first: the labels `p0` to `p5`, what each one means, the six questions that choose one, and why `p0` is every issue that blocks the BEP |
| [agents.md](agents.md) | the agent roles the platform runs — what each one can do, what it cannot, and where to change it |
| [developer-guide.md](developer-guide.md) | why an agent was given an instruction, answered by `beeverforge explain`; where a developer or an AI engineer may change what it is given. Every command on it is run by the suite |
| [adr/](adr/) | why it is built this way — 69 decision records |

## What is not in the core arrives as an add-on

The core ships GitHub, Azure DevOps and Jira. Anything else a deployment wants on a provider
axis — another forge, a cloud box, a chat channel — is a separate package that declares its rows
in the `beeverforge.adapters` entry-point group (`<axis>.<kind> = package:builder`, the role axis
as `role.<name>`) and is `pip install`ed into the worker image before the rebuild; nothing in this
repository is edited, an unknown kind still refuses by name, and a built-in row wins a
collision. The two the maintainers build are `beeverforge-aws` (a cloud box, its metrics table,
its session store and the reference deployment) and `beeverforge-slack` (a chat channel).
**Neither is on a public index**: they are built as wheels from the private tree and installed
beside the core by whoever runs the deployment, so a refusal that names one is telling you which
wheel your deployment needs — not a command to type. Anyone may write the same row themselves;
the entry point is the whole contract. **[writing-an-addon.md](writing-an-addon.md) is the
walkthrough** — two files, four commands, and the traps; [core/07-extensibility.md](core/07-extensibility.md)
is the mechanism and the reasoning in full, and [STATUS.md](STATUS.md) lists which paths of this
tree leave with the two packages above.

## Everything else here is for whoever builds on it

[core/](core/) is the core's design rationale — what it is trying to become, where the
core/engine/application line falls, and how a running install gains a provider it did not ship
with. `operations.md`, `architecture.md` and `engineering-lessons.md` are how the platform is run
and why it is built the way it is. None of them is the path a first installation follows, which
is the only reason they are listed last; a contributor is better served by reading them than by
reading the path.
