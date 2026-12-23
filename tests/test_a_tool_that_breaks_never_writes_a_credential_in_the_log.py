"""A tool that breaks says so in the log, and the log never holds a credential (the walls around a
session).

A git command that ran past its time raised `subprocess.TimeoutExpired`, whose message quotes the
whole command: the address of the repository, with the forge's token in it. `Hands.call` logged
that message and the traceback it came with. What the model reads and the record of calls were
scrubbed; the log was not.
"""

from __future__ import annotations

import logging
import subprocess
from types import SimpleNamespace

from beeverforge.roles.desk import Desk
from beeverforge.roles.hands import Hands
from beeverforge.roles.tool import Done, Tool, arguments

TOKEN = "ghp_0123456789abcdefghijklmnopqrstuvwxyz"


def _breaking(tmp_path) -> tuple[Hands, Tool]:
    def push(desk: Desk) -> Done:
        raise subprocess.TimeoutExpired(
            ["git", "push", f"https://x-access-token:{TOKEN}@github.com/acme/app.git", "HEAD"], 600)

    tool = Tool("push", "", arguments(), push, writes=True)
    desk = Desk(SimpleNamespace(name="acme"), person="ana", conversation="room", turn="m1",
                home=tmp_path / "room", shelf=tmp_path / "shelf")
    return Hands((tool,), desk), tool


def test_the_log_of_a_tool_that_timed_out_holds_no_token(tmp_path, caplog):
    hands, tool = _breaking(tmp_path)
    with caplog.at_level(logging.WARNING):
        text, refused = hands.call(tool, {})

    assert refused and "BEEVERFORGE_ROLE_TOOL_BROKE" in caplog.text and "push" in caplog.text
    assert TOKEN not in caplog.text and all(TOKEN not in str(r.exc_info) for r in caplog.records)
    assert TOKEN not in text
    assert "TimeoutExpired" in caplog.text, "what broke is still said"
