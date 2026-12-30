"""The project's own rules, as the commit a job started from has them (#5).

WHICH TREE A RULE IS READ FROM: the decision records, the guidelines, the files a profile names and
the size rule. Two trees are at hand and neither will do:

- the operator's base clone holds what was last checked out there, and nothing pulls it. A guideline
  merged since is missing from it, or old, while the job's own branch is cut from the forge's base;
- the job's working tree is the agent's to edit. A repair pass, a resumed one or the pass on an open
  pull request that read its rules there would be told, as the project's word, what the change
  itself wrote.

So they are read from the commit the change is measured from (`Workspace.base_commit`), or, when
the box recorded none, from the base branch resolved once and kept on `Workspace.rules_commit`:
what the forge had where the job's branch left it, whatever the agent did since, committed or not.

Read from git's objects, and never checked out: a checkout runs the filters the repository's
configuration names, and an agent can write that configuration.
"""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from beeverforge import gitowner, gitpin
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import Manifest
from beeverforge.orchestrator import base_red
from beeverforge.orchestrator.context import declared_guidelines
from beeverforge.policy.profiles import ResolvedProfile

_log = logging.getLogger("beeverforge.orchestrator.base_rules")

_GIT_TIMEOUT = 60
_LINK = "120000"

#: WITH LAZY FETCH OFF, WHATEVER THE REPOSITORY'S CONFIG SAYS (#5). An agent can configure a
#: promisor remote with an `uploadpack` program of its own; a missing object then makes git run
#: that program here, on the host, with the worker's environment (the hazard `base_red._named_in`
#: documents). A read of the base commit must never fetch, and never read a host or global config.
_GIT_ENV = {"GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}

_OID_ALGORITHM = {40: "sha1", 64: "sha256"}


class _Unread(RuntimeError):
    """Git could not say what the base commit holds."""


@contextmanager
def as_the_base_has_them(ws: Workspace | None, manifest: Manifest,
                         profile: ResolvedProfile | None, *, otherwise: Path) -> Iterator[Path]:
    """A folder holding the project's rules at the paths they have in the repository, as the job's
    base commit has them; it is removed on the way out. `otherwise` is yielded when there is no
    checkout to ask, when the project names no rule, and, said in the log, when git cannot answer:
    a job is not stopped for it."""
    host = getattr(ws, "host_path", None)
    named = _named(manifest, profile)
    if ws is None or host is None or not (named or manifest.docs.constraints):
        yield otherwise
        return
    with tempfile.TemporaryDirectory(prefix="beeverforge-rules-") as made:
        folder = Path(made).resolve()
        try:
            _write_the_rules(Path(host), _base_of(ws, Path(host)), named, folder)
        except (_Unread, gitowner.Refused, OSError, ValueError,
                subprocess.SubprocessError) as exc:
            _log.warning("the project's rules could not be read from the commit this job started "
                         "from (%s) — they are read from %s.", str(exc)[:300], otherwise)
            folder = Path(otherwise)
        yield folder


@contextmanager
def as_a_commit_has_them(host: Path, commit: str, named: Iterable[str]) -> Iterator[Path]:
    """A folder holding the files of `named`, and no other, at the paths they have in the repository
    `host`, as `commit` has them, for a reader that has no job; it is removed on the way out. A
    link that leads out of the repository is written as it is and refused by `resolve_inside`.
    Raises when git cannot answer: nothing else is read in its place."""
    with tempfile.TemporaryDirectory(prefix="beeverforge-rules-") as made:
        folder = Path(made).resolve()
        _write_the_rules(host, commit, named, folder, every_document=False)
        yield folder


def at_each_branch(host: Path, names: Iterable[str]) -> dict[str, bytes]:
    """What each local branch of `host` has committed at the first of `names` it holds; a branch
    that holds none is left out. Raises when git cannot answer."""
    branches = _git(host, ["for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads"]
                    ).decode("utf-8", "surrogateescape").split()
    held: dict[str, str] = {}
    for name in names:
        asked = "".join(f"refs/heads/{branch}:{name}\n" for branch in branches)
        said = _git(host, ["cat-file", "--batch-check=%(objecttype) %(objectname)"],
                    os.fsencode(asked)).decode("utf-8", "surrogateescape").splitlines()
        for branch, line in zip(branches, said, strict=True):
            if line.startswith("blob "):
                held.setdefault(branch, line.removeprefix("blob "))
    texts = _blobs(host, sorted(set(held.values())))
    return {branch: texts[sha] for branch, sha in held.items()}


def _named(manifest: Manifest, profile: ResolvedProfile | None) -> set[str]:
    """The files the manifest and the profile name by their path, whatever their suffix."""
    named = {g for _, g in declared_guidelines(manifest)}
    if manifest.docs.size_rule:
        named.add(manifest.docs.size_rule)
    if profile is not None:
        named |= {*profile.replaced_guidelines().values(), *profile.extra_guidelines()}
    return named


def _base_of(ws: Workspace, host: Path) -> str:
    if ws.base_commit:
        return ws.base_commit
    if ws.rules_commit:
        return ws.rules_commit
    commit = base_red.resolve_in_checkout(ws.base_branch, host)
    if not commit:
        raise _Unread(f"{ws.base_branch!r} names no commit in {host}")
    # RESOLVED ONCE, ON THE FIRST PASS, AND KEPT ON THE WORKSPACE (#5): with a local forge the box
    # records no commit, and the branch can move between passes — another card merges, or the
    # agent runs `git branch -f` in its clone — so a later pass would read its rules from wherever
    # the branch now points instead of the commit the job started from. KEPT APART FROM
    # `base_commit`, which `diff_base` reads: a rebase onto a moved base must not turn the other
    # cards' merges into this job's diff (#168).
    ws.rules_commit = commit
    return commit


def _write_the_rules(host: Path, commit: str, named: Iterable[str], folder: Path, *,
                     every_document: bool = True) -> None:
    """Every `.md` of `commit`, its links, and each file of `named`, through the links that lead to
    it; without `every_document`, the links and the files of `named` alone. The links are written as
    links, so the rule that keeps a path inside the repository (`resolve_inside`) refuses here what
    it refuses in a checkout."""
    files, links = _tree(host, commit)
    documents = [path for path in files if every_document and path.endswith(".md")]
    texts = _blobs(host, [*(files[p] for p in documents), *links.values()])
    for path in documents:
        _place(folder, path).write_bytes(texts[files[path]])
    for path, sha in links.items():
        _place(folder, path).symlink_to(os.fsdecode(texts[sha]))
    leads_to = {_through_links(folder, name) for name in
                [*named, *(links if every_document else ())]}
    rest = [path for path in leads_to.difference(documents) if path in files]
    texts = _blobs(host, [files[path] for path in rest])
    for path in rest:
        _place(folder, path).write_bytes(texts[files[path]])


def _place(folder: Path, path: str) -> Path:
    """Where `path` goes in `folder`, its directory made. A tree can name `..`: nothing is written
    outside."""
    at = folder / path
    if not at.parent.resolve().is_relative_to(folder):
        raise _Unread(f"it names {path!r}, which leaves the repository")
    at.parent.mkdir(parents=True, exist_ok=True)
    return at


def _through_links(folder: Path, name: str) -> str:
    """The path in the repository `name` leads to, its links followed, or "" outside it."""
    try:
        # Follow a directory link before applying a subsequent `..`, just as resolve_inside
        # does when it reads the file. Collapsing the two first can select a different blob.
        at = (folder / name).resolve()
    except (OSError, RuntimeError, ValueError):  # a link that leads to itself, or a NUL byte
        return ""
    return at.relative_to(folder).as_posix() if at.is_relative_to(folder) else ""


def _tree(host: Path, commit: str) -> tuple[dict[str, str], dict[str, str]]:
    """`(files, links)` of `commit`, each the path in the repository and its blob."""
    files: dict[str, str] = {}
    links: dict[str, str] = {}
    trees = {_root_tree(host, commit)}
    for entry in _git(host, ["ls-tree", "-r", "-t", "-z", "--full-tree", commit]).split(b"\0"):
        about, _, path = entry.partition(b"\t")
        if not path:
            continue
        mode, kind, sha = about.decode("ascii").split()
        if kind == "tree":
            trees.add(sha)
        elif kind == "blob":
            (links if mode == _LINK else files)[os.fsdecode(path)] = sha
    _objects(host, sorted(trees), kind="tree")
    return files, links


def _root_tree(host: Path, commit: str) -> str:
    """The tree `commit` names and the hash git recorded it under. The commit's own bytes are
    checked, so a replacement of its object (which git does not re-hash on read) is not read."""
    said = _objects(host, [commit], kind="commit")[commit]
    for line in said.split(b"\n"):
        if line.startswith(b"tree "):
            return line[5:].decode("ascii").strip()
        if not line:
            break
    raise _Unread(f"commit {commit} names no tree")


def _blobs(host: Path, shas: list[str]) -> dict[str, bytes]:
    """The content of each blob, as git stores it and checked against its object id."""
    return _objects(host, shas, kind="blob")


def _objects(host: Path, shas: list[str], *, kind: str) -> dict[str, bytes]:
    """The content of each object, verified against its object id and `kind`.

    GIT READS AN OBJECT WITHOUT RE-HASHING IT, and an agent can overwrite a loose object file or
    add an alternate store so that the base commit's name answers with its own text (#5). Checking
    `type len\0content` against the sha it was asked for refuses that, and a tampered tree cannot
    hide behind a verified blob either: the commit, every tree and every blob are all checked."""
    wanted = list(dict.fromkeys(shas))
    if not wanted:
        return {}
    said = _git(host, ["cat-file", "--batch"], "".join(f"{sha}\n" for sha in wanted).encode())
    out: dict[str, bytes] = {}
    at = 0
    for sha in wanted:
        end = said.index(b"\n", at)
        header = said[at:end].split()
        if len(header) != 3:
            raise _Unread(f"git holds no object {sha}")
        found, size = header[1].decode("ascii", "replace"), int(header[2])
        content = said[end + 1:end + 1 + size]
        at = end + 1 + size + 1
        if found != kind or _content_sha(found, content, len(sha)) != sha:
            raise _Unread(f"git's {found} for {sha} does not match its hash")
        out[sha] = content
    return out


def _content_sha(kind: str, content: bytes, oid_length: int) -> str:
    """The object id git would have written for `(kind, content)`."""
    algorithm = _OID_ALGORITHM.get(oid_length)
    if algorithm is None:
        raise _Unread(f"object id of {oid_length} digits is neither sha1 nor sha256")
    digest = hashlib.new(algorithm)
    digest.update(f"{kind} {len(content)}\0".encode("ascii"))
    digest.update(content)
    return digest.hexdigest()


def _git(host: Path, args: list[str], said: bytes | None = None) -> bytes:
    # `--no-replace-objects`: a replacement ref is the agent's to write, and would put another
    # commit's text behind the base commit's name
    done = gitowner.run_git(host, args, options=[*gitpin.HOOKLESS, "--no-replace-objects"],
                            timeout=_GIT_TIMEOUT, input=said, text=False, extra_env=_GIT_ENV)
    if done.returncode != 0:
        raise _Unread(done.stderr.decode("utf-8", "replace").strip()
                      or f"git {args[0]} exited {done.returncode}")
    return done.stdout
