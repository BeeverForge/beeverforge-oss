"""A failure is said with the evidence the factory read of it — proven by breaking each place.

THE CLAIMS, each held by `tests/test_a_failure_says_what_the_factory_read_of_it.py`:

  1. **The telling lines** are the error lines, scrubbed, never the head or the tail of a log.
  2. **A failed deploy** is read once and said everywhere: the card's record, the list item to
     every reader, the key lines handed to the roles, and the question that asks for them.
  3. **The CI park** carries its error lines; **the box class** of a failed preparation carries the
     command, the exit and the line; **`_cannot`** shows what git said to every reader.
"""

TEST = "tests/test_a_failure_says_what_the_factory_read_of_it.py"

EVIDENCE = "beeverforge/runtime/failure_evidence.py"
BASE = "beeverforge/adapters/forge/base.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
BLOCKERS = "beeverforge/product/blockers.py"
STORY = "beeverforge/lifecycle/story.py"
CI_PARK = "beeverforge/runtime/ci_park.py"
SETUP = "beeverforge/orchestrator/setup_failure.py"
MACHINE = "beeverforge/orchestrator/machine.py"
CLAIMS = "beeverforge/product/board_claims.py"
COMMENTS = "beeverforge/techlead/comments.py"
DIAGNOSIS = "beeverforge/techlead/diagnosis.py"

MUTATIONS = [
    # ── 1. the telling lines ───────────────────────────────────────────────────────────────────
    ("the telling lines are the log's last lines whatever it says", EVIDENCE,
     "    errors = [i for i, raw in enumerate(lines) if _ERROR.search(raw)]\n",
     "    errors = []\n"),

    ("a shown line is not scrubbed", EVIDENCE,
     "    return (scrubbed(line) if scrub else line)[:LINE_CHARS]\n",
     "    return line[:LINE_CHARS]\n"),

    ("the scrub passes the text through", EVIDENCE,
     "        return scrub_credentials(text, userinfo=userinfo)\n",
     "        return text\n"),

    ("the line said first is the log's last, not the one that names a cause", EVIDENCE,
     "    for pattern in (_CAUSE, _ERROR):\n",
     "    for pattern in ():\n"),

    # ── 2. a failed deploy ─────────────────────────────────────────────────────────────────────
    ("the deploy's excerpt is the last 200 characters of what the forge handed", EVIDENCE,
     '    excerpt = "\\n".join(telling_lines(found["excerpt"], most_chars=EXCERPT_CHARS))\n',
     '    excerpt = found["excerpt"][-200:]\n'),

    ("the activity does not hand the excerpt to the record", ACTIVITIES,
     '    return {k: seen[k] for k in ("status", "run", "run_url", "stage", "excerpt", "whose")}',
     '    return {k: seen[k] for k in ("status", "run", "run_url", "stage")}'),

    ("the record does not keep the excerpt", ACTIVITIES,
     '                           if k in ("status", "run", "run_url", "stage", "excerpt", '
     '"whose")}',
     '                           if k in ("status", "run", "run_url", "stage")}'),

    ("the list item says only that the people who run the factory have to look", BLOCKERS,
     "                card=f.named(card)), why=_why_the_deploy_failed(f, words, history),\n",
     "                card=f.named(card)), why=words[\"why\"],\n"),

    ("the key lines do not say why the deploy failed", STORY,
     "            if evidence.line:\n",
     "            if False and evidence.line:\n"),

    ("a question why a deploy failed asks for no story", CLAIMS,
     '    r"\\bwhy\\b[^?.!]*\\b(?:fail\\w*|broke|red)\\b|"\n',
     '    r"\\bwhy_never\\b|"\n'),

    # ── 3. the CI park, the box class, the platform's own cannot ──────────────────────────────
    ("the CI park carries four lines again", CI_PARK,
     "most_lines=ERROR_LINES,", "most_lines=EXCERPT_LINES,"),

    ("a failed preparation of the box class says nothing more", SETUP,
     "    if cause == REPOSITORY:\n        return \"\"\n    from beeverforge.product.voice",
     "    if True:\n        return \"\"\n    from beeverforge.product.voice"),

    ("the park of the box class is not given the sentence", MACHINE,
     "            why = f\"{why}\\n\\n{told}\" if told else why\n",
     "            why = why\n"),

    ("what git said is shown to an operator only", BLOCKERS,
     "    detail = failure_evidence.scrubbed(_one_line(why))[:300] if why else \"\"\n",
     "    detail = failure_evidence.scrubbed(_one_line(why))[:300] if why and f.operator "
     "else \"\"\n"),

    # ── 4. the roles are handed it before they write; the row says it itself ───────────────────
    ("the row's note does not say the stage and the line", ACTIVITIES,
     "            facts[\"note\"] = f\"{facts['note']} {why_it_failed}\".strip()\n",
     "            pass\n"),

    ("the row's why is empty", ACTIVITIES,
     "        why=why_it_failed, event_id=",
     "        why=\"\", event_id="),

    ("the Tech Lead's prompt on a card carries nothing of the record", COMMENTS,
     "    prompt += _the_record(world, pending, language)\n",
     ""),

    ("the diagnosis starts from the label only", DIAGNOSIS,
     "    parts.append(_why_its_deploy_failed(project, issue))\n",
     ""),

    ("the chat's record does not say why the deploy did not go green", STORY,
     "        why = deploy_why(history)\n        if why:\n",
     "        why = deploy_why(history)\n        if False and why:\n"),
]
