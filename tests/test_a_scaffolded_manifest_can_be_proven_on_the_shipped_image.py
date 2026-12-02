"""A manifest `project init` scaffolds can be proven on the shipped sandbox image (#690).

`project init` wrote `semgrep --config=auto --error --quiet .` as the `security` gate, `pip install
-e '.[dev]'` as setup and `pytest -q` as the test, whatever the repository held. The sandbox image
carries no scanner, so `box prove` of a fresh project said `FAIL validate security: … exited 127`
about a gate declared advisory — and a standard-library repository with unittest tests was sent to
install a package it does not have.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from beeverforge.box_prove import Probes, prove
from beeverforge.onboarding.starter import MANIFEST_TEMPLATE, scaffold_manifest

ROOT = Path(__file__).resolve().parent.parent
_UNITTEST_TEST = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n" \
                 "        self.assertTrue(True)\n"


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    return tmp_path


def _declared(text: str) -> dict:
    return yaml.safe_load(text)


# ── what the scaffold writes follows what the repository holds ───────────────────────────────────

def test_a_stdlib_repository_with_unittest_tests_gets_unittest_and_no_pip_install(tmp_path):
    repo = _repo(tmp_path, {"tests/test_a.py": _UNITTEST_TEST})

    declared = _declared(scaffold_manifest(repo))

    assert declared["validate"]["test"] == "python -m unittest discover -s tests"
    assert not any("pip install -e" in s for s in declared["setup"] or [])


def test_a_pytest_configuration_keeps_pytest_even_when_the_tests_import_unittest(tmp_path):
    repo = _repo(tmp_path, {"tests/test_a.py": _UNITTEST_TEST, "pytest.ini": "[pytest]\n",
                            "pyproject.toml": "[project]\nname='x'\n"})

    declared = _declared(scaffold_manifest(repo))

    assert declared["validate"]["test"] == "pytest -q"
    assert declared["setup"] == ["pip install -e '.[dev]'"]


# ── no runnable security gate ───────────────────────────────────────────────────────────────────

def test_the_scaffold_writes_no_runnable_security_gate_only_a_commented_example(tmp_path):
    for text in (scaffold_manifest(_repo(tmp_path, {})), MANIFEST_TEMPLATE):
        assert "security" not in _declared(text)["validate"]
        assert "semgrep" not in "\n".join(
            ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
        commented = "\n".join(ln for ln in text.splitlines() if ln.lstrip().startswith("#"))
        assert "semgrep" in commented
        assert "installed in the box" in commented.replace("\n# ", " ")


# ── a guess says it is one ───────────────────────────────────────────────────────────────────────

def test_a_guess_carries_a_placeholder_comment_and_a_certain_answer_does_not(tmp_path):
    unknown = scaffold_manifest(_repo(tmp_path / "a", {}))
    known = scaffold_manifest(_repo(tmp_path / "b", {"tests/test_a.py": _UNITTEST_TEST}))

    assert "placeholder" in unknown.lower() and "before proving" in unknown
    assert "placeholder" not in known.lower()


# ── the proof says a gate could not run ──────────────────────────────────────────────────────────

def _probes(advisory: frozenset[str]) -> Probes:
    return Probes(
        resolve_digest=lambda image: "sha256:" + "a" * 64,
        image_platform=lambda image: ("linux", "arm64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-arm64-glibc", "harnesses": ["claude"]},
        contract=lambda image: {},
        run_in_box=lambda cmd: (127, "sh: 1: semgrep: not found") if "semgrep" in cmd else (0, ""),
        harness_reachable=lambda: (True, ""),
        setup_commands=lambda: [],
        validate_commands=lambda: {"test": "pytest -q", "security": "semgrep ."},
        harness_name=lambda: "claude",
        advisory_gates=lambda: advisory,
    )


def test_an_advisory_gate_that_could_not_run_says_so_and_still_fails_the_proof():
    """`advisory` says a FINDING should not stop the work; it cannot say the box has the tool when
    the shell said it does not, so the proof still fails (`test_an_advisory_gate_cannot_hold_a_
    pickup`'s rule), and since #690 it says what is missing and the remedy, not `FAIL … exited 127`.
    The scaffold writes no gate the shipped box cannot run, so a fresh project proves."""
    proof = prove("p", "img", _probes(frozenset({"security"})))

    assert not proof.ok
    said = " ".join(f.message for f in proof.findings if not f.ok)
    assert "could not run: semgrep is not in the box; install it in the box or remove the gate" \
        in said, said
    assert "exited 127" not in said


def test_a_required_gate_that_could_not_run_still_fails_the_proof_and_says_so():
    proof = prove("p", "img", _probes(frozenset()))

    assert not proof.ok
    (bad,) = [f for f in proof.findings if not f.ok]
    assert "could not run: semgrep is not in the box; install it in the box or remove the gate" \
        in bad.message


# ── what the scaffold names, the image has ───────────────────────────────────────────────────────

def _image_installs() -> set[str]:
    """Words the image's own Dockerfiles install or ship, read from the files (no Docker)."""
    words: set[str] = set()
    for name in ("base-python.Dockerfile", "sandbox.Dockerfile"):
        text = (ROOT / "docker" / name).read_text()
        text = re.sub(r"(?m)^\s*#.*$", "", text).replace("\\\n", " ")
        for run in re.findall(r"(?m)^RUN (.*)$", text):
            words.update(re.findall(r"[A-Za-z0-9][A-Za-z0-9._+-]*", run))
    # the python base image ships the interpreter and pip
    base = (ROOT / "docker" / "base-python.Dockerfile").read_text()
    if re.search(r"(?m)^FROM python:", base):
        words.update({"python", "pip"})
    return words


def _uncommented_commands(text: str) -> list[tuple[str, bool]]:
    """(command, is_setup) for every command the scaffold writes uncommented."""
    declared = _declared(text)
    out = [(c, True) for c in declared.get("setup") or []]
    out += [(c if isinstance(c, str) else c["command"], False)
            for c in (declared.get("validate") or {}).values()]
    return out


def test_every_command_the_scaffold_writes_is_available_in_the_sandbox_image(tmp_path):
    have = _image_installs()
    assert {"python", "pip"} <= have, "the reading of the Dockerfile found no python"
    scaffolds = [MANIFEST_TEMPLATE,
                 scaffold_manifest(_repo(tmp_path / "a", {"tests/test_a.py": _UNITTEST_TEST})),
                 scaffold_manifest(_repo(tmp_path / "b", {}))]
    for text in scaffolds:
        commands = _uncommented_commands(text)
        installs_deps = any(shlex.split(c)[:2] == ["pip", "install"] for c, s in commands if s)
        for command, _ in commands:
            head = shlex.split(command)[0]
            # a tool a `pip install` setup line brings (pytest) is the repository's own to install
            assert head in have or (installs_deps and head == "pytest"), (
                f"the scaffold writes `{command}` uncommented, and the sandbox image installs no "
                f"`{head}` — `box prove` of a fresh project would fail on it")


def test_the_image_reading_turns_red_for_a_scanner_the_image_lacks():
    assert "semgrep" not in _image_installs()


# ── the command it writes RUNS the tests (the review of #816) ────────────────────────────────────

def _run(repo: Path, command: str) -> subprocess.CompletedProcess:
    """The scaffolded test command, run in `repo` with this interpreter for `python`."""
    argv = command.split()
    assert argv[0] == "python", command
    return subprocess.run([sys.executable, *argv[1:]], cwd=repo, capture_output=True, text=True,
                          timeout=60, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})


@pytest.mark.parametrize("files", [
    {"tests/test_a.py": _UNITTEST_TEST},                                   # no __init__.py
    {"tests/__init__.py": "", "tests/test_a.py": _UNITTEST_TEST},          # a package
    {"test_a.py": _UNITTEST_TEST},                                         # at the root
])
def test_the_scaffolded_unittest_command_runs_the_tests(tmp_path, files):
    """Bare `python -m unittest` found nothing in a `tests/` with no `__init__.py`, and the proof
    failed with exit 5 (no tests ran) on the issue's own repository."""
    repo = _repo(tmp_path, files)
    command = _declared(scaffold_manifest(repo))["validate"]["test"]

    done = _run(repo, command)

    assert done.returncode == 0, (command, done.stderr[-600:])
    assert "Ran 1 test" in done.stderr, (command, done.stderr[-600:])


def test_tests_in_two_directories_discovery_does_not_reach_are_a_placeholder(tmp_path):
    repo = _repo(tmp_path, {"tests/test_a.py": _UNITTEST_TEST, "checks/test_b.py": _UNITTEST_TEST})

    text = scaffold_manifest(repo)

    assert "placeholder" in text.lower(), text



# ── the second review of #816 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("files", [
    {"test_x.py": _UNITTEST_TEST, "tests/test_a.py": _UNITTEST_TEST},        # root + unreached
    {"tests/__init__.py": "", "tests/test_a.py": _UNITTEST_TEST,
     "checks/test_b.py": _UNITTEST_TEST},                                  # package + unreached
])
def test_discover_from_one_directory_is_never_written_when_it_would_skip_a_test(tmp_path, files):
    text = scaffold_manifest(_repo(tmp_path, files))

    assert "discover -s" not in text and "placeholder" in text.lower(), text


def test_a_helper_named_like_a_test_is_not_taken_for_the_suite(tmp_path):
    """`tools/test_data.py` holds no unittest test: discovery is not pointed at it."""
    repo = _repo(tmp_path, {"tests/__init__.py": "", "tests/test_a.py": _UNITTEST_TEST,
                            "tools/test_data.py": "ROWS = [1, 2]\n"})
    text = scaffold_manifest(repo)
    command = _declared(text)["validate"]["test"]

    assert command == "python -m unittest" and "placeholder" not in text.lower(), text
    assert "Ran 1 test" in _run(repo, command).stderr


def test_pytest_from_a_requirements_file_without_it_is_a_placeholder(tmp_path):
    repo = _repo(tmp_path, {"requirements.txt": "requests\n", "conftest.py": "",
                            "tests/test_a.py": "import pytest\n\ndef test_a():\n    pass\n"})

    text = scaffold_manifest(repo)

    assert "pytest -q" in text and "placeholder" in text.lower(), text


def test_pytest_listed_in_requirements_is_certain(tmp_path):
    repo = _repo(tmp_path, {"requirements.txt": "pytest==8.0\n", "conftest.py": "",
                            "tests/test_a.py": "import pytest\n\ndef test_a():\n    pass\n"})

    assert "placeholder" not in scaffold_manifest(repo).lower()



# ── the third review of #816: only what unittest runs is certain ────────────────────────────────

_FUNCTION_TESTS = "from unittest.mock import patch\n\n\ndef test_a():\n    assert patch\n"


@pytest.mark.parametrize("files", [
    {"tests/__init__.py": "", "tests/foo_test.py": _UNITTEST_TEST},          # not test*.py
    {"tests/__init__.py": "", "tests/test_a.py": _UNITTEST_TEST,
     "tests/b_test.py": _UNITTEST_TEST},                                     # one of two missed
    {"tests/test_a.py": _FUNCTION_TESTS},                                    # functions, no class
    {"tests/test_a.py": "import unittest\n\nHELPER = unittest.mock\n"},        # no TestCase at all
    {"tests/test_a.py": _UNITTEST_TEST + "\n\ndef test_b():\n    pass\n"},   # a class AND a function
    {"tests/__init__.py": "", "tests/test_a.py": _UNITTEST_TEST,
     "tests/test_b.py": "def test_b():\n    assert True\n"},                 # plain functions, no import
    {"tests/__init__.py": "", "tests/test_a.py": _UNITTEST_TEST,
     "tests/test_b.py": "class TestB:\n    def test_b(self):\n        assert True\n"},  # a pytest class
    {"tests/__init__.py": "", "tests/test_a.py": _UNITTEST_TEST,
     "tests/test_b.py": "class TestB(object):\n    def test_b(self):\n        pass\n"},  # based, not TestCase
])
def test_a_layout_unittest_would_not_run_whole_is_a_placeholder(tmp_path, files):
    text = scaffold_manifest(_repo(tmp_path, files))

    assert "placeholder" in text.lower(), text


def test_a_certain_unittest_command_runs_every_test_case(tmp_path):
    """Two TestCase files discovery reaches: certain, and run, both of them run."""
    repo = _repo(tmp_path, {"tests/__init__.py": "", "tests/test_a.py": _UNITTEST_TEST,
                            "tests/test_b.py": _UNITTEST_TEST})
    text = scaffold_manifest(repo)
    command = _declared(text)["validate"]["test"]

    assert "placeholder" not in text.lower(), text
    assert "Ran 2 tests" in _run(repo, command).stderr


def test_a_testcase_with_a_base_list_is_still_certain(tmp_path):
    """`class TestA(mixins.Base, unittest.TestCase)` is a TestCase: certain, and run."""
    case = ("import unittest\n\n\nclass Base:\n    pass\n\n\n"
            "class TestA(Base, unittest.TestCase):\n    def test_a(self):\n        pass\n")
    repo = _repo(tmp_path, {"tests/__init__.py": "", "tests/test_a.py": case})
    text = scaffold_manifest(repo)

    assert "placeholder" not in text.lower(), text
    assert "Ran 1 test" in _run(repo, _declared(text)["validate"]["test"]).stderr
