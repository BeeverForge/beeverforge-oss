"""The host's push accepts an alternates file that names nothing, and refuses every other (#741).

THE CLASS OF PROBLEM. Claude Code's subprocess env scrub mode writes an empty placeholder over
`.git/objects/info/alternates` so it can mount it read-only. The host's push refused any
`info/alternates` or `info/http-alternates` it found, whatever it held, so every job on such a
box parked at the push after its work, gates and review were done. An alternates file of nothing
but whitespace borrows nothing, so the push now accepts one that is a regular file, small, and
only whitespace (opened with `O_NOFOLLOW`), and still refuses every other one.

GIT DOES NOT TRIM AN ALTERNATES LINE. A line of spaces is a RELATIVE path, `objects/<spaces>`,
and git reads THAT directory's own `info/alternates` in turn. So an alternates file anywhere
under `objects` but `objects/info` is refused, or a whitespace line would chain the push to
another project's objects (the #403 escape again).

Real git throughout: a bare forge, the job's clone, a decoy repository standing in for another
project's objects, and no network.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests import the_git_bed

git_bed = the_git_bed.git_bed

#: The name the container box is given here, and the only one the fake docker below answers for.
_BOX = "beeverforge-test-741-box"


def _git(where, *args, check: bool = True) -> subprocess.CompletedProcess:
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True,
                          check=False)
    if check:
        assert done.returncode == 0, done.stdout + done.stderr
    return done


@pytest.fixture
def scene(tmp_path, git_bed):
    """A bare forge holding `main` and a clone of it (the bed's hosted door), and a decoy clone
    standing in for another project's objects."""
    side = the_git_bed.a_hosted_door(git_bed, tmp_path / "forge-side")
    decoy_side = the_git_bed.a_hosted_door(git_bed, tmp_path / "decoy-side")
    return {"root": tmp_path, "forge": side / "forge.git", "repo": side / "myapp",
            "decoy": decoy_side / "myapp"}


@pytest.fixture(autouse=True)
def own_tmp(tmp_path, monkeypatch):
    """The host's temporary directory, per test, so a push that leaves its repository behind
    leaves it here and never in the machine's /tmp."""
    import tempfile

    where = tmp_path / "hosts-tmp"
    where.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(where))
    return where


@pytest.fixture
def worktree_box(scene):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    box = WorktreeSandbox(root=scene["root"] / "boxes")
    ws = box.prepare(repo_path=scene["repo"], base_branch="main", branch="sdlc/1",
                     remote_url=str(scene["forge"]))
    return box, ws, scene["repo"] / ".git" / "objects"


def _commit(where: Path, text: str) -> str:
    (where / "app.py").write_text(text)
    _git(where, "add", "-A")
    _git(where, "commit", "-qm", "the job's work")
    return _git(where, "rev-parse", "HEAD").stdout.strip()


def _the_decoys_commit(scene) -> str:
    """A commit only the decoy holds: what a job borrowing another project's objects would
    push."""
    decoy = scene["decoy"]
    _git(decoy, "switch", "-q", "-c", "elsewhere")
    return _commit(decoy, "print('the decoy')\n")


def _the_forge_has(scene, branch: str) -> bool:
    return _git(scene["forge"], "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}",
                check=False).returncode == 0


def _the_forge_holds(scene, commit: str) -> bool:
    return _git(scene["forge"], "cat-file", "-e", commit, check=False).returncode == 0


# ── accepted: a file that names nothing ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["alternates", "http-alternates"])
@pytest.mark.parametrize("content", ["", "\n  \n\t\r\n"], ids=["empty", "whitespace-only"])
def test_a_push_goes_on_past_an_alternates_file_that_names_nothing(scene, worktree_box, own_tmp,
                                                                    name, content):
    box, ws, objects = worktree_box
    head = _commit(Path(ws.path), "print('two')\n")
    (objects / "info" / name).write_text(content)

    box.publish_branch(workspace=ws, remote_url=str(scene["forge"]))

    assert _git(scene["forge"], "rev-parse", "refs/heads/sdlc/1").stdout.strip() == head
    assert list(own_tmp.iterdir()) == []


def test_the_container_boxs_push_goes_on_past_the_scrub_modes_empty_alternates(scene,
                                                                               monkeypatch):
    """The scrub mode's own shape: a 0-byte `.git/objects/info/alternates` in the host clone the
    box sees as /workspace. Docker's pause and unpause of the box are answered here; everything
    else goes to the host as before."""
    from beeverforge.adapters.sandbox import container
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.container import ContainerSandbox, _materialize_workspace

    real_host = container._host

    def host(cmd, timeout=120, env=None):
        if cmd[:2] in (["docker", "pause"], ["docker", "unpause"]) and cmd[2:] == [_BOX]:
            return 0, ""
        return real_host(cmd, timeout=timeout, env=env)

    monkeypatch.setattr(container, "_host", host)
    host_clone = scene["root"] / "host-clone"
    _materialize_workspace(repo_path=scene["repo"], host_clone=host_clone, base_branch="main",
                           branch="sdlc/2", checkout_existing=False,
                           remote_url=str(scene["forge"]))
    box = ContainerSandbox(image="unused")
    box._container, box._host_clone, box._repo_path = _BOX, host_clone, scene["repo"]
    head = _commit(host_clone, "print('three')\n")
    (host_clone / ".git" / "objects" / "info" / "alternates").write_bytes(b"")
    ws = Workspace(path=Path("/workspace"), host_path=host_clone, branch="sdlc/2",
                   base_branch="main")

    box.publish_branch(workspace=ws, remote_url=str(scene["forge"]))

    assert _git(scene["forge"], "rev-parse", "refs/heads/sdlc/2").stdout.strip() == head


# ── refused: every other alternates file ────────────────────────────────────────────────────────

#: Whitespace only, and far above any few-KB cap: refused for its size, not its content.
_OVERSIZED = "\n" * (64 * 1024)


@pytest.mark.parametrize("shape", ["absolute-path", "relative-path", "url", "comment",
                                   "oversized-whitespace"])
def test_an_alternates_file_that_names_anything_is_still_refused(scene, worktree_box, own_tmp,
                                                                 shape):
    box, ws, objects = worktree_box
    _commit(Path(ws.path), "print('two')\n")
    if shape == "absolute-path":
        theirs = _the_decoys_commit(scene)
        content = f"{scene['decoy'] / '.git' / 'objects'}\n"
        (objects.parent / "refs" / "heads" / "sdlc" / "1").write_text(f"{theirs}\n")
    else:
        content = {"relative-path": "../../elsewhere/objects\n",
                   "url": "https://example.invalid/objects\n",
                   "comment": "# comment\n",
                   "oversized-whitespace": _OVERSIZED}[shape]
    (objects / "info" / "alternates").write_text(content)

    with pytest.raises(RuntimeError) as refused:
        box.publish_branch(workspace=ws, remote_url=str(scene["forge"]))

    said = str(refused.value)
    assert said.startswith("push failed:")
    assert "borrows objects from elsewhere" in said and "then publish again" in said, said
    assert not _the_forge_has(scene, "sdlc/1")
    assert list(own_tmp.iterdir()) == []


def test_an_alternates_symlink_to_an_empty_file_is_still_refused(scene, worktree_box, own_tmp):
    box, ws, objects = worktree_box
    _commit(Path(ws.path), "print('two')\n")
    empty = scene["root"] / "empty"
    empty.write_bytes(b"")
    (objects / "info" / "alternates").symlink_to(empty)

    with pytest.raises(RuntimeError) as refused:
        box.publish_branch(workspace=ws, remote_url=str(scene["forge"]))

    said = str(refused.value)
    assert said.startswith("push failed:")
    assert "is a symlink" in said and "then publish again" in said, said
    assert not _the_forge_has(scene, "sdlc/1")
    assert list(own_tmp.iterdir()) == []


# ── refused: an alternates file below `objects` but not in `objects/info` ───────────────────────

def _a_nested_alternates(scene, objects: Path, under: str = " ", info: str = "info",
                         name: str = "alternates") -> tuple[Path, str]:
    """`objects/<under>/<info>/<name>` naming the decoy's objects; by default `objects/ /info/
    alternates`, where git goes for a line of one space in `objects/info/alternates`. Returns the
    planted file and the decoy's commit."""
    theirs = _the_decoys_commit(scene)
    nested = objects / under / info
    nested.mkdir(parents=True, exist_ok=True)
    planted = nested / name
    planted.write_text(f"{scene['decoy'] / '.git' / 'objects'}\n")
    return planted, theirs


def test_an_alternates_file_below_objects_but_not_in_info_is_refused(scene, worktree_box,
                                                                     own_tmp):
    """Planted under `objects/pack`, so the refusal is the nested-alternates one and not the
    whitespace-named directory's."""
    box, ws, objects = worktree_box
    _commit(Path(ws.path), "print('two')\n")
    planted, _ = _a_nested_alternates(scene, objects, under="pack")

    with pytest.raises(RuntimeError) as refused:
        box.publish_branch(workspace=ws, remote_url=str(scene["forge"]))

    said = str(refused.value)
    assert said.startswith("push failed:")
    assert str(planted) in said and "then publish again" in said, said
    assert not _the_forge_has(scene, "sdlc/1")
    assert list(own_tmp.iterdir()) == []


def test_a_whitespace_alternates_cannot_chain_through_a_nested_directory(scene, worktree_box,
                                                                          own_tmp):
    """The #403 escape a whitespace line would reopen: `info/alternates` of one space sends git
    to `objects/ `, whose own `info/alternates` names another project's objects."""
    box, ws, objects = worktree_box
    _commit(Path(ws.path), "print('two')\n")
    _, theirs = _a_nested_alternates(scene, objects)
    (objects / "info" / "alternates").write_text(" \n")
    (objects.parent / "refs" / "heads" / "sdlc" / "1").write_text(f"{theirs}\n")

    with pytest.raises(RuntimeError) as refused:
        box.publish_branch(workspace=ws, remote_url=str(scene["forge"]))

    assert str(refused.value).startswith("push failed:")
    assert not _the_forge_holds(scene, theirs)
    assert not _the_forge_has(scene, "sdlc/1")


# ── refused: what a case-insensitive filesystem or a blank alternates line reaches ─────────────
#
# On macOS APFS or a Docker Desktop bind mount, `Info/Alternates` IS `info/alternates`, so a name
# compared exactly would let a whitespace-only `objects/info/alternates` plus a planted
# `objects/ /Info/Alternates` reach another project's objects (the #403 escape, review of #741).

def _refused_at(box, ws, scene, path: Path) -> str:
    with pytest.raises(RuntimeError) as refused:
        box.publish_branch(workspace=ws, remote_url=str(scene["forge"]))
    said = str(refused.value)
    assert said.startswith(f"push failed: {path} in the job's repository"), said
    assert "then publish again" in said, said
    assert not _the_forge_has(scene, "sdlc/1")
    return said


def test_a_mixed_case_alternates_under_a_whitespace_directory_is_refused(scene, worktree_box,
                                                                         own_tmp):
    box, ws, objects = worktree_box
    _commit(Path(ws.path), "print('two')\n")
    _, theirs = _a_nested_alternates(scene, objects, info="Info", name="Alternates")
    (objects / "info" / "alternates").write_text(" \n")
    (objects.parent / "refs" / "heads" / "sdlc" / "1").write_text(f"{theirs}\n")

    _refused_at(box, ws, scene, objects / " ")
    assert not _the_forge_holds(scene, theirs)
    assert list(own_tmp.iterdir()) == []


@pytest.mark.parametrize("name", ["Alternates", "HTTP-Alternates", "ALTERNATES"])
def test_a_mixed_case_alternates_below_objects_is_refused(scene, worktree_box, own_tmp, name):
    """Under `objects/pack`, so only the folded name comparison refuses it."""
    box, ws, objects = worktree_box
    _commit(Path(ws.path), "print('two')\n")
    planted, _ = _a_nested_alternates(scene, objects, under="pack", info="Info", name=name)

    said = _refused_at(box, ws, scene, planted)
    assert "alternates file" in said, said


@pytest.mark.parametrize("blank", [" ", "\t", "  "], ids=["space", "tab", "two-spaces"])
def test_a_whitespace_named_directory_under_objects_is_refused(scene, worktree_box, own_tmp,
                                                               blank):
    """Where git would go for a blank line in `objects/info/alternates`, whatever it holds."""
    box, ws, objects = worktree_box
    _commit(Path(ws.path), "print('two')\n")
    (objects / blank).mkdir()

    said = _refused_at(box, ws, scene, objects / blank)
    assert "whitespace" in said, said
    assert list(own_tmp.iterdir()) == []


# ── the helper itself, where the walk masks it──────────────────────────────────────────────────

def test_names_nothing_refuses_a_symlink_to_an_empty_file(tmp_path):
    from beeverforge.adapters.sandbox.host_push import _names_nothing

    empty = tmp_path / "empty"
    empty.write_bytes(b"")
    link = tmp_path / "alternates"
    link.symlink_to(empty)

    assert _names_nothing(link) is False


def test_names_nothing_refuses_what_is_not_a_regular_file():
    """`/dev/null` opens, has size 0 and reads empty: only the regular-file check refuses it."""
    from beeverforge.adapters.sandbox.host_push import _names_nothing

    assert _names_nothing(Path(os.devnull)) is False


def test_names_nothing_refuses_a_fifo_without_waiting_for_a_writer(tmp_path, monkeypatch):
    """A FIFO swapped in at `objects/info/alternates` after the walk is refused at once: the open
    does not block (`O_NONBLOCK`), and the regular-file check refuses it. The flags are recorded
    rather than left to a blocking open, so a mutant without `O_NONBLOCK` fails instead of hanging."""
    from beeverforge.adapters.sandbox.host_push import _names_nothing

    fifo = tmp_path / "alternates"
    os.mkfifo(fifo)
    holder = os.open(fifo, os.O_RDWR)
    opened = []
    real_open = os.open

    def recording_open(path, flags, *args, **kwargs):
        opened.append(flags)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", recording_open)
    try:
        assert _names_nothing(fifo) is False
    finally:
        os.close(holder)
    assert opened and all(flags & os.O_NONBLOCK for flags in opened)


@pytest.mark.parametrize("content", [b"", b" \t\n\r\v\f"], ids=["empty", "whitespace"])
def test_names_nothing_accepts_empty_and_whitespace_only(tmp_path, content):
    from beeverforge.adapters.sandbox.host_push import _names_nothing

    alternates = tmp_path / "alternates"
    alternates.write_bytes(content)

    assert _names_nothing(alternates) is True


@pytest.mark.parametrize("content", [b"\x00\n", " \n".encode()], ids=["nul", "nbsp"])
def test_names_nothing_refuses_bytes_that_are_not_ascii_whitespace(tmp_path, content):
    from beeverforge.adapters.sandbox.host_push import _names_nothing

    alternates = tmp_path / "alternates"
    alternates.write_bytes(content)

    assert _names_nothing(alternates) is False


def test_names_nothing_refuses_a_file_past_the_cap_even_on_a_short_read(tmp_path, monkeypatch):
    """A filesystem may return a short read for a regular file (some FUSE or bind mounts): a file
    past the cap whose first chunk is whitespace and whose rest names a path is refused on its
    `fstat` size, not only on what one read returned (#741)."""
    from beeverforge.adapters.sandbox import host_push

    alternates = tmp_path / "alternates"
    alternates.write_bytes(b" " * host_push._MOST_ALTERNATES + b"\n/elsewhere/objects\n")
    real_read = os.read

    def short_read(fd, size):
        return real_read(fd, min(size, 16))

    monkeypatch.setattr(os, "read", short_read)

    assert host_push._names_nothing(alternates) is False


def test_names_nothing_refuses_a_file_that_grew_past_the_cap_after_its_fstat(tmp_path,
                                                                             monkeypatch):
    """A file that `fstat` saw small but that grew before the read is held to the cap on what is
    read: the `fstat` here reports it empty, and the read still finds more than the cap (#741)."""
    from beeverforge.adapters.sandbox import host_push

    alternates = tmp_path / "alternates"
    alternates.write_bytes(b" " * (host_push._MOST_ALTERNATES + 1))
    real_fstat = os.fstat

    def stale_fstat(fd):
        held = list(real_fstat(fd))
        held[6] = 0  # st_size, as it was before the file grew
        return os.stat_result(held)

    monkeypatch.setattr(os, "fstat", stale_fstat)

    assert host_push._names_nothing(alternates) is False
