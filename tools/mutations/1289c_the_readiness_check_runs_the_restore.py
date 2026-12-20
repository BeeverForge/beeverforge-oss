"""#1289 — the readiness check runs the project's `setup:` in the box, and the feed is named.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/1289c_the_readiness_check_runs_the_restore.py

Rows 1-7 are naming the feed, in the proof and in the check alike. Rows 8-11 are the run itself.
Rows 12-21 are what the check says of it, and who may ask.
"""

TEST = "tests/test_the_readiness_check_runs_the_restore.py"

PROVE = "beeverforge/box_prove.py"
READY = "beeverforge/onboarding/readiness.py"
ROWS = "beeverforge/actions/catalog.py"
CLI = "beeverforge/cli.py"

REFUSED = TEST + "::test_a_feed_that_refused_the_box_is_named_with_what_to_do"
EACH = TEST + "::test_each_feed_is_said_with_its_own_answer"
RUNS = TEST + "::test_the_restore_runs_in_the_box_and_records_nothing"
SAYS = TEST + "::test_the_check_says_the_feed_the_restore_could_not_read"
SHELL = TEST + "::test_the_restore_is_the_shell_s_alone"
COMMAND = TEST + "::test_the_command_asks_for_it"

MUTATIONS = [
    ("no feed is read out of the output", PROVE,
     "        if named := _A_FEED.search(line):\n", "        if named := None:\n", REFUSED),
    ("a refusal is said as a feed nobody could read", PROVE,
     "            feeds[last] = refused.group(1)\n", "            pass\n", REFUSED),
    ("one feed's refusal is every feed's", PROVE,
     "            feeds[last] = refused.group(1)\n",
     "            feeds = dict.fromkeys(feeds, refused.group(1))\n", EACH),
    ("what a source carries before its host is printed", PROVE,
     "            last = re.sub(r\"//[^/@]*@\", \"//\", named.group(1))\n",
     "            last = named.group(1)\n",
     TEST + "::test_a_package_s_own_read_names_its_feed_without_what_precedes_the_host"),
    ("a feed that answers 404 is a tool the image has not got", PROVE,
     "        if feeds:\n", "        if feeds and not _cannot_run(rc, out):\n",
     TEST + "::test_a_feed_that_answers_not_found_is_not_a_tool_missing_from_the_image"),
    ("a feed out of reach is sent to look for a credential", PROVE,
     "    if any(feeds.values()):\n", "    if feeds:\n",
     TEST + "::test_a_feed_the_box_could_not_read_is_not_a_credential_s_fault"),
    ("a feed the restore went on without is said to have failed it", PROVE,
     "        if _WENT_ON.search(line):\n            continue\n", "",
     TEST + "::test_a_feed_the_restore_went_on_without_is_not_why_the_command_failed"),

    ("the setup is not run", PROVE,
     "        ran = _setup_with_its_credential(p, setup, image, lambda cmd, label: "
     "p.run_in_box(cmd))\n",
     "        ran = _setup_with_its_credential(p, [], image, lambda cmd, label: "
     "p.run_in_box(cmd))\n", RUNS),
    ("a project with no setup is told its restore passed", PROVE,
     "        if not setup:\n            return None\n", "",
     TEST + "::test_a_project_with_no_setup_is_not_told_its_restore_passed"),
    ("a box that does not start is the restore's failure", PROVE,
     "        if rc != 0:\n            return _box_did_not_start(p, out)\n"
     "        ran = _setup_with_its_credential(", "        ran = _setup_with_its_credential(",
     TEST + "::test_a_box_that_does_not_start_is_not_the_restore_s_failure"),
    ("the check runs the setup for whoever did not ask", READY,
     "        restore=(lambda: box_prove.restore(project)) if restore else None,\n",
     "        restore=lambda: box_prove.restore(project),\n",
     TEST + "::test_the_check_runs_nothing_unless_asked"),

    ("a failed restore is reported as a pass", READY,
     "    if not ran.ok:\n        return _fail(\"restore\"", "    if False:\n"
     "        return _fail(\"restore\"", SAYS),
    ("a proof that is running breaks the check", READY,
     "    except ProveBusy as exc:\n", "    except ZeroDivisionError as exc:\n",
     TEST + "::test_a_restore_is_not_run_over_a_proof_of_the_same_project"),
    ("the record's reason is not said", READY,
     "{getattr(proof, 'image', '?')}){why}\",\n", "{getattr(proof, 'image', '?')})\",\n",
     TEST + "::test_a_failed_proof_on_record_says_what_failed_first"),
    ("the record's reason is said with its credential", READY,
     "{scrubbed(f.message.splitlines()[0])}", "{f.message.splitlines()[0]}",
     TEST + "::test_the_reason_on_record_is_said_without_a_credential"),
    ("a restore runs over a proof in its box", PROVE,
     "        raise ProveBusy(key) from None\n", "        return None\n",
     TEST + "::test_a_restore_is_refused_while_a_proof_of_the_project_holds_its_box"),
    ("a project before its code is restored", READY,
     "frozenset({\"box_gate\", \"box_proof\", \"restore\", \"quality_floor\"})",
     "frozenset({\"box_gate\", \"box_proof\", \"quality_floor\"})",
     TEST + "::test_a_project_before_its_code_has_no_restore"),
    ("any door may run the repository's commands", ROWS,
     '    if restore is True and not (by.via == "cli" and by.has_role("admin")):\n', '    if False:\n',
     SHELL),
    ("a word that is not true or false runs nothing and says nothing", ROWS,
     "by: Actor, restore: bool = False) -> Outcome:\n",
     "by: Actor, restore: object = False) -> Outcome:\n",
     TEST + "::test_a_word_that_is_not_true_or_false_is_refused"),
    ("the row drops what was asked", ROWS,
     "                                         **({\"restore\": True} if restore is True else {}))\n",
     "                                         )\n", SHELL),
    ("the command drops what was asked", CLI,
     "**({\"restore\": True} if restore else {}))\n", "**{})\n", COMMAND),
]
