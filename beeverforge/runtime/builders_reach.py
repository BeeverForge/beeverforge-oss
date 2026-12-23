"""WHAT THE BUILDER WILL HAVE, read in one place for every door that judges a card against it.

The start door (`runtime/ready.py::before_the_lane`) and every writer of cards (the classic
breakdown, a session's `write_cards`, the Tech Lead's repair cards) ask the same question — can
the builder deliver every criterion with what it will have? — so they are fed by the same
function (`the_builders_reach`): the code checkout at the head of its base, the product's context
repository at the commit a run would be lent, the requirement's text, the gates, the files by name.

AT WRITING (`Writing`) the checkout is the worker's served one (`RepoCache`), read once for a
list of cards and bounded in time: a part that cannot be read just now is None, which judges
nothing and refuses nothing, and is said in the log once.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from beeverforge import gitpin

log = logging.getLogger(__name__)

#: How long a writer waits for the served checkout before it judges without the code. A card
#: written while the cache is slow is never held for the cache.
WRITING_SECONDS = 20.0


def head_of(repo_path: Path) -> str:
    """The commit a checkout stands on, `""` when git cannot say."""
    # hooks off: `repo_path` is the shared repo cache, whose hooks a pass can write
    head = subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(repo_path), "rev-parse", "HEAD"],
                          capture_output=True, text=True, timeout=30, check=False)
    return head.stdout.strip() if head.returncode == 0 else ""


def the_builders_reach(project, ticket, manifest, checkout, *, delivered=None, cache=None):
    """WHAT A RUN OF `ticket` WOULD HAVE, as the contract and the rehearsal's verification read it
    (`product/contract.py::Reach`) — exactly the builder's reach: the code checkout at the head a
    run checks out (a file or a folder of it), the product's context repository at the commit the
    run would be lent (`product_material.reach_for`, its pin else the head) and at any commit a card
    cites, the requirement's text as the run would be handed it, and the project's blocking gates.
    Each part that cannot be read is None, which the contract judges nothing on: no `checkout`
    (the product has no code yet, the cache cannot be reached) leaves the code parts None, and no
    `manifest` leaves the gates and what hangs on the manifest None.

    ONE FUNCTION FOR EVERY DOOR: the start door (`activities._the_builders_reach`) and the writers
    (`Writing`, through `product/cards.py::floor`) build the reach here, so a card is judged on
    exactly what its builder will have, at writing as at the start. `delivered` is how the board
    answers whether another card's delivery is there (None where the board is not asked), and
    `cache` where the context repository is served from (None: the worker's repository cache)."""
    from beeverforge.product import contract, criterion_kinds, readiness
    from beeverforge.runtime import product_material

    root = Path(checkout).resolve() if checkout is not None else None

    def code(path: str) -> bool:
        try:
            target = (root / contract.relative(path)).resolve()
            target.relative_to(root)
            return target.exists() and ".git" not in target.relative_to(root).parts
        except (OSError, ValueError):
            return False

    docs = product_material.docs_repo_of(project)
    listed: dict = {}

    def code_files() -> list[str] | None:
        # THE CHECKOUT'S FILES, listed once and only when a card names material without a path
        # (`contract.supplied`); bounded as the product's documents are. A listing cut at the
        # bound is NOT the checkout: it is unknown (None), never a tree a file is missing from
        if "code" not in listed:
            import os

            out: list[str] = []
            for top, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
                out += [(Path(top) / f).relative_to(root).as_posix() for f in files]
                if len(out) >= product_material.FILES_MAX:
                    break
            listed["code"] = None if len(out) >= product_material.FILES_MAX else out
        return listed["code"]

    return contract.Reach(
        code=code if root is not None else None,
        code_commit=head_of(root) if root is not None else "",
        context=product_material.reach_for(project, ticket, cache=cache) if docs else None,
        context_at=product_material.exists_at(project, cache=cache) if docs else None,
        context_commit=product_material.lent_commit(project, ticket, cache=cache) if docs else "",
        context_repo=docs,
        requirement=(product_material.requirement_text(project, ticket, cache=cache)
                     if docs else None),
        gates=tuple(readiness.gates_of(manifest)) if manifest is not None else None,
        docs_folders=(readiness.docs_folders(manifest) if manifest is not None
                      else readiness.DOCS_FOLDERS),
        # proof at the source: what is seen after the merge needs a watched pipeline, and a
        # reading a review the project runs
        watch=(getattr(manifest, "post_merge_deploy", None) is not None
               if manifest is not None else None),
        review=(getattr(manifest, "review_mode", "advisory") != "off"
                if manifest is not None else None),
        artefacts=(criterion_kinds.looks_inside_the_run(project, manifest)
                   if manifest is not None else None),
        delivered=delivered,
        code_files=code_files if root is not None else None,
        context_files=((lambda: product_material.files_for(project, ticket, cache=cache))
                       if docs else None))


class Writing:
    """THE BUILDER'S REACH FOR THE CARDS OF ONE LIST, read once. A writer builds one, and asks
    `reach(repo)` for every card: the served checkout of the repository is brought up to the head
    of its base once, never a clone per card, and what could not be read is said in the log once
    and stays unread for the whole list."""

    def __init__(self, project, *, seconds: float | None = None, docs=None) -> None:
        self.project = project
        #: the context repository's checkout the writer already holds (`ProductContext.docs_path`):
        #: the reach reads the documents from THAT tree, the one the writer reads them from, and
        #: never clones them a second time
        self.docs = docs
        self.seconds = WRITING_SECONDS if seconds is None else seconds
        self._read: dict[str, object] = {}

    def reach(self, repo: str = ""):
        """The `Reach` for a card of `repo` (`""`: the project's own), or None when nothing could
        be read at all. Never raises, and never waits past `seconds`."""
        if repo not in self._read:
            self._read[repo] = self._bounded(repo)
        return self._read[repo]

    def _bounded(self, repo: str):
        from concurrent.futures import ThreadPoolExecutor
        from concurrent.futures import TimeoutError as Slow

        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="writing-reach")
        try:
            return pool.submit(self._build, repo).result(timeout=self.seconds)
        except Slow:
            log.warning("BEEVERFORGE_WRITING_REACH_SLOW project=%s — the code was not read within "
                        "%.0fs: the cards of this list are judged without it",
                        getattr(self.project, "name", "?"), self.seconds)
        except Exception as exc:  # noqa: BLE001 — a failure to ASK is not a verdict
            log.warning("BEEVERFORGE_WRITING_REACH_UNREAD project=%s (%s) — the cards of this list "
                        "are judged without what the builder will have",
                        getattr(self.project, "name", "?"), str(exc)[:160])
        finally:
            pool.shutdown(wait=False)
        return None

    def _build(self, repo: str):
        checkout, manifest, why = served_checkout(self.project, repo)
        if checkout is None:
            log.warning("BEEVERFORGE_WRITING_CODE_UNREAD project=%s — %s: the code is not looked "
                        "at for the cards of this list", getattr(self.project, "name", "?"), why)
        elif manifest is None:
            log.info("BEEVERFORGE_WRITING_MANIFEST_UNREAD project=%s — %s",
                     getattr(self.project, "name", "?"), why)
        return the_builders_reach(self.project, None, manifest, checkout,
                                  cache=_Served(self.docs) if self.docs else None)


def served_checkout(project, repo: str = ""):
    """`(checkout, manifest, why)` of `repo` as the start door reads them: the worker's served
    checkout at the head of its base (`RepoCache`, the cache key the door uses), and the manifest
    inside it. A part that could not be read is None and `why` says so; never raises."""
    from beeverforge.adapters.forge.registry import clone_url_for, repo_of
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.loader import load_manifest, load_manifest_base_branch
    from beeverforge.runtime.card_repo import _checkout_key
    from beeverforge.runtime.repo_cache import RepoCache, current_branch

    if not (repo or repo_of(project)):
        return None, None, "the project names no code repository"
    try:
        token = forge_token_for(project) or deployment_forge_token(project)
        key = _checkout_key(project, repo) if repo else project.name
        url = clone_url_for(project, repo, token=token)
        asked = load_manifest_base_branch(project, default="")
        path = RepoCache().sync(key, url, asked)
        if path is None and asked and key != project.name:
            path = RepoCache().sync(key, url, "")
    except Exception as exc:  # noqa: BLE001
        return None, None, f"the code repository could not be reached ({str(exc)[:120]})"
    if path is None:
        return None, None, "the code repository could not be reached"
    try:
        manifest = load_manifest(project.model_copy(update={"repo_path": str(path)}))
        declared = manifest.declared_base_branch
        if declared and declared != current_branch(path):
            again = RepoCache().sync(key, url, declared)
            path = again if again is not None else path
    except Exception as exc:  # noqa: BLE001 — the code is still there to look at
        return path, None, f"its manifest could not be read ({str(exc)[:120]})"
    return path, manifest, ""


class _Served:
    """A repository cache that answers with a checkout somebody already holds."""

    def __init__(self, path) -> None:
        self.path = Path(path)

    def sync(self, project: str, clone_url: str, base_branch: str = "") -> Path | None:
        del project, clone_url, base_branch
        return self.path


#: WHAT A CARD CAN BE GIVEN TO READ: a document it must follow, a table of data. Only these are
#: judged at writing, and only when certainly nowhere; anything else a card names (code, project
#: and configuration files of any stack, a folder) is most often what the card itself creates,
#: which no writer can tell from what is nowhere, so it is left to the start door. A list of what
#: a card creates would miss the next stack; a list of what it reads can only miss in the safe
#: direction.
_INPUT = frozenset({"md", "markdown", "txt", "rst", "adoc", "csv", "tsv", "pdf", "doc", "docx",
                    "xls", "xlsx", "ppt", "pptx"})


def in_terms_of(reach, spell):
    """`reach` whose code answers as a writer may judge it, REFUSING ONLY WHAT IS CERTAINLY
    NOWHERE: a path is there when it is as written or as the repository itself reads it (`spell`:
    the role writes `src/<name>/…`, its view's terms), and whatever is not an input document
    (code, configuration, a folder) is left to the start door, which has the board as it is then
    (the card may be the one that creates it). A document or a data table that is nowhere stays
    missing. None stays None."""
    from dataclasses import replace

    if reach is None or reach.code is None:
        return reach
    real = reach.code

    def there(path: str) -> bool:
        if real(path):
            return True
        try:
            turned = spell(path)
        except Exception as exc:  # noqa: BLE001 — a path that cannot be turned is looked up as written
            log.info("BEEVERFORGE_WRITING_PATH_NOT_TURNED %s (%s)", str(path)[:120], str(exc)[:120])
            turned = path
        if isinstance(turned, str) and turned != path and real(turned):
            return True
        named = str(path)
        return named.rsplit(".", 1)[-1].lower() not in _INPUT if "." in named else True

    return replace(reach, code=there)
