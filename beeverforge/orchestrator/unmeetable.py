"""Criteria that ask for something no automated pass can produce.

A pass is code, tests, the repository and the platform. A criterion that asks for a run on a live
factory lane, a manual run, a result recorded in the pull request or card, or a person's check can
never be shown true by a pass — the card would be built and then held forever. Such a criterion is
stopped before the card is sized or a split made, with a sentence saying what to write instead.

THE SHAPES ARE NARROW, ON PURPOSE: the check holds even in shadow, so a criterion CI can prove
must not look like one of them. A lane, a deployment or an instance is named by every other card of
this repository; only a run ON a live, real or local-factory one is asked for. "manual" is read as
an action ("a manual run", "checked manually"), not as a state or a control ("manual review",
"manual check-in button"), and a person's action that the product answers ("checks the box and the
total updates") describes behaviour a test can prove. A criterion that says something is NOT needed
("n/a because ...", "no manual run") asks for nothing.

Pure: text in, a short phrase or `None` out. One place for the shapes, so the pre-flight and the
split refuse exactly the same words.
"""
from __future__ import annotations

import re

#: a lane, factory, deployment or instance that is live or real. "a real instance of Postgres" is a
#: thing a test starts, and is not one of them
_LIVE = (r"(?:live|real)[\s-]+(?:factory[\s-]+)?"
         r"(?:lanes?|factory|factories|deployments?|instances?(?![\s-]+of\b))")
#: the factory run on the machine it is installed on, where no CI job is
_LOCAL_FACTORY = r"local[\s-]+factory(?:[\s-]+lanes?)?"


def _run_on(target: str) -> re.Pattern:
    return re.compile(
        r"(?P<verb>\b(?:run|runs|running|ran|tried|try|tries|exercised|tested|checked|verified|"
        r"confirmed|observed|measured|proven|proved|shown|validated|rehearsed)\b)"
        r"[^.;\n]{0,80}?(?P<at>\b(?:on|in|through|against)\b)\s+"
        r"(?:(?:a|an|the|one|our|this)\s+)?(?:deployed\s+)?" + target + r"\b",
        re.IGNORECASE)


_LIVE_RUN = (
    _run_on(_LIVE),
    re.compile(r"\blive[\s-]+(?:lane|factory|deployment)[\s-]+runs?\b"
               r"|\b(?:a|one)\s+" + _LIVE + r"[\s-]+run\b", re.IGNORECASE),
)
#: said of a test, "through the local factory" is the harness a test drives
_LOCAL_RUN = _run_on(_LOCAL_FACTORY)
_A_TEST = re.compile(r"\btests?\b|\btest_|\bCI\b")

_MANUAL_RUN = re.compile(
    r"\bmanual\s+(?:runs?|verification)\b"
    r"|\bmanually\s+(?:run|runs|running|ran|test|tests|testing|tested|check|checks|checking|"
    r"checked|validate|validates|validating|validated|verify|verifies|verifying|verified|"
    r"confirm|confirms|confirming|confirmed|inspect|inspects|inspecting|inspected|review|"
    r"reviews|reviewing|reviewed)\b"
    r"|\b(?:run|runs|running|ran|test|tests|testing|tested|check|checks|checking|checked|"
    r"validate|validates|validating|validated|verify|verifies|verifying|verified|confirm|"
    r"confirms|confirming|confirmed|inspect|inspects|inspecting|inspected|review|reviews|"
    r"reviewing|reviewed)\s+manually\b",
    re.IGNORECASE,
)
_RESULT = r"(?:result|results|measurement|measurements|timings|evidence|numbers)"
_IN_THE_PR = r"(?P<at>\b(?:recorded|reported))\s+(?:in|on)\s+(?:the\s+)?(?:pr|pull\s+request)\b"
#: A RESULT written where a person writes it. "A refused clone is reported on the card" is what the
#: factory does, and a test proves it: on a card, a PR or an issue only a result's own words count,
#: so what the factory itself reports in a PR body is not refused
_RECORDED = (
    re.compile(r"\b(?:run|runs|result|results|measurement|measurements|timings|evidence|numbers|"
               r"report)\b[^.;\n]{0,80}?" + _IN_THE_PR, re.IGNORECASE),
    re.compile(r"\b" + _RESULT + r"\b[^.;\n]{0,80}?(?P<at>\b(?:recorded|reported))\s+(?:in|on)\s+"
               r"(?:the\s+)?(?:card|issue)\b", re.IGNORECASE),
)
_PERSON = re.compile(
    r"\b(?:a\s+|someone\s+|some\s+)?person\s+(?:checks|confirms|verifies)\b"
    r"|\b(?:checked|confirmed|verified)\s+by\s+(?:a\s+)?(?:person|someone)\b",
    re.IGNORECASE,
)
#: "when a person confirms it, …" says what the product does next, not who must check the change
_CONDITION = re.compile(r"\b(?:when|whenever|if|once|after)\b[^,.;]*$", re.IGNORECASE)
#: "… checks the box and the total updates" says what the product does after a person acts — a
#: behaviour a test can prove — not a check asked of a person
_CONSEQUENCE = re.compile(
    r"(?:\b(?:and|then|so)\s+|,\s*(?:(?:and|then|so)\s+)?)"
    r"(?:the|a|an|it|its|they|their|this|that)\s+\w+\s+\w+",
    re.IGNORECASE)
#: a negation at most two words back: "no manual run", "never runs", "does not need a run"
_NEGATION = re.compile(
    r"\b(?:no|not|never|nobody|nothing|without)\b"
    r"(?:\s+(?!until\b|unless\b|before\b)[\w'-]+){0,2}\s*$", re.IGNORECASE)
#: the form a split child states what does not apply to it, with the label it wears on the card
_NOT_APPLICABLE = re.compile(r"^(?:[^:.;]{0,60}:\s*)?n/a\b", re.IGNORECASE)


def _asks(pattern: re.Pattern, text: str) -> bool:
    """Whether `text` asks for `pattern`'s shape somewhere it is not negated."""
    for found in pattern.finditer(text):
        at = [found.start()]
        at += [found.start(name) for name, part in found.groupdict().items() if part]
        if not any(_NEGATION.search(text[:position]) for position in at):
            return True
    return False


def unmeetable(criterion: object) -> str | None:
    """What no pass can produce that `criterion` asks for, as a phrase; `None` when a pass can."""
    if not isinstance(criterion, str) or not criterion.strip():
        return None
    text = " ".join(criterion.split())
    if _NOT_APPLICABLE.match(text):
        return None
    if _asks(_MANUAL_RUN, text):
        return "a manual run"
    if (any(_asks(shape, text) for shape in _LIVE_RUN)
            or (_asks(_LOCAL_RUN, text) and not _A_TEST.search(text))):
        return "a live run"
    if any(_asks(shape, text) for shape in _RECORDED):
        return "a result recorded in the PR or card"
    for found in _PERSON.finditer(text):
        before = text[:found.start()]
        after = text[found.end():]
        if (not _CONDITION.search(before) and not _NEGATION.search(before)
                and not _CONSEQUENCE.search(after)):
            return "a person's check"
    return None


def said(number: int, why: str, criterion: str, *, what: str = "criterion") -> str:
    """The sentence a person reads on the card: which criterion, what it asks for, what to write,
    and the criterion's own words. `what` names the list it is in, for one that is not a card's
    criteria."""
    words = " ".join(criterion.split())
    if len(words) > 160:
        words = words[:159].rstrip() + "…"
    return (f"{what} {number} asks for {why}, which no pass can produce; write the condition as "
            f"a test CI runs (stories.md). It reads: \"{words}\"")
