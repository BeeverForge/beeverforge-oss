# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


def _git(args: list[str], cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


def _make_repo(root: Path) -> Path:
    """The walking skeleton's shape: a checkout whose `origin` is a bare repository, so the job's
    push is real and its commit can be read back from the far side."""
    origin = root / "origin.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True,
                   capture_output=True)
    checkout = root / "repo"
    checkout.mkdir()
    _git(["init", "-b", "main"], checkout)
    _git(["config", "user.email", "t@t.dev"], checkout)
    _git(["config", "user.name", "t"], checkout)
    _git(["remote", "add", "origin", str(origin)], checkout)
    (checkout / "README.md").write_text("# app\n")
    _git(["add", "-A"], checkout)
    _git(["commit", "-m", "init"], checkout)
    _git(["push", "-u", "origin", "main"], checkout)
    return checkout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _make_repo(tmp_path)


def _declaring(fake, row, *, with_url: bool = True):
    """The fake takes the REAL row's declaration and its URL, and nothing else from it — so what is
    decided below is decided by what each shipped row actually says. A row that declares nothing
    leaves the fake declaring nothing: `hasattr` is the question the core itself asks."""
    if hasattr(row, "item_space"):
        fake.item_space = row.item_space
    fake.ticket_url = row.ticket_url if with_url else (lambda ref: "")
    return fake
