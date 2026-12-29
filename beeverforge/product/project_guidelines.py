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
    from beeverforge import namespace
    from beeverforge.loader import load_manifest
    from beeverforge.orchestrator.base_rules import as_a_commit_has_them

    repo, commit = _the_base_of(project)
    # The manifest too is the commit's: what it names and what they say are then one revision
    with as_a_commit_has_them(repo, commit, namespace.spellings(project.manifest_path)) as tree:
        named = load_manifest(project, repo_root=tree).docs.guidelines
    with as_a_commit_has_them(repo, commit, named) as tree:
        return {"revision": commit, "guidelines": _fitted(named, tree)}


def _the_base_of(project) -> tuple[Path, str]:
    """`(a repository, the commit of the project's base branch in it)`: a hosted project's is the
    checkout the start door reads (`served_checkout`), a local one's is its own repository, whose
    HEAD is whatever branch somebody stands on."""
    from beeverforge.adapters.forge import registry
    from beeverforge.factory import looks_like_a_clone_url
    from beeverforge.loader import load_manifest, load_manifest_base_branch
    from beeverforge.runtime.builders_reach import head_of, served_checkout
    from beeverforge.runtime.repo_cache import current_branch

    where = registry.clone_url_for(project)
    if looks_like_a_clone_url(where):
        checkout, manifest, why = served_checkout(project)
        if checkout is None or manifest is None:
            raise RuntimeError(why)
        base = manifest.declared_base_branch
        # `served_checkout` keeps the checkout it has when the declared branch cannot be fetched
        commit = head_of(checkout) if base in ("", current_branch(checkout)) else ""
    else:
        checkout = Path(where)
        base = (load_manifest_base_branch(project, default="")
                or load_manifest(project, repo_root=checkout).declared_base_branch)
        commit = next(filter(None, (_commit_of(checkout, ref) for ref in (
            [f"refs/heads/{base}"] if base else ["refs/heads/main", "HEAD"]))), "")
    if not commit:
        raise NotRead(f"its base branch {base or 'main'!r} names no commit in its repository")
    return checkout, commit


def _commit_of(repo: Path, ref: str) -> str:
    from beeverforge import gitowner, gitpin

    done = gitowner.run_git(repo, ["rev-parse", "--verify", "--quiet", ref],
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
