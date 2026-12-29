"""A project's own guidelines, for a client outside the core: the documents its manifest names in
`docs.guidelines`, as one commit of its base branch has them.

THE SAME DOCUMENTS THE REVIEWER IS HANDED, THROUGH THE SAME READERS: git's objects at the base
commit (`base_rules.as_a_commit_has_them`), then the door that keeps a path inside the repository
(`context.read_guidelines`). Never a working tree: a local project's may stand on a job's branch or
hold what nobody committed, and an entry naming `.git/config` or an untracked `.env` would be read
out of it.

A COMPONENT'S OWN GUIDELINES ARE LEFT OUT. They bind the component they sit under, and an answer
that lists paths alone would pass them off as rules of the whole project.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from beeverforge.contracts.project import before_its_code

log = logging.getLogger("beeverforge.product.guidelines")

#: The most characters of one document that are sent. A longer one is named with its size.
DOC_CHARS = 64_000
#: The most bytes of the whole answer, as JSON in UTF-8. A client's transport may drop an answer
#: past 1 MiB, and then it has none of them.
ANSWER_BYTES = 800_000

#: What the reader says in its own words that a client would not read as plain.
_WHY = {"outside the repository": "refused: this path leads outside the repository",
        "missing": "no file at this path in the repository",
        "IsADirectoryError": "a folder, not a file"}


class NotRead(RuntimeError):
    """The guidelines could not be answered: a sentence for the client, naming no path
    of this host."""


def read(project) -> dict:
    """`{revision, guidelines: [{path, size, text, error}]}`. `size` is in characters. A document
    that could not be read has its `error`; one too long to send has its `size` and neither `text`
    nor `error`. Raises `NotRead` when which documents there are cannot be told: that is unknown,
    never an empty list."""
    if before_its_code(project):
        return {"revision": "", "guidelines": []}   # no code, so no manifest that names any
    try:
        return _read(project)
    except NotRead:
        raise
    except Exception as exc:  # noqa: BLE001 — said to the client, and why in the log
        from beeverforge.product.model import scrub_credentials

        log.warning("the guidelines of %s could not be read (%s: %s)", project.name,
                    type(exc).__name__, scrub_credentials(str(exc))[:500])
        raise NotRead("its repository, or its manifest at the head of its base branch, could not "
                      "be read "
                      f"(`beeverforge doctor {project.name}` says why)") from exc


def _read(project) -> dict:
    from beeverforge.orchestrator.base_rules import as_a_commit_has_them

    repo, commit = _the_base_of(project)
    # The manifest too is the commit's: what it names and what they say are then one revision
    named = _manifest_at(project, repo, commit).docs.guidelines
    with as_a_commit_has_them(repo, commit, named) as tree:
        return {"revision": commit, "guidelines": _fitted(named, tree)}


def _the_base_of(project) -> tuple[Path, str]:
    """`(a repository, the commit of the project's base branch in it)`.

    THE BASE IS THE ONE A JOB IS CUT FROM: the `base_branch` of the project's manifest, `main` when
    it declares none. The registry's branch, when it names one, is only where that manifest is read.
    A branch that is not there is not replaced by another: a job would be refused too."""
    from beeverforge.adapters.forge.registry import clone_url_for, repo_of
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.factory import looks_like_a_clone_url
    from beeverforge.loader import load_manifest_base_branch

    token = forge_token_for(project) or deployment_forge_token(project)
    where = clone_url_for(project, repo_of(project), token=token)
    named = load_manifest_base_branch(project, default="")
    if looks_like_a_clone_url(where):
        return _on_the_forge(project, where, named)
    repo = Path(where)
    base = (_manifest_at(project, repo, _head_of(repo, named)).base_branch if named
            else _the_branch_that_names_itself(project, repo))
    return repo, _head_of(repo, base)


def _on_the_forge(project, url: str, named: str) -> tuple[Path, str]:
    """`_the_base_of` a hosted project, asked of the forge now: a forge that does not answer is
    `NotRead`, never the clone it left here.

    A CHECKOUT OF ITS OWN FOR EACH OF THE TWO BRANCHES. A cache key holds one branch at a time, so
    under a shared one another reader moves it to the other branch between the sync and the read;
    and one that jobs stand on may be kept at an older commit (`RepoCache._serve`)."""
    from beeverforge.runtime.builders_reach import head_of
    from beeverforge.runtime.repo_cache import RepoCache, remote_default_branch

    def at(branch: str, key: str) -> tuple[Path, str]:
        path = RepoCache().sync(f"{project.name}-{key}", url, branch) if branch else None
        commit = head_of(path) if path is not None else ""
        if not commit:
            raise NotRead(f"its branch {branch!r} could not be read from its forge" if branch
                          else "its forge did not say which branch is the default")
        return path, commit

    start = named or remote_default_branch(url)
    path, commit = at(start, "guidelines")
    base = _manifest_at(project, path, commit).base_branch
    return (path, commit) if base == start else at(base, "guidelines-base")


def _the_branch_that_names_itself(project, repo: Path) -> str:
    """The base of a local repository whose branch the registry does not name: the one branch whose
    own committed manifest says it is the base.

    NOT THE MANIFEST THAT IS CHECKED OUT, nor `HEAD`: those are a job's branch, or an edit nobody
    committed, as often as the base. A branch cut from the base carries the base's name and not its
    own, so it is never the one. None, or two, is not known, and is said."""
    from beeverforge import namespace
    from beeverforge.loader import load_manifest
    from beeverforge.orchestrator.base_rules import at_each_branch

    if Path(project.manifest_path).is_absolute():       # the operator's file, on no branch
        return load_manifest(project, repo_root=repo).base_branch
    held = at_each_branch(repo, namespace.spellings(project.manifest_path))
    says = {text: _base_in(text) for text in set(held.values())}
    found = sorted(branch for branch, text in held.items() if says[text] == branch)
    if len(found) == 1:
        return found[0]
    raise NotRead(
        "its base branch cannot be told: "
        + (f"{', '.join(found[:5])} each say they are it" if found else "no branch's committed "
           "manifest names that branch as its `base_branch` (`main` when it declares none)")
        + ". Declare `base_branch` in the manifest on the base branch, or name that branch in the "
          "project's `tracker.options.base_branch`")


def _base_in(manifest: bytes) -> str:
    """The base branch a manifest's text names, `main` when it declares none, `""` when it cannot
    be read: a broken one speaks for no branch."""
    import yaml

    from beeverforge.contracts import Manifest
    from beeverforge.util import yaml_io

    try:
        said = yaml_io.load(manifest.decode("utf-8-sig"))
    except (yaml.YAMLError, ValueError):
        return ""
    if not isinstance(said, dict | None):
        return ""
    return str((said or {}).get("base_branch", Manifest.model_fields["base_branch"].default))


def _manifest_at(project, repo: Path, commit: str):
    from beeverforge import namespace
    from beeverforge.loader import load_manifest
    from beeverforge.orchestrator.base_rules import as_a_commit_has_them

    names = namespace.spellings(project.manifest_path)
    if _rev(repo, f"{commit}:{namespace.DIR}"):
        names = names[:1]       # with both folders there, the former one is not read (`TwoFolders`)
    with as_a_commit_has_them(repo, commit, names) as tree:
        return load_manifest(project, repo_root=tree)


def _head_of(repo: Path, branch: str) -> str:
    commit = _rev(repo, f"refs/heads/{branch}")
    if not commit:
        raise NotRead(f"its repository has no branch {branch!r}")
    return commit


def _rev(repo: Path, name: str) -> str:
    from beeverforge import gitowner, gitpin

    done = gitowner.run_git(repo, ["rev-parse", "--verify", "--quiet", name],
                            options=gitpin.HOOKLESS, timeout=30)
    return done.stdout.strip() if done.returncode == 0 else ""


def _fitted(named: list[str], tree: Path) -> list[dict]:
    """Every document of `named`, in the manifest's order, each with its text while it and the
    whole answer stay within the bounds."""
    from beeverforge.orchestrator.context import read_guidelines

    entries = []
    # WHAT NAMES THEM COMES FIRST, so a text never takes the room of a later document's line
    left = ANSWER_BYTES - _bytes(named) - 200 * (len(named) + 1)
    if left < 0:
        raise NotRead(f"its manifest names {len(named)} guidelines, more than one answer holds")
    for _, path, document, why in read_guidelines([("docs.guidelines", g) for g in named], tree):
        entry = {"path": path, "size": None, "text": None, "error": None}
        if document is None:
            entry["error"] = _WHY.get(why, "could not be read" if why.endswith("Error") else why)
        else:
            entry["size"] = document.chars_on_disk
            text = document.whole or document.text
            cost = _bytes(text) if len(text) <= DOC_CHARS else left + 1
            if cost <= left:
                entry["text"], left = text, left - cost
        entries.append(entry)
    return entries


def _bytes(value) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8", "surrogatepass"))
