"""The role's memory keeps up with a busy conversation - proven by breaking it.

THE CLAIMS, each held by the test file named on its row:

  1. **The pass reads span after span of one conversation**, oldest first, up to the quiet time:
     a conversation in use is not skipped whole, a line over the span's size is a span of its own,
     a failed span keeps the later ones of its conversation waiting, a line over the size of a span is read with the one beside it, lines that are no exchange are passed over, a paused model ends the pass
     quietly, and a further pass is asked for only when this one read something.
  2. **The tick runs the pass again while it is behind**, behind a patch marker, bounded by count,
     never failing the tick.
  3. **The search before a turn finds what the prompt no longer holds**: only the lines the prompt
     carries word for word are left out.
  4. **The health answer says when the memory is a day behind**, in numbers, and the operators are
     told once by a notice while it lasts.
  5. **The distillation into the context repository is as it was**: a conversation whose next line
     is over a span waits and the next conversation is read.
"""

MEMORY = "tests/test_the_roles_memory_catches_up_with_a_conversation_that_grows.py"
TICK = "tests/test_the_tick_runs_the_roles_memory_again_while_it_is_behind.py"
SEARCH = "tests/test_the_search_before_a_turn_finds_what_the_prompt_no_longer_holds.py"
HEALTH = "tests/test_a_product_whose_memory_is_a_day_behind_says_so_in_numbers.py"

TEST = MEMORY

DISTIL = "beeverforge/product/distil.py"
REMEMBER = "beeverforge/product/remember.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
READY = "beeverforge/runtime/ready.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
HEALTH_PY = "beeverforge/observability/factory_health.py"

MUTATIONS = [
    # ── 1. span after span ───────────────────────────────────────────────────────────────────
    ("a pass reads one span per conversation, as before", DISTIL,
     "        left = max(1, catch_up)\n", "        left = 1\n", MEMORY),

    ("a line over the span's size is taken alone, and its conversation stops at it", DISTIL,
     "    return taken if len(taken) >= MIN_LINES else fresh[:MIN_LINES]\n",
     "    return taken\n", MEMORY),

    ("a chunk that is no exchange is counted as a span read", DISTIL,
     "                ready.append(span)\n                left -= 1\n",
     "                ready.append(span)\n            left -= 1\n", MEMORY),

    ("a conversation stops at the first chunk that is no exchange", DISTIL,
     "            if span is not None:\n                ready.append(span)\n                left -= 1\n",
     "            if span is None:\n                break\n            if span is not None:\n"
     "                ready.append(span)\n                left -= 1\n", MEMORY),

    ("a conversation in use is skipped whole until its newest line is quiet", DISTIL,
     "        if catch_up:\n            fresh = _older_than(fresh, cutoff)\n",
     "        if False:\n            fresh = _older_than(fresh, cutoff)\n", MEMORY),

    ("the spans after a failed one are read, and its lines lost", REMEMBER,
     "        if span.digest in waiting:\n            continue",
     "        if False:\n            continue", MEMORY),

    ("a model that is paused is counted as a conversation that cannot be read", REMEMBER,
     "                if _PAUSED.search(reading.error):\n",
     "                if False:\n", MEMORY),

    ("a further pass is asked for although this one read nothing", REMEMBER,
     "report.more = bool(found.lines) and report.read > 0 and not report.paused",
     "report.more = bool(found.lines)", MEMORY),

    # ── 2. the tick runs it again ────────────────────────────────────────────────────────────
    ("the tick runs the memory pass again for a history recorded without the marker", WORKFLOW,
     "        if workflow.patched(_THE_MEMORY_CATCHES_UP):\n",
     "        if True:\n", TICK),

    ("the tick never runs the memory pass again", WORKFLOW,
     "        if workflow.patched(_THE_MEMORY_CATCHES_UP):\n",
     "        if False:\n", TICK),

    ("the tick goes on whatever the pass says", WORKFLOW,
     "            if not (got or {}).get(\"more\"):\n                break\n",
     "            if False:\n                break\n", TICK),

    ("the number of further passes has no bound", WORKFLOW,
     "MEMORY_EXTRA_PASSES = 8\n", "MEMORY_EXTRA_PASSES = 800\n", TICK),

    ("a pass that failed fails the tick", WORKFLOW,
     "            except ActivityError as exc:\n                workflow.logger.warning(\"the memory",
     "            except ZeroDivisionError as exc:\n                workflow.logger.warning(\"the memory",
     TICK),

    ("the activity never says there is more", ACTIVITIES,
     "    return {\"said\": report.sentence(), \"more\": bool(report.more)}",
     "    return {\"said\": report.sentence(), \"more\": False}", TICK),

    # ── 3. the search before a turn ──────────────────────────────────────────────────────────
    ("the search leaves the whole conversation out whatever the prompt holds", "beeverforge/product/index/retrieval.py",
     "exclude=conversation, exclude_from=held_from,",
     "exclude=conversation,", SEARCH),

    ("the engine does not tell the module what the prompt holds", "beeverforge/product/engine.py",
     "    ex.held_from = min((str(t.ts) for t in got.verbatim if t.ts), default=\"\")\n",
     "    ex.held_from = \"\"\n", SEARCH),

    ("the module does not hand it to the search", "beeverforge/product/module.py",
     "            held_from=str(getattr(module, \"_held_from\", \"\") or \"\"))",
     "            held_from=\"\")", SEARCH),

    # ── 4. the health answer ─────────────────────────────────────────────────────────────────
    ("a memory that is days behind is said as up to date", HEALTH_PY,
     "    lag = _age(source.get(\"oldest\"), now) if source.get(\"oldest\") else 0.0\n",
     "    lag = 0.0\n", HEALTH),

    # ── 5. the operators are told ────────────────────────────────────────────────────────────
    ("the operators are told at every tick while the memory is behind", REMEMBER,
     "or not held.get(\"oldest\") or held.get(\"told\"):",
     "or not held.get(\"oldest\"):", TICK),

    ("the operators are told although the memory is less than a day behind", REMEMBER,
     ").total_seconds() < 3600 * warn_hours:",
     ").total_seconds() < 0:", TICK),

    ("the operators' notice is not kept as said", ACTIVITIES,
     "        remember.mark_told(project)\n", "", TICK),

    ("the record forgets that the operators were told at every pass", REMEMBER,
     "                told = str((read_lag(project) or {}).get(\"told\") or \"\")",
     "                told = \"\"", TICK),

    ("the record keeps that the operators were told after the memory caught up", REMEMBER,
     "        if found.lines:\n            try:\n                told",
     "        if True:\n            try:\n                told", TICK),

    ("the tick never tells the operators", WORKFLOW,
     "        if workflow.patched(_THE_OPERATORS_HEAR_THE_MEMORY):\n",
     "        if False:\n", TICK),

    ("the tick tells the operators on a history recorded before the notice", WORKFLOW,
     "        if workflow.patched(_THE_OPERATORS_HEAR_THE_MEMORY):\n",
     "        if True:\n", TICK),

    ("a pass with nothing due loads the recall index again", ACTIVITIES,
     "        if at is not None and not held.get(\"lines\") and \\\n",
     "        if False and \\\n", TICK),

    ("the notice has no word in the language of the project", READY,
     "    return words[\"memory_behind\"].format(",
     "    return _words(\"en\")[\"memory_behind\"].format(", TICK),

    # ── 6. the moment of a line is one string ────────────────────────────────────────────────
    ("the index keeps the moment of a turn in another form than the transcript's", "beeverforge/product/index/items.py",
     "                extra={\"ts\": str(said.ts)})",
     "                extra={\"ts\": str(said.ts)[:19]})", SEARCH),
]
