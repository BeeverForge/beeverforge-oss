"""The closing fixture closes what it takes, and a split's publication is awaited (#425, #1159).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/425_1159_the_closing_fixture_and_the_board_worker_do_not_race.py
"""

LOGS = "tests/test_the_logs_can_be_json_lines_that_say_the_project.py"
SPLIT = "tests/test_a_projects_board_is_published_through_its_sink.py"
CLOSING = LOGS + "::test_the_closing_fixture_closes_what_it_took_at_once"
SAID = LOGS + "::test_a_watchdog_says_what_a_connect_waits_on_when_it_waits_out_its_bound"
RECORDS = LOGS + ("::test_a_watchdog_that_did_not_fire_says_nothing_and_a_late_refusal_still_"
                  "passes")
ASYNC_ONLY = LOGS + "::test_only_async_tests_ask_for_the_closing_server"
SPLIT_CASE = SPLIT + "::test_a_split_publishes_the_board_once_for_the_whole_action"
TEST = LOGS
SUPERSEDES = ("416_the_closing_socket_keeps_closing_after_an_accept_error.py",)

MUTATIONS = [
    ("the closing fixture takes a connection and waits before closing it", LOGS,
     "    async def close_each(reader, writer):\n"
     "        accepted.append(1)\n"
     "        writer.close()\n",
     "    async def close_each(reader, writer):\n"
     "        accepted.append(1)\n"
     "        await reader.read(1)\n"
     "        writer.close()\n",
     CLOSING),
    ("the watchdog keeps its dump for after the connect, which a timeout never reaches", LOGS,
     "            print(_diagnose_slow_refusal(address, seconds), file=sys.stderr, flush=True)\n",
     "            kept = _diagnose_slow_refusal(address, seconds)  # said after, or never\n",
     SAID),
    ("the watchdog never writes anything", LOGS,
     "        if not stop.wait(seconds):\n",
     "        if False:\n",
     SAID),
    ("a refusal that arrives after the watchdog fired fails the case", LOGS,
     "        watcher.join(10)\n",
     "        watcher.join(10)\n"
     "        if fired.is_set():\n"
     "            pytest.fail(\"a refused connect passed the watchdog\")\n",
     RECORDS),
    ("the watchdog writes when nothing waited", LOGS,
     "        if not stop.wait(seconds):\n",
     "        stop.wait(seconds)\n"
     "        if True:\n",
     RECORDS),
    ("a synchronous test asks for the closing server", LOGS,
     "",
     "\n\ndef test_a_synchronous_one(closing):\n    pass\n",
     ASYNC_ONLY),
    ("the split test asserts before the scheduled publication ran", SPLIT,
     "    board_publication.schedule(\"a-busy-worker\", lambda: time.sleep(0.3))\n"
     "    _split(tracker, body=PARENT_BODY)\n"
     "    # the publication runs on the process's worker AFTER the action returns: read it "
     "once it ran,\n"
     "    # or a loaded machine reads the list before the worker reached it\n"
     "    board_publication.drain()\n",
     "    board_publication.schedule(\"a-busy-worker\", lambda: time.sleep(0.3))\n"
     "    _split(tracker, body=PARENT_BODY)\n"
     "    # the publication runs on the process's worker AFTER the action returns: read it "
     "once it ran,\n"
     "    # or a loaded machine reads the list before the worker reached it\n",
     SPLIT_CASE),
]
