"""#687 — a decision only replied to reads as replied; ANSWERED needs an answer written.

ONE ROW PER CHECK of `tests/test_a_reply_is_not_an_answer.py`, each cut breaking the thing that
check protects and expected to read `N failed`:

  1. a reply that answers nothing is never ANSWERED, and the reminder still stops;
  2. a row closed as `answered` before this reads as replied, nothing rewritten;
  3. ANSWERED needs a written answer, tied to the question and to the person, and names where;
  4. a later conversation reads a replied question as one that may be asked again;
  5. the header and the role's sentence say what each state means;
  6. the confirmed writes (a decision row, a fact) record where the answer went.
"""

TEST = "tests/test_a_reply_is_not_an_answer.py"

MODULE = "beeverforge/product/module.py"
LEDGER = "beeverforge/memory/ledger.py"
FACTS = "beeverforge/product/facts.py"
ASKED = "beeverforge/product/asked.py"
ROLE = "beeverforge/product/role.py"
CONFIRM = "beeverforge/product/confirm.py"

MUTATIONS = [
    ("every closed decision is shown ANSWERED again, whatever closed it", FACTS,
     "        elif ended == ANSWERED:\n",
     "        elif not loop.waiting:\n"),

    ("the reply closes nothing, so the reminder would go on after the person wrote", MODULE,
     "        rows = close_by_observation(\n"
     "            live, {(DECISION, x.subject, x.about): REPLIED for x in live})\n",
     "        rows = []\n"),

    ("a row closed `answered` before this is believed, so an old reply reads as a decision", LEDGER,
     "    if loop.outcome == ANSWERED and (loop.context or {}).get(ANSWERED_IN):\n",
     "    if loop.outcome == ANSWERED:\n"),

    ("a written answer is tied to no question: anything written answers every decision", MODULE,
     "            if not _plausible(*overlap(tokens(asked), written)):\n",
     "            if False:\n"),

    ("a written answer answers decisions asked of somebody else", MODULE,
     "            if not theirs:\n",
     "            if False:\n"),

    ("ANSWERED no longer says where the answer is written", FACTS,
     "            verdict = f\"ANSWERED (written in "
     "{(loop.context or {}).get(ANSWERED_IN, '')})\"\n",
     "            verdict = \"ANSWERED\"\n"),

    ("a replied question is left out of a later conversation's reading, as if it were settled",
     ASKED,
     "        if loop.kind != DECISION or ended == ANSWERED:\n",
     "        if loop.kind != DECISION or ended != OPEN:\n"),

    ("the register's header stops saying what REPLIED means", FACTS,
     "f\"theirs to take. REPLIED: the person wrote again",
     "f\"theirs to take. R: the person wrote again"),

    ("the role is no longer told what REPLIED means", ROLE,
     "REPLIED means they wrote again and NO decision is recorded",
     "R means they wrote again and NO decision is recorded"),

    ("a confirmed decision row no longer records which question it answered", CONFIRM,
     "    _answer_written(project, module, where=lambda: (\n"
     "        f\"the decision register of REQ-",
     "    (lambda *a, **k: None)(project, module, where=lambda: (\n"
     "        f\"the decision register of REQ-"),

    ("a confirmed fact no longer records which question it answered", CONFIRM,
     "    _answer_written(project, module, where=lambda: (\n"
     "        f\"the fact `",
     "    (lambda *a, **k: None)(project, module, where=lambda: (\n"
     "        f\"the fact `"),

    # ── the review of #813 ──
    ("accepting a requirement answers nothing", "beeverforge/product/confirm.py",
     "        _requirement_title(module, entry[\"number\"])), user=user, channel=entry.get(\"channel\", \"\"))",
     "        \"\"), user=user, channel=entry.get(\"channel\", \"\"))"),
    ("the place is built outside the guard, so a malformed entry raises after the write",
     "beeverforge/product/confirm.py",
     "    try:\n        place, text = where()\n        close(",
     "    place, text = where()\n    try:\n        close("),
]
