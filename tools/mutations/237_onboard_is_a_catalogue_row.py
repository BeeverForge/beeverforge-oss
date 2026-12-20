"""#237 — `onboard` is a catalogue row, safe to run twice, and served on the worker — proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/237_onboard_is_a_catalogue_row.py

FORTY-FOUR CUTS, each required to go red:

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
 15. The worker asks about the box again before it onboards: without the refusal, a worker that is
     not its operator's own would run every source's setup and gates on its host.
 16. …and about the box it was asked for, which is the one it proves in (#587): asked about its own
     default, a `container` ask on a `worktree` worker would be refused.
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
 28. A proof on record that changed is a change of the run: unread, the first onboarding of a
     repository that declares everything would be told that nothing changed.
 29. …and the producer reads it off the record, before and after the proof.
 30. …off what the proof was proven against, not its verdict alone: a fresh proof in place of a
     stale one lifts a hold on pickup, and is a change.
 31. …and the proof step says which it was, in `recorded`.
 32. A context with nothing to commit is not committed: onboarded again within the second, on
     a repository born empty, the step would fail at `git commit` and a run with nothing to
     change would be said failed.
 33. …and a diff of generation times is nothing to commit: compared byte for byte, a context
     onboarded again after its review merged would get a second review of three timestamps.
 34. …while a file that says something else is: with the comparison gone, a source that moved
     after the merge would never be proposed again.
 35. Each event carries its run's mark: without it the journal's runs cannot be told apart.
 36. …and the mark is one per run, not per project: taken from the project's flight id, two runs
     would carry the same one.
 37. The answer names its run.
 38. An onboarding the worker did not start names its run too, in its document and its line.
 39. A defect is journaled before it is raised again, wherever it strikes: without the line, a run
     on the worker that raised in its preview or its context reads as one still going.
 40. A provider's refusal at the context step is the context's failed step: not caught there, it
     raises into `perform`, which answers `raised` and drops the remedy.
 41. …and at a preview's proposal, that repository's failed preview.
 42. …and the verb prints the context's refusal with its remedy, not "could not onboard: <the
     provider's words>".
 43. A repository's steps are journaled before its preview is asked for: journaled after, a
     preview that stops the run takes the record of what ran before it along.
 44. A run whose preview did not open is not said already onboarded.

The guards under test: `tests/test_onboard_is_a_catalogue_row.py`, for the context's re-run
safety `tests/test_onboard_builds_the_context_too.py`, for the proof record
`tests/test_onboard_proposes_a_measured_setup.py`, and for the contract's table
`tests/test_the_front_end_api_is_a_contract.py`.
"""

TEST = "tests/test_onboard_is_a_catalogue_row.py"
CONTEXT_TEST = "tests/test_onboard_builds_the_context_too.py"
SETUP_TEST = "tests/test_onboard_proposes_a_measured_setup.py"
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
                "[`skip_context`], [`estimate`], [`resume`] | onboards a project's repositories, "
                "the registry's own and "
                "each of `sources`, then its context repository (`beeverforge onboard`) |\n")

#: A repository's preview step as the loop asks for it, from `try:` to `steps.append(preview)`.
_THE_STEPS = (
    "        for done in steps:\n"
    "            asked = {\"questions\": list(outcome.questions)} if done[\"step\"] == MANIFEST "
    "and getattr(\n"
    "                outcome, \"questions\", None) else {}\n"
    "            journal.step(repo, done, **asked)\n")
_THE_PREVIEW = (
    "            _go_on(abandoned, f\"proposing the preview of {repo}\")\n"
    "            record.at(repo, PREVIEW, ran=steps)\n"
    "            record.doing(f\"{repo}: proposing its preview\")\n"
    "            try:\n"
    "                preview = _preview_step(project, repo, outcome, open_preview)\n"
    "            except Exception as exc:\n"
    "                # THE PREVIEW'S PROPOSAL ASKS THE FORGE TOO: refused there, it is this\n"
    "                # repository's failed preview, as a proposal that did not open is\n"
    "                said = _a_provider_s_refusal(exc, journal, repo,\n"
    "                                             doing=f\"propose the preview of {repo}\")\n"
    "                _tell(\"said\", f\"  ✗ preview: {said}\")\n"
    "                preview = step(PREVIEW, STEP_FAILED, said)\n"
    "            steps.append(preview)\n"
)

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
     "    return await _turning(lambda abandoned: _do_onboard(inp, abandoned),\n"
     "                          f\"onboarding {inp.project}\")",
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
     TEST + "::test_the_worker_refuses_to_prove_in_an_unbounded_box"),

    # RE-PINNED (#587): the box asked for is now the box proven in, so the cut is the other way round
    ("the worker asks about its own default box, not the one it was asked for", ACTIVITIES,
     "    why = durable_refusal(inp.sandbox)\n    if why:\n"
     "        activity.logger.warning(\"an onboarding of %s was not started on this worker: %s\",",
     "    from beeverforge.runtime.temporal.io import default_sandbox\n"
     "    why = durable_refusal(default_sandbox())\n    if why:\n"
     "        activity.logger.warning(\"an onboarding of %s was not started on this worker: %s\",",
     TEST + "::test_the_worker_onboards_in_the_box_asked_for_not_in_its_own_default"),

    ("an onboarding the worker did not start leaves no line in the journal", ONBOARD,
     "    journal.emit(\"error\", f\"the onboarding did not start: {detail}\")\n",
     "",
     TEST + "::test_the_worker_refuses_to_prove_in_an_unbounded_box"),

    ("a run where every repository failed is said already onboarded", ONBOARD,
     "    if not document.get(\"changed\") and failed:\n"
     "        return said + \"; nothing else changed\"\n",
     "",
     TEST + "::test_a_run_where_every_repository_failed_is_not_said_already_onboarded"),

    # RE-PINNED: the provider's sentence moved from the loop to `_a_provider_s_refusal`, which
    # the loop, the preview and the context step all call
    ("a provider's sentence reaches the answer and the journal unscrubbed", ONBOARD,
     "    return scrub(as_a_sentence(exc, doing=doing))\n",
     "    return as_a_sentence(exc, doing=doing)\n",
     TEST + "::test_a_credential_in_a_provider_s_refusal_reaches_neither_the_answer_nor_the_"
            "journal"),

    # RE-PINNED: the defect's line moved to `_a_provider_s_refusal` with the sentence above
    ("a defect's words are journaled unscrubbed", ONBOARD,
     "                              f\"{type(exc).__name__}: {scrub(str(exc))[:300]}\", "
     "repo=subject)\n",
     "                              f\"{type(exc).__name__}: {str(exc)[:300]}\", repo=subject)\n",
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

    ("a proof on record that changed is not read as a change of the run", ONBOARD,
     "            \"changed\": bool(getattr(outcome, \"proof_changed\", False))\n"
     "            or any(s[\"state\"] == STEP_DONE for s in steps\n",
     "            \"changed\": any(s[\"state\"] == STEP_DONE for s in steps\n",
     TEST + "::test_a_first_proof_of_a_repository_that_declares_everything_is_a_change"),

    ("the producer never says the proof on record changed", ONBOARD,
     "        out.proof_changed = _on_record(key) != stood\n",
     "",
     SETUP_TEST + "::test_a_first_proof_and_one_that_says_otherwise_change_the_record_and_a_"
                  "repeat_does_not"),

    ("the record is compared on its verdict alone", ONBOARD,
     "    return (bool(proof.ok), proof.image, proof.digest, proof.toolbox, "
     "proof.commands_hash,\n            proof.toolchain, proof.stale)\n",
     "    return (bool(proof.ok),)\n",
     SETUP_TEST + "::test_a_first_proof_and_one_that_says_otherwise_change_the_record_and_a_"
                  "repeat_does_not"),

    ("the proof step does not say whether the record changed", ONBOARD,
     "        steps.append(step(PROOF, STEP_DONE, \"proven in the box\", recorded=recorded))\n",
     "        steps.append(step(PROOF, STEP_DONE, \"proven in the box\"))\n",
     TEST + "::test_a_first_proof_of_a_repository_that_declares_everything_is_a_change"),

    ("a context with nothing to commit is committed all the same", ONBOARD,
     "        if _nothing_but_the_time(docs_clone):\n",
     "        if False:\n",
     CONTEXT_TEST + "::test_a_context_born_empty_onboarded_again_changes_nothing"),

    ("a diff of generation times is proposed", ONBOARD,
     "        if rc != 0 or _INSTANT.sub(\"\", before) != _INSTANT.sub(\"\", after):\n",
     "        if rc != 0 or before != after:\n",
     CONTEXT_TEST + "::test_a_context_onboarded_again_after_its_review_merged_changes_nothing_"
                    "and_opens_nothing"),

    ("a file that says something else is taken for a later timestamp", ONBOARD,
     "        if rc != 0 or _INSTANT.sub(\"\", before) != _INSTANT.sub(\"\", after):\n",
     "        if rc != 0:\n",
     CONTEXT_TEST + "::test_a_context_whose_source_moved_after_the_merge_is_proposed_again"),

    ("the events of a run carry no mark of it", ONBOARD,
     # RE-PINNED (#206): what the event carries is scrubbed first
     "                                data=as_typed({\"run\": self.mark, **data})))\n",
     "                                data=as_typed(dict(data))))\n",
     TEST + "::test_two_runs_are_told_apart_in_the_journal"),

    ("the mark is the project's flight id, the same for every run", ONBOARD,
     "        self.mark = secrets.token_hex(6)\n",
     "        self.mark = run\n",
     TEST + "::test_two_runs_are_told_apart_in_the_journal"),

    ("the answer does not name its run", ONBOARD,
     "        \"project\": project.name, \"run\": journal.mark,\n",
     "        \"project\": project.name, \"run\": \"\",\n",
     TEST + "::test_two_runs_are_told_apart_in_the_journal"),

    ("an onboarding the worker did not start does not name its run", ONBOARD,
     "    return {\"project\": project.name, \"run\": journal.mark, \"ok\": False, "
     "\"changed\": False,\n",
     "    return {\"project\": project.name, \"run\": None, \"ok\": False, "
     "\"changed\": False,\n",
     TEST + "::test_the_worker_refuses_to_prove_in_an_unbounded_box"),

    ("a defect is raised again with no word in the journal", ONBOARD,
     "        journal.emit(\"error\", f\"{subject}: the onboarding stopped — \"\n"
     "                              f\"{type(exc).__name__}: {scrub(str(exc))[:300]}\", "
     "repo=subject)\n",
     "",
     TEST + "::test_a_defect_on_the_worker_after_the_repositories_ends_the_journal_with_an_"
            "error"),

    ("a provider's refusal at the context step raises into `perform`", ONBOARD,
     "        except Exception as exc:\n            # THE CONTEXT ASKS THE FORGE TOO",
     "        except NotImplementedError as exc:\n            # THE CONTEXT ASKS THE FORGE TOO",
     TEST + "::test_a_provider_that_refuses_the_context_is_its_failed_step"),

    ("a provider's refusal at a preview raises into `perform`", ONBOARD,
     "            except Exception as exc:\n"
     "                # THE PREVIEW'S PROPOSAL ASKS THE FORGE TOO",
     "            except NotImplementedError as exc:\n"
     "                # THE PREVIEW'S PROPOSAL ASKS THE FORGE TOO",
     TEST + "::test_a_provider_that_refuses_a_preview_is_its_failed_step"),

    ("the verb prints a refused context without its remedy", ONBOARD,
     "        except Exception as exc:\n            # THE CONTEXT ASKS THE FORGE TOO",
     "        except NotImplementedError as exc:\n            # THE CONTEXT ASKS THE FORGE TOO",
     TEST + "::test_the_verb_names_a_provider_s_refusal_and_its_remedy_wherever_it_strikes"),

    ("a repository's steps are journaled only after its preview", ONBOARD,
     _THE_STEPS + "        if with_preview:\n" + _THE_PREVIEW
     + "            journal.step(repo, preview)\n",
     "        if with_preview:\n" + _THE_PREVIEW
     + _THE_STEPS,
     TEST + "::test_a_defect_on_the_worker_after_the_repositories_ends_the_journal_with_an_"
            "error"),

    ("a run whose preview did not open is said already onboarded", ONBOARD,
     "    failed = [r[\"repo\"] for r in repos if not r[\"ok\"] or any(\n"
     "        s[\"step\"] == PREVIEW and s[\"state\"] == STEP_FAILED for s in "
     "r.get(\"steps\") or [])]\n",
     "    failed = [r[\"repo\"] for r in repos if not r[\"ok\"]]\n",
     TEST + "::test_a_run_whose_preview_did_not_open_is_not_said_already_onboarded"),
]
