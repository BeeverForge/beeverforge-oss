#!/usr/bin/env python3
"""The long journey's workflow and release gate, decided (#35, docs/RELEASING.md).

  plan      does `.github/workflows/e2e-journey.yml` run the journey, and on which commit
  release   may `release.yml` publish this tag
  nightly   the nightly release's wait: a green run on its commit, started when there is none
  report    the run's link, in the release's tracking issue
  notice    what whoever gives a hotfix's go reads: it asks to be released without the journey

Two repository variables turn it on, each only at the word `true`: `LONG_JOURNEY_RUNNER` (there is
a runner to run it) and `LONG_JOURNEY_GATE` (a final needs a green run on its commit).

A GREEN RUN is a run of that workflow, from `main`, that passed and uploaded the report named for
the commit. A run from another branch is a workflow nobody reviewed, and counts for nothing. A RUN
THAT CANNOT BE READ IS NOT GREEN.

Standard library only: it runs before anything is installed.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

from scripts import nightly_release as nightly
from scripts import release_notes

Stop = nightly.Stop
Run = Callable[[list[str]], str]

WORKFLOW = "e2e-journey.yml"
#: The job of that workflow that runs the journey.
JOB = "the long journey"
#: The workflow's `run-name` and the report's artifact name, each naming the commit. A test holds
#: the workflow to both.
TITLE = "long journey on {sha}"
ARTIFACT = "long-journey-report-{sha}"

#: The line of an annotated tag's message that releases a hotfix with no green run: who tagged is
#: who decided, and the tag keeps the reason.
TRAILER = "Journey-override:"
_OVERRIDE = re.compile(rf"^{TRAILER}[ \t]*(\S.*?)[ \t]*$", re.MULTILINE)
#: The groups of release notes a hotfix may have (`release_notes.TYPES`).
_HOTFIX_GROUPS = ("Fixes", "Security", "Upgrade notes", "Known limitations")

#: The night waits less than the 6 hours a hosted job may take.
WAIT = 355 * 60
#: How long the run that the version pull request's merge starts has to show up, before the night
#: starts one: two runs of one commit would spend twice.
GRACE = 5 * 60
POLL = 60


def on(value: str) -> bool:
    return value.strip().lower() == "true"


def _read(path: str, run: Run):
    try:
        return json.loads(run(["gh", "api", path]))
    except ValueError as unreadable:
        raise Stop(f"`gh api {path}` answered no JSON") from unreadable


def _of_the_shape_expected(reading):
    """An answer of GitHub's of another shape is one that cannot be read: `Stop`, as no JSON is,
    so the night asks again and says so in the tracking issue."""
    @functools.wraps(reading)
    def read(sha: str, **asked):
        try:
            return reading(sha, **asked)
        except (KeyError, TypeError, AttributeError) as unreadable:
            raise Stop(f"GitHub's answer about the long journey on {sha} could not be read: "
                       f"{unreadable!r}") from unreadable
    return read


def _ours(found: dict, repo: str) -> bool:
    """A run of the journey's workflow as `main` defines it, in this repository."""
    return (found.get("path", "").split("@")[0] == f".github/workflows/{WORKFLOW}"
            and found.get("head_branch") == nightly.MAIN
            and found.get("event") in ("push", "workflow_dispatch")
            and (found.get("head_repository") or {}).get("full_name") == repo)


@_of_the_shape_expected
def green(sha: str, *, repo: str, run: Run = nightly._command) -> str:
    """The address of a green journey run on `sha`, or ""."""
    name = ARTIFACT.format(sha=sha)
    listed = _read(f"repos/{repo}/actions/artifacts?name={name}&per_page=100", run)
    for artifact in listed["artifacts"]:
        if artifact["name"] != name:
            continue
        found = _read(f"repos/{repo}/actions/runs/{artifact['workflow_run']['id']}", run)
        if not (_ours(found, repo) and found.get("status") == "completed"
                and found.get("conclusion") == "success"):
            continue
        # A RUN RE-RUN WITH THE RUNNER OFF SUCCEEDS WITH THE JOURNEY SKIPPED, and keeps the
        # report an earlier red attempt uploaded: the journey's own job has to have passed
        jobs = _read(f"repos/{repo}/actions/runs/{artifact['workflow_run']['id']}/jobs", run)
        if any(job["name"] == JOB and job["conclusion"] == "success" for job in jobs["jobs"]):
            return found["html_url"]
    return ""


@_of_the_shape_expected
def runs_on(sha: str, *, repo: str, run: Run = nightly._command) -> list[dict]:
    """The journey's runs on `sha` among the newest 100, newest first."""
    listed = _read(f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?per_page=100", run)
    return [found for found in listed["workflow_runs"]
            if found.get("display_title") == TITLE.format(sha=sha) and _ours(found, repo)]


def _start(sha: str) -> str:
    return f"gh workflow run {WORKFLOW} --ref {nightly.MAIN} -f candidate={sha}"


def missing(sha: str, *, repo: str, run: Run = nightly._command) -> str:
    """What a refusal says: the run to look at, or how to start one."""
    said = f"there is no green long journey run on {sha}"
    found = runs_on(sha, repo=repo, run=run)
    if found:
        newest = found[0]
        said += (f". Its newest run is {newest.get('conclusion') or newest.get('status')}: "
                 f"{newest['html_url']}")
    return f"{said}. To start one: `{_start(sha)}`"


def fixes_only(changelog: str, version: str) -> bool:
    """Whether the release's notes are a hotfix's: fixes, and what belongs to them."""
    section = release_notes.section_of(changelog, version)
    groups = [line[4:].strip() for line in (section or "").splitlines() if line.startswith("### ")]
    kinds = [g for g in groups if not g.startswith(("Issues closed since", "Merged since"))]
    return bool({"Fixes", "Security"} & set(kinds)) and set(kinds) <= set(_HOTFIX_GROUPS)


def override_of(tag: str, *, repo: str, run: Run = nightly._command) -> str:
    """The reason an annotated tag gives for releasing with no green run, or ""."""
    ref = _read(f"repos/{repo}/git/ref/tags/{tag}", run)["object"]
    if ref["type"] != "tag":
        return ""
    found = _OVERRIDE.search(_read(f"repos/{repo}/git/tags/{ref['sha']}", run)["message"])
    return found.group(1) if found else ""


def release(gate: str, tag: str, sha: str, *, repo: str, changelog: str = "",
            run: Run = nightly._command) -> str:
    """Why `tag` may be published; `Stop` when it may not."""
    if not on(gate):
        return ("The long journey's gate is off (repository variable `LONG_JOURNEY_GATE`): this "
                "release does not wait for a journey run.")
    if "-" in tag:
        return f"{tag} is a candidate, which the long journey's gate does not hold."
    url = green(sha, repo=repo, run=run)
    if url:
        return f"The long journey is green on {sha}: {url}"
    reason = override_of(tag, repo=repo, run=run)
    if reason and fixes_only(changelog, tag.removeprefix("v")):
        return f"RELEASED WITHOUT A GREEN LONG JOURNEY, a hotfix by override: {reason}"
    refused = missing(sha, repo=repo, run=run)
    if reason:
        refused = f"the `{TRAILER}` line is for fixes only, and {tag} carries more; {refused}"
    raise Stop(f"{tag} is not published: {refused}. Nothing was published, so once a run is green "
               f"re-run this release's failed jobs; do not push the tag again.")


def wait(sha: str, *, repo: str, runner: str, run: Run = nightly._command,
         sleep: Callable[[float], None] = time.sleep,
         clock: Callable[[], float] = time.monotonic,
         timeout: float = WAIT, grace: float = GRACE, poll: float = POLL) -> str:
    """The address of a green run on `sha`, waiting for the one under way or starting one. A red
    run stops the release: nothing is retried to green."""
    deadline, after, started = clock() + timeout, clock() + grace, False
    while True:
        going: list[dict] = []
        try:
            url = green(sha, repo=repo, run=run)
            if url:
                return url
            found = runs_on(sha, repo=repo, run=run)
        except Stop as unreadable:
            # not green, and asked again until the deadline: one outage must not end the night
            print(f"::warning::{unreadable}", file=sys.stderr)
        else:
            going = [one for one in found if one.get("status") != "completed"]
            red = [one for one in found if one.get("status") == "completed"
                   and one.get("conclusion") not in ("success", "skipped")]
            if not going and red:
                raise Stop(f"the long journey is not green on {sha}: {red[0]['conclusion']}, "
                           f"{red[0]['html_url']}")
            if not going and not on(runner):
                raise Stop(f"there is no green long journey run on {sha}, and no runner to start "
                           f"one: the repository variable `LONG_JOURNEY_RUNNER` is not `true`. "
                           f"Turn it on, or the gate (`LONG_JOURNEY_GATE`) off")
            if not going and not started and clock() >= after:
                started = True
                try:
                    run(["gh", "workflow", "run", WORKFLOW, "--repo", repo, "--ref", nightly.MAIN,
                         "-f", f"candidate={sha}"])
                except Stop as failed:
                    # asked again after another grace: GitHub may have started it all the same
                    print(f"::warning::{failed}", file=sys.stderr)
                    started, after = False, clock() + grace
        if clock() >= deadline:
            where = going[0]["html_url"] if going else f"`{_start(sha)}`"
            raise Stop(f"no green long journey run on {sha} within {int(timeout / 60)} minutes: "
                       f"{where}")
        sleep(poll)


def notice(gate: str, kind: str, without: str) -> str:
    """What the tracking issue says before the go of a hotfix that asks to skip the journey, or
    "": the go approves that too."""
    reason = " ".join(without.split())
    if not (on(gate) and kind == "patch" and reason):
        return ""
    return (f"**This hotfix asks to be released without a green long journey:** {reason}\n\n"
            f"Whoever gives its go approves that too: unless the commit to be tagged already has a "
            f"green run, it is tagged without one, and the reason is kept in the tag.")


def night(gate: str, sha: str, kind: str, without: str, *, repo: str, runner: str,
          run: Run = nightly._command, **waiting) -> tuple[str, str]:
    """`(what to say, the override to record in the tag)` for the nightly release."""
    if not on(gate):
        return ("The long journey's gate is off (repository variable `LONG_JOURNEY_GATE`): this "
                "release does not wait for a journey run.", "")
    reason = " ".join(without.split())
    if reason and kind == "patch":
        url = green(sha, repo=repo, run=run)
        if not url:
            return (f"**Released without a green long journey, a hotfix by override:** {reason}",
                    reason)
    else:
        url = wait(sha, repo=repo, runner=runner, run=run, **waiting)
    note = "" if not reason or kind == "patch" else " `without_journey` is for a hotfix only."
    return f"**The long journey is green on {sha}:** {url}{note}", ""


def plan(event: str, ref: str, sha: str, candidate: str, runner: str, *,
         run: Run = nightly._command) -> dict[str, str]:
    """What `e2e-journey.yml` does: `run` the journey on `sha`, `dispatch` it on `main`, or
    neither, and `why`."""
    said = {"run": "false", "dispatch": "false", "sha": "", "version": "", "why": ""}
    if not on(runner):
        return said | {"why": "Skipped: no runner is configured (the repository variable "
                              "`LONG_JOURNEY_RUNNER` is not `true`, docs/long-journey.md)."}

    def version_at(commit: str) -> str:
        return nightly.declared_in(run(["git", "show", f"{commit}:pyproject.toml"]))

    if event == "push" and ref.startswith("refs/tags/"):
        # run from `main`: the secrets' environment and the runner accept `main` alone
        return said | {"dispatch": "true", "sha": sha, "why": f"{ref} is started on `main`."}
    if event == "push":
        version = version_at(sha)
        if not nightly._FINAL.match(version) or version == version_at(f"{sha}^"):
            return said | {"why": "Skipped: this commit declares no new final version, so no tag "
                                  "is about to be made of it."}
    elif event == "workflow_dispatch":
        asked = candidate.strip() or sha
        if ref != f"refs/heads/{nightly.MAIN}":
            raise Stop(f"start the long journey on `{nightly.MAIN}`, with the candidate as input")
        if asked.startswith("-"):
            raise Stop(f"`{asked}` is no tag or commit")
        sha = run(["git", "rev-parse", "--verify", "--end-of-options",
                   f"{asked}^{{commit}}"]).strip()
        # THE CANDIDATE'S CODE RUNS BESIDE THE MODEL'S CREDENTIAL, so it is a commit that was
        # merged here: a fork's pull request head can be named by its sha, and is not
        held = [b.strip() for b in run(["git", "branch", "-r", "--contains", sha]).splitlines()]
        if not any(b == f"origin/{nightly.MAIN}" or b.startswith("origin/release/") for b in held):
            raise Stop(f"{sha} is on neither `main` nor a `release/*` branch, so it is not run")
        if asked != sha:
            # A RUN IS FOUND BY THE WHOLE SHA IN ITS NAME: one named for a tag or a short sha is
            # one the night would not see, and it would pay for a second
            return said | {"dispatch": "true", "sha": sha,
                           "why": f"`{asked}` is {sha}, and is started by that name."}
        version = version_at(sha)
    else:
        raise Stop(f"the long journey is not started by `{event}`")
    return said | {"run": "true", "sha": sha, "version": version,
                   "why": f"The long journey runs on {sha} ({version})."}


def report(version: str, sha: str, result: str, url: str, *, repo: str,
           run: Run = nightly._command) -> str:
    """Write the run in the newest tracking issue `Release <version>`, open or closed: a release
    with the gate off is published, and its issue closed, before the run ends."""
    title = f"Release {version}"
    listed = json.loads(run(["gh", "issue", "list", "--repo", repo, "--state", "all", "--search",
                             f'"{title}" in:title', "--json", "number,title"]) or "[]")
    numbers = [one["number"] for one in listed if one["title"] == title]
    if not numbers:
        return f"No tracking issue `{title}`: the report is on the run's page, {url}"
    verdict = "green" if result == "success" else f"NOT green ({result})"
    run(["gh", "issue", "comment", str(max(numbers)), "--repo", repo, "--body",
         f"**Long journey on {sha}: {verdict}.** Its report is the artifact "
         f"`{ARTIFACT.format(sha=sha)}` of the run: {url}"])
    return f"Written in issue #{max(numbers)}."


def _write(variable: str, text: str) -> None:
    if os.environ.get(variable):
        with open(os.environ[variable], "a", encoding="utf-8") as written:
            written.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    planning = commands.add_parser("plan")
    for option in ("--event", "--ref", "--sha"):
        planning.add_argument(option, required=True)
    planning.add_argument("--candidate", default="")
    planning.add_argument("--runner", default="")
    releasing = commands.add_parser("release")
    releasing.add_argument("--gate", default="")
    releasing.add_argument("--tag", required=True)
    releasing.add_argument("--sha", required=True)
    nighting = commands.add_parser("nightly")
    for option in ("--gate", "--runner", "--without", "--issue"):
        nighting.add_argument(option, default="")
    nighting.add_argument("--sha", required=True)
    nighting.add_argument("--kind", required=True)
    reporting = commands.add_parser("report")
    for option in ("--version", "--sha", "--result", "--run-url"):
        reporting.add_argument(option, required=True)
    noticing = commands.add_parser("notice")
    for option in ("--gate", "--kind", "--without", "--issue"):
        noticing.add_argument(option, default="")
    args = parser.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY", "")

    def comment(text: str) -> None:
        if args.issue:
            nightly._command(["gh", "issue", "comment", args.issue, "--repo", repo,
                              "--body", text])

    try:
        if args.command == "plan":
            found = plan(args.event, args.ref, args.sha, args.candidate, args.runner)
            _write("GITHUB_OUTPUT", "".join(f"{k}={v}\n" for k, v in found.items()))
            said = found["why"]
        elif args.command == "release":
            path = Path(release_notes.CHANGELOG)
            said = release(args.gate, args.tag, args.sha, repo=repo,
                           changelog=path.read_text(encoding="utf-8") if path.is_file() else "")
        elif args.command == "nightly":
            try:
                said, override = night(args.gate, args.sha, args.kind, args.without, repo=repo,
                                       runner=args.runner)
            except Stop as stop:
                comment(f"**Nothing was tagged:** {stop}. Once a run is green, re-run this "
                        f"release's failed jobs (docs/RELEASING.md, \"The long journey's gate\").")
                raise
            _write("GITHUB_OUTPUT", f"override={override}\n")
            if on(args.gate):
                comment(said)
        elif args.command == "notice":
            said = notice(args.gate, args.kind, args.without)
            if said:
                comment(said)
        else:
            said = report(args.version, args.sha, args.result, args.run_url, repo=repo)
    except Stop as stop:
        print(f"::error::{stop}", file=sys.stderr)
        _write("GITHUB_STEP_SUMMARY", f"\n**Stopped**: {stop}\n")
        if args.command == "notice":        # what the run says in the issue of a release not started
            _write("GITHUB_OUTPUT", f"stopped={' '.join(str(stop).split())}\n")
        return 1
    except (KeyError, TypeError, ValueError) as unreadable:
        # an answer of a shape nobody expected is not a green run
        print(f"::error::GitHub's answer could not be read: {unreadable!r}", file=sys.stderr)
        return 1
    print(said)
    _write("GITHUB_STEP_SUMMARY", f"{said}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
