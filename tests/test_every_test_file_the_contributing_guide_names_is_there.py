"""Every `tests/` path `CONTRIBUTING.md` names is a file of this repository.

A contributor runs what the guide names. A test that is removed while its name stays in the guide
leaves them running nothing, and believing that something holds a rule which nothing holds.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# A placeholder such as `tests/<the file>.py` has no name right after the slash, so it is not read.
_PATH = re.compile(r"\btests/[\w./-]+")


def _files_the_reader_writes() -> set[str]:
    """What `.gitignore` names by its whole path under `tests/`: a fresh clone does not hold it, so
    the guide may name it and it is not there."""
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    return {line.strip().lstrip("/") for line in ignored if line.strip().lstrip("/").startswith("tests/")}


def test_every_test_path_the_contributing_guide_names_is_on_disk():
    guide = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    named = sorted({found.rstrip(".") for found in _PATH.findall(guide)})

    assert "tests/conftest.py" in named, "the guide's paths were not read"
    theirs = _files_the_reader_writes()
    missing = [path for path in named if not (ROOT / path).exists() and path not in theirs]
    assert not missing, f"CONTRIBUTING.md names files that are not there: {missing}"
