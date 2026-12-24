# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json


class _Answer:
    def __init__(self, payload) -> None:
        self._body = json.dumps(payload).encode() if payload is not None else b""

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False

    def read(self) -> bytes:
        return self._body
