"""A fixed release of a pinned tool opens its own issue, and nothing waits by hand (#770).

WHAT WAS WRONG. #770 stayed open for releases of other projects' tools: a Compose and a buildx
with two fixed Go modules, and an npm and a node-gyp that accept tar 8. Nobody could act until they
existed, and only a person reading the issue would have noticed that they did.

`scripts/pins_watch.py` decides from data it is given, so these ask it with no network. The pins are
read from the files of this tree that build the images, and the workflow that runs the script every
week is read for what it may write and how.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from scripts import pins_watch as watch

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "pins-watch.yml"
BUILDX, COMPOSE, TAR = watch.WAITS


def gomod(version: str, module: str = BUILDX.module, extra: str = "") -> str:
    return (f"module github.com/docker/buildx\n\ngo 1.26\n\nrequire (\n"
            f"\texample.com/other v9.9.9\n\t{module} {version} // indirect\n)\n{extra}")


def release(tag: str, **flags) -> dict:
    return {"tag_name": tag, "draft": False, "prerelease": False, **flags}


def decided(releases: list[dict], mods: dict[str, str], pin: str = "v0.39.1") -> watch.Verdict:
    return watch.decide_plugin(BUILDX, pin, releases, mods.__getitem__)


# ── the plugins ─────────────────────────────────────────────────────────────────────────────────


def test_no_release_newer_than_the_pin_is_nothing_to_do():
    verdict = decided([release("v0.39.1"), release("v0.38.9")], {"v0.39.1": gomod("v0.2.0")})
    assert (verdict.state, verdict.body) == ("waiting", "")


def test_a_newer_release_without_the_fix_is_nothing_to_do():
    verdict = decided([release("v0.40.0")],
                      {"v0.39.1": gomod("v0.2.0"), "v0.40.0": gomod("v0.2.9")})
    assert verdict.state == "waiting"


def test_a_newer_release_with_the_fix_says_what_to_do():
    # v0.100.0 is above v0.39.1 as numbers and below it as text
    verdict = decided([release("v0.100.0")],
                      {"v0.39.1": gomod("v0.2.0"), "v0.100.0": gomod("v0.3.0")})
    assert verdict.state == "due"
    for said in ("from v0.39.1 to v0.100.0", "`github.com/moby/go-archive` v0.3.0",
                 "SHA-256 digests of both platforms", "--scanners vuln --severity HIGH,CRITICAL",
                 "/usr/local/lib/docker/cli-plugins/", "listed in the PR",
                 "changes/<this issue>.security.md", "`buildx` entry is removed"):
        assert said in verdict.body, said


def test_the_module_is_compared_as_numbers():
    assert watch.carries_fix(gomod("v0.10.0"), BUILDX.module, "0.3.0")
    assert not watch.carries_fix(gomod("v0.3.0"), BUILDX.module, "0.20.0")


@pytest.mark.parametrize("flags", [{"prerelease": True}, {"draft": True}])
def test_a_pre_release_and_a_draft_are_ignored(flags):
    mods = {"v0.39.1": gomod("v0.2.0")}             # asking for another tag's go.mod would raise
    assert decided([release("v0.40.0", **flags), release("v0.40.0-rc1")], mods).state == "waiting"


def test_a_pin_that_already_has_the_fix_is_done_and_its_entry_can_go():
    verdict = decided([release("v0.41.0")], {"v0.40.0": gomod("v0.3.1")}, pin="v0.40.0")
    assert (verdict.state, verdict.body) == ("done", "")
    assert "remove this entry" in verdict.line


def test_a_module_the_build_no_longer_has_counts_as_fixed():
    without = gomod("v1.0.0", module="example.com/unrelated")
    assert watch.module_version(without, BUILDX.module) is None
    verdict = decided([release("v0.40.0")], {"v0.39.1": gomod("v0.2.0"), "v0.40.0": without})
    assert verdict.state == "due" and "no `github.com/moby/go-archive` at all" in verdict.body


@pytest.mark.parametrize("line", [
    f"replace {BUILDX.module} => {BUILDX.module} v0.2.0\n",
    f"replace (\n\t{BUILDX.module} v0.3.0 => {BUILDX.module} v0.2.0\n)\n",
])
def test_a_replace_line_is_the_version_that_is_built(line):
    assert not watch.carries_fix(gomod("v0.3.0", extra=line), BUILDX.module, "0.3.0")


def test_a_replace_of_another_version_changes_nothing():
    line = f"replace {BUILDX.module} v0.1.0 => {BUILDX.module} v0.1.1\n"
    assert watch.module_version(gomod("v0.3.0", extra=line), BUILDX.module) == "v0.3.0"


@pytest.mark.parametrize("text", [
    gomod("v0.3.0", extra=f"replace {BUILDX.module} => ../fork\n"),
    "<html>rate limited</html>",
])
def test_an_answer_that_cannot_be_decided_from_is_an_error(text):
    with pytest.raises(watch.Unreadable):
        watch.carries_fix(text, BUILDX.module, "0.3.0")


@pytest.mark.parametrize("version,fixed", [
    ("v0.61.9", False), ("v0.62.0", True), ("v0.62.0-rc.1", False),
    ("v0.62.0-20260101000000-abcdefabcdef", False), ("v0.62.1-0.20260101000000-abcdefabcdef", True),
])
def test_a_version_before_the_fixed_one_is_not_the_fix(version, fixed):
    assert watch.carries_fix(gomod(version, module=COMPOSE.module), COMPOSE.module, "0.62.0") is fixed


def test_the_compose_issue_names_the_cli_image_too():
    mods = {"v5.8.1": gomod("v0.60.0", module=COMPOSE.module),
            "v5.9.0": gomod("v0.62.0", module=COMPOSE.module)}
    verdict = watch.decide_plugin(COMPOSE, "v5.8.1", [release("v5.9.0")], mods.__getitem__)
    assert verdict.state == "due" and "docker/cli.Dockerfile" in verdict.body


# ── tar ─────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("spec,allows", [
    ("^7.5.4", False), ("~7.5", False), ("7.x", False), (">=7 <8", False), ("<=8.0.1", False),
    ("8.0.1", False), ("6.0.0 - 7.9.9", False), ("^8.0.0", True), ("^7.5.4 || ^8.0.0", True),
    (">= 7.0.0", True), ("*", True), ("8", True), ("~8.0.0", True), ("7 - 8", True),
])
def test_a_range_is_read_for_whether_it_allows_the_fixed_tar(spec, allows):
    assert watch.allows_at_least(spec, "8.0.2") is allows


def manifests(npm: str, node_gyp: str) -> dict[str, dict]:
    return {"npm": {"version": "13.0.0", "dependencies": {"tar": npm}},
            "node-gyp": {"version": "14.0.0", "dependencies": {"tar": node_gyp}}}


@pytest.mark.parametrize("npm,node_gyp", [("^7.5.4", "^7.5.4"), ("^8.0.2", "^7.5.4"),
                                          ("^7.5.4", "^8.0.2")])
def test_tar_waits_until_both_npm_and_node_gyp_accept_8(npm, node_gyp):
    verdict = watch.decide_dependency(TAR, "7.5.24", manifests(npm, node_gyp),
                                      lambda: pytest.fail("asked for tar before it was due"))
    assert verdict.state == "waiting"


def test_tar_is_due_once_both_accept_8():
    verdict = watch.decide_dependency(TAR, "7.5.24", manifests("^8.0.2", "^7 || ^8"),
                                      lambda: "8.1.0")
    assert verdict.state == "due"
    for said in ("from 7.5.24 to 8.1.0", "npm 13.0.0", "node-gyp 14.0.0", "TAR_SHA256",
                 "changes/<this issue>.security.md", "`tar` entry is removed"):
        assert said in verdict.body, said


def test_a_tar_pin_already_on_8_is_done():
    assert watch.decide_dependency(TAR, "8.0.2", {}, lambda: "").state == "done"


# ── the pins, the fetches and the issues ────────────────────────────────────────────────────────


def test_the_pins_are_read_from_the_files_that_build_the_images(tmp_path):
    (tmp_path / "docker").mkdir()
    (tmp_path / watch.WORKER).write_text(
        "ARG COMPOSE_VERSION=v9.1.2\nARG BUILDX_VERSION=v0.77.3\nFROM x\nARG BUILDX_VERSION\n")
    (tmp_path / watch.TAR_SCRIPT).write_text("set -eu\nTAR_VERSION=7.9.9\n")
    assert [watch.pin_of(wait, tmp_path) for wait in watch.WAITS] == ["v0.77.3", "v9.1.2", "7.9.9"]
    for wait in watch.WAITS:                        # and this tree's own are found
        assert watch.final(watch.pin_of(wait))


def test_a_fetch_that_fails_stops_with_which_one_after_the_others_are_decided(monkeypatch, capsys):
    def decide(wait):
        if wait is BUILDX:
            raise watch.Unreadable("GitHub did not answer for the releases of docker/buildx: 502")
        return watch.Verdict("waiting", f"{wait.key}: nothing to do")

    monkeypatch.setattr(watch, "decide", decide)
    assert watch.main([]) == 1
    said = capsys.readouterr().out
    assert "::error::buildx: GitHub did not answer for the releases of docker/buildx" in said
    assert "compose: nothing to do" in said and "tar: nothing to do" in said


@pytest.mark.parametrize("titles,created", [
    ("", True),
    (f"{BUILDX.title} (again)\nanother\n", True),
    (f"another\n{BUILDX.title}\n", False),
])
def test_an_issue_is_opened_only_when_no_open_one_has_its_title(monkeypatch, titles, created):
    calls = []

    def gh(what, *args):
        calls.append(args)
        return titles if "--paginate" in args else "https://example.test/issues/1\n"

    monkeypatch.setattr(watch, "_gh", gh)
    watch.open_issue("o/r", BUILDX.title, "body")
    assert "repos/o/r/issues?state=open&per_page=100" in calls[0]
    assert (len(calls) == 2) is created
    if created:
        assert f"title={BUILDX.title}" in calls[1]


def test_without_open_nothing_is_written(monkeypatch, capsys):
    monkeypatch.setattr(watch, "decide", lambda wait: watch.Verdict("due", "due", "the body"))
    monkeypatch.setattr(watch, "open_issue", lambda *a: pytest.fail("wrote on a dry run"))
    assert watch.main([]) == 0
    assert f"would open: {BUILDX.title}" in capsys.readouterr().out


def test_every_entry_has_its_own_title():
    assert len({wait.title for wait in watch.WAITS}) == len(watch.WAITS)


# ── the workflow ────────────────────────────────────────────────────────────────────────────────


def test_the_workflow_runs_weekly_and_on_demand_and_writes_only_issues():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    on = workflow[True]                             # YAML reads a bare `on` as a boolean
    assert set(on) == {"schedule", "workflow_dispatch"}
    (schedule,) = on["schedule"]
    assert schedule["cron"].split()[2:4] == ["*", "*"] and schedule["cron"].split()[4].isdigit()
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"] == {"group": "pins-watch", "cancel-in-progress": False}
    (job,) = workflow["jobs"].values()
    assert job["permissions"] == {"contents": "read", "issues": "write"}
    checkout, run = job["steps"]
    assert checkout == {"uses": "actions/checkout@v4", "with": {"persist-credentials": False}}
    assert run == {"env": {"GH_TOKEN": "${{ github.token }}"},
                   "run": "python3 -m scripts.pins_watch --open"}
    assert "secrets." not in WORKFLOW.read_text(encoding="utf-8")
