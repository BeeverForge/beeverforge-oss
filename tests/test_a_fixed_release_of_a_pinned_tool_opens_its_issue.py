"""A fixed release of a pinned tool opens its own issue, and nothing waits by hand (#770).

WHAT WAS WRONG. #770 stayed open for releases of other projects' tools: a Compose and a buildx
with two fixed Go modules, and an npm that, with what it bundles, accepts tar 8. Nobody could act until they
existed, and only a person reading the issue would have noticed that they did.

`scripts/pins_watch.py` decides from data it is given, so these ask it with no network; the layer
that fetches runs too, with only `subprocess.run` and `urlopen` faked. The pins are
read from the files of this tree that build the images, and the workflow that runs the script every
week is read for what it may write and how.
"""

from __future__ import annotations

import io
import json
import subprocess
import urllib.error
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
                 "SHA-256 digests of both platforms", "CI builds the worker image",
                 "changes/<this issue>.security.md", "`buildx` entry is removed"):
        assert said in verdict.body, said
    assert "findings" not in verdict.body


def test_the_modules_waited_for_are_the_two_with_the_finding():
    assert [BUILDX.module, COMPOSE.module] == ["github.com/moby/go-archive", "golang.org/x/net"]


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
    assert watch.share_a_version([spec], "8.0.2") is allows


def registry(npm: str = "^8.0.2", declares: dict | None = None, **floors: str):
    """npm's latest and the copies at the floors it declares; tar 8 unless a range says other."""
    declared = {"node-gyp": "^13.1.0", "pacote": ">=22.0.1 <24", "libnpmdiff": "^9.0.5"}
    declared = declared if declares is None else declares
    asked = []

    def manifest(name: str, version: str) -> dict:
        asked.append((name, version))
        spec = npm if name == "npm" else floors.get(name.replace("-", "_"), "^8.0.2")
        dependencies = {"tar": spec, **(declared if name == "npm" else {})}
        return {"version": "14.0.0" if version == "latest" else version,
                "dependencies": dependencies}

    return manifest, asked


@pytest.mark.parametrize("behind", ["node_gyp", "pacote", "libnpmdiff", "npm"])
def test_tar_waits_while_a_copy_npm_may_carry_asks_for_7(behind):
    manifest, _ = registry(**{behind: "^7.5.4"})
    assert watch.decide_dependency(TAR, "7.5.24", manifest).state == "waiting"


def test_tar_is_due_once_the_floor_of_each_accepts_8():
    manifest, asked = registry(node_gyp="~8.0.2")
    verdict = watch.decide_dependency(TAR, "7.5.24", manifest)
    assert asked == [("npm", "latest"), ("node-gyp", "13.1.0"), ("pacote", "22.0.1"),
                     ("libnpmdiff", "9.0.5")]
    assert verdict.state == "due"
    for said in ("from 7.5.24 to a version all these ranges accept, at least 8.0.2",
                 "node-gyp 13.1.0 (`~8.0.2`)", "npm 14.0.0 (`^8.0.2`)", "TAR_SHA256",
                 "passes in CI", "changes/<this issue>.security.md", "`tar` entry is removed"):
        assert said in verdict.body, said
    assert "findings" not in verdict.body


def test_ranges_with_no_version_in_common_are_nothing_to_do_yet():
    manifest, _ = registry(npm="^9.0.0", pacote="~8.0.2")
    assert watch.decide_dependency(TAR, "7.5.24", manifest).state == "waiting"


def test_a_package_npm_no_longer_declares_is_not_read():
    manifest, asked = registry(declares={"pacote": "^22.0.1"})
    assert watch.decide_dependency(TAR, "7.5.24", manifest).state == "due"
    assert [name for name, _ in asked] == ["npm", "pacote"]


@pytest.mark.parametrize("spec", ["workspace:*", "<0.0.0"])
def test_a_range_of_npm_s_that_cannot_be_read_is_an_error(spec):
    manifest, _ = registry(declares={"pacote": spec})
    with pytest.raises(watch.Unreadable):
        watch.decide_dependency(TAR, "7.5.24", manifest)


def test_a_tar_pin_already_on_8_is_done():
    assert watch.decide_dependency(TAR, "8.0.2", registry()[0]).state == "done"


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


# ── the layer that fetches: only the process and the socket are faked ──────────────────────────


class World:
    """GitHub behind `gh` and the npm registry behind `urlopen`, with every entry due."""

    def __init__(self, monkeypatch):
        self.asked: list[str] = []
        self.created: list[dict[str, str]] = []
        self.titles = ""
        self.broken: set[str] = set()               # paths and addresses that fail
        self.answers: dict[str, object] = {}        # the ones that answer something else
        for wait in (BUILDX, COMPOSE):
            old = watch.pin_of(wait)
            self.answers[f"repos/{wait.repo}/releases?per_page=100"] = [release("v999.0.0")]
            for tag, version in ((old, "v0.0.1"), ("v999.0.0", "v999.0.0")):
                self.answers[f"repos/{wait.repo}/contents/go.mod?ref={tag}"] = gomod(
                    version, module=wait.module)
        declared = {name: "^9.0.0" for name in TAR.bundled}
        for address, extra in (("npm/latest", declared),
                               *((f"{name}/9.0.0", {}) for name in TAR.bundled)):
            self.answers[f"{watch.REGISTRY}/{address}"] = {
                "version": "9.0.0", "dependencies": {"tar": "^8.0.2", **extra}}
        monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
        monkeypatch.setattr(watch.subprocess, "run", self.run)
        monkeypatch.setattr(watch.urllib.request, "urlopen", self.urlopen)

    def run(self, command, **_):
        assert command[:2] == ["gh", "api"], command
        path = next(word for word in command[2:] if word.startswith("repos/"))
        self.asked.append(path)
        if path in self.broken:
            raise subprocess.CalledProcessError(1, command, stderr="HTTP 502")
        if path == "repos/o/r/issues?state=open&per_page=100":
            out = self.titles
        elif path == "repos/o/r/issues":
            fields = [command[i + 1] for i, word in enumerate(command) if word == "-f"]
            self.created.append(dict(field.split("=", 1) for field in fields))
            out = "https://example.test/issues/1\n"
        else:
            out = self.answers[path]
        return subprocess.CompletedProcess(command, 0, out if isinstance(out, str)
                                           else json.dumps(out), "")

    def urlopen(self, url, **_):
        self.asked.append(url)
        if url in self.broken:
            raise urllib.error.URLError("no route")
        return io.BytesIO(json.dumps(self.answers[url]).encode())


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


@pytest.mark.parametrize("wait", watch.WAITS, ids=[wait.key for wait in watch.WAITS])
def test_each_entry_reads_its_own_repository_tags_and_packages(world, wait):
    assert watch.decide(wait).state == "due"
    if wait is TAR:
        expected = [f"{watch.REGISTRY}/npm/latest",
                    *(f"{watch.REGISTRY}/{name}/9.0.0" for name in TAR.bundled)]
    else:
        repo = {"buildx": "docker/buildx", "compose": "docker/compose"}[wait.key]
        old = watch.pin_of(wait)
        expected = [f"repos/{repo}/releases?per_page=100",
                    f"repos/{repo}/contents/go.mod?ref={old}",
                    f"repos/{repo}/contents/go.mod?ref=v999.0.0"]
    assert set(world.asked) == set(expected)


def test_open_creates_each_issue_in_the_configured_repository_with_its_priority(world):
    assert watch.main(["--open"]) == 0
    assert [(made["title"], made["labels[]"]) for made in world.created] == [
        (wait.title, "p2") for wait in watch.WAITS]
    assert "to v999.0.0" in world.created[0]["body"]
    assert f"from {watch.pin_of(TAR)} to a version" in world.created[2]["body"]


def test_no_issue_is_created_while_an_open_one_has_its_title(world):
    world.titles = f"{BUILDX.title} (again)\n{COMPOSE.title}\n{TAR.title}\n"
    assert watch.main(["--open"]) == 0
    assert [made["title"] for made in world.created] == [BUILDX.title]


@pytest.mark.parametrize("broken,key", [
    ("repos/docker/buildx/releases?per_page=100", "buildx"),
    (f"{watch.REGISTRY}/pacote/9.0.0", "tar"),
])
def test_a_failed_fetch_is_a_named_error_and_the_other_entries_go_on(world, capsys, broken, key):
    world.broken.add(broken)
    assert watch.main(["--open"]) == 1
    assert f"::error::{key}: " in capsys.readouterr().out
    assert [made["title"] for made in world.created] == [
        wait.title for wait in watch.WAITS if wait.key != key]


@pytest.mark.parametrize("address,answer,key", [
    ("repos/docker/buildx/releases?per_page=100", [{"tag_name": "v999.0.0"}], "buildx"),
    ("repos/docker/buildx/releases?per_page=100", {"message": "rate limited"}, "buildx"),
    ("repos/docker/buildx/releases?per_page=100", ["v999.0.0"], "buildx"),
    (f"{watch.REGISTRY}/npm/latest", [], "tar"),
    (f"{watch.REGISTRY}/npm/latest", {"version": "1.0.0", "dependencies": []}, "tar"),
    (f"{watch.REGISTRY}/npm/latest", {"version": "1.0.0", "dependencies": {"tar": 8}}, "tar"),
])
def test_an_answer_of_another_shape_is_a_named_error_too(world, capsys, address, answer, key):
    world.answers[address] = answer
    assert watch.main(["--open"]) == 1
    assert f"::error::{key}: " in capsys.readouterr().out
    assert len(world.created) == len(watch.WAITS) - 1


def test_without_open_nothing_is_written(world, capsys):
    assert watch.main([]) == 0
    assert world.created == []
    assert f"would open (p2): {BUILDX.title}" in capsys.readouterr().out


def test_the_help_names_no_card(capsys):
    with pytest.raises(SystemExit):
        watch.main(["--help"])
    assert "#" not in capsys.readouterr().out


def test_every_entry_has_its_own_title():
    assert len({wait.title for wait in watch.WAITS}) == len(watch.WAITS)


# ── the workflow ────────────────────────────────────────────────────────────────────────────────


def test_the_workflow_runs_weekly_and_on_demand_and_writes_only_issues():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    on = workflow[True]                             # YAML reads a bare `on` as a boolean
    assert set(on) == {"schedule", "workflow_dispatch"}
    (schedule,) = on["schedule"]
    assert schedule["cron"] == "41 5 * * 2"         # weekly, on the documented Tuesday
    assert "every Tuesday" in (ROOT / "docs" / "operations.md").read_text(encoding="utf-8")
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"] == {"group": "pins-watch", "cancel-in-progress": False}
    (job,) = workflow["jobs"].values()
    assert job["permissions"] == {"contents": "read", "issues": "write"}
    checkout, run = job["steps"]
    assert checkout == {"uses": "actions/checkout@v4", "with": {"persist-credentials": False}}
    assert run == {"env": {"GH_TOKEN": "${{ github.token }}"},
                   "run": "python3 -m scripts.pins_watch --open"}
    assert "secrets." not in WORKFLOW.read_text(encoding="utf-8")
