"""Proven by breaking it: the PO's turn is lean and its prefix is byte-stable (lot 6, slice 2).

FOUR CLAIMS, each cut once or more:

  1. the facts pack has ONE name, so the path the answer's instruction names does not change;
  2. what moves between turns (the requirements, the board, the glossary, the briefing, the
     question) sits BELOW the conversation, and the requirements index, glossary and capabilities
     are files, not pasted;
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
]
