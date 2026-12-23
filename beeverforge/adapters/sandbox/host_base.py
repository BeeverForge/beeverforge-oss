"""The base as the forge holds it now, brought into the job's repository for a merge there (#1303).

When a rebase conflicts, the base is merged into the branch in the job's box, where a builder can
resolve what conflicts. The box has no credential to fetch the base with, and git's `FETCH_HEAD`
in the job's repository is a file the job can write. So the host fetches, from the repository it
owns for one call (`host_push`), and answers the commit. The base's objects are written beside the
job's own. No ref of the job's repository is written, and none of its configuration is read.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from beeverforge import gitowner, gitpin
from beeverforge.adapters.sandbox.host_push import (
    _HOOKLESS,
    _OBJECT_NAME,
    Runner,
    _reaching,
    _the_hosts_own_repository,
)

#: Where the fetched base is kept in the host's own repository.
_BASE = "refs/beeverforge/base"

#: The fetch writes one pack into the job's objects and starts no maintenance there: the host's
#: repository names two refs, and a `gc` would take every other object for garbage.
_ONE_PACK = ("-c", "fetch.unpackLimit=1", "-c", "gc.auto=0", "-c", "maintenance.auto=false",
             "-c", "core.alternateRefsCommand=true")


def bring_the_base_in(*, git_dir: Path, branch: str, base: str, target: str, run: Runner,
                      redact: Callable[[str], str],
                      ambient_env: Mapping[str, str] | None = None) -> tuple[str, str]:
    """Fetch `base` from `target` into the objects of the job's repository (`git_dir`) and answer
    two commits: the base's tip, and the last commit of the base that `branch` stands on (the tip
    itself when the branch is on the latest base). `target` and `ambient_env` are the push's door.

    Raises RuntimeError with git's own words when the base could not be read."""
    with _the_hosts_own_repository(git_dir=git_dir, branch=branch, run=run, redact=redact,
                                   ambient_env=ambient_env) as (own, env, _, commit), \
            gitowner.upload_pack(target) as read:
        def said(what: str, answer: tuple[int, str]) -> str:
            rc, out = answer
            if rc != 0:
                raise RuntimeError(f"{what} exited {rc}: "
                                   f"{redact(out).strip()[:300] or 'git said nothing'}")
            return out.strip()

        said("git fetch", _reaching(run, gitpin.argv([
            *_HOOKLESS, *_ONE_PACK, "-C", str(own), "fetch", "-q", "--no-tags", *read, "--",
            target, f"+refs/heads/{base}:{_BASE}"]),
            {**env, "GIT_OBJECT_DIRECTORY": str(git_dir / "objects")}, timeout=180))
        here = ["git", *_HOOKLESS, "-C", str(own)]
        tip = said("git rev-parse", run(
            [*here, "rev-parse", "--verify", f"{_BASE}^{{commit}}"], env=env))
        under = said("git merge-base", run([*here, "merge-base", tip, commit], env=env))
        if not _OBJECT_NAME.fullmatch(tip) or not _OBJECT_NAME.fullmatch(under):
            raise RuntimeError(f"git did not name the commits of {base!r}: {tip[:80]} {under[:80]}")
        return tip, under
