"""No proposal is staged while what it would write waits on an answer (journey 0, #640, C-02;
#670), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/no_proposal_is_staged_while_its_text_waits_on_an_answer.py

The claims, each a row:
  1. a requirement whose drafter names what it cannot write without stages nothing, and what was
     on the table stays; the drafter's field decides, never the prose;
  2. every question the draft waits on reaches the person once — listed unless the reply already
     carries it, read per question off the field, never by a `?` scan (review of #721);
  3. a staged requirement says what it leaves open can be answered after it;
  4. the drafter is told what `ask_first` is for, the schema carries it, and the draft keeps it.
"""

TEST = "tests/test_no_proposal_is_staged_while_its_text_waits_on_an_answer.py"
ENGINE = "beeverforge/product/engine.py"
ROLE = "beeverforge/product/role.py"

MUTATIONS = [
    # 1. nothing staged
    ("TODAY'S RUN: a requirement that waits on an answer is proposed anyway", ENGINE,
     "    if first:\n        from beeverforge.product.voice import asked_first\n",
     "    if False:\n        from beeverforge.product.voice import asked_first\n"),
    ("the drafter's field is not read", ENGINE,
     '    first = [str(q).strip() for q in (getattr(draft, "ask_first", None) or []) '
     "if str(q).strip()]",
     "    first = []"),
    # 2. every question reaches the person once (review of #721)
    ("REVIEW OF #721: listed by the `?` scan again", ENGINE,
     "        unasked = _not_yet_asked(spoken, preamble)",
     '        unasked = spoken if "?" not in preamble else []'),
    ("a question the reply already asked is listed again", ENGINE,
     "        unasked = _not_yet_asked(spoken, preamble)",
     "        unasked = spoken"),
    ("the questions are never listed", ENGINE,
     "        unasked = _not_yet_asked(spoken, preamble)",
     "        unasked = []"),
    ("case and spacing decide whether the reply asked it", ENGINE,
     '    said = " ".join(str(reply or "").casefold().split())',
     '    said = str(reply or "")'),
    ("trailing punctuation decides whether the reply asked it", ENGINE,
     '.rstrip(" ?.!…:;") not in said]', ' not in said]'),
    # 3. what is left open
    ("a staged requirement says nothing of what it leaves open", ENGINE,
     "        + still_open(questions=list(draft.questions or []), language=lang))",
     "        )"),
    # 4. the drafter
    ("the drafter is not told what ask_first is for", ROLE,
     "`ask_first` IS FOR WHAT YOU CANNOT WRITE WITHOUT. A question goes there",
     "A question goes there"),
    ("the schema does not carry ask_first", ROLE, '  "ask_first": [str],\n', ""),
    ("the draft does not keep ask_first", ROLE,
     "    ask_first: list[str] = Field(default_factory=list)\n", ""),

    # 5. in a room, what a draft waits on is its writer's
    ("the questions a draft waits on are kept for the whole room", ENGINE,
     "        asking(thread, spoken)\n", "        asking(thread.partition(\"~\")[0], spoken)\n"),
]
