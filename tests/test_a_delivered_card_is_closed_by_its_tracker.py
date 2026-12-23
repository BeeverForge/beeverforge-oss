# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
import subprocess

_META = json.dumps({"data": {"organization": {"projectV2": {"id": "PID", "field": {
    "id": "FID", "options": [
        {"name": "Backlog", "id": "OPT_BACKLOG"}, {"name": "TO-DO", "id": "OPT_TODO"},
        {"name": "In progress", "id": "OPT_PROG"}, {"name": "In review", "id": "OPT_REVIEW"},
        {"name": "Needs Action", "id": "OPT_NEEDS"}, {"name": "Done", "id": "OPT_DONE"},
    ]}}}}})  # the one metadata query's answer (#728)


_ITEMS = json.dumps({"data": {"organization": {"projectV2": {"items": {
    "pageInfo": {"hasNextPage": False, "endCursor": None},
    "nodes": [{"id": "ITEM7", "content": {"number": 7},
               "fieldValueByName": {"name": "In review"}}],
}}}}})


_SCRIPT = [
    ("projectV2(number: ", _META),
    ("repository(owner:", json.dumps({"data": {"repository": {"issue": {"id": "NODE7"}}}})),
    ("addProjectV2ItemById",
     json.dumps({"data": {"addProjectV2ItemById": {"item": {"id": "ITEM7"}}}})),
    ("updateProjectV2ItemFieldValue",
     json.dumps({"data": {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": "ITEM7"}}}})),
    ("api graphql", _ITEMS),
    ("issue view", json.dumps({"labels": []})),
]


class FakeGH:
    """Answers `subprocess.run(["gh", …])` from a script and records every argv."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.fail: set[str] = set()
        self.first: list[tuple[str, str]] = []      # answers that win over the script
        self.hangs: set[str] = set()                # calls that never answer

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        joined = " ".join(argv)
        for marker in self.hangs:
            if marker in joined:
                raise subprocess.TimeoutExpired(argv, kw.get("timeout") or 60)
        for marker in self.fail:
            if marker in joined:
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr=f"boom: {marker}")
        for marker, stdout in [*self.first, *_SCRIPT]:
            if marker in joined:
                return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    def matching(self, *needles: str) -> list[list[str]]:
        return [argv for argv in self.calls if all(n in " ".join(argv) for n in needles)]
