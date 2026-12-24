# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import enum
import types
import typing
from pathlib import Path

from pydantic import BaseModel

#: Types that survive a wire. `Path` is here with the caveat in the module docstring.
_SCALARS = (str, int, float, bool, bytes, type(None), Path)


#: Unparameterised containers. `list[dict]` in this codebase means "JSON from a provider", and
#: demanding `dict[str, object]` everywhere would be churn for no safety — `object` is no more
#: transportable than `dict`. They are allowed because the guard's target is a LIVE OBJECT, and a
#: container is data by construction. `Any` stays refused: it is a claim about nothing.
_BARE_CONTAINERS = (list, dict, tuple, set, frozenset)


#: THE ONE EXCEPTION, and it is architecture rather than debt.
#:
#: The agent, reviewer and judgment ports take a live `SandboxAdapter`, because the harness runs
#: INSIDE the box: `execute` needs `sandbox.run(...)` to exec its CLI in the container. That pair
#: is physically co-located, so passing a handle instead would only move the callback somewhere
#: worse.
#:
#: The consequence is worth stating precisely, because it is the answer to a question
#: `docs/core/07-extensibility.md` leaves open: **the harness axis cannot go out of process
#: without a different contract; the other seven can.** An out-of-process harness would receive a
#: box IDENTIFIER and ask the Core to run things in it — a real design, not a signature tweak.
#:
#: Pinned by `test_the_exception_list_has_not_grown`, so this stays one reasoned hole rather than
#: an escape hatch.
_CO_LOCATED = {"SandboxAdapter"}


def _serialisable(tp: object) -> bool:
    """Can a value of this annotation be turned into data and back?

    Deliberately a WHITELIST. A denylist of the obvious offenders (`Callable`, `IO`) would pass
    anything nobody thought of — including `Any`, which is the widest hole of all and the one a
    hurried signature reaches for."""
    if tp is None or tp in _SCALARS:  # `-> None` annotates as the singleton, not NoneType
        return True
    if isinstance(tp, type):
        if tp in _BARE_CONTAINERS:
            return True
        if issubclass(tp, (BaseModel, enum.Enum)):
            return True
        if issubclass(tp, _SCALARS):
            return True
        return getattr(tp, "__name__", "") in _CO_LOCATED

    origin = typing.get_origin(tp)
    if origin is None:
        return False  # `Any`, a bare TypeVar, a forward ref that never resolved
    if origin is typing.Literal:
        return True
    if origin in (list, set, frozenset, tuple, dict, typing.Union, types.UnionType):
        return all(a is Ellipsis or _serialisable(a) for a in typing.get_args(tp))
    return False  # Callable, Iterator, Generator, Awaitable, IO, ...
