"""The worktree box starts a job with no credential in reach of what an earlier job wrote (#400).

THE DEFECT. The worktree box works in the repository cache's served checkout, or in a person's
clone, and every job on it can write that repository's `.git/config`. The next job's `prepare`
fetched the branch and the base there with the forge's credential, so an `insteadOf` left behind
sent it elsewhere; and `worktree add`, `reset` and `diff` ran there with the worker's whole
environment, so a filter or `core.fsmonitor` left behind ran with the forge's token.

WHAT HOLDS NOW. Every fetch runs in a repository of the host's own (`host_fetch`), and every other
git call of this box runs in the workload's scrubbed environment. A filter still runs there,
because Git LFS is one, with nothing the job's own commands do not already hold.

PLANTED FOR REAL, as in the rebase's proof, whose job and programs these are.
"""

from __future__ import annotations

import errno
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest

from beeverforge import gitpin
from beeverforge.adapters.sandbox import worktree
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from tests import the_git_bed
from tests.test_a_rebase_before_merge_never_reads_what_the_job_wrote_in_its_git_directory import (
    HOOKS,
    PLACES,
    TOKEN,
    _commit,
    _git,
    _plant,
    _ran,
    forge_and_thief,  # noqa: F401 — a fixture
)

git_bed = the_git_bed.git_bed

BRANCH = the_git_bed.CARD_BRANCH


class Written(NamedTuple):
    """A repository an earlier job could write, named as `_plant` reads a job."""

    files: Path
    git_dir: Path
    forge: Path
    decoy: Path
    root: Path
    base: str
    tip: str


@pytest.fixture
def repo(tmp_path, monkeypatch, git_bed):
    """A clone whose forge has a newer `main` and a newer card branch, and whose decoy has others."""
    monkeypatch.setenv("BEEVERFORGE_FORGE_TOKEN", TOKEN)
    side = the_git_bed.a_hosted_door(git_bed, tmp_path / "forge-side")
    forge, seed, clone = side / "forge.git", side / "seed", side / "myapp"
    decoy = the_git_bed.a_hosted_door(git_bed, tmp_path / "decoy-side") / "forge.git"
    _git(seed, "switch", "-q", "main")
    base = _commit(seed, {"newer.txt": "the forge's\n"}, "newer")
    _git(seed, "switch", "-q", "-C", BRANCH)
    tip = _commit(seed, {"card.txt": "the card's\n"}, "the card's work")
    _git(seed, "push", "-qf", str(forge), "main", BRANCH)
    return Written(clone, clone / ".git", forge, decoy, tmp_path, base, tip)


def _fresh(box, repo, url):
    return box.prepare(repo_path=repo.files, base_branch="main", branch="beeverforge/new",
                       remote_url=url)


def _resumed(box, repo, url):
    return box.prepare(repo_path=repo.files, base_branch="main", branch=BRANCH,
                       checkout_existing=True, remote_url=url)


def _reviewed(box, repo, url):
    return box.prepare_tip(repo_path=repo.files, base_branch="main", branch=BRANCH,
                           remote_url=url)


DOORS = pytest.mark.parametrize("door", [_fresh, _resumed, _reviewed],
                                ids=["a-new-job", "a-resume", "a-review"])


# ── the control ─────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("place", PLACES)
def test_what_an_earlier_job_wrote_is_live_for_the_calls_the_box_used_to_make(repo, monkeypatch,
                                                                              place):
    ran = _plant(repo, monkeypatch, place)
    subprocess.run(gitpin.argv(["-C", str(repo.files), "fetch", "--", str(repo.forge), "main"]),
                   capture_output=True, check=True)
    assert _git(repo.files, "rev-parse", "FETCH_HEAD") == _git(repo.decoy, "rev-parse", "main")
    subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(repo.files), "worktree", "add", "-q",
                    "--detach", str(repo.root / "old"), "main"], capture_output=True, check=True)

    seen = _ran(ran)
    assert "smudge" in seen and all(tokens == {TOKEN} for tokens in seen.values()), seen


# ── what a job starts from, and with what in reach ──────────────────────────────────────────────

@pytest.mark.parametrize("place", PLACES)
@DOORS
def test_a_job_starts_from_the_forge_and_no_planted_program_sees_a_credential(
        repo, monkeypatch, door, place):
    box = WorktreeSandbox(root=repo.root / "boxes")
    ran = _plant(repo, monkeypatch, place)

    ws = door(box, repo, str(repo.forge))
    files = Path(ws.path)

    assert _git(files, "rev-parse", "HEAD") == (repo.base if door is _fresh else repo.tip)
    assert ws.base_commit == repo.base
    if door is _resumed:
        assert ws.lease == repo.tip
    if door is not _fresh:
        assert _git(repo.files, "rev-parse", f"refs/remotes/origin/{BRANCH}") == repo.tip

    (files / "README.md").write_text("changed\n")
    _git(files, "-c", "filter.planted.clean=cat", "commit", "-qam", "the job's")
    assert box.diff_paths(workspace=ws)
    box.cleanup(workspace=ws)
    assert not files.exists()

    seen = _ran(ran)
    assert "smudge" in seen, "nothing planted was live, so this proves nothing"
    assert not set(HOOKS) & set(seen), seen
    assert all(tokens == {""} for tokens in seen.values()), seen


@DOORS
def test_the_credential_goes_to_the_forge_whatever_an_earlier_job_rewrote(
        repo, forge_and_thief, door):  # noqa: F811
    (port, at_the_forge, _), (thief, at_the_thief, _) = (forge_and_thief["forge"],
                                                         forge_and_thief["thief"])
    _git(repo.files, "config", f"url.https://127.0.0.1:{thief}/.insteadOf", "https://")
    url = f"https://x-access-token:{TOKEN}@127.0.0.1:{port}/o/r.git"

    with pytest.raises(RuntimeError, match="Authentication failed") as refused:
        door(WorktreeSandbox(root=repo.root / "boxes"), repo, url)

    assert at_the_thief == [], "the earlier job's address was asked"
    assert any("Basic" in asked for asked in at_the_forge), "the forge was never asked"
    assert TOKEN not in str(refused.value)


@DOORS
def test_a_helper_the_deployment_set_is_not_asked_for_the_forges_credential(
        repo, forge_and_thief, monkeypatch, door):  # noqa: F811
    asked = repo.root / "helper-asked"
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "credential.helper")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"!f() {{ echo \"$1\" >> '{asked}'; }}; f")
    url = f"https://x-access-token:{TOKEN}@127.0.0.1:{forge_and_thief['forge'][0]}/o/r.git"

    with pytest.raises(RuntimeError, match="Authentication failed"):
        door(WorktreeSandbox(root=repo.root / "boxes"), repo, url)

    assert not asked.exists(), asked.read_text()


def test_with_no_forge_url_the_branch_comes_from_the_origin_the_repository_names(repo,
                                                                                monkeypatch):
    """The person's own door: their `origin`, and not the address an earlier job put over it."""
    _git(repo.files, "remote", "set-url", "origin", str(repo.forge))
    ran = _plant(repo, monkeypatch)

    ws = _resumed(WorktreeSandbox(root=repo.root / "boxes"), repo, None)

    assert _git(Path(ws.path), "rev-parse", "HEAD") == repo.tip
    assert all(tokens == {""} for tokens in _ran(ran).values())


@pytest.mark.parametrize("door", [_fresh, _resumed], ids=["a-new-job", "a-resume"])
def test_a_name_box_env_declares_reaches_the_filter_that_writes_the_files(repo, monkeypatch, door):
    """A repository whose Git LFS signs in with a variable names it in `box.env`. A new job's
    files are written twice: by the add, and by the reset onto the forge's base."""
    monkeypatch.setenv("LFS_LOGIN", "declared")
    monkeypatch.setenv("GH_TOKEN", "withheld")
    seen = repo.root / "seen"
    _git(repo.files, "config", "filter.large.smudge",
         f"sh -c 'echo \"$GH_TOKEN:$LFS_LOGIN\" >> \"{seen}\"; cat'")
    (repo.git_dir / "info").mkdir(exist_ok=True)
    (repo.git_dir / "info" / "attributes").write_text("*.txt filter=large\n")

    for kept, expected in (((), ":declared"), (("GH_TOKEN",), "withheld:declared")):
        seen.write_text("")
        box = WorktreeSandbox(root=repo.root / "boxes", extra_env=kept)
        box.cleanup(workspace=door(box, repo, str(repo.forge)))
        assert set(seen.read_text().split()) == {expected}


def test_a_git_call_given_no_environment_has_no_credential(repo):
    """The box's other calls (a list, a removal, a diff of two commits) run no program a
    configuration names, on the git this was written with. This is what holds when one does."""
    rc, said = worktree._run(["git", "-C", str(repo.files), "-c", "alias.reach=!env", "reach"])

    assert rc == 0 and "PATH=" in said
    assert TOKEN not in said


# ── a read that raises ──────────────────────────────────────────────────────────────────────────

@DOORS
def test_a_base_that_cannot_be_read_for_want_of_a_directory_leaves_no_worktree(
        repo, monkeypatch, door):
    """The base is read after the worktree is added and marked as a job's, and the host's
    repository for that read is made in the temporary directory. When that cannot be made the read
    raises instead of answering, and the half-made worktree and its branch went on standing: the
    marker is live for a day, and it holds the cache's swap of the served checkout. The branch a
    resume or a review continues is fetched first, and that one succeeds."""
    real, asked = tempfile.mkdtemp, []

    def mkdtemp(*args, **kw):
        if kw.get("prefix") == "beeverforge-fetch-":
            asked.append(1)
            if len(asked) == (1 if door is _fresh else 2):
                raise OSError(errno.ENOSPC, "No space left on device")
        return real(*args, **kw)

    box = WorktreeSandbox(root=repo.root / "boxes")
    held = _git(repo.files, "branch", "--list", "--format=%(refname:short)").split()
    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)

    with pytest.raises(RuntimeError, match="host's temporary directory is writable") as refused:
        door(box, repo, str(repo.forge))

    assert "No space left" in str(refused.value)
    listed = _git(repo.files, "worktree", "list", "--porcelain")
    assert [line for line in listed.splitlines() if line.startswith("worktree ")] == [
        f"worktree {repo.files.resolve()}"], listed
    kept = _git(repo.files, "branch", "--list", "--format=%(refname:short)").split()
    assert door is _resumed or kept == held, (held, kept)
    assert not list((repo.git_dir / "worktrees").glob("*")), "a job's admin directory is left"

    monkeypatch.setattr(tempfile, "mkdtemp", real)
    ws = door(box, repo, str(repo.forge))
    assert Path(ws.path).is_dir() and ws.base_commit == repo.base


# ── the repository the objects go into ──────────────────────────────────────────────────────────

def test_only_what_the_repository_lacks_is_sent_and_its_own_objects_stay(repo, tmp_path,
                                                                        monkeypatch):
    """A `gc` started by the fetch would see the host's four refs, and throw the rest away."""
    _git(repo.files, "remote", "set-url", "origin", str(repo.forge))
    orphan = _git(repo.files, "commit-tree", "-m", "kept by no ref", "HEAD^{tree}")
    eager = tmp_path / "eager"
    # with an identity: this file stands in for the one the seed's commits below take theirs from
    eager.write_text("[user]\n\tname = someone\n\temail = someone@example.invalid\n"
                     "[gc]\n\tauto = 1\n\tautoPackLimit = 1\n\tautoDetach = false\n"
                     "\tpruneExpire = now\n[maintenance]\n\tauto = true\n\tautoDetach = false\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(eager))
    sent = []
    real = worktree._run

    def run(cmd, **kw):
        before = _packed(repo.git_dir)
        done = real(cmd, **kw)
        if gitpin.subcommand(cmd) == "fetch":
            sent.append(_packed(repo.git_dir) - before)
        return done

    monkeypatch.setattr(worktree, "_run", run)
    for _ in range(3):
        _commit(repo.forge.parent / "seed", {"card.txt": f"{len(sent)}\n"}, "more")
        _git(repo.forge.parent / "seed", "push", "-q", str(repo.forge), BRANCH)
        _resumed(WorktreeSandbox(root=repo.root / "boxes"), repo, None)

    assert _git(repo.files, "cat-file", "-t", orphan) == "commit"
    # the first fetch brings the base's commit too; each later one, a commit, its tree and a file
    assert sent[1:] == [3, 3], sent


def _packed(git_dir: Path) -> int:
    counted = _git(git_dir, "count-objects", "-v")
    return next(int(line.split()[1]) for line in counted.splitlines()
                if line.startswith("in-pack:"))


@pytest.mark.parametrize("cut", ["--depth=1", "--filter=blob:none"], ids=["shallow", "partial"])
def test_a_clone_made_short_still_starts_a_job_from_the_forge(repo, cut):
    """Registered by path, and fetched since. The forge sends `long.txt` as a difference from a
    version the partial clone was never sent, and its base merges a branch that left `main` before
    the shallow one's history starts, which only a forge told where that is sends whole."""
    seed = repo.forge.parent / "seed"
    _git(seed, "switch", "-q", "main")
    lines = [f"{n * 7919 % 104729} {n}\n" for n in range(400)]
    _commit(seed, {"long.txt": "".join(lines)}, "a long file")
    _git(seed, "push", "-q", str(repo.forge), "main")
    for key in ("uploadpack.allowFilter", "uploadpack.allowAnySHA1InWant"):
        _git(repo.forge, "config", key, "true")
    short = repo.root / "short"
    subprocess.run(["git", "clone", "-q", "--no-checkout", cut, repo.forge.as_uri(), str(short)],
                   check=True, capture_output=True)
    _commit(seed, {"long.txt": "".join([*lines[:-1], "theirs\n"])}, "its last line")
    _git(seed, "push", "-q", str(repo.forge), "main")
    _git(short, "fetch", "-q", "origin")
    _git(seed, "switch", "-q", "-c", "side", _git(seed, "rev-list", "--max-parents=0", "main"))
    _commit(seed, {"side.txt": "an old branch\n"}, "an old branch")
    _git(seed, "switch", "-q", "main")
    _commit(seed, {"long.txt": "".join(["changed\n", *lines[1:]])}, "its first line")
    _git(seed, "merge", "-q", "--no-ff", "-m", "the old branch", "side")
    moved = _git(seed, "rev-parse", "HEAD")
    _git(seed, "push", "-q", str(repo.forge), "main")

    ws = WorktreeSandbox(root=repo.root / "boxes").prepare(
        repo_path=short, base_branch="main", branch="beeverforge/new",
        remote_url=repo.forge.as_uri())

    assert _git(Path(ws.path), "rev-parse", "HEAD") == ws.base_commit == moved
    assert (Path(ws.path) / "long.txt").read_text().startswith("changed\n")
