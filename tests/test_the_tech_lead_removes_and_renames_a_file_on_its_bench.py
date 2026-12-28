"""The session writes and edits files on its bench, and these two take one away or give it another
name. Refused before anything is touched outside the bench, or on a file only a person changes;
`hand_in` carries what was done. Real git, from the git bed, as the bench tests."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.roles import limits
from beeverforge.roles.techlead_tools import TOOLS
from tests.a_techlead_session import floor, git_bed  # noqa: F401
from tests.test_the_tech_leads_tools_mend_a_change_on_a_bench_without_a_credential import (
    BRANCH,
    _bench_dir,
    bench,  # noqa: F401
    commit,
    git,
)

RECORD = "records/0007-keep-the-totals.md"
RENUMBERED = "records/0008-keep-the-totals.md"


def _taken(bench, files: dict[str, str] | None = None) -> Path:
    if files:
        commit(bench.seed, BRANCH, files, "what the change holds")
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    return _bench_dir(bench)


def _pushed(bench) -> list[str]:
    return git(bench.bare, "ls-tree", "-r", "--name-only", BRANCH).splitlines()


def _as_it_is(root: Path) -> dict[str, str]:
    """Everything under `root`: each folder, link and file with what it holds."""
    return {str(p.relative_to(root)): ("link" if p.is_symlink() else
                                       "folder" if p.is_dir() else p.read_text())
            for p in root.rglob("*")}


def _hand_in(bench) -> None:
    text, refused = bench.call("hand_in", number=bench.card, what_you_did="renumbered the record")
    assert not refused, text


def test_a_record_written_under_a_new_number_leaves_the_old_one_behind(bench):
    folder = _taken(bench, {RECORD: "keep the totals\n"})
    (folder / RENUMBERED).write_text("keep the totals\n")

    text, refused = bench.call("remove_from_bench", number=bench.card, path=RECORD)

    assert not refused, text
    assert RECORD in text and not (folder / RECORD).exists()
    _hand_in(bench)
    assert RENUMBERED in _pushed(bench) and RECORD not in _pushed(bench)


def test_a_file_moved_on_the_bench_is_pushed_under_its_new_name_only(bench):
    folder = _taken(bench, {RECORD: "keep the totals\n"})

    text, refused = bench.call("move_on_bench", number=bench.card, path=RECORD,
                               to=f"bench/{bench.card}/kept/{Path(RENUMBERED).name}")

    assert not refused, text
    assert not (folder / "records").exists()
    _hand_in(bench)
    new = f"kept/{Path(RENUMBERED).name}"
    assert new in _pushed(bench) and RECORD not in _pushed(bench)
    assert git(bench.bare, "show", f"{BRANCH}:{new}") == "keep the totals"


@pytest.mark.parametrize("spelled", ["whole", "as take lists it", "from the root"])
def test_each_way_of_spelling_a_path_names_the_same_file(bench, spelled):
    folder = _taken(bench, {RECORD: "keep the totals\n"})
    path = {"whole": str(folder / RECORD), "as take lists it": f"bench/{bench.card}/{RECORD}",
            "from the root": RECORD}[spelled]

    text, refused = bench.call("remove_from_bench", number=bench.card, path=path)

    assert not refused, text
    assert not (folder / RECORD).exists()


def test_the_folders_a_file_leaves_empty_go_with_it_and_the_bench_stays(bench):
    folder = _taken(bench)
    (folder / "one" / "two").mkdir(parents=True)
    (folder / "one" / "two" / "alone.py").write_text("ALONE = 1\n")

    text, refused = bench.call("remove_from_bench", number=bench.card, path="one/two/alone.py")

    assert not refused, text
    assert not (folder / "one").exists() and folder.is_dir()


@pytest.mark.parametrize("tool, given", [("remove_from_bench", {}),
                                         ("move_on_bench", {"to": "other.py"})])
def test_a_card_that_is_not_on_the_bench_is_refused(bench, tool, given):
    text, refused = bench.call(tool, number=bench.card, path="work.py", **given)

    assert refused and "`take` it first" in text
    assert not _bench_dir(bench).exists()


def _a_bench_with_things_to_refuse(bench, tmp_path) -> tuple[Path, Path]:
    folder = _taken(bench, {RECORD: "keep the totals\n", "azure-pipelines.yml": "steps: []\n",
                            ".beeverforge/project.yaml": "name: acme\n"})
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "theirs.py").write_text("THEIRS = 1\n")
    (folder / "out").symlink_to(outside)
    (folder / "alias.md").symlink_to(folder / RECORD)
    (folder / ".git").mkdir()
    (folder / ".git" / "config").write_text("[core]\n")
    (folder.parent / "beside.py").write_text("BESIDE = 1\n")
    return folder, outside


REFUSED_SOURCES = ["", "../beside.py", "records/../../beside.py", "{outside}/theirs.py",
                   "out/theirs.py", "alias.md", "records", ".", "missing.py", ".git/config",
                   "azure-pipelines.yml", ".beeverforge/project.yaml"]


@pytest.mark.parametrize("path", REFUSED_SOURCES)
@pytest.mark.parametrize("tool, given", [("remove_from_bench", {}),
                                         ("move_on_bench", {"to": "elsewhere.txt"})])
def test_a_path_that_may_not_be_touched_leaves_everything_as_it_was(bench, tmp_path, tool, given,
                                                                    path):
    folder, outside = _a_bench_with_things_to_refuse(bench, tmp_path)
    before = _as_it_is(folder.parent), _as_it_is(outside)

    text, refused = bench.call(tool, number=bench.card, path=path.format(outside=outside), **given)

    assert refused and "Nothing was done" in text
    assert (_as_it_is(folder.parent), _as_it_is(outside)) == before


@pytest.mark.parametrize("to", [
    "work.py", "records", "../escaped.md", "{outside}/escaped.md", "out/escaped.md", ".git/hooks/x",
    "azure-pipelines-two.yml/../azure-pipelines.yml", ".github/workflows/ci.yml",
    ".beeverforge/other.yaml/../project.yaml", "work.py/inside.md",
])
def test_a_destination_that_may_not_be_written_leaves_everything_as_it_was(bench, tmp_path, to):
    folder, outside = _a_bench_with_things_to_refuse(bench, tmp_path)
    (folder / "work.py").write_text("WORK = 2\n")
    before = _as_it_is(folder.parent), _as_it_is(outside)

    text, refused = bench.call("move_on_bench", number=bench.card, path=RECORD,
                               to=to.format(outside=outside))

    assert refused and "Nothing was done" in text
    assert (_as_it_is(folder.parent), _as_it_is(outside)) == before


def test_a_file_is_not_moved_to_a_path_git_would_leave_out_of_the_change(bench):
    folder = _taken(bench, {RECORD: "keep the totals\n", ".gitignore": "*.log\nbuild/\n"})
    before = _as_it_is(folder)

    for to in ("records/0008.log", "build/0008-keep-the-totals.md"):
        text, refused = bench.call("move_on_bench", number=bench.card, path=RECORD, to=to)
        assert refused and "Nothing was done" in text

    assert _as_it_is(folder) == before
    text, refused = bench.call("move_on_bench", number=bench.card, path=RECORD, to=RENUMBERED)
    assert not refused, text
    _hand_in(bench)
    assert RENUMBERED in _pushed(bench) and RECORD not in _pushed(bench)


def test_removing_and_moving_are_edits_that_cost_nothing_and_say_nothing_on_the_card(bench):
    folder = _taken(bench, {f"notes/{n}.md": "x\n" for n in range(4)})
    rows = limits.rows(bench.desk("before"), bench.card)
    tracker = bench.session.desk().module()._tracker()
    said = [c.body for c in tracker.comments(bench.card, limit=30)]

    for n in range(3):
        text, refused = bench.call("remove_from_bench", number=bench.card, path=f"notes/{n}.md")
        assert not refused, text
    for path, to in (("notes/3.md", "a.md"), ("a.md", "b.md"), ("b.md", "c.md")):
        text, refused = bench.call("move_on_bench", number=bench.card, path=path, to=to)
        assert not refused, text

    assert (folder / "c.md").is_file()
    assert limits.rows(bench.desk("after"), bench.card) == rows
    assert [c.body for c in tracker.comments(bench.card, limit=30)] == said


@pytest.mark.parametrize("tool, given", [("remove_from_bench", {}),
                                         ("move_on_bench", {"to": "tests/helpers.txt"})])
def test_a_test_taken_away_is_a_test_the_hand_changed(bench, tool, given):
    _taken(bench, {"tests/test_work.py": "def test_work():\n    assert work() == 1\n"})

    text, refused = bench.call(tool, number=bench.card, path="tests/test_work.py", **given)
    assert not refused, text
    _hand_in(bench)

    assert "tests/test_work.py" in limits.tests_touched(bench.desk("after"), bench.card)
    bench.stopped_at_the_merge(bench.card)
    bench.call("read_change", number=bench.card)
    text, refused = bench.call("merge", number=bench.card, why="green",
                               checked=["read the change"])
    assert refused and "tests/test_work.py" in text and not bench.acts("merge")


def test_the_tech_lead_holds_both_as_tools_that_write():
    held = {t.name: t for t in TOOLS}
    assert held["remove_from_bench"].writes and held["move_on_bench"].writes
