"""What the platform does in the box when the base moved under a card and the rebase conflicted.

A rebase that conflicts is aborted by the box and answers "conflict", leaving the tree clean. That
used to end the job on a hold for a person, on a line that runs one card at a time: the card behind
it waited too. A model given the card, the change and the base resolves most of these in a minute,
so the job asks one builder pass first (`JobRunner._a_conflict_gets_a_builder_pass`).

THIS MODULE IS THE GIT THE PLATFORM RUNS ITSELF, never the builder's word for what it did: it puts
the workspace in the state "the base merged into the branch, conflicts marked", reads back which
files are left unresolved after the pass, and puts the tree back when the job gives up. Plain git
through `SandboxAdapter.run`, so the port did not widen: `rebase_onto_base` leaves `FETCH_HEAD` on
the base it fetched in every box that rebases (the worktree box in the worktree's own git
directory, the container box in the host clone the container mounts), and the box's own git reads
it. A box that does not leave it answers the merge with a refusal, and the job holds as it did.
"""

from __future__ import annotations

import logging
import re
import shlex
from dataclasses import dataclass

from beeverforge.adapters.sandbox.base import SandboxAdapter, Workspace

log = logging.getLogger(__name__)

#: The base the rebase fetched, merged into the branch and left uncommitted: the conflicts are
#: marked in the files, and the platform makes the merge commit itself (`_commit`) once it has
#: checked what the pass left.
_MERGE = "git merge --no-commit --no-ff FETCH_HEAD"

#: A conflict marker as git writes it: a line that begins with seven `<` or seven `>` and then a
#: space or its end. The `=======` line is not looked for alone: an underline of seven `=` is
#: ordinary markdown, and a real conflict always carries one of the other two.
_MARKER = r"^(<{7}|>{7})( |$)"

#: Files asked about in one command, so a long list never reaches the shell's argument limit.
_FILES_PER_COMMAND = 40

#: What a hold quotes of git's own sentence.
_SAID_CHARS = 300

#: The files no pass may change (`JobRunner._commit`): what the base changed there goes into the
#: merge as git merged it, and nothing else does.
WORKFLOWS = ".github/workflows"


def _in_the_box(
        sandbox: SandboxAdapter, ws: Workspace, command: str, what: str) -> tuple[int | None, str]:
    """One command in the box. `(None, why)` when the box raised (a timed-out daemon, a refused
    exec): the caller reads that as "could not", never as an answer."""
    try:
        return sandbox.run(workspace=ws, command=command, timeout=120)
    except Exception as exc:  # noqa: BLE001 — a box that cannot answer is a step that failed
        log.warning("BEEVERFORGE_CONFLICT_GIT_FAILED could not %s in the box (%s)", what,
                    str(exc)[:160])
        return None, str(exc)[:_SAID_CHARS]


def _words(out: str) -> str:
    return " ".join((out or "").split())[:_SAID_CHARS] or "no output"


def unmerged(sandbox: SandboxAdapter, ws: Workspace) -> list[str] | None:
    """The paths the index still holds unmerged (`git ls-files -u`), in order, or None when git
    could not be asked. NONE IS NOT "NONE LEFT": a check that could not run proves nothing."""
    rc, out = _in_the_box(sandbox, ws, "git ls-files -u -z", "list the unmerged files")
    if rc != 0:
        return None
    paths: list[str] = []
    for entry in out.split("\0"):
        # `<mode> <sha> <stage>\t<path>`; a path appears once per stage
        if "\t" in entry:
            path = entry.split("\t", 1)[1]
            if path not in paths:
                paths.append(path)
    return paths


def with_markers(sandbox: SandboxAdapter, ws: Workspace, files: list[str]) -> list[str] | None:
    """Which of `files` still hold a conflict marker line, or None when that could not be read.

    A FILE THAT IS GONE HAS NONE (a conflict resolved by deleting it). A binary file is skipped
    (`grep -I`): its conflict is read from the index by `unmerged`, which is why the pass is told
    to stage what it resolved."""
    found: list[str] = []
    for start in range(0, len(files), _FILES_PER_COMMAND):
        chunk = files[start:start + _FILES_PER_COMMAND]
        listed = " ".join(shlex.quote(f) for f in chunk)
        rc, out = _in_the_box(
            sandbox, ws,
            f"for f in {listed}; do if [ -f \"$f\" ] && grep -qEI -e {shlex.quote(_MARKER)} "
            f"-- \"$f\"; then printf '%s\\0' \"$f\"; fi; done; true",
            "look for conflict markers")
        if rc != 0:
            return None
        found += [f for f in out.split("\0") if f]
    return found


@dataclass(frozen=True)
class Started:
    """The base merged into the branch, conflicts marked, or why it could not be."""

    ok: bool
    #: The files git left in conflict. Empty with `ok` is a merge that did not conflict at all
    #: (the rebase replays the card's commits one by one and stopped on one that the whole
    #: change does not conflict with): nothing for a builder to resolve.
    files: tuple[str, ...] = ()
    #: The base's commit that was merged, read before the merge, to be found again as the merge
    #: commit's second parent.
    base_sha: str = ""
    #: The workflow files as git merged them, read BEFORE the pass (`workflow_entries`).
    workflows: str = ""
    #: git's own sentence when `ok` is false.
    said: str = ""


def fetched_base(sandbox: SandboxAdapter, ws: Workspace) -> tuple[str, str]:
    """`(the commit of the base the rebase fetched, "")`, or `("", why)` when the box's git would
    not say it.

    READ BEFORE A PASS RUNS, NEVER AFTER: what the pass wrote is measured from this commit, and a
    pass has the checkout and could point `FETCH_HEAD` at a commit that hides what it did."""
    rc, sha = _in_the_box(sandbox, ws, "git rev-parse --verify FETCH_HEAD^{commit}",
                          "read the base the rebase fetched")
    found = sha.strip().splitlines()[-1].strip() if rc == 0 and sha.strip() else ""
    if not re.fullmatch(r"[0-9a-f]{40,64}", found):
        return "", f"the base the rebase fetched could not be read: {_words(sha)}"
    return found, ""


def workflow_entries(sandbox: SandboxAdapter, ws: Workspace) -> str | None:
    """The index's entries under `.github/workflows` (`git ls-files -s`), or None when git could
    not be asked. Two equal answers are the same files with the same contents."""
    rc, out = _in_the_box(sandbox, ws, f"git ls-files -s -- {WORKFLOWS}", "list the workflow files")
    return out.strip("\n") if rc == 0 else None


def workflows_as_merged(entries: str) -> str:
    """The command that leaves `.github/workflows` as git merged it (`entries`), in the index and
    in the tree, whatever a pass wrote or staged there.

    THE ORDINARY COMMIT PUTS THE WORKFLOWS BACK AS `HEAD` HAS THEM, and `HEAD` is the card's own
    tip here: that would take out of the merge what the base changed in them, and the squash of
    the pull request would then take it out of the base. Joined by `&&`: a step that fails is a
    merge that is not committed."""
    steps = [f"git rm -rfq --cached --ignore-unmatch -- {WORKFLOWS}"]
    if entries:
        steps.append(f"printf '%s\\n' {shlex.quote(entries)} | git update-index --index-info")
        steps.append(f"git checkout -q -- {WORKFLOWS}")
    steps.append(f"git clean -fdq -- {WORKFLOWS}")
    return " && ".join(steps)


def start(sandbox: SandboxAdapter, ws: Workspace, *, as_the_bot: str) -> Started:
    """Merge the base the rebase fetched into the branch and stop before committing.

    AS THE JOB'S BOT (`as_the_bot`, the environment its commits are made with): git asks who merges
    even when it is told not to commit, and a box has no git identity of its own. Without it the
    merge was refused ("Committer identity unknown") before any conflict was marked, and every
    conflict went to a person, as the rebase's once did (#276).

    git exits 1 for a merge that stopped on conflicts and 0 for one that did not; anything else
    (no `FETCH_HEAD`, unrelated histories, a lock) is a refusal, and a conflict exit with no
    unmerged path is not a conflict at all — the same distinction the rebase makes (#276)."""
    base_sha, unread = fetched_base(sandbox, ws)
    if unread:
        return Started(False, said=unread)
    rc, out = _in_the_box(sandbox, ws, f"{as_the_bot}{_MERGE}", "merge the base into the branch")
    if rc not in (0, 1):
        return Started(False, said=f"git merge exited {rc if rc is not None else 'without an exit'}"
                                   f": {_words(out)}")
    left = unmerged(sandbox, ws)
    if left is None:
        return Started(False, said="git could not list the files in conflict")
    if rc == 1 and not left:
        return Started(False, said=f"git merge exited 1 with no file in conflict: {_words(out)}")
    workflows = workflow_entries(sandbox, ws)
    if workflows is None:
        return Started(False, said="git could not list the workflow files")
    return Started(True, files=tuple(left), base_sha=base_sha, workflows=workflows)


def what_is_left(sandbox: SandboxAdapter, ws: Workspace, files: tuple[str, ...]) -> list[str]:
    """What the pass left unresolved, as sentences for a hold; empty when nothing is.

    Read by the platform, after the pass, and never taken from the pass's own account: a file still
    unmerged in the index, a file that still carries a marker line, or a check that could not run
    (which reads as unresolved)."""
    left: list[str] = []
    still = unmerged(sandbox, ws)
    if still is None:
        left.append("git could not say which files are still unmerged")
    elif still:
        left.append("still unmerged: " + ", ".join(f"`{p}`" for p in still))
    marked = with_markers(sandbox, ws, list(files))
    if marked is None:
        left.append("the files could not be read for conflict markers")
    elif marked:
        left.append("conflict markers still in: " + ", ".join(f"`{p}`" for p in marked))
    return left


def merged(sandbox: SandboxAdapter, ws: Workspace, tip: str, started: Started) -> bool:
    """Whether the branch now ends in the merge of the base: a commit whose first parent is the
    tip it had and whose second is the base that was fetched, with no merge left in progress and
    the workflow files as git merged them. The pass could have committed, reset or left the merge
    half done; only this says what the branch is."""
    rc, _ = _in_the_box(
        sandbox, ws,
        f"test \"$(git rev-parse HEAD^1)\" = {shlex.quote(tip)} && "
        f"test \"$(git rev-parse HEAD^2)\" = {shlex.quote(started.base_sha)} && "
        "! git rev-parse -q --verify MERGE_HEAD >/dev/null",
        "check that the branch ends in the merge of the base")
    return rc == 0 and workflow_entries(sandbox, ws) == started.workflows


def put_back(sandbox: SandboxAdapter, ws: Workspace, tip: str) -> bool:
    """The branch as it was before the merge: no merge in progress, no staged or modified file, the
    commit it had. True only when git itself confirms it — a tree that could not be put back is
    said, never assumed clean. Nothing is pushed from here either way."""
    rc, out = _in_the_box(
        sandbox, ws,
        f"git merge --abort 2>/dev/null; git reset -q --hard {shlex.quote(tip)} && "
        "test -z \"$(git status --porcelain --untracked-files=no)\" && "
        "! git rev-parse -q --verify MERGE_HEAD >/dev/null",
        "put the branch back where it was")
    if rc != 0:
        log.error("BEEVERFORGE_CONFLICT_TREE_NOT_CLEAN the branch could not be put back at %s "
                  "after a merge for a conflict pass (%s) — nothing was pushed", tip[:12],
                  _words(out))
    return rc == 0
