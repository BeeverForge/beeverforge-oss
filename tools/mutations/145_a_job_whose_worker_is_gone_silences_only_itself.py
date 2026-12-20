r"""A job whose worker is gone is one unread row and never a silent engine: proven by joining them.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/145_a_job_whose_worker_is_gone_silences_only_itself.py

Three claims (#145). EACH JOB'S QUESTION ENDS ON ITS OWN, and all of a read's questions end before
the read does. THE ROW SAYS that nobody could ask, and nobody takes it for a job that is stuck, at
work, or that asks nothing. THE ENGINE'S OWN SILENCE is still the engine's: a listing or a describe
that does not come opens the breaker, as before.
"""

TEST = "tests/test_a_job_whose_worker_is_gone_silences_only_itself.py"
VIEW = "beeverforge/runtime/temporal/view.py"
DEADLINES = "beeverforge/runtime/temporal/deadlines.py"
CATALOG = "beeverforge/actions/catalog.py"
PARKED = "beeverforge/product/parked.py"
TECH_LEAD = "beeverforge/techlead/conversation.py"
PANEL = "beeverforge/api/app.py"
LADDER = "beeverforge/floor/ladder.py"

MUTATIONS = [
    # ── the bounds ────────────────────────────────────────────────────────────────────────────
    ("a job's question has no bound of its own in the list", VIEW,
     "    client = _AskingJobs(client)\n    base = 'WorkflowType = \"JobWorkflow\"'\n",
     "    base = 'WorkflowType = \"JobWorkflow\"'\n"),
    ("…nor on the job's card", VIEW,
     "    client = _AskingJobs(client)\n    wf_id = job_id(project, issue)\n",
     "    client.silent = set()\n    wf_id = job_id(project, issue)\n"),
    ("…nor when a coordinator is asked", VIEW,
     "(a query miss is skipped).\"\"\"\n    client = _AskingJobs(client)\n",
     "(a query miss is skipped).\"\"\"\n"),
    ("a job may spend all that the list has", DEADLINES,
     "    return read_deadline() / 3\n", "    return read_deadline()\n"),
    ("the questions of one read have no end in common", VIEW,
     "        left = min(job_deadline(), self._until - asyncio.get_running_loop().time())\n",
     "        left = job_deadline()\n"),
    ("a job's silence opens the breaker", VIEW,
     "            self.silent.add(wf_id)\n",
     "            self.silent.add(wf_id)\n            _did_not_answer()\n"),
    ("a describe the engine does not answer is a job's silence", VIEW,
     "    async def query(self, *asked, **how):\n"
     "        return await self._asking.ask(self._wf_id, self._handle.query(*asked, **how))\n",
     "    async def query(self, *asked, **how):\n"
     "        return await self._asking.ask(self._wf_id, self._handle.query(*asked, **how))\n\n"
     "    async def describe(self, *asked, **how):\n"
     "        return await self._asking.ask(self._wf_id, self._handle.describe(*asked, **how))\n"),

    ("the question a diagnosis asks of the job opens it", CATALOG,
     "        park = await tv.ask_a_job(tv.job_handle(\n"
     "            client, project, ref).query(JobWorkflow.awaiting_action))\n",
     "        park = await tv._within(\"its failure\", tv.job_handle(\n"
     "            client, project, ref).query(JobWorkflow.awaiting_action), seconds=0.05)\n",
     "tests/test_the_whole_cause_of_a_failed_job_reaches_whoever_diagnoses_it.py"),

    # ── the row ───────────────────────────────────────────────────────────────────────────────
    ("the row does not say that nobody could ask", VIEW,
     "    row[\"unread\"] = live and wf.id in getattr(client, \"silent\", ())\n",
     "    row[\"unread\"] = False\n"),
    ("every row is marked once one is silent", VIEW,
     "    row[\"unread\"] = live and wf.id in getattr(client, \"silent\", ())\n",
     "    row[\"unread\"] = bool(getattr(client, \"silent\", ()))\n"),
    ("a job nobody could ask is called stuck", VIEW,
     "            and not row.get(\"unread\")\n", ""),
    ("the card of a silent job asks it the rest", VIEW,
     "        if out[\"unread\"]:\n", "        if False:\n"),

    # ── who reads it ──────────────────────────────────────────────────────────────────────────
    ("a diagnosis says that the silent job waits for nobody", CATALOG,
     "    if job.get(\"unread\"):\n", "    if False:\n"),
    ("a silent job is no reason to doubt that nothing waits for a merge", CATALOG,
     "        return None if not waiting and any(j.get(\"unread\") for j in mine) else waiting\n",
     "        return waiting\n"),
    ("a silent card is said not to be parked", PARKED,
     "\"parked is not known\", \", \".join(silent), name)\n        return None\n",
     "\"parked is not known\", \", \".join(silent), name)\n"),
    ("…or is left out of a list that reads as whole", PARKED,
     "\"parked is not known\", \", \".join(silent), name)\n        return None\n",
     "\"parked is not known\", \", \".join(silent), name)\n        if only:\n"
     "            return None\n"),
    ("the inbox leaves a silent job out", PANEL,
     "        if j.get(\"unread\"):\n            # WHETHER IT WAITS",
     "        if False:\n            # WHETHER IT WAITS"),
    ("no decision is said to wait over a silent job", PANEL,
     "    if not out and any(j.get(\"unread\") for j in jobs):\n", "    if False:\n"),
    ("the floor says that a silent job works", LADDER,
     " and not j.get(\"wedged\") and not j.get(\"unread\")\n", " and not j.get(\"wedged\")\n"),
    ("the floor does not say which job it could not ask", LADDER,
     "    if silent:\n        more = ", "    if False:\n        more = "),
    ("the floor says that nothing runs over a silent job", LADDER,
     "                \"it cannot say what every job is doing\" if silent else "
     "\"nothing is running\")\n", "                \"nothing is running\")\n"),
    ("…or says nothing, while the poller has not fired yet", LADDER,
     "!= \"starting\" or jobs_unread or silent):\n", "!= \"starting\" or jobs_unread):\n"),
    ("the floor promises the next card over a silent job", LADDER,
     "    elif not blocked and not jobs_unread and not silent:\n",
     "    elif not blocked and not jobs_unread:\n"),
    ("a silent job of the inbox is taken for one that needs somebody", LADDER,
     "                 and i.get(\"kind\") != UNREAD]", "                 ]"),
    ("the health says that no job waits", "beeverforge/observability/factory_health.py",
     "    if not waiting and silent:\n", "    if False:\n"),
    ("the lanes health counts a silent job as working",
     "beeverforge/observability/factory_health.py",
     "    working = [j for j in held if not waits_on_a_person(j) and not j.get(\"unread\")]\n",
     "    working = [j for j in held if not waits_on_a_person(j)]\n"),
    ("…and says it is fine when no job that answered gives an age",
     "beeverforge/observability/factory_health.py",
     "    if silent and age is None:\n", "    if False:\n"),
    ("the card of a silent job is said to be worked on", "beeverforge/runtime/card_state.py",
     "        if job.get(\"unread\"):\n", "        if False:\n"),
    ("the product's blockers are said to be all", "beeverforge/product/blockers.py",
     "        elif row.get(\"unread\"):", "        elif False:"),
    ("the roles are told that a silent job is being built", "beeverforge/runtime/lanes.py",
     "                **({\"unread\": True} if j.get(\"unread\") else {}),\n", ""),
    ("…and that its card is moving", "beeverforge/product/briefing.py",
     "            if job.get(\"unread\"):\n", "            if False:\n"),
    ("the tech lead is not told", TECH_LEAD,
     "        if j.get(\"unread\"):\n", "        if False:\n"),
]
