"""A test that leaves the metrics store in the checkout fails, by name; the store is ignored by git."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from tests.the_checkout_stays_clean import STORE
from tests.the_runners_trust import CHECKOUT_ROOT


def _run(tmp_path: Path, body: str) -> subprocess.CompletedProcess:
    (tmp_path / "conftest.py").write_text(
        "from pathlib import Path\n"
        "from tests.the_checkout_stays_clean import the_guard_for\n"
        "_guard = the_guard_for(Path(__file__).parent)\n")
    (tmp_path / "test_leaves.py").write_text(body)
    env = {**os.environ, "PYTHONPATH": str(CHECKOUT_ROOT), "PYTEST_PLUGINS": ""}
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist",
         "--rootdir", str(tmp_path), str(tmp_path / "test_leaves.py")],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)


def test_a_test_that_leaves_the_store_in_the_checkout_fails_by_name(tmp_path):
    out = _run(tmp_path, f"def test_the_leaver():\n    open({STORE!r}, 'w').close()\n"
                         "def test_the_clean_one():\n    pass\n")

    assert out.returncode != 0
    assert "test_leaves.py::test_the_leaver left " + STORE in out.stdout
    assert "1 error" in out.stdout


def test_a_test_that_leaves_nothing_passes(tmp_path):
    assert _run(tmp_path, "def test_clean():\n    pass\n").returncode == 0


def test_the_default_store_name_is_ignored_by_git():
    out = subprocess.run(["git", "check-ignore", "-q", STORE], cwd=CHECKOUT_ROOT)

    assert out.returncode == 0
