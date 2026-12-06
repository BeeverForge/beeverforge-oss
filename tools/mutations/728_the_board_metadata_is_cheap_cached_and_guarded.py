"""#728: the board's metadata is one query of one point, kept per process, behind an honest guard.

One cut per seam: the query's shape, the cache's use, its TTL and its key, the hold a spent GraphQL
budget puts on the board's calls, and the guard's reading of GraphQL's own `rateLimit`. Each is
killed by a named test.
"""

TEST = "tests/test_board_metadata_is_cheap_cached_and_guarded.py"
BOARD = "beeverforge/adapters/tracker/github_project.py"
TRACKER = "beeverforge/adapters/tracker/github.py"
RATE_LIMIT = "beeverforge/adapters/rate_limit.py"

MUTATIONS = [
    ("the query asks a connection again, which is what billed `field-list` at 101 points "
     "(test_the_metadata_query_is_one_point_and_names_no_connection)", BOARD,
     "{{ projectV2(number: {int(number)}) {{ id \"",
     "{{ projectV2(number: {int(number)}) {{ id items(first: 100) {{ totalCount }} \""),

    ("every board fetches its metadata again, the cache unused "
     "(test_n_boards_across_n_activities_fetch_the_metadata_once)", BOARD,
     "        project_id, fields = _META_CACHE.get_or_fetch(self._meta_key(), self._fetch_meta)\n",
     "        project_id, fields = self._fetch_meta()\n"),

    ("an entry never ages out, so a renamed column is never noticed "
     "(test_a_renamed_column_is_picked_up_after_the_ttl_and_not_before)", BOARD,
     "        if entry and self._clock() - entry[0] < self._ttl:\n",
     "        if entry:\n"),

    ("the key forgets the project number "
     "(test_the_cache_is_keyed_by_owner_and_project)", BOARD,
     "        return (self.owner.lower(), self.number)\n",
     "        return (self.owner.lower(), \"\")\n"),

    ("a spent budget is not remembered "
     "(test_a_spent_graphql_budget_holds_every_board_call_until_the_reset)", BOARD,
     "    _HOLD.hold(token, spent.reset_at)\n",
     "    pass\n"),

    ("a held board still makes the call "
     "(test_a_spent_graphql_budget_holds_every_board_call_until_the_reset)", BOARD,
     "    return _held(args, until) if until else None\n",
     "    return None\n"),

    ("one hold for every credential: a spent installation holds the others "
     "(test_one_spent_credential_does_not_hold_another_credentials_calls)", BOARD,
     "    return hashlib.sha256((token or \"\").encode()).hexdigest()\n",
     "    return \"\"\n"),

    ("the credential's secret is kept in the clear as the key "
     "(test_the_hold_never_holds_the_secret_in_the_clear)", BOARD,
     "    return hashlib.sha256((token or \"\").encode()).hexdigest()\n",
     "    return token or \"\"\n"),

    ("the issue tracker never asks the hold "
     "(test_tracker_calls_are_held_while_their_credential_is_spent)", TRACKER,
     "        held = held_call(args, token)\n",
     "        held = None\n"),

    ("the issue tracker never records a refusal it meets on stderr "
     "(test_a_spent_budget_printed_on_stderr_is_held_not_slept_on)", TRACKER,
     "        if note_refusal(args, p, token) and",
     "        if False and"),

    ("`gh issue` is not read as GraphQL, so the tracker is never held "
     "(test_tracker_calls_are_held_while_their_credential_is_spent)", BOARD,
     "args[:1] in ([\"project\"], [\"issue\"], [\"pr\"])",
     "args[:1] in ([\"project\"], [\"pr\"])"),

    ("the guard reads REST only "
     "(test_the_guard_reads_the_graphql_rate_limit_not_only_rest)", BOARD,
     "    seen = _graphql_budget(token)\n",
     "    seen = None\n"),

    ("a spent GraphQL is reported as having budget left "
     "(test_a_graphql_answer_that_is_spent_makes_the_guard_say_so_not_fail)", BOARD,
     "remaining=0, reset_epoch=int(spent.reset_at)",
     "remaining=1000, reset_epoch=int(spent.reset_at)"),

    ("an answer that says nothing is left holds nothing "
     "(test_an_answer_that_says_nothing_is_left_holds_the_next_call_until_its_reset)", BOARD,
     "    if not rate or int(rate.get(\"remaining\", 1)) > 0:\n",
     "    if True:\n"),

    ("the GraphQL error code is no longer read as a refusal "
     "(test_the_graphql_rate_limit_code_alone_is_a_refusal)", RATE_LIMIT,
     "_BODY_MARKERS = (\"api rate limit\", \"rate_limited\", \"graphql_rate_limit\", "
     "\"abuse detection\")",
     "_BODY_MARKERS = (\"api rate limit\", \"rate_limited\", \"abuse detection\")"),
]
