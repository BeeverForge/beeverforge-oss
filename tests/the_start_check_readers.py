"""Who reads the start check, and whether each asks what it judged: the reading that
`tests/test_every_reader_of_the_start_check_asks_what_it_judged.py` holds the package to. The rule
and its reasons are said there; this is how the code is read.

`read({path: parsed file})` takes the files of the package and answers a `Reading`. It runs
nothing. Three things are worked out before anything is judged:

  NAMES. For each file, what its `import` and `from ... import` statements bind, wherever they
  are written, absolute or relative: a name of a module, or a name of something in a module. A
  name is followed through attribute chains (`techlead.sight.judge`) and through modules that
  only import it and hand it on, a function or the check's module itself, `DEPTH` of them at
  most. A name the function it is used in binds itself (a parameter, an assignment) is that
  function's own and names nothing imported. A star import is not read: the repository's lint
  refuses one.

  THE HELD FUNCTIONS. `FILLS` is the check itself. A function at the top of a module that hands
  ITS OWN PARAMETER to a held function is held in its turn, with that parameter, and so are the
  callers' callers: round after round until a round finds none, `DEPTH` functions from the check
  at most. A function joins once for each parameter, so two that hand the set to each other end
  the rounds. `TOLD` (what says "ready") spreads the same way.

  ORDER. "Read after the call" is read off the text of the function the call sits in.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

SIGHT = "beeverforge.techlead.sight"
#: THE CHECK: it fills the set handed in under this parameter.
FILLS = {(SIGHT, "judge"): "judged"}
#: WHAT SAYS "READY" of every card not in the blocked list: it must be handed a filled set.
TOLD = {(SIGHT, "render_queue"): "judged"}
#: How many functions a set may be handed through, counted from the check; and how many modules
#: that only import a name it is followed through.
DEPTH = 4

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_BLOCKS = (ast.If, ast.Try, ast.With)


@dataclass
class Reading:
    #: `{file: ["line N: what is wrong", ...]}`, only the files where something is.
    problems: dict[str, list[str]]
    #: `file::function` of every function outside the check's module that calls a filling one.
    readers: set[str]
    #: `module.function -> parameter` of every function found to hand the set through.
    through: dict[str, str]


@dataclass
class _Module:
    path: str
    name: str
    package: str
    tree: ast.AST
    modules: dict[str, set[str]] = field(default_factory=dict)
    names: dict[str, set[tuple[str, str]]] = field(default_factory=dict)
    defs: dict[str, ast.AST] = field(default_factory=dict)
    #: every name the file binds by an import or a function at its top
    imported: set[str] = field(default_factory=set)


@dataclass
class _Site:
    module: _Module
    call: ast.Call
    scopes: tuple          # the functions the call sits in, outermost first
    inner: ast.AST | None  # the innermost thing that runs later than it is written, or the top
    owner: str             # the outermost function's name, with its class
    targets: set

    @property
    def top(self):
        return self.scopes[0] if self.scopes else None

    def followed(self) -> bool:
        """Whether the outermost function is one whose callers can be found: a plain function
        at the top of its module. A method's and a nested function's cannot."""
        return self.top is not None and self.module.defs.get(getattr(self.top, "name", "")) is self.top


def _params(fn) -> list[str]:
    return [a.arg for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)]


def _at(node) -> tuple[int, int]:
    return node.lineno, node.col_offset


def _end(node) -> tuple[int, int]:
    return node.end_lineno, node.end_col_offset


def _root(expr) -> str:
    """The leftmost name of `a.b.c`, or "" when it does not start with a name."""
    while isinstance(expr, ast.Attribute):
        expr = expr.value
    return expr.id if isinstance(expr, ast.Name) else ""


def _own(fn) -> set[str]:
    """The names `fn` binds itself: its parameters and what its own body assigns, not what a
    function written inside it does."""
    found = set(_params(fn))
    pending = [fn.body] if isinstance(fn, ast.Lambda) else list(fn.body)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            found.add(node.id)
        if not isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
            pending.extend(ast.iter_child_nodes(node))
    return found


def read(trees: dict[str, ast.AST]) -> Reading:
    return _Reader(trees).reading()


class _Reader:
    def __init__(self, trees: dict[str, ast.AST]) -> None:
        self.by_name: dict[str, _Module] = {}
        for path, tree in trees.items():
            parts = path[:-3].split("/")
            package = parts[:-1]
            name = ".".join(package if parts[-1] == "__init__" else parts)
            self.by_name[name] = _Module(path, name, ".".join(package), tree)
        known = {".".join(n.split(".")[:i]) for n in self.by_name for i in range(1, n.count(".") + 2)}
        self.sites: list[_Site] = []
        self.values: list[tuple] = []       # (module, node, own names in reach): a name not called
        for module in self.by_name.values():
            self._bind(module, known)
        for module in self.by_name.values():
            called = {id(n.func) for n in ast.walk(module.tree) if isinstance(n, ast.Call)}
            inside = {id(n.value) for n in ast.walk(module.tree) if isinstance(n, ast.Attribute)}
            self._visit(module, module.tree, (), (), None, called | inside, frozenset())
        self.fills = {key: {param: 0} for key, param in FILLS.items()}
        self.told = {key: {param: 0} for key, param in TOLD.items()}
        self.problems: dict[str, list[str]] = {}

    # ── names ────────────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _bind(m: _Module, known: set[str]) -> None:
        pending = list(m.tree.body)
        while pending:      # a function written under a module-level `if` or `try` is at the top too
            node = pending.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                m.defs[node.name] = node
            elif isinstance(node, _BLOCKS):
                pending.extend(n for n in ast.iter_child_nodes(node) if isinstance(n, ast.stmt))
                pending.extend(s for h in getattr(node, "handlers", ()) for s in h.body)
        for node in ast.walk(m.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    root = a.name.split(".")[0]
                    m.modules.setdefault(a.asname or root, set()).add(a.name if a.asname else root)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:      # relative: from the file's own package, `level - 1` up
                    up = m.package.split(".") if m.package else []
                    up = up[:len(up) - (node.level - 1)]
                    base = ".".join([*up, *([node.module] if node.module else [])])
                for a in node.names:
                    whole = f"{base}.{a.name}"
                    if whole in known:
                        m.modules.setdefault(a.asname or a.name, set()).add(whole)
                    else:
                        m.names.setdefault(a.asname or a.name, set()).add((base, a.name))
        m.imported = m.modules.keys() | m.names.keys() | m.defs.keys()

    def _named(self, m: _Module, name: str, hops: int = DEPTH) -> tuple[set[str], set[tuple]]:
        """`(modules, things)` the name `name` stands for in `m`, through the modules that only
        import it and hand it on."""
        modules, things = set(m.modules.get(name, ())), set()
        if name in m.defs:
            things.add((m.name, name))
        for base, real in m.names.get(name, ()):
            origin = self.by_name.get(base)
            if origin is None or hops == 0 or (real not in origin.names
                                               and real not in origin.modules
                                               and real not in origin.defs):
                things.add((base, real))
                continue
            more, others = self._named(origin, real, hops - 1)
            modules |= more
            things |= others
        return modules, things

    def _modules_of(self, m: _Module, expr, own: set[str]) -> set[str]:
        if isinstance(expr, ast.Name):
            return set() if expr.id in own else self._named(m, expr.id)[0]
        if isinstance(expr, ast.Attribute):
            found = set()
            for mod in self._modules_of(m, expr.value, own):
                found.add(f"{mod}.{expr.attr}")
                if mod in self.by_name:
                    found |= self._named(self.by_name[mod], expr.attr)[0]
            return found
        return set()

    def _targets(self, m: _Module, expr, own: set[str]) -> set[tuple[str, str]]:
        """What `expr` may name, as `(module, name)`."""
        if isinstance(expr, ast.Name):
            return set() if expr.id in own else self._named(m, expr.id)[1]
        found: set[tuple[str, str]] = set()
        if isinstance(expr, ast.Attribute):
            for mod in self._modules_of(m, expr.value, own):
                origin = self.by_name.get(mod)
                found |= self._named(origin, expr.attr)[1] if origin is not None else {
                    (mod, expr.attr)}
        return found

    def _visit(self, m: _Module, node, scopes: tuple, classes: tuple, inner, used: set[int],
               own: frozenset) -> None:
        """Every call that may be of a held function, and every imported name used without being
        called, each with the functions around it and the names those functions bind themselves."""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef) and not scopes:
                self._visit(m, child, scopes, (*classes, child.name), inner, used, own)
                continue
            if isinstance(child, ast.Call):
                targets = self._targets(m, child.func, own)
                if targets:
                    owner = ".".join([*classes, getattr(scopes[0], "name", "<lambda>")]) if scopes \
                        else "<module>"
                    self.sites.append(_Site(m, child, scopes, inner, owner, targets))
            elif (isinstance(child, (ast.Name, ast.Attribute)) and id(child) not in used
                  and isinstance(child.ctx, ast.Load) and _root(child) in m.imported):
                self.values.append((m, child, own))
            if isinstance(child, _FUNCTIONS):
                self._visit(m, child, (*scopes, child), classes, child if scopes else inner, used,
                            own | _own(child))
            else:
                later = isinstance(child, ast.GeneratorExp) and scopes
                self._visit(m, child, scopes, classes, child if later else inner, used, own)

    # ── the held functions ───────────────────────────────────────────────────────────────────

    def _handed(self, call: ast.Call, target: tuple[str, str], param: str):
        """What `call` hands `target` as `param`: by keyword, or by position when the function is
        in the package. None when nothing can be seen to be handed (a `*` or a `**` shows none)."""
        for keyword in call.keywords:
            if keyword.arg == param:
                return keyword.value
        m = self.by_name.get(target[0])
        fn = m.defs.get(target[1]) if m is not None else None
        places = [a.arg for a in (*fn.args.posonlyargs, *fn.args.args)] if fn is not None else []
        if param in places:
            at = places.index(param)
            if at < len(call.args) and not any(isinstance(a, ast.Starred)
                                               for a in call.args[:at + 1]):
                return call.args[at]
        return None

    @staticmethod
    def _whose(site: _Site, handed: ast.Name):
        """The innermost function around the call that has the handed name as a parameter and
        has not bound it again before the call, or None: a parameter given a new value is a
        name of the function's own."""
        for fn in reversed(site.scopes):
            if handed.id in _params(fn):
                again = any(isinstance(n, ast.Name) and n.id == handed.id
                            and isinstance(n.ctx, ast.Store) and _at(n) < _at(site.call)
                            for n in ast.walk(fn))
                return None if again else fn
        return None

    def _spread(self) -> None:
        grew = True
        while grew:
            grew = False
            for site in self.sites:
                for table in (self.fills, self.told):
                    for target in site.targets & table.keys():
                        for param, depth in list(table[target].items()):
                            handed = self._handed(site.call, target, param)
                            if not (isinstance(handed, ast.Name) and site.followed()
                                    and self._whose(site, handed) is site.top):
                                continue
                            mine = table.setdefault((site.module.name, site.top.name), {})
                            if handed.id not in mine and depth < DEPTH:
                                mine[handed.id] = depth + 1
                                grew = True

    # ── the judgement ────────────────────────────────────────────────────────────────────────

    def reading(self) -> Reading:
        self._spread()
        filled: set[int] = set()            # the arguments handed to filling calls: never a read
        fills_in: dict[int, list] = {}      # per outermost function: (name, the filling call)
        readers: set[str] = set()
        called: set[tuple] = set()
        for site in self.sites:
            called |= site.targets
            for target in site.targets & self.fills.keys():
                if site.module.name != SIGHT:
                    readers.add(f"{site.module.path}::{site.owner}")
                for param in self.fills[target]:
                    handed = self._handed(site.call, target, param)
                    filled.add(id(handed))
                    if isinstance(handed, ast.Name) and site.top is not None:
                        fills_in.setdefault(id(site.top), []).append((handed.id, site.call))
        for site in self.sites:
            for target in sorted(site.targets & self.fills.keys()):
                for param in sorted(self.fills[target]):
                    self._fill(site, target, param, filled)
            for target in sorted(site.targets & self.told.keys()):
                for param in sorted(self.told[target]):
                    self._tell(site, target, param, fills_in)
        for (mod, name), params in self.fills.items():
            # the check's own module is left out: its seams are there for others to call
            if any(params.values()) and (mod, name) not in called and mod != SIGHT:
                self._say(self.by_name[mod], self.by_name[mod].defs[name],
                          f"`{name}` hands its own parameter to the check and nothing in the "
                          f"package calls it: nobody reads what was judged")
        self._values()
        through = {f"{mod}.{name}": ", ".join(sorted(p for p, depth in params.items() if depth))
                   for table in (self.fills, self.told)
                   for (mod, name), params in table.items() if any(params.values())}
        return Reading({path: sorted(said) for path, said in self.problems.items()}, readers,
                       through)

    def _values(self) -> None:
        """THE CHECK IS CALLED, NEVER TAKEN AS A VALUE, and neither is the module it lives in: an
        alias, a `partial`, a default argument are calls the guard cannot follow."""
        held = self.fills.keys() | self.told.keys()
        homes = {mod for mod, _name in held}
        for m, node, own in self.values:
            for target in sorted(self._targets(m, node, own) & held):
                self._say(m, node, f"`{target[1]}` is taken as a value, where the guard cannot "
                                   f"follow it to its call")
            if self._modules_of(m, node, own) & homes:
                self._say(m, node, f"`{ast.unparse(node)}`, the module of the check, is taken as "
                                   f"a value, where the guard cannot follow it to its call")

    def _say(self, m: _Module, node, what: str) -> None:
        self.problems.setdefault(m.path, []).append(f"line {node.lineno}: {what}")

    def _passed_on(self, site: _Site, target, handed: ast.Name, table: dict) -> bool | None:
        """True when the call hands on the parameter of a function the guard follows to its
        callers, None when the name is no parameter here; else what is wrong is said, and False."""
        whose = self._whose(site, handed)
        if whose is None:
            return None
        if whose is site.top and site.followed():
            if handed.id in table.get((site.module.name, site.top.name), {}):
                return True
            self._say(site.module, site.call,
                      f"`{target[1]}` is handed `{handed.id}`, a parameter passed on more than "
                      f"{DEPTH} functions from the check: the guard follows no further")
            return False
        self._say(site.module, site.call,
                  f"`{target[1]}` is handed `{handed.id}`, the parameter of a method or of a "
                  f"nested function: the guard cannot follow one to its callers")
        return False

    def _fill(self, site: _Site, target, param: str, filled: set[int]) -> None:
        handed = self._handed(site.call, target, param)
        if handed is None:
            what = f"is called without `{param}=`"
        elif not isinstance(handed, ast.Name):
            what = f"is handed `{param}={ast.unparse(handed)}`, a set nobody can read"
        elif site.top is None:
            what = f"is called outside any function, where nothing reads `{handed.id}`"
        elif self._passed_on(site, target, handed, self.fills) is not None:
            return
        elif _Order(site.inner or site.top, site.call, handed.id, filled).read_after():
            return
        elif site.inner is not None:
            what = (f"is handed `{handed.id}` inside a function that runs later than it is "
                    f"written, and the set is not read there: the guard cannot place the read")
        else:
            what = f"is handed `{handed.id}`, which is never read after it"
        self._say(site.module, site.call, f"`{target[1]}` {what}")

    def _tell(self, site: _Site, target, param: str, fills_in: dict[int, list]) -> None:
        handed = self._handed(site.call, target, param)
        if handed is None:
            self._say(site.module, site.call, f"`{target[1]}` is called without `{param}=`")
            return
        if isinstance(handed, ast.Name) and site.top is not None:
            if self._passed_on(site, target, handed, self.told) is not None:
                return
            for name, fill in fills_in.get(id(site.top), ()):
                inside = _at(site.call) <= _at(fill) and _end(fill) <= _end(site.call)
                if name == handed.id and (inside or (
                        _end(fill) <= _at(site.call)
                        and not _Order(site.top, fill, name, set()).bound_again(_at(site.call)))):
                    return
        self._say(site.module, site.call, f"`{target[1]}` is handed `{param}={ast.unparse(handed)}`"
                                          f", a set no check filled before it")


class _Order:
    """Where the loads of one name sit against one call, in the text of the function around it."""

    def __init__(self, region, call: ast.Call, name: str, filled: set[int]) -> None:
        self.region, self.call, self.name, self.filled = region, call, name, filled
        self.up: dict[int, tuple] = {}
        for parent in ast.walk(region):
            for field_name, value in ast.iter_fields(parent):
                for child in value if isinstance(value, list) else [value]:
                    if isinstance(child, ast.AST):
                        self.up[id(child)] = (parent, field_name)

    def _chain(self, node):
        while id(node) in self.up:
            parent, name = self.up[id(node)]
            yield parent, name, node
            node = parent

    def _meet(self, load):
        """`(the node both sit under, where the call sits in it, where the load does)`, with the
        child of each, or None."""
        mine = {id(parent): (name, child) for parent, name, child in self._chain(self.call)}
        for parent, name, child in self._chain(load):
            if id(parent) in mine:
                return parent, mine[id(parent)], (name, child)
        return None

    def bound_again(self, before: tuple[int, int] | None = None) -> tuple[int, int] | None:
        """Where the name is given a new value after the call (and before `before`): the end of
        the first statement that binds it again. What is read past it is another object. An
        augmented assignment keeps the object and is not one."""
        found = None
        for node in ast.walk(self.region):
            if not (isinstance(node, ast.Name) and node.id == self.name
                    and isinstance(node.ctx, (ast.Store, ast.Del)) and _at(node) >= _end(self.call)):
                continue
            parent = self.up.get(id(node), (None, ""))[0]
            if isinstance(parent, ast.AugAssign):
                continue
            if before is not None and _at(node) >= before:
                continue
            # an assignment evaluates its value first: what it reads there is still the set
            ends = _end(parent) if isinstance(parent, (ast.Assign, ast.AnnAssign)) else _at(node)
            found = ends if found is None else min(found, ends)
        return found

    def read_after(self) -> bool:
        barrier = self.bound_again()
        for node in ast.walk(self.region):
            if not (isinstance(node, ast.Name) and node.id == self.name
                    and id(node) not in self.filled):
                continue
            parent = self.up.get(id(node), (None, ""))[0]
            reads = isinstance(node.ctx, ast.Load) or isinstance(parent, ast.AugAssign)
            if not reads or (barrier is not None and _at(node) >= barrier):
                continue
            met = self._meet(node)
            if _at(node) >= _end(self.call):
                if met is None or not _apart(*met):
                    return True
            elif met is not None and _comes_round(*met):
                return True
        return False


def _apart(parent, call, load) -> bool:
    """Whether a load written after the call cannot be a read of what the call filled: it sits in
    the other arm of the same `if`, in another case of the same `match`, in another handler of
    the same `try` (or its `else`, which a handler never runs with), or where the language
    evaluates it BEFORE the call (the test of a conditional expression whose arm holds the call,
    the conditions of a comprehension whose element does)."""
    (where, mine), (name, theirs) = call, load
    if isinstance(parent, (ast.If, ast.IfExp)) and {where, name} == {"body", "orelse"}:
        return True
    if isinstance(parent, ast.Match) and where == name == "cases" and theirs is not mine:
        return True
    if isinstance(parent, ast.Try) and where == "handlers" and (
            name == "orelse" or (name == "handlers" and theirs is not mine)):
        return True
    if isinstance(parent, ast.Try) and where == "orelse" and name == "handlers":
        return True
    if isinstance(parent, ast.IfExp) and name == "test":
        return True
    return isinstance(parent, _COMPREHENSIONS) and name == "generators" != where


def _comes_round(parent, call, load) -> bool:
    """Whether a load written BEFORE the call is still evaluated after it, every time: the test
    of the `while` whose body holds the call, and the element of a comprehension whose iterable
    does."""
    (where, _mine), (name, _theirs) = call, load
    if isinstance(parent, ast.While) and where == "body" and name == "test":
        return True
    return isinstance(parent, _COMPREHENSIONS) and where == "generators" != name
