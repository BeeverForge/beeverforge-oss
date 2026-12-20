"""#783: a front end reads the words the server owns, and each job says why it needs a person.

WHAT THE ROWS BREAK:
  1. the words (rows 1-11): a state a job is reported in left without a sentence — one of
     `JobState`, one only the journal writes, one only the engine's row says; a station off the
     line, the planner's station made everybody's; "past the merge", the merge-wait sentence and
     where a person may move a card said otherwise than the factory decides them; a kind of ask, a
     deploy outcome or a gate answer's label that is not the factory's;
  2. the read (rows 12-14): the panel's name ignored, a product credential refused, the stream's
     last event left out;
  3. the job's row (rows 15-17): no reason given, answers offered where nobody is asked, and a
     rate limit offered what the inbox does not.
"""

TEST = "tests/test_a_front_end_reads_the_words_the_server_owns.py"

WORDS = "beeverforge/floor/words.py"
LADDER = "beeverforge/floor/ladder.py"
APP = "beeverforge/api/app.py"
VIEW = "beeverforge/runtime/temporal/view.py"

MUTATIONS = [
    # ── 1. the words ────────────────────────────────────────────────────────────────────────────
    ("a state of a job has no sentence", WORDS,
     '    "split": ("", "Split into smaller cards"),\n',
     ""),

    ("a state only the journal is written with has no sentence", WORDS,
     '    "dismissed": ("", "Dismissed — a person closed the ended job"),\n',
     ""),

    ("a state only the engine's row says has no sentence", WORDS,
     '    "running": ("", "Running"),\n',
     ""),

    ("a state stands at a station the line does not have", WORDS,
     '    "ci_waiting": ("merge", "Waiting for CI on the pull request"),\n',
     '    "ci_waiting": ("ci", "Waiting for CI on the pull request"),\n'),

    ("a single-agent line is given a planner's station", WORDS,
     '     True),\n    ("implementing", ',
     '     False),\n    ("implementing", '),

    ("which states are past the merge is a list of its own", WORDS,
     '"past_the_merge": key in PAST_THE_MERGE,',
     '"past_the_merge": key in ("merged", "done"),'),

    ("a standing merge wait is said in other words than the engine's", WORDS,
     'f"Merging — {merge_wait_note(True)}"',
     '"Merging"'),

    ("where a person may move a card is decided here", WORDS,
     '"person_moves": key in BEFORE_THE_FACTORY}',
     '"person_moves": key == "todo"}'),

    ("a kind of ask has no label", WORDS,
     '    "wedged": "Stuck",\n',
     ""),

    ("a deploy outcome has no word", WORDS,
     '    "deploy_timeout": "deploy timed out",\n',
     ""),

    ("a gate offers a label that is not the published one", LADDER,
     '        return {"key": key, "label": GATE_ANSWERS[key][0], **more, "consequence": consequence}\n',
     '        return {"key": key, "label": key.title(), **more, "consequence": consequence}\n'),

    # ── 2. the read ─────────────────────────────────────────────────────────────────────────────
    ("the deployment's name for its panel is not read", APP,
     '    return {"brand": os.environ.get("BEEVERFORGE_PLATFORM_NAME", "BeeverForge"), **server_words()}\n',
     '    return {"brand": "BeeverForge", **server_words()}\n'),

    ("a product credential is refused the words its own room is drawn with", APP,
     '_UNSCOPED_ROUTES = ("/api/whoami", VOCABULARY_PATH, "/api/v1/may")',
     '_UNSCOPED_ROUTES = ("/api/v1/may",)'),

    ("the name of the stream's last event is left out", APP,
     # re-pinned for #1335: the words carry the requirement statuses beside it
     '    return {**words.published(), "stream_ended": STREAM_ENDED_EVENT,\n'
     '            "requirement_statuses": status_words()}\n',
     '    return {**words.published(), "requirement_statuses": status_words()}\n'),

    # ── 3. the job's row ────────────────────────────────────────────────────────────────────────
    ("a job's row does not say why it needs a person", VIEW,
     '    row["need"] = need_kind(row) if asked else None\n',
     '    row["need"] = None\n'),

    ("a job nobody is asked about is offered answers", VIEW,
     '    row["options"] = answers_offered(row) if asked else None\n',
     '    row["options"] = answers_offered(row)\n'),

    ("a rate-limited job's row offers what the inbox does not", LADDER,
     '    if state in ("awaiting_prod_approval", "paused"):\n',
     '    if state == "awaiting_prod_approval":\n'),
]
