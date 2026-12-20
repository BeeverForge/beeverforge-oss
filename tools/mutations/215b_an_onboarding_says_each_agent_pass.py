"""#215 — each agent pass of an onboarding is said as it starts and as it ends, with its cost.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/215b_an_onboarding_says_each_agent_pass.py

Rows 1-4 are the pass itself. Rows 5-9 are where it is heard: the two kinds of pass, the terminal,
the journal and the record's sum.
"""

TEST = "tests/test_an_onboarding_says_each_agent_pass.py"

SPEND = "beeverforge/onboarding/spend.py"
JOB = "beeverforge/onboarding/job.py"
ONBOARD = "beeverforge/onboarding/onboard.py"

WHILE = TEST + "::test_a_pass_is_read_while_it_runs_and_its_cost_when_it_ends"
SUM = TEST + "::test_the_record_adds_up_what_every_pass_cost"
CONCEPT = TEST + "::test_a_concept_s_pass_is_said_as_one"
UNPRICED = TEST + "::test_a_pass_whose_cost_is_not_known_is_counted_and_not_priced"

MUTATIONS = [
    ("a pass is said only when it ends", SPEND,
     "        heard(Pass(spend.repo, what, number))\n", "", WHILE),
    ("a pass costs all that was spent before it too", SPEND,
     "cost_usd=spend.cost_usd - paid if", "cost_usd=spend.cost_usd if", SUM),
    ("a pass with no reported cost was free", SPEND,
     "if spend.priced > priced else None))\n", "))\n", UNPRICED),
    ("a pass that raised is said ended", SPEND,
     "        started, state = time.monotonic(), \"failed\"\n",
     "        started, state = time.monotonic(), \"ended\"\n",
     TEST + "::test_a_pass_that_raised_is_said_failed_and_not_left_started"),

    ("the documents' pass is silent", ONBOARD,
     "ask=announced(ask_fn, spend, \"the documents\", passes),", "ask=ask_fn,", WHILE),
    ("the concepts' passes are silent", ONBOARD,
     "ask_fn=announced(ask_fn, spend, \"a concept\", passes))", "ask_fn=ask_fn)", CONCEPT),
    ("the terminal is not told", ONBOARD,
     "        _tell(\"start\", said)\n        journal.emit(", "        journal.emit(", WHILE),
    ("a pass that starts is counted as one that ended", ONBOARD,
     "        if one.state != \"started\":\n", "        if True:\n", SUM),
    ("the record keeps the last cost and not the sum", JOB,
     "round(spend[\"cost_usd\"] + cost_usd, 6)", "round(cost_usd, 6)", SUM),
]
