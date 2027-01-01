"""`main` is released every night by a workflow, and a hotfix is one action (#879).

WHAT WAS MISSING. `docs/RELEASING.md` releases `main` every night and a hotfix when one is needed,
and every step was taken by hand, by a release manager giving a go to each one. A night nobody
was at the keyboard released nothing. (The night was the next minor then, and is the next patch
since #917; a hotfix is the same number and carries fixes only.)

Now `.github/workflows/nightly-release.yml` takes the steps, in order, and each decision it makes
is a function of `scripts/nightly_release.py`. This file asks those functions offline, with fake
inputs, and runs `scripts/rehearse-upgrade.sh` against a `docker` and a `curl` that are fakes:

  the hour       a night is released once, by the first run after 02:00 in Lisbon, summer and
                 winter; a run GitHub drops or starts late does not lose the night, and a
                 night no run went past is written down (#906)
  the trigger    the first attempt of a dispatch by the account `NIGHTLY_TRIGGER` names is the
                 night's run, whatever its inputs say; empty, nothing changes (#1136)
  the plan       the next patch when `changes/` holds a fragment or anything merged, nothing when
                 it holds neither; a hotfix, the same patch, only when `main` carries nothing but
                 fixes; never over a release left half made
  the freeze     nothing is released, merged or tagged while the ruleset `release freeze` is on, at
                 the plan, at the go or before the merge; what cannot be read is not "off" (#1676)
  the checks     a release's pull request merges on every check of its head, not on the review
                 alone; the note check that ran before the label is not read
  the pull       opened as the App, labelled, waited for, one rerun of a failed check, never
  request        merged when the review did not pass it or `main` moved under its notes
  the rehearsal  what it writes into an installation and what it reads back; the script uses the
                 installer's own functions, fails when a value is lost, and leaves nothing behind

Nothing here reads `docs/RELEASING.md` or a workflow's step text: the workflows are thin
wrappers that call the script, and the script is what is tested. The only tests that still read
a workflow are those under "what only the workflow can show" below, and each says why. No test
waits on real time or reads the wall clock: the script's clock (`_now`), its pause and its poll
clock are all taken by the tests, and `_now` fails in a test that did not set it.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "nightly_release.py"
MARKS = ROOT / "scripts" / "rehearse_upgrade.py"
REHEARSAL = ROOT / "scripts" / "rehearse-upgrade.sh"
INSTALLER = ROOT / "install.sh"
WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "nightly-release.yml"
ON_A_PULL_REQUEST = WORKFLOWS / "upgrade-rehearsal.yml"
#: The Opus review, kept disabled: it checks the release's own pull requests with the script's
#: `own` (#1225).
REVIEW = WORKFLOWS / "opus-semantic-review.yml"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module                      # a dataclass looks its module up by name
    spec.loader.exec_module(module)
    return module


NIGHT = _load(SCRIPT, "nightly_release")
UPGRADE = _load(MARKS, "rehearse_upgrade")
NOTES = _load(ROOT / "scripts" / "release_notes.py", "release_notes_for_the_night")
UTC = dt.UTC


@pytest.fixture(autouse=True)
def _no_wall_clock(monkeypatch):
    """No test reads the wall clock: one that needs a date sets the script's `_now`."""
    def unset() -> dt.datetime:
        raise AssertionError("the script read its clock, and this test did not set `_now`")
    monkeypatch.setattr(NIGHT, "_now", unset)


def _workflow(path: Path = WORKFLOW) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _on(workflow: dict) -> dict:
    return workflow.get("on") or workflow[True]      # YAML reads a bare `on` as a boolean


# ── the hour ─────────────────────────────────────────────────────────────────────────────────


def _chances(night: dt.date, late: dt.timedelta = dt.timedelta(0)) -> list[dt.datetime]:
    """When GitHub starts the workflow on one UTC date: every hour of the cron line, `late`."""
    (line,) = NIGHT.CRONS
    minute, hours = line.split()[:2]
    first, last = (int(hour) for hour in hours.split("-"))
    return [dt.datetime(night.year, night.month, night.day, hour, int(minute), tzinfo=UTC) + late
            for hour in range(first, last + 1)]


def _released(starts, taken=()) -> list[dt.datetime]:
    """Ask `due` at each start, in order, as the runs would: a run it lets through takes its night."""
    taken, released = list(taken), []
    for start in sorted(starts):
        if NIGHT.due(NIGHT.CRONS[0], start, taken):
            taken.append(start)
            released.append(start)
    return released


def _nights(year: int):
    night = dt.date(year, 1, 1)
    while night.year == year:
        yield night
        night += dt.timedelta(days=1)


#: The run that released the night before the first night a test walks.
_BEFORE = dt.datetime(2026, 12, 31, 2, 17, tzinfo=UTC)


@pytest.mark.parametrize("late", [dt.timedelta(0), dt.timedelta(minutes=50), dt.timedelta(hours=11)],
                         ids=["on time", "50 minutes late", "11 hours late"])
def test_every_night_is_released_once_by_its_first_run_after_two_in_lisbon(late):
    """GitHub's cron has no time zone, and starts runs late when it is busy: 10 and 11 hours late
    in this repository (#906). Every night of a year, summer and winter, exactly one run releases,
    and it is the first one to start after 02:00 in Lisbon."""
    starts = [start for night in _nights(2027) for start in _chances(night, late)]
    released = _released(starts, [_BEFORE])
    nights = [start.astimezone(NIGHT.ZONE) - dt.timedelta(hours=2) for start in released]
    assert [n.date() for n in nights] == list(_nights(2027)), "a night released twice, or not at all"
    for start in released:
        first = min(s for s in starts if s.astimezone(NIGHT.ZONE).date() == start.astimezone(NIGHT.ZONE).date()
                    and s.astimezone(NIGHT.ZONE).hour >= NIGHT.HOUR)
        assert start == first, f"{start}: not the first run after 02:00 in Lisbon"
    if not late:
        assert {(s.astimezone(NIGHT.ZONE).hour, s.minute) for s in released} == {(2, 17)}


def test_a_night_whose_first_runs_github_drops_is_released_by_the_next_one_it_starts():
    """GitHub drops runs at its busiest minutes (#906). Tonight's first five are dropped: the sixth
    releases."""
    night = dt.date(2027, 1, 15)
    kept = _chances(night)[5:]
    assert _released(kept, [dt.datetime(2027, 1, 14, 2, 17, tzinfo=UTC)]) == [kept[0]]


def test_a_run_that_starts_after_its_night_was_released_releases_nothing():
    tonight = dt.datetime(2027, 1, 15, 2, 17, tzinfo=UTC)
    assert not NIGHT.due(NIGHT.CRONS[0], dt.datetime(2027, 1, 15, 5, 17, tzinfo=UTC), [tonight])
    assert not NIGHT.due(NIGHT.CRONS[0], dt.datetime(2027, 1, 15, 23, 59, tzinfo=UTC), [tonight])


def test_a_run_before_two_in_lisbon_belongs_to_the_night_before():
    """01:17 UTC in winter is 01:17 in Lisbon: the night before's run, late. It releases only when
    that night was released by nothing."""
    early = dt.datetime(2027, 1, 15, 1, 17, tzinfo=UTC)
    assert not NIGHT.due(NIGHT.CRONS[0], early, [dt.datetime(2027, 1, 14, 2, 17, tzinfo=UTC)])
    assert NIGHT.due(NIGHT.CRONS[0], early, [dt.datetime(2027, 1, 13, 2, 17, tzinfo=UTC)])


def test_the_night_starts_at_two_in_lisbon_across_both_changes_of_hour():
    for when, start in (
        (dt.datetime(2027, 3, 28, 1, 30, tzinfo=UTC), dt.datetime(2027, 3, 28, 1, 0, tzinfo=UTC)),
        (dt.datetime(2027, 3, 28, 0, 30, tzinfo=UTC), dt.datetime(2027, 3, 27, 2, 0, tzinfo=UTC)),
        (dt.datetime(2027, 10, 31, 1, 30, tzinfo=UTC), dt.datetime(2027, 10, 30, 1, 0, tzinfo=UTC)),
        (dt.datetime(2027, 10, 31, 2, 30, tzinfo=UTC), dt.datetime(2027, 10, 31, 2, 0, tzinfo=UTC)),
    ):
        assert NIGHT.night_of(when) == start, when
        assert NIGHT.night_of(when).astimezone(NIGHT.ZONE).hour == NIGHT.HOUR


def test_a_night_no_run_went_past_is_named_by_the_run_that_takes_the_next():
    """A run GitHub never started writes nothing. The run that takes a night looks at the night
    before, and names it when no run went past `due` then (#906)."""
    now = dt.datetime(2027, 1, 15, 2, 17, tzinfo=UTC)
    assert NIGHT.missed(now, [dt.datetime(2027, 1, 13, 2, 17, tzinfo=UTC)]) == dt.date(2027, 1, 14)
    assert NIGHT.missed(now, [dt.datetime(2027, 1, 14, 9, 17, tzinfo=UTC)]) is None
    assert NIGHT.missed(now, [dt.datetime(2027, 1, 15, 1, 59, tzinfo=UTC)]) is None   # late, its night


def test_due_writes_whether_the_run_releases_and_the_night_it_missed():
    now = dt.datetime(2027, 1, 15, 2, 17, tzinfo=UTC)
    line = NIGHT.CRONS[0]
    assert NIGHT.verdict(line, now, [dt.datetime(2027, 1, 13, 2, 17, tzinfo=UTC)]) == \
        "due=true\nmissed=2027-01-14\n"
    assert NIGHT.verdict(line, now, [dt.datetime(2027, 1, 14, 2, 17, tzinfo=UTC)]) == \
        "due=true\nmissed=\n"
    assert NIGHT.verdict(line, now, [dt.datetime(2027, 1, 15, 2, 17, tzinfo=UTC)]) == \
        "due=false\nmissed=\n"


def test_a_cron_line_the_script_does_not_know_stops_the_run():
    with pytest.raises(NIGHT.Stop, match="changed apart"):
        NIGHT.due("30 3 * * *", dt.datetime(2027, 1, 1, 3, 30, tzinfo=UTC), [])


def test_no_run_is_asked_for_at_the_start_of_an_hour():
    """GitHub names the start of every hour as when a scheduled run is most often late or dropped."""
    for line in NIGHT.CRONS:
        assert line.split()[0] not in ("0", "*"), line


def test_a_night_has_chances_after_two_in_lisbon_summer_and_winter():
    for night in (dt.date(2027, 1, 15), dt.date(2027, 7, 15)):
        after = [s for s in _chances(night) if s.astimezone(NIGHT.ZONE).hour >= NIGHT.HOUR]
        assert len(after) >= 6, night
        assert after[0].astimezone(NIGHT.ZONE).hour == NIGHT.HOUR, night


# ── which runs went past `due` (#906) ────────────────────────────────────────────────────────


class Runs:
    """`gh api` for the workflow's runs and their jobs. Every call is kept."""

    def __init__(self, runs: dict[int, tuple[str, str | None, str | None]]):
        # id -> (created_at, the plan step's status, its conclusion); None: no plan step
        self.runs = runs
        self.asked: list[list[str]] = []

    def __call__(self, command: list[str]) -> str:
        self.asked.append(command)
        path = command[2]
        if "/actions/workflows/" in path:
            return json.dumps({"total_count": len(self.runs), "workflow_runs": [
                {"id": rid, "created_at": created, "run_attempt": 1}
                for rid, (created, _, _) in self.runs.items()]})
        rid = int(re.search(r"/actions/runs/(\d+)/jobs", path).group(1))
        _, status, conclusion = self.runs[rid]
        steps = [{"name": "is tonight's release still to make", "status": "completed",
                  "conclusion": "success"}]
        if status:
            steps.append({"name": NIGHT.PLAN_STEP, "status": status, "conclusion": conclusion})
        return json.dumps({"total_count": 1, "jobs": [{"name": NIGHT.PLAN_JOB, "steps": steps}]})


def test_a_run_whose_plan_step_ran_took_its_night_and_one_that_stopped_at_due_did_not():
    runs = Runs({
        11: ("2027-01-15T02:17:40Z", "completed", "success"),      # released, or said nothing to
        12: ("2027-01-15T03:17:20Z", "completed", "skipped"),      # its night was taken
        13: ("2027-01-15T04:17:10Z", "completed", "failure"),      # went past, and stopped
        14: ("2027-01-15T05:17:00Z", "in_progress", None),         # going past now
        15: ("2027-01-15T06:17:00Z", None, None),                  # failed before its plan step
        16: ("2027-01-15T07:17:00Z", "completed", "success"),      # this run
    })
    since = dt.datetime(2027, 1, 14, 2, 0, tzinfo=UTC)
    got = NIGHT.went_past(since, 16, repo="o/r", run=runs)
    assert got == [dt.datetime(2027, 1, 15, 2, 17, 40, tzinfo=UTC),
                   dt.datetime(2027, 1, 15, 4, 17, 10, tzinfo=UTC),
                   dt.datetime(2027, 1, 15, 5, 17, tzinfo=UTC)]
    listing = runs.asked[0]
    assert listing[:2] == ["gh", "api"] and len(listing) == 3, "a read, which a dropped call retries"
    assert listing[2] == ("repos/o/r/actions/workflows/nightly-release.yml/runs"
                          "?per_page=100&created=%3E%3D2027-01-14T02:00:00Z&page=1")
    jobs = [c[2] for c in runs.asked[1:]]
    assert "repos/o/r/actions/runs/16/jobs?filter=all&per_page=100" not in jobs, "this run"
    assert "repos/o/r/actions/runs/11/jobs?filter=all&per_page=100" in jobs   # every attempt


class DueRuns(Runs):
    """`Runs`, and the run `due` is asked in: `gh api repos/o/r/actions/runs/<id>`."""

    def __init__(self, runs, this: tuple[int, str]):
        super().__init__(runs)
        self.this = this

    def __call__(self, command: list[str]) -> str:
        if command[2] == f"repos/o/r/actions/runs/{self.this[0]}":
            self.asked.append(command)
            return json.dumps({"id": self.this[0], "created_at": self.this[1]})
        return super().__call__(command)


#: How a scheduled run's first attempt asks `due`: the cron line, and nobody named as the trigger.
SCHEDULED = ("--event", "schedule", "--attempt", "1", "--actor", "somebody",
             "--schedule", NIGHT.CRONS[0])


def _due(monkeypatch, capsys, runs: DueRuns, now: dt.datetime, started=SCHEDULED) -> str:
    """`due` as the step runs it, asked at `now`. The script places a run by when GitHub created
    it, never by its clock: `now` is set so that a cut placing it by when it asks is red."""
    monkeypatch.setattr(NIGHT, "_command", runs)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(NIGHT, "_now", lambda: now)
    assert NIGHT.main(["due", *started, "--run", str(runs.this[0])]) == 0
    return capsys.readouterr().out


def test_the_due_command_reads_the_runs_since_the_night_before(monkeypatch, capsys):
    """Review of #907: `main` works out the night before by itself, and nothing held it."""
    runs = DueRuns({31: ("2027-01-14T02:17:00Z", "completed", "success")},
                   this=(32, "2027-01-15T02:17:00Z"))
    out = _due(monkeypatch, capsys, runs, dt.datetime(2027, 1, 15, 2, 17, 30, tzinfo=UTC))
    assert out == "due=true\nmissed=\n"
    listing = next(c[2] for c in runs.asked if "/actions/workflows/" in c[2])
    assert "created=%3E%3D2027-01-14T02:00:00Z" in listing, listing


def test_a_run_is_placed_in_its_night_by_when_it_was_created_not_when_it_asks(monkeypatch, capsys):
    """Review of #907: a run created at 01:17 in Lisbon (winter) is the night before's, even when
    it waits past 02:00 for a runner, as every other run is counted by when it was created. Here
    that night was released, so it stops; the 02:17 run then takes tonight."""
    runs = DueRuns({41: ("2027-01-14T02:17:00Z", "completed", "success")},
                   this=(42, "2027-01-15T01:17:00Z"))
    out = _due(monkeypatch, capsys, runs, dt.datetime(2027, 1, 15, 2, 5, tzinfo=UTC))
    assert out == "due=false\nmissed=\n"


def test_a_run_started_again_counts_by_any_of_its_attempts():
    runs = Runs({21: ("2027-01-15T02:17:00Z", "completed", "success")})
    assert NIGHT.went_past(dt.datetime(2027, 1, 14, 2, 0, tzinfo=UTC), 99, repo="o/r", run=runs)
    assert runs.asked[1][2].endswith("?filter=all&per_page=100")


# ── the plan ─────────────────────────────────────────────────────────────────────────────────

# THE FRAGMENTS BELOW ARE NAMED AFTER NO ISSUE THIS REPOSITORY HAS: a test that names a real one
# is read as a reader of `changes/`, and turns red on the pull request that assembles the notes
# (tests/test_no_test_reads_a_release_note_fragment.py).
TAGS = ["v0.1.0", "v0.2.0-rc.3", "v0.2.0", "v0.1.9"]


def test_a_night_with_fragments_releases_the_next_patch():
    found = NIGHT.plan("nightly", "0.2.1.dev0", TAGS, ["70845.behaviour.md", "70876.fix.md"])
    assert (found.release, found.version, found.tag, found.previous) == (
        True, "0.2.1", "v0.2.1", "v0.2.0")
    assert "2 fragments" in found.reason


def test_a_night_is_a_patch_whatever_main_carries():
    """#917: a `highlight` or a `behaviour` once made a night a minor. The night is the counter of
    the nights now, and a hotfix takes the same number, so what tells the two apart is only what
    each refuses to carry."""
    carrying = ["70845.highlight.md", "70846.behaviour.md", "70876.fix.md"]
    night = NIGHT.plan("nightly", "0.2.1.dev0", TAGS, carrying)
    assert (night.release, night.version, night.tag) == (True, "0.2.1", "v0.2.1")
    fixes = NIGHT.plan("patch", "0.2.1.dev0", TAGS, ["70876.fix.md"])
    assert fixes.version == night.version
    with pytest.raises(NIGHT.Stop, match="more than fixes"):
        NIGHT.plan("patch", "0.2.1.dev0", TAGS, carrying)


def test_a_night_without_a_fragment_releases_nothing_and_says_so():
    found = NIGHT.plan("nightly", "0.2.1.dev0", TAGS, [])
    assert not found.release and found.version == ""
    assert "holds no fragment" in found.reason and "nothing merged" in found.reason


#: What `git log --first-parent` prints between two releases: sha, author, subject.
MERGED = [
    ("a" * 40, "Roberto", "A release run tries again what the network drops (#70894) (#70895)"),
    ("b" * 40, "Roberto", "A night GitHub drops a run of is released all the same (#70907)"),
    ("c" * 40, "Roberto", "A typo in the runbook, pushed with no pull request"),
]
#: The release's own pull requests, which a night does not release by themselves.
OWN = [("d" * 40, "beeverforge-release[bot]", "The package declares 0.2.1.dev0 (#70896)")]


def test_a_night_releases_what_merged_without_a_fragment_too():
    """#909: the maintainers follow every day what went into `main`. A night that merged only
    pull requests labelled `no-release-note` releases them, and its notes list them."""
    found = NIGHT.plan("nightly", "0.2.1.dev0", TAGS, [], MERGED)
    assert (found.release, found.version, found.previous) == (True, "0.2.1", "v0.2.0")
    assert "3 merges" in found.reason


def test_the_release_s_own_pull_requests_do_not_make_a_night_release():
    assert NIGHT.merges(OWN) == []
    assert not NIGHT.plan("nightly", "0.2.1.dev0", TAGS, [], NIGHT.merges(OWN)).release
    # a person's pull request with the same title is not the release's own
    person = [("e" * 40, "Roberto", "The package declares 0.2.1.dev0 (#70897)")]
    assert NIGHT.merges(person) == person


def test_a_hotfix_still_needs_a_fix_fragment_whatever_merged():
    with pytest.raises(NIGHT.Stop, match="no fix to release"):
        NIGHT.plan("patch", "0.2.1.dev0", TAGS, [], MERGED)


def _log(entries) -> str:
    return "".join(f"{sha}\t{author}\t{subject}\n" for sha, author, subject in entries)


def _merged(number: int, pull: dict, base: str = "main") -> dict:
    """A pull request as GitHub lists it for a commit (`commits/<sha>/pulls`): merged into `base`."""
    return {"number": number, "merged_at": "2026-12-13T16:10:35Z", "base": {"ref": base}, **pull}


def _commit_pulls(sha: str, entries, pulls: dict[int, dict],
                  belongs: dict[str, list[int]] | None) -> list[dict]:
    """The pull requests GitHub links a commit to. Left to itself, a commit belongs to the pull
    request its subject ends with, when that is one: what a squash merge leaves."""
    if belongs is not None and sha in belongs:
        return [_merged(number, pulls[number]) for number in belongs[sha]]
    subject = next(subject for found, _author, subject in entries if found == sha)
    last = re.search(r"\(#(\d+)\)$", subject)
    return [_merged(int(last.group(1)), pulls[int(last.group(1))])] \
        if last and int(last.group(1)) in pulls else []


class Pulls:
    """`git log`, `gh api repos/o/r/commits/<sha>/pulls` and `gh api repos/o/r/issues/<n>` as the
    list of what merged reads them. An issue it does not hold is one GitHub no longer answers for.

    `pulls/<n>` is what GitHub answers a pull request's number with, and a 404 for an issue's
    (#1211): nothing here asks it, and a list that did would stop the way the night of 2026-12-14
    stopped. `belongs` says which pull requests GitHub links a commit to, by its sha."""

    def __init__(self, entries, pulls: dict[int, dict], issues: dict[int, str] | None = None,
                 belongs: dict[str, list[int]] | None = None):
        self.entries, self.pulls, self.asked = entries, pulls, []
        self.issues, self.belongs = issues or {}, belongs

    def __call__(self, command: list[str]) -> str:
        self.asked.append(command)
        if command[:2] == ["git", "log"]:
            return _log(self.entries)
        commit = re.fullmatch(r"repos/o/r/commits/([0-9a-f]{40})/pulls\?per_page=100", command[2])
        if commit:
            return json.dumps(_commit_pulls(commit.group(1), self.entries, self.pulls,
                                            self.belongs))
        kind, number = command[2].split("/")[-2], int(command[2].rsplit("/", 1)[1])
        if kind == "issues":
            if number not in self.issues:
                raise NIGHT.Stop(f"`gh api {command[2]}` failed in 4 tries: HTTP 404: Not Found")
            return json.dumps({"number": number, "title": self.issues[number]})
        if number in self.issues and number not in self.pulls:
            raise NIGHT.Stop(f"`gh api {command[2]}` failed in 4 tries: gh: Not Found (HTTP 404)")
        return json.dumps(self.pulls[number])


def test_the_list_names_every_pull_request_merged_and_the_issues_it_closes():
    pulls = Pulls([*OWN, *MERGED], {
        70895: {"title": "A release run tries again what the network drops (#70894)",
                "body": "Closes #70894.\n\nIt also fixes #70800, and resolves: #70801. Part of #70700. "
                        "Closes other/repo#5."},
        70907: {"title": "A night GitHub drops a run of is released all the same (#70906)",
                "body": "Closes #70906."},
    }, issues={70800: "Eight", 70801: "Eight and one", 70894: "A dropped connection stops a run",
               70906: "GitHub drops the night's only run"})
    listed = NIGHT.merged_since("v0.3.0", "origin/main", repo="o/r", run=pulls)
    assert listed == {"since": "v0.3.0", "pulls": [
        {"number": 70895, "title": "A release run tries again what the network drops (#70894)",
         "issues": [70800, 70801, 70894]},
        {"number": 70907, "title": "A night GitHub drops a run of is released all the same (#70906)",
         "issues": [70906]},
        {"sha": "ccccccc", "title": "A typo in the runbook, pushed with no pull request"},
    ], "issues": [     # #912: each issue by its own title, in the order it was delivered
        {"number": 70800, "title": "Eight", "pulls": [70895]},
        {"number": 70801, "title": "Eight and one", "pulls": [70895]},
        {"number": 70894, "title": "A dropped connection stops a run", "pulls": [70895]},
        {"number": 70906, "title": "GitHub drops the night's only run", "pulls": [70907]},
    ], "commits": {"a" * 40: 70895, "b" * 40: 70907}}
    log = pulls.asked[0]
    assert log[:3] == ["git", "log", "--first-parent"] and "--reverse" in log
    assert log[-1] == "v0.3.0..origin/main"
    # every read of a commit's pull request or of an issue is one `_command` tries again when
    # dropped
    for asked in pulls.asked[1:]:
        assert asked[:2] == ["gh", "api"] and len(asked) == 3 and NIGHT._again(asked)
    assert ["gh", "api", "repos/o/r/issues/70906"] in pulls.asked
    # the release's own pull request is asked about by nobody (#1211: nor is any `pulls/<n>`)
    assert not [asked for asked in pulls.asked if OWN[0][0] in asked[-1] or "/pulls/" in asked[-1]]
    assert ["gh", "api", f"repos/o/r/commits/{MERGED[0][0]}/pulls?per_page=100"] in pulls.asked


#: What #1154 put on `main` on 2026-12-13, by a rebase merge and not a squash (the numbers are
#: this file's): four commits, two of them under a subject that ends with the number of the ISSUE
#: the pull request closes, and two under a subject that ends with none.
REBASED = [
    ("1" * 40, "BeeverForge Bot", "#70940: A test that already fails on main must not park a card"),
    ("2" * 40, "BeeverForge Bot", "#70940: A test that already fails on main must not park a card"),
    ("3" * 40, "BeeverForge Bot", "test: a base-red card never auto-merges (#70940)"),
    ("4" * 40, "BeeverForge Bot", "fix: every gate re-run asks the red's base (#70940)"),
]
REBASED_PULL = {70954: {"title": "#70940: A test that already fails on main must not park a card",
                        "body": "Automated for #70940.\n\nCloses #70940\n\nPart of #70700."}}


def test_a_commit_whose_last_number_is_an_issue_s_does_not_stop_the_release():
    """#1211: the night of 2026-12-14 stopped on `gh api repos/…/pulls/1143 … Not Found (HTTP 404)`.
    A rebase merge leaves each commit of the pull request on `main` under its own subject, and two
    of #1154's ended with the issue's number. The pull request is the one GitHub links the commit
    to: it is listed once, with the issue it closes, and nothing asks `pulls/<the issue>`."""
    belongs = {sha: [70954] for sha, _, _ in REBASED}
    pulls = Pulls([*OWN, *REBASED, MERGED[1]],
                  {**REBASED_PULL, 70907: {"title": "Not one cron", "body": "Fixes #70906."}},
                  issues={70940: "A test that already fails on main must not park a card",
                          70906: "One cron"}, belongs=belongs)
    listed = NIGHT.merged_since("v0.3.0", "origin/main", repo="o/r", run=pulls)
    assert listed["pulls"] == [
        {"number": 70954, "title": REBASED_PULL[70954]["title"], "issues": [70940]},
        {"number": 70907, "title": "Not one cron", "issues": [70906]},
    ]          # once, not four times, and in the order main took them
    assert listed["issues"] == [
        {"number": 70940, "title": "A test that already fails on main must not park a card",
         "pulls": [70954]},
        {"number": 70906, "title": "One cron", "pulls": [70907]},
    ]
    # every commit is its pull request's, whatever its subject says: the notes number a fragment by it
    assert listed["commits"] == {**{sha: 70954 for sha, _, _ in REBASED}, MERGED[1][0]: 70907}
    assert not [asked for asked in pulls.asked if "/pulls/" in asked[-1]]
    for sha, _, _ in REBASED:                    # every commit is asked: none is read from its text
        assert ["gh", "api", f"repos/o/r/commits/{sha}/pulls?per_page=100"] in pulls.asked


def test_a_commit_no_pull_request_merged_is_listed_by_its_title_whatever_its_subject_ends_with():
    """#1211: a push straight to `main` whose subject ends with an issue's number, a commit of a
    pull request merged into another branch, and one never merged: none of them is a pull request
    of the release, and none stops it."""
    push = ("a" * 40, "Roberto", "A hotfix pushed to main for the issue (#70940)")
    elsewhere = ("b" * 40, "Roberto", "A cherry-pick, merged into a release branch (#70955)")
    unmerged = ("c" * 40, "Roberto", "A commit an open pull request holds (#70956)")
    pulls = Pulls([push, elsewhere, unmerged], {
        70955: {"title": "[0.2] The same fix", "body": "Closes #70940.",
                "base": {"ref": "release/0.2"}},
        70956: {"title": "Still open", "body": "Closes #70941.", "merged_at": None}},
        issues={70940: "The issue"}, belongs={push[0]: [], elsewhere[0]: [70955],
                                              unmerged[0]: [70956]})
    found = NIGHT.merged_since("v0.3.0", "origin/main", repo="o/r", run=pulls)
    assert found == {"since": "v0.3.0", "issues": [], "commits": {}, "pulls": [
        {"sha": "aaaaaaa", "title": push[2]},
        {"sha": "bbbbbbb", "title": elsewhere[2]},
        {"sha": "ccccccc", "title": unmerged[2]}]}
    assert not [asked for asked in pulls.asked if "/pulls/" in asked[-1] or "/issues/" in asked[-1]]


def test_a_pull_request_merged_by_a_merge_commit_is_listed_by_its_number():
    """#1211: its commit's subject is GitHub's own, `Merge pull request #n from …`, which ends with
    no number and used to be listed by its sha."""
    merge = ("a" * 40, "Roberto", "Merge pull request #70960 from o/a-branch")
    pulls = Pulls([merge], {70960: {"title": "A branch", "body": "Closes #70941."}},
                  issues={70941: "What it asked"}, belongs={merge[0]: [70960]})
    found = NIGHT.merged_since("v0.3.0", "origin/main", repo="o/r", run=pulls)
    assert found["pulls"] == [{"number": 70960, "title": "A branch", "issues": [70941]}]
    assert found["issues"] == [{"number": 70941, "title": "What it asked", "pulls": [70960]}]


def test_a_commit_s_pull_request_that_cannot_be_read_stops_the_release_by_name():
    """A read the network dropped four times is not "no pull request", which would list the commit
    by its title and leave the issue it closed out of the notes."""
    def dropped(command):
        if command[:2] == ["git", "log"]:
            return _log(MERGED[:1])
        raise NIGHT.Stop(f"`{' '.join(command[:4])}` failed in 4 tries: unexpected EOF")

    with pytest.raises(NIGHT.Stop, match=rf"commit {'a' * 12} into `main` could not be read.*EOF"):
        NIGHT.merged_since("v0.3.0", "origin/main", repo="o/r", run=dropped)
    merged = {"merged_at": "2026-12-13T16:10:35Z", "base": {"ref": "main"}}
    for answer in ("not json", '{"message": "No commit found"}',
                   json.dumps([{**merged, "title": "A pull request with no number"}]),
                   json.dumps([{**merged, "number": 70954}])):
        with pytest.raises(NIGHT.Stop, match="could not be read"):
            NIGHT.merged_since("v0.3.0", "origin/main", repo="o/r",
                               run=lambda command, a=answer: _log(MERGED[:1])
                               if command[:2] == ["git", "log"] else a)


def test_a_commit_whose_subject_ends_in_an_issue_s_number_is_listed_by_its_title():
    """#1211: a pull request merged by rebase left commits ending in their ISSUE's number on `main`,
    and `pulls/<that issue>` answered 404, which stopped the night's release."""
    entries = [("f" * 40, "Roberto", "Tests: a red that is the base's parks no card (#70906)"),
               MERGED[1]]
    pulls = Pulls(entries, {70907: {"title": "A night goes on", "body": "Closes #70906."}},
                  issues={70906: "Six"})
    listed = NIGHT.merged_since("v0.3.0", "origin/main", repo="o/r", run=pulls)
    assert listed["pulls"] == [
        {"sha": "fffffff", "title": "Tests: a red that is the base's parks no card (#70906)"},
        {"number": 70907, "title": "A night goes on", "issues": [70906]}]
    assert listed["issues"] == [{"number": 70906, "title": "Six", "pulls": [70907]}]
    assert ["gh", "api", "repos/o/r/pulls/70906"] not in pulls.asked


def test_an_issue_two_pull_requests_close_is_listed_once_naming_both():
    """#912: an issue is listed once, at the first pull request that closes it."""
    pulls = Pulls(MERGED[:2], {70895: {"title": "First", "body": "Fixes #70906."},
                               70907: {"title": "Second", "body": "Closes #70906, closes #70905."}},
                  issues={70905: "Five", 70906: "Six"})
    listed = NIGHT.merged_since("v0.3.0", "origin/main", repo="o/r", run=pulls)
    assert listed["issues"] == [{"number": 70906, "title": "Six", "pulls": [70895, 70907]},
                                {"number": 70905, "title": "Five", "pulls": [70907]}]
    assert [c[2] for c in pulls.asked].count("repos/o/r/issues/70906") == 1


def test_an_issue_whose_title_cannot_be_read_is_listed_by_its_number_and_the_night_goes_on(capsys):
    """#912: a deleted or moved issue does not stop the release; its line has no title."""
    pulls = Pulls(MERGED[:1], {70895: {"title": "First", "body": "Closes #70899.\n\nFixes #70898."}},
                  issues={70898: "A title\nof two lines"})
    listed = NIGHT.merged_since("v0.3.0", "origin/main", repo="o/r", run=pulls)
    assert listed["issues"] == [{"number": 70898, "title": "A title of two lines", "pulls": [70895]},
                                {"number": 70899, "title": "", "pulls": [70895]}]
    assert "#70899" in capsys.readouterr().err


def test_an_issue_closed_by_its_url_or_its_full_name_is_listed_and_another_repository_s_is_not():
    """Review of #910: GitHub reads `#12`, `owner/repo#12` and the issue's URL after a closing
    word; the list reads the three, for this repository only."""
    body = ("Closes https://github.com/O/R/issues/70810, fixes o/r#70811 and resolves #70812. "
            "Closes other/repo#5, closes https://github.com/other/repo/issues/6, part of #70813.")
    assert NIGHT.closed_by(body, "o/r") == [70810, 70811, 70812]


def test_the_list_s_file_is_removed_when_reading_what_merged_stops(forge):
    """Review of #910: a read that stops the release leaves no file of the list behind."""
    made = []
    real = NIGHT.tempfile.mkstemp

    def tracked(**named):
        handle, path = real(**named)
        made.append(path)
        return handle, path

    forge.log = _log(MERGED[:1])
    forge.unreadable = True                           # #70895's merge, which cannot be read
    NIGHT.tempfile.mkstemp, saved = tracked, NIGHT.tempfile.mkstemp
    try:
        with pytest.raises(NIGHT.Stop, match="could not be read"):
            forge.open(author="release-bot")
    finally:
        NIGHT.tempfile.mkstemp = saved
    assert made and not any(Path(path).exists() for path in made)


def test_the_night_waits_while_a_candidate_is_tried():
    found = NIGHT.plan("nightly", "0.2.1-rc.1", TAGS, ["70845.behaviour.md"])
    assert not found.release
    assert "candidate" in found.reason


def test_the_last_release_is_the_highest_final_not_the_newest_or_a_candidate():
    tags = ["v0.2.0", "v0.10.0", "v0.9.4", "v0.11.0-rc.1", "not-a-version"]
    assert NIGHT.last_final(tags) == (0, 10, 0)
    assert NIGHT.plan("nightly", "0.10.1.dev0", tags, ["70001.fix.md"]).version == "0.10.1"
    assert NIGHT.next_patch(tags) == ("v0.10.0", "v0.10.1")


def _releases(*listed):
    return lambda command: json.dumps(
        [{"tag_name": tag, "draft": draft, "prerelease": candidate}
         for tag, draft, candidate in listed])


def test_the_upgrade_is_rehearsed_from_the_last_release_that_was_published():
    """A release the scan stopped leaves its tag and no release page: a rehearsal from it finds no
    installer, that night and every night after."""
    published = _releases(("v0.11.0-rc.1", False, True), ("v0.10.1", True, False),
                          ("v0.9.4", False, False), ("v0.10.0", False, False))
    assert NIGHT.rehearse_from(repo="o/r", run=published) == "v0.10.0"
    with pytest.raises(NIGHT.Stop, match="published no final release"):
        NIGHT.rehearse_from(repo="o/r", run=_releases(("v0.1.0", True, False)))


@pytest.mark.parametrize("name", ["nightly-release.yml", "upgrade-rehearsal.yml"])
def test_every_workflow_rehearses_from_the_published_release(name):
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())
    steps = [step["run"] for step in workflow["jobs"]["rehearse"]["steps"]
             if "rehearse-upgrade.sh" in step.get("run", "")]
    assert len(steps) == 1
    assert 'from="$(python3 scripts/nightly_release.py rehearse-from)"' in steps[0]
    assert '--from "$from"' in steps[0]


def test_a_hotfix_is_the_next_patch_when_main_carries_nothing_but_fixes():
    fragments = ["70876.fix.md", "GHSA-aaaa-bbbb-cccc.security.md", "70876.upgrade.md",
                 "70876.limitation.md", "ABC-12.fix.md", "ABC-12.upgrade.md"]
    found = NIGHT.plan("patch", "0.2.1.dev0", TAGS, fragments)
    assert (found.release, found.version, found.previous) == (True, "0.2.1", "v0.2.0")


@pytest.mark.parametrize("beyond", [
    "70845.behaviour.md",          # more than a fix
    "70900.upgrade.md",            # an upgrade note with no fix of its own issue
    "70900.limitation.md",
    "ABC-12.behaviour.md",
    "ABC-12.upgrade.md",
    "notes.txt",                 # not a fragment: what it is cannot be said
])
def test_a_hotfix_stops_when_main_carries_more_than_fixes(beyond):
    with pytest.raises(NIGHT.Stop) as stop:
        NIGHT.plan("patch", "0.2.1.dev0", TAGS, ["70876.fix.md", beyond])
    assert beyond in str(stop.value)
    assert "release branch" in str(stop.value)
    assert NIGHT.more_than_fixes(["70876.fix.md", beyond]) == [beyond]


def test_a_hotfix_with_nothing_to_fix_stops():
    with pytest.raises(NIGHT.Stop, match="no fix to release"):
        NIGHT.plan("patch", "0.2.1.dev0", TAGS, [])


@pytest.mark.parametrize("kind", ["nightly", "patch"])
def test_a_release_left_half_made_stops_the_next_one(kind):
    """`main` declares a final version nothing tagged: a release stopped after its version pull
    request merged. Releasing over it would skip a version, or tag a commit nobody verified."""
    with pytest.raises(NIGHT.Stop, match="no tag v0.2.1"):
        NIGHT.plan(kind, "0.2.1", TAGS, ["70876.fix.md"])


def test_a_final_that_is_tagged_does_not_stop_the_next_night():
    """The development-version pull request did not merge after last night's tag. Tonight's
    release does not wait for it."""
    found = NIGHT.plan("nightly", "0.2.1", [*TAGS, "v0.2.1"], ["70901.fix.md"])
    assert found.version == "0.2.2" and found.previous == "v0.2.1"


def test_a_repository_without_a_release_and_an_unknown_kind_stop():
    with pytest.raises(NIGHT.Stop, match="no final release tag"):
        NIGHT.plan("nightly", "0.1.0.dev0", ["v0.1.0-rc.1"], ["70001.fix.md"])
    with pytest.raises(NIGHT.Stop, match="not a kind of release"):
        NIGHT.plan("major", "0.2.1.dev0", TAGS, ["70001.fix.md"])


def test_the_minor_is_no_longer_a_kind_of_night():
    """#917: `minor` named what a night used to be. A night that asked for it now would be a patch
    under a name that says otherwise, so it stops, saying what the kinds are."""
    with pytest.raises(NIGHT.Stop, match="`nightly` or `patch`"):
        NIGHT.plan("minor", "0.2.1.dev0", TAGS, ["70001.fix.md"])


def test_after_a_release_main_declares_the_next_patch_as_a_development_version():
    assert NIGHT.next_development("0.3.0") == "0.3.1.dev0"
    assert NIGHT.next_development("0.3.1") == "0.3.2.dev0"
    assert NIGHT.next_development("0.4.0") == "0.4.1.dev0"
    with pytest.raises(NIGHT.Stop):
        NIGHT.next_development("0.3.0-rc.1")


def _a_package(root: Path, version: str = "0.2.1.dev0") -> Path:
    (root / "beeverforge").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "beeverforge"\nversion = "{version}"\n\n[tool.x]\nversion = "9"\n')
    (root / "beeverforge" / "__init__.py").write_text(
        f'"""The package."""\n__version__ = "{version}"\nOTHER = "0.3.0.dev0"\n')
    return root


def test_declaring_a_version_writes_both_lines_and_nothing_else(tmp_path):
    root = _a_package(tmp_path)
    NIGHT.declare(root, "0.3.0")
    assert (root / "pyproject.toml").read_text() == (
        '[project]\nname = "beeverforge"\nversion = "0.3.0"\n\n[tool.x]\nversion = "9"\n')
    assert (root / "beeverforge" / "__init__.py").read_text() == (
        '"""The package."""\n__version__ = "0.3.0"\nOTHER = "0.3.0.dev0"\n')
    assert NIGHT.declared_in((root / "pyproject.toml").read_text()) == "0.3.0"


def test_declaring_stops_when_a_file_has_no_version_line(tmp_path):
    root = _a_package(tmp_path)
    (root / "beeverforge" / "__init__.py").write_text("# no version here\n")
    with pytest.raises(NIGHT.Stop, match="no version line"):
        NIGHT.declare(root, "0.3.0")


FAKE_GIT = """#!/bin/sh
# git, as far as `plan` and `versions` ask it: the tags of the repository, and what merged.
if [ "$1 $2" = "tag --list" ]; then printf '%s\\n' $FAKE_TAGS; exit 0; fi
if [ "$1 $2" = "log --first-parent" ]; then printf '%s' "$FAKE_LOG"; exit 0; fi
exit 64
"""


def _rulesets(enforcement: str | None = "disabled", name: str = "release freeze") -> str:
    """The tag rulesets of the repository, as GitHub lists them. `None`: `release freeze` is not
    among them."""
    listed = [{"name": "release tag creation", "target": "tag", "enforcement": "active"},
              {"name": "release tags are frozen", "target": "tag", "enforcement": "active"}]
    if enforcement is not None:
        listed.insert(0, {"name": name, "target": "tag", "enforcement": enforcement})
    return json.dumps(listed)


FAKE_GH = """#!/bin/sh
# gh, as far as `plan` asks it: the repository's tag rulesets.
if [ "$1 $2" = "api repos/acme/forge/rulesets?targets=tag&per_page=100" ]; then
  printf '%s' "$FAKE_RULESETS"; exit 0
fi
exit 64
"""


def _a_checkout(root: Path, fragments: list[str]) -> Path:
    """A checkout as the two commands read it: the package's version, and `changes/`."""
    _a_package(root)
    (root / "changes").mkdir()
    (root / "changes" / ".gitkeep").write_text("")
    for name in fragments:
        (root / "changes" / name).write_text("A line.\n")
    return root


def _script(root: Path, *arguments: str, outputs: Path | None = None,
            tags: str = "v0.1.0 v0.2.0-rc.3 v0.2.0", log: str = "",
            rulesets: str = _rulesets()):
    fakes = root / ".fakes"
    fakes.mkdir(exist_ok=True)
    for tool, fake in (("git", FAKE_GIT), ("gh", FAKE_GH)):
        (fakes / tool).write_text(fake)
        (fakes / tool).chmod(0o755)
    env = {key: value for key, value in os.environ.items() if not key.startswith("GITHUB_")}
    env.update(PATH=f"{fakes}{os.pathsep}{os.environ['PATH']}", FAKE_TAGS=tags, FAKE_LOG=log,
               FAKE_RULESETS=rulesets, GITHUB_REPOSITORY="acme/forge")
    if outputs is not None:
        env["GITHUB_OUTPUT"] = str(outputs)
    return subprocess.run([sys.executable, str(SCRIPT), *arguments], cwd=root, env=env,
                          capture_output=True, text=True)


def test_the_plan_command_reads_the_repository_and_prints_the_workflow_s_outputs(tmp_path):
    root = _a_checkout(tmp_path / "busy", ["70845.behaviour.md", "70876.fix.md"])
    done = _script(root, "plan", "--kind", "nightly")
    assert done.returncode == 0, done.stderr
    printed = dict(line.split("=", 1) for line in done.stdout.splitlines())
    assert printed["release"] == "true"
    assert (printed["version"], printed["tag"], printed["previous"]) == (
        "0.2.1", "v0.2.1", "v0.2.0")
    assert "2 fragments" in printed["reason"]          # the dot file is not a fragment

    nothing = _script(_a_checkout(tmp_path / "quiet", []), "plan", "--kind", "nightly",
                      log=_log(OWN))
    assert nothing.returncode == 0
    assert "release=false" in nothing.stdout.splitlines()

    # #909: what merged without a fragment is released too, read from `git log` since the tag
    merged = _script(_a_checkout(tmp_path / "merged", []), "plan", "--kind", "nightly",
                     log=_log([*OWN, *MERGED]))
    assert merged.returncode == 0, merged.stderr
    assert "release=true" in merged.stdout.splitlines() and "3 merges" in merged.stdout

    # #917: `minor` is not a kind the command takes any more
    refused = _script(root, "plan", "--kind", "minor")
    assert refused.returncode != 0 and "invalid choice" in refused.stderr

    # a rehearsal that is not a release asks only for the two names: the last release, and the
    # patch that follows it
    named = _script(root, "versions", tags="v0.2.0 v0.10.0 v0.11.0-rc.1")
    assert named.stdout.splitlines() == ["previous=v0.10.0", "next=v0.10.1"]


def test_a_command_that_stops_says_why_in_the_log_and_in_the_step_s_output(tmp_path):
    """A red run tells the maintainers that a night did not release, and not why. The reason is
    the step's output `stopped`, which the workflow writes in an issue."""
    root = _a_checkout(tmp_path / "checkout", ["70845.behaviour.md", "70876.fix.md"])
    outputs = tmp_path / "outputs"
    done = _script(root, "plan", "--kind", "patch", outputs=outputs)
    assert done.returncode == 1
    assert "::error::" in done.stderr and "70845.behaviour.md" in done.stderr
    written = outputs.read_text().splitlines()
    assert len(written) == 1 and written[0].startswith("stopped=")
    assert "70845.behaviour.md" in written[0] and "release branch" in written[0]


# ── the freeze (#1676) ───────────────────────────────────────────────────────────────────────

def _frozen(listed: str) -> str:
    asked = []

    def run(command: list[str]) -> str:
        asked.append(command)
        return listed
    said = NIGHT.frozen(repo="acme/forge", run=run)
    assert asked == [["gh", "api", "repos/acme/forge/rulesets?targets=tag&per_page=100"]]
    return said


def test_releases_are_frozen_while_the_ruleset_is_enabled_and_only_then():
    assert "`release freeze` is enabled" in _frozen(_rulesets("active"))
    # `release tag creation` and `release tags are frozen` are always enabled, and freeze nothing
    assert _frozen(_rulesets("disabled")) == ""
    assert _frozen(_rulesets("evaluate")) == ""         # reports, and refuses no tag


@pytest.mark.parametrize("listed, said", [
    (_rulesets(None), "no tag ruleset `release freeze`"),
    (_rulesets("active", name="Release freeze (old)"), "no tag ruleset `release freeze`"),
    (_rulesets("paused"), "`paused`"),
    ('[{"name": "release freeze", "target": "tag"}]', "`None`"),
    ("not json", "could not be read"),
    ('{"message": "Not Found"}', "could not be read"),
    ("null", "could not be read"),
])
def test_what_is_not_known_of_the_freeze_stops_the_release(listed, said):
    with pytest.raises(NIGHT.Stop, match=re.escape(said)):
        _frozen(listed)


def test_rulesets_the_network_drops_stop_the_release():
    def run(command: list[str]) -> str:
        raise NIGHT.Stop("`gh api` failed in 4 tries: unexpected EOF")
    with pytest.raises(NIGHT.Stop, match="could not be read .*unexpected EOF"):
        NIGHT.frozen(repo="acme/forge", run=run)


def test_a_frozen_night_ends_green_and_releases_nothing(tmp_path):
    """Green, because somebody decided it, and at its plan step, which is what takes a night
    (`_took_the_night`): no later run of that night releases, and the next one names none missed."""
    outputs = tmp_path / "outputs"
    done = _script(_a_checkout(tmp_path / "night", ["70845.behaviour.md"]), "plan", "--kind",
                   "nightly", rulesets=_rulesets("active"), outputs=outputs)
    assert done.returncode == 0, done.stderr
    printed = dict(line.split("=", 1) for line in done.stdout.splitlines())
    assert (printed["release"], printed["version"], printed["tag"]) == ("false", "", "")
    assert "releases are frozen" in printed["reason"]
    assert not outputs.exists()                          # no `stopped`: nothing went wrong


@pytest.mark.parametrize("arguments", [
    ("--kind", "patch"),
    ("--kind", "patch", "--merge", "7"),
    ("--kind", "patch", "--still", "0.2.1"),
    ("--kind", "nightly", "--still", "0.2.1"),
])
def test_a_frozen_hotfix_and_a_release_frozen_at_its_go_stop_and_say_why(tmp_path, arguments):
    outputs = tmp_path / "outputs"
    done = _script(_a_checkout(tmp_path / "checkout", ["70876.fix.md"]), "plan", *arguments,
                   rulesets=_rulesets("active"), outputs=outputs)
    assert done.returncode == 1 and "release=" not in done.stdout
    said, = outputs.read_text().splitlines()
    assert said.startswith("stopped=releases are frozen") and "start the release again" in said


def test_a_plan_that_cannot_read_the_freeze_releases_nothing(tmp_path):
    outputs = tmp_path / "outputs"
    done = _script(_a_checkout(tmp_path / "checkout", ["70876.fix.md"]), "plan", "--kind",
                   "nightly", rulesets=_rulesets(None), outputs=outputs)
    assert done.returncode == 1 and "release=true" not in done.stdout
    assert "no tag ruleset `release freeze`" in outputs.read_text()


def test_a_night_with_nothing_to_release_says_that_and_not_the_freeze(tmp_path):
    done = _script(_a_checkout(tmp_path / "quiet", []), "plan", "--kind", "nightly",
                   log=_log(OWN), rulesets=_rulesets("active"))
    assert done.returncode == 0, done.stderr
    assert "holds no fragment" in done.stdout and "frozen" not in done.stdout


# ── what the network drops is tried again (#894) ─────────────────────────────────────────────

class _Dropped:
    """`subprocess.run` for `_command`: the first `drops` calls fail as a dropped connection."""

    def __init__(self, drops: int):
        self.drops, self.calls = drops, []

    def __call__(self, command, **_):
        self.calls.append(command)
        if len(self.calls) <= self.drops:
            return subprocess.CompletedProcess(command, 1, "", "fatal: unable to access: EOF")
        return subprocess.CompletedProcess(command, 0, "answered", "")


@pytest.fixture
def slept(monkeypatch) -> list[float]:
    waits: list[float] = []
    monkeypatch.setattr(NIGHT, "_pause", waits.append)
    return waits


READS_OR_PUTS_BACK = [
    ["gh", "api", "repos/o/r/releases/latest"],
    ["gh", "api", "repos/o/r/collaborators/somebody/permission", "--jq", ".permission"],
    ["gh", "run", "list", "--repo", "o/r", "--workflow", "ci.yml"],
    ["gh", "run", "view", "1234", "--repo", "o/r"],
    ["git", "fetch", "--quiet", "origin", "main"],
    ["git", "push", "--quiet", "--force", "origin", "HEAD:refs/heads/version/9.9.0"],
    ["git", "push", "origin", "v9.9.0"],
]
WRITES = [
    ["gh", "api", "repos/o/r/pulls/7", "-X", "PATCH"],
    ["gh", "api", "repos/o/r/pulls", "-f", "title=x"],
    ["gh", "api", "repos/o/r/issues/7/comments", "-F", "body=@x.md"],
    ["gh", "api", "repos/o/r/pulls/7/merge", "--method", "PUT"],
    ["gh", "api", "repos/o/r/pulls", "--input", "x.json"],
    ["gh", "run", "rerun", "1234", "--repo", "o/r", "--failed"],
    ["git", "commit", "--quiet", "-m", "x"],
    ["git", "checkout", "--quiet", "-B", "version/9.9.0", "origin/main"],
    ["git", "rev-parse", "HEAD"],
]


@pytest.mark.parametrize("command", READS_OR_PUTS_BACK, ids=lambda c: " ".join(c[:3]))
def test_a_command_that_reads_or_puts_back_is_tried_again_when_the_network_drops_it(
        monkeypatch, slept, command):
    """A connection dropped once is not a failed release: the run of 2026-12-02 pushed
    `version/0.3.0` on its second attempt, after `fatal error in commit_refs_rules`."""
    dropped = _Dropped(3)
    monkeypatch.setattr(NIGHT.subprocess, "run", dropped)
    assert NIGHT._command(command) == "answered"
    assert dropped.calls == [command] * 4
    assert slept == [15, 30, 60]


def test_each_try_the_network_dropped_is_said_in_the_log(monkeypatch, slept, capsys):
    monkeypatch.setattr(NIGHT.subprocess, "run", _Dropped(2))
    NIGHT._command(["gh", "api", "repos/o/r/releases/latest"])
    said = capsys.readouterr().err
    assert said.count("trying again in") == 2
    assert "trying again in 15s" in said and "trying again in 30s" in said and "EOF" in said


@pytest.mark.parametrize("command", READS_OR_PUTS_BACK, ids=lambda c: " ".join(c[:3]))
def test_a_command_the_network_drops_four_times_stops_the_release_and_says_how_often(
        monkeypatch, slept, command):
    dropped = _Dropped(4)
    monkeypatch.setattr(NIGHT.subprocess, "run", dropped)
    with pytest.raises(NIGHT.Stop) as stopped:
        NIGHT._command(command)
    assert f"`{' '.join(command[:4])}` failed" in str(stopped.value)
    assert "4 tries" in str(stopped.value) and "EOF" in str(stopped.value)
    assert len(dropped.calls) == 4


@pytest.mark.parametrize("command", WRITES, ids=lambda c: " ".join(c[:4]))
def test_a_command_that_writes_runs_once_whatever_it_answers(monkeypatch, slept, command):
    """It could act twice: a second comment, a second merge, a second rerun."""
    dropped = _Dropped(1)
    monkeypatch.setattr(NIGHT.subprocess, "run", dropped)
    with pytest.raises(NIGHT.Stop) as stopped:
        NIGHT._command(command)
    assert dropped.calls == [command] and slept == []
    assert "tries" not in str(stopped.value)


def test_the_push_command_pushes_a_ref_and_tries_it_again(monkeypatch, slept):
    dropped = _Dropped(2)
    monkeypatch.setattr(NIGHT.subprocess, "run", dropped)
    assert NIGHT.main(["push", "v9.9.0"]) == 0
    assert dropped.calls == [["git", "push", "origin", "v9.9.0"]] * 3
    assert slept == [15, 30]


def test_a_push_the_network_drops_four_times_says_why_in_the_step_s_output(
        monkeypatch, slept, tmp_path):
    outputs = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setattr(NIGHT.subprocess, "run", _Dropped(4))
    assert NIGHT.main(["push", "v9.9.0"]) == 1
    written = outputs.read_text()
    assert written.startswith("stopped=") and "git push origin v9.9.0" in written
    assert "4 tries" in written


# ── the checks ───────────────────────────────────────────────────────────────────────────────

_ids = iter(range(1000, 100000))


# ── whose go a release has ───────────────────────────────────────────────────────────────────


class Asked:
    """GitHub, for the two questions `go` asks: a person's role here, and who the environment of a
    start by hand asks for a review."""

    def __init__(self, role: str | None = "write", reviewers=(("Team", "release-managers"),),
                 environment: bool = True, branches=("main",), custom: bool = True,
                 protected: bool = False):
        self.role, self.reviewers, self.environment = role, reviewers, environment
        self.branches, self.custom, self.protected = branches, custom, protected
        self.calls: list[str] = []

    def __call__(self, command: list[str]) -> str:
        assert command[:2] == ["gh", "api"], command
        self.calls.append(command[2])
        if command[2] == "repos/o/r/collaborators/somebody/permission":
            if self.role is None:
                raise NIGHT.Stop("`gh api` failed: HTTP 404")
            return json.dumps({"permission": self.role, "role_name": self.role})
        if command[2] == "repos/o/r/environments/release-by-hand":
            if not self.environment:
                raise NIGHT.Stop("`gh api` failed: HTTP 404: Not Found")
            rules = [{"type": "branch_policy"}]
            policy = ({"protected_branches": self.protected, "custom_branch_policies": self.custom}
                      if self.custom or self.protected else None)
            if self.reviewers:
                rules.append({"type": "required_reviewers", "reviewers": [
                    {"type": kind, "reviewer": {"slug": name, "login": name}}
                    for kind, name in self.reviewers]})
            return json.dumps({"name": "release-by-hand", "protection_rules": rules,
                               "deployment_branch_policy": policy})
        if command[2] == "repos/o/r/environments/release-by-hand/deployment-branch-policies":
            if self.branches is None:
                raise NIGHT.Stop("`gh api` failed: HTTP 403: Resource not accessible")
            return json.dumps({"total_count": len(self.branches), "branch_policies": [
                {"name": name, "type": "branch"} if isinstance(name, str)
                else {"name": name[1], "type": name[0]} for name in self.branches]})
        raise AssertionError(command)


def _go(asked: Asked, event: str = "workflow_dispatch", attempt: int = 1):
    return NIGHT.go(event, attempt, "somebody", repo="o/r", run=asked)


def test_the_night_starts_itself_and_asks_nobody():
    asked = Asked()
    environment, started = _go(asked, "schedule")
    assert environment == "release" and started == "by itself"
    assert asked.calls == []          # a night never depends on who GitHub says started it


def test_an_admin_s_start_is_a_go():
    """The ruleset `release tag creation` lets the admin role tag: an admin who starts a release
    could have tagged it by hand."""
    asked = Asked(role="admin")
    environment, started = _go(asked)
    assert environment == "release"
    assert "somebody" in started and "admin" in started
    assert asked.calls == ["repos/o/r/collaborators/somebody/permission"]


@pytest.mark.parametrize("role", ["write", "maintain", "read", None])
def test_anybody_else_s_start_waits_for_a_release_manager(role):
    """Who can write here is not who may tag. The workflow's token cannot read a team's members,
    so GitHub asks the team: the environment of a start by hand has it as its reviewers. A role
    that could not be read is nobody's go."""
    environment, started = _go(Asked(role=role))
    assert environment == "release-by-hand"
    assert "somebody" in started and "release manager" in started


def test_a_night_started_again_by_a_person_is_a_start_by_hand():
    """`due` does not count the run it is asked in, so a scheduled run started again in the
    afternoon would release: it is then somebody's start, and needs a go like any other."""
    assert _go(Asked(), "schedule", attempt=2)[0] == "release-by-hand"
    assert _go(Asked(role="admin"), "schedule", attempt=2)[0] == "release"


@pytest.mark.parametrize("asked, said", [
    (Asked(environment=False), "could not be read"),
    (Asked(reviewers=()), "asks nobody"),
    (Asked(reviewers=(("Team", "everybody"),)), "everybody"),
    (Asked(reviewers=(("Team", "release-managers"), ("User", "a-friend"))), "a-friend"),
    (Asked(custom=False), "does not deploy from `main` only: it allows every branch"),
    (Asked(custom=False, protected=True),
     "does not deploy from `main` only: it allows the protected branches"),
    (Asked(branches=(("tag", "v*"),)), "it allows tag v*"),
    (Asked(branches=("main", ("tag", "v*"))), "it allows branch main, tag v*"),
    (Asked(branches=()), "from `main` only"),
    (Asked(branches=("main", "dev")), "dev"),
    (Asked(branches=("release/*",)), "release/*"),
    (Asked(branches=None), "could not have its branches read (`gh api` failed: HTTP 403"),
])
def test_a_start_by_hand_stops_when_its_environment_would_let_anybody_through(asked, said):
    """GitHub creates an environment a job names and nobody made, with no rule at all: the wait
    for a go would then be no wait. So the environment is read before any job names it."""
    with pytest.raises(NIGHT.Stop) as stopped:
        _go(asked)
    assert said in str(stopped.value) and "release-by-hand" in str(stopped.value)
    assert "somebody" in str(stopped.value)


def test_the_go_command_prints_the_environment_and_how_the_run_started(monkeypatch, capsys):
    seen = {}

    def go(event, attempt, actor, *, repo, merge=None, trigger=""):
        seen.update(event=event, attempt=attempt, actor=actor, repo=repo, merge=merge,
                    trigger=trigger)
        return "release-by-hand", "by hand, by somebody"

    monkeypatch.setattr(NIGHT, "go", go)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    assert NIGHT.main(["go", "--event", "workflow_dispatch", "--attempt", "2",
                       "--actor", "somebody"]) == 0
    assert capsys.readouterr().out == (
        "go=release-by-hand\nstarted=by hand, by somebody\nattempt=2\n")
    assert seen == {"event": "workflow_dispatch", "attempt": 2, "actor": "somebody", "repo": "o/r",
                    "merge": None, "trigger": ""}
    # #1136: the login `NIGHTLY_TRIGGER` names reaches `go` as it was given
    assert NIGHT.main(["go", "--event", "workflow_dispatch", "--attempt", "1",
                       "--actor", "somebody", "--trigger", "Night-Bot"]) == 0
    assert seen["trigger"] == "Night-Bot"
    # #982: a run a merge started names it, and an empty `--merge` (any other run) is none
    for given, merge in (("7", 7), ("", None)):
        assert NIGHT.main(["go", "--event", "workflow_dispatch", "--attempt", "1",
                           "--actor", "somebody", "--merge", given]) == 0
        assert seen["merge"] == merge


def _rerun(asked: Asked, attempt: int, given: str) -> str:
    return NIGHT.rerun(attempt, given, "somebody", repo="o/r", run=asked)


def test_a_job_in_the_attempt_the_go_was_given_in_goes_on_and_asks_nobody():
    """Whoever started it: `go` read that, and a release manager answered when it had to."""
    for attempt in (1, 3):
        asked = Asked(role="write")
        assert f"attempt {attempt}" in _rerun(asked, attempt, str(attempt))
        assert asked.calls == []


def test_a_later_attempt_goes_on_when_an_admin_started_it():
    asked = Asked(role="admin")
    assert "somebody, an admin of this repository, started attempt 2" in _rerun(asked, 2, "1")
    assert asked.calls == ["repos/o/r/collaborators/somebody/permission"]


@pytest.mark.parametrize("role", ["write", "maintain", "triage", "read", None],
                         ids=["write", "maintain", "triage", "read", "a role that cannot be read"])
def test_a_later_attempt_anybody_else_started_has_no_go(role):
    """#969's DEFECT: a re-run of the failed jobs reused the go of the first attempt, and the App
    tagged for whoever started it."""
    with pytest.raises(NIGHT.Stop) as stopped:
        _rerun(Asked(role=role), 2, "1")
    said = str(stopped.value)
    assert "given in attempt 1, and this is attempt 2, which somebody started" in said
    assert "Re-run ALL of this run's jobs, which asks whose go it has again" in said


@pytest.mark.parametrize("attempt, given", [(1, ""), (2, " "), (1, "one"), (1, "-1"), (1, "2"),
                                            (1, "\u00b2")])
def test_an_attempt_that_is_missing_or_still_to_come_is_no_go_even_for_an_admin(attempt, given):
    asked = Asked(role="admin")
    with pytest.raises(NIGHT.Stop, match="Nothing was written as the release App"):
        _rerun(asked, attempt, given)
    assert asked.calls == []


def _check(name: str, conclusion: str | None = "success", started: str = "2026-12-02T02:05:00Z",
           run: int = 555) -> dict:
    return {
        "id": next(_ids), "name": name, "started_at": started,
        "status": "completed" if conclusion else "in_progress", "conclusion": conclusion,
        "details_url": f"https://github.com/acme/forge/actions/runs/{run}/job/{next(_ids)}",
    }


def _review(conclusion: str | None, at: str = "2026-12-02T02:12:00Z",
            app: str = "bvl-beeverforge") -> dict:
    """The review's check, as the BVL's App writes it: `None` while it goes on."""
    return {**_check("BVL OSS Review", conclusion, at), "app": {"slug": app},
            "details_url": "https://bvl.example.invalid/reviews/1"}


def _green() -> list[dict]:
    return [_check("lint"), _check("unit (1)"), _check("integration"), _check("test"),
            _check("release-note", run=556)]


def test_a_pull_request_is_green_when_every_check_and_the_review_passed():
    assert NIGHT.checks([*_green(), _review("success")]).state == "green"
    passed_otherwise = [*_green(), _check("optional", "skipped"), _check("advice", "neutral")]
    assert NIGHT.checks([*passed_otherwise, _review("success")]).state == "green"


def test_the_review_alone_does_not_merge_a_release():
    """`main`'s ruleset asks for `test` and the review. A release asks for every check."""
    found = NIGHT.checks([*_green(), _check("unit (2)", "failure"), _review("success")])
    assert found.state == "red" and found.names == ("unit (2)",)
    assert len(found.failed) == 1


def test_it_waits_while_a_check_runs_and_until_the_expected_ones_exist():
    running = NIGHT.checks([*_green(), _check("unit (3)", None), _review("success")])
    assert running.state == "waiting" and running.names == ("unit (3)",)

    for expected in NIGHT.EXPECTED:
        without = [check for check in _green() if check["name"] != expected]
        found = NIGHT.checks([*without, _review("success")])
        assert found.state == "waiting" and expected in found.names, expected


def test_it_waits_for_the_review_and_stops_when_the_review_does_not_pass():
    assert NIGHT.checks(_green()).names == ("BVL OSS Review",)
    assert NIGHT.checks(_green()).state == "waiting"
    assert NIGHT.checks([*_green(), _review(None)]).state == "waiting"
    # a review that a newer one of the same head replaced is no answer
    assert NIGHT.checks([*_green(), _review("cancelled")]).state == "waiting"
    # refused at once, while checks still run: the review reads a head once
    for conclusion in ("failure", "action_required", "skipped", "neutral", "timed_out"):
        found = NIGHT.checks([*_green(), _check("unit (3)", None), _review(conclusion)])
        assert found.state == "refused" and found.names == ("BVL OSS Review",), conclusion
    # the newest review is the one read
    older, newer = "2026-12-02T02:10:00Z", "2026-12-02T02:20:00Z"
    for first, last, state in (("failure", "success", "green"), ("success", "failure", "refused"),
                               ("success", None, "waiting")):
        listed = [_review(last, newer), _review(first, older)]
        assert NIGHT.checks([*_green(), *listed]).state == state, (first, last)


def test_the_review_is_taken_from_either_app_of_the_bvl_and_the_newest_of_the_two():
    """The reviews move from one App to the other, and a release goes out before and after."""
    first, second = NIGHT.REVIEW_APPS
    for app in NIGHT.REVIEW_APPS:
        assert NIGHT.checks([*_green(), _review("success", app=app)]).state == "green", app
        assert NIGHT.checks([*_green(), _review("failure", app=app)]).state == "refused", app
    older, newer = "2026-12-02T02:10:00Z", "2026-12-02T02:20:00Z"
    for before, after in ((first, second), (second, first)):
        for said, then, state in (("failure", "success", "green"), ("success", "failure", "refused"),
                                  ("success", None, "waiting")):
            listed = [_review(then, newer, app=after), _review(said, older, app=before)]
            assert NIGHT.checks([*_green(), *listed]).state == state, (before, said, then)


def test_the_review_is_taken_from_the_bvls_apps_alone():
    """Any App with `checks: write` can name a check like the review's."""
    for app in ("github-actions", "another-app"):
        assert NIGHT.checks([*_green(), _review("success", app=app)]).names == ("BVL OSS Review",)
        assert NIGHT.checks([*_green(), _review("failure", app=app),
                             _review("success")]).state == "green"
    nobody = {key: value for key, value in _review("success").items() if key != "app"}
    assert NIGHT.checks([*_green(), nobody]).state == "waiting"


def test_a_failed_check_is_red_while_the_review_waits_for_it():
    """The BVL's check stays queued until `test` passes: waited for, the rerun would never come."""
    found = NIGHT.checks([*_green(), _check("unit (2)", "failure"), _review(None)])
    assert found.state == "red" and found.names == ("unit (2)",)


def test_a_failed_check_is_red_only_when_nothing_is_running():
    """A run that is still going cannot be started again, so `red` waits for the rest."""
    both = [*_green(), _check("unit (2)", "failure"), _check("unit (3)", None)]
    assert NIGHT.checks([*both, _review("success")]).state == "waiting"
    assert NIGHT.checks([*_green(), _check("unit (2)", "cancelled"), _review("success")]).state == "red"


def test_the_latest_run_of_a_name_is_read_and_a_run_set_aside_is_not():
    first = _check("release-note", "failure", started="2026-12-02T02:00:05Z")
    second = _check("release-note", "success", started="2026-12-02T02:00:40Z")
    rest = [check for check in _green() if check["name"] != "release-note"]
    assert NIGHT.checks([*rest, second, first, _review("success")]).state == "green"
    assert NIGHT.checks([*rest, first, second, _review("success")]).state == "green"

    # set aside by its id: the run that read no label is not read, wherever it started
    late = _check("release-note", "failure", started="2026-12-02T02:09:00Z")
    assert NIGHT.checks([*rest, second, late, _review("success")]).state == "red"
    aside = NIGHT.checks([*rest, second, late, _review("success")], frozenset({late["id"]}))
    assert aside.state == "green"
    alone = NIGHT.checks([*rest, late, _review("success")], frozenset({late["id"]}))
    assert alone.state == "waiting" and alone.names == ("release-note",)


def test_the_scope_the_release_s_pull_requests_name_is_the_issue_881():
    """Its value, not the name: renumbered, the review reads a release against another issue."""
    assert NIGHT.SCOPE == 881


def test_the_names_it_waits_for_are_the_workflows_own():
    """Kept as a YAML read: `EXPECTED` and the label are other files' names, repeated here, and a
    check renamed there is waited for until the release times out. The review's name and its Apps
    are the rulesets', which no file here holds, so their values are."""
    assert "test" in _workflow(WORKFLOWS / "ci.yml")["jobs"]
    assert NIGHT.NOTE_CHECK in _workflow(WORKFLOWS / "release-note.yml")["jobs"]
    assert NIGHT.REVIEW == "BVL OSS Review"
    assert NIGHT.REVIEW_APPS == ("bvl-beeverforge", "beeverforge-verification-lab")
    assert set(NIGHT.EXPECTED) == {"test", NIGHT.NOTE_CHECK}
    assert NIGHT.LABEL == NOTES.LABEL


# ── the pull request ─────────────────────────────────────────────────────────────────────────


def _fields(arguments: list[str]) -> dict[str, str]:
    return dict(arguments[i + 1].split("=", 1) for i, word in enumerate(arguments[:-1])
                if word == "-f")


class Forge:
    """`gh` and `git` as a release's pull request meets them, and a clock that only `sleep`
    moves. What GitHub would do later is a list of functions, one taken at each sleep."""

    REPO = "acme/forge"

    def __init__(self, root: Path, open_pulls: list[dict] | None = None, labels=()):
        self.root, self.calls, self.runs = root, [], []
        self.open_pulls, self.labels = open_pulls or [], list(labels)
        self.base, self.main, self.head = "base000", "base000", "head111"
        self.later, self.on_label, self.time = [], None, 0.0
        self.created = self.merged = self.patched = None
        self.reran, self.listed_when_labelled = [], None

    def sleep(self, seconds: float) -> None:
        self.time += seconds
        if self.later:
            self.later.pop(0)(self)

    def clock(self) -> float:
        return self.time

    def add(self, *checks: dict) -> None:
        self.runs.extend(checks)

    tags = "v0.1.0\nv0.2.0\n"
    log = ""
    merged_pulls: dict = {}
    merged_issues: dict = {}
    belongs: dict | None = None           # the pull requests GitHub links a commit to, by sha
    unreadable = False                    # a commit's pull requests the network drops every try
    handed = None
    rulesets = _rulesets()

    def __call__(self, command: list[str]) -> str:
        self.calls.append(command)
        if command[0] == "git":
            if command[1] == "rev-parse":
                return (self.base if command[2] == "origin/main" else self.head) + "\n"
            if command[1:3] == ["tag", "--list"]:
                return self.tags
            if command[1:3] == ["log", "--first-parent"]:
                return self.log
            return ""
        if command[0] == sys.executable and "assemble" in command:
            for fragment in (self.root / "changes").glob("*.md"):
                fragment.unlink()
            if "--merged" in command:
                self.handed = json.loads(Path(command[command.index("--merged") + 1]).read_text())
            return self.notes
        if command[0] == sys.executable:
            return ""
        if command[:3] == ["gh", "run", "rerun"]:
            self.reran.append(command[3:])
            return ""
        if command[:2] == ["gh", "auth"]:
            return ""
        assert command[:2] == ["gh", "api"], command
        path, arguments = command[2], command[3:]
        repo = f"repos/{self.REPO}"
        if path.startswith("/users/"):
            return json.dumps({"id": 4242})
        commit = re.fullmatch(rf"{repo}/commits/([0-9a-f]{{40}})/pulls\?per_page=100", path)
        if commit:
            if self.unreadable:
                raise NIGHT.Stop(f"`gh api {path}` failed in 4 tries: unexpected EOF")
            entries = [tuple(line.split("\t", 2)) for line in self.log.splitlines()]
            return json.dumps(_commit_pulls(commit.group(1), entries, self.merged_pulls,
                                            self.belongs))
        if path.startswith(f"{repo}/issues/") and path.rsplit("/", 1)[1] in map(str, self.merged_issues):
            return json.dumps({"title": self.merged_issues[int(path.rsplit("/", 1)[1])]})
        if path.startswith(f"{repo}/pulls?"):
            return json.dumps(self.open_pulls)
        if path == f"{repo}/pulls":
            self.created = _fields(arguments)
            return json.dumps({"number": 900, "labels": []})
        if path == f"{repo}/pulls/900":
            self.patched = _fields(arguments)
            return json.dumps({"number": 900, "labels": [{"name": name} for name in self.labels]})
        if path == f"{repo}/issues/900/labels":
            self.labels.append(_fields(arguments)["labels[]"])
            self.listed_when_labelled = [run["name"] for run in self.runs]
            if self.on_label:
                self.on_label(self)
            return "[]"
        if path == f"{repo}/commits/{self.head}/check-runs?per_page=100":
            return json.dumps({"check_runs": self.runs})
        if path == f"{repo}/git/ref/heads/main":
            return json.dumps({"object": {"sha": self.main}})
        if path == f"{repo}/rulesets?targets=tag&per_page=100":
            return self.rulesets
        if path == f"{repo}/pulls/900/merge":
            self.merged = _fields(arguments)
            return json.dumps({"sha": "merged222", "merged": True})
        raise AssertionError(f"a call this fake does not know: {command}")

    notes = "## 0.3.0 (2026-12-02)\n\n### Fixes\n\n- A fix (#876).\n"

    def open(self, version: str = "0.3.0", **more) -> str:
        return NIGHT.pull_request(
            version, repo=self.REPO, today="2026-12-02", root=self.root,
            sleep=self.sleep, clock=self.clock, **{"issue": "77", "run": self, **more})

    def said(self, *start: str) -> list[list[str]]:
        return [call for call in self.calls if call[:len(start)] == list(start)]


def _everything_passes(forge: Forge) -> None:
    forge.add(*[check for check in _green() if check["name"] != "release-note"],
              _check("release-note", "success", started="2026-12-02T02:01:00Z", run=557),
              _review("success"))


@pytest.fixture
def forge(tmp_path) -> Forge:
    root = _a_package(tmp_path)
    (root / "changes").mkdir()
    for name in ("70845.behaviour.md", "70876.fix.md"):
        (root / "changes" / name).write_text("A line.\n")
    made = Forge(root)
    # the note check GitHub starts when the pull request opens, before it can carry a label
    made.add(_check("release-note", "failure", started="2026-12-02T02:00:05Z", run=556))
    made.on_label = _everything_passes
    return made


def test_the_version_pull_request_is_built_opened_and_merged(forge):
    assert forge.open(author="release-bot") == "merged222"

    # built on main as it was fetched, on a branch that is not a release line
    said = [" ".join(call) for call in forge.calls]
    assert "git checkout --quiet -B version/0.3.0 origin/main" in said
    assert "git push --quiet --force origin HEAD:refs/heads/version/0.3.0" in said
    assert said.index("git fetch --quiet origin main") < said.index(
        "git checkout --quiet -B version/0.3.0 origin/main")

    # the version line, the API's description, the notes: in one commit, the App's
    assert NIGHT.declared_in((forge.root / "pyproject.toml").read_text()) == "0.3.0"
    assert [sys.executable, "-m", "beeverforge.api.openapi"] in forge.calls
    assembled = next(c for c in forge.calls if c[:3] == [sys.executable, "scripts/release_notes.py",
                                                          "assemble"])
    assert assembled[3:7] == ["0.3.0", "--date", "2026-12-02", "--merged"]
    assert forge.handed == {"since": "v0.2.0", "pulls": [], "issues": [],
                            "commits": {}}     # #909, #912
    assert ["git", "log", "--first-parent", "--reverse", "--format=%H%x09%an%x09%s",
            "v0.2.0..origin/main"] in forge.calls
    added = forge.said("git", "add")[0]
    assert added[:4] == ["git", "add", "-A", "--"]
    assert set(added[4:]) == {"pyproject.toml", "beeverforge/__init__.py",
                              "docs/reference/openapi.json",
                              "docs/reference/integration-contract.json", "CHANGELOG.md",
                              "changes"}
    assert [sys.executable, "-m", "beeverforge.api.contract"] in forge.calls
    assert forge.said("git", "commit")[0][-1] == "The package declares 0.3.0"
    assert ["git", "config", "user.name", "release-bot[bot]"] in forge.calls
    assert ["git", "config", "user.email",
            "4242+release-bot[bot]@users.noreply.github.com"] in forge.calls
    assert said.index("gh auth setup-git") < said.index(
        "git push --quiet --force origin HEAD:refs/heads/version/0.3.0")

    # opened on main, with the label, saying what it is
    assert forge.created["title"] == "The package declares 0.3.0"
    assert (forge.created["head"], forge.created["base"]) == ("version/0.3.0", "main")
    assert forge.labels == [NIGHT.LABEL]
    body = forge.created["body"]
    assert "#77" in body and "2 fragments" in body and "A fix (#876)." in body

    # merged by squash, on the head that was checked
    assert forge.merged == {"merge_method": "squash", "sha": "head111",
                            "commit_title": "The package declares 0.3.0 (#900)"}
    assert forge.reran == []


def test_the_version_pull_request_hands_the_assembly_every_merge_since_the_last_release(forge):
    """#909: the notes end with every pull request merged since the last release."""
    forge.log = _log([*OWN, *MERGED])
    forge.merged_pulls = {70895: {"title": "Retried", "body": "Closes #70894."},
                          70907: {"title": "Not one cron", "body": "Fixes #70906."}}
    forge.merged_issues = {70894: "Dropped", 70906: "One cron"}
    assert forge.open(author="release-bot") == "merged222"
    assert [p.get("number", p.get("sha")) for p in forge.handed["pulls"]] == [70895, 70907, "ccccccc"]
    assert forge.handed["pulls"][0]["issues"] == [70894]
    assert forge.handed["issues"] == [{"number": 70894, "title": "Dropped", "pulls": [70895]},
                                      {"number": 70906, "title": "One cron", "pulls": [70907]}]


def test_the_version_pull_request_is_built_when_a_commit_s_last_number_is_an_issue_s(forge):
    """#1211, end to end: the night of 2026-12-14 stopped at the version pull request, on the
    `pulls/<the issue>` of a rebased pull request's commit. The pull request is built, merged, and
    its notes name the pull request and the issue it closed."""
    forge.log = _log([*OWN, *REBASED])
    forge.merged_pulls = REBASED_PULL
    forge.merged_issues = {70940: "A test that already fails on main must not park a card"}
    forge.belongs = {sha: [70954] for sha, _, _ in REBASED}
    assert forge.open(author="release-bot") == "merged222"
    assert forge.handed["pulls"] == [{"number": 70954, "title": REBASED_PULL[70954]["title"],
                                      "issues": [70940]}]
    assert [issue["number"] for issue in forge.handed["issues"]] == [70940]
    # the one `pulls/<n>` this release reads is its own (#900): never a number from a subject
    assert [call[2] for call in forge.calls
            if call[:2] == ["gh", "api"] and re.search(r"/pulls/(?!900)", call[2])] == []


def test_a_release_with_no_fragment_adds_no_fragment_directory(forge):
    """`changes/` is not in the tree when it holds nothing, and `git add -- changes` would fail."""
    for fragment in (forge.root / "changes").iterdir():
        fragment.unlink()
    (forge.root / "changes").rmdir()
    forge.log = _log(MERGED[2:])
    assert forge.open(author="release-bot") == "merged222"
    added = forge.said("git", "add")[0]
    assert "changes" not in added and "CHANGELOG.md" in added


def test_the_description_names_its_scope_and_closes_nothing_else():
    """The review passes a pull request only against an issue a maintainer wrote, and reads the
    issues the description names with a closing word. Nobody writes an issue at 02:00, so every
    pull request of a release names the one that says what such a pull request may contain. The
    tracking issue is closed by the last job, after the tag: a closing word would close it at the
    merge. A closing word in the notes would act on an issue the release only tells about."""
    closing = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)", re.IGNORECASE)
    scope = str(NIGHT.SCOPE)
    short = NIGHT.body_of("0.3.0", "## 0.3.0\n\n- A fix (#876).\n", 2, "2026-12-02", "77", "RUN")
    assert "tracked in #77" in short and "RUN" in short and "- A fix (#876)." in short
    assert closing.findall(short) == [scope]

    long = NIGHT.body_of("0.3.0", "- A line of the notes.\n" * 4000, 96, "2026-12-02", "77", "")
    assert len(long) < 65536 and "A line of the notes" not in long
    assert "too long for a description" in long and "CHANGELOG.md" in long
    assert closing.findall(long) == [scope]

    acting = NIGHT.body_of("0.3.0", "- The panel no longer fixes #12 by hand.\n", 1,
                           "2026-12-02", "77", "")
    assert "#12" not in acting and "closing word" in acting and "CHANGELOG.md" in acting
    assert closing.findall(acting) == [scope]

    development = NIGHT.body_of("0.3.1.dev0", "", 0, "2026-12-02", "77", "")
    assert "development version" in development and "#77" in development
    assert "the next night's patch" in development
    assert closing.findall(development) == [scope]


def test_the_label_goes_on_after_the_note_check_that_cannot_read_it(forge):
    """The label can only be put on a pull request that exists, so the note check runs once
    without it and fails. It is set aside by its id before the label goes on; started again, it
    would fail again, and a later start would make it the run that is read."""
    forge.runs.clear()
    forge.later = [lambda f: None,
                   lambda f: f.add(_check("release-note", "failure", run=556))]
    assert forge.open() == "merged222"
    assert forge.listed_when_labelled == ["release-note"]
    assert forge.reran == []


def test_a_pull_request_a_stopped_run_left_is_taken_up_again(tmp_path):
    forge = Forge(_a_package(tmp_path), open_pulls=[{"number": 900}], labels=[NIGHT.LABEL])
    _everything_passes(forge)
    assert forge.open("0.4.0.dev0") == "merged222"
    assert forge.created is None and forge.patched["title"] == "The package declares 0.4.0.dev0"
    assert forge.labels == [NIGHT.LABEL]                # not labelled twice, nothing set aside
    assert forge.merged["sha"] == "head111"


def test_it_is_not_merged_when_main_moved_under_its_notes(forge):
    """A pull request that merged meanwhile may carry a fragment the notes did not assemble."""
    forge.main = "moved999"
    with pytest.raises(NIGHT.Moved, match="moved999"):
        forge.open()
    assert forge.merged is None


@pytest.mark.parametrize("rulesets, said", [
    (_rulesets("active"), "#900 is not merged"),
    (_rulesets(None), "no tag ruleset"),
])
def test_it_is_not_merged_when_releases_were_frozen_while_it_was_checked(forge, rulesets, said):
    """#1676: the tag would be refused after the merge, and `main` left on a final with no tag."""
    def frozen_meanwhile(f: Forge) -> None:
        _everything_passes(f)
        f.rulesets = rulesets
    forge.on_label = frozen_meanwhile
    with pytest.raises(NIGHT.Stop, match=said):
        forge.open()
    assert forge.merged is None


def test_a_development_version_merges_while_releases_are_frozen(tmp_path):
    """Its release is out already: held back, `main` would go on saying it is that release."""
    forge = Forge(_a_package(tmp_path, "0.3.0"))
    forge.add(_check("release-note", "failure", run=556))
    forge.on_label = _everything_passes
    forge.rulesets = _rulesets("active")
    assert forge.open("0.4.0.dev0") == "merged222"


def test_a_development_version_assembles_nothing_and_merges_whatever_main_does(tmp_path):
    forge = Forge(_a_package(tmp_path, "0.3.0"))
    forge.add(_check("release-note", "failure", run=556))
    forge.on_label = _everything_passes
    forge.main = "moved999"
    assert forge.open("0.4.0.dev0") == "merged222"
    assert not [call for call in forge.calls if "assemble" in call]
    assert set(forge.said("git", "add")[0][4:]) == {
        "pyproject.toml", "beeverforge/__init__.py", "docs/reference/openapi.json",
        "docs/reference/integration-contract.json"}
    assert [sys.executable, "-m", "beeverforge.api.contract"] in forge.calls
    assert not forge.said("gh", "api", f"repos/{Forge.REPO}/git/ref/heads/main")
    assert forge.created["head"] == "version/0.4.0.dev0"


def _reviewed(f: Forge, conclusion: str | None) -> None:
    """What the review's check says now: `None` puts it back in the BVL's queue."""
    review = next(run for run in f.runs if run["name"] == "BVL OSS Review")
    review.update(status="completed" if conclusion else "queued", conclusion=conclusion)


@pytest.mark.parametrize("conclusion", ["failure", "action_required", "skipped"])
def test_it_is_not_merged_when_the_review_does_not_pass_it(forge, conclusion):
    def refused(f: Forge) -> None:
        _everything_passes(f)
        _reviewed(f, conclusion)
    forge.on_label = refused
    with pytest.raises(NIGHT.Stop, match="the review of #900 did not pass"):
        forge.open()
    assert forge.merged is None and forge.reran == []


def _one_fails(f: Forge) -> dict:
    _everything_passes(f)
    failed = _check("unit (3)", "failure", started="2026-12-02T02:02:00Z", run=555)
    f.add(failed)
    return failed


def test_a_failed_check_is_started_again_once(forge):
    """One test of the suite fails now and then, and a night's release is not lost to it."""
    def then(f: Forge) -> None:
        failed = _one_fails(f)

        def started_again(g: Forge) -> None:
            g.runs.remove(failed)
            g.add(_check("unit (3)", None, started="2026-12-02T02:15:00Z"))

        def passed(g: Forge) -> None:
            g.runs[-1].update(status="completed", conclusion="success")

        # GitHub still lists the failed run for a while after it is asked to start it again
        f.later = [lambda g: None, started_again, passed]
    forge.on_label = then
    assert forge.open() == "merged222"
    assert forge.reran == [["555", "--repo", Forge.REPO, "--failed"]]


def _fails_once(f: Forge, verdict: str | None) -> list:
    """The suite of CI's first attempt fails one test and passes it on the rerun. The BVL reviews
    once `test` has passed, so its check is queued until then, and `verdict` comes after. What
    happens is returned by step, for a test that sets its own times."""
    _everything_passes(f)
    _reviewed(f, None)
    unit = _check("unit (3)", None, started="2026-12-02T02:02:00Z", run=555)
    f.add(unit)

    def failed(g: Forge) -> None:
        unit.update(status="completed", conclusion="failure")

    def started_again(g: Forge) -> None:
        g.runs.remove(unit)
        g.add(_check("unit (3)", None, started="2026-12-02T02:15:00Z"))

    def passed(g: Forge) -> None:
        g.runs[-1].update(status="completed", conclusion="success")

    f.later = [failed, started_again, passed, lambda g: _reviewed(g, verdict)]
    return f.later


@pytest.mark.parametrize("moved", [False, True])
def test_the_night_waits_for_two_integration_runs_and_the_review(forge, moved):
    """#1508 took 24 minutes to fail and another 22 to pass on 2026-12-24. Half of the BVL's
    reviews of this repository took 6 minutes or less."""
    def then(f: Forge) -> None:
        failed, started_again, passed, answered = _fails_once(f, "success")

        def idle(g: Forge) -> None:
            """Nothing changes."""
        f.later = [*[idle] * 23, failed, started_again, *[idle] * 20, passed, *[idle] * 5, answered]

    forge.on_label = then
    if moved:
        forge.main = "moved999"
        with pytest.raises(NIGHT.Moved, match="moved999"):
            forge.open(poll=60)
        assert forge.merged is None
    else:
        assert forge.open(poll=60) == "merged222"
    assert forge.time == (24 + 22 + 6) * 60  # first attempt, retry, review
    assert len(forge.reran) == 1


def test_a_rerun_that_passes_is_reviewed_without_being_asked(forge):
    """#1142: a release once stopped on an answer given while a check was red. The BVL gives none
    then, so the release starts no review by itself."""
    forge.on_label = lambda f: _fails_once(f, "success")
    assert forge.open() == "merged222"
    assert len(forge.reran) == 1 and not forge.said("gh", "workflow", "run")


def test_a_refusal_after_the_rerun_stops_the_release(forge):
    forge.on_label = lambda f: _fails_once(f, "failure")
    with pytest.raises(NIGHT.Stop, match="the review of #900 did not pass"):
        forge.open()
    assert forge.merged is None and len(forge.reran) == 1


def test_a_review_that_never_answers_merges_nothing(forge):
    forge.on_label = lambda f: _fails_once(f, None)
    with pytest.raises(NIGHT.ChecksTimedOut, match="still waited for: BVL OSS Review"):
        forge.open(timeout=600, poll=30)
    assert forge.merged is None


def test_a_check_that_fails_again_stops_the_release(forge):
    def then(f: Forge) -> None:
        failed = _one_fails(f)

        def failed_again(g: Forge) -> None:
            g.runs.remove(failed)
            g.add(_check("unit (3)", "failure", started="2026-12-02T02:15:00Z"))

        f.later = [failed_again]
    forge.on_label = then
    with pytest.raises(NIGHT.Stop, match=r"failed again after one rerun: unit \(3\)"):
        forge.open()
    assert len(forge.reran) == 1 and forge.merged is None


def test_checks_that_never_answer_stop_the_release(forge):
    forge.on_label = lambda f: f.add(_check("release-note", "success", run=557),
                                     _check("test", None))
    with pytest.raises(NIGHT.Stop, match="within 600 seconds; still waited for: test"):
        forge.open(timeout=600, poll=30)
    assert forge.merged is None and forge.time >= 600


def test_the_move_of_main_is_an_exit_code_of_its_own(monkeypatch, capsys):
    """The workflow tries once more on it, and on nothing else: a stop is 1, a merge prints the
    commit and is 0."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/forge")
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    # the date is read from the script's clock, so a test sets the night instead of reading it
    monkeypatch.setattr(NIGHT, "_now", lambda: dt.datetime(2027, 3, 28, 23, 30, tzinfo=UTC))
    asked = {}

    def ends(how):
        def pull_request(version, **given):
            asked.update(given, version=version)
            if isinstance(how, Exception):
                raise how
            return how
        monkeypatch.setattr(NIGHT, "pull_request", pull_request)
        return NIGHT.main(["pull-request", "0.3.0", "--issue", "77", "--as", "release-bot"])

    assert ends(NIGHT.Moved("main moved")) == NIGHT.MOVED == 3
    assert ends(NIGHT.Stop("the review did not pass")) == 1
    capsys.readouterr()
    assert ends("merged222") == 0
    assert capsys.readouterr().out == "merged222\n"
    assert (asked["version"], asked["issue"], asked["author"], asked["repo"]) == (
        "0.3.0", "77", "release-bot", "acme/forge")
    assert asked["today"] == "2027-03-29"                                # already 00:30 in Lisbon


# ── main's CI, the commit to be tagged, the publication ──────────────────────────────────────


class Listed:
    """`gh run list` answering one listing after another, the last one for ever."""

    def __init__(self, *listings: list[dict], jobs=(), latest: str = "v0.3.0"):
        self.listings, self.jobs, self.latest, self.calls, self.time = (
            list(listings), list(jobs), latest, [], 0.0)

    def __call__(self, command: list[str]) -> str:
        self.calls.append(command)
        if command[:3] == ["gh", "run", "list"]:
            return json.dumps(self.listings.pop(0) if len(self.listings) > 1 else self.listings[0])
        if command[:3] == ["gh", "run", "view"]:
            return json.dumps({"jobs": self.jobs})
        if command[:2] == ["gh", "api"] and command[2].endswith("/releases/latest"):
            return json.dumps({"tag_name": self.latest})
        raise AssertionError(command)

    def sleep(self, seconds: float) -> None:
        self.time += seconds

    def clock(self) -> float:
        return self.time


def _run(status: str, conclusion: str | None = None, number: int = 1) -> dict:
    return {"databaseId": number, "status": status, "conclusion": conclusion,
            "url": f"https://github.com/acme/forge/actions/runs/{number}"}


def _asked(listed: Listed, function, *arguments, **more):
    return function(*arguments, repo="acme/forge", run=listed, sleep=listed.sleep,
                    clock=listed.clock, **more)


def test_a_release_starts_only_from_a_commit_whose_ci_is_green():
    green = Listed([_run("in_progress")], [_run("completed", "success")])
    assert _asked(green, NIGHT.ci_green, "abc123").endswith("/runs/1")
    asked = green.calls[0]
    assert asked[:3] == ["gh", "run", "list"]
    for pair in (["--workflow", "ci.yml"], ["--commit", "abc123"], ["--event", "push"]):
        assert pair[1] == asked[asked.index(pair[0]) + 1]


def test_a_red_ci_stops_the_night_and_names_the_jobs_that_failed():
    red = Listed([_run("completed", "failure", 7)],
                 jobs=[{"name": "lint", "conclusion": "success"},
                       {"name": "unit (3)", "conclusion": "failure"},
                       {"name": "test", "conclusion": "failure"},
                       {"name": "integration", "conclusion": "cancelled"}])
    with pytest.raises(NIGHT.Stop) as stop:
        _asked(red, NIGHT.ci_green, "abc123")
    said = str(stop.value)
    assert "not green on abc123" in said and "integration, test, unit (3)" in said
    assert "/runs/7" in said and "lint" not in said


def test_a_ci_that_never_ran_or_never_ends_stops_the_night():
    with pytest.raises(NIGHT.Stop, match="no CI run was found"):
        _asked(Listed([]), NIGHT.ci_green, "abc123", timeout=300)
    with pytest.raises(NIGHT.Stop, match="did not finish within 300 seconds"):
        _asked(Listed([_run("in_progress")]), NIGHT.ci_green, "abc123", timeout=300)


def test_the_fragments_left_at_a_commit_are_read_from_that_commit():
    asked = []

    def git(command: list[str]) -> str:
        asked.append(command)
        return "changes/.gitkeep\nchanges/70901.fix.md\nchanges/70845.behaviour.md\n" \
            if command[1] == "ls-tree" else ""

    assert NIGHT.left_at("abc123", run=git) == ["70845.behaviour.md", "70901.fix.md"]
    assert asked == [["git", "fetch", "--quiet", "origin", "main"],
                     ["git", "ls-tree", "--name-only", "abc123", "changes/"]]
    assert NIGHT.left_at("abc123", run=lambda command: "") == []


def test_the_tag_is_published_when_the_release_workflow_passed_and_it_is_latest():
    listed = Listed([], [_run("in_progress", number=9)], [_run("completed", "success", 9)])
    assert _asked(listed, NIGHT.published, "v0.3.0").endswith("/runs/9")
    asked = listed.calls[0]
    for pair in (["--workflow", "release.yml"], ["--branch", "v0.3.0"], ["--event", "push"]):
        assert pair[1] == asked[asked.index(pair[0]) + 1]


def test_a_release_workflow_that_fails_burns_the_version_and_says_so():
    with pytest.raises(NIGHT.Stop, match="burned: never push it again"):
        _asked(Listed([_run("completed", "failure")]), NIGHT.published, "v0.3.0")
    with pytest.raises(NIGHT.Stop, match="Latest is v0.2.0"):
        _asked(Listed([_run("completed", "success")], latest="v0.2.0"), NIGHT.published, "v0.3.0")
    with pytest.raises(NIGHT.Stop, match="do not tag again"):
        _asked(Listed([_run("in_progress")]), NIGHT.published, "v0.3.0", timeout=300)


# ── the rehearsal: what it writes, what it reads back ────────────────────────────────────────

FRESH = """\
# written by the previous release's CLI
BEEVERFORGE_VERSION=v0.2.0
BEEVERFORGE_FORGE=github
BEEVERFORGE_FORGE_TOKEN=
BEEVERFORGE_PANEL_TOKEN="kept-as-it-was-quoted"
PANEL_PORT=8787
TEMPORAL_UI_PORT=8080
TEMPORAL_PORT=7233
"""


def test_marking_gives_a_fresh_file_what_a_real_installation_holds():
    """A fresh file is empty rows and defaults, and an upgrade that emptied every credential
    compares equal on it. The rehearsal can only see a value being lost if there was a value."""
    marked = UPGRADE.marked(FRESH)
    rows = UPGRADE.rows(marked)
    assert marked.splitlines()[0] == "# written by the previous release's CLI"
    assert rows["BEEVERFORGE_VERSION"] == "v0.2.0" and rows["BEEVERFORGE_FORGE"] == "github"
    for key in UPGRADE.ALWAYS_MARKED:                 # whether the file had the row or not
        assert rows[key] == UPGRADE.marker(key) != "", key
    for key, port in UPGRADE.MOVED_PORTS.items():
        assert rows[key] == port != UPGRADE.rows(FRESH)[key], key
    assert rows[UPGRADE.HAND_ROW[0]] == UPGRADE.HAND_ROW[1]
    # a row that was there is rewritten where it stands, once
    assert marked.count("BEEVERFORGE_FORGE_TOKEN=") == 1
    assert marked.index("BEEVERFORGE_FORGE_TOKEN=") < marked.index("PANEL_PORT=")


def _upgraded(change=lambda text: text, to: str = "v0.3.0") -> tuple[str, str]:
    before = UPGRADE.marked(FRESH)
    after = change(before).replace("BEEVERFORGE_VERSION=v0.2.0", f"BEEVERFORGE_VERSION={to}")
    return before, after


def _compose(*ports: str) -> dict:
    return {"services": {"panel": {"ports": [{"published": ports[0], "target": 8787}]},
                         "temporal": {"ports": [{"published": port} for port in ports[1:]]},
                         "worker": {}}}


MOVED = tuple(UPGRADE.MOVED_PORTS.values())


def test_an_upgrade_that_keeps_everything_passes():
    before, after = _upgraded(lambda text: text + "ADDED_BY_THE_NEW_VERSION=1\n")
    assert UPGRADE.problems(before, after, "v0.3.0", _compose(*MOVED)) == []
    said = UPGRADE.report(before, after, "v0.3.0", _compose(*MOVED), [])
    assert "Upgrade rehearsal: passed" in said and "from `v0.2.0` to `v0.3.0`" in said
    assert "`ADDED_BY_THE_NEW_VERSION`" in said
    kept = len(UPGRADE.rows(before)) - 1
    assert f"rows kept with their value: {kept} of {kept}" in said


def test_quotes_alone_are_not_a_value_lost():
    before, after = _upgraded(lambda text: text.replace(
        'BEEVERFORGE_PANEL_TOKEN=rehearsal-beeverforge-panel-token',
        'BEEVERFORGE_PANEL_TOKEN="rehearsal-beeverforge-panel-token"'))
    assert 'BEEVERFORGE_PANEL_TOKEN="' in after
    assert UPGRADE.problems(before, after, "v0.3.0") == []


#: The core's container as the previous release's `init` wrote it, and as this one writes it.
OLD_CORE, NEW_CORE = "beeverforge-panel", "beeverforge-core"


def _with_the_cores_container(before_value: str, after_value: str) -> tuple[str, str]:
    before, after = _upgraded()
    return (before + f"BEEVERFORGE_PANEL_CONTAINER={before_value}\n",
            after + f"BEEVERFORGE_PANEL_CONTAINER={after_value}\n")


def test_a_default_the_platform_renamed_is_not_a_value_lost_and_is_said():
    """BeeverForge/beeverforge-panel#9 renamed the core's container, and `init --force` rewrites
    the old name it once wrote. That is the upgrade doing its job: counted as a loss, every
    rehearsal from a release before the rename fails, and the release with it."""
    before, after = _with_the_cores_container(OLD_CORE, NEW_CORE)

    assert UPGRADE.problems(before, after, "v0.3.0", _compose(*MOVED)) == []
    said = UPGRADE.report(before, after, "v0.3.0", _compose(*MOVED), [])
    assert "Upgrade rehearsal: passed" in said
    assert (f"rows whose old default was renamed: `BEEVERFORGE_PANEL_CONTAINER` "
            f"(`{OLD_CORE}` → `{NEW_CORE}`)") in said


@pytest.mark.parametrize("was, now", [
    (OLD_CORE, "beeverforge-other"),
    ("edge-core", NEW_CORE),
    (OLD_CORE, ""),
], ids=["renamed to something else", "a name somebody chose, overwritten", "emptied"])
def test_any_other_change_to_a_renamed_row_is_still_a_value_lost(was, now):
    before, after = _with_the_cores_container(was, now)

    shown = "empty" if now == "" else f"`{now}`"
    assert UPGRADE.problems(before, after, "v0.3.0") == [
        f"`BEEVERFORGE_PANEL_CONTAINER` was `{was}` and is now {shown}"]


def test_the_rehearsal_allows_exactly_the_renames_init_makes():
    """TWO COPIES, HELD EQUAL. The rehearsal reads no package, so its table of renames is its own;
    `init`'s is `deployment._FORMER_DEFAULTS`, and the new value is what `init` writes now. A
    rename added to one and not the other either fails every rehearsal or lets a lost value
    through unseen."""
    from beeverforge.onboarding.deployment import _FORMER_DEFAULTS, Answers, render

    written = dict(re.findall(r"(?m)^([A-Z][A-Z0-9_]*)=(.*)$",
                              render(Answers(runtime="compose", forge="github",
                                             tracker="github")).text))
    assert set(UPGRADE.RENAMED) == set(_FORMER_DEFAULTS)
    for key, olds in _FORMER_DEFAULTS.items():
        assert set(UPGRADE.RENAMED[key]) == set(olds), key
        assert set(UPGRADE.RENAMED[key].values()) == {written[key]}, key
    assert UPGRADE.RENAMED["BEEVERFORGE_PANEL_CONTAINER"] == {OLD_CORE: NEW_CORE}


@pytest.mark.parametrize("change, named", [
    (lambda text: re.sub(r"(?m)^BEEVERFORGE_FORGE_TOKEN=.*$", "BEEVERFORGE_FORGE_TOKEN=", text),
     "`BEEVERFORGE_FORGE_TOKEN` was `rehearsal-beeverforge-forge-token` and is now empty"),
    (lambda text: re.sub(r"(?m)^PANEL_PORT=.*$", "PANEL_PORT=8787", text),
     "`PANEL_PORT` was `18787` and is now `8787`"),
    (lambda text: re.sub(r"(?m)^REHEARSAL_ROW_ADDED_BY_HAND=.*\n", "", text),
     "`REHEARSAL_ROW_ADDED_BY_HAND` was in the file before the upgrade and is gone"),
], ids=["a credential emptied", "a port put back", "a row added by hand dropped"])
def test_an_upgrade_that_loses_a_value_fails_and_names_it(change, named):
    before, after = _upgraded(change)
    found = UPGRADE.problems(before, after, "v0.3.0")
    assert found == [named]
    assert "Upgrade rehearsal: FAILED" in UPGRADE.report(before, after, "v0.3.0", None, found)
    assert f"**{named}**" in UPGRADE.report(before, after, "v0.3.0", None, found)


def test_the_pin_has_to_move_and_to_have_moved_from_another_release():
    before, after = _upgraded(to="v0.2.0")
    assert UPGRADE.problems(before, after, "v0.3.0") == [
        "the pin `BEEVERFORGE_VERSION` should be `v0.3.0` and is `v0.2.0`"]
    gone = "\n".join(line for line in after.splitlines() if "BEEVERFORGE_VERSION" not in line)
    assert UPGRADE.problems(before, gone, "v0.3.0") == [
        "the pin `BEEVERFORGE_VERSION` should be `v0.3.0` and is missing"]
    # pinned to the new version before the upgrade: the pin moving was not rehearsed
    same_before = before.replace("BEEVERFORGE_VERSION=v0.2.0", "BEEVERFORGE_VERSION=v0.3.0")
    found = UPGRADE.problems(same_before, _upgraded()[1], "v0.3.0")
    assert len(found) == 1 and "rehearse from the previous release" in found[0]


def test_compose_has_to_publish_the_ports_the_file_names():
    before, after = _upgraded()
    assert UPGRADE.published(_compose(*MOVED)) == set(MOVED)
    found = UPGRADE.problems(before, after, "v0.3.0", _compose("8787", *MOVED[1:]))
    assert found == ["`PANEL_PORT` is `18787` in the file, and Compose does not publish that "
                     "port (it publishes 17233, 18080, 8787)"]


def test_the_two_commands_mark_a_file_in_place_and_fail_on_a_loss(tmp_path):
    before = tmp_path / "before.env"
    before.write_text(FRESH)
    assert UPGRADE.main(["mark", str(before)]) == 0
    assert before.read_text() == UPGRADE.marked(FRESH)

    kept, lost = tmp_path / "kept.env", tmp_path / "lost.env"
    kept.write_text(before.read_text().replace("=v0.2.0", "=v0.3.0"))
    lost.write_text(kept.read_text().replace("PANEL_PORT=18787", "PANEL_PORT=8787"))
    config = tmp_path / "config.json"
    config.write_text(json.dumps(_compose(*MOVED)))
    common = ["--to", "v0.3.0", "--config", str(config)]
    assert UPGRADE.main(["compare", str(before), str(kept), *common]) == 0
    assert UPGRADE.main(["compare", str(before), str(lost), *common]) == 1


# ── the rehearsal: the script, with a Docker and a curl that are fakes ───────────────────────

FAKE_DOCKER = r'''#!/usr/bin/env python3
"""Docker, as far as the rehearsal uses it. Every call is a line of $FAKE_STATE/calls."""
import json, os, re, sys
from pathlib import Path

state, args = Path(os.environ["FAKE_STATE"]), sys.argv[1:]
with (state / "calls").open("a") as calls:
    calls.write(json.dumps(args) + "\n")
# FAKE_DROPS="pull=3,build:<image>=1": the first n such calls fail as a dropped connection
drops = dict(one.rsplit("=", 1) for one in os.environ.get("FAKE_DROPS", "").split(",") if one)
for key in (f"{args[0]}:{args[-1]}", args[0]):
    if key in drops:
        count = state / ("dropped-" + key.replace("/", "_").replace(":", "_"))
        dropped = int(count.read_text()) if count.exists() else 0
        if dropped < int(drops[key]):
            count.write_text(str(dropped + 1))
            print("failed to copy: httpReadSeeker: failed open: EOF", file=sys.stderr)
            sys.exit(1)
        break
images = state / "images"
images.mkdir(exist_ok=True)
image = lambda name: images / name.replace("/", "_")

if args[:2] == ["image", "inspect"]:
    if not image(args[-1]).exists():
        sys.exit(1)
    print("sha256:" + args[-1].replace("/", "_"))
elif args[:2] == ["context", "inspect"]:
    print("tcp://127.0.0.1:2375")                  # no socket on this machine to look at
elif args[0] == "pull":
    image(args[-1]).write_text("pulled")
elif args[0] == "build":
    image(args[args.index("-t") + 1]).write_text("built")
elif args[0] == "tag":
    image(args[2]).write_text("tagged")
elif args[0] == "rmi":
    for name in args[1:]:
        image(name).unlink(missing_ok=True)
elif args[0] == "compose":
    rows = dict(line.split("=", 1) for line in Path(".env.compose").read_text().splitlines()
                if "=" in line and not line.startswith("#"))
    ports = [rows["PANEL_PORT"], rows["TEMPORAL_UI_PORT"], rows["TEMPORAL_PORT"]]
    print(json.dumps({"services": {"stack": {"ports": [{"published": p} for p in ports]}}}))
elif args[0] == "run":
    given = dict(arg.split("=", 1) for arg in args if re.match(r"[A-Z_]+=", arg))
    file = Path(next(arg[: -len(":/out")] for arg in args if arg.endswith(":/out"))) / ".env.compose"
    how = os.environ.get("FAKE_UPGRADE", "keeps")
    if "--force" not in args:                      # the previous release's init, on nothing
        file.write_text(
            "# written by init\nBEEVERFORGE_VERSION=unpinned\nBEEVERFORGE_FORGE=github\n"
            f"BEEVERFORGE_WORK_DIR={given['BEEVERFORGE_WORK_DIR']}\nBEEVERFORGE_FORGE_TOKEN=\n"
            "PANEL_PORT=8787\nTEMPORAL_UI_PORT=8080\nTEMPORAL_PORT=7233\n")
    elif how == "fails":
        sys.exit(1)
    else:                                          # the new version's init --force
        text = file.read_text()
        if how == "empties":
            text = re.sub(r"(?m)^BEEVERFORGE_FORGE_TOKEN=.*$", "BEEVERFORGE_FORGE_TOKEN=", text)
        file.write_text(text + "ADDED_BY_THE_NEW_VERSION=1\n")
'''

FAKE_CURL = r'''#!/bin/sh
# curl -fsSL -o <file> <address>: the previous release's assets are this tree's installer.
echo "$4" >> "$FAKE_STATE/curls"
# FAKE_DROPS="curl=2": the first n downloads fail as a dropped connection
n="$(printf '%s\n' "${FAKE_DROPS:-}" | tr ',' '\n' | sed -n 's/^curl=//p')"
if [ -n "$n" ]; then
    dropped="$(cat "$FAKE_STATE/dropped-curl" 2>/dev/null || echo 0)"
    if [ "$dropped" -lt "$n" ]; then
        echo $((dropped + 1)) > "$FAKE_STATE/dropped-curl"
        echo "curl: (56) Recv failure: Connection reset by peer" >&2
        exit 56
    fi
fi
case "$4" in
    */install.sh) cp "$FAKE_INSTALLER" "$3" ;;
    */SHA256SUMS)
        if [ "${FAKE_SUMS:-right}" = right ]; then
            ( cd "$(dirname "$FAKE_INSTALLER")" && sha256sum install.sh ) > "$3"
        else
            echo "0000000000000000000000000000000000000000000000000000000000000000  install.sh" > "$3"
        fi ;;
    *) exit 22 ;;
esac
'''

FAKE_SLEEP = r'''#!/bin/sh
# sleep <seconds>: written down, not waited
echo "$1" >> "$FAKE_STATE/sleeps"
'''

NEW_CLI = "ghcr.io/beeverforge/beeverforge-cli:v9.9.0"
OLD_CLI = "ghcr.io/beeverforge/beeverforge-cli:v9.8.0"


class Rehearsal:
    def __init__(self, tmp: Path):
        self.state, self.scratch, self.home = tmp / "state", tmp / "scratch", tmp / "home"
        fakes = tmp / "bin"
        for directory in (self.state, self.scratch, self.home, fakes):
            directory.mkdir()
        for name, text in (("docker", FAKE_DOCKER), ("curl", FAKE_CURL), ("sleep", FAKE_SLEEP)):
            (fakes / name).write_text(text)
            (fakes / name).chmod(0o755)
        self.env = {
            **{key: value for key, value in os.environ.items()
               if not key.startswith(("BEEVERFORGE_", "OPENFACTORY_", "XDG_"))},
            "PATH": f"{fakes}{os.pathsep}{os.environ['PATH']}", "HOME": str(self.home),
            "TMPDIR": str(self.scratch), "FAKE_STATE": str(self.state),
            "FAKE_INSTALLER": str(INSTALLER),
        }

    def run(self, *arguments: str, **env: str):
        return subprocess.run(["sh", str(REHEARSAL), *arguments], env={**self.env, **env},
                              capture_output=True, text=True, cwd=self.home)

    def upgrade(self, *more: str, **env: str):
        return self.run("--from", "v9.8.0", "--to", "v9.9.0", *more, **env)

    @property
    def calls(self) -> list[list[str]]:
        file = self.state / "calls"
        return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []

    def images(self) -> set[str]:
        return {path.name for path in (self.state / "images").glob("*")}

    def inits(self) -> list[list[str]]:
        return [call for call in self.calls if call[0] == "run" and "init" in call]

    def sleeps(self) -> list[str]:
        file = self.state / "sleeps"
        return file.read_text().split() if file.exists() else []

    def curls(self) -> list[str]:
        file = self.state / "curls"
        return file.read_text().split() if file.exists() else []


@pytest.fixture
def rehearsal(tmp_path) -> Rehearsal:
    return Rehearsal(tmp_path)


def test_the_rehearsal_passes_on_an_upgrade_that_keeps_everything(rehearsal, tmp_path):
    report = tmp_path / "report.md"
    done = rehearsal.upgrade("--report", str(report))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Upgrade rehearsal: passed" in report.read_text()
    assert "from `v9.8.0` to `v9.9.0`" in report.read_text()
    assert "ports Compose publishes: 17233, 18080, 18787" in report.read_text()

    fresh, upgrade = rehearsal.inits()
    # the previous release's CLI wrote the file: its image, its version, and no --force
    assert OLD_CLI in fresh and "--force" not in fresh
    assert "BEEVERFORGE_VERSION=v9.8.0" in fresh
    # the new version's CLI upgraded it: built from THIS tree, under the tag the installer asks for
    built = next(call for call in rehearsal.calls if call[0] == "build")
    assert built[built.index("-f") + 1] == str(ROOT / "docker" / "cli.Dockerfile")
    assert built[-1] == str(ROOT)
    assert ["tag", built[built.index("-t") + 1], NEW_CLI] in rehearsal.calls
    assert NEW_CLI in upgrade and "--force" in upgrade
    assert "BEEVERFORGE_VERSION=v9.9.0" in upgrade and "BEEVERFORGE_INSTALLER=1" in upgrade
    # the unattended answers, so `init` asks nothing
    for answer in ("--forge", "github", "--channel", "panel", "--panel-local"):
        assert answer in fresh and answer in upgrade


def test_the_rehearsal_runs_init_the_way_the_installer_does(rehearsal):
    """Through the installer's own `_cli`, not a copy of it: the mounts and the variables are the
    ones an installation gets, and an upgrade keeps the work directory its file names (#366)."""
    assert rehearsal.upgrade().returncode == 0
    fresh, upgrade = rehearsal.inits()
    for call in (fresh, upgrade):
        mounted = next(arg for arg in call if arg.endswith(":/out"))
        assert f"BEEVERFORGE_HOST_DIR={mounted[: -len(':/out')]}" in call
        assert call[call.index("init"):][:3] == ["init", "--out", "/out/.env.compose"]
        assert "--runtime" in call and "compose" in call
    work = next(arg for arg in fresh if arg.startswith("BEEVERFORGE_WORK_DIR="))
    assert str(rehearsal.scratch) in work
    assert work in upgrade                       # read back from the file, not given again


@pytest.mark.parametrize("how, said", [
    ("empties", "`BEEVERFORGE_FORGE_TOKEN` was `rehearsal-beeverforge-forge-token` and is now empty"),
    ("fails", "did not finish"),
])
def test_the_rehearsal_fails_when_the_upgrade_loses_a_value_or_does_not_finish(rehearsal, how, said):
    done = rehearsal.upgrade(FAKE_UPGRADE=how)
    assert done.returncode != 0
    assert said in done.stdout + done.stderr
    if how == "empties":
        assert "Upgrade rehearsal: FAILED" in done.stdout


@pytest.mark.parametrize("how", ["keeps", "empties", "fails"])
def test_the_rehearsal_leaves_nothing_behind(rehearsal, how):
    rehearsal.upgrade(FAKE_UPGRADE=how)
    assert list(rehearsal.scratch.iterdir()) == []
    assert rehearsal.images() == {OLD_CLI.replace("/", "_")}       # what it pulled, nothing it made
    assert not (rehearsal.home / ".local").exists()                # no work directory in $HOME


def test_a_cli_that_is_given_is_used_and_is_not_removed(rehearsal):
    (rehearsal.state / "images").mkdir()
    (rehearsal.state / "images" / "registry_cli@sha256:abc").write_text("pulled")
    done = rehearsal.upgrade("--cli-image", "registry/cli@sha256:abc")
    assert done.returncode == 0, done.stdout + done.stderr
    assert not [call for call in rehearsal.calls if call[0] == "build"]
    assert ["tag", "registry/cli@sha256:abc", NEW_CLI] in rehearsal.calls
    assert "registry_cli@sha256:abc" in rehearsal.images()
    assert NEW_CLI.replace("/", "_") not in rehearsal.images()


def test_a_version_that_looks_published_is_not_rehearsed_and_its_image_is_kept(rehearsal):
    (rehearsal.state / "images").mkdir()
    (rehearsal.state / "images" / NEW_CLI.replace("/", "_")).write_text("a release's")
    done = rehearsal.upgrade()
    assert done.returncode == 1 and "looks published" in done.stderr
    assert rehearsal.images() == {NEW_CLI.replace("/", "_")}
    assert rehearsal.inits() == []


def test_an_installer_that_does_not_match_its_release_is_not_run(rehearsal):
    done = rehearsal.upgrade(FAKE_SUMS="wrong")
    assert done.returncode == 1 and "does not match its release's SHA256SUMS" in done.stderr
    assert rehearsal.inits() == []


def test_an_installer_without_a_function_the_rehearsal_calls_is_named_and_not_run(rehearsal, tmp_path):
    """The previous release's installer is run as it was published. When a function the rehearsal
    calls has another name there, the rehearsal says which one and in which release, and does
    not go on with half of what an installer does."""
    older = tmp_path / "older" / "install.sh"
    older.parent.mkdir()
    older.write_text(INSTALLER.read_text().replace("run_init", "run_the_init"))
    done = rehearsal.upgrade(FAKE_INSTALLER=str(older))
    assert done.returncode == 1
    assert "has no function `run_init`" in done.stderr and "v9.8.0" in done.stderr
    assert rehearsal.inits() == []


@pytest.mark.parametrize("arguments, said", [
    ((), "--from takes a release tag"),
    (("--from", "v9.8.0"), "--to takes the version to be tagged"),
    (("--from", "9.8.0", "--to", "v9.9.0"), "--from takes a release tag"),
    (("--from", "v9.9.0", "--to", "v9.9.0"), "rehearsed from the release before it"),
    (("--from", "v9.8.0", "--to", "v9.9.0", "--start"), "unknown option"),
])
def test_the_rehearsal_refuses_what_it_cannot_rehearse(rehearsal, arguments, said):
    done = rehearsal.run(*arguments)
    assert done.returncode == 1 and said in done.stderr
    assert rehearsal.calls == []


# ── what the network drops is tried again, and what the rehearsal checks is not (#894) ─────────

DOWNLOADS = [
    # what the network dropped, what the rehearsal says when it drops it every time
    ("pull", "could not pull the CLI of v9.8.0"),
    ("curl", "could not download install.sh of v9.8.0 from its release page"),
    ("build", "could not build the CLI from"),
]


@pytest.mark.parametrize("dropped, said", DOWNLOADS, ids=[d[0] for d in DOWNLOADS])
def test_a_download_the_network_drops_three_times_passes_on_its_fourth_try(
        rehearsal, dropped, said):
    """ghcr.io answered `EOF` half way through the previous CLI on 2026-12-02 (run
    46921282503), and the release stopped with its version pull request merged."""
    done = rehearsal.upgrade(FAKE_DROPS=f"{dropped}=3")
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stderr.count("trying again in") == 3
    assert rehearsal.sleeps() == ["15", "30", "60"]


@pytest.mark.parametrize("dropped, said", DOWNLOADS, ids=[d[0] for d in DOWNLOADS])
def test_a_download_the_network_drops_four_times_stops_the_rehearsal_and_says_how_often(
        rehearsal, dropped, said):
    done = rehearsal.upgrade(FAKE_DROPS=f"{dropped}=4")
    assert done.returncode == 1
    assert said in done.stderr and "in 4 tries" in done.stderr
    assert rehearsal.sleeps() == ["15", "30", "60"]
    assert [call for call in rehearsal.calls if call[0] == "run" and "--force" in call] == []


def test_a_cli_that_is_given_is_pulled_again_when_the_network_drops_it(rehearsal):
    done = rehearsal.upgrade("--cli-image", "registry/cli@sha256:abc",
                             FAKE_DROPS="pull:registry/cli@sha256:abc=2")
    assert done.returncode == 0, done.stdout + done.stderr
    assert [call for call in rehearsal.calls if call[:1] == ["pull"]
            and call[-1] == "registry/cli@sha256:abc"] == [["pull", "--quiet",
                                                             "registry/cli@sha256:abc"]] * 3
    assert rehearsal.sleeps() == ["15", "30"]


def test_a_check_that_fails_is_not_tried_again(rehearsal, tmp_path):
    """A check that fails is an answer, not a dropped connection."""
    done = rehearsal.upgrade(FAKE_SUMS="wrong")
    assert done.returncode == 1 and "does not match" in done.stderr
    assert len(rehearsal.curls()) == 2 and rehearsal.sleeps() == []

    (tmp_path / "again").mkdir()
    again = Rehearsal(tmp_path / "again")
    done = again.upgrade(FAKE_UPGRADE="fails")
    assert done.returncode != 0
    assert len([call for call in again.inits() if "--force" in call]) == 1
    assert again.sleeps() == []

    (tmp_path / "lost").mkdir()
    lost = Rehearsal(tmp_path / "lost")
    done = lost.upgrade(FAKE_UPGRADE="empties")
    assert done.returncode != 0 and lost.sleeps() == []


def test_the_installer_still_ends_the_way_the_rehearsal_reads_it():
    """The rehearsal reads `install.sh` without its last line, which then defines everything and
    runs nothing, and calls the installer's own functions. Both halves of that are the
    installer's to keep."""
    installer = INSTALLER.read_text()
    assert installer.rstrip("\n").splitlines()[-1] == 'main "$@"'
    script = REHEARSAL.read_text()
    inside = script.split('eval "$(sed \'$d\' "$rehearsal_installer")"')[1].split("\n    )\n")[0]
    called = re.findall(r"^        ([a-z_][a-z_0-9]*)$", inside, re.MULTILINE)
    assert called == ["resolve_the_docker_socket", "resolve_the_work_directory",
                      "resolve_the_socket_group_a_container_sees", "run_init"]
    for function in [*called, "_cli", "in_the_cli_asking_questions"]:
        assert re.search(rf"^{function}\(\) *\{{", installer, re.MULTILINE), function
    for variable in re.findall(r"^        ([A-Z_]+)=", inside, re.MULTILINE):
        assert re.search(rf"\$\{{?{variable}\b", installer), variable


# ── what only the workflow can show ──────────────────────────────────────────────────────────
#
# These read a workflow because no script can answer them, and each says why in its docstring:
#   - who sees the App's key is a property of the YAML (jobs, environments, secrets), which the
#     script never sees;
#   - a wrapper that gives the script a command or an option it lacks fails only when the night
#     runs, and a command no wrapper runs is code production never runs;
#   - the names the script reads back from GitHub (the cron line, the plan job and step, the tag
#     job, the variable, the other workflows' checks) are the workflows' to give: a drift there
#     passes every script test and breaks the night (#906, #1136).
# Each reads the parsed YAML, never its comments. Everything else is asserted on the script,
# with `gh` and the clock injected.


def _steps(job: dict) -> list[dict]:
    return job["steps"]


def _text(thing) -> str:
    return yaml.safe_dump(thing, width=10000)


def _step(job: dict, step_id: str) -> dict:
    return next(step for step in _steps(job) if step.get("id") == step_id)


def _runs() -> list[str]:
    """Every `run:` the release's workflows hold, parsed: a comment naming a command runs nothing."""
    return [step["run"] for path in (WORKFLOW, ON_A_PULL_REQUEST, REVIEW,
                                     WORKFLOWS / "release-note.yml")
            for job in _workflow(path)["jobs"].values() for step in job["steps"] if "run" in step]


def test_only_the_jobs_that_write_as_the_app_can_read_its_key():
    """Kept as a YAML read: the App-key exposure is the workflow's own, no script can show it."""
    workflow = _workflow()
    assert workflow["permissions"] == {}
    for name, job in workflow["jobs"].items():
        writes_as_the_app = name in AS_THE_APP
        assert (job.get("environment") == "release") is writes_as_the_app, name
        assert ("environment" in job) is (writes_as_the_app or name == "go"), name
        assert ("RELEASE_APP_PRIVATE_KEY" in _text(job)) is writes_as_the_app, name
        assert ("secrets." in _text(job)) is writes_as_the_app, name
        # the workflow's own token never writes to the repository, and reads issues at most
        assert job["permissions"].get("contents", "read") == "read", name
        assert set(job["permissions"]) <= {"contents", "actions", "issues", "pull-requests"}, name
        assert job["permissions"].get("pull-requests", "read") == "read", name
        # The hotfix dispatch, the retry of failed main CI jobs and the long journey's start (#35)
        # need Actions write.
        assert (job["permissions"].get("actions") == "write") is (
            name in {"merge", "plan", "long_journey"}), name
        for step in _steps(job):
            if writes_as_the_app and str(step.get("uses", "")).startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] is False, name


#: The jobs that can read the App's key, which write as the App.
AS_THE_APP = ("version", "tag", "after")


def test_each_job_that_holds_the_key_asks_whose_go_its_attempt_has_before_its_first_token():
    """Kept as a YAML read: which jobs a re-run reaches and what it reuses are GitHub's (#969), so
    the order of the steps and where the attempt comes from are the workflow's to keep. FROM THE
    JOB `plan` ALONE: run again by itself, the job `go` passes on the reused answer."""
    jobs = _workflow()["jobs"]
    assert jobs["plan"]["outputs"]["attempt"] == "${{ steps.go.outputs.attempt }}"
    holding = [name for name, job in jobs.items() if "RELEASE_APP_PRIVATE_KEY" in _text(job)]
    assert holding == list(AS_THE_APP)
    for name in holding:
        job, steps = jobs[name], _steps(jobs[name])
        ids = [step.get("id") for step in steps]
        at = ids.index("rerun")
        # only the checkout that brings the script comes before it: no token, and nothing written
        assert [str(step.get("uses", "")).split("@")[0] for step in steps[:at]] == [
            "actions/checkout"], name
        assert set(steps[at]) == {"id", "name", "env", "run"}, f"{name}: it runs, and it stops"
        assert steps[at]["env"] == {"GH_TOKEN": "${{ github.token }}",
                                    "GIVEN": "${{ needs.plan.outputs.attempt }}"}, name
        assert "plan" in job["needs"], name
        # and why it stopped is written in the tracking issue
        assert steps[-1]["env"]["STOPPED"].startswith("${{ steps.rerun.outputs.stopped || "), name


@pytest.mark.parametrize("name", AS_THE_APP)
@pytest.mark.parametrize("attempt, actor, given, code", [
    ("1", "maintainer", "1", 0), ("2", "admin", "1", 0), ("2", "maintainer", "1", 1),
    ("2", "a-stranger", "1", 1), ("2", "admin", "", 1)])
def test_the_step_of_each_job_goes_on_or_stops_as_the_runner_runs_it(
        tmp_path, name, attempt, actor, given, code):
    job = _workflow()["jobs"][name]
    bin_, _ = _a_fake_gh(tmp_path, {"repos/o/r/collaborators/admin/permission": {
        "permission": "admin", "role_name": "admin"}})
    values = {"github.token": "a-token", "needs.plan.outputs.attempt": given,
              **{f"needs.plan.outputs.{one}": "x" for one in ("kind", "version", "issue", "tag")},
              "needs.version.outputs.sha": "x"}
    ended, said = _execute(job, _step(job, "rerun"), values, tmp_path, bin_, more={
        "GITHUB_RUN_ATTEMPT": attempt, "GITHUB_TRIGGERING_ACTOR": actor,
        "PYTHONPATH": str(_no_waiting(tmp_path))})
    assert ended == code, said
    assert ("stopped" in _outputs_of(tmp_path)) is bool(code)


def _no_waiting(tmp_path: Path) -> Path:
    """A directory whose `sitecustomize` makes every wait between two tries of a read none."""
    where = tmp_path / "no-waiting"
    where.mkdir()
    (where / "sitecustomize.py").write_text("import time\ntime.sleep = lambda seconds: None\n")
    return where


def _usage(*command: str) -> str:
    return subprocess.run([sys.executable, str(SCRIPT), *command, "--help"], capture_output=True,
                          text=True, check=True).stdout


def _given() -> dict[str, set[str]]:
    """Each command the workflows give the script, with every option they give it."""
    given: dict[str, set[str]] = {}
    for run in _runs():
        for command, words in re.findall(r"scripts/nightly_release\.py ([a-z-]+)([^|)\n]*)", run):
            given.setdefault(command, set()).update(re.findall(r"(?<!\S)(--[a-z][a-z-]*)", words))
    return given


#: #883: the one `if` that runs a job after a `go` that did not pass. `always()` is needed, as a
#: `go` whose wait was cancelled is no failure; and it is behind the plan's tracking issue, which
#: only a `plan` that ran makes, so a skipped `plan` is never run past (review of 9c1e9c7).
REFUSED_IF = ("always() && needs.plan.outputs.issue != '' && "
              "(needs.go.result == 'failure' || needs.go.result == 'cancelled')")


def test_a_go_that_did_not_pass_has_a_job_of_its_own_that_writes_to_the_issue_and_only_that():
    """#883: `version` is skipped when `go` fails, and `not-started` needs only `plan`: the issue
    `plan` opened would stay open and empty."""
    refused = _workflow()["jobs"]["refused"]
    assert refused["needs"] == ["plan", "go"] and refused["if"] == REFUSED_IF
    assert refused["permissions"] == {"issues": "write"}
    assert "environment" not in refused and "secrets." not in _text(refused)
    assert [step for step in _steps(refused) if "uses" in step] == []
    assert refused["env"] == {"GH_TOKEN": "${{ github.token }}",
                              "ISSUE": "${{ needs.plan.outputs.issue }}",
                              "VERSION": "${{ needs.plan.outputs.version }}",
                              "STARTED": "${{ needs.plan.outputs.started }}",
                              "GO": "${{ needs.go.result }}"}


def test_a_night_whose_script_cannot_run_still_says_the_plan_job_failed(tmp_path):
    """#906, review of 40c95e0: `not-started` runs the script the plan job may just have failed
    on; a script that cannot run must not make the night fail in silence."""
    job = _workflow()["jobs"]["not-started"]
    step = _steps(job)[-1]
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    (checkout / "scripts" / "nightly_release.py").write_text("import a_module_a_merge_lost\n")
    bin_, log = _a_fake_gh(tmp_path, {})
    code, said = _execute(job, step, {"github.token": "a-token", "needs.plan.outputs.kind": "",
                                      "needs.plan.outputs.stopped": ""}, tmp_path, bin_,
                          cwd=checkout)
    assert code == 0, said
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert calls[0][:2] == ["issue", "list"]
    (create,) = [call for call in calls if call[:2] == ["issue", "create"]]
    assert create[create.index("--title") + 1] == NIGHT.NOT_STARTED
    body = (tmp_path / "not-started.md").read_text()
    assert "The plan job failed before it could say why: its log does." in body
    assert "https://github.com/o/r/actions/runs/1" in body


def test_each_job_writes_its_result_on_the_commit_and_with_the_token_it_should():
    """Kept as a YAML read: a step's `if`, a checkout's ref, the order of steps and where a token
    is made are the workflow's; no script runs them."""
    jobs = _workflow()["jobs"]
    for name in ("version", "rehearse", "tag", "after"):        # a failure is written down too
        last = _steps(jobs[name])[-1]
        assert last["if"] == "always()" and "gh issue comment" in last["run"], name
    assert _steps(jobs["rehearse"])[0]["with"]["ref"] == "${{ needs.version.outputs.sha }}"
    ids = [step.get("id") for step in _steps(jobs["version"])]
    assert ids.index("still") < ids.index("app") < ids.index("first")   # no go, no token
    for name in ("version", "tag", "after"):           # an hour's token, made just before its use
        steps = _steps(jobs[name])
        for index, step in enumerate(steps):
            if str(step.get("uses", "")).startswith("actions/create-github-app-token@"):
                assert step["with"] == {"app-id": "${{ vars.RELEASE_APP_ID }}",
                                        "private-key": "${{ secrets.RELEASE_APP_PRIVATE_KEY }}"}
                assert f"steps.{step['id']}.outputs.token" in _text(steps[index + 1]), name


def _the_refused_job_runs(tmp_path: Path, go: str) -> tuple[list[list[str]], str]:
    """The job `refused` of a run whose `go` ended as `go`, step by step against a fake `gh`: the
    calls it made, and the comment it wrote."""
    job = _workflow()["jobs"]["refused"]
    bin_, log = _a_fake_gh(tmp_path, {})
    values = {"github.token": "a-token", "needs.plan.outputs.issue": "12",
              "needs.plan.outputs.version": "0.3.1", "needs.go.result": go,
              "needs.plan.outputs.started": "by hand, by someone"}
    for step in _steps(job):
        assert "if" not in step, step
        code, said = _execute(job, step, values, tmp_path, bin_)
        assert code == 0, said
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    comment = tmp_path / "comment.md"
    return calls, comment.read_text() if comment.exists() else ""


@pytest.mark.parametrize("go, said", [
    ("failure", "a release manager refused it, nobody answered before its wait ran out, or its "
                "job could not start: the run's page says which"),
    ("cancelled", "the run was cancelled while it waited for its go"),
])
def test_a_go_that_is_refused_or_times_out_says_so_in_the_issue_and_closes_it(tmp_path, go, said):
    calls, comment = _the_refused_job_runs(tmp_path, go)
    assert calls == [
        ["issue", "comment", "12", "--repo", "o/r", "--body-file", str(tmp_path / "comment.md")],
        ["issue", "close", "12", "--repo", "o/r", "--reason", "not planned"]]
    assert comment.startswith("**Release 0.3.1 did not get its go, and nothing was tagged:** ")
    assert said in comment and "by hand, by someone" in comment
    # the remedy: a re-run of the failed jobs alone goes on only when an admin starts it (#969)
    assert ("To release, start the release again, or re-run all of this run's jobs: that asks for "
            "the go again. An admin can re-run its failed jobs alone: that asks for the go again "
            "too, and reopens this issue once it is given") in comment
    assert "https://github.com/o/r/actions/runs/1" in comment


def test_a_go_that_passed_says_a_re_run_of_failed_jobs_inherits_it(tmp_path):
    """#883: "Re-run failed jobs" runs neither `plan` nor `go` again: the go a re-run tags with
    is this one, and the log of the job that gave it says so."""
    job = _workflow()["jobs"]["go"]
    bin_, _ = _a_fake_gh(tmp_path, {})
    (step,) = _steps(job)
    code, said = _execute(job, step, {"needs.plan.outputs.started": "by hand, by someone"},
                          tmp_path, bin_)
    assert code == 0, said
    assert "Started by hand, by someone." in said
    assert ("\"Re-run failed jobs\" inherits this go: it runs neither the plan nor this job again, "
            "and tags the commit that already merged only once the rehearsal passed on it.") in said
    assert ("That is for an admin's re-run alone (#969). Started by anybody else, it stops before "
            "the release App writes anything: re-run all jobs, which asks for the go again.") in said


def _the_reopen_step_runs(tmp_path: Path, state: str) -> list[list[str]]:
    job = _workflow()["jobs"]["version"]
    ids = [one.get("id") for one in _steps(job)]
    # review: after `still`, so a late re-run of a night another run released stops first
    assert ids.index("still") < ids.index("reopen") < ids.index("app")
    step = _steps(job)[ids.index("reopen")]
    assert step["if"] == "github.run_attempt != '1'"
    bin_, log = _a_fake_gh(tmp_path, {"issue view 12": state})
    code, said = _execute(job, step, {"github.token": "a-token", "needs.plan.outputs.issue": "12",
                                      "needs.plan.outputs.version": "0.3.1",
                                      "needs.plan.outputs.kind": "nightly"}, tmp_path, bin_)
    assert code == 0, said
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_a_re_run_given_its_go_after_a_refusal_reopens_the_tracking_issue(tmp_path):
    """#883, review: `refused` closed the issue; a re-run of the failed jobs asks for the go again,
    and once given, the release goes on and writes in the issue, which is open again."""
    calls = _the_reopen_step_runs(tmp_path, "CLOSED")
    assert calls[0][:3] == ["issue", "view", "12"]
    assert calls[1:] == [
        ["issue", "reopen", "12", "--repo", "o/r", "--comment",
         "**This run's failed jobs were re-run, and the release got its go:** it goes on, and "
         "this issue is open again. https://github.com/o/r/actions/runs/1"]]


def test_a_re_run_whose_issue_is_open_writes_nothing_before_its_steps(tmp_path):
    calls = _the_reopen_step_runs(tmp_path, "OPEN")
    assert [call[:2] for call in calls] == [["issue", "view"]]


def test_every_command_the_workflows_give_the_script_is_one_it_has():
    """Kept as a YAML read: a command the script lacks fails only at 02:00, and one no workflow
    runs is code production never runs (`declare` and `merged` are the release manager's, by
    hand)."""
    has = set(re.search(r"\{([a-z,-]+)\}", _usage()).group(1).split(","))
    given = set(_given())
    assert given == has - {"declare", "merged"}, "a command no workflow runs, or one the script lacks"


def test_every_option_the_workflows_give_a_command_is_one_it_has_and_the_other_way():
    """Kept as a YAML read: argparse refuses an option it lacks only when the step runs, and an
    option no workflow gives (a merge's number, `--started`, `--run`) is a wire cut."""
    for command, options in _given().items():
        usage = _usage(command).split("\n\n")[0]                # the usage line, not the help
        has = set(re.findall(r"--[a-z][a-z-]*", usage)) - {"--help"}
        assert options == has, f"`{command}`: lacks {options - has}, never given {has - options}"


def test_the_workflow_starts_at_the_hours_the_script_knows():
    """Kept as a YAML read: `due` stops a cron line it does not know, so a drift stops every run."""
    lines = [entry["cron"] for entry in _on(_workflow())["schedule"]]
    assert sorted(lines) == sorted(NIGHT.CRONS)


def test_the_jobs_and_the_step_due_reads_back_are_named_as_the_script_names_them():
    """Kept as a YAML read: `went_past` finds runs by these names; renamed, every scheduled run
    is due and the night is released twice (#906), or a hotfix that tagged never takes it."""
    jobs = _workflow()["jobs"]
    assert (jobs["plan"]["name"], _step(jobs["plan"], "plan")["name"]) == (
        NIGHT.PLAN_JOB, NIGHT.PLAN_STEP)
    assert jobs["tag"]["name"] == NIGHT.TAG_JOB


def test_every_step_that_asks_about_the_night_s_trigger_is_given_the_variable():
    """Kept as a YAML read: a step not given it takes the trigger's run for a person's (#1136)."""
    plan = _workflow()["jobs"]["plan"]
    assert plan["env"][NIGHT.TRIGGER] == f"${{{{ vars.{NIGHT.TRIGGER} }}}}"
    for name in ("kind", "due", "go"):
        run = _step(plan, name)["run"]
        assert (f'nightly_release.py {name} --event "$GITHUB_EVENT_NAME" --attempt '
                f'"$GITHUB_RUN_ATTEMPT" --actor "$GITHUB_TRIGGERING_ACTOR"') in run, name
        assert f'--trigger "${NIGHT.TRIGGER}"' in run, name


def test_every_step_that_plans_can_ask_github_whether_releases_are_frozen():
    """#1676: `gh` answers nothing without a token, and a plan that cannot ask stops the night."""
    planning = [(job, step) for job in _workflow()["jobs"].values() for step in job["steps"]
                if "nightly_release.py plan " in step.get("run", "")]
    assert len(planning) == 2                            # the plan, and again at the go
    for job, step in planning:
        assert "GH_TOKEN" in {**job.get("env", {}), **step.get("env", {})}, step["name"]


def test_what_a_run_releases_is_read_from_the_step_kind_never_from_the_inputs():
    """Kept as a YAML read: the night's trigger's run is `nightly` whatever its inputs say, and an
    input read past the step `kind` would plan, or wait for a go, as they say (#1136)."""
    workflow = _workflow()
    assert _step(workflow["jobs"]["plan"], "kind")["env"] == {
        "INPUT_KIND": "${{ inputs.kind }}", "INPUT_MERGE": "${{ inputs.merge }}"}
    assert _text(workflow).count("inputs.kind") == _text(workflow).count("inputs.merge") == 1


def test_every_variable_a_step_sets_is_one_its_run_reads():
    """Kept as a YAML read: a variable set and never passed is a wire cut, which no script test
    sees (`GH_TOKEN` is read by `gh` itself)."""
    for name, job in _workflow()["jobs"].items():
        for step in _steps(job):
            for variable in set(step.get("env", {})) - {"GH_TOKEN"}:
                assert re.search(rf"\$\{{?{variable}\b", step.get("run", "")), (name, variable)


def test_the_order_the_go_and_one_release_at_a_time_are_the_workflow_s_own():
    """Kept as a YAML read: GitHub, not the script, runs the jobs in order, holds a release for a
    release manager's go and keeps one release at a time; no script test can see any of it."""
    workflow = _workflow()
    jobs = workflow["jobs"]
    # a release stopped between its version pull request and its tag needs a person; the run a
    # merge makes is in a group of its own, or it would replace a release waiting in this one
    assert workflow["concurrency"] == {
        "group": "${{ github.event_name == 'push' && "
                 "format('nightly-release-merge-{0}', github.sha) || "
                 "'nightly-release' }}",
        "cancel-in-progress": False}
    assert workflow["defaults"] == {"run": {"shell": "bash"}}   # pipefail: `cmd | tee` fails too
    needs = {name: {job["needs"]} if isinstance(job.get("needs"), str) else set(job.get("needs", ()))
             for name, job in jobs.items()}
    assert needs == {"merge": set(), "plan": set(), "go": {"plan"}, "refused": {"plan", "go"},
                     "version": {"plan", "go"}, "rehearse": {"plan", "version"},
                     "long_journey": {"plan", "version", "rehearse"},
                     "tag": {"plan", "version", "rehearse", "long_journey"},
                     "after": {"plan", "version", "tag"},
                     "not-started": {"plan"}}
    # only the word `release` goes through without a wait: a missing or misspelt answer waits
    assert jobs["go"]["environment"] == (
        "${{ needs.plan.outputs.go == 'release' && 'release' || 'release-by-hand' }}")
    # no job runs past a plan that was skipped: `always()` would, `failure()` needs one that failed
    assert jobs["not-started"]["if"] == "failure()"
    for name, job in jobs.items():           # #883: `refused` alone, behind the plan's issue
        assert name == "refused" and job["if"] == REFUSED_IF or not re.search(
            r"always\(\)|cancelled\(\)", str(job.get("if", ""))), name
    assert not [name for name in ("rehearse", "tag", "after") if "if" in jobs[name]]


def test_the_run_a_merge_makes_reads_main_and_reaches_nothing_but_the_hotfix_s_start():
    """Kept as a YAML read: the run a merge makes runs with this repository's token, so the event,
    the code it checks out, what reaches its shell and what its token may do are the workflow's to
    say (#982). A MERGE INTO `main` IS A PUSH TO `main` (#1207): GitHub blocks
    `pull_request_target` in a public repository, and every run of it ended in `startup_failure`."""
    workflow = _workflow()
    jobs = workflow["jobs"]
    assert "pull_request_target" not in _on(workflow)
    assert _on(workflow)["push"] == {"branches": ["main"]}
    assert jobs["merge"]["if"] == (
        "github.repository == 'BeeverForge/beeverforge-oss' && "
        "github.event_name == 'push' && vars.HOTFIX_LABEL != ''")
    assert jobs["plan"]["if"] == ("github.repository == 'BeeverForge/beeverforge-oss' && "
                                  "github.event_name != 'push'")
    assert _steps(jobs["merge"])[0]["with"] == {"ref": "main", "persist-credentials": False}
    assert "github.event.pull_request" not in _text(jobs["merge"])
    # the pull request is the one whose merge made the pushed commit, asked of the API by it
    assert jobs["merge"]["env"]["COMMIT"] == "${{ github.sha }}" and "PULL" not in jobs["merge"]["env"]
    assert '--commit "$COMMIT"' in _steps(jobs["merge"])[-1]["run"]
    # no text of the pull request is put into a script, and its token starts a workflow, no more
    assert not [step for step in _steps(jobs["merge"]) if "${{" in step.get("run", "")]
    assert jobs["merge"]["permissions"] == {"contents": "read", "pull-requests": "read",
                                            "issues": "read", "actions": "write"}
    assert "environment" not in jobs["merge"] and "secrets." not in _text(jobs["merge"])
    # the issue the first check found travels with the dispatch, to the check again
    issue = _on(workflow)["workflow_dispatch"]["inputs"]["issue"]
    assert issue["type"] == "string" and issue["default"] == ""


def test_a_missed_night_and_a_run_stopped_at_due_are_written_down():
    """Kept as a YAML read: whether a step runs and which stop the job reports are GitHub's
    expressions, which no script evaluates (#906: a night lost in silence; #1136)."""
    plan = _workflow()["jobs"]["plan"]
    assert _step(plan, "missed")["if"] == "steps.due.outputs.missed != ''"
    assert re.findall(r"steps\.([a-z-]+)\.outputs\.stopped", plan["outputs"]["stopped"]) == [
        "kind", "due", "merge", "plan", "told", "ci", "go"]


def test_the_second_try_runs_only_when_main_moved_and_the_tag_is_pushed_as_the_app():
    """Kept as a YAML read: a step's condition and its token are the workflow's, and a tag pushed
    with the workflow's own token starts no `release.yml`."""
    jobs = _workflow()["jobs"]
    assert _step(jobs["version"], "second")["if"] == "steps.first.outputs.moved == 'true'"
    push = next(step for step in _steps(jobs["tag"]) if "nightly_release.py push" in step.get("run", ""))
    assert push["env"]["GH_TOKEN"] == "${{ steps.app.outputs.token }}"


def test_every_path_that_starts_a_rehearsal_on_a_pull_request_is_one_this_tree_has():
    """Kept as a YAML read: a path filter naming a file that moved rehearses nothing, silently."""
    for path in _on(_workflow(ON_A_PULL_REQUEST))["pull_request"]["paths"]:
        assert list(ROOT.glob(path)), f"{path} matches nothing in this repository"


# ── a merged fix carrying a chosen label starts a hotfix run (#982) ──────────────────────────────


MERGED_AT = "2027-01-15T10:00:00Z"
BEFORE, AFTER = "2027-01-15T09:00:00Z", "2027-01-15T10:00:05Z"


def _labels(labels) -> dict:
    """A pull request's or an issue's labels, and the events that put them on or took them off:
    `(name, login)` or `(name, login, when)`, oldest first, before the merge unless `when` says;
    a name `-x` takes `x` off. A login of None is an actor GitHub no longer knows."""
    events, on = [], []
    for name, login, *when in labels:
        off = name.startswith("-")
        name = name.lstrip("-")
        events.append({"__typename": "UnlabeledEvent" if off else "LabeledEvent",
                       "label": {"name": name}, "createdAt": when[0] if when else BEFORE,
                       "actor": {"login": login} if login else None})
        on = [one for one in on if one != name] if off else [*on, name]
    return {"labels": {"nodes": [{"name": name} for name in on]},
            "timelineItems": {"nodes": events}}


def _pull(labels=(), closes=(), merged=True, base="main") -> dict:
    """GraphQL's answer about pull request #7. `closes` is the issues GitHub links it to as
    closing, a number for this repository's and `(number, "owner/name")` for another's."""
    linked = [{"number": n, "repository": {"nameWithOwner": "o/r"}} if isinstance(n, int)
              else {"number": n[0], "repository": {"nameWithOwner": n[1]}} for n in closes]
    return {"data": {"repository": {"pullRequest": {
        "merged": merged, "mergedAt": MERGED_AT if merged else None, "baseRefName": base,
        **_labels(labels),
        "closingIssuesReferences": {"nodes": linked}}}}}


def _issue(labels=(), closer: int | None = 7, state: str = "CLOSED") -> dict:
    """GraphQL's answer about an issue: its labels, and the pull request that closed it last."""
    node = {"state": state, **_labels(labels)}
    if closer is not None:
        node["timelineItems"]["nodes"].append(
            {"__typename": "ClosedEvent", "closer": {"__typename": "PullRequest", "number": closer}})
    return {"data": {"repository": {"issue": node}}}


ROLES = {"rm": "triage", "maintainer": "maintain", "author": "read"}


def _key(argv: list[str]) -> str:
    """What a `gh` call asks, as the fakes look it up: `graphql pull 7`, `graphql issue 4`, or the
    path of a REST read."""
    if argv[1:3] == ["api", "graphql"]:
        query = next(word[len("query="):] for word in argv if word.startswith("query="))
        number = next(word[len("number="):] for word in argv if word.startswith("number="))
        return f"graphql {'pull' if 'pullRequest(' in query else 'issue'} {number}"
    return argv[2]


def _role(login: str) -> dict:
    return {"permission": "read" if ROLES[login] in ("read", "triage") else ROLES[login],
            "role_name": ROLES[login]}


class Graph:
    """GitHub, for the questions `labelled` asks, in process. Every call is kept."""

    def __init__(self, answers: dict):
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, command: list[str]) -> str:
        assert command[:2] == ["gh", "api"], command
        key = _key(command)
        self.calls.append(key)
        login = re.fullmatch(r"repos/o/r/collaborators/([^/]+)/permission", key)
        if login and login.group(1) in ROLES:
            return json.dumps(_role(login.group(1)))
        if key in self.answers:
            return json.dumps(self.answers[key])
        raise NIGHT.Stop("`gh api` failed: HTTP 404")


def _labelled(answers: dict, label: str = "hotfix", issues=None) -> tuple[str, int | None]:
    return NIGHT.labelled(label, 7, repo="o/r", run=Graph(answers), issues=issues)


def test_with_no_label_set_a_merge_starts_nothing_and_asks_nothing():
    asked = Graph({"graphql pull 7": _pull(labels=[("hotfix", "rm")])})
    assert NIGHT.labelled("", 7, repo="o/r", run=asked) == ("", None)
    assert NIGHT.labelled("  ", 7, repo="o/r", run=asked) == ("", None)
    assert asked.calls == []


def test_a_merged_pull_request_carrying_the_label_starts_a_run_and_says_which():
    said, issue = _labelled({"graphql pull 7": _pull(labels=[("bug", "author"), ("Hotfix", "rm")])})
    assert "#7" in said and "`hotfix`" in said and "pull request" in said and issue is None


def test_a_pull_request_without_the_label_starts_nothing():
    assert _labelled({"graphql pull 7": _pull(labels=[("bug", "rm")], closes=[3]),
                      "graphql issue 3": _issue(labels=[("bug", "rm")])}) == ("", None)


def test_a_pull_request_closing_an_issue_that_carries_the_label_starts_a_run():
    said, issue = _labelled({"graphql pull 7": _pull(closes=[3, 4]),
                             "graphql issue 3": _issue(labels=[("bug", "rm")]),
                             "graphql issue 4": _issue(labels=[("HOTFIX", "maintainer")])})
    assert issue == 4 and "#7" in said and "#4" in said and "`hotfix`" in said and "#3" not in said


def test_a_pull_request_not_merged_or_not_into_main_starts_nothing():
    assert _labelled({"graphql pull 7": _pull(labels=[("hotfix", "rm")], merged=False)})[0] == ""
    assert _labelled({"graphql pull 7": _pull(labels=[("hotfix", "rm")], base="release/0.2")})[0] == ""


def test_what_cannot_be_read_stops_by_name_and_is_never_read_as_no_label():
    """Review of 9c1e9c7: a read GitHub did not answer is not an answer. The merge's run goes red
    and says why, and the dispatched run names that cause, not a missing label."""
    with pytest.raises(NIGHT.Stop, match="issue #9 could not be read") as stopped:
        _labelled({"graphql pull 7": _pull(closes=[9])})
    assert "`kind: patch`" in str(stopped.value)
    with pytest.raises(NIGHT.Stop, match="pull request #7 could not be read"):
        _labelled({})


def test_a_role_that_cannot_be_read_stops_by_name_and_an_unknown_login_is_nobody(monkeypatch):
    """Review of c21ba6f: a permission read that failed every try is not "not a triager". A login
    GitHub no longer knows (404) is nobody, and the label it put on is no request."""
    answers = {"graphql pull 7": _pull(labels=[("hotfix", "rm")])}

    class Dropping(Graph):
        def __call__(self, command):
            if "/collaborators/" in command[2]:
                raise NIGHT.Stop("`gh api repos/o/r/collaborators/rm/permission` failed in 4 tries: "
                                 "HTTP 502: Bad Gateway")
            return super().__call__(command)

    with pytest.raises(NIGHT.Stop) as stopped:
        NIGHT.labelled("hotfix", 7, repo="o/r", run=Dropping(answers))
    said = str(stopped.value)
    assert "role of rm could not be read" in said and "502" in said and "`kind: patch`" in said
    gone = {"graphql pull 7": _pull(labels=[("hotfix", "stranger")])}       # 404: nobody
    assert NIGHT.labelled("hotfix", 7, repo="o/r", run=Graph(gone)) == ("", None)


def test_a_command_that_stops_says_why_in_the_run_s_summary_too(monkeypatch, tmp_path):
    """Review of c21ba6f: a red run of the merge's job, which writes no issue, says why where
    people look, not only in its log."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "outputs"))
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(NIGHT, "_command", Graph({}))
    assert NIGHT.main(["labelled", "--label", "hotfix", "--pull", "7"]) == 1
    written = summary.read_text()
    assert "pull request #7 could not be read" in written and "**Stopped**" in written


def test_a_dispatched_run_whose_read_dropped_names_that_cause(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    outputs = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setattr(NIGHT, "_command", Graph({}))
    assert NIGHT.main(["labelled", "--label", "hotfix", "--pull", "7", "--started"]) == 1
    said = outputs.read_text().splitlines()[-1]
    assert "could not be read" in said and "is not a merge" not in said


GRAPHQL_READ = ["gh", "api", "graphql", "-f", "query=query($owner: String!) { viewer { login } }",
                "-f", "owner=o", "-F", "number=7"]


def test_a_graphql_query_is_a_read_the_network_may_drop_and_a_mutation_is_not():
    """Review of 9c1e9c7: `-f` and `-F` carry a GraphQL query's variables, not a write."""
    assert NIGHT._again(GRAPHQL_READ)
    assert NIGHT._again(["gh", "api", "graphql", "-f", "query=\n  query { viewer { login } }"])
    assert not NIGHT._again(["gh", "api", "graphql", "-f", "query=mutation { addStar }"])
    assert not NIGHT._again(["gh", "api", "graphql", "--input", "x.json"])


def test_a_label_read_the_network_drops_once_is_read_again(monkeypatch, slept):
    """The whole path, through `_command`: GitHub drops the first read of the pull request."""
    answers = {"graphql pull 7": _pull(labels=[("hotfix", "rm")])}
    tries = []

    def run(command, **_):
        tries.append(command)
        if len(tries) == 1:
            return subprocess.CompletedProcess(command, 1, "", "unexpected EOF")
        key = _key(command)
        login = re.fullmatch(r"repos/o/r/collaborators/([^/]+)/permission", key)
        answer = _role(login.group(1)) if login else answers[key]
        return subprocess.CompletedProcess(command, 0, json.dumps(answer), "")

    monkeypatch.setattr(NIGHT.subprocess, "run", run)
    said, _ = NIGHT.labelled("hotfix", 7, repo="o/r")
    assert "#7" in said and slept == [15] and _key(tries[0]) == _key(tries[1]) == "graphql pull 7"


# Review of efa41ad: the description is the author's to write, so what it names is not a start.


def test_an_issue_this_merge_did_not_close_is_not_a_start():
    """Closed before, by another pull request; still open; or another repository's."""
    for issue in (_issue(labels=[("hotfix", "rm")], closer=5),
                  _issue(labels=[("hotfix", "rm")], closer=None),
                  _issue(labels=[("hotfix", "rm")], state="OPEN")):
        assert _labelled({"graphql pull 7": _pull(closes=[4]), "graphql issue 4": issue})[0] == ""
    other = Graph({"graphql pull 7": _pull(closes=[(4, "elsewhere/repo")]),
                   "graphql issue 4": _issue(labels=[("hotfix", "rm")])})
    assert NIGHT.labelled("hotfix", 7, repo="o/r", run=other) == ("", None)
    assert "graphql issue 4" not in other.calls


def test_the_issues_are_github_s_closing_links_not_the_description_s_words():
    asked = Graph({"graphql pull 7": _pull(closes=[4]),
                   "graphql issue 4": _issue(labels=[("hotfix", "rm")])})
    assert NIGHT.labelled("hotfix", 7, repo="o/r", run=asked)[1] == 4
    assert not [key for key in asked.calls if key.startswith("repos/o/r/pulls/")]


def test_a_label_put_on_by_somebody_without_triage_is_not_a_start():
    """An issue form that labels what its author opens, or a login GitHub no longer knows: the
    label is a request of somebody release managers gave the triage role, or it is nothing."""
    for who in ("author", None, "stranger"):
        assert _labelled({"graphql pull 7": _pull(labels=[("hotfix", who)])})[0] == "", who
        assert _labelled({"graphql pull 7": _pull(closes=[4]),
                          "graphql issue 4": _issue(labels=[("hotfix", who)])})[0] == "", who
    # the last time the label was put on counts: a triager's earlier label taken off and put back
    # by the author is the author's
    again = _pull(labels=[("hotfix", "rm"), ("hotfix", "author")])
    assert _labelled({"graphql pull 7": again})[0] == ""


def test_a_label_put_on_after_the_merge_is_not_a_start():
    """Review of 4160808: the merge is the event, so the label is read as it was at the merge."""
    assert _labelled({"graphql pull 7": _pull(labels=[("hotfix", "rm", AFTER)])})[0] == ""
    assert _labelled({"graphql pull 7": _pull(closes=[4]),
                      "graphql issue 4": _issue(labels=[("hotfix", "rm", AFTER)])})[0] == ""
    # on before the merge, taken off before it, put back after it: not on at the merge
    back = [("hotfix", "rm"), ("-hotfix", "rm", BEFORE), ("hotfix", "rm", AFTER)]
    assert _labelled({"graphql pull 7": _pull(labels=back)})[0] == ""
    # on at the merge and since: a start
    assert _labelled({"graphql pull 7": _pull(labels=[("hotfix", "rm", BEFORE)])})[0]


def test_the_check_again_reads_the_issue_it_is_given_and_never_the_closing_links():
    """The run a merge dispatched is given the issue the first check found: a description edited
    after the merge changes nothing it reads."""
    asked = Graph({"graphql pull 7": _pull(closes=[3]),
                   "graphql issue 4": _issue(labels=[("hotfix", "rm")]),
                   "graphql issue 3": _issue(labels=[("hotfix", "rm")])})
    assert NIGHT.labelled("hotfix", 7, repo="o/r", run=asked, issues=[4])[1] == 4
    assert "graphql issue 3" not in asked.calls
    assert NIGHT.labelled("hotfix", 7, repo="o/r", run=asked, issues=[]) == ("", None)


def test_the_labelled_command_prints_whether_a_merge_starts_a_run(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    seen = {}

    def labelled(label, pull, *, repo, issues=None):
        seen.update(issues=issues)
        return f"{label} {pull} {repo}", 4

    monkeypatch.setattr(NIGHT, "labelled", labelled)
    assert NIGHT.main(["labelled", "--label", "hotfix", "--pull", "7"]) == 0
    assert capsys.readouterr().out.splitlines() == ["start=true", "why=hotfix 7 o/r", "issue=4"]
    assert seen["issues"] is None                         # the first check reads the links
    assert NIGHT.main(["labelled", "--label", "hotfix", "--pull", "7", "--issue", "4",
                       "--started"]) == 0
    assert seen["issues"] == [4]
    capsys.readouterr()
    assert NIGHT.main(["labelled", "--label", "hotfix", "--pull", "7", "--issue", "",
                       "--started"]) == 0
    assert seen["issues"] == []                           # the pull request's own label only
    monkeypatch.setattr(NIGHT, "labelled", lambda label, pull, *, repo, issues=None: ("", None))
    capsys.readouterr()
    assert NIGHT.main(["labelled", "--label", "", "--pull", "7"]) == 0
    assert capsys.readouterr().out.splitlines() == ["start=false"]


def test_a_run_a_merge_started_waits_for_a_release_manager_even_when_an_admin_started_it():
    """The label saves the step of starting the run, not the go. Who dispatched it (the
    workflow's own token, or an admin who typed a number in `merge`) is not asked about."""
    asked = Asked(role="admin")
    environment, started = NIGHT.go("workflow_dispatch", 1, "somebody", repo="o/r", run=asked,
                                    merge=7)
    assert environment == "release-by-hand" and "release manager" in started
    assert "pull request #7" in started
    assert "repos/o/r/collaborators/somebody/permission" not in asked.calls
    # and a re-run of a failed job of it is still the merge's, not a night's or an admin's
    again = NIGHT.go("workflow_dispatch", 2, "somebody", repo="o/r", run=Asked(role="admin"),
                     merge=7)
    assert again[0] == "release-by-hand"


def test_a_run_a_merge_started_stops_when_the_environment_would_let_anybody_through():
    with pytest.raises(NIGHT.Stop, match="asks nobody") as stopped:
        NIGHT.go("workflow_dispatch", 1, "somebody", repo="o/r", run=Asked(reviewers=()), merge=7)
    assert "pull request #7" in str(stopped.value)


def test_a_run_a_merge_started_stops_when_that_merge_does_not_start_one(monkeypatch, tmp_path):
    """The run a merge dispatched asks again, from `main`, before it plans: its input `merge` is a
    number anybody who can start the workflow could type, and the label may have come off since."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    outputs = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setattr(NIGHT, "labelled", lambda label, pull, *, repo, issues=None: ("", None))
    assert NIGHT.main(["labelled", "--label", "hotfix", "--pull", "7", "--started"]) == 1
    said = outputs.read_text().splitlines()[-1]
    assert said.startswith("stopped=") and "#7" in said and "`hotfix`" in said
    assert "`kind: patch`" in said                                      # the remedy
    # with no label set, the cause is that, and the remedy is to set it
    assert NIGHT.main(["labelled", "--label", " ", "--pull", "7", "--started"]) == 1
    said = outputs.read_text().splitlines()[-1]
    assert "`HOTFIX_LABEL`" in said and "is empty" in said and "`kind: patch`" in said


def test_a_run_a_merge_started_says_which_merge_and_label_when_it_does(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(NIGHT, "labelled",
                        lambda label, pull, *, repo, issues=None: (f"#{pull} with `{label}`", None))
    assert NIGHT.main(["labelled", "--label", "hotfix", "--pull", "7", "--started"]) == 0
    assert capsys.readouterr().out.splitlines() == ["start=true", "why=#7 with `hotfix`", "issue="]


# ── a merge's hotfix, the issues a run writes: the script, against a `gh` that is a fake ───────


class Gh(Graph):
    """`Graph`, which also lists, opens and comments on issues, and starts workflows. Every
    write is kept as the argv it was made with."""

    def __init__(self, answers: dict | None = None, issues: list[dict] | None = None):
        super().__init__(answers or {})
        self.issues = issues or []
        self.writes: list[list[str]] = []

    def __call__(self, command: list[str]) -> str:
        if command[:3] == ["gh", "issue", "list"]:
            return json.dumps(self.issues)
        if command[:2] in (["gh", "issue"], ["gh", "workflow"]):
            self.writes.append(command)
            return "https://github.com/o/r/issues/12\n" if command[2] == "create" else ""
        return super().__call__(command)


# ── #883's steps, run as the runner runs them, until they move into the script ───────────────
#
# `refused` and the step `reopen` are inline `gh` in the workflow (#883, a follow-up of #1128):
# these run them against a fake `gh` and read what they wrote.

_EXPRESSION = re.compile(r"^\$\{\{ (.+?) \}\}$")
_FROM_A_STEP = re.compile(r"^steps\.([a-z-]+)\.outputs\.([a-z-]+)$")


def _a_fake_gh(tmp_path: Path, answers: dict) -> tuple[Path, Path]:
    """A `gh` that answers `gh api` as `Graph` does, prints an issue's address for
    `gh issue create`, prints nothing for anything else, and writes down every call."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (tmp_path / "answers.json").write_text(json.dumps(
        {**answers, **{f"repos/o/r/collaborators/{login}/permission": _role(login)
                       for login in ROLES}}))
    log = tmp_path / "gh.log"
    gh = bin_ / "gh"
    gh.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"open({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        f"answers = json.load(open({str(tmp_path / 'answers.json')!r}))\n"
        "argv = sys.argv\n"
        "if argv[1:3] == ['api', 'graphql']:\n"
        "    query = next(w[6:] for w in argv if w.startswith('query='))\n"
        "    number = next(w[7:] for w in argv if w.startswith('number='))\n"
        "    key = 'graphql ' + ('pull' if 'pullRequest(' in query else 'issue') + ' ' + number\n"
        "elif argv[1] == 'api':\n"
        "    key = argv[2]\n"
        "elif argv[1:3] == ['issue', 'view']:\n"
        "    print(answers.get('issue view ' + argv[3], 'OPEN')); sys.exit(0)\n"
        "elif argv[1:3] == ['issue', 'create']:\n"
        "    print('https://github.com/o/r/issues/12'); sys.exit(0)\n"
        "else:\n"
        "    sys.exit(0)\n"
        "if key not in answers:\n"
        "    sys.exit('HTTP 404: Not Found')\n"
        "print(json.dumps(answers[key]))\n")
    gh.chmod(0o755)
    python = bin_ / "python3"                 # the steps say `python3`: this interpreter, then
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    return bin_, log


def _resolved(env: dict, values: dict, outputs: dict) -> dict:
    """A job's or a step's `env:`, each `${{ … }}` given the value a run would have: a step's
    output from what that step wrote, anything else from `values`."""
    found = {}
    for name, value in (env or {}).items():
        asked = _EXPRESSION.match(str(value))
        assert asked, f"{name}: {value} is not one expression this test can give"
        if _FROM_A_STEP.match(asked.group(1)) and asked.group(1) not in values:
            found[name] = outputs.get(_FROM_A_STEP.match(asked.group(1)).group(2), "")
            continue
        assert asked.group(1) in values, f"{name}: no value for {asked.group(1)}"
        found[name] = values[asked.group(1)]
    return found


def _execute(job: dict, step: dict, values: dict, tmp_path: Path, bin_: Path,
             cwd: Path = ROOT, more: dict | None = None) -> tuple[int, str]:
    """Run one step's `run` as the runner does (`bash -eo pipefail`), in this repository or in
    `cwd`, with `more` in the environment."""
    outputs = _outputs_of(tmp_path)
    env = {"PATH": f"{bin_}:{os.environ['PATH']}", "HOME": str(tmp_path),
           "GITHUB_REPOSITORY": "o/r", "GITHUB_OUTPUT": str(tmp_path / "outputs"),
           "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"), "RUNNER_TEMP": str(tmp_path),
           "RUN": "https://github.com/o/r/actions/runs/1",
           **_resolved(job.get("env"), values, outputs),
           **_resolved(step.get("env"), values, outputs), **(more or {})}
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout + done.stderr


def _outputs_of(tmp_path: Path) -> dict:
    path = tmp_path / "outputs"
    lines = path.read_text().splitlines() if path.exists() else []
    return dict(line.split("=", 1) for line in lines if "=" in line)


def _dispatch(issue: str = "") -> list[str]:
    return ["gh", "workflow", "run", "nightly-release.yml", "--repo", "o/r", "--ref", "main",
            "-f", "kind=patch", "-f", "merge=7", "-f", f"issue={issue}"]


def test_a_merged_pull_request_carrying_the_label_dispatches_one_hotfix_and_says_why():
    gh = Gh({"graphql pull 7": _pull(labels=[("bug", "rm"), ("Hotfix", "rm")])})
    why, issue = NIGHT.start_hotfix("hotfix", 7, repo="o/r", run=gh)
    assert gh.writes == [_dispatch()] and issue is None
    assert "#7" in why and "`hotfix`" in why


def test_a_merged_pull_request_closing_an_issue_with_the_label_dispatches_one_hotfix():
    gh = Gh({"graphql pull 7": _pull(closes=[3, 4]),
             "graphql issue 3": _issue(labels=[("bug", "rm")]),
             "graphql issue 4": _issue(labels=[("HOTFIX", "rm")])})
    why, _ = NIGHT.start_hotfix("hotfix", 7, repo="o/r", run=gh)
    assert gh.writes == [_dispatch("4")]
    assert "issue #4" in why and "`hotfix`" in why


def test_a_merged_pull_request_without_the_label_dispatches_nothing():
    gh = Gh({"graphql pull 7": _pull(labels=[("bug", "rm")], closes=[3]),
             "graphql issue 3": _issue(labels=[("bug", "rm")])})
    assert NIGHT.start_hotfix("hotfix", 7, repo="o/r", run=gh) == ("", None)
    assert gh.writes == []


def test_with_no_label_set_the_hotfix_command_dispatches_nothing_and_asks_nothing(
        monkeypatch, capsys):
    gh = Gh({"graphql pull 7": _pull(labels=[("hotfix", "rm")])})
    assert NIGHT.start_hotfix("", 7, repo="o/r", run=gh) == ("", None)
    assert gh.calls == [] and gh.writes == []
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(NIGHT, "_command", gh)
    assert NIGHT.main(["hotfix", "--label", "", "--commit", "0" * 40]) == 0
    assert capsys.readouterr().out == "start=false\n" and gh.calls == []


def test_the_hotfix_command_prints_what_it_started(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(NIGHT, "start_hotfix_for",
                        lambda label, sha, *, repo: (f"#{sha[:1]}", 4, 7))
    assert NIGHT.main(["hotfix", "--label", "hotfix", "--commit", "7" * 40]) == 0
    assert capsys.readouterr().out.splitlines() == ["start=true", "why=#7", "issue=4", "pull=7"]


def test_a_dispatch_that_fails_stops_the_hotfix_command_and_says_why(monkeypatch, tmp_path):
    class Refused(Gh):
        def __call__(self, command):
            if command[:3] == ["gh", "workflow", "run"]:
                raise NIGHT.Stop("`gh workflow run` failed: HTTP 403")
            return super().__call__(command)

    with pytest.raises(NIGHT.Stop, match="HTTP 403"):
        NIGHT.start_hotfix("hotfix", 7, repo="o/r",
                           run=Refused({"graphql pull 7": _pull(labels=[("hotfix", "rm")])}))


# ── a merge into `main` is a push to `main` (#1207) ─────────────────────────────────────────────

SHA = "0123456789abcdef0123456789abcdef01234567"
PULLS_OF_SHA = f"repos/o/r/commits/{SHA}/pulls?per_page=100"


def _of_commit(number: int = 7, *, merged: bool = True, base: str = "main",
               made: str = SHA) -> dict:
    """REST's answer about one pull request a commit belongs to."""
    return {"number": number, "merged_at": MERGED_AT if merged else None,
            "base": {"ref": base}, "merge_commit_sha": made}


def test_the_pull_request_of_a_pushed_commit_is_the_one_whose_merge_made_it():
    """A commit belongs to the pull request that brought it and to every one still open that
    holds it; only the merge into `main` that made this very commit started the push."""
    gh = Graph({PULLS_OF_SHA: [_of_commit(3, merged=False, made="f" * 40),
                               _of_commit(5, base="release/0.3", made=SHA),
                               _of_commit(6, made="e" * 40), _of_commit(7)]})
    assert NIGHT.merged_pull(SHA, repo="o/r", run=gh) == 7
    assert gh.calls == [PULLS_OF_SHA]


@pytest.mark.parametrize("answer", [[], [_of_commit(merged=False)], [_of_commit(base="next")],
                                    [_of_commit(made="e" * 40)]],
                         ids=["a push of no pull request", "not merged", "another base",
                              "another merge"])
def test_a_push_that_is_no_merge_into_main_starts_nothing(answer):
    gh = Gh({PULLS_OF_SHA: answer, "graphql pull 7": _pull(labels=[("hotfix", "rm")])})
    assert NIGHT.merged_pull(SHA, repo="o/r", run=gh) is None
    assert NIGHT.start_hotfix_for("hotfix", SHA, repo="o/r", run=gh) == ("", None, None)
    assert gh.writes == [] and gh.calls == [PULLS_OF_SHA, PULLS_OF_SHA]


def test_a_pushed_merge_carrying_the_label_dispatches_one_hotfix_for_that_pull_request():
    gh = Gh({PULLS_OF_SHA: [_of_commit(7)],
             "graphql pull 7": _pull(labels=[("bug", "rm"), ("Hotfix", "rm")])})
    why, issue, pull = NIGHT.start_hotfix_for("hotfix", SHA, repo="o/r", run=gh)
    assert gh.writes == [_dispatch()] and issue is None and pull == 7
    assert "#7" in why and "`hotfix`" in why


def test_a_pushed_merge_without_the_label_dispatches_nothing():
    gh = Gh({PULLS_OF_SHA: [_of_commit(7)], "graphql pull 7": _pull(labels=[("bug", "rm")])})
    assert NIGHT.start_hotfix_for("hotfix", SHA, repo="o/r", run=gh) == ("", None, 7)
    assert gh.writes == []


def test_with_no_label_set_a_push_asks_nothing():
    gh = Gh({PULLS_OF_SHA: [_of_commit(7)], "graphql pull 7": _pull(labels=[("hotfix", "rm")])})
    assert NIGHT.start_hotfix_for("", SHA, repo="o/r", run=gh) == ("", None, None)
    assert NIGHT.start_hotfix_for("  ", SHA, repo="o/r", run=gh) == ("", None, None)
    assert gh.calls == [] and gh.writes == []


def test_a_commit_whose_pull_request_cannot_be_read_stops_by_name():
    """A read the network dropped after every try is not "no merge", which would end the run
    green and start nothing; what is not a commit is asked nothing."""
    with pytest.raises(NIGHT.Stop) as stopped:
        NIGHT.merged_pull(SHA, repo="o/r", run=Graph({}))
    said = str(stopped.value)
    assert SHA[:12] in said and "could not be read" in said and "`kind: patch`" in said
    with pytest.raises(NIGHT.Stop, match="could not be read"):
        NIGHT.merged_pull(SHA, repo="o/r", run=Graph({PULLS_OF_SHA: {"message": "odd"}}))
    for given in ("", "main", "0123", SHA + "0", SHA.upper().replace("A", "G")):
        gh = Graph({})
        with pytest.raises(NIGHT.Stop, match="not a commit"):
            NIGHT.merged_pull(given, repo="o/r", run=gh)
        assert gh.calls == []


def test_the_hotfix_command_takes_the_pushed_commit(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(NIGHT, "_command", Gh({PULLS_OF_SHA: [_of_commit(7)],
                                               "graphql pull 7": _pull(labels=[("hotfix", "rm")])}))
    assert NIGHT.main(["hotfix", "--label", "hotfix", "--commit", SHA]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "start=true" and "pull=7" in out and "issue=" in out
    monkeypatch.setattr(NIGHT, "_command", Gh({PULLS_OF_SHA: []}))
    assert NIGHT.main(["hotfix", "--label", "hotfix", "--commit", SHA]) == 0
    assert capsys.readouterr().out == "start=false\n"
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "outputs"))
    monkeypatch.setattr(NIGHT, "_command", Graph({}))
    assert NIGHT.main(["hotfix", "--label", "hotfix", "--commit", SHA]) == 1


def _tracking(**given) -> str:
    return NIGHT.tracking_body(**{
        "kind": "patch", "sha": "abc123", "previous": "v0.3.8", "started": "by a merge",
        "why": "pull request #7 was merged carrying the label `hotfix`", "reason": "fixes only",
        "where": "https://github.com/o/r/actions/runs/1", **given})


def test_the_tracking_issue_of_a_run_a_merge_started_says_which_merge_and_label():
    written = _tracking().splitlines()
    assert "- pull request #7 was merged carrying the label `hotfix`" in written
    # review of 42f2609: while it waits for its go, the night's runs wait behind it, and it says so
    held = [line for line in written if "waits for a release manager's go" in line]
    assert held and "the night's runs wait behind it" in held[0]
    assert "a run refused at its go does not take the night" in held[0]   # review of 4160808
    # a run no merge started writes neither line
    plain = _tracking(why="")
    assert "#7" not in plain and "the night's runs wait behind it" not in plain
    assert "- fixes only" in plain and "`v0.3.8`" in plain


def test_the_tracking_issue_is_found_when_open_and_opened_once_when_not():
    found = Gh(issues=[{"number": 5, "title": "Release 0.3.90"},
                       {"number": 6, "title": "Release 0.3.9"}])
    assert NIGHT.track("0.3.9", "body", repo="o/r", run=found) == "6"
    assert found.writes == []
    fresh = Gh(issues=[{"number": 5, "title": "Release 0.3.90"}])
    assert NIGHT.track("0.3.9", "body", repo="o/r", run=fresh) == "12"
    assert fresh.writes == [["gh", "issue", "create", "--repo", "o/r", "--title",
                             "Release 0.3.9", "--body", "body"]]


def test_a_lookup_that_fails_opens_no_second_issue():
    class Dropped(Gh):
        def __call__(self, command):
            if command[:3] == ["gh", "issue", "list"]:
                raise NIGHT.Stop("`gh issue list` failed: HTTP 502")
            return super().__call__(command)

    gh = Dropped()
    with pytest.raises(NIGHT.Stop, match="502"):
        NIGHT.track("0.3.9", "body", repo="o/r", run=gh)
    assert gh.writes == []


def test_the_track_command_prints_the_issue(monkeypatch, capsys):
    seen = {}

    def tracked(version, body, *, repo):
        seen.update(version=version, body=body, repo=repo)
        return "12"

    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(NIGHT, "track", tracked)
    assert NIGHT.main(["track", "--version", "0.3.9", "--kind", "patch", "--sha", "abc",
                       "--previous", "v0.3.8", "--reason", "fixes only", "--started", "by a merge",
                       "--run-url", "u"]) == 0
    assert capsys.readouterr().out == "issue=12\n"
    assert seen["version"] == "0.3.9" and seen["repo"] == "o/r" and "`patch`" in seen["body"]


def test_a_night_no_run_went_past_is_written_in_the_issue_of_nights_that_did_not_start():
    first = Gh()
    NIGHT.note_in_issue(NIGHT.NOT_STARTED, NIGHT.missed_note("2027-01-14", "run-url"),
                        repo="o/r", run=first)
    assert first.writes[0][:3] == ["gh", "issue", "create"]
    assert first.writes[0][first.writes[0].index("--title") + 1] == "The nightly release did not start"
    body = first.writes[0][-1]
    assert body.startswith("**2027-01-14: no run of the nightly release went past `due`")
    assert body.rstrip().endswith("run-url")
    later = Gh(issues=[{"number": 3, "title": NIGHT.NOT_STARTED}])
    NIGHT.note_in_issue(NIGHT.NOT_STARTED, body, repo="o/r", run=later)
    assert later.writes == [["gh", "issue", "comment", "3", "--repo", "o/r", "--body", body]]


def test_a_run_that_could_not_release_says_the_night_its_kind_and_why(monkeypatch):
    """The night is the Lisbon date of an injected clock, never the wall clock's."""
    written = []
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(NIGHT, "note_in_issue",
                        lambda title, body, *, repo: written.append((title, body)))
    # 23:30 UTC is 23:30 in Lisbon in January, and 00:30 the next day in July
    for now, night in ((dt.datetime(2027, 1, 14, 23, 30, tzinfo=UTC), "2027-01-14"),
                       (dt.datetime(2027, 7, 14, 23, 30, tzinfo=UTC), "2027-07-15")):
        monkeypatch.setattr(NIGHT, "_now", lambda now=now: now)
        written.clear()
        assert NIGHT.main(["not-started", "--kind", "patch", "--stopped", "CI is red",
                           "--run-url", "u"]) == 0
        title, body = written[0]
        assert title == NIGHT.NOT_STARTED
        assert body.startswith(f"**{night}, `patch`: nothing was released.**")
        assert "CI is red" in body
    written.clear()
    assert NIGHT.main(["not-started", "--run-url", "u"]) == 0
    body = written[0][1]
    assert ", `" not in body.splitlines()[0]                    # no kind said, none written
    assert "The plan job failed before it could say why" in body


def test_the_missed_command_writes_the_night_in_the_issue(monkeypatch):
    written = []
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(NIGHT, "note_in_issue",
                        lambda title, body, *, repo: written.append((title, body)))
    assert NIGHT.main(["missed", "--night", "2027-01-14", "--run-url", "u"]) == 0
    assert written == [(NIGHT.NOT_STARTED, NIGHT.missed_note("2027-01-14", "u"))]


# ── two fixes merged close together are one release (review of 42f2609) ──────────────────────


def test_a_merge_s_run_after_a_release_that_carried_it_ends_green_and_says_so():
    """The second of two close merges waits behind the first run, whose go comes after both
    merged: that release carried both, and the second run has nothing left. It says so by name."""
    found = NIGHT.plan("patch", "0.2.1.dev0", ["v0.2.0", "v0.2.1"], [], [], merge=8)
    assert found.release is False and "#8" in found.reason and "v0.2.1" in found.reason
    with pytest.raises(NIGHT.Stop, match="no fix to release"):         # a person's start still
        NIGHT.plan("patch", "0.2.1.dev0", ["v0.2.0", "v0.2.1"], [], [])
    # review of 4160808: a pull request without a note merged since is not the one this run is for
    other = [("a" * 40, "Roberto", "A typo in the runbook (#70901)")]
    found = NIGHT.plan("patch", "0.2.1.dev0", ["v0.2.0", "v0.2.1"], [], other, merge=8)
    assert found.release is False and "#8" in found.reason
    # but when that merge itself is still to release, and carries no fragment, it stops by name
    itself = [("a" * 40, "Roberto", "A fix without its note (#8)")]
    with pytest.raises(NIGHT.Stop, match="no fix to release"):
        NIGHT.plan("patch", "0.2.1.dev0", ["v0.2.0", "v0.2.1"], [], itself, merge=8)


def test_two_fixes_merged_close_together_are_released_once(tmp_path):
    """A's run planned 0.2.1 on A's fix alone; B merged before A's go. At its go, A's run plans
    `main` again and releases it whole, B's fix with it; B's run then has nothing left."""
    both = _a_checkout(tmp_path / "both", ["70876.fix.md", "70877.fix.md"])
    outputs = tmp_path / "outputs"
    again = _script(both, "plan", "--kind", "patch", "--merge", "7", "--still", "0.2.1",
                    outputs=outputs)
    assert again.returncode == 0, again.stderr
    assert "release=true" in again.stdout.splitlines() and "2 fragments" in again.stdout
    after = _script(_a_checkout(tmp_path / "after", []), "plan", "--kind", "patch",
                    "--merge", "8", tags="v0.2.0 v0.2.1", log=_log(OWN))
    assert after.returncode == 0, after.stderr
    assert "release=false" in after.stdout.splitlines() and "#8" in after.stdout


def test_at_its_go_a_run_stops_when_main_no_longer_holds_what_it_planned(tmp_path):
    """What merged between the plan and the go is checked as the plan checked it: a feature
    merged meanwhile is not released as a patch, nor a version other than the one planned."""
    outputs = tmp_path / "outputs"
    grown = _script(_a_checkout(tmp_path / "grown", ["70876.fix.md", "70845.behaviour.md"]),
                    "plan", "--kind", "patch", "--still", "0.2.1", outputs=outputs)
    assert grown.returncode == 1 and "70845.behaviour.md" in outputs.read_text()
    moved = _script(_a_checkout(tmp_path / "moved", ["70876.fix.md"]), "plan", "--kind", "patch",
                    "--still", "0.2.1", tags="v0.2.0 v0.2.1", outputs=outputs)
    assert moved.returncode == 1
    said = outputs.read_text().splitlines()[-1]
    # review of 4160808: a run of `patch` again would refuse again; the night's run, or a
    # `nightly` one by hand, releases `main` as it is
    assert "0.2.1" in said and "0.2.2" in said and "`kind: nightly`" in said
    assert "run it again" not in said


# ── the night, beside the runs a merge makes (review of 42f2609) ─────────────────────────────


class EventRuns(Runs):
    """`Runs`, each with the event that started it, listed a hundred to a page."""

    def __init__(self, runs: dict[int, tuple], actors: dict[int, str | None] | None = None,
                 this: tuple[int, str] | None = None):
        # id -> (created_at, plan step's status, its conclusion, event[, the tag job's conclusion])
        # actors (#1136): id -> the login of the run's first attempt, `somebody` when not given,
        # None when the listing names nobody. this: the run `due` is asked in, and its creation.
        super().__init__({rid: run[:3] for rid, run in runs.items()})
        self.events = {rid: run[3] for rid, run in runs.items()}
        self.tagged = {rid: run[4] for rid, run in runs.items() if len(run) > 4}
        self.actors = actors or {}
        self.this = this

    def _listed(self, rid: int) -> dict:
        login = self.actors.get(rid, "somebody")
        return {"id": rid, "created_at": self.runs[rid][0], "run_attempt": 1,
                "event": self.events[rid], **({"actor": {"login": login}} if login else {})}

    def __call__(self, command: list[str]) -> str:
        path = command[2]
        if self.this and path == f"repos/o/r/actions/runs/{self.this[0]}":
            self.asked.append(command)
            return json.dumps({"id": self.this[0], "created_at": self.this[1]})
        if "/actions/workflows/" not in path:
            jobs = json.loads(super().__call__(command))
            rid = int(re.search(r"/actions/runs/(\d+)/jobs", path).group(1))
            if rid in self.tagged:
                jobs["jobs"].append({"name": NIGHT.TAG_JOB, "status": "completed",
                                     "conclusion": self.tagged[rid], "steps": []})
            return json.dumps(jobs)
        self.asked.append(command)
        page = int(re.search(r"[?&]page=(\d+)", path).group(1))
        assert "per_page=100" in path
        ids = sorted(self.runs, reverse=True)[(page - 1) * 100:page * 100]   # newest first
        return json.dumps({"total_count": len(self.runs),
                           "workflow_runs": [self._listed(rid) for rid in ids]})


def test_the_runs_of_a_busy_day_are_read_to_the_last_page_and_a_merge_s_run_is_not_asked():
    """Every merge into `main` makes a run: more than a page of them pushes the
    night's own runs, the oldest, off the first page. Those runs never plan, so their jobs are not
    read."""
    runs = {1: ("2027-01-14T02:17:00Z", "completed", "success", "schedule")}
    for rid in range(2, 252):         # a merge's run is a push (#1207); older ones were blocked
        runs[rid] = ("2027-01-14T12:00:00Z", None, None, "push" if rid % 2 else "pull_request_target")
    runs[300] = ("2027-01-15T02:17:00Z", "completed", "success", "schedule")
    listed = EventRuns(runs)
    got = NIGHT.went_past(dt.datetime(2027, 1, 14, 2, 0, tzinfo=UTC), 999, repo="o/r", run=listed)
    assert got == [dt.datetime(2027, 1, 14, 2, 17, tzinfo=UTC),
                   dt.datetime(2027, 1, 15, 2, 17, tzinfo=UTC)]
    pages = [c[2] for c in listed.asked if "/actions/workflows/" in c[2]]
    assert len(pages) == 3 and pages[-1].endswith("&page=3")
    jobs = [c[2] for c in listed.asked if "/jobs" in c[2]]
    assert sorted(jobs) == ["repos/o/r/actions/runs/1/jobs?filter=all&per_page=100",
                            "repos/o/r/actions/runs/300/jobs?filter=all&per_page=100"]


def test_a_run_started_by_hand_or_by_a_merge_takes_the_night_only_when_it_tagged():
    """Review of 4160808: a hotfix refused at its plan, at its go, or stopped at `still` after
    02:00 released nothing, and must not take the night: the night's run releases `main`, or the
    night is written down as missed (#906). A night's run that stopped at its plan did take it,
    and says why once rather than at every hour."""
    runs = EventRuns({
        11: ("2027-01-15T02:05:00Z", "completed", "failure", "workflow_dispatch"),   # refused
        12: ("2027-01-15T02:06:00Z", "completed", "success", "workflow_dispatch", "skipped"),
        13: ("2027-01-15T02:07:00Z", "completed", "success", "workflow_dispatch", "failure"),
        14: ("2027-01-15T02:08:00Z", "completed", "success", "workflow_dispatch", "success"),
        15: ("2027-01-15T03:17:00Z", "completed", "failure", "schedule"),            # the night's
    })
    got = NIGHT.went_past(dt.datetime(2027, 1, 14, 2, 0, tzinfo=UTC), 99, repo="o/r", run=runs)
    assert got == [dt.datetime(2027, 1, 15, 2, 8, tzinfo=UTC),
                   dt.datetime(2027, 1, 15, 3, 17, tzinfo=UTC)]


def test_a_number_that_is_not_one_stops_with_a_reason(monkeypatch, tmp_path):
    """Review of 4160808: `merge` and `issue` are inputs a person can type. Not a number, the run
    stops with one sentence in its output, which the tracking issue or the issue of nights that
    did not start then holds, and not with argparse's usage."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    outputs = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    for argv, named in ((["labelled", "--label", "hotfix", "--pull", "seven", "--started"], "merge"),
                        (["labelled", "--label", "hotfix", "--pull", "7", "--issue", "4x",
                          "--started"], "issue"),
                        (["go", "--event", "workflow_dispatch", "--attempt", "1",
                          "--actor", "somebody", "--merge", "#7"], "merge"),
                        # a digit to `str.isdigit`, and none to `int`
                        (["go", "--event", "workflow_dispatch", "--attempt", "1",
                          "--actor", "somebody", "--merge", "\u00b2"], "merge")):
        assert NIGHT.main(argv) == 1, argv
        said = outputs.read_text().splitlines()[-1]
        assert said.startswith("stopped=") and f"`{named}`" in said and "number" in said, said
        assert "leave it empty" in said


# ── the night's trigger (#1136) ──────────────────────────────────────────────────────────────
#
# GitHub created one scheduled run a day, 7 to 14 hours late, and some nights none. A function
# outside GitHub dispatches the workflow at 02:05 in Lisbon as a GitHub App of its own (#1155), and
# the repository variable `NIGHTLY_TRIGGER` names the App's bot: the first attempt of a dispatch by
# it is the night's run. Most tests below name a plain login; the App's own is held further down.


#: The login `NIGHTLY_TRIGGER` names here, in the case an admin typed it. The account's own runs
#: say `night-bot`: GitHub compares logins without regard to case.
NAMED = "Night-Bot"
#: How the trigger's dispatch asks `due`: no cron line, and the variable set.
TRIGGERED = ("--event", "workflow_dispatch", "--attempt", "1", "--actor", "night-bot",
             "--trigger", NAMED)
SINCE = dt.datetime(2027, 1, 14, 2, 0, tzinfo=UTC)


@pytest.mark.parametrize("trigger", ["", "  "], ids=["empty", "blank"])
def test_with_nobody_named_every_run_decides_what_it_decided_before(trigger):
    """Empty, which is the default, the variable names nobody. No run is the trigger's, even one
    whose actor GitHub did not say; a dispatch is what its inputs say (the workflow's `KIND` was
    `inputs.merge && 'patch' || inputs.kind || 'nightly'`); a person's start waits for its go."""
    for event, attempt, actor in (("workflow_dispatch", 1, "night-bot"),
                                  ("workflow_dispatch", 1, ""), ("schedule", 1, "night-bot")):
        assert not NIGHT.triggered(event, attempt, actor, trigger), (event, actor)
    assert not NIGHT.held("workflow_dispatch", 1, "night-bot", trigger)
    assert NIGHT.held("schedule", 1, "somebody", trigger)
    for kind, merge, wanted in (("", None, ("nightly", None)), ("nightly", "", ("nightly", None)),
                                ("patch", None, ("patch", None)), ("nightly", "7", ("patch", 7)),
                                ("patch", "7", ("patch", 7))):
        assert NIGHT.kind_of("workflow_dispatch", 1, "night-bot", trigger, kind, merge) == wanted
    assert NIGHT.kind_of("schedule", 1, "somebody", trigger, "", None) == ("nightly", None)
    assert NIGHT.go("workflow_dispatch", 1, "somebody", repo="o/r", run=Asked(),
                    trigger=trigger)[0] == "release-by-hand"
    assert NIGHT.go("schedule", 1, "somebody", repo="o/r", run=Asked(),
                    trigger=trigger) == ("release", "by itself")


def test_with_nobody_named_a_dispatch_is_always_due_and_reads_no_run(monkeypatch, capsys):
    runs = EventRuns({31: ("2027-01-15T02:01:00Z", "completed", "success", "schedule")},
                     this=(32, "2027-01-15T02:05:00Z"))
    started = ("--event", "workflow_dispatch", "--attempt", "1", "--actor", "night-bot")
    for given in ((), ("--trigger", ""), ("--trigger", "  ")):
        assert _due(monkeypatch, capsys, runs, dt.datetime(2027, 1, 15, 2, 5, tzinfo=UTC),
                    (*started, *given)) == "due=true\nmissed=\n"
    assert runs.asked == []


def test_with_nobody_named_a_dispatch_takes_its_night_only_when_it_tagged():
    """Reviews of 42f2609 and 4160808, unchanged: a dispatch whose plan step ran and that tagged
    nothing did not take its night, whoever made it, and one the listing names nobody for too."""
    runs = EventRuns({
        11: ("2027-01-15T02:05:00Z", "completed", "success", "workflow_dispatch"),
        12: ("2027-01-15T02:06:00Z", "completed", "success", "workflow_dispatch"),
        13: ("2027-01-15T02:07:00Z", "completed", "success", "workflow_dispatch", "success"),
    }, actors={11: "night-bot", 12: None})
    assert NIGHT.went_past(SINCE, 99, repo="o/r", run=runs) == \
        [dt.datetime(2027, 1, 15, 2, 7, tzinfo=UTC)]


@pytest.mark.parametrize("actor", ["Night-Bot", "night-bot", "NIGHT-BOT"])
def test_the_first_attempt_of_a_dispatch_by_the_named_account_is_the_night_s_run(actor):
    """GitHub compares logins without regard to case, and so does the script."""
    assert NIGHT.triggered("workflow_dispatch", 1, actor, NAMED)
    assert NIGHT.triggered("workflow_dispatch", 1, actor, f" {NAMED.lower()} ")
    assert NIGHT.held("workflow_dispatch", 1, actor, NAMED)


def test_a_later_attempt_another_account_or_another_event_is_not_the_night_s_trigger():
    """The trigger only ever makes the first attempt: whoever starts the run again starts it as
    their own, as a scheduled run started again is."""
    assert not NIGHT.triggered("workflow_dispatch", 2, "night-bot", NAMED)
    assert not NIGHT.triggered("workflow_dispatch", 1, "somebody", NAMED)
    assert not NIGHT.triggered("workflow_dispatch", 1, "night-bot-2", NAMED)
    for event in ("schedule", "pull_request_target", "push"):
        assert not NIGHT.triggered(event, 1, "night-bot", NAMED), event
    assert not NIGHT.held("workflow_dispatch", 2, "night-bot", NAMED)
    assert not NIGHT.held("workflow_dispatch", 1, "somebody", NAMED)


@pytest.mark.parametrize("kind, merge", [("", None), ("nightly", None), ("patch", None),
                                         ("patch", "7"), ("nightly", "7"), ("major", "seven")])
def test_the_night_s_trigger_releases_the_night_whatever_its_inputs_say(kind, merge):
    """Never a hotfix, and never a merge's run, whose go is a release manager's. Its rule sends no
    input, and one it sent, even one that is not a kind or a number, is read as nothing."""
    assert NIGHT.kind_of("workflow_dispatch", 1, "night-bot", NAMED, kind, merge) == \
        ("nightly", None)


def test_a_later_attempt_or_another_account_s_dispatch_is_what_its_inputs_say():
    for attempt, actor in ((2, "night-bot"), (1, "somebody")):
        assert NIGHT.kind_of("workflow_dispatch", attempt, actor, NAMED, "patch", "7") == \
            ("patch", 7)
        assert NIGHT.kind_of("workflow_dispatch", attempt, actor, NAMED, "patch", None) == \
            ("patch", None)
        with pytest.raises(NIGHT.Stop, match="`merge`"):
            NIGHT.kind_of("workflow_dispatch", attempt, actor, NAMED, "nightly", "seven")
    with pytest.raises(NIGHT.Stop, match="the input `kind` is `major`"):
        NIGHT.kind_of("workflow_dispatch", 1, "somebody", NAMED, "major", None)


def test_the_kind_command_prints_what_the_run_releases(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    started = ["kind", "--event", "workflow_dispatch", "--attempt", "1", "--actor", "night-bot",
               "--kind", "patch", "--merge", "7"]
    assert NIGHT.main([*started, "--trigger", NAMED]) == 0
    assert capsys.readouterr().out == "kind=nightly\nmerge=\n"
    assert NIGHT.main(started) == 0
    assert capsys.readouterr().out == "kind=patch\nmerge=7\n"


def test_the_night_s_trigger_is_due_when_its_night_is_free_and_names_a_missed_night(
        monkeypatch, capsys):
    """Held as a scheduled run is, with no cron line to check: the night before, when no run went
    past `due` in it, is named in the issue of nights that did not start."""
    now = dt.datetime(2027, 1, 15, 2, 5, tzinfo=UTC)
    free = EventRuns({31: ("2027-01-14T09:52:00Z", "completed", "success", "schedule")},
                     this=(32, "2027-01-15T02:05:00Z"))
    assert _due(monkeypatch, capsys, free, now, TRIGGERED) == "due=true\nmissed=\n"
    nothing = EventRuns({}, this=(33, "2027-01-15T02:05:00Z"))
    assert _due(monkeypatch, capsys, nothing, now, TRIGGERED) == "due=true\nmissed=2027-01-14\n"
    # summer (#1155): 02:05 in Lisbon is 01:05 UTC, already the night that started at 02:00 there
    summer = EventRuns({41: ("2027-07-14T09:52:00Z", "completed", "success", "schedule")},
                       this=(42, "2027-07-15T01:05:00Z"))
    assert _due(monkeypatch, capsys, summer, now, TRIGGERED) == "due=true\nmissed=\n"


@pytest.mark.parametrize("runs", [
    EventRuns({31: ("2027-01-15T02:01:00Z", "completed", "success", "schedule")},
              this=(32, "2027-01-15T02:05:00Z")),
    EventRuns({31: ("2027-01-15T02:05:00Z", "completed", "failure", "workflow_dispatch")},
              actors={31: "NIGHT-BOT"}, this=(32, "2027-01-15T02:06:00Z")),
], ids=["by a scheduled run", "by the trigger's own run, which planned and released nothing"])
def test_the_night_s_trigger_stops_at_due_when_its_night_was_taken(monkeypatch, capsys, runs):
    now = dt.datetime(2027, 1, 15, 2, 6, tzinfo=UTC)
    assert _due(monkeypatch, capsys, runs, now, TRIGGERED) == "due=false\nmissed=\n"


def test_a_later_attempt_or_another_account_s_dispatch_is_always_due_as_before(monkeypatch, capsys):
    taken = EventRuns({31: ("2027-01-15T02:01:00Z", "completed", "success", "schedule")},
                      this=(32, "2027-01-15T02:05:00Z"))
    now = dt.datetime(2027, 1, 15, 14, 0, tzinfo=UTC)
    for attempt, actor in (("2", "night-bot"), ("1", "somebody")):
        started = ("--event", "workflow_dispatch", "--attempt", attempt, "--actor", actor,
                   "--trigger", NAMED)
        assert _due(monkeypatch, capsys, taken, now, started) == "due=true\nmissed=\n"
    assert taken.asked == []


def test_only_a_scheduled_run_has_a_cron_line_to_check():
    now = dt.datetime(2027, 1, 15, 2, 5, tzinfo=UTC)
    assert NIGHT.due(None, now, [])                                    # the trigger's run
    with pytest.raises(NIGHT.Stop, match="changed apart"):
        NIGHT.due("", now, [])                                         # a scheduled run's


def test_the_night_s_trigger_goes_to_the_environment_release_and_asks_nobody():
    """As the schedule's first attempt does: the night needs no go, and its input `merge`, which
    would make it a merge's run, is nothing."""
    asked = Asked(role="read")
    environment, started = NIGHT.go("workflow_dispatch", 1, "Night-Bot", repo="o/r", run=asked,
                                    merge=7, trigger="night-bot")
    assert environment == "release" and asked.calls == []
    assert "the night's trigger" in started and "Night-Bot" in started
    assert "`NIGHTLY_TRIGGER`" in started


def test_a_later_attempt_of_the_trigger_s_run_or_another_account_s_needs_a_go_as_before():
    """`Asked` answers for `somebody`: here the trigger's account, then anybody else."""
    again = NIGHT.go("workflow_dispatch", 2, "somebody", repo="o/r", run=Asked(),
                     trigger="Somebody")
    assert again[0] == "release-by-hand" and "release manager" in again[1]
    admin = NIGHT.go("workflow_dispatch", 2, "somebody", repo="o/r", run=Asked(role="admin"),
                     trigger="somebody")
    assert admin[0] == "release" and "admin" in admin[1]
    other = NIGHT.go("workflow_dispatch", 1, "somebody", repo="o/r", run=Asked(),
                     trigger=NAMED)
    assert other[0] == "release-by-hand"
    merged = NIGHT.go("workflow_dispatch", 1, "somebody", repo="o/r", run=Asked(role="admin"),
                      trigger=NAMED, merge=7)
    assert merged[0] == "release-by-hand" and "pull request #7" in merged[1]


def test_the_night_s_trigger_s_run_takes_its_night_once_it_planned_and_another_needs_its_tag():
    """As a scheduled run does, whether it released or stopped at its plan. The listing's `actor`
    is the account of the run's first attempt."""
    runs = EventRuns({
        11: ("2027-01-15T02:05:00Z", "completed", "failure", "workflow_dispatch"),  # planned
        12: ("2027-01-15T02:06:00Z", "completed", "skipped", "workflow_dispatch"),  # stopped at due
        13: ("2027-01-15T02:07:00Z", "completed", "success", "workflow_dispatch", "skipped"),
        14: ("2027-01-15T02:08:00Z", "completed", "success", "workflow_dispatch"),  # nobody named
        15: ("2027-01-15T02:09:00Z", "completed", "success", "workflow_dispatch", "success"),
    }, actors={11: "night-bot", 12: "Night-Bot", 14: None})
    assert NIGHT.went_past(SINCE, 99, repo="o/r", run=runs, trigger=NAMED) == [
        dt.datetime(2027, 1, 15, 2, 5, tzinfo=UTC), dt.datetime(2027, 1, 15, 2, 9, tzinfo=UTC)]
    assert NIGHT.went_past(SINCE, 99, repo="o/r", run=runs, trigger="") == [
        dt.datetime(2027, 1, 15, 2, 9, tzinfo=UTC)]


@pytest.mark.parametrize("named", ["github-actions[bot]", "GitHub-Actions[bot]",
                                   " github-actions[bot] "])
def test_a_trigger_that_names_the_workflow_s_own_token_stops_every_run_that_asks(
        named, monkeypatch, tmp_path):
    """The workflow's own token dispatches the hotfix a merge starts (#982). Named as the trigger,
    every merge would be the night's, with no go: the run stops, and says how to mend it."""
    for event in ("workflow_dispatch", "schedule"):
        with pytest.raises(NIGHT.Stop) as stopped:
            NIGHT.triggered(event, 1, "github-actions[bot]", named)
        said = str(stopped.value)
        assert "`NIGHTLY_TRIGGER`" in said and "github-actions[bot]" in said
        assert "docs/RELEASING.md" in said
    with pytest.raises(NIGHT.Stop):
        NIGHT.kind_of("workflow_dispatch", 1, "github-actions[bot]", named, "patch", "7")
    with pytest.raises(NIGHT.Stop):
        NIGHT.went_past(SINCE, 99, repo="o/r", run=EventRuns({}), trigger=named)

    def nothing_is_asked(command):
        raise AssertionError(f"asked GitHub before it stopped: {command}")

    monkeypatch.setattr(NIGHT, "_command", nothing_is_asked)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    outputs = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    for command in (["kind"], ["due", "--run", "32"], ["go"]):
        assert NIGHT.main([*command, "--event", "workflow_dispatch", "--attempt", "1",
                           "--actor", "github-actions[bot]", "--trigger", named]) == 1, command
        said = outputs.read_text().splitlines()[-1]
        assert said.startswith("stopped=") and "`NIGHTLY_TRIGGER`" in said, command


#: #1155: the night's trigger is a GitHub App of its own, and GitHub names its bot as the actor of
#: the dispatch the App sends. The slug is an example; the variable names whatever the App's is.
APP_BOT = "beeverforge-nightly[bot]"


@pytest.mark.parametrize("named, actor", [
    (APP_BOT, APP_BOT),
    ("BeeverForge-Nightly[bot]", APP_BOT),
    (APP_BOT, "BEEVERFORGE-NIGHTLY[BOT]"),
], ids=["as GitHub writes it", "the variable in another case", "the actor in another case"])
def test_a_github_app_s_bot_named_in_the_variable_is_the_night_s_trigger(
        named, actor, monkeypatch, capsys):
    """Only `github-actions[bot]` is refused, so an App's bot is a trigger like any login: the
    night's run in `triggered`, `release` in `go`, held to its night in `due`, and its own earlier
    run takes the night."""
    assert NIGHT.triggered("workflow_dispatch", 1, actor, named)
    assert not NIGHT.triggered("workflow_dispatch", 2, actor, named)            # started again
    assert not NIGHT.triggered("workflow_dispatch", 1, "github-actions[bot]", named)   # a merge's
    assert not NIGHT.triggered("workflow_dispatch", 1, "beeverforge-release[bot]", named)
    assert NIGHT.kind_of("workflow_dispatch", 1, actor, named, "patch", "7") == ("nightly", None)

    asked = Asked(role=None)
    environment, started = NIGHT.go("workflow_dispatch", 1, actor, repo="o/r", run=asked,
                                    trigger=named)
    assert environment == "release" and asked.calls == [] and actor in started

    now = dt.datetime(2027, 1, 15, 2, 5, tzinfo=UTC)
    started = ("--event", "workflow_dispatch", "--attempt", "1", "--actor", actor,
               "--trigger", named)
    free = EventRuns({}, this=(32, "2027-01-15T02:05:00Z"))
    assert _due(monkeypatch, capsys, free, now, started) == "due=true\nmissed=2027-01-14\n"
    taken = EventRuns({31: ("2027-01-15T02:01:00Z", "completed", "success", "schedule")},
                      this=(32, "2027-01-15T02:05:00Z"))
    assert _due(monkeypatch, capsys, taken, now, started) == "due=false\nmissed=\n"
    own = EventRuns({31: ("2027-01-15T02:05:00Z", "completed", "failure", "workflow_dispatch")},
                    actors={31: APP_BOT}, this=(32, "2027-01-15T02:06:00Z"))
    assert _due(monkeypatch, capsys, own, now, started) == "due=false\nmissed=\n"


@pytest.mark.parametrize("named", ["github-actions[bot]", "GitHub-Actions[Bot]"])
def test_the_workflow_s_own_bot_is_still_refused_beside_an_app_s(named):
    """#1155 changes who sends the dispatch, not what is refused."""
    with pytest.raises(NIGHT.Stop, match="`NIGHTLY_TRIGGER` names `github-actions\\[bot\\]`"):
        NIGHT.triggered("workflow_dispatch", 1, APP_BOT, named)
    assert NIGHT.triggered("workflow_dispatch", 1, APP_BOT, APP_BOT)
