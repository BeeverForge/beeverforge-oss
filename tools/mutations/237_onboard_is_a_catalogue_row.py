"""#237 — `onboard` is a catalogue row, safe to run twice, and served on the worker — proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/237_onboard_is_a_catalogue_row.py

TWENTY-SEVEN CUTS, each required to go red:

  1. A pull request a second run finds open is said `already`: read as a change of this run, the
     second onboarding would report that it opened what it only found — the re-run safety, cut.
  2. A preview proposal a second run finds open is said `already`, the same cut on the preview.
  3. A context the second run found proposed is not a change: forced, `changed` lies.
  4. One flight per project: an id drawn fresh per ask, a second ask while one runs would start a
     second onboarding of the same repositories instead of joining it.
  5. The worker serves the activity the workflow runs: dropped from `WORKER_ACTIVITIES`, the
     workflow would schedule an activity no worker takes.
  6. The worker serves the workflow: dropped from `main()`'s list, the row's start would sit on
     the queue with nothing to run it.
  7. The worker's onboarding heartbeats: run without `_turning`, a worker that dies mid-onboarding
     is noticed at the run's ceiling, not within `onboard.ONBOARD_HEARTBEAT`.
  8. A manifest proposed and not merged is said proposed: read as this run's work, a second run
     would say it did what it only found open.
  9. A preview proposal is opened only in the name of a person who asked: an opener handed to an
     ask that names nobody, the worker would open one on its own account.
 10. A box the worker cannot prove in is refused before anything starts: without the `if why:`
     return, a remote, unbounded or unknown box would be answered `running` and fail on the
     worker where nobody reads it.
 11. A context review a second run finds open is returned, never force-pushed over — the re-run
     safety of the context step, cut where the port's answer is read.
 12. The context's own `changed` is read: a run whose only change is the context would say that
     nothing changed.
 13. The verb answers a usage refusal with exit 2: read as a failure, a malformed --source would
     exit 1 like a repository that did not finish.
 14. The box an ask does not name is the deployment's: read as `container`, a deployment whose
     box is `worktree` would be asked about a box nothing proves in, and answered `running`.
 15. The worker asks about its own box before it onboards: without the refusal, a worker whose
     box bounds nothing would run every source's setup and gates on its host.
 16. …and about the box it proves in, not the one the row stamped: asked about the stamp, a
     `container` ask on a `worktree` worker would pass.
 17. The worker's refusal is the journal's last line: without it, a run that did not start reads
     as one still going.
 18. A run where every repository failed is not said already onboarded.
 19. A provider's sentence is scrubbed before it reaches the answer and the journal.
 20. A defect's words are scrubbed before they are journaled.
 21. The context step reports a push as a change: the producer of what cut 12 reads.
 22. A provider's refusal is said at the read, the rest not reached: read through `steps_of`, a
     repository that was never cloned would be said cloned.
 23. A refusal that ends on a list is ended before "Nothing was started.".
 24. The journal is written where the events route of the project reads it: under another name,
     the address the row answers would serve nothing.
 25. The front-end contract lists `onboard` beside `box_prove`: without its row, a screen of one's
     own is written against a document that does not say the row exists.
 26. …and what the contract says a row takes is the catalogue's: a parameter the document drops is
     one a front end never learns it may send.
 27. …with the optional ones in brackets: `sources` written as required would have every ask
     that names none look malformed.

The guards under test: `tests/test_onboard_is_a_catalogue_row.py`, for the context's re-run
safety `tests/test_onboard_builds_the_context_too.py`, and for the contract's table
`tests/test_the_front_end_api_is_a_contract.py`.
"""

TEST = "tests/test_onboard_is_a_catalogue_row.py"
CONTEXT_TEST = "tests/test_onboard_builds_the_context_too.py"
CONTRACT_TEST = ("tests/test_the_front_end_api_is_a_contract.py"
                 "::test_the_contract_lists_the_two_rows_that_make_a_project_runnable_and_what_"
                 "they_take")

ONBOARD = "beeverforge/onboarding/onboard.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKER = "beeverforge/runtime/temporal/worker.py"
CATALOGUE = "beeverforge/actions/catalog.py"
CLI = "beeverforge/cli.py"
CONTRACT = "docs/reference/the-front-end-api.md"

#: The contract's row for `onboard`, as the document writes it.
_ONBOARD_ROW = ("| `onboard` | `project`, [`sources`], [`with_preview`], [`sandbox`], "
                "[`skip_context`] | onboards a project's repositories, the registry's own and "
                "each of `sources`, then its context repository (`beeverforge onboard`) |\n")

MUTATIONS = [
    ("a pull request found open is said as one this run opened", ONBOARD,
     "    if pr and getattr(out, \"existed\", False):\n",
     "    if pr and False:\n",
     TEST + "::test_running_it_twice_changes_nothing_the_second_time_and_says_so"),

    ("a preview proposal found open is said as one this run opened", ONBOARD,
     "    return step(PREVIEW, STEP_ALREADY if proposed.existed else STEP_DONE, where)",
     "    return step(PREVIEW, STEP_DONE, where)",
     TEST + "::test_with_preview_each_repository_proposes_its_preview_once"),

    ("a context found proposed is said as changed", ONBOARD,
     "                   \"changed\": bool(made.created or made.changed)}",
     "                   \"changed\": True}",
     TEST + "::test_running_it_twice_changes_nothing_the_second_time_and_says_so"),

    ("every ask is its own flight", ONBOARD,
     "    return \"onboard-\" + hashlib.sha256(project_name.encode()).hexdigest()",
     "    return \"onboard-\" + __import__(\"uuid\").uuid4().hex",
     TEST + "::test_a_second_ask_while_a_run_is_going_answers_the_same_handle"),

    ("the worker no longer serves the onboarding's activity", WORKER,
     "    # #237 — one project's repositories onboarded when somebody asks through the `onboard` "
     "row\n    onboard_product,\n",
     "",
     TEST + "::test_the_worker_serves_the_onboarding"),

    ("the worker no longer serves the onboarding's workflow", WORKER,
     "                   # an asked onboarding, one flight per project (#237)\n"
     "                   OnboardWorkflow,\n",
     "",
     TEST + "::test_the_worker_serves_the_onboarding"),

    ("the activity onboards without heartbeating", ACTIVITIES,
     "    return await _turning(lambda _abandoned: _do_onboard(inp), "
     "f\"onboarding {inp.project}\")",
     "    return await asyncio.to_thread(_do_onboard, inp)",
     TEST + "::test_the_worker_s_run_heartbeats_while_it_goes"),

    ("a manifest found proposed is said as one this run read", ONBOARD,
     "    elif pr and getattr(out, \"existed\", False):\n        steps.append(step(MANIFEST, "
     "STEP_SKIPPED,",
     "    elif False:\n        steps.append(step(MANIFEST, STEP_SKIPPED,",
     TEST + "::test_a_manifest_proposed_and_not_merged_is_said_proposed_on_the_second_run"),

    ("an ask that names nobody is handed an opener", CATALOGUE,
     "    if not (getattr(by, \"id\", \"\") or \"\").strip() or by.id == \"worker\":\n"
     "        return None\n",
     "",
     TEST + "::test_the_worker_proposes_a_preview_only_as_the_person_who_asked"),

    ("a box the worker cannot prove in is answered running", CATALOGUE,
     "    if why:\n        return refused(INVALID, f\"{onboard.as_a_whole_sentence(why)} "
     "Nothing was started.\",\n                       project=found.name, sandbox=box_kind)\n"
     "    client, bad_engine = await _connected()\n    if bad_engine:\n        return bad_engine\n"
     "    from beeverforge.runtime.temporal import TASK_QUEUE\n"
     "    from beeverforge.runtime.temporal.io import OnboardInput\n",
     "    client, bad_engine = await _connected()\n    if bad_engine:\n        return bad_engine\n"
     "    from beeverforge.runtime.temporal import TASK_QUEUE\n"
     "    from beeverforge.runtime.temporal.io import OnboardInput\n",
     TEST + "::test_away_from_the_shell_a_box_the_worker_cannot_prove_in_is_refused"),

    ("an open context review is pushed over on a second run", ONBOARD,
     "        if pushed_already.strip():\n",
     "        if False:\n",
     CONTEXT_TEST + "::test_an_open_context_review_is_found_not_force_pushed_over"),

    ("the context's own change is not read", ONBOARD,
     "                   \"changed\": bool(made.created or made.changed)}",
     "                   \"changed\": bool(made.created)}",
     TEST + "::test_a_run_whose_only_change_is_the_context_says_it_changed"),

    ("a usage refusal exits as a failure", CLI,
     "        typer.echo(f\"✗ {outcome.message}\")\n"
     "        raise typer.Exit(2 if outcome.code in (INVALID, NOT_FOUND) else 1)\n"
     "    outcomes = outcome.data.get(\"repos\")",
     "        typer.echo(f\"✗ {outcome.message}\")\n"
     "        raise typer.Exit(1)\n"
     "    outcomes = outcome.data.get(\"repos\")",
     TEST + "::test_the_verb_refuses_a_malformed_source_and_exits_2"),

    ("an ask that names no box is asked about `container`, whatever the deployment runs",
     CATALOGUE,
     "    box_kind = (sandbox or \"\").strip().lower() or default_sandbox()\n"
     "    if onboard.here() is not None:\n",
     "    box_kind = (sandbox or \"\").strip().lower() or \"container\"\n"
     "    if onboard.here() is not None:\n",
     TEST + "::test_on_a_worktree_deployment_an_ask_naming_no_box_is_refused"),

    ("the worker onboards in a box that bounds nothing", ACTIVITIES,
     "        return onboard.not_started(project, why)\n",
     "        pass\n",
     TEST + "::test_the_worker_refuses_to_prove_in_its_own_unbounded_box"),

    ("the worker asks about the box the row stamped, not the one it proves in", ACTIVITIES,
     "    why = durable_refusal(default_sandbox())\n    if why:\n"
     "        activity.logger.warning(\"an onboarding of %s was not started on this worker: %s\",",
     "    why = durable_refusal(inp.sandbox)\n    if why:\n"
     "        activity.logger.warning(\"an onboarding of %s was not started on this worker: %s\",",
     TEST + "::test_the_worker_refuses_to_prove_in_its_own_unbounded_box"),

    ("an onboarding the worker did not start leaves no line in the journal", ONBOARD,
     "    _Journal(project, workflow_id(project.name)).emit(\n"
     "        \"error\", f\"the onboarding did not start: {detail}\")\n",
     "",
     TEST + "::test_the_worker_refuses_to_prove_in_its_own_unbounded_box"),

    ("a run where every repository failed is said already onboarded", ONBOARD,
     "    if not document.get(\"changed\") and failed:\n"
     "        return said + \"; nothing else changed\"\n",
     "",
     TEST + "::test_a_run_where_every_repository_failed_is_not_said_already_onboarded"),

    ("a provider's sentence reaches the answer and the journal unscrubbed", ONBOARD,
     "                                  detail=scrub(as_a_sentence(exc, "
     "doing=f\"onboard {repo}\")))",
     "                                  detail=as_a_sentence(exc, doing=f\"onboard {repo}\"))",
     TEST + "::test_a_credential_in_a_provider_s_refusal_reaches_neither_the_answer_nor_the_"
            "journal"),

    ("a defect's words are journaled unscrubbed", ONBOARD,
     "                                      f\"{type(exc).__name__}: {scrub(str(exc))[:300]}\",",
     "                                      f\"{type(exc).__name__}: {str(exc)[:300]}\",",
     TEST + "::test_a_credential_in_a_defect_s_words_never_reaches_the_journal"),

    ("the context step never reports a push as a change", ONBOARD,
     "        out.changed = True  # pushed: the review request below is the ceremony, not the "
     "change\n",
     "",
     CONTEXT_TEST + "::test_a_context_this_run_pushed_is_a_change_and_one_found_open_is_not"),

    ("a provider's refusal is read as a repository that was cloned", ONBOARD,
     "            steps = _refused_by_the_provider(outcome.detail)\n",
     "            steps = steps_of(outcome)\n",
     TEST + "::test_a_provider_s_refusal_is_said_at_the_read_and_nothing_is_said_cloned"),

    ("an unknown box's refusal runs into the sentence after it", CATALOGUE,
     "        return refused(INVALID, f\"{onboard.as_a_whole_sentence(why)} "
     "Nothing was started.\",",
     "        return refused(INVALID, f\"{why} Nothing was started.\",",
     TEST + "::test_an_unknown_box_is_refused_in_two_whole_sentences"),

    ("the journal is written where the events route does not read it", ONBOARD,
     "            self.sink = journal_for(events_file(project, ONBOARDING))\n",
     "            self.sink = journal_for(events_file(project, ONBOARDING + \"-run\"))\n",
     TEST + "::test_the_journal_is_served_where_the_row_says_it_is"),

    ("the contract no longer lists `onboard`", CONTRACT, _ONBOARD_ROW, "", CONTRACT_TEST),

    ("the contract drops a parameter the row takes", CONTRACT,
     _ONBOARD_ROW, _ONBOARD_ROW.replace(", [`skip_context`]", ""), CONTRACT_TEST),

    ("the contract says `sources` is required", CONTRACT,
     _ONBOARD_ROW, _ONBOARD_ROW.replace("[`sources`]", "`sources`"), CONTRACT_TEST),
]
