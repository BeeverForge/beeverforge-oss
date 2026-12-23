# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import ast
from pathlib import Path

from tests.the_tree_read_once import parsed

PROD = [p for p in Path("beeverforge").rglob("*.py")]


def _called_names(node) -> set[str]:
    """Every name `node` calls — and every function it HANDS TO A THREAD.

    `asyncio.to_thread(fn, …)` is a call of `fn` that a graph reading `ast.Call.func` alone cannot
    see: the callee is an ARGUMENT. Measured 2026-08-25: the panel's product turn is
    `await asyncio.to_thread(_product_conversation, project, inp)` (activities.py), so the whole
    conversation — the decision loop's opener with it — was reachable from its activity seed only
    through the Slack bot's direct call, and deleting the Slack package turned this file red with
    "decision: its only openers ['record_decisions'] are themselves unreachable". A guard reporting
    a defect in ITSELF: the loop was reached; the graph could not follow the reaching."""
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            out.add(getattr(n.func, "id", None) or getattr(n.func, "attr", ""))
            if ((getattr(n.func, "id", None) or getattr(n.func, "attr", None)) == "to_thread"
                    and n.args and isinstance(n.args[0], ast.Name)):
                out.add(n.args[0].id)
    return out - {""}


def _call_graph(*, without: tuple[str, ...] = ()) -> tuple[dict[str, set[str]], set[str]]:
    """(edges: function name → names it calls, seeds: names reachable by construction).

    Name-based on purpose. Two functions sharing a name merge into one node, which errs PERMISSIVE
    — a false "reachable", never a false alarm. For a guard, that is the right direction: what it
    still catches is the thing that has now happened twelve times, a function no name anywhere
    reaches.

    Seeds are the places execution genuinely starts: Temporal activities and workflow entry points
    (decorated), FastAPI routes, `main`s, and module-level calls (code that runs on import — the
    worker's boot lives there).

    `without` leaves whole packages OUT of the graph — path prefixes — so a caller can ask what is
    reachable on a deployment that does not ship them (a channel add-on, ADR-0038 D3)."""
    edges: dict[str, set[str]] = {}
    seeds: set[str] = set()

    for path in PROD:
        if any(str(path).startswith(prefix) for prefix in without):
            continue
        try:
            tree = parsed(path)
        except SyntaxError:  # pragma: no cover
            continue
        # module level: runs on import
        module_body = [n for n in tree.body
                       if not isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef
                                         | ast.ClassDef)]
        seeds |= set().union(*(_called_names(n) for n in module_body)) if module_body else set()
        # A DISPATCH TABLE IS AN ENTRY POINT. The action catalog (C-23) binds each implementation as
        # `run=<name>` inside an `ActionSpec(...)` literal and `perform` calls it through the row —
        # so a name-based graph sees the function referenced by nobody and called by nothing, which
        # is indistinguishable from dead code. It is the same shape as a FastAPI route or a Temporal
        # activity, both already seeded above: something outside this graph looks the name up.
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "run" and isinstance(
                    node.value, ast.Name):
                seeds.add(node.value.id)
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            edges.setdefault(node.name, set()).update(_called_names(node))
            decorations = " ".join(ast.unparse(d) for d in node.decorator_list)
            if ("activity" in decorations or "workflow" in decorations
                    or "app." in decorations or "router." in decorations
                    or node.name == "main"):
                seeds.add(node.name)
    return edges, seeds


def _reachable_from(edges: dict[str, set[str]], seeds: set[str]) -> set[str]:
    """Transitive closure over `edges` from exactly these seeds — a caller that wants to know what
    ONE entry point reaches, rather than what the whole tree does."""
    seen, frontier = set(seeds), list(seeds)
    while frontier:
        for name in edges.get(frontier.pop(), ()):  # noqa: B909 — worklist algorithm
            if name not in seen:
                seen.add(name)
                frontier.append(name)
    return seen
