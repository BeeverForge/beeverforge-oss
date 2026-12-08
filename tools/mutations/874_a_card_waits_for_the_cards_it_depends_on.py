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
    ("a running prerequisite no longer holds its dependent (the `d in running` clause)",
     ACTS,
     "and ((d in in_column and not waits_back(d, me))\n"
     "                                       or d in running)), None)\n",
     "and ((d in in_column and not waits_back(d, me)))), None)\n"),

    ("only an ADMITTED prerequisite holds (`admitted` instead of `in_column`): a box-gated card "
     "holds nothing",
     ACTS,
     "    in_column = {key(ref): ref for ref in open_refs}\n",
     "    in_column = {key(ref): ref for ref in admitted}\n"),

    ("the cycle exemption is gone: a cycle of waits holds both cards for ever",
     ACTS,
     "(d in in_column and not waits_back(d, me))",
     "(d in in_column)"),

    ("a running prerequisite of another spelling is not matched (refs not qualified alike)",
     ACTS,
     "        return (bare if _is_default_repo(project, repo) else f\"{repo}#{bare}\").upper()\n",
     "        return str(ref).strip().lstrip(\"#\").upper()\n"),

    ("an engine error is swallowed again: the scan fails open",
     ACTS,
     "        async for wf in engine_client().list_workflows(\n"
     "                'WorkflowType = \"JobWorkflow\" AND ExecutionStatus = \"Running\"'):\n"
     "            name, ref = parse_job_id(wf.id, known_projects=names)\n"
     "            if name == project_name and ref:\n"
     "                running.add(key(ref))\n",
     "        try:\n"
     "            async for wf in engine_client().list_workflows(\n"
     "                    'WorkflowType = \"JobWorkflow\" AND ExecutionStatus = \"Running\"'):\n"
     "                name, ref = parse_job_id(wf.id, known_projects=names)\n"
     "                if name == project_name and ref:\n"
     "                    running.add(key(ref))\n"
     "        except Exception:\n"
     "            pass\n"),
]
