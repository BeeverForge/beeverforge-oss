"""What the product role can read — its documents, and each declared source's knowledge bundle and
concepts, each with its date or none — and the one sentence that says how missing concepts get
made (#493).

A PRODUCT WITH NO CONCEPTS WAS SILENT. A product onboarded after its code existed could sit with no
bundle while the scheduled refresh ran every six hours: the refresh publishes the module map, the
system layer and the documents, and the concepts come only from the onboarding backfill
(`onboarding/onboard.py::onboard_product_context`), which it does not run. The role answered "no
knowledge bundle yet" and nothing else said why. The refresh, `beeverforge doctor` and the product
page now read this one module, so the three cannot tell three stories.

READ AS THE ROLE READS IT: the sources `sources.declared` lists, each bundle where
`sight.bundles_of` finds it (its front door present), its date the manifest's `generated_at`, its
concepts `okf.read_concepts`. An unreadable manifest is said with its why, never as "none"
(ADR-0045): an unreadable bundle is not an absent one. Nothing here raises; a read that failed is
carried as `why`.

NO EXCEPTION TEXT REACHES THE PAGE. A cause names paths and hosts on the worker; the page gets one
fixed sentence per item that could not be read (`UNREAD`), and the cause goes to the worker's log
once — again only when it changes — as the readiness checks do (`observability/health.py`).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TypedDict

from beeverforge.util.bounded import BoundedDict

log = logging.getLogger(__name__)

#: Why bundle and concepts are unknown when the context repository has no checkout here.
NO_CHECKOUT = "the context repository could not be read here, so its bundles are not known"

#: What the page says of an item that could not be read. Fixed: the cause goes to the log.
UNREAD = "could not be read — see the worker's log"

#: Each unread item's last logged cause in this process, so the log says a cause once, not on every
#: read. Keyed by the items a deployment reads (its sources, its documents' index), and capped: an
#: evicted item only logs its cause once more.
_LOGGED: BoundedDict[str, str] = BoundedDict(512)


def _unread(item: str, key: str, cause: object) -> str:
    """`<item> could not be read — see the worker's log`, the cause logged once under `key`."""
    said = f"{type(cause).__name__}: {cause}" if isinstance(cause, BaseException) else str(cause)
    if _LOGGED.get(key) != said:
        _LOGGED[key] = said
        log.warning("BEEVERFORGE_PRODUCT_UNREAD %s could not be read: %s", key, said)
    return f"{item} {UNREAD}"


def backfill_remedy(project_name: str) -> str:
    """How concepts get made: the one sentence the refresh, doctor and the page all say."""
    return (f"concepts come only from the onboarding backfill (`onboard_product_context`), which "
            f"the scheduled refresh does not run — run `beeverforge onboard {project_name} --yes` "
            f"on the worker, and raise `okf_concept_budget` in `.beeverforge/project.yaml` for "
            f"more concepts per pass")


def no_concepts_said(project_name: str, repos: list[str]) -> str:
    """`<repos> has/have no concepts published: <remedy>`, or "" when `repos` is empty."""
    if not repos:
        return ""
    verb = "has" if len(repos) == 1 else "have"
    return f"{', '.join(repos)} {verb} no concepts published: {backfill_remedy(project_name)}"


class SourceRead(TypedDict):
    """One declared source as the role reads it — the contract the refresh, doctor and the page
    share. `bundle` is whether its front door is present; `bundle_at` and `concepts_at` are ISO
    dates or None; `why` says what could not be read, "" when everything could."""

    repo: str
    bundle: bool
    bundle_at: str | None
    concepts: int
    concepts_at: str | None
    why: str


def _source(repo: str, home: Path | None) -> SourceRead:
    """One declared source as the role reads it."""
    from beeverforge.knowledge import okf

    out: SourceRead = {"repo": repo, "bundle": home is not None, "bundle_at": None, "concepts": 0,
           "concepts_at": None, "why": ""}
    if home is None:
        return out
    try:
        manifest = okf.load_manifest(home)
        out["bundle_at"] = (manifest.generated_at or None) if manifest is not None else None
    except Exception as exc:  # an unreadable manifest is said with its why
        out["why"] = _unread("its manifest", f"{home} manifest", exc)
    try:
        concepts = okf.read_concepts(home)
    except Exception as exc:  # a failed read is said, never counted as none
        out["why"] = out["why"] or _unread("its concepts", f"{home} concepts", exc)
        return out
    out["concepts"] = len(concepts)
    out["concepts_at"] = max((c.generated_at for c in concepts if c.generated_at), default=None)
    return out


def _declared(docs_root: Path) -> tuple[list[str], str]:
    """`(repos, why)` — the declared sources, or why they could not be read."""
    from beeverforge.product.sources import declared

    item, key = "the product's sources", f"{docs_root} sources"
    try:
        found = declared(docs_root)
    except Exception as exc:  # a failed read is a why, never a raise
        return [], _unread(item, key, exc)
    return found.repos, _unread(item, key, found.error) if found.error else ""


def sources_read(docs_root: Path) -> list[SourceRead]:
    """Every declared source: whether it has a bundle, the bundle's date, its concept count and
    the latest concept's date, and why when something could not be read. Never raises."""
    return declared_sources_read(docs_root)[0]


def declared_sources_read(docs_root: Path) -> tuple[list[SourceRead], str]:
    """`(sources_read(docs_root), why)` — `why` the fixed sentence when the declared sources could
    not be read, "" otherwise, so an unreadable `sources:` is never said as none (ADR-0045)."""
    repos, why = _declared(docs_root)
    return _sources_of(docs_root, repos), why


def _sources_of(docs_root: Path, repos: list[str]) -> list[SourceRead]:
    """`repos` as the role reads them in the checkout at `docs_root`. Never raises."""
    from beeverforge.product.sight import bundles_of

    try:
        homes = bundles_of(Path(docs_root), repos)
    except Exception as exc:  # a failed read is a why, never a raise
        why = _unread("its bundle", f"{docs_root} bundles", exc)
        return [{"repo": r, "bundle": False, "bundle_at": None, "concepts": 0,
                 "concepts_at": None, "why": why}
                for r in repos]
    return [_source(repo, homes.get(repo)) for repo in repos]


def lacking_concepts(sources: list[SourceRead]) -> list[str]:
    """Those of `sources` with no bundle, or a bundle that holds no concept.

    A SOURCE WHOSE READ FAILED IS NOT AMONG THEM (ADR-0045, the review of #866): its `why` says
    what could not be read, and a failed read is said, never counted as none — counting it would
    send the operator to re-run the onboarding backfill, an agent pass, over a read error."""
    return [s["repo"] for s in sources
            if not s["why"] and (not s["bundle"] or not s["concepts"])]


def missing_concepts(docs_root: Path) -> list[str]:
    """The declared sources with no bundle, or a bundle that holds no concept."""
    return lacking_concepts(sources_read(docs_root))


def _documents(project) -> dict:
    from beeverforge.product.documents import ingest
    from beeverforge.product.key import product_key

    try:
        seen = ingest.overview(product_key(project))
    except Exception as exc:  # an unreadable index is said, never "no documents"
        key = f"{getattr(project, 'name', project)} documents"
        return {"count": None, "at": None, "why": _unread("the documents' index", key, exc)}
    return {"count": int(seen.get("read") or 0), "at": seen.get("checked_at") or None}


def _latest(values) -> str | None:
    return max((v for v in values if v), default=None)


def what_the_role_reads(project, docs_root: Path | str | None) -> dict:
    """`{"documents", "bundle", "concepts", "sources"}`, each `at` an ISO date or None. Never
    raises: a read that failed is carried as `why`. No `docs_root` (None or "") is a context
    repository with no checkout here, said as such."""
    documents = _documents(project)
    if not docs_root:
        return {"documents": documents,
                "bundle": {"at": None, "missing": [], "why": NO_CHECKOUT},
                "concepts": {"count": None, "at": None, "why": NO_CHECKOUT},
                "sources": []}
    repos, declared_why = _declared(Path(docs_root))
    sources = _sources_of(Path(docs_root), repos)
    whys = [declared_why] if declared_why else []
    whys += [f"{s['repo']}: {s['why']}" for s in sources if s["why"]]
    return {"documents": documents,
            "bundle": {"at": _latest(s["bundle_at"] for s in sources),
                       "missing": [s["repo"] for s in sources if not s["bundle"]],
                       "why": "; ".join(whys)},
            "concepts": {"count": sum(s["concepts"] for s in sources),
                         "at": _latest(s["concepts_at"] for s in sources)},
            "sources": sources}
