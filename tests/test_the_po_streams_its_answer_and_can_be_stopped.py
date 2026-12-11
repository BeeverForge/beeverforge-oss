"""The product role's answer appears while it is written, and the person can stop it (#1030,
#1016).

WHAT THE PERSON WAS GIVEN BEFORE. The role's answer arrived whole, minutes after the question, with
one line of presence ("reading the board") in between. The harness narrates itself the whole time —
`--output-format stream-json` — and nobody held the other end for a product turn; and a person who
saw the answer going the wrong way had no way to end it: the turn ran to its end, spent what it
spent, and staged what it staged.

WHAT IS PROVEN HERE, WITH A FAKE HARNESS THAT IS A REAL PROCESS writing real stream-json lines, run
by the real adapter on the real worktree box:

  · the text leaves the harness while it still runs: the first words reach the listener long before
    the process ends, and the text so far only grows;
  · a run nobody listens to is the run it always was — no flag, same result;
  · the tools it uses are told with their targets to the product layer, which turns them into ONE
    plain sentence in the person's language and never lets a path or a tool name through;
  · the partials are throttled (about every 150 ms), the last text is never lost, and a marker the
    model writes is never shown;
  · STOP ends the harness process, whatever the role was doing — reading, writing, or having just
    written a request marker — and nothing the turn had not recorded is recorded or staged: what
    was shown is recorded as stopped, with the platform's own line, and the cost so far is metered;
  · a stop that arrives after the model finished, with its marker in hand, still stages nothing.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent import live as live_mod
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product import engine, stop, streaming, voice
from beeverforge.product.engine import Message
from beeverforge.product.role import ProductAnswer, ProductRole, read_answer

LANG = "pt-BR"


def _project(language: str = LANG) -> Project:
    return Project(name="books", repo_path="/work/books", language=language,
                   product=ProductConfig(docs_repo="acme/books-docs", admins=["U0ADMIN"],
                                         agent_name="Nina"))


# ── the fake harness: a real process, writing stream-json while it works ────────────────────────

def _delta(text: str) -> dict:
    return {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
                                              "delta": {"type": "text_delta", "text": text}}}


def _message_start() -> dict:
    return {"type": "stream_event", "event": {"type": "message_start", "message": {}}}


def _tool(name: str, **inp) -> dict:
    return {"type": "assistant", "message": {"id": f"m-{name}", "content": [
        {"type": "tool_use", "name": name, "input": inp}]}}


def _assistant(text: str) -> dict:
    return {"type": "assistant", "message": {"id": "m-text", "content": [
        {"type": "text", "text": text}],
        "usage": {"input_tokens": 120, "output_tokens": 30}}}


def _result(text: str) -> dict:
    return {"type": "result", "subtype": "success", "is_error": False, "result": text,
            "total_cost_usd": 0.01, "num_turns": 1,
            "usage": {"input_tokens": 120, "output_tokens": 30}}


def _harness(tmp_path: Path, script: list[tuple[float, dict]], *, then_sleep: float = 0.0,
             pidfile: Path | None = None) -> str:
    """An executable that ignores its arguments and writes `script` — `(seconds to wait, event)` —
    flushing each line, then (optionally) hangs for `then_sleep` seconds as a model that is still
    thinking would."""
    path = tmp_path / "fake-claude"
    path.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, time\n"
        f"PID = {str(pidfile)!r}\n"
        "if PID:\n    open(PID, 'w').write(str(os.getpid()))\n"
        f"SCRIPT = json.loads({json.dumps(json.dumps(script))})\n"
        "sys.stdin.read() if not sys.stdin.isatty() else None\n"
        "for wait, event in SCRIPT:\n"
        "    time.sleep(wait)\n"
        "    print(json.dumps(event), flush=True)\n"
        f"time.sleep({then_sleep})\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


class _Box(WorktreeSandbox):
    """The real worktree box, with the harness it is told about instead of the one on the PATH."""

    def __init__(self, root: Path, harness: str) -> None:
        super().__init__(root=root)
        self._fake = harness

    def harness_path(self, name: str) -> str:
        return self._fake


def _ask(tmp_path: Path, harness: str, *, listener=None, phase: str = "product_answer"):
    box = _Box(tmp_path, harness)
    ws = Workspace(path=tmp_path, branch="main", base_branch="main")
    adapter = ClaudeCodeAdapter()
    if listener is None:
        return adapter.ask(sandbox=box, workspace=ws, prompt="pergunta", phase=phase), adapter
    with live_mod.listening(listener):
        return adapter.ask(sandbox=box, workspace=ws, prompt="pergunta", phase=phase), adapter


# ── the text leaves the harness while it runs ───────────────────────────────────────────────────

def test_the_first_words_reach_the_listener_while_the_harness_is_still_running(tmp_path):
    """Four deltas a fifth of a second apart, then the whole message and the result. The first text
    reaches the listener before the process has written even half of them — and what it hears only
    ever grows, ending on the words the final answer has."""
    script = [(0.0, _message_start()), (0.3, _delta("Olá")), (0.3, _delta(", tudo")),
              (0.3, _delta(" bem")), (0.3, _delta("?")), (0.0, _assistant("Olá, tudo bem?")),
              (0.0, _result("Olá, tudo bem?"))]
    heard: list[tuple[float, str]] = []
    started = time.monotonic()
    res, _ = _ask(tmp_path, _harness(tmp_path, script),
                  listener=live_mod.Live(text=lambda t: heard.append((time.monotonic() - started,
                                                                      t))))
    total = time.monotonic() - started
    assert res.ok, res.summary
    assert heard and heard[0][1].startswith("Olá"), heard
    assert heard[0][0] < total - 0.6, f"the first words came at {heard[0][0]:.2f}s of {total:.2f}s"
    texts = [t for _, t in heard]
    assert all(b.startswith(a) for a, b in zip(texts, texts[1:], strict=False)), texts
    assert texts[-1] == "Olá, tudo bem?"


def test_a_run_nobody_listens_to_is_the_run_it_always_was(tmp_path):
    """No listener, no flag: the command the box runs is the one it ran before, and the result is
    the same — and with a listener the flag that asks for partial messages is there."""
    adapter = ClaudeCodeAdapter()
    plain = adapter._cli("p", harness="claude", tools=["Read"], model=None, phase="product_answer")
    assert "--include-partial-messages" not in plain
    streamed = adapter._cli("p", harness="claude", tools=["Read"], model=None,
                            phase="product_answer", partial=True)
    assert "--include-partial-messages" in streamed
    script = [(0.0, _assistant("pronto")), (0.0, _result("pronto"))]
    res, _ = _ask(tmp_path, _harness(tmp_path, script))
    assert res.ok and "pronto" in res.summary


def test_the_partial_messages_do_not_pile_up_in_what_the_run_keeps(tmp_path):
    """Every token is a line while it streams. The run's raw output — kept on the answer, written
    to the transcript — is the run's, not the stream's: it holds the events a run always had."""
    script = [(0.0, _delta("a")), (0.0, _delta("b")), (0.0, _assistant("ab")),
              (0.0, _result("ab"))]
    res, _ = _ask(tmp_path, _harness(tmp_path, script), listener=live_mod.Live(text=lambda _t: None))
    assert "stream_event" not in res.raw_output
    assert '"type": "result"' in res.raw_output or '"type":"result"' in res.raw_output


def test_the_tools_a_run_uses_are_told_with_their_targets(tmp_path):
    script = [(0.0, _tool("Read", file_path="/srv/facts/requirements.md")),
              (0.0, _tool("Grep", pattern="PDF", path="/srv/facts/board.md")),
              (0.0, _assistant("feito")), (0.0, _result("feito"))]
    used: list[tuple[str, str]] = []
    _ask(tmp_path, _harness(tmp_path, script),
         listener=live_mod.Live(tool=lambda name, target: used.append((name, target))))
    assert used == [("Read", "/srv/facts/requirements.md"), ("Grep", "/srv/facts/board.md")]


def test_a_listener_that_raises_costs_the_run_nothing(tmp_path):
    def _boom(_t):
        raise RuntimeError("the page went away")

    script = [(0.0, _delta("a")), (0.0, _assistant("a")), (0.0, _result("a"))]
    res, _ = _ask(tmp_path, _harness(tmp_path, script), listener=live_mod.Live(text=_boom))
    assert res.ok


# ── the pipe: throttled, cleaned, one plain line ────────────────────────────────────────────────

class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_the_partials_are_throttled_and_the_last_text_is_never_lost():
    clock, sent = _Clock(), []
    pipe = streaming.Pipe(sent.append, say=lambda _s: None, clock=clock)
    for i in range(1, 41):               # forty deltas in about a tenth of a second
        clock.now += 0.0025
        pipe.text("palavra " * i)
    assert 1 <= len(sent) <= 2, f"{len(sent)} partials for 0.1 s of writing"
    assert sent[0].startswith("palavra"), "the first words wait for no interval"
    pipe.flush()
    assert sent[-1] == ("palavra " * 40).strip(), "the last words were lost to the throttle"
    clock.now += 0.2
    pipe.text("palavra " * 41)
    assert sent[-1].endswith("palavra"), "a later partial was not sent once the interval passed"


def test_a_marker_the_model_writes_is_never_shown():
    sent: list[str] = []
    pipe = streaming.Pipe(sent.append, say=lambda _s: None, clock=_Clock())
    pipe.text("Posso registrar isto como requisito?\n\n[[PEDIDO]]\n[[RESUMO: exportar em PDF")
    pipe.flush()
    shown = sent[-1]
    assert "[[" not in shown and "PEDIDO" not in shown and "RESUMO" not in shown, shown
    assert shown.startswith("Posso registrar isto")
    sent.clear()
    pipe2 = streaming.Pipe(sent.append, say=lambda _s: None, clock=_Clock())
    pipe2.text("Olhando [")      # half an opening marker is not shown either
    pipe2.flush()
    assert sent[-1] == "Olhando"


@pytest.mark.parametrize("tool,target,stage", [
    ("Read", "/srv/facts/requirements.md", "requirements"),
    ("Grep", "/srv/turns/books/facts/requirements.md", "requirements"),
    ("Read", "/srv/facts/board.md", "board"),
    ("Glob", "/srv/facts/pulls/12.md", "board"),
    ("Read", "/srv/docs/.okf/concepts/payments.md", "looking"),
    ("Bash", "cat /etc/passwd", "looking"),
])
def test_a_tool_becomes_a_stage_and_never_a_path(tool, target, stage):
    assert streaming.stage_of(tool, target) == stage
    for language in ("pt-BR", "en"):
        words = voice.stage_text(stage, language=language)
        assert words, f"no words for {stage!r} in {language}"
        for leak in ("/", ".md", tool, "srv", "facts", "passwd"):
            assert leak not in words, f"{leak!r} leaked into {words!r}"


def test_the_status_the_pipe_says_is_the_stage_of_the_tool_and_then_writing():
    said: list[str] = []
    pipe = streaming.Pipe(lambda _t: None, say=said.append, clock=_Clock())
    pipe.tool("Read", "/srv/facts/requirements.md")
    pipe.tool("Read", "/srv/facts/requirements.md")      # the same again: said once
    pipe.tool("Grep", "/srv/facts/board.md")
    pipe.text("Olá")
    pipe.text("Olá, tudo")
    assert said == ["requirements", "board", "composing"], said


# ── Stop: the harness ends, whatever it was doing ───────────────────────────────────────────────

class _Memory:
    """The transcript, kept in a list with the kind each line was recorded as."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, project, *, thread, role, text, **kw):
        self.rows.append({"role": role, "text": text, **kw})
        return f"ts{len(self.rows)}"


@pytest.fixture
def memory(monkeypatch) -> _Memory:
    from beeverforge.memory import transcript

    mem = _Memory()
    monkeypatch.setattr(transcript, "record", mem.record)
    monkeypatch.setattr(transcript, "supersede", lambda *a, **k: 0)
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    monkeypatch.setattr(transcript, "recent_window", lambda *a, **k: transcript.Window(turns=[]))
    monkeypatch.setattr(engine, "_with_elsewhere", lambda project, conversation, *a, **k:
                        conversation)
    return mem


@pytest.fixture
def metered(monkeypatch) -> list:
    from beeverforge.product import role as role_mod

    seen: list = []
    monkeypatch.setattr(role_mod, "meter", lambda project, harness, res, phase, **kw:
                        seen.append((phase, res, kw)))
    return seen


class _Staged:
    """What the module would have staged or written: the turn that is stopped must not."""

    def __init__(self) -> None:
        self.calls: list[str] = []


class _Module:
    """The product module with the model path REAL: it asks through a real `ProductRole._ask` on
    the real box with the fake harness, and reads the answer the way the role does. What a turn
    would stage after the answer is `stage`, and it is counted."""

    def __init__(self, tmp_path: Path, harness: str, staged: _Staged, agent=None) -> None:
        self.tmp_path, self.harness, self.staged = tmp_path, harness, staged
        self.role = ProductRole(agent or ClaudeCodeAdapter(), project_name="books",
                                language=LANG)

    def settle_acceptance(self, text):
        return None

    def close_decisions_answered(self, *, channel=""):
        return 0

    def context(self, **_kw):
        from beeverforge.product.corpus import Corpus

        return SimpleNamespace(available=True, reason="", corpus=Corpus())

    def answer(self, question, *, context="", conversation="", pending=""):
        box = _Box(self.tmp_path, self.harness)
        ws = Workspace(path=self.tmp_path, branch="main", base_branch="main")
        res = self.role._ask(box, ws, question, "product_answer")
        text = res.summary if res.ok else ""
        out = read_answer(text, raw=res.raw_output or "")
        return out if res.ok else ProductAnswer(ok=False, error="the harness failed")

    def draft(self, request, *, asked_by=""):
        self.staged.calls.append(f"draft:{request}")
        return ProductAnswer(ok=False, error="nothing to draft")


def _turn_in_a_thread(project, module, stopper, partials, *, text="exportar em PDF?"):
    out: dict = {}

    def _run():
        try:
            out["replies"] = engine.turn(
                project, Message(project="books", conversation="C0PROD", room="C0PROD",
                                 speaker="U0CLIENT", text=text, id="m1"),
                module=module, partial=partials, halt=stopper)
        except BaseException as exc:  # noqa: BLE001 — carried to the test's thread
            out["error"] = exc

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return thread, out


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        return "State:\tZ" not in Path(f"/proc/{pid}/status").read_text()
    except OSError:
        return False


def _wait(ready, within: float = 10.0) -> None:
    deadline = time.monotonic() + within
    while not ready():
        if time.monotonic() > deadline:
            raise AssertionError("waited and it never happened")
        time.sleep(0.02)


def test_stop_while_READING_ends_the_harness_and_records_the_stop_and_nothing_else(
        tmp_path, memory, metered):
    """The model has opened a file and is reading; nothing has been written yet. Stop: the harness
    process is gone within moments, the turn answers with the platform's line alone, the person's
    own message stays recorded, and nothing else was."""
    pidfile = tmp_path / "pid"
    script = [(0.0, _tool("Read", file_path="/srv/facts/requirements.md"))]
    staged = _Staged()
    module = _Module(tmp_path, _harness(tmp_path, script, then_sleep=60, pidfile=pidfile), staged)
    stopper, stages, partials = stop.TurnStop(), [], []
    thread, out = _turn_in_a_thread(
        _project(), module, stopper, partials.append)
    _wait(lambda: pidfile.exists() and pidfile.read_text().strip())
    pid = int(pidfile.read_text())
    assert _alive(pid)
    started = time.monotonic()
    stopper.request("ana")
    thread.join(15)
    assert not thread.is_alive(), "the stopped turn did not end"
    assert time.monotonic() - started < 8, "Stop took its time"
    assert "error" not in out, out.get("error")
    _wait(lambda: not _alive(pid), 5)
    replies = out["replies"]
    assert [r.text for r in replies if r.kind != "receipt"] == [voice.stopped(language=LANG)]
    assert [(r["role"], r["text"]) for r in memory.rows] == [
        ("person", "exportar em PDF?"), ("agent", voice.stopped(language=LANG))]
    assert memory.rows[1].get("kind") == "stopped"
    assert staged.calls == []
    del stages


def test_the_stages_of_the_tools_reach_the_turns_own_progress_sink(tmp_path, memory, metered):
    """The harness's lines are read on a thread of their own, which does not carry the turn's
    context: the stage a tool becomes still reaches the sink the turn was handed, between the
    engine's own stages — one status line, not two."""
    script = [(0.0, _tool("Read", file_path="/srv/facts/requirements.md")),
              (0.1, _delta("Podemos")), (0.0, _assistant("Podemos")), (0.0, _result("Podemos"))]
    module = _Module(tmp_path, _harness(tmp_path, script), _Staged())
    told: list[str] = []
    engine.turn(_project(), Message(project="books", conversation="C0PROD", room="C0PROD",
                                    speaker="U0CLIENT", text="e o PDF?", id="m1"),
                module=module, progress=lambda stage, counts: told.append(stage),
                partial=lambda _text: None)
    assert "requirements" in told and "composing" in told, told
    assert told.index("requirements") < told.index("composing")


def test_a_turn_stopped_before_it_asks_never_asks_the_model(tmp_path, memory, metered):
    class _Counting:
        name = "claude_code"
        asked = 0

        def ask(self, **_kw):
            type(self).asked += 1
            raise AssertionError("the model was asked for a turn that was already stopped")

    stopper = stop.TurnStop()
    stopper.request("ana")
    module = _Module(tmp_path, "unused", _Staged(), agent=_Counting())
    thread, out = _turn_in_a_thread(_project(), module, stopper, lambda _t: None)
    thread.join(10)
    assert "error" not in out, out.get("error")
    assert _Counting.asked == 0
    assert [r.text for r in out["replies"] if r.kind != "receipt"] == [
        voice.stopped(language=LANG)]


def test_stop_while_WRITING_records_what_was_shown_as_stopped_with_the_platforms_line(
        tmp_path, memory, metered):
    script = [(0.0, _message_start()), (0.0, _delta("Podemos exportar")),
              (0.1, _delta(" em PDF, sim, porque"))]
    pidfile, staged = tmp_path / "pid", _Staged()
    module = _Module(tmp_path, _harness(tmp_path, script, then_sleep=60, pidfile=pidfile), staged)
    stopper, partials = stop.TurnStop(), []
    thread, out = _turn_in_a_thread(_project(), module, stopper, partials.append)
    _wait(lambda: partials and partials[-1].endswith("porque"))
    stopper.request("ana")
    thread.join(15)
    assert not thread.is_alive() and "error" not in out, out.get("error")
    pid = int(pidfile.read_text())
    _wait(lambda: not _alive(pid), 5)
    shown = "Podemos exportar em PDF, sim, porque"
    texts = [r.text for r in out["replies"] if r.kind != "receipt"]
    assert texts == [shown, voice.stopped(language=LANG)], texts
    assert [(r["role"], r["text"], r.get("kind")) for r in memory.rows[1:]] == [
        ("agent", shown, "stopped"), ("agent", voice.stopped(language=LANG), "stopped")]
    assert staged.calls == []
    # THE COST SO FAR IS METERED: the killed run still passed the one place every model call does
    assert [phase for phase, _res, _kw in metered] == ["product_answer"]


def test_the_stopped_line_is_said_in_the_persons_language(tmp_path, memory, metered):
    staged = _Staged()
    module = _Module(tmp_path, _harness(tmp_path, [(0.0, _tool("Read", file_path="x"))],
                                        then_sleep=60), staged)
    stopper = stop.TurnStop()
    thread, out = _turn_in_a_thread(_project("en"), module, stopper, lambda _t: None,
                                     text="export to PDF?")
    time.sleep(0.8)
    stopper.request("ana")
    thread.join(15)
    assert [r.text for r in out["replies"] if r.kind != "receipt"] == [
        "Stopped. Nothing was recorded."]
    assert voice.stopped(language="pt-BR") == "Parado. Nada foi registrado."
    assert voice.stopped(language="pt-PT") == "Parado. Nada foi registado."


class _FinishesAsStopIsPressed:
    """An agent whose run COMPLETES — result event, marker and all — in the very moment the person
    presses Stop: the one race a process kill cannot win, because nothing is left to kill."""

    name = "claude_code"

    def __init__(self, stopper, text: str) -> None:
        self.stopper, self.text = stopper, text

    def ask(self, *, sandbox, workspace, prompt, phase):
        from beeverforge.contracts import AgentRunResult

        self.stopper.request("ana")
        return AgentRunResult(ok=True, model="m", harness="claude_code", summary=self.text,
                              raw_output=json.dumps(_result(self.text)))


def test_stop_after_the_model_wrote_a_request_marker_stages_nothing(tmp_path, memory, metered,
                                                                  monkeypatch):
    """THE RACE THAT STAGES A DRAFT NOBODY WANTED: the model finished and its answer carries
    `[[PEDIDO]]` — the engine would now draft the request and ask for a yes — and the person pressed
    Stop in that very moment. The turn ends there: nothing is drafted, nothing is staged, and the
    marker is not shown."""
    from beeverforge.product import staging

    staged = _Staged()
    remembered: list = []
    monkeypatch.setattr(staging, "remember", lambda *a, **k: remembered.append(a) or "")
    text = "Posso registrar isto como requisito?\n\n[[PEDIDO]]"
    stopper, partials = stop.TurnStop(), []
    module = _Module(tmp_path, "unused", staged, agent=_FinishesAsStopIsPressed(stopper, text))
    thread, out = _turn_in_a_thread(_project(), module, stopper, partials.append)
    thread.join(15)
    assert not thread.is_alive() and "error" not in out, out.get("error")
    texts = [r.text for r in out["replies"] if r.kind != "receipt"]
    assert texts[-1] == voice.stopped(language=LANG)
    assert all("[[" not in t and "PEDIDO" not in t for t in texts), texts
    assert staged.calls == [] and remembered == []
    assert all("[[" not in r["text"] for r in memory.rows)
    # and it was metered: the run completed, and cost what it cost
    assert [phase for phase, _res, _kw in metered] == ["product_answer"]


def test_a_stopped_turn_cannot_stage_even_through_the_stagings_own_door(monkeypatch):
    """The checkpoint is also at the one function every staged proposal passes: a turn that was
    stopped and reached it anyway — a path nobody thought of — is stopped there."""
    from beeverforge.product import staging

    stopper = stop.TurnStop()
    stopper.request("ana")
    with stop.holding(stopper), pytest.raises(stop.TurnStopped):
        staging.remember("C0PROD", {"kind": "draft"}, project=_project())


def test_a_turn_nobody_stops_is_unchanged_and_the_checkpoint_costs_nothing():
    stop.checkpoint()                       # outside any turn: nothing to stop
    stopper = stop.TurnStop()
    with stop.holding(stopper):
        stop.checkpoint()                   # inside one that was not stopped
    assert not stopper.requested


def test_stop_before_the_harness_starts_kills_it_the_moment_it_does(tmp_path):
    """A stop that came while the turn was still preparing: the box adopts the command already
    stopped and ends it — the process never runs on."""
    script = [(0.0, _delta("nunca")), (5.0, _assistant("nunca")), (0.0, _result("nunca"))]
    stopper = stop.TurnStop()
    stopper.request("ana")
    started = time.monotonic()
    heard: list[str] = []
    res, _ = _ask(tmp_path, _harness(tmp_path, script),
                  listener=live_mod.Live(text=heard.append, stop=stopper.box))
    assert time.monotonic() - started < 4
    assert not res.ok


def test_the_cost_of_a_killed_run_is_what_its_stream_had_said():
    """No result event, so no dollars — but the tokens the stream reported are the cost so far."""
    from beeverforge.adapters.agent.claude_code import _parse_stream

    out = "\n".join(json.dumps(e) for e in (_message_start(), _assistant("meio")))
    res = _parse_stream(-9, out)
    assert not res.ok
    assert (res.input_tokens, res.output_tokens) == (120, 30)


# ── what a stop says when something was already written ────────────────────────────────────────

class _WroteBeforeTheStop(_Module):
    """A module that had taken a write to the product's semaphore before the model was asked
    again - a confirmation that writes, a breakdown - as `_checked_write` counts it."""

    def answer(self, question, *, context="", conversation="", pending=""):
        self.__dict__.setdefault("_write_outcomes", []).append("written")
        return super().answer(question, context=context, conversation=conversation,
                              pending=pending)


def test_a_stop_after_a_write_does_not_say_nothing_was_recorded(tmp_path, memory, metered):
    staged = _Staged()
    module = _WroteBeforeTheStop(tmp_path, _harness(tmp_path, [(0.0, _tool("Read", file_path="x"))],
                                                    then_sleep=60), staged)
    stopper = stop.TurnStop()
    # an English message: the stop line is said in the language the message is written in
    thread, out = _turn_in_a_thread(_project("en"), module, stopper, lambda _t: None,
                                    text="can we export it as a PDF?")
    time.sleep(0.8)
    stopper.request("ana")
    thread.join(15)
    said = [r.text for r in out["replies"] if r.kind != "receipt"]
    assert said == [voice.stopped(language="en", wrote=True)], said
    assert "Nothing was recorded" not in said[0] and "stays" in said[0]
    assert [r["text"] for r in memory.rows[1:]] == said


def test_the_line_after_a_write_is_said_in_each_language_and_is_a_platform_line_of_its_own():
    assert voice.stopped(language="pt-BR", wrote=True) == \
        "Parado. O que já foi registrado continua valendo."
    assert voice.stopped(language="pt-PT", wrote=True) == \
        "Parado. O que já foi registado continua a valer."
    for lang in ("en", "pt-BR", "pt-PT"):
        assert voice.stopped(language=lang, wrote=True) != voice.stopped(language=lang)
    for lang in ("en", "pt-BR"):
        assert voice.own_voice_kind(voice.stopped(language=lang, wrote=True)) == \
            "stopped_after_a_write"


def test_a_stop_before_any_write_still_says_nothing_was_recorded():
    replies = engine.stopped_replies(_project("en"), Message(
        project="books", conversation="C0PROD", room="C0PROD", speaker="U0CLIENT", text="x",
        id="m1"), arrived=True, wrote=False)
    assert [r.text for r in replies] == ["Stopped. Nothing was recorded."]
