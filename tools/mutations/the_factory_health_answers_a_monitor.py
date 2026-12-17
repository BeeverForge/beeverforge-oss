"""`GET /api/v1/health`: the guards a monitor relies on, each cut and seen to go red.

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

MUTATIONS = [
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
