"""Criteria that ask for something no automated pass can produce.

A pass is code, tests, the repository and the platform. A criterion that asks for a live factory
lane, a manual run, a result recorded in the pull request or card, or a person's check can never
be shown true by a pass — the card would be built and then held forever. Such a criterion is
stopped before the card is sized or a split made, with a sentence saying what to write instead.

Pure: text in, a short phrase or `None` out. One place for the shapes, so the pre-flight and the
split refuse exactly the same words.
"""
from __future__ import annotations

import re

_LIVE_RUN = re.compile(
    r"\b(?:live|real|local)\s+(?:factory\s+)?(?:lane|factory|deployment|instance)s?\b"
    r"|\b(?:run|runs|running|ran)\b[^.;\n]{0,80}\b(?:on|in|through|against)\b"
    r"[^.;\n]{0,40}\b(?:lane|factory|deployment|instance)\b",
    re.IGNORECASE,
)
_MANUAL_RUN = re.compile(
    r"\bmanual(?:ly)?\s+(?:run|runs|test|tests|testing|tested|check|checks|checking|checked|"
    r"verify|verifies|verified|verification|confirm|confirms|confirmed|confirmation|inspect|"
    r"inspects|inspected|review|reviews|reviewed|validate|validates|validated)\b"
    r"|\brun\s+manually\b|\bmanual\s+run\b|\bmanual\s+verification\b"
    r"|\b(?:checked|verified|confirmed|tested|reviewed|validated)\s+manually\b",
    re.IGNORECASE,
)
_RECORDED = re.compile(
    r"\b(?:recorded|reported)\s+(?:in|on)\s+(?:the\s+)?(?:pr\b|pull\s+request|card\b|issue\b)",
    re.IGNORECASE,
)
_PERSON = re.compile(
    r"\b(?:a\s+|someone\s+|some\s+)?person\s+(?:checks|confirms|verifies|reviews|validates|"
    r"approves)\b"
    r"|\b(?:checked|confirmed|verified|reviewed|validated|approved)\s+by\s+(?:a\s+)?"
    r"(?:person|someone)\b",
    re.IGNORECASE,
)


def unmeetable(criterion: object) -> str | None:
    """What no pass can produce that `criterion` asks for, as a phrase; `None` when a pass can."""
    if not isinstance(criterion, str) or not criterion.strip():
        return None
    text = " ".join(criterion.split())
    if _MANUAL_RUN.search(text):
        return "a manual run"
    if _LIVE_RUN.search(text):
        return "a live run"
    if _RECORDED.search(text):
        return "a result recorded in the PR or card"
    if _PERSON.search(text):
        return "a person's check"
    return None


def said(number: int, why: str) -> str:
    """The sentence a person reads on the card: which criterion, what it asks for, what to write."""
    return (f"criterion {number} asks for {why}, which no pass can produce; write the condition as "
            f"a test CI runs (stories.md)")
