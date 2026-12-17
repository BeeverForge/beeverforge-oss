"""A criterion that names an artefact is confirmed only when the run has it — proven by breaking it.

THE CLAIMS, held by `tests/test_confirmed_after_the_merge_looks_inside_the_run.py` and, for the
watch itself, `tests/test_the_watch_looks_inside_its_green_run.py`:

  1. **Three answers, never two**: there, not there, could not tell — bounded.
  2. **Which criteria expect what**, and which path a card takes at its start, said on it.
  3. **The watch looks before it tells or settles**, and delivers nothing it could not confirm.
  4. **A later run delivers the card only with what is named.**
  5. **Each forge's own listing** is read for names alone.
"""

TEST = "tests/test_confirmed_after_the_merge_looks_inside_the_run.py"
WATCH = "tests/test_the_watch_looks_inside_its_green_run.py"

CONTENTS = "beeverforge/runtime/run_contents.py"
CRITERIA = "beeverforge/contracts/criteria.py"
READINESS = "beeverforge/product/readiness.py"
KINDS = "beeverforge/product/criterion_kinds.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
LATER = "beeverforge/runtime/later_deploy.py"
CATALOG = "beeverforge/actions/catalog.py"
MACHINE = "beeverforge/orchestrator/machine.py"
GITHUB = "beeverforge/adapters/forge/github.py"
ADO = "beeverforge/adapters/forge/azure_devops.py"

MUTATIONS = [
    # ── 1. three answers ───────────────────────────────────────────────────────────────────────
    ("a green run confirms whatever it published", CONTENTS,
     "        return not self.missing and not self.unknown\n", "        return True\n"),
    ("what could not be read is confirmed", CONTENTS,
     "        return not self.missing and not self.unknown\n", "        return not self.missing\n"),
    ("an artefact nobody opened is said to be missing", CONTENTS,
     "        elif unread:\n", "        elif False:\n"),
    ("a listing that failed is an empty one", CONTENTS,
     "        rows = forge.run_artefacts(run=str(run))\n        if not isinstance(rows, list):\n"
     "            raise TypeError(\"the listing could not be read\")\n",
     "        try:\n            rows = list(forge.run_artefacts(run=str(run)) or [])\n"
     "        except Exception:\n            rows = []\n"),
    ("a claim that names nothing is met by a run that published nothing", CONTENTS,
     "if many else ([] if published else [\"\"])", "if many else []"),
    ("a file is found by the end of its name", CONTENTS,
     "    return path.rstrip(\"/\").rpartition(\"/\")[2].casefold() == name.casefold()\n",
     "    return path.casefold().endswith(name.casefold())\n"),
    ("the look opens every artefact", CONTENTS,
     "        if i < ARTEFACTS_OPENED and left > 0:\n", "        if left > 0:\n"),
    ("the look has no time of its own", CONTENTS,
     "        if i < ARTEFACTS_OPENED and left > 0:\n", "        if i < ARTEFACTS_OPENED:\n"),

    # ── 2. what is expected, and which path ────────────────────────────────────────────────────
    ("a proof that names its artefact expects nothing", CRITERIA,
     "        if names or _LEFT_SOMETHING.search(f\"{d.proof.what} {text}\"):\n",
     "        if False:\n"),
    ("a claim about a digest with no name expects nothing", CRITERIA,
     "        if names or _LEFT_SOMETHING.search(f\"{d.proof.what} {text}\"):\n",
     "        if names:\n"),
    ("a claim about what the file holds is settled by finding it", CRITERIA,
     "    return (bool(artefacts_named(text)) and not _SAYS_WHAT_IT_HOLDS.search(text)\n",
     "    return (bool(artefacts_named(text))\n"),
    ("a claim about what else the run does is settled by finding the file", CRITERIA,
     "            and all(_ONLY_PUBLISHED.match(m.group(0)) for m in "
     "_WHAT_A_RUN_DOES.finditer(text)))\n", "            )\n"),
    ("a forge that cannot list takes the new path all the same", CRITERIA,
     "        if artefacts and _only_publishes(text):\n", "        if _only_publishes(text):\n"),
    ("a project that watches nothing looks inside a run", KINDS,
     "    if getattr(manifest, \"post_merge_deploy\", None) is None:\n        return False\n", ""),
    ("a named artefact on a forge that cannot list starts", READINESS,
     "                artefacts is False and _names_an_artefact(card, n))):\n",
     "                False)):\n"),
    ("the card is not told its run is looked inside", READINESS,
     "    if looked:\n        run_does +=", "    if False:\n        run_does +="),
    ("the result does not carry what the watch must look for", MACHINE,
     "                                   for n, names in expected_artefacts(card)[:CRITERIA_KEPT]],\n",
     "                                   for n, names in []],\n"),

    # ── 3. the watch ───────────────────────────────────────────────────────────────────────────
    ("the watch never looks", WORKFLOW,
     "                    status == \"success\" and inp.expects\n",
     "                    False and status == \"success\" and inp.expects\n", WATCH),
    ("a run without it delivers the card", WORKFLOW,
     "        unconfirmed = seen is not None and not seen.get(\"ok\")\n",
     "        unconfirmed = False\n", WATCH),
    ("a look that never answered delivers the card", WORKFLOW,
     "            return {\"ok\": False, \"note\": unread,", "            return {\"ok\": True, "
     "\"note\": unread,", WATCH),
    ("a watch recorded before the look runs it on replay", WORKFLOW,
     "                    and workflow.patched(_LOOKS_INSIDE_THE_RUN)) else None\n",
     "                    ) else None\n", WATCH),
    ("a card its watch does not settle is told nothing", WORKFLOW,
     "                    note=(\"\" if inp.delivers or (seen or {}).get(\"ok\", True) else\n",
     "                    note=(\"\" if True else\n", WATCH),
    ("the operators hear the deploy is green", ACTIVITIES,
     "        msg, level = inp.told, \"error\"\n", "        pass\n"),
    ("somebody is invited to look at what is not there", ACTIVITIES,
     "    elif inp.status == \"success\" and inp.url and not inp.told:\n",
     "    elif inp.status == \"success\" and inp.url:\n"),
    ("the card is shown the forge's own refusal", CONTENTS,
     "    return _words(language)[\"held\"].format(env=env, what=findings(seen, language=language),\n",
     "    return _words(language)[\"held\"].format(env=env, what=findings(seen, "
     "language=language) + seen.unknown,\n"),

    # ── 4. a later run ─────────────────────────────────────────────────────────────────────────
    ("a later green run delivers the card without it", LATER,
     "            if seen is not None and not seen.ok:\n", "            if False:\n"),
    ("the look at later runs is not bounded", LATER,
     "                if opened >= RUNS_OPENED:\n                    break\n", ""),
    ("a held card is rechecked for its merge alone", CATALOG,
     "                                    workflow=watch.workflow, branch=branch, "
     "expected=expected,\n",
     "                                    workflow=watch.workflow, branch=branch,\n"),

    # ── 5. the forges ──────────────────────────────────────────────────────────────────────────
    ("GitHub's second page is not mentioned", GITHUB,
     "        return out if int(seen.get(\"total_count\") or 0) <= len(rows) else "
     "[*out, {\"name\": \"\"}]\n", "        return out\n"),
    ("a GitHub artefact of any size is downloaded", GITHUB,
     " or artefact.get(\"expired\") or size > ARTEFACT_BYTES:\n", " or artefact.get(\"expired\"):\n"),
    ("an Azure kind nobody can open is an empty one", ADO,
     "                    and str(i.get(\"itemType\") or \"\").lower() == \"file\"]\n"
     "        return None\n",
     "                    and str(i.get(\"itemType\") or \"\").lower() == \"file\"]\n"
     "        return []\n"),
]
