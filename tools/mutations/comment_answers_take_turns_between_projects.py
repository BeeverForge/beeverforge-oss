"""Comment answers take turns between projects — proven by breaking it.

THE CLAIMS (what a live proof with two projects and forty questions found missing, 2026-12-17):

  1. **Projects take turns**, arrival order inside one: a burst on one project delays another
     project's first question by one answer, never by the burst. The turn is taken when it comes.
  2. **A comment a project's limit holds keeps its place**, holds nobody else back, and is told at
     once.
  3. **The wait told is counted from what is ahead**: the pace, the answers ahead, and what the
     last answers took — never a fixed promise.
  4. **A person whose answer is delayed is told once how many are ahead**, and one whose answer
     starts within the minute is told no count.
"""

TEST = "tests/test_comment_answers_take_turns_between_projects.py"

ROOM = "beeverforge/techlead/comment_room.py"
COMMENTS = "beeverforge/techlead/comments.py"
WORK = "beeverforge/runtime/temporal/card_comments.py"

MUTATIONS = [
    # ── 1. projects take turns ─────────────────────────────────────────────────────────────────
    ("the turns go first come first served: a burst holds another project's question behind it",
     ROOM,
     "        return [key for *_rest, key in sorted(rounds)]\n",
     "        return sorted(self._waiting, key=lambda k: self._waiting[k][0])\n"),

    ("the project answered last is given the next turn too", ROOM,
     "        rounds = [(at, self._last.get(project, 0), self._waiting[key][0], key)\n",
     "        rounds = [(at, -self._last.get(project, 0), self._waiting[key][0], key)\n"),

    ("a comment's place is the order its workflow asked in, not the order it was written in",
     WORK,
     "            ahead, seconds = line.place(name, one.id)\n",
     "            ahead, seconds = 0, 0.0\n"),

    ("the look hands a comment the minutes to wait as it starts it", WORK,
     "                CardComment(project=name, card=one.card, comment=one.id),\n",
     "                CardComment(project=name, card=one.card, comment=one.id,\n"
     "                            wait=begun // 4),\n"),

    ("asking whether it is its turn takes the turn", ROOM,
     "            if take:\n", "            if True:\n"),

    # ── 2. the limit ───────────────────────────────────────────────────────────────────────────
    ("a comment held on its card keeps the turn from the one behind it", ROOM,
     "            at = [k for k in line if not self._waiting[k][2]].index(key)\n",
     "            at = line.index(key)\n"),

    ("a comment held on its card loses its place to the ones written after it", WORK,
     "            line.arrive(name, one.id, held=True)\n            held.append(one)\n",
     "            held.append(one)\n"),

    ("a comment held on its card is told nothing until its answer starts", WORK,
     "        await _tell_the_held(project, tracker, held)\n", ""),

    ("a held comment no look refreshes keeps its place for ever", ROOM,
     "if now - seen > self._lapse * (HELD_LAPSES if held else 1)]",
     "if not held and now - seen > self._lapse]"),

    # ── 3. the wait that is told ───────────────────────────────────────────────────────────────
    ("the wait told is a fixed five minutes", ROOM,
     "            return self._running + before, max(by_room, by_pace) + each\n",
     "            return self._running + before, 300.0\n"),

    ("the turns of the pace ahead are left out of the wait told", ROOM,
     "                by_pace = max(0.0, before + 1 - self._turns) * 60.0 / self._per_minute\n",
     "                by_pace = 0.0\n"),

    ("the answers ahead are left out of the wait told", ROOM,
     "            by_room = ((self._running + before) // self._slots) * each\n",
     "            by_room = 0.0\n"),

    ("what the last answers took is not what the next person is told", ROOM,
     "                self._took.append(max(0.0, took))\n", "                pass\n"),

    ("a wait of two minutes is told as one", COMMENTS,
     "    minutes = max(1, math.ceil(seconds / 60))\n", "    minutes = 1\n"),

    # ── 4. told once, with how many are ahead ──────────────────────────────────────────────────
    ("nobody is told how many answers are ahead", COMMENTS,
     "    if delayed(ahead):\n        said.append(", "    if False:\n        said.append("),

    ("a comment that starts within the minute is told a count", COMMENTS,
     "    return ahead >= PER_MINUTE\n", "    return ahead > 0\n"),

    ("the delay is told a second time by the comment's own workflow", COMMENTS,
     "        marks.append(delayed_mark(ident))\n", "        pass\n"),

    ("a comment whose turn is seconds away is handed a count to say it is delayed", COMMENTS,
     "    return {\"state\": BUSY, \"ahead\": ahead if delayed(ahead) else 0}\n",
     "    return {\"state\": BUSY, \"ahead\": ahead}\n"),

    ("the worker's step works the answer out before its turn", COMMENTS,
     "    return None if ahead is None else _busy(ahead)\n", "    return None\n"),

    # ── 5. told once, whatever overlaps ────────────────────────────────────────────────────────
    ("a held comment is marked told only after it is posted: two looks tell it twice", WORK,
     "        _HELD_TOLD[key] = True\n        try:\n",
     "        try:\n"),

    ("a held comment whose post failed keeps its claim and is never told", WORK,
     "            _HELD_TOLD.pop(key)\n", "            pass\n"),

    ("a comment being acknowledged can be acknowledged by a second caller at once", COMMENTS,
     "        if _TELLING.get(key):\n            return False\n", ""),

    ("an acknowledgement's claim is never given back after a failure", COMMENTS,
     "        _let_go_of_telling(f\"{name}/{ident}\")\n", "        pass\n"),

    ("two looks run at once on one worker", WORK,
     "    async with _look_lock():\n", "    async with asyncio.Lock():\n"),
]
