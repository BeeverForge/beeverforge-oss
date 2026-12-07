"""#641 — the floor, jobs, attention and decisions are published through the sink by one rule, and
every way it can publish what did not change, read what it was not asked to, or draw "could not
be read" as "empty" is red.

Run:  .venv/bin/python tools/mutate.py \\
          tools/mutations/641_the_floor_jobs_attention_and_decisions_are_published_through_the_sink.py

The hash and the cadence (rows 1-4): an unchanged body offered again, a publication the sink
refused remembered as landed, the cadence ignored, a burst reading each time. The marker (rows
5-6): an unreadable read published as an empty body, a read that raises raising. The capability
(rows 7-8): a sink that does not take the model read for or given it. Isolation (rows 9-10): one
model's publication reading the others, a call queued behind a read paying for another. The panel's
own shape (rows 11-14): each model published from something other than its route. The cadence's
source and the action hook (rows 15-18): the board's poll_seconds ignored, a refused action
announced, a listener that raises failing the action, the panel told when it is only imported.
"""

TEST = "tests/test_the_floor_jobs_attention_and_decisions_are_published_through_the_sink.py"

PM = "beeverforge/observability/panel_models.py"
APP = "beeverforge/api/app.py"
ACT = "beeverforge/actions/__init__.py"
PUB = "beeverforge/observability/publication.py"

MUTATIONS = [
    # ── the hash and the cadence ────────────────────────────────────────────────────────────────
    ("every read is offered again, changed or not", PUB,
     "        return [row for row in rows if self.hashes.get(row.key) != row.hash]\n",
     "        return list(rows)\n"),

    ("a publication the sink did not take is remembered as published", PM,
     "    if something and not publish(sink, pub, state):\n",
     "    if False:\n"),

    ("the cadence is ignored: every round reads", PM,
     "        if not force and self._inside_cadence(state, now, every):\n",
     "        if False:\n"),

    ("a round that reads is not remembered, so a burst reads every time", PM,
     '        state.data["last_round"] = now.isoformat()\n',
     "        pass\n"),

    # ── the marker ──────────────────────────────────────────────────────────────────────────────
    ("a read that could not be made is published as an empty body", PM,
     "        unreadable = body is None\n",
     "        unreadable = False\n        body = [] if body is None else body\n"),

    ("a reader that raises takes the publisher down", PM,
     "        except Exception as exc:  # a"
     " read that raises is a read that could not be made\n",
     "        except KeyboardInterrupt as exc:\n"),

    # ── the capability ──────────────────────────────────────────────────────────────────────────
    ("a sink that does not take the model is read for it anyway", PM,
     "            if not takes(sink, name):\n",
     "            if False:\n"),

    ("a sink that does not take the model is given it", PM,
     "            if not takes(sink, name):\n                said[na"
     "me] = \"the sink does not take it\"\n                continue\n",
     "            pass\n"),

    # ── isolation ───────────────────────────────────────────────────────────────────────────────
    ("one model's publication reads every model", PM,
     "        names = [only] if only else list(self.models)\n",
     "        names = list(self.models)\n"),

    ("a call queued behind a read is not served by it: every caller reads", PM,
     "        if self._started[model.name] > seen:\n",
     "        if False:\n"),

    ("an action forces the floor's read", PM,
     "force=force and name not in WITHIN_CADENCE,",
     "force=force,"),

    ("the cadence is not the one looked up for the round", PM,
     "        every = self.last_cadence = self.cadence_seconds()\n",
     "        every = self.last_cadence = 0\n"),

    ("the state directory is remembered for the whole process", PM,
     "        state_dir = Path(self.state_dir() if callable(self.state_dir) else self.state_dir)\n",
     "        state_dir = getattr(self, '_dir', None) or Path(\n"
     "            self.state_dir() if callable(self.state_dir) else self.state_dir)\n"
     "        self._dir = state_dir\n"),

    # ── the panel's own shape ───────────────────────────────────────────────────────────────────
    ("the floor is published from something other than its route", APP,
     "        return await _body_of(lambda: floor_state(), read_models.FloorRead)\n",
     "        return await _body_of(lambda: {}, read_models.FloorRead)\n"),

    ("the jobs are published from something other than the jobs route", APP,
     "        return await _body_of(lambda: asyncio.t"
     "o_thread(list_jobs), read_models.JournalJobs)\n",
     "        return await _body_of(lambda: [], read_models.JournalJobs)\n"),

    ("attention is published from the jobs route, unfiltered", APP,
     "        return await _body_of(lambda: attention(), read_models.JournalJobs)\n",
     "        return await _body_of(lambda: list_jobs(), read_models.JournalJobs)\n"),

    ("a refused route is published as an empty list", APP,
     "                    getattr(route, \"__name__\", \""
     "a route\"), str(exc)[:160])\n        return None\n",
     "                    getattr(route, \"__name__\", "
     "\"a route\"), str(exc)[:160])\n        return []\n"),

    # ── the cadence's source and the action hook ────────────────────────────────────────────────
    ("the board's poll_seconds is not the cadence", PM,
     "    return min(found) if found else UNWATCHED_SECONDS\n",
     "    return UNWATCHED_SECONDS\n"),

    ("a refused action announces itself", ACT,
     "    if not outcome.ok:\n        return\n    for listener in list(_listeners):",
     "    for listener in list(_listeners):"),

    ("a listener that raises fails the action", ACT,
     "        except Exception as exc:  #"
     " telling who is listening never fails the action\n",
     "        except KeyboardInterrupt as exc:\n"),

    ("the panel is told of actions when it is only imported", APP,
     "    actions.on_performed(_publish_after)\n    try:\n",
     "    try:\n"),
]
