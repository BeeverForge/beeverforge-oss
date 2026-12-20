"""Who git runs as for a path, and how a call is made to run as that user.

THE WORKER AND THE PANEL RUN AS ROOT ON THE COMPOSE STACK, and a local-forge project's repository
belongs to a person. Git refuses root there ("detected dubious ownership", exit 128). Trusting the
repository (`safe.directory`) makes the calls pass and leaves root's files in it: measured in the
worker image (git 2.47.3, a repository of uid 1000), 14 to 17 entries of 57 were root's after a
clone, a push and a merge, the person could not edit a merged file, delete the job's branch or run
`git gc`, and a hook of theirs ran as root. Run as the owner, git has nothing to refuse: 0 entries
were root's, and all of that worked.

So, when the process is root and another user owns the repository, the git that reads or writes
inside it runs as that user, with the git directory's group, and is refused where that is root's.
Not root, or root's own repository: every call is what it was.

TWO FORMS, BECAUSE GIT IS STARTED TWO WAYS. `running_as_owner` is for a git this process starts.
`upload_pack` and `receive_pack` are for the side git starts itself, in the repository a clone, a
fetch or a push names: root's side stays root's, and only the served side switches. `run_git` is
the first form with the call made, and `read_as_owner` a read through it that says why it came
back empty (#733).

THE ENVIRONMENT IS A SHORT LIST, NEVER THE WORKER'S. The repository's hooks and filters run in
that process, and the worker's environment holds credentials. `HOME` is an empty directory of the
call's own, so root's configuration is not read.

WHAT IS LEFT TO GIT. A path that is no repository, or whose ownership cannot be read, is not
switched: git run as root answers for it as it always did, and still refuses a repository it finds
by walking up. The common directory of a linked worktree is not looked at either.
"""

from __future__ import annotations

import os
import shlex
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote

from beeverforge import gitpin

#: How long the one attempt to enter a directory as the owner may take.
_ENTER_TIMEOUT = 60
#: The most of a `.git` file that is read: it is one line naming a path.
_GITDIR_MOST = 8192


class Owner(NamedTuple):
    """The user git runs as, and the group: the git directory's, never root's."""

    uid: int
    gid: int


class Refused(RuntimeError):
    """A repository that cannot be reached as its owner, or that git refused its owner.

    `reason` opens with fixed words and the uids, before any path, so what is cut off a long
    message is never the cause. `remedy` is empty where the cause was not identified. `detail` is
    what was being done. A `RuntimeError`, so a caller that reported git's failure reports this."""

    def __init__(self, reason: str, remedy: str = "", detail: str = "") -> None:
        super().__init__(" — ".join(part for part in (reason, remedy, detail) if part))
        self.reason, self.remedy, self.detail = reason, remedy, detail

    def __reduce__(self):
        return (Refused, (self.reason, self.remedy, self.detail))


# ── who ─────────────────────────────────────────────────────────────────────────────────────────

def owner_of(path: object) -> Owner | None:
    """Who git runs as in the repository at `path`, or None for "as today". Raises `Refused` when
    its work tree and git directory have two owners, its git directory's group is root's, or its
    owner cannot enter it."""
    if os.geteuid() != 0 or not path:
        return None
    try:
        found = _repository_at(str(path))
        if found is None:
            return None
        tree, git_dir = found
        of_tree, of_git = Owner(*_ownership(tree)), Owner(*_ownership(git_dir))
    except OSError:
        return None
    if of_tree.uid != of_git.uid:
        raise _two_owners(tree, git_dir, of_tree, of_git)
    if of_git.uid == 0:
        return None
    if of_git.gid == 0:
        raise _roots_group(git_dir, of_tree)
    _refuse_where_shut(of_git, tree, git_dir)
    return of_git


def is_switched(path: object) -> bool:
    """Whether git in the repository at `path` runs as its owner, or is refused."""
    try:
        return owner_of(path) is not None
    except Refused:
        return True


def is_repository(path: object) -> bool:
    """Whether `path` is a repository's top, by the rule `owner_of` uses (a `.git` directory or
    file, or a bare repository), whose git directory git itself would recognise: a `HEAD`, and
    `objects/` and `refs/` or the `commondir` of a linked worktree. A `.git` holding only a `HEAD`
    is what git calls no repository. A path that cannot be read is none (#732)."""
    try:
        found = _repository_at(str(path)) if path else None
        if found is None:
            return False
        git_dir = found[1]
        return (git_dir / "HEAD").is_file() and ((git_dir / "commondir").is_file() or (
            (git_dir / "objects").is_dir() and (git_dir / "refs").is_dir()))
    except OSError:
        return False


def _repository_at(path: str) -> tuple[Path, Path] | None:
    """The resolved work tree and git directory of `path`, or None when it is no repository's top.
    A bare repository is its own git directory."""
    tree = Path(os.path.realpath(path))
    dot = tree / ".git"
    if dot.is_dir():
        return tree, Path(os.path.realpath(dot))
    if dot.is_file():
        named = _gitdir_named(dot)
        return (tree, Path(os.path.realpath(tree / named))) if named else None
    if (tree / "HEAD").is_file() and (tree / "objects").is_dir():
        return tree, tree
    return None


def _gitdir_named(dot: Path) -> str:
    with open(dot, encoding="utf-8", errors="surrogateescape") as fh:
        text = fh.read(_GITDIR_MOST)
    prefix = "gitdir: "
    return text.removeprefix(prefix).rstrip("\r\n") if text.startswith(prefix) else ""


def _ownership(path: Path) -> tuple[int, int]:
    st = os.stat(path)
    return st.st_uid, st.st_gid


def _two_owners(tree: Path, git_dir: Path, of_tree: Owner, of_git: Owner) -> Refused:
    """The command names the owner that is not root, and the path the other one has: both paths,
    where the git directory that is kept has root's group."""
    keep, change = (of_tree, git_dir) if of_tree.uid else (of_git, tree)
    group, whose = _a_group(keep)
    paths = shlex.join(map(str, dict.fromkeys((change, change if keep.gid else git_dir))))
    return Refused(
        f"the repository has two owners: work tree uid {of_tree.uid}, git directory uid "
        f"{of_git.uid}",
        f"give both one owner (`chown -R {keep.uid}:{group} {paths}`): the "
        f"work tree is {tree} (uid {of_tree.uid}) and the git directory is {git_dir} (uid "
        f"{of_git.uid}){whose}")


def _roots_group(git_dir: Path, of_tree: Owner) -> Refused:
    group, whose = _a_group(of_tree)
    return Refused(
        f"the repository's owner is uid {of_tree.uid}, and its git directory has group 0, root's",
        "git and the repository's hooks would run with that group: give the git directory another "
        f"(`chgrp -R {group} {shlex.quote(str(git_dir))}`){whose}")


def _a_group(owner: Owner) -> tuple[str, str]:
    """The group a remedy names, never root's and never invented, and what it says of it."""
    if owner.gid:
        return str(owner.gid), ""
    return "<group>", (f"; `<group>` is a group of uid {owner.uid}'s, not root's, for example what "
                       "`id -g` prints for that user")


# ── whether the owner can get there ─────────────────────────────────────────────────────────────

def _refuse_where_shut(owner: Owner, *ends: Path) -> None:
    on_the_way = dict.fromkeys(d for end in ends for d in (*reversed(end.parents), end))
    for directory in on_the_way:
        if not _can_enter(owner, directory):
            raise Refused(
                f"the repository's owner, uid {owner.uid}, cannot enter {directory}",
                f"let that user enter it (`chmod o+x {shlex.quote(str(directory))}`), or move the "
                "repository")


def _can_enter(owner: Owner, directory: Path) -> bool:
    """The mode bits, and only where they deny, one attempt as that user: an access list opens a
    directory the bits do not."""
    return _bits_let_in(owner, directory) or _tried_and_entered(owner, directory)


def _bits_let_in(owner: Owner, directory: Path) -> bool:
    try:
        st = os.stat(directory)
    except OSError:
        return False
    if st.st_uid == owner.uid:
        return bool(st.st_mode & stat.S_IXUSR)
    if st.st_gid == owner.gid:
        return bool(st.st_mode & stat.S_IXGRP)
    return bool(st.st_mode & stat.S_IXOTH)


def _tried_and_entered(owner: Owner, directory: Path) -> bool:
    """A COMMAND RUN AS THE USER, never `cwd=`: the process changes directory before it changes
    user, so `cwd=` would be tried as root. An attempt that could not be made, or did not end,
    denies nothing; what git says next stands."""
    try:
        tried = subprocess.run(["test", "-x", str(directory)], capture_output=True, check=False,
                               timeout=_ENTER_TIMEOUT, **_as(owner, _kept_from_the_worker()))
    except (OSError, subprocess.TimeoutExpired):
        return True
    return tried.returncode == 0


# ── how ─────────────────────────────────────────────────────────────────────────────────────────

@contextmanager
def running_as_owner(path: str, *,
                     extra_env: Mapping[str, str] | None = None) -> Iterator[tuple[str, dict]]:
    """For a git this process starts in the repository at `path`: what to hand `-C`, and the
    process arguments. `path` itself and none, where there is no switch.

    `extra_env` is set on the child, over the environment it would have had: a caller that must
    turn one git behaviour off whatever the worker's own environment says. An `OSError` while it
    starts is refused in its own words. A timeout stays a timeout."""
    owner = owner_of(path)
    if owner is None:
        yield path, ({"env": {**os.environ, **extra_env}} if extra_env else {})
        return
    with _an_empty_home(owner) as home, _said_as_a_refusal(owner):
        env = _environment(home)
        if extra_env:
            env.update(extra_env)
        yield os.path.realpath(path), _as(owner, env)


def run_git(path: object, args: Sequence[str], *, options: Sequence[str] = (), timeout: float,
            input: str | bytes | None = None, text: bool = True,
            extra_env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess:
    """`git [options] -C <path> args`, started in the repository at `path` as its owner (#733):
    its streams captured, never raising for git's exit code. Where there is no switch it is the
    call it always was, from this process's directory and with its environment — plus `extra_env`
    when given. Raises `Refused` as `running_as_owner` does, so that each caller says it its own
    way."""
    with running_as_owner(str(path), extra_env=extra_env) as (at, how):
        return subprocess.run(["git", *options, "-C", at, *args], capture_output=True, text=text,
                              input=input, timeout=timeout, check=False, **how)


def read_as_owner(path: object, args: Sequence[str], *, options: Sequence[str] = (),
                  timeout: float, unstarted: bool = False) -> tuple[str, str]:
    """`(what git printed, why it is empty)` for a read whose empty answer is survivable: a stamp,
    a date, a set. `why` is the refusal, or git's failure inside a repository with a remedy, and
    `""` where nothing was to be said: the read answered, `path` is no repository, its branch has
    no commit yet, or git is not installed (#733). A git that did not answer in a repository is
    said too, and with `unstarted` so is a git that could not be started at all."""
    try:
        done = run_git(path, args, options=options, timeout=timeout)
    except Refused as exc:
        return "", str(exc)
    except subprocess.TimeoutExpired:
        return "", timed_out(path, args, timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return "", (not_started(exc) if unstarted else "")
    if done.returncode == 0:
        return done.stdout or "", ""
    return "", failed_read(path, args, done)


def not_started(exc: BaseException) -> str:
    """Why a git that could not be started answered nothing, with the remedy (#733)."""
    return (f"git could not be started ({exc}) — install git on this machine, or put it on "
            f"the PATH of the process that reads the repository")


def failed_read(path: object, args: Sequence[str], done: subprocess.CompletedProcess) -> str:
    """Why a git that failed in the repository at `path` answered nothing, in git's own words and
    with the remedy; `""` when `path` is no repository, or its branch has no commit yet: there
    an empty answer is the truth."""
    if not is_repository(path):
        return ""
    said = done.stderr.decode(errors="replace") if isinstance(done.stderr, bytes) else done.stderr
    if _no_commits_yet(path, said or ""):
        return ""
    words = " ".join((said or "").split()) or f"it exited {done.returncode} and said nothing"
    return (f"git could not read {path} (`git {shlex.join(args)}` exited {done.returncode}: "
            f"{words}) — mend what git names, as the repository's owner (`git -C "
            f"{shlex.quote(str(path))} status` shows it)")


#: What git says when a read names HEAD on a branch with no commit yet (#733): `rev-parse HEAD`,
#: `log -1` and their kin. Words alone never decide it; `_no_commits_yet` asks git too.
_UNBORN_WORDS = ("does not have any commits yet", "unknown revision",
                 "ambiguous argument 'HEAD'")


def _no_commits_yet(path: object, said: str) -> bool:
    """Whether a read failed only because the branch HEAD names has no commit yet, as after a
    fresh `git init` (#733): git said so in its words, and HEAD resolves to nothing (`rev-parse
    --verify -q HEAD` exits 1, which only a branch with no commit makes it do: a detached HEAD
    names its object itself). A HEAD that resolves, or a probe that fails otherwise, is a fault."""
    if not any(words in said for words in _UNBORN_WORDS):
        return False
    try:
        probe = run_git(path, ["rev-parse", "--verify", "-q", "HEAD"], options=gitpin.HOOKLESS,
                        timeout=10)
    except (Refused, OSError, subprocess.SubprocessError):
        return False
    return probe.returncode == 1


def timed_out(path: object, args: Sequence[str], timeout: float) -> str:
    """Why a git that did not answer in the repository at `path` answered nothing, with the
    remedy; `""` when `path` is no repository, as `failed_read` (#733)."""
    if not is_repository(path):
        return ""
    return (f"git could not read {path} (`git {shlex.join(args)}` did not answer within "
            f"{timeout:g}s) — find what holds it (a `.lock` file under its `.git`, a slow or "
            f"hung filesystem), as the repository's owner (`git -C {shlex.quote(str(path))} "
            f"status` shows it), and run again")


#: What each remote-reaching subcommand asks of the repository it names: the side git starts there.
_SERVES = {"clone": "upload-pack", "fetch": "upload-pack", "ls-remote": "upload-pack",
           "pull": "upload-pack", "push": "receive-pack"}


@contextmanager
def serving(args: Sequence[str], target: object = "") -> Iterator[list[str]]:
    """`args` of a git call a caller builds whole, with the side that serves its target named in
    them: the word after `--`, for a clone, a fetch, an ls-remote, a pull or a push, set before
    that `--`. Unchanged for another subcommand, a call with no `--`, a target that is no local
    path, or a side the call names itself (#893). `target` is the repository where the call names
    it by a remote's name (`origin`), as the pipeline's push does. Raises `Refused` as
    `upload_pack` does."""
    words = list(args)
    side = _SERVES.get(gitpin.subcommand(words) or "")
    if (side is None or "--" not in words
            or any(w.startswith(("--upload-pack", "--receive-pack")) for w in words)):
        yield words
        return
    at = words.index("--")
    target = target or (words[at + 1] if at + 1 < len(words) else "")
    with (upload_pack if side == "upload-pack" else receive_pack)(target) as option:
        yield [*words[:at], *option, *words[at:]]


def served_command(option: Sequence[str]) -> str:
    """The command an `upload_pack` option names, for `remote.<name>.uploadpack`; `""` for
    none. Never written to a configuration file: it names a home that is gone after the call."""
    return option[0].partition("=")[2] if option else ""


def upload_pack(target: object) -> AbstractContextManager[list[str]]:
    """The option of a clone, a fetch or an ls-remote that reads `target`: none, or the one word
    that makes the side serving it run as the repository's owner."""
    return _served(target, "upload-pack", GIT_PROTOCOL="version=2")


def receive_pack(target: object) -> AbstractContextManager[list[str]]:
    """The same for a push that writes `target`."""
    return _served(target, "receive-pack")


@contextmanager
def _served(target: object, side: str, **more: str) -> Iterator[list[str]]:
    """GIT STARTS THIS SIDE, with the environment of the git that starts it: for the push's forge
    door, the worker's whole environment. So `env -i` empties it and sets the short list, then
    `setpriv` changes the user. Git hands the command to a shell, so every word is quoted."""
    owner = owner_of(_local_path(target))
    if owner is None:
        yield []
        return
    if not _setpriv():
        raise Refused(
            f"git cannot run as the repository's owner, uid {owner.uid}: `setpriv` is missing",
            "the worker image must hold util-linux's `setpriv`; the image this version publishes "
            "does")
    with _an_empty_home(owner) as home:
        names = {**_environment(home), **more}
        command = shlex.join(["env", "-i", *(f"{name}={value}" for name, value in names.items()),
                              "setpriv", "--reuid", str(owner.uid), "--regid", str(owner.gid),
                              "--clear-groups", f"git-{side}"])
        yield [f"--{side}={command}"]


def hand_to_the_owner_of(path: str, directory: str) -> None:
    """Give `directory`, this process's own, to whoever git runs as at `path`. Left as it is when
    that is refused: the git call that follows says why."""
    try:
        owner = owner_of(path)
        if owner is not None:
            _chown(directory, *owner)
    except (Refused, OSError):
        return


def _local_path(target: object) -> str:
    """The path `target` names on this machine, or `""`. Absolute paths and `file://` URLs only: a
    remote's name is not a path, and a relative one is read from wherever git stands."""
    text = str(target or "")
    if text.startswith("file://"):
        text = unquote(text.removeprefix("file://"))
    return text if text.startswith("/") else ""


def _setpriv() -> str | None:
    return shutil.which("setpriv")


def _chown(path: str, uid: int, gid: int) -> None:
    os.chown(path, uid, gid)


def _as(owner: Owner, env: dict[str, str]) -> dict:
    """The process arguments that start a command as `owner`. From `/`, because the worker's own
    directory may be one the owner cannot enter."""
    return {"user": owner.uid, "group": owner.gid, "extra_groups": [], "cwd": "/", "env": env}


def _kept_from_the_worker() -> dict[str, str]:
    """All that crosses from the worker's environment: where programs are, and the locale."""
    return {"PATH": os.environ.get("PATH") or os.defpath,
            **{name: value for name, value in os.environ.items()
               if name in ("LANG", "LANGUAGE") or name.startswith("LC_")}}


def _environment(home: str) -> dict[str, str]:
    """One list for every switched git. No configuration but the repository's own is read."""
    return {**_kept_from_the_worker(), "HOME": home, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0"}


@contextmanager
def _an_empty_home(owner: Owner) -> Iterator[str]:
    """An empty directory of the call's own, the owner's alone, gone when the call ends."""
    with _said_as_a_refusal(owner):
        home = tempfile.mkdtemp(prefix="beeverforge-git-home-")
    try:
        with _said_as_a_refusal(owner):
            _chown(home, *owner)
        yield home
    finally:
        shutil.rmtree(home, ignore_errors=True)


@contextmanager
def _said_as_a_refusal(owner: Owner) -> Iterator[None]:
    try:
        yield
    except OSError as exc:
        raise Refused("git could not be started as the repository's owner, uid "
                      f"{owner.uid}: {exc}") from exc
