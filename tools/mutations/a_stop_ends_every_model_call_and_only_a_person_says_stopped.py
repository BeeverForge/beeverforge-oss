# ruff: noqa: E501
"""Stop ends whatever model call the turn is in, a question that failed is asked again, and only a
person's Stop says "Stopped" (#1016, the third review of #1066).

Run:  .venv/bin/python tools/mutate.py tools/mutations/a_stop_ends_every_model_call_and_only_a_person_says_stopped.py

The rows, in the order of the file:

  1. THE STOP REACHES EVERY CALL: lent for a draft as for the answer, by the turn and by the
     card's own room; the card's room has the checkpoints the role's `_ask` has; a stop heard
     after the staging door is too late and says nothing false; the worker hands the engine its
     stop and its text; a call that is only lent the stop is the command it always was.
  2. A QUESTION THAT FAILED IS ASKED AGAIN: one failure ends nothing, the wait doubles to a
     ceiling, an answer starts the count again, and giving up is said in the log.
  3. A CANCELLATION IS NOT A PERSON'S STOP.
  4. WHAT THE EARLIER ROUNDS COULD NOT SEE: the stopped line's language, the real write behind
     "what was recorded stays", the stopped rows kept out of the prompt, of the recall and of
     the product's search, the status line of the turn the frame names, the sentence of a
     message that waits, a stop that could not be asked, a tool's stage read off exact names, an
     answer checked before it is sent that is not shown while it is written, the factory's own
     question, the summary after a stop, a verdict recorded before the stop, and the run that
     rests when the engine finds its history long.
"""

TEST = "tests/test_a_stop_ends_every_model_call_and_only_a_person_says_stopped.py"

STREAMING = "beeverforge/product/streaming.py"
CLAUDE = "beeverforge/adapters/agent/claude_code.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
STOP = "beeverforge/product/stop.py"
ENGINE = "beeverforge/product/engine.py"
MODULE = "beeverforge/product/module.py"
TRANSCRIPT = "beeverforge/memory/transcript.py"
CONVERSATION = "beeverforge/runtime/temporal/conversation.py"

MUTATIONS = [
    # ── 1. the stop reaches every model call of the turn ────────────────────────────────────────
    ("the stop is lent to the answer's call alone, and a draft runs to its end", STREAMING,
     "    with live_mod.listening(live_mod.Live(stop=halt.box)):\n        yield\n",
     "    yield\n"),

    ("a model call made by code that knows nothing of the stop is not lent it", ENGINE,
     "            with streaming.lent():\n", "            if True:\n"),

    ("a stop heard after the proposal was staged says nothing was recorded over it", ENGINE,
     "                reply = _answer(ex, arrival_ts=arrival_ts)\n",
     "                reply = _answer(ex, arrival_ts=arrival_ts)\n            stop.checkpoint()\n"),

    ("the card's room asks the model for a turn already stopped", "beeverforge/product/cards.py",
     "        stop.checkpoint()\n        with tempfile.TemporaryDirectory(", "        with tempfile.TemporaryDirectory("),

    ("the worker's turn does not hand the engine its stop", ACTIVITIES,
     "                        progress=progress, partial=partial, halt=halt)",
     "                        progress=progress, partial=partial)"),

    ("the worker's turn does not hand the engine its text sink", ACTIVITIES,
     "                        progress=progress, partial=partial, halt=halt)",
     "                        progress=progress, halt=halt)"),

    ("a box that can push its lines is handed a reader for a listener that only brought a stop", CLAUDE,
     "        if takes and hears:\n", "        if takes:\n"),

    ("the card's draft and judge are not lent the stop by their own room", "beeverforge/product/cards.py",
     "            with streaming.lent():\n                res = harness.ask(", "            if True:\n                res = harness.ask("),

    ("the card's draft goes on to its judge after the person pressed Stop", "beeverforge/product/cards.py",
     "        stop.checkpoint()\n        return final_text(res) if getattr(res, \"ok\", False) else None\n",
     "        return final_text(res) if getattr(res, \"ok\", False) else None\n"),

    ("a call that is only lent the stop is run with the flag that streams its words", CLAUDE,
     "        streamed = listened is not None and listened.text is not None\n",
     "        streamed = listened is not None\n"),

    ("a call that is only lent the stop is warned that its lines cannot be pushed", CLAUDE,
     "        elif hears:\n", "        else:\n"),

    # ── 2. a question that failed is asked again ────────────────────────────────────────────────
    ("one question that failed turns Stop off for the rest of the turn", ACTIVITIES,
     "                    if unanswered >= _STOP_GIVE_UP:\n", "                    if True:\n"),

    ("a question that failed is asked again as soon as the one before it", ACTIVITIES,
     "    return min(_STOP_POLL * 2 ** unanswered, _STOP_BACKOFF_MAX)\n",
     "    return _STOP_POLL\n"),

    ("the wait between two questions grows without a ceiling", ACTIVITIES,
     "    return min(_STOP_POLL * 2 ** unanswered, _STOP_BACKOFF_MAX)\n",
     "    return _STOP_POLL * 2 ** unanswered\n"),

    ("an answer does not start the count of failures again", ACTIVITIES,
     "                else:\n                    unanswered = 0\n",
     "                else:\n"),

    ("giving up the asking is not said in the log", ACTIVITIES,
     '                            "BEEVERFORGE_STOP_NOT_HEARD: the conversation could not be asked "\n',
     '                            "the conversation could not be asked "\n'),

    # ── 3. a cancellation is not a person's Stop ────────────────────────────────────────────────
    ("a cancelled activity presses Stop for the person", ACTIVITIES,
     '                halt.cancel("its activity was cancelled")',
     '                halt.request("cancelled")'),

    ("a cancelled turn says it was stopped", STOP,
     "    if turn.cancelled:\n        raise TurnCancelled(turn.why)\n",
     "    if turn.cancelled:\n        raise TurnStopped(turn.shown)\n"),

    ("a cancelled turn goes on to its next step", STOP,
     "    if turn.cancelled:\n        raise TurnCancelled(turn.why)\n", ""),

    ("a cancellation reads as a person's stop, and a wait for a slot is answered as stopped", STOP,
     '        """Whether a PERSON ended the turn. A cancellation is not this."""\n        return self._event.is_set()\n',
     '        """Whether a PERSON ended the turn. A cancellation is not this."""\n        return self.is_set()\n'),

    ("a stop pressed after the cancellation makes the turn a stopped one", STOP,
     "            first = not self.is_set()\n", "            first = True\n"),

    ("a cancelled turn is not said in the log", ENGINE,
     '        log.warning("BEEVERFORGE_PRODUCT_TURN_CANCELLED project=%s thread=%s — the turn was given "\n',
     '        log.warning("project=%s thread=%s — the turn was given "\n'),

    # ── 4. what the earlier rounds could not see ────────────────────────────────────────────────
    ("the stopped line is said in the project's language, whatever the person wrote", ENGINE,
     '    line = voice.stopped(language=getattr(project, "language", None), wrote=wrote)\n',
     '    line = voice.stopped(language=getattr(project, "recorded_language", "")\n'
     '                         or getattr(project, "language", None), wrote=wrote)\n'),

    ("a write the semaphore refused is counted as made", MODULE,
     '        except semaphore.Busy as exc:\n            outcomes.append("refused")\n',
     '        except semaphore.Busy as exc:\n            outcomes.append("written")\n'),

    ("a write that was made is not counted", MODULE,
     '        outcomes.append("written")\n        return checked.result\n',
     "        return checked.result\n"),

    ("what a stopped turn left is read back to the model as the role's answer", ENGINE,
     '    turns = [t for t in turns\n'
     '             if not (getattr(t, "role", "") == "agent" and getattr(t, "kind", "") == STOPPED)]\n',
     ""),

    ("the turn the prompt reads does not carry what kind of line it was", TRANSCRIPT,
     "                kind=str(extra.get(KIND_MARK) or ANSWER),\n",
     "                kind=ANSWER,\n"),

    ("the distillation takes what a stopped turn left for the role's own", "beeverforge/product/distil.py",
     "    if str(getattr(line, \"kind\", ANSWER) or ANSWER) != ANSWER:\n        return True\n",
     ""),

    ("the status line is another turn's than the one the frame names", CONVERSATION,
     '        shown = self._shown_now()\n'
     '        return str(shown[1].get("words") or "") if shown is not None else ""\n',
     '        return next((said["words"] for said in reversed(list(self._working.values()))\n'
     '                     if said.get("words")), "")\n'),

    ("what a stopped turn left is recalled into another conversation as the role's words", "beeverforge/memory/recall.py",
     "    hits = [h for h in hits if h.said.kind != transcript.STOPPED]\n", ""),

    ("what a stopped turn left is in the product's search", "beeverforge/product/index/sync.py",
     "            if getattr(line, \"kind\", \"\") == STOPPED:\n", "            if False:\n"),

    ("a message that waits is told the Tech Lead's queue confirmation, placeholder and all", "beeverforge/product/voice.py",
     "    return _pick(_QUEUED_BEHIND_THE_ANSWER, language)\n", "    return _pick(_QUEUED, language)\n"),

    ("the waiting sentence's table takes the name of another table of the module", "beeverforge/product/voice.py",
     "_QUEUED_BEHIND_THE_ANSWER = {\n", "_QUEUED_OUT_OF_ORDER = {\n"),

    ("a stop that could not be asked is answered as nothing running", "beeverforge/product/door.py",
     "        return Halted(ok=False, why=COULD_NOT_ASK)\n    if not working:\n",
     "        return Halted(ok=False, why=NOTHING_TO_STOP)\n    if not working:\n"),

    ("a stop that could not be sent is answered as nothing running", "beeverforge/product/door.py",
     "                    str(exc)[:160])\n        return Halted(ok=False, why=COULD_NOT_ASK)\n",
     "                    str(exc)[:160])\n        return Halted(ok=False, why=NOTHING_TO_STOP)\n"),

    ("a file of packages is told as the product's requirements", STREAMING,
     "    if any(p in (\"requirements\", \"requirements.md\") for p in names):\n",
     "    if any(\"requirement\" in p for p in names):\n"),

    ("an answer checked before it is sent streams the text the check may hold back", ENGINE,
     "    with streaming.unheard():\n        return _checked(ex, ask, elsewhere, memory)\n",
     "    if True:\n        return _checked(ex, ask, elsewhere, memory)\n"),

    ("an answer nobody is to hear as it is written is heard all the same", STREAMING,
     "    heard = phase == PHASE and _HEARD.get()\n", "    heard = phase == PHASE\n"),

    ("the factory's own question to the role is streamed as an answer", ENGINE,
     "    with streaming.unheard():\n        return (module or ProductModule(", "    if True:\n        return (module or ProductModule("),

    ("a turn that was stopped asks a model for the conversation's summary", ENGINE,
     "    if halted or gone:\n        # A TURN THAT WAS ENDED", "    if False:\n        # A TURN THAT WAS ENDED"),

    ("a verdict the turn recorded is not counted, and a stop after it says nothing was recorded", ENGINE,
     "            _wrote(module)\n            verdict, loop, ambiguous = answered\n",
     "            verdict, loop, ambiguous = answered\n"),

    ("the line of a message that waits is in the project's language, not the message's",
     "beeverforge/api/product_chat.py",
     "                         \"text\": voice.queued_status(language=spoken.speaking(\n",
     "                         \"text\": voice.queued_status(language=recorded(project) or spoken.speaking(\n",
     "tests/test_the_stream_frames_and_the_stop_row.py"),

    ("a file of the code is told as the product's own", STREAMING,
     "    if not where.endswith(\".md\"):\n        return \"looking\"\n", ""),

    ("a run whose history the engine finds long goes on until its turns are counted out", CONVERSATION,
     "        due = self._turns >= TURNS_PER_RUN or workflow.info().is_continue_as_new_suggested()\n",
     "        due = self._turns >= TURNS_PER_RUN\n"),
]
