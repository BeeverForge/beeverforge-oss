"""The delivery reviewer's rubric, as a value (ADR-0071).

Every shape is strict and bounded: the file is a product's, and its words reach a prompt. It holds
levels, weights and short sentences; it has no key that names a gate, a decision or a prompt.
"""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

#: the levels every criterion is anchored at
LEVELS = (0, 1, 2, 3, 4)
TOP_LEVEL = LEVELS[-1]
MAX_DIMENSIONS = 8
MAX_ANCHOR = 300

_STRICT = ConfigDict(extra="forbid", frozen=True)
_ID = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")
_VERSION = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")


def _one_line(value: str) -> str:
    """On one line, so no text of a rubric can write the structure of the prompt around it."""
    said = " ".join(value.split())
    if not said or len(said) > MAX_ANCHOR:
        raise ValueError(f"is empty or over {MAX_ANCHOR} characters: say it in one sentence")
    return said


def _an_id(value: str) -> str:
    if not _ID.match(value):
        raise ValueError("must be 2 to 40 lower-case letters, digits, `_` or `-`")
    return value


Sentence = Annotated[str, AfterValidator(_one_line)]
Id = Annotated[str, AfterValidator(_an_id)]


class Dimension(BaseModel):
    model_config = _STRICT

    id: Id
    name: Sentence
    #: its share of the score; at least 1, so no criterion is weighed out of it
    weight: int = Field(ge=1, le=10, strict=True)
    levels: dict[int, Sentence]

    @field_validator("levels")
    @classmethod
    def _every_level_is_anchored(cls, levels: dict[int, str]) -> dict[int, str]:
        if tuple(sorted(levels)) != LEVELS:
            raise ValueError(f"must anchor each of the levels {', '.join(map(str, LEVELS))}")
        return levels


class Rubric(BaseModel):
    model_config = _STRICT

    id: Id
    version: str
    dimensions: list[Dimension] = Field(min_length=1, max_length=MAX_DIMENSIONS)

    @field_validator("version")
    @classmethod
    def _three_numbers(cls, value: str) -> str:
        if not _VERSION.match(value):
            raise ValueError('must be written as "1.0.0"')
        return value

    @field_validator("dimensions")
    @classmethod
    def _named_once(cls, dimensions: list[Dimension]) -> list[Dimension]:
        ids = [d.id for d in dimensions]
        if len(set(ids)) != len(ids):
            raise ValueError("names a criterion more than once")
        return dimensions


def record(review) -> dict:
    """The rubric fields of a review, as the journal and the verdict query carry them; `{}` for a
    review from before rubrics."""
    if not getattr(review, "rubric_source", None):
        return {}
    return {"id": review.rubric_id, "version": review.rubric_version,
            "hash": review.rubric_hash, "source": review.rubric_source,
            "revision": review.rubric_revision, "score_source": review.score_source,
            "model_score": review.model_score,
            "levels": {d.id: d.level for d in review.dimensions}}


def said(rubric: dict) -> str:
    """One line a person reads of `record`'s answer."""
    if not rubric:
        return "unavailable"
    if not rubric.get("id"):
        return f"refused ({rubric.get('source')})"
    where = rubric.get("source") or "default"
    out = (f"{rubric['id']} {rubric.get('version')} ({where} at "
           f"{str(rubric.get('revision') or '?')[:12]}, sha256 "
           f"{str(rubric.get('hash') or '')[:12]})")
    levels = rubric.get("levels") or {}
    if levels:
        return out + " — " + ", ".join(f"{k} {v}/{TOP_LEVEL}" for k, v in levels.items())
    return out + " — not every criterion was scored, so the score is the reviewer's own"
