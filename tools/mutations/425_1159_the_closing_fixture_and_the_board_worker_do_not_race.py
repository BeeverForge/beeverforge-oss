"""The closing fixture closes what it takes, and a split's publication is awaited (#425, #1159).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/425_1159_the_closing_fixture_and_the_board_worker_do_not_race.py
"""

LOGS = "tests/test_the_logs_can_be_json_lines_that_say_the_project.py"
SPLIT = "tests/test_a_projects_board_is_published_through_its_sink.py"
CLOSING = LOGS + "::test_the_closing_fixture_closes_what_it_took_at_once"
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
