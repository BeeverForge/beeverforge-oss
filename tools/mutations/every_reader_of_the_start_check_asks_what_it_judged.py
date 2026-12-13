# ruff: noqa: E501
"""Every reader of the start check asks which verdicts are conclusive, and reads the answer.

Run:  .venv/bin/python tools/mutate.py tools/mutations/every_reader_of_the_start_check_asks_what_it_judged.py

IN THE PRODUCTION CODE (rows 1 to 9): each way a reader can ignore the set is planted in a real
reader. The queue request and the board read stop asking, and ask without reading; the Tech
Lead's pack is rendered without the set, and stops asking for it; the watch stops asking for it,
and stops asking the check at all (the pinned readers turn that red); the seam stops handing the
set through.

IN THE GUARD (the rows after them): the reading is cut one decision at a time, and the planted
reader of that decision turns red. In the order of the file: asking for the set; the read after
the call; the set handed through; names and imports; the check and its module as a value; what
says "ready"; and the walk that reads no file.
"""

TEST = "tests/test_every_reader_of_the_start_check_asks_what_it_judged.py"
READING = "tests/the_start_check_readers.py"

CATALOG = "beeverforge/actions/catalog.py"
VIEW = "beeverforge/product/board_view.py"
CONVERSATION = "beeverforge/techlead/conversation.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
SIGHT = "beeverforge/techlead/sight.py"

THE_WATCH_ASKS = (
    "        found = sight.queue_not_ready(project, cards, tracker=tracker_for(project),\n"
    "                                      language=str(getattr(project, \"language\", \"\") or \"\"),\n"
    "                                      judged=judged)\n")

MUTATIONS = [
    # ── in the production code ───────────────────────────────────────────────────────────────
    ("the queue request does not ask what the check judged", CATALOG,
     "                                   siblings=[*self.todo(), card], judged=judged)",
     "                                   siblings=[*self.todo(), card])"),

    ("the queue request asks what the check judged and never reads it", CATALOG,
     "        if not asked or ref not in found or ref not in judged:",
     "        if not asked or ref not in found:"),

    ("the board read does not ask what the check judged", VIEW,
     "                                  siblings=[*todo, *cards], judged=judged)",
     "                                  siblings=[*todo, *cards])"),

    ("the board read asks what the check judged and never reads it", VIEW,
     "    unjudged = sorted(set(verdicts) - judged)\n    if unjudged:\n"
     "        gaps.append(f\"{len(unjudged)} backlog card(s) were not checked: the project's checks \"\n"
     "                    f\"could not be read\")\n"
     "    verdicts = {ref: verdict for ref, verdict in verdicts.items() if ref in judged}\n",
     ""),

    ("the pack is rendered without what the check judged", CONVERSATION,
     "        sees = {\"queue.md\": sight.render_queue(cards, verdicts, why=why, verdict_asked=asked,\n"
     "                                               judged=judged),",
     "        sees = {\"queue.md\": sight.render_queue(cards, verdicts, why=why, verdict_asked=asked),"),

    ("the pack does not ask which cards the check judged", CONVERSATION,
     "                                          language=language, judged=judged) if cards else []",
     "                                          language=language) if cards else []"),

    ("the watch does not ask which cards the check judged", ACTIVITIES,
     "                                      language=str(getattr(project, \"language\", \"\") or \"\"),\n"
     "                                      judged=judged)\n",
     "                                      language=str(getattr(project, \"language\", \"\") or \"\"))\n"),

    ("the watch stops asking the check, and no pinned reader is missed", ACTIVITIES,
     THE_WATCH_ASKS, "        found = []\n"),

    ("the seam stops handing the set through to the check", SIGHT,
     "    verdicts, _asked = judge(project, cards, tracker=tracker, language=language, judged=judged)",
     "    verdicts, _asked = judge(project, cards, tracker=tracker, language=language)"),

    # ── in the guard: asking for the set ─────────────────────────────────────────────────────
    ("the guard does not ask a reader for the set", READING,
     "        if handed is None:\n            what = f\"is called without `{param}=`\"\n",
     "        if handed is None:\n            return\n"),

    ("a set nobody can read is taken for a name", READING,
     "        elif not isinstance(handed, ast.Name):\n            what = f\"is handed",
     "        elif False:\n            what = f\"is handed"),

    ("a call outside any function is taken for one inside", READING,
     "        elif site.top is None:\n", "        elif False:\n"),

    ("a set handed by position is not seen", READING,
     "        if param in places:\n", "        if False:\n"),

    # ── the read after the call ──────────────────────────────────────────────────────────────
    ("the guard accepts a set nobody reads", READING,
     "        elif _Order(site.inner or site.top, site.call, handed.id, filled).read_after():\n",
     "        elif True:\n"),

    ("two calls handed the same set count as each other's read", READING,
     "            if not (isinstance(node, ast.Name) and node.id == self.name\n"
     "                    and id(node) not in self.filled):\n",
     "            if not (isinstance(node, ast.Name) and node.id == self.name):\n"),

    ("a read written before the call counts as a read of what it judged", READING,
     "            if _at(node) >= _end(self.call):\n"
     "                if met is None or not _apart(*met):\n"
     "                    return True\n"
     "            elif met is not None and _comes_round(*met):\n"
     "                return True\n",
     "            if met is None or not _apart(*met):\n"
     "                return True\n"),

    ("a read in the other arm of the same if counts", READING,
     "    if isinstance(parent, (ast.If, ast.IfExp)) and {where, name} == {\"body\", \"orelse\"}:\n        return True\n",
     ""),

    ("a read in another case of the same match counts", READING,
     "    if isinstance(parent, ast.Match) and where == name == \"cases\" and theirs is not mine:\n        return True\n",
     ""),

    ("a read in another handler of the same try, or in its else, counts", READING,
     "    if isinstance(parent, ast.Try) and where == \"handlers\" and (\n"
     "            name == \"orelse\" or (name == \"handlers\" and theirs is not mine)):\n        return True\n",
     ""),

    ("the test of a conditional expression counts as read after its arm", READING,
     "    if isinstance(parent, ast.IfExp) and name == \"test\":\n        return True\n", ""),

    ("the conditions of a comprehension count as read after its element", READING,
     "    return isinstance(parent, _COMPREHENSIONS) and name == \"generators\" != where\n",
     "    return False\n"),

    ("the test of a while does not count, though it reads after every round", READING,
     "    if isinstance(parent, ast.While) and where == \"body\" and name == \"test\":\n        return True\n",
     ""),

    ("the element of a comprehension does not count, though it follows its iterable", READING,
     "    return isinstance(parent, _COMPREHENSIONS) and where == \"generators\" != name\n",
     "    return False\n"),

    ("what is read after the name was given another value counts", READING,
     "            if not reads or (barrier is not None and _at(node) >= barrier):\n",
     "            if not reads:\n"),

    ("an assignment that reads the set in its value is taken for one that does not", READING,
     "            ends = _end(parent) if isinstance(parent, (ast.Assign, ast.AnnAssign)) else _at(node)\n",
     "            ends = _at(node)\n"),

    ("the read of a call that runs later is looked for in the function around it", READING,
     "_Order(site.inner or site.top, site.call, handed.id, filled)",
     "_Order(site.top, site.call, handed.id, filled)"),

    # ── the set handed through ───────────────────────────────────────────────────────────────
    ("a function that hands its parameter through is never held, so its callers are not looked at", READING,
     "                                mine[handed.id] = depth + 1\n                                grew = True\n",
     "                                pass\n"),

    ("a function that hands its parameter through is let off, held or not", READING,
     "            if handed.id in table.get((site.module.name, site.top.name), {}):\n                return True\n",
     "            return True\n"),

    ("the set is followed through one round of functions only", READING,
     "        grew = True\n        while grew:\n            grew = False\n",
     "        for grew in (False,):\n"),

    ("a set is followed past the bound and nothing says so", READING,
     "                            if handed.id not in mine and depth < DEPTH:\n",
     "                            if handed.id not in mine:\n"),

    ("a function is held for the first set it hands through and no other", READING,
     "                            if handed.id not in mine and depth < DEPTH:\n",
     "                            if not mine and depth < DEPTH:\n"),

    ("a method that hands its parameter through is taken for a function the guard can follow", READING,
     "        return self.top is not None and self.module.defs.get(getattr(self.top, \"name\", \"\")) is self.top\n",
     "        return self.top is not None\n"),

    ("a function that passes its parameter on and that nothing calls is let off", READING,
     "            if any(params.values()) and (mod, name) not in called and mod != SIGHT:\n",
     "            if False:\n"),

    ("a parameter given a new value before the call still counts as passed on", READING,
     "                return None if again else fn\n", "                return fn\n"),

    ("a function under a module-level if is not at the top of its module", READING,
     "            elif isinstance(node, _BLOCKS):\n", "            elif False:\n"),

    # ── names and imports ────────────────────────────────────────────────────────────────────
    ("a relative import is not resolved", READING,
     "                if node.level:      # relative: from the file's own package, `level - 1` up\n",
     "                if False:\n"),

    ("a module that only imports the check, or its module, hides it", READING,
     "            more, others = self._named(origin, real, hops - 1)\n"
     "            modules |= more\n            things |= others\n",
     "            things.add((base, real))\n"),

    ("the check's module reached as an attribute of the module that imports it is not seen", READING,
     "                if mod in self.by_name:\n                    found |= self._named(self.by_name[mod], expr.attr)[0]\n",
     ""),

    ("a local named like a held function is taken for it", READING,
     "            return set() if expr.id in own else self._named(m, expr.id)[1]\n",
     "            return self._named(m, expr.id)[1]\n"),

    ("a parameter named like the check's module is taken for it", READING,
     "            return set() if expr.id in own else self._named(m, expr.id)[0]\n",
     "            return self._named(m, expr.id)[0]\n"),

    # ── the check and its module as a value ──────────────────────────────────────────────────
    ("the check taken as a value is not seen", READING,
     "            for target in sorted(self._targets(m, node, own) & held):\n",
     "            for target in ():\n"),

    ("the module of the check taken as a value is not seen", READING,
     "            if self._modules_of(m, node, own) & homes:\n", "            if False:\n"),

    # ── what says ready ──────────────────────────────────────────────────────────────────────
    ("the guard does not look at what says ready of every card not blocked", READING,
     "TOLD = {(SIGHT, \"render_queue\"): \"judged\"}", "TOLD = {}"),

    ("what says ready is told another set than the one a check filled", READING,
     "                if name == handed.id and (inside or (\n", "                if (inside or (\n"),

    ("what says ready is told a set a check fills only afterwards", READING,
     "                        _end(fill) <= _at(site.call)\n", "                        True\n"),

    ("what says ready is told a name given another value since the check", READING,
     "                        and not _Order(site.top, fill, name, set()).bound_again(_at(site.call)))):\n",
     "                        )):\n"),

    ("a check written inside the call that is told is not seen as filling it", READING,
     "                inside = _at(site.call) <= _at(fill) and _end(fill) <= _end(site.call)\n",
     "                inside = False\n"),

    # ── the walk ─────────────────────────────────────────────────────────────────────────────
    ("the walk reads no file, and the guard passes on a tree it never looked at", TEST,
     "            for path in sorted(package.rglob(\"*.py\"))}", "            for path in ()}"),
]
