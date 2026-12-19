"""The whole cause of a failed job reaches whoever diagnoses it, its end kept and scrubbed.

THE CHECK: a job that failed past its retries parks with a short note and the whole text of the
error on `RunResult.failure` (`describe_whole`: the FRONT is cut when it must be, so the end
survives); the park's payload carries it; the tech lead's round reads it onto `Parked.failure` with
every credential withheld; a diagnosis asked for on demand is handed it after the note, scrubbed.
"""

TEST = "tests/test_the_whole_cause_of_a_failed_job_reaches_whoever_diagnoses_it.py"
CAUSES = "beeverforge/util/causes.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
DIAGNOSIS = "beeverforge/techlead/diagnosis.py"
VIEW = "beeverforge/runtime/temporal/view.py"
CATALOG = "beeverforge/actions/catalog.py"
MODEL = "beeverforge/product/model.py"

MUTATIONS = [
    ("a long error is cut at its end, so the reason is lost", CAUSES,
     '    return "…" + kept.lstrip()\n',
     '    return "…" + text[:max(1, limit - 1)].rstrip()\n'),
    ("a cut error does not say it begins late", CAUSES,
     '    return "…" + kept.lstrip()\n',
     '    return kept.lstrip()\n'),
    ("a failed job's park carries no whole cause", WORKFLOW,
     "        failure=describe_whole(exc, limit=FAILURE_MAX),\n",
     "        failure=\"\",\n"),
    ("the whole cause is cut as short as the sentence for people", WORKFLOW,
     "        failure=describe_whole(exc, limit=FAILURE_MAX),\n",
     "        failure=describe(exc, limit=150),\n"),
    ("the park's payload leaves the whole cause out", WORKFLOW,
     '                        "failure": result.failure or "",\n',
     '                        "failure": "",\n'),
    ("the round reads the whole cause without withholding a credential", ACTIVITIES,
     '    return scrubbed(whole) if whole else ""\n',
     '    return whole\n'),
    ("the round does not read the park's whole cause", ACTIVITIES,
     '                             failure=_scrubbed_failure(state.get("failure"))))\n',
     '                             failure=""))\n'),
    ("the diagnosis a park triggers is handed the note alone", WORKFLOW,
     '                                          failure=parked.failure or ""),\n',
     '                                          failure=""),\n'),
    ("the diagnosis a park triggers reads the note alone", ACTIVITIES,
     "with_the_whole_cause(inp.note, inp.failure),",
     'with_the_whole_cause(inp.note, ""),'),
    ("the diagnosis is handed the whole cause with its credentials", DIAGNOSIS,
     "{scrubbed(whole)}\"\n",
     "{whole}\"\n"),
    ("the diagnosis asked for on demand is handed the note alone", CATALOG,
     "await _the_whole_failure_of(client, found.name, ref)),",
     '""),'),
    ("the panel's job list is handed the whole failure", VIEW,
     "            act = _without_the_failure(await handle.query(JobWorkflow.awaiting_action))\n",
     "            act = await handle.query(JobWorkflow.awaiting_action)\n",
     "tests/test_the_whole_text_of_a_failure_is_not_handed_to_the_panel.py"),
    ("the on-demand diagnosis does not ask the job for the whole failure", CATALOG,
     '    return str((park or {}).get("failure") or "") if isinstance(park, dict) else ""\n',
     '    return ""\n'),
    ("a cut may fall inside a credential, leaving a piece the scrub does not know", CAUSES,
     '    if text[-len(kept) - 1] != "\\n":',
     "    if False:"),
    ("a space is read as a clean start, so a value cut from its label is kept", CAUSES,
     '    if text[-len(kept) - 1] != "\\n":',
     "    if not text[-len(kept) - 1].isspace():"),
    ("the words dropped are not followed on while they end in a label", CAUSES,
     "            while drop < len(words) and _ends_in_a_label(",
     "            while False and _ends_in_a_label("),
    ("a cut with no whitespace keeps the text instead of nothing", CAUSES,
     '            kept = kept[words[drop].start():] if drop < len(words) else ""\n',
     "            kept = kept[words[drop].start():] if drop < len(words) else kept\n"),
    ("a job that cannot be asked is read as having no failure", CATALOG,
     "        return None\n    return str(",
     '        return ""\n    return str('),
    ("a failure that could not be read is not said to the diagnosis", DIAGNOSIS,
     "    if failure is None:\n",
     "    if False:\n"),
    ("the note reaches the diagnosis with its credentials", DIAGNOSIS,
     "    note = scrubbed(note) if note else note\n",
     "    note = note\n"),
    ("a private key's block is not withheld", MODEL,
     "        text = _PEM_BLOCK.sub(WITHHELD_CREDENTIAL, text)\n",
     "        text = text\n", "tests/test_a_private_key_is_withheld_wherever_credentials_are.py"),
    ("a key whose begin was cut away is not withheld up to its end line", MODEL,
     "        text = _PEM_TAIL.sub(WITHHELD_CREDENTIAL, text)\n",
     "        text = text\n", "tests/test_a_private_key_is_withheld_wherever_credentials_are.py"),
    ("a run of base64 lines is not withheld", MODEL,
     '    text = _BASE64_LINES.sub(WITHHELD_CREDENTIAL + "\\n", text)\n',
     "    text = text\n", "tests/test_a_private_key_is_withheld_wherever_credentials_are.py"),
    ("two lines are taken for a key", MODEL,
     "{60,76}={0,2}[ \\t]*(?:\\r?\\n|\\Z)){3,}",
     "{60,76}={0,2}[ \\t]*(?:\\r?\\n|\\Z)){2,}",
     "tests/test_a_private_key_is_withheld_wherever_credentials_are.py"),
    ("a line ending in a carriage return is no line of a key", MODEL,
     "{0,2}[ \\t]*(?:\\r?\\n|\\Z)){3,}", "{0,2}[ \\t]*(?:\\n|\\Z)){3,}",
     "tests/test_a_private_key_is_withheld_wherever_credentials_are.py"),
    ("the on-demand read of the failure waits for ever", CATALOG,
     # RE-PINNED (#145): bounded as a job's question, whose silence is not the engine's
     "        park = await tv.ask_a_job(tv.job_handle(\n"
     "            client, project, ref).query(JobWorkflow.awaiting_action))\n",
     "        park = await tv.job_handle(client, project, ref).query("
     "JobWorkflow.awaiting_action)\n"),
]
