"""The hold compares paths (#1304, part a), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1304_the_hold_compares_paths.py

With a lane above one and no `areas:` map, two cards whose predicted paths are disjoint run side
by side, and two that share a path do not. A declared `areas:` map widens a path to its area; a
card with `areas:` in its front matter is compared by those; a directory is compared with
directories, never with files beneath it; no predicted path is unknown; a running card's branch
changes and its prediction both count; the sizer's paths are kept for the digest and outlive a
move of the commits; a contract-admitted card has its contract and its text's paths; a forge or a
record that cannot be read is unknown with the reason said; one lane reads and computes nothing
new. The claims, each a row:

  1. two lanes without a map compare files, not the top-level directory; a shared path holds, and
     two files in one directory run together;
  2. the sizer's recorded paths are used for the card's digest and outlive a move of the commits,
     and paths recorded for another digest are not; a contract-admitted card has the paths its
     contract and text name;
  3. a declared `areas:` map widens a path to its area; a card with `areas:` in its front matter is
     compared by those and not its text;
  4. a directory prediction is compared with directories named — never with files beneath it —
     and no predicted path overlaps everything;
  5. a running card is compared by what its branch changed and by what it predicted;
  6. a forge or a record that cannot be read counts as unknown and says the reason;
  7. one lane reads nothing new and computes nothing new;
  8. a directory named in a card's text keeps its own recorded area, and an unknown hold's sentence
     names the card whose read failed;
  9. a dot-directory keeps its leading dot in the sizer's touches, a path hold's sentence says
     the same path, and the verdict's digest is taken after the sizer's paths are written on the
     card.
"""

TEST = "tests/test_a_card_is_held_for_the_paths_it_will_change.py"

AREAS = "beeverforge/areas.py"
OVERLAP = "beeverforge/runtime/overlap.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
LANES = "beeverforge/runtime/lanes.py"
SIZER = "beeverforge/org_defaults/roles/sizer.md"

MUTATIONS = [
    # 1. paths compared instead of the top-level directory
    ("two lanes with no map fall back to the top-level directory", AREAS,
     "    return Prediction(\"paths\", tuple(paths))\n",
     "    return Prediction(\"areas\", tuple(area_of(p, None) for p in paths))\n"),
    ("two files with the same name in different directories meet", OVERLAP,
     "    return a.strip(\"/\") == b.strip(\"/\")\n",
     "    return a.strip(\"/\").rsplit(\"/\", 1)[-1]"
     " == b.strip(\"/\").rsplit(\"/\", 1)[-1]\n"),

    # 2. the sizer's paths for the digest, and the contract's paths
    ("the sizer's recorded paths are not used", ACTIVITIES,
     "    found = verdicts.get(canonical_ref(ref)) if verdicts else None\n",
     "    found = None\n"),
    ("the sizer's paths for another digest are used", ACTIVITIES,
     "        if verdict.touches and verdict.digest == digest:\n",
     "        if verdict.touches:\n"),
    ("a later verdict without touches hides the sizer's paths", ACTIVITIES,
     "    for verdict in found:\n",
     "    for verdict in found[:1]:\n"),
    ("a contract's named path is not read", AREAS,
     "        paths = _cleaned_paths([*named_paths(_text_of(card)), *contract_paths(card)])\n",
     "        paths = _cleaned_paths(list(named_paths(_text_of(card))))\n"),

    # 3. the declared map, and a person's areas
    ("a declared areas map does not widen a path to its area", AREAS,
     "    if area_map:\n",
     "    if False:\n"),
    ("an unreadable manifest's map is taken as no map and compares paths file by file", AREAS,
     "    if area_map is None:\n",
     "    if False:\n"),
    ("a person's `areas:` in the front matter is ignored", AREAS,
     "    if source == \"card\":\n",
     "    if False:\n"),
    ("a top-level directory is widened to root instead of its own area", AREAS,
     "    return head if sep or (directory and head) else ROOT\n",
     "    return head if sep else ROOT\n"),
    ("the sizer prompt does not ask for a directory's trailing slash", SIZER,
     "and end a directory with a trailing `/` (for example `src/api/`); leave it\n",
     "leave it\n",
     "tests/test_the_sizer_names_the_area_it_expects_to_touch.py"),

    # 4. directories, and no prediction
    ("a directory prediction is compared with files beneath it", OVERLAP,
     "    if _is_a_directory(a) or _is_a_directory(b):\n"
     "        return _is_a_directory(a) and _is_a_directory(b) and _a_directory_meets(a, b)\n",
     "    if _is_a_directory(a) or _is_a_directory(b):\n"
     "        return a.strip(\"/\").startswith(b.strip(\"/\"))"
     " or b.strip(\"/\").startswith(a.strip(\"/\"))\n"),
    ("a directory does not meet the same directory another names", OVERLAP,
     "    return one == other or one.startswith(other + \"/\") or other.startswith(one + \"/\")\n",
     "    return False\n"),
    ("a card with no predicted path overlaps nothing", OVERLAP,
     "    if mine.kind == \"unknown\" or theirs.kind == \"unknown\":\n",
     "    if False:\n"),

    # 5. what a running card changed on its branch
    ("a running card's changed paths are not read", ACTIVITIES,
     "                files = [c.path for c in changed_files]\n",
     "                files = []\n"),
    ("a forge that answers None is taken as no pull request", ACTIVITIES,
     "            if pr is None:\n",
     "            if False:\n"),
    ("a forge without a file list is asked for its files and counted unknown", ACTIVITIES,
     "            if pr and callable(getattr(forge, \"changed_files\", None)):\n",
     "            if pr:\n"),
    ("a forge's failure is taken as an empty change", ACTIVITIES,
     "            changed[ref], causes[ref] = None, (step, answered)\n",
     "            changed[ref], causes[ref] = [], (step, answered)\n"),

    # 6. a read that fails is unknown, with the reason said
    ("a record that cannot be read is guessed from the text", ACTIVITIES,
     "        if verdicts is None:\n",
     "        if False:\n"),
    ("the reason a path prediction is unknown is not said", LANES,
     "    elif area == UNKNOWN and cause:\n",
     "    elif False:\n"),

    # 7. one lane: nothing new read or computed
    ("the hold reads the predictions with one lane", ACTIVITIES,
     "    if not admitted or not overlap.is_on(project, lane):\n",
     "    if not admitted:\n"),

    # 8. a text directory's recorded area, and the card an unknown hold's sentence names
    ("a directory named in a card's text is recorded as root instead of its own area", AREAS,
     "    if (from_text := _areas_of(named_paths(text), area_map)):\n",
     "    if (from_text := _areas_of(paths_in(text), area_map)):\n"),
    ("an unknown hold's sentence names the card ahead though the waiting card's read failed",
     OVERLAP,
     "                    who = other if theirs.cause else str(ref)\n",
     "                    who = other\n"),

    # 9. review F1, a path hold's sentence, and the digest after the areas write
    ("a dot-directory loses its leading dot in the sizer's paths", ACTIVITIES,
     "            touches=[keeping_a_directory(p)[:200]\n",
     "            touches=[str(p).strip().replace(\"\\\\\", \"/\").lstrip(\"./\")[:200]\n",
     "tests/test_the_sizer_names_the_area_it_expects_to_touch.py"),
    ("a path hold reuses the sentence that says the same area", LANES,
     "           SERIAL_REFUSED: \"serial_refused\"}.get(area, \"overlaps_path\" if path else "
     "\"overlaps\")\n",
     "           SERIAL_REFUSED: \"serial_refused\"}.get(area, \"overlaps\")\n"),
    ("the verdict's digest is taken before the sizer's paths are written on the card", ACTIVITIES,
     "    return again, endings.digest(again), _said_since(project, issue, tracker)\n",
     "    return again, digest, _said_since(project, issue, tracker)\n",
     "tests/test_a_card_is_rehearsed_before_the_lane.py"),
]
