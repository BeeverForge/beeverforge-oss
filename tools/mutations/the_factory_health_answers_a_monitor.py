"""The factory's health answers a monitor truthfully — proven by breaking it.

THE CLAIMS (the three wrong readings a live proof found, 2026-12-17):

  1. **A pause is judged by its true age**: from the time the pause itself recorded, or from the
     first tick it missed; and when nothing can date it, `unknown` — never a `warn` no length of
     pause turns into `fail`.
  2. **A red deploy is red only while its card is undelivered**: delivered since by a later green
     run, it is `ok` and names the run; a delivery of an earlier change is not this merge's, and
     the kept answer about another card is never this card's.
  3. **A poller switched on again is judged from its resume** — the ladder's half is in
     `144_the_floor_is_a_platform_capability.py`; here, that the value says so.

The review of the pull request that brought these asked for four more rows, each a rule a test
already asserted and no cut had proved: the stamp read back from the note by the engine's reader
(`view.intake`, the one source of both the pause's time and the resume's), the value's
`resumed_s`, the "at least" of a pause dated from its last tick, and the sentence of a red deploy
whose card's record could not be read.

AND THE GUARDS THE ENDPOINT'S PUBLIC REVIEW ASKED FOR:

ROW 1 is the zero threshold: `0` turns a level off on every threshold, and the worker's limit was
the one that forgot it — a setting meant to silence the check made it fail for ever.

ROW 2 is the failed read kept for its window: without it every poll of a fast monitor is one more
question to an engine or a forge that is already failing.

ROW 3 is the missing engine client on the job list: the floor's reader answers empty jobs and no
error there, so without the raise the poller, lanes, waiting and deploy checks say only that
something could not be read, never what to install.

ROW 4 is the engine check on that same install: nothing is known about the engine, so it is
`unknown` with the sentence, never `fail`.

ROWS 5 AND 6 ARE THE CODE MAP'S "SINCE WHEN". A trusted reading proves the map matched the code at
its head; the map went stale after it — with the first commit after that head (5), or, when no
commit came, between that reading and this one (6). Dating it from the map's own build instead
turns a map that stopped matching a minute ago into `fail` at once.
"""

TEST = "tests/test_the_factory_health_answers_a_monitor.py"

HEALTH = "beeverforge/observability/factory_health.py"
VIEW = "beeverforge/runtime/temporal/view.py"

MUTATIONS = [
    # ── 1. the pause ───────────────────────────────────────────────────────────────────────────
    ("the time the pause recorded is not read", HEALTH,
     "    if at is not None:\n"
     "        return at.isoformat(), max(0.0, (now - at).total_seconds()), \"note\"\n", ""),

    ("a pause that recorded no time is never dated", HEALTH,
     "    if fired is None or not every:\n", "    if True:\n"),

    ("the pause is counted from the last tick, not from the first one missed", HEALTH,
     "    missed = fired + timedelta(seconds=float(every))\n", "    missed = fired\n"),

    ("a pause nothing can date is a warning that never fails", HEALTH,
     "            return Check(name, UNKNOWN, f\"the poller is paused and nothing says since when "
     "(its \"\n",
     "            return Check(name, WARN, f\"the poller is paused and nothing says since when "
     "(its \"\n"),

    ("a pause is never judged by its age", HEALTH,
     "        status = _by_age(age, 60 * t[\"poller_paused_warn_minutes\"],\n"
     "                         60 * t[\"poller_paused_fail_minutes\"])\n",
     "        status = WARN\n"),

    ("the stamp the pause or the resume left is never read back from the note", VIEW,
     "        if moved is not None:\n", "        if False:\n"),

    ("a pause dated from its last tick is told as exact, never as 'at least'", HEALTH,
     "        said = (f\"the poller is paused ({_hours(age)})\" if where == \"note\" else\n",
     "        said = (f\"the poller is paused ({_hours(age)})\" if True else\n"),

    # ── 2. the deploy ──────────────────────────────────────────────────────────────────────────
    ("a red deploy stays red after its card is delivered", HEALTH,
     "    if told.get(\"delivered\"):\n        value.update(",
     "    if False:\n        value.update("),

    ("a red deploy nobody delivered reads as delivered", HEALTH,
     "    if told.get(\"delivered\"):\n        value.update(",
     "    if True:\n        value.update("),

    ("the delivery of an earlier change stands for this merge", HEALTH,
     "    if reading.step(history).now != reading.DELIVERED:\n",
     "    if not any(reading.step_of(r.event, r.facts) == reading.DELIVERED\n"
     "               for r in history.rows):\n"),

    ("the kept answer about another card answers for this one", HEALTH,
     "        if isinstance(got, dict) and got.get(\"card\") != card:\n", "        if False:\n"),

    ("a watch that ended green is asked about in the cards' record", HEALTH,
     "    if last is None or last.get(\"deploy\") not in _RED:\n", "    if last is None:\n"),

    ("a red deploy whose card's record could not be read does not say so", HEALTH,
     "        said += \"; whether its card was delivered since could not be read\"\n",
     "        said += \"\"\n"),

    ("the run's link, which names the client's forge, reaches the answer", HEALTH,
     "            \"run\": str(proof.get(\"run\") or \"\") or None,\n",
     "            \"run\": str(proof.get(\"run_url\") or \"\") or None,\n"),

    # ── 3. the resume ──────────────────────────────────────────────────────────────────────────
    ("the value does not say the poller was judged from its resume", HEALTH,
     "        value[\"resumed_s\"] = resumed\n", "        pass\n"),

    # THE REVIEW'S GUARDS (the public pull request for the endpoint): what to install without the
    # engine's client, a failed read kept for its window, a zero threshold off, and the code map's
    # "since when" counted from the last trusted reading.

    ("a worker threshold of 0 no longer turns the level off: the check fails for ever",
     "beeverforge/observability/factory_health.py",
     "    if limit and seen is not None and seen >= limit:\n",
     "    if seen is not None and seen >= limit:\n"),

    ("a read that raised is not kept for its window: every poll asks the failing source again",
     "beeverforge/observability/factory_health.py",
     "            self.kept = (_clock(), unread)\n",
     ""),

    ("without the engine's client the job list answers empty, and its checks never say what to "
     "install",
     "beeverforge/observability/factory_health.py",
     "    if not the_client():\n        raise RuntimeError(CLIENT_MISSING)\n",
     ""),

    ("without the engine's client the engine check says it failed instead of unknown",
     "beeverforge/observability/factory_health.py",
     "    if source.get(\"detail\") == CLIENT_MISSING:\n"
     "        return Check(name, UNKNOWN, CLIENT_MISSING, value={\"answers\": None})\n",
     ""),

    ("a map trusted at an older head is dated stale from its build, not from the first commit "
     "after the trusted reading",
     "beeverforge/knowledge/freshness.py",
     "            _, after_trusted = _behind(checkout, str(before[\"head\"]), head)\n"
     "            since = after_trusted or before.get(\"read_at\") or now\n",
     "            _, after_trusted = _behind(checkout, str(before[\"head\"]), head)\n"
     "            since = after_trusted or since\n"),

    ("a map trusted at the same head and judged stale is dated from its build",
     "beeverforge/knowledge/freshness.py",
     "        if before.get(\"trusted\") is True and before.get(\"head\"):\n",
     "        if False:\n"),
]
