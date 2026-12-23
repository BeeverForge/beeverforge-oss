"""A TOOL: one thing the factory can do, put in a role's hands (#1276, ADR-0061).

A TOOL IS NEVER A SECOND IMPLEMENTATION OF AN ACT. Its `run` is a thin function over the product
module or the action catalog, which already hold the writes; what it adds is the rule that must hold
when a MODEL is the one asking — whose words these are, whether the person has seen the terms,
whether a card can be built — and the sentence that says why not.

WHAT IT ANSWERS IS WHAT HAPPENED. `Done.text` is what the role reads; `Done.acts` is what the
platform keeps of it and says beside the reply, card by card, so a statement the role makes about
its own acts can be checked against a record (42 such statements were false in ten days, when the
record was the role's own text). A refusal is an answer too: `Refused`, whose words the role reads
in the same turn and can act on.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field


class Refused(Exception):
    """The tool did not do it. The message is said to the ROLE, as the tool's answer: what was not
    done, why, and what would make it possible. Never raised after a write."""


@dataclass(frozen=True)
class Act:
    """One thing a tool wrote, or tried to: the act, what it was on (the card as the board spells
    it, a requirement as `REQ-NNNN`, or ""), whether it was written, and the sentence that says
    it."""

    act: str
    on: str = ""
    written: bool = True
    said: str = ""
    #: it was there already, and nothing was written: neither done nor failed
    unchanged: bool = False
    #: for the PERSON, in their language: why it was not written (an executor's own sentence), or
    #: the line that was kept about them. `said` is for the role
    why: str = ""


@dataclass(frozen=True)
class Done:
    """What a tool answers: the text the role reads, and every act behind it, in order."""

    text: str
    acts: tuple[Act, ...] = ()


@dataclass(frozen=True)
class Tool:
    """One tool as a role is given it.

    `does` is read by the role and by nobody else: when to use it, what it does, what comes back.
    `takes` is the JSON schema of its arguments (`arguments`). `writes` says it changes something
    outside the session: such a call is recorded before it is made, so a turn that was cut can tell
    a write it finished from one it only began (`desk.Desk.before`)."""

    name: str
    does: str
    takes: Mapping
    run: Callable[..., Done | str]
    writes: bool = False
    #: a tool that stands for several, told apart by `do` (`group`): each of them is a tool as it
    #: always was, and what is recorded is the one called
    parts: Mapping[str, Tool] = field(default_factory=dict)


TEXT: Mapping = {"type": "string"}
TEXTS: Mapping = {"type": "array", "items": TEXT}
NUMBER: Mapping = {"type": "integer"}
YES_OR_NO: Mapping = {"type": "boolean"}


def said(shape: Mapping, description: str) -> dict:
    """`shape`, with what the role is told about it."""
    return {**shape, "description": description}


def arguments(properties: Mapping | None = None, required: Sequence[str] = ()) -> dict:
    """The schema of a tool's arguments: these names, and no other."""
    return {"type": "object", "properties": dict(properties or {}), "required": list(required),
            "additionalProperties": False}


def group(name: str, intro: str, parts: Mapping[str, Tool],
          blurbs: Mapping[str, str]) -> Tool:
    """ONE TOOL FOR WHAT A PERSON THINKS OF AS ONE THING. `do` says which of `parts` is meant; the
    part is called as it is, with the rest of the arguments, and answers what it always answered."""
    props: dict[str, dict] = {}
    for one in parts.values():
        for key, shape in (one.takes.get("properties") or {}).items():
            was = props.get(key)
            props[key] = shape if was is None or was == shape else {
                "description": was.get("description") or shape.get("description", "")}
    lines = [f"`{do}`: {blurbs[do]}." for do in parts]
    shape = arguments({"do": said(TEXT, "one of: " + ", ".join(parts)), **props}, ["do"])
    return Tool(name, intro + " " + " ".join(lines), shape, _refuses, any(
        p.writes for p in parts.values()), dict(parts))


def _refuses(desk, **_given) -> Done:
    raise Refused("Say what to do with `do`.")


_KINDS = {"string": str, "integer": int, "boolean": bool, "array": list, "object": dict}


@dataclass(frozen=True)
class Fitted:
    """A call's arguments read against the tool's schema: the values to call it with, or the
    problems, each in words the role can act on."""

    values: dict = field(default_factory=dict)
    problems: tuple[str, ...] = ()


def fit(tool: Tool, given: object) -> Fitted:
    """`given` read against `tool.takes`. A number written as text is read as the number it is, a
    card written as a number as the text it is, and one text where a list was asked for as a list of
    one: the role meant them, and a refusal over a pair of quotes costs a round and teaches
    nothing. Everything else that does not fit is named, all of it at once."""
    if given is None:
        given = {}
    if not isinstance(given, dict):
        return Fitted(problems=("the arguments must be an object with this tool's names",))
    shapes = tool.takes.get("properties") or {}
    problems = [f"`{name}` is not something this tool takes"
                for name in given if name not in shapes]
    problems += [f"`{name}` is missing" for name in tool.takes.get("required") or ()
                 if given.get(name) is None]
    values: dict = {}
    for name, value in given.items():
        if name not in shapes or value is None:
            continue
        kind = shapes[name].get("type")
        read = _read_as(kind, value)
        if read is None:
            problems.append(f"`{name}` must be of type {kind}")
            continue
        values[name] = read
    return Fitted(values=values, problems=tuple(problems))


def _read_as(kind: str | None, value: object) -> object | None:
    """`value` as a `kind`, or None when it is not one."""
    wanted = _KINDS.get(kind or "")
    if wanted is None:
        return value
    if isinstance(value, bool):        # a bool is an int in Python, and never a number to a person
        return value if wanted is bool else None
    if isinstance(value, wanted):
        return value
    if wanted is int and isinstance(value, str) and value.strip().lstrip("#").isdigit():
        return int(value.strip().lstrip("#"))
    if wanted is int and isinstance(value, float) and value.is_integer():
        return int(value)
    if wanted is str and isinstance(value, int | float):
        return str(value)
    if wanted is list and isinstance(value, str | int):
        return [value]
    return None
