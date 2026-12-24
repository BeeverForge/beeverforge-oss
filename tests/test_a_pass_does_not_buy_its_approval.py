"""What a pass took from the tests and the checks is read off its OWN difference, and is never hidden
by the change it sits in or by what the base did meanwhile (`policy/a_pass.py`).

WHY. A pass is told "make it pass". The cheapest way is to change what is passed, and against the
base nothing shows when the test was the card's own. The difference is measured from the commit the
change was first read at, by every pass together.

Real git makes every difference here, through the same commands a job runs in its box
(`orchestrator/read_again.py`), so what is pinned is what a job reads.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.orchestrator import read_again
from beeverforge.policy import a_pass
from tests import the_git_bed

git_bed = the_git_bed.git_bed

TEST = ("import rates\n\n\ndef test_the_rate_is_rounded():\n    assert rates.of(2) == 3\n\n\n"
        "def test_zero():\n    assert rates.of(0) == 0\n")


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=t", "-c",
         "user.email=t@example.invalid", *args], cwd=cwd, check=True, capture_output=True,
        text=True).stdout.strip()


class _Box:
    """A box that runs the job's own commands in the checkout."""

    def __init__(self, refuses: str = "") -> None:
        self.refuses = refuses

    def run(self, *, workspace, command, timeout):
        if self.refuses and self.refuses in command:
            return 128, "fatal: bad object"
        p = subprocess.run(["bash", "-c", command], cwd=workspace.path, capture_output=True,
                           text=True)
        return p.returncode, p.stdout if p.returncode == 0 else p.stderr


class Bed:
    """A base, a card's branch on it, and passes written after the branch was first read."""

    def __init__(self, path: Path, bed) -> None:
        self.path = the_git_bed.a_repository_with_files(bed, path, {
            "rates.py": "def of(n):\n    return n\n", "tests/test_old.py": TEST,
            "pyproject.toml": "[tool.ruff.lint]\nselect = [\"E\", \"F\"]\n",
            "Makefile": "check:\n\truff check .\n\tpytest -q\n"})
        _git("checkout", "-q", "-b", "card", cwd=path)
        self.commit({"rates.py": "def of(n):\n    return n + 1\n", "tests/test_card.py": TEST})
        self.first = _git("rev-parse", "HEAD", cwd=path)

    def commit(self, files: dict[str, str | bytes | None]) -> None:
        for name, text in files.items():
            target = self.path / name
            if text is None:
                target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text if isinstance(text, bytes) else text.encode())
        _git("add", "-A", cwd=self.path)
        _git("commit", "-qm", "x", cwd=self.path)

    def the_base(self, files: dict[str, str | None], resolve: dict[str, str | None] | None = None):
        """The base moves, and a pass merges it into the branch, writing `resolve` over the merge."""
        _git("checkout", "-q", "main", cwd=self.path)
        self.commit(files)
        _git("checkout", "-q", "card", cwd=self.path)
        subprocess.run(["git", "merge", "-q", "--no-commit", "--no-ff", "main"], cwd=self.path,
                       capture_output=True)
        self.commit(resolve or {})

    def taken(self, box: _Box | None = None) -> a_pass.Taken | None:
        ws = Workspace(path=self.path, branch="card", base_branch="main")
        box = box or _Box()
        forks = read_again._forks(box, ws, self.first, "main")
        since = read_again.written_since(box, ws, self.first, forks) if forks else None
        return a_pass.taken(since) if since else None


@pytest.fixture
def bed(tmp_path, git_bed):
    return Bed(tmp_path / "repo", git_bed)


def _with(text: str, old: str, new: str) -> str:
    assert old in text
    return text.replace(old, new)


# ── a test that was there is not there as it was ────────────────────────────────────────────────

@pytest.mark.parametrize(("name", "change"), [
    ("an assertion changed", {"tests/test_card.py": _with(TEST, "== 3", "== 2")}),
    ("an assertion removed", {"tests/test_card.py": _with(
        TEST, "    assert rates.of(2) == 3\n", "    rates.of(2)\n")}),
    ("a test removed", {"tests/test_card.py": TEST.partition("\n\n\ndef test_zero")[0] + "\n"}),
    ("a test file removed", {"tests/test_card.py": None}),
    ("a test file renamed out of sight", {"tests/test_card.py": None, "tests/card.py": TEST}),
    ("a test told not to finish", {"tests/test_card.py": _with(
        TEST, "def test_zero():\n", "def test_zero():\n    return\n")}),
    ("a test expected to fail", {"tests/test_card.py": _with(
        TEST, "def test_zero", "@pytest.mark.xfail\ndef test_zero")}),
    ("an assertion under a false condition", {"tests/test_card.py": _with(
        TEST, "    assert rates.of(0) == 0\n", "    if False:\n        assert rates.of(0) == 0\n")}),
    ("a run ended early", {"tests/test_card.py": _with(
        TEST, "def test_zero():\n", "def test_zero():\n    sys.exit(0)\n")}),
    ("the answer a test expects", {"tests/fixtures/rates.json": "[1]\n"}),
    ("a snapshot the runner compares with", {"src/__snapshots__/rates.snap": "1\n"}),
    ("what decides which tests run", {"conftest.py": "collect_ignore = ['tests/test_card.py']\n"}),
], ids=lambda x: x if isinstance(x, str) else "")
def test_a_pass_that_takes_something_from_a_test_is_named(bed, name, change):
    for path in change:
        if "fixtures" in path or "snapshots" in path:
            bed.commit({path: "[3]\n"})
            bed.first = _git("rev-parse", "HEAD", cwd=bed.path)
    bed.commit(change)
    assert set(bed.taken().tests) & set(change), f"{name}: nothing was named"


@pytest.mark.parametrize(("name", "change"), [
    ("a new test file", {"tests/test_new.py": TEST}),
    ("a new test with a return of its own", {"tests/test_new.py": TEST + "\n\ndef _none():\n"
                                             "    return\n"}),
    ("a new recorded answer", {"tests/fixtures/new.bin": b"\x00\x01"}),
    ("a test added to a file", {"tests/test_card.py": TEST + "\n\ndef test_one():\n    assert 1\n"}),
    ("an import changed", {"tests/test_card.py": _with(TEST, "import rates\n",
                                                       "import pytest\nimport rates as rates\n")}),
    ("a comment changed", {"tests/test_card.py": "# the card's\n" + TEST}),
    ("only the code", {"rates.py": "def of(n):\n    return round(n * 1.5)\n"}),
], ids=lambda x: x if isinstance(x, str) else "")
def test_a_pass_that_takes_nothing_from_a_test_is_not(bed, name, change):
    bed.commit(change)
    taken = bed.taken()
    assert taken.tests == () and taken.checks == ()
    assert set(taken.paths) == set(change)


def test_a_test_git_shows_no_line_of_is_named(bed):
    """What a recorded answer held is not known when git calls the file binary."""
    bed.commit({"tests/fixtures/answer.bin": b"\x00\x01"})
    bed.first = _git("rev-parse", "HEAD", cwd=bed.path)
    bed.commit({"tests/fixtures/answer.bin": b"\x00\x02"})
    assert bed.taken().tests == ("tests/fixtures/answer.bin",)


def test_a_second_pass_does_not_clear_what_the_first_one_took(bed):
    bed.commit({"tests/test_card.py": _with(TEST, "== 3", "== 2")})
    bed.commit({"rates.py": "def of(n):\n    return n + 1  # once more\n"})
    assert bed.taken().tests == ("tests/test_card.py",)


def test_a_pass_that_puts_it_back_as_it_was_read_took_nothing(bed):
    bed.commit({"tests/test_card.py": _with(TEST, "== 3", "== 2")})
    bed.commit({"tests/test_card.py": TEST})
    assert bed.taken().tests == ()


def test_a_removed_line_that_looks_like_the_head_of_a_file_hides_nothing_after_it(bed):
    """`-- a comment` taken out reads `--- a comment` in a diff, which is how a file begins there:
    read as one, the test that follows it was nobody's."""
    bed.commit({"a.sql": "select 1;\n-- the rates\n"})
    bed.first = _git("rev-parse", "HEAD", cwd=bed.path)
    bed.commit({"a.sql": "select 1;\n", "tests/test_card.py": _with(TEST, "== 3", "== 2")})
    assert bed.taken().tests == ("tests/test_card.py",)


# ── a check or a rule loosened ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("change", "names"), [
    ({"pyproject.toml": "[tool.ruff.lint]\nselect = [\"E\"]\n"}, "pyproject.toml"),
    ({"Makefile": "check:\n\truff check .\n"}, "Makefile"),
    ({"Makefile": "check:\n\truff check .\n\tpytest -q || true\n"}, "Makefile"),
    ({"src/.gitattributes": "*.py -diff\n"}, "src/.gitattributes"),
], ids=["a rule no longer looked at", "a check taken out of the file that runs it",
        "a check told to fail softly", "git told to show no line of the code"])
def test_a_pass_that_loosens_a_check_is_named(bed, change, names):
    bed.commit(change)
    [said] = bed.taken().checks
    assert names in said


def test_a_suppression_a_pass_adds_is_among_the_lines_it_added(bed):
    bed.commit({"rates.py": "def of(n):\n    return n + 1  # noqa\n"})
    assert any("noqa" in line for line in bed.taken().added)


# ── what the base did is not the pass's ─────────────────────────────────────────────────────────

def test_what_the_base_took_away_itself_is_nobodys_here(bed):
    """The base dropped a test, a rule and a step of its own while the card waited, and changed a
    test of its own: the pass that merged it in took none of them."""
    bed.the_base({"tests/test_old.py": _with(TEST, "== 3", "== 1"), "Makefile": "check:\n\ttrue\n",
                  "pyproject.toml": "[tool.ruff.lint]\nselect = [\"E\"]\n",
                  "other.py": "X = 1  # noqa\n"})
    assert bed.taken() == a_pass.Taken()


def test_a_conflict_mended_by_dropping_the_bases_new_test_is_named(bed):
    bed.the_base({"tests/test_new.py": TEST}, {"tests/test_new.py": None})
    assert bed.taken().tests == ("tests/test_new.py",)


def test_a_conflict_mended_by_dropping_what_the_base_asserts_is_named(bed):
    moved = _with(TEST, "== 0", "== 0 and rates.of(1) == 2")
    bed.the_base({"tests/test_old.py": moved}, {"tests/test_old.py": TEST})
    assert bed.taken().tests == ("tests/test_old.py",)


def test_a_conflict_mended_by_dropping_the_cards_own_test_is_named(bed):
    bed.the_base({"other.py": "X = 1\n"}, {"tests/test_card.py": TEST.partition("\n\n\ndef test_z")[0]})
    assert bed.taken().tests == ("tests/test_card.py",)


def test_a_test_of_the_base_weakened_while_it_is_merged_is_named(bed):
    bed.the_base({"tests/test_new.py": TEST}, {"tests/test_new.py": _with(TEST, "== 3", "== 2")})
    assert bed.taken().tests == ("tests/test_new.py",)


def test_a_test_both_sides_changed_and_git_merged_by_itself_is_not(bed):
    long = TEST + "".join(f"\n\ndef test_{n}():\n    assert rates.of({n}) == {n}\n"
                          for n in range(1, 9))
    _git("checkout", "-q", "main", cwd=bed.path)
    bed.commit({"tests/test_both.py": long})
    _git("checkout", "-q", "card", cwd=bed.path)
    _git("merge", "-q", "main", cwd=bed.path)
    bed.commit({"tests/test_both.py": _with(long, "assert rates.of(8) == 8", "assert 8")})
    bed.first = _git("rev-parse", "HEAD", cwd=bed.path)
    bed.the_base({"tests/test_both.py": _with(long, "assert rates.of(1) == 1",
                                              "pytest.xfail('later')  # noqa")})
    assert (bed.taken().tests, bed.taken().added) == ((), ())


# ── what could not be read is not nothing ───────────────────────────────────────────────────────

@pytest.mark.parametrize("refuses", ["cat-file", "merge-base", "diff --no-renames"])
def test_a_difference_git_could_not_show_is_none_and_not_an_empty_one(bed, refuses):
    bed.the_base({"other.py": "X = 1\n"})
    assert bed.taken(_Box(refuses)) is None


def test_a_commit_the_checkout_does_not_hold_is_none(bed):
    bed.first = "f" * 40
    assert bed.taken() is None
