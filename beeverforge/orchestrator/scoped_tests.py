"""Which test files cover a changed file of a Python project (#1125, #1124).

ONE MAP, FOR BOTH SIDES, so the standard library only, and nothing newer than Python 3.8: the
pytest plugin in an agent's box (`session_guard.py`, which this file is copied beside) reads it
for the tests of the files the agent names, and the platform's scoped check of a repair (#1124) is
to read the same map.

A changed file is covered by the test files that import it (wherever in the file, or by its dotted
name in a string, as `monkeypatch.setattr("pkg.mod.name", …)` writes it) or are named for it
(`test_mod.py`, `mod_test.py`, `test_pkg_mod.py`). A changed test file covers itself.

IT FAILS CLOSED. A file it cannot place (anything but Python, a `conftest.py`, a module no test
file names) has no answer, None; the plugin then refuses the run with `no test file is known to
cover ...` and runs nothing. And what it does place is a guess about what the change can reach,
never a verdict: a test further away is found by the full run, which is the only one that counts.
"""

from __future__ import annotations

import ast
import os
import posixpath
import re
import stat
import sys

#: Folders that hold no test of the project's own. A folder whose name starts with a dot, or that
#: is a virtual environment (`pyvenv.cfg`), is passed over too.
_NOT_OURS = frozenset({"node_modules", "__pycache__", "site-packages"})
_STANDARD = getattr(sys, "stdlib_module_names", frozenset())
#: A test file longer than this is not read, and so covers every changed file.
_MOST_BYTES = 2_000_000


def is_a_test_file(path: str) -> bool:
    """By the two names pytest collects unless a project says otherwise."""
    name = posixpath.basename(path)
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def python_files(root: str) -> list[str]:
    """Every Python file of the tree at `root`, relative to it and with `/`, in a fixed order."""
    found: list[str] = []
    for folder, below, files in os.walk(root):
        below[:] = sorted(d for d in below if not d.startswith(".") and d not in _NOT_OURS
                          and not os.path.exists(os.path.join(folder, d, "pyvenv.cfg")))
        inside = os.path.relpath(folder, root).replace(os.sep, "/")
        found += [posixpath.normpath(posixpath.join(inside, f)) for f in sorted(files)
                  if f.endswith(".py")]
    return found


def _package_of(root: str, path: str) -> list[str]:
    """The names of the packages a file is in, outermost first: the folders above it that have an
    `__init__.py`, up to the first that has none."""
    names: list[str] = []
    folder = posixpath.dirname(path)
    while folder and os.path.exists(os.path.join(root, folder, "__init__.py")):
        names.insert(0, posixpath.basename(folder))
        folder = posixpath.dirname(folder)
    return names


def _dotted_names(root: str, path: str) -> set[str]:
    """The names a test may import `path` by. In a package there is one. Outside any, what the
    interpreter's path is decides it and this cannot see that, so each ending of the path counts,
    but for a lone name the standard library has too."""
    stem = posixpath.splitext(path)[0]
    package = _package_of(root, path)
    if posixpath.basename(stem) == "__init__":
        return {".".join(package)} if package else set()
    if package:
        return {".".join([*package, posixpath.basename(stem)])}
    parts = stem.split("/")
    endings = {".".join(parts[i:]) for i in range(len(parts))}
    return endings - set(_STANDARD)


def _names_in(tree: ast.AST, package: list[str]) -> set[str]:
    """Every dotted name a test file imports, or writes in a string."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            above = package[:len(package) - node.level + 1] if node.level else []
            base = ".".join([*above, *([node.module] if node.module else [])])
            names |= {base} | {f"{base}.{alias.name}" for alias in node.names}
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if re.match(r"[A-Za-z_]\w*(\.\w+)+$", node.value):
                names.add(node.value)
    return names


def plain_text(path: str) -> str | None:
    """What a file of the tree says; None for a link, anything but a plain file, or a very long
    one. The tree is the agent's, and a link to a device would hold whoever reads it."""
    try:
        held = os.lstat(path)
        if not stat.S_ISREG(held.st_mode) or held.st_size > _MOST_BYTES:
            return None
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


class _Tests:
    """The test files of a tree, each read once however many changed files ask."""

    def __init__(self, root: str) -> None:
        self.root = root
        self.files = [p for p in python_files(root) if is_a_test_file(p)]
        self._text: dict[str, str] = {}
        self._names: dict[str, set[str] | None] = {}

    def text(self, path: str) -> str | None:
        if path not in self._text:
            self._text[path] = plain_text(os.path.join(self.root, path))
        return self._text[path]

    def names(self, path: str) -> set[str] | None:
        """None for a file that is not read or does not parse: what it imports cannot be told."""
        if path not in self._names:
            text = self.text(path)
            try:
                self._names[path] = None if text is None else _names_in(
                    ast.parse(text), _package_of(self.root, path))
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                self._names[path] = None
        return self._names[path]

    def importing(self, modules: set[str]) -> set[str]:
        """The test files that name one of `modules`: the module, or something in it. For a
        package's `__init__.py` that is everything beneath, because importing that runs it."""
        found: set[str] = set()
        for path in self.files:
            text = self.text(path)
            if text is not None and not any(m.rpartition(".")[2] in text for m in modules):
                continue  # parsing is the dear part, and the name is not in the file at all
            names = self.names(path)
            if names is None or any(n == m or n.startswith(m + ".") for n in names
                                    for m in modules):
                found.add(path)
        return found

    def named_for(self, path: str) -> set[str]:
        stem = posixpath.splitext(posixpath.basename(path))[0]
        if stem == "__init__":
            return set()
        wanted = {f"test_{stem}.py", f"{stem}_test.py"}
        above = posixpath.basename(posixpath.dirname(path))
        if above:
            wanted.add(f"test_{above}_{stem}.py")
        return {p for p in self.files if posixpath.basename(p) in wanted}


def select(root, changed) -> list[str] | None:
    """The test files that cover `changed` (paths from `root`, with `/`), in a fixed order, or None
    when one of them cannot be placed, or when that leaves nothing to run."""
    tests = _Tests(str(root))
    chosen: set[str] = set()
    for path in changed:
        path = posixpath.normpath(path)
        if not path.endswith(".py") or posixpath.basename(path) == "conftest.py":
            return None
        modules = _dotted_names(tests.root, path)
        covering = (tests.importing(modules) if modules else set()) | tests.named_for(path)
        if is_a_test_file(path):
            # a test file that is gone covers nothing, and leaves nothing uncovered
            covering |= {path} & set(tests.files)
        elif not covering:
            return None
        chosen |= covering
    return sorted(chosen) or None


def files_named(root, name: str) -> list[str]:
    """The Python files `name` means in the tree at `root`: the file at that path, or the module of
    that dotted name. [] when there is none."""
    path = posixpath.normpath(name.replace(os.sep, "/"))
    if os.path.isfile(os.path.join(str(root), path)):
        return [path]
    if not re.match(r"[A-Za-z_]\w*(\.\w+)*$", name):
        return []
    wanted = name.replace(".", "/")
    return [p for p in python_files(str(root))
            if any(f"/{p}".endswith(f"/{wanted}{end}") for end in (".py", "/__init__.py"))]
