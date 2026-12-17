"""Asked for the evidence that a card's tests pass, the factory gives the run, its commit, the tests
and their results — proven by breaking it.

THE CLAIMS:

  1. **A test's result is its own**, found by its name however the runner writes it, the worst of
     its cases; a check that passed is said as that.
  2. **The newest run on the default branch that contains the merge comes first**, and only one
     that contains it.
  3. **What could not be read is said**, never as "there is none" or "it published none".
  4. **A run is offered, never made**: only when none holds the results, never one that deploys,
     after a yes of who may, once, and its result is told.
"""

TEST = "tests/test_the_evidence_that_a_cards_tests_pass_is_given_with_its_run.py"
ENGINE = "tests/test_the_pipeline_a_person_asked_for_is_watched_and_told.py"

EVIDENCE = "beeverforge/runtime/test_evidence.py"
RUN = "beeverforge/runtime/temporal/card_tests.py"
ADO = "beeverforge/adapters/forge/azure_devops.py"
GITHUB = "beeverforge/adapters/forge/github.py"
JUNIT = "beeverforge/util/junit.py"
PO = "beeverforge/product/engine.py"
TL = "beeverforge/techlead/conversation.py"

MUTATIONS = [
    # ── 1. a test's own result ─────────────────────────────────────────────────────────────────
    ("a test is any test whose name holds its name", EVIDENCE,
     "    if not any(_pieces(name)[-len(asked):] == asked\n",
     "    if not any(set(asked) <= set(_pieces(name))\n"),

    ("a case of a test is another test", EVIDENCE,
     "for name in (str(result), _A_CASE.sub(\"\", str(result)))", "for name in (str(result),)"),

    ("a file's own dots hide it", EVIDENCE,
     "    of_its_file = bool(stem) and stem <= set(there)\n",
     "    of_its_file = bool(stem) and \".\".join(sorted(stem)) in there\n"),

    ("a test of the same name in another file is the one named", EVIDENCE,
     "    return of_its_file or not stem or set(there) <= set(asked) or not _says_a_file(result)\n",
     "    return True\n"),

    ("a run nobody could place is left out in silence", EVIDENCE,
     "        unsure = True\n", "        unsure = False\n"),

    ("one case that passed hides the one that failed", EVIDENCE,
     "for w in (FAILED, PASSED, SKIPPED) if w in mine", "for w in (PASSED, FAILED, SKIPPED) if w in mine"),

    ("a check that passed is each test's own result", EVIDENCE,
     "        return WITH_ITS_CHECK if all(", "        return PASSED if all("),

    ("a failed test nobody named is not said", EVIDENCE,
     "    if others:\n", "    if False:\n"),

    ("an earlier attempt's checks are given", EVIDENCE,
     "            last[name] = (PASSED if", "            last[name] = last.get(name) or (PASSED if"),

    # ── 2. which run ───────────────────────────────────────────────────────────────────────────
    ("a run from before the merge carries the change", EVIDENCE,
     "        if inside:\n", "        if True:\n"),

    ("a run still going is the evidence", EVIDENCE,
     "        if run.get(\"status\") == \"pending\" or not run.get(\"sha\"):\n",
     "        if not run.get(\"sha\"):\n"),

    # ── 3. what could not be read ──────────────────────────────────────────────────────────────
    ("there is none, where something could not be read", EVIDENCE,
     "        said.append(words[\"none_read\"] if evidence.unread else words[\"none\"])\n",
     "        said.append(words[\"none\"])\n"),

    ("an engine that did not answer is not said", EVIDENCE,
     "        could_not(\"engine\", exc)\n", "        pass\n"),

    ("a run that could not be read is left out in silence", EVIDENCE,
     "                could_not(\"pipeline\", f\"run {run} could not be read\")\n", ""),

    ("results that could not be read are no results", EVIDENCE,
     "    if run.counts is None:\n        counts = words[\"results_unread\"]\n",
     "    if run.counts is None:\n        counts = words[\"no_results\"]\n"),

    ("a report nobody could open is a run that published none", GITHUB,
     "            if held is None:\n                log.warning(\"the artefact %r",
     "            if held is None:\n                return []\n                log.warning(\"the artefact %r"),

    ("a report that declares an entity is read", JUNIT,
     "    if _DECLARES.search(report):\n", "    if False:\n"),

    ("a failed test of a report passed", JUNIT,
     "inside & {\"failure\", \"error\"}", "inside & {\"error\"}"),

    ("a build's failed test is skipped", ADO,
     "_OUTCOMES = {\"passed\": \"passed\", \"failed\": \"failed\",",
     "_OUTCOMES = {\"passed\": \"passed\","),

    # ── 4. the run a person may ask for ────────────────────────────────────────────────────────
    ("a pipeline that deploys is run for evidence", EVIDENCE,
     "if r.name and r.name.casefold() != deploys), \"\")\n", "if r.name), \"\")\n"),

    ("a run is offered for what is already held", EVIDENCE,
     "        return bool(self.pipeline) and not self.whole\n", "        return bool(self.pipeline)\n"),

    ("the run starts without a yes", PO,
     "    ask = test_evidence.say(\"ask\", ex.lang)\n",
     "    ask = test_evidence.say(\"ask\", ex.lang)\n"
     "    test_evidence.start(ex.project, evidence.card, pipeline=\"\", branch=\"\", by=\"\")\n"),

    ("who may not say yes is asked for one", PO,
     "if one.offers), None) if may_run else None\n", "if one.offers), None)\n"),

    ("the Tech Lead stages a run its asker may not start", TL,
     "if one.offers), \"\") if may_run else \"\"\n", "if one.offers), \"\")\n"),

    ("the run there was before is taken for the one asked for", RUN,
     "        return new if new and new != inp.before and done else \"\"\n",
     "        return new if new and done else \"\"\n", ENGINE),

    ("a run still going is told as ended", RUN,
     "        return new if new and new != inp.before and done else \"\"\n",
     "        return new if new and new != inp.before else \"\"\n", ENGINE),
]
