"""Whose a failed preparation is: the repository's own content, or something around it.

A `setup:` COMMAND FAILS FOR TWO KINDS OF REASON, and one park answered both. A lockfile out of step
with its manifest, a build script with a typo, a pinned version that does not exist: files of the
repository, which the builder changes every day. A credential that was refused, a registry that
does not answer, a tool the box does not have: nothing in the repository settles those, and an agent
sent to "fix" one edits files that were never wrong.

`whose` tells them apart from the command, its exit code and its output — facts, never a model. WHAT
IT CANNOT PLACE IS THE REPOSITORY'S: the turn that follows is one, is checked by running the
preparation again, and may say "this is not the repository's" by changing nothing
(`JobRunner._the_builder_mends_the_workspace`). The order matters: a refusal, the network and the
box each say so in words of their own, and a package manager wraps them in a generic failure.

PURE.
"""

from __future__ import annotations

import re

from beeverforge.adapters.sandbox.timeouts import timed_out
from beeverforge.orchestrator.errors import SetupFailed
from beeverforge.orchestrator.validation import could_not_run

REPOSITORY, CREDENTIAL, NETWORK, BOX = "repository", "credential", "network", "box"

#: A REFUSAL OF WHO IS ASKING — with the status only where it is one: `expected 401 items` is not.
_A_CREDENTIAL = re.compile(
    r"\bE40[13]\b|\b(?:http|status|error|code)\W{0,12}(?:code\W{0,3})?40[13]\b|"
    r"\b40[13]\s+(?:unauthorized|forbidden)|\bunauthorized\b|"
    r"authentication (?:failed|required)|could not read (?:username|password)|"
    r"permission denied \(publickey|invalid credentials|incorrect or missing password|"
    r"(?:token|credential)s? (?:has |have |is |are )?(?:expired|invalid|revoked)|"
    r"requested access to the resource is denied", re.IGNORECASE)
#: NOBODY ANSWERED, or a server did not.
_THE_NETWORK = re.compile(
    r"could not resolve (?:host|proxy)|temporary failure in name resolution|getaddrinfo|"
    r"\b(?:ENOTFOUND|EAI_AGAIN|ETIMEDOUT|ECONNRESET|ECONNREFUSED|ENETUNREACH)\b|"
    r"connection (?:reset|refused|timed out|aborted)|network is unreachable|"
    r"(?:read|connect(?:ion)?) timed? ?out|tls handshake|certificate verify failed|"
    r"\b50[234] (?:bad gateway|service unavailable|gateway)|unable to load the service index|"
    r"too many requests|rate limit", re.IGNORECASE)
#: THE MACHINE: no room, no memory, no daemon, no way to gain a privilege.
_THE_BOX = re.compile(
    r"no space left on device|cannot allocate memory|out of memory|read-only file system|"
    r"cannot connect to the docker daemon|pull access denied|\bno such image\b|"
    r'"no new privileges" flag is set', re.IGNORECASE)
#: The exit codes of a process something killed: memory, or the machine going away.
_KILLED = frozenset({137, 139, 143})


def _a_file_of_the_repository(command: str, said: str) -> bool:
    """Whether the thing the shell could not run (`said`) is a file the repository keeps — a path
    `command` names inside the checkout — and not a tool the box should have."""
    paths = [w for w in re.findall(r"[^\s;&|()'\"]+", command)
             if "/" in w and not w.startswith(("/", "~", "$", "http"))]
    return any(p.removeprefix("./") in said for p in paths)


def whose(failed: SetupFailed) -> str:
    """`REPOSITORY`, `CREDENTIAL`, `NETWORK` or `BOX`: what has to change for the preparation to
    pass. See the module."""
    return class_of(failed.output or "", exit_code=failed.exit_code, command=failed.command)


def class_of(output: str, *, exit_code: int | None = None, command: str = "") -> str:
    """`whose`, from the three facts it reads: the output, the exit code and the command. A log of
    something that is not a `setup:` command (a pipeline's) passes no exit code."""
    out = output or ""
    code = 1 if exit_code is None else exit_code
    if _A_CREDENTIAL.search(out):
        return CREDENTIAL
    if _THE_NETWORK.search(out):
        return NETWORK
    if timed_out(code, out) or code in _KILLED or _THE_BOX.search(out):
        return BOX
    unrun = could_not_run(code, out)
    if unrun and not _a_file_of_the_repository(command, unrun):
        return BOX
    return REPOSITORY


#: WHAT A PERSON READS OF A PREPARATION THAT FAILED FOR A REASON NOT THE REPOSITORY'S: the command,
#: its exit code and the line of its output that says why — the numbers the factory could read.
_SAID = {
    "en": "The preparation command `{command}` failed (exit {code}) on the box: {line}",
    "pt-BR": "O comando de preparação `{command}` falhou (saída {code}) na máquina: {line}",
}


def said(failed: SetupFailed, *, cause: str, language: str | None = None) -> str:
    """The failure in plain words with its evidence and what a person has to do, for a `cause` that
    is not the repository's. "" for the repository's own (the builder reads those) and when
    nothing was read. Scrubbed: a preparation prints what a private feed was asked with."""
    if cause == REPOSITORY:
        return ""
    from beeverforge.product.voice import _pick
    from beeverforge.runtime import failure_evidence as ev

    line = ev.strongest("\n".join(ev.telling_lines(failed.output or "", most_lines=6)))
    command = ev.scrubbed(" ".join((failed.command or "").split()))[:200]
    head = _pick(_SAID, language).format(command=command, code=failed.exit_code, line=line or "-")
    return " ".join(x for x in (head.rstrip(".") + ".",
                                ev.what_to_do(cause, language=language, setup=True)) if x)
