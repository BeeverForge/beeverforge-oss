"""An OSS recommendation can only follow publication, and cannot change it (#1496)."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from scripts import nightly_release as nightly
from scripts import nightly_semver as pilot

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"
RUN = {"id": 45, "created_at": "2026-12-24T02:05:00Z"}
DURING = datetime(2026, 12, 24, 3, tzinfo=UTC)


def issue(kind="nightly"):
    body = nightly.tracking_body(
        kind=kind, sha="a" * 40, previous="v0.3.14", started="by itself", why="",
        reason="new behaviour", where=f"https://github.com/{pilot.REPO}/actions/runs/45")
    return {"title": "Release 0.3.15", "user": {"login": "github-actions[bot]"}, "body": body}


def test_only_the_finished_nightly_is_an_input():
    def load(name):
        return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))

    workflow = load("nightly-semver.yml")
    release = load("nightly-release.yml")
    assert workflow[True] == {"workflow_run": {
        "workflows": [release["name"]], "types": ["completed"], "branches": ["main"]}}
    assert release["jobs"]["tag"]["name"] == pilot.TAG_JOB
    assert workflow["permissions"] == {}
    job, = workflow["jobs"].values()
    assert job["permissions"] == {"actions": "read", "issues": "read", "contents": "read"}
    assert "environment" not in job
    for condition in ("workflow_run.conclusion == 'success'", "workflow_run.run_attempt == 1",
                      "github.run_attempt == 1", "head_repository.full_name == github.repository",
                      "workflow_run.event == 'schedule'", "workflow_run.event == 'workflow_dispatch'"):
        assert condition in job["if"]
    checkout, prepare, install, compare, send = job["steps"]
    assert checkout["with"] == {"ref": "${{ github.sha }}", "fetch-depth": 0, "persist-credentials": False}
    assert [s["run"] for s in (prepare, compare, send)] == [
        "python3 -m scripts.nightly_semver " + mode for mode in ("prepare", "compare", "send")]
    for step in (install, compare, send):
        assert step["if"] == "steps.publication.outputs.ready == 'true'"
    assert "CLAUDE_CODE_OAUTH_TOKEN" in compare["env"]
    assert set(send["env"]) == {"NIGHTLY_TEAMS_WEBHOOK"}
    assert "NIGHTLY_TEAMS_WEBHOOK" not in str(job["steps"][:-1])
    assert "RELEASE_APP" not in str(workflow)


def test_the_exact_tracking_issue_of_a_nightly_or_nothing():
    other = {**issue(), "user": {"login": "author"}}
    candidate = {**issue(), "title": "Release 0.4.0-rc.1"}
    assert pilot.publication(45, [issue("patch"), other, candidate]) is None
    assert pilot.publication(4, [issue()]) is None
    assert pilot.publication(45, [issue(), issue()]) is None
    assert pilot.publication(45, [issue(), other]) == ("0.3.14", "0.3.15")


@pytest.mark.parametrize("jobs", [[], [{"name": pilot.TAG_JOB, "conclusion": "skipped"}],
                                  [{"name": pilot.TAG_JOB, "conclusion": "failure"}]])
def test_nothing_published_asks_for_no_notes(tmp_path, monkeypatch, jobs):
    def api(path):
        assert path.startswith("actions/runs/45/jobs")
        return [{"jobs": jobs}]

    monkeypatch.setattr(pilot, "github", api)
    assert not pilot.prepare(RUN, tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(("base", "impact", "expected"), [
    ("0.3.15", "breaking", "v0.4.0 (minor)"),
    ("0.3.15", "milestone", "v0.4.0 (minor)"),
    ("0.3.15", "feature", "v0.3.16 (patch)"),
    ("1.3.15", "breaking", "v2.0.0 (major)"),
    ("1.3.15", "feature", "v1.4.0 (minor)"),
    ("1.3.15", "fix", "v1.3.16 (patch)"),
    ("1.3.15", "none", "sem release"),
    ("1.3.15", "review", "revisão necessária"),
])
def test_version_is_calculated_from_the_previous_final(base, impact, expected):
    assert pilot.recommendation(base, impact) == expected


def test_a_published_tag_through_to_the_teams_request(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def git(*args):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", *args], check=True)

    git("init", "-b", "main")
    notes = tmp_path / "CHANGELOG.md"
    notes.write_text("## 0.3.15 (2026-12-21)\n### Highlights\nNew capability\n"
                     "### Merged since v0.3.14\n- #1 A feature\n## 0.3.14\nOld release\n")
    git("add", "CHANGELOG.md")
    git("commit", "-m", "The package declares 0.3.15")
    git("tag", "v0.3.15")
    notes.write_text("A later change on main")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    for key in ("GITHUB_STEP_SUMMARY", "GITHUB_EVENT_PATH", "GITHUB_OUTPUT"):
        monkeypatch.setenv(key, str(tmp_path / key))
    (tmp_path / "GITHUB_EVENT_PATH").write_text(json.dumps({"workflow_run": RUN}))
    monkeypatch.setenv("NIGHTLY_TEAMS_WEBHOOK", "https://example.invalid/secret")

    def github(path):
        if path.startswith("actions/runs/45/jobs"):
            return [{"jobs": [{"name": pilot.TAG_JOB, "conclusion": "success"}]}]
        assert path.startswith("issues?") and RUN["created_at"] in path
        return [[], [issue()]]

    monkeypatch.setattr(pilot, "github", github)
    pilot.main("prepare", now=DURING)
    assert (tmp_path / "GITHUB_OUTPUT").read_text().strip() == "ready=true"

    def external(args, **kwargs):
        if args[0] == "curl":
            assert "secret" not in str(args) and "secret" in kwargs["input"]
            assert "--location" not in args and "@card.json" in args
            return subprocess.CompletedProcess(args, 0, "202")
        assert args[args.index("--model") + 1] == "opus" and "--restricted" in args
        assert "New capability" in kwargs["input"] and "#1 A feature" in kwargs["input"]
        assert "Old release" not in kwargs["input"] and "later change" not in kwargs["input"]
        return subprocess.CompletedProcess(args, 0, json.dumps({
            "modelUsage": {"claude-opus-5": {}}, "is_error": False,
            "structured_output": {"impact": "milestone"}, "result": "private model text"}))

    monkeypatch.setattr(subprocess, "run", external)
    pilot.main("compare", now=DURING)
    pilot.main("send", now=DURING)
    message = json.loads((tmp_path / "card.json").read_bytes())
    assert message["attachments"][0]["content"]["type"] == "AdaptiveCard"
    assert "v0.3.15" in str(message) and "v0.4.0 (minor)" in str(message)
    assert "secret" not in str(message) and "private model text" not in str(message)
    assert "v0.4.0" in (tmp_path / "GITHUB_STEP_SUMMARY").read_text(encoding="utf-8")
    assert notes.read_text() == "A later change on main"


@pytest.mark.parametrize("answer", ["bad JSON", "{}", '{"modelUsage":{"claude-sonnet-5":{}},"is_error":false,"structured_output":{"impact":"breaking"}}'])
def test_untrusted_or_incomplete_assessments_never_guess_a_patch(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 0, answer))
    assert pilot.classify("A change", tmp_path) == "review"


def test_rejected_card_does_not_disclose_the_url(tmp_path, monkeypatch):
    monkeypatch.setenv("NIGHTLY_TEAMS_WEBHOOK", "https://example.invalid/private")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 0, "302"))
    with pytest.raises(SystemExit, match="^Teams did not accept the OSS comparison$"):
        pilot.main("send", now=DURING)


def test_expiry_stops_even_a_send_prepared_earlier(monkeypatch):
    monkeypatch.delenv("RUNNER_TEMP", raising=False)
    assert pilot.END == datetime(2026, 12, 30, 23, 10, 29, tzinfo=UTC)
    for mode in ("prepare", "compare", "send"):
        for now in (pilot.END, pilot.END + timedelta(days=1)):
            pilot.main(mode, now=now)
