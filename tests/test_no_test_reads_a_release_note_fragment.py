"""No test and no mutation plan reads a release-note fragment (docs/RELEASING.md, step 2).

The final's commit removes every fragment it assembles, so a reader of one turns red on the final's
pull request and nowhere before it. This finds the reader on the pull request that adds it. Parsed,
not grepped: a docstring or a comment that NAMES a fragment is history and reads nothing, so only
string values the code evaluates count, and only those naming a fragment that is in the tree (the
release-note tests build their fragments in `tmp_path`, under names no real one carries). Right
after a final `changes/` is empty, so the first test checks nothing until the next fragment lands;
the second always applies.
"""

from __future__ import annotations

import ast
import fnmatch
import re
import runpy
from pathlib import Path

import pytest

from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parent.parent
FRAGMENTS = {p.relative_to(ROOT).as_posix() for p in (ROOT / "changes").glob("*.md")}


def _docstrings(tree: ast.AST) -> set[int]:
    owners = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    return {id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, owners) and node.body and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)}


#: The issue a pattern starts with: `528` in `528.*.md`, `528*.md` and `changes/528.*.md`.
_ONE_ISSUE = re.compile(r"^([0-9]+|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4})(?=[.*?\[])")


def _names(value: str, names: set[str]) -> bool:
    """Whether a string the code evaluates names a fragment of the tree: by its name, or as a
    `glob` pattern that starts with the issue of a fragment of the tree and matches it, with
    or without its directory (#889). `9*.md` starts with no fragment's issue, and `*.md` with
    none at all: neither reads one fragment."""
    value = value.strip()
    if value in names:
        return True
    if not any(mark in value for mark in "*?["):
        return False
    issue = _ONE_ISSUE.match(value.rsplit("/", 1)[-1])
    return bool(issue) and any(
        name.rsplit("/", 1)[-1].startswith(issue.group(1) + ".")
        and fnmatch.fnmatchcase(name, value) for name in names)


def _fragments_named(path: Path) -> list[str]:
    tree = parsed(path)
    skip = _docstrings(tree)
    names = FRAGMENTS | {name.rsplit("/", 1)[-1] for name in FRAGMENTS}
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in skip and _names(node.value, names)]


def test_the_guard_finds_a_fragment_globbed_by_its_issue_number(tmp_path, monkeypatch):
    """`glob("528.*.md")` reads a fragment as surely as its name does: the version pull request of
    0.3.0 removed `528.behaviour.md`, and a test that globbed for it turned red there (#889). A
    pattern that names no issue, such as `*.md`, reads no one fragment."""
    monkeypatch.setitem(globals(), "FRAGMENTS", {"changes/9999.fix.md"})
    source = tmp_path / "reader.py"
    source.write_text('notes = list((ROOT / "changes").glob("9999.*.md"))\n'
                      'every = list((ROOT / "changes").glob("*.md"))\n'
                      'other = list((ROOT / "changes").glob("1234.*.md"))\n'
                      'whole = list(ROOT.glob("changes/9999.*.md"))\n'
                      'loose = list((ROOT / "changes").glob("9999*.md"))\n'
                      'any_9 = list((ROOT / "changes").glob("9*.md"))\n'
                      'notes = list((ROOT / "changes").glob("9999.*.txt"))\n', encoding="utf-8")
    assert _fragments_named(source) == ["9999.*.md", "changes/9999.*.md", "9999*.md"]


def test_the_guard_finds_a_fragment_named_as_a_separate_path_component(tmp_path, monkeypatch):
    monkeypatch.setitem(globals(), "FRAGMENTS", {"changes/example.fix.md"})
    source = tmp_path / "reader.py"
    source.write_text('note = ROOT / "changes" / "example.fix.md"\n', encoding="utf-8")
    assert _fragments_named(source) == ["example.fix.md"]


@pytest.mark.whole_tree
def test_no_test_or_plan_names_a_fragment_in_its_code():
    sources = (sorted((ROOT / "tests").rglob("*.py"))
               + sorted((ROOT / "tools" / "mutations").glob("*.py")))
    readers = {p.relative_to(ROOT).as_posix(): named for p in sources
               if (named := _fragments_named(p))}
    assert not readers, (f"these read a release-note fragment, which the final's commit removes: "
                         f"{readers}; read the document the text lives in for good")


def test_no_plan_cuts_a_fragment():
    cutting = {}
    for plan in sorted((ROOT / "tools" / "mutations").glob("*.py")):
        rows = runpy.run_path(str(plan)).get("MUTATIONS", [])
        files = [row[1] for row in rows if str(row[1]).startswith("changes/")]
        if files:
            cutting[plan.name] = files
    assert not cutting, f"these plans cut a release-note fragment: {cutting}"
