"""#1298: seven fixed bounds that cut in silence say so, or the work goes on another way.

    python tools/mutate.py tools/mutations/1298_a_cut_is_said_where_it_is_read.py
"""

TEST = "tests/test_a_cut_is_said_where_it_is_read.py"
BASE = "beeverforge/adapters/agent/base.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
REHEARSAL = "beeverforge/runtime/rehearsal.py"
COMMENTS = "beeverforge/techlead/comments.py"

MUTATIONS = [
    ("a cut text is handed on with no mark", "beeverforge/util/cut.py",
     '    return f"{text[:most]}\\n\\n{cut_mark(what, len(text), most, rest)}"\n',
     "    return text[:most]\n"),

    # ── what a repair pass must fix ─────────────────────────────────────────────────────────────
    *[(f"{harness} keeps the beginning of the failures and drops the end",
       f"beeverforge/adapters/agent/{harness}.py",
       "failures=failures_shown(failure_log))", "failures=failure_log[:12000])")
      for harness in ("codex", "kimi", "opencode")],

    ("the failures are cut in the middle and nothing says so", BASE,
     "[... this was cut here: {total:,} characters in total, the ", "[... "),

    ("a long log is cut without looking for its error lines", BASE,
     "    if ERROR_TOKEN in failure_log:\n", "    if False:\n"),

    ("the middle cut is not held to the bound by its mark", BASE,
     "    shown = cut(half)\n    while len(shown) > FAILURES_MAX_CHARS:\n"
     "        half -= len(shown) - FAILURES_MAX_CHARS\n        shown = cut(half)\n",
     "    shown = cut(half)\n"),

    # ── a person's comment ──────────────────────────────────────────────────────────────────────
    ("a long comment is quoted as if it were whole", COMMENTS,
     'body=first_of(pending.body, QUOTED, "this comment")', "body=pending.body[:QUOTED]"),

    ("the Tech Lead is not asked to tell the writer", COMMENTS,
     "    if len(pending.body) > QUOTED:\n", "    if False:\n"),

    # ── a declared document, in a review ────────────────────────────────────────────────────────
    ("a review is handed a cut record as the whole of it", "beeverforge/orchestrator/context.py",
     "    documents = [_cut_said(d) for d in documents]\n", ""),

    ("every document of a review is said to be cut", "beeverforge/orchestrator/context.py",
     "    if not doc.truncated:\n        return doc\n", ""),

    ("a caller of the review's fit is not one of the review's two", "beeverforge/orchestrator/context.py",
     "    return _fit(_constraint_documents(manifest, repo_path, records=records), measure, budget,",
     "    return _fit_other(_constraint_documents(manifest, repo_path, records=records), measure, budget,"),

    # ── the project's size rule ─────────────────────────────────────────────────────────────────
    ("the rule is cut, and where the rest is is not said", "beeverforge/orchestrator/size_rule.py",
     'f"The rest binds too: read it in `{named}`."', '""'),

    # ── the ninth card a card's text names ──────────────────────────────────────────────────────
    ("the sizer is not told of the cards that were not looked up", ACTIVITIES,
     '                            **({"waits_not_looked_up": more} if more else {}),\n', ""),

    ("the rehearsal drops them on the way to the prompt", REHEARSAL,
     "    ctx.waits_not_looked_up = list(waits_not_looked_up)\n", ""),

    ("the log no longer says it", ACTIVITIES,
     "BEEVERFORGE_WAITS_NAMED_NOT_LOOKED_UP", "BEEVERFORGE_WAITS_NAMED"),

    ("a card it waits for already takes a turn of the lookup", ACTIVITIES,
     " for ref, sentence in named if ref_label(ref).lower() not in certain]\n",
     " for ref, sentence in named]\n"),

    ("a dependency on a card not looked up does not become a wait decision", ACTIVITIES,
     "        if needed:\n            says = list(waits_for)\n",
     "        if False:\n            says = list(waits_for)\n"),

    # ── a card with more criteria than a plan has steps ─────────────────────────────────────────
    ("the plan of the twenty-first criterion is dropped again", REHEARSAL,
     "        if len(kept) < STEPS_MAX or (n <= criteria and n not in planned):\n",
     "        if len(kept) < STEPS_MAX:\n"),

    ("the door reads the answer without the card's number of criteria", ACTIVITIES,
     "_parse_verdict(sizer_text, criteria=len(ticket.acceptance_criteria or []))",
     "_parse_verdict(sizer_text)"),

    ("…and drops them when it reads the plan", ACTIVITIES,
     "                           criteria=len(ticket.acceptance_criteria or []))\n    needed =",
     "                           )\n    needed ="),

    ("a dump is no longer bounded", REHEARSAL,
     "(n <= criteria and n not in planned)", "(n not in planned or n > criteria)"),

    ("the builder is not told that steps were left out", REHEARSAL,
     "    if not left_out:\n        return []\n", "    return []\n"),

    # ── a sheet's columns ───────────────────────────────────────────────────────────────────────
    ("a sheet's columns are dropped and the notes do not say it",
     "beeverforge/adapters/extract/office.py", "        if beyond:\n", "        if False:\n"),
]
