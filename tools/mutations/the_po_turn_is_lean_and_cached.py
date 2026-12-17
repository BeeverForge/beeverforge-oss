"""Proven by breaking it: the PO's turn is lean and its prefix is byte-stable (lot 6, slice 2).

FOUR CLAIMS, each cut once or more:

  1. the facts pack has ONE name, so the path the answer's instruction names does not change;
  2. what moves between turns (the requirements, the board, the glossary, the briefing, the
     question) sits BELOW the conversation, and the requirements index, glossary and capabilities
     are files, not pasted, and the map names only the lookup files that were written;
  3. the rulebook is a grammar plus act files: the lean prompt is chosen only with a pack to open
     them from, and the switch brings the whole rulebook back;
  4. a turn pays no judge for a message that cannot be an answer (a question, a paragraph).

The guard is `tests/test_the_po_turn_is_lean_and_cached.py`.
"""

TEST = "tests/test_the_po_turn_is_lean_and_cached.py"

ROLE = "beeverforge/product/role.py"
FACTS = "beeverforge/product/facts.py"

MUTATIONS = [
    ("the pack goes back to a random name per pass, so the prefix changes every turn",
     FACTS,
     "        into = root / FACTS_DIR\n",
     "        import secrets\n        into = root / f\"{_PREFIX}{secrets.token_hex(4)}\"\n"),

    ("the requirements index is pasted into the prompt again",
     ROLE,
     '        return ["", "# Requirements (the index is a file)",\n',
     '        return ["", "# Requirements (the index is a file)", requirement_index(self.corpus),\n'),

    ("the glossary is pasted into the prompt again",
     ROLE,
     '            "", "# What we have been told about this business",\n            f"{len(self.domain.live())} terms',
     '            "", "# What we have been told about this business", __import__("beeverforge.product.domain", fromlist=["x"]).glossary_index(self.domain),\n            f"{len(self.domain.live())} terms'),

    ("the board section moves above the conversation",
     ROLE,
     '"conversation": ["", conversation] if conversation else [],\n            "requirements": self._requirements_pointer(column), "agency": self._agency_section(),\n            "board": self._board_pointer(),',
     '"requirements": self._requirements_pointer(column), "agency": self._agency_section(),\n            "board": self._board_pointer(), "conversation": ["", conversation] if conversation else [],'),

    ("the lean prompt is chosen without a pack to open the acts from",
     ROLE,
     '        return bool(self.mounted.get("facts")) and self.lookup_written and not off\n',
     '        return not off\n'),

    ("the switch no longer brings the whole rulebook back",
     ROLE,
     '        return bool(self.mounted.get("facts")) and self.lookup_written and not off\n',
     '        return bool(self.mounted.get("facts")) and self.lookup_written\n'),

    ("the acts' procedures are not handed to the pack",
     ROLE,
     "        files.update(acts.files())\n",
     "        pass\n"),

    ("a question is judged as an answer to a staged proposal",
     "beeverforge/product/engine.py",
     "            and reads_as_a_reply(text)):\n",
     "            ):\n"),

    ("a question is judged as an answer to an open delivery",
     "beeverforge/product/module.py",
     "        if not reads_as_a_reply(text):\n            return \"\"\n",
     "        if False:\n            return \"\"\n"),

    ("a long paragraph is still a reply worth a judge",
     "beeverforge/product/followup.py",
     "_REPLY_MAX_WORDS = 60\n",
     "_REPLY_MAX_WORDS = 6000\n"),

    ("the stable part is no longer handed over as a system prompt",
     ROLE,
     "        take = system_chars > 0 and str(",
     "        take = False and str("),

    ("the cwd stays in front of the cached system prompt",
     "beeverforge/adapters/agent/claude_code.py",
     '            cmd += ["--exclude-dynamic-system-prompt-sections"]\n',
     "            pass\n"),

    ("the stable part is cut after the volatile map instead of before the conversation",
     ROLE,
     '        stable = "\\n".join([*parts, *self._where_things_are(), *self._map_section()])',
     '        stable = "\\n".join([*parts, *self._where_things_are(), *self._map_section(), *self._agency_section()])'),

    # ── the lean decision is one, and starts false; the guards read what reaches the model ─────
    ("a role with a pack and no lookup files written is lean", ROLE,
     "    lookup_written: bool = False", "    lookup_written: bool = True"),

    ("the dialogue's identity file need not exist for the answer to be lean", ROLE,
     "        return bool(dialogue) and dialogue != (role_prompt(self.prompt_role) or _FALLBACK)",
     "        return True"),

    ("the task text and the prompt decide lean on different conditions", ROLE,
     "        lean = self._lean_answer()\n        where =", "        lean = self._lean()\n        where ="),

    ("the prompt lists how-to files that were not written", ROLE,
     '        if any(name.startswith("how-to/") for name in written):\n',
     "        if True:\n"),

    ("the line every turn carries stops asking for every decision", "beeverforge/product/acts.py",
     # RE-PINNED 2026-12-12: the line names its marker in fewer words (room for the notice)
     "requirements>]]: one for EVERY decision you \"",
     "requirements>]]: one decision you \"", "tests/test_decision_loop.py"),

    ("the ticket act loses the bound on its title", "beeverforge/product/acts.py",
     "at most 80 characters", "at most 200 characters",
     "tests/test_a_card_is_drafted_and_judged_before_the_yes.py"),

    ("the defect act loses its rule that no requirement is needed", "beeverforge/product/acts.py",
     "DEFECT NEEDS NO WRITTEN REQUIREMENT", "DEFECT NEEDS A WRITTEN REQUIREMENT",
     "tests/test_a_malfunction_is_a_defect_without_a_written_promise.py"),

    ("a yes with a question after it is judged and recorded", "beeverforge/product/followup.py",
     "    return not (\"?\" in body and words > _QUESTION_AFTER_WORDS)", "    return True"),

    ("the map names a glossary and capabilities the pack does not have", ROLE,
     '        named += [f"`{name}`" for name in ("glossary.md", "capabilities.md") if name in written]\n',
     '        named += ["`glossary.md`", "`capabilities.md`"]\n'),
]
