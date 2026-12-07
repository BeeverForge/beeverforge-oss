"""Which knowledge source the product role reads beside its own — from configuration, never from an
import (ADR-0052 D15).

ONE LINE OF CONFIGURATION, AND OFF UNLESS IT IS SAID. `BEEVERFORGE_KNOWLEDGE_SOURCE` names the
row; unset, empty or `none` in any case, it is off, and the core is what it was before this axis
existed: no request is made, no file is written, no line is added to the manifest or the prompt
(`tests/test_without_a_knowledge_source_the_product_role_is_byte_for_byte_as_recorded.py`).
`beeverforge-knowledge` searches BeeverForge Knowledge, an optional separate service, as the role
its administrator registered for each product (`service.py`). An add-on's row joins through the
`knowledge_source.<kind>` entry point (`plugins.py`); a built-in wins a collision.

ONE BOUND FOR EVERY ROW. `BEEVERFORGE_KNOWLEDGE_TIMEOUT_SECONDS` is how long a turn waits for the
source, 8 seconds unless the deployment says: BeeverForge Knowledge answers a search at scale
within 5 seconds at its 95th percentile, and the search in its account's other languages adds
about 2. The core stops waiting at the bound whatever the row does (`product/knowledge_found.py`).

AN UNKNOWN ROW RAISES, NAMING WHAT IS KNOWN — the house rule: falling back to another row would
put somebody's passages in front of the role that nobody chose. A KNOWN ROW THAT CANNOT BE BUILT
HERE (its address, or this product's token, missing) raises `NotAsked` naming what to set, and the
turn goes on without it, saying so (`for_the_turn`).

READ EACH TIME, NEVER CACHED. Building the row costs a read of the environment and the registry
and nothing else — no connection is opened until it searches — so a token the store rotates is
the one the next turn sends.
"""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Callable

from beeverforge import plugins
from beeverforge.adapters.knowledge_source.base import KnowledgeSource, NotAsked

log = logging.getLogger("beeverforge.knowledge_source")

#: The entry-point axis: `knowledge_source.<kind>` — a builder `build(project=None)` returning a
#: `KnowledgeSource`.
AXIS = "knowledge_source"

#: The deployment's choice of row, and what it is when nobody chose: off.
KIND_ENV = "BEEVERFORGE_KNOWLEDGE_SOURCE"
OFF = "none"
DEFAULT_KIND = OFF
#: The row that searches BeeverForge Knowledge (`service.py`).
SERVICE = "beeverforge-knowledge"

#: How long a turn waits for the source, unless the deployment says, and the most it may say.
BOUND_ENV = "BEEVERFORGE_KNOWLEDGE_TIMEOUT_SECONDS"
DEFAULT_BOUND_SECONDS = 8.0
MOST_BOUND_SECONDS = 60.0


def _none(**_kw):
    raise NotAsked(f"no knowledge source is switched on ({KIND_ENV}={OFF})")


def _service(project=None, **_kw):
    from beeverforge.adapters.knowledge_source.service import KnowledgeService

    return KnowledgeService.configured(project)


_service.display_name = "BeeverForge Knowledge"  # type: ignore[attr-defined]

#: kind → builder, `build(project=None) -> KnowledgeSource`. Every row the platform ships; an
#: add-on's join through the entry point, and a built-in wins a collision (`plugins.builder`).
SOURCES: dict[str, Callable[..., object]] = {
    OFF: _none,
    SERVICE: _service,
}


def kind() -> str:
    return (os.environ.get(KIND_ENV) or "").strip().lower() or DEFAULT_KIND


def switched_on() -> bool:
    """Whether a deployment named a row: the one question the prompt and the pack ask before they
    say or write anything of this axis, so that off is the core as it was."""
    return kind() != OFF


def display_name(chosen: str | None = None) -> str:
    """What the row is called in a sentence a person reads: its own name when it declares one,
    else "the knowledge source `<kind>`"."""
    chosen = chosen or kind()
    builder = SOURCES.get(chosen) or plugins.builder(AXIS, chosen, builtin=SOURCES)
    said = getattr(builder, "display_name", "")
    return said if isinstance(said, str) and said.strip() else f"the knowledge source `{chosen}`"


def bound() -> float:
    """How long a turn waits for the source, in seconds — `NotAsked` naming the variable when it
    is not a number of seconds above 0 and at most `MOST_BOUND_SECONDS`."""
    said = (os.environ.get(BOUND_ENV) or "").strip()
    if not said:
        return DEFAULT_BOUND_SECONDS
    try:
        seconds = float(said)
    except ValueError:
        seconds = math.nan
    if not math.isfinite(seconds) or not 0 < seconds <= MOST_BOUND_SECONDS:
        raise NotAsked(f"{BOUND_ENV} is not a number of seconds above 0 and at most "
                       f"{MOST_BOUND_SECONDS:g}")
    return seconds


def settings_of(project):
    """The project's `product.knowledge` section, or None when it has none."""
    return getattr(getattr(project, "product", None), "knowledge", None)


def reads_for(project) -> bool:
    """Whether the product role of `project` reads the switched-on source: never when none is on;
    for BeeverForge Knowledge, only for a product BOUND to it — one whose registry entry has a
    `product.knowledge` section; for an add-on's row, always (it reads its own configuration).

    AN ACCOUNT MAY BIND SOME OF ITS PRODUCTS AND NOT OTHERS. A product with no section is not
    searched and not failing: its pack and its prompts are the ones the core writes with the source
    off, byte for byte, and its doctor line says it is not bound, never red
    (`tests/test_without_a_knowledge_source_the_product_role_is_byte_for_byte_as_recorded.py`). A
    product that IS bound and cannot be searched — its token missing, empty or shared, the address
    wrong — is the one that says so, in one line of each turn."""
    if not switched_on():
        return False
    return kind() != SERVICE or settings_of(project) is not None


def token_env_of(project) -> str:
    """Where the project's role's token is (`product.knowledge.token_env`); "" for nowhere."""
    return str(getattr(settings_of(project), "token_env", "") or "").strip()


def names_person(project) -> bool:
    """Whether the product's binding says its turns name the person asking
    (`product.knowledge.names_person`): False unless it is `true` — the subject leaves the
    deployment, so a binding that does not say so behaves as it always did."""
    said = getattr(settings_of(project), "names_person", False)
    if said is not True and said not in (False, None):
        # THE KIND, NEVER THE VALUE: an operator who wrote `"true"` is told it was read as off
        log.warning("BEEVERFORGE_KNOWLEDGE_NAMES_PERSON_NOT_A_BOOLEAN project=%s kind=%s — read as "
                    "off", getattr(project, "name", "?"), type(said).__name__)
    return said is True


def product_named_by(project) -> str:
    """The product's name at the source as the registry says it (`product.knowledge.product`),
    "" when it says none and the context repository's own name is the one asked within."""
    return str(getattr(settings_of(project), "product", "") or "").strip()


def build_knowledge_source(name: str | None = None, *, project=None) -> KnowledgeSource:
    """The row `name` (the configured one when None) — `ValueError` for a row nobody knows,
    `NotAsked` for one that cannot be built here, with why."""
    chosen = (name or kind()).strip().lower()
    builder = SOURCES.get(chosen) or plugins.builder(AXIS, chosen, builtin=SOURCES)
    if builder is None:
        raise ValueError(f"unknown knowledge source {chosen!r} — known: "
                         f"{', '.join(plugins.known(AXIS, SOURCES))}")
    row = builder(project=project)
    if not callable(getattr(row, "search", None)):
        raise ValueError(f"the knowledge source {chosen!r} built something with no "
                         f"`search(query)` — it could not be searched")
    return row  # type: ignore[return-value]


def for_the_turn(project=None) -> tuple[KnowledgeSource | None, str]:
    """`(None, "")` when no row is switched on — nothing to say; `(row, "")` when one is; `(None,
    why)` when the one named cannot be built here. Never raises: the turn goes on without it."""
    if not switched_on():
        return None, ""
    try:
        return build_knowledge_source(project=project), ""
    except (NotAsked, ValueError) as exc:
        log.warning("BEEVERFORGE_KNOWLEDGE_SOURCE_UNAVAILABLE project=%s %s",
                    getattr(project, "name", "?"), exc)
        return None, str(exc)
    except Exception:  # noqa: BLE001 — an add-on's row that raised is a reason too
        # ITS WORDS GO TO THE LOG: the reason is written into the manifest the role reads, and a
        # stranger's exception is not a sentence anybody wrote for a person
        log.warning("BEEVERFORGE_KNOWLEDGE_SOURCE_UNAVAILABLE the %s row could not be built",
                    kind(), exc_info=True)
        return None, f"the {kind()} row could not be built (the reason is in the platform's log)"
