"""What the product's search matches with a card, named to the passes that cannot search (#1302).

A job's box holds no search tool: the tools of the roles that have one are served on a socket of
the worker's (`roles/hands.py`), which a box does not reach. So the worker searches before the pass
and the brief and the review name what it found.

NOTHING THE PASS COULD NOT ALREADY OPEN. Only documents and requirements, and of those only a file
that is in the material this run was lent (`product_material.lend`): no card, no conversation, no
file the lending left out. The index can be older than the lent tree, so its text is quoted only
when the lent file still says it; otherwise the file is named alone.

IT NEVER COSTS THE RUN. It is bounded in time, never raises, and says what it came to in one line
of the log.
"""

from __future__ import annotations

import contextvars
import logging
import threading
from pathlib import Path

from beeverforge.adapters.agent.base import FoundFile, ProductFound
from beeverforge.runtime import product_material

log = logging.getLogger("beeverforge.product_material")

#: The most files named, and the most characters quoted of each.
FILES = 5
EXCERPT_CHARS = 600
#: The most of the card's words that are searched for.
QUERY_CHARS = 4_000
#: How long a pass waits for the search. The first one of a process loads the embedding model.
WAIT_SECONDS = 20.0


def found_for(project, ticket, material, *, already=()) -> ProductFound | None:
    """The lent files the product's search matches with `ticket`'s title, objective and criteria,
    less the ones `already` in the brief — or None when there is nothing to say, whatever the
    reason. Never raises."""
    if material is None or material.host_dir is None:
        return None
    outcome: list = []

    def run() -> None:
        try:
            outcome.append(_search(project, ticket, material, frozenset(already)))
        except Exception as exc:  # noqa: BLE001 — the pass goes on without it, and says so
            outcome.append((None, f"the search failed ({type(exc).__name__}: {str(exc)[:160]})"))

    # ON A THREAD OF ITS OWN so that a slow one is left behind; with this one's context, which
    # holds whether a model may be called here
    searching = threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True,
                                 name="job-search")
    try:
        searching.start()
    except RuntimeError as exc:     # a machine that has no thread left to give
        outcome.append((None, f"the search was not started ({str(exc)[:160]})"))
    else:
        searching.join(WAIT_SECONDS)
    found, said = outcome[0] if outcome else (
        None, f"the search took longer than {WAIT_SECONDS:g} s")
    log.info("BEEVERFORGE_JOB_SEARCH project=%s card=%s — %s", getattr(project, "name", "?"),
             getattr(ticket, "id", "?"), said)
    return found


def _search(project, ticket, material, already: frozenset) -> tuple[ProductFound | None, str]:
    """`(what to name, what to log)`."""
    from beeverforge.product.index import retrieval
    from beeverforge.product.index.items import DOCUMENT, REQUIREMENT
    from beeverforge.product.index.store import Index
    from beeverforge.product.key import product_key

    # A MACHINE THAT HOLDS NO INDEX (a remote box) is not given an empty one to search
    if not Index(product_key(project)).path.exists():
        return None, "this machine holds no index of the product, so nothing was searched"
    words = [ticket.title, ticket.objective, *(c.text for c in ticket.acceptance_criteria)]
    found = retrieval.search_knowledge(
        project, text="\n".join(w for w in words if w)[:QUERY_CHARS],
        limit=retrieval.KNOWLEDGE_MAX, kinds=(DOCUMENT, REQUIREMENT))
    if found.degraded == retrieval.KNOWLEDGE_OFF:
        return None, f"nothing was searched: {found.degraded}"
    root = Path(material.host_dir)
    files: list[FoundFile] = []
    for hit in found.hits:
        path = hit.source
        if len(files) >= FILES:
            break
        if (hit.kind not in (DOCUMENT, REQUIREMENT) or path in already
                or any(f.path == path for f in files) or not product_material.lendable(path)):
            continue
        here = product_material._inside(root, path)
        if here is None or not here.is_file():
            continue
        text, _why = product_material._text_of_a_document(project, here, path)
        piece = " ".join(hit.text.split())
        files.append(FoundFile(path=path, status=hit.status,
                               excerpt=piece[:EXCERPT_CHARS]
                               if piece in " ".join(text.split()) else ""))
    said = f"{len(files)} lent file(s) named"
    if found.degraded:
        said += f"; {found.degraded}"
    # with no file to name, a search that did not run whole still says that files may be missing
    partial = bool(found.degraded)
    return (ProductFound(files=files, partial=partial) if files or partial else None), said
