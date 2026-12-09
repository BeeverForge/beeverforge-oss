"""THE ANSWER AS IT IS WRITTEN, and ONE PLAIN LINE for what the role is doing meanwhile (#76586).

THE HARNESS NARRATES AND NOBODY LISTENED. A product turn's answer came back whole, minutes after the
question, with one status line in between that the ENGINE chose ("lendo o quadro"). The model's own
narration — the text it is writing, the file it has just opened — was read once, at the end, to find
the answer in it. `adapters/agent/live.py` is the listener that hears it as it happens; this is what
the product does with what it hears:

  `Pipe`      takes the text so far and the tools used, and tells two sinks: the PARTIAL — the text
              so far, whole, at most every `INTERVAL` seconds, the last one never lost — and the
              STAGE, which is `progress.stage(...)`: the same line the engine's own stages use, so
              the page draws one status line, not two.
  `stage_of`  turns a tool and its target into a stage NAME. A path is the harness's and a tool's
              name is the vendor's: neither is ever a word the person reads. What reaches them is
              `voice.stage_text(stage)` in their language, and a test holds that nothing of the
              path is in it.
  `clean`     what the person may be shown of the text: nothing from the first `[[` on. The role's
              markers (`[[PEDIDO]]`, `[[BUSCA: …]]`, `[[DECISAO: …]]`) are the platform's plumbing,
              stripped from the reply before anybody sees it; a partial is cut before the marker
              the model has not finished writing.

WHERE THE PARTIAL GOES. `partials(sink)` installs the turn's sink for the thread (the worker's,
`activities._Stages.partial`), and `listening` — which the role's one `_ask` opens around the
product's answer, and around nothing else: a judge or a draft has no reader — builds the pipe
and installs the listener. With no sink and no stop installed, nothing is listened to and the run is
what it always was. NOTHING HERE RAISES INTO THE TURN: a partial that could not be told costs the
partial, never the answer.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextvars import ContextVar

from beeverforge.adapters.agent import live as live_mod
from beeverforge.product import progress, stop

log = logging.getLogger("beeverforge.product.streaming")

#: How often the text so far is told, at most (the page asked for "about every 150 ms").
INTERVAL = 0.15

#: The one phase whose text a person reads as it is written: the role's answer to a message.
PHASE = "product_answer"

_SINK: ContextVar[Callable[[str], None] | None] = ContextVar("beeverforge_partial_sink",
                                                             default=None)


@contextlib.contextmanager
def partials(sink: Callable[[str], None] | None) -> Iterator[None]:
    """Every answer written inside this block is told to `sink`, as it is written."""
    token = _SINK.set(sink)
    try:
        yield
    finally:
        _SINK.reset(token)


def clean(text: str) -> str:
    """What of `text` a person may be shown while it is written: everything before the first
    marker, and before a marker's first bracket."""
    shown = str(text or "")
    cut = shown.find("[[")
    if cut >= 0:
        shown = shown[:cut]
    elif shown.endswith("["):
        shown = shown[:-1]
    return shown.rstrip()


def stage_of(tool: str, target: str) -> str:
    """The stage a tool call is — by WHAT IT OPENS, read off the file's own name: the facts pack
    keeps the requirements in `requirements.md`, the board in `board.md` and the cards' pull
    requests under `pulls/`; the corpus keeps requirements in a folder of that name. Anything else
    is the role looking through the documentation. The tool's own name is never read: `Read`,
    `Grep` and `Glob` open the same files."""
    del tool
    where = str(target or "").replace("\\", "/").lower()
    names = [p for p in where.split("/") if p]
    if any("requirement" in p for p in names):
        return "requirements"
    if any(p.startswith("board") or p in ("pulls", "cards") for p in names):
        return "board"
    return "looking"


class Pipe:
    """The text so far and the tools used, told to a partial sink and a stage sink."""

    def __init__(self, partial: Callable[[str], None], *,
                 say: Callable[[str], None] | None = None, clock=time.monotonic,
                 interval: float = INTERVAL) -> None:
        self._partial = partial
        # THE READER'S THREAD DOES NOT CARRY THE TURN'S CONTEXT: what the turn's thread holds — its
        # stage sink and its stop — is taken here, on construction, and used from any thread
        self._say = say or progress.bound()
        self._turn = stop.current()
        self._clock = clock
        self._interval = interval
        self._lock = threading.Lock()
        self._last_sent = float("-inf")
        self._told = ""
        self._pending = ""
        self._timer: threading.Timer | None = None
        self._stage = ""
        self._broken = False

    def tool(self, name: str, target: str) -> None:
        self._stage_is(stage_of(name, target))

    def text(self, so_far: str) -> None:
        shown = clean(so_far)
        if self._turn is not None:
            self._turn.shown_now(shown)
        if not shown:
            return
        self._stage_is("composing")
        with self._lock:
            self._pending = shown
            wait = self._interval - (self._clock() - self._last_sent)
            if wait <= 0:
                self._send_locked()
            elif self._timer is None:
                self._timer = threading.Timer(wait, self._trailing)
                self._timer.daemon = True
                self._timer.start()

    def flush(self) -> None:
        """The last text, now — a throttle never costs the end of what was written."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._send_locked()

    def _trailing(self) -> None:
        with self._lock:
            self._timer = None
            self._send_locked()

    def _send_locked(self) -> None:
        text, self._pending = self._pending, ""
        if not text or text == self._told or self._broken:
            return
        self._told = text
        self._last_sent = self._clock()
        try:
            self._partial(text)
        except Exception as exc:  # noqa: BLE001 — a partial that could not be told costs the partial
            self._broken = True
            log.warning("a partial answer could not be told (%s) — the answer goes on, whole",
                        str(exc)[:160])

    def _stage_is(self, name: str) -> None:
        if name == self._stage:
            return
        self._stage = name
        self._say(name)


@contextlib.contextmanager
def listening(phase: str) -> Iterator[None]:
    """Around the role's answer: listen to the run, when anybody wants its words or may end it."""
    sink, halt = _SINK.get(), stop.current()
    if phase != PHASE or (sink is None and halt is None):
        yield
        return
    pipe = Pipe(sink or (lambda _text: None))
    with live_mod.listening(live_mod.Live(text=pipe.text, tool=pipe.tool,
                                          stop=halt.box if halt is not None else None)):
        try:
            yield
        finally:
            pipe.flush()
