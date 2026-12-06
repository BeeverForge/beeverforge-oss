"""#728: a GitHub board's metadata is one cheap query, cached per process, behind an honest guard.

Run:
  .venv/bin/python tools/mutate.py \
    tools/mutations/728_the_board_metadata_costs_one_point_and_is_read_once.py

One cut per seam: the cache (never stored; never expires), the query (grows a paged listing), and
the guard (a refusal holds nothing; a held guard still calls; the budget ignores GraphQL's own
`rateLimit`). Each is killed by a named test in the guard below.
"""

TEST = "tests/test_the_board_metadata_costs_one_point_and_is_read_once.py"
BOARD = "beeverforge/adapters/tracker/github_project.py"

MUTATIONS = [
    ("cache: the metadata is never stored, so every board reads it again "
     "(test_n_boards_in_n_activities_fetch_the_metadata_once)", BOARD,
     "        _META[key] = (now, project_id, fields)\n",
     "",
     TEST),

    ("cache: an entry never expires, so a renamed column is never picked up "
     "(test_a_column_rename_is_picked_up_after_the_ttl)", BOARD,
     "        if hit and now - hit[0] < META_TTL:\n",
     "        if hit:\n",
     TEST),

    ("cache: the key drops the project number, so two boards share one answer "
     "(test_the_cache_is_keyed_by_owner_and_project_number)", BOARD,
     "    key = (owner.strip().lower(), str(number).strip())\n",
     "    key = (owner.strip().lower(), \"\")\n",
     TEST),

    ("query: the project node grows a paged field listing, which is what made field-list dear "
     "(test_the_metadata_is_one_hand_written_query_that_costs_a_point_or_less)", BOARD,
     "{number}) {{ id \"\n",
     "{number}) {{ id fields(first: 100) {{ nodes {{ __typename }} }} \"\n",
     TEST),

    ("guard: a refusal for the rate limit holds nothing "
     "(test_a_graphql_rate_limit_holds_every_call_until_the_reset_and_says_so)", BOARD,
     "        _hold(limited.reset_at)\n",
     "        pass\n",
     TEST),

    ("guard: a held guard still calls GitHub "
     "(test_a_graphql_rate_limit_holds_every_call_until_the_reset_and_says_so)", BOARD,
     "    held = _held_until(_clock())\n",
     "    held = 0\n",
     TEST),

    ("guard: the budget ignores GraphQL's own rateLimit "
     "(test_a_spent_graphql_budget_reads_as_zero_remaining_with_its_reset)", BOARD,
     "    worst: Budget | None = _graphql_budget(token)\n",
     "    worst: Budget | None = None\n",
     TEST),
]
