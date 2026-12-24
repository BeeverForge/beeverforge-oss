"""The module map's check reads every file it was drawn from. Over a source that did not move and
a map that did not change, a turn does not read them again (#74)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beeverforge.knowledge import build_bundle
from beeverforge.knowledge.bundle import write_bundle_dir
from beeverforge.product import sources
from beeverforge.product.workspace import commit_of

REPO = "acme/shop"


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A source, its published map, and the list of the source's files each check read."""
    code, docs = tmp_path / "code", tmp_path / "docs"
    (code / "pay").mkdir(parents=True)
    (code / "pay" / "rules.py").write_text("def rule():\n    return 1\n", encoding="utf-8")
    home = docs / ".okf" / "repos" / "acme--shop"
    write_bundle_dir(build_bundle(code, commit="c1", generated_at="t"), home, force=True)
    monkeypatch.setattr(sources, "_TRUE_MAPS", {})
    read: list[str] = []
    real = Path.read_bytes

    def counted(path):
        if path.is_relative_to(code):
            read.append(path.name)
        return real(path)

    monkeypatch.setattr(Path, "read_bytes", counted)

    def check(at: str):
        read.clear()
        mapped, why = sources.module_map(docs, REPO, code, at=at)
        return why, list(read)

    return code, docs, home, check


def test_the_same_commit_and_map_read_no_source_again(product):
    check = product[3]

    assert check("c1") == ("", ["rules.py"])
    assert check("c1") == ("", [])


def test_a_source_that_moved_is_read_and_refused_until_its_map_follows(product):
    code, _docs, home, check = product
    assert check("c1")[0] == ""
    (code / "pay" / "rules.py").write_text("def rule():\n    return 2\n", encoding="utf-8")

    assert check("c2") == (sources.MAP_STALE, ["rules.py"])
    assert check("c2") == (sources.MAP_STALE, ["rules.py"])      # a refusal is not kept

    write_bundle_dir(build_bundle(code, commit="c2", generated_at="t"), home, force=True)
    assert check("c2") == ("", ["rules.py"])


def test_a_map_published_again_is_checked_again(product):
    code, _docs, home, check = product
    assert check("c1")[0] == ""
    write_bundle_dir(build_bundle(code, commit="c1", generated_at="later"), home, force=True)

    assert check("c1") == ("", ["rules.py"])


def test_with_no_commit_named_every_check_reads(product):
    check = product[3]

    assert check("") == check("") == ("", ["rules.py"])


def test_the_commit_of_a_worktree_is_read_from_its_git_directory(tmp_path):
    def git(*args: str) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               *args], cwd=src, check=True, capture_output=True,
                              text=True).stdout.strip()

    src, view = tmp_path / "src", tmp_path / "view"
    src.mkdir()
    git("init", "-q")
    (src / "a.txt").write_text("a", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "a")
    git("worktree", "add", "-q", "--detach", str(view))

    assert commit_of(view) == git("rev-parse", "HEAD")
    assert commit_of(tmp_path / "nothing") == ""
