"""#874, proven by breaking it — a card is not started while a card it `depends_on` is open.

THE CLAIMS:

  1. A prerequisite that is running or parked (a job of the project) holds its dependent.
  2. A prerequisite in the column holds its dependent, whether or not the scan admits it.
  3. A cycle of waits does not hold its cards for ever.
  4. Refs are compared qualified the same way on both sides.
  5. When the running jobs cannot be listed the scan fails closed.
"""

TEST = "tests/test_a_card_waits_for_the_cards_it_depends_on.py"
ACTS = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    # re-pinned 2026-12-14: a circle of waits holds its cards like any other wait
    ("a running prerequisite no longer holds its dependent (the `d in running` clause)",
     ACTS,
     '                if d in in_column or d in running or (d in found and not found[d].delivered)]\n',
     '                if d in in_column or (d in found and not found[d].delivered)]\n'),

    ("only an ADMITTED prerequisite holds (`admitted` instead of `in_column`): a box-gated card "
     "holds nothing",
     ACTS,
     "    in_column = {key(ref): ref for ref in open_refs}\n",
     "    in_column = {key(ref): ref for ref in admitted}\n"),

    # RETIRED 2026-12-14: the exemption is what started every card of a circle at once; the
    # reversed claim is in `no_circle_of_waits_is_filed_nor_started.py`

    ("a running prerequisite of another spelling is not matched (refs not qualified alike)",
     ACTS,
     "        return (bare if _is_default_repo(project, repo) else f\"{repo}#{bare}\").upper()\n",
     "        return str(ref).strip().lstrip(\"#\").upper()\n"),

    ("an engine error is swallowed again: the scan fails open",
     ACTS,
     "        async for wf in (engine or engine_client()).list_workflows(\n"
     "                'WorkflowType = \"JobWorkflow\" AND ExecutionStatus = \"Running\"'):\n"
     "            name, ref = parse_job_id(wf.id, known_projects=names)\n"
     "            if name == project_name and ref:\n"
     "                running.add(key(ref))\n",
     "        try:\n"
     "            async for wf in (engine or engine_client()).list_workflows(\n"
     "                    'WorkflowType = \"JobWorkflow\" AND ExecutionStatus = \"Running\"'):\n"
     "                name, ref = parse_job_id(wf.id, known_projects=names)\n"
     "                if name == project_name and ref:\n"
     "                    running.add(key(ref))\n"
     "        except Exception:\n"
     "            pass\n"),
]
