"""EVERY TOOL OF THE PRODUCT ROLE, IN ONE PLACE, one file per act (ADR-0067): what the role reads of
it, whether it is done at once or shown first, its code. `docs/TOOLS.md` is made from this folder
(`python -m beeverforge.roles.tools`), and a test fails when a tool is declared outside it or when
the page is out of date.

A file holds `PARTS` (each a `Tool`, called as it always was) and `GROUP` (the one tool the role is
given, and its `do`s). To add or change an act: that file, and one line of the role's
instructions."""

from __future__ import annotations

import importlib

from beeverforge.roles.tool import Tool, group

#: The files, in the order the role is told its tools.
NAMES = ("look", "requirement", "hand_over", "card", "take_out", "keep", "find", "questions",
         "confirm", "ask_others")

MODULES = tuple(importlib.import_module(f"{__name__}.{name}") for name in NAMES)

#: Every tool as each act is a tool of its own (the parts), in order.
PARTS: tuple[Tool, ...] = tuple(part for module in MODULES for part in module.PARTS)

GROUPS = tuple(module.GROUP for module in MODULES if module.GROUP)


def grouped(tools: tuple[Tool, ...]) -> tuple[Tool, ...]:
    """`tools` as the role is given them: each of `GROUPS` as one tool over the parts that are
    there; any other tool as it is. The parts are called as they always were."""
    by_name = {tool.name: tool for tool in tools}
    out: list[Tool] = []
    done: set[str] = set()
    for tool in tools:
        if tool.name in done:
            continue
        mine = next((g for g in GROUPS if any(tool.name == v[0] for v in g[2].values())), None)
        if mine is None:
            out.append(tool)
            continue
        name, intro, table = mine
        parts = {do: by_name[legacy] for do, (legacy, _s) in table.items() if legacy in by_name}
        done |= {part.name for part in parts.values()}
        out.append(next(iter(parts.values())) if len(parts) == 1 else group(
            name, intro, parts, {do: table[do][1] for do in parts}))
    return tuple(out)
