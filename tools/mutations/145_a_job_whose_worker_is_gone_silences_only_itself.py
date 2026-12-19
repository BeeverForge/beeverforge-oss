r"""A job whose worker is gone is one unread row and never a silent engine: proven by joining them.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/145_a_job_whose_worker_is_gone_silences_only_itself.py

Three claims (#145). EACH JOB'S QUESTION ENDS ON ITS OWN, and all of a read's questions end before
the read does. THE ROW SAYS that nobody could ask, and nobody takes it for a job that is stuck, or
that asks nothing. THE ENGINE'S OWN SILENCE is still the engine's: a listing or a describe that
does not come opens the breaker, as before.
"""

TEST = "tests/test_a_job_whose_worker_is_gone_silences_only_itself.py"
VIEW = "beeverforge/runtime/temporal/view.py"
DEADLINES = "beeverforge/runtime/temporal/deadlines.py"
CATALOG = "beeverforge/actions/catalog.py"
PARKED = "beeverforge/product/parked.py"
TECH_LEAD = "beeverforge/techlead/conversation.py"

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
     "        if only:\n            return None\n    return parked_of(",
     "    return parked_of("),
    ("the tech lead is not told", TECH_LEAD,
     "        if j.get(\"unread\"):\n", "        if False:\n"),
]
