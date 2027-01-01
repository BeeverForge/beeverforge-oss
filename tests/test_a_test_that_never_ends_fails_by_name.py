"""A test that waits for ever fails by its name, and the rest of the run still finishes.

A hung test once held the integration run until CI cut the job: no test failed, none was named, and
the only thing left to do was to run it all again. `tests/conftest.py` now gives each phase of a test
`--test-limit` seconds. Hooks are applied by pytest and by nothing else, so the check is a pytest run:
a made-up test file beside a copy of the conftest, outside the tree, with the limit set small.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(not hasattr(signal, "SIGALRM"),
                                reason="the limit is kept with SIGALRM, which this platform lacks")

PROBE = textwrap.dedent('''
    import asyncio

    import pytest


    async def test_waits_for_ever():
        await asyncio.Event().wait()


    async def test_catches_its_failure_and_goes_on():
        try:
            await asyncio.Event().wait()
        except BaseException:
            pass


    @pytest.fixture
    async def never_ready():
        await asyncio.Event().wait()


    async def test_is_never_set_up(never_ready):
        pass


    @pytest.fixture
    async def never_let_go():
        yield
        await asyncio.Event().wait()


    async def test_hangs_again_on_its_way_out(never_let_go):
        await asyncio.Event().wait()


    def test_puts_a_clock_of_its_own_in_place(monkeypatch):
        import time

        monkeypatch.setattr(time, "monotonic", lambda: next(iter(())))


    async def test_ends():
        await asyncio.sleep(0)
''')


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadgroup")],
                         ids=["one process", "xdist"])
def test_a_test_that_never_ends_is_failed_by_name_and_the_others_still_run(tmp_path, workers):
    assert ROOT not in tmp_path.resolve().parents, "the probe would be written inside the tree"
    (tmp_path / "conftest.py").write_text(
        (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8"), encoding="utf-8")
    probe = tmp_path / "test__never_ends_probe__.py"
    probe.write_text(PROBE)

    done = subprocess.run(
        # rooted beside the probe, or a file outside the tree has no name in its node ids
        [sys.executable, "-m", "pytest", str(probe), "-c", str(ROOT / "pyproject.toml"),
         f"--rootdir={tmp_path}",
         "--test-limit=2", *workers, "-q", "-p", "no:randomly", "-p", "no:cacheprovider"],
        cwd=ROOT, env=dict(os.environ), capture_output=True, text=True, timeout=120)

    said = f"{done.stdout[-6000:]}{done.stderr[-1000:]}"
    summary = [line for line in done.stdout.splitlines() if line.startswith(("FAILED", "ERROR"))]
    for failed in ("test_waits_for_ever", "test_catches_its_failure_and_goes_on",
                   "test_is_never_set_up", "test_hangs_again_on_its_way_out"):
        assert any(f"{probe.name}::{failed}" in line for line in summary), said
    # the one that put its own clock in place ended whole, and so did the one after it
    assert "3 failed, 2 passed" in done.stdout, said
    assert not [line for line in summary
                if "test_puts_a_clock_of_its_own_in_place" in line or "::test_ends" in line], said
    # what follows a phase that was cut gets a tenth of the limit
    assert "test_hangs_again_on_its_way_out did not end: its tear-down" in done.stdout, said
    assert "(limit 0.2s, set by --test-limit)" in done.stdout, said
    assert f"{probe.name}::test_waits_for_ever did not end: its call was still running" \
           in done.stdout, said
    # where it waited, which the thread's own stack does not say for an async test
    assert f"{probe.name}:{PROBE.splitlines().index('    await asyncio.Event().wait()') + 1} " \
           "in test_waits_for_ever" in done.stdout, said
