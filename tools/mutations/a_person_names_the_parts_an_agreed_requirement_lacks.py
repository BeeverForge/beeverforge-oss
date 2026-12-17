"""The parts an agreed requirement lacks are named, confirmed by one yes, and filed alone — proven by
breaking it.

THE CLAIMS, each held by `tests/test_a_person_names_the_parts_an_agreed_requirement_lacks.py`:

  1. parts said in a shape nobody reads are a lost act, never the whole breakdown;
  2. the question lists what the yes files, and nothing is written down before it nor started
     without it;
  3. a part with a card is said and not written down, and one whose card was given up has none;
  4. the breakdown files those parts and nothing else, and answers for each;
  5. one that never answered for them leaves them for the next, and one that did is not repeated;
  6. the catalogue's row takes the same parts, and refuses what it cannot read.
"""

TEST = "tests/test_a_person_names_the_parts_an_agreed_requirement_lacks.py"

ROLE = "beeverforge/product/role.py"
LACKING = "beeverforge/product/lacking.py"
UNFILED = "beeverforge/product/unfiled.py"
MODULE = "beeverforge/product/module.py"
CONFIRM = "beeverforge/product/confirm.py"
ENGINE = "beeverforge/product/engine.py"
CATALOG = "beeverforge/actions/catalog.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    # ── 1. the marker ──────────────────────────────────────────────────────────────────────────
    ("parts with no title in them are read as parts", ROLE,
     "(?=[^\\n\\]]*\\w)", ""),
    ("what follows the number is ignored", ROLE,
     "    + rf\"(?P<missing>{_THEIR_WORDS}+?)\\s*)?\\]\\]\", re.IGNORECASE)\n",
     "    + rf\"(?P<missing>{_THEIR_WORDS}+?)\\s*)?[^\\]]*\\]\\]\", re.IGNORECASE)\n"),

    # ── 2. the question and the yes ────────────────────────────────────────────────────────────
    ("the yes is staged without the parts", ENGINE,
     "            parts = {\"missing\": list(lacks.parts)}\n",
     "            parts = {}\n"),
    ("the breakdown starts though the parts were not written down", CONFIRM,
     "            return NotDone(parts_not_kept(number=number, language=lang))\n",
     "            pass\n"),
    ("a ledger that took nothing is taken for one that did", UNFILED,
     "    if not wrote:\n", "    if False:\n"),
    ("asked again, the parts still waiting are not in the question", LACKING,
     "            if not unfiled.named(project, requirement.number):\n",
     "            if True:\n"),
    ("a running breakdown does not say the parts are kept", CONFIRM,
     "            + (\" \" + parts_kept(language=lang) if missing and running else \"\"))\n",
     "            + \"\")\n"),

    # ── 3. a part with a card ──────────────────────────────────────────────────────────────────
    ("a part with a card is filed again", LACKING,
     "key not in there and key not in parts and t not in again}\n",
     "key not in parts and t not in again}\n"),
    ("a card given up carries the part", LACKING,
     "        if not withdrawn(t):\n", "        if True:\n"),
    ("a board nobody read has no card for the part", LACKING,
     "        unread=bool(error), whole=not error and not there)\n",
     "        unread=False, whole=False)\n"),
    ("a requirement with no card is broken down in part", LACKING,
     "    if not named or not (there or unread):\n", "    if not named:\n"),

    # ── 4. the breakdown ───────────────────────────────────────────────────────────────────────
    ("every front is filed", MODULE,
     "        chosen = (lacking.Chosen(fronts=list(drafts.issues)) if named is None\n",
     "        chosen = (lacking.Chosen(fronts=list(drafts.issues)) if True\n"),
    ("a front that is none of the parts is filed because one needs it", MODULE,
     "            if index in chosen.beside:\n", "            if False:\n"),
    ("a card nobody verified is taken for what a part needs", LACKING,
     "    if claimed and claimed in (known or ()):\n", "    if claimed:\n"),
    ("a part says it waits for another front once the rest is left out", LACKING,
     "            \"builds_on\": [at[b] for b in getattr(drafts[i], \"builds_on\", None) or [] "
     "if b in at]})\n",
     "            \"builds_on\": list(getattr(drafts[i], \"builds_on\", None) or [])})\n"),
    ("a part its writer left out is said by nobody", LACKING,
     "        unwritten=tuple(left.values()))\n", "        unwritten=())\n"),
    ("a breakdown that ended whole names no part", MODULE,
     "            return [result] if named is None else [\n",
     "            return [result] if True else [\n"),
    ("a part that got its card meanwhile is drafted again", LACKING,
     "for t in named if as_titled(t) not in there],\n", "for t in named],\n"),
    ("the answer says the cards exist and names no part", CONFIRM,
     "    if carried and len(carried) == len(results):\n", "    if False:\n"),
    ("the panel is not told which part it was", ACTIVITIES,
     "\"proposed\", \"part\",\n                 \"criterion\")\n", "\"proposed\")\n"),
    ("an agreement files the named parts alone", MODULE,
     "                     if asked_for else None)\n", "                     )\n"),
    ("the writer is not told that only those were confirmed", MODULE,
     "        if only and _takes(issues_for, \"only_missing\"):\n", "        if False:\n"),

    # ── 5. what stays written down ─────────────────────────────────────────────────────────────
    ("the parts go with a breakdown that never answered for them", UNFILED,
     "              for said, e in left if e[\"front\"] or not stay), *stay]\n",
     "              for said, e in left if e[\"front\"] or not stay)]\n"),
    ("a part nobody can write keeps the rest of the requirement out", UNFILED,
     "    marked = set(named) - answered\n", "    marked = set(named)\n"),
    ("a round that asks for the part again forgets that it was named", UNFILED,
     "                if not getattr(r, \"retry\", False)}\n", "                }\n"),
    ("parts nobody can read are no parts", UNFILED,
     "or str(project), strict=True)\n", "or str(project))\n"),

    # ── 6. the catalogue's row ─────────────────────────────────────────────────────────────────
    ("parts the row cannot read are the whole breakdown", CATALOG,
     "    if titles is None:\n        return refused(\n            INVALID, \"nothing was filed: "
     "`missing` is the title",
     "    if False:\n        return refused(\n            INVALID, \"nothing was filed: "
     "`missing` is the title"),
    ("the row starts though the parts were not written down", CATALOG,
     "    if isinstance(named, Outcome):\n        return named\n",
     "    if isinstance(named, Outcome):\n        named = (\"\", \"\")\n"),
    ("the row does not say which part has a card", CATALOG,
     "    said = (\" \" + parts_already_there(lacks.carried, language=lang)) if lacks.carried else "
     "\"\"\n",
     "    said = \"\"\n"),
]
