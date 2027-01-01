"""A release's notes are assembled from a line each pull request carries (#517).

WHAT WAS MISSING. A release's notes were drafted by hand at the cut, from the milestone's merged
pull requests (docs/RELEASING.md, "Before the cut"), and they lived only on the GitHub release
page: not in the tree, not greppable, never reviewed beside the change they describe. Drafting
them was also the one step of the process an agent could get subtly wrong. Raised in the review
of #510.

Now each pull request carries its line as a FRAGMENT, `changes/<issue>.<type>.md`, and
`scripts/release_notes.py` does the rest. This file runs it offline, with fake inputs:

  check     a pull request adds or edits a fragment, or carries the label `no-release-note`;
            every fragment is well formed, and none ends with its own reference; a final
            version is declared only with its notes
  assemble  the version's section goes to the top of CHANGELOG.md, the fragments it used are
            removed, and what it prints is what the release page carries
  page      a final's page reads CHANGELOG.md, a candidate's the fragments, and neither ever
            fails the release run, which by then has published the images under the tag
  a key     a fragment named by its card's key is numbered by the pull request that added it, in
            real git: squashed, merged, rebased, added twice, put back by the revert of a version
            pull request, and in a shallow clone
  the CI    `.github/workflows/release-note.yml`'s own step, run in a repository whose HEAD is
            a pull request's merge commit, as GitHub builds it
  the docs  every command they give is one the script has; the types and the label are its own
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests import the_git_bed

git_bed = the_git_bed.git_bed

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "release_notes.py"
PAGE_SCRIPT = ROOT / "scripts" / "release-page-body.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "release-note.yml"
RELEASING = ROOT / "docs" / "RELEASING.md"
AGENT = ROOT / ".claude" / "agents" / "release-manager.md"
CONTRIBUTING = ROOT / "CONTRIBUTING.md"

PREAMBLE = "# Changelog\n\nWhat changed in each release, newest first.\n"


def _load():
    """The script as a module, for the values it EXPORTS: its types and its label."""
    spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["release_notes"] = module          # a dataclass looks its module up by name
    spec.loader.exec_module(module)
    return module


NOTES = _load()
LABEL = NOTES.LABEL
TYPES = dict(NOTES.TYPES)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """The root of a checkout, as far as the script reads one: on `main`, between two releases."""
    (tmp_path / "changes").mkdir()
    (tmp_path / "CHANGELOG.md").write_text(PREAMBLE)
    _declare(tmp_path, "0.7.0.dev0")
    return tmp_path


def _declares(version: str) -> str:
    return f'[project]\nname = "beeverforge"\nversion = "{version}"\n'


def _declare(tree: Path, version: str) -> None:
    (tree / "pyproject.toml").write_text(_declares(version))


def _fragment(tree: Path, name: str, text: str) -> Path:
    path = tree / "changes" / name
    path.write_text(text + "\n")
    return path


def _run(tree: Path, *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=tree, input=stdin,
                          capture_output=True, text=True, timeout=60)


def _check(tree: Path, changed: list[tuple[str, str]], labels: tuple[str, ...] = ()):
    """The check, fed what `git diff --name-status --no-renames` prints and the event's labels."""
    listing = "".join(f"{status}\t{path}\n" for status, path in changed)
    return _run(tree, "check", "--labels", json.dumps(list(labels)), stdin=listing)


# ── the check a pull request meets ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["A", "M"])
def test_a_pull_request_that_adds_or_edits_a_fragment_carries_its_note(tree, status):
    _fragment(tree, "531.fix.md", "A candidate's page installs the candidate.")

    done = _check(tree, [(status, "changes/531.fix.md"), ("M", "beeverforge/cli.py")])

    assert done.returncode == 0, done.stderr
    assert "changes/531.fix.md" in done.stdout


def test_a_pull_request_without_one_is_told_how_to_carry_it(tree):
    done = _check(tree, [("M", "beeverforge/cli.py")])

    assert done.returncode == 1, done.stdout
    assert "changes/<issue>.<type>.md" in done.stderr
    assert "changes/<key>.<type>.md" in done.stderr and f"`{LABEL}`" in done.stderr
    assert all(name in done.stderr for name in TYPES), done.stderr
    assert "CONTRIBUTING.md" in done.stderr, "the sentence does not say where the example is"


def test_removing_a_fragment_is_not_carrying_one(tree):
    done = _check(tree, [("D", "changes/531.fix.md"), ("M", "beeverforge/cli.py")])

    assert done.returncode == 1, "a pull request that only deletes a line was read as carrying one"


def test_the_label_exempts_a_pull_request_and_no_other_label_does(tree):
    docs_only = [("M", "docs/RELEASING.md")]

    assert _check(tree, docs_only, labels=("documentation", LABEL)).returncode == 0
    assert _check(tree, docs_only, labels=("documentation", "bug")).returncode == 1


@pytest.mark.parametrize("name, text, said", [
    ("531.feature.md", "A line.", "`feature` is not a type of release note"),
    ("notes.md", "A line.", "is named `changes/<issue>.<type>.md`"),
    ("abc-12.fix.md", "A line.", "by its card's key, `changes/<key>.<type>.md`"),
    ("531.fix.txt", "A line.", "is named `changes/<issue>.<type>.md`"),
    ("531.fix.md", "", "is empty"),
    ("531.fix.md", "A sentence wrapped the way an editor\nwraps it at a hundred columns.", "line 2"),
    ("531.fix.md", "**Lead.**\n- a sub-item that goes on\n  past its line.", "line 3"),
])
def test_a_file_in_changes_that_is_not_a_fragment_is_refused_by_name_even_with_the_label(
        tree, name, text, said):
    _fragment(tree, name, text)

    done = _check(tree, [("A", f"changes/{name}")], labels=(LABEL,))

    assert done.returncode == 1, done.stdout
    assert f"changes/{name}" in done.stderr and said in done.stderr, done.stderr


def test_an_unknown_type_is_answered_with_the_types_there_are(tree):
    _fragment(tree, "531.feature.md", "A line.")

    done = _check(tree, [("A", "changes/531.feature.md")])

    assert all(name in done.stderr for name in TYPES), done.stderr


def test_a_fragment_may_carry_sub_items_paragraphs_and_a_command(tree):
    _fragment(tree, "531.upgrade.md",
              "**Lead.** One sentence, however long it is.\n- a sub-item\n- another\n\n"
              "A second paragraph.\n\n```bash\nsh install.sh --version v0.7.0\n--force\n```")

    done = _check(tree, [("A", "changes/531.upgrade.md")])

    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("name, text, reference", [
    pytest.param("654.fix.md", "A line (#654).", "(#654)", id="issue-with-period"),
    pytest.param("654.fix.md", "A line (#654)", "(#654)", id="issue-bare"),
    pytest.param("654.fix.md", "A line (#654).\r", "(#654)", id="issue-crlf"),
    pytest.param("GHSA-abcd-efgh-ijkm.security.md", "A line (GHSA-abcd-efgh-ijkm).",
                 "(GHSA-abcd-efgh-ijkm)", id="ghsa-with-period"),
    pytest.param("GHSA-abcd-efgh-ijkm.security.md", "A line (GHSA-abcd-efgh-ijkm)",
                 "(GHSA-abcd-efgh-ijkm)", id="ghsa-bare"),
    # #813: the endings #659's check let through, each printed with its reference twice
    pytest.param("654.fix.md", "Fixed (#654)!", "(#654)", id="issue-exclamation-mark"),
    pytest.param("654.fix.md", "Fixed (#654)?", "(#654)", id="issue-question-mark"),
    pytest.param("654.fix.md", "Fixed (#654);", "(#654)", id="issue-semicolon"),
    pytest.param("654.fix.md", "Fixed (#654) .", "(#654)", id="issue-space-before-the-stop"),
    pytest.param("GHSA-abcd-efgh-ijkm.security.md", "Fixed (GHSA-ABCD-EFGH-IJKM).",
                 "(GHSA-abcd-efgh-ijkm)", id="ghsa-upper-case"),
    # without its parentheses it reads twice too: 0.7.0's two advisories were written this way
    pytest.param("GHSA-abcd-efgh-ijkm.security.md", "Details in GHSA-abcd-efgh-ijkm.",
                 "(GHSA-abcd-efgh-ijkm)", id="ghsa-without-parentheses"),
    pytest.param("654.fix.md", "Fixed in #654", "(#654)", id="issue-without-parentheses"),
    pytest.param("GHSA-abcd-efgh-ijkm.security.md", "Details in `GHSA-abcd-efgh-ijkm`.",
                 "(GHSA-abcd-efgh-ijkm)", id="ghsa-as-code"),
])
def test_a_fragment_that_ends_with_its_own_reference_is_refused_and_told_to_drop_it(
        tree, name, text, reference):
    """The assembly adds the reference from the file name: one the text carries reads twice, as
    0.6.0's notes read "(#654) (#654)" (#659), with or without its parentheses, whatever mark
    or space closes it, and in whatever case the advisory's id is written (#813)."""
    _fragment(tree, name, text)

    done = _check(tree, [("A", f"changes/{name}")])

    assert done.returncode == 1, done.stdout
    assert f"changes/{name}" in done.stderr and reference in done.stderr, done.stderr
    assert "drop it, the assembly adds it from the file name" in done.stderr, done.stderr


@pytest.mark.parametrize("text", [
    pytest.param("Covers (#654):\n- Jira", id="colon-before-sub-items"),
    pytest.param("**Lead (#654).**\n- one detail", id="bold-lead-line"),
    pytest.param("Lead (#654).  \n- one detail", id="trailing-spaces-after-the-lead-line"),
    pytest.param("**Lead, fixed in #654!**\n- one detail", id="bold-lead-line-without-parentheses"),
])
def test_a_lead_line_that_ends_with_its_own_reference_is_refused_even_with_sub_items_below(
        tree, text):
    """The reference closes the FIRST line of the item, so that is where it would read twice."""
    _fragment(tree, "654.fix.md", text)

    done = _check(tree, [("A", "changes/654.fix.md")])

    assert done.returncode == 1, done.stdout
    assert "changes/654.fix.md" in done.stderr and "(#654)" in done.stderr, done.stderr


@pytest.mark.parametrize("name, text, reference", [
    pytest.param("654.fix.md", "Follows the fix of (#653).", "(#654)", id="another-number"),
    pytest.param("654.fix.md", "Closes what (#654) left open, and more.", "(#654)",
                 id="own-number-mid-text"),
    pytest.param("GHSA-abcd-efgh-ijkm.security.md", "A line that cites (#654).",
                 "(GHSA-abcd-efgh-ijkm)", id="ghsa-citing-an-issue"),
    pytest.param("654.fix.md", "Follows the fix of #1654.", "(#654)",
                 id="another-number-that-ends-in-its-own"),
    pytest.param("GHSA-abcd-efgh-ijkm.security.md", "Follows GHSA-wxyz-wxyz-wxyz.",
                 "(GHSA-abcd-efgh-ijkm)", id="another-advisory"),
    pytest.param("GHSA-abcd-efgh-ijkm.security.md",
                 "GHSA-abcd-efgh-ijkm found it, and the advisory has the rest.",
                 "(GHSA-abcd-efgh-ijkm)", id="own-advisory-mid-text"),
])
def test_a_fragment_that_cites_another_number_or_its_own_before_its_end_still_passes(
        tree, name, text, reference):
    _fragment(tree, name, text)

    done = _check(tree, [("A", f"changes/{name}")])

    assert done.returncode == 0, done.stderr
    notes = _run(tree, "preview", "0.7.0")
    assert notes.returncode == 0, notes.stderr
    assert f"- {text[:-1]} {reference}.\n" in notes.stdout, "it does not close once with its own"


def test_a_final_version_is_declared_only_with_its_notes(tree):
    """The final's version pull request is where the notes are assembled, and the check sees it."""
    _declare(tree, "0.7.0")
    version_pr = [("M", "pyproject.toml"), ("M", "beeverforge/__init__.py")]

    missing = _check(tree, version_pr, labels=(LABEL,))
    assert missing.returncode == 1 and "assemble 0.7.0" in missing.stderr, missing.stderr

    (tree / "CHANGELOG.md").write_text(PREAMBLE + "\n## 0.7.0 (2026-10-21)\n\n### Fixes\n\n- x (#1).\n")
    assert _check(tree, version_pr, labels=(LABEL,)).returncode == 0

    _fragment(tree, "9540.fix.md", "Left out of the notes.")
    leftover = _check(tree, version_pr, labels=(LABEL,))
    assert leftover.returncode == 1 and "changes/9540.fix.md" in leftover.stderr, leftover.stderr

    # AFTER THE FINAL, a backport for the next patch brings its fragment to a branch that still
    # declares the final: that is the next notes' first line, not a forgotten one
    backport = _check(tree, [("A", "changes/9540.fix.md"), ("M", "beeverforge/cli.py")])
    assert backport.returncode == 0, backport.stderr


# ── the assembly ────────────────────────────────────────────────────────────────────────────────


def test_the_assembly_writes_the_version_on_top_and_removes_what_it_used(tree):
    older = "## 0.6.0 (2026-10-14)\n\n### Fixes\n\n- An older line (#1).\n"
    (tree / "CHANGELOG.md").write_text(PREAMBLE + "\n" + older)
    _fragment(tree, "9540.fix.md", "A defect that no longer happens.")
    _fragment(tree, "9541.highlight.md", "**The headline.**")

    done = _run(tree, "assemble", "0.7.0", "--date", "2026-10-21")

    assert done.returncode == 0, done.stderr
    written = (tree / "CHANGELOG.md").read_text()
    assert written.startswith(PREAMBLE), "the file's own introduction was not kept on top"
    assert written.index("## 0.7.0 (2026-10-21)") < written.index("## 0.6.0 (2026-10-14)"), written
    assert written.endswith(older), "the older version's notes were changed"
    assert not list((tree / "changes").iterdir()), "the fragments it used are still there"
    assert "- A defect that no longer happens (#9540)." in written

    # WHAT IT PRINTS IS WHAT THE PAGE CARRIES: the version pull request's body is the page's notes
    page = _run(tree, "page", "v0.7.0")
    assert done.stdout == page.stdout, (done.stdout, page.stdout)
    assert done.stdout.startswith("### Highlights"), done.stdout


def _merged(tree: Path, listed: dict) -> str:
    path = tree / "merged.json"
    path.write_text(json.dumps(listed))
    return str(path)


MERGED = {"since": "v0.6.0", "pulls": [
    {"number": 9550, "title": "A release run tries again what the network drops (#9549)",
     "issues": [9549]},
    {"number": 9552, "title": "Two issues at once", "issues": [9551, 9553]},
    {"number": 9554, "title": "No issue", "issues": []},
    {"sha": "1234567", "title": "A commit pushed with no pull request"},
], "issues": [
    {"number": 9549, "title": "A dropped connection stops a run", "pulls": [9550]},
    {"number": 9551, "title": "The first of two", "pulls": [9552]},
    {"number": 9553, "title": "Closed twice", "pulls": [9552, 9555]},
    {"number": 9557, "title": "", "pulls": [9552]},
]}


def test_the_notes_end_with_every_pull_request_merged_since_the_last_release(tree):
    """#909: a release names everything that went into `main` since the release before it, so
    the maintainers can follow it every day, pull requests labelled `no-release-note` too."""
    _fragment(tree, "9540.fix.md", "A defect that no longer happens.")
    done = _run(tree, "assemble", "0.7.0", "--date", "2026-10-21", "--merged",
                _merged(tree, MERGED))
    assert done.returncode == 0, done.stderr
    assert done.stdout.index("### Fixes") < done.stdout.index("### Issues closed since v0.6.0") \
        < done.stdout.index("### Merged since v0.6.0")
    # #912: the issues by their own titles, before the pull requests
    assert ("### Issues closed since v0.6.0\n\n"
            "- #9549 A dropped connection stops a run (pull request #9550)\n"
            "- #9551 The first of two (pull request #9552)\n"
            "- #9553 Closed twice (pull requests #9552, #9555)\n"
            "- #9557 (pull request #9552)\n\n"
            "### Merged since v0.6.0\n\n") in done.stdout, done.stdout
    assert done.stdout.endswith(
        "### Merged since v0.6.0\n\n"
        "- #9550 A release run tries again what the network drops (#9549), issue #9549\n"
        "- #9552 Two issues at once, issues #9551, #9553\n"
        "- #9554 No issue\n"
        "- `1234567` A commit pushed with no pull request\n")
    # no closing word: the version pull request's description carries these lines
    assert not re.search(r"\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\s+#", done.stdout, re.I)
    assert done.stdout == _run(tree, "page", "v0.7.0").stdout, "the page carries the list too"


def test_a_name_in_a_title_notifies_nobody_from_the_release_page(tree):
    """Review of #910: an `@name` in a title would notify that person from the release page."""
    listed = {"since": "v0.6.0", "pulls": [
        {"number": 9556, "title": "Thanks to @someone for the report", "issues": [9559]},
        {"sha": "89abcde", "title": "Reverted for @someone-else"}],
        "issues": [{"number": 9559, "title": "Reported by @a-third", "pulls": [9556]}]}
    done = _run(tree, "assemble", "0.7.0", "--merged", _merged(tree, listed))
    assert done.returncode == 0, done.stderr
    assert "@someone" not in done.stdout and "@\u200bsomeone for" in done.stdout
    assert "@\u200bsomeone-else" in done.stdout
    assert "@a-third" not in done.stdout and "@\u200ba-third" in done.stdout


def test_a_release_whose_pull_requests_close_no_issue_says_so(tree):
    """#912: the section is there whenever something merged, and says when no issue was closed."""
    listed = {"since": "v0.6.0", "pulls": [{"number": 9556, "title": "Internal", "issues": []}],
              "issues": []}
    done = _run(tree, "assemble", "0.7.0", "--merged", _merged(tree, listed))
    assert done.returncode == 0, done.stderr
    assert ("### Issues closed since v0.6.0\n\n"
            "No pull request merged since v0.6.0 closes an issue of this repository.\n") \
        in done.stdout, done.stdout


def test_a_release_with_no_fragment_is_noted_by_what_merged(tree):
    done = _run(tree, "assemble", "0.7.0", "--date", "2026-10-21", "--merged",
                _merged(tree, MERGED))
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith(NOTES.NO_FRAGMENT), done.stdout
    assert "### Merged since v0.6.0" in done.stdout
    assert "## 0.7.0 (2026-10-21)" in (tree / "CHANGELOG.md").read_text()


def test_a_release_with_no_fragment_and_nothing_merged_is_refused(tree):
    done = _run(tree, "assemble", "0.7.0", "--merged", _merged(tree, {"since": "v0.6.0",
                                                                      "pulls": [], "issues": []}))
    assert done.returncode == 1 and "no fragment" in done.stderr
    assert (tree / "CHANGELOG.md").read_text() == PREAMBLE


_NONE: dict = {"issues": []}


@pytest.mark.parametrize("listed", [
    "not json", {"pulls": [], **_NONE}, {"since": "0.6.0", "pulls": [], **_NONE},
    {"since": "v0.6.0", **_NONE},
    {"since": "v0.6.0", "pulls": [{"number": "9550", "title": "x", "issues": []}], **_NONE},
    {"since": "v0.6.0", "pulls": [{"number": 9550, "title": "x\ny", "issues": []}], **_NONE},
    {"since": "v0.6.0", "pulls": [{"number": 9550, "title": "x", "issues": ["#1"]}], **_NONE},
    {"since": "v0.6.0", "pulls": [{"title": "neither a number nor a sha"}], **_NONE},
    {"since": "v0.6.0", "pulls": []},
    {"since": "v0.6.0", "pulls": [], "issues": [{"number": "1", "title": "x", "pulls": [2]}]},
    {"since": "v0.6.0", "pulls": [], "issues": [{"number": 1, "title": "x\ny", "pulls": [2]}]},
    {"since": "v0.6.0", "pulls": [], "issues": [{"number": 1, "title": "x", "pulls": []}]},
    {"since": "v0.6.0", "pulls": [], "issues": [{"number": 1, "title": "x", "pulls": ["#2"]}]},
    {"since": "v0.6.0", "pulls": [], "commits": {"a" * 40: "9550"}, **_NONE},
], ids=["not json", "no since", "since not a tag", "no pulls", "number not a number",
        "title of two lines", "issue not a number", "neither", "no issues",
        "issue's number not a number", "issue's title of two lines", "issue closed by nothing",
        "issue's pull request not a number", "a commit's pull request not a number"])
def test_a_list_the_assembly_cannot_read_is_refused_and_nothing_is_written(tree, listed):
    _fragment(tree, "9540.fix.md", "A line.")
    path = tree / "merged.json"
    path.write_text(listed if isinstance(listed, str) else json.dumps(listed))
    done = _run(tree, "assemble", "0.7.0", "--merged", str(path))
    assert done.returncode == 1 and "merged.json" in done.stderr, done.stderr
    assert (tree / "CHANGELOG.md").read_text() == PREAMBLE
    assert (tree / "changes" / "9540.fix.md").exists()


def test_the_notes_read_in_the_order_a_reader_looks(tree):
    for number, name in enumerate(reversed(TYPES), start=100):
        _fragment(tree, f"{number}.{name}.md", f"A {name} line.")
    _fragment(tree, "10.behaviour.md", "The tenth.")
    _fragment(tree, "9.behaviour.md", "The ninth.")
    _fragment(tree, "GHSA-abcd-efgh-ijkm.behaviour.md", "The advisory's.")

    notes = _run(tree, "preview", "0.7.0").stdout

    headings = re.findall(r"^### (.+)$", notes, re.M)
    assert headings == list(TYPES.values()), headings
    assert notes.index("The ninth (#9).") < notes.index("The tenth (#10)."), "#10 sorted as text"
    assert notes.index("The tenth (#10).") < notes.index("The advisory's (GHSA-abcd-efgh-ijkm).")


def test_each_line_closes_with_its_reference_and_keeps_its_sub_items(tree):
    _fragment(tree, "531.fix.md", "A plain sentence.")
    _fragment(tree, "532.fix.md", "**A bold lead.**\n- one detail\n- another")
    _fragment(tree, "9533.fix.md", "- Written with its own dash.")
    _fragment(tree, "534.fix.md", "The board's own columns. That covers:\n- Jira\n- GitHub")

    notes = _run(tree, "preview", "0.7.0").stdout

    # EACH FROM THE START OF ITS LINE: `- - Written…` holds `- Written…`
    assert "\n- A plain sentence (#531).\n" in notes
    assert "\n- **A bold lead.** (#532)\n  - one detail\n  - another\n" in notes
    assert "\n- Written with its own dash (#9533).\n" in notes
    assert "\n- The board's own columns. That covers (#534):\n  - Jira\n" in notes


@pytest.mark.parametrize("version, why", [
    ("0.7.0-rc.1", "is not a final version"),
    ("0.6.0", "already has the notes of 0.6.0"),
])
def test_the_assembly_refuses_what_it_should_not_write(tree, version, why):
    (tree / "CHANGELOG.md").write_text(PREAMBLE + "\n## 0.6.0 (2026-10-14)\n\n- x (#1).\n")
    _fragment(tree, "9540.fix.md", "A line.")
    before = (tree / "CHANGELOG.md").read_text()

    done = _run(tree, "assemble", version)

    assert done.returncode != 0 and why in done.stderr, done.stderr
    assert (tree / "CHANGELOG.md").read_text() == before
    assert (tree / "changes" / "9540.fix.md").exists()


def test_the_assembly_refuses_a_version_with_no_line_or_a_broken_one(tree):
    assert "no fragment" in _run(tree, "assemble", "0.7.0").stderr

    _fragment(tree, "9540.fix.md", "A good line.")
    _fragment(tree, "9541.fixes.md", "A misnamed one.")
    done = _run(tree, "assemble", "0.7.0")

    assert done.returncode == 1 and "changes/9541.fixes.md" in done.stderr, done.stderr
    assert (tree / "CHANGELOG.md").read_text() == PREAMBLE, "it wrote half the notes"
    assert (tree / "changes" / "9540.fix.md").exists()


def test_the_preview_writes_nothing(tree):
    _fragment(tree, "9540.fix.md", "A line.")

    done = _run(tree, "preview", "0.7.0")

    assert done.returncode == 0 and done.stdout.startswith("## 0.7.0 (unreleased)\n"), done.stdout
    assert (tree / "CHANGELOG.md").read_text() == PREAMBLE
    assert (tree / "changes" / "9540.fix.md").exists()


# ── the release page ────────────────────────────────────────────────────────────────────────────


def test_a_final_page_carries_its_section_and_a_candidate_page_the_fragments(tree):
    (tree / "CHANGELOG.md").write_text(PREAMBLE + "\n## 0.7.0 (2026-10-21)\n\n### Fixes\n\n"
                                       "- Shipped in the final (#1).\n")
    _fragment(tree, "9600.fix.md", "Waiting for the next one.")

    final = _run(tree, "page", "v0.7.0").stdout
    candidate = _run(tree, "page", "v0.8.0-rc.1").stdout

    assert "Shipped in the final (#1)." in final and "Waiting" not in final, final
    assert "Waiting for the next one (#9600)." in candidate and "Shipped" not in candidate
    assert "0.8.0 so far" in candidate, candidate


@pytest.mark.parametrize("tag, said", [
    ("v0.8.0", "The notes of 0.8.0 are not in CHANGELOG.md"),
    ("v0.8.0-rc.1", "No release-note fragment yet"),
])
def test_a_page_without_its_notes_says_so_and_never_fails_the_run(tree, tag, said):
    done = _run(tree, "page", tag)

    assert done.returncode == 0, done.stderr
    assert said in done.stdout, done.stdout


def test_a_candidate_page_leaves_a_broken_fragment_out_and_says_so_in_the_run(tree):
    _fragment(tree, "9600.fix.md", "A good line.")
    _fragment(tree, "601.fixes.md", "A misnamed one.")

    done = _run(tree, "page", "v0.8.0-rc.1")

    assert done.returncode == 0 and "A good line (#9600)." in done.stdout, done.stdout
    assert "::warning::changes/601.fixes.md" in done.stderr, done.stderr


def test_a_candidate_page_leaves_out_a_fragment_that_ends_with_its_own_reference(tree):
    _fragment(tree, "9600.fix.md", "A good line.")
    _fragment(tree, "654.fix.md", "A line (#654).")

    done = _run(tree, "page", "v0.8.0-rc.1")

    assert done.returncode == 0 and "A good line (#9600)." in done.stdout, done.stdout
    assert "(#654)" not in done.stdout, "the page printed the line that reads its number twice"
    assert "::warning::changes/654.fix.md" in done.stderr, done.stderr


def _page_from(tree: Path, tag: str, *, with_notes: bool = True) -> subprocess.CompletedProcess:
    """The page as the release job writes it, from a checkout whose root is `tree`."""
    (tree / "scripts").mkdir(exist_ok=True)
    shutil.copy(PAGE_SCRIPT, tree / "scripts" / PAGE_SCRIPT.name)
    if with_notes:
        shutil.copy(SCRIPT, tree / "scripts" / SCRIPT.name)
    return subprocess.run(["sh", "scripts/release-page-body.sh", tag], cwd=tree,
                          capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("tag", ["v0.7.0", "v0.7.0-rc.1"])
def test_the_release_page_carries_the_notes_under_the_install_block(tree, tag):
    if "-" in tag:
        _fragment(tree, "9600.fix.md", "The line of this release.")
    else:
        (tree / "CHANGELOG.md").write_text(PREAMBLE + "\n## 0.7.0 (2026-10-21)\n\n### Fixes\n\n"
                                           "- The line of this release (#9600).\n")

    page = _page_from(tree, tag)

    assert page.returncode == 0, page.stderr
    out = page.stdout
    assert out.index("### Install") < out.index("Verify the assets") < out.index("### Fixes"), out
    assert "- The line of this release (#9600).\n" in out, out


def test_a_page_whose_notes_cannot_be_written_is_still_published(tree):
    """By the page's step the images are public under the tag: a failure here burns the version."""
    page = _page_from(tree, "v0.7.0", with_notes=False)

    assert page.returncode == 0, page.stderr
    assert "### Install" in page.stdout and "adds them to this page by hand" in page.stdout


# ── the check, as CI runs it ────────────────────────────────────────────────────────────────────


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def _the_step() -> dict:
    steps = _workflow()["jobs"]["release-note"]["steps"]
    [step] = [s for s in steps if "release_notes.py check" in str(s.get("run", ""))]
    return step


def test_the_check_runs_on_every_pull_request_and_again_when_its_labels_change():
    workflow = _workflow()
    triggers = workflow.get("on") or workflow.get(True)          # YAML 1.1 reads `on` as true

    types = set(triggers["pull_request"]["types"])
    assert {"opened", "synchronize", "reopened", "labeled", "unlabeled"} <= types, types
    assert "edited" in types, "a description edited to close an issue, or not to, is not read again"
    assert workflow["permissions"] == {"contents": "read"}, "the check needs no write, nor a token"
    assert _the_step()["env"]["LABELS"] == "${{ toJSON(github.event.pull_request.labels.*.name) }}"
    steps = workflow["jobs"]["release-note"]["steps"]
    [checkout] = [s for s in steps if str(s.get("uses", "")).startswith("actions/checkout")]
    assert checkout["with"]["fetch-depth"] == 0, (
        "the history, which says that a revert puts a fragment back, is not fetched")


def _pull_request(tmp_path: Path, files: dict[str, str]) -> Path:
    """A repository whose HEAD is a pull request's merge commit, as `actions/checkout` hands it
    over: the base is the first parent, the pull request the second."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    for script in (SCRIPT, SCRIPT.with_name("nightly_release.py")):
        shutil.copy(script, repo / "scripts" / script.name)
    (repo / "README.md").write_text("x\n")

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, timeout=60)

    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "the base")
    git("switch", "-q", "-c", "the-change")
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    git("add", "-A")
    git("commit", "-q", "-m", "the change")
    git("switch", "-q", "main")
    git("merge", "-q", "--no-ff", "the-change", "-m", "the merge GitHub builds")
    return repo


def _event(where: Path, number: int, body: str | None, base: str = "main") -> Path:
    """The file of a `pull_request` event, as far as the check reads one."""
    path = where / "event.json"
    path.write_text(json.dumps({
        "pull_request": {"number": number, "body": body, "base": {"ref": base}},
        "repository": {"full_name": "an-owner/a-repo", "default_branch": "main"}}))
    return path


def _run_the_step(repo: Path, scratch: Path, labels: list[str], event: Path):
    """The workflow's own command, with what its `env` and the runner give it."""
    scratch.mkdir()
    return subprocess.run(["bash", "-e", "-c", _the_step()["run"]], cwd=repo,
                          capture_output=True, text=True, timeout=60,
                          env={**os.environ, "LABELS": json.dumps(labels),
                               "GITHUB_EVENT_PATH": str(event), "RUNNER_TEMP": str(scratch)})


@pytest.mark.parametrize("files, labels, passes", [
    ({"changes/531.fix.md": "A line.\n", "beeverforge/x.py": "x = 1\n"}, [], True),
    ({"beeverforge/x.py": "x = 1\n"}, [], False),
    ({"docs/x.md": "words\n"}, [LABEL], True),
    ({"changes/654.fix.md": "A line (#654).\n", "beeverforge/x.py": "x = 1\n"}, [], False),
    ({"changes/654.fix.md": "A line (#654).\n", "beeverforge/x.py": "x = 1\n"}, [LABEL], False),
])
def test_the_workflow_step_reads_the_pull_request_s_own_files_and_labels(
        tmp_path, files, labels, passes):
    repo = _pull_request(tmp_path, files)

    done = _run_the_step(repo, tmp_path / "runner", labels, _event(tmp_path, 9800, "Closes #531"))

    assert (done.returncode == 0) is passes, done.stdout + done.stderr


@pytest.mark.parametrize("name, body, passes", [
    ("9800.fix.md", None, True),                        # its own number; GitHub's empty description
    ("9531.fix.md", "Closes #9531", True),
    ("ABC-12.fix.md", "", True),
    ("9787.fix.md", "", False),                         # the next number, guessed
    ("9787.fix.md", "After #9787. Closes #9531", False),  # named, and not closed
])
def test_the_workflow_step_refuses_a_number_that_belongs_to_another_change(
        tmp_path, name, body, passes):
    """The command CI runs, not the script alone: the refusal existed once and no workflow asked
    for it."""
    repo = _pull_request(tmp_path, {f"changes/{name}": "A line.\n"})

    done = _run_the_step(repo, tmp_path / "runner", [], _event(tmp_path, 9800, body))

    assert (done.returncode == 0) is passes, done.stdout + done.stderr
    if not passes:
        assert f"changes/{name}" in done.stderr and "changes/9800.fix.md" in done.stderr


def test_the_event_s_text_is_in_no_command_and_in_no_variable_too_small_for_it():
    step = _the_step()
    assert "${{" not in step["run"], "the event's text is written into the command"
    assert not [name for name, value in step["env"].items() if "body" in value]


def test_the_release_job_has_the_history_its_page_numbers_a_key_fragment_from():
    job = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())["jobs"]["release"]
    assert any("release-page-body.sh" in str(step.get("run", "")) for step in job["steps"])
    [checkout] = [s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout")]
    assert checkout["with"]["fetch-depth"] == 0


# ── the tree and its documents ──────────────────────────────────────────────────────────────────


def test_this_tree_is_one_the_check_accepts():
    """Every fragment here is well formed, and a final version is not declared without its notes."""
    done = _run(ROOT, "check", "--labels", json.dumps([LABEL]))

    assert done.returncode == 0, done.stderr
    assert _run(ROOT, "preview", "0.0.0").returncode == 0


@pytest.mark.whole_tree
def test_the_changelog_is_in_the_tree_from_the_first_release_made_this_way():
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", "CHANGELOG.md"], cwd=ROOT,
                             capture_output=True, check=False)
    assert tracked.returncode == 0, "CHANGELOG.md is not tracked"

    versions = re.findall(r"^## (\d+)\.(\d+)\.(\d+)", (ROOT / "CHANGELOG.md").read_text(), re.M)
    assert all((int(a), int(b)) >= (0, 1) for a, b, _ in versions), (
        "CHANGELOG.md starts from 0.1.0, the first release whose notes were assembled")


def _subcommands() -> set[str]:
    usage = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True,
                           text=True, check=True).stdout
    return set(re.search(r"\{([a-z,]+)\}", usage).group(1).split(","))


def test_every_command_the_documents_give_is_one_the_script_has():
    commands = _subcommands()
    named = {}
    for path in (RELEASING, AGENT, CONTRIBUTING, WORKFLOW, ROOT / ".github/workflows/release.yml",
                 PAGE_SCRIPT):
        for word in re.findall(r"release_notes\.py (\w+)", path.read_text()):
            named.setdefault(word, set()).add(path.relative_to(ROOT).as_posix())

    assert set(named) <= commands, {w: p for w, p in named.items() if w not in commands}
    assert {"preview", "assemble", "page", "check"} <= {
        w for w, p in named.items() if "docs/RELEASING.md" in p}, "the process skips a command"
    assert {"preview", "assemble"} <= {
        w for w, p in named.items() if ".claude/agents/release-manager.md" in p}


def test_the_types_and_the_label_are_the_ones_the_documents_teach():
    page = RELEASING.read_text()
    section = page[page.index("## The release notes"):page.index("## Rules that do not bend")]
    # IN ORDER: the table's order is the page's, Highlights first
    taught = re.findall(r"^\s*\| `([a-z]+)` \| ([^|]+?) \|", section, re.M)
    assert taught == list(TYPES.items()), f"docs/RELEASING.md teaches {taught}, the script {TYPES}"

    contributing = CONTRIBUTING.read_text()
    assert all(f"`{name}`" in contributing for name in TYPES), "CONTRIBUTING.md misses a type"
    setup = page[page.index("## One-time setup"):page.index("## The release tracking issue")]
    for text in (contributing, section, setup):
        assert f"`{LABEL}`" in text, "a document names a label the check does not read"


# ── a fragment named by its card's key ────────────────────────────────────────────────────────


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo,
        check=True, capture_output=True, text=True, timeout=60)
    return done.stdout


def _squash_merge(repo: Path, branch: str, number: int) -> None:
    """What GitHub's squash merge leaves on main: one commit, its subject ending with `(#n)`."""
    _git(repo, "merge", "-q", "--squash", branch)
    _git(repo, "commit", "-q", "-m", f"A change (#{number})")


@pytest.fixture
def history(git_bed, tmp_path) -> Path:
    """`tree` as a repository on `main` with its base commit, which holds no fragment."""
    return the_git_bed.a_repository_with_files(git_bed, tmp_path / "history", {
        "changes/.gitkeep": "", "CHANGELOG.md": PREAMBLE,
        "pyproject.toml": _declares("0.7.0.dev0")})


def _two_cards(tree: Path) -> None:
    for key, number in (("ABC-12", 1794), ("ABC-13", 1792)):
        _git(tree, "switch", "-q", "-c", key.lower(), "main")
        _fragment(tree, f"{key}.fix.md", f"The line of the card {key.lower()} is this one.")
        _git(tree, "add", "-A")
        _git(tree, "commit", "-q", "-m", key)
        _git(tree, "switch", "-q", "main")
        _squash_merge(tree, key.lower(), number)


def test_a_fragment_named_by_its_card_key_reads_the_number_of_the_pull_request_that_merged_it(history):
    """Two cards add a fragment of the same type, and merge one after the other with no conflict:
    the notes name each by its pull request's number and never print the key."""
    _two_cards(history)

    assert _git(history, "log", "--oneline").count("\n") == 3, "a merge did not go in"
    assert not _git(history, "status", "--porcelain").strip()
    done = _run(history, "preview", "0.7.0")

    assert done.returncode == 0, done.stderr
    assert "- The line of the card abc-12 is this one (#1794)." in done.stdout, done.stdout
    assert "- The line of the card abc-13 is this one (#1792)." in done.stdout, done.stdout
    assert done.stdout.index("#1792") < done.stdout.index("#1794"), "not in the pull requests' order"
    assert "ABC-" not in done.stdout


def test_the_assembly_gives_a_key_fragment_the_number_of_its_pull_request(history):
    _two_cards(history)

    done = _run(history, "assemble", "0.7.0", "--date", "2026-10-21")

    assert done.returncode == 0, done.stderr
    written = (history / "CHANGELOG.md").read_text()
    assert "- The line of the card abc-13 is this one (#1792)." in written and "(#1794)" in written
    assert "ABC-" not in written


def test_a_key_fragment_whose_pull_request_cannot_be_read_is_refused_by_name(tree):
    _fragment(tree, "ABC-7.fix.md", "Not merged anywhere.")

    done = _run(tree, "assemble", "0.7.0", "--date", "2026-10-21")

    assert done.returncode == 1, done.stdout
    assert "changes/ABC-7.fix.md" in done.stderr and "pull request" in done.stderr, done.stderr


ASSEMBLE = ("assemble", "0.7.0", "--date", "2026-10-21")


def _add(repo: Path, name: str, text: str, subject: str) -> str:
    """One commit that adds a fragment, and its sha."""
    _fragment(repo, name, text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", subject)
    return _git(repo, "rev-parse", "HEAD").strip()


def _refused(done, name: str, *says: str) -> None:
    """The assembly stopped with one sentence about `name`, and no traceback."""
    assert done.returncode == 1, done.stdout
    assert len(done.stderr.splitlines()) == 1 and name in done.stderr, done.stderr
    assert all(said in done.stderr for said in says), done.stderr


def test_a_shallow_clone_is_refused_with_the_command_that_completes_it(history, tmp_path_factory):
    """The oldest commit of a shallow clone seems to add every file, so its subject named another
    pull request, and the notes would have said so for good."""
    _add(history, "ABC-12.fix.md", "A line.", "The change (#9794)")
    (history / "README.md").write_text("x\n")
    _git(history, "add", "-A")
    _git(history, "commit", "-q", "-m", "Another change (#9799)")
    shallow = tmp_path_factory.mktemp("clone") / "repo"
    _git(history, "clone", "-q", "--depth", "1", history.as_uri(), str(shallow))

    _refused(_run(shallow, *ASSEMBLE), "changes/ABC-12.fix.md", "cut off",
             "`git fetch --unshallow`")
    assert (shallow / "changes" / "ABC-12.fix.md").exists()

    # THE CANDIDATE'S PAGE IS WRITTEN ALL THE SAME, and the run says what its line lacks
    page = _page_from(shallow, "v0.7.0-rc.1")
    assert page.returncode == 0, page.stderr
    assert "- A line (ABC-12).\n" in page.stdout and "#9799" not in page.stdout, page.stdout
    assert "::warning::changes/ABC-12.fix.md" in page.stderr, page.stderr
    preview = _run(shallow, "preview", "0.7.0")
    assert preview.returncode == 0 and "#9799" not in preview.stdout, preview.stdout
    assert "--unshallow" in preview.stderr

    # and the remedy is one
    _git(shallow, "fetch", "-q", "--unshallow")
    done = _run(shallow, *ASSEMBLE)
    assert done.returncode == 0 and "- A line (#9794)." in done.stdout, done.stderr


def test_a_merge_that_names_no_pull_request_is_refused_with_the_name_to_give_the_file(history):
    _add(history, "ABC-12.fix.md", "A line.", "The change, pushed by hand")

    done = _run(history, *ASSEMBLE)

    _refused(done, "changes/ABC-12.fix.md", "The change, pushed by hand",
             "`changes/<number>.fix.md`")
    _git(history, "mv", "changes/ABC-12.fix.md", "changes/9794.fix.md")
    assert _run(history, *ASSEMBLE).returncode == 0, "the remedy is not one"


def test_a_merge_commit_numbers_the_fragment_as_a_squash_does(history):
    _git(history, "switch", "-q", "-c", "card")
    _add(history, "ABC-12.fix.md", "A line.", "A commit of the branch (#9143)")
    _git(history, "switch", "-q", "main")
    _git(history, "merge", "-q", "--no-ff", "card", "-m",
         "Merge pull request #9794 from an-owner/card")

    done = _run(history, *ASSEMBLE)

    assert done.returncode == 0, done.stderr
    assert "- A line (#9794)." in done.stdout, done.stdout


def test_what_github_links_the_commit_to_is_believed_before_its_subject(history):
    """A rebase merge keeps each commit's own subject, which may end with an issue's number or
    with none (#1211). The nightly release reads the pull request from GitHub and hands it over."""
    issue = _add(history, "ABC-12.fix.md", "A line.", "The change (#9143)")
    none = _add(history, "ABC-13.fix.md", "Another line.", "The change, without a number")
    listed = {**MERGED, "commits": {issue: 9154, none: 9155}}

    done = _run(history, *ASSEMBLE, "--merged", _merged(history, listed))

    assert done.returncode == 0, done.stderr
    assert "- A line (#9154)." in done.stdout and "- Another line (#9155)." in done.stdout


def test_a_card_s_second_pull_request_after_a_release_has_its_own_number(history):
    """The release removes the file, and the same card's next pull request adds it again."""
    _add(history, "ABC-12.fix.md", "The first.", "The first (#9700)")
    (history / "changes" / "ABC-12.fix.md").unlink()
    _add(history, ".gitkeep", "", "The package declares 0.6.0 (#9701)")
    _add(history, "ABC-12.fix.md", "The second.", "The second (#9702)")

    done = _run(history, *ASSEMBLE)

    assert done.returncode == 0, done.stderr
    assert "- The second (#9702)." in done.stdout, done.stdout


@pytest.mark.parametrize("types", [("fix", "behaviour"), ("fix", "behaviour", "fix")])
def test_a_key_fragment_whose_type_is_corrected_keeps_its_pull_request(history, types):
    """A later pull request renames the file, its line edited or not: the notes still name the one
    that delivered the change, under the corrected type."""
    _add(history, f"ABC-12.{types[0]}.md", "A line.", "The change (#9700)")
    for number, (was, now) in enumerate(itertools.pairwise(types), start=9705):
        (history / "changes" / f"ABC-12.{was}.md").unlink()
        _add(history, f"ABC-12.{now}.md", f"A line, {now}.", f"Its type is {now} (#{number})")

    done = _run(history, *ASSEMBLE)

    assert done.returncode == 0, done.stderr
    assert f"- A line, {types[-1]} (#9700)." in done.stdout, done.stdout


def _release(repo: Path, *merged: str) -> None:
    """The version pull request, squash-merged."""
    done = _run(repo, *ASSEMBLE, *merged)
    assert done.returncode == 0, done.stderr
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "The package declares 0.7.0 (#9801)")
    assert not list((repo / "changes").glob("*.md"))


def _revert(repo: Path, number: int) -> None:
    """The last commit on `main`, reverted by a pull request (docs/RELEASING.md, step 3)."""
    _git(repo, "revert", "--no-commit", "HEAD")
    _git(repo, "commit", "-q", "-m", f"Revert the last one (#{number})")


def test_a_key_fragment_keeps_its_number_when_the_release_that_used_it_is_reverted(history):
    """The revert adds every fragment again and delivered none of them, however often."""
    _add(history, "ABC-12.fix.md", "A line.", "The change (#9794)")
    for number in (9802, 9804):
        _release(history)
        _revert(history, number)

    done = _run(history, *ASSEMBLE)

    assert done.returncode == 0, done.stderr
    assert "- A line (#9794)." in done.stdout, done.stdout


def test_github_s_link_is_read_for_the_change_and_not_for_the_revert_of_its_release(history):
    change = _add(history, "ABC-12.fix.md", "A line.", "The change, without a number")
    listed = {**MERGED, "commits": {change: 9155}}
    merged = ("--merged", _merged(history.parent, listed))
    _release(history, *merged)
    _revert(history, 9802)
    listed["commits"][_git(history, "rev-parse", "HEAD").strip()] = 9802
    _merged(history.parent, listed)

    done = _run(history, *ASSEMBLE, *merged)

    assert done.returncode == 0, done.stderr
    assert "- A line (#9155)." in done.stdout, done.stdout


def test_a_shallow_clone_that_begins_at_the_release_does_not_number_by_its_revert(
        history, tmp_path):
    """The release lies at the cut, so the revert is the first commit that seems to add the file."""
    _add(history, "ABC-12.fix.md", "A line.", "The change (#9794)")
    _release(history)
    _revert(history, 9802)
    shallow = tmp_path / "shallow"
    _git(history, "clone", "-q", "--depth", "2", history.as_uri(), str(shallow))
    revert = _git(shallow, "rev-parse", "HEAD").strip()
    listed = _merged(tmp_path, {**MERGED, "commits": {revert: 9802}})

    for more in ((), ("--merged", listed)):
        _refused(_run(shallow, *ASSEMBLE, *more), "changes/ABC-12.fix.md", "cut off",
                 "`git fetch --unshallow`")


def test_a_change_that_was_reverted_and_merged_again_has_the_number_it_ships_under(history):
    """No release removed the fragment, so the pull request that brings it again delivers it."""
    _add(history, "ABC-12.fix.md", "A line.", "The change (#9794)")
    _revert(history, 9795)
    _revert(history, 9796)

    done = _run(history, *ASSEMBLE)

    assert "- A line (#9796)." in done.stdout, done.stdout + done.stderr


def _of_a_pull_request(repo: Path) -> Path:
    """`repo` with its last commit as a pull request, and HEAD the merge GitHub checks it at."""
    (repo / "scripts").mkdir()
    for script in (SCRIPT, SCRIPT.with_name("nightly_release.py")):
        shutil.copy(script, repo / "scripts" / script.name)
    _git(repo, "branch", "pull")
    _git(repo, "switch", "-q", "--detach", "HEAD^1")
    _git(repo, "merge", "-q", "--no-ff", "-m", "the merge GitHub checks", "pull")
    return repo


@pytest.mark.parametrize("text, passes", [(None, True), ("Another change's line.", False)])
def test_the_workflow_step_accepts_what_the_revert_of_a_version_pull_request_puts_back(
        history, tmp_path, text, passes):
    """The documented recovery: every fragment comes back under the number it had, none of them
    the revert's, which no label exempts. Another text under such a number is not put back."""
    _add(history, "9531.fix.md", "A line.", "The change (#9794)")
    _add(history, "9640.behaviour.md", "Another line.", "Another change (#9795)")
    _add(history, "ABC-12.fix.md", "A card's line.", "A card's change (#9796)")
    _release(history)
    _revert(history, 9802)
    if text:
        _fragment(history, "9531.fix.md", text)
        _git(history, "commit", "-q", "-a", "--amend", "--no-edit")

    done = _run_the_step(_of_a_pull_request(history), tmp_path / "runner", [],
                         _event(tmp_path, 9802, "Reverts an-owner/a-repo#9801"))

    assert (done.returncode == 0) is passes, done.stdout + done.stderr
    assert ("changes/9531.fix.md: #9531 is neither" in done.stderr) is not passes, done.stderr
    assert "9640" not in done.stderr


def test_a_history_that_cannot_say_a_fragment_is_put_back_is_named_in_the_refusal(
        history, tmp_path):
    _add(history, "9531.fix.md", "A line.", "The change (#9794)")
    _release(history)
    _revert(history, 9802)
    shallow = tmp_path / "shallow"
    _git(history, "clone", "-q", "--depth", "2", history.as_uri(), str(shallow))

    refused = _check_event(shallow, "9531.fix.md", 9802, "")
    _git(shallow, "fetch", "-q", "--deepen", "1")
    accepted = _check_event(shallow, "9531.fix.md", 9802, "")

    assert refused.returncode == 1 and "cannot be read from the history" in refused.stderr
    assert accepted.returncode == 0, accepted.stderr


def test_the_check_accepts_a_key_fragment_before_its_pull_request_exists(tree):
    _fragment(tree, "ABC-14.fix.md", "A line.")

    done = _check(tree, [("A", "changes/ABC-14.fix.md")])

    assert done.returncode == 0, done.stderr


def _check_event(tree: Path, name: str, number: int, body: str | None, base: str = "main"):
    return _run(tree, "check", "--event", str(_event(tree, number, body, base)),
                stdin=f"A\tchanges/{name}\n")


def _check_pull(tree: Path, name: str, number: int, closes: list[int]):
    return _check_event(tree, name, number, "\n".join(f"Closes #{issue}" for issue in closes))


@pytest.mark.parametrize("body, closes", [
    ("Fixes: #9531.", True), ("resolved an-owner/a-repo#9531", True),
    ("Closes https://github.com/an-owner/a-repo/issues/9531", True),
    ("Closes #95310", False), ("Closes another/repo#9531", False), ("See #9531", False),
    (None, False),
])
def test_the_issues_a_pull_request_closes_are_read_from_its_description(tree, body, closes):
    _fragment(tree, "9531.fix.md", "A line.")

    done = _check_event(tree, "9531.fix.md", 9800, body)

    assert (done.returncode == 0) is closes, done.stderr
    if not closes:
        assert "`Closes #9531`" in done.stderr, "it does not say how an issue it closes is named"


@pytest.mark.parametrize("name, passes", [
    ("9531.fix.md", True),     # merged into `main`, and removed there by a release since
    ("9640.fix.md", True),     # merged into `main`, and still there
    ("9777.fix.md", False),    # never on `main`: a fix made on the branch itself, its number guessed
])
def test_a_release_branch_takes_a_fragment_main_held_and_no_guessed_number(
        history, tmp_path, name, passes):
    """docs/RELEASING.md, "A fix on a release branch": the cherry-pick brings the fragment, named
    by the original's issue or pull request, into a pull request of another number."""
    _git(history, "branch", "release/0.6")
    _add(history, "9531.fix.md", "A line.", "The change (#9794)")
    _release(history)
    _add(history, "9640.fix.md", "Another line.", "Another change (#9795)")
    clone = tmp_path / "clone"
    _git(history, "clone", "-q", history.as_uri(), str(clone))
    _git(clone, "switch", "-q", "release/0.6")
    _fragment(clone, name, "A line.")

    done = _check_event(clone, name, 9800, "Backport of #9532", base="release/0.6")

    assert (done.returncode == 0) is passes, done.stderr
    assert (f"changes/{name}" in done.stderr) is not passes, done.stderr


def test_a_release_branch_s_fragment_that_main_cannot_be_asked_about_is_refused_with_why(tree):
    _fragment(tree, "9531.fix.md", "A line.")

    done = _check_event(tree, "9531.fix.md", 9800, "", base="release/0.6")

    assert done.returncode == 1 and "cannot be read from the history here" in done.stderr


def test_a_key_fragment_that_ends_with_its_pull_request_s_number_is_refused_before_it_merges(tree):
    """The assembly refuses it, at night, when nobody is there to drop it."""
    _fragment(tree, "ABC-12.fix.md", "A line (#9800).")

    done = _check_event(tree, "ABC-12.fix.md", 9800, "")

    assert done.returncode == 1 and "ends with its own reference" in done.stderr, done.stderr


@pytest.mark.parametrize("written", ["not json", "{}", '{"pull_request": null}'])
def test_an_event_that_cannot_be_read_fails_the_check_by_name(tree, written):
    (tree / "broken.json").write_text(written)

    done = _run(tree, "check", "--event", "broken.json", stdin="A\tchanges/9531.fix.md\n")

    assert done.returncode == 2 and "broken.json" in done.stderr, done.stderr
    assert "Traceback" not in done.stderr


@pytest.mark.parametrize("name, closes, passes", [
    ("1800.fix.md", [], True),            # the pull request's own number
    ("531.fix.md", [531], True),          # an issue it closes
    ("ABC-14.fix.md", [], True),        # a card's key
    ("1787.fix.md", [], False),           # another pull request's number
    ("1787.fix.md", [531], False),
])
def test_the_check_refuses_a_number_that_is_neither_an_issue_it_closes_nor_its_own(
        tree, name, closes, passes):
    _fragment(tree, name, "A line.")

    done = _check_pull(tree, name, 1800, closes)

    assert (done.returncode == 0) is passes, done.stderr
    if not passes:
        assert f"changes/{name}" in done.stderr
        assert "changes/1800.fix.md" in done.stderr, "it does not say which name to use"
        assert "changes/<key>.fix.md" in done.stderr, done.stderr


@pytest.mark.parametrize("was, now, passes", [
    (["531.fix.md"], ["531.behaviour.md"], True),     # its type was wrong
    (["ABC-14.fix.md"], ["531.fix.md"], True),        # the assembly could not number its key
    (["ABC-14.fix.md", "532.fix.md"], ["531.fix.md", "532.behaviour.md"], True),   # both at once
    (["532.fix.md"], ["531.fix.md"], False),          # another number, as good as a guess
    (["ABC-14.fix.md"], ["531.fix.md", "532.fix.md"], False),   # one renamed, one guessed
])
def test_a_later_pull_request_may_rename_a_fragment_that_merged(tree, was, now, passes):
    for name in now:
        _fragment(tree, name, "A line.")
    changed = [*(f"D\tchanges/{name}" for name in was), *(f"A\tchanges/{name}" for name in now)]

    done = _run(tree, "check", "--event", str(_event(tree, 1800, "")),
                stdin="\n".join(changed) + "\n")

    assert (done.returncode == 0) is passes, done.stderr
    if not passes:
        assert f"changes/{now[-1]}" in done.stderr, done.stderr
