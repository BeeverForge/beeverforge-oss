"""The names the code reads are derived once per installed version, not in every process.

Deriving them parses every source file of the package: eighteen seconds for 754 files, measured on
a twelve-core machine, in each process that asked. These names are what an add-on may not claim, so
an answer that is kept may be refused and derived again, and may never be believed when it is not
the answer for the very files on disk.

Each test runs real interpreters over a small copy of the package: the real `environ.py`, and a
module beside it that reads a credential.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import dockerfiles
import pytest

import beeverforge

PACKAGE = Path(beeverforge.__file__).parent
#: Asks for the names, and says whether this process parsed anything.
ASK = """
import ast, json
from beeverforge import environ
real, parsed = ast.parse, []
ast.parse = lambda *a, **k: parsed.append(1) or real(*a, **k)
print(json.dumps([sorted(environ.names_read()), len(parsed)]))
"""


class Installed:
    """A package of a few files, and what a new process that imports it answers."""

    def __init__(self, root: Path) -> None:
        self.root, self.package = root, root / "beeverforge"
        self.package.mkdir()
        for name in ("__init__.py", "environ.py", "namespace.py"):
            shutil.copy(PACKAGE / name, self.package / name)
        self.reader = self.package / "reader.py"
        self.reader.write_text('import os\nVALUE = os.environ.get("ACME_FIRST_TOKEN")\n')

    def run(self, code: str, **env: str) -> str:
        kept = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        return subprocess.run([sys.executable, "-c", code], cwd=self.root, check=True, text=True,
                              capture_output=True, env=kept | env).stdout

    def ask(self, **env: str) -> tuple[set[str], int]:
        names, parsed = json.loads(self.run(ASK, **env))
        return set(names), parsed

    def record(self) -> Path:
        (one,) = self.package.glob("__pycache__/environ.*.json")
        return one


@pytest.fixture
def installed(tmp_path: Path) -> Installed:
    return Installed(tmp_path)


def test_a_second_process_gives_the_same_names_and_parses_nothing(installed):
    first, parsed = installed.ask()
    assert "ACME_FIRST_TOKEN" in first and parsed == 4
    assert installed.ask() == (first, 0)


def test_code_that_changed_is_read_again(installed):
    """An editable checkout: a file edited, one added, and a file whose size stays as it was."""
    installed.ask()
    installed.reader.write_text(installed.reader.read_text().replace("FIRST", "OTHER"))
    names, parsed = installed.ask()
    assert "ACME_OTHER_TOKEN" in names and "ACME_FIRST_TOKEN" not in names and parsed == 4

    (installed.package / "more.py").write_text('import os\nos.getenv("ACME_THIRD_TOKEN")\n')
    names, parsed = installed.ask()
    assert {"ACME_OTHER_TOKEN", "ACME_THIRD_TOKEN"} <= names and parsed == 5


def test_a_kept_answer_that_misses_a_name_is_not_believed(installed):
    whole, _ = installed.ask()
    record = installed.record()
    said = record.read_text()
    shorter = said.replace('"ACME_FIRST_TOKEN", ', "")
    assert shorter != said
    for spoiled in (shorter, said[:len(said) // 2], "", "[]", "{}"):
        record.write_text(spoiled)
        assert installed.ask() == (whole, 4), spoiled[:40]
        assert installed.record().read_text() == said, "the good answer is kept in its place"


def test_an_answer_somebody_else_could_have_written_is_not_believed(installed):
    whole, _ = installed.ask()
    installed.record().chmod(0o666)
    assert installed.ask() == (whole, 4)


@pytest.mark.parametrize("owner, believed", [
    ("os.geteuid() + 1", False), ("0", True), ("os.geteuid()", True), ("PACKAGES", True)])
def test_only_the_owners_of_the_code_are_believed(installed, owner, believed):
    """Nobody but its owner may write the record, and its seal is right: who owns it decides. The
    system is made to say another owner of it, which only root could give it. PACKAGES is a package
    installed by a user who is neither root nor the one who runs it."""
    whole, _ = installed.ask()
    says_the_owner = f"""
import os, pathlib, types
from beeverforge import environ
PACKAGES = os.geteuid() + 2
real_fstat, real_stat = os.fstat, pathlib.Path.stat
def owned(held, uid):
    return types.SimpleNamespace(st_mode=held.st_mode, st_uid=uid)
environ.os = types.SimpleNamespace(**{{**vars(os), "fstat": lambda fd: owned(real_fstat(fd), {owner})}})
def stat(path, **kw):
    held = real_stat(path, **kw)
    return owned(held, PACKAGES) if path.name == "environ.py" else held
environ.Path = type("Path", (type(pathlib.Path()),), {{"stat": stat}})
"""
    names, parsed = json.loads(installed.run(says_the_owner + ASK))
    assert (set(names), parsed) == (whole, 0 if believed else 4)


def test_an_answer_that_cannot_be_kept_is_derived_each_time(installed):
    """An installation this user cannot write to, and an interpreter told to leave no files."""
    whole, parsed = installed.ask(PYTHONDONTWRITEBYTECODE="1")
    assert parsed == 4 and not list(installed.package.glob("__pycache__/environ.*.json"))
    shutil.rmtree(installed.package / "__pycache__", ignore_errors=True)
    (installed.package / "__pycache__").write_text("no directory can be made here")
    assert installed.ask() == installed.ask() == (whole, 4)


def test_a_process_older_than_the_code_on_disk_keeps_nothing(installed):
    """An upgrade under a running server: its rules for reading the code are not the new ones, so
    what it derives from the new files must not become the new version's answer."""
    upgraded = """
import pathlib
from beeverforge import environ
path = pathlib.Path(environ.__file__)
path.write_text(path.read_text() + "\\n# the next version\\n")
environ.names_read()
"""
    installed.run(upgraded)
    assert not list(installed.package.glob("__pycache__/environ.*.json"))
    assert installed.ask()[1] == 4


@pytest.mark.parametrize("image", ["cli", "worker"])
def test_an_image_is_built_with_the_answer(image, installed, tmp_path):
    """A container starts from the image's files each time, so an answer its processes keep goes
    with it. The instruction is run here as the build runs it."""
    text = (dockerfiles.DOCKER / f"{image}.Dockerfile").read_text()
    (step,) = [args for name, args in dockerfiles.instruction_pairs(text)
               if name == "RUN" and "names_read" in args]
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "python").symlink_to(sys.executable)
    kept = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    subprocess.run(["sh", "-c", step], cwd=installed.root, check=True, capture_output=True,
                   env=kept | {"PATH": f"{tools}:{kept['PATH']}", "PYTHONPATH": str(tmp_path)})
    assert installed.ask()[1] == 0
    assert installed.record().stat().st_mode & 0o777 == 0o644, "built by root, read by anybody"


def test_a_call_can_precede_the_module_that_reads_its_key(installed):
    (installed.package / "caller.py").write_text(
        'from .reader import read_key\n'
        'KEY = "ACME_CALLER_KEY"\n'
        'read_key(KEY)\n'
        'read_key("ACME_LITERAL_KEY")\n'
        'print("ACME_NOT_READ")\n')
    installed.reader.write_text(
        'import os\n'
        'KEY = "ACME_OTHER_KEY"\n'
        'def read_key(key):\n'
        '    return os.getenv(key)\n')
    names, _ = installed.ask()
    assert {"ACME_CALLER_KEY", "ACME_LITERAL_KEY"} <= set(names)
    assert {"ACME_NOT_READ", "ACME_OTHER_KEY"}.isdisjoint(names)


def test_deriving_names_releases_earlier_trees_before_parsing_the_last_module(installed):
    # Count live trees instead of imposing a memory limit specific to one interpreter.
    live = installed.run("""
import ast, gc, weakref
from beeverforge import environ
parse = ast.parse
trees = weakref.WeakSet()
def observe(*args, **kwargs):
    tree = parse(*args, **kwargs)
    trees.add(tree)
    gc.collect()
    print(len(trees))
    return tree
ast.parse = observe
environ.names_read()
""")
    counts = [int(line) for line in live.splitlines()]
    assert len(counts) == 4 and counts[-1] < len(counts)
