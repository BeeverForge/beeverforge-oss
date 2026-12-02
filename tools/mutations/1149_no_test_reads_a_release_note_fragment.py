"""No test and no mutation plan reads a release-note fragment, proven by adding a reader back.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1149_no_test_reads_a_release_note_fragment.py

The final's commit removes every fragment it assembles, so a reader turns red on the final's pull
request and nowhere before it. Each row puts back one of the two readers the guard retired:

  1. The Kimi documents' guard reads `changes/362.limitation.md` again, as a `DOCUMENTS` row.
     Held by `test_no_test_or_plan_names_a_fragment_in_its_code`, while the fragment is in the
     tree; right after a final `changes/` is empty and this row survives, which the guard's
     docstring says.
  2. Plan 788 cuts the fragment again. Held by `test_no_plan_cuts_a_fragment`, which applies
     whether the fragment is in the tree or not.
"""

TEST = "tests/test_no_test_reads_a_release_note_fragment.py"
NAMES = TEST + "::test_no_test_or_plan_names_a_fragment_in_its_code"
CUTS = TEST + "::test_no_plan_cuts_a_fragment"

KIMI_GUARD = "tests/test_where_a_kimi_judging_role_runs_is_what_its_documents_say.py"
PLAN_788 = "tools/mutations/788_the_kimi_documents_say_where_its_roles_run.py"

GUARD_RETIRED = ("    # RETIRED 2026-10-28: `changes/362.limitation.md` was read here until "
                 "0.1.0's notes were\n")
PLAN_RETIRED = ("    # RETIRED 2026-10-28: the C3 cut of `changes/362.limitation.md`. "
                "Assembling\n")

GLOBBED = TEST + "::test_the_guard_finds_a_fragment_globbed_by_its_issue_number"

MUTATIONS = [
    ("THE DEFECT of #889: a glob of one issue's fragment is not seen", TEST,
     "    if value in names:\n        return True\n    return (",
     "    if value in names:\n        return True\n    return False and (",
     GLOBBED),

    ("every pattern is read as one fragment's, `*.md` included", TEST,
     "and bool(_ONE_ISSUE.match(value))", "and True", GLOBBED),

    ("a pattern of an issue with no fragment is called a reader", TEST,
     "            and any(fnmatch.fnmatchcase(name, value) for name in names))",
     "            and True)",
     GLOBBED),

    ("the 0.3.0 reader of fragment 528 comes back", "tests/test_the_people_who_may_act_on_a_product_are_set_and_read_by_an_action.py",
     '    assert "product_people_set" in cfg\n',
     '    assert "product_people_set" in cfg\n    assert list((ROOT / "changes").glob("528.*.md"))\n',
     NAMES),

    ("the guard misses a fragment named as a separate path component", TEST,
     'names = FRAGMENTS | {name.rsplit("/", 1)[-1] for name in FRAGMENTS}',
     'names = FRAGMENTS',
     TEST + "::test_the_guard_finds_a_fragment_named_as_a_separate_path_component"),
    ("the Kimi documents' guard reads the 0.1.0 note again", KIMI_GUARD, GUARD_RETIRED,
     '    "changes/362.limitation.md": lambda: (ROOT / "changes/362.limitation.md").read_text(\n'
     '        encoding="utf-8"),\n' + GUARD_RETIRED,
     NAMES),

    ("plan 788 cuts the 0.1.0 note again", PLAN_788, PLAN_RETIRED,
     '    ("C3 the 0.7.0 limitation note says again that no such edit outlives the run",\n'
     '     "changes/362.limitation.md", "nothing confines a write to any of them.",\n'
     '     "no such edit outlives the run.", NO_BOX.format("changes/362.limitation.md")),\n'
     + PLAN_RETIRED,
     CUTS),
]
