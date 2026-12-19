"""#1271, proven by breaking it: every pass on an open pull request is handed its open threads."""

TEST = "tests/test_a_pass_is_given_the_open_review_threads.py"

THREADS = "beeverforge/review/threads.py"
WORKER = "beeverforge/runtime/temporal/activities.py"
BOX = "beeverforge/runtime/boxed_job.py"
MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    ("a person's words go to the agent without the open threads", WORKER,
     "    handed = threads.beside(said, lambda: _forge_for(ProjectRegistry().get(inp.project)),\n"
     "                            inp.pr_url, room=threads.MAX_CHARS - len(said))\n",
     "    handed = threads.Carried(said, (), 0)\n"),
    ("a CI repair on the worker goes without them", WORKER,
     "            handed = threads.beside(evidence, lambda: _forge_for(project), inp.pr_url)\n",
     "            handed = threads.Carried(evidence, (), 0)\n"),
    ("a CI repair in a remote box goes without them", BOX,
     "        handed = threads.beside(ci_log, lambda: build_forge(project, token=token), pr)\n",
     "        handed = threads.Carried(ci_log, (), 0)\n"),
    ("the agent is handed the threads and never told what they are", MACHINE,
     "instruction=brief.instruction + threads.INSTRUCTION)\n", "instruction=brief.instruction)\n"),
    ("a failed read is no threads", THREADS,
     "        return replace(alone, words=(\n", "        return alone or replace(alone, words=(\n"),
    ("a failed read is not logged", THREADS,
     '        log.warning("BEEVERFORGE_REVIEW_THREADS_UNREAD %s: %s. The pass runs without them"',
     '        log.debug("BEEVERFORGE_REVIEW_THREADS_UNREAD %s: %s. The pass runs without them"'),
    ("a forge that cannot be built ends the pass", THREADS,
     '        found = CommentsNotListed(f"the forge could not be asked: {str(exc)[:160]}")\n',
     "        raise\n"),
    ("the threads start a pass nobody gave words to", THREADS,
     "    if not words.strip():\n        return alone\n    try:\n", "    try:\n"),
    ("a thread's text can write a line of the platform's", THREADS,
     'f"  {line}" for one in said', 'f"{line}" for one in said'),
    ("a thread is given without its id", THREADS,
     '        block = (f"Thread {thread}, {where(comments[0])}:\\n"\n',
     '        block = (f"Thread, {where(comments[0])}:\\n"\n'),
    ("what does not fit is not said", THREADS,
     "    left = len(threads) - len(blocks)\n", "    left = 0\n"),
    ("the threads take no account of the words before them", WORKER,
     "room=threads.MAX_CHARS - len(said))\n", "room=10 * threads.MAX_CHARS)\n"),
    ("GitHub's threads carry no id", "beeverforge/adapters/forge/github.py",
     'thread=str(thread.get("id") or "")', 'thread=""'),
    ("Azure's threads carry no id", "beeverforge/adapters/forge/azure_devops.py",
     '                    thread=str(thread.get("id") or "")))\n', "                    ))\n"),
    ("the address pass does not name the thread", THREADS,
     '+ (f", in thread {c.thread}" if c.thread else "") ', ""),
]
