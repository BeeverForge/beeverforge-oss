"""Criteria no pass can produce are stopped before sizing or splitting — proven by breaking it.

THE CLAIMS:

  1. A card whose criterion asks for a live lane, a manual run, a recorded result or a person's
     check is held before sizing, naming the criterion and asking for a test CI runs.
  2. A split child whose criterion asks for the same is refused before any child is created.
  3. The shapes are refused wherever they appear; a criterion a pass can prove is not touched.
  4. The manifest switch skips the check and nothing else, in the pre-flight and in the split.
  5. A lane or a deployment merely named, a thing said not to be needed, and what the factory
     itself does are not refused.
  6. The sentence quotes the criterion and numbers it within its own list.
"""

TEST = "tests/test_criteria_no_pass_can_produce_are_stopped_before_a_pass.py"

UNMEETABLE = "beeverforge/orchestrator/unmeetable.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
READY = "beeverforge/runtime/ready.py"
MANIFEST = "beeverforge/contracts/manifest.py"

MUTATIONS = [
    ("the pre-flight lets a criterion no pass can produce through to sizing", ACTIVITIES,
     "    if getattr(manifest.preflight, \"unmeetable_criteria\", \"on\") != \"off\":\n",
     "    if False:\n"),

    ("a split child with a criterion no pass can produce is still created", ACTIVITIES,
     "    if check_unmeetable:\n", "    if False:\n"),

    ("a live factory lane is mistaken for something a pass can prove", UNMEETABLE,
     "        return \"a live run\"\n", "        return None\n"),

    ("a manual run is mistaken for something a pass can prove", UNMEETABLE,
     "        return \"a manual run\"\n", "        return None\n"),

    ("a manual review state is taken for a manual run", UNMEETABLE,
     "    r\"\\bmanual\\s+(?:runs?|verification)\\b\"\n",
     "    r\"\\bmanual(?:ly)?\\s+(?:run|runs|test|tests|testing|tested|check|checks|checking|"
     "checked|verify|verifies|verified|verification|confirm|confirms|confirmed|confirmation|"
     "inspect|inspects|inspected|review|reviews|reviewed|validate|validates|validated)\\b\"\n"),

    ("the manifest switch does not turn the check off", ACTIVITIES,
     "    if getattr(manifest.preflight, \"unmeetable_criteria\", \"on\") != \"off\":\n",
     "    if True:\n"),

    ("the split does not read the switch", ACTIVITIES,
     "        check_unmeetable = getattr(getattr(manifest, \"preflight\", None),\n"
     "                                   \"unmeetable_criteria\", \"on\") != \"off\"\n",
     "        check_unmeetable = True\n"),

    ("the split reads its policy from a registry path that names no directory on the worker",
     ACTIVITIES,
     "    except FileNotFoundError:\n"
     "        # a placeholder path names no checkout on this worker: read the synced clone instead\n"
     "        repo, _ = _ref_repo(project, issue)\n"
     "        return _worker_checkout(project, repo)[1]\n",
     "    except FileNotFoundError:\n"
     "        raise\n"),

    ("a child's release note is not checked for a criterion no pass can produce", ACTIVITIES,
     "        for key in (\"criteria\", \"upgrade\", \"failure_paths\", \"real_conditions\", "
     "\"release_note\",\n"
     "                    \"leftovers\"):\n",
     "        for key in (\"criteria\", \"upgrade\", \"failure_paths\", \"real_conditions\", "
     "\"leftovers\"):\n"),

    ("what the factory reports in a PR description is a result a person records again",
     UNMEETABLE,
     "_RECORDED = (\n"
     "    re.compile(r\"\\b(?:run|runs|result|results|measurement|measurements|timings|evidence|"
     "numbers|\"\n",
     "_RECORDED = (\n"
     "    re.compile(_IN_THE_PR + r\"\\s+(?:description|body|text)\\b\", re.IGNORECASE),\n"
     "    re.compile(r\"\\b(?:run|runs|result|results|measurement|measurements|timings|evidence|"
     "numbers|\"\n"),

    ("any mention of a live deployment is a live run again", UNMEETABLE,
     "    _run_on(_LIVE),\n", "    re.compile(_LIVE, re.IGNORECASE),\n"),

    ("a real instance of something a test starts is a live instance", UNMEETABLE,
     "instances?(?![\\s-]+of\\b))\")\n", "instances?)\")\n"),

    ("the local factory a test drives is a live run", UNMEETABLE,
     "            or (_asks(_LOCAL_RUN, text) and not _A_TEST.search(text))):\n",
     "            or _asks(_LOCAL_RUN, text)):\n"),

    ("what is said not to be needed is asked for", UNMEETABLE,
     "        if not any(_NEGATION.search(text[:position]) for position in at):\n",
     "        if True:\n"),

    ("a child's n/a entry is judged as a criterion", UNMEETABLE,
     "    if _NOT_APPLICABLE.match(text):\n", "    if False:\n"),

    ("what the factory reports on a card is a result a person records", UNMEETABLE,
     "_RESULT = r\"(?:result|results|measurement|measurements|timings|evidence|numbers)\"\n",
     "_RESULT = r\"\\w+\"\n"),

    ("what the product does when a person confirms is a person's check", UNMEETABLE,
     "        if (not _CONDITION.search(before) and not _NEGATION.search(before)\n"
     "                and not _CONSEQUENCE.search(after)):\n",
     "        if not _NEGATION.search(before):\n"),

    ("what the product does after a person acts is a person's check", UNMEETABLE,
     "        if (not _CONDITION.search(before) and not _NEGATION.search(before)\n"
     "                and not _CONSEQUENCE.search(after)):\n",
     "        if (not _CONDITION.search(before) and not _NEGATION.search(before)):\n"),

    ("a child's entries are numbered across its lists", ACTIVITIES,
     "            for number, text in enumerate((t for t in said_texts(child.get(key))"
     " if t), 1):\n",
     "            for number, text in enumerate((t for k in (\"criteria\", key)\n"
     "                                           for t in said_texts(child.get(k)) if t), 1):\n"),

    ("a card already verified is judged again for its criteria", ACTIVITIES,
     "        if had.ready:\n"
     "            _pf_emit(events, inp.project, inp.issue, \"note\",\n"
     "                     f\"verified before ",
     "        if had.ready and not _unmeetable_criterion(ticket):\n"
     "            _pf_emit(events, inp.project, inp.issue, \"note\",\n"
     "                     f\"verified before ",
     "tests/test_a_card_is_rehearsed_before_the_lane.py::"
     "test_a_recorded_ready_verdict_is_not_judged_again_for_a_criterion_no_pass_can_produce"),

    ("the criterion is not quoted", UNMEETABLE,
     "a test CI runs (stories.md). It reads: \\\"{words}\\\"\")\n",
     "a test CI runs (stories.md)\")\n"),

    ("a split refused at the door is taken for a split that failed", READY,
     "            refusal = _the_split_refused(exc, acts.ApplicationError)\n"
     "            if refusal:\n",
     "            refusal = _the_split_refused(exc, acts.ApplicationError)\n"
     "            if False:\n",
     "tests/test_a_card_is_rehearsed_before_the_lane.py::"
     "test_a_split_refused_at_the_door_holds_the_parent_for_refinement_with_the_reason"),

    ("the split refusal reaches for the engine's library from the door again", READY,
     "    cur: BaseException | None = exc\n"
     "    seen: set[int] = set()\n"
     "    while cur is not None and id(cur) not in seen:\n"
     "        seen.add(id(cur))\n"
     "        if isinstance(cur, error) and getattr(cur, \"type\", \"\") == \"SplitRefused\":\n",
     "    from temporalio.exceptions import ApplicationError  # noqa: F401\n"
     "    cur: BaseException | None = exc\n"
     "    seen: set[int] = set()\n"
     "    while cur is not None and id(cur) not in seen:\n"
     "        seen.add(id(cur))\n"
     "        if isinstance(cur, error) and getattr(cur, \"type\", \"\") == \"SplitRefused\":\n",
     "tests/test_no_front_end_pays_for_the_engines_client_by_accident.py::"
     "test_every_reach_for_the_engine_from_outside_it_is_guarded_or_named"),

    ("the door's split refusal imports the engine's activities itself again", READY,
     "    name = str(getattr(project, \"name\", \"\") or \"\")\n"
     "    log.warning(\"BEEVERFORGE_SPLIT_REFUSED_AT_THE_DOOR %s %s — %s\", name, card, "
     "refusal[:300])\n",
     "    from beeverforge.runtime.temporal import activities as acts  # noqa: F401\n"
     "    name = str(getattr(project, \"name\", \"\") or \"\")\n"
     "    log.warning(\"BEEVERFORGE_SPLIT_REFUSED_AT_THE_DOOR %s %s — %s\", name, card, "
     "refusal[:300])\n",
     "tests/test_no_front_end_pays_for_the_engines_client_by_accident.py::"
     "test_every_reach_for_the_engine_from_outside_it_is_guarded_or_named"),

    ("the unmeetable criterion's hold is not put to the product owner", ACTIVITIES,
     "            _pf_emit(events, inp.project, inp.issue, \"note\", f\"not ready — {why}\",\n"
     "                     verdict=\"not_ready\")\n"
     "            _return_unready(project, tracker, ticket, why, _lang)\n"
     "            return PreflightVerdict(verdict=\"not_ready\", reasons=why)\n",
     "            _pf_emit(events, inp.project, inp.issue, \"note\", f\"not ready — {why}\",\n"
     "                     verdict=\"not_ready\")\n"
     "            _return_unready(project, tracker, ticket, why, _lang, ask=False)\n"
     "            return PreflightVerdict(verdict=\"not_ready\", reasons=why)\n",
     "tests/test_a_card_is_rehearsed_before_the_lane.py::"
     "test_the_card_held_for_a_criterion_no_pass_can_produce_is_put_to_its_product_owner"),

    ("a boolean true for the switch is read as off", MANIFEST,
     "            return \"on\" if value else \"off\"\n",
     "            return \"off\"\n"),
]
