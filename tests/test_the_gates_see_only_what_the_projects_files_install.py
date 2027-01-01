"""The gates that decide a merge see what `setup:` installs from the committed files.

WHAT WENT WRONG. The builder installed a package by hand during its turn and wrote a test that
imports it. The gates ran in the same environment, so every one passed and the change merged; the
project's own pipeline installs only its requirements file, and the whole suite stopped there.

Three kinds of bed. A box double, on the real worktree box and repository, whose Python environment
is a dictionary: what is installed, by whom, and how many times `setup:` ran. A real environment
with a real `pip`, where the packages are written by hand into `site-packages`, so what the
platform reads and removes is what Python would import. And, at the end of the file, the container
box on a real daemon, where the user, the site and the `pip` (or its absence) are an image's own.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox import WorktreeSandbox, container
from beeverforge.adapters.sandbox.container import ContainerSandbox
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)
from tests.one_live_preview import _docker_and_compose, require_images
from tests.test_walking_skeleton import FakeForge, FakeTracker, _git, _runner

pytest_plugins = ["tests.test_walking_skeleton"]

IMAGE = {"pip": "25.0", "carried": "1.0"}


def _ticket() -> Ticket:
    return Ticket(id="#1", title="add feature", objective="add a feature", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])


class Box(WorktreeSandbox):
    """`install-requirements` installs what `requirements.txt` names; `run-tests` needs what
    `needs.txt` names; `pip` adds and removes; the rest is the real box. A box of the job's own."""

    python_is_this_jobs_own = True

    def __init__(self, root: Path) -> None:
        super().__init__(root=root)
        self.env = dict(IMAGE)
        self.setups = self.listings = self.made = self.tests_ran = 0
        self.cannot_remove: set[str] = set()
        self.has_pip = True
        self.removed_by: list[str] = []
        self.breaks_setup = ""
        self.breaks_second_step = False
        self.taken_out: list[str] = []

    def run(self, *, workspace, command, timeout, **kw):
        if "distributions" in command:
            self.listings += 1
            return 0, "".join(f"holds {n} {v}\n" for n, v in self.env.items())
        if "-m venv" in command:
            self.made += 1
            self.env = {"pip": "25.0"}
            return 0, "beeverforge-env=/tmp/clean\n"
        if command == "python3 -m pip --version":
            return (0, "pip 25.0") if self.has_pip else (1, "No module named pip")
        if "read_text('RECORD')" in command or " uninstall " in command:
            self.removed_by.append("pip" if " uninstall " in command else "record")
            for name in command.split(" uninstall " if " uninstall " in command else '\n" ')[1].split():
                self.taken_out.append(name.strip("'"))
                if not name.startswith("-") and name.strip("'") not in self.cannot_remove:
                    self.env.pop(name.strip("'"), None)
            return 0, ""
        if " install --no-deps " in command:
            name, version = command.split()[-1].strip("'").split("==")
            self.env[name] = version
            return 0, ""
        if command == "install-requirements":
            self.setups += 1
            if self.breaks_setup and self.setups > 1:
                return 1, self.breaks_setup
            wanted = workspace.path / "requirements.txt"
            for line in wanted.read_text().split() if wanted.exists() else []:
                name, _, version = line.partition("==")
                self.env[name] = version or self.env.get(name, "2.0")
            return 0, ""
        if command == "second-step":
            return (1, "build script failed") if self.breaks_second_step and self.setups > 1 else (
                0, "")
        # by its end: a run on the base has lines before it, and must not reach a real `pip`
        if command.endswith("pip install pytool && run-tests"):
            self.env["pytool"], command = "1.0", "run-tests"
        if command == "run-tests":
            self.tests_ran += 1
            needs = workspace.path / "needs.txt"
            missing = [n for n in (needs.read_text().split() if needs.exists() else [])
                       if n not in self.env]
            return (1, "ModuleNotFoundError: a module is missing") if missing else (0, "1 passed")
        return super().run(workspace=workspace, command=command, timeout=timeout, **kw)


class Builder:
    """Writes `files`, and installs `by_hand` into the box's environment, as a builder's `pip`
    does; a repair pass writes `mends` and installs nothing."""

    def __init__(self, files=None, by_hand=None, mends=None) -> None:
        self.files, self.by_hand, self.mends = files or {}, by_hand or {}, mends or {}
        self.briefs: list[str] = []

    def execute(self, *, sandbox, workspace, context):
        for rel, text in {"feature.py": "X = 1\n", **self.files}.items():
            (workspace.path / rel).write_text(text)
        sandbox.env.update(self.by_hand)
        return AgentRunResult(ok=True, summary="the feature", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log):
        self.briefs.append(failure_log)
        for rel, text in self.mends.items():
            (workspace.path / rel).write_text(text)
        return AgentRunResult(ok=True, summary="repaired", cost_usd=0.01)


def _job(repo, tmp_path, agent, *, box=None, **manifest):
    box = box or Box(tmp_path / "wt")
    forge = FakeForge()
    manifest.setdefault("repair_max_attempts", 0)
    manifest.setdefault("setup", ["install-requirements"])
    manifest.setdefault("validate", {"test": "run-tests"})
    runner = _runner(repo, FakeTracker(_ticket()), Manifest(merge_policy="auto", **manifest),
                     tmp_path, agent=agent, forge=forge, sandbox=box)
    return box, forge, runner.run("#1")


def _gate_said(result) -> str:
    return "\n".join(v.output_tail for v in result.validations if not v.passed)


# ═══ an undeclared package ══════════════════════════════════════════════════════════════════════

def test_a_test_that_imports_a_package_installed_by_hand_fails_the_gate_and_is_named(
        repo, tmp_path):
    agent = Builder({"needs.txt": "leftpad\n"}, by_hand={"leftpad": "3.0"})

    box, forge, result = _job(repo, tmp_path, agent)

    assert result.state is JobState.ON_HOLD and forge.opened is None, result.note
    assert not result.auto_merge
    assert "leftpad" in _gate_said(result) and "leftpad" in result.note
    assert "leftpad" not in box.env and box.env["carried"] == "1.0"
    assert box.setups == 2


def test_the_repair_is_told_and_the_name_stays_with_every_later_red_run(repo, tmp_path):
    agent = Builder({"needs.txt": "leftpad\n"}, by_hand={"leftpad": "3.0"})

    box, forge, result = _job(repo, tmp_path, agent, repair_max_attempts=2)

    assert result.state is JobState.ON_HOLD
    assert agent.briefs and all("leftpad" in b for b in agent.briefs)
    assert "leftpad" in _gate_said(result)
    assert box.setups == 2, "nothing was installed again, so nothing is set up again"


def test_the_repair_is_told_the_name_when_a_check_naming_no_test_is_red_on_the_base_too(
        repo, tmp_path):
    class RedOnTheBase(Box):
        def run(self, *, workspace, command, timeout, **kw):
            if command != "run-tests" and command.endswith("run-tests"):
                return 1, "an old failure"    # the run on the base has lines before the command
            return super().run(workspace=workspace, command=command, timeout=timeout, **kw)

    agent = Builder({"needs.txt": "leftpad\n"}, by_hand={"leftpad": "3.0"})

    _job(repo, tmp_path, agent, box=RedOnTheBase(tmp_path / "wt"), repair_max_attempts=1)

    assert [b.count("leftpad") for b in agent.briefs] == [1]


def test_a_package_the_projects_requirements_declare_passes(repo, tmp_path):
    agent = Builder({"needs.txt": "leftpad\n", "requirements.txt": "leftpad\n"},
                    by_hand={"leftpad": "2.0"})

    box, forge, result = _job(repo, tmp_path, agent)

    assert result.state is JobState.DONE, result.note
    assert forge.opened is not None and box.env["leftpad"] == "2.0" and box.setups == 2


# ═══ nothing installed by hand ══════════════════════════════════════════════════════════════════

def test_setup_runs_once_when_the_environment_is_as_it_left_it(repo, tmp_path):
    box, _forge, result = _job(repo, tmp_path, Builder({"requirements.txt": "leftpad\n"}))

    assert result.state is JobState.DONE, result.note
    assert box.setups == 1 and box.tests_ran == 1
    assert box.listings == 2, "one where `setup:` ended and one before the gates"


# ═══ what counts as a difference ════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("by_hand", [{"carried": "9.9"}, {"carried": None}],
                         ids=["a version changed", "a package removed"])
def test_a_changed_or_removed_package_is_put_back_and_setup_runs_again(repo, tmp_path, by_hand):
    class Meddles(Builder):
        def execute(self, *, sandbox, workspace, context):
            done = super().execute(sandbox=sandbox, workspace=workspace, context=context)
            if sandbox.env.get("carried") is None:
                del sandbox.env["carried"]
            return done

    box, _forge, result = _job(repo, tmp_path, Meddles(by_hand=by_hand))

    assert result.state is JobState.DONE, result.note
    assert box.env["carried"] == "1.0" and box.setups == 2


@pytest.mark.parametrize("has_pip, by", [(True, "pip"), (False, "record")])
def test_pip_removes_where_there_is_one_and_the_packages_own_record_where_there_is_none(
        repo, tmp_path, has_pip, by):
    box = Box(tmp_path / "wt")
    box.has_pip = has_pip

    _box, _forge, result = _job(repo, tmp_path, Builder(by_hand={"leftpad": "3.0"}), box=box)

    assert result.state is JobState.DONE, result.note
    assert box.removed_by == [by] and "leftpad" not in box.env


# ═══ the clean environment ══════════════════════════════════════════════════════════════════════

def test_a_clean_environment_is_made_again_and_setup_run_before_the_deciding_gates(
        repo, tmp_path):
    agent = Builder({"needs.txt": "leftpad\n"}, by_hand={"leftpad": "3.0"})

    box, forge, result = _job(repo, tmp_path, agent, setup_environment="clean")

    assert box.made == 2 and box.setups == 2 and "leftpad" not in box.env
    assert result.state is JobState.ON_HOLD and forge.opened is None
    assert "leftpad" in _gate_said(result)


# ═══ when it cannot be made true ════════════════════════════════════════════════════════════════

def test_a_package_that_cannot_be_removed_holds_the_card_and_no_gate_is_believed(repo, tmp_path):
    box = Box(tmp_path / "wt")
    box.cannot_remove = {"leftpad"}
    agent = Builder({"needs.txt": "leftpad\n"}, by_hand={"leftpad": "3.0"})

    _box, forge, result = _job(repo, tmp_path, agent, box=box, repair_max_attempts=2)

    assert result.state is JobState.ON_HOLD and forge.opened is None
    assert box.tests_ran == 0 and not agent.briefs, "no repair mends what the platform cannot do"
    assert "leftpad" in result.note


def test_a_setup_that_fails_the_second_time_is_a_red_run_and_not_a_green_one(repo, tmp_path):
    box = Box(tmp_path / "wt")
    box.breaks_setup = "ERROR: No matching distribution found for nothing-here"
    agent = Builder(by_hand={"leftpad": "3.0"})

    _box, forge, result = _job(repo, tmp_path, agent, box=box)

    assert result.state is JobState.ON_HOLD and forge.opened is None
    assert box.tests_ran == 0
    assert "No matching distribution" in _gate_said(result)


@pytest.mark.parametrize("output, the_repositorys", [
    ("ERROR: build script failed", True),
    ("fatal: Could not resolve host: index.invalid", False),
    ("ERROR: 401 Unauthorized", False),
], ids=["the repository's files", "the network", "a credential"])
def test_a_second_setup_that_fails_goes_to_a_repair_only_when_the_cause_is_the_repositorys(
        repo, tmp_path, output, the_repositorys):
    box = Box(tmp_path / "wt")
    box.breaks_setup = output
    agent = Builder(by_hand={"leftpad": "3.0"})

    _box, forge, result = _job(repo, tmp_path, agent, box=box, repair_max_attempts=1)

    assert result.state is JobState.ON_HOLD and forge.opened is None
    assert len(agent.briefs) == (1 if the_repositorys else 0)
    assert result.repair_attempts == len(agent.briefs)
    assert [bool(v.unrunnable) for v in result.validations] == [not the_repositorys]


def test_what_setup_installed_before_it_failed_is_not_said_to_be_by_hand(repo, tmp_path):
    box = Box(tmp_path / "wt")
    box.breaks_second_step = True
    # the builder installed the declared one too: taken out once, and then it is `setup:`'s
    agent = Builder({"requirements.txt": "frozen-lib\n"},
                    by_hand={"leftpad": "3.0", "frozen-lib": "2.0"})

    _box, _forge, result = _job(repo, tmp_path, agent, box=box, repair_max_attempts=1,
                                setup=["install-requirements", "second-step"])

    assert result.state is JobState.ON_HOLD and box.setups == 3
    assert "leftpad" in _gate_said(result) and "frozen-lib" not in _gate_said(result)
    assert box.taken_out.count("frozen-lib") == 1


# ═══ what a gate installs itself ════════════════════════════════════════════════════════════════

INSTALLING = {"test": "pip install pytool && run-tests"}


def test_what_a_gate_installs_itself_is_not_taken_out_before_the_next_run(repo, tmp_path):
    agent = Builder({"needs.txt": "absent\n"}, mends={"needs.txt": "pytool\n"})

    box, _forge, result = _job(repo, tmp_path, agent, repair_max_attempts=1,
                               validate=INSTALLING)

    assert result.state is JobState.DONE, result.note
    assert len(agent.briefs) == 1 and box.setups == 1 and box.removed_by == []


def test_a_gate_that_installs_a_package_the_builder_had_installed_does_not_ask_to_declare_it(
        repo, tmp_path):
    agent = Builder({"needs.txt": "absent\n"}, by_hand={"pytool": "1.0"})

    box, _forge, result = _job(repo, tmp_path, agent, validate=INSTALLING)

    assert result.state is JobState.ON_HOLD and box.setups == 2
    assert "pytool" not in _gate_said(result)


# ═══ a real environment ═════════════════════════════════════════════════════════════════════════

def _write_by_hand(site: Path, name: str, version: str = "1.0", url: str = "") -> None:
    """An installed distribution as `pip` leaves it: the module, its metadata and its RECORD."""
    module = name.replace("-", "_")
    (site / f"{module}.py").write_text("")
    info = site / f"{module}-{version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
    files = [f"{module}.py", f"{info.name}/METADATA", f"{info.name}/RECORD"]
    if url:
        (info / "direct_url.json").write_text(f'{{"url": "{url}", "dir_info": {{}}}}')
        files.append(f"{info.name}/direct_url.json")
    (info / "RECORD").write_text("".join(f"{f},,\n" for f in files))


@pytest.fixture
def image_python(tmp_path, monkeypatch) -> Path:
    """A Python with `pip`, first on PATH, that already holds one package, as the image's does."""
    root = tmp_path / "image"
    subprocess.run([sys.executable, "-m", "venv", str(root)], check=True)
    _write_by_hand(next((root / "lib").glob("python*/site-packages")), "carried-by-the-image")
    monkeypatch.setenv("PATH", f"{root / 'bin'}:{os.environ['PATH']}")
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    return root


class OwnBox(WorktreeSandbox):
    """The real box, saying its Python is this job's alone, as the container box does."""

    python_is_this_jobs_own = True


class Recording(WorktreeSandbox):
    """The real box on the machine's own Python, keeping what it was asked to run."""

    def __init__(self, root: Path) -> None:
        super().__init__(root=root)
        self.asked: list[str] = []

    def run(self, *, workspace, command, timeout, **kw):
        self.asked.append(command)
        return super().run(workspace=workspace, command=command, timeout=timeout, **kw)


class RealBuilder(Builder):
    """Writes an installed package into the environment the box's commands run in."""

    def __init__(self, files, installs: str) -> None:
        super().__init__(files)
        self.installs = installs

    def execute(self, *, sandbox, workspace, context):
        for rel, text in self.files.items():
            (workspace.path / rel).write_text(text)
        _rc, site = sandbox.run(
            workspace=workspace, timeout=60,
            command='python3 -c "import sysconfig; print(sysconfig.get_path(\'purelib\'))"')
        _write_by_hand(Path(site.strip()), self.installs)
        return AgentRunResult(ok=True, summary="the feature", cost_usd=0.01)


@pytest.mark.parametrize("environment", ["image", "clean"])
def test_in_a_real_environment_an_undeclared_import_fails_the_gate(
        repo, tmp_path, image_python, environment):
    agent = RealBuilder({"feature.py": "import added_by_hand\n"}, "added-by-hand")
    forge = FakeForge()
    # a clean environment is the job's own on the machine's box too, which says nothing
    box = (OwnBox if environment == "image" else WorktreeSandbox)(root=tmp_path / "wt")
    runner = _runner(repo, FakeTracker(_ticket()), Manifest(
        setup=["true"], setup_environment=environment, repair_max_attempts=0,
        validate={"test": 'python3 -c "import feature"'}), tmp_path, agent=agent, forge=forge,
        sandbox=box)

    result = runner.run("#1")

    assert result.state is JobState.ON_HOLD and forge.opened is None, result.note
    assert "added-by-hand" in _gate_said(result)
    site = next((image_python / "lib").glob("python*/site-packages"))
    assert (site / "carried_by_the_image.py").exists()
    assert environment == "clean" or not (site / "added_by_hand.py").exists()


def test_the_projects_own_distribution_and_metadata_left_in_the_tree_are_not_by_hand(
        repo, tmp_path, image_python):
    """`setup:` installs the project from the tree; the builder's edit changes its version."""
    site = next((image_python / "lib").glob("python*/site-packages"))
    (repo / "version.txt").write_text("1.0\n")
    (repo / "install.py").write_text(
        "import pathlib, shutil, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "version = pathlib.Path('version.txt').read_text().strip()\n"
        f"site = pathlib.Path({str(site)!r})\n"
        "[shutil.rmtree(p) for p in site.glob('the_project-*.dist-info')]\n"
        "info = site / f'the_project-{version}.dist-info'\n"
        "info.mkdir()\n"
        "(info / 'METADATA').write_text(f'Name: the-project\\nVersion: {version}\\n')\n"
        "(info / 'direct_url.json').write_text("
        "'{\"url\": \"%s\"}' % pathlib.Path.cwd().as_uri())\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "a project that installs itself"], repo)
    _git(["push", "origin", "main"], repo)

    class Bumps(Builder):
        def execute(self, *, sandbox, workspace, context):
            (workspace.path / "version.txt").write_text("1.1\n")
            sandbox.run(workspace=workspace, command="python3 install.py .", timeout=60)
            egg = workspace.path / "left_in_the_tree.egg-info"
            egg.mkdir()
            (egg / "PKG-INFO").write_text("Name: left-in-the-tree\nVersion: 1.0\n")
            return AgentRunResult(ok=True, summary="bumped", cost_usd=0.01)

    forge = FakeForge()
    runner = _runner(repo, FakeTracker(_ticket()), Manifest(
        setup=[f"python3 install.py . && echo ran >> {tmp_path}/setups"], repair_max_attempts=0,
        validate={"test": "true"}), tmp_path, agent=Bumps(), forge=forge,
        sandbox=OwnBox(root=tmp_path / "wt"))

    result = runner.run("#1")

    assert result.state is JobState.PR_OPEN, result.note
    assert (tmp_path / "setups").read_text().split() == ["ran"]


def test_a_package_the_builder_installed_while_mending_setup_is_not_taken_for_setups_own(
        repo, tmp_path):
    class Mends(Builder):
        def repair(self, *, sandbox, workspace, context, failure_log):
            sandbox.breaks_first = False
            sandbox.env["leftpad"] = "3.0"
            (workspace.path / "mended.txt").write_text("yes\n")
            return AgentRunResult(ok=True, summary="mended", cost_usd=0.01)

    class FailsFirst(Box):
        breaks_first = True

        def run(self, *, workspace, command, timeout, **kw):
            if command == "install-requirements" and self.breaks_first:
                return 1, "build script failed"
            return super().run(workspace=workspace, command=command, timeout=timeout, **kw)

    box, forge, result = _job(repo, tmp_path, Mends({"needs.txt": "leftpad\n"}),
                              box=FailsFirst(tmp_path / "wt"))

    assert result.state is JobState.ON_HOLD and forge.opened is None, result.note
    assert "leftpad" not in box.env and "leftpad" in _gate_said(result)


def test_a_repair_that_only_declares_the_package_passes(repo, tmp_path):
    agent = Builder({"needs.txt": "leftpad\n"}, by_hand={"leftpad": "3.0"},
                    mends={"requirements.txt": "leftpad\n"})

    box, forge, result = _job(repo, tmp_path, agent, repair_max_attempts=1)

    assert result.state is JobState.DONE, result.note
    assert forge.opened is not None and "leftpad" in box.env and box.setups == 3


# ═══ whose Python it is ═════════════════════════════════════════════════════════════════════════

def test_a_box_on_the_machines_own_python_is_left_alone(repo, tmp_path, image_python):
    forge, box = FakeForge(), Recording(tmp_path / "wt")
    runner = _runner(repo, FakeTracker(_ticket()), Manifest(
        setup=[f"echo ran >> {tmp_path}/setups"], repair_max_attempts=0,
        validate={"test": 'python3 -c "import feature"'}), tmp_path,
        agent=RealBuilder({"feature.py": "import added_by_hand\n"}, "added-by-hand"),
        forge=forge, sandbox=box)

    result = runner.run("#1")

    assert result.state is JobState.PR_OPEN, result.note
    site = next((image_python / "lib").glob("python*/site-packages"))
    assert (site / "added_by_hand.py").exists()
    assert not [c for c in box.asked if "distributions" in c or " uninstall " in c]
    assert (tmp_path / "setups").read_text().split() == ["ran"]


def test_the_container_box_says_its_python_is_the_jobs_own_and_the_machines_does_not(tmp_path):
    from beeverforge.orchestrator import hand_installed

    assert hand_installed.own_python(container.ContainerSandbox(image="img:1"))
    assert not hand_installed.own_python(WorktreeSandbox(root=tmp_path / "wt"))


# ═══ what cannot be read, and how much is said ══════════════════════════════════════════════════

def test_a_distribution_that_cannot_be_read_does_not_blind_the_check(
        repo, tmp_path, image_python):
    site = next((image_python / "lib").glob("python*/site-packages"))
    (site / "no_metadata-1.0.dist-info").mkdir()
    _write_by_hand(site, "bad-url", url="file:///nowhere")
    (site / "bad_url-1.0.dist-info" / "direct_url.json").write_text("{ not json")
    forge = FakeForge()
    runner = _runner(repo, FakeTracker(_ticket()), Manifest(
        setup=["true"], repair_max_attempts=0, validate={"test": 'python3 -c "import feature"'}),
        tmp_path, agent=RealBuilder({"feature.py": "import added_by_hand\n"}, "added-by-hand"),
        forge=forge, sandbox=OwnBox(root=tmp_path / "wt"))

    result = runner.run("#1")

    assert result.state is JobState.ON_HOLD and forge.opened is None, result.note
    assert "added-by-hand" in _gate_said(result)
    assert (site / "bad_url.py").exists() and (site / "no_metadata-1.0.dist-info").exists()


def test_only_the_first_names_are_said_and_how_many_more(repo, tmp_path):
    many = {f"extra-{n:03d}": "1.0" for n in range(200)}

    _box, _forge, result = _job(repo, tmp_path, Builder({"needs.txt": "extra-000\n"},
                                                        by_hand=many))

    said = _gate_said(result)
    assert result.state is JobState.ON_HOLD
    assert len(re.findall(r"extra-\d{3}", said)) == 20 and "180 more" in said


# ═══ the container box, on a real daemon ════════════════════════════════════════════════════════

#: What the other real-box tests run on; `git`, Python and `pip` are added as an image would.
BED = "alpine:3"

#: The images a project could bring. Alpine's Python is externally managed, as Debian's is; the
#: marker is taken away where a case is about a Python that is not. `{uid}` is the test's own user,
#: who owns the checkout the box mounts.
_PIP = "RUN apk add --no-cache git python3 py3-pip\n"
_UNMANAGED = "RUN rm /usr/lib/python3*/EXTERNALLY-MANAGED\n"
_USER = ("RUN mkdir -p /home/builder && chown {uid} /home/builder && "
         "echo 'builder:x:{uid}:{uid}::/home/builder:/bin/sh' >> /etc/passwd\n"
         "ENV HOME=/home/builder\nUSER builder\n")
IMAGES = {
    "root": _PIP + _UNMANAGED,
    "user": _PIP + _UNMANAGED + _USER,
    "managed": _PIP + _USER,
    "no-pip": "RUN apk add --no-cache git python3\n" + _USER,
}

#: A wheel written and installed in the box, with no index and no build: a wheel is a zip.
_WHEEL = """python3 -c "import zipfile
with zipfile.ZipFile('/tmp/added_by_hand-1.0-py3-none-any.whl', 'w') as z:
    d = 'added_by_hand-1.0.dist-info/'
    z.writestr('added_by_hand.py', '')
    z.writestr(d + 'METADATA', 'Metadata-Version: 2.1\\nName: added-by-hand\\nVersion: 1.0\\n')
    z.writestr(d + 'WHEEL', 'Wheel-Version: 1.0\\nRoot-Is-Purelib: true\\nTag: py3-none-any\\n')
    z.writestr(d + 'RECORD', '')
" && python3 -m pip install --no-index {flags} /tmp/added_by_hand-1.0-py3-none-any.whl"""

#: The same distribution written file by file, where there is no `pip` to install it, with or
#: without the record of its files that `pip` and other installers keep.
_FILES = """python3 -c "import pathlib, site
at = pathlib.Path(site.getusersitepackages())
info = at / 'added_by_hand-1.0.dist-info'
info.mkdir(parents=True, exist_ok=True)
(at / 'added_by_hand').mkdir(exist_ok=True)
(at / 'added_by_hand' / '__init__.py').write_text('')
(info / 'METADATA').write_text('Name: added-by-hand\\nVersion: 1.0\\n')
{record}" """
_RECORD = ("(info / 'RECORD').write_text(''.join(f + ',,\\n' for f in ("
           "'added_by_hand/__init__.py', info.name + '/METADATA', info.name + '/RECORD')))\n")

_WHERE = 'python3 -c "import added_by_hand; print(added_by_hand.__file__)"'


@pytest.fixture(scope="module")
def image_of():
    """`image_of(kind)` builds that image over the bed, once, and every one is removed after."""
    require_images(BED)
    built: dict[str, str] = {}

    def build(kind: str) -> str:
        if kind not in built:
            tag = f"beeverforge-hand-{kind}-{uuid.uuid4().hex[:8]}"
            made = subprocess.run(["docker", "build", "-t", tag, "-"],
                                  capture_output=True, text=True,
                                  input=f"FROM {BED}\n" + IMAGES[kind].format(uid=os.getuid()))
            if made.returncode != 0:
                pytest.skip(f"the `{kind}` image could not be built on `{BED}`: it needs Alpine's "
                            f"package repository for `apk add`. {made.stderr[-400:]}")
            built[kind] = tag
        return built[kind]

    yield build
    for tag in built.values():
        subprocess.run(["docker", "image", "rm", "-f", tag], capture_output=True)


class Looked(ContainerSandbox):
    """The container box, looking inside once more before it removes the container."""

    def __init__(self, image: str) -> None:
        # a container is named by project and card, and a new box removes whatever holds its
        # name: with one project for all, a box takes the container of any other that is running
        super().__init__(image=image, project=f"hand-{uuid.uuid4().hex[:8]}", network="none")
        self.seen: dict[str, str] = {}

    def look(self, workspace, command: str) -> str:
        return self.run(workspace=workspace, command=command, timeout=120)[1].strip()

    def cleanup(self, *, workspace):
        try:
            if self._container:
                self.seen["setups"] = self.look(workspace, "cat /tmp/setups")
                self.seen["left"] = self.look(
                    workspace, 'ls "$(python3 -c \'import site; '
                               'print(site.getusersitepackages())\')" 2>/dev/null')
                self.seen["importable"] = self.look(
                    workspace,
                    'python3 -c "import added_by_hand" 2>/dev/null && echo yes || echo no')
        finally:
            super().cleanup(workspace=workspace)


class InTheBox(Builder):
    """Writes the feature and, unless `command` is "", installs by hand with it, in the box."""

    def __init__(self, command: str, files: dict, meet=lambda: None) -> None:
        super().__init__(files)
        self.command, self.meet = command, meet

    def execute(self, *, sandbox, workspace, context):
        self.meet()
        for rel, text in self.files.items():
            (Path(workspace.host_path) / rel).write_text(text)
        if self.command:
            rc, out = sandbox.run(workspace=workspace, command=self.command, timeout=120)
            assert rc == 0, out
            sandbox.seen["user"] = sandbox.look(workspace, "id -un")
            sandbox.seen["where"] = sandbox.look(workspace, _WHERE)
        return AgentRunResult(ok=True, summary="the feature", cost_usd=0.01)


@pytest.fixture
def in_a_box(repo, tmp_path, monkeypatch, image_of):
    """One job of the runner in a container of `kind`, the clone removed after whoever owns it."""
    work = tmp_path / "work"
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(work))
    images: list[str] = []
    boxes: list[Looked] = []

    def job(kind: str, command: str, feature: str, *, files=None, setup=(), of=None,
            meet=lambda: None):
        images.append(image_of(kind))
        box, forge = Looked(images[-1]), FakeForge()
        boxes.append(box)
        agent = InTheBox(command, {"feature.py": feature, **(files or {})}, meet)
        runner = _runner(of or repo, FakeTracker(_ticket()), Manifest(
            setup=["echo ran >> /tmp/setups", *setup], repair_max_attempts=0,
            validate={"test": 'python3 -c "import feature"'}), tmp_path, agent=agent, forge=forge,
            sandbox=box)
        return box, forge, runner.run("#1")

    yield job
    for box in boxes:     # a start that failed half way never reaches the job's own cleanup
        box.remove_a_leftover("beeverforge/1")
    if images and work.exists():      # what a box that ran as root left is root's to remove
        subprocess.run(["docker", "run", "--rm", "--network", "none", "--user", "0",
                        "-v", f"{work}:/work-left", images[0], "sh", "-c", "rm -rf /work-left/*"],
                       capture_output=True)


def _on_a_daemon(test):
    """`slow` as every test on the daemon is: the run that takes the slow ones keeps the `docker`
    group on one worker."""
    return pytest.mark.slow(pytest.mark.skipif(
        not _docker_and_compose(), reason="needs a Docker daemon")(
        pytest.mark.xdist_group("docker")(test)))


@_on_a_daemon
@pytest.mark.parametrize("kind, flags, user, site", [
    ("root", "", "root", "/usr/lib/python3"),
    ("user", "", "builder", "/home/builder/.local/lib/python3"),
    ("managed", "--break-system-packages", "builder", "/home/builder/.local/lib/python3"),
])
def test_in_a_real_box_what_its_user_installed_is_taken_out_before_the_gates(
        in_a_box, kind, flags, user, site):
    box, forge, result = in_a_box(kind, _WHEEL.format(flags=flags), "import added_by_hand\n")

    assert box.seen["user"] == user and box.seen["where"].startswith(site), box.seen
    assert box.seen["importable"] == "no", result.note
    assert box.seen["setups"].split() == ["ran", "ran"]
    assert result.state is JobState.ON_HOLD and forge.opened is None, result.note
    assert "added-by-hand" in _gate_said(result)
    assert [v.name for v in result.validations if not v.passed] == ["test"]


@_on_a_daemon
def test_in_a_real_box_where_nothing_was_installed_setup_runs_once(in_a_box):
    box, forge, result = in_a_box("user", "", "X = 1\n")

    assert result.state is JobState.PR_OPEN, result.note
    assert forge.opened is not None and box.seen["setups"].split() == ["ran"]


@_on_a_daemon
def test_in_a_real_box_with_no_pip_a_package_is_removed_by_its_own_record(in_a_box):
    box, forge, result = in_a_box("no-pip", _FILES.format(record=_RECORD),
                                  "import added_by_hand\n")

    assert box.seen["where"].startswith("/home/builder/.local/lib/python3"), box.seen
    assert box.seen["importable"] == "no" and "added_by_hand" not in box.seen["left"], box.seen
    assert box.seen["setups"].split() == ["ran", "ran"]
    assert result.state is JobState.ON_HOLD and forge.opened is None, result.note
    assert "added-by-hand" in _gate_said(result)
    assert [v.name for v in result.validations if not v.passed] == ["test"]


@_on_a_daemon
def test_in_a_real_box_with_no_pip_a_declared_package_comes_back_and_the_card_goes_on(
        repo, in_a_box):
    """`install.py` stands for the project's installer: it writes what `requirements.txt` names."""
    write = _FILES.format(record=_RECORD)[len('python3 -c "'):-len('" ')]
    (repo / "install.py").write_text(
        "import os\nif os.path.exists('requirements.txt'):\n    exec(" + repr(write) + ")\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "the project's installer"], repo)
    _git(["push", "origin", "main"], repo)

    box, forge, result = in_a_box(
        "no-pip", _FILES.format(record=_RECORD), "import added_by_hand\n",
        files={"requirements.txt": "added-by-hand\n"}, setup=["python3 install.py"])

    assert result.state is JobState.PR_OPEN, result.note
    assert forge.opened is not None and box.seen["importable"] == "yes"
    assert box.seen["setups"].split() == ["ran", "ran"]


@_on_a_daemon
def test_in_a_real_box_with_no_pip_a_package_with_no_record_holds_the_card(in_a_box):
    box, forge, result = in_a_box("no-pip", _FILES.format(record=""), "import added_by_hand\n")

    assert result.state is JobState.ON_HOLD and forge.opened is None, result.note
    assert "added-by-hand" in result.note
    assert box.seen["setups"].split() == ["ran"] and box.seen["importable"] == "yes"
    assert [v.name for v in result.validations] == ["setup (run again)"]


@_on_a_daemon
def test_two_jobs_in_real_boxes_at_the_same_time_each_keep_their_own(
        repo, tmp_path, image_of, in_a_box):
    # a second project with an origin of its own: both jobs push a branch of the same name
    other = tmp_path / "other"
    shutil.copytree(repo, other / "repo")
    shutil.copytree(tmp_path / "origin.git", other / "origin.git")
    _git(["remote", "set-url", "origin", str(other / "origin.git")], other / "repo")
    image_of("no-pip")      # built once, before two threads ask for it
    start, both_up = threading.Event(), threading.Barrier(2, timeout=120)

    def one(project: Path):
        start.wait(60)
        try:      # neither goes on until both boxes are running
            return in_a_box("no-pip", "", "X = 1\n", of=project, meet=both_up.wait)
        except BaseException:
            both_up.abort()
            raise

    with ThreadPoolExecutor(2) as two:
        jobs = [two.submit(one, project) for project in (repo, other / "repo")]
        start.set()

    assert [str(job.exception() or "") for job in jobs] == ["", ""]
    for box, forge, result in (job.result() for job in jobs):
        assert result.state is JobState.PR_OPEN, result.note
        assert forge.opened is not None and box.seen["setups"].split() == ["ran"]


def test_a_box_whose_look_inside_fails_is_removed_all_the_same(monkeypatch):
    asked: list[list[str]] = []
    monkeypatch.setattr(container, "_host", lambda cmd, *a, **k: asked.append(cmd) or (0, ""))
    box = Looked("img:1")
    box._container = "a-box"

    def fails(*_a):
        raise RuntimeError("the look failed")

    monkeypatch.setattr(box, "look", fails)

    with pytest.raises(RuntimeError, match="the look failed"):
        box.cleanup(workspace=None)

    assert any(cmd[:2] == ["docker", "rm"] and "a-box" in cmd for cmd in asked)
