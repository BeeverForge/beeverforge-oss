# ruff: noqa: E501
"""A summary written after its conversation was deleted does not stay (review of #1091).

Run:  .venv/bin/python tools/mutate.py tools/mutations/a_summary_does_not_outlive_its_conversation.py

Rows 1 to 3 are the two questions: the one before the write is not asked (a summary is written and
then taken back), the one after it is not asked (a delete that landed just before the write leaves
the row), and a summary taken back is handed on as written. Rows 4 to 7 are what is asked: any line
under the key counts, an unreadable conversation counts as there, the room is left out of the
question, and the fold is not told the room. Rows 8 and 9 are what is said. Rows 10 and 11 are the
order the two questions rest on: a deletion and a share forget the summary before the lines.
"""

TEST = "tests/test_a_summary_does_not_outlive_its_conversation.py"

THREAD = "beeverforge/memory/thread.py"
SESSIONS = "beeverforge/product/sessions.py"

MUTATIONS = [
    ("a summary of a conversation deleted while it was written is written, then taken back", THREAD,
     "        if not _still_said(project, thread, channel, new.through):\n            log.warning(",
     "        if False:\n            log.warning("),

    ("a delete that lands just before the write leaves the summary for good", THREAD,
     "        if not _still_said(project, thread, channel, new.through):\n            _withdrawn(project, thread)\n            return None\n",
     ""),

    ("a summary that was taken back is handed on as written", THREAD,
     "            _withdrawn(project, thread)\n            return None\n",
     "            _withdrawn(project, thread)\n"),

    ("any line left under the key keeps the summary, whoever said it and when", THREAD,
     "    return any(turn.ts == through for turn in turns)", "    return bool(turns)"),

    ("a conversation that cannot be read is taken to be still there", THREAD,
     "        return False\n    return any(turn.ts == through for turn in turns)",
     "        return True\n    return any(turn.ts == through for turn in turns)"),

    ("the question asks the thread alone, without the room the turns were read with", THREAD,
     "        turns = transcript.of_conversation(project, thread, channel=channel)\n    except Exception as exc:  # noqa: BLE001 — unconfirmed",
     "        turns = transcript.of_conversation(project, thread)\n    except Exception as exc:  # noqa: BLE001 — unconfirmed"),

    ("the fold is not told which room its turns were read with", THREAD,
     "            extend(project, thread, turns, ask=call, channel=channel)",
     "            extend(project, thread, turns, ask=call)"),

    ("a summary that could not be taken back is not said", THREAD,
     '        log.error("BEEVERFORGE_THREAD_SUMMARY_NOT_WITHDRAWN', '        log.debug("BEEVERFORGE_THREAD_SUMMARY_NOT_WITHDRAWN'),

    ("a summary not written because its conversation is gone is not said", THREAD,
     '            log.warning("BEEVERFORGE_THREAD_SUMMARY_WITHDRAWN project=%s conversation=%s — the "\n                        "conversation no longer holds',
     '            log.debug("BEEVERFORGE_THREAD_SUMMARY_WITHDRAWN project=%s conversation=%s — the "\n                        "conversation no longer holds'),

    ("a deletion forgets the summary before it erases the lines", SESSIONS,
     "    lines, complete = transcript.erase(project, thread=conversation)",
     "    thread.forget(project, conversation)\n    lines, complete = transcript.erase(project, thread=conversation)"),

    ("a share forgets the summary before it erases the private lines", SESSIONS,
     "        transcript.erase(project, thread=conversation)",
     "        thread.forget(project, conversation)\n        transcript.erase(project, thread=conversation)"),
]
