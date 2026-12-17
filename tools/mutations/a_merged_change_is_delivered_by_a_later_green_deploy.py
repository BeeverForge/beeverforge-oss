"""A merged change is delivered when a later green deploy contains it — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_merged_change_is_delivered_by_a_later_green_deploy.py`:

  1. **The look** (`runtime/later_deploy.py`): a green run whose commit contains the merge is the
     proof; a failed run is never asked about; a green run that does not contain it ends the look;
     a forge that cannot tell delivers nothing.
  2. **The forge answers ancestry** on GitHub, Azure Repos and the local forge; a forge without the
     capability is "could not tell".
  3. **The card is delivered by the platform**, with the proof on its record.
  4. **Nobody is asked to verify a deployment**; the operators are told once with the stage, its
     link and the log; the record keeps no raw log.
"""

TEST = "tests/test_a_merged_change_is_delivered_by_a_later_green_deploy.py"

LOOK = "beeverforge/runtime/later_deploy.py"
BASE = "beeverforge/adapters/forge/base.py"
GITHUB = "beeverforge/adapters/forge/github.py"
ADO = "beeverforge/adapters/forge/azure_devops.py"
LOCAL = "beeverforge/adapters/forge/local.py"
CATALOG = "beeverforge/actions/catalog.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
AFTER_MERGE = "beeverforge/after_merge.py"
TABLE = "beeverforge/lifecycle/table.py"

MUTATIONS = [
    # ── 0. the requester hears the delivery itself, not only the merge's telling ────────────────
    ("a card delivered by a later green run announces nothing to whoever asked", TABLE,
     "        return (Column(\"done\"), *_said(facts), Loops(\"deliver\"), Forget())\n",
     "        return (Column(\"done\"), *_said(facts), Forget())\n"),

    # ── 1. the look ────────────────────────────────────────────────────────────────────────────
    ("a run the forge could not tell about is taken as the proof", LOOK,
     "        if said is True:\n",
     "        if said is not False:\n"),

    ("a green run that does not contain the merge does not end the look", LOOK,
     "        if said is False:\n            # THE NEWEST GREEN RUN THAT DOES NOT CARRY IT: no older "
     "one can, on a branch\n            break\n",
     "        if said is False:\n            continue\n"),

    ("a failed run is asked about as if it were green", LOOK,
     "        if status != \"success\" or not sha:\n",
     "        if not sha:\n"),

    ("the newest failing run is not read for its stage and log", LOOK,
     "        failing.update(read_deploy_failure(forge, run=str(failing[\"id\"])) or {})\n",
     ""),

    # ── 2. the forge answers ancestry ──────────────────────────────────────────────────────────
    ("an answer that is not a yes or a no is read as a no", BASE,
     "    return said if isinstance(said, bool) else None\n",
     "    return bool(said)\n"),

    ("GitHub reads a diverged commit as could not tell", GITHUB,
     "        if said in (\"behind\", \"diverged\"):\n            return False\n",
     "        if said in (\"behind\", \"diverged\"):\n            return None\n"),

    ("Azure Repos reads any commit as containing the merge", ADO,
     "        return int(found.get(\"behindCount\") or 0) == 0 and (not common or common == sha)\n",
     "        return True\n"),

    ("the local forge reads ancestry the wrong way round", LOCAL,
     "        return self._git(\"merge-base\", \"--is-ancestor\", sha, commit).returncode == 0\n",
     "        return self._git(\"merge-base\", \"--is-ancestor\", commit, sha).returncode == 0\n"),

    # ── 3. the card is delivered by the platform ───────────────────────────────────────────────
    ("the proof is not kept on the card's record", CATALOG,
     "               \"deploy\": {\"status\": \"success\", **found.proof.facts()}},\n",
     "               },\n"),

    ("the recheck on demand does not ask for the proof first", CATALOG,
     "        if proven[\"delivered\"]:\n            return done(",
     "        if False:\n            return done("),

    # ── 4. nobody is asked; the operators are told ────────────────────────────────────────────
    ("the card asks a person to verify the deploy again", AFTER_MERGE,
     "it \"\n            f\"checks that itself, and nobody needs to verify anything.",
     "check it and move this card to Done."),

    ("the raw log reaches the card's record", ACTIVITIES,
     "        facts[\"deploy\"] = {k: str(v)[:(1500 if k == \"excerpt\" else 400)]\n"
     "                           for k, v in dict(inp.deploy).items()\n"
     "                           if k in (\"status\", \"run\", \"run_url\", \"stage\", \"excerpt\", \"whose\")}\n",
     "        facts[\"deploy\"] = {k: str(v)[:400] for k, v in dict(inp.deploy).items()}\n"),

    ("the operators are not told why the deploy failed", ACTIVITIES,
     "    if inp.delivers and inp.status in (\"failure\", \"timeout\"):\n",
     "    if False:\n"),

    ("the roles answer without reading the held cards again", LOOK,
     "    if not _any_held(name):\n        return\n",
     "    if True:\n        return\n"),

    # ── a held card's note keeps the act for operators; never seen is not failed ───────────────
    ("the note no longer names the act for whoever runs the factory", AFTER_MERGE,
     "            f\"{OPERATOR}if the change went live by another route, deliver this card with \"\n"
     "            f\"{deliver_it(project, issue)}.\")\n",
     "            \"\")\n"),

    ("a deploy never seen to finish is told to the operators as failed", LOOK,
     "        what=said.get(seen, said[\"\"]),\n",
     "        what=said[\"failure\"],\n"),

    ("a deploy whose status could not be read is recorded as failed", ACTIVITIES,
     "        seen = {\"status\": inp.watched, \"run\": \"\", \"run_url\": \"\", \"stage\": \"\", \"excerpt\": \"\",\n",
     "        seen = {\"status\": \"failure\", \"run\": \"\", \"run_url\": \"\", \"stage\": \"\", \"excerpt\": \"\",\n"),
]
