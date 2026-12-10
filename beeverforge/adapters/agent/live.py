"""A RUN'S OWN NARRATION, HANDED ON WHILE IT RUNS — the listener a caller installs around an agent
call, and the one reader of a harness's lines that feeds it.

Every harness narrates itself as JSON lines the whole time it runs (`stream.py`), and the adapters
read that narration once, at the end, to build a result. A caller that shows a PERSON the answer
as it is written — the product role's chat — needs it while the process still runs: the text so
far, and which tool the model has just reached for.

THE LISTENER IS A CONTEXT VARIABLE, NOT A PARAMETER. Eleven roles reach an agent through the same
`ask`, and none but the product's answer wants a listener; threading one through every signature
on the way would change twenty of them for one. Whoever installs it (`listening`) is on the
thread that makes the call, and the adapter reads it there (`current`) — and with none installed
the run is the run it always was: the same command, the same bytes, the same result.

WHAT THE LISTENER IS TOLD IS NEUTRAL: `text(so_far)` — the whole of the message being written, not
a fragment, so a call lost is made up for by the next — and `tool(name, target)`. It is never told
what to DO with either; turning a tool into a sentence for a person is the caller's
(`product/streaming.py`), because a path is the harness's and the person must never read one.
`stop` is the box's stop (`adapters/sandbox/stopping.py`) the caller will use to END the run: the
adapter hands it to the box, which starts the command in a group it can kill whole.

A LISTENER NEVER COSTS THE RUN. One that raises is logged once and ignored from then on.
"""

from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass

log = logging.getLogger("beeverforge.adapters.agent.live")


@dataclass
class Live:
    """What a caller wants to hear of a run while it runs, and how it will end it."""

    text: Callable[[str], None] | None = None
    tool: Callable[[str, str], None] | None = None
    #: a `sandbox.stopping.Stop`, which the box adopts the run's command into
    stop: object | None = None


_LIVE: ContextVar[Live | None] = ContextVar("beeverforge_agent_live", default=None)


@contextlib.contextmanager
def listening(live: Live | None) -> Iterator[None]:
    """Every agent call made inside this block is listened to, and none after it."""
    token = _LIVE.set(live)
    try:
        yield
    finally:
        _LIVE.reset(token)


def current() -> Live | None:
    return _LIVE.get()


#: the keys a tool's argument is read from — `stream._target_of`'s, which is the journal's
_TARGETS = ("file_path", "filePath", "path", "command", "pattern", "query")


class Reader:
    """The lines of one claude-code run, one at a time, told to a `Live`.

    `--include-partial-messages` makes the CLI write a `stream_event` for every token; this reads
    those into the text of the message being written (a new message — `message_start` — begins a
    new text) and takes the whole assistant message as the truth when it arrives, because a delta
    can be lost to a truncated line and the message cannot. A tool the model reaches for arrives
    in its assistant message, with its input.

    NEVER RAISES: a line that is not JSON is prose, a listener that raises is logged once."""

    def __init__(self, live: Live) -> None:
        self._live = live
        self._text = ""
        self._complained = False

    def feed(self, line: str) -> None:
        line = (line or "").strip()
        if not line.startswith("{"):
            return
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        if kind == "stream_event":
            self._stream(event.get("event"))
        elif kind == "assistant":
            self._message(event.get("message"))

    def _stream(self, inner) -> None:
        if not isinstance(inner, dict):
            return
        what = inner.get("type")
        if what == "message_start":
            self._text = ""
        elif what == "content_block_delta":
            delta = inner.get("delta")
            if isinstance(delta, dict) and delta.get("type") == "text_delta":
                self._text += str(delta.get("text") or "")
                self._tell_text()

    def _message(self, message) -> None:
        content = message.get("content") if isinstance(message, dict) else None
        whole = ""
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                whole += str(block.get("text") or "")
            elif block.get("type") == "tool_use":
                self._tell_tool(str(block.get("name") or "tool"), _target(block.get("input")))
        if whole and whole != self._text:
            self._text = whole
            self._tell_text()

    def _tell_text(self) -> None:
        self._call(self._live.text, self._text)

    def _tell_tool(self, name: str, target: str) -> None:
        self._call(self._live.tool, name, target)

    def _call(self, fn, *args) -> None:
        if fn is None:
            return
        try:
            fn(*args)
        except Exception as exc:  # noqa: BLE001 — a listener must never end the run it listens to
            if not self._complained:
                self._complained = True
                log.warning("the listener of a run raised (%s) — the run goes on, and nothing "
                            "more is told to it", str(exc)[:160])
                self._live = Live(stop=self._live.stop)


def _target(inp) -> str:
    if not isinstance(inp, dict):
        return ""
    for key in _TARGETS:
        value = inp.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    return ""


def without_partials(out: str) -> str:
    """The run's output without its `stream_event` lines — what the run keeps. They are one line a
    token, they carry nothing the whole assistant message does not, and a result read from them
    would be the result of a different command than the one every other run is."""
    return "\n".join(line for line in (out or "").splitlines()
                     if '"type":"stream_event"' not in line
                     and '"type": "stream_event"' not in line)
