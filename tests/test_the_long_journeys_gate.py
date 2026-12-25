"""The long journey's workflow and release gate (#35): a final needs a green run on its commit,
and nothing changes until a maintainer turns it on."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts import journey_gate as gate

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SHA = "a" * 40
REPO = "o/r"


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def journey_run(**over) -> dict:
    return {"path": ".github/workflows/e2e-journey.yml", "head_branch": "main",
            "event": "workflow_dispatch", "head_repository": {"full_name": REPO},
            "status": "completed", "conclusion": "success", "html_url": "https://run/1",
            "display_title": f"long journey on {SHA}"} | over


class GitHub:
    """`gh`, in process: the runs of the journey's workflow and the reports they uploaded."""

    def __init__(self, runs=(), artifacts=(), tag_message=None, journey="success"):
        self.runs, self.artifacts, self.tag_message = list(runs), list(artifacts), tag_message
        self.journey = journey
        self.calls: list[list[str]] = []

    def __call__(self, command: list[str]) -> str:
        self.calls.append(command)
        if command[1] != "api":
            return ""
        path = command[2]
        if "/artifacts?" in path:
            name = f"long-journey-report-{SHA}"
            return json.dumps({"artifacts": [{"name": name, "workflow_run": {"id": n}}
                                             for n in self.artifacts]})
        if "/workflows/" in path:
            return json.dumps({"workflow_runs": self.runs})
        if path.endswith("/jobs"):
            return json.dumps({"jobs": [{"name": gate.JOB, "conclusion": self.journey}]})
        if "/actions/runs/" in path:
            return json.dumps(self.runs[int(path.rsplit("/", 1)[1])])
        if "/git/ref/tags/" in path:
            kind = "commit" if self.tag_message is None else "tag"
            return json.dumps({"object": {"type": kind, "sha": "t"}})
        return json.dumps({"message": self.tag_message})

    def started(self) -> list[list[str]]:
        return [c for c in self.calls if c[1:3] == ["workflow", "run"]]


FIXES = "## 0.3.1 (2027-01-01)\n\n### Fixes\n\n- a\n\n### Merged since v0.3.0\n\n- #1\n"
MORE = "## 0.3.1 (2027-01-01)\n\n### New behaviour\n\n- b\n\n### Fixes\n\n- a\n"


def released(github, tag="v0.3.1", value="true", changelog=FIXES) -> str:
    return gate.release(value, tag, SHA, repo=REPO, changelog=changelog, run=github)


@pytest.mark.parametrize("value", ["", "false", "1"])
def test_with_the_gate_off_a_release_says_so_in_one_line_and_asks_nothing(value):
    github = GitHub()
    said = released(github, value=value)
    assert "gate is off" in said and "\n" not in said and github.calls == []


def test_a_final_whose_commit_has_a_green_run_is_published():
    assert "https://run/1" in released(GitHub([journey_run()], [0]))


def test_a_candidate_is_not_held():
    assert "candidate" in released(GitHub(), tag="v0.3.1-rc.1")


@pytest.mark.parametrize("other", [
    {"conclusion": "failure"}, {"status": "in_progress", "conclusion": None},
    {"head_branch": "somebody/branch"}, {"event": "pull_request"},
    {"path": ".github/workflows/other.yml"}, {"head_repository": {"full_name": "fork/r"}}])
def test_a_report_of_a_run_that_is_not_ours_or_not_green_is_refused(other):
    with pytest.raises(gate.Stop, match="no green long journey run"):
        released(GitHub([journey_run(**other)], [0]))


def test_a_successful_run_whose_journey_was_skipped_is_not_green():
    with pytest.raises(gate.Stop):
        released(GitHub([journey_run()], [0], journey="skipped"))


def test_a_refusal_names_the_run_to_look_at_or_how_to_start_one():
    with pytest.raises(gate.Stop, match=r"failure: https://run/1.*gh workflow run e2e-journey"):
        released(GitHub([journey_run(conclusion="failure")], [0]))
    with pytest.raises(gate.Stop, match=rf"-f candidate={SHA}.*do not push the tag again"):
        released(GitHub())


def test_a_run_that_cannot_be_read_is_not_green(monkeypatch, capsys):
    monkeypatch.setattr(gate.nightly, "_command", lambda command: "<html>")
    monkeypatch.setattr(gate.release, "__kwdefaults__",
                        {**gate.release.__kwdefaults__, "run": lambda c: "<html>"})
    assert gate.main(["release", "--gate", "true", "--tag", "v0.3.1", "--sha", SHA]) == 1
    assert "no JSON" in capsys.readouterr().err


def test_a_hotfix_is_held_too_and_passes_by_a_line_of_its_tag_alone():
    with pytest.raises(gate.Stop):
        released(GitHub(tag_message="BeeverForge 0.3.1"))
    said = released(GitHub(tag_message="BeeverForge 0.3.1\n\nJourney-override: data loss, #9\n"))
    assert "WITHOUT A GREEN LONG JOURNEY" in said and "data loss, #9" in said


def test_the_override_is_refused_for_a_release_that_carries_more_than_fixes():
    github = GitHub(tag_message="x\n\nJourney-override: hurry")
    with pytest.raises(gate.Stop, match="fixes only"):
        released(github, changelog=MORE)


class Clock:
    def __init__(self, on_sleep=lambda: None):
        self.now, self.on_sleep = 0.0, on_sleep

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.on_sleep()


def waited(github, clock, runner="true") -> str:
    return gate.wait(SHA, repo=REPO, runner=runner, run=github, sleep=clock.sleep,
                     clock=clock.clock, timeout=3600, grace=300, poll=60)


def test_the_night_waits_for_the_run_under_way_and_starts_no_second_one():
    github = GitHub([journey_run(status="in_progress", conclusion=None)])
    clock = Clock()

    def finish():
        if clock.now >= 900:
            github.runs, github.artifacts = [journey_run()], [0]

    clock.on_sleep = finish
    assert waited(github, clock) == "https://run/1"
    assert github.started() == []


def test_the_night_starts_one_run_on_its_commit_when_none_showed_up():
    github = GitHub()
    with pytest.raises(gate.Stop, match="within 60 minutes"):
        waited(github, Clock())
    assert github.started() == [["gh", "workflow", "run", "e2e-journey.yml", "--repo", REPO,
                                 "--ref", "main", "-f", f"candidate={SHA}"]]


@pytest.mark.parametrize("answer", ["{}", "[]", '{"artifacts": [{}]}', "<html>"])
def test_an_answer_of_another_shape_is_asked_again_and_ends_as_a_stop(answer):
    asked, clock = [], Clock()

    def odd(command):
        asked.append(command)
        return answer

    with pytest.raises(gate.Stop, match="within 60 minutes"):
        waited(odd, clock)
    assert len(asked) > 10 and all(c[1] == "api" for c in asked)      # and nothing was started
    with pytest.raises(gate.Stop):
        released(odd)


def test_a_start_that_failed_is_tried_again_after_another_grace():
    github, clock, tried = GitHub(), Clock(), []

    def flaky(command):
        if command[1:3] == ["workflow", "run"]:
            tried.append(clock.now)
            if len(tried) == 1:
                raise gate.Stop("gh: the network is down")
        return github(command)

    with pytest.raises(gate.Stop, match="within 60 minutes"):
        waited(flaky, clock)
    assert len(tried) == 2 and tried[1] - tried[0] >= 300


def test_a_red_run_stops_the_night_and_is_not_tried_again():
    github = GitHub([journey_run(conclusion="failure")])
    with pytest.raises(gate.Stop, match="not green.*https://run/1"):
        waited(github, Clock())
    assert github.started() == []


def test_with_the_gate_on_and_no_runner_the_night_stops_at_once():
    github, clock = GitHub(), Clock()
    with pytest.raises(gate.Stop, match="LONG_JOURNEY_RUNNER"):
        waited(github, clock, runner="")
    assert clock.now == 0 and github.started() == []


def test_the_override_of_the_night_is_for_a_hotfix_only():
    github = GitHub()
    said, override = gate.night("true", SHA, "patch", " data\nloss ", repo=REPO, runner="",
                                run=github)
    assert override == "data loss" and "without a green" in said
    with pytest.raises(gate.Stop):
        gate.night("true", SHA, "nightly", "hurry", repo=REPO, runner="", run=github)


def git_of(version: str, before: str, held: str = "  origin/main\n"):
    def run(command):
        if command[1] == "show":
            declared = before if command[2].split(":")[0].endswith("^") else version
            return f'[project]\nversion = "{declared}"\n'
        if command[1] == "rev-parse":
            return SHA + "\n"
        return held
    return run


def planned(event, run=None, ref="refs/heads/main", candidate="", runner="true") -> dict:
    return gate.plan(event, ref, SHA, candidate, runner, run=run or git_of("0.3.1", "0.3.1.dev0"))


def test_with_no_runner_the_journey_is_skipped_and_says_why():
    found = planned("push", runner="")
    assert found["run"] == found["dispatch"] == "false" and "LONG_JOURNEY_RUNNER" in found["why"]


def test_the_commit_about_to_be_tagged_a_candidate_tag_and_a_request_start_it():
    assert planned("push")["run"] == "true"
    for same_or_dev in (git_of("0.3.1", "0.3.1"), git_of("0.3.2.dev0", "0.3.1")):
        assert planned("push", same_or_dev)["run"] == "false"
    tagged = planned("push", ref="refs/tags/v0.3.1-rc.1")
    assert (tagged["dispatch"], tagged["run"]) == ("true", "false")
    for asked_for in ("", SHA):
        asked = planned("workflow_dispatch", candidate=asked_for)
        assert (asked["run"], asked["dispatch"], asked["sha"]) == ("true", "false", SHA)


@pytest.mark.parametrize("named", ["v0.3.1-rc.1", SHA[:9]])
def test_a_request_by_a_tag_or_a_short_sha_starts_the_run_named_for_the_commit(named):
    """The night finds a commit's run by the whole sha in its name."""
    asked = planned("workflow_dispatch", candidate=named)
    assert (asked["run"], asked["dispatch"], asked["sha"]) == ("false", "true", SHA)


@pytest.mark.parametrize("event, more", [
    ("workflow_dispatch", {"run": git_of("0.3.1", "0.3.0", held="  origin/a-branch\n")}),
    ("workflow_dispatch", {"ref": "refs/heads/a-branch"}),
    ("workflow_dispatch", {"candidate": "--upload-pack=x"}),
    ("pull_request", {})])
def test_code_that_was_not_merged_here_is_never_run(event, more):
    with pytest.raises(gate.Stop):
        planned(event, **more)


def test_the_run_is_linked_from_the_release_s_tracking_issue():
    calls = []

    def github(command):
        calls.append(command)
        if command[2] == "list":
            return json.dumps([{"number": 7, "title": "Release 0.3.1"},
                               {"number": 9, "title": "Release 0.3.1-rc.1"}])
        return ""

    assert "#7" in gate.report("0.3.1", SHA, "failure", "https://run/1", repo=REPO, run=github)
    assert calls[-1][3] == "7" and "NOT green (failure): " not in calls[-1][-1]
    assert "NOT green (failure)" in calls[-1][-1] and "https://run/1" in calls[-1][-1]


# ── the workflows ────────────────────────────────────────────────────────────────────────────


def test_the_journey_s_workflow_runs_on_the_project_s_runner_and_guards_the_credential():
    workflow = load("e2e-journey.yml")
    on = workflow[True]
    assert set(on) == {"push", "workflow_dispatch"}
    assert on["push"] == {"branches": ["main"], "tags": ["v*-rc*"], "paths": ["CHANGELOG.md"]}
    assert workflow["permissions"] == {}
    assert workflow["run-name"] == gate.TITLE.format(sha="${{ inputs.candidate || github.sha }}")
    jobs = workflow["jobs"]
    journey = jobs["journey"]
    assert journey["name"] == gate.JOB
    assert journey["runs-on"] == ["self-hosted", "long-journey"]
    assert journey["timeout-minutes"] == 360 and journey["environment"] == "long-journey"
    assert journey["if"] == "needs.plan.outputs.run == 'true'"
    assert journey["permissions"] == {"contents": "read"}
    assert "make e2e-journey" in str(journey["steps"])
    for name, job in jobs.items():
        assert ("secrets." in str(job)) is (name == "journey"), name
        assert (job["runs-on"] == "ubuntu-latest") is (name != "journey"), name
    upload, = [s for s in journey["steps"] if "upload-artifact" in s.get("uses", "")]
    assert upload["if"] == "always()"
    assert upload["with"]["name"] == gate.ARTIFACT.format(sha="${{ needs.plan.outputs.sha }}")
    for job in jobs.values():
        for step in job["steps"]:
            if "uses" in step:
                assert re.search(r"@[0-9a-f]{40}$", step["uses"]), step["uses"]


def test_nothing_is_published_before_the_gate():
    jobs = load("release.yml")["jobs"]

    def waits_for_the_contract(name):
        needs = jobs[name].get("needs", [])
        needs = [needs] if isinstance(needs, str) else needs
        return "contract" in needs or any(waits_for_the_contract(n) for n in needs)

    for name in ("base_image", "images", "release", "pypi"):
        assert waits_for_the_contract(name), name
    assert any("journey_gate release" in s.get("run", "") for s in jobs["contract"]["steps"])


def _as_the_runner(tmp_path: Path, step: dict, values: dict, *, answer: str = "",
                   code: int = 0, answers: dict[str, str] | None = None,
                   more: dict[str, str] | None = None) -> tuple[str, list[str]]:
    """A step's `run`, under bash, with every expression of its `env` answered from `values` ("" as
    GitHub answers an unset variable) and `gh` and `git` that write down what they are asked and say
    the one of `answers` whose words are in the call, else `answer`. `more` is the runner's own
    environment."""
    tools = tmp_path / "bin"
    tools.mkdir(exist_ok=True)
    log = tmp_path / "calls"
    log.write_text("")
    for name in ("gh", "git"):
        (tools / name).write_text(f'#!/bin/sh\nprintf "{name}"  >> "{log}"\n'
                                  f'printf " [%s]" "$@" >> "{log}"\necho >> "{log}"\n'
                                  + 'case "$*" in\n'
                                  + "".join(f"*'{words}'*) printf '%s' '{said}' ;;\n"
                                            for words, said in (answers or {}).items())
                                  + f"*) printf '%s' '{answer}' ;;\nesac\n")
        (tools / name).chmod(0o755)
    if not (tools / "python3").exists():
        (tools / "python3").symlink_to(sys.executable)
    env = {key: values.get(found[1], "") if (found := re.fullmatch(r"\$\{\{ (\S+) \}\}", str(v)))
           else str(v) for key, v in step.get("env", {}).items()}
    env |= {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "GITHUB_REPOSITORY": REPO,
            "PYTHONPATH": str(ROOT), "GITHUB_REF_NAME": "v0.3.1", "GITHUB_SHA": SHA,
            "GITHUB_OUTPUT": str(tmp_path / "out")} | (more or {})
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=ROOT, env=env,
                          capture_output=True, text=True)
    assert done.returncode == code, done.stderr
    return done.stdout, log.read_text().splitlines()


def test_with_both_variables_unset_each_gate_step_says_one_line_and_asks_nothing(tmp_path):
    night = load("nightly-release.yml")["jobs"]["long_journey"]
    # never skipped: a skipped job would skip the tag
    assert "if" not in night and [s.get("id") for s in night["steps"]] == [None, "gate"]
    release, = [s for s in load("release.yml")["jobs"]["contract"]["steps"]
                if "journey_gate" in s.get("run", "")]
    for step in (night["steps"][1], release):
        said, calls = _as_the_runner(tmp_path, step, {})
        assert len(said.strip().splitlines()) == 1 and "gate is off" in said
        assert calls == []


def test_with_the_gate_on_the_nights_step_writes_the_override_and_says_it(tmp_path):
    """The step as the workflow has it: its expressions, its output and the tracking issue."""
    step = load("nightly-release.yml")["jobs"]["long_journey"]["steps"][1]
    none = json.dumps({"artifacts": [], "workflow_runs": []})
    on = {"vars.LONG_JOURNEY_GATE": "true", "needs.version.outputs.sha": SHA,
          "needs.plan.outputs.issue": "7"}
    _, calls = _as_the_runner(tmp_path, step, on | {
        "needs.plan.outputs.kind": "patch", "inputs.without_journey": "data loss"}, answer=none)
    assert "override=data loss\n" in (tmp_path / "out").read_text()
    [said] = [c for c in calls if c.startswith("gh [issue] [comment] [7]")]
    assert "hotfix by override:** data loss" in said and any(SHA in c for c in calls)

    (tmp_path / "out").unlink()
    _, calls = _as_the_runner(tmp_path, step, on | {"needs.plan.outputs.kind": "nightly"},
                              answer=none, code=1)
    assert not (tmp_path / "out").exists()
    assert any(c.startswith("gh [issue] [comment] [7]") and "Nothing was tagged" in c
               for c in calls)


def test_with_no_override_the_tag_is_made_as_before(tmp_path):
    step, = [s for s in load("nightly-release.yml")["jobs"]["tag"]["steps"]
             if s.get("name") == "tag the merge commit"]
    values = {"steps.app.outputs.app-slug": "app"}
    step = step | {"env": step["env"] | {"TAG": "v0.3.1", "SHA": SHA, "VERSION": "0.3.1"}}
    step["run"] = step["run"].replace("python3 scripts/nightly_release.py push", "git push")
    _, calls = _as_the_runner(tmp_path, step, values)
    assert f"git [tag] [-a] [v0.3.1] [{SHA}] [-m] [BeeverForge 0.3.1]" in calls
    _, calls = _as_the_runner(tmp_path, step, values
                              | {"needs.long_journey.outputs.override": "data loss"})
    assert (f"git [tag] [-a] [v0.3.1] [{SHA}] [-m] [BeeverForge 0.3.1] [-m] "
            f"[Journey-override: data loss]") in calls


#: The nightly release's steps as they were before the gate. Its one addition is a job of its own,
#: between the rehearsal and the tag.
BEFORE = {
    "version": [None, "rerun", None, None, "still", "reopen", "app", "first", "again", "second",
                None, "left", None],
    "rehearse": [None, None, None],
    "tag": [None, "rerun", "app", None, "published", None],
    "after": [None, "rerun", None, None, "app", "merge", None],
}


def test_the_release_s_own_jobs_keep_their_steps_in_their_order():
    jobs = load("nightly-release.yml")["jobs"]
    assert {name: [s.get("id") for s in jobs[name]["steps"]] for name in BEFORE} == BEFORE


# ── the journey's own steps, as the workflow has them ────────────────────────


def _step(workflow: str, job: str, **named) -> dict:
    (key, value), = named.items()
    step, = [s for s in load(workflow)["jobs"][job]["steps"] if s.get(key) == value]
    return step


@pytest.mark.parametrize("event, ref, candidate, said", [
    ("push", "refs/tags/v0.3.1-rc.1", "", {"run": "false", "dispatch": "true", "sha": SHA}),
    ("workflow_dispatch", "refs/heads/main", "v0.3.1-rc.1",
     {"run": "false", "dispatch": "true", "sha": "b" * 40}),
    ("workflow_dispatch", "refs/heads/main", "b" * 40,
     {"run": "true", "dispatch": "false", "sha": "b" * 40, "version": "0.3.1"})])
def test_the_plan_step_as_the_workflow_has_it(tmp_path, event, ref, candidate, said):
    _as_the_runner(tmp_path, _step("e2e-journey.yml", "plan", id="plan"),
                   {"vars.LONG_JOURNEY_RUNNER": "true", "inputs.candidate": candidate},
                   answers={"rev-parse": "b" * 40, "branch -r": "  origin/main",
                            "show": 'version = "0.3.1"'},
                   more={"GITHUB_EVENT_NAME": event, "GITHUB_REF": ref})
    outputs = dict(line.split("=", 1) for line in (tmp_path / "out").read_text().splitlines())
    assert said.items() <= outputs.items()


def test_the_dispatch_step_as_the_workflow_has_it(tmp_path):
    _, calls = _as_the_runner(tmp_path, _step("e2e-journey.yml", "dispatch", name="start the run"),
                              {"needs.plan.outputs.sha": SHA})
    assert calls == [f"gh [workflow] [run] [e2e-journey.yml] [--repo] [{REPO}] [--ref] [main] "
                     f"[-f] [candidate={SHA}]"]


def test_the_report_step_as_the_workflow_has_it(tmp_path):
    step = _step("e2e-journey.yml", "report", name="link it")
    step = step | {"env": step["env"] | {"RUN": "https://run/1"}}
    _, calls = _as_the_runner(
        tmp_path, step, {"needs.plan.outputs.version": "0.3.1", "needs.plan.outputs.sha": SHA,
                         "needs.journey.result": "failure"},
        answers={"issue list": '[{"number": 7, "title": "Release 0.3.1"}]'})
    said = "\n".join(calls)
    assert "gh [issue] [comment] [7]" in said
    assert "NOT green (failure)" in said and "https://run/1" in said


def _minutes(said: str) -> int:
    assert said.endswith("m"), said
    return int(said[:-1])


def test_the_harness_s_time_limit_and_the_steps_around_it_fit_in_the_job_s_cap():
    from tests.journey.long import core

    job = load("e2e-journey.yml")["jobs"]["journey"]
    harness, = [s for s in job["steps"] if "make e2e-journey" in s.get("run", "")]
    found = re.search(r"\btimeout --kill-after=(\S+) (\S+) make e2e-journey\b", harness["run"])
    kill, limit = _minutes(found[1]), _minutes(found[2])
    around = [s for s in job["steps"] if s is not harness]
    assert all("timeout-minutes" in s for s in around), "a step with no cap may take the job's all"
    assert limit + kill + sum(s["timeout-minutes"] for s in around) <= job["timeout-minutes"]
    # and the harness ends its own clean-up before it would be killed, with room for the report
    assert core.CLEANUP_SECONDS <= (kill - 5) * 60


# ── whoever gives a hotfix's go is told ──────────────────────────────────────


def test_a_notice_that_cannot_be_posted_says_why_the_hotfix_stopped(tmp_path, monkeypatch):
    def down(argv, **_):
        raise gate.Stop("GitHub did not\nanswer")

    monkeypatch.setattr(gate.nightly, "_command", down)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    assert gate.main(["notice", "--gate", "true", "--kind", "patch",
                      "--without", "data loss", "--issue", "7"]) == 1
    assert (tmp_path / "out").read_text() == "stopped=GitHub did not answer\n"
    plan = load("nightly-release.yml")["jobs"]["plan"]
    told = _step("nightly-release.yml", "plan", name="the go is told of a hotfix without the "
                                                     "long journey")
    assert f"steps.{told['id']}.outputs.stopped" in plan["outputs"]["stopped"]


def test_the_go_of_a_hotfix_without_the_journey_is_told_before_it_is_given(tmp_path):
    jobs = load("nightly-release.yml")["jobs"]
    # `go` waits for the whole of `plan`, so what `plan` writes is there before the approval
    assert jobs["go"]["needs"] == "plan"
    ids = [s.get("id") for s in jobs["plan"]["steps"]]
    step = _step("nightly-release.yml", "plan", name="the go is told of a hotfix without the "
                                                     "long journey")
    assert jobs["plan"]["steps"].index(step) > ids.index("track")
    assert "vars.LONG_JOURNEY_GATE == 'true'" in step["if"]
    assert "inputs.without_journey != ''" in step["if"]
    values = {"vars.LONG_JOURNEY_GATE": "true", "steps.kind.outputs.kind": "patch",
              "inputs.without_journey": "data loss", "steps.track.outputs.issue": "7"}

    said, calls = _as_the_runner(tmp_path, step, values,
                                 more={"GITHUB_STEP_SUMMARY": str(tmp_path / "summary")})
    assert "data loss" in (tmp_path / "summary").read_text()
    [comment] = [c for c in calls if c.startswith("gh [issue] [comment] [7]")]
    assert "without a green long journey:** data loss" in "\n".join(calls) and comment
    assert "data loss" in said

    for off in ({"vars.LONG_JOURNEY_GATE": ""}, {"steps.kind.outputs.kind": "nightly"},
                {"inputs.without_journey": "  "}):
        _, calls = _as_the_runner(tmp_path, step, values | off)
        assert calls == [], off
