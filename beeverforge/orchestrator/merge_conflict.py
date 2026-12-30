"""What the platform does in the box when the base moved under a card and the rebase conflicted.

A rebase that conflicts is aborted by the box and answers "conflict", leaving the tree clean. That
used to end the job on a hold for a person, on a line that runs one card at a time: the card behind
it waited too. A model given the card, the change and the base resolves most of these in a minute,
so the job asks one builder pass first (`JobRunner._a_conflict_gets_a_builder_pass`).

THIS MODULE IS THE GIT THE PLATFORM RUNS ITSELF, never the builder's word for what it did: it puts
the workspace in the state "the base merged into the branch, conflicts marked", stages what the pass
resolved, reads back which files are left unresolved, and puts the tree back when the job gives up.
RESOLVED IS READ FROM THE FILE (`stage_what_is_resolved`): a pass that had resolved the one
conflicted file and had not run `git add` was thrown away, paid for, and a person was called.

Plain git through `SandboxAdapter.run`, except for the base itself: the box has no credential to
fetch it, so the host brings it in (`bring_the_base`, `host_base.py`) and says which commit it is. A
box that cannot leaves the job to hold as it did.
"""

from __future__ import annotations

import logging
import re
import shlex
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field

from beeverforge.adapters.sandbox.base import SandboxAdapter, Workspace

log = logging.getLogger(__name__)

#: The base's tip merged into the branch and left uncommitted: the conflicts are marked in the
#: files, and the platform makes the merge commit itself (`_commit`) once it has checked what the
#: pass left.
_MERGE = "git merge --no-commit --no-ff "

#: A line that reads as a conflict marker: seven `<`, `|`, `=` or `>`, then a space or its end. THAT
#: IS NOT YET A CONFLICT: a guide to git quotes them, and seven `=` underline a heading. One counts
#: only when the file holds it more often than both sides did (`as_they_stand`).
_MARKER = r"^(<{7}|[|]{7}|={7}|>{7})([[:space:]]|$)"

#: Files asked about in one command, so a long list never reaches the shell's argument limit.
_FILES_PER_COMMAND = 40

#: What a hold quotes of git's own sentence.
SAID_CHARS = 300

#: The files no pass may change (`JobRunner._commit`): what the base changed there goes into the
#: merge as git merged it, and nothing else does.
WORKFLOWS = ".github/workflows"


def in_the_box(
        sandbox: SandboxAdapter, ws: Workspace, command: str, what: str,
        timeout: int = 120) -> tuple[int | None, str]:
    """One command in the box. `(None, why)` when the box raised (a timed-out daemon, a refused
    exec): the caller reads that as "could not", never as an answer."""
    try:
        return sandbox.run(workspace=ws, command=command, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 — a box that cannot answer is a step that failed
        log.warning("BEEVERFORGE_CONFLICT_GIT_FAILED could not %s in the box (%s)", what,
                    str(exc)[:160])
        return None, str(exc)[:SAID_CHARS]


def words(out: str) -> str:
    return " ".join((out or "").split())[:SAID_CHARS] or "no output"


#: One conflicted path as the index holds it: stage (1 the common version, 2 the branch's, 3 the
#: base's) to `(mode, blob)`. A stage that is missing is a side that has no such file.
Sides = Mapping[int, tuple[str, str]]

#: How a conflicted path stands in the workspace (`as_they_stand`).
MARKED, CLEAN, GONE, OTHER = "marked", "clean", "gone", "other"


def unmerged(sandbox: SandboxAdapter, ws: Workspace) -> dict[str, Sides] | None:
    """The paths the index still holds unmerged (`git ls-files -u`), in order, each with its sides,
    or None when git could not be asked. NONE IS NOT "NONE LEFT": a check that could not run proves
    nothing."""
    rc, out = in_the_box(sandbox, ws, "git ls-files -u -z", "list the unmerged files")
    if rc != 0:
        return None
    paths: dict[str, dict[int, tuple[str, str]]] = {}
    for entry in out.split("\0"):
        # `<mode> <sha> <stage>\t<path>`; a path appears once per stage
        about, tab, path = entry.partition("\t")
        if tab:
            mode, blob, stage = about.split()
            paths.setdefault(path, {})[int(stage)] = (mode, blob)
    return paths


#: `see <path> <the branch's blob> <the base's blob>` prints three NUL-ended fields: what stands at
#: the path, with the marker lines of a file counted under it, and each side's own ("" for a blob
#: there is none of). A file or a blob that cannot be read ends the command red, never as "no
#: marker".
_SEE = (
    "exec 2>/dev/null; LC_ALL=C; export LC_ALL; "
    f"marks() {{ tr -d '\\r' | grep -aE {shlex.quote(_MARKER)} | sort | uniq -c; }}; "
    "see() { if [ -L \"$1\" ]; then printf other; "
    "elif [ -f \"$1\" ]; then echo file; marks < \"$1\" || exit 1; "
    "elif [ -e \"$1\" ]; then printf other; else printf gone; fi; printf '\\0'; shift; "
    "for blob in \"$@\"; do if [ -n \"$blob\" ]; then git cat-file -e \"$blob\" || exit 1; "
    "git cat-file blob \"$blob\" | marks; fi; printf '\\0'; done; }; ")


def _counted(lines: str) -> Counter[str]:
    """`uniq -c`'s lines as a count per line."""
    split = (line.split(None, 1) for line in lines.split("\n") if line.strip())
    return Counter({text: int(times) for times, text in split})


def as_they_stand(sandbox: SandboxAdapter, ws: Workspace,
                  conflicts: Mapping[str, Sides]) -> dict[str, str] | None:
    """How each conflicted path stands in the workspace, or None when that could not be read:
    `MARKED`, a file that holds a conflict marker; `CLEAN`, a file that holds none; `GONE`;
    `OTHER`, a link, a directory, a submodule.

    A MARKER IS A LINE THE FILE HOLDS MORE OFTEN THAN EITHER SIDE'S OWN VERSION DOES, which is what
    git adds when it marks a conflict. So a file whose text has marker lines (a guide to git, a test
    fixture) is not held for them for ever, and one of git's left among them still is. A
    resolution that itself adds such a line is held: a person looks."""
    def blob(path: str, side: int) -> str:
        mode, sha = conflicts[path].get(side, ("", ""))
        return sha if mode.startswith("100") else ""  # a submodule's is a commit, not a text

    stand: dict[str, str] = {}
    paths = list(conflicts)
    for start in range(0, len(paths), _FILES_PER_COMMAND):
        chunk = paths[start:start + _FILES_PER_COMMAND]
        asked = "".join(f"see {shlex.quote('./' + p)} '{blob(p, 2)}' '{blob(p, 3)}'; "
                        for p in chunk)
        rc, out = in_the_box(sandbox, ws, _SEE + asked + "true", "look for conflict markers")
        fields = out.split("\0")
        if rc != 0 or len(fields) != 3 * len(chunk) + 1:
            log.warning("BEEVERFORGE_CONFLICT_GIT_FAILED the conflicted files could not be read "
                        "for markers (exit %s)", rc)
            return None
        for at, path in enumerate(chunk):
            here, ours, theirs = fields[3 * at:3 * at + 3]
            what, _, lines = here.partition("\n")
            if what != "file":
                stand[path] = GONE if what == "gone" else OTHER
            else:
                own = _counted(ours) | _counted(theirs)  # the larger count of the two sides
                stand[path] = MARKED if _counted(lines) - own else CLEAN
    return stand


@dataclass(frozen=True)
class Started:
    """The base merged into the branch, conflicts marked, or why it could not be."""

    ok: bool
    #: What git left in conflict, path to sides. Empty with `ok` is a merge that did not conflict
    #: at all (the rebase replays the card's commits one by one and stopped on one that the whole
    #: change does not conflict with): nothing for a builder to resolve.
    conflicts: Mapping[str, Sides] = field(default_factory=dict)
    #: How each of them stood before the pass touched it (`as_they_stand`).
    stood: Mapping[str, str] = field(default_factory=dict)
    #: The base's commit that was merged, read before the merge, to be found again as the merge
    #: commit's second parent.
    base_sha: str = ""
    #: The workflow files as git merged them, read BEFORE the pass (`workflow_entries`).
    workflows: str = ""
    #: git's own sentence when `ok` is false.
    said: str = ""

    @property
    def files(self) -> tuple[str, ...]:
        """The files git left in conflict, in its order."""
        return tuple(self.conflicts)

    @property
    def unmarked(self) -> tuple[str, ...]:
        """Those git wrote no marker in, whatever the reason: a side deleted the file, a binary, a
        link, a submodule, a path the repository says not to merge. Nothing in the file will ever
        say one is resolved, so the pass has to stage what it chose."""
        return tuple(path for path in self.conflicts if self.stood[path] != MARKED)


@dataclass(frozen=True)
class Base:
    """The base's tip on the forge, and the commit of it the branch stands on; or why neither could
    be read."""

    tip: str = ""
    under: str = ""
    unread: str = ""


def latest_base(sandbox: SandboxAdapter, ws: Workspace, base: str, remote_url: str | None) -> Base:
    """The base as the forge holds it, its objects in the box's repository.

    THE HOST'S WORD, AND NEVER A REF OF THE JOB'S REPOSITORY (`FETCH_HEAD`): what a pass wrote is
    measured from this commit, and a pass could point a ref at one that hides what it did."""
    bring = getattr(sandbox, "bring_the_base", None)
    if not callable(bring):
        return Base(unread=f"this box cannot bring the latest `{base}` in")
    try:
        return Base(*bring(workspace=ws, base=base, remote_url=remote_url))
    except Exception as exc:  # noqa: BLE001 — git's own sentence, redacted by the box
        log.warning("BEEVERFORGE_CONFLICT_GIT_FAILED could not bring the base in (%s)",
                    str(exc)[:160])
        return Base(unread=f"the latest `{base}` could not be read: "
                           f"{words(str(exc).removeprefix('push failed: '))}")


def workflow_entries(sandbox: SandboxAdapter, ws: Workspace) -> str | None:
    """The index's entries under `.github/workflows` (`git ls-files -s`), or None when git could
    not be asked. Two equal answers are the same files with the same contents."""
    rc, out = in_the_box(sandbox, ws, f"git ls-files -s -- {WORKFLOWS}", "list the workflow files")
    return out.strip("\n") if rc == 0 else None


def _index_as_merged(entries: str) -> str:
    steps = [f"git rm -rfq --cached --ignore-unmatch -- {WORKFLOWS}"]
    if entries:
        steps.append(f"printf '%s\\n' {shlex.quote(entries)} | git update-index --index-info")
    return " && ".join(steps)


def index_as_merged(sandbox: SandboxAdapter, ws: Workspace, entries: str) -> bool:
    """The index under `.github/workflows` as git merged it, the files untouched: what the tree
    then differs from it by is what a pass wrote there. False when git could not."""
    return in_the_box(sandbox, ws, _index_as_merged(entries),
                      "put the index of the workflow files back as git merged them")[0] == 0


def workflows_as_merged(entries: str) -> str:
    """The command that leaves `.github/workflows` as git merged it (`entries`), in the index and
    in the tree, whatever a pass wrote or staged there.

    NOT AS `HEAD` HAS THEM, as the ordinary commit does: `HEAD` is the card's tip here, and the
    squash would take what the base changed there out of the base. Joined by `&&`: a step that
    fails is a merge that is not committed."""
    checkout = f"git checkout -q -- {WORKFLOWS} && " if entries else ""
    return f"{_index_as_merged(entries)} && {checkout}git clean -fdq -- {WORKFLOWS}"


def start(sandbox: SandboxAdapter, ws: Workspace, *, base: str, remote_url: str | None,
          as_the_bot: str, latest: Base | None = None) -> Started:
    """Merge the latest base into the branch and stop before committing. `latest` is that base,
    where the caller has read it already.

    AS THE JOB'S BOT (`as_the_bot`, the environment its commits are made with): git asks who merges
    even when it is told not to commit, and a box has no git identity of its own. Without it the
    merge was refused ("Committer identity unknown") before any conflict was marked, and every
    conflict went to a person, as the rebase's once did (#276).

    git exits 1 for a merge that stopped on conflicts and 0 for one that did not; anything else
    (unrelated histories, a lock) is a refusal, and a conflict exit with no
    unmerged path is not a conflict at all — the same distinction the rebase makes (#276)."""
    latest = latest or latest_base(sandbox, ws, base, remote_url)
    if latest.unread:
        return Started(False, said=latest.unread)
    rc, out = in_the_box(sandbox, ws, f"{as_the_bot}{_MERGE}{latest.tip}",
                         "merge the base into the branch")
    if rc not in (0, 1):
        return Started(False, said=f"git merge exited {rc if rc is not None else 'without an exit'}"
                                   f": {words(out)}")
    left = unmerged(sandbox, ws)
    if left is None:
        return Started(False, said="git could not list the files in conflict")
    if rc == 1 and not left:
        return Started(False, said=f"git merge exited 1 with no file in conflict: {words(out)}")
    workflows = workflow_entries(sandbox, ws)
    if workflows is None:
        return Started(False, said="git could not list the workflow files")
    stood = as_they_stand(sandbox, ws, left)
    if stood is None:
        # what the pass leaves is read the same way: one that cannot be judged is not paid for
        return Started(False, said="the files in conflict could not be read for conflict markers")
    ws.bases = (*ws.known_bases, latest.tip)    # `put_back` need not undo it: the branch is asked
    return Started(True, conflicts=left, stood=stood, base_sha=latest.tip, workflows=workflows)


def commit_a_clean_merge(sandbox: SandboxAdapter, ws: Workspace, started: Started, *,
                         as_the_bot: str) -> str:
    """A merge that came in with no conflict is committed BEFORE a builder starts. Left half done in
    the tree it is lost to the first `git stash` the builder runs (the merge is dropped, the branch
    is as it was, and the card stops with a "conflicts with" that is not so). Its commit when it is
    made; "" when not (a conflict is the builder's to resolve, or git said no)."""
    if started.conflicts:
        return ""
    rc, out = in_the_box(sandbox, ws, f"{as_the_bot}git commit -q --no-edit && git rev-parse HEAD",
                          "commit the merge that came in clean")
    sha = out.strip().splitlines()[-1].strip() if rc == 0 and out.strip() else ""
    return sha if re.fullmatch(r"[0-9a-f]{40,64}", sha) else ""


def fold_into_the_merge(sandbox: SandboxAdapter, ws: Workspace, merge: str, *,
                        as_the_bot: str) -> bool:
    """What the pass committed on top of the early merge goes INTO it, so that the branch ends as it
    always did: ONE merge commit of the branch and the base, with the pass's work in it. False when
    the merge is no longer under the branch's head (the pass rewrote history)."""
    rc, _ = in_the_box(
        sandbox, ws,
        f"git merge-base --is-ancestor {shlex.quote(merge)} HEAD && "
        f"git reset -q --soft {shlex.quote(merge)} && {as_the_bot}git commit -q --amend --no-edit",
        "fold the pass into the merge")
    return rc == 0


def stage_what_is_resolved(sandbox: SandboxAdapter, ws: Workspace, started: Started) -> list[str]:
    """Stage what the pass resolved in the files and did not stage, and say which paths those are.

    STAGING IS BOOKKEEPING, AND THE PLATFORM'S. Two things are read as resolved, each from a change
    only the pass can have made since the merge was started (`Started.stood`):

      * a file both sides changed, or both added, in which git had written markers and where none is
        left. ONE GIT NEVER MARKED IS NOT (`Started.unmarked`): no marker in it proves nothing;
      * a file one side deleted and the other changed, which the merge had left in the workspace and
        which is gone: the deletion was chosen. Still there, edited or not, nobody has chosen.

    Everything else is left as it is, for `what_is_left` to say."""
    still = unmerged(sandbox, ws)
    now = as_they_stand(sandbox, ws, still) if still else None
    if not still or now is None:
        return []
    resolved = []
    for path, sides in still.items():
        was = started.stood.get(path)
        if {2, 3} <= set(sides):
            chosen = was == MARKED and now[path] == CLEAN
        else:
            chosen = 1 in sides and was == CLEAN and now[path] == GONE
        if chosen:
            resolved.append(path)
    for start in range(0, len(resolved), _FILES_PER_COMMAND):
        listed = " ".join(shlex.quote(f) for f in resolved[start:start + _FILES_PER_COMMAND])
        rc, out = in_the_box(sandbox, ws, f"git --literal-pathspecs add -A -- {listed}",
                              "stage the resolved files")
        if rc != 0:
            log.warning("BEEVERFORGE_CONFLICT_GIT_FAILED the resolved files could not be staged "
                        "(%s)", words(out))
            return []
    return resolved


def what_is_left(sandbox: SandboxAdapter, ws: Workspace, started: Started) -> list[str]:
    """What the pass left unresolved, as sentences for a hold; empty when nothing is.

    Read by the platform, after the pass, and never taken from the pass's own account: a file still
    unmerged in the index, a file that still carries a marker, staged or not, or a check that could
    not run (which reads as unresolved)."""
    left: list[str] = []
    still = unmerged(sandbox, ws)
    if still is None:
        left.append("git could not say which files are still unmerged")
    elif still:
        left.append("still unmerged: " + ", ".join(f"`{p}`" for p in still))
    now = as_they_stand(sandbox, ws, started.conflicts)
    if now is None:
        left.append("the files could not be read for conflict markers")
    elif marked := [path for path, stands in now.items() if stands == MARKED]:
        left.append("conflict markers still in: " + ", ".join(f"`{p}`" for p in marked))
    return left


def merged(sandbox: SandboxAdapter, ws: Workspace, tip: str, started: Started) -> bool:
    """Whether the branch now ends in the merge of the base: a commit whose first parent is the
    tip it had and whose second is the base that was fetched, with no merge left in progress and
    the workflow files as git merged them. The pass could have committed, reset or left the merge
    half done; only this says what the branch is."""
    rc, _ = in_the_box(
        sandbox, ws,
        f"test \"$(git rev-parse HEAD^1)\" = {shlex.quote(tip)} && "
        f"test \"$(git rev-parse HEAD^2)\" = {shlex.quote(started.base_sha)} && "
        "! git rev-parse -q --verify MERGE_HEAD >/dev/null",
        "check that the branch ends in the merge of the base")
    return rc == 0 and workflow_entries(sandbox, ws) == started.workflows


def at_the_base(sandbox: SandboxAdapter, ws: Workspace, tip: str, read, *, commit: str):
    """`read()` made with the workspace standing on `commit`, the base's (`latest_base`), detached,
    and the branch stood on again afterwards.
    `(what it answered, back)`: None when the workspace could not be stood on the base, and `back`
    False when the branch is not where it was (`tip`, nothing staged or modified) — then nothing
    may go on from this workspace.

    FOR WHAT ONLY A CLEAN TREE OF THE NEW BASE CAN SAY (its test census), asked BEFORE the merge
    is started: afterwards the tree carries conflict markers. In place, so whatever the project's
    setup installed in the workspace is there for the command that reads."""
    rc, _ = in_the_box(sandbox, ws, f"git checkout -q --detach {shlex.quote(commit)}",
                        "stand on the latest base")
    answer = read() if rc == 0 else None
    rc, out = in_the_box(
        sandbox, ws,
        f"git checkout -q {shlex.quote(ws.branch)} && "
        f"test \"$(git rev-parse HEAD)\" = {shlex.quote(tip)} && "
        "test -z \"$(git status --porcelain --untracked-files=no)\"",
        "stand on the branch again")
    if rc != 0:
        log.error("BEEVERFORGE_CONFLICT_TREE_NOT_CLEAN the branch could not be stood on again at "
                  "%s after the base was read (%s) — nothing was pushed", tip[:12], words(out))
    return answer, rc == 0


def put_back(sandbox: SandboxAdapter, ws: Workspace, tip: str) -> bool:
    """The branch as it was before the merge: no merge in progress, no staged or modified file, the
    commit it had. True only when git itself confirms it — a tree that could not be put back is
    said, never assumed clean. Nothing is pushed from here either way."""
    rc, out = in_the_box(
        sandbox, ws,
        f"git merge --abort 2>/dev/null; git reset -q --hard {shlex.quote(tip)} && "
        "test -z \"$(git status --porcelain --untracked-files=no)\" && "
        "! git rev-parse -q --verify MERGE_HEAD >/dev/null",
        "put the branch back where it was")
    if rc != 0:
        log.error("BEEVERFORGE_CONFLICT_TREE_NOT_CLEAN the branch could not be put back at %s "
                  "after a merge for a conflict pass (%s) — nothing was pushed", tip[:12],
                  words(out))
    return rc == 0
