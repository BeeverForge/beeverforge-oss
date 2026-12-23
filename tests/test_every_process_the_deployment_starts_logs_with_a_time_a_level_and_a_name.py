# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import sys
import threading
import warnings

from beeverforge.observability import logs

LINE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z (DEBUG|INFO|WARNING|ERROR|CRITICAL) "
                  r"[\w.]+: .+$")


REJECTED = "knowledge: push to main rejected — re-basing on the new tip and trying once more"


UNLISTED = "floor: could not list the jobs (the engine did not answer the job list within 3s)"


ACCESS = '127.0.0.1:64387 - "POST /api/act/merge HTTP/1.1" 404'


@contextlib.contextmanager
def _a_fresh_process():
    """The root logger as a process starts with it: no handler, WARNING; put back on the way out.

    INSIDE THE TEST, NOT IN A FIXTURE: pytest hangs its own capture handler on the root logger at
    the start of each phase, so one emptied during setup is no longer empty when the test runs.

    PYTHON'S OWN HOOKS ARE PUT BACK TOO: with JSON lines `configure` hands the warnings, the
    exception nobody caught and the unraisable one to the log (#681), and a case must not leave
    the next one's warnings and threads reporting to a handler that is gone."""
    root = logging.getLogger()
    kept = (root.handlers[:], root.level,
            {name: logging.getLogger(name).level for name in (*logs.OURS, "temporalio")})
    hooks = (sys.excepthook, threading.excepthook, sys.unraisablehook, warnings.showwarning)
    root.handlers.clear()
    root.setLevel(logging.WARNING)
    for name in kept[2]:
        logging.getLogger(name).setLevel(logging.NOTSET)
    try:
        yield
    finally:
        logging.captureWarnings(False)
        sys.excepthook, threading.excepthook, sys.unraisablehook, warnings.showwarning = hooks
        root.handlers[:] = kept[0]
        root.setLevel(kept[1])
        for name, level in kept[2].items():
            logging.getLogger(name).setLevel(level)


def _the_lines_a_process_writes():
    logging.getLogger("beeverforge.knowledge.pipeline").info(REJECTED)
    logging.getLogger("beeverforge.panel").warning(UNLISTED)
    logging.getLogger("temporalio.worker").info("a library's chatter")


def _drive_worker(monkeypatch):
    from beeverforge.runtime.temporal import worker

    async def _up():
        _the_lines_a_process_writes()

    monkeypatch.setattr(worker, "main", _up)
    asyncio.run(worker.born())
    return {}


def _drive_panel(monkeypatch):
    import uvicorn

    from beeverforge import cli

    ran: dict = {}

    def _serve(app, **kwargs):
        ran.update(kwargs)
        logging.getLogger("uvicorn.access").info(ACCESS)
        _the_lines_a_process_writes()

    monkeypatch.setattr(uvicorn, "run", _serve)
    monkeypatch.setattr("beeverforge.namespace.announce_build", lambda *_a, **_k: None)
    cli.serve(host="127.0.0.1", port=8787)
    return ran


DRIVEN = {"worker": _drive_worker, "panel": _drive_panel}
