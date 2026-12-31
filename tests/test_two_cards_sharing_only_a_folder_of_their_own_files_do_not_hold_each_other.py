"""Two directory predictions of the release notes' folder, or of a bare tests folder, do not meet
(each card writes files of its own there); a file named in either still meets, and any other
directory still meets another directory (ADR-0062 section 5)."""
import pytest

from beeverforge.areas import Prediction
from beeverforge.runtime import overlap
from beeverforge.runtime.overlap import shared_paths as _shared_paths


def shared_paths(a, b):
    return _shared_paths(Prediction("paths", tuple(a)), Prediction("paths", tuple(b)))


def test_a_folder_of_own_files_does_not_meet_itself_but_a_shared_file_does():
    assert shared_paths(["changes/"], ["changes/"]) == []
    assert shared_paths(["tests/"], ["tests/"]) == []
    assert shared_paths(["changes/1.fix.md"], ["changes/1.fix.md"]) == ["changes/1.fix.md"]
    assert shared_paths(["tests/test_a.py"], ["tests/test_a.py"]) == ["tests/test_a.py"]


def test_any_other_directory_still_meets_another_directory():
    assert shared_paths(["src/"], ["src/"]) == ["src/"]
    assert shared_paths(["src/"], ["src/core/"]) == ["src/", "src/core/"]
    assert shared_paths(["tests/unit/"], ["tests/unit/"]) == ["tests/unit/"]


def test_a_file_or_a_folder_beneath_the_folder_is_read_as_before():
    assert shared_paths(["changes/"], ["changes/1.fix.md"]) == []
    assert shared_paths(["tests/"], ["tests/unit/"]) == ["tests/", "tests/unit/"]


@pytest.mark.parametrize("folder", ["changes/", "tests/"])
def test_the_second_card_starts_beside_a_running_one_that_names_the_same_folder(folder):
    names = {"X": Prediction("paths", (folder,)), "Y": Prediction("paths", (folder,))}

    assert overlap.decide(["Y"], ["X"], names) == (["Y"], {})


@pytest.mark.parametrize("path", ["tests/test_a.py", "src/"])
def test_the_second_card_waits_behind_a_running_one_that_names_the_same_other_path(path):
    names = {"X": Prediction("paths", (path,)), "Y": Prediction("paths", (path,))}

    kept, held = overlap.decide(["Y"], ["X"], names)

    assert kept == []
    assert held["Y"].behind == "X"


def test_the_change_has_its_release_note():
    from pathlib import Path

    note = Path(__file__).resolve().parent.parent / "changes" / "135.fix.md"
    assert note.is_file()
    assert "release notes folder" in note.read_text(encoding="utf-8")
