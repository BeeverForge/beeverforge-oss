"""Cut each place the sizer is handed the project's guidelines, one at a time (#1008, part c).

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/1008_the_sizer_sees_the_projects_guidelines.py
"""

TEST = "tests/test_the_sizer_sees_the_projects_guidelines_on_every_harness.py"

_BASE = "beeverforge/adapters/agent/base.py"
_TECHLEAD = "beeverforge/adapters/agent/techlead.py"
_CONTEXT = "beeverforge/orchestrator/context.py"
_REHEARSAL = "beeverforge/runtime/rehearsal.py"

MUTATIONS = [
    # ── every harness, under the brief's rules ───────────────────────────────────────────────────
    ("the sizer of a harness without its own is handed no guideline, as before",
     _TECHLEAD,
     "[d for d in context.documents if is_project_guideline(d.source)]",
     "[]"),
    ("…or is handed every declared document, the decision records and the baseline with them",
     _TECHLEAD,
     "[d for d in context.documents if is_project_guideline(d.source)]",
     "list(context.documents)"),
    ("a component's own guidelines are not the project's",
     _BASE,
     '    return source == "docs.guidelines" or source.startswith("components.")\n',
     '    return source == "docs.guidelines"\n'),
    ("the budget is measured on the builder's brief, not on the text the sizer is handed",
     _BASE,
     "        if render is not None:\n",
     "        if False:\n"),
    ("a guideline the budget leaves out, or a cut one, is not named in the sizer's text",
     _TECHLEAD,
     "    declared += _notice(kept, left_out, context.prompt_budget)\n",
     ""),
    ("the job's log does not say that the sizer went without one",
     _TECHLEAD,
     "    say_what_was_left_out(fit)\n",
     ""),
    ("the guidelines are not said to bind",
     _TECHLEAD,
     'f"## Declared by this project — {_DECLARED}"',
     '"## Declared by this project"'),

    # ── once ─────────────────────────────────────────────────────────────────────────────────────
    ("a file two keys name is handed twice",
     _REHEARSAL,
     "        if at and (at in seen or (at == rule",
     "        if at and (False or (at == rule"),
    ("the earlier copy stays, so a guideline a constraints glob also finds is no guideline",
     _REHEARSAL,
     "    for d in reversed(ctx.documents):\n",
     "    for d in list(ctx.documents):\n"),
    ("the size rule's document is said again among the guidelines",
     _REHEARSAL,
     "(at == rule and not d.truncated\n",
     "(False and not d.truncated\n"),
    ("a size rule that was cut drops the guideline that holds its whole text",
     _REHEARSAL,
     "                                  and d.text.strip() in ctx.size_rule)):\n",
     "                                  )):\n"),

    # ── one nobody can read ──────────────────────────────────────────────────────────────────────
    ("a guideline the worker cannot open stops the sizing, and every job of the project",
     _CONTEXT,
     "            except OSError as exc:\n"
     "                unread.append(",
     "            except ZeroDivisionError as exc:\n"
     "                unread.append(",
     TEST + "::test_a_guideline_the_worker_cannot_open_is_named_and_the_card_is_still_sized"),
    ("…is dropped without its name",
     _CONTEXT,
     '                unread.append(f"{g} (could not be read: {type(exc).__name__})")\n',
     "",
     TEST + "::test_a_guideline_the_worker_cannot_open_is_named_and_the_card_is_still_sized"),
    ("…and is not traced, so `beeverforge explain` does not list it",
     _CONTEXT,
     '                _dropped(trace, named_by, g, UNREADABLE, '
     'f"could not be read ({exc.strerror})")\n',
     "",
     TEST + "::test_a_guideline_the_worker_cannot_open_is_named_and_the_card_is_still_sized"),
    ("a guideline that is not UTF-8 is dropped without its name",
     _CONTEXT,
     '                unread.append(f"{g} (could not be read: not UTF-8)")\n',
     "                pass\n"),
    ("a guideline that is not there is dropped without its name",
     _CONTEXT,
     '            unread.append(f"{g} (missing)")\n',
     ""),
    ("a refused guideline is dropped without its name",
     _CONTEXT,
     '            unread.append(f"{g} ({why})")\n',
     ""),
    ("the sizer of a harness without its own is not told which guidelines nobody read",
     _TECHLEAD,
     "    declared += _unread(context.guidelines_unread)\n",
     ""),
    ("the brief is not told either",
     _BASE,
     "    declared += _unread(context.guidelines_unread)\n",
     ""),
    ("the doctor's sizing crashes on a non-UTF-8 decision record",
     _CONTEXT,
     "            constraints.append(p.read_text()[:_MAX_DOC_CHARS])\n"
     "        except UnicodeDecodeError:\n",
     "            constraints.append(p.read_text()[:_MAX_DOC_CHARS])\n"
     "        except LookupError:\n",
     "tests/test_a_utf16_document_does_not_stop_build_context.py"
     "::test_the_doctor_sizing_survives_a_non_utf8_document"),
    ("the doctor's sizing crashes on a non-UTF-8 guideline",
     _CONTEXT,
     "                texts.append(doc.read_text()[:_MAX_DOC_CHARS])\n"
     "            except UnicodeDecodeError:\n",
     "                texts.append(doc.read_text()[:_MAX_DOC_CHARS])\n"
     "            except LookupError:\n",
     "tests/test_a_utf16_document_does_not_stop_build_context.py"
     "::test_the_doctor_sizing_survives_a_non_utf8_document"),
]
