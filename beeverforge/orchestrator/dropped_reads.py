"""Whether ONE failing test reads a path `_commit` dropped (#1122).

The unit is the test, not its file: a file that names the workflow in one test holds other tests
whose failure the workflow has nothing to do with, and parking those would hand a person a card the
repair loop could have fixed. And the unit of a match is the PATH, not its file name: a test that
mentions `nightly.yml` somewhere else reads no workflow.

A test reads a path through its own body, through a module-level name it uses (a constant, a helper,
a fixture), or through a name those use — so the reading follows names in the test's module,
transitively. A path is read as the code writes it: a string (`".github/workflows/x.yml"`) or
segments joined by `/` or `Path(...)` or `os.path.join(...)`, through the module's own constants. A
directory read whole (`.github/workflows`) reads every file in it. What cannot be evaluated is not
a read: unknown is "no", and the repair loop runs.

PURE: source text in, a bool out; no sandbox, no file system.
"""

from __future__ import annotations

import ast

#: names followed from one module-level definition to the next, at most this deep
_DEPTH = 8


def _join(parts: list[str | None]) -> str | None:
    known = [p for p in parts if p]
    return "/".join(p.strip("/") if i else p.rstrip("/") for i, p in enumerate(known)) or None


class _Module:
    def __init__(self, tree: ast.Module) -> None:
        self.defs: dict[str, ast.AST] = {}
        self.values: dict[str, ast.expr] = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.defs[node.name] = node
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self.defs[target.id] = node
                        self.values[target.id] = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                self.defs[node.target.id] = node
                if node.value is not None:
                    self.values[node.target.id] = node.value

    def evaluate(self, node: ast.AST, seen: frozenset[str] = frozenset()) -> str | None:
        """The path text `node` builds, or None when it builds none we can read."""
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else None
        if isinstance(node, ast.Name):
            value = self.values.get(node.id)
            if value is None or node.id in seen or len(seen) > _DEPTH:
                return None
            return self.evaluate(value, seen | {node.id})
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            return _join([self.evaluate(node.left, seen), self.evaluate(node.right, seen)])
        if isinstance(node, ast.Call):
            called = ast.unparse(node.func)
            if called in {"Path", "pathlib.Path", "PurePath", "os.path.join", "posixpath.join"}:
                return _join([self.evaluate(a, seen) for a in node.args])
        return None


def _is_the_path(text: str, dropped: str) -> bool:
    """`text` ends in the dropped path itself, or in the directory that holds it."""
    clean = text.replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    clean = clean.rstrip("/")
    if not clean:
        return False
    if clean == dropped or clean.endswith("/" + dropped):
        return True
    parent = dropped.rsplit("/", 1)[0]
    return dropped.startswith(parent + "/") and (clean == parent or clean.endswith("/" + parent))


def _locate(tree: ast.Module, name: str) -> list[ast.AST] | None:
    """The definitions a pytest node name (`Class::test[param]`) stands for, outermost first."""
    chain: list[ast.AST] = []
    scope: list[ast.stmt] = tree.body
    for part in name.split("[", 1)[0].split("::"):
        found = next((n for n in scope if isinstance(
            n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == part), None)
        if found is None:
            return None
        chain.append(found)
        scope = getattr(found, "body", [])
    return chain


def _own_statements(node: ast.AST) -> list[ast.AST]:
    """What of a definition is its own code: a class's attributes, not its other methods."""
    if isinstance(node, ast.ClassDef):
        return [n for n in node.body
                if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    return [node]


def reads_a_dropped_path(source: str, test: str, dropped: list[str]) -> bool:
    """Whether the test named `test` (a pytest node name inside the file, `""` for the module's
    own code, as a collection error names it) reads any of the `dropped` paths."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return False
    module = _Module(tree)
    if test:
        chain = _locate(tree, test)
        if chain is None:
            return False
        roots = [s for node in chain for s in _own_statements(node)]
        # a fixture a test asks for by argument name is part of what the test reads
        roots += [module.defs[a.arg] for n in chain
                  if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  for a in n.args.args if a.arg in module.defs]
    else:
        roots = [n for n in tree.body if not isinstance(
            n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    visited: set[int] = set()
    queue: list[ast.AST] = list(roots)
    while queue:
        top = queue.pop()
        if id(top) in visited:
            continue
        visited.add(id(top))
        docstrings = {id(n.value) for n in ast.walk(top)
                      if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
        for node in ast.walk(top):
            if isinstance(node, ast.Name) and node.id in module.defs:
                queue.append(module.defs[node.id])
            if isinstance(node, (ast.Constant, ast.Name, ast.BinOp, ast.Call)):
                if id(node) in docstrings:
                    continue
                text = module.evaluate(node)
                if text and any(_is_the_path(text, d) for d in dropped):
                    return True
    return False
