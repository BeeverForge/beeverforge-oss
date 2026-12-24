"""Who has which branch out: `git worktree list --porcelain`, read once, for every caller.

ONE PARSER. The local forge reads it to know whether a merge may write a person's tree (#142,
#622), and the worktree box reads it to know whether the card's branch is out somewhere else
before it asks git to check it out (#623). Two copies of a parser drift, and this one encodes a
measured format.

THE PLAIN PORCELAIN, NEVER `-z`: `git worktree list --porcelain -z` does not exist on git 2.34.1
(`error: unknown switch 'z'`, exit 129, ubuntu:22.04), the oldest git a deployment meets in
practice. The plain porcelain is the same on 2.34.1 and 2.43.0: one block per working tree, blank
line between blocks, `worktree <path>` first, then `HEAD <sha>`, then `branch refs/heads/<b>` or
`detached` (or `bare` alone), and optionally `locked [reason]` and `prunable [reason]`. The FIRST
block is the repository's main working tree. A path with a space or a non-ASCII character is
printed as is, unquoted (git 2.43.0, measured 2026-10-17); the line is read to its end, never
split on spaces.

PORCELAIN, NOT GIT'S SENTENCES: what git says when it refuses a held branch changes with its
version (2.34.1 "is already checked out at", 2.43.0 "is already used by worktree at") and with the
locale, and the porcelain does not.

AND WHICH WORKTREE IS A RUNNING JOB'S (#747). The worktree box writes `JOB_MARKER` into the admin
directory of the one worktree it adds (`mark_as_job`), and the repository cache reads the marks
(`live_job_marks`, the filesystem only) before it swaps a served checkout a job may stand on. Git
deletes the marker with the admin directory on `worktree remove` and `prune`.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from beeverforge import gitpin
from beeverforge.adapters.sandbox.timeouts import job_marker_max_age


@dataclass(frozen=True)
class WorkingTree:
    """One block of the porcelain.

    `branch` is the short name (`beeverforge/28`), or `""` for a detached HEAD or a bare
    repository. `main` is the repository's own working tree (the first block), which git cannot
    remove. `locked` was set by `git worktree lock`, or by a `git worktree add` still running or
    interrupted, which writes `locked` before its checkout and removes it after (#746); `git
    worktree remove` refuses either.

    NO `prunable` FIELD: git's word for a tree whose directory is gone is absent from a LOCKED one
    (listed `locked` only, 2.34.1 and 2.43.0), so whether a directory is there is asked of the
    filesystem, which answers both."""

    path: str
    branch: str
    main: bool
    locked: bool


def parse(porcelain: str) -> list[WorkingTree]:
    """Every working tree in `git worktree list --porcelain`'s output, main first."""
    trees: list[WorkingTree] = []
    path, branch, locked = "", "", False

    def close() -> None:
        if path:
            trees.append(WorkingTree(path=path, branch=branch, main=not trees, locked=locked))

    for line in (porcelain or "").splitlines():
        if line.startswith("worktree "):
            close()
            path, branch, locked = line[len("worktree "):], "", False
        elif line.startswith("branch refs/heads/"):
            branch = line[len("branch refs/heads/"):]
        elif line == "locked" or line.startswith("locked "):
            locked = True
    close()
    return trees


def holder(porcelain: str, branch: str) -> WorkingTree | None:
    """The first working tree that has `branch` checked out, or `None` when none has.

    `None` here means the porcelain was read and nobody holds it. A caller whose read FAILED must
    not call this with an empty string and conclude the same (engineering lessons §2)."""
    return holder_of(parse(porcelain), branch)


def holder_of(trees: list[WorkingTree], branch: str) -> WorkingTree | None:
    """`holder`, over working trees already parsed."""
    return next((t for t in trees if branch and t.branch == branch), None)


# ── a job's worktree, marked where git cleans up (#747) ─────────────────────────────────────────

#: The file the worktree box writes into the admin directory of the worktree it adds, and the
#: repository cache reads before it swaps a served tree. One name, one writer, one reader.
JOB_MARKER = "beeverforge-job"

#: How long a marker holds. A job killed without `cleanup` leaves its directory, and git prunes no
#: tree whose directory is still there, so a marker that held for ever would freeze its key's
#: served tree for good. It is derived from the configured ceiling (#94): a day, or the longest job
#: the timeouts let run (`sandbox.timeouts.ACTIVITY_CEILING`, which follows
#: `BEEVERFORGE_AGENT_TIMEOUT`) plus a margin, whichever is larger. With the defaults that is
#: 38 h (the ceiling is 37 h with five repairs), and a crash costs that long of a stale cache, not a
#: stale cache for ever.
JOB_MARKER_MAX_AGE = job_marker_max_age()

#: A PRODUCT TURN'S HOLD, ONE MARKER PER TURN (#92). Two turns of one product share the views'
#: worktrees, so a single marker would be removed by the first turn to end while the other still
#: stands on the tree: each turn writes `<JOB_MARKER>.turn-<holder>` and removes only its own, and
#: the tree is held while any marker is live.
TURN_MARKER_PREFIX = f"{JOB_MARKER}.turn-"

#: How long a turn's marker holds when nothing removes it — a caller that composed a view and never
#: released it. Twice `product.stop.TURN_SECONDS` (15 min, the longest a product turn runs; the
#: engine's own limit on one is under this too), so no running turn loses its hold, and a forgotten
#: one costs its source half an hour of a stale cache, not the day a job's marker lasts.
TURN_MARKER_MAX_AGE = 30 * 60


def _marker_name(holder: str) -> str:
    """The job's own marker, or a turn's (`holder` names the turn; letters, digits, `-`, `_`)."""
    if not holder:
        return JOB_MARKER
    if not all(c.isalnum() or c in "-_" for c in holder):
        raise ValueError(f"a holder names a file: {holder!r} is not one")
    return TURN_MARKER_PREFIX + holder


@dataclass(frozen=True)
class JobMark:
    """One marked worktree that is still on disk: its path, the admin directory's `gitdir` file
    resolved (symlinks followed) without the trailing `/.git`, and its marker's age in seconds."""

    worktree: str
    age: float


@dataclass(frozen=True)
class JobMarks:
    """The marked worktrees of one repository that are still on disk. `live` hold its tree;
    `stale` are older than `JOB_MARKER_MAX_AGE` and were passed over, for the caller to say so."""

    live: list[JobMark]
    stale: list[JobMark]


def _admin_directory(worktree: Path) -> subprocess.CompletedProcess:
    """What `git -C <worktree> rev-parse --absolute-git-dir` says; `OSError` when git hangs."""
    try:
        return subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(worktree),
                               "rev-parse", "--absolute-git-dir"],
                              capture_output=True, text=True, timeout=60, check=False)
    except subprocess.SubprocessError as exc:
        # a hung git raises `TimeoutExpired`, not `OSError`: the caller catches only the latter
        raise OSError(f"git did not name the admin directory of {worktree}: {exc}") from exc


def mark_as_job(worktree: Path, *, holder: str = "") -> None:
    """Write `JOB_MARKER` into the admin directory of the linked worktree at `worktree` — or, for
    a product turn, that turn's own marker (`holder`, #92).

    THE WORKTREE'S OWN ADMIN DIRECTORY, asked of git: `git -C <wt> rev-parse --absolute-git-dir`
    answers `<repo>/.git/worktrees/<name>` for a linked worktree (git 2.43.0 and 2.34.1, measured
    2026-10-19; the option exists since 2.13). Git deletes that directory, foreign files included,
    on `git worktree remove` and on `git worktree prune` once the worktree's directory is gone,
    so nothing has to remember to delete the marker.

    The content is for a person reading the directory: the worktree and the UTC time it was
    written. The age the cache reads is the file's mtime. Raises `OSError` when git cannot answer
    or the file cannot be written; the caller says so."""
    done = _admin_directory(worktree)
    admin = (done.stdout or "").strip()
    if done.returncode != 0 or not admin:
        raise OSError(f"git could not name the admin directory of {worktree} "
                      f"(exit {done.returncode}): {(done.stderr or '').strip()[:200]}")
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (Path(admin) / _marker_name(holder)).write_text(f"{worktree}\n{stamp}\n", encoding="utf-8")


def unmark_as_job(worktree: Path, *, holder: str = "") -> None:
    """Remove `JOB_MARKER` — or `holder`'s own turn marker, and only that one (#92) — from the
    admin directory of the linked worktree at `worktree`.

    The admin directory is asked of git the way `mark_as_job` asks it. A marker already gone is not
    an error, nor is a worktree git no longer knows (its admin directory went with it, marker
    included). Raises `OSError` when git hangs or the file cannot be removed; the caller says so."""
    done = _admin_directory(worktree)
    admin = (done.stdout or "").strip()
    if done.returncode != 0 or not admin:
        return      # git does not know this worktree any more, and took its admin directory along
    (Path(admin) / _marker_name(holder)).unlink(missing_ok=True)


def _youngest_marker(admin: Path, now: float) -> tuple[float, bool] | None:
    """`(age, live)` of the youngest marker in one admin directory — the job's, or any turn's
    (#92) — or None when it holds none. `live` when ANY marker is younger than its own limit: a
    job's lasts `JOB_MARKER_MAX_AGE`, a turn's `TURN_MARKER_MAX_AGE`. Raises `OSError` when the
    directory cannot be read."""
    found: list[tuple[float, bool]] = []
    with os.scandir(admin) as entries:
        for entry in entries:
            if entry.name == JOB_MARKER:
                limit = JOB_MARKER_MAX_AGE
            elif entry.name.startswith(TURN_MARKER_PREFIX):
                limit = TURN_MARKER_MAX_AGE
            else:
                continue
            try:
                age = max(0.0, now - entry.stat(follow_symlinks=False).st_mtime)
            except FileNotFoundError:
                continue    # its turn removed it while this looked
            found.append((age, age < limit))
    if not found:
        return None
    return min(age for age, _ in found), any(live for _, live in found)


def carries_job_marker(admin: Path) -> bool:
    """True when the admin directory `admin` holds the job's own marker (`JOB_MARKER`, #631),
    whatever its age: a tree the box added and left is still the box's. A turn's marker (#92) is
    not the job's. Read from the filesystem alone. A directory that cannot be listed is False:
    "could not see" is never taken as the platform's."""
    try:
        with os.scandir(admin) as entries:
            return any(entry.name == JOB_MARKER for entry in entries)
    except OSError:
        return False


def live_job_marks(repo: Path, *, now: float | None = None) -> JobMarks | None:
    """The marked worktrees of the repository at `repo` whose directories are still on disk, read
    from the filesystem alone — no git process, so asking costs no more than a directory listing.

    A MARK HOLDS ONLY WHILE ITS WORKTREE STANDS. Each `<repo>/.git/worktrees/<name>/` carries a
    `gitdir` file naming the worktree's `<wt>/.git` as git wrote it (absolute on git 2.34.1 and
    2.43.0; relative to the REAL admin directory when git 2.48+ writes it under
    `worktree.useRelativePaths`). It is never normalised as text (#115): with the cache root a
    symlink deeper than its target, `normpath` applied the `..` to the symlink's spelling and
    named a directory that does not exist. The path is asked of the filesystem as written, so the
    kernel follows the symlink first, and the worktree is named from its resolved path. A marked
    admin directory whose `<wt>/.git` is gone — a job's directory deleted without `prune` — holds
    nothing. A marker older than `JOB_MARKER_MAX_AGE` is `stale`: listed, not live.

    `None` WHEN `.git/worktrees` EXISTS AND CANNOT BE READ, or a marked admin directory cannot be
    (engineering lessons §2): "could not see" is never "there is nothing", and the caller holds
    on `None`. A repository with no `.git/worktrees` has no marks: `JobMarks([], [])`."""
    admin_root = Path(repo) / ".git" / "worktrees"
    now = time.time() if now is None else now
    live: list[JobMark] = []
    stale: list[JobMark] = []
    try:
        try:
            with os.scandir(admin_root) as entries:
                admins = [Path(e.path) for e in entries if e.is_dir(follow_symlinks=False)]
        except (FileNotFoundError, NotADirectoryError):
            return JobMarks([], [])     # no worktree was ever added here, or `.git` is a file
        for admin in admins:
            youngest = _youngest_marker(admin, now)
            if youngest is None:
                continue
            age, live_one = youngest
            try:
                gitdir = (admin / "gitdir").read_text(encoding="utf-8").strip()
            except FileNotFoundError:
                continue    # git is midway through removing it: nothing stands on the tree
            where = admin / gitdir  # the kernel follows a symlink before it applies `..` (#115)
            if not where.exists():
                continue
            mark = JobMark(worktree=str(where.resolve().parent), age=age)
            (live if live_one else stale).append(mark)
    except OSError:
        return None
    return JobMarks(live, stale)
