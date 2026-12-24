"""Every source the product declares, mounted for the product role — sparsely, and fetched when a
turn mounts it (#268 slice 1; ADR-0052 D14, D16, D18 and D20's bound).

A PRODUCT IS NOT A REPOSITORY. It is a monolith, a monorepo, a front end and its services, and it
declares them as N sources in its context repository's `.beeverforge/product.yaml`. The
conversation mounted ONE of them — the registry project's `forge.repo` — so in a multi-repository
product the role could read the other services' concepts and could not open their code to check
them. It could repeat the map and could not look at the territory.

THE BOUNDARY IS `sources:` (ADR-0019 §8, #266 decision 1). A source is mounted because the product
declares it, never because something else names it — the registry project's own repository
included, which `config.resolve_product_link` already refuses to link unless `sources:` lists it.
A repository the product would reach and does not declare is NAMED, with that reason, and never
fetched.

THE FORGE CHOOSES THE HOST. An entry is read for the repository it names (`normalize_repo`), and the
clone is addressed by THIS project's forge (`clone_url_for`). A URL somebody wrote into `sources:`
therefore cannot aim the deployment's credential at a host of their choosing: `https://evil.example
/acme/web` is `acme/web` on the forge the registry authorised.

SPARSE, AND ON DEMAND (#266 decision 11). Each source is a `SparseRepoCache`: a partial clone
(commits and trees, and only the blobs a checkout asks for), checked out through a cone that leaves
out the directories holding nothing but pictures, fonts and archives. Nothing is cloned until a turn
mounts the source; a later turn fetches what moved, and a turn inside the freshness window
(`fresh_for()`, #369) asks the forge nothing and is served the source as it was. The sources are
brought up side by side, `parallel()` at a time (the operator's), so a turn waits for the slowest
of them rather than for their sum.

"COULD NOT MOUNT" IS NEVER "NOTHING THERE". A source that is not mounted is kept, with the reason,
and the prompt names it. The reason is one of a few fixed sentences chosen from what git said —
never git's own words, which carry the URL, and a URL can carry a token.

THE MAP IS CHECKED BEFORE IT IS GIVEN (D18). A source's module map is named to the role only after
it was verified against the code mounted for that source this turn — the check the coding agent's
`load_agent_knowledge` makes — and one that no longer matches is named as not given, with why.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.product")

#: How many sources are brought up at once when the operator does not say. Each is one git process
#: talking to one forge; eight keeps a large product's first turn short without opening a connection
#: per service. THE OPERATOR'S, NOT A CONSTANT (#369): at a few hundred sources eight is the bound
#: that decides how long a first turn waits, and only the deployment knows what its forge and its
#: machine take — `BEEVERFORGE_SOURCES_PARALLEL`, read by `parallel()`.
DEFAULT_PARALLEL = 8
#: The unreadable values this process has already said, so a turn does not repeat the warning.
_PARALLEL_SAID: set[str] = set()


def parallel() -> int:
    """`BEEVERFORGE_SOURCES_PARALLEL`, else `DEFAULT_PARALLEL`. READ WHEN THE SOURCES ARE BROUGHT
    UP, never at import (#185). A value that is not a positive number is the default, said once in
    the log: a bound nobody can read must not become no bound, nor one source at a time."""
    raw = (os.environ.get("BEEVERFORGE_SOURCES_PARALLEL") or "").strip()
    if not raw:
        return DEFAULT_PARALLEL
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        if raw not in _PARALLEL_SAID:
            _PARALLEL_SAID.add(raw)
            log.warning("BEEVERFORGE_SOURCES_PARALLEL=%r is not a positive number — %d sources "
                        "are brought up at once", raw, DEFAULT_PARALLEL)
        return DEFAULT_PARALLEL
    return value

#: How long a source brought up for the product role is served again without asking its forge,
#: when the operator does not say. An unmoved source already costs one question and no checkout
#: (#372), and one question per source is still N round trips per message. A minute covers the
#: back-and-forth of a conversation and is the most a merge waits to reach the role; `0` asks every
#: turn. `BEEVERFORGE_SOURCES_FRESH_SECONDS`, read by `fresh_for()` (#369).
DEFAULT_FRESH_SECONDS = 60
_FRESH_SAID: set[str] = set()


def fresh_for() -> float:
    """`BEEVERFORGE_SOURCES_FRESH_SECONDS`, else `DEFAULT_FRESH_SECONDS`, read now (#185). `0` is a
    value — no window. A value that is not a number of seconds is the default, said once."""
    raw = (os.environ.get("BEEVERFORGE_SOURCES_FRESH_SECONDS") or "").strip()
    if not raw:
        return DEFAULT_FRESH_SECONDS
    try:
        value = float(raw)
    except ValueError:
        value = -1.0
    # `float()` reads "inf" and "nan": inf would be a window that never closes, and nan compares
    # false with everything, so both are refused by name like any other unreadable value
    if not 0 <= value < float("inf"):
        if raw not in _FRESH_SAID:
            _FRESH_SAID.add(raw)
            log.warning("BEEVERFORGE_SOURCES_FRESH_SECONDS=%r is not a number of seconds — a "
                        "source is served for %d seconds without asking its forge again", raw,
                        DEFAULT_FRESH_SECONDS)
        return DEFAULT_FRESH_SECONDS
    return value


# ── why a source is not mounted: said in the prompt, and nothing else is ───────────────────────

NOT_DECLARED = ("it is not among the product's `sources:` in `.beeverforge/product.yaml`, so it "
                "is never mounted")
UNREADABLE_ENTRY = ("`sources:` names it in a form that is not a repository reference, so it is "
                    "never mounted")
NO_SOURCES = ("the product's `.beeverforge/product.yaml` could not be read, so no source is "
              "mounted")
NOT_AUTHORISED = "this deployment's credential is not authorised to read it"
NOT_FOUND = ("its forge says it does not exist, or does not let this deployment's credential see "
             "it")
NO_BRANCH = "the branch it is read from does not exist in it"
UNREACHABLE = "its forge could not be reached just now"
NOT_ADDRESSABLE = "this deployment's forge cannot address it"
NOT_CHECKED_OUT = "it could not be checked out"

#: What git says, in order: the first family a message matches decides. Authorisation first,
#: because a refused credential also reads "unable to access" and "not found" on some forges; a
#: missing branch before a missing repository, because git says "Remote branch x not found".
_SAID = (
    (NOT_AUTHORISED, ("authentication failed", "returned error: 401", "returned error: 403",
                      "http 401", "http 403", "invalid username or password",
                      "could not read username", "could not read password", "permission denied",
                      "access denied", "unauthorized", "forbidden")),
    (NO_BRANCH, ("remote branch", "couldn't find remote ref", "invalid reference")),
    (NOT_FOUND, ("repository not found", "not found", "does not exist",
                 "does not appear to be a git repository", "no such file or directory",
                 "tf401019")),
    (UNREACHABLE, ("could not resolve host", "failed to connect", "connection refused",
                   "connection timed out", "operation timed out", "timed out", "network is "
                   "unreachable", "unable to access", "connection reset", "early eof")),
)


def declared_elsewhere(project, path) -> str:
    """The base branch the manifest in the checkout at `path` declares, when that checkout is on
    another one: where jobs start from, so what the product's code is read at (#1233). `""` when
    the registry names a branch (it wins), when the manifest names none, or when it cannot be read,
    which is said in the log."""
    from beeverforge.loader import load_manifest, load_manifest_base_branch
    from beeverforge.runtime.repo_cache import current_branch

    if load_manifest_base_branch(project, default=""):
        return ""
    try:
        declared = load_manifest(
            project.model_copy(update={"repo_path": str(path)})).declared_base_branch
    except FileNotFoundError:
        return ""
    except Exception as exc:  # noqa: BLE001 — the default branch is read, as before
        log.warning("product: the manifest of %s could not be read for its base branch (%s)",
                    getattr(project, "name", "?"), type(exc).__name__)
        return ""
    return declared if declared != current_branch(path) else ""


def no_declared_branch(branch: str) -> str:
    """What the prompt says when the branch the manifest declares is not on the forge."""
    return f"the base branch its manifest declares, `{branch}`, could not be checked out"


def why_not(said: str) -> str:
    """The sentence the prompt says about a source git could not bring up, from what git said."""
    text = (said or "").lower()
    for sentence, words in _SAID:
        if any(w in text for w in words):
            return sentence
    return NOT_CHECKED_OUT


# ── what the product declares ──────────────────────────────────────────────────────────────────

#: A URL's userinfo, which is where a pasted clone URL keeps a token.
_USERINFO = re.compile(r"([a-z][a-z0-9+.-]*://)[^@/\s]+@", re.IGNORECASE)


@dataclass(frozen=True)
class Declared:
    """The product's `sources:`, read.

    `sources` is `(coordinate, spelling)` in the order declared and once each: the coordinate is
    the canonical name everything here is keyed and shown by, the spelling is what the forge is
    asked to clone (`sources:`'s own case, when it is the coordinate and nothing more — a URL, a
    suffix or a query is replaced by the coordinate, so the forge and not the declaration chooses
    the host). `refused` is every entry that names no repository, keyed by what was written with
    any credential taken out. `error` says why the file could not be read, when it could not."""

    sources: tuple[tuple[str, str], ...] = ()
    refused: dict[str, str] = field(default_factory=dict)
    error: str = ""

    @property
    def repos(self) -> list[str]:
        return [coordinate for coordinate, _ in self.sources]


def declared(docs_path) -> Declared:
    """What `.beeverforge/product.yaml` in the documentation checkout at `docs_path` declares."""
    from beeverforge.product.config import normalize_repo
    from beeverforge.product.loader import _read_docs_manifest

    docs, error = _read_docs_manifest(Path(docs_path))
    if docs is None:
        return Declared(error=error or "unreadable")
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    refused: dict[str, str] = {}
    for entry in docs.sources:
        written = str(entry or "").strip()
        coordinate = normalize_repo(written)
        if not coordinate:
            from beeverforge.product.model import scrub_credentials

            refused[scrub_credentials(_USERINFO.sub(r"\1", written)) or "(empty)"] = \
                UNREADABLE_ENTRY
            continue
        if coordinate in seen:
            continue
        seen.add(coordinate)
        # THE SPELLING IS KEPT ONLY WHEN IT IS THE COORDINATE, in the case it was written in. A
        # URL, a `.git`, a query — anything a forge's URL builder could read as more than a name —
        # is replaced by the coordinate, so the forge is asked for exactly that repository.
        plain = written.strip("/")
        out.append((coordinate, plain if plain.lower() == coordinate else coordinate))
    return Declared(sources=tuple(out), refused=refused)


#: What each project's product declared when it was last read: until when that is used again, the
#: answer, and how many readings in a row did not read it.
_DECLARED_AT: BoundedDict[tuple[str, str, str], tuple[float, Declared, int]] = BoundedDict(512)
DECLARED_KEPT_SECONDS = 60.0
#: How long a forge that did not answer is left alone: the first time, doubled at each time after
#: it, and never past the second.
ASKED_AGAIN_FIRST = 30.0
ASKED_AGAIN_AT_MOST = 300.0


def _now() -> float:
    return time.monotonic()


def _pause(failed: int) -> float:
    """The pause after `failed` fetches in a row that failed."""
    return min(ASKED_AGAIN_FIRST * 2 ** min(failed - 1, 10), ASKED_AGAIN_AT_MOST)


def declared_by(project) -> Declared:
    """What the product of `project` declares, for a caller that has no checkout in hand — the
    queue, the pickup, a start, a board read that says which cards are ready. `Declared()` for a
    project of no product: nothing but its own repository is its product's. `error` says why it
    could not be read, which is never "it declares nothing"; a product whose declarations disagree
    with the registry is not read either (`config.resolve_product_link`).

    ONE FETCH OF THE CONTEXT REPOSITORY, used again for `DECLARED_KEPT_SECONDS`: a queue is read
    every few seconds and `sources:` changes a few times in a product's life. One that FAILED is
    used again too, for a pause that grows (`_pause`), so a forge that is down is not asked at every
    reading; the log says it once, until it is read again. The requirements are not read here."""
    from beeverforge.runtime.repo_cache import default_root

    product = getattr(project, "product", None)
    docs_repo = str(getattr(product, "docs_repo", "") or "").strip()
    if not docs_repo or getattr(product, "enabled", True) is False:
        return Declared()
    name = str(getattr(project, "name", "") or "")
    key = (str(default_root()), name, docs_repo)
    held = _DECLARED_AT.get(key)
    if held is not None and _now() < held[0]:
        return held[1]
    found, fetched = _fetch_declared(project, name, docs_repo)
    unread = (held[2] if held is not None else 0) + 1 if found.error else 0
    _DECLARED_AT[key] = (_now() + (DECLARED_KEPT_SECONDS if fetched else _pause(unread)), found,
                         unread)
    if unread == 1:
        log.warning("BEEVERFORGE_SOURCES_UNREAD project=%s — what the product declares could not "
                    "be read (%s), so no card of another of its repositories starts. It is asked "
                    "again by itself, and this is not said again until it was read", name,
                    found.error)
    return found


def _fetch_declared(project, name: str, docs_repo: str) -> tuple[Declared, bool]:
    """`(what the product declares, whether its context repository was fetched)`, asked now."""
    from beeverforge.product.config import resolve_product_link
    from beeverforge.product.loader import DOCS_CACHE_SUFFIX, _read_docs_manifest
    from beeverforge.runtime.repo_cache import RepoCache

    try:
        from beeverforge.adapters.forge.registry import clone_url_for
        from beeverforge.credentials import deployment_forge_token, forge_token_for

        token = forge_token_for(project) or deployment_forge_token(project)
        path = RepoCache().sync(f"{name}{DOCS_CACHE_SUFFIX}",
                                clone_url_for(project, docs_repo, token=token),
                                project.product.declared_docs_branch)
    except Exception as exc:  # noqa: BLE001 — not read, said by the caller
        return Declared(error=f"the context repository could not be checked out "
                              f"({type(exc).__name__})"), False
    if path is None:
        return Declared(error="the context repository could not be checked out"), False
    docs, error = _read_docs_manifest(path)
    link = resolve_product_link(project=project, docs=docs, docs_error=error)
    return (declared(path) if link.active else Declared(error=link.reason)), True


# ── bringing them up ───────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Checkout:
    """One source brought up for a turn — its cached checkout, or why there is none."""

    path: Path | None = None
    why: str = ""
    left_out: tuple[str, ...] = ()


@dataclass
class Checkouts:
    """Every declared source, brought up: where each is, why each missing one is not, and which
    one is the registry project's own repository (`""` when the product does not declare it)."""

    placed: dict[str, Path] = field(default_factory=dict)
    missing: dict[str, str] = field(default_factory=dict)
    left_out: dict[str, tuple[str, ...]] = field(default_factory=dict)
    own: str = ""
    declared: tuple[str, ...] = ()


def check_out(own_repo: str, found: Declared,
              checkout: Callable[[str, str, bool], Checkout]) -> Checkouts:
    """Every source `found` declares, brought up side by side through `checkout(coordinate,
    spelling, own)` — and nothing else.

    `own_repo` is the registry project's repository. It is brought up when the product declares it,
    like every other source; when it does not, it is named as not declared and never fetched, which
    is the boundary this function exists to hold."""
    from beeverforge.product.config import normalize_repo, repo_match

    out = Checkouts(missing=dict(found.refused), declared=tuple(found.repos))
    if found.error:
        if own_repo:
            out.missing[normalize_repo(own_repo) or own_repo] = NO_SOURCES
        return out
    out.own = next((c for c in found.repos if own_repo and repo_match(own_repo, c)), "")
    if own_repo and not out.own:
        out.missing[normalize_repo(own_repo) or own_repo] = NOT_DECLARED
    if not found.sources:
        return out

    def one(source: tuple[str, str]) -> Checkout:
        coordinate, spelling = source
        try:
            return checkout(coordinate, spelling, coordinate == out.own)
        except Exception as exc:  # noqa: BLE001 — one source's trouble never costs the others
            log.warning("product: could not bring up the source %s (%s)", coordinate,
                        type(exc).__name__)
            return Checkout(why=NOT_CHECKED_OUT)

    with ThreadPoolExecutor(max_workers=min(parallel(), len(found.sources)),
                            thread_name_prefix="product-source") as pool:
        results = list(pool.map(one, found.sources))
    for (coordinate, _), got in zip(found.sources, results, strict=True):
        if got.path is not None:
            out.placed[coordinate] = got.path
            out.left_out[coordinate] = got.left_out
        else:
            out.missing[coordinate] = got.why or NOT_CHECKED_OUT
    return out


# ── what the prompt says about each ────────────────────────────────────────────────────────────

NO_MAP = "no module map is published for it yet"
MAP_UNREADABLE = "its module map could not be read"
MAP_STALE = ("its module map no longer matches the code mounted for it — the code moved since the "
             "map was drawn — so it is not given")


@dataclass(frozen=True)
class Mount:
    """One declared source as this turn's view holds it, and as the prompt says it.

    Paths are relative to the root the role stands in. `path` is "" when the source is not mounted,
    and `why` says why; `map` is "" when no module map is given for it, and `map_why` says why."""

    repo: str
    path: str = ""
    why: str = ""
    own: bool = False
    left_out: tuple[str, ...] = ()
    map: str = ""
    map_why: str = ""


def bundle_home(docs_root, repo: str) -> Path | None:
    """The folder of `repo`'s knowledge in the context repository (`.okf/repos/<owner>--<name>/`),
    or None.

    Found by the NAME IT WAS PUBLISHED UNDER, which is the spelling the pipeline was handed — the
    registry's `forge.repo` or the onboarding's — and not necessarily the one `sources:` uses: an
    exact folder first, then the same folder in another case, then the same repository written
    with less qualification (a bare Azure name beside its `organisation/project/name`)."""
    from beeverforge.knowledge.pipeline import okf_subpath
    from beeverforge.product.config import repo_match

    exact = Path(docs_root) / okf_subpath(repo)
    if exact.is_dir():
        return exact
    try:
        folders = sorted(p for p in exact.parent.iterdir() if p.is_dir())
    except OSError:
        return None
    for folder in folders:
        if folder.name.lower() == exact.name.lower():
            return folder
    for folder in folders:
        if repo_match(folder.name.replace("--", "/"), repo):
            return folder
    return None


#: The maps that were found true of a source, by (repository, the map's own bytes, what of the
#: code was mounted) — so that a turn where neither moved does not read every file again (#74).
#: Only a YES is kept: a map refused is looked at again, since a read that failed is one reason.
_TRUE_MAPS = BoundedDict(4096)


def _digest_of(folder: Path) -> str:
    """The bytes of a map's folder, as one hash, or "" when they cannot all be read."""
    found = hashlib.sha256()
    try:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                data = path.read_bytes()
                found.update(f"{path.relative_to(folder).as_posix()}:{len(data)}:".encode() + data)
    except OSError:
        return ""
    return found.hexdigest()


def module_map(docs_root, repo: str, code: Path, *, at: str = "") -> tuple[Path | None, str]:
    """`repo`'s module map, CHECKED AGAINST `code` — the tree mounted for it this turn: `(file, "")`
    when it may be read, `(None, why)` when it may not.

    The same gate the coding agent's map passes (`knowledge/staleness.py::is_trustworthy`): every
    file it was drawn from is still there with the same bytes, and every link it holds still
    resolves. A map that fails is not given, because a map that points at code which moved is worse
    than no map — it sends the reader to the wrong place with confidence.

    `at` names what `code` holds (the source's commit and what was left out of it): the same map
    over the same `at` is not read against the files again. "" reads them every time."""
    from beeverforge.knowledge.bundle import MODULES_FILE, read_bundle_dir
    from beeverforge.knowledge.staleness import is_trustworthy

    home = bundle_home(docs_root, repo) if docs_root is not None else None
    if home is None or not (home / MODULES_FILE).is_file():
        return None, NO_MAP
    digest = _digest_of(home) if at else ""
    key = (repo, digest, at)
    if digest and _TRUE_MAPS.get(key):
        return home / MODULES_FILE, ""
    bundle = read_bundle_dir(home)
    if bundle is None:
        return None, MAP_UNREADABLE
    if not is_trustworthy(bundle, code):
        return None, MAP_STALE
    if digest:
        _TRUE_MAPS[key] = True
    return home / MODULES_FILE, ""


__all__ = ["DEFAULT_FRESH_SECONDS", "DEFAULT_PARALLEL", "MAP_STALE", "NOT_AUTHORISED",
           "NOT_DECLARED", "NOT_FOUND", "NO_MAP", "UNREACHABLE", "Checkout", "Checkouts",
           "Declared", "Mount", "bundle_home", "check_out", "declared", "fresh_for", "module_map",
           "parallel", "why_not"]
