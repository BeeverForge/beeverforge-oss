# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import ast

REMOTE = ("clone", "fetch", "ls-remote", "push", "pull", "submodule")


WRAPPERS = ("pinned", "argv")


def _is_remote(words: list[str | None]) -> bool:
    """Find a remote command even past options, variables and starred argument lists."""
    if not words or words[0] not in (None, "git", "-C", "-c", "remote", *REMOTE):
        return False
    return any(word in REMOTE or words[i:i + 2] == ["remote", "set-url"]
               for i, word in enumerate(words))


def _is_wrapper(call: ast.Call) -> bool:
    f = call.func
    if isinstance(f, ast.Attribute):
        return f.attr in WRAPPERS and isinstance(f.value, ast.Name) and f.value.id == "gitpin"
    return isinstance(f, ast.Name) and f.id in WRAPPERS
