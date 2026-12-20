"""A harness that cannot run is named as one, filed once and found before a card needs it (#247),
proven by breaking each claim.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/247_a_harness_that_fails_in_the_preflight.py
"""

TEST = "tests/test_a_harness_that_fails_in_the_preflight.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
JUDGING = "beeverforge/runtime/judging_harness.py"
PROVE = "beeverforge/box_prove.py"

_FILED = TEST + "::test_one_impediment_for_many_cards_and_the_next_sizing_closes_it_on_the_board"
_ONE_CARD = TEST + "::test_a_card_its_harness_could_not_finish_files_no_impediment"
_PROOF = TEST + ("::test_the_proof_says_the_workers_cli_cannot_run_the_model_though_the_box_"
                 "answers")
_ROLES = TEST + "::test_one_question_answers_for_every_role_on_one_harness_and_model"

MUTATIONS = [
    # ── the card's own sentence ──────────────────────────────────────────────────────────────
    ("a failed harness result falls through to unparseable verdict", ACTIVITIES,
     "        if not res.ok:\n"
     "            if res.pause_reason:\n"
     "                return unsized(f\"agent paused: {res.pause_reason}\")\n",
     "        if not res.ok and res.pause_reason:\n"
     "            return unsized(f\"agent paused: {res.pause_reason}\")\n"
     "        if False:\n",
     TEST),
    ("a harness failure degrades with the whole error instead of its first line", ACTIVITIES,
     "            return line.strip()[:300]\n",
     "            return (_sizer_result_text(res) or getattr(res, \"summary\", \"\"))[:300]\n",
     TEST),
    # ── the impediment ───────────────────────────────────────────────────────────────────────
    ("a harness failure files no impediment", ACTIVITIES,
     "            _a_sizing_failed_in_the_harness(project, inp.issue, error)\n",
     "            pass\n", _FILED),
    ("the impediment does not name the role, the binary and its version", ACTIVITIES,
     "                      f\"role sizer, {asked.where}: {said}\")\n",
     "                      said)\n", _FILED),
    ("a successful sizing never closes the impediment", ACTIVITIES,
     "        _the_sizer_harness_worked(project)\n",
     "        pass\n", _FILED),
    ("every failing card pays for the question again", ACTIVITIES,
     "    if impediment.reported(project, impediment.HARNESS_CANNOT_RUN):\n",
     "    if False:\n", _FILED),
    ("one card its harness could not finish files that the harness cannot run", ACTIVITIES,
     "    if asked.answered or asked.cause == \"rate_limit\":\n",
     "    if asked.cause == \"rate_limit\":\n", _ONE_CARD),
    ("a harness at its limit is filed as one that cannot run", ACTIVITIES,
     "    if asked.answered or asked.cause == \"rate_limit\":\n",
     "    if asked.answered:\n",
     TEST + "::test_a_harness_at_its_limit_when_asked_files_no_impediment"),
    ("a crashed CLI is filed without what it printed", ACTIVITIES,
     "            else f\"{error} — asked for one word: {asked.detail}\")\n",
     "            else error)\n",
     TEST + ("::test_the_impediment_carries_what_the_card_said_and_what_the_harness_said_"
             "when_asked")),
    # ── the one question ─────────────────────────────────────────────────────────────────────
    ("the version of the worker's CLI is not read", JUDGING,
     "command=f\"command -v {name} && {name} --version\"",
     "command=f\"command -v {name}\"", _FILED),
    ("the question is asked on another role's model", JUDGING,
     "build_asker(project, role=roles[0])", "build_asker(project, role=\"reviewer\")",
     TEST + "::test_it_runs_the_sizers_model_and_its_cost_is_recorded"),
    ("what the question cost is recorded nowhere", JUDGING,
     "        record_one_pass(project=project.name, ticket=f\"prove:{project.name}\", "
     "role=\"prove\",\n                        result=got)\n", "",
     TEST + "::test_it_runs_the_sizers_model_and_its_cost_is_recorded"),
    ("the question has the four hours of a coding pass", JUDGING,
     "                sandbox=walled, workspace=workspace,",
     "                sandbox=box, workspace=workspace,",
     TEST + "::test_a_harness_that_hangs_is_stopped_and_said_to_have_hung"),
    ("a harness that cannot be built crashes whoever asked", JUDGING,
     "        return Answer(roles, where, False, str(exc)[:300] or type(exc).__name__)\n",
     "        raise\n",
     TEST + "::test_a_harness_that_cannot_be_built_is_an_answer_and_not_a_crash"),
    ("a role with a model of its own is never asked", JUDGING,
     "(harness_kind(project, role), model_for(project, role))",
     "(harness_kind(project, role), None)", _ROLES),
    ("the product's judging roles are never asked", JUDGING,
     "        judging += [\"product\", \"reviewer\"]\n", "        pass\n", _ROLES),
    # ── the proof ────────────────────────────────────────────────────────────────────────────
    ("the proof never asks the worker's own harness", PROVE,
     "            judging_harnesses=_judges,\n", "", _PROOF),
    ("a judging harness that does not answer fails the proof and holds every card", PROVE,
     "             \"same way: the tech lead's is the one that sizes a card\"),\n"
     "            advisory=True))\n",
     "             \"same way: the tech lead's is the one that sizes a card\")))\n", _PROOF),
    ("a proof the worker gave up on still asks", PROVE,
     "        if abandoned is not None and abandoned.is_set():\n            return []\n", "",
     TEST + "::test_a_proof_the_worker_gave_up_on_asks_nothing"),
]
