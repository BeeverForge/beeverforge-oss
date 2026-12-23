"""The handoff contract's models: `.beeverforge/handoff.yaml` and `.beeverforge/answers.yaml`.

A handoff is a folder, or a zip of one, that a producer hands to a deployment. Its manifest says
who produced it, when, for whom, in which language, where it came from, what the person wants
first, where the design is and what is still open. Its answers file keeps what the requester
already answered. Both files declare the contract name in `schema`; another contract version is
refused by name, and a key the contract does not define is refused.

The limits live here as constants, never as settings: a producer on another machine checks its
output against the same numbers everywhere. The check itself and the folder rules are in
`beeverforge/handoff.py`.
"""

from __future__ import annotations

import re
import warnings
from datetime import date

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
)

from beeverforge.deprecations import removed_in

#: The contract name this build writes and reads.
SCHEMA = "beeverforge.handoff/1"
#: OpenFactory 0.7's name for the same contract, read until the release the register names.
FORMER_SCHEMA = "openfactory.handoff/1"
SUPPORTED_SCHEMAS = (SCHEMA, FORMER_SCHEMA)
FORMER_READ_UNTIL = removed_in("openfactory-handoff")

#: Limits of one handoff, constants of the contract and never settings.
MAX_FILES = 2000
MAX_TOTAL_BYTES = 256 * 1024 * 1024
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_PATH_CHARS = 300
MAX_QUESTIONS = 100
MAX_ORDER = 1000
MAX_ANSWERS = 100
MAX_NAME = 200
MAX_LANGUAGE = 35
MAX_QUESTION = 400
MAX_ASK = 120
MAX_ANSWER = 4000

# The contract's own key is `schema`, which is also the name of a retired method of pydantic's
# base class. Nothing here calls that method, and a producer should not read a Python warning
# above the verdict.
warnings.filterwarnings(
    "ignore", message=r'Field name "schema" in "Handoff\w+" shadows an attribute',
    category=UserWarning)

_STRICT = ConfigDict(extra="forbid", frozen=True)
_LANGUAGE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")


def _clean(value: object, where: str, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"must be text, not {type(value).__name__}")
    text = " ".join(value.split())
    if not text:
        raise ValueError("must not be empty")
    if len(text) > limit:
        raise ValueError(
            f"is {len(text)} characters, and `{where}` is at most {limit} characters")
    return text


def _schema(value: object) -> str:
    if not isinstance(value, str) or value not in SUPPORTED_SCHEMAS:
        raise ValueError(
            f"unsupported contract version {value!r}: this build reads {SCHEMA}; "
            f"{FORMER_SCHEMA} is read as the former name until BeeverForge {FORMER_READ_UNTIL}")
    return value


def _design(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError(f"must be text, not {type(value).__name__}")
    text = value.strip().replace("\\", "/")
    if not text:
        return ""
    if len(text) > MAX_PATH_CHARS:
        raise ValueError(
            f"is {len(text)} characters, and a path is at most {MAX_PATH_CHARS} characters")
    parts = text.split("/")
    if (text.startswith("/") or re.match(r"^[A-Za-z]:", text) or "\x00" in text
            or text.startswith("~") or "$" in text or any(p in ("", "..") for p in parts)):
        raise ValueError("must be a relative path inside the handoff, with no `..`, `~` or `$`")
    return text


class HandoffQuestion(BaseModel):
    """One question the handoff still leaves open."""

    model_config = _STRICT

    text: str
    requirement: int | None = None
    ask: str = ""

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        return _clean(value, "text", MAX_QUESTION)

    @field_validator("requirement")
    @classmethod
    def _number(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("must be a requirement number from 1")
        return value

    @field_validator("ask")
    @classmethod
    def _ask(cls, value: str) -> str:
        if not value:
            return ""
        return _clean(value, "ask", MAX_ASK)


class HandoffManifest(BaseModel):
    """`.beeverforge/handoff.yaml`: the folder's own account of itself."""

    model_config = _STRICT

    schema: str
    producer: str
    produced_at: date
    requester: str
    language: str
    origin: str
    order: list[int] = Field(default_factory=list, max_length=MAX_ORDER)
    design: str = ""
    questions: list[HandoffQuestion] = Field(default_factory=list, max_length=MAX_QUESTIONS)

    @field_validator("schema")
    @classmethod
    def _version(cls, value: str) -> str:
        return _schema(value)

    @field_validator("producer", "requester", "origin")
    @classmethod
    def _name(cls, value: str, info: ValidationInfo) -> str:
        return _clean(value, str(info.field_name), MAX_NAME)

    @field_validator("language")
    @classmethod
    def _language(cls, value: str) -> str:
        text = _clean(value, "language", MAX_LANGUAGE)
        if not _LANGUAGE.fullmatch(text):
            raise ValueError(
                f"must be a language tag like `en` or `pt-BR`, not {text!r}")
        return text

    @field_validator("order")
    @classmethod
    def _order(cls, value: list[int]) -> list[int]:
        if any(n < 1 for n in value):
            raise ValueError("must hold requirement numbers from 1")
        if len(set(value)) != len(value):
            raise ValueError("must not name a requirement twice")
        return value

    @field_validator("design")
    @classmethod
    def _where_the_design_is(cls, value: str) -> str:
        return _design(value)

    @field_validator("questions", mode="before")
    @classmethod
    def _one_line_question(cls, value: object) -> object:
        if value is None:
            return []
        if isinstance(value, list):
            return [{"text": item} if isinstance(item, str) else item for item in value]
        return value


class HandoffAnswer(BaseModel):
    """One answer the requester gave to a question the handoff's company asks."""

    model_config = _STRICT

    question: str
    answer: str
    answered_at: date | None = None

    @field_validator("question")
    @classmethod
    def _question(cls, value: str) -> str:
        return _clean(value, "question", MAX_QUESTION)

    @field_validator("answer")
    @classmethod
    def _answer(cls, value: str) -> str:
        return _clean(value, "answer", MAX_ANSWER)


class HandoffAnswers(BaseModel):
    """`.beeverforge/answers.yaml`: what the requester already answered."""

    model_config = _STRICT

    schema: str
    answers: list[HandoffAnswer] = Field(default_factory=list, max_length=MAX_ANSWERS)

    @field_validator("schema")
    @classmethod
    def _version(cls, value: str) -> str:
        return _schema(value)


def refusal(error: ValidationError) -> str:
    """One sentence for the first model error: which key, or which value, and why."""
    first = error.errors()[0] if error.errors() else {}
    kind = first.get("type", "")
    where = ".".join(str(p) for p in first.get("loc", ()))
    if kind == "extra_forbidden":
        return f"has an unknown key `{where}`"
    if kind == "missing":
        return f"is missing the key `{where}`"
    message = str(first.get("msg", "is invalid")).removeprefix("Value error, ")
    return f"at `{where}`: {message}" if where else message


__all__ = [
    "FORMER_READ_UNTIL", "FORMER_SCHEMA", "MAX_ANSWER", "MAX_ANSWERS", "MAX_ASK",
    "MAX_FILE_BYTES", "MAX_FILES", "MAX_LANGUAGE", "MAX_NAME", "MAX_ORDER", "MAX_PATH_CHARS",
    "MAX_QUESTION", "MAX_QUESTIONS", "MAX_TOTAL_BYTES", "SCHEMA", "SUPPORTED_SCHEMAS",
    "HandoffAnswer", "HandoffAnswers", "HandoffManifest", "HandoffQuestion", "refusal",
]
