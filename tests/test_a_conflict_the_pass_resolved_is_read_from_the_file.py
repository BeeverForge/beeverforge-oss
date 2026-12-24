"""Whether a conflict is resolved is read from the FILE, by the platform, and the platform stages it.

WHAT A DEPLOYMENT SAW. A card's change conflicted with the base in one file. The builder resolved it
correctly, with no marker left, and did not run `git add`. The platform asked only the index, read
"still unmerged", put the tree back, threw the paid pass away and called a person.

THE RULE, through the real `JobRunner._auto_merge`, the real worktree box and real git (the harness
of `test_a_conflict_gets_a_builder_pass_before_anybody_is_called`):

  1. a file both sides changed, or both added, in which git wrote markers and none is left, is
     resolved, and the platform stages it;
  2. what nobody resolved is a person's, as before: a marker left anywhere; a file one side deleted
     and the other changed, unless the pass staged a choice or the file is gone; a binary; a link; a
     submodule; a file renamed two ways; a file nobody touched; one file of two;
  3. a marker is a line the file holds more often than both sides did, so a guide to git that quotes
     markers is not held for them, and a marker of git's left among them is seen;
  4. the pass is asked to stage only where no marker can say what it chose;
  5. files that cannot be read are never read as resolved, and no pass is paid for on them.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import AgentRunResult, JobState
from beeverforge.orchestrator import merge_conflict
from tests import test_a_conflict_gets_a_builder_pass_before_anybody_is_called as at_the_merge
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    _a_git_that_knows_nobody,
    git_bed,
    world,
)

_git = at_the_merge._git
A_PERSON = ("-c", "user.name=A Person", "-c", "user.email=a@example.invalid")
THE_BOT = ("GIT_AUTHOR_NAME=bot GIT_AUTHOR_EMAIL=bot@example.invalid "
           "GIT_COMMITTER_NAME=bot GIT_COMMITTER_EMAIL=bot@example.invalid ")

#: A guide to git, whose own text has the lines git marks a conflict with.
GUIDE = ("How to read a conflict\n=======\n\n<<<<<<< HEAD\nyours\n=======\ntheirs\n>>>>>>> topic\n"
         "\nLast line: {}\n")


def _write(root: Path, files: dict) -> None:
    """`files` in `root`: text or bytes written, None deleted, a `Path` a symbolic link to it."""
    for name, what in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if what is None:
            path.unlink()
        elif isinstance(what, Path):
            path.unlink(missing_ok=True)
            path.symlink_to(what)
        elif isinstance(what, bytes):
            path.write_bytes(what)
        else:
            path.write_text(what)


def _commits_on_main(origin: Path, at: Path, files: dict) -> None:
    _git("clone", "-q", str(origin), str(at), cwd=at.parent)
    _write(at, files)
    _git("add", "-A", cwd=at)
    _git(*A_PERSON, "commit", "-qm", f"main: {at.name}", cwd=at)
    _git("push", "-q", "origin", "main", cwd=at)


class Builder(at_the_merge.Builder):
    """The card writes `cards`; its one repair pass is `how(root)`."""

    def __init__(self, cards: dict, how) -> None:
        super().__init__([lambda ws, box: how(ws.path)])
        self.cards = cards

    def execute(self, *, sandbox, workspace, context):
        _write(workspace.path, self.cards)
        return AgentRunResult(ok=True, summary="built", cost_usd=0.01, num_turns=1)


class Walk:
    """One card whose change (`cards`) conflicts with what main took meanwhile (`bases`), and what
    came of the one pass (`how`) the platform paid for."""

    def __init__(self, tmp_path, world, monkeypatch, *, first, cards, bases, how):  # noqa: F811
        repo, self.origin = world
        if first:
            _commits_on_main(self.origin, tmp_path / "first", first)
            _git("pull", "-q", cwd=repo)
        monkeypatch.setattr(at_the_merge, "_base_moves",
                            lambda origin, where, files, _message="": _commits_on_main(
                                origin, tmp_path / "meanwhile", files))
        self.builder = Builder(cards, how)
        runner, self.box, self.forge, self.tracker, _ = at_the_merge.the_job(
            tmp_path, world, base_files=bases, builder=self.builder)
        self.notes: list[str] = []
        emit = runner._emit
        runner._emit = lambda ticket, kind, message, **data: (
            self.notes.append(message), emit(ticket, kind, message, **data))[1]
        self.result = runner.run("#41")

    def published(self, name: str) -> str:
        """`name` as the published merge holds it."""
        assert self.result.state is JobState.PR_OPEN, self.result.note
        # the merge is still a person's, and everything after the pass ran: the gate, the push
        assert self.result.pushed_after_review and self.forge.merge_calls == 0
        tip = at_the_merge._branch_tip(self.origin)
        assert _git("rev-parse", f"{tip}^2", cwd=self.origin) == _git(
            "rev-parse", "main", cwd=self.origin)
        return _git("show", f"{tip}:{name}", cwd=self.origin)

    def held(self) -> str:
        """The hold's words, the branch as it was and nothing pushed."""
        assert at_the_merge._held(self.result) and not self.forge.merged, self.result.note
        assert "a builder pass was made and the conflict is not resolved" in self.result.note
        tip = self.box.tip_before_the_merge
        assert self.box.pushed_tips == [tip]
        assert self.box.at_the_end == {"status": "", "head": tip, "merging": ""}
        return self.result.note


@pytest.fixture
def walk(tmp_path, world, monkeypatch):  # noqa: F811
    return lambda **card: Walk(tmp_path, world, monkeypatch, **{"first": {}, **card})


def writes(files: dict):
    return lambda root: _write(root, files)


def nothing(root: Path) -> None:
    """The pass touched nothing."""


BOTH_CHANGED = {"first": {"a.txt": "one\n"}, "cards": {"a.txt": "card\n"},
                "bases": {"a.txt": "base\n"}}

# ── 1. resolved in the file: the platform stages it ─────────────────────────────────────────────


def test_a_conflict_resolved_in_the_file_and_never_staged_is_published(walk):
    """The live case."""
    card = walk(**BOTH_CHANGED, how=writes({"a.txt": "card and base\n"}))

    assert card.published("a.txt") == "card and base"
    assert [p.kind for p in card.result.agent_passes] == ["conflict repair"]
    assert "conflict resolved in the file and staged by the platform: `a.txt`" in card.notes


def test_a_file_both_sides_added_is_resolved_the_same_way(walk):
    card = walk(cards={"new.txt": "card\n"}, bases={"new.txt": "base\n"},
                how=writes({"new.txt": "card and base\n"}))

    assert card.published("new.txt") == "card and base"


def test_a_name_git_would_read_as_a_pattern_and_a_windows_file_are_staged_too(walk):
    """`docs/a [b]*.txt` is one file's name, and the markers git writes in a file with Windows line
    ends carry them."""
    name = "docs/a [b]*.txt"
    card = walk(first={name: b"one\r\n"}, cards={name: b"card\r\n"}, bases={name: b"base\r\n"},
                how=writes({name: b"both\r\n"}))

    assert card.published(name).strip() == "both"


# ── 2. not resolved: a person's, as before ──────────────────────────────────────────────────────

@pytest.mark.parametrize("left", [
    "both\n<<<<<<< HEAD\n", "both\n>>>>>>> 0123456\n", "both\n=======\n", "||||||| 0123456\nboth\n",
    "both\r\n=======\r\n",
], ids=["ours", "theirs", "the middle", "the common version", "the middle, Windows line ends"])
@pytest.mark.parametrize("staged", [False, True], ids=["not staged", "staged"])
def test_one_marker_left_anywhere_is_a_persons(walk, left, staged):
    def how(root):
        (root / "a.txt").write_bytes(left.encode())
        if staged:
            _git("add", "a.txt", cwd=root)

    said = walk(**BOTH_CHANGED, how=how).held()

    assert "conflict markers still in: `a.txt`" in said
    assert ("still unmerged: `a.txt`" in said) is not staged


def test_a_file_the_pass_did_not_touch_is_a_persons(walk):
    said = walk(**BOTH_CHANGED, how=nothing).held()

    assert "still unmerged: `a.txt`" in said and "conflict markers still in: `a.txt`" in said


def test_a_file_both_sides_changed_and_the_pass_deleted_is_a_persons(walk):
    said = walk(**BOTH_CHANGED, how=lambda root: (root / "a.txt").unlink()).held()

    assert "still unmerged: `a.txt`" in said


def test_the_pass_that_resolves_two_files_and_leaves_one_is_a_persons_for_that_one(walk):
    names = ["a.txt", "b.txt", "c.txt"]
    said = walk(first=dict.fromkeys(names, "one\n"), cards=dict.fromkeys(names, "card\n"),
                bases=dict.fromkeys(names, "base\n"),
                how=writes({"a.txt": "both\n", "c.txt": "both\n"})).held()

    assert "(still unmerged: `b.txt`; conflict markers still in: `b.txt`)" in said


DELETED = {
    "the card deleted it": {"cards": {"a.txt": None}, "bases": {"a.txt": "base\n"}},
    "the base deleted it": {"cards": {"a.txt": "card\n"}, "bases": {"a.txt": None}},
}


@pytest.mark.parametrize("side", DELETED)
@pytest.mark.parametrize("how", [nothing, writes({"a.txt": "edited\n"})],
                         ids=["untouched", "edited"])
def test_a_file_one_side_deleted_where_nobody_chose_is_a_persons(walk, side, how):
    """No marker is ever written in it, so its absence says nothing."""
    said = walk(first={"a.txt": "one\n"}, **DELETED[side], how=how).held()

    assert "still unmerged: `a.txt`" in said and "markers" not in said


@pytest.mark.parametrize("side", DELETED)
def test_a_file_one_side_deleted_and_the_pass_kept_by_staging_it_is_published(walk, side):
    def keeps(root):
        _write(root, {"a.txt": "kept\n"})
        _git("add", "a.txt", cwd=root)

    assert walk(first={"a.txt": "one\n"}, **DELETED[side],
                how=keeps).published("a.txt") == "kept"


@pytest.mark.parametrize("side", DELETED)
def test_a_file_one_side_deleted_and_the_pass_removed_is_published_without_it(walk, side):
    card = walk(first={"a.txt": "one\n"}, **DELETED[side],
                how=lambda root: (root / "a.txt").unlink())

    assert card.published("shared.py")
    tip = at_the_merge._branch_tip(card.origin)
    assert "a.txt" not in _git("ls-tree", "--name-only", tip, cwd=card.origin).splitlines()


THE_SHAPES = {
    "a binary": ({"x": b"\0one"}, {"x": b"\0card"}, {"x": b"\0base"}, {"x": b"\0both"}),
    "a link": ({"x": Path("one")}, {"x": Path("card")}, {"x": Path("base")}, {"x": Path("both")}),
    "a link made a file": ({"x": Path("one")}, {"x": Path("card")}, {"x": Path("base")},
                           {"x": None}),
    "a path the repository does not merge": (
        {"x": "one\n", ".gitattributes": "x -merge\n"}, {"x": "card\n"}, {"x": "base\n"},
        {"x": "both\n"}),
}


@pytest.mark.parametrize("shape", THE_SHAPES)
@pytest.mark.parametrize("touched", [False, True], ids=["untouched", "changed"])
def test_a_file_git_writes_no_marker_in_is_a_persons_until_the_pass_stages_it(
        walk, shape, touched):
    first, cards, bases, changed = THE_SHAPES[shape]
    said = walk(first=first, cards=cards, bases=bases,
                how=writes(changed) if touched else nothing).held()

    assert "still unmerged: `x`" in said and "markers" not in said


def test_a_binary_the_pass_staged_is_published(walk):
    first, cards, bases, changed = THE_SHAPES["a binary"]

    def stages(root):
        _write(root, changed)
        _git("add", "x", cwd=root)

    assert walk(first=first, cards=cards, bases=bases, how=stages).published("x") == "\0both"


def test_a_file_renamed_two_ways_is_a_persons_though_the_pass_removed_one_name(walk):
    """Each new name stands on one side only and the old one on none: a name that is gone does not
    say the other was chosen."""
    text = "".join(f"line {n}\n" for n in range(20))
    said = walk(first={"old.txt": text}, cards={"old.txt": None, "cards.txt": text},
                bases={"old.txt": None, "bases.txt": text},
                how=lambda root: (root / "bases.txt").unlink()).held()

    assert "still unmerged: `bases.txt`, `cards.txt`, `old.txt`" in said, said


def test_a_link_is_not_resolved_by_the_file_it_points_at(walk):
    """Both sides moved the link, and it stands pointing at a file with git's markers. The pass
    resolves that file: it chose nothing about the link."""
    said = walk(first={"a.txt": "one\n", "b.txt": "b\n", "link.txt": Path("c.txt"), "c.txt": "c\n"},
                cards={"a.txt": "card\n", "link.txt": Path("a.txt")},
                bases={"a.txt": "base\n", "link.txt": Path("b.txt")},
                how=lambda root: (root / "a.txt").write_text("card and base\n")).held()

    assert "still unmerged: `link.txt`" in said, said


def test_a_submodule_is_a_persons(tmp_path, world):  # noqa: F811
    """Read on the merge itself. A pointer has no text, whatever stands in its directory; and one a
    side dropped is not chosen by a directory that is not there."""
    repo, _ = world

    def points(branch, **at):
        _git("switch", "-q", "-C", branch, cwd=repo)
        for name, commit in at.items():
            _git("update-index", *(["--add", "--cacheinfo", f"160000,{commit},{name}"] if commit
                                   else ["--force-remove", name]), cwd=repo)
        _git(*A_PERSON, "commit", "-qm", branch, cwd=repo)

    points("common", moved="1" * 40, dropped="1" * 40)
    points("base", moved="2" * 40, dropped="")
    _git("switch", "-q", "common", cwd=repo)
    points("card", moved="3" * 40, dropped="3" * 40)
    _git("fetch", "-q", ".", "base", cwd=repo)
    box = WorktreeSandbox(root=tmp_path / "wt")
    ws = Workspace(path=repo, branch="card", base_branch="base")

    started = merge_conflict.start(box, ws, as_the_bot=THE_BOT, base="base",
                                   remote_url=str(repo), latest=merge_conflict.Base(
                                       tip=_git("rev-parse", "base", cwd=repo)))

    assert started.ok and started.files == started.unmarked == ("dropped", "moved"), started
    for name in started.files:
        (repo / name).rmdir()
    assert merge_conflict.stage_what_is_resolved(box, ws, started) == []
    assert merge_conflict.what_is_left(box, ws, started) == ["still unmerged: `dropped`, `moved`"]


# ── 3. a file whose own text has marker lines ───────────────────────────────────────────────────

A_GUIDE = {"first": {"guide.md": GUIDE.format("one")}, "cards": {"guide.md": GUIDE.format("card")},
           "bases": {"guide.md": GUIDE.format("base")}}


@pytest.mark.parametrize("staged", [False, True], ids=["not staged", "staged"])
def test_a_guide_that_quotes_markers_is_resolved_like_any_file(walk, staged):
    def how(root):
        _write(root, {"guide.md": GUIDE.format("both")})
        if staged:
            _git("add", "guide.md", cwd=root)

    assert walk(**A_GUIDE, how=how).published("guide.md") == GUIDE.format("both").strip()


@pytest.mark.parametrize("left", ["<<<<<<< HEAD", "=======", ">>>>>>> topic"])
def test_a_marker_left_in_a_guide_that_quotes_the_same_line_is_a_persons(walk, left):
    said = walk(**A_GUIDE, how=writes({"guide.md": GUIDE.format(f"both\n{left}")})).held()

    assert "conflict markers still in: `guide.md`" in said


def test_a_guide_the_pass_did_not_touch_is_a_persons(walk):
    assert "still unmerged: `guide.md`" in walk(**A_GUIDE, how=nothing).held()


# ── 4. what the pass is asked ───────────────────────────────────────────────────────────────────

def test_the_pass_is_asked_to_stage_only_where_no_marker_can_say_what_it_chose(walk):
    marked = walk(**BOTH_CHANGED, how=writes({"a.txt": "both\n"}))
    [brief] = marked.builder.briefs

    assert "git add" not in brief and "git rm" not in brief and "[no marker]" not in brief
    assert "the platform reads it and stages it" in brief


def test_the_pass_is_told_which_file_carries_no_marker_and_how_to_say_its_choice(walk):
    card = walk(first={"a.txt": "one\n", "b.txt": "one\n"},
                cards={"a.txt": "card\n", "b.txt": None},
                bases={"a.txt": "base\n", "b.txt": "base\n"}, how=nothing)
    [brief] = card.builder.briefs

    assert "- b.txt [no marker]" in brief and "- a.txt\n" in brief
    assert "`git add` (keep it as you leave it) or `git rm` (delete it)" in brief


# ── 5. what cannot be read ──────────────────────────────────────────────────────────────────────

class _Deaf(at_the_merge.Box):
    """The box refuses the `refuse`-th command that looks for markers, and any one whose words are
    in `words`."""

    refuse, words, looked = 0, "\0", 0

    def run(self, *, workspace, command, timeout, **kw):
        if " marks()" in command:
            _Deaf.looked += 1
            if _Deaf.looked == _Deaf.refuse:
                return 1, "no such tool"
        if _Deaf.words in command:
            return 128, "index.lock exists"
        return super().run(workspace=workspace, command=command, timeout=timeout, **kw)


@pytest.fixture
def deaf(monkeypatch):
    def to(*, refuse=0, words="\0"):
        monkeypatch.setattr(_Deaf, "refuse", refuse)
        monkeypatch.setattr(_Deaf, "words", words)
        monkeypatch.setattr(_Deaf, "looked", 0)
        monkeypatch.setattr(at_the_merge, "Box", _Deaf)
    return to


def test_files_that_cannot_be_read_after_the_merge_are_not_given_to_a_pass(walk, deaf):
    deaf(refuse=1)
    card = walk(**BOTH_CHANGED, how=writes({"a.txt": "both\n"}))

    assert at_the_merge._held(card.result) and card.builder.briefs == []
    assert "the files in conflict could not be read for conflict markers" in card.result.note
    assert card.box.at_the_end["status"] == "" and card.box.at_the_end["merging"] == ""


@pytest.mark.parametrize(("refuses", "says"), [
    ({"refuse": 2}, "still unmerged: `a.txt`"),
    ({"refuse": 3}, "the files could not be read for conflict markers"),
    ({"words": "--literal-pathspecs"}, "still unmerged: `a.txt`"),
], ids=["read to stage", "read at the end", "the staging itself"])
def test_a_reading_or_a_staging_that_fails_leaves_it_to_a_person(walk, deaf, refuses, says):
    deaf(**refuses)

    assert says in walk(**BOTH_CHANGED, how=writes({"a.txt": "both\n"})).held()


def test_a_file_the_box_may_not_read_is_not_a_file_without_markers(walk):
    if os.geteuid() == 0:
        pytest.skip("root reads every file")

    def hides(root):
        _write(root, {"a.txt": "both\n"})
        (root / "a.txt").chmod(0)

    assert "the files could not be read for conflict markers" in walk(
        **BOTH_CHANGED, how=hides).held()
