"""#1030 and #1016, proven by breaking them — the answer streams while it is written, and a
person can stop it.

THREE CLAIMS, THREE TEST FILES:

  1. **The text leaves the harness while it runs** (`tests/test_the_po_streams_its_answer_and_can_
     be_stopped.py`): the flag that asks the CLI for partial messages, the reader that turns its
     lines into the text so far, the throttle and its trailing flush, the marker that is never
     shown, and the tool that becomes a stage and never a path.
  2. **Stop ends the turn, and nothing is recorded** (the same file, and `tests/test_a_stop_reaches_
     the_turn_that_is_running.py`): the checkpoints at the model call and at the staging door, what
     the stopped turn records and as what, the poll that hears the stop within a moment, the
     cancel that ends the harness, the owner's rule, and the queued message that starts after it.
  3. **The frames** (`tests/test_the_stream_frames_and_the_stop_row.py`): once per change, to the
     people who may read the conversation, the models that describe them, and the row that is not
     an admin's by the panel's every-credential flag.
"""

STREAMS = "tests/test_the_po_streams_its_answer_and_can_be_stopped.py"
STOPS = "tests/test_a_stop_reaches_the_turn_that_is_running.py"
FRAMES = "tests/test_the_stream_frames_and_the_stop_row.py"

TEST = STREAMS

CLAUDE = "beeverforge/adapters/agent/claude_code.py"
LIVE = "beeverforge/adapters/agent/live.py"
STREAMING = "beeverforge/product/streaming.py"
STOP = "beeverforge/product/stop.py"
ROLE = "beeverforge/product/role.py"
STAGING = "beeverforge/product/staging.py"
ENGINE = "beeverforge/product/engine.py"
DOOR = "beeverforge/product/door.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CONVERSATION = "beeverforge/runtime/temporal/conversation.py"
CHAT = "beeverforge/api/product_chat.py"
CATALOG = "beeverforge/actions/catalog.py"
EVENTS = "beeverforge/api/events.py"
VOICE = "beeverforge/product/voice.py"

MUTATIONS = [
    # ── 1. the text leaves the harness while it runs ───────────────────────────────────────────
    ("the CLI is never asked for partial messages, so nothing arrives until the end", CLAUDE,
     '*(["--include-partial-messages"] if partial else []),', '*([]),', STREAMS),

    ("the reader keeps only the last delta instead of the text so far", LIVE,
     '                self._text += str(delta.get("text") or "")',
     '                self._text = str(delta.get("text") or "")', STREAMS),

    ("the reader never tells which tool the model reached for", LIVE,
     '                self._tell_tool(str(block.get("name") or "tool"), _target(block.get("input")))',
     '                pass', STREAMS),

    ("the partial messages stay in what the run keeps", CLAUDE,
     '            out = live_mod.without_partials(out)', '            pass', STREAMS),

    ("a run with a listener on a box that cannot push its lines is not told so", CLAUDE,
     '            kwargs["on_output"] = reader.feed', '            pass', STREAMS),

    ("the throttle is gone: every delta is a partial", STREAMING,
     '            if wait <= 0:', '            if True:', STREAMS),

    ("the last text is lost to the throttle when the answer ends", STREAMING,
     '''            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._send_locked()''', '''            if self._timer is not None:
                self._timer.cancel()
                self._timer = None''', STREAMS),

    ("a text held by the throttle waits for a next delta that may never come", STREAMING,
     '''            elif self._timer is None:
                self._timer = threading.Timer(wait, self._trailing)
                self._timer.daemon = True
                self._timer.start()''', '''            elif self._timer is None:
                pass''', STREAMS),

    ("a marker the model writes is shown to the person", STREAMING,
     '''    cut = shown.find("[[")
    if cut >= 0:
        shown = shown[:cut]
    elif shown.endswith("["):
        shown = shown[:-1]''', '''    pass''', STREAMS),

    ("a half-written marker's bracket is shown", STREAMING,
     '''    elif shown.endswith("["):
        shown = shown[:-1]''', '''    elif False:
        shown = shown[:-1]''', STREAMS),

    ("every tool reads as the role looking through the documentation", STREAMING,
     '''    if any(p in ("requirements", "requirements.md") for p in names):
        return "requirements"''', '''    if False:
        return "requirements"''', STREAMS),

    ("the board is never told as the board", STREAMING,
     '''    if any(p in ("board.md", "pulls", "cards") for p in names):
        return "board"''', '''    if False:
        return "board"''', STREAMS),

    ("the status is not told when the model starts to write", STREAMING,
     '        self._stage_is("composing")', '        pass', STREAMS),

    ("what the person was shown is not kept for a stop to record", STREAMING,
     '''        if self._turn is not None:
            self._turn.shown_now(shown)''', '''        if self._turn is not None:
            pass''', STREAMS),

    ("the reader's thread loses the turn's stage sink", STREAMING,
     '        self._say = say or progress.bound()', '        self._say = say or (lambda _n: None)',
     STREAMS),

    ("the usage of a killed run is not counted", CLAUDE,
     '''    last: dict[str, dict] = {}''', '''    return {}
    last: dict[str, dict] = {}''', STREAMS),

    # ── 2. Stop ends the turn, and nothing is recorded ─────────────────────────────────────────
    ("a stopped turn still asks the model", ROLE,
     '''        stop.checkpoint()
        started = time.monotonic()''', '''        started = time.monotonic()''', STREAMS),

    ("a model that finished as the person pressed Stop is read, drafted and staged", ROLE,
     '''        stop.checkpoint()
        return res''', '''        return res''', STREAMS),

    ("a proposal is staged by a turn that was stopped", STAGING,
     '''    stop.checkpoint()
''', '''    pass
''', STREAMS),

    ("the run is not lent the turn's stop, so the harness cannot be killed", STREAMING,
     '''stop=halt.box if halt is not None else None''', '''stop=None''', STREAMS),

    ("the engine does not install the turn's stop for its thread", ENGINE,
     '''streaming.partials(partial), stop.holding(halt):''',
     '''streaming.partials(partial):''', STREAMS),

    ("a stopped turn is not caught: it falls to the mute apology", ENGINE,
     '''    except stop.TurnStopped as ended:''', '''    except ZeroDivisionError as ended:''', STREAMS),

    ("a stopped turn records and says nothing of what was shown", ENGINE,
     '''        halted = stopped_replies(project, message, shown=ended.shown, again=again,''',
     '''        halted = stopped_replies(project, message, shown="", again=again,''', STREAMS),

    ("a stopped turn's lines are recorded as the role's answer", ENGINE,
     '''                              channel=message.room, in_reply_to=message.id, kind=STOPPED)''',
     '''                              channel=message.room, in_reply_to=message.id)''', STREAMS),

    ("the platform's line is not said", ENGINE,
     '''            for said in ([text] if text else []) + [line]]''',
     '''            for said in ([text] if text else [])]''', STREAMS),

    ("the stopped line is not in the person's language", VOICE,
     '''    return _pick(_STOPPED_AFTER_A_WRITE if wrote else _STOPPED, language)''',
     '''    return (_STOPPED_AFTER_A_WRITE if wrote else _STOPPED)["en"]''', STREAMS),

    ("a stop is only heard at the next heartbeat: the activity never asks", ACTIVITIES,
     '''                    await asyncio.to_thread(halt.request, "asked")''', '''                    pass''',
     STOPS),

    ("a cancelled activity leaves the harness running for nobody", ACTIVITIES,
     '''                halt.cancel("its activity was cancelled")''', '''                pass''',
     STOPS),

    ("a stop that comes while the turn waits for its slot is a failure, and is retried", ACTIVITIES,
     '''        if halt is None or not halt.requested:
            raise
''', '''        raise
''', STOPS),

    ("a turn waiting for its slot is not released by a stop", ACTIVITIES,
     '''abandoned=_Either(abandoned, halt)''', '''abandoned=abandoned''', STOPS),

    ("the conversation hears no stop", CONVERSATION,
     '''        if ask.turn in self._working:
            self._stopped[ask.turn] = ask.by or "?"''', '''        pass''', STOPS),

    ("a stop is never forgotten with its turn: the next turn is stopped at birth", CONVERSATION,
     '''        self._stopped.pop(turn, None)''', '''        pass''', STOPS),

    ("anybody's stop is heard", DOOR,
     '''    mine = [turn for turn, speaker in working.items() if admin or speaker == by]''',
     '''    mine = [turn for turn, speaker in working.items()]''', STOPS),

    ("an admin's stop is refused", DOOR,
     '''    mine = [turn for turn, speaker in working.items() if admin or speaker == by]''',
     '''    mine = [turn for turn, speaker in working.items() if speaker == by]''', STOPS),

    ("a stop with nothing running does not say so", DOOR,
     '''    if not working:
        return Halted(ok=False, why=NOTHING_TO_STOP)''', '''    if not working:
        return Halted(ok=True)''', STOPS),

    ("every credential the panel lets in is an admin who may stop anybody's answer", CATALOG,
     '''    admin = _a_product_admin(proj, by)''', '''    admin = bool(getattr(by, "admin", False))''', FRAMES),

    # ── 3. the frames ───────────────────────────────────────────────────────────────────────────
    ("the text so far is told on every read, not once per change", CHAT,
     '''        if key != self._partial:
            self._partial = key''', '''        if True:
            self._partial = key''', FRAMES),

    ("the status line is never cleared with its turn", CHAT,
     '''            about, said = status if status[0] else (before[0], "")''',
     '''            about, said = status if status[0] else ("", "")''', FRAMES),

    ("the text is handed to everybody who is subscribed, not to who may read it", CHAT,
     '''        self.hub.offer(self.product, self.conversation, lambda _sub: dict(frame))''',
     '''        for sub in list(self.hub._subs):
            self.hub._put(sub, dict(frame))''', FRAMES),

    ("a message queued behind the answer is not told so", CHAT,
     '''        if outcome.ok and data.get("state") == "queued" and int(data.get("ahead") or 0) >= 1:''',
     '''        if False:''', FRAMES),

    ("the socket does not hear a stop", CHAT,
     '''                elif asked.get("kind") == "stop":
                    await _stop(asked)''', '''                elif asked.get("kind") == "stop":
                    pass''', FRAMES),

    ("the presence frame carries the text", CHAT,
     '''    return {"kind": "presence", "state": THINKING if busy else IDLE, "ahead": ahead,
            **({"stage": stage} if stage else {})}''',
     '''    return {"kind": "presence", "state": THINKING if busy else IDLE, "ahead": ahead,
            **({"stage": stage} if stage else {}),
            **({"partial": raw.get("partial")} if raw.get("partial") else {})}''', FRAMES),

    ("the event models do not know a status", EVENTS,
     '''PRODUCT_KINDS = ("subscribed", "history", "earlier", "said", "reply", "reply_partial", "status",
                 "staged", "presence", "resync")''',
     '''PRODUCT_KINDS = ("subscribed", "history", "earlier", "said", "reply", "reply_partial",
                 "staged", "presence", "resync")''', FRAMES),

    ("a partial may be about no turn", EVENTS,
     '''    conversation: str
    turn: str
    text: str
    n: int''', '''    conversation: str
    turn: str = ""
    text: str
    n: int''', FRAMES),

    ("a late subscriber is handed no text so far", CHAT,
     "            for frame in (watch.last_status, watch.last_partial):\n",
     "            for frame in ():\n", FRAMES),

    ("a late subscriber is handed the status of a turn that ended", CHAT,
     "            self.last_status = dict(frame) if status[0] else None\n",
     "            self.last_status = dict(frame)\n", FRAMES),

    ("a late subscriber is handed the text of a turn that ended", CHAT,
     "            else:\n                self.last_partial = None\n", "", FRAMES),

    ("the replay goes to somebody who may not read the conversation", CHAT,
     "        if may_receive(sub, product=sub.product, conversation=sub.conversation):\n            for frame in",
     "        if True:\n            for frame in", FRAMES),

    ("a stop after a write says nothing was recorded", ENGINE,
     "                                 wrote=_wrote_so_far(ex.module if ex is not None else module))",
     "                                 wrote=False)"),

    ("a stop before any write says what was recorded stays", ENGINE,
     "    return \"written\" in (own.get(\"_write_outcomes\") or ())", "    return True"),
]
