# BeeverForge

**An autonomous software factory.** It takes tickets from your board and returns reviewed pull
requests — planned, implemented, validated by *your* test suite, independently reviewed, and
merged under the policy you chose. Humans stop authorising every step and start evaluating
results; production stays behind a human gate, always.

It is **not a coding agent** — it orchestrates the ones you already use behind one adapter
contract. It is **not a SaaS** — it runs on your machines, against your board, with your
credentials, and no cloud account is required.

[Website](https://beeverforge.com) ·
[Source](https://github.com/BeeverForge/beeverforge-oss) ·
[What works today](https://github.com/BeeverForge/beeverforge-oss/blob/main/docs/STATUS.md) ·
[Releases](https://github.com/BeeverForge/beeverforge-oss/releases)

## One machine, from PyPI

Your own repository and the coding agent you already pay for: **one credential, no Docker, no
account anywhere**. The factory branches from your repository, opens a pull request in it, reviews
the change and fast-forwards your base.

Prerequisites: git, Python 3.12+, and a coding agent's CLI on your PATH, already signed in
(`claude`, `codex` or `opencode` — the coding agents, below, say where each one stands).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install 'beeverforge[runtime]'            # the durable engine's worker runs on the extra

beeverforge init                              # the defaults: your code and your tickets live HERE
beeverforge project init myapp ~/code/myapp   # a path registers as itself — no owner, no board
beeverforge doctor myapp                      # on this door, green IS the prerequisite list
beeverforge box prove myapp                   # nothing is picked up until this is green
beeverforge up                                # the API, the worker and the durable engine
```

`init` answered with its defaults writes `~/.beeverforge/env` and asks for no credential at all:
the harness signs in as you, with the login it already has. `project init` scaffolds
`.beeverforge/project.yaml` in your repository — commit it on your base branch, because that file
is what the factory reads to know how to build and check your project.

`up` serves the API at `http://localhost:8787`, and no page: the panel, with the Board, the job and
the pull request, is [a repository of its own](https://github.com/BeeverForge/beeverforge-panel),
and the guide below says how to open it here. `up` starts the durable engine only when the
`temporal` binary is on your PATH as well, and names whatever is missing. Without the engine
everything attended still works — the API, and `beeverforge poll myapp`, which takes what is in
TO-DO one card at a time — and what waits for it is the human merge gate, park/resume and every
deadline.

The whole door, including what happens to your working tree when a merge lands, is
[docs/setup/one-machine.md](https://github.com/BeeverForge/beeverforge-oss/blob/main/docs/setup/one-machine.md).

## A team deployment, with Docker

The other door: the compose stack, a real forge and a real board, several people watching the same
panel. **Docker, and only Docker** on the host — no Python, no `sudo`, one line:

```bash
curl -fsSL https://beeverforge.com/install.sh | sh
```

The installer resolves the newest release, checks the release's files against their published
checksums, pulls the published images (`ghcr.io/beeverforge/beeverforge-worker`,
`beeverforge-sandbox` and `beeverforge-cli`, pinned to that release) and starts the stack. It
sends nothing anywhere; there is no telemetry in this project.

**Two credentials are irreducible for a real ticket** — the coding agent's
(`ANTHROPIC_API_KEY`, or `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`;
[which one, for which door](https://github.com/BeeverForge/beeverforge-oss/blob/main/docs/ONBOARDING.md#which-credential-for-which-door))
and a forge credential (a PAT to try things out, a GitHub App for real use). `beeverforge preflight`
says what is still missing, one line each with a remedy. Register a project inside the worker:

```bash
cd beeverforge && docker compose --env-file .env.compose exec worker \
  beeverforge project init myapp https://github.com/<owner>/myapp.git
```

**Upgrading** is the same installer with `--force` (and the same `--dir`, if you gave one): it
resolves the newest release, pulls it and restarts the stack. Every value in your `.env.compose`
survives, credentials included, and only the pinned version moves. Your data lives in named
volumes, which only `--uninstall` removes.

Work that is running is not cut: the new worker starts beside the running one, which takes no new
work, finishes what it holds and exits. Until it has, do not run `docker compose up -d` yourself,
which stops it. The first upgrade from a release whose worker cannot do this restarts it as before
([retiring a worker](https://github.com/BeeverForge/beeverforge-oss/blob/main/docs/operations.md#an-upgrade-of-a-compose-installation)).

```bash
curl -fsSL https://beeverforge.com/install.sh | sh -s -- --force
```

The guided first hour on your own codebase is
[docs/ONBOARDING.md](https://github.com/BeeverForge/beeverforge-oss/blob/main/docs/ONBOARDING.md).

## The coding agents

One adapter contract, chosen per project and per role in the registry (`harness:`), and so is the
model each one runs.

| agent | `harness:` | where it stands |
|---|---|---|
| Claude Code | `claude_code` | the default |
| Codex | `codex` | has completed real tickets; its plumbing is not at parity yet (no credential pool, no durable resume across containers) |
| OpenCode | `opencode` | proven end to end; one binary that reaches several model providers, so the provider is a `model:` |
| Kimi Code | `kimi` | **does not run yet** — the adapter is wired and `kimi-code` refuses the way it is started (#362) |

## Optional extras

| extra | what it adds | without it |
|---|---|---|
| `beeverforge[runtime]` | the durable engine's client library, which the worker runs on | `run`, `poll` and the panel work; the merge gate, park/resume and the deadlines wait for it |
| `beeverforge[ingest]` | the product role reads the PDFs in a product's context repository (their text layer; scanned ones need `tesseract` and `pdftoppm` on the machine) | every PDF is recorded as unreadable, by name, and everything else is read |
| `beeverforge[embed]` | the product's memory index searches by meaning, with a model in a folder on your machine — nothing is downloaded | the index answers by exact words, metadata and date, and every search says so |

## Why this one

- **Policies authorise, humans evaluate.** The manifest declares the merge policy, the quality
  floor and the promotion chain; a project with no declared test command is *held*, not "passed".
- **The box is proven before money is spent.** `beeverforge box prove` runs your own `setup:` and
  `validate:` inside the real sandbox before any ticket is picked up.
- **Every stall speaks.** A blocked job parks with executable options for a human; a silent
  forever-wait is treated as the platform's own defect.
- **Provider axes, not provider lock-in.** Tracker, board, forge, CI observer, notifier, coding
  agent and sandbox are independent adapters — GitHub Issues and Projects, Jira, Azure DevOps, or
  the local rows that need no account — chosen per project.
- **An independent review, structurally.** The reviewer can run on a different engine from the
  executor, so "you did not write this code" is true by construction.
- **Honest docs.** What does not work is written down before you decide anything.

## Documentation

- [The documentation map](https://github.com/BeeverForge/beeverforge-oss/blob/main/docs/README.md),
  and [every command](https://github.com/BeeverForge/beeverforge-oss/blob/main/docs/reference/cli.md)
- [What works today, and what does not](https://github.com/BeeverForge/beeverforge-oss/blob/main/docs/STATUS.md)
- [Releases and their notes](https://github.com/BeeverForge/beeverforge-oss/releases)
- [Security policy](https://github.com/BeeverForge/beeverforge-oss/blob/main/SECURITY.md) — report a vulnerability privately, never in a public issue
- [Contributing](https://github.com/BeeverForge/beeverforge-oss/blob/main/CONTRIBUTING.md)
- Licence: [Apache-2.0](https://github.com/BeeverForge/beeverforge-oss/blob/main/LICENSE);
  the [NOTICE](https://github.com/BeeverForge/beeverforge-oss/blob/main/NOTICE) separates
  the free code from the defended brand
