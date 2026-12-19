"""The panel counts each conflict with the base by what ended it (#1303) — proven by breaking it.

THE CLAIMS. The worker and the attended driver write each record, once per attempt, and the panel
and the command line say the count of their own project.
"""

TEST = "tests/test_the_panel_counts_each_conflict_by_what_ended_it.py"
COUNTED = f"{TEST}::test_the_project_is_told_how_many_there_were_and_how_each_ended"

ROWS = "beeverforge/observability/job_record.py"
COUNT = "beeverforge/observability/autonomy.py"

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

    ("the door guard forgets that a conflict is not a product turn's write",
     "tests/test_every_door_a_write_goes_through_counts_it_on_the_turn.py",
     '    ("observability/job_record.py", "record_conflicts"):\n'
     '        "a conflict with the base, recorded by the driver that ran the job",\n',
     "",
     "tests/test_every_door_a_write_goes_through_counts_it_on_the_turn.py"),
]
