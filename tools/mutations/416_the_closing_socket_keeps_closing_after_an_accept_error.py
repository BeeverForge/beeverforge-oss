"""The `closing` fixture's thread keeps taking and closing connections after an accept fails
(#416).

`test_a_connect_refused_once_the_socket_took_it_keeps_no_runtime_alive` timed out at 30 s on CI.
Its `closing` socket's thread left on any `OSError` from `accept`, not only once the case was
over; a socket nobody takes from still completes each handshake, so the library's request waited
out the attempt's whole bound. Each row puts back a loop that ends on an accept error, and runs
the unit check that makes one accept fail. Every row must be red.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/416_the_closing_socket_keeps_closing_after_an_accept_error.py
"""

LOGS = "tests/test_the_logs_can_be_json_lines_that_say_the_project.py"
CHECK = LOGS + "::test_the_closing_socket_keeps_closing_what_it_takes_after_an_accept_error"

TEST = CHECK

# RETIRED 2026-12-19 (#425 review F3): `closing` is an asyncio server on the test's own loop, so
# the accept-thread helper these rows cut is gone; an asyncio server keeps accepting after an
# accept error by construction. The closing fixture's live claim is carried by the #425 plan.
SUPERSEDED_BY = "425_1159_the_closing_fixture_and_the_board_worker_do_not_race.py"

MUTATIONS = [
    ("an accept that fails ends the thread, as if the socket were closed", LOGS,
     "            stop.wait(pause)\n            continue\n",
     "            return\n",
     CHECK),
    ("an accept that fails breaks out of the loop", LOGS,
     "            stop.wait(pause)\n            continue\n",
     "            break\n",
     CHECK),
]
