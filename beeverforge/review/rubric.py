"""Which rubric a delivery is reviewed against, how long it holds and what it scores (ADR-0071).

One default ships with the platform; a product may replace it with `review/rubric.yaml` in its
context repository. It is pinned when an attempt begins and kept for the passes that continue it.
A repository that cannot be read leaves the default in force, and the review's source says so. An
override that cannot be used is never skipped and never replaced by the default: nothing is
reviewed until the file is corrected, so nothing is approved.

A rubric decides the SCORE and nothing else. The verdict stays with `review/evidence.py::settle`.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, replace
from pathlib import Path

import yaml
from pydantic import ValidationError

import beeverforge
from beeverforge.contracts import ReviewResult
from beeverforge.contracts.review import not_a_verdict
from beeverforge.contracts.rubric import TOP_LEVEL, Rubric
from beeverforge.util import yaml_io
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.review.rubric")

#: the product's override, in its context repository
OVERRIDE_PATH = "review/rubric.yaml"
MAX_BYTES = 32_000
DEFAULT_FILE = Path(__file__).resolve().parents[1] / "org_defaults" / "review" / "rubric.yaml"
DEFAULT_SOURCE = "default"
#: How many cards' pins one product keeps.
KEPT = 500


@dataclass(frozen=True)
class Pinned:
    """The rubric one attempt is reviewed against — or, with `refused`, why none may be."""

    rubric: Rubric | None = None
    #: `default`, `default (<repository> unread)` or `<repository>:review/rubric.yaml`
    source: str = DEFAULT_SOURCE
    #: the context repository's commit; the platform's version for the default
    revision: str = ""
    #: sha256 of the file's bytes
    hash: str = ""
    refused: str = ""
    text: str = ""
    #: why nobody could tell whether the product has an override (the default is in force, and the
    #: source says so)
    unread: str = ""


def read(text: str) -> Rubric:
    """The rubric in `text`; raises `ValueError` saying what is wrong."""
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError(f"is over {MAX_BYTES} bytes")
    try:
        raw = yaml_io.load(text)
    except yaml.YAMLError as error:
        raise ValueError(f"cannot be read as YAML: {' '.join(str(error).split())[:160]}") from None
    if not isinstance(raw, dict):
        raise ValueError("must be a mapping with `id`, `version` and `dimensions`")
    try:
        return Rubric.model_validate(raw)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "(the file)"
        raise ValueError(f"{where}: {first['msg'].removeprefix('Value error, ')}") from None


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def default() -> Pinned:
    text = DEFAULT_FILE.read_text(encoding="utf-8")
    return Pinned(rubric=read(text), revision=beeverforge.__version__, hash=_hash(text),
                  text=text)


def in_force(material) -> Pinned:
    """The rubric for what an attempt was lent (`runtime/product_material.ProductMaterial`, or None
    for a project with no context repository): the product's override, else the default."""
    if material is None:
        return default()
    repo = str(getattr(material, "docs_repo", "") or "")
    source = f"{repo}:{OVERRIDE_PATH}"
    revision = str(getattr(material, "commit", "") or "")
    problem = str(getattr(material, "rubric_problem", "") or "")
    text = getattr(material, "rubric_text", None)
    if unread := str(getattr(material, "rubric_unread", "") or ""):
        return replace(default(), source=f"default ({repo} unread)", unread=unread)
    if problem:
        return Pinned(source=source, revision=revision, refused=problem)
    if text is None:
        return default()
    try:
        found = read(text)
        missing = [d.id for d in default().rubric.dimensions
                   if d.id not in {x.id for x in found.dimensions}]
        if missing:
            raise ValueError(f"drops the criteria {', '.join(missing)}: an override keeps every "
                             f"criterion of the default, with its own anchors and weights")
    except ValueError as error:
        return Pinned(source=source, revision=revision, hash=_hash(text), refused=str(error))
    return Pinned(rubric=found, source=source, revision=revision, hash=_hash(text), text=text)


# ── the pin, kept for the passes that continue an attempt ─────────────────────────────────────

def _file(project) -> Path:
    from beeverforge.paths import product_state_dir
    from beeverforge.product.key import product_key

    return product_state_dir(product_key(project)) / "rubrics.json"


def _ref(project, card: str) -> str:
    from beeverforge.contracts.refs import canonical_ref

    return f"{getattr(project, 'name', '') or '?'}/{canonical_ref(card)}"


#: the pins of this process, for a store that cannot be written
_HERE: BoundedDict[tuple[str, str], Pinned] = BoundedDict(KEPT)


def keep(project, card: str, pinned: Pinned | None) -> None:
    """Keep `pinned` as `card`'s attempt's rubric; None forgets it. A store that refuses is said
    and the attempt goes on."""
    from beeverforge.util.filelock import lock_beside, replace_atomically

    try:
        where, ref = _file(project), _ref(project, card)
        if pinned is None:
            _HERE.pop((str(where), ref), None)
        else:
            _HERE[(str(where), ref)] = pinned
        where.parent.mkdir(parents=True, exist_ok=True)
        with lock_beside(where).held(timeout=10.0):
            cards = _cards(where)
            cards.pop(ref, None)
            if pinned is not None:
                cards[ref] = {"source": pinned.source, "revision": pinned.revision,
                              "hash": pinned.hash, "text": pinned.text}
            for old in list(cards)[:-KEPT]:
                cards.pop(old)
            replace_atomically(where, json.dumps({"cards": cards}))
    except Exception as exc:  # noqa: BLE001 — the run goes on; the pin is this process's only
        log.warning("BEEVERFORGE_REVIEW_RUBRIC_UNKEPT project=%s card=%s (%s)",
                    getattr(project, "name", "?"), card, str(exc)[:160])


def _cards(where: Path) -> dict:
    try:
        kept = json.loads(where.read_text(encoding="utf-8")) if where.is_file() else {}
    except (OSError, ValueError):
        return {}
    cards = kept.get("cards") if isinstance(kept, dict) else None
    return dict(cards) if isinstance(cards, dict) else {}


def kept(project, card: str) -> Pinned | None:
    """The rubric `card`'s attempt was pinned to, or None when none was kept."""
    try:
        where, ref = _file(project), _ref(project, card)
        found = _cards(where).get(ref)
        if found is None:
            return _HERE.get((str(where), ref))
        return Pinned(rubric=read(found["text"]), source=found["source"],
                      revision=found["revision"], hash=found["hash"], text=found["text"])
    except Exception as exc:  # noqa: BLE001 — unread is not kept, said
        log.warning("BEEVERFORGE_REVIEW_RUBRIC_UNREAD project=%s card=%s (%s)",
                    getattr(project, "name", "?"), card, str(exc)[:160])
        return None


# ── what a review carries of it ───────────────────────────────────────────────────────────────

def refused_review(pinned: Pinned) -> ReviewResult:
    """The answer when no rubric may be used: a review that did not complete, never an approval."""
    at = f" at {pinned.revision[:12]}" if pinned.revision else ""
    return ReviewResult(
        decision="rejected", score=0, did_not_complete=True,
        rubric_source=pinned.source, rubric_revision=pinned.revision or None,
        rubric_hash=pinned.hash or None,
        summary=(f"the review did not complete: the product's review rubric "
                 f"`{pinned.source}`{at} is refused ({pinned.refused[:400]}), so this diff has NOT "
                 f"been reviewed — correct or revert the file in Git, then ask for the run again"))


def aggregate(rubric: Rubric, levels: dict[str, int]) -> int:
    """The 0-100 score: the weighted mean of the levels over the top level, half rounded up."""
    total = sum(d.weight for d in rubric.dimensions) * TOP_LEVEL
    got = sum(d.weight * levels[d.id] for d in rubric.dimensions)
    return (200 * got + total) // (2 * total)


def applied(review: ReviewResult, pinned: Pinned) -> ReviewResult:
    """`review` with the rubric it was read against, and its score computed from its levels.

    Everything recorded here is the platform's: what the model wrote of it is replaced. The score is
    computed only when every criterion of the rubric was given a level, once each; a partial
    scoring is none, the reviewer's own number stands and `score_source` says so."""
    rubric = pinned.rubric
    assert rubric is not None
    ids = [d.id for d in rubric.dimensions]
    mine = [d for d in review.dimensions if d.id in ids]
    levels = {d.id: d.level for d in mine}
    complete = (not not_a_verdict(review) and len(mine) == len(ids) and set(levels) == set(ids))
    return review.model_copy(update={
        "rubric_id": rubric.id, "rubric_version": rubric.version, "rubric_hash": pinned.hash,
        "rubric_source": pinned.source, "rubric_revision": pinned.revision,
        "dimensions": mine if complete else [],
        "model_score": review.score if complete else None,
        "score": aggregate(rubric, levels) if complete else review.score,
        "score_source": "rubric" if complete else "reviewer"})
