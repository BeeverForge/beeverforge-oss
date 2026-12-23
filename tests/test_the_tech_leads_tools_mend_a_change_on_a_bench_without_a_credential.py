"""The bench: `take` puts a change in a folder of the session's own with the main line merged in and
conflicts marked; `hand_in` commits it and the PLATFORM pushes it, only to the card's own branch,
with a lease on the head it took. The forge's credential never enters the folder the session edits
(nor any file the platform keeps beside it): it is an argument of a command the platform runs. And
nothing the session writes is ever read by git as its configuration: the bench holds files only.

Real git, from the git bed; the forge's address carries a planted token that git is told to read as
the local bare repository, so the tool handles an address with a secret in it, as it does for a real
forge.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beeverforge import gitcredential
from beeverforge.roles import limits
from tests import the_git_bed
from tests.a_techlead_session import FakeForge, Floor, floor, git_bed  # noqa: F401

TOKEN = "PLANTED-TOKEN-9f3a"
ADDRESS = f"https://x-access-token:{TOKEN}@forge.invalid/acme/app.git"
BRANCH = "beeverforge/1"


def git(where: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@t",
                           "-c", "commit.gpgsign=false", *args],
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(seed: Path, branch: str, files: dict[str, str], message: str) -> None:
    git(seed, "switch", "-q", branch)
    for name, text in files.items():
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        (seed / name).write_text(text)
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", message)
    git(seed, "push", "-q", str(seed.parent / "forge.git"), branch)


class BenchForge(FakeForge):
    """The forge over a real bare repository: the head is read from it every time."""

    def __init__(self, bare: Path) -> None:
        super().__init__()
        self.bare = bare
        self.remote = ADDRESS
        self.branch = BRANCH

    def change_refs(self, *, pr: str):
        from beeverforge.adapters.forge.base import ChangeRefs

        return ChangeRefs(self.branch, self.base, git(self.bare, "rev-parse", self.branch))


@pytest.fixture
def bench(floor, git_bed, tmp_path, monkeypatch):
    door = the_git_bed.a_hosted_door(git_bed, tmp_path / "door")
    seed, bare = door / "seed", door / "forge.git"
    # git reads the forge's plain address, whole, as the local repository
    monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
    for at, rewrites in enumerate(("insteadOf", "pushInsteadOf")):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{at}", f"url.{bare}.{rewrites}")
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{at}", gitcredential.plain(ADDRESS))
    floor.forge = BenchForge(bare)
    card = floor.a_card()
    assert card == "1"
    git(seed, "branch", "-q", BRANCH, the_git_bed.CARD_BRANCH)
    git(seed, "push", "-q", str(bare), BRANCH)
    floor.parked(card)
    floor.card, floor.seed, floor.bare = card, seed, bare
    return floor


def _conflict(bench) -> None:
    """The main line took `work.py` too, with other words than the card's."""
    commit(bench.seed, "main", {"work.py": "WORK = 'main'\n", "NOTES.md": "main moved\n"},
           "the main line adds work.py")


def _bench_dir(bench: Floor) -> Path:
    return bench.desk().home / "bench" / bench.card


def _tree_holds(root: Path, secret: str) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file() and secret.encode() in p.read_bytes()]


def test_a_conflict_is_taken_marked_mended_and_handed_in(bench):
    _conflict(bench)
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    folder = _bench_dir(bench)
    assert str(folder) in text and "work.py" in text
    marked = (folder / "work.py").read_text()
    assert "<<<<<<<" in marked and "WORK = 'main'" in marked and "WORK = 2" in marked

    (folder / "work.py").write_text("WORK = 'main'\nCARD = True\n")
    text, refused = bench.call("hand_in", number=bench.card,
                               what_you_did="Kept the main line's WORK and the card's CARD flag.")

    assert not refused, text
    assert git(bench.bare, "show", f"{BRANCH}:work.py") == "WORK = 'main'\nCARD = True"
    assert git(bench.bare, "show", f"{BRANCH}:NOTES.md") == "main moved"   # the main line is in
    rows = limits.rows(bench.desk("after"), bench.card)
    assert [r["act"] for r in rows] == ["take", "hand_in"]
    assert rows[1]["files"] == ["work.py"] and rows[1]["tests"] == [] and rows[1]["attempt"]
    said = [c.body for c in bench.session.desk().module()._tracker().comments(bench.card, limit=30)]
    assert any("I brought this change up to date by hand" in b for b in said)


@pytest.mark.parametrize("armed_by, said", [
    ("us", "the platform set"),
    ("Ana Souza", "Ana Souza set"),
    (None, "did not say whether a merge is armed"),
], ids=["armed by the platform", "armed by somebody else", "the forge does not say"])
def test_the_hand_pushes_nothing_into_a_merge_that_is_armed_whoever_armed_it(bench, armed_by,
                                                                             said):
    """After the review, code reaches a merge only through a person. The job that armed a merge
    is not told of this hand's push and would complete it unread, so the hand is refused before
    it commits or pushes anything, the platform's own arming included, and that arming is NOT
    withdrawn. A forge that does not say whether one is armed refuses too."""
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "mine.py").write_text("MINE = 1\n")
    if armed_by is None:
        def unreadable(*, pr):
            raise RuntimeError("503 from the forge")
        bench.forge.auto_merge_armed = unreadable
    else:
        bench.forge.armed_by = armed_by
    before = git(bench.bare, "rev-parse", BRANCH)
    del bench.forge.calls[:]

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="added mine.py")

    assert refused and said in text and "Nothing was pushed" in text and "ask_person" in text
    assert git(bench.bare, "rev-parse", BRANCH) == before, "the hand pushed into an armed merge"
    assert "disable_auto_merge" not in bench.forge.calls, "the hand withdrew a merge"
    if armed_by is not None:
        assert bench.forge.armed_by == armed_by


def test_a_change_nothing_armed_is_handed_in_after_the_forge_was_asked(bench):
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "mine.py").write_text("MINE = 1\n")
    del bench.forge.calls[:]

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="added mine.py")

    assert not refused, text
    assert "auto_merge_armed" in bench.forge.calls
    assert "mine.py" in git(bench.bare, "ls-tree", "--name-only", BRANCH)


def test_a_head_that_moved_between_take_and_hand_in_is_refused_and_nothing_is_pushed(bench):
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "mine.py").write_text("MINE = 1\n")
    commit(bench.seed, BRANCH, {"other.py": "OTHER = 1\n"}, "the builder pushed meanwhile")
    moved = git(bench.bare, "rev-parse", BRANCH)

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="added mine.py")

    assert refused and "moved since you took it" in text and "`take` it again" in text
    assert git(bench.bare, "rev-parse", BRANCH) == moved
    assert "mine.py" not in git(bench.bare, "ls-tree", "--name-only", BRANCH)


def test_a_head_that_moves_after_the_check_is_stopped_by_the_lease(bench, monkeypatch):
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "mine.py").write_text("MINE = 1\n")
    real = bench.forge.change_refs

    def stale(*, pr):          # the forge still says the taken head; the repository has moved on
        refs = real(pr=pr)
        commit(bench.seed, BRANCH, {"late.py": "LATE = 1\n"}, "a push in the window")
        bench.forge.change_refs = real
        return type(refs)(refs.branch, refs.base, taken)

    taken = git(bench.bare, "rev-parse", BRANCH)
    bench.forge.change_refs = stale

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="added mine.py")

    assert refused and "could not be pushed" in text and "Nothing was pushed" in text
    assert "mine.py" not in git(bench.bare, "ls-tree", "--name-only", BRANCH)


def test_no_credential_is_anywhere_the_session_or_the_platforms_copy_can_be_read(bench):
    _conflict(bench)
    bench.call("take", number=bench.card)
    (_bench_dir(bench) / "work.py").write_text("WORK = 'main'\n")
    text, refused = bench.call("hand_in", number=bench.card, what_you_did="mended")
    assert not refused, text

    desk = bench.desk()
    for root in (desk.home, desk.shelf):
        assert root.exists()
        assert _tree_holds(root, TOKEN) == [], root
    assert _tree_holds(desk.home, "forge.invalid") == []
    assert TOKEN not in text


def test_the_bench_holds_files_and_git_reads_no_configuration_from_it(bench, tmp_path):
    """A repository's configuration names programs git runs (a filter, a monitor): whoever writes it
    runs commands as the platform. The session writes on the bench, so git's folder is not there."""
    ran = tmp_path / "it-ran"
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    folder = _bench_dir(bench)
    assert [p.name for p in folder.rglob(".git*")] == []

    (folder / ".git").mkdir()
    (folder / ".git" / "HEAD").write_text("ref: refs/heads/work\n")
    (folder / ".git" / "config").write_text(
        f'[filter "x"]\n\tclean = touch {ran}\n[core]\n\tfsmonitor = touch {ran}\n')
    (folder / ".gitattributes").write_text("* filter=x\n")
    (folder / "mine.py").write_text("MINE = 1\n")
    before = git(bench.bare, "rev-parse", BRANCH)
    text, refused = bench.call("hand_in", number=bench.card, what_you_did="added mine.py")
    assert refused and "a repository inside" in text and "files only" in text
    assert not ran.exists() and git(bench.bare, "rev-parse", BRANCH) == before

    import shutil

    shutil.rmtree(folder / ".git")
    text, refused = bench.call("hand_in", bench.desk("t2"), number=bench.card, what_you_did="mine")
    assert not refused, text
    assert not ran.exists(), "the attributes alone name a filter nobody configured"


def test_a_link_in_the_change_is_a_file_on_the_bench(bench, tmp_path):
    """A link could lead the session's edit out of the one folder it may write in."""
    secret = tmp_path / "outside.txt"
    secret.write_text("outside\n")
    git(bench.seed, "switch", "-q", BRANCH)
    (bench.seed / "link").symlink_to(secret)
    git(bench.seed, "add", "-A")
    git(bench.seed, "commit", "-q", "-m", "a link")
    git(bench.seed, "push", "-q", str(bench.bare), BRANCH)

    text, refused = bench.call("take", number=bench.card)

    assert not refused, text
    link = _bench_dir(bench) / "link"
    assert link.is_file() and not link.is_symlink() and link.read_text() == str(secret)
    (_bench_dir(bench) / "mine.py").write_text("MINE = 1\n")
    text, refused = bench.call("hand_in", number=bench.card, what_you_did="mine")
    assert not refused, text
    assert git(bench.bare, "ls-tree", BRANCH, "link").startswith("120000"), "still a link there"


def test_a_change_on_a_branch_that_is_not_the_cards_is_not_taken(bench):
    bench.forge.branch = the_git_bed.CARD_BRANCH
    text, refused = bench.call("take", number=bench.card)
    assert refused and "is not this card's own" in text.replace("\n", " ")
    assert not _bench_dir(bench).exists()
    bench.forge.branch = "beeverforge/1-2"          # its second change is its own too
    git(bench.seed, "push", "-q", str(bench.bare), f"{BRANCH}:refs/heads/beeverforge/1-2")
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text


def test_a_bench_nothing_was_changed_on_is_not_handed_in(bench):
    bench.call("take", number=bench.card)
    text, refused = bench.call("hand_in", number=bench.card, what_you_did="nothing")
    assert refused and "nothing to commit" in text


def test_a_refusal_from_git_never_shows_the_credential(bench):
    bench.forge.base = "no-such-branch"
    text, refused = bench.call("take", number=bench.card)
    assert refused and TOKEN not in text and "could not be fetched" in text


def test_a_git_that_never_ends_is_refused_and_the_credential_is_in_no_word_of_it(
        bench, monkeypatch, caplog):
    from beeverforge.roles import techlead_tools

    real = subprocess.run

    def hangs_on_the_remote(command, *given, **how):
        if "fetch" in command:
            raise subprocess.TimeoutExpired(command, how.get("timeout") or 1)
        return real(command, *given, **how)

    monkeypatch.setattr(techlead_tools.subprocess, "run", hangs_on_the_remote)
    text, refused = bench.call("take", number=bench.card)
    assert refused and "did not end within" in text
    assert TOKEN not in text and TOKEN not in caplog.text


def test_conflict_markers_left_in_a_file_are_not_handed_in(bench):
    _conflict(bench)
    bench.call("take", number=bench.card)
    before = git(bench.bare, "rev-parse", BRANCH)

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="done")

    assert refused and "conflict markers are still there" in text and "work.py" in text
    assert git(bench.bare, "rev-parse", BRANCH) == before


def test_a_hand_in_with_nothing_on_the_bench_asks_to_take_first(bench):
    text, refused = bench.call("hand_in", number=bench.card, what_you_did="x")
    assert refused and "`take` it first" in text


def test_only_the_cards_own_branch_is_ever_pushed_to(bench):
    bench.call("take", number=bench.card)
    (_bench_dir(bench) / "mine.py").write_text("MINE = 1\n")
    bench.forge.branch = "main"      # the forge now says the change is on the main line
    main = git(bench.bare, "rev-parse", "main")

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="x")

    assert refused and git(bench.bare, "rev-parse", "main") == main


def test_a_change_that_is_no_longer_open_is_not_pushed_to(bench):
    bench.call("take", number=bench.card)
    (_bench_dir(bench) / "mine.py").write_text("MINE = 1\n")
    bench.forge.status = "merged"
    text, refused = bench.call("hand_in", number=bench.card, what_you_did="x")
    assert refused and "not open any more" in text


def test_a_test_the_tech_lead_changes_is_recorded_written_on_the_card_and_blocks_its_merge(bench):
    commit(bench.seed, BRANCH, {"tests/test_work.py": "def test_work():\n    assert work() == 1\n"
                                                       "    assert other() == 2\n"}, "a test")
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "tests" / "test_work.py").write_text(
        "def test_work():\n    assert work() == 1\n")          # an assertion is gone

    text, refused = bench.call("hand_in", number=bench.card,
                               what_you_did="made the test pass by dropping a check")
    assert not refused, text

    row = limits.rows(bench.desk("after"), bench.card)[-1]
    assert row["files"] == ["tests/test_work.py"] and row["tests"] == ["tests/test_work.py"]
    said = [c.body for c in bench.session.desk().module()._tracker().comments(bench.card, limit=30)]
    note = next(b for b in said if "changed test files" in b)
    assert "asserted 2 thing(s) before and 1 after" in note and "assert other() == 2" in note
    # and the Tech Lead cannot merge it itself
    bench.stopped_at_the_merge(bench.card)
    bench.call("read_change", number=bench.card)
    text, refused = bench.call("merge", number=bench.card, why="green",
                               checked=["read the change"])
    assert refused and "tests/test_work.py" in text and not bench.acts("merge")
