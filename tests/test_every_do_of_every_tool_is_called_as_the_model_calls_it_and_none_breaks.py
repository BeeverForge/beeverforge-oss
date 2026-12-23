"""EVERY `do` OF EVERY TOOL the role is given, called THROUGH THE DOOR THE MODEL USES (the grouped
tool and its `do`, the schema fitted, the part run), with only what its schema requires and with
each optional argument alone: none may answer that it BROKE. A refusal is an answer; a TypeError of
the platform's own is not (a tool described as callable with dates alone, which needed `text`)."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

import json

import pytest

from beeverforge.roles.protocol import Protocol
from beeverforge.roles.tools import PARTS, grouped
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401

_SAMPLE = {"string": "1", "integer": 1, "number": 1, "boolean": False, "array": [], "object": {}}


def _value(shape: dict):
    kind = shape.get("type", "string")
    if kind == "array" and (shape.get("items") or {}).get("type") == "string":
        return ["1"]
    return _SAMPLE.get(kind, "1")


def _cases():
    out = []
    for tool in grouped(PARTS):
        for do, part in (tool.parts or {"": tool}).items():
            props = (part.takes.get("properties") or {})
            required = list(part.takes.get("required") or [])
            base = {k: _value(props[k]) for k in required}
            out.append((tool.name, do, base, "required only"))
            for key in props:
                if key not in required and key != "do":
                    out.append((tool.name, do, {**base, key: _value(props[key])}, f"+{key}"))
    return out


@pytest.mark.parametrize("name, do, given, what", _cases(),
                         ids=lambda x: x if isinstance(x, str) else "")
def test_no_do_breaks_as_the_model_calls_it(session, name, do, given, what):
    session.wrote("go", person=ADMIN)
    desk = session.desk(turn=f"t-{name}-{do}-{what}")
    hands = session.hands(desk)
    door = Protocol(grouped(PARTS), hands.call)
    line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": name, "arguments": {**({"do": do} if do else {}), **given}}})
    text = json.loads(door.reply_to(line))["result"]["content"][0]["text"]
    assert " broke (" not in text, (name, do, given, text)
