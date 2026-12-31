"""The release note of #134: a card held only for want of a predicted path is predicted first."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _notes_module():
    spec = importlib.util.spec_from_file_location("release_notes_134", ROOT / "scripts" / "release_notes.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["release_notes_134"] = module
    spec.loader.exec_module(module)
    return module


def test_the_release_note_of_the_second_lane_is_a_well_formed_fix_fragment(monkeypatch):
    monkeypatch.chdir(ROOT)
    notes = _notes_module()
    fragments, problems = notes.read_fragments()
    mine = [f for f in fragments if f.path.name == "134.fix.md"]
    assert not [p for p in problems if "134.fix.md" in p]
    assert len(mine) == 1
    assert mine[0].type == "fix"
    assert "second lane" in mine[0].text
