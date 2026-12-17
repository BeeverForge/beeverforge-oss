"""Waiting comments get the room in turn — proven by breaking it.

THE CLAIMS:

  1. Waiting comments are let in by arrival, and between projects in turn.
  2. The room's ceiling holds.
  3. A comment that waits is told once, with how many come first.
  4. A busy room is no give-up for hours; the limit is said like any other give-up.
  5. A burst past the project's cap waits on its cards, and is never dropped.
"""

TEST = "tests/test_waiting_comments_get_the_room_in_turn.py"

ROOM = "beeverforge/techlead/comment_room.py"
COMMENTS = "beeverforge/techlead/comments.py"
WORK = "beeverforge/runtime/temporal/card_comments.py"

MUTATIONS = [
    ("projects do not take turns: the first of the line goes first", ROOM,
     "        return [key for *_rest, key in sorted(rounds)]\n",
     "        return sorted(self._waiting, key=lambda k: self._waiting[k][0])\n"),

    ("arrival does not decide inside a project", ROOM,
     "        for key in sorted(self._waiting, key=lambda k: self._waiting[k][0]):\n",
     "        for key in sorted(self._waiting, key=lambda k: -self._waiting[k][0]):\n"),

    ("the room has no ceiling", ROOM,
     "            if self._running + at < self._slots:\n",
     "            if True:\n"),

    ("a comment that stopped asking keeps its place", ROOM,
     "if now - seen > self._lapse]", "if now - seen > 1e12]"),

    ("the person is told at every round", WORK,
     "                if not told and got.get(\"ahead\", 0) > 0:\n",
     "                if got.get(\"ahead\", 0) > 0:\n"),

    ("the person is never told", WORK,
     "                if not told and got.get(\"ahead\", 0) > 0:\n",
     "                if False:\n"),

    ("a busy room is given up after the old twenty minutes", WORK,
     "ROOM_LIMIT = timedelta(hours=6)\n", "ROOM_LIMIT = timedelta(minutes=20)\n"),

    ("the delay is said again over the same comment", COMMENTS,
     "_marked(thread, _ANSWERED) | _marked(thread, _DELAYED):\n",
     "_marked(thread, _ANSWERED):\n"),

    ("a comment past the project's cap is started all the same", WORK,
     "        if room is not None and room <= 0:\n", "        if False:\n"),

    ("a comment past the cap is forgotten, not left for the next look", WORK,
     "            left.append(one.card)\n            over += 1\n", "            over += 1\n"),

    ("the burst is not said", WORK, "    if over:\n", "    if False:\n"),
]
