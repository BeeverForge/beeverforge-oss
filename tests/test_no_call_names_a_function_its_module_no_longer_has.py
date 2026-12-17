"""No call names a function that the module it goes through no longer has.

THE BUG THIS HOLDS. A helper was taken out of one of the package's modules on one day. A call to
it, `module.helper(x)`, stayed in another module, inside a `try` whose `except Exception` logged
and went on. Python found out only when the line ran: `AttributeError`, caught, logged at a level
nobody reads, and the feature behind it did nothing for three days while every test that stubbed
the module stayed green. The tests did not fail because a stub has whatever name the test gives it.

A rule over the source finds it the day the helper goes, whatever the call sits in. For every name
bound to one of the package's own modules, every `alias.name` must be something that module has
(`tests/dangling_module_calls.py` says what that means, and what it leaves alone).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.dangling_module_calls import dangling_calls

ROOT = Path(__file__).resolve().parent.parent


def _write(base: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = base / "pkg" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return base


@pytest.mark.whole_tree
def test_no_call_names_a_function_its_module_no_longer_has():
    hits = dangling_calls(ROOT)
    assert not hits, (
        "a call goes through a module that no longer has that name; it raises AttributeError "
        "when the line runs, and a handler around it hides that:\n  " + "\n  ".join(hits))


def test_the_call_that_blocked_a_person_is_found(tmp_path):
    root = _write(tmp_path, {
        "__init__.py": "",
        "a.py": "def kept():\n    return 1\n",
        "b.py": ("from pkg import a\n\n\ndef run(session):\n    try:\n"
                 "        return a.gone(session)\n    except Exception:\n"
                 "        return None\n"),
    })
    assert dangling_calls(root, "pkg") == ["pkg/b.py:6 a.gone (pkg.a)"]


def test_the_other_import_forms_are_found(tmp_path):
    root = _write(tmp_path, {
        "__init__.py": "", "a.py": "kept = 1\n", "sub/__init__.py": "", "sub/c.py": "",
        "b.py": ("import pkg.a as x\nfrom pkg.sub import c as d\nfrom . import a\n\n\n"
                 "def run():\n    return x.one, d.two, a.three, x.kept\n"),
    })
    assert dangling_calls(root, "pkg") == [
        "pkg/b.py:7 a.three (pkg.a)", "pkg/b.py:7 d.two (pkg.sub.c)", "pkg/b.py:7 x.one (pkg.a)"]


def test_one_alias_imported_from_two_modules_in_two_functions_is_not_mixed_up(tmp_path):
    root = _write(tmp_path, {
        "__init__.py": "", "one.py": "def only_one():\n    return 1\n",
        "two.py": "def only_two():\n    return 2\n",
        "b.py": ("def first():\n    from pkg import one as m\n    return m.only_one()\n\n\n"
                 "def second():\n    from pkg import two as m\n    return m.only_two()\n"),
    })
    assert dangling_calls(root, "pkg") == []


def test_an_alias_bound_again_by_anything_else_is_not_followed(tmp_path):
    root = _write(tmp_path, {
        "__init__.py": "", "a.py": "",
        "b.py": ("from pkg import a\n\n\ndef assigned():\n    a = object()\n    return a.x\n\n\n"
                 "def argument(a):\n    return a.x\n\n\ndef looped(items):\n    for a in items:\n"
                 "        a.x\n\n\ndef managed(open_it):\n    with open_it() as a:\n        a.x\n\n\n"
                 "def caught():\n    try:\n        pass\n    except Exception as a:\n"
                 "        a.x\n\n\ndef comprehension(items):\n    return [a.x for a in items]\n"),
    })
    assert dangling_calls(root, "pkg") == []


def test_a_class_body_name_is_not_seen_from_its_methods(tmp_path):
    root = _write(tmp_path, {
        "__init__.py": "", "a.py": "kept = 1\n",
        "b.py": ("from pkg import a\n\n\nclass K:\n    a = object()\n\n    def m(self):\n"
                 "        return a.gone\n"),
    })
    assert dangling_calls(root, "pkg") == ["pkg/b.py:8 a.gone (pkg.a)"]


def test_a_module_that_answers_any_name_is_not_checked(tmp_path):
    root = _write(tmp_path, {
        "__init__.py": "",
        "a.py": "def __getattr__(name):\n    return name\n",
        "c.py": "from os.path import *\n",
        "b.py": "from pkg import a, c\n\n\ndef run():\n    return a.anything, c.anything\n",
    })
    assert dangling_calls(root, "pkg") == []


def test_a_name_patched_onto_a_module_or_asked_about_first_exists(tmp_path):
    root = _write(tmp_path, {
        "__init__.py": "", "a.py": "",
        "b.py": ("from pkg import a\n\na.patched = 1\n\n\ndef run():\n    if hasattr(a, 'maybe'):\n"
                 "        return a.maybe, a.patched\n    return getattr(a, 'other', None)\n"),
    })
    assert dangling_calls(root, "pkg") == []
