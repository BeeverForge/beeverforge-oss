"""What the host fetches for a job, and its rebase before a merge, from a git directory the host
owns (#382, #400).

THE REBASE READ THE JOB'S CONFIGURATION WITH THE FORGE'S CREDENTIAL IN HAND. It ran `fetch` and
then `rebase` in the repository the job works in, after the job ran. A job can write that
repository's `.git/config`, so `url.<base>.insteadOf` sent the authenticated fetch wherever the
job chose, and `core.fsmonitor`, a filter, a merge driver or (on the container box) a hook named
there ran on the host. Turning hooks off reaches none of the rest, and no `-c` overrides a key
whose name the job picks. `host_push` had already settled this for the push (#386), so the rebase
goes the same way.

TWO HALVES, EACH WHERE ITS CONFIGURATION BELONGS:

  * THE HOST fetches the base, decides whether the branch is behind it and replays the job's
    commits, all in the bare repository `host_push` makes for one call, which borrows the job's
    objects and reads none of its configuration. The replay runs in a checkout beside it, under
    the host's own configuration alone, so a filter or a merge driver the tree's `.gitattributes`
    names is one nobody defined: git merges the text and keeps the bytes. The commits are then
    written into the job's objects as one pack (`bundle unbundle`, which starts no maintenance
    there). Nothing in the job's repository has moved yet: a conflict, or any failure, leaves it
    as it was.
  * THE BOX brings the job's workspace to the replayed commit (`bring_the_workspace_to`), through
    the same `run` every command of the job goes through: in the container, or on the worktree box
    in the workload's own scrubbed environment. That step needs the job's configuration (a file
    kept in Git LFS is written by a filter named there), so it runs where that configuration
    reaches nothing the job does not already hold, with hooks and fsmonitor off.

THE HOST THEN READS THE BRANCH BACK, as data, and refuses a branch that is not at the commit it
replayed: what is validated and pushed next is that commit or nothing.

A FETCH BEFORE THE JOB GOES THE SAME WAY (`bring_a_branch_in`). The worktree box works in the
repository cache's served checkout, or a person's clone, which every job before this one could
write, so the branch or the base a new job starts from was asked for through whatever an earlier
job had left in that configuration. The objects go straight into that repository, and the caller
is told the commit.
"""

from __future__ import annotations

import shlex
import shutil
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from beeverforge import gitcredential, gitowner, gitpin
from beeverforge.adapters.sandbox.base import SandboxAdapter, Workspace
from beeverforge.adapters.sandbox.host_push import (
    _HOOKLESS,
    _OBJECT_NAME,
    Runner,
    _own_configuration_only,
    _read_as_data,
    _the_branchs_commit,
    _the_hosts_own_repository,
)

#: Where the fetched base is kept in the host's own repository.
_BASE = "refs/beeverforge/base"

#: How long the box may take to move the job's workspace: a checkout of what the base changed.
_MOVE_TIMEOUT = 300


def rebase_in_the_hosts_own_repository(*, git_dir: Path, branch: str, base: str, target: str,
                                       run: Runner, redact: Callable[[str], str],
                                       ambient_env: Mapping[str, str] | None = None
                                       ) -> tuple[str, str]:
    """Replay `branch` of the job's repository (`git_dir`, the common git directory) onto `base`
    as `target` holds it now. Answers `("up_to_date", "")`, `("conflict", "")`, or `("rebased",
    <commit>)` with the commit's objects in the job's repository and no ref of it moved.

    `target` and `ambient_env` are the push's door (`host_push`): the fetch reaches the remote as
    the push does. The replay reaches nothing, so it reads the host's own configuration alone
    through either door, and commits as the factory's bot (#276)."""
    with _the_hosts_own_repository(git_dir=git_dir, branch=branch, run=run, redact=redact,
                                   ambient_env=ambient_env) as (own, env, _, commit):
        _where_its_history_ends(git_dir, own)
        env = _reaching(target, env, git_dir=git_dir, ambient_env=ambient_env)
        _fetch(own, target, f"+refs/heads/{base}:{_BASE}", run=run, redact=redact, env=env,
               what=f"fetching {base!r} to rebase onto it failed")
        scratch = own.parent
        mine = _reaching(target, _as_the_bot(_own_configuration_only(scratch)), git_dir=git_dir,
                         ambient_env=ambient_env)

        def git(where: Path, *args: str, **more: str) -> tuple[int, str]:
            return run(["git", *_HOOKLESS, "-C", str(where), *args], timeout=180,
                       env={**mine, **more})

        rc, _ = git(own, "merge-base", "--is-ancestor", _BASE, commit)
        if rc == 0:
            return "up_to_date", ""
        tree = scratch / "tree"
        rc, out = git(own, "worktree", "add", "-q", "--detach", str(tree), commit)
        if rc != 0:
            raise RuntimeError(
                f"rebase failed: could not check {branch!r} out beside the host's own repository: "
                f"{redact(out).strip()[:300]} — check that the host's temporary directory is "
                "writable and has space")
        rc, out = git(tree, "rebase", _BASE)
        if rc != 0:
            # A CONFLICT IS AN UNMERGED PATH, NOT A NONZERO EXIT (#276). Nothing is aborted: the
            # checkout goes with the scratch directory, and the job's own tree was never touched.
            unmerged_rc, unmerged = git(tree, "diff", "--name-only", "--diff-filter=U")
            if unmerged_rc == 0 and unmerged.strip():
                return "conflict", ""
            raise RuntimeError(f"rebase failed: {redact(out)}")
        rc, out = git(tree, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
        replayed = out.strip()
        if rc != 0 or not _OBJECT_NAME.fullmatch(replayed):
            raise RuntimeError(f"rebase failed: could not read the replayed commit: "
                               f"{redact(out).strip()[:300]}")
        # INTO THE JOB'S OBJECTS, AND NOTHING ELSE OF ITS REPOSITORY. The bundle is unpacked by
        # the host's repository with the job's `objects` as the directory it writes to, so the
        # job's configuration is not read here either. Its own objects are named beside them: the
        # refs it holds point there.
        carried = scratch / "replayed.bundle"
        rc, out = git(tree, "bundle", "create", str(carried), "HEAD", f"^{commit}")
        if rc == 0:
            rc, out = git(own, "bundle", "unbundle", str(carried),
                          GIT_OBJECT_DIRECTORY=str(git_dir / "objects"),
                          GIT_ALTERNATE_OBJECT_DIRECTORIES=str(own / "objects"))
        if rc != 0:
            raise RuntimeError(
                f"rebase failed: could not write the replayed commits into the job's repository "
                f"{git_dir}: {redact(out).strip()[:300]} — check that the host can write there "
                "and the disk has space")
        return "rebased", replayed


def bring_a_branch_in(branch: str, *, git_dir: Path, have: Iterable[str], target: str, run: Runner,
                      redact: Callable[[str], str],
                      ambient_env: Mapping[str, str] | None = None) -> tuple[str, str]:
    """`branch` as `target` holds it now, its objects written into the repository whose common git
    directory is `git_dir` and no ref of it moved: `(the commit, "")`, or `("", git's own words)`
    when it could not be read.

    `have` is the commits that repository is known to hold (an empty one is passed over), so only
    what it lacks is sent. `target` and `ambient_env` are the push's door (`host_push`).

    NO MAINTENANCE STARTS OVER BORROWED OBJECTS. The host's repository names four refs at most, and
    a `gc` a fetch starts by itself would take every other object of that directory for garbage."""
    try:
        scratch = Path(tempfile.mkdtemp(prefix="beeverforge-fetch-"))
    except OSError as exc:
        raise RuntimeError(
            f"could not make a directory for the host's own repository to fetch {branch!r} into: "
            f"{exc} — check that the host's temporary directory is writable and has space") from exc
    try:
        own = scratch / "repo.git"
        env = _reaching(target, (dict(ambient_env) if ambient_env is not None
                                 else _own_configuration_only(scratch)),
                        git_dir=git_dir, ambient_env=ambient_env)
        # refs as files whatever the configuration prefers: they are written and read as data below
        rc, out = run(gitpin.argv([*_HOOKLESS, "init", "--bare", "-q", str(own)]),
                      env={**env, "GIT_DEFAULT_REF_FORMAT": "files"})
        if rc != 0:
            raise RuntimeError(
                f"could not make the host's own repository to fetch {branch!r} into (git init "
                f"exited {rc}): {redact(out).strip()[:300]} — check that the host's temporary "
                "directory is writable and has space")
        _where_its_history_ends(git_dir, own)
        known = own / "refs" / "beeverforge" / "have"
        known.mkdir(parents=True)
        for n, commit in enumerate(c for c in have if c):
            (known / str(n)).write_text(f"{commit}\n")
        with gitowner.upload_pack(target) as served:
            rc, out = run(gitpin.argv([
                *_HOOKLESS, "-c", "gc.auto=0", "-c", "maintenance.auto=false",
                # one pack, never loose files: a directory made for one is this process's alone
                "-c", "fetch.unpackLimit=1", "-c", "core.alternateRefsCommand=true",
                "-C", str(own), "fetch", "-q", "--no-tags", *served, "--", target,
                f"+refs/heads/{branch}:{_BASE}"]), timeout=180,
                env={**env, "GIT_OBJECT_DIRECTORY": str(git_dir / "objects")})
        if rc != 0:
            return "", out
        return (own / _BASE).read_text().strip(), ""
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def bring_the_workspace_to(commit: str, *, sandbox: SandboxAdapter, workspace: Workspace,
                           git_dir: Path, redact: Callable[[str], str]) -> None:
    """Move the job's branch, index and files to `commit`, by a command the box runs as the job,
    and read the branch back. Refused, with the workspace as it was, when it is not on the job's
    branch, holds a change that is not committed (as `git rebase` refuses it) or git cannot move
    it. The box asks first and the host reads after: what a box says is no proof.

    `--keep` is the reset that refuses to overwrite a file rather than lose it. It judges a file by
    the times the index recorded, and the `diff` before it refreshes those, so a file a gate only
    touched is no change. `core.fsmonitor=` (empty) is off on every git: before 2.36 a `false`
    there is the name of a program. `--no-ext-diff` because a program the job named, an external
    diff or a textconv, answered "nothing changed" for that `diff` (git 2.49.1 and 2.50.1; 2.43.0
    and older ask neither for `--quiet`)."""
    git = "git -c core.hooksPath=/dev/null -c core.fsmonitor="
    changed = f"{git} diff --no-ext-diff --ignore-submodules"
    ref = shlex.quote(f"refs/heads/{workspace.branch}")
    rc, out = sandbox.run(
        workspace=workspace, timeout=_MOVE_TIMEOUT,
        command=(f"[ \"$({git} symbolic-ref -q HEAD)\" = {ref} ] || {{ "
                 f"echo {shlex.quote(_off_its_branch(workspace.branch))}; exit 1; }}; "
                 f"{changed} --quiet HEAD -- || {{ "
                 f"echo 'the workspace has changes that are not committed:'; "
                 f"{changed} --name-only HEAD --; exit 1; }}; {git} reset -q --keep {commit}"))
    if rc != 0:
        raise RuntimeError(f"rebase failed: {redact(out).strip()}")
    at = _the_branchs_commit(git_dir, workspace.branch)
    if at != commit:
        raise RuntimeError(
            f"rebase failed: {workspace.branch!r} is at {at[:12]} and not at the commit it was "
            f"rebased to, {commit[:12]} — {_off_its_branch(workspace.branch)}")


def _off_its_branch(branch: str) -> str:
    return (f"the job left its workspace on something other than its branch {branch!r}; switch it "
            "back to the branch, or run the job again")


@contextmanager
def said_of_the_rebase() -> Iterator[None]:
    """`host_push` opens every refusal with `push failed:`; the same refusal met on the way to a
    rebase opens with `rebase failed:`."""
    try:
        yield
    except RuntimeError as exc:
        pushed, said = "push failed:", str(exc)
        if not said.startswith(pushed):
            raise
        raise RuntimeError(f"rebase failed:{said[len(pushed):]}") from exc


def _where_its_history_ends(git_dir: Path, own: Path) -> None:
    """Tell the host's repository where a SHALLOW clone's history stops: a person's `git clone
    --depth 1` registered by path. The commits below that line are in no object directory, and git
    stops there only where `shallow` names it; without it every walk ended in "Could not read
    <parent>". Read as data, plain object names or nothing."""
    names = (_read_as_data(git_dir / "shallow", ref="shallow", git_dir=git_dir) or "").split()
    if names and all(_OBJECT_NAME.fullmatch(name) for name in names):
        (own / "shallow").write_text("".join(f"{name}\n" for name in names))


def _reaching(target: str, env: Mapping[str, str], *, git_dir: Path,
              ambient_env: Mapping[str, str] | None) -> dict[str, str]:
    """`env`, for a git command that may ask `target` for something, through the push's door.

    The platform's credential is asked of no helper (#744). And when the job's repository is a
    PARTIAL clone (a person's `git clone --filter`, known by the `.promisor` file beside its pack),
    git is told where to ask for what that clone left out. The forge sends a changed file as a
    difference from the version the clone's commits name, and a partial clone may never have
    received that version: the fetch then ended in "unresolved deltas left after unpacking" (git
    2.50.1), and the replay needs it to merge the two sides.

    NAMED IN THE ENVIRONMENT, NEVER IN A FILE. `target` carries the forge's token, and a job on the
    worktree box runs as the worker's user: written to the host's repository's `config`, the token
    was there for it to read for as long as the rebase took (review of #1361)."""
    given = dict(env) if ambient_env is not None else gitcredential.cleared_for(target, env)
    if any((git_dir / "objects" / "pack").glob("*.promisor")):
        for key, value in (("url", target), ("promisor", "true")):
            given.update(gitcredential.appended(given, f"remote.forge.{key}", value))
    return given


def _fetch(own: Path, target: str, refspec: str, *, run: Runner, redact: Callable[[str], str],
           env: Mapping[str, str], what: str) -> None:
    """`refspec` from `target` into the host's own repository. `core.alternateRefsCommand` is
    `true` for the reason `keep_the_remote_tip` gives: git would otherwise run `for-each-ref` in
    the borrowed repository. A fetch its owner's git served (`gitowner`) fails with git's words
    first, uncut, then `what`."""
    with gitowner.upload_pack(target) as served:
        rc, out = run(gitpin.argv([*_HOOKLESS, "-c", "core.alternateRefsCommand=true", "-C",
                                   str(own), "fetch", "-q", "--no-tags", *served, "--", target,
                                   refspec]), timeout=180, env=env)
    if rc == 0:
        return
    words = redact(out).strip()
    if served and not words:
        raise gitowner.Refused(f"{what} ({rc})", "git said nothing more")
    if served:
        raise gitowner.Refused(words, detail=f"{what} ({rc})")
    raise RuntimeError(f"fetch failed: {redact(out)}")


def _as_the_bot(env: Mapping[str, str]) -> dict[str, str]:
    """A REBASE REPLAYS COMMITS AS THEIR COMMITTER (#276), and a host with no git identity refuses
    one, which read as a conflict that was not there."""
    from beeverforge.credentials import bot_identity

    bot = bot_identity()
    return {**env,
            "GIT_AUTHOR_NAME": bot.name, "GIT_AUTHOR_EMAIL": bot.email,
            "GIT_COMMITTER_NAME": bot.name, "GIT_COMMITTER_EMAIL": bot.email}
