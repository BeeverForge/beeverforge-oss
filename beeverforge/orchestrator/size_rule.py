"""A project's own size rule, and what it binds (#1146, part a of #1131).

A project may declare how large one ticket may be: `docs.size_rule` names a document in its
repository (the rule, in the team's words) and `docs.size_rule_max_lines` the number the planner's
estimate is held to. Declared, the rule is BINDING: it is rendered ahead of every other sizing text
the sizer and the planner read, and the built-in INVEST wording that says "prefer fit" and "file
count is not a criterion" is dropped for that project. A project that declares none is untouched.

THE RULE IS READ FROM A KEY, NOT FOUND IN `docs.guidelines`. A guideline is prose the agent reads;
a number the gate holds a plan to cannot be fished out of prose without guessing, and a guess that
holds a card is worse than no gate. So the manifest says which document is the rule and what its
number is, and the document stays the one source of the words.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from beeverforge.contracts import Manifest
from beeverforge.observability import limits

_log = logging.getLogger(__name__)

#: The most of the document the brief carries. Not a setting: a rule is a paragraph, not a handbook,
#: and this is only there for a handbook named by mistake. The rule BINDS, so what is past it is
#: said where it is cut and counted (`limits.cut`), never dropped without a word.
_MAX_RULE_CHARS = 20_000

_LINES = re.compile(r"^[\s>*-]*\**lines\**\s*:\s*~?\s*([\d,]+)", re.IGNORECASE | re.MULTILINE)
_HEADING = re.compile(r"^#{1,6}\s*(.*?)\s*#*\s*$", re.MULTILINE)


def _estimate_section(plan: str) -> str:
    """The text under the plan's `Estimate` heading, up to the next heading — "" when it has none.
    A `lines:` anywhere else in a plan (a step, a quoted log, a table of an existing module) is
    prose about something else, and a gate that holds a card on it would hold on a guess."""
    heads = list(_HEADING.finditer(plan))
    for i, h in enumerate(heads):
        if h.group(1).strip().rstrip(":").strip().lower() == "estimate":
            end = heads[i + 1].start() if i + 1 < len(heads) else len(plan)
            return plan[h.end():end]
    return ""


@dataclass(frozen=True)
class SizeRule:
    """The rule a project declared: its words, and the line count a plan is held to (or None)."""

    text: str
    max_lines: int | None = None


@dataclass(frozen=True)
class RuleRead:
    """What reading the rule came to. `problem` is set when the project DECLARED one and it could
    not be read — distinct from a project that declared none (`rule is None`, `problem == ""`)."""

    rule: SizeRule | None = None
    problem: str = ""


def _from_the_manifest(named: str, max_lines: int | None) -> SizeRule:
    """The rule as far as the manifest alone can say it, for a pass with no checkout to read the
    document from (ADR-0013 D6: the card is sized from its text, never left unsized)."""
    text = (f"This project declares a size rule in `{named}`, which is not available to this pass "
            "(there is no checkout of the repository).")
    if max_lines:
        text += f" A ticket may be about {max_lines} changed lines or fewer, tests included."
    return SizeRule(text, max_lines)


def read_size_rule(manifest: Manifest, repo_path: Path | None, *, project: str = "") -> RuleRead:
    """The project's size rule, or why it could not be read. Never raises. With no checkout at all
    (`repo_path` is None) the rule is what the manifest carries — the document's name and its
    number — and is not a problem: the pass sizes from the text, as ADR-0013 D6 says."""
    named = getattr(manifest.docs, "size_rule", None)
    if not named:
        return RuleRead()
    if repo_path is None:
        return RuleRead(_from_the_manifest(named, manifest.docs.size_rule_max_lines))
    try:
        # Imported here, not at module level: `context` imports this module for `read_size_rule`
        # and `rule_block`, so a module-level import would be a cycle.
        from beeverforge.orchestrator.context import _inside  # the guidelines' own containment

        doc = _inside(repo_path, named, named_by="docs.size_rule")
        if doc is None:
            return RuleRead(problem=f"docs.size_rule {named!r} is outside the checkout or the "
                                    "checkout is missing")
        if not doc.is_file():
            return RuleRead(problem=f"docs.size_rule {named!r} names no file in the checkout")
        text = doc.read_text(encoding="utf-8-sig").strip()
    except Exception as exc:  # an unreadable rule degrades visibly, never raises
        _log.warning("docs.size_rule %r could not be read: %s", named, exc)
        return RuleRead(problem=f"docs.size_rule {named!r} could not be read: {str(exc)[:120]}")
    if not text:
        return RuleRead(problem=f"docs.size_rule {named!r} is empty")
    return RuleRead(SizeRule(limits.cut(text, _MAX_RULE_CHARS, limit="size.rule", project=project),
                             getattr(manifest.docs, "size_rule_max_lines", None)))


def rule_block(rule: SizeRule) -> str:
    """The rule as the brief carries it, worded for both readers: the sizer and the planner."""
    lines = [
        "This project's size rule is BINDING. It outranks every other sizing wording you are "
        "given, including any that favours `fit` in a doubtful case or discounts how many files "
        "a change touches.",
        "",
        rule.text,
        "",
        "- Sizer: a ticket whose work would exceed this rule is `split`, into children each "
        "within it.",
        "- Planner: a plan that would exceed this rule is not a plan; answer `SPLIT NEEDED:`.",
    ]
    if rule.max_lines:
        lines.append(f"- Planner: state `- lines: <N>` (changed lines, tests included) under "
                     f"Estimate. More than {rule.max_lines} holds the ticket for splitting.")
    return "\n".join(lines)


def plan_over_rule(plan: str, rule: SizeRule | None) -> str:
    """The sentence saying the plan's own estimate is over the rule, or that it states none, and ""
    when it is within it (or the rule has no number to hold it to). Under a rule with a number a
    plan that states no `- lines:` under its Estimate heading is held: the planner's template asks
    for it, and a plan nobody can size is not one the rule can say is small."""
    if rule is None or not rule.max_lines:
        return ""
    stated = _LINES.search(_estimate_section(plan or ""))
    if not stated:
        return (f"the plan states no `lines:` under Estimate, so the project's size rule of "
                f"{rule.max_lines} lines cannot be checked — lines are missing")
    try:
        n = int(stated.group(1).replace(",", ""))
    except ValueError:
        return ""
    if n <= rule.max_lines:
        return ""
    return (f"the plan estimates {n} changed lines, over the project's size rule of "
            f"{rule.max_lines}")


_NO_RULE = re.compile(r"<!--no-size-rule-->.*?<!--/no-size-rule-->", re.DOTALL)
_WITH_RULE = re.compile(r"<!--size-rule-->.*?<!--/size-rule-->", re.DOTALL)
_TAGS = re.compile(r"<!--/?(?:no-)?size-rule-->")


def role_text(raw: str, *, size_rule: bool) -> str:
    """A role prompt as the project reads it. Two kinds of span mark the sizing wording: a
    `no-size-rule` span is the built-in cohesion / "prefer fit" text and is dropped for a project
    that declares a rule; a `size-rule` span is the wording that points at the rule and is dropped
    for one that does not. Either way only the markers go from what stays, so a project with no
    rule is handed the same bytes as before the spans existed."""
    kept = _NO_RULE.sub("", raw) if size_rule else _WITH_RULE.sub("", raw)
    return _TAGS.sub("", kept)
