"""The tech-lead's own logic: what a failure IS, and what resolves it (ADR-0020).

Kept apart from `adapters/agent/techlead.py` — that is the role's *voice*, the prompts it speaks
through a harness. This is its *judgement*, and it is deliberately deterministic: whether GitHub
throttled us is a fact about a string, not an opinion worth a model call.
"""

from beeverforge.techlead.classify import (
    CODE,
    CREDENTIAL,
    ENVIRONMENT,
    GATE,
    POLICY,
    PROJECT,
    REQUIREMENT,
    TRANSIENT,
    TREE,
    TRY_AGAIN_SECONDS,
    TRY_FOR_SECONDS,
    UNKNOWN,
    Remedy,
    Verdict,
    classify,
    given_up,
    next_try,
    one_try,
    remedy_for,
    typed,
    unanswered,
)
from beeverforge.techlead.conversation import Answer

__all__ = [
    "CODE",
    "Answer",
    "CREDENTIAL",
    "ENVIRONMENT",
    "GATE",
    "POLICY",
    "PROJECT",
    "REQUIREMENT",
    "TRANSIENT",
    "TREE",
    "TRY_AGAIN_SECONDS",
    "TRY_FOR_SECONDS",
    "UNKNOWN",
    "Remedy",
    "Verdict",
    "classify",
    "given_up",
    "next_try",
    "one_try",
    "remedy_for",
    "typed",
    "unanswered",
]
