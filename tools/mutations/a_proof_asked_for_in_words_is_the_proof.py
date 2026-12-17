"""A proof asked for in words is the proof, and no check contradicts the card — by breaking it.

THE CLAIMS, each held by `tests/test_a_proof_asked_for_in_words_is_the_proof.py`:

  1. **The words are heard**, on a criterion and over the card, and only where they were said.
  2. **They are never replaced**: not by the start check, not by a correction of the criteria.
  3. **The person's words reach the card**: drafted, shown, filed.
  4. **A change of configuration or documents only is read**, behaviour is still a test.
  5. **A limit on the files is never contradicted** by a check that asks for one more.
"""

TEST = "tests/test_a_proof_asked_for_in_words_is_the_proof.py"

AUTHORING = "beeverforge/product/authoring.py"
BASE = "beeverforge/adapters/agent/base.py"
CARDS = "beeverforge/product/cards.py"
CRITERIA = "beeverforge/contracts/criteria.py"
EVIDENCE = "beeverforge/review/evidence.py"
MACHINE = "beeverforge/orchestrator/machine.py"
MODULE = "beeverforge/product/module.py"
PLAN = "beeverforge/review/plan.py"
POLICY = "beeverforge/orchestrator/merge_policy.py"
READINESS = "beeverforge/product/readiness.py"
REHEARSAL = "beeverforge/runtime/rehearsal.py"

MUTATIONS = [
    # ── 1. heard ───────────────────────────────────────────────────────────────────────────────
    ("the words of a criterion are not heard", CRITERIA,
     "        if asked is not None:\n            out.append(Decided(asked, SAID_IN_WORDS))\n"
     "            continue\n", ""),
    ("a proof it is said NOT to have is heard", CRITERIA,
     "    return any(not _NOT_BY.search(text[max(0, m.start() - 30):m.start()])\n"
     "               for m in pattern.finditer(text))",
     "    return any(True for m in pattern.finditer(text))"),
    ("reading rows from a file is a proof", CRITERIA,
     "_ENDS_THERE = r\"(?=\\s*(?:$|[.,;:!)\\]]|(?:and|e)\\b|(?:against|contra)\\b))\"",
     "_ENDS_THERE = r\"\""),
    ("what a person does on the screen is an order to the reviewer", CRITERIA,
     "_AN_ORDER = re.compile(r\"(?:^|[.;:,(—–-])\\s*(?:\"", "_AN_ORDER = re.compile(r\"(?:\""),
    ("the words said of the whole card are not heard", READINESS,
     "                  for_all=proof_for_the_card(_prose_of(card)))",
     "                  for_all=None)"),
    ("a log somebody read is the card's proof", CRITERIA,
     "_BY_READING if about_them else _STRONGLY", "_BY_READING"),
    ("what is said of the card replaces the test a criterion names", CRITERIA,
     "        if for_all is not None and not _A_TEST.search(_NOT_ASKED.sub(\" \", text)):\n",
     "        if for_all is not None:\n"),
    ("a path is read over and over", CRITERIA,
     "TEXT_FILE = re.compile(r\"(?<![\\w./\\-])", "TEXT_FILE = re.compile(r\"",
     TEST + "::test_a_cards_text_is_read_in_time_linear_in_its_size"),

    # ── 2. never replaced ──────────────────────────────────────────────────────────────────────
    ("the words win over what the writer named", CRITERIA,
     "        if named is not None:\n            out.append(named)\n            continue\n"
     "        asked = proof_in_words(text)\n",
     "        asked = proof_in_words(text)\n        if named is not None and asked is None:\n"
     "            out.append(named)\n            continue\n"),
    ("a corrected criterion takes the proof of the place it lands in", AUTHORING,
     "        now.append(had.get(\" \".join(c.text.split()).casefold())\n",
     "        now.append(c.verified_by\n"),
    ("a correction replaces what the card named by its words", AUTHORING,
     "        now.append(had.get(\" \".join(c.text.split()).casefold())\n"
     "                   or (asked.spelled if asked else \"\"))\n",
     "        now.append((asked.spelled if asked else \"\")\n"
     "                   or had.get(\" \".join(c.text.split()).casefold()) or \"\")\n"),
    ("a correction leaves the proofs where they were", MODULE,
     "            after = proofs_follow_their_criteria(before, after)\n", "            pass\n",
     "tests/test_card_maintenance.py::"
     "test_a_corrected_bar_keeps_each_proof_beside_its_own_criterion"),

    # ── 3. onto the card ───────────────────────────────────────────────────────────────────────
    ("the person is not shown the proof they asked for", CARDS,
     "        if proof is None or proof_in_words(criterion) is not None:\n", "        if True:\n"),
    ("a proof already in the words is said twice", CARDS,
     "        if proof is None or proof_in_words(criterion) is not None:\n",
     "        if proof is None:\n"),
    ("an empty criterion shifts the next one's proof", CARDS,
     "for i, item in enumerate(given) if \" \".join(str(item).split())]",
     "for i, item in enumerate(given)]"),
    ("a proof that is none of the five is filed", CARDS,
     "    if unknown and described:\n", "    if False:\n"),
    ("a filed ticket loses the proof", AUTHORING,
     "        return with_the_proofs_it_asks_for(\n"
     "            \"\\n\".join([*lines, \"\", card.strip()]).rstrip() + \"\\n\")\n",
     "        return \"\\n\".join([*lines, \"\", card.strip()]).rstrip() + \"\\n\"\n"),
    ("a filed defect loses the proof", AUTHORING,
     "    return with_the_proofs_it_asks_for(body) if card.strip() else body\n",
     "    return body\n"),

    # ── 4. configuration or documents only ─────────────────────────────────────────────────────
    ("a line of configuration is proven by a test", CRITERIA,
     "    if of_a_file:\n", "    if False:\n"),
    ("behaviour is read on a card of configuration", CRITERIA,
     "    return bool(_REPORTS.search(bare)) or not _BEHAVES.search(bare)", "    return True"),
    ("a card that names a file of code changes only text", READINESS,
     "    if any(_CODE_FILE.search(t) for t in [*prose, *criteria]):\n        return False\n", ""),
    ("one behaviour beside a value is a change of text", READINESS,
     "    return every or any(limits_the_files(t) for t in criteria)\n", "    return True\n"),
    ("what is out of scope is what the card changes", READINESS,
     "                               if named_as(heading) != OUT_OF_SCOPE)) if x]\n",
     "                               )) if x]\n"),
    ("a configuration is read in a document the card delivers", READINESS,
     "where=words[\"where\"][_changes_configuration(card)]", "where=words[\"where\"][0]"),

    # ── 5. the limit on the files ──────────────────────────────────────────────────────────────
    ("a limit on the files is proven by a test", CRITERIA,
     "        if limits_the_files(text):\n"
     "            out.append(Decided(Proof(READING), THE_FILES_IT_CHANGES))\n"
     "            continue\n", ""),
    ("the end asks for the test the card does not allow", PLAN,
     "            elif no_room_for_one(files_limited, named, i):\n", "            elif False:\n"),
    ("the verdict a person reads asks for it", EVIDENCE,
     "            happened = happened or no_room_for_one(files_limited, named, i)\n", ""),
    ("a test that was named and is not there is proven on such a card", PLAN,
     "    return files_limited and not any(n.criterion == criterion + 1 for n in named or ())\n",
     "    return files_limited\n"),
    ("the merge is not told the card limits its files", POLICY,
     ", files_limited=result.files_limited)", ")"),
    ("the verdict a person reads does not know the limit", MACHINE,
     "                      files_limited=leaves_no_room_for_a_test(ticket))",
     "                      files_limited=False)"),
    ("the run does not record the limit", MACHINE,
     "            \"files_limited\": leaves_no_room_for_a_test(card),\n", ""),
    ("the test file the card itself lists is not allowed", CRITERIA,
     "    return not any(is_a_test_path(p) for p in named if \".\" in p)", "    return True"),
    ("a limit that leaves the tests out leaves no room for one", CRITERIA,
     "    if not limits or any(_SAYS_TESTS.search(t) for t in limits):\n", "    if not limits:\n"),
    ("the builder of a limited card is told to add a test", BASE,
     "    limited = leaves_no_room_for_a_test(t)\n", "    limited = False\n"),
    ("the plan handed on creates the test the card does not allow", REHEARSAL,
     "    no_room = criteria.leaves_no_room_for_a_test(card) if criteria_ else False\n",
     "    no_room = False\n"),
    ("the plan drops every new file of such a card", REHEARSAL,
     "                                               if not criteria.is_a_test_path(p)))\n",
     "                                               if False))\n"),
    ("the plan still says a test nobody may add proves it", REHEARSAL,
     "                says = criteria.TEST\n", "                pass\n"),
    ("the plan holds a criterion that is read to a check", REHEARSAL,
     "criteria.READING if d.proof is not None and d.proof.kind == criteria.READING\n",
     "criteria.READING if False\n"),
]
