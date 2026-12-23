# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations


class _Sink:
    def __init__(self):
        self.rows: list = []

    def record(self, rec):
        self.rows.append(rec)
