# Releasing BeeverForge

How a version of BeeverForge goes from `main` to the people who install it. It is written for the
maintainer who tags a release, the **release manager** for that release. They follow this page by
hand or through the `release-manager` agent (`.claude/agents/release-manager.md`), which executes
it step by step and stops before every step that cannot be undone.

## A patch every night, a minor by hand

BeeverForge is a beta (0.x). What `main` carries reaches the people who install it the same night.

- **Every night, `main` is released as the next patch** (`0.3.0`, then `0.3.1`, …), with everything
  it carries (#917).
  - The release starts from `main`'s last commit and needs a green CI on that commit.
  - A pull request on `main` declares the version and assembles its notes, and its merge commit is
    tagged.
  - A night releases when anything merged into `main` since the last release (#909): a pull
    request with a fragment, or one labelled `no-release-note`. Only a night where nothing merged
    but the release's own pull requests releases nothing.
  - **Every release's notes end with "Issues closed since vX.Y.Z" and "Merged since vX.Y.Z"**:
    every issue delivered since the release before, by its own title, then every pull request
    merged, so the maintainers can follow every day what went into `main`
    ([The release notes](#the-release-notes)).
  - It is a final with no candidate, so it is **Latest** as soon as it is published.
- **A hotfix is released as soon as its fix is merged on `main`**, for a fix that cannot wait for
  the night. It takes the same number the night would, the next patch of the last release (`0.3.1`
  after `0.3.0`), and what tells it from the night is that it carries fixes only
  ([A hotfix](#a-hotfix)). The next night's patch carries the fix as well.
- **A minor is a release made by hand.** No night produces one: the release manager decides it,
  and takes the steps of [Making a release](#making-a-release) with `x.(y+1).0`.
- **A published release is never changed.** What it lacks goes into the next release.
- **A release branch is rare.** It is cut, from the last tag of its line, only when it is needed:
  - for a hotfix that cannot ship from `main`, because `main` already carries more than fixes;
  - for a fix to a line `main` no longer carries.
- **A candidate (`-rc.N`) is optional**, at the release manager's call: for a change worth trying on
  a real installation before everybody gets it.

**The nightly release runs by itself**, from `.github/workflows/nightly-release.yml`, at 02:00 in
Lisbon (`Europe/Lisbon`), summer and winter: [The night, by itself](#the-night-by-itself). A
scheduled function outside GitHub starts it at 02:05 in Lisbon, as a GitHub App of its own, and
GitHub's schedule is its fallback. Nobody gives it a go: its checks stand in for one. It takes the steps of
[Making a release](#making-a-release), which are also the steps of a release made by hand.

When a release is made by hand (a candidate, a hotfix that needs a release branch, a night the
workflow could not finish), every step that cannot be undone (a branch, a tag, a merge, a
publication, a setting) waits for the release manager's explicit **go**. By hand or by the
workflow, every result is written in the release's **tracking issue** (`Release x.y.z`), so anybody
can see where the release stands and pick it up from there.

### The words this page uses

| word | meaning |
|---|---|
| **candidate**, **rc** | `vx.y.z-rc.N`, a release published so it can be tried before the final. It is a **pre-release** on GitHub, `x.y.zrcN` on PyPI, and is installed only by naming it. |
| **final** | `vx.y.z`, the release everybody installs. On GitHub it is **Latest**. Every nightly release and every hotfix is a final. |
| **nightly release** | The patch `main` is released as every night. |
| **hotfix** | A release of fixes only, the same next patch, as soon as its fix is merged, before the night's. |
| **Latest** | The GitHub release that "the newest version" resolves to: the one-line install, `install.sh` without `--version`, and the site's installer. Never a candidate. |
| **floating tag** | An image tag that moves to each new final release: `:x.y` (the line) and `:x`. A candidate moves neither. `:latest` is no longer published: it stays on v0.4.2's images for ever, so pin a version instead. |
| **release branch** | `release/x.y`, cut only for a hotfix that cannot ship from `main`, or for a fix to a line `main` no longer carries. |
| **backport** | Copying a fix merged on `main` to a release branch, with `git cherry-pick -x`, in a pull request of its own. |
| **fragment** | A file a pull request adds, `changes/<issue>.<type>.md` (or `changes/<card key>.<type>.md`, such as `changes/ABC-12.fix.md`, for a pull request that closes no numbered issue: the notes number it by the pull request that merged it), holding the line the release notes will read for it. At a final release the fragments are assembled into `CHANGELOG.md` and the release page, and removed. |
| **the go** | The release manager's explicit approval of one step that cannot be undone. A go covers that step only. |
| **tracking issue** | The issue `Release x.y.z`: the checklist at the end of this page, with the result of every step. |
| **ruleset** | A GitHub rule on branches or tags (`release/*`, `v*`) that enforces what this page says, whoever runs it. |

## Read-only OSS comparison (#1496)

Until 2026-12-30 23:10:29 UTC, [OSS nightly SemVer simulation](../.github/workflows/nightly-semver.yml)
runs separately after the first successful attempt of a nightly publication. It checks the
tag job and the bot's tracking issue for that run, then reads the matching section of the
tagged changelog. It skips pushes, reruns, hotfixes, missing or ambiguous tracking records
and nights without a publication. Nothing in the release waits for this workflow.

Opus assesses the highest impact in the published notes and list of merges. The report
is limited to that evidence. A compatible new capability in Highlights counts as a milestone.
In beta, milestones and breaking changes suggest a minor. Other compatible additions and
fixes suggest a patch. From 1.0, breaks suggest major and additions suggest minor. Internal
changes alone suggest skipping a release. Uncertain assessments need review.

The Actions summary records the comparison. The Teams Workflows URL for Nightly Releases
is the repository secret `NIGHTLY_TEAMS_WEBHOOK`. The card shows the published and suggested
versions only, flagging incompatibility when found. A delivery failure stays in the simulation
run. The cutoff stops comparisons and notifications even if a run starts late. No rollout
follows automatically.

## Roles

| role | who, today | what they decide or do |
|---|---|---|
| may tag (release manager) | the `release-managers` team (@hcristia, @guilhermelfranco, @robertocsp, @hermesfelipe) and the repository admins | start a hotfix, decide a candidate, finish a release the nightly workflow could not, cut a release branch when one is needed, tag, and give every go. Whoever tags a release is its release manager. The rulesets `release tag creation` and `release branch creation` let only the team and the admin role create a `v*` tag or a `release/*` branch ([One-time setup](#one-time-setup-done-once-per-repository-by-an-admin)) |
| the nightly workflow | `.github/workflows/nightly-release.yml`, writing as the release App | makes the nightly release with no go, and a release a person starts once a release manager lets it through ([The night, by itself](#the-night-by-itself)): it opens the two version pull requests, merges them through `main`'s checks, and pushes the tag. The release App is the one actor besides the team and the admin role that `release tag creation` lets through |
| reviewer | @hermesfelipe | reviews every pull request, the version and backport pull requests included |
| release agent | `release-manager` | checks, prepares the pull requests, runs the rehearsals, previews and assembles the notes. It never tags, publishes, merges or changes a setting without the release manager's explicit go |

## Running it with the agent

The agent is `.claude/agents/release-manager.md`. Claude Code loads it from this repository's
checkout; `/agents` lists it.

**What you need:**
- a checkout of this repository, up to date with `origin`;
- Claude Code;
- `gh` logged in as a maintainer who may tag;
- Docker running, for the upgrade rehearsal and the fresh install;
- the project's virtual environment, for the tests.

The agent's "never without a go" is an instruction to a model; the rulesets are what actually stop
a tag nobody approved.

**Start it as the session itself**, from the root of the checkout, with `claude --agent
release-manager`. It reads this page first, every time, tells you where things stand (the last
tag, what `main` carries since, an open tracking issue) and what comes next. It speaks to you in
the language you write in, and writes everything on GitHub in English.

**Ask in plain words**, for example "Release tonight's patch.", "Preview the notes of 0.6.0.",
"Hotfix 0.6.0 with #812." or "Prepare 0.6.0-rc.1." Before every step that cannot be undone, the
agent stops, says what it will do, on which commit or name, and which checks are green, and waits.
- **Answer "go" (or "pode seguir")** to approve that one step. Anything else is a no.
- **A go covers one step.** The agent asks again for the next.

**From an ordinary session**, `@agent-release-manager preview the notes of 0.6.0` runs it as a
subagent, which works to the end and cannot wait for an answer. Use it for the reversible work
only. For anything that needs a go, start `claude --agent release-manager`, or take the step by
hand.

**Without Claude Code,** this page is the whole process: every step has its command.

## Versions

- **`x.y.z`, pre-1.0 semver.** The nightly release is the next patch of the last release (`0.6.1`
  after `0.6.0`), whatever `main` carries: below 1.0 semver lets anything change in any release,
  so the patch is the counter of the nights and carries features too (#917). A hotfix takes the
  same number and carries fixes only. A minor (`0.7.0`) is a release made by hand, when a
  maintainer decides the line moves.
- **The package declares exactly the tag without its `v`.** `pyproject.toml` and
  `beeverforge/__init__.py` say `0.6.0-rc.1` for the tag `v0.6.0-rc.1` (PyPI normalises it to
  `0.6.0rc1`). The release workflow refuses a tag whose version the package does not declare.
- **Every change of the declared version regenerates the API's description and the integration
  contract in the same commit.** `docs/reference/openapi.json` carries the version as
  `info.version` and `docs/reference/integration-contract.json` carries it as `release`, so a bump
  that leaves either behind fails its drift test and the release check. Write them again with
  `python -m beeverforge.api.openapi` and `python -m beeverforge.api.contract` after editing the
  version line, from an environment `make install` built: `constraints.txt` pins the fastapi and
  pydantic the document is generated with. Bumping either pin is a pull request of its own that
  writes the document again.
- **Between releases, `main` declares the next night's patch as a development version**, so a build
  of `main` never claims to be a release it is not: `x.y.(z+1).dev0` after `vx.y.z` tagged from
  `main`, and `x.y.z-rc.(N+1).dev0` after a candidate. A patch tagged on a release branch leaves
  `main`'s version as it is.
- **A hotfix from `main` takes the version `main` already declares.** The night and the hotfix are
  both the next patch, so the hotfix's version pull request declares `x.y.(z+1)` over
  `x.y.(z+1).dev0`, and the pull request after the tag declares `x.y.(z+2).dev0`. Only a minor
  made by hand moves the version further: after `vx.(y+1).0`, `main` declares `x.(y+1).1.dev0`.

## The release notes

**Every pull request carries the line the release notes will read for it**, and nobody drafts the
notes at release time. The line is written by whoever knows the change, the reviewer reads it beside
the code it describes, and the release only assembles the lines, by a command.

**A fragment** is the file that holds the line: `changes/<issue>.<type>.md`.
- `<issue>` is the number of the issue the pull request closes, or of the pull request itself when
  it closes none. A security fix uses its advisory's id (`GHSA-xxxx-xxxx-xxxx`).
- A pull request that closes no numbered issue may use its card's key instead,
  `changes/ABC-12.fix.md`, which is known before the pull request exists. The assembly gives the
  line the number of the pull request that added the file: the one GitHub links the commit to, in
  the list `--merged` gives it, and the one the merge's subject names when there is no such list or
  the commit is not in it. That needs the history, so a shallow clone is refused with the command
  that completes it, and a merge whose subject names no pull request with the name to give the
  file. After a version pull request is reverted, the line keeps the number of the pull request
  that first added the file. `preview` and a candidate's page show the key and say why, and never
  fail for it.
- `<type>` is the group of the notes a reader looks in:

  | type | heading on the page | for |
  |---|---|---|
  | `highlight` | Highlights | one of the few changes a reader should hear about first; instead of a `behaviour` line, not beside it |
  | `behaviour` | New behaviour | what the product does that it did not do, or does differently |
  | `fix` | Fixes | a defect that no longer happens |
  | `security` | Security | a vulnerability fixed |
  | `upgrade` | Upgrade notes | what an existing installation must do, or will notice, when it upgrades |
  | `limitation` | Known limitations | what does not work yet in this release, and the workaround |

- The text is the line in Markdown, as somebody installing the release should read it, **one
  sentence or paragraph per line** (a release page shows a line break inside a paragraph as a
  break), with `- ` sub-items for detail. It does not carry its number: the assembly adds
  `(#<issue>)` from the file name, and the check refuses a fragment that ends with its own.
- One pull request may carry several fragments, of different types or for different issues.

**The check `release-note`** (`.github/workflows/release-note.yml`) runs on every pull request, and
again when its labels or its description change. It fails when the pull request adds or edits no
fragment and does not carry the label `no-release-note`, and it names every fragment that is
malformed. It refuses a fragment the pull request adds under a number that is neither its own nor
an issue its description closes, because that number is another change's. Three kinds of fragment
keep their name all the same. A backport carries the fragment `main` merged with the original; a
fix made on a release branch itself does not, and is asked. A revert of a version pull request puts
back, as `main` held it before, every fragment the release removed. And a pull request may rename a
merged one: its type corrected, or its card's key replaced by a number. A fragment
named by a key whose type is corrected still names the pull request that added it.

**The label `no-release-note`** exempts a pull request that changes nothing a reader of the notes
would notice: documents only, tests only, process changes, and the release's own pull requests (a
version, the notes brought back to `main`). It is visible to the reviewer, who can question it.

**"Merged since vX.Y.Z" ends every release's notes** (#909). It has one line per pull request
merged into `main` since the release before, oldest first, labelled `no-release-note` or not: its
number, its title, and the issues its description closes (`#895 … , issue #894`), and a commit no
pull request merged, by its short sha. The release's own pull requests ("The package declares …")
are left out. A commit's pull request is the one GitHub links it to (`commits/<sha>/pulls`), not
the number its subject ends with (#1211): a squash merge ends with its pull request's number, but a
rebase merge puts every commit of the pull request on `main` under the subject it had, and one may
end with an issue's number, which is no pull request. So a pull request that put several commits
on `main` is one line, and a commit that ends with an issue's number does not stop the release. A
read of that link that the network drops every try stops the release by name, as the other reads
do. It names issues without a closing word, because the version pull request's
description carries these lines. The nightly release reads the list from GitHub
(`scripts/nightly_release.py`, `merged_since`) and hands it to `assemble --merged <file>`, so
`release_notes.py` stays offline. A version whose pull requests carried no fragment has notes too:
one sentence that says so, then the list.

**"Issues closed since vX.Y.Z" comes before that list** (#912). The issues are what was asked, so
they are listed first, by their own titles. There is one line per issue of this repository that a
merged pull request closes, in the order the issues were delivered, followed by the pull requests
that closed it (`- #894 <the issue's title> (pull request #895)`). An issue closed by two pull
requests appears once and names both. An issue whose title cannot be read is listed by its number,
and the release goes on. When no merged pull request closes an issue, the section says so. The
nightly reads each title with `gh api repos/…/issues/<n>` and hands the issues to `assemble` in
the same `--merged` file.

**The check `release-lists`** (`.github/workflows/release-note.yml`) proves both lists on the
release's version pull request. It reads the history of `main` and GitHub again, up to the commit
the pull request starts from, and fails with the lines that differ. The semantic review sees
neither, so for these two lists it relies on this check. It fails too when somebody edits, before
the merge, the title of an issue or of a pull request that is listed, or the description that
closes an issue: run the release again. A pull request that is not a final version made from
`main` passes at once.

**`CHANGELOG.md`**, at the root of the repository, holds every version's notes, newest first, from
0.1.0 on.

**The commands**, run from the root of a checkout. `scripts/release_notes.py` uses Python's
standard library only:

| command | when | what it does |
|---|---|---|
| `python3 scripts/release_notes.py preview x.y.z` | before a release, or any time | prints the notes the fragments make now; changes nothing |
| `python3 scripts/release_notes.py assemble x.y.z --date <the release date> [--merged <file>]` | in a final's version pull request | writes the version's section at the top of `CHANGELOG.md`, ending with "Merged since" when it is given the list, removes the fragments it used, and prints the notes the release page will carry |
| `sh scripts/release-page-body.sh vx.y.z` | to read a release's page before tagging it | prints how to install it, its images, and its notes (`python3 scripts/release_notes.py page vx.y.z`): a final's section of `CHANGELOG.md`, or a candidate's fragments so far |
| `python3 scripts/release_notes.py check` | CI, on every pull request | the check above |

## Rules that do not bend

1. **A published release is frozen.** Never move, delete or re-push a tag, never re-publish an
   image under a released tag, never edit a released wheel. What a release lacks is a new patch.
2. **Rehearse the upgrade before every tag**, candidate or final (below), on the commit being
   tagged. A final whose only change since a verified candidate is the version line and its notes
   carries that candidate's rehearsal, recorded again for the final. Anything else is rehearsed
   again. It caught #363 before `v0.4.0`: an upgrade that emptied every credential, which two
   tests had pinned as the contract.
3. **A security defect never becomes a public issue or an ordinary pull request.** It follows the
   private advisory path (below). Release first, publish the advisory second.
4. **Every merged pull request carries a fragment or the label `no-release-note`.**
5. **The suite runs with a temporary `HOME`** on every machine that holds a real `gh` login: a
   test once posted 31 comments to a real issue through the operator's credentials (#488).
6. **Only a maintainer who may tag creates a tag or a release branch**, and only on a commit whose
   CI is green.

## The night, by itself

`.github/workflows/nightly-release.yml` releases every night at 02:00 in Lisbon, or as soon after
as GitHub starts it. GitHub's scheduler gives no guarantee: it starts a run late when it is busy,
and drops some, most of all at the start of an hour. On 2026-12-03 it started neither of the two
runs a night then had, and that night released nothing, in silence (#906). So the workflow asks
for a run nine times a night, at minute 17 of every hour from 01:00 to 09:00 UTC
(`17 1-9 * * *`; its cron has no time zone, and 02:00 in Lisbon is among those hours all year).
`scripts/nightly_release.py due` lets through the first run that starts after 02:00 in Lisbon,
however late, and later runs stop there unless the first allowed recovery before merge. It counts
the runs that went past the plan step. A run GitHub dropped does not lose the night. The run
that takes a night also looks at the night before, and when no run went past `due` then, it says
so in the issue `The nightly release did not start`. A maintainer starts the same workflow by
hand, from Actions → nightly release → Run workflow, on `main`: `nightly` is tonight's release now,
and `patch` is [a hotfix](#a-hotfix). Both are the next patch.

**One automatic recovery before merge.** If the version checks time out or `main` moves
twice, the failed version job records permission for the next automatic run to plan again
from current `main`. It must be the night's only automatic plan, on its first attempt,
with the tag job skipped. A second plan uses up the recovery. A refusal, a second red
check, an incomplete job listing or a failure after merge gives no permission. The
existing concurrency group serializes these runs. Recovery waits for GitHub to start
another scheduled run, which can be late.

**Teams alerts.** Set the repository secret `NIGHTLY_TEAMS_WEBHOOK` to the Nightly
Releases webhook used for the SemVer report. The independent `nightly-alert.yml`
reports failed, timed-out or cancelled automatic runs and checks for a published final
release between 02:00 and 06:00 Lisbon time, including on nights with no changes.
A delayed check still reports a missed deadline. GitHub may delay or drop a scheduled
check. An alert delivery failure affects only the alert workflow.

**The night's trigger starts it at 02:05 in Lisbon** (#1136, #1155). Nine runs a night did not
help: GitHub created one a day, 7 to 14 hours late, and on 2026-12-12 none by 13:18 UTC, so v0.3.1
to v0.3.9 were published between 09:09 and 16:43 UTC. A scheduled function in BeeverForge's cloud
account, kept in `beeverforge-infra`, starts the workflow with `workflow_dispatch` at 02:05 in
Lisbon, as a GitHub App of its own: it reads the App's private key, mints an installation token
that lasts one hour and holds `actions: write` on this repository alone, and dispatches
`nightly-release.yml` on `main`. GitHub names the App's bot, `<app-slug>[bot]`, as the dispatch's
actor, and the repository variable `NIGHTLY_TRIGGER` names that login
([One-time setup](#one-time-setup-done-once-per-repository-by-an-admin)). Its run is the night's,
and nothing more:
- only the first attempt of a dispatch by the App's bot is the night's run. Whoever starts the run
  again starts it as their own, and it has the go such a start has, below;
- it is `nightly` whatever its inputs `kind`, `merge` and `issue` say: never a hotfix, and never a
  merge's run;
- it needs no go, as a scheduled run needs none, and its tracking issue says the night's trigger
  started it;
- `due` holds it as it holds a scheduled run: it releases only when no run took its night yet,
  names a missed night before it, and takes its night once its plan step ran, so the scheduled
  runs of that night stop at `due`.

Empty, which is the default, `NIGHTLY_TRIGGER` names nobody, and every run decides what it decided
before: a dispatch by anybody else is a start by hand. The schedule stays as the fallback: a night
the trigger did not start is released by its first scheduled run after 02:00 in Lisbon.

**Whose go a run has.** The night needs none, whether the schedule or the night's trigger started
it. A run a person starts, or a night a person starts again, has the go of whoever may tag:
- an admin's start is a go, because the admin role may create the tag by hand;
- anybody else's waits, before anything is written, in the job `go`: its environment
  `release-by-hand` asks the team `release-managers` for a review, and the run goes on once one
  of them approves it on the run's page. Being able to write here is not being allowed to tag.

`scripts/nightly_release.py go` says which, and the tracking issue says how the release started.
It also reads `release-by-hand` before any job names it, and stops unless the environment deploys
from `main` only, as `release` does.

A go that does not pass (a release manager refuses it, nobody answers before its wait runs out,
or the run is cancelled while it waits) is written in the tracking issue by the job `refused`,
which then closes the issue: nothing was tagged.

**What a re-run asks** (#969). A go is good for the attempt of the run it was given in. GitHub
re-runs the failed jobs, or the ones a person picks, with the jobs after them, and reuses what the
others answered, so `plan` and `go` may not ask anybody again. Each job that writes as the release
App (`version`, `tag`, `after`) therefore asks `scripts/nightly_release.py rerun` before its first
token:
- **An admin's re-run of failed jobs goes on**, because an admin's start is a go. It only finishes a
  release that already had its go, on the commit that already merged, and only once the rehearsal
  has passed on it.
- **Anybody else's stops there**, a release manager's included, as the workflow's token cannot read
  who is in the team. Nothing is written as the App, and the tracking issue says why.
- **Re-run all jobs** runs `plan` again, which reads who started the attempt, and `go` waits for a
  release manager when it has to. Once the version pull request merged, `plan` stops instead, and
  the release is finished by hand, as below.
- An attempt that is missing from what `plan` answered is no go.

A run whose go did not pass has no go to inherit: start the release again, or re-run all its jobs.
An admin can re-run its failed jobs alone, which asks for the go again, and reopens the tracking
issue once it is given. That is for the same night only: a re-run of a version another run released
since stops at `still`.

What a run does, each step being the one [Making a release](#making-a-release) describes:

1. **It plans.**
   - No fragment in `changes/`: the run ends green and says so. A candidate being tried: it waits
     for the final. [Releases frozen](#freezing-releases): a night ends green and says so, and a
     hotfix stops.
   - Otherwise the version is the next patch of the last final tag, for `nightly` and for `patch`.
   - `main`'s CI has to be green on the commit the release starts from. It runs the whole suite on
     each Python the classifiers of `pyproject.toml` list. For a nightly, the plan job uses
     `actions: write` to rerun failed jobs once on the same push to `main`. Each attempt
     has 30 minutes. A second failure stops the night and names the jobs (#1204).
   - A run a person started waits for its go here.
2. **The version pull request**, from `version/x.y.z` to `main`, as the release App: the version
   line, `docs/reference/openapi.json`, `docs/reference/integration-contract.json`, the assembled
   notes, the label `no-release-note`. Its description names #881, what a release's pull request
   may contain, with a closing word. It is built from `main` as it is at the go, so its CI runs the
   whole suite on each Python the classifiers list too: a fix merged after the plan's commit was
   checked that breaks any of them turns this pull request red and nothing is tagged (#1204).
   **The BVL reviews it against #881 as it does any pull request**
   ([Semantic review](../CONTRIBUTING.md#semantic-review)), and so it does the development
   version's (step 5). It merges when every check of its head passed and the review passed, and
   never otherwise:
   - a check that fails is started again once, because one test of the suite is known to fail now
     and then, and a second failure stops the release. The BVL reviews once `test` has passed and
     gives no answer while it is red, so a rerun that turns it green is what gets the change
     reviewed, and the release asks for nothing (#1142). The checks, one retry and the review
     share 55 minutes per head. On #1508 the two CI attempts took 46 minutes together. Each
     rebuild gets a fresh one-hour App token, with five minutes reserved for work outside the wait.
   - the review not passing stops the release: changes requested, inconclusive, or one that could
     not finish;
   - `main` moving while it is checked stops the merge. The branch is built again from `main`,
     once, so the notes carry what merged meanwhile.
3. **The commit to be tagged**: no fragment left in `changes/`, then the upgrade rehearsal, with
   the CLI built from that commit, then [the long journey's gate](#the-long-journeys-gate).
4. **The tag**, pushed by the release App. `release.yml` publishes it as it does a tag made by
   hand; the run waits for it and checks that the release is Latest.
5. **`main` declares the next development version**, in a second pull request of the App, and the
   tracking issue is closed.

**What it leaves to a person:**
- The site's installer (step 4 of [The tag](#4-the-tag)), until
  BeeverForge/beeverforge-website#45.
- A candidate, and a patch on a release branch. The fixed journey is not left to a person: it is
  the job `journey` of CI, and the tracking issue links the run the release relied on.
- The journey with a real model (#21), while [its gate](#the-long-journeys-gate) is off: no release
  is held on it. It has no real forge leg.

**It does not lock `main`.** A pull request that merges after the version pull request is not in
the release. One that merged beside it with a fragment stops the tag (step 3).

**What the network drops is tried again, and nothing else** (#894). A download or a push can fail
on a dropped connection, and at 02:00 nobody starts a run again. So each of these steps runs up to
four times, 15, 30 and 60 seconds apart, and the log says each failed try:
- `git fetch`, the push of the version branch, and the push of the tag. A tag already pushed is
  found up to date;
- the release script's reads of GitHub: `gh api` with no method and no field, `gh run list`, and
  `gh run view`;
- in the rehearsal, the previous release's installer and sums, the pull of its CLI, the build of
  the new CLI, and the pull of a CLI given with `--cli-image`.

A step that writes is never run twice: a comment, a pull request, a merge, a rerun, a commit. A
check that fails is an answer and is not tried again: the installer's sums, its functions, the
upgrade's `init`, a value it lost, a port. A step that fails four times stops the release, which
says why, as below.

**A night that cannot release says why in an issue**, and takes no further step:
- before the release has a tracking issue (a red CI on `main`, a release left half made, a hotfix
  `main` cannot carry), in the issue `The nightly release did not start`, one comment a night;
- after that, in the tracking issue, which then stays open, except when its go did not pass
  (refused, its wait ran out, its job could not start, or the run was cancelled): the issue says
  so and is closed.

A release that stopped after its version pull request merged leaves `main` declaring a final
version that has no tag. The next night does not release over it: finish that release by hand from
[step 3](#3-verifying-the-commit-to-be-tagged), or revert the version pull request.

## Freezing releases

**One switch stops every release, whoever starts it** (#1676): the tag ruleset `release freeze`,
which forbids creating a `v*` tag and which nobody bypasses, admins included. It is kept disabled,
and then it changes nothing. Switching off the workflow `nightly release` is not a freeze: it stops
the night alone, and a release manager who does not know still tags by hand.

**To freeze, or to lift it**, an admin changes the ruleset in Settings → Rules → Rulesets, or with
`active` to freeze and `disabled` to lift:

```bash
id=$(gh api "repos/BeeverForge/beeverforge-oss/rulesets?targets=tag" \
  --jq '.[] | select(.name == "release freeze") | .id')
gh api -X PUT "repos/BeeverForge/beeverforge-oss/rulesets/$id" -f enforcement=active
```

Tell the release managers when you do: by hand, all they would see is GitHub refusing the tag. The
panel has a ruleset of the same name, and each repository is frozen on its own.

**While releases are frozen:**
- **A night ends green and releases nothing**, and its run says why. It has taken its night: a
  freeze lifted in the morning releases nothing by itself that day, and the next night releases
  what `main` carries then. To release before it, start the workflow by hand.
- **A hotfix stops**, started by hand or by a merge, and says why in the issue `The nightly release
  did not start`. Nothing starts it again: once the freeze is lifted, start it by hand.
- **A release already on its way stops** at its go, or just before its version pull request merges.
  That pull request stays open, and the next run takes it up again.
- **A tag pushed by hand is refused**, a candidate's and a release branch's too.

`scripts/nightly_release.py` reads the ruleset before it writes anything. When it cannot read it,
or finds none of that name, the release stops and says so: neither is read as "not frozen".

**What a freeze does not stop:**
- a tag that was pushed before it: `release.yml` goes on, and publishes it;
- the images built from `main` on each merge, which are not releases;
- an admin who disables it. It stops a release made by mistake, or without knowing.

**Enabled between the merge of a version pull request and its tag**, it leaves `main` declaring a
final version that has no tag. Every night then fails on that version, frozen or not, and says so in
the issue `The nightly release did not start` without naming the freeze. Lift it, then finish that
release by hand from [step 3](#3-verifying-the-commit-to-be-tagged): until it is lifted the tag is
refused. Or revert the version pull request, and the nights end green again.

## Making a release

These are the steps of every release. The nightly workflow takes them by itself
([The night, by itself](#the-night-by-itself)). A release manager takes them by hand for a
candidate, and for a night or a hotfix the workflow could not finish.

### 1. Before the version pull request

- **There is something to release.** For the nightly release, `changes/` holds a fragment, or a
  pull request merged since the last tag that is not one of the release's own (the development
  version, notes brought back): `git log --first-parent --oneline vX.Y.Z..main`. A night with
  neither releases nothing, and `assemble` refuses a version with no fragment and nothing merged.
- **Open the tracking issue**, `Release x.y.z`, from the template at the end of this page.
- **`main`'s CI is green** on the commit the release will start from.
- **Read the notes as they stand** and put them in the tracking issue:
  `python3 scripts/release_notes.py preview x.y.z`. A line that reads wrong is corrected by a pull
  request that edits its fragment; the notes are never rewritten by hand.
- **Every pull request merged since the last tag carries a fragment or `no-release-note`.** Each one
  that carries neither gets its fragment in a small pull request, or the label. The check accepts
  that fragment under the small pull request's own number, so its text names the original.
- **What this release removes is in `beeverforge/deprecations.py`.** Each old name the platform
  still reads is one entry there with the release that removes it, and
  `tests/test_what_a_release_removes_is_registered.py` fails once the version reaches that release:
  remove the old path and its entry first. Each version's "Upgrade notes" list every entry's `said`
  and the release that stops reading it. An entry's `paths` are the only shipped files besides the
  compatibility layer allowed an `openfactory` name.

### 2. The version pull request

A pull request on `main` from the branch `version/x.y.z`, titled "The package declares x.y.z", with
the label `no-release-note`. CI knows a release by that branch: under another name, `release-lists`
passes without reading the notes. It holds:
- the version line (the next patch for the nightly release and for a hotfix, the next minor for a
  minor made by hand), and `docs/reference/openapi.json` and
  `docs/reference/integration-contract.json` written again (see [Versions](#versions));
- for a final, its notes, in the same commit:
  ```bash
  git fetch --tags origin main
  GITHUB_REPOSITORY=BeeverForge/beeverforge-oss \
    python3 scripts/nightly_release.py merged x.y.z > /tmp/merged.json
  python3 scripts/release_notes.py assemble x.y.z --date <the release date> --merged /tmp/merged.json
  ```
  The first command after the fetch reads from GitHub, with your `gh` login, what merged since the
  release before; without it the notes lack the two lists, and the check `release-lists` refuses
  them. A patch on a `release/x.y` branch leaves out that command and `--merged`: they read what
  `main` took, and the patch carries what was picked. The second writes the section
  `## x.y.z (<the release date>)` at the top of `CHANGELOG.md`, removes the fragments it used, and
  prints the notes as the release page will carry them: they are the pull request's body. The check `release-note` refuses a final version whose notes are not in
  `CHANGELOG.md`, or whose pull request leaves a fragment behind;
- for a candidate, the version line only: its page reads the fragments so far.

No test and no mutation plan reads a fragment: the final's commit removes the ones it uses. A guard
reads the document a text lives in for good. The reviewer approves the pull request, and it is
squash-merged.

**Merge it as soon as its checks pass.** A pull request that merges on `main` after those checks
ran may bring a fragment the notes did not assemble. If `main` moved since they ran, update the
branch and let them run again: the check `release-note` then refuses the fragment left behind, and
`release-lists` the merge the notes do not list.

### 3. Verifying the commit to be tagged

Every item is run on the version pull request's merge commit, and its result is written in the
tracking issue.

- **For a final, `changes/` holds no fragment at that commit.** One left there merged while the
  version pull request was open: its change would ship in this release, and its line would only be
  in the next one's notes. Do not tag. Revert the version pull request, and open it again from
  `main`.
- **The new version's CLI, built from the commit to be tagged.** No release has published that
  commit yet, so its CLI image comes from one of two places:
  - **`main`'s own build of it.** Every push to `main` publishes
    `ghcr.io/beeverforge/beeverforge-cli:main`, labelled with the commit it was built from. It is
    this commit's build only while nothing else has merged:
    ```bash
    docker pull ghcr.io/beeverforge/beeverforge-cli:main
    docker inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' \
      ghcr.io/beeverforge/beeverforge-cli:main     # must print the commit to be tagged
    docker inspect --format '{{ index .RepoDigests 0 }}' ghcr.io/beeverforge/beeverforge-cli:main
    ```
    Use it by that digest (`…/beeverforge-cli@sha256:…`), which does not move.
  - **Built from the commit**, when `:main` has moved on:
    ```bash
    git worktree add <scratch>/tagged <the commit>
    docker build -f <scratch>/tagged/docker/cli.Dockerfile -t beeverforge-cli:<the commit> \
      <scratch>/tagged
    ```

  Write the commit and the image's digest, or the built image's id, in the tracking issue.
- **The upgrade rehearsal** (rule 2), with that CLI, from the release an installation would
  upgrade from:
  - for a release from `main`, the last final release that was published, which is not the last
    tag when that tag's release was stopped (`nightly_release.py rehearse-from` names it);
  - for a patch on a release branch, that line's last release (`0.5.3` is rehearsed from `0.5.2`).

  `sh scripts/rehearse-upgrade.sh --from v<previous> --to vx.y.z` runs it, from a checkout of the
  commit to be tagged. It builds that commit's CLI itself, or takes `:main`'s by its digest with
  `--cli-image`, and `--report <file>` writes the result as the tracking issue carries it. Its
  steps:
  1. In a scratch directory, write an `.env.compose` with the previous release's published CLI
     (`install.sh --version <previous> --no-run`).
  2. Fill in marker credentials, a moved port and a row added by hand.
  3. Run `init --force` in the new version's CLI image, the way `install.sh` runs it. That is its
     `_cli` function, with:
     - the scratch directory mounted at `/out`;
     - `BEEVERFORGE_HOST_DIR` set to that directory, `BEEVERFORGE_INSTALLER=1`, and
       `BEEVERFORGE_VERSION=vx.y.z` (the version to be tagged);
     - your uid and gid.
  4. Apply the installer's pin step, then `docker compose … config` to read the published ports.
  5. Compare before and after: every value kept, the pin moved, the ports where they were.
  6. Remove the images and the directories.

  Never start the stack, and never touch a live installation.
- **The fixed journey** (`tests/journey/`, `make journey`) is green on the commit about to be
  tagged: the job `journey` of its CI run, whose link goes in the tracking issue. It runs the
  platform on a real engine with scripted models, so it asks no model and reaches no forge. The
  journey with a real model (#21) holds a release only while
  [its gate](#the-long-journeys-gate) is on; it covers its ten stages
  ([long-journey.md](long-journey.md)) and has no real forge leg.

### The long journey's gate

The long journey (#21, [long-journey.md](long-journey.md)) installs the commit and drives it with a
real model, for hours. Two repository variables turn it on, each only at the word `true`, and
**both are unset until a maintainer sets them**:

| variable | unset | `true` |
|---|---|---|
| `LONG_JOURNEY_RUNNER` | `e2e-journey.yml` skips the journey and says why; nothing queues | it runs on the commit about to be tagged, on a `v*-rc*` tag, and on demand |
| `LONG_JOURNEY_GATE` | `release.yml` and the night each say in one line that the gate is off | a final whose commit has no green run is not published |

**The commit about to be tagged** is the version pull request's merge commit: a push to `main`
that declares a new final version starts the run by itself. For any other commit on `main` or
`release/*`:

```bash
gh workflow run e2e-journey.yml --ref main -f candidate=<the commit>
```

A green run is a run of `e2e-journey.yml` from `main` that passed and uploaded
`long-journey-report-<the commit's full sha>`. A run that cannot be read is not green. The report
is that artifact, and the run's link is written in the tracking issue `Release x.y.z`.

With the gate on:

- **`release.yml`** checks before anything is published, and a refusal names the run to look at or
  how to start one. Nothing was published then: once a run is green, re-run the release's failed
  jobs, and do not push the tag again. Candidates are not held.
- **The night** (job `long_journey`) waits for the run on its commit, or starts one when none shows
  up within 5 minutes, and tags nothing without a green one. It waits at most 355 minutes. A run
  that is red is not started again by the night.
- **What it costs in time.** A night is published hours after 02:00, the Teams alert for 06:00
  fires, and the runs behind it, a hotfix included, wait. A night stopped here leaves `main`
  declaring a final with no tag, which the next night does not release over: once a run is green,
  re-run the failed jobs (an admin), or finish by hand from
  [step 3](#3-verifying-the-commit-to-be-tagged), or revert the version pull request.

**A hotfix is held by the same gate.** The run takes hours, so a maintainer may release one without
it, and the tag says so:

- by the workflow: `kind: patch`, with the reason in `without_journey`. It waits for its go as any
  hotfix a person starts, and the reason is written in the tracking issue before that go, which
  approves it too, and later in the tag. A green run that already exists is used, and nothing is
  overridden;
- by hand: a line in the annotated tag's message,
  `git tag -a vx.y.z <commit> -m "BeeverForge x.y.z" -m "Journey-override: <why>"`.

`release.yml` honours the line only for a release whose notes carry fixes alone. **Open for the
maintainers:** whether a hotfix should be gated like this, by a shorter journey, or not at all,
given the 6-hour cap (#35).

### 4. The tag

1. **Tag the merge commit** (release manager's go):
   ```bash
   git fetch origin
   git tag -a vx.y.z <the merge commit> -m "BeeverForge x.y.z"
   git push origin vx.y.z
   ```
2. **Watch the `release` workflow to the end**, then check what it published:
   - the three images, under `ghcr.io/beeverforge/beeverforge-{worker,sandbox,cli}:vx.y.z`;
   - the wheel on PyPI (`x.y.z`, or `x.y.zrcN` for a candidate), with its provenance (the file's
     page on PyPI shows the attestations);
   - the GitHub release, with its assets and `SHA256SUMS`, and the page carrying how to install it
     and its notes, under the install block and the image list;
   - for a final: the release is **Latest**, the floating tags `:x.y` and `:x` point at its images,
     and `:latest` has not moved;
   - for a candidate: the release is **a pre-release and not Latest**, and no floating tag moved.
3. **A fresh install** of the published release: `install.sh --version vx.y.z --no-run`.
4. **For a final, the site serves its installer.** In the `beeverforge-website` repository, run
   Actions → installer → Run workflow (it also runs every hour). Then check that
   `curl -fsSL https://beeverforge.com/install.sh | sha256sum` equals the `install.sh` line of the
   release's `SHA256SUMS`.
   Until that workflow exists (BeeverForge/beeverforge-website#45), open a pull request in
   `beeverforge-website` that replaces its `install.sh` with this release's asset, checked with
   `sha256sum -c` against `SHA256SUMS`, as BeeverForge/beeverforge-website#44 did for 0.2.0; its
   merge deploys the site, and the check above applies.
5. **`main` declares the next night's patch as a development version** in a pull request (see
   [Versions](#versions)), merged right after the tag. Skip this step for a patch tagged on a
   release branch: `main`'s version does not change.
6. **Close the tracking issue.** The repository uses no milestones: the order of work is each
   issue's priority label ([PRIORITIES.md](PRIORITIES.md)).

### A candidate

A candidate is of the next night's patch, `x.y.(z+1)-rc.N`, or of a minor the release manager means
to make, `x.(y+1).0-rc.N`. **While it is being tried, the nightly release waits.** Its final is
released when the release manager decides, by the same steps, and the next night releases as usual
again. A hotfix does not wait.

A candidate is the same steps with `x.y.z-rc.N`. Tell whoever will try it where the release page is,
and to report what they find in the tracking issue. A defect found in it is fixed on `main`, and the
next candidate or the final is a new version pull request on `main`, rehearsed again: what `main`
carries then is what ships.

#### Installing a candidate

Only somebody who names the candidate gets it:

- **A new installation:**
  ```bash
  curl -fsSL https://github.com/BeeverForge/beeverforge-oss/releases/download/vx.y.z-rc.N/install.sh -o install.sh
  sh install.sh --version vx.y.z-rc.N
  ```
  This is the candidate's own installer, the one `SHA256SUMS` lists.
- **Upgrading an existing installation**, such as a staging box:
  ```bash
  sh install.sh --version vx.y.z-rc.N --dir <the installation's directory> --force
  ```
  - `--force` keeps every value in the installation's `.env.compose` and moves only its pinned
    version.
  - Without `--no-run`, the installer starts the stack on the candidate's images.
- **The wheel**, when the release published it to PyPI (its page says so): its exact version,
  `pip install beeverforge==x.y.zrcN`, PyPI's spelling of the candidate. An install of the wheel
  without a version keeps resolving the last final release.
- **Back to the last final release:** restore the backup taken before the upgrade (below). Running
  the upgrade command again with the older tag is **not rehearsed**: what the candidate wrote would
  stay where it is.

#### Backing up an installation before a candidate

Going back from a candidate is not rehearsed, so a test on an installation somebody relies on
starts with a backup, and an installation that misbehaves goes back by restoring it. An
installation is everything `docker-compose.yml` mounts that the stack writes, and the two files
beside it:
- **the files**, `.env.compose` and `docker-compose.yml`. The installer replaces
  `docker-compose.yml` with the candidate's, so both are kept;
- **the Docker volumes**, which Compose names `beeverforge_<volume>` because `docker-compose.yml`
  says `name: beeverforge` (so the volume `beeverforge_state` is `beeverforge_beeverforge_state`);
- **two directories of the host**, which `.env.compose` names:
  - `BEEVERFORGE_WORK_DIR`, a job's files while it runs (unset: `/var/lib/beeverforge-work`);
  - `BEEVERFORGE_REPOS_DIR`, the working clones the worker and the panel share (unset:
    `$HOME/beeverforge/repos`).

`BEEVERFORGE_GUIDELINES_DIR` is mounted read-only: the stack never writes it, so it needs no
backup. `tests/test_a_backup_covers_everything_the_stack_writes.py` holds this list to
`docker-compose.yml`, so a mount added there fails the suite until this section names it.

**The backup**, from the installation's directory:

```bash
docker compose --env-file .env.compose stop      # nothing writes while the copy is taken
cp -p .env.compose .env.compose.backup
cp -p docker-compose.yml docker-compose.yml.backup
for v in temporal_db beeverforge_state beeverforge_toolbox beeverforge_repos beeverforge_logs; do
  docker run --rm -v "beeverforge_$v:/v:ro" -v "$PWD:/b" busybox tar czf "/b/backup-$v.tgz" -C /v .
done
setting() { v=$(sed -n "s/^$1=//p" .env.compose | tail -n 1 | tr -d "\"'"); echo "${v:-$2}"; }
WORK=$(setting BEEVERFORGE_WORK_DIR /var/lib/beeverforge-work)
REPOS=$(setting BEEVERFORGE_REPOS_DIR "$HOME/beeverforge/repos")
tar czf backup-work-dir.tgz -C "$WORK" .
tar czf backup-repos-dir.tgz -C "$REPOS" .
docker compose --env-file .env.compose start
```

**Going back**, if the candidate has to be left:

```bash
docker compose --env-file .env.compose down       # stops it; the volumes stay
cp -p .env.compose.backup .env.compose            # as it was, with the previous pin
cp -p docker-compose.yml.backup docker-compose.yml
for v in temporal_db beeverforge_state beeverforge_toolbox beeverforge_repos beeverforge_logs; do
  docker run --rm -v "beeverforge_$v:/v" -v "$PWD:/b" busybox \
    sh -c "cd /v && find . -mindepth 1 -delete && tar xzf /b/backup-$v.tgz"
done
setting() { v=$(sed -n "s/^$1=//p" .env.compose | tail -n 1 | tr -d "\"'"); echo "${v:-$2}"; }
WORK=$(setting BEEVERFORGE_WORK_DIR /var/lib/beeverforge-work)
REPOS=$(setting BEEVERFORGE_REPOS_DIR "$HOME/beeverforge/repos")
(cd "$WORK" && find . -mindepth 1 -delete) && tar xzf backup-work-dir.tgz -C "$WORK"
(cd "$REPOS" && find . -mindepth 1 -delete) && tar xzf backup-repos-dir.tgz -C "$REPOS"
docker compose --env-file .env.compose up -d
```

- The restored files pin the previous release and describe its stack, so `up -d` runs it again.
- A directory created by root (the old `/var/lib/beeverforge-work` default) is read and written
  with `sudo`.
- The commands were checked on 2026-10-05 on scratch copies: a volume, and the two directories
  read from an `.env.compose` that sets one and leaves the other to its default. The checks
  covered a hidden file, a changed file and a new file. They have not been run on a whole
  installation.

### A hotfix

A fix that cannot wait for the night is released as the next patch of the last release, as soon as
it is merged:

1. **Merge the fix on `main`**, with its fragment, like any pull request.
2. **From `main`, when `main` carries nothing but fixes since the last release:**
   [Making a release](#making-a-release), steps 1 to 4, with `x.y.(z+1)`. Actions → nightly release
   → Run workflow, with `patch`, takes those steps by itself once a release manager lets it
   through ([The night, by itself](#the-night-by-itself)), and refuses when `main` carries more
   than fixes. "Nothing but fixes" reads the fragments in `changes/`:
   - every one is a `fix` or a `security`;
   - or it is an `upgrade` or a `limitation` with the issue number, or the card key, of one of
     those, since that line belongs to the fix.

   A `highlight` or a `behaviour` fragment means `main` carries more than fixes.
3. **Otherwise from a release branch**, because a patch from `main` would carry the features merged
   since the last release: [A fix on a release branch](#a-fix-on-a-release-branch), from the last
   release's tag.

The next night's patch carries the fix as well.

**A label starts the hotfix run for a merged fix.** The repository variable `HOTFIX_LABEL` names a
label, for example `hotfix`. An admin sets it in Settings → Secrets and variables → Actions →
Variables. It is empty by default, and while it is empty a merge starts nothing.
- When a pull request is merged into `main`, its merge is a push to `main`, and the job `merge` of
  `nightly-release.yml` asks the API which pull request's merge made the pushed commit, then
  `scripts/nightly_release.py labelled` whether that pull request carries the label, or closes an
  issue that carries it. Labels are compared without regard to case. If one does, the job starts
  the workflow with `kind: patch`, the pull request's number in the input `merge`, and the issue
  in the input `issue`. A pull request that carries neither starts nothing.
- **Nothing the pull request's author writes counts.** The issues are GitHub's own closing links,
  not words in the description, and an issue counts only when it was closed by that merge: one
  closed before, or still open, does not. A label counts only when the last person who put the label
  on holds the triage role or above; a label an issue form puts on for its author does not.
- Only the merge itself starts anything: a label put on after the merge starts nothing. Start the
  hotfix by hand with `kind: patch` then.
- The run it starts is the hotfix above, unchanged. It asks `labelled` again before it plans, about
  that pull request and the issue it was given, never the description, and stops, saying why,
  when they no longer start a hotfix. It is always `patch`. It
  refuses when `main` carries more than fixes, needs `main`'s CI green on the commit it starts
  from, takes the same next patch as the night's release, and is held back by a candidate being
  tried. **The go stays**: the run waits in the environment `release-by-hand` for a release
  manager, whoever merged the pull request and whoever started the run, an admin included. The
  label only saves the step of starting the run.
- The run's summary and the release's tracking issue say which merge and which label started it.
- Two such pull requests merged close together are one release that carries both. The first run
  waits for its go; at the go it plans `main` again and releases it as it is then, checked as the
  plan checked it (fixes only, the version it planned), so a fix merged meanwhile goes with it.
  The second run waits behind it in the concurrency group, finds nothing merged since that
  release, and ends green, naming the release that carried its merge. A fix merged after the go
  is a release of its own.
- **While a hotfix waits for its go, the night's runs wait behind it**, in the same concurrency
  group, and GitHub keeps only the newest of them waiting. The tracking issue says so: let the run
  through or refuse it. A run a person or a merge started takes the night only when it tagged: a
  hotfix refused at its plan, refused at its go, or stopped at its go because `main` no longer
  plans what it planned, does not take the night, and the night's run releases `main` after it,
  or the night is written down as missed (#906). A night's run that waited behind a hotfix may
  take the place of the second merge's run: that fix then goes with the night's release, or with
  the hotfix's if it is let through.
- Every push to `main`, with the label set or not, makes a run of `nightly-release.yml`: GitHub
  cannot make a trigger depend on a variable. With no label set it is a run whose jobs are all
  skipped. With a label set, only the job `merge` runs, and decides; a push no pull request's merge
  made starts nothing, and the job ends green whether it started a hotfix or not. The night's own
  count of runs leaves those runs out.
- **Why a push, and not `pull_request_target`** (#1207): GitHub blocks `pull_request_target` in a
  public repository unless an Actions event policy allows it, and a run it blocks ends in
  `startup_failure`, with no job and no log. From #982 until #1207 every run a merge made ended so,
  and no merge started a hotfix. No workflow here may name that trigger
  (`tests/test_every_workflow_event_runs_here.py`).
- The pull request of the pushed commit, a pull request, an issue, or the role of whoever put the
  label on, that GitHub does not answer for after the tries every read gets, stops the run by
  name, red, and the run's summary says why;
  start the hotfix by hand then. A login GitHub no longer knows is nobody, and its label no request.
- A label counts as it was at the merge: one put on after the merge starts nothing, even in the
  seconds before the job reads it.
- The run a merge makes, to decide, is in a concurrency group of its own, so it never replaces a
  release waiting in `nightly-release`. It checks out `main`, never the pull request's head, and
  its token can only read and start a workflow.
- **Who may apply the label:** anybody who can label a pull request or an issue here, which GitHub
  gives at the triage role and above. The label is a request and not a go: it starts a run a
  release manager still has to let through, and the guards still refuse what is not a hotfix.
  Release managers decide who may use the label by deciding who gets the triage role. Whether
  a label from a release manager may go ahead without the go is a decision of the maintainers, and
  not made here.
- The input `merge` is for that run alone. Leave it empty when you start the workflow by hand: a
  number there makes the run a merge's, which asks `labelled` about that pull request and waits
  for a release manager's go, an admin's start included.

### A fix on a release branch

A release branch is cut only when it is needed: for a hotfix that cannot ship from `main`, or for a
fix to an older line `main` no longer carries, usually a security fix the release manager decides
that line receives.

1. **Cut `release/x.y` from the line's last tag** (release manager's go), if it does not exist:
   `git push origin vx.y.z^{commit}:refs/heads/release/x.y`.
2. **Backport the fix:**
   - branch from `release/x.y`, and run `git cherry-pick -x <the squash commit on main>`;
   - open a pull request into `release/x.y`, titled `[x.y] <the original title> (#<original>)`,
     with a body that links the original and names any conflict resolved.

   The cherry-pick carries the original's fragment. A fix to code `main` no longer has goes straight
   to the branch, and its pull request says why.
3. **Release `x.y.(z+1)` from the branch.**
   - The version pull request targets `release/x.y` instead of `main`. It declares `x.y.(z+1)` and
     assembles its notes, as [step 2](#2-the-version-pull-request) says.
   - [Verify](#3-verifying-the-commit-to-be-tagged) and [tag](#4-the-tag) its merge commit, without
     the tag's step 5: `main`'s version does not change.
   - The workflow makes every final Latest. When the patch is of an older line than the last
     release, set that release back to Latest on GitHub after the workflow runs.
4. **Bring the notes back to `main`**, in a pull request titled "The notes of x.y.z reach main",
   with the label `no-release-note`:
   ```bash
   git switch -c notes/x.y.z origin/main
   git diff vx.y.z^ vx.y.z -- CHANGELOG.md changes/ | git apply --3way
   git commit -m "The notes of x.y.z reach main"
   ```
   `CHANGELOG.md` may conflict: keep both sections, the newest version first.

The release branches cut under the weekly cycle this page used to describe (`release/0.1`,
`release/0.2`) stay, frozen by the same rulesets. A fix one of them needs follows this section.

### A security release

The repository is public, and `SECURITY.md` forbids public reports, so a security fix never travels
as an issue or an ordinary pull request:

1. **Open a draft advisory.** It is private.
2. **Open the advisory's temporary private fork** and add the reviewer as a collaborator.
3. **Put the fix there:** one pull request into `main`, and one into each `release/x.y` that
   receives it. Its fragment is `changes/GHSA-xxxx-xxxx-xxxx.security.md`, named by the advisory.
4. **Request the CVE.** The number is assigned after the advisory is published.
5. **Merge from the advisory page.** A repository admin's "merge and bypass branch protections" is
   scoped to that merge. Never add a bypass actor to a ruleset.
6. **Release the patch** as a [hotfix](#a-hotfix): steps 2 to 4 of
   [Making a release](#making-a-release) from `main`, or of
   [A fix on a release branch](#a-fix-on-a-release-branch) for each branch that receives the fix.
   Until the advisory is published, every result of those steps (the rehearsal, the checks, the
   decisions) is written in the **advisory**, which is private, and not in a public tracking issue.
   The tracking issue gets them when the advisory is published.
7. **Only then publish the advisory.** Publishing before an installable fix exists teaches the
   flaw to people who cannot yet protect themselves.

Which lines receive security fixes: the latest release always, and an older line only when the
release manager decides so.

### When a release goes wrong

- **A tag the scan stopped** (job `sandbox_image` red): nothing was published, so see
  [When the scan stops a release](#when-the-scan-stops-a-release).
- **A tag whose run failed half way** (images pushed, the wheel not, or the reverse): the version
  is burned. Never re-push the tag or re-publish under it. Fix on `main` and release the next
  version.
- **A wheel published wrong:** yank it on PyPI (it stays installable by its exact version, and
  stops being chosen), and release the next patch. PyPI never replaces a published file.
- **A release that ships a defect:** the next release fixes it, a hotfix or the night's patch
  (rule 1).

### When the scan stops a release

`release.yml` builds the sandbox image, scans it on each architecture and starts its tools **before
it publishes anything**, on a tag (the night's too) and on every push to `main`. A fixable CRITICAL
stops it, and so does a fixable HIGH that `docker/accepted-findings.txt` does not list, or a tool
that does not start at its pinned version. No image, tag of an image, wheel or release page exists
then. The run's annotation names the finding, its package and the remedy, and the report is the
run's artifact `sandbox-image-scan-<arch>`.

- **A Debian or `gh` package:** the next build takes the fix. Re-run the run's failed jobs; for a
  tag that is enough, and it is not a second publication, because there was no first.
- **A pinned tool or a Python package:** move its pin under `docker/` on `main`. The tag's commit
  cannot change, so the fix ships as the next version.
- **A HIGH that cannot be taken:** list it in `docker/accepted-findings.txt` on `main`, for that
  package and version, with the reason. A CRITICAL is never accepted.
- **The tag that stays behind** needs nothing: leave it. The next release takes the number after
  it, and its upgrade is rehearsed from the last version that was published.
- **"trivy produced no report":** the scan could not run (its database did not download, for one).
  Unknown is not a pass: re-run the failed jobs.

`main` is scanned on every push, so a new finding usually shows there before the night. A pull
request is scanned only when it changes `docker/`, the scan itself, or anything in `pyproject.toml`
but its version, so a bad pin shows on its own pull request and a newly published flaw holds up no
other. To look before a release: `python3 scripts/scan_sandbox_image.py <image> <report directory>`,
with Trivy installed (on Linux, `sh scripts/install-trivy.sh <directory>`).

## One-time setup (done once per repository, by an admin)

- **A ruleset on `release/*`** (`release branches`): no deletion, no force-push, and changes only
  through a pull request, merged by squash. As on `main`, the pull request needs no approval, and
  its required checks are CI's `test` and the review, `BVL OSS Review`
  ([Semantic review](../CONTRIBUTING.md#semantic-review)). The ruleset takes `BVL OSS Review` from the
  BVL's App alone.
  - **No "Require linear history" rule.** GitHub checks it over the whole history of a branch being
    created. `main`'s history holds one merge commit, `dd8072e` (#1, from before `main` had the
    rule), so that rule refused the cut of `release/0.5` and would refuse every later one.
    Squash-only merges keep the line linear without it.
- **Creating a `release/*` branch** (`release branch creation`) is restricted, not forbidden, or a
  release branch could never be cut. The ruleset forbids creation, and lets exactly two actors
  through: the `release-managers` team and the repository admin role.
- **Three tag rulesets on `v*`:**
  - `release tag creation` forbids creating a tag, and lets three actors through: the
    `release-managers` team, the admin role, and the release App.
  - `release tags are frozen` forbids updating and deleting one, with no bypass at all, so a
    published release is frozen for admins too.
  - `release freeze` forbids creating one, with no bypass at all, and is kept **disabled**: enabled,
    it stops every release ([Freezing releases](#freezing-releases)). Keep its name: the nightly
    release finds it by name, and stops when there is none.

  Those bypass lists are the whole of who may tag or cut a release branch. They change only by a
  maintainer's decision recorded in an issue, as the release App's is (#879).
- **The release App**, which the nightly workflow writes as. A pull request or a tag made with a
  workflow's own token starts no workflow, so neither the version pull request's checks nor
  `release.yml` would run.
  - A GitHub App of the organisation, private, installed on this repository only. Its
    permissions: `contents: write`, `pull requests: write`, `actions: write` (to start a failed
    check again), and `checks` and `commit statuses` read.
  - Its id is the variable `RELEASE_APP_ID` and its private key the secret
    `RELEASE_APP_PRIVATE_KEY`, both of the **environment `release`**. That environment is deployed
    from `main` only, so a workflow on another branch cannot read the key.
  - It is a bypass actor of `release tag creation` and of no other ruleset. Its pull requests
    merge under `main`'s rules like anybody's, and it cannot move or delete a tag.
- **The BVL's App**, installed on this repository by an organisation owner, with its reviewer in
  **Gate** mode, the check named `BVL OSS Review`, and `test` as the check it waits for. `REVIEW` in
  `scripts/nightly_release.py` is that name, and `REVIEW_APPS` the two Apps the release takes the
  check from, and no other: `bvl-beeverforge`, and `beeverforge-verification-lab`, which the reviews
  move to in January 2027. The rulesets name one of the two, and `main` merges on that one alone.
- **The environment `release-by-hand`**, where a release a person started waits for its go. Its
  one rule is a required review by the team `release-managers`, and nobody else, deployed from
  `main` only. It holds no secret. `scripts/nightly_release.py go` reads it before the job names
  it, and stops the release if it asks nobody or anybody besides that team, or if it deploys from
  anything but `main`: GitHub would create
  an environment a job names and nobody made, with no rule, and let the run straight through.
- **The labels** `backport-x.y`, one per release branch that exists (`backport-0.1`,
  `backport-0.2`), and
  `no-release-note`, which exempts a pull request from the release-note check.
  The weekly cycle's `release-blocker` is no longer used.
- **The long journey**, when the maintainers want it: the runner, the environment `long-journey`
  and the variables `LONG_JOURNEY_RUNNER` and `LONG_JOURNEY_GATE`
  ([long-journey.md](long-journey.md#in-a-workflow)). All unset by default.
- **The variable `HOTFIX_LABEL`, if the maintainers want one** (Settings → Secrets and variables →
  Actions → Variables, a repository variable): the label that makes a merged fix start the hotfix
  ([A hotfix](#a-hotfix)). Left unset, which is the default, no merge starts anything. The label
  itself is created like any other.
- **The night's trigger** (#1136, #1155), which starts the night at 02:05 in Lisbon
  ([The night, by itself](#the-night-by-itself)), made in this order:
  1. **A GitHub App of its own**, made by hand in the organisation: private, with no webhook, and
     one permission, `Actions: Read and write` (GitHub adds `Metadata: Read` to every App). It can
     start, re-run and cancel a workflow's runs, and cannot push, merge, open or label anything. It
     is not the release App, which can tag and merge.
  2. **Installed on this repository and `beeverforge-panel` alone.**
  3. **Its private key kept in BeeverForge's cloud account**, in the secret the scheduled function
     reads, and rotated there by hand: make a new key on the App's page, put it in the secret, then
     delete the old key on the App's page. `beeverforge-infra` holds the function and its schedule,
     under `distribution/`, and names the secret without ever holding the key. The App's ID is not
     a secret.
  4. **The repository variable `NIGHTLY_TRIGGER`** (Settings → Secrets and variables → Actions →
     Variables), set by an admin to the App's bot, `<app-slug>[bot]`: the actor GitHub gives a
     dispatch the App sends. Only an admin can set a repository variable. Never
     `github-actions[bot]`, the workflow's own token, which dispatches a merge's hotfix: every run
     then stops, and says why.
  5. **The schedule turned on**, in `beeverforge-infra`.

  **Set the variable before the schedule is turned on.** Until then the trigger's dispatch is a
  start by an account that is not an admin: it waits in `release-by-hand` for a release manager,
  and since `concurrency` holds one release at a time, the night's scheduled run waits behind it.
- **The check `release-note` as a required status check** of `main`'s ruleset, if the maintainers
  want a pull request without its line to be unable to merge. Without it, the check still says
  which pull request lacks one, and the check before a release catches what merged red.

## The release tracking issue

Opened for every release, `Release x.y.z`. The nightly workflow opens its own and writes each
step's result as a comment. A release made by hand carries this list:

```markdown
- [ ] Notes previewed from the fragments; every merged pull request carries one or `no-release-note`
- [ ] Version declared, notes assembled for a final (#…), from main at <sha> (CI green)
- [ ] For a final: no fragment left in `changes/` at the commit to be tagged
- [ ] CLI of the commit to be tagged <sha>: <digest of :main, or id of the image built from it>
- [ ] Upgrade rehearsal from v<previous>, with that CLI: <result>
- [ ] Fixed journey on that commit (CI job `journey`): <link of the run>
- [ ] With `LONG_JOURNEY_GATE` on: green long journey on that commit: <link of the run>
- [ ] vx.y.z tagged and published (Latest for a final, pre-release for a candidate), notes on its page
- [ ] Fresh install of the published release: <result>
- [ ] For a final: the site serves its installer (sha256 matches its SHA256SUMS)
- [ ] main declares the next development version (#…)
```
