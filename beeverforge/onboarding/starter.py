"""The manifest a new project starts from — what `project_init` writes into a checkout that has
none (#741).

It lived in the command line, as `cli._MANIFEST_TEMPLATE`, because `beeverforge project init` was
the only thing that wrote it. Initialising a project is the `project_init` action now, which the
command maps onto, and an action does not import a front end — so the template lives beside the
other onboarding code, and the comments it carries for the person who opens the file are unchanged.

#690: the scaffold names only commands the sandbox image the release ships can run, and follows what
the repository holds where it can tell. Where it cannot, it writes a guess and says so.
"""

from __future__ import annotations

import re
from pathlib import Path

_BEFORE = """\
# .beeverforge/project.yaml — this project's plug into the platform contract.
# The framework knows nothing about this project except what is declared here.
# This is a STARTER — see docs/project.yaml.example for the full annotated reference.
version: 1
base_branch: main

# Autonomy at merge: "human" = bot opens the PR, a human merges; "auto" = merges itself when
# gates are green + review didn't reject + no high-risk component touched.
merge_policy: human

# ADR-0014 (defaults shown — omit to accept). planner_stage false = single agent (plan+code in
# one pass). review_mode advisory = the review comments on the PR but never blocks/repairs.
# planner_stage: false
# review_mode: advisory

"""
#: THE DOCS BLOCK OF A PROJECT WITH NO CONTEXT REPOSITORY: its design records stay in this one.
_DOCS_IN_CODE = """docs:
  constraints: docs/adr/**        # ADRs — the constitution, newest first under the budget
  # architecture: docs/architecture/**
  # guidelines: [.beeverforge/guidelines/execution.md]
"""
#: THE DOCS BLOCK OF A PROJECT WITH ONE: design records are product documents, so they live in the
#: product's context repository (its `design-records/` folder) and this repository declares none.
_DOCS_IN_CONTEXT = """docs:
  records: context                # design records live in the product's context repository
  # architecture: docs/architecture/**
  # guidelines: [.beeverforge/guidelines/execution.md]
"""
#: The one line an onboarding says of where the new project's design records go.
RECORDS_IN_CONTEXT_SAID = ("design records: they live in the product's context repository "
                           "(`docs.records: context`), none is declared in this repository")
RECORDS_IN_CODE_SAID = ("design records: no context repository, so they stay in this repository "
                        "(`docs.constraints: docs/adr/**`)")
_AFTER = """
# Declare components only if the repo is polyglot / has risk zones; each maps a diff area to a
# stack (preset) + risk. A risk: high component always stays human-gated, even on auto.
components: {}
  # backend:
  #   path: app/
  #   stack: python
  #   risk: normal
  # infra:
  #   path: terraform/
  #   stack: terraform
  #   risk: high

# Post-merge deploy watch (optional — ADR-0005): observe your repo's CI deploy after merge.
# post_merge_deploy: { workflow: deploy.yml, env: dev, timeout_minutes: 30 }
"""

_SKIPPED = {".git", ".venv", "venv", "node_modules", "__pycache__", ".tox", "build", "dist"}
_MAX_FILES = 200
_MAX_BYTES = 64 * 1024

_PLACEHOLDER = ("# PLACEHOLDER — the starter could not tell what this repository runs; this is a "
                "guess. Change it before proving.")


def _test_files(root: Path) -> list[Path]:
    """Python test files under `root`, bounded: a count and a size, never the whole tree."""
    found: list[Path] = []
    try:
        for path in sorted(root.rglob("*.py")):
            if len(found) >= _MAX_FILES:
                break
            if _SKIPPED & set(path.relative_to(root).parts):
                continue
            if path.name.startswith("test") or path.name.endswith("_test.py"):
                found.append(path)
    except OSError:
        return found
    return found


def _read(path: Path) -> str:
    try:
        with path.open(errors="replace") as fh:
            return fh.read(_MAX_BYTES)
    except OSError:
        return ""


#: A class that subclasses unittest's `TestCase`, as written in a test file.
_TESTCASE = re.compile(r"^class\s+\w+\s*\([^)]*\bTestCase\b", re.M)
#: A test function at module level, which pytest collects and unittest never does.
_MODULE_TEST = re.compile(r"^def\s+test", re.M)
#: A `Test…` class whose bases name no `TestCase` (or that has none), which pytest collects and
#: unittest never does.
_PLAIN_TEST_CLASS = re.compile(r"^class\s+Test\w*\s*(?::|\((?![^)]*\bTestCase\b)[^)]*\)\s*:)", re.M)


def _unittest_discovery(root: Path) -> str:
    """The `unittest` command that DISCOVERS this repository's tests, or "" when one cannot be told
    (#690, the review of #816). Bare `python -m unittest` starts at the root and enters only
    directories with an `__init__.py` (3.11 dropped namespace-package discovery), so tests under a
    `tests/` that has none were never found and the proof failed with exit 5 (no tests ran):
    tests at the root, or in directories discovery reaches, keep the bare command; tests in ONE
    directory it does not reach are started there (`discover -s <dir>`); anything else is a
    guess."""
    # ONLY FILES THAT ARE UNITTEST TESTS, and EVERY ONE OF THEM (the second review of #816): a
    # helper named `test_*.py` is not a suite, and `discover -s <dir>` is certain only when it
    # reaches every test — a test at the root or in a package beside it would never run.
    reached_somewhere, unreached = False, set()
    for path in _test_files(root):
        text = _read(path)
        # TESTS unittest NEVER RUNS, WHATEVER THE FILE IMPORTS (the fourth and fifth reviews of
        # #816): a module-level `def test`, or a `Test…` class that is no `TestCase` (pytest
        # collects both). The command would pass the proof without them, so it is a guess.
        if _MODULE_TEST.search(text) or _PLAIN_TEST_CLASS.search(text):
            return ""
        if "import unittest" not in text and "from unittest" not in text:
            continue
        # WHAT `python -m unittest` RUNS, OR NOTHING CERTAIN (the third review of #816): a file
        # named `test*.py` that defines a `TestCase`. A `*_test.py` is not discovered, and makes
        # the command a guess that would run no tests, or only some.
        if not path.name.startswith("test") or not _TESTCASE.search(text):
            return ""
        parts = path.relative_to(root).parts
        if len(parts) == 1 or all((root.joinpath(*parts[:i]) / "__init__.py").is_file()
                                  for i in range(1, len(parts))):
            reached_somewhere = True
        else:
            unreached.add("/".join(parts[:-1]))
    if not unreached:
        return "python -m unittest"
    if len(unreached) == 1 and not reached_somewhere:
        return f"python -m unittest discover -s {next(iter(unreached))}"
    return ""


def _pytest_configured(root: Path) -> bool:
    if any((root / n).is_file() for n in ("pytest.ini", "conftest.py", "tests/conftest.py")):
        return True
    for name, marker in (("pyproject.toml", "pytest"), ("setup.cfg", "tool:pytest"),
                         ("tox.ini", "[pytest]")):
        if marker in _read(root / name):
            return True
    return False


def _commands(root: Path | None) -> tuple[list[str], str, str]:
    """`(setup, test, note)` — what the repository holds; `note` says so when it is a guess."""
    if root is None or not root.is_dir():
        return [], "python -m unittest", _PLACEHOLDER
    has_pyproject = (root / "pyproject.toml").is_file()
    setup = ["pip install -e '.[dev]'"] if has_pyproject else (
        ["pip install -r requirements.txt"] if (root / "requirements.txt").is_file() else [])
    tests = [_read(p) for p in _test_files(root)]
    imports_unittest = any("import unittest" in t or "from unittest" in t for t in tests)
    imports_pytest = any("import pytest" in t or "from pytest" in t for t in tests)
    if imports_unittest and not imports_pytest and not _pytest_configured(root):
        found = _unittest_discovery(root)
        return (setup, found, "") if found else (setup, "python -m unittest", _PLACEHOLDER)
    if (imports_pytest or _pytest_configured(root)) and setup:
        # CERTAIN ONLY WHEN THE SETUP INSTALLS PYTEST (the second review of #816): a
        # `requirements.txt` of runtime dependencies leaves `pytest` not found in the box.
        installs = has_pyproject or "pytest" in _read(root / "requirements.txt").lower()
        return setup, "pytest -q", "" if installs else _PLACEHOLDER
    if has_pyproject:
        return setup, "pytest -q", _PLACEHOLDER
    return setup, "python -m unittest", _PLACEHOLDER


def scaffold_manifest(root: Path | None = None, *, records_in_context: bool = False) -> str:
    """The manifest `project init` writes into the checkout at `root` (#690).

    `records_in_context`: the project has a context repository, so its design records live there
    (`docs: records: context`) and no records folder is declared in this repository. Without one
    the manifest declares them in this repository, as it always did."""
    setup, test, note = _commands(root)
    setup_block = ("setup:" + ("" if setup else " []")
                   + "   # how to install deps in the ephemeral workspace\n")
    setup_block += "".join(f'  - "{c}"\n' for c in setup)
    setup_block += '  # - "npm ci"\n'
    test_block = (f"  {note}\n" if note else "") + f'  test: "{test}"\n'
    return _BEFORE + setup_block + """
# Repo-wide validation — the REAL quality floor. The platform runs these and reads the exit
# codes; it does NOT trust the agent to have run them. Map them to YOUR repo's commands.
validate:
""" + test_block + """\
  # NO `security` GATE IS WRITTEN HERE, ON PURPOSE (#690). The platform's own floor
  # already gives every project a credential scan; a scanner is yours to add, and the sandbox image
  # ships none (no semgrep, bandit, pip-audit, gitleaks, trivy or osv-scanner). A gate naming
  # one fails the proof until the scanner is installed in the box — so install it in the box
  # first (a `setup:` line, or your own image), then uncomment:
  # security:
  #   command: "semgrep --config=auto --error --quiet ."
  #   advisory: true
  #   timeout_minutes: 20
  # lint: "ruff check ."
  # type: "mypy ."

""" + (_DOCS_IN_CONTEXT if records_in_context else _DOCS_IN_CODE) + _AFTER


#: What a repository the scaffold knows nothing about gets.
MANIFEST_TEMPLATE = scaffold_manifest()
