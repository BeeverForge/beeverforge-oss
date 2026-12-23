# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import ast


def _docstrings(tree: ast.Module) -> set[int]:
    """Line numbers of every docstring node, so prose explaining a rule never breaks it."""
    out: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        body = getattr(node, "body", None) or []
        first = body[0] if body else None
        if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            for line in range(first.lineno, (first.end_lineno or first.lineno) + 1):
                out.add(line)
    return out
