"""The panel counts each conflict with the base by what ended it (#1303) — proven by breaking it.

THE CLAIMS. The worker and the attended driver write each record, once per attempt, and the panel
and the command line say the count of their own project.
"""

TEST = "tests/test_the_panel_counts_each_conflict_by_what_ended_it.py"
COUNTED = f"{TEST}::test_the_project_is_told_how_many_there_were_and_how_each_ended"

ROWS = "beeverforge/observability/job_record.py"
COUNT = "beeverforge/observability/autonomy.py"
ADR = "docs/adr/0003-autonomous-merge-on-current-base.md"

MUTATIONS = [
    ("the worker writes none", "beeverforge/runtime/temporal/activities.py",
     "    if getattr(result, \"conflicts\", None):\n", "    if False:\n", COUNTED),

    ("an attempt recorded again counts twice", ROWS,
     "                sink.record_if_absent(row, key=f\"conflict#{issue}#{event_id}#{n}\")",
     "                sink.record(row)", COUNTED),

    ("another project's conflicts are counted", COUNT,
     "    conflicts = Counter(str(r.get(\"state\") or \"\") for r in mine\n",
     "    conflicts = Counter(str(r.get(\"state\") or \"\") for r in list(records)\n", COUNTED),

    ("the attended driver writes none", "beeverforge/cli.py",
     "    record_conflicts(project=view.name, issue=str(issue), conflicts=result.conflicts,\n",
     "    record_conflicts(project=view.name, issue=str(issue), conflicts=[],\n",
     f"{TEST}::test_the_attended_driver_records_them_too"),

    ("the merge watch conflict pass skips the worker that writes its rows",
     "beeverforge/runtime/temporal/activities.py",
     "        lambda: _the_worker_applies(inp.project, inp.issue, applied,\n"
     "                                    _run_conflict_pass(inp, run_id)),\n",
     "        lambda: _run_conflict_pass(inp, run_id),\n",
     f"{TEST}::test_the_merge_watch_conflict_pass_goes_through_the_worker_that_writes_its_rows"),

    ("the door guard forgets that a conflict is not a product turn's write",
     "tests/test_every_door_a_write_goes_through_counts_it_on_the_turn.py",
     '    ("observability/job_record.py", "record_conflicts"):\n'
     '        "a conflict with the base, recorded by the driver that ran the job",\n',
     "",
     "tests/test_every_door_a_write_goes_through_counts_it_on_the_turn.py"),

    ("a conflict whose step raised has no words",
     "beeverforge/techlead/voice.py",
     '    "ended.person": {"en": "a question to a person", "pt-BR": "uma pergunta a uma pessoa"},\n'
     '    "ended.failed": {"en": "a step that raised", "pt-BR": "uma etapa que deu erro"},\n',
     '    "ended.person": {"en": "a question to a person", "pt-BR": "uma pergunta a uma pessoa"},\n',
     f"{TEST}::test_every_way_a_conflict_ends_has_its_words"),

    ("the table leaves out the ending a raised step writes", COUNT,
     'CONFLICT, ENDINGS = "conflict", ("merge", "derived", "pass", "repair", "again", "stopped", '
     '"person",\n                                   "failed")',
     'CONFLICT, ENDINGS = "conflict", ("merge", "derived", "pass", "repair", "again", "stopped", '
     '"person")',
     f"{TEST}::test_every_way_a_conflict_ends_has_its_words"),

    ("a raised step is closed as a person", "beeverforge/orchestrator/conflict_record.py",
     '                met.ended = "failed" if raised else _ended(met, held)',
     '                met.ended = "person" if raised else _ended(met, held)',
     f"{TEST}::test_every_way_a_conflict_ends_has_its_words"),

    ("the integrator pass is counted as an ordinary repair",
     "beeverforge/orchestrator/machine.py",
     '            self._count(rep, "conflict_repair")',
     '            self._count(rep, "repair")',
     f"{TEST}::test_the_integrator_pass_is_counted_as_conflict_repair"),

    ("the ADR says a conflict is recorded twice", ADR,
     "  gates, its cost and its time (`contracts.ConflictRecord`). The card's journal carries the "
     "line, and\n"
     "  the project's panel and `beeverforge autonomy` count them by what ended them.\n",
     "  gates, its cost and its time (`contracts.ConflictRecord`). The card's journal carries the "
     "line.\n"
     "  gates, its cost and its time (`contracts.ConflictRecord`). The card's journal carries the "
     "line, and\n"
     "  the project's panel and `beeverforge autonomy` count them by what ended them.\n",
     f"{TEST}::test_the_adr_records_the_bullet_once"),

    ("the docstring counts five repair roles when there are six", COUNT,
     "the executor and the six repair roles",
     "the executor and the five repair roles",
     f"{TEST}::test_the_autonomy_docstring_names_the_repair_roles_it_has"),
]
