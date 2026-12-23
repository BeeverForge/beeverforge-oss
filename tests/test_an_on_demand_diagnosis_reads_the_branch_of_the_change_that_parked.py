# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

from types import SimpleNamespace

from tests.test_the_action_layer import _parked_floor


def _asked(monkeypatch, action):
    _parked_floor(monkeypatch, [{"project": "demo", "issue": "412", "state": "on_hold",
                                 "attention": True, "action": action}])
    seen = {}

    def _diagnose(project, *, issue, state, note, tracker=None, branch=""):
        seen["branch"] = branch
        return SimpleNamespace(headline="h")

    monkeypatch.setattr("beeverforge.techlead.diagnosis.diagnose", _diagnose)
    monkeypatch.setattr("beeverforge.contracts.handoff_to_plain", lambda ho, ref="": "analysis")
    return seen
