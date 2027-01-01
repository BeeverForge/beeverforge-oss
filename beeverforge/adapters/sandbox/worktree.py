"""WorktreeSandbox — lightweight local/test sandbox via `git worktree`.

Isolates the code state only (no CPU/mem/network/secret isolation). Use it for fast
orchestrator tests and local debugging without Docker; real jobs run in
ContainerSandbox. Same Protocol, so the orchestrator is identical against both.

IT WORKS IN THE PERSON'S REPOSITORY, SO IT NEVER REMOVES, PRUNES OR FORCES A WORKTREE IT DID NOT
CREATE (#623). Its own is exactly `root / <repository key> / <branch>` (#79), compared resolved.
A card's branch out in any other working tree (a review tree, or the person's own checkout) is
refused before anything is written, with `BranchHeldElsewhere`, read from `git worktree list
--porcelain` and not from git's sentence, which changes with git's version and the locale.

ITS OWN INCLUDES WHAT A RE-RUN FINDS LEFT OF IT (#746): its tree that git has forgotten is
recognised by the `.git` file naming this repository, its own `worktree add` that was interrupted
by git's lock bytes and the box's own mark, and both are removed; anything else at its path is
refused by name, and left as it is.

IT MARKS THE ONE WORKTREE IT ADDS AS A RUNNING JOB'S, AND NEVER ANOTHER (#747). On a project
registered by clone URL the repository is the cache's served checkout, which a sync would swap
out from under the job; the marker in that worktree's own admin directory is what holds the swap,
and git removes it with the worktree.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

from beeverforge import gitpin
from beeverforge.adapters import gitworktrees
from beeverforge.adapters.credential import foundry, package_feeds
from beeverforge.adapters.sandbox.base import (
    BranchHeldElsewhere,
    OutputBuffer,
    SandboxAdapter,
    Workspace,
    run_and_stream,
)
from beeverforge.adapters.sandbox.host_fetch import (
    bring_a_branch_in,
    bring_the_workspace_to,
    rebase_in_the_hosts_own_repository,
    said_of_the_rebase,
)
from beeverforge.adapters.sandbox.host_push import (
    keep_the_remote_tip,
    push_from_the_hosts_own_repository,
)
from beeverforge.adapters.sandbox.setup_credential import (
    Handed,
    SetupCredential,
    left_on_this_machine,
    refused_here,
)
from beeverforge.adapters.sandbox.stopping import Started, Stop, adopted, own_group
from beeverforge.util.filelock import Waited

log = logging.getLogger("beeverforge.sandbox.worktree")

#: Where `stage_input` writes, under this box's worktree root — NEVER inside a workspace, because
#: the job's own `git add -A` would commit it into the ticket's pull request.
_INPUT_DIRNAME = ".inputs"

#: What git says when the remote ANSWERED and holds no such branch — the one failure that
#: legitimately degrades a resume to a fresh start. Every other failure (no credential, no
#: network, no such host) means we could not ask, and "could not ask" is never "it is not there".
_NO_SUCH_REF = ("couldn't find remote ref", "could not find remote ref")

#: How long a worktree add on a served cache checkout waits for a sync of the same key, as the
#: cache's own `_LOCK_WAIT_SECONDS`: a sync holds the key for a fetch, a copy and two renames.
_CACHE_LOCK_WAIT_SECONDS = 30 * 60


def _remote_has_no_such_branch(fetch_output: str) -> bool:
    return any(marker in (fetch_output or "").lower() for marker in _NO_SUCH_REF)


def rules_at_fork(repo_path: Path, base_branch: str, branch: str) -> str | None:
    """The commit `branch` left `base_branch` at, or None when git cannot say (#5).

    A LOCAL-FORGE RESUME IN A NEW PROCESS PINS THE RULES HERE: the box records no `base_commit`
    for a local forge, and `base_branch` can have moved since the job started (another card
    merged). Where the job's branch forked from the base is the commit it started from, so a fresh
    `Workspace` reads the same rules the first process did rather than `main`'s new tip."""
    rc, out = _run(["git", "-C", str(repo_path), "merge-base", base_branch, branch])
    return (out.strip() or None) if rc == 0 else None


def _is_this_repo(remote_url: str | None, repo_path) -> bool:
    """Whether the 'remote' is the repository we are already standing in (ADR-0049 D3).

    A PATH, NEVER A URL, is the only thing that can be: `https://…` and `git@…` name somewhere
    else by construction. Resolved on both sides, because the registry may hold a relative or
    symlinked path and git answers with the real one."""
    where = (remote_url or "").strip()
    if not where or "://" in where or where.startswith("git@"):
        return False
    try:
        return Path(where).resolve() == Path(repo_path).resolve()
    except OSError:
        return str(where) == str(repo_path)


def _resolves(repo_path, rev: str) -> bool:
    """Whether `rev` names a commit in `repo_path` — a branch, a remote-tracking ref, anything."""
    rc, _ = _run(["git", "-C", str(repo_path), "rev-parse", "--verify", "--quiet",
                  f"{rev}^{{commit}}"])
    return rc == 0


def no_such_base(base_branch: str, where: str) -> str:
    """The refusal for a base nobody holds (#354) — one sentence for both boxes."""
    return (f"{where} has no branch {base_branch!r}, which this job was asked to start from (the "
            f"card's `base_branch`, or the manifest's) — it does not start from another base "
            f"instead. Push that branch, or name a base {where} has.")


#: What `path_taken` can say is at the box's path, and what each is called in the sentence.
_TAKEN_BY = ("tree", "forgotten", "repository", "file", "symlink", "directory")


def path_taken(branch: str, path: str, *, repo: str, what: str, owner: str = "",
               locked: bool = False) -> str:
    """The refusal for the box's path taken by something not provably this repository's (#746):
    one sentence naming the card's branch, the path, what is there and whose, that it was left as
    it is, and the command that moves it, then resume.

    BUILT FROM WHAT THE BOX READ AT THE PATH, NEVER FROM GIT'S `already exists`, which names no
    owner and no remedy. English, like every hold note: notes are classified and hashed. Every
    path in a command is shell-quoted, so a root with a space pastes whole.

    `what`: `tree`, a working tree that the repository at `owner` lists there (moved with `git -C
    <owner> worktree move`, which keeps its registration; `locked` puts the unlock first, since
    `move` refuses a locked tree); `forgotten`, one that repository no longer lists (`worktree
    move` answers rc 128 `is not a working tree`, 2.43.0, measured 2026-10-18, so it is moved with
    `mv`); `repository`, a clone; `file`, `symlink`, or a `directory` that is none of these."""
    if what not in _TAKEN_BY:
        raise ValueError(f"unknown kind of thing at the box's path: {what!r}")
    where, mine = shlex.quote(path), "<a path of yours>"
    there = {
        "tree": f"a working tree of the repository at {owner}{', locked' if locked else ''}",
        "forgotten": f"a working tree that the repository at {owner} no longer lists",
        "repository": "a repository of its own",
        "file": "a file",
        "symlink": "a symbolic link",
        "directory": f"a directory that is not a working tree of {repo}",
    }[what]
    if what == "tree":
        git = f"git -C {shlex.quote(owner)} worktree"
        unlock = f"`{git} unlock {where}`, then " if locked else ""
        move = f"{unlock}`{git} move {where} {mine}`"
    else:
        move = f"`mv {where} {mine}`"
    return (f"{branch} cannot be checked out at {path}, the path this job's working tree takes, "
            f"because {there} is there; it was left as it is, and this job did not start. Move "
            f"it with {move}, then resume.")


def path_not_made(branch: str, path: str, *, error: OSError) -> str:
    """The refusal for a box's path the box could not make (#124): one sentence naming the card's
    branch, the path, the system's own reason, and what frees it. Git never ran, so nothing was
    written there."""
    reason = error.strerror or str(error)
    return (f"{branch} cannot be checked out at {path}, the path this job's working tree takes, "
            f"because the box could not create that directory ({reason}); nothing was written "
            f"there, and this job did not start. Make {shlex.quote(str(Path(path).parent))} "
            f"writable by this process and free {shlex.quote(path)}, then resume.")


def branch_held(branch: str, path: str, *, main: bool, locked: bool, repo: str = "",
                gone: bool = False, rebuilt: bool = False, ours: bool = False,
                made_by_box: bool = False) -> str:
    """The refusal for a card's branch somebody else has out (#623): one sentence naming the
    branch, the working tree that holds it, and what frees it.

    BUILT FROM WHAT THE PORCELAIN SAID, NEVER FROM GIT'S PROSE, which changes with the version
    (2.34.1 "is already checked out at", 2.43.0 "is already used by worktree at") and the locale.
    English, like every hold note: notes are classified and hashed, and the channel line is the
    translated one.

    `main`: the holder is the repository's own checkout, which `git worktree remove` refuses
    (`is a main working tree`), so the remedy is to switch it away. `locked`: a locked tree is
    refused by `remove` (`cannot remove a locked working tree`, git 2.43.0), so the unlock comes
    first. Every path is shell-quoted where it is a command, so a path with a space pastes whole.

    EVERY COMMAND NAMES THE REPOSITORY (`git -C <repo>`), because a person pastes it from wherever
    their shell is, and `git worktree remove <path>` run outside the repository answers `is not a
    working tree` (review of 268c726: a test running the sentence's own command found it).

    WHAT THE PERSON IS TOLD TO KEEP MUST SURVIVE THE RESUME (review of 268c726). `rebuilt`: this
    door runs `branch -D` and builds the branch again, from the base or from the forge (every door
    but the local forge's continuing one), so a commit left on it would be on no branch afterwards.
    There the remedy is `git -C <tree> switch -c <a branch of yours>`, which keeps what is there on
    a branch of theirs and frees the card's branch in one command, in a locked tree too (2.34.1 and
    2.43.0, measured). `gone`: the tree's directory is not there (deleted by hand, or on a disk
    not mounted), and git still counts the branch as out there; `remove` frees it, after a mount
    (a removed registration orphans the tree when the disk comes back) and, on a rebuild door,
    after `git branch` keeps what was committed there. `ours`: the box's own tree from an earlier
    pass that it could not remove: locked, by a person or by a `git worktree add` interrupted
    before the box could mark it (#746), which the box cannot tell apart; the box leaves it as it
    is, and on a rebuild door it is moved off the box's path too, or `worktree add` meets it
    there."""
    where = shlex.quote(path)
    git = f"git -C {shlex.quote(repo)}" if repo else "git"
    unlock = f"`{git} worktree unlock {where}`, then " if locked else ""
    remove = f"{unlock}`{git} worktree remove {where}`"
    switch_new = f"`git -C {where} switch -c <a branch of yours>`"
    again = (f"This job builds {branch} again from the forge or the base, so a commit left on it "
             f"would not be in the job: ")
    once = "git lets a branch be checked out in only one place, so this job did not start"
    if gone:
        head = (f"{branch} is checked out in another working tree, at {path}, whose directory is "
                f"not there: git still counts the branch as out there, and {once}. If it is on a "
                f"disk that is not mounted, mount it and resume.")
        if rebuilt:
            # a commit made there is on the branch, which outlived the directory; `branch -D`
            # would drop it (review of 83973c2)
            return (f"{head} Otherwise keep any commit made there with "
                    f"`{git} branch <a branch of yours> {branch}`, then free it with {remove}, "
                    f"then resume.")
        return f"{head} Otherwise free it with {remove}, then resume."
    if main:
        head = (f"{branch} is checked out in your repository at {path}, and {once}, and nothing in "
                f"that checkout was touched.")
        if rebuilt:
            return (f"{head} {again}move that checkout with {switch_new}, which keeps what is "
                    f"there on a branch of yours and frees {branch}, then resume.")
        return (f"{head} Switch that checkout to another branch "
                f"(`git -C {where} switch <another branch>`), then resume.")
    # A LOCK ON THE BOX'S OWN TREE IS A PERSON'S OR AN INTERRUPTED `git worktree add`'s (#746):
    # git's add locks the tree `initializing` while it checks out, a person's `--reason
    # initializing` writes the same bytes, and a tree interrupted before this release carries no
    # mark of the box's, so the box cannot always tell which, and says so rather than naming
    # somebody.
    # (no backticks around git's verb: in these sentences a backticked `git …` is a command to
    # paste, and the #623 tests run every one of them as written)
    whose = (", the job's own from an earlier pass, which is locked, by a person or by a "
             "git worktree add that was interrupted, and the box could not tell which, so it "
             "was left as it is" if ours and locked else
             ", the job's own from an earlier pass, which could not be removed, so it was left "
             "as it is" if ours else
             ", a tree the platform made for an earlier job, which the box does not remove, so it "
             "was left as it is" if made_by_box else "")
    head = (f"{branch} is checked out in another working tree, at {path}{whose}, and {once}, and "
            f"nothing in that tree was touched.")
    if rebuilt and ours:
        # the tree still stands at the box's own path after `switch -c`, and `worktree add` there
        # fails with git's `already exists` (review of 83973c2): the path is freed too
        return (f"{head} {again}free it with {switch_new}, then {unlock}"
                f"`{git} worktree move {where} <a path of yours>`, which keeps what is there on a "
                f"branch and in a directory of yours, then resume.")
    if rebuilt:
        return (f"{head} {again}free it with {switch_new}, which keeps what is there on a branch "
                f"of yours, then resume. With nothing there to keep, {remove} frees it too.")
    return (f"{head} Free it with {remove} (commit or stash anything there first), or switch "
            f"that checkout to another branch, then resume.")


def branch_mid_operation(branch: str, path: str, *, operation: str, main: bool = False,
                         then: str = "") -> str:
    """The refusal for a card's branch that another worktree is rebasing or bisecting (#54): one
    sentence naming the branch, that worktree's path, the command that ends the operation, and
    what frees the branch afterwards.

    Git lists such a worktree as `detached`, so the porcelain never says the branch is out there;
    it is read from the worktree's own git directory (`_operation_on`). English, like every hold
    note, and every command names the path (`git -C <path>`), shell-quoted, so it pastes whole.
    `operation`: `rebase` (finish it with `--continue` or end it with `--abort`) or `bisect`
    (`bisect reset`). `main`: the worktree is the repository's own checkout.

    ENDING THE OPERATION DOES NOT FREE THE BRANCH (review of #784): an abort, a finished rebase and
    a bisect reset all put `refs/heads/<branch>` back as that tree's HEAD, and a resume then meets
    the ordinary hold. So `then`, the ordinary hold's own sentence for that tree (`branch_held`,
    with its rebuild warning), gives the freeing step here, and following the sentence once is
    enough. Nothing in that worktree was touched."""
    if operation not in ("rebase", "bisect"):
        raise ValueError(f"unknown operation on the card's branch: {operation!r}")
    git = f"git -C {shlex.quote(path)}"
    where = f"in your repository at {path}" if main else f"in another working tree, at {path}"
    if operation == "rebase":
        what = "being rebased"
        end = f"End the rebase with `{git} rebase --continue` or `{git} rebase --abort`"
    else:
        what = "being bisected"
        end = f"End the bisect with `{git} bisect reset`"
    head = (f"{branch} is {what} {where}, which git lists as detached, and git lets a branch be "
            f"checked out in only one place, so this job did not start and nothing there was "
            f"touched.")
    freeing = _the_freeing_step(then)
    if not freeing:
        return f"{head} {end}, then resume."
    return f"{head} {end}: either leaves {branch} checked out there again, so then: {freeing}"


def _the_freeing_step(held: str) -> str:
    """What `branch_held`'s sentence tells the person to do, without its first sentence (the one
    that says where the branch is, which the mid-operation sentence has already said)."""
    for said in ("nothing in that tree was touched. ", "nothing in that checkout was touched. "):
        if said in held:
            return held.split(said, 1)[1].strip()
    return held.strip()


def _branch_exists(repo_path, branch: str) -> bool:
    rc, _ = _run(["git", "-C", str(repo_path), "rev-parse", "--verify", "--quiet",
                  f"refs/heads/{branch}"])
    return rc == 0


def _same_dir(a, b) -> bool:
    """Whether two paths name the same directory: resolved on both sides, because git lists the
    real path and the box's root may be relative or reached through a symlink.

    A path that cannot be resolved is compared as written. On a symlink loop, `resolve()` raises
    `RuntimeError` on 3.12 (3.12.3, 3.12.12, and 3.12.15 in `python:3.12-slim`), while 3.13 and
    3.14 return the looped name with its parents resolved (non-strict; measured 2026-10-20/21). So a
    loop at another tree's path is not the box's own tree on any version, and the caller goes on to
    ask about it rather than stopping the job. A loop at the box's own path compares equal on every
    version, except on 3.12 when the box's root is reached through a symlink: there it reads as
    another tree's, where 3.13+ read it as the box's own."""
    try:
        return Path(a).resolve() == Path(b).resolve()
    except (OSError, RuntimeError):  # 3.12's resolve() raises RuntimeError on a symlink loop
        return str(a) == str(b)


def _working_trees(repo_path) -> list[gitworktrees.WorkingTree] | None:
    """The repository's working trees, or `None` when git could not be asked — which is NOT "there
    are none" (engineering lessons §2)."""
    rc, out = _run(["git", "-C", str(repo_path), "worktree", "list", "--porcelain"])
    if rc != 0:
        log.debug("could not read the working trees of %s: %s", repo_path, out.strip())
        return None
    return gitworktrees.parse(out)


def _common_dir(repo_path) -> Path | None:
    """The repository's common git directory, resolved, or `None` when git could not be asked.

    `--git-common-dir` answers RELATIVE to `repo_path` (`.git`) in the main checkout and absolute
    in a linked one, so it is joined to `repo_path`, never to the process's cwd. Never
    `--path-format=absolute`: that is git 2.31+, above CONTRIBUTING's 2.28 floor."""
    rc, out = _run(["git", "-C", str(repo_path), "rev-parse", "--git-common-dir"])
    if rc != 0 or not out.strip():
        log.debug("could not read the common git directory of %s: %s", repo_path, out.strip())
        return None
    try:
        return (Path(repo_path) / out.strip()).resolve()
    except OSError:
        return None


def _gitdir_named_by(wt) -> Path | None:
    """The directory a linked working tree's `.git` FILE names, resolved, or `None` when `wt` or
    its `.git` is a symlink, `.git` is not a regular file (a clone's `.git` is a directory), it
    cannot be read, its first line is not `gitdir: <path>`, or that path cannot be resolved (a
    symlink loop in it: `RuntimeError` on 3.12.3, while 3.13.16 and 3.14.8 return it unchanged,
    measured 2026-10-20).

    A RELATIVE gitdir IS RELATIVE TO THE TREE: git 2.48+ under `worktree.useRelativePaths` writes
    `gitdir: ../../repo/.git/worktrees/x` (2.49.1, alpine:3.22, measured 2026-10-18). `wt / target`
    lets an absolute value win, which is exactly the meaning here (engineering lessons §12)."""
    wt = Path(wt)
    try:
        dotgit = wt / ".git"
        if wt.is_symlink() or dotgit.is_symlink() or not dotgit.is_file():
            return None
        with open(dotgit, "rb") as fh:
            first = fh.readline(4096)
    except OSError:
        return None
    line = os.fsdecode(first).rstrip("\r\n")
    if not line.startswith("gitdir:"):
        return None
    target = line[len("gitdir:"):].strip()
    if not target:
        return None
    try:
        return (wt / target).resolve()
    except (OSError, RuntimeError):  # 3.12's resolve() raises RuntimeError on a loop in it
        return None


def _admin_dir_of(repo_path, wt) -> Path | None:
    """The admin directory under THIS repository's `<common>/worktrees/` that `wt/.git` names, or
    `None` when it names none (another repository's, nothing, or unreadable). Whether that admin
    directory still exists is not asked: git removes it when it forgets a tree."""
    named = _gitdir_named_by(wt)
    if named is None:
        return None
    common = _common_dir(repo_path)
    if common is None:
        return None
    return named if _same_dir(named.parent, common / "worktrees") else None


def _a_tree_this_repository_forgot(repo_path, wt, trees) -> bool:
    """Whether `wt` is a working tree of THIS repository that git has forgotten (#746): the list
    was read, it does not list `wt`, and `wt/.git` names this repository's `<common>/worktrees/`.

    What git leaves when it forgets a tree (pruned while its directory was away, the admin
    directory lost, or the repository cache republishing a snapshot with no `.git/worktrees/`),
    measured on 2.34.1 and 2.43.0: `<wt>/.git` still names `<common>/worktrees/<name>`, `worktree
    remove --force <wt>` answers rc 128 `is not a working tree`, and `worktree add` over it rc 128
    `already exists`. `trees` is `None` when the list could not be read, and then nothing is
    "forgotten" (engineering lessons §2). The admin directory is not required to be gone: a name
    git reused for another path still leaves `wt` an orphan, and the list is the evidence."""
    if trees is None:
        return False
    if any(_same_dir(tree.path, wt) for tree in trees):
        return False
    return _admin_dir_of(repo_path, wt) is not None


def _where(wt: Path) -> Path:
    """`wt` with its parent resolved and its own name kept, so a symlink AT `wt` is named (and
    moved) itself, not its target."""
    try:
        return wt.parent.resolve() / wt.name
    except OSError:
        return wt


def _what_is_at(wt: Path) -> tuple[str, str, bool] | None:
    """What takes the box's path, as `(what, owner, locked)` for `path_taken`, or `None` when the
    path is free: missing, or an EMPTY directory, which git accepts as the add's path (rc 0,
    2.34.1 and 2.43.0). `None` also when the path cannot be looked at: then git judges, as for
    `_holder`. Asked only after `_clear_our_own` removed what was provably the box's own."""
    try:
        if wt.is_symlink():
            return "symlink", "", False
        if not wt.exists():
            return None
        if not wt.is_dir():
            return "file", "", False
        with os.scandir(wt) as entries:
            if next(entries, None) is None:
                return None
        dotgit = wt / ".git"
        if dotgit.is_dir() and not dotgit.is_symlink():
            return "repository", "", False
    except OSError:
        return None
    named = _gitdir_named_by(wt)
    if named is None or named.parent.name != "worktrees":
        return "directory", "", False
    common = named.parent.parent
    try:
        if not common.is_dir():  # a `.git` file naming no repository
            return "directory", "", False
    except OSError:
        return "directory", "", False
    owner = common.parent if common.name == ".git" else common
    listed = _working_trees(owner)
    if listed is None:
        # could not ask the owner: `worktree move` refuses loudly where `mv` would break a live
        # registration
        return "tree", str(owner), False
    tree = next((t for t in listed if not t.main and _same_dir(t.path, wt)), None)
    if tree is None:
        return "forgotten", str(owner), False
    return "tree", str(owner), tree.locked


def _what_appeared_at(wt: Path, trees) -> tuple[str, str, bool] | None:
    """What `os.mkdir(wt)` met at the box's path after `prepare` had read it as free, as
    `(what, owner, locked)` for `path_taken`, or `None` when git may take the path: an empty
    directory (a box stopped between its `mkdir` and the add left it), or, on an unread list, a
    directory, which git judges as before. Read with `lstat`, so a link is named, never followed.
    An `OSError` here is raised: what cannot be looked at is never handed to git."""
    mode = os.lstat(wt).st_mode
    if stat.S_ISLNK(mode):
        return "symlink", "", False
    if not stat.S_ISDIR(mode):
        return "file", "", False
    taken = _what_is_at(wt)
    if trees is None and taken is not None and taken[0] not in ("symlink", "file"):
        return None
    return taken


def _remove_if_empty(wt: Path) -> None:
    """Remove the directory the box made at `wt` for an add that failed, so a rerun is not blocked:
    `rmdir`, never recursive, so whatever is in it now, or a link now at it, stays."""
    try:
        os.rmdir(wt)
    except OSError:
        pass


def _repository_key(repo_path) -> str:
    """One path component naming the repository the box serves (#79): its directory name, for a
    person to read, and a hash of its resolved path, so two repositories of one name are two keys
    and one repository is the same key every time. A served cache checkout lives at
    `<cache>/<key>`, so its path is as stable as the cache's own key."""
    try:
        where = str(Path(repo_path).resolve())
    except (OSError, RuntimeError):
        where = str(repo_path)
    name = re.sub(r"[^A-Za-z0-9._-]", "-", Path(where).name).lstrip(".") or "repository"
    return f"{name}-{hashlib.sha256(os.fsencode(where)).hexdigest()[:16]}"


def _this_repositorys_tree(root, repo_path, branch: str) -> Path:
    """The path `prepare` works the card's branch at: `tree_path`, unless THIS repository's own
    worktree list shows the branch out at the path an earlier version used, `root / <branch>`.

    A JOB IN FLIGHT ACROSS THE UPGRADE (#79, its own review). Its tree is at the old path and holds
    the card's branch, so at the new path `_holder` would name it and refuse the card with
    `BranchHeldElsewhere` until a person removed it. It is this repository's — its own list says so,
    which another repository's tree at that path never is — so the box goes on working it where
    it is, exactly as the earlier version would, and the next card's tree is at the new path."""
    new = tree_path(root, repo_path, branch)
    old = Path(root) / branch.replace("/", "-")
    # Read here, not through `_holder`, whose one call per decision the holder's tests count.
    trees = _working_trees(repo_path)
    held = None if trees is None else gitworktrees.holder_of(trees, branch)
    if held is not None and _where(Path(held.path)) == _where(old):
        log.info("%s is out at %s, where an earlier version put it; working it there", branch, old)
        return old
    return new


def tree_path(root, repo_path, branch: str) -> Path:
    """Where the box puts `branch`'s working tree for `repo_path` (#79): `root / <repository key>
    / <branch>`. THE ONE PLACE A TREE'S PATH IS DERIVED FROM A BRANCH: `prepare` and `prepare_tip`
    ask it, and the mark (`_add_mark`) and the job's `TMPDIR` sit beside the path it answers. The
    root is shared by every repository the process serves, so the repository is in the path; a
    tree an earlier version left at `root / <branch>` is not at this path, so it is neither
    removed nor taken for this repository's."""
    return Path(root) / _repository_key(repo_path) / branch.replace("/", "-")


def _add_mark(wt: Path) -> Path:
    """Where the box marks its own `worktree add` while it runs: beside `wt`, in the box's root."""
    return wt.parent / f".{wt.name}.adding"


def _mark_bytes(common: Path, wt: Path) -> bytes:
    """What the mark holds: the repository's common directory and the tree's path, resolved, one
    per line, so a mark names exactly one repository's add at exactly one path."""
    return os.fsencode(str(common)) + b"\n" + os.fsencode(str(_where(wt))) + b"\n"


def _write_mark(repo_path, wt: Path) -> Path | None:
    """Write the mark for this repository's add at `wt`, atomically, and answer it; `None` (said in
    the log) when it could not be written, and the add then runs unmarked, as before #746."""
    common = _common_dir(repo_path)
    if common is None:
        log.warning("could not read the common git directory of %s — its worktree add at %s "
                    "runs unmarked", repo_path, wt)
        return None
    mark = _add_mark(wt)
    # A MARK ALREADY THERE IS NOT THIS ADD'S TO TAKE: it is an earlier interrupted add's, of this
    # repository (left when the list could not be read, so `_clear_our_own` could not prove it) or
    # of another one's box in the shared root. Rewritten and unlinked when this add returned, the
    # tree it proves was then held for a person on the next rerun (measured on ee7ba35,
    # 2026-10-18). This add runs unmarked instead, and the mark goes with its own tree.
    try:
        if os.path.lexists(mark):
            log.warning("a mark of an earlier worktree add is at %s — left, and the add at %s "
                        "runs unmarked", mark, wt)
            return None
    except OSError:
        return None
    tmp = mark.with_name(f"{mark.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(_mark_bytes(common, wt))
        os.replace(tmp, mark)
    except OSError as exc:
        log.warning("could not mark the worktree add at %s (%s) — it runs unmarked", wt, exc)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            log.debug("could not remove %s", tmp)
        return None
    return mark


@contextlib.contextmanager
def _cache_key_held(repo_path: Path):
    """Hold the repository cache's lock on the key `repo_path` is served under, while the box adds
    and marks a worktree in it (#91); a repository that is not a cache checkout takes no lock.

    THE ADD AND THE SWAP ARE ONE KEY'S BUSINESS. `RepoCache._publish` copies the master and then
    renames the served tree into the trash, under `_key_lock(root, key)`. An add plus mark that
    landed in between wrote the job's admin directory into the tree about to go, and every git
    command in the job then exited 128, its push included. Under the same lock, the publish either
    ended before the add (the worktree lands in the new tree) or begins after the mark (it sees the
    mark and holds the tree).

    HOW THE BOX KNOWS A SERVED CHECKOUT, WITHOUT THE CACHE'S INTERNALS: the cache serves key `k`
    at `<root>/k` (or `<root>/.beside/k`, #93) and its lock file is `<root>/.locks/k.lock`, which
    every sync creates before it creates the served tree, so that lock file existing is the proof.
    Only `served_lock` is borrowed, so the box asks for the very file the cache locks. A project
    registered by path has no such file next to it and takes nothing, as before; nothing is
    created beside it either. A key with a slash in it (none is used) would not be recognised.

    RE-ENTRANT ON ONE THREAD (`util/filelock.py`): a box on a thread already holding the key goes
    through, and the cache's re-check before the rename is what keeps that tree. A holder on
    another thread or process makes this wait, and past the wait the add is refused by name,
    never run unlocked."""
    # imported here, as `compose.py` and `registry.py` import the runtime: the box is an adapter
    from beeverforge.runtime.repo_cache import served_lock

    lock = served_lock(repo_path)
    # ABSENT IS NOT UNREADABLE (docs/engineering-lessons.md §2). `isfile` answered False for both,
    # so a `.locks` this process could not search (the panel and the worker sharing a volume, as
    # `_key_lock`'s docstring says) let the add run unlocked, silently. Only "no such file" means
    # this is not a cache checkout; anything else refuses the add by name.
    try:
        os.stat(lock.path)
    except (FileNotFoundError, NotADirectoryError):
        yield
        return
    except OSError as exc:
        raise RuntimeError(
            f"the worktree was not added to {repo_path}: whether it is a repository cache "
            f"checkout could not be read, because its lock {lock.path} could not be checked "
            f"({exc.strerror or exc}). Give this process permission to search "
            f"{Path(lock.path).parent} and read {lock.path}, then retry.") from exc
    try:
        lock.acquire(timeout=_CACHE_LOCK_WAIT_SECONDS)
    except Waited as exc:
        refusal = RuntimeError(
            f"the worktree was not added to the repository cache checkout {repo_path}: a cache "
            f"sync of that key held its lock {lock.path} for the whole {exc.waited:.0f} s this "
            f"job waited, and a worktree added while that sync swaps the checkout loses its .git. "
            f"Retry once that sync has ended; if it never ends, look for a hung sync (a git "
            f"fetch or clone that does not return) holding {lock.path}.")
        raise refusal from exc
    try:
        yield
    finally:
        lock.release()


def _unlink_mark(mark: Path | None) -> None:
    if mark is None:
        return
    try:
        mark.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("could not remove the mark %s (%s)", mark, exc)


def _in_gits_own_words(keep: tuple[str, ...] = ()) -> dict[str, str]:
    """The workload's environment (`_scrubbed_env`, with `box.env`'s names in `keep`), `LC_ALL=C`
    and no `LANGUAGE`: what the box's add runs under.

    THE LOCK GIT WRITES DURING THE CHECKOUT IS ITS TRANSLATED `_("initializing")`: on 2.39.5 with
    its catalogues `de_DE.UTF-8` writes `initialisiere\\n` and `es_ES.UTF-8` `inicializando\\n`;
    `LC_ALL=C` writes `initializing\\n` even with `LANG=de_DE.UTF-8` or `LANGUAGE=de` set (measured
    2026-10-18). There is no `-c` key for the reason, and `add --lock --reason` is git 2.33+, above
    CONTRIBUTING's 2.28 floor. `LANGUAGE` is dropped too, for the gettext builds that read it."""
    env = {k: v for k, v in _scrubbed_env(keep).items() if k != "LANGUAGE"}
    env["LC_ALL"] = "C"
    return env


#: What git's `worktree add` writes to `<admin>/locked` while it checks out, under `LC_ALL=C`: its
#: `_("initializing")` and a newline, 13 bytes (2.34.1, 2.39.5, 2.43.0 and 2.47.3, measured). The
#: box's add runs under `_in_gits_own_words`, so its own lock is never a translation.
_GITS_OWN_LOCK = b"initializing\n"


def _a_mark_of(repo_path, wt: Path) -> bool:
    """Whether the mark at `_add_mark(wt)` is a regular file (not a symlink) whose bytes name
    exactly THIS repository's common directory and `wt`, as `_write_mark` writes them."""
    mark = _add_mark(wt)
    try:
        if mark.is_symlink() or not mark.is_file():
            return False
        held = mark.read_bytes()
    except OSError:
        return False
    common = _common_dir(repo_path)
    return common is not None and held == _mark_bytes(common, wt)


def _an_add_this_box_never_finished(repo_path, wt: Path,
                                    tree: gitworktrees.WorkingTree) -> bool:
    """Whether the locked tree git lists at `wt` is the box's own `worktree add`, interrupted
    (#746, option A): this repository's tree at `wt`, its `<admin>/locked` exactly git's own
    `initializing\\n`, and the box's mark naming this repository and `wt`. Read from the
    filesystem, never from the porcelain's `locked <reason>`, which is translated and, from 2.36,
    C-quoted. Anything that cannot be read answers False: not proven is a person's lock."""
    if tree.main or not tree.locked or not _same_dir(tree.path, wt):
        return False
    try:
        if wt.is_symlink():
            return False
    except OSError:
        return False
    admin = _admin_dir_of(repo_path, wt)
    if admin is None:
        return False
    try:
        fd = os.open(admin / "locked", os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
            locked = fh.read(len(_GITS_OWN_LOCK) + 1)
    except OSError:
        return False
    return locked == _GITS_OWN_LOCK and _a_mark_of(repo_path, wt)


def _say_what_was_not_removed(function, path, exc) -> None:
    """`shutil.rmtree`'s `onexc`: what could not be removed is logged, never ignored, so a refusal
    by name that follows does not read as the box having found the path taken by somebody."""
    log.warning("could not remove %s from the box's forgotten tree (%s)", path, exc)


def _holder(repo_path, branch: str) -> gitworktrees.WorkingTree | None:
    """The working tree that has `branch` out, or `None`.

    ASKED AFTER `_clear_our_own`, so the box's own tree is gone and whoever is listed is somebody
    else. (An exclusion of `wt` here was dead code: the mutation that dropped it survived.)

    `None` also when the list could not be read: then `worktree add` is the judge, and its refusal
    is passed on as before — never read as "free" and never a start from the base."""
    trees = _working_trees(repo_path)
    if trees is None:
        return None
    held = gitworktrees.holder_of(trees, branch)
    if held is None:
        log.debug("nobody has %s out in %s", branch, repo_path)
    return held


def _git_dir_of(repo_path, tree: gitworktrees.WorkingTree) -> Path | None:
    """The directory holding a working tree's own rebase and bisect state: the common directory
    for the repository's main tree, the admin directory its `.git` file names for a linked one."""
    if tree.main:
        return _common_dir(repo_path)
    return _gitdir_named_by(Path(tree.path))


def _read_line(path: Path) -> str | None:
    """The first line of a small file, or `None` when it is not there or cannot be read."""
    try:
        with open(path, "rb") as fh:
            return os.fsdecode(fh.readline(4096)).rstrip("\r\n")
    except OSError:
        return None


def _operation_on(git_dir: Path, branch: str) -> str | None:
    """`rebase` when `git_dir`'s worktree is rebasing `branch` (`rebase-merge/head-name` or
    `rebase-apply/head-name` names `refs/heads/<branch>`), `bisect` when its `BISECT_START` names
    it, else `None`. Read only: the state is the person's."""
    for state in ("rebase-merge", "rebase-apply"):
        if _read_line(git_dir / state / "head-name") == f"refs/heads/{branch}":
            return "rebase"
    if _read_line(git_dir / "BISECT_START") == branch:
        return "bisect"
    return None


def _mid_operation_elsewhere(repo_path, branch: str, *, rebuilt: bool = True,
                            ours: Path | None = None) -> BranchHeldElsewhere | None:
    """The hold for `branch` being rebased or bisected in a worktree git lists as detached (#54),
    or `None`. Asked before `_holder`, of the same porcelain; an unread list answers `None`, and
    `worktree add` judges as before. `rebuilt` and `ours` are what `_holder`'s hold is told, for
    the step that frees the branch once the operation ends."""
    trees = _working_trees(repo_path)
    if trees is None or not branch:
        return None
    for tree in trees:
        git_dir = _git_dir_of(repo_path, tree)
        operation = _operation_on(git_dir, branch) if git_dir is not None else None
        if operation is not None:
            then = branch_held(branch, tree.path, main=tree.main, locked=tree.locked,
                               repo=str(repo_path), rebuilt=rebuilt,
                               ours=ours is not None and _same_dir(tree.path, ours))
            return BranchHeldElsewhere(
                branch_mid_operation(branch, tree.path, operation=operation, main=tree.main,
                                     then=then),
                branch=branch, path=tree.path, main=tree.main, locked=tree.locked)
    return None


def _not_there(path: Path) -> bool:
    """True only when the lookup searched every directory above `path` and found nothing.

    `Path.exists()` cannot say that: under a directory the box cannot search it raised on 3.12 and
    answers False from 3.14 (#827). Not looked at is not "not there"."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):  # no such entry, or a parent is now a file
        return True
    except OSError:  # a parent the box cannot search, among others: could not tell
        return False
    return False


def _made_by_box(tree: gitworktrees.WorkingTree) -> bool:
    """True when the linked tree's admin directory carries the job's marker (#631); anything the
    box cannot read is not the platform's."""
    if tree.main:
        return False
    admin = _gitdir_named_by(Path(tree.path))
    return admin is not None and gitworktrees.carries_job_marker(admin)


def _branch_held_elsewhere(branch: str, tree: gitworktrees.WorkingTree, *, repo_path,
                           rebuilt: bool, ours: Path) -> BranchHeldElsewhere:
    # asked of the filesystem, not of git's `prunable`, which a locked tree whose directory is gone
    # never carries (listed `locked` only, 2.34.1 and 2.43.0, measured)
    gone = not tree.main and _not_there(Path(tree.path))
    return BranchHeldElsewhere(
        branch_held(branch, tree.path, main=tree.main, locked=tree.locked, repo=str(repo_path),
                    gone=gone, rebuilt=rebuilt, ours=_same_dir(tree.path, ours),
                    made_by_box=_made_by_box(tree)),
        branch=branch, path=tree.path, main=tree.main, locked=tree.locked)

# A job clones/pushes over git and talks to GitHub — it never needs AWS. But a Fargate
# task inherits the ECS task-role credentials (chiefly via
# AWS_CONTAINER_CREDENTIALS_RELATIVE_URI), and those leak into the agent and into the
# app/tests it runs: an app that reaches a cloud service at boot picks up the ambient
# role and fails with a permission error instead of booting offline — which once pushed
# an agent into an out-of-scope "fix" that weakened a prod safety contract and evaded the
# coverage gate. Strip them so the workload sees a clean, credential-less environment.
# (engineering.md #4 — creds mint-at-use, never ambient; #11 — stay in scope.)
_AWS_CRED_VARS = (
    "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
    "AWS_CONTAINER_CREDENTIALS_FULL_URI",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_SECURITY_TOKEN",
    "AWS_WEB_IDENTITY_TOKEN_FILE",
    "AWS_ROLE_ARN",
    "AWS_PROFILE",
)

# THE SAME FOR AN AZURE MACHINE (#1236). What lets code BE the machine on Azure is the managed
# identity's endpoint and its secret header (App Service, Arc, the legacy `MSI_*` pair), a service
# principal's secret, certificate or password, and the file a federated token is read from. The
# worker holds them to mint for itself; a workload that held one would be the machine, and a Foundry
# project is handed a token for Foundry's audience instead (`credential/foundry.py`). Not the
# tenant or the client id: they name an identity and open nothing.
_AZURE_IDENTITY_VARS = (
    "IDENTITY_ENDPOINT",
    "IDENTITY_HEADER",
    "IDENTITY_SERVER_THUMBPRINT",
    "MSI_ENDPOINT",
    "MSI_SECRET",
    "AZURE_CLIENT_SECRET",
    "AZURE_CLIENT_CERTIFICATE_PATH",
    "AZURE_CLIENT_CERTIFICATE_PASSWORD",
    "AZURE_FEDERATED_TOKEN_FILE",
    "AZURE_USERNAME",
    "AZURE_PASSWORD",
)

# The forge (GitHub) push credentials live in the task env so the FRAMEWORK can push the
# branch + open the PR — but the agent must never wield them. If the agent can read a bot
# token it can `git push`/`gh pr create` and bypass the pipeline's control of version
# control (which #232 did). The framework pushes via an explicit authenticated remote
# (forge.push_remote(), resolved from the host env), so stripping these from the *workload*
# env costs it nothing. (engineering.md #4 — creds mint-at-use, never ambient.)
# A DENIAL LIST NAMES EVERY SPELLING THE SECRET CAN SIT UNDER, AND "ONE NAME PER SECRET" IS A
# DIFFERENT CLAIM THAT MISLED THIS LIST. No adoption shim serves a second spelling of a name any
# more (the retired prefix left on 2026-08-25) — but `credentials.py` still serves ONE bot
# credential under THREE names, by fallback rather than by alias: `forge_token()` reads
# BEEVERFORGE_FORGE_TOKEN then BEEVERFORGE_BOT_TOKEN, `tracker_token()` reads
# BEEVERFORGE_TRACKER_TOKEN then the same BEEVERFORGE_BOT_TOKEN. This list carried two of the
# three, so a deployment that filled the tracker override handed the agent that credential under
# the one name no scrub removed — and on a personal GitHub account that override is the classic
# PAT `docs/setup/github.md` scopes `repo` + `project`, which pushes (measured 2026-08-26).
# The rule is the FALLBACK CHAIN, not the prefix: a name any reader serves for a listed secret is
# listed with it. Held by `tests/test_the_environment_carries_the_products_name.py`, which derives
# the chains from `credentials.py` rather than repeating them here.
_FORGE_CRED_VARS = (
    "BEEVERFORGE_FORGE_TOKEN",
    "BEEVERFORGE_BOT_TOKEN",
    "BEEVERFORGE_TRACKER_TOKEN",
    "GH_TOKEN",
    "GITHUB_TOKEN",
    # …and the two names `gh` reads the same token under on a GitHub Enterprise Server (#524)
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    "BEEVERFORGE_GH_APP_KEY",
    "BEEVERFORGE_GH_APP_KEY_CONTENT",
    "BEEVERFORGE_GH_APP_ID",
    "BEEVERFORGE_GH_APP_INSTALLATION_ID",
    # THE TOKEN A WORKER MINTED FROM THE MACHINE'S OWN IDENTITY, as a remote box receives it
    # (`credentials.BOX_TOKEN_ENV`, #373). The framework in the box pushes and opens the PR with
    # it; the agent in the box must not, for the reason every name above is here.
    "BEEVERFORGE_BOX_TRACKER_TOKEN",
    "BEEVERFORGE_BOX_FORGE_TOKEN",
)

# The Claude token POOL — every failover token — is read by the agent ADAPTER in the
# framework's OWN process (claude_code.py picks the active one and delivers it to the CLI
# separately via CLAUDE_CODE_OAUTH_TOKEN/ANTHROPIC_API_KEY). The workload subprocess must
# never see the whole pool: a compromised agent, or the project's own app/tests booting
# inside the sandbox, could read `BEEVERFORGE_AGENT_TOKENS` and exfiltrate EVERY token at once.
# Stripping it costs the CLI nothing (its active token still arrives via the auth var).
# (engineering.md #4 — creds mint-at-use, never ambient; the pool is the crown jewels.)
_AGENT_CRED_VARS = ("BEEVERFORGE_AGENT_TOKENS",)

# The switches that send Claude Code to a cloud provider instead of its default route (#472). Not
# credentials, but they follow `box.env` like the credentials they point at. On a deployment where
# one project reaches its model through Bedrock, the switch is set in the worker's environment for
# that project, and every OTHER project's judging roles inherited it here: their harness chose
# Bedrock, found no AWS credentials (stripped above, since their `box.env` names none) and failed
# with "Could not load AWS credentials". A project that does use Bedrock or Vertex already names its
# switch in `box.env`: the container box passes nothing else, and `routes.declared_route` reads the
# route from there. A switch the routes do not read is left as it is.
#
# This list is the three switches the routes read: Bedrock, Vertex and, since #245, Foundry. The
# rest of a provider's variables follow `box.env` the same way and are listed, each with its
# reason, in `_PROVIDER_ROUTE_VARS` (#885).
#
# `box prove` reads both (`box_prove._withheld_not_in`): on a box that runs no image, a variable the
# machine's route requires and the box does not hold is said there, by name.
_PROVIDER_SWITCH_VARS = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                         "CLAUDE_CODE_USE_FOUNDRY")

# THE REST OF A PROVIDER'S VARIABLES (#885), each reaching a worktree box only when the project's
# `box.env` names it, and why. #472 withheld the two switches and left these, so a project on one
# provider still received another's gateway, region and model ids from the worker's environment:
# a project with no gateway sent its harness to someone else's, and a model id of one provider was
# asked of another. A project that uses one of them names it in `box.env`, as the container box
# already requires. NOT on this list: `ANTHROPIC_API_KEY` and `CLAUDE_CODE_OAUTH_TOKEN`, the
# harness's own login, which the container box passes by default and the box needs to sign in.
_PROVIDER_ROUTE_VARS: dict[str, str] = {
    # the gateway
    "ANTHROPIC_BASE_URL": "the gateway's URL: a project without a gateway would send its harness "
                          "to another project's",
    "ANTHROPIC_AUTH_TOKEN": "the gateway's credential, which this scrub did not already remove",
    # Foundry (its switch is on `_PROVIDER_SWITCH_VARS`, #245)
    "ANTHROPIC_FOUNDRY_RESOURCE": "the Foundry resource the harness reaches",
    "ANTHROPIC_FOUNDRY_BASE_URL": "the Foundry endpoint, a gateway under another name",
    "ANTHROPIC_FOUNDRY_API_KEY": "Foundry's credential, which this scrub did not already remove",
    "ANTHROPIC_FOUNDRY_AUTH_TOKEN": "an Entra ID token for Foundry: the worker holds or mints one "
                                    "for the projects that name it (#1236), and no other project "
                                    "runs as that identity",
    # regions
    "AWS_REGION": "Bedrock's region: the harness reads it to choose where to call",
    "AWS_DEFAULT_REGION": "Bedrock's region, under the SDK's other name",
    "CLOUD_ML_REGION": "Vertex's region: the harness reads it to choose where to call",
    "VERTEX_REGION": "Vertex's region, under its other name",
    "ANTHROPIC_VERTEX_PROJECT_ID": "the Google project Vertex bills and calls",
    "ANTHROPIC_SMALL_FAST_MODEL_AWS_REGION": "the region of the small model, which may differ "
                                             "from the main one",
    # model ids
    "ANTHROPIC_MODEL": "the model id: one provider's id is rejected by another",
    "ANTHROPIC_SMALL_FAST_MODEL": "the small model's id, provider-specific",
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "the id the opus alias resolves to, provider-specific",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "the id the sonnet alias resolves to, provider-specific",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "the id the haiku alias resolves to, provider-specific",
    # credentials the scrub did not already remove
    "AWS_BEARER_TOKEN_BEDROCK": "a Bedrock API key: a credential for the model that sits outside "
                                "the AWS set stripped above",
    "GOOGLE_APPLICATION_CREDENTIALS": "the path to the Google credential Vertex signs in with",
}

# The key the panel signs a card preview's entry tokens with (ADR-0050). Only the panel needs it;
# a workload holding it could mint its own way into any preview on the deployment. Stripped for
# the reason the token pool is: nothing the agent does needs it.
#
# …and the key a human gate's answer is sealed with (`gate_seal`). A workload holding it could seal
# its own production approval or merge — the exact bypass the seal exists to close.
#
# …and the deployment secret a filed card's key proof is computed with (`product/filing_keys`): job
# code holding it could compute another caller's proof.
#
# …and the board's credentials (#562), new, and stripped from the day they exist: a workload
# holding one could act on the board as whoever it names. (The panel's and the product's own still
# reach a worktree workload, as SECURITY.md's measured table says.)
#
# …and where the deployment's secret files are mounted (#742): a path to the credential directory
# is reach to every secret in it. What the scrub removes is the pointer, not the reach — the
# files are on the worker's filesystem, readable by the worker's user, as SECURITY.md says.
# …and the HTTP trigger receiver's credential (#273): only the panel's receiver compares it, and a
# workload holding it could make the deployment scan a project whenever it asked.
# …and the telemetry collector's credential (#507): a workload holding it could post rows as this
# deployment.
_PANEL_SECRET_VARS = ("BEEVERFORGE_PREVIEW_SECRET", "BEEVERFORGE_GATE_SECRET",
                      "BEEVERFORGE_FILING_KEY_SECRET",
                      "BEEVERFORGE_BOARD_TOKEN", "BEEVERFORGE_BOARD_TOKENS",
                      "BEEVERFORGE_CREDENTIAL_DIR", "BEEVERFORGE_TRIGGER_TOKEN",
                      "BEEVERFORGE_FORWARD_TOKEN",
                      # …nor with what opens the conversations (ADR-0070)
                      "BEEVERFORGE_SEAL_KEY", "BEEVERFORGE_SEAL_VAULT_URL",
                      "BEEVERFORGE_KEYS_DIR")


def _scrubbed_env(keep: tuple[str, ...] = ()) -> dict[str, str]:
    """The process env minus ambient AWS credentials, forge push tokens, and the Claude
    token pool — so the sandboxed workload cannot reach cloud services with the task's
    identity (boots offline as designed), nor push/PR with the bot's GitHub credentials
    (version control is the pipeline's job, not the agent's), nor read the whole failover
    token pool (only the framework picks the active token, delivered to the CLI directly).

    `keep` IS THE PROJECT'S `box.env`, AND IT EXISTS BECAUSE THE SCRUB HAD A SECOND EFFECT NOBODY
    HAD LOOKED AT. When the harness authenticates through the client's own cloud — Bedrock — the
    variables it needs to reach the MODEL are the same ones stripped here to keep the agent away
    from our INFRASTRUCTURE. The container box already solved this: `box.env` names what passes
    through. The worktree had no such seam, and every judging role runs in a worktree — the sizer,
    the tech-lead's chat and diagnosis, the whole product module. So on a Bedrock deployment the
    executor and reviewer would work (they run in the box) while the tech-lead answered "could not
    answer" to every question and the size gate silently degraded. Nothing would have said why.

    The security property is UNCHANGED for anyone who declares nothing, and it is narrower than it
    looks even for those who do: what the operator names should be a credential scoped to invoking
    a model and nothing else, never the deployment's own task role. Naming it is an explicit,
    per-project decision made by whoever runs the factory — the same contract `box.env` already
    documents — rather than the blanket ambient identity this function exists to remove.
    """
    env = dict(os.environ)
    kept = {v for v in keep if v}
    # the provider switch follows `box.env` like the credentials (#472, `_PROVIDER_SWITCH_VARS`)
    for var in (_AWS_CRED_VARS + _FORGE_CRED_VARS + _AGENT_CRED_VARS + _PROVIDER_SWITCH_VARS
                + tuple(_PROVIDER_ROUTE_VARS)):
        if var not in kept:
            env.pop(var, None)
    # …and what lets code BE an Azure machine (#1236). A name `box.env` declares is given back
    # below, with the rest of the declared names, so this strips every one and a project that names
    # one still has it
    env = {name: value for name, value in env.items() if name not in _AZURE_IDENTITY_VARS}
    # never kept, whatever `box.env` says: no harness authenticates with the preview key
    for var in _PANEL_SECRET_VARS:
        env.pop(var, None)
    # …NOR WITH A PRODUCT'S BEEVERFORGE KNOWLEDGE TOKEN (ADR-0052 D15), stripped from the day they
    # exist: each product names the variable holding its own role's token in the registry, the
    # framework searches the service before the role runs and writes what it found as a file, so
    # nothing the agent does needs one — and a workload of one product holding another's could read
    # that product as its role (`adapters/knowledge_source/service.py::withheld_from`), and every
    # name one could be when the registry cannot say which
    from beeverforge.adapters.knowledge_source.service import withheld_from
    from beeverforge.adapters.sandbox.container import _AUTH_ENV_VARS as _HARNESS_LOGIN

    withheld = withheld_from(env, spare=_HARNESS_LOGIN, declared=kept)
    for var in withheld:
        env.pop(var, None)
    # A NAME `box.env` DECLARES IS A DEPLOYMENT CREDENTIAL (#742): one held in a mounted file
    # reaches the workload exactly as the container box hands it over, read through the store.
    # With no store declared this is the variable already in `env`, so nothing moves.
    #
    # AND A NAME THE STORE REFUSES IS WITHHELD, as the container box withholds it (review of
    # #822): the declared names and the harness's own defaults, whose variable a refusal must not
    # put back — the CLI reads its token from this environment by itself.
    from beeverforge.adapters.credential_store.registry import deployment_store, lookup
    from beeverforge.adapters.sandbox.container import _AUTH_ENV_VARS

    if kept or deployment_store() != "env":
        for var in sorted((kept | set(_AUTH_ENV_VARS)) - set(_PANEL_SECRET_VARS) - withheld):
            found = lookup(var)
            if found.refused:
                env.pop(var, None)
            elif var in kept and found.value:
                env[var] = found.value
        # A PROJECT THAT NAMES THE FOUNDRY TOKEN, AND THE DEPLOYMENT HOLDS NONE, IS HANDED ONE THE
        # WORKER MINTS (#1236) — as the container box does, and for the same reasons: an operator's
        # value is the credential, and a refused name is refused.
        if (foundry.AUTH_TOKEN_ENV in kept and not env.get(foundry.AUTH_TOKEN_ENV)
                and not lookup(foundry.AUTH_TOKEN_ENV).refused
                and (minted := foundry.token())):
            env[foundry.AUTH_TOKEN_ENV] = minted
    return env


def _tip(repo, ref: str) -> str:
    """The commit `ref` names in `repo`, or `""` when it names none — which, as a lease, refuses
    a push over any branch, rather than letting one through unread. Read in `prepare`, before the
    job runs; nothing reads the job's repository with git once it has (#386)."""
    rc, out = _run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet",
                    f"{ref}^{{commit}}"])
    return out.strip() if rc == 0 else ""


def job_tmpdir(workspace: Workspace) -> Path:
    """A job's `TMPDIR`: beside its worktree, under the box's root, named so that no worktree can
    be — a git branch component never starts with a dot, and a worktree is named by its branch."""
    return workspace.path.parent / f".{workspace.path.name}.tmp"


def tmpdir_of(workspace: Workspace, stop) -> Path:
    """The `TMPDIR` a command run under `stop` is given: the job's (`job_tmpdir`), or — for a stop
    LENT to the command (`stopping.Stop.lent`, a product turn's) — one of its own beside it, named
    by the stop's mark. Two turns of one product can share a view, and the first to end removed
    the directory the other's harness was still writing in."""
    if not getattr(stop, "lent", False):
        return job_tmpdir(workspace)
    return workspace.path.parent / f".{workspace.path.name}.{stop.mark}.tmp"


def _redact(text: str) -> str:
    """Strip any embedded credential from an authenticated URL before logging."""
    return re.sub(r"(https://)[^@/\s]+@", r"\1***@", text)


def _origin_of(repo_path) -> str | None:
    """`origin`'s URL as `repo_path`'s config spells it, or None when it has none (#386).

    THE RAW VALUE (`config --get`, not `remote get-url`, which applies `insteadOf`): the push that
    uses it rewrites against the host's own configuration alone. A relative path is the
    repository's, so it is resolved against `repo_path` — the push runs somewhere else."""
    rc, out = _run(["git", "-C", str(repo_path), "config", "--get", "remote.origin.url"])
    url = out.strip()
    if rc != 0 or not url:
        return None
    if "://" in url or re.match(r"^[^/]+:", url) or os.path.isabs(url):
        return url
    return os.path.normpath(os.path.join(str(repo_path), url))


def _prompt_off(env: Mapping[str, str] | None) -> dict[str, str]:
    """`env` with git's credential prompt off, merged last so neither the caller nor the process
    turns it back on: a call with no credential would wait on `Username for ...` at the terminal,
    and the worker until the timeout. A given `env` is the whole environment (the box's add
    scrubs credentials from it), so it is never merged with `os.environ`.

    NONE GIVEN IS THE WORKLOAD'S SCRUBBED ENVIRONMENT, NEVER THE WORKER'S (#400). These calls run in
    the repository the jobs work in, and git runs programs its configuration names: a filter or
    `core.fsmonitor` while it checks files out or compares them. A job can write that
    configuration, and the next job's `prepare` then ran its program with the forge's token. Those
    programs still run, since Git LFS is one, with what the job's own commands already hold. A call
    that needs a credential reads no such configuration (`host_push`, `host_fetch`). Building this
    environment took 2 ms (2026-12-19)."""
    base = _scrubbed_env() if env is None else env
    return {**base, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}


def _run(cmd: list[str], *, cwd: Path | None = None, timeout: int = 120,
         env: Mapping[str, str] | None = None) -> tuple[int, str]:
    # `env=None` is the workload's scrubbed environment for git, the process's for anything else.
    # Every git call runs in the shared repo cache with its hooks off (#182): a hook a pass
    # planted there would run here, on the host, with the host's credentials.
    if cmd[:1] == ["git"]:
        cmd = ["git", *gitpin.HOOKLESS, *cmd[1:]]
        env = _prompt_off(env)
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


class WorktreeSandbox(SandboxAdapter):
    #: WHETHER A STOP ENDS EVERY PROCESS THE JOB STARTED (#259): it does here. The job's commands
    #: run on this host, in groups the stop kills and carrying the mark it sweeps for, and the kill
    #: reports whether they all ended (`Stop.kill_clean`).
    stop_ends_its_processes = True
    #: THE BOX'S COMMANDS ARE PROCESSES OF THE WORKER'S OWN USER, on its own filesystem: what a
    #: reading role may open there is bounded by the harness's rules alone (`agent/claude_code.py::
    #: _ground_of`), where a container's is bounded by what it mounts.
    on_the_host = True

    def __init__(self, *, root: Path | str, extra_env: tuple[str, ...] = (),
                 feeds: package_feeds.PackageFeeds | None = None,
                 setup_credential: SetupCredential | None = None) -> None:
        # where worktrees are created, and where `stage_input` stages a prompt beside them.
        # THE BOX OWNS ITS TYPE (#380). It kept whatever it was handed, and most judging callers
        # hand it a `str` (a `TemporaryDirectory()`, a room, a checkout — all through
        # `judging_worktree`). Nothing on that path used it as a path until `stage_input` (#349)
        # divided it, and every product, tech-lead, sizer and extraction turn died on a TypeError
        # before the harness started. Normalised here, once, rather than at each call site.
        self.root = Path(root)
        #: `box.env` — the NAMES the project declares its harness needs (see `_scrubbed_env`).
        #: Validated like the container's, because the two must not disagree about what a "name"
        #: is: a project that works in the box and is rejected here would be the worse failure.
        bad = [v for v in extra_env if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", v or "")]
        if bad:
            raise ValueError(
                f"box.env entries must be environment variable NAMES, got {bad!r}")
        self.extra_env = tuple(extra_env)
        #: The identity that reads the project's package feeds (registry `box.feeds`), and whether
        #: the command about to run is handed it: as on the container box.
        self.feeds = feeds
        self.hands_feeds = False
        # what `setup:` alone is handed (#570), refused where it could not be shown to be gone
        if setup_credential is not None and (refusal := refused_here()):
            raise ValueError(f"box.setup_identity_env cannot be used here: {refusal}")
        self.setup_credential, self.handed = setup_credential, None
        self._repo_root: Path | None = None
        #: `origin`'s URL as `prepare` read it, BEFORE the pass ran (#386): the push's target when
        #: no forge URL is given. Read at push time it would be whatever the pass wrote there.
        self._origin: str | None = None
        #: The repository's common git directory as `prepare` read it, BEFORE the pass ran (#386):
        #: where the push reads the branch's commit and borrows its objects from, as data. Asked
        #: at push time, git would read the worktree's `.git` pointer and config the pass can write.
        self._git_dir: Path | None = None
        #: What `stage_input` wrote for THIS box, so `cleanup` can remove it. Per instance rather
        #: than per directory: a deployment may raise `BEEVERFORGE_MAX_CONCURRENT_JOBS`, and
        #: sweeping the whole directory would delete another job's prompt mid-pass.
        self._staged: list[Path] = []
        #: What the command currently running has written — the buffer `tail()` reads (C-39).
        self._output = OutputBuffer()
        #: A job's stop (#44), set by `JobRunner.hears` on a job's box only; see `run`.
        self.stop: Stop | None = None
        #: The directory `lend_read_only` was handed: a reading role is given it by name.
        self.lent = ""
        #: What every command starts with, as on the container box.
        self.prologue = ""
        self._started: Started | None = None  # the last command, while a stop can end it (#455)

    def guidelines_path(self, host_dir: Path) -> str | None:
        """Where the operator's guidelines directory is readable FROM INSIDE THIS BOX (#318).

        THE BOX ANSWERS BECAUSE ONLY THE BOX KNOWS — the same seam as `harness_path`, and it
        exists for the same reason: the index tells the agent to open a document on demand, and
        an entry it cannot open is worse than no entry at all (review of #328). Here the box is
        the host, so the host path IS the in-box path; a container answers with its mount.

        OPTIONAL BY DESIGN. Callers ask through `getattr`, so a box from outside this tree that
        has never heard of the operator tier says nothing rather than failing a contract check —
        and the caller then indexes nothing instead of advertising a path that resolves nowhere.
        """
        try:
            return str(Path(host_dir).resolve())
        except OSError:
            return None

    def lend_read_only(self, host_dir: Path) -> str | None:
        """Where the agent opens a directory lent to it read only: the
        box is the host, so it is the host path, resolved.

        THE LENDER MAKES IT READ ONLY (`runtime/product_material.py`: files 0o440, folders 0o550)
        and puts it outside this box's worktrees, so a write fails and `git add -A` never sees it.
        Here the bits bound the accident and not the adversary — the agent runs as the owner, who
        may chmod — the same limit the container's `:ro` toolbox states for a root in the box."""
        try:
            lent = Path(host_dir).resolve()
        except OSError:
            return None
        self.lent = str(lent)
        return self.lent

    def prepare(
        self, *, repo_path: Path, base_branch: str, branch: str, checkout_existing: bool = False,
        remote_url: str | None = None,
    ) -> Workspace:
        self._repo_root = repo_path
        # UNDER THE CACHE KEY'S LOCK, EVERYTHING THAT WRITES IN A SERVED CHECKOUT, from the old
        # tree's removal to the new one's mark (#91, #454, `_cache_key_held`). Only the add and the
        # mark were: a sync that swapped the checkout between the resume's fetch and the add took
        # the fetched commit with it, and the job failed on `invalid reference`. The fetch holds the
        # key while it runs, as `prepare_tip`'s does. A wait that runs out has made nothing yet.
        with _cache_key_held(repo_path):
            self._origin = _origin_of(repo_path)
            self._git_dir = _common_dir(repo_path)
            wt = _this_repositorys_tree(self.root, repo_path, branch)
            wt.parent.mkdir(parents=True, exist_ok=True)
            kept, from_base, lease = self._added(
                repo_path=repo_path, wt=wt, base_branch=base_branch, branch=branch,
                checkout_existing=checkout_existing, remote_url=remote_url)
        base_commit = None
        if not kept and remote_url and not _is_this_repo(remote_url, repo_path):
            base_commit = self._read_the_forges_base(
                repo_path=repo_path, wt=wt, base_branch=base_branch, branch=branch,
                remote_url=remote_url, from_base=from_base)
        # A LOCAL-FORGE RESUME IN A NEW PROCESS KEEPS THE RULES AT WHERE THE BRANCH LEFT THE BASE
        # (#5): the box records no `base_commit` there, and the branch's `main` can have moved
        # since the job started (another card merged). The merge base is the commit the job was
        # cut from, so a fresh `Workspace` pins the same rules the first process did.
        rules_commit = rules_at_fork(repo_path, base_branch, branch) if kept else None
        # a branch of a clone fetched back with no forge to read its base from stands on a base
        # nobody named: this clone's own may be older than it
        stands = base_commit or rules_commit or (_tip(wt, "HEAD") if from_base else "")
        # host_path == path here: the worktree IS on the orchestrator's filesystem.
        return Workspace(path=wt, host_path=wt, branch=branch, base_branch=base_branch,
                         base_commit=base_commit, rules_commit=rules_commit, lease=lease,
                         bases=(stands,) if stands else ())

    def _added(
        self, *, repo_path: Path, wt: Path, base_branch: str, branch: str,
        checkout_existing: bool, remote_url: str | None,
    ) -> tuple[bool, bool, str | None]:
        """The job's worktree, added at `wt` and marked: whether the branch was already here and is
        kept, whether the tree starts at the base, and what its first push may replace. The caller
        holds the cache key's lock."""
        # Re-running the same ticket must start clean, so the box's OWN worktree of this branch
        # goes first — and only that one. "Ours" is exactly `wt`, compared resolved: every other
        # `worktree add` in the package is `--detach`, so this is the only platform worktree that
        # holds a card's branch. It used to be a blanket `git worktree prune`, which drops EVERY
        # registration whose directory is missing at that moment, a person's worktree on an
        # unmounted disk included — the rule the local forge's scratch rebase already wrote down
        # (`LocalForge._rebase_in_a_scratch_tree`, "NEVER `worktree prune`"). `remove --force`
        # takes our registration whether or not its directory is still there (rc 0 on a missing
        # directory, git 2.43.0, measured 2026-10-17). Ours is also the tree git has FORGOTTEN at
        # `wt` (the repository cache's republish forgets every one) and the tree our own add left
        # locked when it was interrupted, each removed only on proof (#746, `_clear_our_own`);
        # anything else at `wt` is refused by name below, before anything is written.
        trees = self._clear_our_own(repo_path, wt)
        # DECIDE BEFORE YOU WRITE (engineering lessons §12). A card's branch somebody else has
        # out — a review tree, or their own checkout — cannot be checked out here, and git says so
        # only at `worktree add`: after `branch -D` was tried, and after the fetch below wrote
        # `refs/remotes/origin/<branch>` into their clone. Asked first, of the porcelain rather
        # than of git's sentence, which changes with git's version and the locale (#623).
        # Which door this is decides what the refusal tells the person to keep: only the local
        # forge's continuing door keeps the branch (`keep` below), every other one builds it again.
        rebuilt = not (checkout_existing and _is_this_repo(remote_url, repo_path))
        # A REBASE OR A BISECT of the branch elsewhere lists as `detached`, so the porcelain does
        # not say it is out there (#54); the worktree's own git directory does
        midway = _mid_operation_elsewhere(repo_path, branch, rebuilt=rebuilt, ours=wt)
        if midway is not None:
            raise midway
        held = _holder(repo_path, branch)
        if held is not None:
            raise _branch_held_elsewhere(branch, held, repo_path=repo_path, rebuilt=rebuilt,
                                         ours=wt)
        # THE PATH ITSELF MAY BE TAKEN (#746), and git says so only at `worktree add`, with rc 128
        # `fatal: '<wt>' already exists` (2.34.1 and 2.43.0): after `branch -D` below, after `add
        # -b` made the branch again at the base (2.43.0, measured 2026-10-18: the job's work was
        # replaced by `main`), and after a hosted resume's fetch wrote `refs/remotes/origin/<b>`.
        # Decided here, before any of that (engineering lessons §12). A symlink or a file at `wt`
        # is refused whether or not the list was read (#124): neither depends on it, and unread,
        # git checked the card out through a link to an empty directory (rc 0, 2.50.1). Only the
        # directory checks wait for the list: unread, `_clear_our_own` could not tell what is
        # ours, and git judges a directory as before.
        taken = _what_is_at(wt)
        if trees is None and taken is not None and taken[0] not in ("symlink", "file"):
            taken = None
        if taken is not None:
            what, owner, locked = taken
            raise RuntimeError(path_taken(branch, str(_where(wt)), repo=str(repo_path),
                                          what=what, owner=owner, locked=locked))
        # WHEN THE REMOTE IS THIS REPOSITORY, THE BRANCH IS THE WORK (ADR-0049 D3). On a forge that
        # hosts a copy, deleting the local branch is free: the resume fetches it back from the
        # remote. Here `remote_url` IS `repo_path`, so the delete below removes the only copy — and
        # the fetch that follows then answers "couldn't find remote ref", which `_NO_SUCH_REF`
        # reads as *the branch is gone, start fresh*.
        #
        # MEASURED, NOT REASONED: driving a publish and then a resume against a local repository
        # dropped the agent's implemented work and logged `BEEVERFORGE_BRANCH_GONE` about a branch
        # the same repository was holding. The runner then force-pushes the fresh start over the
        # open pull request, which is the exact destruction the paragraph below was written to stop
        # — arriving through the one door it did not cover.
        keep = checkout_existing and _is_this_repo(remote_url, repo_path)
        if not keep:
            _run(["git", "-C", str(repo_path), "branch", "-D", branch])
        # A CI-repair / C2 resume works on the ALREADY-PUSHED branch (ADR-0004/0012), so start
        # the worktree from the remote branch's tip; a normal job starts fresh off base. If the
        # remote branch is GONE (deleted by a human, cleanup automation, or a preserve that
        # never landed) we FALL BACK to base instead of raising — a lost branch must degrade a
        # resume to a fresh start, never brick it into a crash-park (audit HIGH).
        #
        # BUT ONLY WHEN THE REMOTE ACTUALLY ANSWERED. A fetch that FAILED is not evidence of
        # absence, and this fallback used to accept both: on a private repository the tokenless
        # cache origin fails for want of a password, the branch reads as "gone", the resume
        # starts from base — and `publish_branch` then force-pushes that over the open PR,
        # DESTROYING the work it was sent to repair. Anything not positively identified as
        # "the remote has no such ref" raises, naming the real git error (credential scrubbed).
        # Same asymmetry the impediment classifier uses: unknown never degrades toward acting.
        start = base_branch
        # WHAT THE FIRST PUSH MAY REPLACE (#11, `Workspace.lease`): nothing on a fresh start, the
        # fetched tip on a resume. None when the remote is this repository: the branch is its own
        # ref, and a push of it to itself replaces nothing.
        lease: str | None = None if _is_this_repo(remote_url, repo_path) else ""
        if keep:
            # NOTHING IS FETCHED. The branch is in this repository already, and a fetch would write
            # `refs/remotes/origin/<branch>` into a repository that has no `origin` — inventing a
            # remote-tracking ref for a remote that does not exist.
            if not _branch_exists(repo_path, branch):
                log.warning("BEEVERFORGE_BRANCH_GONE %s is not in %s — this resume starts fresh "
                            "from %s instead of continuing preserved work",
                            branch, repo_path, base_branch)
                keep = False
        elif checkout_existing:
            tip, out = self._brought_in(branch, repo_path, base_branch, remote_url)
            if tip:
                start, lease = self._tracked(repo_path, branch, tip), tip
            elif _remote_has_no_such_branch(out):
                log.warning("BEEVERFORGE_BRANCH_GONE %s is not on the remote — this resume starts "
                            "fresh "
                            "from %s instead of continuing preserved work", branch, base_branch)
            else:
                raise RuntimeError(
                    f"could not ask the remote for {branch!r}, so this workspace cannot start "
                    f"from the open PR's branch: {_redact(out).strip()[:300]}")
        # THE BASE THE CARD NAMED MAY NOT BE IN THIS CLONE (#354). The worker's clone is synced to
        # the manifest's base, and a card's `base_branch` — stacked work, starting from a
        # predecessor still in review — was never fetched into it, so `worktree add` died on
        # "invalid reference" and the job never started from the base it was given. On a hosted
        # forge the base is read from the forge right after (`_read_the_forges_base`), so the
        # worktree only needs a commit to be cut from until then; with no forge (the repository IS
        # the remote) there is nowhere else to read it, and a base the repository lacks is refused
        # by name. NEVER ANOTHER BASE INSTEAD: running against a base the card did not name is the
        # defect.
        placeholder = False
        if not keep and start == base_branch and not _resolves(repo_path, base_branch):
            if not remote_url or _is_this_repo(remote_url, repo_path):
                raise RuntimeError(no_such_base(base_branch, str(repo_path)))
            start, placeholder = "HEAD", True
        # `-b` CREATES the branch and fails when it already exists, which is exactly the case
        # `keep` describes: the branch is here and holds the work, so the worktree checks it out
        # rather than making a second one over the base.
        # `--no-track`: cut from `origin/<branch>`, git would write the new branch's upstream into
        # the configuration every job on this repository shares, where a read-only pass of another
        # job is watched for changes (#525). Nothing here reads an upstream.
        add = (["worktree", "add", str(wt), branch] if keep
               else ["worktree", "add", "--no-track", "-b", branch, str(wt), start])
        # THE BOX MARKS ITS OWN ADD (#746, option A, chosen 2026-10-18). Git writes
        # `<admin>/locked` = `initializing\n` before the checkout and unlinks it after; a box killed
        # in between (SIGKILL of its process group, OOM, power loss, or `_run`'s timeout, which
        # kills the git parent only; its `reset --hard` child finishes on 2.43.0 and dies with the
        # closed pipes on 2.55.0, measured 2026-10-19) leaves the tree
        # registered and locked, byte for byte what a person's `git worktree lock --reason
        # initializing` leaves (2.34.1, 2.43.0 and 2.47.3, measured). The mark, written BEFORE the
        # add and removed only once `_run` returned, is what tells the box's own interrupted add
        # from a person's lock. Never in a `finally`: a `TimeoutExpired` is exactly the case the
        # mark must outlive.
        # THE BOX MAKES ITS PATH ITSELF, RIGHT BEFORE THE ADD (#124, review of 4b54732). The check
        # above reads the path with `lstat`, and git creates it only at the add: in between,
        # `branch -D` runs, and a hosted resume's fetch (180 s timeout), so a link that appeared
        # in that window was still written through. `os.mkdir` never follows a final link and
        # fails on anything at the path; git accepts the empty directory it makes on every door,
        # and a rerun reads one left behind as free (`_what_is_at`). What it met is read again
        # and refused by name before git runs; any other failure to make it refuses too.
        made = False
        try:
            os.mkdir(wt)
            made = True
        except FileExistsError:
            try:
                taken = _what_appeared_at(wt, trees)
            except OSError as exc:
                raise RuntimeError(path_not_made(branch, str(_where(wt)), error=exc)) from exc
            if taken is not None:
                what, owner, locked = taken
                raise RuntimeError(path_taken(branch, str(_where(wt)), repo=str(repo_path),
                                              what=what, owner=owner, locked=locked)) from None
        except OSError as exc:
            raise RuntimeError(path_not_made(branch, str(_where(wt)), error=exc)) from exc
        mark = _write_mark(repo_path, wt)
        rc, out = _run(["git", "-C", str(repo_path), *add],
                       env=_in_gits_own_words(self.extra_env))
        _unlink_mark(mark)
        if rc != 0:
            # Somebody may have checked the branch out between the read above and this add,
            # or the read may have failed; the porcelain is asked once more before git's
            # sentence is passed on.
            if made:
                _remove_if_empty(wt)
            held = _holder(repo_path, branch)
            if held is not None:
                raise _branch_held_elsewhere(branch, held, repo_path=repo_path, rebuilt=rebuilt,
                                             ours=wt)
            raise RuntimeError(f"worktree add failed: {out}")
        # THIS WORKTREE IS A JOB'S, AND THE REPOSITORY CACHE MUST KNOW IT (#747). For a
        # project registered by clone URL `repo_path` is the cache's served checkout, so the
        # job's admin directory, branch and objects live in the served `.git`. A sync that
        # found the base moved swapped that tree into `.trash/<key>~<hex>`, and every git
        # command in the job then exited 128, `fatal: not a git repository:
        # <root>/<key>/.git/worktrees/<name>` — the push included (82500f9, git 2.43.0). The
        # marker goes into THIS worktree's own admin directory and nowhere else, right after
        # the add, so the forge read below is covered and its `worktree remove --force` on
        # failure takes the marker with it.
        try:
            gitworktrees.mark_as_job(wt)
        except OSError as exc:
            # the job still starts: refusing it would cost the work the marker protects
            log.warning("could not mark %s as a running job's worktree (%s) — a repository "
                        "cache sync may swap the checkout it stands on while it runs",
                        wt, exc)
        return keep, start == base_branch or placeholder, lease

    def prepare_tip(
        self, *, repo_path: Path, base_branch: str, branch: str, remote_url: str | None = None,
    ) -> Workspace:
        """Check the branch's TIP out, detached, for a pass that writes nothing: a re-review (#55).

        A READ NEEDS THE TIP, NOT THE BRANCH. `prepare` refuses a branch another working tree holds
        (#623), and that is right for a pass that commits: a commit made on a detached checkout
        would miss the pull request's branch. A re-review only reads the diff, and `worktree add
        --detach` is allowed while a person has the branch out in their review tree, so nobody is
        asked to close it for a read that could run anyway. No holder is asked for that reason.

        NOTHING OF THE BRANCH IS WRITTEN. No `branch -D`, no `-b`, no reset of the branch, and on a
        failed forge read no `branch -D` on the way out either: the only thing this adds and
        removes is the box's own `wt`. On a hosted forge the tip is fetched as the continuing door
        fetches it, into `refs/remotes/origin/<branch>`, and the diff is measured from where it
        left the forge's base.

        OPTIONAL BY DESIGN, as `guidelines_path`: callers ask through `getattr`, and a box without
        it goes through `prepare`, which holds."""
        self._repo_root = repo_path
        self._origin = _origin_of(repo_path)
        self._git_dir = _common_dir(repo_path)
        tip = tree_path(self.root, repo_path, branch)
        tip.parent.mkdir(parents=True, exist_ok=True)
        trees = self._clear_our_own(repo_path, tip)
        taken = _what_is_at(tip) if trees is not None else None
        if taken is not None:
            what, owner, locked = taken
            raise RuntimeError(path_taken(branch, str(_where(tip)), repo=str(repo_path),
                                          what=what, owner=owner, locked=locked))
        here = _is_this_repo(remote_url, repo_path)
        # UNDER THE CACHE KEY'S LOCK, the fetch, the add and the mark (#91, `_cache_key_held`):
        # the add starts from the `origin/<branch>` the fetch wrote, so both go into one tree.
        with _cache_key_held(repo_path):
            start = base_branch
            if here:
                if _branch_exists(repo_path, branch):
                    start = f"refs/heads/{branch}"
                else:
                    log.warning("BEEVERFORGE_BRANCH_GONE %s is not in %s — this review reads %s "
                                "instead of the pull request's branch", branch, repo_path,
                                base_branch)
            else:
                pushed, said = self._brought_in(branch, repo_path, base_branch, remote_url)
                if pushed:
                    start = self._tracked(repo_path, branch, pushed)
                elif _remote_has_no_such_branch(said):
                    log.warning("BEEVERFORGE_BRANCH_GONE %s is not on the remote — this review "
                                "reads %s instead of the pull request's branch", branch,
                                base_branch)
                else:
                    raise RuntimeError(
                        f"could not ask the remote for {branch!r}, so this workspace cannot start "
                        f"from the open PR's branch: {_redact(said).strip()[:300]}")
            own_mark = _write_mark(repo_path, tip)
            rc, said = _run(["git", "-C", str(repo_path), "worktree", "add", "--detach", str(tip),
                             start], env=_in_gits_own_words(self.extra_env))
            _unlink_mark(own_mark)
            if rc != 0:
                raise RuntimeError(f"worktree add failed: {said}")
            try:
                gitworktrees.mark_as_job(tip)
            except OSError as exc:
                log.warning("could not mark %s as a running review's worktree (%s) — a repository "
                            "cache sync may swap the checkout it stands on while it runs",
                            tip, exc)
        base_commit = None
        if remote_url and not here:
            base_commit = self._read_the_forges_base(
                repo_path=repo_path, wt=tip, base_branch=base_branch, branch=branch,
                remote_url=remote_url, from_base=False, drop_branch=False)
        stands = base_commit or (rules_at_fork(repo_path, base_branch, branch) if here else None)
        return Workspace(path=tip, host_path=tip, branch=branch, base_branch=base_branch,
                         base_commit=base_commit, bases=(stands,) if stands else ())

    def _brought_in(self, branch: str, repo_path: Path, base_branch: str,
                    remote_url: str | None) -> tuple[str, str]:
        """`branch` as the forge holds it, its objects now in `repo_path`: `(the commit, "")`, or
        `("", git's words)`. NEVER A FETCH RUN IN `repo_path` (#400): an earlier job on it could
        write its configuration, and the forge's credential went wherever an `insteadOf` there
        said. With no forge URL it is the person's own `origin`, through the door the push uses."""
        if self._git_dir is None:
            raise RuntimeError(
                f"could not read the git directory of {repo_path}, so {branch!r} cannot be fetched "
                "into it — check that it is a git repository the worker can read")
        return bring_a_branch_in(
            branch, git_dir=self._git_dir, target=remote_url or self._origin or "origin",
            have=[_tip(repo_path, ref) for ref in (
                "HEAD", f"refs/heads/{base_branch}", f"refs/remotes/origin/{base_branch}",
                f"refs/remotes/origin/{branch}")],
            run=_run, redact=_redact,
            ambient_env=None if remote_url else _scrubbed_env(self.extra_env))

    @staticmethod
    def _tracked(repo_path: Path, branch: str, commit: str) -> str:
        """`origin/<branch>` put at `commit`, as the fetch used to leave it, and its short name."""
        rc, out = _run(["git", "-C", str(repo_path), "update-ref",
                        f"refs/remotes/origin/{branch}", commit])
        if rc != 0:
            raise RuntimeError(f"fetched {branch!r} from the remote, but could not record it in "
                               f"{repo_path}: {out.strip()[:300]}")
        return f"origin/{branch}"

    @staticmethod
    def _clear_our_own(repo_path: Path, wt: Path) -> list[gitworktrees.WorkingTree] | None:
        """Remove the box's own worktree at `wt`, registration and directory, and answer the
        working trees it read (`None`: the list could not be read), so `prepare` does not ask git
        for them again. Nothing else is removed, pruned or forced.

        ITS OWN IS WHAT THIS REPOSITORY LISTS AT `wt`, OR WHAT IT HAS FORGOTTEN THERE (#746). A
        tree git no longer lists stays on disk, and `worktree add` over it fails with `fatal:
        '<wt>' already exists` (rc 128, 2.34.1 and 2.43.0). The common cause is the repository
        cache: `RepoCache._publish` replaces the served checkout with a snapshot that has no
        `.git/worktrees/`, so every tree the box made from the old one is forgotten at once. Such a
        directory is removed only when `wt/.git` names THIS repository's `<common>/worktrees/` and
        the list, read, does not list `wt` (`_a_tree_this_repository_forgot`).

        ANYTHING ELSE AT `wt` IS LEFT ALONE. The default root is `.beeverforge-worktrees` in the
        repository cache, beside the served checkouts and the same root a job's box gets, shared by
        every project the process serves, so `wt` can be another repository's worktree of a branch
        with the same name, or a person's directory; `prepare` refuses by name over it rather than
        this deleting it. A job's branch can meet that case; a proof's no longer does, since each
        key proves on a branch of its own (`box_probes`), and a second proof of one key, which
        would take the first one's live tree for its own here, is refused before it reaches
        `prepare` (#745)."""
        if wt.is_symlink():
            # A LINK AT `wt` IS NEVER THE BOX'S OWN: git lists the real path and `_same_dir`
            # resolves through the link, and `worktree remove --force <link>` removes the linked
            # tree it names (rc 0, 2.43.0). `prepare` refuses it by name below.
            return _working_trees(repo_path)
        trees = _working_trees(repo_path)
        if trees is None:
            # Could not read the list: remove by our own path, whether or not its directory is
            # still there (rc 0 on a missing one). Git removes only a working tree of THIS
            # repository, so the path names nothing but ours. A forgotten tree is NOT removed
            # here: unread is not "not listed" (engineering lessons §2).
            _run(["git", "-C", str(repo_path), "worktree", "remove", "--force", str(wt)])
            return None
        kept = False
        for tree in trees:
            if not tree.main and _same_dir(tree.path, wt):
                if tree.locked:
                    # A LOCK IS A PERSON'S "KEEP THIS" (review of 268c726) UNLESS IT IS THE BOX'S
                    # OWN ADD, INTERRUPTED (#746). Git's own `worktree add` locks the tree while it
                    # checks out, so the platform does lock a tree, for that long; one killed then
                    # leaves the lock for good. It is the box's only when git's lock bytes are
                    # `initializing\n` AND the box's mark names this repository and `wt`: the bytes
                    # alone are also what `git worktree lock --reason initializing` writes. Any
                    # other lock is left as it is: one `--force` refuses it anyway (rc 128, 2.34.1
                    # and 2.43.0), and the `rmtree` below then deleted what they kept and the
                    # refusal said nothing was touched. `_holder` names it, unlock first.
                    if not _an_add_this_box_never_finished(repo_path, wt, tree):
                        log.warning("the box's own tree %s is locked — left as it is", tree.path)
                        kept = True
                        continue
                    log.warning("the box's own tree %s was left by its own worktree add, "
                                "interrupted (locked 'initializing', marked) — removed", wt)
                    rc, out = _run(["git", "-C", str(repo_path), "worktree", "unlock",
                                    tree.path])
                    if rc != 0:
                        log.warning("could not unlock the box's own tree %s (%s) — left as it "
                                    "is", tree.path, out.strip())
                        kept = True
                        continue
                _run(["git", "-C", str(repo_path), "worktree", "remove", "--force", tree.path])
                # what a failed remove left on disk is ours too: git listed it as this box's tree
                if wt.exists():
                    shutil.rmtree(wt, ignore_errors=True)
        if _a_tree_this_repository_forgot(repo_path, wt, trees):
            log.warning("the box's own tree %s is one git has forgotten (its .git file names "
                        "this repository, which no longer lists it) — removed", wt)
            shutil.rmtree(wt, onexc=_say_what_was_not_removed)
        # THE BOX'S OWN MARK GOES WITH ITS TREE, and only its own: the root is shared, and a mark
        # naming another repository is that repository's interrupted add, which only its own box
        # can prove (as measured 2026-10-18). Kept while a locked tree it may prove stays.
        if not kept and _a_mark_of(repo_path, wt):
            _unlink_mark(_add_mark(wt))
        return trees

    def _read_the_forges_base(self, *, repo_path: Path, wt: Path, base_branch: str, branch: str,
                              remote_url: str, from_base: bool,
                              drop_branch: bool = True) -> str | None:
        """Read `base_branch` from the FORGE, cut a new job from it, and answer the commit the
        workspace's diff is measured from (#168).

        THE LOCAL BASE IS WHATEVER WAS LAST FETCHED. On a hosted forge a project registered by
        path points at somebody's clone, and nothing here fetched it: measured on the first day
        of the deployment that reported this, the clone was already a merge behind the forge's
        `main`. Every new card was then planned, written, validated and reviewed against code that
        was no longer on the base, and its pull request opened against the real one — with
        conflicts, or with the merged change missing from everything the gates had proved.

        ITS OBJECTS COME INTO THIS REPOSITORY, AND NO REF IS WRITTEN. The commit is told to this
        call alone (`_brought_in`), so two jobs on the same repository cannot read each other's —
        where a shared `refs/remotes/origin/<base>` would have two concurrent fetches contend for
        its lock, and would move a tracking ref in a clone whose `origin` may not even be this
        forge. The person's `main`, their `origin/main` and their working tree stay where they
        were; the job's own branch is the only ref that moves. The credential in the URL does not
        stay behind for the agent to read: the fetch runs in a repository of the host's, gone
        before this returns.

        A NEW JOB IS RESET ONTO IT; A REOPENED PULL REQUEST IS NOT. A branch fetched back for a
        repair or a review pass is the work, and its diff is measured from where it left the base
        (`merge-base`), which is what the forge itself shows as the pull request's change — not
        what separates it from a base that has moved on since.

        A FETCH THAT FAILS STOPS THE JOB, NAMING WHY. Falling back to the local base is the
        defect itself, arriving silently. And nothing after `prepare` can succeed without the
        forge anyway — the job ends by pushing to it — so refusing here costs nothing the job
        could have kept, and it refuses before an agent has spent anything. The half-made worktree
        and branch are removed first, so a retry starts clean."""
        wp = str(wt)
        try:
            base, out = self._brought_in(base_branch, repo_path, base_branch, remote_url)
        except Exception:
            # THE FETCH ANSWERS WITH WORDS, AND CAN ALSO RAISE (review of #1388): the host's
            # repository could not be made, or the repository's git directory is unknown. The
            # worktree was added and marked as a job's before this read, and a marker is live for
            # a day, so it would hold the cache's swap of the served checkout for that long.
            self._forget_the_half_made(repo_path, wp, branch, drop_branch)
            raise
        read, rc = bool(base), 0 if base else 1
        if read and from_base:
            rc, out = _run(["git", "-C", wp, "reset", "--hard", "--quiet", base],
                           env=_scrubbed_env(self.extra_env))
        if rc != 0:
            self._forget_the_half_made(repo_path, wp, branch, drop_branch)
            # THE STEP THAT FAILED IS THE ONE NAMED (review of #355). The fetch and the reset share
            # `rc`/`out`, and a reset that failed used to be read as the forge's answer and said as
            # "could not read … from the forge" — naming a fetch that had in fact succeeded.
            if read:
                raise RuntimeError(
                    f"read {base_branch!r} from the forge, but could not reset the new job's "
                    f"worktree onto it: {_redact(out).strip()[:300]}")
            if _remote_has_no_such_branch(out):
                raise RuntimeError(no_such_base(base_branch, "the forge"))
            raise RuntimeError(
                f"could not read {base_branch!r} from the forge, so this job would start from the "
                f"copy last fetched into {repo_path}, which may be behind the base its pull "
                f"request merges into. Check the forge's network and the credential this "
                f"deployment holds for it: {_redact(out).strip()[:300]}")
        rc, out = _run(["git", "-C", wp, "merge-base", base, "HEAD"])
        # No common history is a branch that never came from this base — nothing to measure from,
        # and `base_branch` is then read as it always was.
        return out.strip() if rc == 0 else None

    @staticmethod
    def _forget_the_half_made(repo_path: Path, wp: str, branch: str, drop_branch: bool) -> None:
        """The worktree a failed read leaves behind, with its job marker, and the branch made for
        it. A detached read (#55) made no branch, and the one there is theirs."""
        _run(["git", "-C", str(repo_path), "worktree", "remove", "--force", wp])
        if drop_branch:
            _run(["git", "-C", str(repo_path), "branch", "-D", branch])

    def harness_path(self, name: str) -> str:
        """The bare name: this runs on the host, where the operator installed the harness and
        `PATH` is theirs to own. An absolute path here would break every local run."""
        return name

    def stage_input(self, *, workspace: Workspace, text: str) -> str | None:
        """Put `text` in a file this box can read, and return its path INSIDE the box (#326).

        WHY THE PORT DOES NOT GROW A METHOD FOR THIS. Every command reaches a box as one shell
        string, so a prompt reaches it as an argv element — and Linux caps a single argument at
        `MAX_ARG_STRLEN`, 128 KiB, whatever `ARG_MAX` says. A project whose documents are large
        therefore kills the invocation with `OSError: [Errno 7] Argument list too long` before the
        harness exists as a process. What a caller needs is a way to hand the box the TEXT and put
        only a short path on the command line (`cat <path> | harness …`).

        AN OPTIONAL CAPABILITY, REACHED BY `getattr`, exactly like `guidelines_path` above and
        `recognises_model` on the harness port. `SandboxAdapter` is `@runtime_checkable` and
        conformance lists every missing method as a finding, so a method added to the PROTOCOL is
        instantly required of the container box, a cloud box from an add-on package and every test
        double in this suite. Three agent passes died on that (#5, #8): the seam is only small
        while it stays off the port.

        OUTSIDE THE WORKSPACE, WHICH IS THE ONE THING THIS MUST NOT GET WRONG. A job commits with
        `git add -A`, so a file staged inside the checkout would be committed into the ticket's own
        pull request. It goes beside the worktrees instead, with `0600` on it, because the text is a
        prompt and a prompt carries the ticket — and `cleanup` removes what this box staged, which
        is a claim the code keeps rather than one this docstring makes (review of #349).

        `None` when the text cannot be staged; the caller then keeps whatever it does today."""
        try:
            root = self.root / _INPUT_DIRNAME
            root.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(prefix="prompt-", suffix=".txt", dir=str(root))
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.chmod(name, 0o600)
            self._staged.append(Path(name))
            return name
        except (OSError, ValueError) as exc:
            # `ValueError` IS THE UNICODE HALF (review of #349). `fh.write` raises
            # `UnicodeEncodeError` — a `ValueError` — on a lone surrogate, which is what a
            # `surrogateescape`-decoded file becomes, so it is not an invented input. The docstring
            # promises None and the caller's own command line whenever the text cannot be staged;
            # catching only OSError kept that promise for a full disk and broke it for a string.
            log.warning("could not stage %d characters for the box (%s) — the caller keeps the "
                        "command line it has", len(text or ""), exc)
            return None

    def run(self, *, workspace: Workspace, command: str, timeout: int,
            on_output: Callable[[str], None] | None = None) -> tuple[int, str]:
        """`capture_output=True` MEANT THE OUTPUT DID NOT EXIST UNTIL THE PROCESS DIED (C-39).

        A timeout is still an OUTCOME, not a crash — letting `TimeoutExpired` propagate lost the
        reason, the job parked as a generic "errored" and the tech-lead diagnosed a crash that
        never happened — but the conversion now happens inside `run_and_stream`, in one place for
        both local boxes, with whatever the process had already written kept either way.

        `errors="replace"` is new and deliberate: `text=True` alone decodes strictly, so a single
        stray byte anywhere in four hours of agent output raised `UnicodeDecodeError` out of the
        sandbox — losing the entire pass to a mojibake character in a filename.

        A JOB'S BOX STARTS EACH COMMAND IN A PROCESS GROUP OF ITS OWN (#44), and only a job's: the
        one exception to the same-group rule `base.run_and_stream` states at its wall. A person's
        `stop` has to end the agent pass and everything the harness spawned, and only a group of
        its own can be killed whole without killing the worker; `self.stop` kills it
        (`stopping.Stop.request`). What the shared group gave — a signal sent to the worker's whole
        group (a terminal's Ctrl-C) reaching the harness — is given back on a graceful shutdown by
        the worker's own cancel, which the activity treats as a stop
        (`activities._the_work_must_end`); a worker killed with SIGKILL orphans the harness, as a
        box in the shared group always could. A box with no stop (every judging role) is unchanged.

        …AND MARKED, AND GIVEN A TEMPORARY DIRECTORY OF ITS OWN (review of #453). A job's command
        carries its stop's mark (`stopping.MARK_VAR`), which a descendant in a session of its own
        still inherits and the stop kills by; and `TMPDIR` names `tmpdir_of(workspace, stop)`,
        beside the worktree: the job's `job_tmpdir`, which `cleanup` removes with it — so a test
        run SIGKILLed by a stop, whose own `finally` never runs, leaves nothing in `/tmp` — or, for
        a stop LENT to the command (a product turn's), one named by its mark, which the lender
        removes when the command ends (a worker killed meanwhile leaves it beside the view). Made
        here, before the command, so it exists for the first one. A tool that ignores `TMPDIR`, or
        a harness that sets its own for the commands it runs (Claude Code does, measured), writes
        where it always did.
        """
        stop = self.stop
        fed = package_feeds.for_a_command(self, workspace)
        started = self._started = Started(stop) if stop is not None else None
        env = {**fed, **_scrubbed_env(self.extra_env)}
        # A PASS NEVER OUTLIVES THE TOKEN IT CARRIES (#1236): the harness reads it once, at start.
        timeout, bound = foundry.bound_pass(timeout, env.get(foundry.AUTH_TOKEN_ENV))
        if stop is not None:
            tmp = tmpdir_of(workspace, stop)
            tmp.mkdir(parents=True, exist_ok=True)
            env.update(started.env(), TMPDIR=str(tmp))
        if handed := self.handed:
            env.update(handed.environment())
        proc = subprocess.Popen(
                self.prologue + command, shell=True, cwd=workspace.path,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", bufsize=1,
                env=env, **own_group(stop),
        )
        if started is not None:
            started.proc = proc
        with adopted(stop, proc):
            return foundry.said_at_the_wall(run_and_stream(
                proc, command=command, timeout=timeout, buffer=self._output, on_output=on_output,
                mask=package_feeds.withholding(fed),
                clean=handed.withhold if handed else None,
                end=started.end if started is not None else None,
            ), bound)

    def end_what_it_left(self) -> str:
        """End what the last command left running (#455, `base.run_the_pass`): "" when nothing of
        it is, which is also every box with no stop, else what is wrong."""
        if self._started is None or self._started.end():
            return ""
        return "a process was still there after it was killed"

    def setup_left(self, *, workspace: Workspace, handed: Handed) -> str:
        """What still holds the credential `setup:` was handed, or "" (#570): in the checkout, its
        repository's git directory, the job's `TMPDIR` and where this user's tools write."""
        return left_on_this_machine(
            handed, (workspace.path, self._git_dir, job_tmpdir(workspace)))

    def tail(self) -> list[str] | None:
        """Never None: a local subprocess's pipe is the shortest read there is, and this box says
        so as `streams=True` in the registry. The two answers are one claim — see the guard in
        `tests/test_the_box_transmits_while_it_runs.py` that checks the trait against the box."""
        return self._output.take()

    @staticmethod
    def _in_home(relative: str) -> Path | None:
        """`$HOME/relative`, or None when `relative` is not a plain relative path — the same rule
        the container box applies, because the two boxes must not disagree about what a caller is
        allowed to name (`..` would reach outside the harness's own state)."""
        rel = (relative or "").strip()
        if not rel or rel.startswith("/") or ".." in Path(rel).parts:
            log.warning("refusing %r as a path inside HOME — it must be relative and must not "
                        "climb out of it", relative)
            return None
        return Path.home() / rel

    @staticmethod
    def _no_symlinks(directory: str, names: list[str]) -> list[str]:
        """Symlinks are dropped rather than followed. A harness home can hold links into the
        checkout or into the operator's own dotfiles, and restoring one into the NEXT box would be
        a persistence channel — the property the session snapshot has always had, kept here now
        that the copy happens through the box instead of through a tar."""
        return [n for n in names if (Path(directory) / n).is_symlink()]

    def export_home_dir(self, *, workspace: Workspace, relative: str, dest: Path) -> bool:
        """See the port. This box IS the host, so the transfer is a copy — but still a COPY, not a
        path handed out: the caller archives and stores what it is given, and a directory the
        harness is still writing to would otherwise change underneath it."""
        src = self._in_home(relative)
        if src is None or not src.is_dir():
            return False
        try:
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dest, symlinks=False, ignore=self._no_symlinks)
        except OSError as exc:
            log.warning("could not copy %s out of the worktree box (%s)", relative, exc)
            return False
        return dest.is_dir()

    def import_home_dir(self, *, workspace: Workspace, src: Path, relative: str) -> bool:
        """See the port. MERGES — on this box HOME belongs to the process, not to the job."""
        target = self._in_home(relative)
        if target is None or not src.is_dir():
            return False
        try:
            target.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, target, symlinks=False, ignore=self._no_symlinks,
                            dirs_exist_ok=True)
        except OSError as exc:
            log.warning("could not copy %s back into the worktree box (%s)", relative, exc)
            return False
        return target.is_dir()

    def diff_paths(self, *, workspace: Workspace) -> list[str] | None:
        since = workspace.diff_base_now(lambda commit: _run(
            ["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=workspace.path)[0] == 0)
        rc, out = _run(["git", "diff", "--name-only", f"{since}..HEAD"], cwd=workspace.path)
        if rc != 0:
            # NONE, NOT `[]` (#251): a missing base ref, a pruned object, a timeout — see the
            # port. An empty list here says the change touched nothing, which three gates read.
            log.warning("could not read the diff of %s against %s (exit %s): %s",
                        workspace.branch, since, rc, out.strip()[:200])
            return None
        return [ln for ln in out.splitlines() if ln.strip()]

    def publish_branch(self, *, workspace: Workspace, remote_url: str | None = None) -> None:
        # push to the authenticated bot remote if given, else the shared origin.
        # FORCED, BUT ONLY OVER WHAT THIS WORKSPACE SAW (#11): a rebased branch, or a repair
        # pass's second push, is not a fast-forward, so the push must be able to replace. What it
        # may replace is the lease — the tip `prepare` started from, then the tip it pushed itself
        # — so a commit a person put on the branch, or one an earlier park preserved there for a
        # Resume, is refused by name (`PushRefused`) instead of replaced; the machine then keeps
        # it (`keep_remote_tip`) and pushes again (`JobRunner._publish`). A plain `--force` was
        # written for "this branch is only ever the bot's", and a park that pushes and names the
        # branch for a person to fix by hand made that false.
        #
        # NEVER FROM THE WORKSPACE'S OWN GIT DIRECTORY (#386): the pass can write its config, and a
        # push run there reads it — `insteadOf` sends the push elsewhere, `core.sshCommand` runs.
        # The push goes from a repository the host makes for it (`host_push`), and `origin` is the
        # one this box read before the pass ran (`prepare`), never the one the pass may have set.
        #
        # THE FORGE DOOR READS NO CONFIGURATION BUT THE HOST REPOSITORY'S (review of #403): the job
        # runs as this user, with this HOME, so the user's git and ssh configuration are its to
        # write too. The ambient door is the person's own push and keeps them, in the workload's
        # own environment, so whatever they name runs with nothing the job does not already hold.
        target, git_dir, ambient_env = self._push_from(workspace, remote_url)
        pushed = push_from_the_hosts_own_repository(
            git_dir=git_dir, branch=workspace.branch, target=target, run=_run,
            redact=_redact, ambient_env=ambient_env, lease=workspace.lease)
        if workspace.lease is not None:
            workspace.lease = pushed

    def _push_from(self, workspace: Workspace,
                   remote_url: str | None) -> tuple[str, Path, dict[str, str] | None]:
        """Where this box pushes, the git directory it pushes from — both settled in `prepare`,
        before the pass ran, never anything the pass may have set (#386) — and the door's
        environment: None for the forge's URL, the workload's own scrubbed one for the person's
        `origin`. One answer for the push and for keeping the remote's tip (#11)."""
        target = remote_url or self._origin
        if not target:
            raise RuntimeError(
                f"push failed: {self._repo_root} has no origin to push {workspace.branch!r} to "
                "and no forge URL was given — register the project with a forge, or add an "
                "origin to the repository")
        if self._git_dir is None:
            raise RuntimeError(
                f"push failed: the git directory of {self._repo_root} could not be read when the "
                f"box was prepared, so there is nothing to push {workspace.branch!r} from — check "
                "that the repository is a git repository the worker can read, then run the job "
                "again")
        return target, self._git_dir, None if remote_url else _scrubbed_env(self.extra_env)

    def keep_remote_tip(self, *, workspace: Workspace, remote_url: str | None = None) -> str:
        """The remote's tip of the branch, kept on a branch of its own before a push replaces it
        (`host_push.keep_the_remote_tip`, #11), from the host's own repository and through the
        same door as the push. OPTIONAL BY DESIGN: a box without it holds on a refusal."""
        target, git_dir, ambient_env = self._push_from(workspace, remote_url)
        kept, workspace.lease = keep_the_remote_tip(
            git_dir=git_dir, branch=workspace.branch, target=target, run=_run, redact=_redact,
            ambient_env=ambient_env)
        return kept

    def bring_the_base(self, *, workspace: Workspace, base: str,
                       remote_url: str | None = None) -> tuple[str, str]:
        """The tip of `base` on the remote, and the commit of it the branch stands on, with their
        objects in the job's repository (`host_base`, #1303), through the same door as the push.
        OPTIONAL BY DESIGN, as `keep_remote_tip`: a box without it gets no pass on a conflict."""
        from beeverforge.adapters.sandbox.host_base import bring_the_base_in

        target, git_dir, ambient_env = self._push_from(workspace, remote_url)
        return bring_the_base_in(
            git_dir=git_dir, branch=workspace.branch, base=base, target=target, run=_run,
            redact=_redact, ambient_env=ambient_env)

    def kept_after_cleanup(self, *, workspace: Workspace) -> Path | None:
        """The repository that still holds `workspace`'s branch once `cleanup` has run (#11): the
        one the worktree was added to. `cleanup` removes the worktree and not the branch, so the
        commits on it stay there — until the next `prepare` of the same branch deletes it
        (`branch -D`). OPTIONAL BY DESIGN, as `guidelines_path`: asked through `getattr`, and a box
        without it is one where nothing survives."""
        return self._repo_root

    def credentials_in_reach(self, *, named: tuple[str, ...] = ()) -> dict[str, str]:
        """`{name: value}` of every variable a command this box runs can read that may hold a
        credential (#11), for a caller that prints what such a command said.

        THIS BOX STARTS FROM THE WORKER'S WHOLE ENVIRONMENT (`_scrubbed_env`), so what reaches a
        gate is everything its deny lists do not carry — and the scrub of a printed line reads only
        credential-shaped NAMES (`product.model._SECRET_NAME`), so `AZURE_DEVOPS_PAT` or a
        project's `token_env: ACME_ADO_PAT` was printed in full. Here: the harness's own model
        credential, the project's `box.env`, every name shaped like a credential's
        (`environ.holds_a_credential`), and whatever `named` adds — the project's `token_env`
        names, which can be called anything. OPTIONAL BY DESIGN, as `kept_after_cleanup`."""
        from beeverforge.adapters.sandbox.container import _AUTH_ENV_VARS
        from beeverforge.environ import holds_a_credential

        asked = {*named, *self.extra_env, *_AUTH_ENV_VARS}
        return {name: value for name, value in _scrubbed_env(self.extra_env).items()
                if value and (name in asked or holds_a_credential(name))}

    def rebase_onto_base(
        self, *, workspace: Workspace, base: str, remote_url: str | None = None
    ) -> str:
        # Framework-side (host creds), like publish_branch: fetch the latest base and, if the
        # branch is behind it, rebase onto it. Returns "up_to_date" (base already an ancestor
        # → nothing to do), "rebased" (moved onto newer base → caller must re-validate), or
        # "conflict" (textual conflict → the workspace is as it was, for a human).
        #
        # NEVER IN THE WORKSPACE'S OWN GIT DIRECTORY (#400), for the reason `publish_branch` gives:
        # the pass can write its config, and a fetch run there took the credential wherever its
        # `insteadOf` said. The host replays the branch in a repository of its own, through the
        # push's door, and the workspace is moved by a command run as the job.
        with said_of_the_rebase():
            target, git_dir, ambient_env = self._push_from(workspace, remote_url)
            status, commit, onto = rebase_in_the_hosts_own_repository(
                git_dir=git_dir, branch=workspace.branch, base=base, target=target, run=_run,
                redact=_redact, ambient_env=ambient_env)
            if status == "rebased":
                bring_the_workspace_to(commit, sandbox=self, workspace=workspace, onto=onto,
                                       git_dir=git_dir, redact=_redact)
        return status

    def cleanup(self, *, workspace: Workspace) -> None:
        # WHAT THIS BOX STAGED GOES WITH IT (review of #349). The docstring above said the prompt
        # goes "beside the worktrees — the directory this box already owns and already removes",
        # and nothing removed it: every staged prompt, each carrying its ticket, stayed on the
        # machine for good. A claim in a docstring that no code keeps is the thing this repository
        # hunts; the container's half needed nothing, because the file dies with the container.
        for staged in self._staged:
            try:
                staged.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("could not remove the staged prompt %s (%s) — it carries a ticket, so "
                            "it is worth removing by hand", staged, exc)
        self._staged.clear()
        if self._repo_root:
            _run(
                ["git", "-C", str(self._repo_root), "worktree", "remove", "--force",
                 str(workspace.path)]
            )
        # A LOCK IS A PERSON'S "KEEP THIS" (#623, review of 83973c2): one `--force` refuses a
        # locked tree, and the `rmtree` deleted it anyway. Git's own add locks the tree while it
        # checks out (#746), but a workspace `cleanup` receives is one whose add returned, so a
        # lock here is still a person's; nothing here removes one.
        locked = self._repo_root is not None and any(
            t.locked and _same_dir(t.path, workspace.path)
            for t in (_working_trees(self._repo_root) or []))
        if locked:
            log.warning("the box's own tree %s is locked — left as it is", workspace.path)
        elif workspace.path.exists():
            shutil.rmtree(workspace.path, ignore_errors=True)
        # THE JOB'S `TMPDIR` GOES WITH ITS TREE (review of #453), locked or not: it is never a
        # person's, and it holds what a killed test run never got to remove
        shutil.rmtree(job_tmpdir(workspace), ignore_errors=True)
