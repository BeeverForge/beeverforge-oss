"""A module of the code has one description, and a rewrite removes the ones it replaces and nothing
else — proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1460_a_module_has_one_description.py
"""

TEST = "tests/test_a_module_has_one_description.py"
IDENTITY = "beeverforge/knowledge/identity.py"
OKF = "beeverforge/knowledge/okf.py"
RENEW = "beeverforge/onboarding/renew.py"
CONCEPTS = "beeverforge/onboarding/concepts.py"
COVER = "beeverforge/onboarding/cover.py"

MUTATIONS = [
    # ── one description per module (the identity) ─────────────────────────────────────────────
    ("the module is not recorded on what a pass writes", CONCEPTS,
     "            module=module.path or \".\",\n", ""),
    ("a person's description is removed with the machine's", IDENTITY,
     "    return (concept.generated_by or \"\").startswith(MACHINE) and concept.status == DRAFT\n",
     "    return True\n"),
    ("a description of several modules is removed on a guess", IDENTITY,
     "    if not recorded and len(spans) == 1:\n", "    if not recorded and spans:\n"),
    # re-pinned 2026-12-15: one nobody can check goes as a broken one does (`identity._owed`)
    ("a description of several modules goes while it still holds", IDENTITY,
     "    return (_owed(concept, verdicts) and bool(spans)\n",
     "    return (bool(spans)\n"),
    ("a description goes before every module it spans is described afresh", IDENTITY,
     "            and all(_newer(current, m, concept) for m in spans))\n",
     "            and any(_newer(current, m, concept) for m in spans))\n"),
    ("a stale description counts as the module's current one", IDENTITY,
     "                and verdicts.get(concept._file) == _FRESH:\n",
     "                and verdicts.get(concept._file) is not None:\n"),
    ("a module described afresh is authored again", IDENTITY,
     "                     if not _newer(current, m, concept))\n", ")\n"),
    ("the renewal removes nothing it replaced", RENEW,
     "    write_okf(bundle_dir, manifest=manifest, concepts=rewritten, replaced=plan.remove)\n",
     "    write_okf(bundle_dir, manifest=manifest, concepts=rewritten)\n"),
    ("the gate's covering removes nothing it replaced", COVER,
     "    write_okf(bundle, manifest=manifest, concepts=authored.concepts, replaced=replaced)\n",
     "    write_okf(bundle, manifest=manifest, concepts=authored.concepts)\n"),
    ("a rewrite overwrites a file it does not replace", OKF,
     "    for concept, relative in assign_paths(concepts, taken=kept):\n",
     "    for concept, relative in assign_paths(concepts):\n"),
    ("a file outside the concepts is removed when named", OKF,
     "              and rel.parts[:1] == (CONCEPTS_DIRNAME,) and not path.is_symlink()\n",
     "              and not path.is_symlink()\n"),
    ("the index links the file the title gives, not the one the concept is in", OKF,
     "        where_each = placed(concepts)\n", "        where_each = assign_paths(concepts)\n"),
]
