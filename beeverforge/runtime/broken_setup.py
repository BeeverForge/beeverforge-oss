"""A project's setup that fails on its main line, kept so that it is told once as a stop of its own.

A card's change is not what breaks it: the same command fails on the main line without the card
(`orchestrator/after_main.py`). Every card that is read again meets it, and each would say so; it is
one stop of the project, with the command and its last lines, until a setup passes again.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

log = logging.getLogger("beeverforge.runtime")


def _path(project: str) -> Path:
    from beeverforge.namespace import _state_dir

    return _state_dir() / "broken-setup" / f"{quote(project, safe='')}.json"


def note(project: str, command: str, tail: str) -> bool:
    """The setup `command` fails on the main line. Kept as it is while it is the same command: the
    stop is told once, whoever meets it. True when it is new, which a deployment with no Tech Lead
    session to tell it says to its operators instead."""
    from beeverforge.runtime.failure_evidence import scrubbed
    from beeverforge.util.filelock import replace_atomically

    if not project:
        return False
    try:
        was = current(project)
        if was and was["command"] == command:
            return False
        replace_atomically(_path(project), json.dumps({
            "command": scrubbed(command), "tail": scrubbed(tail),
            "at": datetime.now(UTC).isoformat()}))
        return True
    except OSError as exc:
        log.warning("BEEVERFORGE_BROKEN_SETUP_NOT_KEPT %s (%s)", project, str(exc)[:160])
        return False


def clear(project: str) -> None:
    """A setup passed: nothing is broken any more."""
    if not project:
        return
    try:
        _path(project).unlink(missing_ok=True)
    except OSError as exc:
        log.warning("BEEVERFORGE_BROKEN_SETUP_NOT_CLEARED %s (%s)", project, str(exc)[:160])


def current(project: str) -> dict | None:
    try:
        return json.loads(_path(project).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def key_of(command: str) -> str:
    return hashlib.sha256(command.encode()).hexdigest()[:12]
