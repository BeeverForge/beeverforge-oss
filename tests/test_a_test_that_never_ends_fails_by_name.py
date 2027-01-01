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

#: The limit the probe's hung phases get.
LIMIT = 2

# The first two tests are the first each worker gets under xdist: their set-up must be an honest one,
# since it is still under the limit of the command line.
PROBE = textwrap.dedent('''
    import asyncio
    import time
    from pathlib import Path

    import pytest


    @pytest.fixture(scope="module", autouse=True)
    def small_limit(request):
        # from the next phase on. The first set-up also builds what the whole run shares, which takes
        # seconds on a busy machine
        request.config.option.test_limit = LIMIT


    def note(name, said):
        with Path(__file__).with_name(name).open("a") as notes:
            notes.write(said + "\\n")


    async def call_that_never_returns():
        time.sleep(30)  # holds the thread, so the failure is raised here and not in the event loop


    async def test_waits_for_ever():
        await asyncio.Event().wait()


    async def test_catches_its_failure_and_goes_on():
        try:
            await call_that_never_returns()
        except BaseException as caught:
            note("goes_on", f"{type(caught).__name__}: {caught}")
        note("goes_on", "went on")
        await asyncio.sleep(30)  # the alarm again is what ends this
        note("goes_on", "waited it out")


    async def test_catches_its_failure_and_returns():
        try:
            await call_that_never_returns()
        except BaseException as caught:
            note("returns", type(caught).__name__)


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


    # its call passes, so the tear-down has the whole limit to reach the line that waits
    async def test_is_never_let_go(never_let_go):
        pass


    def test_puts_a_clock_of_its_own_in_place(monkeypatch):
        monkeypatch.setattr(time, "monotonic", lambda: next(iter(())))


    async def test_ends():
        await asyncio.sleep(0)
''').replace("= LIMIT\n", f"= {LIMIT}\n")


def _run(folder: Path, source: str, *options: str, typed: str = "") -> subprocess.CompletedProcess:
    """A pytest run of `source` beside a copy of the conftest, in `folder`."""
    assert ROOT not in folder.resolve().parents, "the probe would be written inside the tree"
    (folder / "conftest.py").write_text(
        (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8"), encoding="utf-8")
    probe = folder / "test__never_ends_probe__.py"
    probe.write_text(source)
    return subprocess.run(
        # rooted beside the probe, or a file outside the tree has no name in its node ids
        [sys.executable, "-m", "pytest", str(probe), "-c", str(ROOT / "pyproject.toml"),
         f"--rootdir={folder}", *options, "-q", "-p", "no:randomly", "-p", "no:cacheprovider"],
        cwd=ROOT, env={k: v for k, v in os.environ.items() if k != "PYTHONBREAKPOINT"},
        input=typed, capture_output=True, text=True, timeout=300)


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadgroup")],
                         ids=["one process", "xdist"])
def test_a_test_that_never_ends_is_failed_by_name_and_the_others_still_run(tmp_path, workers):
    # room for the first set-up; the probe then lowers the limit to its own
    done = _run(tmp_path, PROBE, "--test-limit=60", *workers)
    probe = tmp_path / "test__never_ends_probe__.py"

    said = f"{done.stdout[-6000:]}{done.stderr[-1000:]}"
    summary = [line for line in done.stdout.splitlines() if line.startswith(("FAILED", "ERROR"))]
    for failed in ("test_waits_for_ever", "test_catches_its_failure_and_goes_on",
                   "test_catches_its_failure_and_returns", "test_is_never_set_up",
                   "test_hangs_again_on_its_way_out", "test_is_never_let_go"):
        assert any(f"{probe.name}::{failed}" in line for line in summary), said
    # the one that put its own clock in place ended whole, and so did the one after it
    assert "4 failed, 3 passed" in done.stdout, said
    assert not [line for line in summary
                if "test_puts_a_clock_of_its_own_in_place" in line or "::test_ends" in line], said
    # what follows a phase that was cut gets a tenth of the limit
    assert "test_hangs_again_on_its_way_out did not end: its tear-down" in done.stdout, said
    assert "(limit 0.2s, set by --test-limit)" in done.stdout, said
    assert f"{probe.name}::test_waits_for_ever did not end: its call was still running" \
           in done.stdout, said
    # the failure was raised inside the test's own `try`, and the alarm came again after it
    goes_on = (tmp_path / "goes_on").read_text()
    assert goes_on.startswith("Failed: "), goes_on
    assert "::test_catches_its_failure_and_goes_on did not end: its call" in goes_on, goes_on
    assert "went on" in goes_on and "waited it out" not in goes_on, goes_on
    assert (tmp_path / "returns").read_text() == "Failed\n"
    # where it waited, which the thread's own stack does not say for an async test
    assert f"{probe.name}:{PROBE.splitlines().index('    await asyncio.Event().wait()') + 1} " \
           "in test_waits_for_ever" in done.stdout, said
    # and inside an async generator: the fixture that hangs on its way out
    lines = PROBE.splitlines()
    waits = lines.index("    await asyncio.Event().wait()", lines.index("async def never_let_go():"))
    message = done.stdout.split("::test_is_never_let_go did not end: its tear-down")[1]
    assert f"{probe.name}:{waits + 1} in never_let_go" in \
           message.split("the main thread stood at:")[0], said


OFF = textwrap.dedent('''
    import signal


    def test_has_no_alarm_over_it():
        assert signal.getsignal(signal.SIGALRM) is signal.SIG_DFL
        assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)
''')


def test_a_limit_of_zero_takes_neither_the_signal_nor_the_timer(tmp_path):
    done = _run(tmp_path, OFF, "--test-limit=0")

    assert "1 passed" in done.stdout, f"{done.stdout[-3000:]}{done.stderr[-1000:]}"


BREAKPOINT = textwrap.dedent('''
    import signal


    def test_stops_at_a_breakpoint():
        assert signal.getitimer(signal.ITIMER_REAL)[0] > 0
        breakpoint()
        assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)
''')


def test_a_breakpoint_stops_the_clock_for_the_person_at_it(tmp_path):
    # the debugger reads what is typed from a pipe as well as from a terminal
    done = _run(tmp_path, BREAKPOINT, typed="c\n")

    assert "1 passed" in done.stdout, f"{done.stdout[-3000:]}{done.stderr[-1000:]}"
