"""The product owner reads every open question of the requirement it is asked about — proven by
breaking it.

THE CLAIMS, each held by
`tests/test_the_role_reads_every_open_question_of_the_requirement_it_is_asked_about.py`:

  1. an answer whose message names a requirement with questions open, or whose conversation named
     it last, has every one of them in its prompt, whole and numbered, in both prompts;
  2. the other requirements are reminded by how many and the first, and a prompt that answers
     nobody carries no whole list;
  3. a list past the limit is cut between two questions, and the cut names what was left and where;
  4. the platform's own sentence quotes an open question only in the person's language.
"""

TEST = "tests/test_the_role_reads_every_open_question_of_the_requirement_it_is_asked_about.py"

KNOWN = "beeverforge/product/known.py"
ROLE = "beeverforge/product/role.py"
VOICE = "beeverforge/product/voice.py"

MUTATIONS = [
    # ── 1. every question ──────────────────────────────────────────────────────────────────────
    ("the answer's subject never reaches the requirements' section", ROLE,
     "        self._about = (question, conversation)\n",
     "        self._about = ()\n"),
    ("the role reads the first question alone", KNOWN,
     "        questions = [\" \".join(q.split()) for q in open_before_agreeing(req)]\n",
     "        questions = [\" \".join(q.split()) for q in open_before_agreeing(req)][:1]\n"),
    ("the requirement the conversation named last is not the one in focus", KNOWN,
     "    for line in () if named else reversed(str(conversation or \"\").splitlines()):\n",
     "    for line in ():\n"),
    ("the conversation's first requirement is taken for its last", KNOWN,
     "    for line in () if named else reversed(str(conversation or \"\").splitlines()):\n",
     "    for line in () if named else str(conversation or \"\").splitlines():\n"),
    ("a requirement with nothing open is listed", KNOWN,
     "    return [req for req in found if req is not None and open_before_agreeing(req)]\n",
     "    return [req for req in found if req is not None]\n"),

    # ── 2. the reminder ────────────────────────────────────────────────────────────────────────
    ("the subject stays on the role after its answer's prompt is written", ROLE,
     "        finally:\n            self._about = ()\n",
     "        finally:\n            pass\n"),

    # ── 3. the limit ───────────────────────────────────────────────────────────────────────────
    ("a long list is never cut", KNOWN,
     "            if len(said) > left:\n",
     "            if False:\n"),
    ("the cut does not say which are left", KNOWN,
     "    left = (f\"question {n} of REQ-{req.number:04d} is\" if n == total\n"
     "            else f\"questions {n} to {total} of REQ-{req.number:04d} are\")\n",
     "    left = \"some questions are\"\n"),

    # ── 4. the platform's sentence ─────────────────────────────────────────────────────────────
    # RE-PINNED 2026-12-15: a question whose words cannot tell is no longer quoted
    ("a question in another language is quoted", VOICE,
     "    return written is not None and variant.spelled(written).partition(\"-\")[0] == base\n",
     "    return True\n"),
    ("a question in the person's language is not quoted", VOICE,
     "    return written is not None and variant.spelled(written).partition(\"-\")[0] == base\n",
     "    return False\n"),
]
