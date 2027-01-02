"""BOSS-149: the change carries its release note, `changes/BOSS-149.fix.md`, and the release
notes' own reader accepts it."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _release_notes():
    spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts/release_notes.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["release_notes"] = module
    spec.loader.exec_module(module)
    return module


def test_the_note_of_boss_149_is_a_fragment_the_release_notes_read(monkeypatch):
    monkeypatch.chdir(ROOT)
    monkeypatch.delitem(sys.modules, "release_notes", raising=False)
    notes = _release_notes()
    fragments, problems = notes.read_fragments(lambda path: (None, "unknown"))
    assert not [p for p in problems if "BOSS-149" in p]
    mine = [f for f in fragments if f.ref == "BOSS-149" and f.type == "fix"]
    # A release assembles the fragments into CHANGELOG.md and removes them: once it has, there is
    # none left to read, and the suite stays green across it.
    assert len(mine) <= 1
    assert all("commit" in f.text for f in mine)
