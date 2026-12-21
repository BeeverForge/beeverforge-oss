"""Two cards that touch one serial path never run together (#1323), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1323_serial_paths_are_never_touched_by_two_cards_at_once.py

A project names serial paths in its manifest; the queue holds the second card that would touch one
while a running card does, and says the path. The claims, each a row:

  1. what a card touches: a path its text names, a person's or the sizer's areas (an undeclared one
     is its top-level folder; areas read from the card's own text are not), and a running card's
     pull request files — and a glob and a serial path meet WHICHEVER IS WIDER (review F1), each
     read as `_touches` reads it: a glob, its bare prefix, a plain path and what is under it;
  2. the manifest: a `[` nothing closes is refused, a `]` alone is not (review F6), and the
     loader's refusal cannot be written by a manifest;
  3. the decision: a refused list holds every card with one ahead, a card whose reading failed
     holds the card that touches a serial path, and only that card, by the serial branch (F5);
  4. what is said: the cause as a word of the sentence's own language, never the loader's English
     sentence nor what a forge answered (review F3), and the board's record keeps it;
  5. the scan: the serial paths come with the area map, in one read of the manifest; a running
     card's pull request is asked; a card's record is read only when its wait may have changed,
     every card once when the last pass is not known (review F4); a wait is written once — a
     forge's changing answer is still one wait — and its end is written.
"""

TEST = "tests/test_serial_paths_are_never_touched_by_two_cards_at_once.py"

VALIDATION = "beeverforge/orchestrator/validation.py"
AREAS = "beeverforge/areas.py"
MANIFEST = "beeverforge/contracts/manifest.py"
OVERLAP = "beeverforge/runtime/overlap.py"
LANES = "beeverforge/runtime/lanes.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
SERIAL_HOLD = "beeverforge/lifecycle/serial_hold.py"

MUTATIONS = [
    # 1. what a card touches
    ("REVIEW F1: an area glob is matched one way only", AREAS,
     "or any(globs_overlap(p, g) for p in named if p)]",
     "or any(_touches(p, g) for p in named if p)]"),
    ("a star never takes the other side's character", VALIDATION,
     "                steps.append(((i, j + 1), _a_character_of_both(\"?\", pb)))",
     "                pass"),
    ("a glob's bare prefix is not under it", VALIDATION,
     "        return [_pieces(pattern), bare, [*bare, \"/\", None]]\n",
     "        return [_pieces(pattern)]\n"),
    ("a plain path covers nothing under it", VALIDATION,
     "    return [plain, [*plain, \"/\", None]]\n",
     "    return [plain]\n"),
    ("two sets meet whatever characters they hold", VALIDATION,
     "    return next((ch for ch in asked if fnmatchcase(ch, a) and fnmatchcase(ch, b)), None)\n",
     "    return next(iter(asked))\n"),
    ("a person's areas are not read", AREAS,
     "    if source in SOURCES[:2]:\n        for area in found:\n",
     "    if False:\n        for area in found:\n"),
    ("areas read from the card's own text are read too", AREAS,
     "    if source in SOURCES[:2]:\n        for area in found:\n",
     "    if True:\n        for area in found:\n"),
    ("an area the map does not declare stands for nothing", AREAS,
     "    return [] if area in (ROOT, UNKNOWN) or not _clean(area) else [_clean(area)]\n",
     "    return []\n"),
    ("a pull request's files are not read", AREAS,
     "            if any(_touches(f, g) for f in changed) or any(",
     "            if any("),

    # 2. the manifest
    ("REVIEW F6: an open set reads as closed", VALIDATION,
     "    return j if j < len(pattern) else -1\n",
     "    return j if j < len(pattern) else len(pattern) - 1\n"),
    ("REVIEW F6: brackets are counted, not paired", AREAS,
     "        if opens_a_set_it_never_closes(g):\n",
     "        if g.count(\"[\") != g.count(\"]\"):\n"),
    ("the loader's refusal can be written by a manifest", MANIFEST,
     "                if k not in (\"serial_paths_refused\", \"serial_paths_problem\")}\n",
     "                if k != \"serial_paths_problem\"}\n"),

    # 3. the decision
    ("a refused list holds nothing", OVERLAP,
     "            if serial_refused:\n",
     "            if False:\n"),
    ("REVIEW F5: an unread card is held by its areas alone", OVERLAP,
     "    unread = ref if mine is None else other\n",
     "    return None\n    unread = ref if mine is None else other\n"),
    ("a card that touches no serial path waits behind an unread one", OVERLAP,
     "    if mine is not None and not mine:\n        return None",
     "    if False:\n        return None"),

    # 4. what is said
    ("REVIEW F3: a refused list is said in English whatever the language", LANES,
     "        reason = said_serial_refusal(cause, detail, lang)\n",
     "        reason = said_serial_refusal(cause, detail, \"en\")\n"),
    ("REVIEW F3: which read failed is said in English whatever the language", LANES,
     "        reason = _SAID_SERIAL_CAUSE.get(cause, _SAID_SERIAL_CAUSE[\"\"])[lang]",
     "        reason = _SAID_SERIAL_CAUSE.get(cause, _SAID_SERIAL_CAUSE[\"\"])[\"en\"]"),
    ("which read failed is lost", OVERLAP,
     "    return Hold(behind=other, area=SERIAL_UNREAD, unread=unread, cause=str(why),\n",
     "    return Hold(behind=other, area=SERIAL_UNREAD, unread=unread, cause=\"\",\n"),
    ("the files' failure is said as the forge's", ACTIVITIES,
     "                step = \"files\"\n",
     "                pass\n"),
    ("the board's record forgets the cause", LANES,
     "                         cause=str(h.get(\"cause\", \"\") or \"\"),\n",
     "                         cause=\"\",\n"),

    # 5. the scan
    ("the serial paths are not asked", ACTIVITIES,
     "    if globs and not refused:\n",
     "    if False:\n"),
    ("a running card's pull request is not asked", ACTIVITIES,
     # RE-PINNED (#742): the pull request is looked for under the prefix its card's job had
     "            pr, _ = await asyncio.wait_for(\n"
     "                asyncio.to_thread(job_branch.pull_request_of, project, ref.lstrip(\"#\"), "
     "forge),\n                timeout=30)\n",
     "            pr = None\n"),
    ("REVIEW F4: the hold reads the manifest again for the serial paths", ACTIVITIES,
     "                                                    tracker=tracker, queue_map=queue_map,\n",
     "                                                    tracker=tracker,\n"),
    ("REVIEW F4: every card's record is read on every scan", ACTIVITIES,
     "    if last is None:\n        for ref in admitted:\n",
     "    if True:\n        for ref in admitted:\n"),
    ("REVIEW F4: the last pass is not handed in", ACTIVITIES,
     "            lanes.last_holds(project.name), seen.get(\"predictions\"),\n",
     "            None, seen.get(\"predictions\"),\n"),
    ("REVIEW F4: no record of the last pass is read as nothing held", LANES,
     "    from beeverforge.runtime.overlap import Hold\n\n    try:\n"
     "        data = json.loads(_record_path(project).read_text())\n"
     "    except FileNotFoundError:\n        return None\n",
     "    from beeverforge.runtime.overlap import Hold\n\n    try:\n"
     "        data = json.loads(_record_path(project).read_text())\n"
     "    except FileNotFoundError:\n        return {}\n"),
    ("a wait is written at every scan", SERIAL_HOLD,
     "                and all(last.facts.get(k, \"\") == facts[k] for k in _THE_WAIT)):\n",
     "                and False):\n"),
    ("a forge's changing answer is a new wait", SERIAL_HOLD,
     "_THE_WAIT = (\"behind\", \"cause\", \"area\", \"path\", \"reason\", \"unread\", "
     "\"lane_idle\")\n",
     "_THE_WAIT = (\"behind\", \"cause\", \"area\", \"path\", \"reason\", \"unread\", "
     "\"lane_idle\", \"detail\")\n"),
    ("the end of a wait is never written", ACTIVITIES,
     "            if serial_hold.record_lifted(project, ref, tracker=tracker, cause=cause):\n",
     "            if False:\n"),
]
