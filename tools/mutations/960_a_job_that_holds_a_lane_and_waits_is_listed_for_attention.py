"""#960 — every job that holds a lane and waits on anything is listed for attention.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/960_a_job_that_holds_a_lane_and_waits_is_listed_for_attention.py

Each cut breaks one claim of the test file below:

  1. the engine's waiting jobs are not added, so an errored park is missing again;
  2. a job the engine says waits is listed without the answers that clear it;
  3. a job the journal lists is listed a second time, from the engine as well;
  4. the engine is read twice per request, once for the waiting and once for the running set;
  5. a full page drops the errored jobs instead of listing what was read;
  6. a full page lists them without saying the list may be incomplete;
  7. the test of "waits on a person" admits a job that is only running its own pass;
  8. a self-heal park, which carries a timer, is read as a wait the engine clears by itself, so
     the floor drops it from "Needs you" (rung 5) — the real self-heal park and the hand-written
     row both carry a future `wakes_at`.
"""

TEST = "tests/test_a_job_that_holds_a_lane_and_waits_is_listed_for_attention.py"
APP = "beeverforge/api/app.py"
LADDER = "beeverforge/floor/ladder.py"

PARTIAL = (TEST + "::test_a_full_page_of_running_runs_still_lists_the_errored_job"
           "_and_says_it_may_be_partial")

MUTATIONS = [
    ("the engine's waiting jobs are not added to the list", APP,
     "    out.extend({\"project\": r.get(\"project\")",
     "    [] and out.extend({\"project\": r.get(\"project\")",
     TEST + "::test_an_errored_job_parked_on_hold_is_in_attention_with_skip_and_resume"),

    ("a waiting job is listed without its answers", APP,
     "    return {\"need\": row.get(\"need\"), \"options\": row.get(\"options\"),",
     "    return {\"need\": row.get(\"need\"), \"options\": [],",
     TEST + "::test_an_errored_job_parked_on_hold_is_in_attention_with_skip_and_resume"),

    ("a job the journal lists is listed again from the engine", APP,
     "    by_key = {(str(r.get(\"project\")), str(r.get(\"issue\"))): r for r in waiting}\n"
     "    out = []\n"
     "    for job in kept:\n"
     "        row = by_key.pop(",
     "    by_key = {(str(r.get(\"project\")), str(r.get(\"issue\"))): r for r in waiting}\n"
     "    out = []\n"
     "    for job in kept:\n"
     "        row = by_key.get(",
     TEST + "::test_a_job_the_journal_lists_is_not_listed_twice_and_gains_its_answers"),

    ("the engine is read a second time for the running set", APP,
     "        settling.settle, held, running=_running_set(rows, complete),",
     "        settling.settle, held, running=_running_set(*(await _running_rows())),",
     TEST + "::test_the_engine_is_read_once_per_request"),

    ("a full page drops the waiting jobs it did read", APP,
     '    waiting = [r for r in rows or []\n               if waits_on_a_person(r) and _visible(actor, r.get("project"))]',
     '    waiting = [r for r in rows or []\n               if waits_on_a_person(r) and _visible(actor, r.get("project"))] if complete else []',
     PARTIAL),

    ("a full page says nothing about being partial", APP,
     "    if not complete:\n        # A FULL PAGE MAY",
     "    if False:\n        # A FULL PAGE MAY",
     PARTIAL),

    ("a job running only its own pass is said to wait on a person", LADDER,
     "    return job.get(\"attention\") is True or job.get(\"wedged\") is True\n",
     "    return job.get(\"state\") in (\"running\", \"on_hold\")"
     " or job.get(\"attention\") is True\n",
     TEST + "::test_every_job_in_flight_that_is_not_running_a_pass_is_in_attention"),

    ("a self-heal park with a timer is read as one the engine clears itself", LADDER,
     'SELF_CLEARING = frozenset({"rate_limit", "merge_wait"})\n',
     'SELF_CLEARING = frozenset({"rate_limit", "merge_wait", "self_healing"})\n',
     TEST + "::test_an_errored_job_parks_and_skip_frees_its_lane"),
]
