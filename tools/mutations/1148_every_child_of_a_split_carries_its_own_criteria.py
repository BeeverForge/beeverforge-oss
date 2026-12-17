"""#1148 — under a size rule, every child of an auto-split carries its own criteria or the split is
refused before anything is created, once, and the card is parked with the refusal's own sentence;
with no rule, the children are written as the sizer proposed them. Proven by breaking each guard."""

TEST = "tests/test_1148_every_child_of_a_split_carries_its_own_criteria.py"
CRITERIA = "beeverforge/orchestrator/child_criteria.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
IO = "beeverforge/runtime/temporal/io.py"
LOCAL_FLOW = "beeverforge/testing/local_flow.py"
#: the workflow's own half: what it hands the split, and how it ends a refused one
PARKED = ("tests/test_temporal_workflow.py::"
          "test_a_refused_split_ends_for_refinement_with_the_refusal_and_is_not_retried")

MUTATIONS = [
    ("a child without its criteria is not refused",
     ACTIVITIES,
     "        refused = child_criteria.refusal(children)\n",
     "        refused = \"\"\n"),

    ("the refusal is asked before the split already taken is read, so a repeat refuses it",
     ACTIVITIES,
     "    existing = _children_safe(tracker, parent_ref)\n    if existing and len(existing) >= n:",
     "    if inp.child_criteria_required and child_criteria.refusal(list(inp.children)):\n"
     "        raise _split_refused(child_criteria.refusal(list(inp.children)))\n"
     "    existing = _children_safe(tracker, parent_ref)\n    if existing and len(existing) >= n:"),

    ("the refusal comes after a child was created",
     ACTIVITIES,
     "            raise _split_refused(refused)\n",
     "            tracker.create_ticket(title=\"half-made\", body=\"\")\n"
     "            raise _split_refused(refused)\n"),

    ("a refusal is retried",
     ACTIVITIES,
     "type=\"SplitRefused\",\n                            non_retryable=True)",
     "type=\"SplitRefused\",\n                            non_retryable=False)"),

    ("pre-flight never asks for the criteria",
     ACTIVITIES,
     "    verdict.child_criteria_required = (verdict.verdict == \"split\"",
     "    verdict.child_criteria_required = (verdict.verdict == \"nothing\""),

    ("pre-flight asks for the criteria of a project with no size rule",
     ACTIVITIES,
     "                                       and bool(getattr(manifest.docs, \"size_rule\", None)))",
     "                                       )"),

    ("a project with no size rule has its children's criteria rewritten (F4)",
     ACTIVITIES,
     "        children = child_criteria.carried(children)\n",
     "    children = child_criteria.carried(children)\n"),

    ("criteria written as one string are kept as one entry, its lines run together",
     CRITERIA,
     "    if isinstance(value, str):\n        return [line",
     "    if False:\n        return [line"),

    ("criteria written as one object or a number are read entry by entry",
     CRITERIA,
     "    entries = value if isinstance(value, (list, tuple)) else [value]",
     "    entries = list(value)"),

    ("a required criterion written as an object is dropped",
     CRITERIA,
     "    elif isinstance(value, (str, dict)) and value:",
     "    elif isinstance(value, str) and value:"),

    ("what a child leaves undone reaches no other card",
     CRITERIA,
     "        criteria += [f\"Left over from part {i}: {text}\" for text in left]\n",
     ""),

    ("what the last child leaves undone is lost",
     CRITERIA,
     "    if left and out:",
     "    if False:"),

    ("the four criteria are required and never written on the child's card",
     CRITERIA,
     "                criteria.append(f\"{label}: {text}\")",
     "                pass"),

    ("a long criterion is cut in silence",
     CRITERIA,
     "                criteria.append(f\"{label}: {text}\")",
     "                criteria.append(f\"{label}: {text[:600]}\")"),

    ("a bare n/a is accepted",
     CRITERIA,
     "        if skipped or not _A_WORD.search(text):",
     "        if not _A_WORD.search(text):"),

    ("the prompt's own placeholder is accepted as a reason",
     CRITERIA,
     "_WITH_A_REASON = re.compile(r\"^n/a\\W+because\\b\\W*\\w\", re.IGNORECASE)",
     "_WITH_A_REASON = re.compile(r\"^n/a\\s+because\\s+\\S\", re.IGNORECASE)"),

    ("an n/a with its reason is refused for a comma",
     CRITERIA,
     "r\"^n/a\\W+because",
     "r\"^n/a\\s+because"),

    ("a criterion that begins with the word Na is refused as not applicable",
     CRITERIA,
     "_NOT_APPLICABLE = re.compile(r\"^(?:n/a\\b|na\\W*(?:because\\W*)?$)\", re.IGNORECASE)",
     "_NOT_APPLICABLE = re.compile(r\"^n/?a\\b\", re.IGNORECASE)"),

    ("punctuation alone is accepted as a criterion",
     CRITERIA,
     "        if skipped or not _A_WORD.search(text):",
     "        if skipped or not text:"),

    ("a verdict written before the field reads as one that requires the criteria",
     IO,
     "    #: False for a verdict from before this field, and for every project that declares no rule.\n"
     "    child_criteria_required: bool = False",
     "    #: False for a verdict from before this field, and for every project that declares no rule.\n"
     "    child_criteria_required: bool = True"),

    ("a split input written before the field is refused",
     IO,
     "    #: field, so a split already in flight is carried out as it was proposed.\n"
     "    child_criteria_required: bool = False",
     "    #: field, so a split already in flight is carried out as it was proposed.\n"
     "    child_criteria_required: bool = True"),

    ("the local flow drops the flag between the verdict and the split",
     LOCAL_FLOW,
     "child_criteria_required=v.child_criteria_required)",
     "child_criteria_required=False)"),

    ("the workflow drops the flag between the verdict and the split",
     WORKFLOW,
     "                        split_in.child_criteria_required = v.child_criteria_required",
     "                        pass",
     PARKED),

    ("the refusal is looked for on the outer failure alone, never its cause",
     WORKFLOW,
     "        cur = cur.__cause__\n    return \"\"\n",
     "        cur = None\n    return \"\"\n",
     PARKED),

    ("the parked card says the generic sentence instead of the refusal's",
     WORKFLOW,
     "                    elif refusal:",
     "                    elif False:",
     PARKED),

    ("a refused split whose child is called after a rate limit is sized again on a timer",
     WORKFLOW,
     "CAUSE_REQUIREMENT if reset_at is not None or refusal else",
     "CAUSE_REQUIREMENT if reset_at is not None else",
     "tests/test_temporal_workflow.py::"
     "test_a_refused_split_that_names_a_rate_limited_child_waits_for_a_person"),

    ("a split already in flight is handed the new requirement when its history is replayed",
     WORKFLOW,
     "                    if workflow.patched(\"split-requires-child-criteria\"):",
     "                    if True:",
     "tests/test_temporal_workflow.py::"
     "test_a_split_that_failed_before_the_criteria_shipped_replays_on_its_own_path"),

    ("the sentence is cut before it has named every child",
     WORKFLOW,
     "            return str(cur.message)[:900]",
     "            return str(cur.message)[:300]"),
]
