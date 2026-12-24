"""The tools a role is given are few and plain (`product_tools.GROUPS`); a test written when each
act was a tool of its own still says the act's old name. This puts that name as the role says it."""

from __future__ import annotations

from beeverforge.roles.tools import GROUPS


def modern(offered: list[str], name: str, given: dict) -> tuple[str, dict]:
    """`(name, arguments)` as the tools on offer take them."""
    if name in offered:
        return name, given
    for group, _what, table in GROUPS:
        for do, (legacy, _blurb) in table.items():
            if legacy == name and group in offered:
                return group, {"do": do, **given}
    return name, given


def flat(tools) -> list:
    """The tools as each act was a tool of its own: the parts of the grouped ones."""
    return [part for tool in tools for part in (tool.parts.values() or [tool])]


#: What the stand-in for the model does with a message that is a yes: the role understands it and
#: calls `confirm`. The words here are the stand-in's, not the platform's: no code of the platform
#: reads a message.
_YES = {"yes", "sim", "yes.", "sim.", "yes!", "sim!", "ok", "claro", "yes, please", "sim, pode"}


def says_yes(message: str) -> bool:
    last = [x for x in str(message).split("\n") if x.strip()][-1].strip().casefold() if str(
        message).strip() else ""
    return last in _YES
