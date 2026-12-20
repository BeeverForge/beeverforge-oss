# Security policy

## Reporting a vulnerability

Please report suspected vulnerabilities privately via GitHub's **Report a vulnerability**
(Security → Advisories) on this repository:
https://github.com/BeeverForge/beeverforge-oss/security/advisories/new
You will get an acknowledgement within 72 hours. Please do not open public issues for security
reports.

## What counts as security-sensitive here

BeeverForge runs coding agents against real repositories with real credentials, so the
interesting surface is well-defined:

- **Credential reach.** How a workload's environment is built depends on which box the
  deployment runs jobs in, and the two boxes make different promises.

  The **container** box — the default, and what `docker-compose.yml` sets — builds that
  environment by *allow list*: the harness's own model auth
  (<!-- box-allow-list -->`CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`<!-- /box-allow-list -->)
  plus the variable names the project declares in `box.env`. Nothing else crosses, including
  names nobody here has heard of.

  The **worktree** box (`_scrubbed_env`) works the other way round: it starts from the worker's
  whole environment and *removes* the names its deny lists carry — ambient cloud credentials, the
  agent-token pool, and the forge push credential under every spelling `credentials.py` serves
  it. This is not only the local-development path: every judging role runs in a worktree on
  every deployment (the sizer, the tech-lead's chat and its diagnosis, the product module).

  A deny list gives exactly one guarantee, and we state it in the one direction it holds: **a
  name the list carries is removed from the workload's environment; a name it does not carry is
  not.** It is not a claim that no credential reaches the agent, and it could not become one — a
  project may name any variable as its own credential (`token_env: ACME_ADO_PAT`), and a name
  nobody can enumerate is a name no deny list can hold. The container box is the answer to that
  problem, because it enumerates from the other end.

  So this paragraph cannot drift from the code again, here is the measurement. Of every
  credential-shaped variable this core reads, these
  <!-- reach-count -->12<!-- /reach-count --> are the ones a worktree workload can read today:

  <!-- reaches-the-agent -->

  | variable | what it is |
  |---|---|
  | `ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN`, `OPENAI_API_KEY`, `AZURE_API_KEY` | the harness's own model credential. The agent has to reach a model; the deliberate line is that the *failover pool* does not travel with it — only the one active token does. |
  | `AZURE_DEVOPS_PAT`, `JIRA_API_TOKEN` | the shipped default credential for the two non-GitHub vendors. On an Azure DevOps deployment that PAT is the forge credential as well as the tracker's (`docs/setup/azure-devops.md` issues one PAT for both), so there a worktree workload can reach the repository with it — run those jobs in the container box. |
  | `BEEVERFORGE_PANEL_TOKEN`, `BEEVERFORGE_PANEL_TOKENS`, `BEEVERFORGE_PRODUCT_TOKEN`, `BEEVERFORGE_PRODUCT_TOKENS` | the panel's *inbound* sign-in tokens. They authenticate a person to this platform; holding one is being that person to the panel. |
  | `TEMPORAL_API_KEY`, `TEMPORAL_TLS_KEY` | the orchestrator connection's API key, and the path to its client key. |

  <!-- /reaches-the-agent -->

  That table is the **core's**. An installed add-on package brings its own vendor credentials,
  and they reach a worktree workload in exactly the same way — read that package's own policy
  alongside this one.

  That table measures the **environment**. A secret a deployment mounts as a file instead (the
  credential store's `file` kind) is not in any workload's environment, and the worktree box
  withholds the directory's path (`BEEVERFORGE_CREDENTIAL_DIR`). It does not withhold the files:
  they are on the worker's filesystem, readable by the worker's user, and a worktree workload runs
  as that user, so code that knows where to look can read them. The container box mounts none of
  them; a `box.env` name held in a file crosses into it exactly as a variable would, by name.

  An OpenFactory 0.7 variable (`OPENFACTORY_*`) is read under its `BEEVERFORGE_*` name until 1.1,
  and each process of the deployment removes it from its own environment as it starts, before it
  builds any workload's: so a credential set under its old name is withheld exactly when its new
  name is, and no deny list carries the old spelling.

  The **host's push** is a third reach, and it differs by door (`host_push.py`, #386). With a
  forge URL, which carries the push credential, the push reads no git or ssh configuration a job
  could write — not the job's repository's, not the user-level or system git config, not the ssh
  config — so on both boxes a job cannot redirect it or make it run a program. With no forge URL
  the push goes to the `origin` the repository had before the job ran, as the person's own push,
  and keeps the user-level and system git config and the user's ssh config, because the person's
  credential helper, keys and URL rewrites live there. Every host git call the platform makes
  with its own credential (clones, fetches, probes and pushes) consults no configured credential
  helper, so the deployment's token is never handed to one (#744). On the worktree box a job can write those
  files, so what it writes there can redirect that push and name a program it runs; the push runs
  in the workload's own scrubbed environment, so that program runs as the job's user with the
  job's environment, and the credential the push carries is the person's own, which a worktree
  workload running as that user can already read. On both doors the push borrows the job's
  objects directory, and refuses it when it carries an `info/alternates` or `info/http-alternates`
  that names anything (one that is a regular file of at most 4 KiB holding only whitespace names
  nothing, and is accepted), an `alternates` or `http-alternates` anywhere else under `objects`
  (its name compared after Unicode NFC and case folding, so `Info/Alternates` on a
  case-insensitive filesystem is caught too), a directory directly under `objects` whose name is
  only whitespace (where git goes for a blank alternates line), a symlink anywhere under `objects`
  (`objects` itself included), or an entry that is neither a regular file nor a directory. The
  check runs once, just before the push. On the container box the container is paused
  (`docker pause`) from before the check until the push's git calls are done, and nothing is
  pushed if it cannot be paused, so nothing the job left running can plant one in between: there a
  job cannot make the push send another repository's objects through any of those. On the worktree
  box there is no container to freeze, so a process the job left running can still plant one
  between the check and git reading the objects, and make the push send objects from another
  repository on the machine. That process runs as the worker's user, who can already read every
  repository that user can; what it could push is what it could already read. With the local
  forge the push's target is a
  repository on this machine, whose receiving side runs under that repository's own config and
  hooks, with none of the worker's credentials in its environment (#400). When the worker is root and
  the repository belongs to another user, that side (and the side that serves the keep's fetch)
  runs as that owner, in a short environment without the worker's credentials, and the push is
  refused where the owner cannot be used (two owners, a directory the owner cannot enter, a git
  directory of group 0, no `setpriv`). Otherwise it runs as the worker, as before.

  The **rebase before a merge** goes through the same two doors (`host_fetch.py`, #382). The host
  fetches the base and replays the job's commits in a repository of its own, refusing the same
  objects directories and with the container frozen, and reads none of the job's hooks, git
  configuration or attributes. The commits are written into the job's objects, and the box then
  moves the job's own workspace to them by a command run as the job, with hooks and
  `core.fsmonitor` off. That step still runs a filter the job's configuration names, because a
  file kept in Git LFS is written by one: it runs where the job's own commands run, with the
  environment they have.

  **Before a job, on the worktree box** (#400): the box works in the repository cache's checkout, or
  in a person's clone, whose git configuration every earlier job on it could write. The branch a
  job continues and the base it starts from are fetched in a repository of the host's own, through
  the same two doors, and only their objects go into that repository. Every other git call the box
  makes there (the worktree's add, reset and removal, the diff) runs in the workload's scrubbed
  environment with hooks off. A filter or a `core.fsmonitor` program named there can still run
  then, as Git LFS does, with nothing the job's own commands do not already hold. The same
  environment is given to the git the platform runs in three other repositories those jobs can
  write: the cache's served checkout and the hidden copy's clone, reset and checkout, which share
  neither git's configuration nor the working tree's attributes and LFS configuration with each
  other, and whose clone, fetch and remote probe with a forge URL read no user-level or system git
  configuration; the local
  forge's, whose merges, rebases and diffs run in the person's own repository, hooks included; and
  the checkout an onboarding proves before it proposes a manifest, which is then pushed from a
  repository of the host's own. A worktree workload runs as the worker's user all the same, so this
  keeps a credential out of what the platform itself runs; it is not a wall around that user's
  files.

  The **worker image run as one container** (`beeverforge worker --with-panel`) starts the panel
  from the worker's own environment, so the panel's HTTP process holds the worker's credentials —
  the GitHub App key, the model credential — by design: the two run as one user in one container,
  where either process can read the other's environment and files, so stripping the panel's would
  separate nothing. That is why the command will not start an open panel off the loopback (it
  requires a panel sign-in token), and why
  [docs/operations.md](docs/operations.md) lists what to leave out of that container. The compose
  stack runs them as separate containers, the Docker socket in the worker's alone. Both read the
  whole of `.env.compose`, and the panel's process uses the App key or the forge and tracker tokens
  (its pages read the forge and the board with them) and the model credential (it reads a document
  filed from the panel; [docs/operations.md](docs/operations.md) says which of the model rows it
  reads). Whoever controls that process holds them, and every other row of the file.

  Anything that lets workload code reach a credential outside that set is a vulnerability — a
  spelling a deny list misses, a credential in a log line or a diff, a name crossing the
  container box without `box.env` naming it. So is that set growing while this table does not:
  the table is derived and compared against the code by
  `tests/test_the_environment_carries_the_products_name.py`, which fails when the two disagree.
- **The pipeline's control of version control.** The agent must not be able to push, open PRs,
  or merge on its own — those are the framework's acts, under policy. A path that lets generated
  code do them directly is a vulnerability.
- **Gate suppression.** A change that silences a quality gate (`noqa`, `pragma: no cover`,
  `nosec`) must disarm auto-merge and route to a human. A way around that routing is a
  vulnerability.
- **The human gates.** Production release requires a named approver with a password (scrypt,
  salted). Anything that bypasses approver verification is a vulnerability.

## Supported versions

Which release lines receive security fixes, and how a fix is released, is
[docs/RELEASING.md](docs/RELEASING.md) ("A security release" and "A fix on a release branch"):
the latest release always, and an older line only when the release manager decides so. A fix lands
on `main`, and on the release branch of each older line that receives it.
