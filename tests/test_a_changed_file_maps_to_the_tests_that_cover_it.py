"""#1125, #1124 — which test files cover a changed file of a Python project.

One map, for the tests an agent runs on the files it changed and for the check of a repair. It may
choose too much; what it must never do is place a file it cannot: `None` means there is no answer,
and the plugin refuses the run rather than running the whole suite. The trees here are real files
on disk.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.orchestrator.scoped_tests import files_named, select

PACKAGE = {
    "shop/__init__.py": "", "shop/pricing.py": "", "shop/stock.py": "", "shop/alone.py": "",
    "shop/api/__init__.py": "", "shop/api/routes.py": "",
    "tests/conftest.py": "", "tests/helpers.py": "",
}


def _tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in {**PACKAGE, **files}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


@pytest.mark.parametrize("how", [
    "import shop.pricing", "from shop import pricing", "from shop.pricing import total",
    "from shop import (\n    stock,\n    pricing as p,\n)",
    "def test_it():\n    from shop.pricing import total",
    "def test_it(monkeypatch):\n    monkeypatch.setattr('shop.pricing.total', 1)"])
def test_a_test_that_imports_the_file_covers_it(tmp_path, how):
    root = _tree(tmp_path, {"tests/test_a.py": how, "tests/test_b.py": "from shop import stock"})

    assert select(root, ["shop/pricing.py"]) == ["tests/test_a.py"]


def test_a_test_inside_the_package_covers_what_it_imports_by_a_relative_name(tmp_path):
    root = _tree(tmp_path, {"shop/api/test_x.py": "from ..pricing import total\nfrom . import routes"})

    assert select(root, ["shop/pricing.py"]) == ["shop/api/test_x.py"]
    assert select(root, ["shop/api/routes.py"]) == ["shop/api/test_x.py"]


@pytest.mark.parametrize("name", ["test_pricing.py", "pricing_test.py", "test_shop_pricing.py"])
def test_a_test_named_for_the_file_covers_it(tmp_path, name):
    root = _tree(tmp_path, {f"tests/{name}": "", "tests/test_price.py": ""})

    assert select(root, ["shop/pricing.py"]) == [f"tests/{name}"]


def test_a_changed_test_covers_itself_and_one_that_is_gone_covers_nothing(tmp_path):
    root = _tree(tmp_path, {"tests/test_a.py": ""})

    assert select(root, ["tests/test_a.py"]) == ["tests/test_a.py"]
    assert select(root, ["tests/test_a.py", "tests/test_gone.py"]) == ["tests/test_a.py"]
    assert select(root, ["tests/test_gone.py"]) is None, "nothing left to run is not a check"


def test_a_helper_of_the_tests_is_covered_by_the_tests_that_import_it(tmp_path):
    root = _tree(tmp_path, {"tests/test_a.py": "from helpers import x", "tests/test_b.py": ""})

    assert select(root, ["tests/helpers.py"]) == ["tests/test_a.py"]


def test_a_package_is_covered_by_whatever_imports_anything_in_it(tmp_path):
    root = _tree(tmp_path, {"tests/test_a.py": "from shop.api import routes",
                            "tests/test_b.py": "import shop.stock",
                            "tests/test_c.py": "import shoplifter"})

    assert select(root, ["shop/__init__.py"]) == ["tests/test_a.py", "tests/test_b.py"]
    assert select(root, ["shop/api/__init__.py"]) == ["tests/test_a.py"]


def test_the_changed_files_are_covered_together_each_test_once(tmp_path):
    root = _tree(tmp_path, {"tests/test_b.py": "from shop import stock, pricing",
                            "tests/test_a.py": "from shop import stock"})

    assert select(root, ["shop/stock.py", "shop/pricing.py"]) == [
        "tests/test_a.py", "tests/test_b.py"]


@pytest.mark.parametrize("cannot_place", [
    "shop/alone.py", "README.md", "pyproject.toml", "tests/conftest.py", "conftest.py",
    "shop/data.json", "gone/module.py"])
def test_a_file_the_map_cannot_place_leaves_no_answer(tmp_path, cannot_place):
    """Even beside one it can: no answer, so the plugin refuses the run."""
    root = _tree(tmp_path, {"tests/test_a.py": "from shop import pricing\nimport conftest"})

    assert select(root, ["shop/pricing.py", cannot_place]) is None


def test_a_module_outside_any_package_is_found_by_the_end_of_its_path(tmp_path):
    """`src/` without an `__init__.py`: what the interpreter's path is cannot be seen from here."""
    root = _tree(tmp_path, {"src/billing/tax.py": "", "src/json.py": "",
                            "tests/test_a.py": "from billing.tax import rate",
                            "tests/test_b.py": "import json"})

    assert select(root, ["src/billing/tax.py"]) == ["tests/test_a.py"]
    assert select(root, ["src/json.py"]) is None, "`import json` is the standard library's"


def test_a_test_that_does_not_parse_is_run_for_what_it_names(tmp_path):
    """What it imports cannot be told, and running it is what shows the error."""
    root = _tree(tmp_path, {"tests/test_a.py": "from shop import pricing\ndef broken(:\n",
                            "tests/test_b.py": "def broken(:\n"})

    assert select(root, ["shop/pricing.py"]) == ["tests/test_a.py"]


def test_a_test_file_that_is_not_a_plain_file_is_never_read_and_so_covers_all(tmp_path):
    """The tree is the agent's: a test file that is a link can lead to a device, or out of the
    tree, and one can be of any length. Not read, what it imports is unknown, and it is run."""
    root = _tree(tmp_path / "tree", {"tests/test_a.py": "x = 1",
                                     "tests/test_long.py": "x = 1\n" + "#" * 2_000_000})
    (tmp_path / "outside.py").write_text("x = 1")
    (root / "tests/test_link.py").symlink_to(tmp_path / "outside.py")

    chosen = select(root, ["shop/pricing.py"])

    assert chosen == ["tests/test_link.py", "tests/test_long.py"]


def test_only_the_projects_own_folders_are_read(tmp_path):
    theirs = {f"{folder}/test_a.py": "import shop.pricing" for folder in (
        ".git/x", "node_modules/y", "env/lib", "lib/site-packages/z")}
    root = _tree(tmp_path, {**theirs, "env/pyvenv.cfg": ""})

    assert select(root, ["shop/pricing.py"]) is None


def test_the_map_docstring_says_a_file_it_cannot_place_refuses_the_run():
    """The docstring said an unplaceable file left the caller running everything; the plugin refuses."""
    from beeverforge.orchestrator import scoped_tests

    said = scoped_tests.__doc__ or ""
    assert "caller runs everything" not in said
    assert "refuses the run with `no test file is known to\ncover" in said


@pytest.mark.parametrize("name, files", [
    ("shop/pricing.py", ["shop/pricing.py"]), ("./shop/pricing.py", ["shop/pricing.py"]),
    ("shop.pricing", ["shop/pricing.py"]), ("pricing", ["shop/pricing.py"]),
    ("shop.api", ["shop/api/__init__.py"]), ("README.md", []), ("shop.nothing", []),
    ("../shop/pricing.py", []), ("not a name", [])])
def test_a_file_or_a_module_is_named_either_way(tmp_path, name, files):
    assert files_named(_tree(tmp_path, {}), name) == files
