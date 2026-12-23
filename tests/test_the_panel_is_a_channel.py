# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations


class _Sink:
    """The telemetry sink, in memory — the same row shape the real one persists."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, rec) -> bool:
        # `-> bool` since sweep B4: a sink that answers nothing reads as "did not land", and this
        # double silently failing every panel answer is exactly the honesty the contract buys.
        self.rows.append({"project": rec.project, "kind": rec.kind, "ts": rec.ts,
                          "extra": dict(rec.extra)})
        return True

    def of_kind(self, project: str, kind: str, limit: int) -> list[dict]:
        rows = [r for r in self.rows if r["project"] == project and r["kind"] == kind]
        rows.sort(key=lambda r: str(r["ts"]))
        return rows[-limit:]
