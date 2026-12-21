"""`Path.resolve` as each supported Python does it, for the tests of a guideline that links to
itself (#1149, review of PR 1183).

`requires-python` is >= 3.12 and CI runs every Python the package lists, 3.12 and 3.13. A symlink
loop is where the two differ:
3.12's `resolve()` raises `RuntimeError` for one, strict or not; 3.13's is `os.path.realpath`,
which in non-strict mode returns the looping path as if it were a file and in strict mode raises
`OSError` (ELOOP). A test that only ever meets 3.12's answer passes on CI and fails on 3.13, so
the loop tests run under both: `this_python` is the interpreter's own `resolve`, `python_313` is
3.13's, built from `os.path.realpath`, which already behaves that way on 3.12.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

FLAVOURS = ("this_python", "python_313")


def resolve_as_in_python_313(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `Path.resolve` answer the way Python 3.13's does, on any interpreter."""
    def resolve(self: Path, strict: bool = False) -> Path:
        return self.with_segments(os.path.realpath(self, strict=strict))

    monkeypatch.setattr(Path, "resolve", resolve)


def resolve_as(flavour: str, monkeypatch: pytest.MonkeyPatch) -> None:
    if flavour == "python_313":
        resolve_as_in_python_313(monkeypatch)
