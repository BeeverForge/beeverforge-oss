"""Finds `alias.name` uses where `alias` is one of the codebase's own modules and has no `name`.

The checker behind `test_no_call_names_a_function_its_module_no_longer_has.py`. It reads source
only: it imports nothing, so it cannot run module-level code and cannot depend on what a test
left in `sys.modules`.

WHAT IT CHECKS. A name bound by an import of a module of the package (`import a.b as c`,
`from a import b` where `b` is a module, `from a.b import c as d` where `c` is a module, and the
relative forms of those) is followed to its uses, `c.fn`, and `fn` must be something the module
defines at its top level, a submodule of it, or a name some other code assigns onto a module
(`module.fn = ...`, `setattr(module, "fn", ...)`: a patch is a definition).

WHICH BINDING A USE MEANS is decided by scope, as Python does it: the nearest enclosing function,
then the module; a class body is seen only from its own statements. A name bound there by anything
other than one import, or by imports of different modules, is not followed: the checker cannot
say which one the use means, and a wrong report is worse than none.

WHAT IT LEAVES ALONE: a module with a module-level `__getattr__` or a `from x import *` (it can
answer any name), a use the same file guards with `hasattr(alias, "fn")` or
`getattr(alias, "fn", default)`, and any dunder.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests.the_tree_read_once import parsed

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef, ast.ListComp,
           ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _module_file(root: Path, package: str, dotted: str) -> Path | None:
    """The file of module `dotted` (`package` itself, or `package.x.y`), or None if it is not ours."""
    parts = dotted.split(".")
    if parts[0] != package:
        return None
    base = root.joinpath(*parts)
    if base.is_dir() and (base / "__init__.py").is_file():
        return base / "__init__.py"
    if base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    return None


def _targets(node: ast.AST):
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, (ast.Store, ast.Del)):
            yield sub.id


def _bound_names(stmts: list[ast.stmt], names: dict[str, bool]) -> None:
    """Names a module's top level binds. `names[n]` is True when `n` is bound by an import."""
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[stmt.name] = False
        elif isinstance(stmt, ast.Import):
            for a in stmt.names:
                names.setdefault((a.asname or a.name.split(".")[0]), True)
        elif isinstance(stmt, ast.ImportFrom):
            for a in stmt.names:
                names.setdefault(a.asname or a.name, True)
        else:
            # Everything this statement binds outside nested scopes.
            stack = [stmt]
            while stack:
                cur = stack.pop()
                if isinstance(cur, _SCOPES) and cur is not stmt:
                    if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        names[cur.name] = False
                    continue
                if isinstance(cur, ast.Name) and isinstance(cur.ctx, (ast.Store, ast.Del)):
                    names[cur.id] = False
                elif isinstance(cur, ast.ExceptHandler) and cur.name:
                    names[cur.name] = False
                elif isinstance(cur, ast.Import):
                    for a in cur.names:
                        names.setdefault(a.asname or a.name.split(".")[0], True)
                elif isinstance(cur, ast.ImportFrom):
                    for a in cur.names:
                        names.setdefault(a.asname or a.name, True)
                elif isinstance(cur, (ast.MatchAs, ast.MatchStar)) and cur.name:
                    names[cur.name] = False
                elif isinstance(cur, ast.MatchMapping) and cur.rest:
                    names[cur.rest] = False
                stack.extend(ast.iter_child_nodes(cur))


class _Package:
    """What each module of the package defines, read once from its source."""

    def __init__(self, root: Path, package: str) -> None:
        self.root, self.package = root, package
        self._defs: dict[str, tuple[set[str], bool] | None] = {}
        self.assigned_elsewhere: set[str] = set()

    def file(self, dotted: str) -> Path | None:
        return _module_file(self.root, self.package, dotted)

    def is_package(self, dotted: str) -> bool:
        f = self.file(dotted)
        return f is not None and f.name == "__init__.py"

    def has_submodule(self, dotted: str, name: str) -> bool:
        return self.is_package(dotted) and self.file(f"{dotted}.{name}") is not None

    def defs(self, dotted: str) -> tuple[set[str], bool]:
        """(names the module binds, whether it answers any name)."""
        if dotted not in self._defs:
            path = self.file(dotted)
            tree = parsed(path) if path else None
            names: dict[str, bool] = {}
            open_ended = False
            if tree is not None:
                _bound_names(tree.body, names)
                open_ended = "__getattr__" in names or any(
                    isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)
                    for n in ast.walk(tree))
                for n in ast.walk(tree):
                    if isinstance(n, ast.Global):
                        names.update(dict.fromkeys(n.names, False))
            self._defs[dotted] = (set(names), open_ended)
        return self._defs[dotted]

    def non_import_names(self, dotted: str) -> set[str]:
        path = self.file(dotted)
        names: dict[str, bool] = {}
        if path:
            _bound_names(parsed(path).body, names)
        return {n for n, imported in names.items() if not imported}

    def module_named(self, dotted: str, name: str) -> str | None:
        """`from dotted import name`: the dotted module that `name` is, or None when it is not one."""
        if self.has_submodule(dotted, name) and name not in self.non_import_names(dotted):
            return f"{dotted}.{name}"
        return None

    def exists(self, dotted: str, attr: str) -> bool:
        if attr.startswith("__") and attr.endswith("__"):
            return True
        names, open_ended = self.defs(dotted)
        return (open_ended or attr in names or attr in self.assigned_elsewhere
                or self.has_submodule(dotted, attr))


def _import_bindings(pkg: _Package, module: str, is_init: bool, node: ast.AST):
    """(name, dotted module) for each name this import binds to one of the package's modules."""
    if isinstance(node, ast.Import):
        for a in node.names:
            if a.asname and pkg.file(a.name):
                yield a.asname, a.name
            elif not a.asname and a.name.split(".")[0] == pkg.package:
                yield pkg.package, pkg.package
    elif isinstance(node, ast.ImportFrom):
        base = node.module or ""
        if node.level:
            parts = module.split(".") if is_init else module.split(".")[:-1]
            parts = parts[: len(parts) - (node.level - 1)] if node.level > 1 else parts
            base = ".".join(parts + ([node.module] if node.module else []))
        if not pkg.file(base):
            return
        for a in node.names:
            if a.name != "*" and (target := pkg.module_named(base, a.name)):
                yield a.asname or a.name, target


class _Scope:
    def __init__(self, node: ast.AST, parent: _Scope | None) -> None:
        self.node, self.parent = node, parent
        self.is_class = isinstance(node, ast.ClassDef)
        #: name -> the set of modules it is bound to by imports; "" stands for any other binding.
        self.bound: dict[str, set[str]] = {}
        self.uses: list[ast.Attribute] = []
        self.opaque: set[str] = set()

    def bind(self, name: str, what: str) -> None:
        self.bound.setdefault(name, set()).add(what)


def _build(pkg: _Package, module: str, is_init: bool, tree: ast.Module):
    scopes: list[_Scope] = []

    def visit(node: ast.AST, scope: _Scope) -> None:
        for child in ast.iter_child_nodes(node):
            visit_one(child, node, scope)

    def visit_one(child: ast.AST, parent: ast.AST, scope: _Scope) -> None:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope.bind(child.name, "")
            for part in ([*child.decorator_list, *(child.bases if isinstance(child, ast.ClassDef) else [])]
                         + ([child.returns] if getattr(child, "returns", None) else [])
                         + ([*child.args.defaults, *child.args.kw_defaults] if not isinstance(child, ast.ClassDef) else [])):
                if part is not None:
                    visit_one(part, child, scope)
            inner = _Scope(child, scope)
            scopes.append(inner)
            if not isinstance(child, ast.ClassDef):
                a = child.args
                for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                    if arg:
                        inner.bind(arg.arg, "")
            for stmt in child.body:
                visit_one(stmt, child, inner)
            return
        if isinstance(child, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            inner = _Scope(child, scope)
            scopes.append(inner)
            if isinstance(child, ast.Lambda):
                a = child.args
                for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                    if arg:
                        inner.bind(arg.arg, "")
            visit(child, inner)
            return
        if isinstance(child, (ast.Import, ast.ImportFrom)):
            bound = dict(_import_bindings(pkg, module, is_init, child))
            for a in child.names:
                name = a.asname or a.name.split(".")[0]
                if name in bound:
                    scope.bind(name, bound[name])
                elif not (isinstance(child, ast.ImportFrom) and a.name == "*"):
                    scope.bind(name, "")
        elif isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
            scope.bind(child.id, "")
        elif isinstance(child, ast.ExceptHandler) and child.name:
            scope.bind(child.name, "")
        elif isinstance(child, (ast.MatchAs, ast.MatchStar)) and child.name:
            scope.bind(child.name, "")
        elif isinstance(child, ast.MatchMapping) and child.rest:
            scope.bind(child.rest, "")
        elif isinstance(child, (ast.Global, ast.Nonlocal)):
            scope.opaque.update(child.names)
        elif isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name):
            scope.uses.append(child)
        visit(child, scope)

    root_scope = _Scope(tree, None)
    scopes.append(root_scope)
    visit(tree, root_scope)
    return scopes


def _resolve(scope: _Scope, name: str) -> str | None:
    """The module `name` means in `scope`, or None when it is not one single import's module."""
    cur: _Scope | None = scope
    first = True
    while cur is not None:
        if (first or not cur.is_class):
            if name in cur.opaque:
                return None
            if name in cur.bound:
                kinds = cur.bound[name]
                return next(iter(kinds)) if len(kinds) == 1 and "" not in kinds else None
        first = False
        cur = cur.parent
    return None


def _guarded(tree: ast.Module) -> set[tuple[str, str]]:
    """(alias, attr) pairs the file itself asks about before using."""
    out: set[tuple[str, str]] = set()
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and len(n.args) >= 2
                and n.func.id in ("hasattr", "getattr", "setattr")
                and isinstance(n.args[0], ast.Name) and isinstance(n.args[1], ast.Constant)
                and isinstance(n.args[1].value, str)
                and (n.func.id != "getattr" or len(n.args) >= 3)):
            out.add((n.args[0].id, n.args[1].value))
    return out


def dangling_calls(root: Path, package: str = "beeverforge") -> list[str]:
    """`file:line alias.attr (module)` for every use of a name a module of ours does not have."""
    pkg = _Package(root, package)
    files = sorted((root / package).rglob("*.py"))
    trees: dict[Path, ast.Module] = {}
    for f in files:
        try:
            trees[f] = parsed(f)
        except (SyntaxError, UnicodeDecodeError):
            continue
    # A name stored onto anything (`module.fn = ...`, `setattr(m, "fn", ...)`) is defined by the patch.
    for tree in trees.values():
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store):
                pkg.assigned_elsewhere.add(n.attr)
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "setattr"
                  and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant)
                  and isinstance(n.args[1].value, str)):
                pkg.assigned_elsewhere.add(n.args[1].value)
    hits: set[str] = set()
    for f, tree in trees.items():
        rel = f.relative_to(root)
        parts = list(rel.with_suffix("").parts)
        is_init = parts[-1] == "__init__"
        module = ".".join(parts[:-1] if is_init else parts)
        guarded = _guarded(tree)
        for scope in _build(pkg, module, is_init, tree):
            for use in scope.uses:
                alias = use.value.id  # type: ignore[attr-defined]
                if isinstance(use.ctx, ast.Store) or (alias, use.attr) in guarded:
                    continue
                target = _resolve(scope, alias)
                if target and not pkg.exists(target, use.attr):
                    hits.add(f"{rel.as_posix()}:{use.lineno} {alias}.{use.attr} ({target})")
    return sorted(hits)
