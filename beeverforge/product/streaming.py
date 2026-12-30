"""THE ANSWER AS IT IS WRITTEN, and ONE PLAIN LINE for what the role is doing meanwhile (#1030).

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
`activities._Stages.partial`), and `listening`, which the role's one `_ask` opens around EVERY
model call of the turn, builds the pipe and installs the listener around the product's answer
and around nothing else: a judge or a summary has no reader. A CALL MADE WHILE THE ANSWER IS
BEING WRITTEN (a tool of the role's that has a document read) runs inside the answer's listener,
so every such call is made inside `lent`, which takes the listener away for its block. THE STOP
IS LENT TO EVERY CALL (`lent`): a person who presses Stop while the turn judges, sums up or
breaks a requirement down ends that harness too, where it used to run to its end or its timeout.
`engine.turn` lends it for the whole turn, so a call that does not pass `_ask` (the summary's
`cards.in_a_room`) is killed the same. With no sink and no stop installed, nothing is
listened to and the run is what it always was. NOTHING HERE RAISES INTO THE TURN: a partial that
could not be told costs the partial, never the answer.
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
#: Whether the answer written inside this block is the person's to see as it is written.
_HEARD: ContextVar[bool] = ContextVar("beeverforge_answer_heard", default=True)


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


#: What a session is doing while it uses a tool of the factory's, by the stages a person already
#: reads (`progress.STAGES`). One that is not here is the role looking.
_STAGE_OF_A_TOOL = {
    "overview": "board", "read_card": "board", "read_requirement": "requirements",
    "propose_requirement": "drafting", "record_requirement": "writing", "write_cards": "writing",
    "record_decision": "writing", "change_card": "writing", "start_work": "writing",
    "hand_to_the_tech_lead": "writing", "prepare_the_work": "writing",
    "close_card": "writing", "add_document": "writing", "remember": "writing",
    "look": "board", "requirement": "drafting", "take_out": "writing", "card": "writing",
    "hand_over": "writing", "questions": "writing", "keep": "writing",
}


def stage_of(tool: str, target: str) -> str:
    """The stage a tool call is — by WHAT IT OPENS, read off the file's own name: the facts pack
    keeps the requirements in `requirements.md`, the board in `board.md` and the cards' pull
    requests under `pulls/`; the corpus keeps requirements in a folder of that name. Anything else
    is the role looking through the documentation. A harness's own tool is never read by its name
    (`Read`, `Grep` and `Glob` open the same files); one of the factory's is nothing but its
    name."""
    if tool.startswith("mcp__"):        # one of the factory's own, in a session (ADR-0061)
        return _STAGE_OF_A_TOOL.get(tool.rsplit("__", 1)[-1], "looking")
    where = str(target or "").replace("\\", "/").lower()
    names = [p for p in where.split("/") if p]
    # THE PRODUCT'S OWN FILES, by exact names, and every one of them a markdown file:
    # `requirements.txt` is a list of packages, and `src/shop/cards/` or `src/gh/pulls/` folders
    # of the code, and none of them is the product's
    if not where.endswith(".md"):
        return "looking"
    if any(p in ("requirements", "requirements.md") for p in names):
        return "requirements"
    if any(p in ("board.md", "pulls", "cards") for p in names):
        return "board"
    return "looking"


class Pipe:
    """The text so far and the tools used, told to a partial sink and a stage sink."""

    def __init__(self, partial: Callable[[str], None], *,
                 say: Callable[[str], None] | None = None, clock=time.monotonic,
                 interval: float = INTERVAL, gate: Callable[[str], str] | None = None) -> None:
        self._partial = partial
        self._gate = gate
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
        if self._gate is not None:
            try:
                shown = self._gate(shown)
            except Exception as exc:  # noqa: BLE001 — a gate that cannot say shows nothing more
                log.warning("BEEVERFORGE_PRIVATE_GUARD_GATE_FAILED (%s) - nothing more of this "
                            "answer is shown while it is written", str(exc)[:160])
                return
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
def unheard() -> Iterator[None]:
    """EVERY ANSWER WRITTEN INSIDE THIS BLOCK REACHES NOBODY UNTIL IT IS DONE: no partial, and
    nothing of it kept as what the person was shown. For an answer that is checked before it may
    be sent (`engine._guarded`, private material in play: a reply that fails is never sent), and
    for a product answer that is not the person's at all (`engine.consult`). The stop is still
    lent."""
    token = _HEARD.set(False)
    try:
        yield
    finally:
        _HEARD.reset(token)


@contextlib.contextmanager
def lent() -> Iterator[None]:
    """A MODEL CALL NOBODY READS: nothing it writes and no tool it opens is told to anyone, and
    the turn's stop is lent to it. For every call that is not the role's answer, whoever makes it:
    the role's one `_ask`, the card's draft and its judge in a room of their own
    (`cards.in_a_room`), a document read while the role files it (`adapters/extract/model.py`),
    and a caller written tomorrow. `engine.turn` holds it for the whole turn.

    THE LISTENER IS REPLACED, NEVER ONLY LEFT OUT: a call made by a tool of the role's runs while
    the answer's listener is installed, and would be heard as the answer."""
    halt = stop.current()
    with live_mod.listening(live_mod.Live(stop=halt.box) if halt is not None else None):
        yield


@contextlib.contextmanager
def listening(phase: str) -> Iterator[None]:
    """Around one model call of the turn: the turn's stop is lent to the run whatever the call is,
    and the run is listened to when it writes the role's answer and somebody wants its words."""
    sink, halt = _SINK.get(), stop.current()
    if phase != PHASE or not _HEARD.get() or (sink is None and halt is None):
        # A DRAFT, A COMPARISON, A SURVEY: nobody reads its words, and a person's Stop ends it
        # all the same
        with lent():
            yield
        return
    pipe = Pipe(sink or (lambda _text: None))
    with live_mod.listening(live_mod.Live(text=pipe.text, tool=pipe.tool,
                                          stop=halt.box if halt is not None else None)):
        try:
            yield
        finally:
            pipe.flush()
