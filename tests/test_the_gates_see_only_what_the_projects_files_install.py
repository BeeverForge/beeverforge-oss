"""The gates that decide a merge see what `setup:` installs from the committed files.

WHAT WENT WRONG. The builder installed a package by hand during its turn and wrote a test that
imports it. The gates ran in the same environment, so every one passed and the change merged; the
project's own pipeline installs only its requirements file, and the whole suite stopped there.

Two kinds of bed. A box double, on the real worktree box and repository, whose Python environment
is a dictionary: what is installed, by whom, and how many times `setup:` ran. And a real
environment with a real `pip`, where the packages are written by hand into `site-packages`, so what
the platform reads and removes is what Python would import.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)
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
        self.breaks_setup = ""

    def run(self, *, workspace, command, timeout, **kw):
        if "distributions" in command:
            self.listings += 1
            return 0, "".join(f"holds {n} {v}\n" for n, v in self.env.items())
        if "-m venv" in command:
            self.made += 1
            self.env = {"pip": "25.0"}
            return 0, "beeverforge-env=/tmp/clean\n"
        if " uninstall " in command:
            for name in command.split(" uninstall ")[1].split():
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
    runner = _runner(repo, FakeTracker(_ticket()),
                     Manifest(setup=["install-requirements"], validate={"test": "run-tests"},
                              merge_policy="auto", **manifest),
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
    from beeverforge.adapters.sandbox import container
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
