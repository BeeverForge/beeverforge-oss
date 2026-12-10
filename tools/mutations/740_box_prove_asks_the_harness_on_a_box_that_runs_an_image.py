"""#740, proven by breaking it — `box prove` asks the harness on a box that runs an image too.

NINE CLAIMS:

  1. **A box that runs an image is asked one question** after the route check, so a credential
     the harness refuses is found before the pickup, not by the first job.
  2. **A refused credential fails the proof with the harness's own words**, and the remedy is
     about the credential the box carries, not a sign-in on this machine.
  3. **A vendor or network failure of that question stays advisory** on that box.
  4. **A route already shown missing is not asked** — that finding names the cause.
  5. **A route with nothing to check is still asked**: one that names no variable, and one the
     box could not be asked about.
  6. **The question is stopped at a short wall of its own**, on both box kinds and through each
     shipped harness, and a harness that did not answer in time is reported as that.
  7. **The harness's own words reach the finding** also when the CLI printed them as plain output
     with no result event.
  8. **The remedy names the credential and the harness version**, which is what refused the token
     in #740.
  9. **The question runs in the box the proof built, on the planner tier, and its cost is
     recorded.**

Rows from claim 5 on run the closure `box_probes` builds and the project's real adapter over a box
double (review of #865); the rows above them hand `prove` a `harness_answers` double.

The guard under test is `tests/test_740_box_prove_asks_the_harness_in_an_image_box.py`.
"""

TEST = "tests/test_740_box_prove_asks_the_harness_in_an_image_box.py"

PROVE = "beeverforge/box_prove.py"
CLAUDE = "beeverforge/adapters/agent/claude_code.py"
CODEX = "beeverforge/adapters/agent/codex.py"
KIMI = "beeverforge/adapters/agent/kimi.py"
OPENCODE = "beeverforge/adapters/agent/opencode.py"

_NOTHING_TO_CHECK = (
    TEST + "::test_a_route_with_nothing_to_check_is_still_asked_and_a_refusal_fails_the_proof")
_WALL = TEST + "::test_the_question_is_stopped_at_a_short_wall_of_its_own"
_NOT_IN_TIME = (
    TEST + "::test_a_harness_that_does_not_answer_in_time_is_reported_as_that_and_is_advisory")
_OWN_WORDS = TEST + "::test_the_harness_own_words_reach_the_proof_however_the_cli_printed_them"
_IN_THE_BOX = (
    TEST + "::test_the_question_is_run_in_the_box_the_proof_built_and_its_cost_is_recorded")
_TIER = TEST + "::test_the_question_runs_on_the_planner_tier_never_on_the_tickets_model"

MUTATIONS = [
    ("a box that runs an image is never asked, and a refused token proves the box again", PROVE,
     "    return p.harness_answers is not None and (not p.honours_image or not missing)",
     "    return not p.honours_image and p.harness_answers is not None",
     TEST + "::test_a_box_that_runs_an_image_asks_the_harness_after_the_route_check"),

    ("the refusal drops the harness's own words, so the reader learns nothing of the cause",
     PROVE,
     '                f"the harness did not answer: {_tail(asked[1])}",',
     '                "the harness did not answer",',
     TEST + "::test_a_credential_the_harness_refuses_fails_the_proof_with_its_own_words"),

    ("a box that runs an image is told to sign in on this machine, where no login is used", PROVE,
     "    if p.honours_image:\n        return _image_auth_remedy(route.name)",
     "    if False:\n        return _image_auth_remedy(route.name)",
     TEST + "::test_a_credential_the_harness_refuses_fails_the_proof_with_its_own_words"),

    ("a vendor's bad afternoon fails a box that runs an image", PROVE,
     "                 \"and everything else here was proven\"),\n"
     "                advisory=True))",
     "                 \"and everything else here was proven\")))",
     TEST + "::test_a_vendor_or_network_failure_stays_advisory_on_a_box_that_runs_an_image"),

    ("a route already shown missing spends an agent call anyway", PROVE,
     "    return p.harness_answers is not None and (not p.honours_image or not missing)",
     "    return p.harness_answers is not None",
     TEST + "::test_a_route_missing_its_variables_is_not_asked_on_a_box_that_runs_an_image"),

    # ── 5. a route with nothing to check ───────────────────────────────────────────────────────
    ("a box that runs an image is never asked, whatever its route station saw", PROVE,
     "    return p.harness_answers is not None and (not p.honours_image or not missing)",
     "    return not p.honours_image and p.harness_answers is not None",
     _NOTHING_TO_CHECK),

    ("a route the box could not be asked about is reported missing, and the harness is not asked",
     PROVE,
     "    missing = route.missing(present) if present is not None else []",
     "    missing = route.missing(present) if present is not None else [\"its variables\"]",
     _NOTHING_TO_CHECK),

    # ── 6. the wall ────────────────────────────────────────────────────────────────────────────
    ("the one question is given the wall of a coding pass again, four hours", PROVE,
     "                                timeout=min(timeout, self._seconds), **more)",
     "                                timeout=timeout, **more)",
     _WALL),

    ("the wall is an hour, so a harness that hangs holds the proof and its lock that long", PROVE,
     "ONE_WORD_SECONDS = 120", "ONE_WORD_SECONDS = 3600", _WALL),

    ("a question stopped at its wall is reported in the adapter's words, as a four-hour wall",
     PROVE,
     "        if walled.stopped and not got.ok:", "        if False:", _NOT_IN_TIME),

    ("the box no longer notes that a command was stopped, so the proof cannot say it waited",
     PROVE,
     "        self.stopped = self.stopped or timed_out(rc, out)",
     "        self.stopped = False", _NOT_IN_TIME),

    ("a harness that did not answer in time is given a cause, and fails or renames the finding",
     PROVE,
     "                           f\"stopped\"), \"\"",
     "                           f\"stopped\"), \"auth\"",
     _NOT_IN_TIME),

    # ── 7. the harness's own words ─────────────────────────────────────────────────────────────
    ("a refusal printed as plain output fails the proof with none of the harness's words", PROVE,
     "    detail = _with_its_own_words(detail, got.raw_output)\n", "", _OWN_WORDS),

    ("the lines that are not events are dropped, and only the adapter's summary is carried",
     PROVE,
     "    said = [line for line in said if line and line not in detail][-_OWN_LINES:]",
     "    said = []", _OWN_WORDS),

    # ── 8. the remedy ──────────────────────────────────────────────────────────────────────────
    ("the remedy names the credential alone, which was valid in #740", PROVE,
     "            f\"`box.env` — or this version of the harness refuses one that a newer version "
     "\"\n"
     "            f\"accepts, and the box's harness comes with the worker image. Then re-run "
     "this. A \"\n",
     "            f\"`box.env`. Then re-run this. A \"\n",
     TEST + "::test_the_remedy_names_the_credential_and_the_harness_version"),

    ("the remedy names the harness version alone, and no longer where the credential is set",
     PROVE,
     "            f\"replace it in the worker's environment, or name another variable in the "
     "project's \"\n"
     "            f\"`box.env` — or this version of the harness refuses one that a newer version "
     "\"\n",
     "            f\"or this version of the harness refuses one that a newer version \"\n",
     TEST + "::test_the_remedy_names_the_credential_and_the_harness_version"),

    # ── 9. in the box, on the planner tier, recorded ───────────────────────────────────────────
    ("the question is asked outside the box the proof built", PROVE,
     "        walled = _OneQuestionBox(box, ONE_WORD_SECONDS)",
     "        walled = _OneQuestionBox(None, ONE_WORD_SECONDS)", _IN_THE_BOX),

    ("the proof's one call to a model is recorded nowhere", PROVE,
     "        record_one_pass(project=project.name, ticket=f\"prove:{project.name}\",\n"
     "                        role=_PROVE_ROLE, result=got)",
     "        pass", _IN_THE_BOX),

    ("Claude Code answers the question with the model the tickets run", CLAUDE,
     "        return self._invoke(sandbox, workspace, prompt, phase,\n"
     "                            tools=_READONLY_TOOLS, model=self.planner_model, context=ctx,",
     "        return self._invoke(sandbox, workspace, prompt, phase,\n"
     "                            tools=_READONLY_TOOLS, model=self.executor_model, context=ctx,",
     _TIER),

    ("Codex answers the question with the model the tickets run", CODEX,
     "        return self._run(sandbox, workspace, prompt, phase,\n"
     "                         model=self.planner_model, sandbox_mode=\"read-only\")",
     "        return self._run(sandbox, workspace, prompt, phase,\n"
     "                         model=self.model, sandbox_mode=\"read-only\")",
     _TIER),

    ("Kimi Code answers the question with the model the tickets run", KIMI,
     "                         model=self.planner_model, phase=phase)",
     "                         model=self.model, phase=phase)",
     _TIER),

    ("OpenCode answers the question with the model the tickets run", OPENCODE,
     "        return self._run(sandbox, workspace, prompt, model=self.planner_model,\n"
     "                         read_only=True, phase=phase)",
     "        return self._run(sandbox, workspace, prompt, model=self.model,\n"
     "                         read_only=True, phase=phase)",
     _TIER),
]
