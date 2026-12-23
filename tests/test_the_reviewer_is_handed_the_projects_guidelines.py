# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

from pathlib import Path

from beeverforge.contracts import Manifest


def _manifest(**docs) -> Manifest:
    return Manifest(docs=docs, validate={"test": "true"}, review_mode="blocking")


def _write(root: Path, name: str, text: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text)
