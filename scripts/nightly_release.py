#!/usr/bin/env python3
"""What the nightly release decides, and the version lines it writes (#879).

`.github/workflows/nightly-release.yml` releases `main` every night as `docs/RELEASING.md` says:
the next patch when `changes/` holds a fragment or anything merged (#917: the night is numbered
as a patch, whatever `main` carries), and a hotfix, also the next patch but of fixes only, when
somebody starts it by hand. This file is every decision of that workflow that is not a call to
GitHub or Docker, so each one is a function a test can ask:

  kind          what this run releases, the night's patch or a hotfix, and the merge that started it
  due           does this run take tonight: the first to start after 02:00 in Lisbon
  plan          is there a release to make, which version, and upgraded from which release:
                a fragment in `changes/`, or anything merged since the last release (#909);
                nothing while the ruleset `release freeze` is on (#1676)
  go            whose go the run has: the night's, an admin's, or a release manager's to wait for
  rerun         whether a job that writes as the App has that go in the attempt it runs in (#969)
  hotfix        a merge that carries the label dispatches the hotfix (#982)
  missed        a night no run went past is written in the issue of nights that did not start
  not-started   why a run released nothing, in that same issue
  track         the release's tracking issue, found or opened
  declare       write a version in `pyproject.toml` and `beeverforge/__init__.py`
  next-dev      the development version `main` declares after a release
  versions      the last release and the next patch, for a rehearsal that is not a release
  ci            `main`'s CI is green on the commit the release starts from
  pull-request  one of the release's own pull requests, from its branch to its merge
  left          no fragment is left at the commit to be tagged
  published     the release workflow published the tag, and the release is Latest

`go`, `rerun` and the last four do call GitHub, through `gh` and `git`, and every call goes through
one function a test replaces. What `pull-request` decides between two calls is `checks`, which a
test asks too.

A COMMAND THAT STOPS SAYS WHY TWICE: as an error in the run's log, and as the step's output
`stopped`, which the workflow writes in the release's tracking issue. A red run alone tells the
maintainers that a night did not release, and not why.

WHY NINE RUNS A NIGHT, AND `due` (#906). GitHub's scheduler gives no guarantee. It starts a run
late when it is busy, or never: in this repository a weekly run started 10 and 11 hours late, and
on 2026-12-03 neither of the two runs the night then asked for was started. That night nothing was
released, and nothing said so. So one cron line asks for a run at minute 17 of every hour from
01:00 to 09:00 UTC, off the start of the hour that GitHub names as its busiest. Its cron has no
time zone and Lisbon is UTC or UTC+1, so 02:00 there is among those hours all year.

`due` lets a run through when its NIGHT, the hours from one 02:00 in Lisbon to the next, has no
run that went past `due` yet. It counts the runs of this workflow, not the clock's hour: the first
run to start after 02:00 takes the night, however late GitHub started it, and every later one of
that night stops there unless the first explicitly allowed recovery before merge. The run that
takes a night also looks at the night before. When no run
went past `due` then, it names that night in the issue `The nightly release did not start`,
because a run GitHub never started writes nothing.

THE NIGHT'S TRIGGER (#1136). Nine runs a night did not help: GitHub created one a day, 7 to 14
hours late (v0.3.1 to v0.3.9 were published between 09:09 and 16:43 UTC), and on 2026-12-12 none
by 13:18 UTC. So a function outside GitHub dispatches this workflow at 02:05 in Lisbon, as a GitHub
App of its own (#1155), and the repository variable `NIGHTLY_TRIGGER` names the App's bot,
`<app-slug>[bot]`. The first attempt of a dispatch by that bot is the night's run whatever its
inputs say (`triggered`): it is `nightly`, it needs no go, and `due` holds it as it holds a
scheduled run. Empty, the variable names nobody, and every run decides what it decided before. The
schedule stays, for a night the trigger did not start.

Standard library only, like `scripts/release_notes.py`: `plan` runs before anything is installed.
`pull-request` is the one command that needs the package installed, to write the API's description
and the integration contract.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

PYPROJECT = Path("pyproject.toml")
PACKAGE = Path("beeverforge/__init__.py")
OPENAPI = Path("docs/reference/openapi.json")
CONTRACT = Path("docs/reference/integration-contract.json")
CHANGELOG = Path("CHANGELOG.md")
FRAGMENTS = Path("changes")

#: The hour of the nightly release, where the maintainers live.
ZONE = ZoneInfo("Europe/Lisbon")
HOUR = 2

#: The workflow's one cron line: minute 17 of every hour from 01:00 to 09:00 UTC (#906). A test
#: holds this to the workflow's `schedule`.
CRONS: tuple[str, ...] = ("17 1-9 * * *",)

#: The file of the workflow, and the job and the step `due` looks for in its runs: a run whose
#: plan step ran went past `due`, and took its night. A test holds both names to the workflow.
WORKFLOW_FILE = "nightly-release.yml"
PLAN_JOB = "what tonight releases"
PLAN_STEP = "is there a release, and which"
#: The job that tags: a run a person or a merge started takes its night only when this passed.
TAG_JOB = "the tag, and its publication"

#: The repository variable that names the night's trigger, the bot of the GitHub App a function
#: outside GitHub dispatches the workflow as, `<app-slug>[bot]` (#1136, #1155). A test holds the
#: workflow's wiring to this name.
TRIGGER = "NIGHTLY_TRIGGER"
#: Who dispatches the run a merge starts (#982): the workflow's own token. Never the night's.
OWN_TOKEN = "github-actions[bot]"
#: The kinds of release a run can be asked for: the night's patch, or a hotfix.
KINDS = ("nightly", "patch")

_FINAL_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
_FINAL = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_CANDIDATE = re.compile(r"^\d+\.\d+\.\d+-?rc\.?\d+")
_FRAGMENT = re.compile(
    r"^(?P<ref>[0-9]+|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}|(?P<key>[A-Z][A-Z0-9]*-[0-9]+))"
    r"\.(?P<type>[a-z]+)\.md$"
)

#: The fragment types a patch may carry by themselves, and the ones it may carry only beside one
#: of those, under the same issue number (`docs/RELEASING.md`, "A hotfix").
FIXES = ("fix", "security")
WITH_A_FIX = ("upgrade", "limitation")


#: The label a release's own pull requests carry: `scripts/release_notes.py`'s `LABEL`.
LABEL = "no-release-note"

#: The check `main`'s ruleset requires from the BeeverForge Verification Lab (BVL), and the GitHub
#: Apps that may write it: a check of that name from anybody else is not the review.
#:
#: TWO APPS, WHILE THE REVIEWS MOVE from one installation of the BVL to the other, each with an App
#: of its own. The ruleset names one of them, and GitHub merges on that one alone: a release has to
#: go out the night before the ruleset changes and the night after.
REVIEW = "BVL OSS Review"
REVIEW_APPS = ("bvl-beeverforge", "beeverforge-verification-lab")

#: The check that reads the label (`.github/workflows/release-note.yml`).
NOTE_CHECK = "release-note"

#: The checks a release's pull request waits for BY NAME, so that it is not called green before
#: they exist: `ci.yml`'s `test`, which passes only when every job of CI did, and the note check.
EXPECTED = ("test", NOTE_CHECK)

# Two integration attempts took 46 minutes on #1508, and the review starts after them.
# Leave room for setup and merge within the App token's one-hour lifetime.
PR_TIMEOUT = 55 * 60

#: The conclusions of a check that did not fail.
PASSED = ("success", "skipped", "neutral")

#: `pull-request` exits with this when `main` moved while the pull request was checked.
MOVED = 3
RECOVERY_STEP = "allow one scheduled recovery before merge"

#: The environment that holds the release App's key, which a night and an admin's start go
#: straight to, and the one where any other start waits for a release manager. The second asks
#: the team below for a review, and nobody else (`docs/RELEASING.md`, "One-time setup").
ENVIRONMENT = "release"
BY_HAND = "release-by-hand"
MANAGERS = "release-managers"
#: The tag ruleset that stops every release while it is enabled, whoever starts it (#1676).
FREEZE = "release freeze"
#: The one branch both environments deploy from.
MAIN = "main"

#: The issue that says what a release's own pull requests may contain. Each of them names it with
#: a closing word, because that is how the review finds the scope it reads a pull request against
#: (`CONTRIBUTING.md`, "Semantic review"), and nobody writes an issue at 02:00. The first
#: merge closes it, and a closed issue is still the scope of the pull requests that name it.
SCOPE = 881

#: A closing word GitHub reads in a description, before the issue it closes.
_CLOSING_WORD = r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+"
#: The release's own pull requests, which the release App opens and merges (`pull_request`).
_OWN = re.compile(r"^The package declares \S+ \(#\d+\)$")

_CLOSING = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+(?:[\w.-]+/[\w.-]+)?#\d+", re.IGNORECASE
)


class Stop(Exception):
    """The release cannot be made, and somebody has to look: the run fails with this text."""


class ChecksTimedOut(Stop):
    """The version pull request is still unmerged."""


class Moved(Exception):
    """`main` moved while the version pull request was checked. Nothing merged: the branch is
    built again from `main`, so the notes carry what merged meanwhile."""


@dataclass(frozen=True)
class Plan:
    release: bool
    reason: str
    version: str = ""
    previous: str = ""

    @property
    def tag(self) -> str:
        return f"v{self.version}" if self.version else ""


def night_of(now: dt.datetime) -> dt.datetime:
    """The start of the night `now` is in: the last 02:00 in Lisbon at or before it, in UTC."""
    local = now.astimezone(ZONE)
    day = local.date() if local.hour >= HOUR else local.date() - dt.timedelta(days=1)
    return dt.datetime(day.year, day.month, day.day, HOUR, tzinfo=ZONE).astimezone(dt.UTC)


def _trigger(named: str) -> str:
    """The login `NIGHTLY_TRIGGER` names, as GitHub compares logins (without regard to case), or
    "" when it names nobody.

    THE WORKFLOW'S OWN TOKEN IS NEVER THE NIGHT'S TRIGGER (#1136): it dispatches the run a merge
    starts (#982), and naming it would make every such hotfix the night's run, with no go. That is
    a variable set wrong, and every run that asks stops on it, by name, until an admin mends it."""
    login = named.strip().casefold()
    if login == OWN_TOKEN:
        raise Stop(f"the repository variable `{TRIGGER}` names `{OWN_TOKEN}`, the workflow's own "
                   f"token, which dispatches the hotfix a merge starts: every such run would be "
                   f"the night's, with no go, so nothing is released. Set it to the login of the "
                   f"account the night's trigger dispatches as, or empty it (docs/RELEASING.md, "
                   f"\"One-time setup\")")
    return login


def triggered(event: str, attempt: int, actor: str, trigger: str) -> bool:
    """Whether this run is the night's trigger's (#1136): the first attempt of a dispatch by the
    account `trigger` names, the value of the repository variable `NIGHTLY_TRIGGER`.

    EMPTY NAMES NOBODY, and then no run is the trigger's: every run decides as it did before.

    THE FIRST ATTEMPT ONLY. Whoever starts the run again is that person's start, as a scheduled
    run started again is (`go`): the trigger only ever makes the first attempt, and a run that
    releases in the afternoon needs a go."""
    login = _trigger(trigger)
    return (bool(login) and event == "workflow_dispatch" and attempt == 1
            and actor.strip().casefold() == login)


def held(event: str, attempt: int, actor: str, trigger: str) -> bool:
    """Whether `due` holds this run to its night: a scheduled run, or the night's trigger's
    (#1136). A run a person or a merge started is always due, and checks no night."""
    return triggered(event, attempt, actor, trigger) or event == "schedule"


def kind_of(event: str, attempt: int, actor: str, trigger: str, kind: str,
            merge: str | None) -> tuple[str, int | None]:
    """What this run releases, `nightly` or `patch`, and the pull request whose merge started it.

    THE NIGHT'S TRIGGER RELEASES THE NIGHT, whatever its inputs say (#1136): never a hotfix, and
    never a merge's run, so its go is never a release manager's. Its rule sends no input at all;
    one that did would be read as nothing.

    ANY OTHER RUN IS WHAT ITS INPUTS SAY. A run a merge started (`merge` holds a number) is a
    hotfix, whatever `kind` says (#982); a scheduled run has no input, and is the night's."""
    if triggered(event, attempt, actor, trigger):
        return "nightly", None
    if kind and kind not in KINDS:
        raise Stop(f"the input `kind` is `{kind}`, which is not a kind of release: it is "
                   f"`{'` or `'.join(KINDS)}`")
    if merge:
        return "patch", _number(merge, "merge")
    return kind or "nightly", None


def due(schedule: str | None, now: dt.datetime, taken: list[dt.datetime]) -> bool:
    """Whether the run started at `now` takes its night: no run in `taken`, the times other runs
    of this workflow went past `due`, is in the same night. `now` is aware. `schedule` is the cron
    line of a scheduled run, and None for the night's trigger's (#1136), which no cron line
    started."""
    if schedule is not None and schedule not in CRONS:
        raise Stop(
            f"the cron line `{schedule}` is not one this script knows ({', '.join(CRONS)}): the "
            f"workflow's schedule and `CRONS` in scripts/nightly_release.py changed apart"
        )
    night = night_of(now)
    return not any(night <= when for when in taken)


def missed(now: dt.datetime, taken: list[dt.datetime]) -> dt.date | None:
    """The night before `now`'s, when no run in `taken` went past `due` in it: a night GitHub
    started no run of, or none that could ask."""
    tonight = night_of(now)
    before = night_of(tonight - dt.timedelta(seconds=1))
    if any(before <= when < tonight for when in taken):
        return None
    return before.astimezone(ZONE).date()


def verdict(schedule: str | None, now: dt.datetime, taken: list[dt.datetime]) -> str:
    """What `due` writes: whether this run releases, and the night before it missed, if any."""
    if not due(schedule, now, taken):
        return "due=false\nmissed=\n"
    gap = missed(now, taken)
    return f"due=true\nmissed={gap.isoformat() if gap else ''}\n"


def _when(stamp: str) -> dt.datetime:
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def created_at(run_id: int, *, repo: str,
               run: Callable[[list[str]], str] | None = None) -> dt.datetime:
    """When GitHub created a run of this repository: a read `_command` tries again when dropped."""
    run = run or _command
    listed = json.loads(run(["gh", "api", f"repos/{repo}/actions/runs/{run_id}"]))
    return _when(listed["created_at"])


def _went_past(step: dict) -> bool:
    """Whether a night's run took its night at its plan step: one that stopped there took it, and
    said why."""
    if step.get("status") == "in_progress":
        return True
    return step.get("status") == "completed" and step.get("conclusion") not in (None, "skipped")


def _took_the_night(jobs: list[dict], event: str, actor: str = "", trigger: str = "") -> bool:
    """Whether a run took its night. A run a person or a merge started takes it only when it
    tagged (reviews of 42f2609 and 4160808): a hotfix refused at its plan or at its go, or stopped
    at `still`, released nothing after 02:00, and the night's run releases `main` all the same, or
    the night is written down as missed (#906).

    THE NIGHT'S TRIGGER'S RUN TAKES IT AS A SCHEDULED RUN DOES (#1136), once its plan step ran:
    `actor` is the account that made the run's first attempt, and `trigger` the login
    `NIGHTLY_TRIGGER` names (`_trigger`, already read)."""
    if event == "workflow_dispatch" and not (trigger and actor.casefold() == trigger):
        return any(job.get("name") == TAG_JOB and job.get("conclusion") == "success"
                   for job in jobs)
    return any(_went_past(step) for job in jobs if job.get("name") == PLAN_JOB
               for step in job.get("steps", []) if step.get("name") == PLAN_STEP)


def _allows_recovery(other: dict, listing: dict) -> bool:
    """Require a complete first attempt, a pre-merge marker and a skipped tag job."""
    jobs = listing["jobs"]
    if (other.get("head_branch") != MAIN or other.get("run_attempt") != 1
            or other.get("conclusion") != "failure" or listing.get("total_count") != len(jobs)):
        return False
    if [job["conclusion"] for job in jobs if job["name"] == TAG_JOB] != ["skipped"]:
        return False
    return any(step.get("name") == RECOVERY_STEP and step.get("conclusion") == "success"
               for job in jobs if job["name"] == "the version pull request"
               and job["conclusion"] == "failure" for step in job.get("steps", []))


def went_past(since: dt.datetime, this_run: int, *, repo: str,
              run: Callable[[list[str]], str] | None = None,
              trigger: str = "", recover_at: dt.datetime | None = None) -> list[dt.datetime]:
    """When each run of this workflow created since `since`, other than this one, went past `due`:
    its plan step ran, in any attempt. A run that stopped at `due` did not take its night.
    With `recover_at`, omit a lone recoverable failure in that night only.

    Reads, which `_command` tries again when the network drops them. EVERY PAGE (review of
    42f2609): every merge into `main` makes a run of this workflow too (#982), and on a busy day
    they push the night's own runs, the oldest, off the first page. A run a merge made never plans,
    so its jobs are not read: a `push` to `main` (#1207), or before it a `pull_request_target` run,
    which GitHub blocked at its start.

    `trigger` is the value of `NIGHTLY_TRIGGER` (#1136). A run's `actor` in the listing is the
    account that made its first attempt, whoever started it again: a dispatch by the trigger's
    account is the night's run however often a person started it again, as a scheduled run is."""
    run = run or _command
    login = _trigger(trigger)
    since_utc = since.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    found = []
    recoverable = []
    page = 1
    while True:
        listed = json.loads(run(["gh", "api",
                                 f"repos/{repo}/actions/workflows/{WORKFLOW_FILE}/runs"
                                 f"?per_page=100&created=%3E%3D{since_utc}&page={page}"]))
        runs = listed.get("workflow_runs", [])
        for other in runs:
            if other["id"] == this_run or other.get("event") in MERGE_EVENTS:
                continue
            jobs = json.loads(run(["gh", "api", f"repos/{repo}/actions/runs/{other['id']}/jobs"
                                                f"?filter=all&per_page=100"]))
            if _took_the_night(jobs.get("jobs", []), other.get("event", "schedule"),
                               (other.get("actor") or {}).get("login") or "", login):
                when = _when(other["created_at"])
                found.append(when)
                if (recover_at and night_of(recover_at) <= when < recover_at
                        and _allows_recovery(other, jobs)):
                    recoverable.append(when)
        if len(runs) < 100:
            # A second plan consumes the night even if it too ran out of time.
            if recover_at and len(recoverable) == 1 and sum(
                    when >= night_of(recover_at) for when in found) == 1:
                found.remove(recoverable[0])
                print("Recovering one unmerged nightly release", file=sys.stderr)
            return sorted(found)
        page += 1


def go(event: str, attempt: int, actor: str, *, repo: str, merge: int | None = None,
       trigger: str = "", run: Callable[[list[str]], str] | None = None) -> tuple[str, str]:
    """Whose go this run has: the environment the job `go` names, and how the run started.

    THE NIGHT STARTS ITSELF. The first attempt of a scheduled run is nobody's start, and it is
    asked nothing: a night does not depend on what GitHub says of whoever last touched the cron
    line. A scheduled run that somebody starts AGAIN is that person's start, because `due` does not
    count the run it is asked in, and the run would release in the middle of the afternoon.

    SO DOES THE NIGHT'S TRIGGER (#1136): the first attempt of a dispatch by the account
    `NIGHTLY_TRIGGER` names (`trigger`) is the night's run, whatever its input `merge` says, and is
    asked nothing either. Started again, it is that person's start, as a scheduled run is.

    AN ADMIN'S START IS A GO: the ruleset `release tag creation` lets the admin role create the
    tag, so an admin who starts a release could have made it by hand.

    ANYBODY ELSE'S START WAITS FOR A RELEASE MANAGER. Being able to write here is not being
    allowed to tag, and the App would tag for whoever started the run. The workflow's token can
    read a person's role in this repository and cannot read a team's members, so GitHub is the
    one that asks the team: the job `go` names the environment `release-by-hand`, whose required
    reviewers are the team. A role that cannot be read is not an admin's.

    THAT ENVIRONMENT IS READ BEFORE ANY JOB NAMES IT. GitHub creates an environment a job names
    and nobody made, with no rule at all, and the wait for a go would be no wait. It has to ask
    the team for a review, and nobody else."""
    run = run or _command
    if event == "schedule" and attempt == 1:
        return ENVIRONMENT, "by itself"
    if triggered(event, attempt, actor, trigger):
        return ENVIRONMENT, (f"by the night's trigger, {actor}, the account the repository "
                             f"variable `{TRIGGER}` names")
    # A RUN A MERGE STARTED (#982) SAVES THE STEP OF STARTING IT, NOT THE GO: it is dispatched by
    # the workflow's own token, or by whoever typed a number in its input `merge`, an admin
    # included, and a release manager still lets it through.
    if merge is None and _is_admin(actor, repo=repo, run=run):
        return ENVIRONMENT, f"by hand, by {actor}, an admin of this repository"
    cannot = (f"{actor} started this release by hand and is not an admin of this repository, so "
              f"it waits for a release manager's go in the environment `{BY_HAND}`; but that "
              f"environment ")
    if merge is not None:
        cannot = (f"this release was started by the merge of pull request #{merge} and waits for "
                  f"a release manager's go in the environment `{BY_HAND}`; but that environment ")
    setup = ". Nothing is released (docs/RELEASING.md, \"One-time setup\")"
    try:
        rules = json.loads(run(["gh", "api", f"repos/{repo}/environments/{BY_HAND}"]))
    except (Stop, ValueError) as error:
        raise Stop(f"{cannot}could not be read ({error}){setup}") from None
    asked = sorted(
        _reviewer(reviewer)
        for rule in rules.get("protection_rules") or []
        if rule.get("type") == "required_reviewers"
        for reviewer in rule.get("reviewers") or []
    )
    if not asked:
        raise Stop(f"{cannot}asks nobody for a review, and would let anybody through{setup}")
    if asked != [f"Team {MANAGERS}"]:
        raise Stop(f"{cannot}asks {', '.join(asked)} for a review, and not the team "
                   f"`{MANAGERS}` alone{setup}")
    _from_main_only(rules, run, repo, cannot, setup)
    if merge is not None:
        return BY_HAND, (f"by the merge of pull request #{merge}, dispatched by {actor}: a release "
                         f"manager lets it through, in the environment `{BY_HAND}`")
    return BY_HAND, (f"by hand, by {actor}: a release manager lets it through, in the "
                     f"environment `{BY_HAND}`")


def _is_admin(actor: str, *, repo: str, run: Callable[[list[str]], str]) -> bool:
    """Whether `actor` is an admin of this repository. A role that cannot be read is not one."""
    try:
        role = json.loads(run(["gh", "api", f"repos/{repo}/collaborators/{actor}/permission"]))
        return role.get("permission") == "admin"
    except (Stop, ValueError, AttributeError):
        return False


def rerun(attempt: int, given: str, actor: str, *, repo: str,
          run: Callable[[list[str]], str] | None = None) -> str:
    """Why a job that writes as the App has the run's go in the attempt it runs in (#969). It stops
    when it has none.

    A RE-RUN CAN REACH SUCH A JOB WITHOUT ASKING ANYBODY. GitHub runs the jobs a person picks, or
    the failed ones, and every job after them, and reuses the outputs of the others: the answer of
    `go` above is one of them. "Re-run failed jobs" after a night that stopped in its rehearsal
    would tag for whoever started it, on the go the night gave itself.

    SO THE ANSWER IS GOOD FOR THE ATTEMPT IT WAS GIVEN IN, `given`, which the job `plan` outputs
    beside it. In a later attempt the start is that of whoever started it, as `go` says of a night
    started again: an admin's is a go, and anybody else's asks for one by running every job.

    `given` IS `plan`'S AND NEVER THE JOB `go`'S: run again alone, that job passes on the reused
    answer, so the attempt it ran in proves nothing. One that is missing is no go."""
    remedy = ("Nothing was written as the release App. Re-run ALL of this run's jobs, which asks "
              "whose go it has again; once its version pull request merged, the release is "
              "finished by hand (docs/RELEASING.md, \"The night, by itself\")")
    if not given.isdecimal():       # `isdigit` takes "²", which `int` refuses
        raise Stop(f"this job was not told in which attempt of the run its go was given "
                   f"(`{given}`), so it has none. {remedy}")
    if attempt == int(given):
        return f"this is attempt {attempt}, in which the run's go was given"
    if attempt > int(given) and _is_admin(actor, repo=repo, run=run or _command):
        return (f"{actor}, an admin of this repository, started attempt {attempt}; the run's go "
                f"was given in attempt {given}")
    raise Stop(f"the run's go was given in attempt {given}, and this is attempt {attempt}, which "
               f"{actor} started and `plan` did not run in; {actor} is not an admin of this "
               f"repository, or their role could not be read, so that go is not theirs. {remedy}")


def _from_main_only(rules: dict, run: Callable[[list[str]], str], repo: str, cannot: str,
                    setup: str) -> None:
    """Stop unless the environment `release-by-hand` deploys from `main` and from nothing else:
    a go given there is a go for a run of that branch only, as the environment `release` is."""
    only = f"{cannot}does not deploy from `{MAIN}` only"
    policy = rules.get("deployment_branch_policy") or {}
    if not policy.get("custom_branch_policies"):
        allowed = "the protected branches" if policy.get("protected_branches") else "every branch"
        raise Stop(f"{only}: it allows {allowed}{setup}")
    try:
        listed = json.loads(run(["gh", "api", f"repos/{repo}/environments/{BY_HAND}"
                                              f"/deployment-branch-policies"]))
    except (Stop, ValueError) as error:
        raise Stop(f"{cannot}could not have its branches read ({error}){setup}") from None
    named = sorted(f"{found.get('type') or 'branch'} {found.get('name')}"
                   for found in listed.get("branch_policies") or [])
    if named != [f"branch {MAIN}"]:
        raise Stop(f"{only}: it allows {', '.join(named) or 'no branch'}{setup}")


#: What `labelled` asks GitHub (#982): GraphQL, because the issues a pull request closes are
#: GitHub's own links (`closingIssuesReferences`), not words in a description its author writes.
_PULL_QUERY = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) {
    merged mergedAt baseRefName
    labels(first: 100) { nodes { name } }
    timelineItems(itemTypes: [LABELED_EVENT, UNLABELED_EVENT], last: 100) { nodes {
      __typename
      ... on LabeledEvent { label { name } actor { login } createdAt }
      ... on UnlabeledEvent { label { name } createdAt } } }
    closingIssuesReferences(first: 50) { nodes { number repository { nameWithOwner } } } } } }"""
_ISSUE_QUERY = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { issue(number: $number) {
    state
    labels(first: 100) { nodes { name } }
    timelineItems(itemTypes: [LABELED_EVENT, UNLABELED_EVENT, CLOSED_EVENT], last: 100) { nodes {
      __typename
      ... on LabeledEvent { label { name } actor { login } createdAt }
      ... on UnlabeledEvent { label { name } createdAt }
      ... on ClosedEvent { closer { __typename ... on PullRequest { number } } } } } } } }"""
#: The roles that may label here, which is what makes a label a request (docs/RELEASING.md).
TRIAGE = ("triage", "write", "maintain", "admin")


#: The events of the runs a merge into `main` makes, which only decide whether to dispatch a hotfix
#: and never plan: a push to `main` (#1207), and `pull_request_target`, which GitHub blocked at its
#: start in this public repository and which runs from before #1207 still carry.
MERGE_EVENTS = ("push", "pull_request_target")

_COMMIT = re.compile(r"[0-9a-f]{40}")


def merged_pull(sha: str, *, repo: str,
                run: Callable[[list[str]], str] | None = None) -> int | None:
    """The pull request whose merge into `main` made the commit `sha` (#1207), or None.

    A MERGE INTO `main` IS A PUSH TO `main`: the run a merge makes is started by that push, and
    knows only its commit. GitHub lists every pull request a commit belongs to, the open ones that
    hold it too; the one asked for is merged into `main` and made this very commit (its
    `merge_commit_sha`, which for a rebase is the commit `main` moved to). A push no merge made
    starts nothing. A read the network dropped after every try stops by name: it is not "no
    merge", which would end the run green and start nothing."""
    run = run or _command
    by_hand = "start the hotfix by hand with `kind: patch` if it is one"
    if not _COMMIT.fullmatch(sha or ""):
        raise Stop(f"`{sha}` is not a commit's full id, so there is no merge to ask about; "
                   f"{by_hand}")
    try:
        listed = json.loads(run(["gh", "api", f"repos/{repo}/commits/{sha}/pulls?per_page=100"]))
        made = [int(one["number"]) for one in listed
                if one.get("merged_at") and (one.get("base") or {}).get("ref") == "main"
                and one.get("merge_commit_sha") == sha]
    except (Stop, ValueError, TypeError, KeyError, AttributeError) as error:
        raise Stop(f"the pull request whose merge made commit {sha[:12]} could not be read "
                   f"({error}), so whether it starts a hotfix is not known; {by_hand}") from None
    return made[0] if made else None


def merged_into_main(sha: str, *, repo: str,
                     run: Callable[[list[str]], str] | None = None) -> list[dict]:
    """The pull requests GitHub says merged the commit `sha` into `main` (#1211), as it describes
    them (number, title, description), or [] when none did: a push straight to `main`.

    This is the link GitHub keeps, which a squash, a rebase and a merge commit all leave, and not
    a number written in the commit's subject (`merged_since`). Unlike `merged_pull`, the commit
    need not be the pull request's own `merge_commit_sha`: a rebase merge puts several commits on
    `main` and only the last is it. A pull request not merged, or merged into another branch, is
    not what put the commit on `main`. A read the network dropped after every try stops by name:
    it is not "no pull request", which would list the commit by its title and name no issue."""
    run = run or _command
    try:
        listed = json.loads(run(["gh", "api", f"repos/{repo}/commits/{sha}/pulls?per_page=100"]))
        made = [one for one in listed
                if one.get("merged_at") and (one.get("base") or {}).get("ref") == MAIN]
        for one in made:
            int(one["number"]), str(one["title"])    # a pull request GitHub did not describe
        return made
    except (Stop, ValueError, TypeError, AttributeError, KeyError) as error:
        raise Stop(f"the pull request that merged commit {sha[:12]} into `{MAIN}` could not be "
                   f"read ({error}), so the release's notes cannot list what it merged") from None


def _asked(query: str, number: int, *, repo: str, run: Callable[[list[str]], str]) -> dict:
    owner, name = repo.split("/", 1)
    found = json.loads(run(["gh", "api", "graphql", "-f", f"query={query}", "-f", f"owner={owner}",
                            "-f", f"name={name}", "-F", f"number={number}"]))
    return ((found.get("data") or {}).get("repository") or {})


def labelled(label: str, pull: int, *, repo: str, run: Callable[[list[str]], str] | None = None,
             issues: list[int] | None = None) -> tuple[str, int | None]:
    """Why a merged pull request starts a hotfix run (#982), and the issue that does, or ("", None)
    when it starts none.

    A pull request merged into `main` starts one when it carries `label`, or when an issue it
    closed carries it. With no label set nothing is asked and nothing starts. The label is
    compared as GitHub does, without regard to case.

    NOTHING THE PULL REQUEST'S AUTHOR WRITES IS A START (review of 42f2609). The issues are
    GitHub's closing links, and one counts only when this merge closed it; the label counts only
    when the last person who put it on holds the triage role or above. `issues` is the issue the
    first check found, given to the check again so that nothing it reads changes when the
    description is edited after the merge: [] for none. What cannot be read stops by name."""
    run = run or _command
    wanted = label.strip().casefold()
    if not wanted:
        return "", None
    roles: dict[str, bool] = {}
    by_hand = "start the hotfix by hand with `kind: patch` if it is one"

    def carries(thing: dict, merged_at: str) -> bool:
        # ON NOW AND ON AT THE MERGE (review of 4160808): the merge is the event, so a label put
        # on after it, read in the seconds before this job asks, is not a start.
        on = any(str(one.get("name", "")).casefold() == wanted
                 for one in (thing.get("labels") or {}).get("nodes") or [])
        put = [event for event in (thing.get("timelineItems") or {}).get("nodes") or []
               if str((event.get("label") or {}).get("name", "")).casefold() == wanted
               and str(event.get("createdAt", "")) <= merged_at]
        if not on or not put or put[-1].get("__typename") != "LabeledEvent":
            return False
        login = (put[-1].get("actor") or {}).get("login") or ""
        if not login:
            return False
        if login not in roles:
            try:
                role = json.loads(run(["gh", "api",
                                       f"repos/{repo}/collaborators/{login}/permission"]))
                roles[login] = (role.get("role_name") in TRIAGE
                                or role.get("permission") in ("admin", "write"))
            except Stop as error:
                # A LOGIN GITHUB NO LONGER KNOWS (404) IS NOBODY; any other failure, after every
                # try, is not an answer (review of c21ba6f), and stops by name.
                if "HTTP 404" not in str(error):
                    raise Stop(f"the role of {login} could not be read ({error}); {login} put the "
                               f"label `{label.strip()}` on, so whether it is a request is not "
                               f"known; {by_hand}") from None
                roles[login] = False
            except (ValueError, AttributeError) as error:
                raise Stop(f"the role of {login} could not be read ({error}); {login} put the "
                           f"label `{label.strip()}` on; {by_hand}") from None
        return roles[login]

    # WHAT CANNOT BE READ STOPS BY NAME (review of 9c1e9c7): a read the network dropped four times
    # is not "no label", which would end the merge's run green and start nothing.
    try:
        merged = _asked(_PULL_QUERY, pull, repo=repo, run=run).get("pullRequest") or {}
    except (Stop, ValueError, AttributeError) as error:
        raise Stop(f"pull request #{pull} could not be read ({error}), so whether it starts a "
                   f"hotfix is not known; {by_hand}") from None
    if not merged.get("merged") or merged.get("baseRefName") != "main":
        return "", None
    merged_at = str(merged.get("mergedAt") or "")
    if carries(merged, merged_at):
        return (f"pull request #{pull} was merged into `main` carrying the label "
                f"`{label.strip()}`"), None
    if issues is None:
        issues = [int(one["number"])
                  for one in (merged.get("closingIssuesReferences") or {}).get("nodes") or []
                  if (one.get("repository") or {}).get("nameWithOwner") == repo]
    for issue in issues:
        try:
            found = _asked(_ISSUE_QUERY, issue, repo=repo, run=run).get("issue") or {}
        except (Stop, ValueError, AttributeError) as error:
            raise Stop(f"issue #{issue} could not be read ({error}); pull request #{pull} closed "
                       f"it, so whether it starts a hotfix is not known; {by_hand}") from None
        closed = [event for event in (found.get("timelineItems") or {}).get("nodes") or []
                  if event.get("__typename") == "ClosedEvent"]
        closer = (closed[-1].get("closer") or {}) if closed else {}
        if found.get("state") != "CLOSED" or closer.get("__typename") != "PullRequest" \
                or closer.get("number") != pull:
            continue
        if carries(found, merged_at):
            return (f"pull request #{pull} was merged into `main` and closed issue #{issue}, "
                    f"which carries the label `{label.strip()}`"), issue
    return "", None


def _not_started(label: str, pull: int) -> str:
    """Why a run a merge was to start releases nothing (#982), and what to do instead."""
    by_hand = ("start the hotfix by hand with `kind: patch` (docs/RELEASING.md, \"A label starts "
               "the hotfix run for a merged fix\")")
    if not label.strip():
        return (f"the repository variable `HOTFIX_LABEL` is empty, so the merge of pull request "
                f"#{pull} starts no hotfix and this run releases nothing; set it, or {by_hand}")
    return (f"pull request #{pull} is not a merge into `main` that carries the label "
            f"`{label.strip()}` or closes an issue that does, so this run, which its merge was to "
            f"start, releases nothing; {by_hand}")


def _number_missing() -> str:
    return ("no pull request was named (`--pull` is empty), so there is no merge to ask about; "
            "leave the input `merge` empty only when you start the workflow by hand")


def _number(given: str | None, name: str) -> int | None:
    """An input a person can type, `merge` or `issue`: a number, or None when it is empty. Anything
    else stops the run with a reason (review of 4160808), not with argparse's usage."""
    if given is None or not given.strip():
        return None
    if not given.strip().isdecimal():
        raise Stop(f"the input `{name}` is `{given}`, which is not a pull request's or an "
                   f"issue's number; leave it empty when you start the workflow by hand")
    return int(given)


def _reviewer(reviewer: dict) -> str:
    """A required reviewer of an environment, as `Team <slug>` or `User <login>`."""
    who = reviewer.get("reviewer") or {}
    return f"{reviewer.get('type')} {who.get('slug') or who.get('login')}"


def last_final(tags: list[str]) -> tuple[int, int, int] | None:
    """The highest final release among the tags, as numbers. Candidates are not releases."""
    finals = [tuple(int(part) for part in found.groups())
              for found in (_FINAL_TAG.match(tag.strip()) for tag in tags) if found]
    return max(finals) if finals else None


def more_than_fixes(fragments: list[str]) -> list[str]:
    """The fragments a patch may not carry: anything but a `fix` or a `security`, or an `upgrade`
    or `limitation` with the issue number of one of those. A name that is not a fragment's is
    listed too: what it is cannot be said, so it cannot be called a fix."""
    named = [(name, _FRAGMENT.match(name)) for name in fragments]
    fixed = {found["ref"] for _, found in named if found and found["type"] in FIXES}
    return sorted(
        name for name, found in named
        if not found
        or not (found["type"] in FIXES or (found["type"] in WITH_A_FIX and found["ref"] in fixed))
    )


def merged_commits(previous: str, ref: str, *,
                   run: Callable[[list[str]], str] | None = None) -> list[tuple[str, str, str]]:
    """Every commit `main` took since `previous`, oldest first, as (sha, author, subject): its
    first parents, which are the squash merges of its pull requests."""
    run = run or _command
    printed = run(["git", "log", "--first-parent", "--reverse", "--format=%H%x09%an%x09%s",
                   f"{previous}..{ref}"])
    return [tuple(line.split("\t", 2)) for line in printed.splitlines() if line.count("\t") >= 2]


def merges(commits: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """The commits that are not the release's own: the App's "The package declares …"."""
    return [(sha, author, subject) for sha, author, subject in commits
            if not (author.endswith("[bot]") and _OWN.match(subject))]


def closed_by(body: str, repo: str) -> list[int]:
    """The issues of `repo` a description closes, in the three ways GitHub reads one: `#12`,
    `owner/repo#12` and the issue's URL. Another repository's issue is not this release's."""
    named = re.escape(repo)
    closing = re.compile(rf"{_CLOSING_WORD}(?:#|{named}#|https://github\.com/{named}/issues/)"
                         rf"(\d+)\b", re.IGNORECASE)
    return sorted({int(issue) for issue in closing.findall(body or "")})


def issue_title(number: int, *, repo: str, run: Callable[[list[str]], str]) -> str:
    """An issue's own title, on one line. One GitHub no longer answers for (deleted, or moved to
    another repository) is listed by its number alone: the release goes on (#912)."""
    try:
        return " ".join(json.loads(run(["gh", "api", f"repos/{repo}/issues/{number}"]))["title"]
                        .split())
    except (Stop, KeyError, TypeError, ValueError) as exc:
        print(f"issue #{number}: its title could not be read, so the notes list it by its "
              f"number: {exc}", file=sys.stderr)
        return ""


def merged_since(previous: str, ref: str, *, repo: str,
                 run: Callable[[list[str]], str] | None = None) -> dict:
    """What a release's notes list under "Issues closed since" (#912) and "Merged since" (#909).

    `pulls`: every pull request merged since `previous`, oldest first, by number, title and the
    issues its description closes, and a commit no pull request merged by its short sha.
    `issues`: every issue those pull requests close, by its own title, in the order delivered,
    once, with every pull request that closed it.
    `commits`: the pull request that put each commit on `main`, by its whole sha, which is how the
    notes number a fragment named by a card's key.

    A COMMIT'S PULL REQUEST IS THE ONE GITHUB LINKS IT TO, NOT THE NUMBER ITS SUBJECT ENDS WITH
    (#1211). A subject is text its author writes: a squash merge ends with its pull request's
    number, but a rebase merge puts every commit of the pull request on `main` under the subject
    that commit had, and #1154's two read `(#1143)`, an issue's number. `pulls/1143` is a 404, which
    `_command` tried four times and then stopped the night's release on, and the pull request
    itself, which closed the issue, was never named. `commits/<sha>/pulls` answers for every one
    of the four commits #1154 put on `main` (measured 2026-12-14), the ones whose subject ends in
    no number at all included, with the pull request's title and description in the same answer.
    A pull request is listed once, however many commits it put on `main`.

    Each commit is one read `_command` tries again when the network drops it, and each issue
    is another."""
    run = run or _command
    pulls: list[dict] = []
    closed: dict[int, list[int]] = {}
    listed: set[int] = set()
    commits: dict[str, int] = {}
    for sha, _author, subject in merges(merged_commits(previous, ref, run=run)):
        made = merged_into_main(sha, repo=repo, run=run)
        if not made:
            pulls.append({"sha": sha[:7], "title": subject})
            continue
        commits[sha] = int(made[0]["number"])
        for pull in made:
            number = int(pull["number"])
            if number in listed:
                continue
            listed.add(number)
            issues = closed_by(pull.get("body") or "", repo)
            pulls.append({"number": number, "title": pull["title"], "issues": issues})
            for issue in issues:
                closed.setdefault(issue, []).append(number)
    return {"since": previous, "pulls": pulls, "commits": commits,
            "issues": [{"number": issue, "title": issue_title(issue, repo=repo, run=run),
                        "pulls": by} for issue, by in closed.items()]}


def merged_for(version: str, base: str, head: str, *, repo: str,
               run: Callable[[list[str]], str] | None = None) -> dict:
    """What the notes of the final `version` have to list, read again for its pull request: every
    merge from the final before it to the commit where `head` leaves `base`.

    Not to the tip of `base`: `main` may take a merge while the pull request waits, and that one
    is the next version's."""
    run = run or _command
    numbers = tuple(int(part) for part in version.split("."))
    tags = run(["git", "tag", "--list", "v*"]).split()
    # THE FINAL BEFORE IT, not the newest: a run started again after the tag finds its own.
    before = last_final([tag for tag in tags if (last_final([tag]) or numbers) < numbers])
    if before is None:
        raise Stop(f"the repository has no final release tag before {version}, so there is no "
                   f"release its notes follow")
    start = run(["git", "merge-base", base, head]).strip()
    return merged_since("v{}.{}.{}".format(*before), start, repo=repo, run=run)


def plan(kind: str, declared: str, tags: list[str], fragments: list[str],
         merged: list[tuple[str, str, str]] | tuple = (), merge: int | None = None) -> Plan:
    """What tonight's run, or a hotfix started by hand, releases.

    `declared` is the version `main` declares, `tags` every tag of the repository, `fragments`
    the names of the files in `changes/`, and `merged` what `main` took since the last release
    that is not the release's own (`merges`). A night releases when either holds something
    (#909): the maintainers follow every day what went in, labelled `no-release-note` or not."""
    last = last_final(tags)
    if last is None:
        raise Stop(
            "the repository has no final release tag (vX.Y.Z), so there is no release to follow"
        )
    previous = "v{}.{}.{}".format(*last)

    if _FINAL.match(declared) and f"v{declared}" not in [tag.strip() for tag in tags]:
        raise Stop(
            f"`main` declares {declared}, a final version, and there is no tag v{declared}: a "
            f"release stopped after its version pull request merged. Finish it by hand "
            f"(docs/RELEASING.md, \"Verifying the commit to be tagged\" and \"The tag\"), or "
            f"revert that pull request"
        )

    # THE NIGHT IS NUMBERED AS A PATCH (#917), whatever `main` carries: it is the same number a
    # hotfix would take, and what tells the two apart is what each refuses to carry.
    following = f"{last[0]}.{last[1]}.{last[2] + 1}"
    if kind == "nightly":
        if _CANDIDATE.match(declared):
            return Plan(False, f"a candidate is being tried (`main` declares {declared}), so the "
                               f"nightly release waits for its final")
        if not fragments and not merged:
            return Plan(False, f"`changes/` holds no fragment, and nothing merged since "
                               f"{previous} but the release's own pull requests")
        return Plan(True, f"{len(fragments)} fragments and {len(merged)} merges since "
                          f"{previous}", following, previous)

    if kind == "patch":
        # THE LATER OF TWO CLOSE MERGES (review of 42f2609): its run waited behind the first, whose
        # go came after both merged and released `main` whole. Nothing merged since: it is out.
        if merge is not None and not fragments \
                and not any(f"(#{merge})" in subject for _, _, subject in merged):
            return Plan(False, f"nothing merged since {previous} but the release's own pull "
                               f"requests: the merge of pull request #{merge} is in {previous}, "
                               f"which the run before released")
        if not fragments:
            raise Stop(
                f"`changes/` holds no fragment, so there is no fix to release since {previous}"
            )
        beyond = more_than_fixes(fragments)
        if beyond:
            raise Stop(
                f"`main` carries more than fixes since {previous} ({', '.join(beyond)}), so a "
                f"patch from `main` would ship them. The hotfix goes on a release branch cut from "
                f"{previous} (docs/RELEASING.md, \"A fix on a release branch\")"
            )
        return Plan(True, f"{len(fragments)} fragments since {previous}, all of a fix",
                    following, previous)

    raise Stop(f"`{kind}` is not a kind of release: it is `nightly` or `patch`")


def frozen(*, repo: str, run: Callable[[list[str]], str] | None = None) -> str:
    """Why nothing may be released now, or '' (#1676): the tag ruleset `FREEZE` is enabled.

    THE RULESET IS WHAT STOPS A RELEASE, this only reads it: enabled, it refuses every `v*` tag,
    the release App's too, and nobody bypasses it. A night that did not ask would merge its version
    pull request and fail at the tag, and `main` would declare a final version that has no tag.

    WHAT IS NOT KNOWN IS NEVER "NOT FROZEN": rulesets that cannot be read, none of that name (it was
    renamed or deleted, and a renamed one still refuses the tag), or an enforcement this does not
    know, stops the release. Any token can read them: the repository is public."""
    run = run or _command
    setup = ("so nothing says whether releases are frozen, and nothing is released "
             "(docs/RELEASING.md, \"Freezing releases\")")
    try:
        listed = json.loads(run(["gh", "api", f"repos/{repo}/rulesets?targets=tag&per_page=100"]))
        found = [one.get("enforcement") for one in listed
                 if one.get("name") == FREEZE and one.get("target") == "tag"]
    except (Stop, ValueError, AttributeError, TypeError) as error:
        raise Stop(f"the repository's rulesets could not be read ({error}), {setup}") from None
    if not found:
        raise Stop(f"the repository has no tag ruleset `{FREEZE}`, {setup}")
    if "active" in found:
        return (f"releases are frozen: the ruleset `{FREEZE}` is enabled, and refuses every "
                f"release tag until an admin disables it (docs/RELEASING.md, \"Freezing "
                f"releases\")")
    # `evaluate` only reports what the ruleset would have refused: it refuses nothing.
    unknown = [str(one) for one in found if one not in ("disabled", "evaluate")]
    if unknown:
        raise Stop(f"the ruleset `{FREEZE}` is `{', '.join(unknown)}`, which this script does not "
                   f"know, {setup}")
    return ""


def unless_frozen(found: Plan, kind: str, *, repo: str, still: bool = False,
                  run: Callable[[list[str]], str] | None = None) -> Plan:
    """The plan, unless releases are frozen (#1676). Asked only when there is something to release.

    A NIGHT THAT IS FROZEN ENDS GREEN, as one with nothing to release does: somebody decided it.
    Its plan step ran, so it took its night: lifting the freeze in the morning releases nothing by
    itself that day, and the next night does not name this one as missed. A HOTFIX STOPS, and its
    reason is written in the issue: somebody waits for it, and no later run releases it for them.
    So does any release at its go (`still`), which has a tracking issue already."""
    why = frozen(repo=repo, run=run) if found.release else ""
    if not why:
        return found
    if kind == "nightly" and not still:
        return Plan(False, why)
    raise Stop(f"{why}. Nothing was merged or tagged: once it is lifted, start the release again")


def next_patch(tags: list[str]) -> tuple[str, str]:
    """The last final release and the patch that follows it, both as tags. It asks nothing about
    `changes/` or what `main` declares: a pull request's rehearsal needs the two names, whether or
    not tonight has a release."""
    last = last_final(tags)
    if last is None:
        raise Stop(
            "the repository has no final release tag (vX.Y.Z), so there is no release to follow"
        )
    return "v{}.{}.{}".format(*last), f"v{last[0]}.{last[1]}.{last[2] + 1}"


def rehearse_from(*, repo: str, run: Callable[[list[str]], str] | None = None) -> str:
    """The release the upgrade is rehearsed from: the highest final one that was PUBLISHED.

    NOT THE LAST TAG. A tag whose release the scan stopped, or that failed half way, has no
    release page: nobody runs that version, and there is no installer of it to download. A night
    that rehearsed from it would stop, and so would every night after it."""
    run = run or _command
    listed = json.loads(run(["gh", "api", f"repos/{repo}/releases?per_page=100"]))
    last = last_final([one["tag_name"] for one in listed
                       if not one["draft"] and not one["prerelease"]])
    if last is None:
        raise Stop("the repository has published no final release (vX.Y.Z), so there is none to "
                   "rehearse the upgrade from")
    return "v{}.{}.{}".format(*last)


def next_development(version: str) -> str:
    """The version `main` declares after `version` is tagged from it: the next night's patch, the
    one it would be released as (#917)."""
    found = _FINAL.match(version)
    if not found:
        raise Stop(f"`{version}` is not a final version (x.y.z)")
    return f"{found.group(1)}.{found.group(2)}.{int(found.group(3)) + 1}.dev0"


def declared_in(pyproject: str) -> str:
    found = re.search(r'^version = "([^"]+)"$', pyproject, re.MULTILINE)
    if not found:
        raise Stop("pyproject.toml has no `version = \"…\"` line")
    return found.group(1)


def declare(root: Path, version: str) -> None:
    """Write `version` where the package declares it, in both files, so they agree. The API's
    description (`docs/reference/openapi.json`) and the integration contract
    (`docs/reference/integration-contract.json`) are written again by their own commands
    afterwards."""
    for path, pattern, line in (
        (root / PYPROJECT, r'^version = "[^"]+"$', f'version = "{version}"'),
        (root / PACKAGE, r'^__version__ = "[^"]+"$', f'__version__ = "{version}"'),
    ):
        text, count = re.subn(
            pattern, line, path.read_text(encoding="utf-8"), count=1, flags=re.MULTILINE
        )
        if count != 1:
            raise Stop(f"{path} has no version line to rewrite")
        path.write_text(text, encoding="utf-8")


@dataclass(frozen=True)
class Checks:
    """What a head's checks say: `waiting`, `green`, `red` or `refused`, the names that say it,
    and for `red` the ids of the check runs that failed."""

    state: str
    names: tuple[str, ...] = ()
    failed: frozenset[int] = frozenset()


def checks(check_runs: list[dict], ignore: frozenset[int] = frozenset()) -> Checks:
    """Whether a release's pull request may merge, from its head's check runs as GitHub's API
    lists them.

    MORE THAN THE RULESET ASKS. `main` requires `test` and the review. A release is not merged on
    those two alone: every check of the head has to have passed, and `EXPECTED` has to be among
    them.

    THE LATEST RUN OF A NAME IS THE ONE READ, because a check that ran twice is listed twice.
    `ignore` holds the check runs that are not read at all: the note check that started before
    the pull request had its label, which fails, and fails again however often it is run.

    `red` IS SAID ONLY WHEN NOTHING IS RUNNING, because a run that is still going cannot be run
    again, and `refused` at once, because the review reads a head once. It ends as `failure` for
    changes requested, and as `action_required` when it is inconclusive or could not finish.
    `cancelled` is a review that a newer one of the same head replaced, so it is waited for. ONLY
    `success` IS A PASS: a review that was skipped, or that only comments, lets no release
    through."""
    latest: dict[str, dict] = {}
    for run in check_runs:
        if run["id"] in ignore:
            continue
        if run["name"] == REVIEW and (run.get("app") or {}).get("slug") not in REVIEW_APPS:
            continue
        held = latest.get(run["name"])
        if held is None or (run.get("started_at") or "", run["id"]) > (
            held.get("started_at") or "", held["id"]
        ):
            latest[run["name"]] = run
    # The review is read apart: while CI is red it stays queued, and is not a run to wait for.
    answer = latest.pop(REVIEW, {})
    review = answer.get("conclusion") if answer.get("status") == "completed" else None
    if review not in (None, "success", "cancelled"):
        return Checks("refused", (REVIEW,))
    unfinished = sorted(name for name, run in latest.items() if run.get("status") != "completed")
    unfinished += [name for name in EXPECTED if name not in latest]
    if unfinished:
        return Checks("waiting", tuple(unfinished))
    red = {name: run for name, run in latest.items() if run.get("conclusion") not in PASSED}
    if red:
        return Checks("red", tuple(sorted(red)), frozenset(run["id"] for run in red.values()))
    if review != "success":
        return Checks("waiting", (REVIEW,))
    return Checks("green")


def body_of(version: str, notes: str, fragments: int, date: str, issue: str, where: str) -> str:
    """The description of a release's pull request. A description holds 65,536 characters, and
    the notes of a night after a long gap are longer, so they are then left to `CHANGELOG.md`."""
    tracked = f", tracked in #{issue}" if issue else ""
    by = f" Opened by the nightly release workflow: {where}." if where else ""
    # THE ONE CLOSING WORD OF THE DESCRIPTION, and never on the tracking issue, which the last
    # job closes after the tag.
    scope = (
        f"Closes #{SCOPE}, the issue that says what a pull request of a release may contain: "
        f"the review reads this one against it. It is closed already, and stays the scope of "
        f"every such pull request.\n\n"
    )
    if not _FINAL.match(version):
        return (
            f"The package declares `{version}`, the development version of the next night's "
            f"patch{tracked} (`docs/RELEASING.md`, \"Versions\").{by}\n\n{scope}"
            f"- **Version line:** `{PYPROJECT}`, `{PACKAGE}`, and `{OPENAPI}` written again with "
            f"`python -m beeverforge.api.openapi`; the integration contract `{CONTRACT}` written "
            f"again with `python -m beeverforge.api.contract`.\n"
            f"- **Nothing else changes.** It carries `{LABEL}`: there is nothing here a reader of "
            f"the notes would notice.\n"
        )
    head = (
        f"Release {version}{tracked}: the package declares `{version}`, and its notes are "
        f"assembled (`docs/RELEASING.md`, \"The version pull request\").{by}\n\n{scope}"
        f"- **Version line:** `{PYPROJECT}`, `{PACKAGE}`, and `{OPENAPI}` written again with "
        f"`python -m beeverforge.api.openapi`; the integration contract `{CONTRACT}` written "
        f"again with `python -m beeverforge.api.contract`.\n"
        f"- **Notes:** `python3 scripts/release_notes.py assemble {version} --date {date}` wrote "
        f"the `{version}` section at the top of `{CHANGELOG}` and removed the {fragments} "
        f"fragments it used from `{FRAGMENTS}/`.\n"
        f"- **Nothing else changes.** It carries `{LABEL}` because it assembles the notes and "
        f"adds none.\n"
    )
    # A CLOSING WORD IN THE NOTES WOULD ACT: GitHub reads a description for them, links the issue
    # to this pull request and closes it at the merge, and the review would read it as scope.
    if _CLOSING.search(notes):
        return (
            f"{head}\nThe section names an issue after a closing word, which a description would "
            f"act on: read it in this pull request's `{CHANGELOG}`.\n"
        )
    whole = f"{head}\n## The notes\n\n{notes.strip()}\n"
    if len(whole) <= 60000:
        return whole
    return (
        f"{head}\nThe section is too long for a description (GitHub holds one to 65,536 "
        f"characters): read it in this pull request's `{CHANGELOG}`.\n"
    )


def fragments_in(root: Path) -> list[str]:
    """The names of the fragments in `changes/`. A name that starts with a dot is not one."""
    directory = root / FRAGMENTS
    if not directory.is_dir():
        return []
    return sorted(path.name for path in directory.iterdir()
                  if path.is_file() and not path.name.startswith("."))


#: The waits between the tries of a command the network can drop (#894): four tries in all.
WAITS = (15, 30, 60)
#: How a wait is waited: the tests take it.
_pause = time.sleep


def _now() -> dt.datetime:
    """The wall clock, in one place, so a test sets the night instead of reading it."""
    return dt.datetime.now(ZONE)


#: What makes a `gh api` call one that writes. With none of them it is a GET.
_WRITES = ("-X", "--method", "-f", "--raw-field", "-F", "--field", "--input")


def _again(command: list[str]) -> bool:
    """Whether a command can run twice with no other effect, so a dropped connection is worth a
    second try: it only reads, or it puts back what is there already. `git push` is one: the
    version branch is pushed by force with the same head, and a tag pushed already is found up
    to date. A command that writes is never run twice, as it could act twice."""
    if command[:2] in (["git", "fetch"], ["git", "push"]):
        return True
    if command[:3] in (["gh", "run", "list"], ["gh", "run", "view"]):
        return True
    # A GRAPHQL QUERY IS A READ (review of 9c1e9c7): its `-f` and `-F` carry the query and its
    # variables. A mutation, or a body from a file, may write.
    if command[:3] == ["gh", "api", "graphql"]:
        asked = [word[len("query="):].lstrip() for word in command[3:] if word.startswith("query=")]
        return bool(asked) and all(query.startswith(("query", "{")) for query in asked) \
            and "--input" not in command
    return command[:2] == ["gh", "api"] and not any(word in _WRITES for word in command[2:])


def _command(command: list[str]) -> str:
    """Run `gh`, `git` or Python and give what it printed. A command that fails stops the
    release with what it said, which never holds the token: that travels in the environment.

    WHAT THE NETWORK DROPS IS TRIED AGAIN (#894): a command `_again` allows runs up to four
    times, 15, 30 and 60 seconds apart, and each failed try is said in the log. At 02:00 nobody
    starts a run again, and one dropped connection would leave the night unreleased."""
    tries = len(WAITS) + 1 if _again(command) else 1
    for tried in range(1, tries + 1):
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode == 0:
            return done.stdout
        said = (done.stderr or done.stdout).strip()[-800:]
        if tried < tries:
            wait = WAITS[tried - 1]
            print(f"`{' '.join(command[:4])}` failed (try {tried} of {tries}), trying again in "
                  f"{wait}s: {said[-300:]}", file=sys.stderr)
            _pause(wait)
    if tries > 1:
        raise Stop(f"`{' '.join(command[:4])}` failed in {tries} tries: {said}")
    raise Stop(f"`{' '.join(command[:4])}` failed: {said}")


#: The title `pull_request` gives a release's own pull request, before its merge adds the number.
_DECLARES = re.compile(r"^The package declares (\S+)$")
#: The development version `next_development` writes.
_DEVELOPMENT = re.compile(r"^\d+\.\d+\.\d+\.dev0$")
#: A commit id, and nothing git could read as a name or an option.
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
#: What git's `--name-status` letters say a pull request did to a file.
_DID = {"A": "adds", "C": "copies", "D": "removes", "M": "changes", "R": "renames",
        "T": "changes the type of", "U": "leaves unmerged"}


def own_pull_request(title: str, branch: str, base: str, head: str, *,
                     root: Path = Path("."),
                     run: Callable[[list[str]], str] = _command) -> tuple[str, list[str]]:
    """The version one of the release's own pull requests declares, and one sentence for each
    thing it holds that `pull_request` does not write: none when it holds exactly that (#1225).

    READ FROM ITS COMMITS, NOT FROM WHAT IT SAYS. The review used to ask the model whether such
    a pull request held what #881 lists, and the model's answer depends on things the pull
    request does not: on 2026-12-13 it was "inconclusive" because CI had not finished on the
    head, and on 2026-12-15 the model could not be reached. Either way a night stopped on a pull
    request the release had written itself. What #881 lists is exact, so it is checked here the
    way the release writes it.

    KEPT, AND NOT IN USE: only the Opus review's workflow calls it, and that is disabled. The BVL
    reviews these pull requests as it does any other (`CONTRIBUTING.md`, "Semantic review").

    What is checked:
      - `pyproject.toml` and `beeverforge/__init__.py` are what `declare` writes over them;
      - `docs/reference/openapi.json` differs in `info.version` alone, which says the version;
      - `docs/reference/integration-contract.json` differs in `release` alone, which says the
        version;
      - for a final version, `CHANGELOG.md` gains one section above the ones it had, headed
        `## x.y.z (date)` as `release_notes.py assemble` heads it and carrying the reference of
        each fragment it removes (for one named by a card's key, its line with the number of a
        pull request), and `changes/` loses fragments and nothing else;
      - nothing else is added, changed or removed.
    Which words the notes use is not read: `assemble` wrote them, from the fragments.

    `base` and `head` are commit ids in the checkout at `root`, compared from their merge base, as
    GitHub compares a pull request. Every file is read from git's objects, never from the
    checkout's tree, so nothing the pull request wrote runs or decides what is read."""
    found = _DECLARES.match(title)
    version = found.group(1) if found else ""
    final = bool(_FINAL.match(version))
    if not final and not _DEVELOPMENT.match(version):
        return version, [f"its title, {title!r}, is not `The package declares x.y.z` or "
                         f"`The package declares x.y.z.dev0`"]
    if not _COMMIT.match(base) or not _COMMIT.match(head):
        raise Stop(f"the base {base!r} and the head {head!r} have to be commit ids")
    problems = []
    if branch != f"version/{version}":
        problems.append(f"its branch is `{branch}`, where the release writes `version/{version}`")
    git = ["git", "-C", str(root)]
    start = run([*git, "merge-base", base, head]).strip()

    def show(commit: str, path: Path) -> str:
        return run([*git, "cat-file", "blob", f"{commit}:{path.as_posix()}"])

    # `-z`: each status and each path end in a NUL, so the last of them is followed by nothing.
    listed = run([*git, "diff", "--name-status", "--no-renames", "--ignore-submodules=none", "-z",
                  start, head]).split("\0")[:-1]
    changed = dict(zip(listed[1::2], listed[0::2], strict=True))
    writes = [PYPROJECT, PACKAGE, OPENAPI, CONTRACT, *([CHANGELOG] if final else [])]
    removed = []
    for name, did in changed.items():
        path = Path(name)
        if path in writes and did == "M":
            continue
        named = _FRAGMENT.match(path.name)
        if final and did == "D" and path.parent == FRAGMENTS and named:
            removed.append((path, named))
            continue
        problems.append(f"it {_DID.get(did[:1], 'changes')} `{name}`, which the release does "
                        f"not write")
    for path in writes:
        if path.as_posix() not in changed:
            problems.append(f"it does not change `{path.as_posix()}`, where the release writes "
                            f"{version}")

    with tempfile.TemporaryDirectory() as scratch:
        for path in (PYPROJECT, PACKAGE):
            (Path(scratch) / path).parent.mkdir(parents=True, exist_ok=True)
            (Path(scratch) / path).write_text(show(start, path), encoding="utf-8")
        try:
            declare(Path(scratch), version)
        except Stop:
            problems.append(f"`{PYPROJECT.as_posix()}` or `{PACKAGE.as_posix()}` has no version "
                            f"line at its base")
        else:
            for path in (PYPROJECT, PACKAGE):
                if changed.get(path.as_posix()) == "M" and \
                        (Path(scratch) / path).read_text(encoding="utf-8") != show(head, path):
                    problems.append(f"`{path.as_posix()}` changes more than its version line, "
                                    f"or sets it to another version than {version}")

    if changed.get(OPENAPI.as_posix()) == "M":
        try:
            before, after = json.loads(show(start, OPENAPI)), json.loads(show(head, OPENAPI))
        except ValueError:
            before = after = None
        if not isinstance(before, dict) or not isinstance(before.get("info"), dict):
            problems.append(f"`{OPENAPI.as_posix()}` has no `info` at its base")
        elif after != {**before, "info": {**before["info"], "version": version}}:
            problems.append(f"`{OPENAPI.as_posix()}` changes more than `info.version`, or does "
                            f"not set it to {version}")

    if changed.get(CONTRACT.as_posix()) == "M":
        try:
            before, after = json.loads(show(start, CONTRACT)), json.loads(show(head, CONTRACT))
        except ValueError:
            before = after = None
        if not isinstance(before, dict) or "release" not in before:
            problems.append(f"`{CONTRACT.as_posix()}` has no `release` at its base")
        elif after != {**before, "release": version}:
            problems.append(f"`{CONTRACT.as_posix()}` changes more than `release`, or does not "
                            f"set it to {version}")

    if final and changed.get(CHANGELOG.as_posix()) == "M":
        before, after = show(start, CHANGELOG), show(head, CHANGELOG)
        lines = before.splitlines(keepends=True)
        at = next((i for i, line in enumerate(lines) if line.startswith("## ")), len(lines))
        intro, older = "".join(lines[:at]), "".join(lines[at:])
        if len(after) <= len(intro) + len(older) or not after.startswith(intro) \
                or not after.endswith(older):
            problems.append(f"`{CHANGELOG.as_posix()}` changes more than one new section above "
                            f"the ones it had")
        else:
            section = after[len(intro):len(after) - len(older)]
            headings = [line for line in section.splitlines() if line.startswith("## ")]
            if len(headings) != 1 or not re.match(
                    rf"## {re.escape(version)} \(\d{{4}}-\d{{2}}-\d{{2}}\)\n", section):
                problems.append(f"the section `{CHANGELOG.as_posix()}` gains is not one section "
                                f"headed `## {version} (date)`")
            for path, named in removed:
                ref = named["ref"]
                reference = f"#{ref}" if ref.isdigit() else ref
                if named["key"]:
                    # BY ITS LINE, with the number of a pull request, whichever it is. The
                    # assembly reads that number from GitHub's links or from the history
                    # (`release_notes.py`, `added_by`), and a second reading of it here would
                    # differ from the first for a rebase, a merge commit or a reverted release.
                    line = show(start, path).strip().removeprefix("- ").splitlines()[0].rstrip()
                    end = line[-1] if line.endswith((".", ":")) else ""
                    carried = re.search(rf"^- {re.escape(line.removesuffix(end))} \(#\d+\)"
                                        rf"{re.escape(end)}$", section, re.MULTILINE)
                else:
                    carried = f"({reference})" in section
                if not carried:
                    problems.append(f"it removes the fragment of {reference}, and the new section "
                                    f"of `{CHANGELOG.as_posix()}` does not carry it")
    return version, problems


def own_report(version: str, problems: list[str]) -> tuple[str, str]:
    """The review's verdict on one of the release's own pull requests, and its report, from what
    `own_pull_request` found."""
    what = (f"what #{SCOPE} lists for `{version}`: the version line of `pyproject.toml` and "
            f"`beeverforge/__init__.py`, `info.version` in `docs/reference/openapi.json`, and "
            f"`release` in `docs/reference/integration-contract.json`"
            + (", to that version; and one new section of `CHANGELOG.md`, carrying each fragment "
               "it removes from `changes/`." if _FINAL.match(version) else ", to that version."))
    read = ("Read from its commits by `scripts/nightly_release.py own`, without the model "
            "(#1225). CI is not read here: the nightly release merges it only once every check "
            "of its head has passed.")
    if not problems:
        return "pass", (f"**Verdict: pass.** One of the release's own pull requests, which holds "
                        f"exactly {what}\n\n{read}")
    found = "\n".join(f"- {problem}" for problem in problems)
    return "changes_requested", (
        f"**Verdict: changes requested.** One of the release's own pull requests may hold only "
        f"{what} This one does not:\n\n{found}\n\n{read}")


def _listed(run: Callable[[list[str]], str], workflow: str, *where: str, repo: str) -> dict | None:
    """The newest run of a workflow that `where` selects, or none yet."""
    found = json.loads(run(["gh", "run", "list", "--repo", repo, "--workflow", workflow, *where,
                            "--json", "databaseId,status,conclusion,url"]) or "[]")
    return max(found, key=lambda one: one["databaseId"]) if found else None


def ci_green(
    sha: str,
    *,
    repo: str,
    run: Callable[[list[str]], str] = _command,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    timeout: float = 1800,
    poll: float = 30,
    retry: bool = False,
) -> str:
    """The address of `main`'s CI run on `sha`, once it is green. A release starts from a commit
    whose CI passed (rule 1), so anything else stops it, and the jobs that failed are named:
    that text is what the maintainers read in the issue."""
    deadline = clock() + timeout
    retried = None
    while True:
        found = _listed(run, "ci.yml", "--commit", sha, "--branch", MAIN, "--event", "push",
                        repo=repo)
        if found and found["status"] == "completed":
            if found["conclusion"] == "success":
                return found["url"]
            if retry and found["conclusion"] == "failure":
                # GitHub can still list the old failure immediately after accepting the rerun.
                run_id = found["databaseId"]
                ci = json.loads(run(["gh", "api", f"repos/{repo}/actions/runs/{run_id}"]))
                if (ci["run_attempt"] == 1 and ci["head_sha"] == sha
                        and ci["head_branch"] == MAIN and ci["event"] == "push"):
                    if retried is None:
                        run(["gh", "run", "rerun", str(run_id), "--repo", repo, "--failed"])
                        retried = run_id
                        deadline = clock() + timeout
                    if retried == run_id and clock() < deadline:
                        sleep(poll)
                        continue
            jobs = json.loads(run(["gh", "run", "view", str(found["databaseId"]), "--repo", repo,
                                   "--json", "jobs"]))["jobs"]
            failed = sorted(job["name"] for job in jobs if job.get("conclusion") not in PASSED)
            raise Stop(
                f"`main`'s CI is not green on {sha}, so nothing is released from it. "
                f"Not passed: {', '.join(failed) or found['conclusion']}. {found['url']}"
            )
        if clock() >= deadline:
            raise Stop(
                f"`main`'s CI on {sha} did not finish within {int(timeout)} seconds"
                if found else f"no CI run was found for {sha} on `main`"
            )
        sleep(poll)


def left_at(sha: str, *, run: Callable[[list[str]], str] = _command) -> list[str]:
    """The fragments `changes/` holds at a commit of `main`."""
    run(["git", "fetch", "--quiet", "origin", "main"])
    listed = run(["git", "ls-tree", "--name-only", sha, f"{FRAGMENTS}/"])
    names = (Path(line.strip()).name for line in listed.splitlines() if line.strip())
    return sorted(name for name in names if not name.startswith("."))


def published(
    tag: str,
    *,
    repo: str,
    run: Callable[[list[str]], str] = _command,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    timeout: float = 9600,
    poll: float = 30,
) -> str:
    """The address of the release workflow's run for `tag`, once it passed and the release is
    Latest. A release from `main` is always the highest version, so it is always Latest."""
    deadline = clock() + timeout
    while True:
        found = _listed(run, "release.yml", "--branch", tag, "--event", "push", repo=repo)
        if found and found["status"] == "completed":
            if found["conclusion"] != "success":
                raise Stop(
                    f"the release workflow did not pass for {tag}. The tag exists, so that "
                    f"version is burned: never push it again (docs/RELEASING.md, \"When a "
                    f"release goes wrong\"). {found['url']}"
                )
            break
        if clock() >= deadline:
            raise Stop(f"the release workflow for {tag} did not finish within {int(timeout)} "
                       f"seconds. The tag exists: watch the workflow, and do not tag again")
        sleep(poll)
    latest = json.loads(run(["gh", "api", f"repos/{repo}/releases/latest"]))["tag_name"]
    if latest != tag:
        raise Stop(f"the release workflow passed for {tag}, and Latest is {latest}: {found['url']}")
    return found["url"]


def pull_request(
    version: str,
    *,
    repo: str,
    today: str,
    issue: str = "",
    where: str = "",
    author: str = "",
    root: Path = Path("."),
    run: Callable[[list[str]], str] = _command,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    timeout: float = PR_TIMEOUT,
    poll: float = 20,
) -> str:
    """One of a release's own pull requests, from its branch to its merge: the sha it merged as.

    `version` final (x.y.z): the version line, the API's description and the assembled notes.
    Anything else, which is the next development version: the version line and the description.

    The branch is `version/<version>`, built on `origin/main` as it is fetched here, and pushed
    over one a stopped run left. NOT `release/…`: those branches are release lines, and a
    ruleset keeps them.

    THE TOKEN IS THE RELEASE APP'S (`GH_TOKEN`). A pull request opened with a workflow's own
    token starts no workflow, so its checks would never run. `author` is the App's slug: the
    commit is then the App's, and `git` pushes with the token `gh` holds."""
    final = bool(_FINAL.match(version))
    branch = f"version/{version}"
    title = f"The package declares {version}"

    def api(path: str, *arguments: str):
        return json.loads(run(["gh", "api", path, *arguments]) or "null")

    if author:
        bot = f"{author}[bot]"
        run(["git", "config", "user.name", bot])
        run(["git", "config", "user.email",
             f"{api(f'/users/{bot}')['id']}+{bot}@users.noreply.github.com"])
        run(["gh", "auth", "setup-git"])
    run(["git", "fetch", "--quiet", "origin", "main"])
    base = run(["git", "rev-parse", "origin/main"]).strip()
    run(["git", "checkout", "--quiet", "-B", branch, "origin/main"])
    declare(root, version)
    run([sys.executable, "-m", "beeverforge.api.openapi"])
    run([sys.executable, "-m", "beeverforge.api.contract"])
    paths = [str(PYPROJECT), str(PACKAGE), str(OPENAPI), str(CONTRACT)]
    notes, used = "", 0
    if final:
        used = len(fragments_in(root))
        assemble = [sys.executable, "scripts/release_notes.py", "assemble", version,
                    "--date", today]
        last = last_final(run(["git", "tag", "--list", "v*"]).split())
        listing = None
        try:
            if last is not None:
                # EVERY MERGE SINCE THE LAST RELEASE, READ HERE AND HANDED OVER IN A FILE (#909):
                # `release_notes.py` stays offline.
                handle, listing = tempfile.mkstemp(prefix="merged-", suffix=".json")
                with os.fdopen(handle, "w", encoding="utf-8") as written:
                    json.dump(merged_since("v{}.{}.{}".format(*last), "origin/main", repo=repo,
                                           run=run), written)
                assemble += ["--merged", listing]
            notes = run(assemble)
        finally:
            if listing:
                os.unlink(listing)
        paths.append(str(CHANGELOG))
        # `changes/` is not in the tree when it holds nothing, and `git add` refuses a path
        # that matches nothing.
        if (root / FRAGMENTS).is_dir():
            paths.append(str(FRAGMENTS))
    run(["git", "add", "-A", "--", *paths])
    run(["git", "commit", "--quiet", "-m", title])
    head = run(["git", "rev-parse", "HEAD"]).strip()
    run(["git", "push", "--quiet", "--force", "origin", f"HEAD:refs/heads/{branch}"])

    body = body_of(version, notes, used, today, issue, where)
    owner = repo.split("/")[0]
    found = api(f"repos/{repo}/pulls?head={owner}:{branch}&base=main&state=open")
    if found:
        pull = api(f"repos/{repo}/pulls/{found[0]['number']}", "-X", "PATCH",
                   "-f", f"title={title}", "-f", f"body={body}")
    else:
        pull = api(f"repos/{repo}/pulls", "-f", f"title={title}", "-f", f"head={branch}",
                   "-f", "base=main", "-f", f"body={body}")
    number = pull["number"]
    print(f"pull request #{number}, head {head}, on main at {base}", file=sys.stderr)

    deadline = clock() + timeout

    def runs() -> list[dict]:
        return api(f"repos/{repo}/commits/{head}/check-runs?per_page=100")["check_runs"]

    def wait(names: tuple[str, ...]) -> None:
        if clock() >= deadline:
            raise ChecksTimedOut(
                f"#{number} did not have every check green within {int(timeout)} seconds; "
                f"still waited for: {', '.join(names)}. https://github.com/{repo}/pull/{number}"
            )
        sleep(poll)

    # THE LABEL CAN ONLY BE PUT ON A PULL REQUEST THAT EXISTS, so the note check starts once
    # without it, and that run fails. It is waited for and set aside by its id BEFORE the label
    # goes on: the run the label starts is then the only one read.
    unlabelled: frozenset[int] = frozenset()
    if LABEL not in [label["name"] for label in pull.get("labels") or []]:
        while not unlabelled:
            unlabelled = frozenset(r["id"] for r in runs() if r["name"] == NOTE_CHECK)
            if not unlabelled:
                wait((NOTE_CHECK,))
        api(f"repos/{repo}/issues/{number}/labels", "-f", f"labels[]={LABEL}")

    # ONE RERUN, because one test of the suite is known to fail now and then, and a night's
    # release should not be lost to it. A check that fails again is a failure.
    #
    # THE REVIEW IS NOT ASKED AGAIN AFTER IT (#1142): the BVL starts once `test` has passed on the
    # head and gives no answer while it is red, so a rerun that turns it green is what gets the
    # change reviewed, and no answer was given on the attempt that failed.
    reran: frozenset[int] = frozenset()
    while True:
        seen = checks(runs(), unlabelled)
        if seen.state == "green":
            break
        if seen.state == "refused":
            raise Stop(
                f"the review of #{number} did not pass, so it is not merged: "
                f"https://github.com/{repo}/pull/{number}"
            )
        if seen.state == "red" and not seen.failed <= reran:
            if reran:
                raise Stop(
                    f"checks of #{number} failed again after one rerun: "
                    f"{', '.join(seen.names)}. https://github.com/{repo}/pull/{number}"
                )
            failed = [r for r in runs() if r["id"] in seen.failed]
            workflows = sorted({
                address.group(1) for address in
                (re.search(r"/actions/runs/(\d+)", r.get("details_url") or "") for r in failed)
                if address
            })
            if not workflows:
                raise Stop(
                    f"checks of #{number} failed and are not runs this can start again: "
                    f"{', '.join(seen.names)}. https://github.com/{repo}/pull/{number}"
                )
            print(f"failed, run again once: {', '.join(seen.names)}", file=sys.stderr)
            for workflow in workflows:
                run(["gh", "run", "rerun", workflow, "--repo", repo, "--failed"])
            reran = seen.failed
        wait(seen.names)

    # A FREEZE PUT ON WHILE THE CHECKS RAN (#1676): the tag would be refused after this merge. Asked
    # for a final alone: a development version follows a release that is out already.
    if final:
        why = frozen(repo=repo, run=run)
        if why:
            raise Stop(f"{why}. #{number} is not merged, and nothing was tagged: once it is "
                       f"lifted, start the release again. "
                       f"https://github.com/{repo}/pull/{number}")

    # A PULL REQUEST THAT MERGED MEANWHILE MAY CARRY A FRAGMENT the notes did not assemble: its
    # change would ship in this release and be noted in the next one. A development version
    # assembles no notes, so `main` may move under it.
    if final:
        now = api(f"repos/{repo}/git/ref/heads/main")["object"]["sha"]
        if now != base:
            raise Moved(
                f"main moved from {base} to {now} while #{number} was checked: it is not merged"
            )
    merged = api(f"repos/{repo}/pulls/{number}/merge", "-X", "PUT", "-f", "merge_method=squash",
                 "-f", f"sha={head}", "-f", f"commit_title={title} (#{number})")
    print(f"merged #{number} as {merged['sha']}", file=sys.stderr)
    return merged["sha"]


def start_hotfix(label: str, pull: int, *, repo: str,
                 run: Callable[[list[str]], str] = _command) -> tuple[str, int | None]:
    """A merge that carries the label starts the hotfix: the one write the merge job's token can
    make, a dispatch of this workflow as `kind: patch` for that merge. Nothing is dispatched when
    the merge does not start one, and the dispatch is made once: a write is never run twice."""
    why, issue = labelled(label, pull, repo=repo, run=run)
    if why:
        run(["gh", "workflow", "run", "nightly-release.yml", "--repo", repo, "--ref", "main",
             "-f", "kind=patch", "-f", f"merge={pull}", "-f", f"issue={issue or ''}"])
    return why, issue


def start_hotfix_for(label: str, sha: str, *, repo: str,
                     run: Callable[[list[str]], str] | None = None
                     ) -> tuple[str, int | None, int | None]:
    """The hotfix a push to `main` starts (#1207): that of the pull request whose merge made the
    commit, as `start_hotfix` decides it, with that pull request's number. With no label set
    nothing is asked, and a push no merge made starts nothing."""
    run = run or _command
    if not label.strip():
        return "", None, None
    pull = merged_pull(sha, repo=repo, run=run)
    if pull is None:
        return "", None, None
    why, issue = start_hotfix(label, pull, repo=repo, run=run)
    return why, issue, pull


def _open_issue(title: str, *, repo: str, run: Callable[[list[str]], str]) -> str:
    """The number of the open issue with exactly this title, or ''. A failed lookup stops, as it
    is not an absence: a second issue would be made on a lookup that dropped."""
    found = json.loads(run(["gh", "issue", "list", "--repo", repo, "--state", "open",
                            "--search", f'"{title}" in:title', "--json", "number,title"]) or "[]")
    return next((str(one["number"]) for one in found if one.get("title") == title), "")


def note_in_issue(title: str, body: str, *, repo: str,
                  run: Callable[[list[str]], str] = _command) -> str:
    """Write `body` in the open issue titled `title`, as a comment, or open it with `body`. One
    issue collects a reason that lasts: a week of it is one issue with seven comments."""
    number = _open_issue(title, repo=repo, run=run)
    if number:
        run(["gh", "issue", "comment", number, "--repo", repo, "--body", body])
        return number
    return run(["gh", "issue", "create", "--repo", repo, "--title", title,
                "--body", body]).strip().rsplit("/", 1)[-1]


#: The issue the nights that did not start are written in.
NOT_STARTED = "The nightly release did not start"


def missed_note(night: str, where: str) -> str:
    return (
        f"**{night}: no run of the nightly release went past `due`, so that night released "
        f"nothing.**\n\nGitHub started none of its scheduled runs that night, or each one it "
        f"started stopped before it could ask (#906). This run takes the next night, and "
        f"releases what `main` carries now.\n\n{where}\n"
    )


def not_started_note(today: str, kind: str, stopped: str, where: str) -> str:
    """What a run that could not release says. A run that stopped at `kind` never said what it
    releases, and says nothing in its place."""
    label = f", `{kind}`" if kind else ""
    why = stopped or "The plan job failed before it could say why: its log does."
    return f"**{today}{label}: nothing was released.**\n\n{why}\n\n{where}\n"


def tracking_body(*, kind: str, sha: str, previous: str, started: str, why: str, reason: str,
                  where: str) -> str:
    lines = [
        f"Made by the nightly release workflow: {where}",
        "",
        f"- kind: `{kind}`, planned on `main` at {sha}, whose CI is green, upgrading from "
        f"`{previous}`",
        "- the version pull request is built on `main` as it is when it opens, which may be a "
        "later commit, and merges only when the whole of CI passed on its own head",
        f"- started {started}",
    ]
    if why:
        lines += [
            f"- {why}",
            "- **while this run waits for a release manager's go, the night's runs wait behind "
            "it**: let it through or refuse it; a run refused at its go does not take the night, "
            "and the night's run releases `main` after it (docs/RELEASING.md, \"A hotfix\")",
        ]
    lines += [f"- {reason}", "",
              "Every step writes its result below (docs/RELEASING.md, \"Making a release\")."]
    return "\n".join(lines) + "\n"


def track(version: str, body: str, *, repo: str,
          run: Callable[[list[str]], str] = _command) -> str:
    """The release's tracking issue: the open one titled `Release <version>`, or a new one."""
    title = f"Release {version}"
    number = _open_issue(title, repo=repo, run=run)
    if number:
        return number
    return run(["gh", "issue", "create", "--repo", repo, "--title", title,
                "--body", body]).strip().rsplit("/", 1)[-1]


def _outputs(found: Plan) -> str:
    return "".join(f"{key}={value}\n" for key, value in (
        ("release", "true" if found.release else "false"),
        ("version", found.version),
        ("tag", found.tag),
        ("previous", found.previous),
        ("reason", found.reason),
    ))


def _who_started(parser: argparse.ArgumentParser) -> None:
    """What GitHub says of how a run started, and the login `NIGHTLY_TRIGGER` names: `kind`, `due`
    and `go` each ask `triggered` with them (#1136)."""
    parser.add_argument("--event", required=True, help="what started the run")
    parser.add_argument("--attempt", required=True, type=int, help="which attempt of the run")
    parser.add_argument("--actor", required=True, help="who started this attempt")
    parser.add_argument("--trigger", default="",
                        help=f"the login the variable `{TRIGGER}` names; empty: nobody")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    kinding = commands.add_parser("kind", help="what this run releases, as `key=value` lines")
    _who_started(kinding)
    kinding.add_argument("--kind", default="", help="the input `kind`; empty: nightly")
    kinding.add_argument("--merge", default=None, help="the input `merge`; empty: none")
    asking = commands.add_parser("due", help="does this run take tonight's release")
    _who_started(asking)
    asking.add_argument("--schedule", default="",
                        help="the cron line that started a scheduled run")
    asking.add_argument("--run", required=True, type=int,
                        help="this run's id, which `due` does not count")
    planning = commands.add_parser("plan", help="what to release, as `key=value` lines")
    planning.add_argument("--kind", required=True, choices=("nightly", "patch"))
    planning.add_argument("--merge", default=None,
                          help="the pull request whose merge started the run; empty: none")
    planning.add_argument("--still", default="",
                          help="at the go: stop unless `main` still releases this version")
    labelling = commands.add_parser("labelled", help="does a merged pull request start a hotfix")
    labelling.add_argument("--label", default="", help="the label that starts one; empty: none")
    labelling.add_argument("--pull", required=True, help="the merged pull request")
    labelling.add_argument("--issue", default=None,
                           help="with --started: the issue the first check found; empty: none")
    labelling.add_argument("--started", action="store_true",
                           help="this run is that merge's hotfix: stop unless it starts one")
    hotfixing = commands.add_parser("hotfix", help="start the hotfix a merge pushed to main asks")
    hotfixing.add_argument("--label", default="", help="the label that starts one; empty: none")
    hotfixing.add_argument("--commit", required=True,
                           help="the commit a push to `main` brought: a merge's (#1207)")
    missing = commands.add_parser("missed", help="write a night no run went past in its issue")
    missing.add_argument("--night", required=True, help="the night that released nothing")
    missing.add_argument("--run-url", default="", help="this run's page")
    skipping = commands.add_parser("not-started", help="write why a run released nothing")
    skipping.add_argument("--kind", default="", help="what the run releases, when it said")
    skipping.add_argument("--stopped", default="", help="the reason the plan job gave")
    skipping.add_argument("--run-url", default="", help="this run's page")
    tracking = commands.add_parser("track", help="the release's tracking issue, found or opened")
    tracking.add_argument("--version", required=True)
    tracking.add_argument("--kind", required=True)
    tracking.add_argument("--previous", default="")
    tracking.add_argument("--reason", default="")
    tracking.add_argument("--sha", default="")
    tracking.add_argument("--started", default="")
    tracking.add_argument("--why", default="", help="the merge that started it; empty: none")
    tracking.add_argument("--run-url", default="", help="this run's page")
    going = commands.add_parser("go", help="whose go the run has, as `key=value` lines")
    _who_started(going)
    going.add_argument("--merge", default=None,
                       help="the pull request whose merge started the run; empty: none")
    again = commands.add_parser("rerun", help="stop unless this attempt of the run has its go")
    again.add_argument("--attempt", required=True, type=int, help="which attempt of the run")
    again.add_argument("--given", required=True, help="the attempt the plan job gave the go in")
    again.add_argument("--actor", required=True, help="who started this attempt")
    declaring = commands.add_parser("declare", help="write a version in the package's two files")
    declaring.add_argument("version")
    following = commands.add_parser("next-dev", help="the development version after a release")
    following.add_argument("version")
    commands.add_parser("versions", help="the last release and the next patch, as `key=value`")
    commands.add_parser("rehearse-from", help="the last published release, by its tag")
    opening = commands.add_parser("pull-request", help="a release's pull request, to its merge")
    opening.add_argument("version")
    opening.add_argument("--issue", default="", help="the release's tracking issue")
    opening.add_argument("--as", dest="author", default="", help="the release App's slug")
    merging = commands.add_parser("merged", help="what a version's notes list, as the JSON "
                                                 "`release_notes.py assemble --merged` takes")
    merging.add_argument("version")
    merging.add_argument("--base", default="origin/main", help="what the pull request goes into")
    merging.add_argument("--head", default="HEAD", help="the pull request's branch")
    listing = commands.add_parser("lists", help="CI, on every pull request: a release's own "
                                                "lists exactly what merged")
    listing.add_argument("--branch", required=True, help="the pull request's head branch")
    listing.add_argument("--into", required=True, help="the pull request's base branch")
    listing.add_argument("--base", required=True, help="the pull request's base commit")
    listing.add_argument("--head", required=True, help="the pull request's head commit")
    owning = commands.add_parser("own", help="the review of a release's own pull request, as "
                                             "`key=value` lines")
    owning.add_argument("--title", required=True, help="the pull request's title")
    owning.add_argument("--branch", required=True, help="the pull request's head branch")
    owning.add_argument("--base", required=True, help="the pull request's base commit")
    owning.add_argument("--head", required=True, help="the pull request's head commit")
    owning.add_argument("--root", default=".", help="the checkout that holds both commits")
    ci = commands.add_parser("ci", help="main's CI is green on a commit")
    ci.add_argument("sha")
    ci.add_argument("--retry", action="store_true")
    commands.add_parser("left", help="no fragment is left at a commit").add_argument("sha")
    commands.add_parser("published", help="the release workflow published a tag") \
        .add_argument("tag")
    commands.add_parser("push", help="push a ref, trying again what the network drops") \
        .add_argument("ref")
    args = parser.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY", "")

    try:
        needs_repo = ("due", "plan", "go", "rerun", "labelled", "ci", "left", "published",
                      "pull-request", "hotfix", "missed", "not-started", "track", "lists",
                      "merged", "rehearse-from")
        if args.command in needs_repo and not repo:
            raise Stop("GITHUB_REPOSITORY is not set, so there is no repository to ask")
        if args.command == "kind":
            kind, merge = kind_of(args.event, args.attempt, args.actor, args.trigger, args.kind,
                                  args.merge)
            print(f"kind={kind}\nmerge={'' if merge is None else merge}")
        elif args.command == "due" and not held(args.event, args.attempt, args.actor,
                                                args.trigger):
            # A RUN A PERSON OR A MERGE STARTED IS ALWAYS DUE, and checks no night: it is
            # somebody's start, and its go is a person's (`go`).
            print("due=true\nmissed=")
        elif args.command == "due":
            # THIS RUN IS PLACED BY WHEN IT WAS CREATED, as `went_past` places every other one: a
            # run created at 01:17 in Lisbon that waits past 02:00 for a runner is the night
            # before's, or two runs could each take tonight (review of #907).
            created = created_at(args.run, repo=repo)
            since = night_of(night_of(created) - dt.timedelta(seconds=1))
            # ONLY A SCHEDULED RUN HAS A CRON LINE TO CHECK: the night's trigger's has none.
            schedule = args.schedule if args.event == "schedule" else None
            print(verdict(schedule, created,
                          went_past(since, args.run, repo=repo, trigger=args.trigger,
                                    recover_at=created if args.attempt == 1 else None)), end="")
        elif args.command == "plan":
            listed = subprocess.run(
                ["git", "tag", "--list", "v*"], check=True, capture_output=True, text=True
            )
            tags = listed.stdout.split()
            declared = declared_in(PYPROJECT.read_text(encoding="utf-8"))
            last = last_final(tags)
            merged = merges(merged_commits("v{}.{}.{}".format(*last), "HEAD")) if last else []
            found = unless_frozen(
                plan(args.kind, declared, tags, fragments_in(Path(".")), merged,
                     merge=_number(args.merge, "merge")),
                args.kind, repo=repo, still=bool(args.still))
            if args.still and (not found.release or found.version != args.still):
                # AT THE GO (review of 42f2609): what merged since the plan is checked as the plan
                # checked it, and the release is `main` as it is now, or nothing.
                raise Stop(
                    f"the run planned {args.still}, and `main` now plans "
                    f"{found.version or 'nothing'} ({found.reason}), so nothing is released; the "
                    f"night's run releases `main` as it is, or start one by hand with "
                    f"`kind: nightly`"
                )
            print(_outputs(found), end="")
        elif args.command == "labelled":
            # THE CHECK AGAIN READS WHAT THE FIRST FOUND: the pull request, and the issue it named
            pull = _number(args.pull, "merge")
            given = _number(args.issue, "issue")
            if pull is None:
                raise Stop(_number_missing())
            issues = ([given] if given is not None else []) if args.started else None
            why, issue = labelled(args.label, pull, repo=repo, issues=issues)
            if args.started and not why:
                raise Stop(_not_started(args.label, pull))
            print(f"start=true\nwhy={why}\nissue={issue or ''}" if why else "start=false")
        elif args.command == "hotfix":
            why, issue, pull = start_hotfix_for(args.label, args.commit.strip(), repo=repo)
            print(f"start=true\nwhy={why}\nissue={issue or ''}\npull={pull}" if why
                  else "start=false")
        elif args.command == "missed":
            note_in_issue(NOT_STARTED, missed_note(args.night, args.run_url), repo=repo)
        elif args.command == "not-started":
            today = _now().astimezone(ZONE).date().isoformat()
            note_in_issue(NOT_STARTED, not_started_note(today, args.kind, args.stopped,
                                                        args.run_url), repo=repo)
        elif args.command == "track":
            body = tracking_body(kind=args.kind, sha=args.sha, previous=args.previous,
                                 started=args.started, why=args.why, reason=args.reason,
                                 where=args.run_url)
            print(f"issue={track(args.version, body, repo=repo)}")
        elif args.command == "go":
            environment, started = go(args.event, args.attempt, args.actor, repo=repo,
                                      merge=_number(args.merge, "merge"), trigger=args.trigger)
            print(f"go={environment}\nstarted={started}\nattempt={args.attempt}")
        elif args.command == "rerun":
            print(rerun(args.attempt, args.given, args.actor, repo=repo))
        elif args.command == "declare":
            declare(Path("."), args.version)
        elif args.command == "versions":
            listed = subprocess.run(
                ["git", "tag", "--list", "v*"], check=True, capture_output=True, text=True
            )
            previous, following_patch = next_patch(listed.stdout.split())
            print(f"previous={previous}\nnext={following_patch}")
        elif args.command == "rehearse-from":
            print(rehearse_from(repo=repo))
        elif args.command == "ci":
            print(ci_green(args.sha, repo=repo, retry=args.retry))
        elif args.command == "left":
            left = left_at(args.sha)
            if left:
                raise Stop(
                    f"{args.sha} still holds {', '.join(left)} in `{FRAGMENTS}/`: a pull request "
                    f"merged beside the version pull request. It is not tagged. Revert the "
                    f"version pull request, and run the release again (docs/RELEASING.md, "
                    f"\"Verifying the commit to be tagged\")"
                )
        elif args.command == "published":
            print(published(args.tag, repo=repo))
        elif args.command == "push":
            _command(["git", "push", "origin", args.ref])
        elif args.command == "merged":
            print(json.dumps(merged_for(args.version, args.base, args.head, repo=repo)))
        elif args.command == "lists":
            version = args.branch.removeprefix("version/")
            # A PATCH ON A RELEASE LINE CARRIES WHAT A PERSON PICKED, so its notes are not made of
            # what `main` took. A development version and a candidate assemble no notes.
            if version == args.branch or not _FINAL.match(version) \
                    or args.into.startswith("release/"):
                print(f"`{args.branch}` into `{args.into}` is not a final version made from "
                      f"`{MAIN}`, so there is no list to check.")
                return 0
            with tempfile.TemporaryDirectory() as scratch:
                listing = Path(scratch) / "merged.json"
                listing.write_text(json.dumps(merged_for(version, args.base, args.head,
                                                         repo=repo)), encoding="utf-8")
                # NOT THROUGH `_command`, which keeps the end of what a command said: a difference
                # is read whole.
                return subprocess.run([sys.executable, str(Path(__file__).with_name(
                    "release_notes.py")), "lists", version, "--merged", str(listing)]).returncode
        elif args.command == "own":
            # THE REPORT IS ONE LINE OF JSON, as the review's step outputs carry the model's.
            version, problems = own_pull_request(args.title, args.branch, args.base, args.head,
                                                 root=Path(args.root))
            found, report = own_report(version, problems)
            print(f"verdict={found}\nreport={json.dumps(report)}")
        elif args.command == "pull-request":
            where = ""
            if os.environ.get("GITHUB_RUN_ID"):
                where = (f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}"
                         f"/actions/runs/{os.environ['GITHUB_RUN_ID']}")
            print(pull_request(
                args.version, repo=repo, issue=args.issue, where=where, author=args.author,
                today=_now().astimezone(ZONE).date().isoformat(),
                timeout=float(os.environ.get("RELEASE_PR_TIMEOUT", PR_TIMEOUT)),
                poll=float(os.environ.get("RELEASE_PR_POLL", "20")),
            ))
        else:
            print(next_development(args.version))
    except Moved as moved:
        print(f"::warning::{moved}", file=sys.stderr)
        return MOVED
    except Stop as stop:
        print(f"::error::{stop}", file=sys.stderr)
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as outputs:
                if isinstance(stop, ChecksTimedOut):
                    outputs.write("retryable=true\n")
                outputs.write(f"stopped={' '.join(str(stop).split())}\n")
        # IN THE RUN'S SUMMARY TOO (review of c21ba6f): a run that writes no issue, the merge's,
        # says why where people look, not only in its log.
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
                summary.write(f"\n**Stopped**: {' '.join(str(stop).split())}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
