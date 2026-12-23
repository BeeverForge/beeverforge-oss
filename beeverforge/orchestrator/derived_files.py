"""A conflict only in files a command writes is settled by the command, with no model (#1303).

A generated API description, a lock file, a snapshot: when two cards change what it is made from,
the file conflicts, and there is nothing in it to judge. Its project names the command that writes
it (`derived_files` in the manifest), and that command, run on the base and the card together, is
the resolution. A builder pass on such a file costs a model call and may write by hand what the
next run of the command replaces.

THE MANIFEST IS THE BASE'S, never the card's branch's: the commands are the project's own, as the
gates' are. What they leave goes through the same checks a builder's resolution does
(`merge_conflict`, then every gate). Anything but a clean answer leaves the conflict to that pass.
"""

from __future__ import annotations

import shlex
from typing import TYPE_CHECKING

from beeverforge.orchestrator import merge_conflict
from beeverforge.orchestrator.validation import _touches

if TYPE_CHECKING:
    from beeverforge.adapters.sandbox.base import SandboxAdapter, Workspace
    from beeverforge.contracts import RunResult, Ticket
    from beeverforge.orchestrator.machine import JobRunner

#: A path is a path here, whatever characters it holds.
_GIT = "git --literal-pathspecs"


def commands_for(declared: dict[str, str], files: tuple[str, ...]) -> list[str]:
    """The commands that write `files`, once each and in the manifest's order, or none when a file
    among them is nobody's: a conflict somebody has to read is the builder's, whole."""
    used = {pattern for f in files for pattern in [_row_of(declared, f)] if pattern is not None}
    if not files or any(_row_of(declared, f) is None for f in files):
        return []
    return list(dict.fromkeys(cmd for pattern, cmd in declared.items() if pattern in used))


def _row_of(declared: dict[str, str], path: str) -> str | None:
    return next((pattern for pattern in declared if _touches(path, pattern)), None)


def settle(job: JobRunner, ticket: Ticket, ws: Workspace, tip: str,
           started: merge_conflict.Started, commands: list[str], *, timeout: int,
           result: RunResult) -> str:
    """Rebuild the files in conflict, commit the merge and run every gate on it. "" when that ended
    green, with the merge commit on the branch and its gates on `result`; else why not, for the
    caller to put the tree back."""
    from beeverforge.orchestrator.machine import (
        _TESTS_SHOWN_OF_A_GATE,
        _all_passed,
        _tests_named_failing,
        _withheld,
    )

    said = _rebuilt(job.sandbox, ws, job.manifest.derived_files, started, commands, timeout)
    if said:
        return _withheld(said, job._in_the_gates_reach())
    try:
        job._commit(ws, ticket, merging=started)
    except RuntimeError as exc:
        return f"the merge could not be committed: {str(exc)[:300]}"
    if not merge_conflict.merged(job.sandbox, ws, tip, started):
        return "the branch then did not end in the merge of the base"
    _, validations = job._validate(ws, ticket)
    if not _all_passed(validations):
        # THE TESTS TOO (#1250): the park names them when no builder pass may follow
        red = []
        for v in validations:
            if not v.passed and not v.advisory:
                tests, _ = _tests_named_failing(_withheld(v.output_tail, job._in_the_gates_reach()))
                named = ", ".join(f"`{test}`" for test in tests[:_TESTS_SHOWN_OF_A_GATE])
                red.append(f"`{v.name}`" + (f" on {named}" if named else ""))
        return f"the gates then failed: {'; '.join(red) or 'none ran'}"
    result.validations = validations
    job._derived_rebuilt = started.files
    return ""


def _rebuilt(sandbox: SandboxAdapter, ws: Workspace, declared: dict[str, str],
             started: merge_conflict.Started, commands: list[str], timeout: int) -> str:
    """Each file taken as the base has it, the commands run, and what they wrote staged. "" or why
    not. A command that writes nothing settled nothing — a misconfigured command would leave the
    base's version and drop the card's change — and a command that changes a file no row names is
    not a rebuild of derived files: nothing it wrote is kept."""
    git = merge_conflict.in_the_box
    sha = started.base_sha
    for f in started.files:
        path, there = shlex.quote(f), shlex.quote(f"{sha}:{f}")
        rc, out = git(sandbox, ws, f"if git cat-file -e {there} 2>/dev/null; "
                      f"then {_GIT} checkout -q {sha} -- {path}; "
                      f"else {_GIT} rm -fq --cached -- {path} && rm -f -- {path}; fi",
                      "take the base's side of a derived file")
        if rc != 0:
            return f"`{f}` could not be taken as the base has it: {merge_conflict.words(out)}"
    before = _changed(sandbox, ws)
    said = "" if before is not None else "git could not say what the tree held"
    for command in commands if not said else ():
        rc, out = git(sandbox, ws, command, "rebuild a derived file", timeout=timeout)
        if rc != 0:
            ended = "did not run to its end" if rc is None else f"exited {rc}"
            said = f"`{command}` {ended}: {merge_conflict.words(out[-merge_conflict.SAID_CHARS:])}"
            break
    after = _changed(sandbox, ws)
    if after is None:
        return said or "git could not say what the commands changed"
    wrote = [f for f in after if f not in (before or [])]
    others = [f for f in wrote if _row_of(declared, f) is None]
    if not said and others:
        said = ("the commands also changed files that no `derived_files` row names: "
                + ", ".join(f"`{f}`" for f in others[:5]))
    if said or not wrote:
        if wrote:  # the caller's reset does not reach a file git never tracked
            git(sandbox, ws, f"{_GIT} clean -fq -- " + " ".join(map(shlex.quote, wrote)),
                "remove what the commands wrote")
        return said or "the commands wrote nothing"
    rc, out = git(sandbox, ws, f"{_GIT} add -A -- " + " ".join(map(shlex.quote, wrote)),
                  "stage the rebuilt files")
    if rc != 0:
        return f"the rebuilt files could not be staged: {merge_conflict.words(out)}"
    return "; ".join(merge_conflict.what_is_left(sandbox, ws, started))


def _changed(sandbox: SandboxAdapter, ws: Workspace) -> list[str] | None:
    """The files whose content is not the index's, the untracked among them, or None unread."""
    rc, out = merge_conflict.in_the_box(
        sandbox, ws, "git ls-files -z -m -d -o --exclude-standard", "list what changed")
    return sorted({f for f in out.split("\0") if f}) if rc == 0 else None
