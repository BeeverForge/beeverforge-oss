"""No card takes a lane before the factory verified it can be built as written — proven by breaking
it (ready-before-the-lane).

THE CLAIMS, each held by the test file a row names:

  1. **The card is a checkable contract** (`tests/test_a_card_is_a_checkable_contract.py`): every
     reference a criterion `needs` resolves in what the builder will have — a comment never, a
     document at the commit it cites and in the tree the run is lent, a requirement's section, the
     code tree — and a check must run, a document must have a place, another card's delivery is a
     decided wait, a capability the deployment lacks is the operators'. ONE function, at writing
     and at the door. Material a person pasted in the thread is filed and cited.
  2. **The rehearsal is verified, recorded and handed to the builder**
     (`tests/test_a_card_is_rehearsed_before_the_lane.py`): a citation that does not exist, a
     change to a missing file, a check nothing runs, a criterion with no plan are missing; a card
     the door does not verify never starts; a verdict holds for its text and its commits only; a
     complete contract needs no model; a check that cannot run starts nothing and the operators
     are told; the plan reaches the builder; not ready is routed by its cause; every door asks.
  3. **Measured** (`tests/test_readiness_is_measured_like_a_classifier.py`): the replay's totals,
     ESCAPED and FALSE HOLDS recorded and shown, a capability's escape told and counted.
  4. **Measured, and corrected** (the same three files, each row naming its test): the door was
     replayed on one real project's history and refused three quarters of what had been delivered,
     not once for something a person had to supply. So: a section and a passage are locators,
     never missing at a door; a file resolves in whichever tree holds it; a test, a document and a
     created file need a place a run may write and nothing else; `read:` proves a document; a
     pattern over prose is a suspicion; a note rides with the plan; the criteria are numbered as
     the platform counts them; and BLAME FOLLOWS THE NAME — what only the plan named is the
     rehearsal's own failure, the factory's and never the product owner's.
  5. **A new gate starts as a witness** (`tests/test_a_new_gate_starts_as_a_witness.py`): a
     project that says nothing stands in shadow; in shadow the door judges, records and holds
     nothing; what stopped a start before this door still stops it; the four cells are counted.

  6. **The rehearsal reads everything the builder is handed** (the rehearsal's file): what people
     said on the card since its last run ended reaches the rehearsal through the function the run
     reads it through, on every harness; a verdict holds for it as for the text and the trees; a
     held refusal is recorded with what the next run would be handed; the role names the one part
     of the thread that is in reach.

  7. **A criterion's kind is the card's, and the door reads the card after the start check wrote
     on it** (the contract's and the rehearsal's files): a declared reading names its proof; a
     reading is taken as given whatever check the plan words, by the rule the start check writes
     by; the door verifies and records for the card as it reads after what it delivers, what it
     waits for and its kinds were written; the rehearsal is told where a card that delivers
     documents writes them; shadow switches nothing older off.

EVERY ROW ADDED WITH CLAIMS 4 TO 7 NAMES THE ONE TEST THAT SEES ITS CUT: a row that runs a
whole file to go red once is a minute and a half of a plan of a hundred rows.
"""

TEST = "tests/test_a_card_is_a_checkable_contract.py"
REHEARSED = "tests/test_a_card_is_rehearsed_before_the_lane.py"
MEASURED = "tests/test_readiness_is_measured_like_a_classifier.py"
WITNESS = "tests/test_a_new_gate_starts_as_a_witness.py"
STARTS = "tests/test_a_card_starts_only_when_it_is_ready.py"
WORKFLOW_TEST = ("tests/test_temporal_workflow.py::test_a_card_not_verified_before_the_lane_ends_"
                 "its_job_without_a_pass")

CONTRACT = "beeverforge/product/contract.py"
REHEARSAL = "beeverforge/runtime/rehearsal.py"
READY = "beeverforge/runtime/ready.py"
ENDINGS = "beeverforge/runtime/endings.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
POLLER = "beeverforge/runtime/temporal/poller.py"
CATALOG = "beeverforge/actions/catalog.py"
CARDS = "beeverforge/product/cards.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
AUTHORING = "beeverforge/product/authoring.py"
MACHINE = "beeverforge/orchestrator/machine.py"
CLI = "beeverforge/cli.py"
METRICS_VIEW = "beeverforge/api/metrics_view.py"
LADDER = "beeverforge/floor/ladder.py"
TOOL = "tools/evaluate_readiness.py"
READINESS = "beeverforge/product/readiness.py"
PROJECT = "beeverforge/contracts/project.py"
BASE = "beeverforge/adapters/agent/base.py"
TECHLEAD = "beeverforge/adapters/agent/techlead.py"
SIGHT = "beeverforge/techlead/sight.py"
SIZER = "beeverforge/org_defaults/roles/sizer.md"
SAID = (REHEARSED + "::test_what_a_person_said_since_the_cards_last_ending_reaches_the_rehearsal_"
                    "as_the_builder")
KIND = (REHEARSED + "::test_a_criterion_that_is_a_reading_is_taken_as_given_whatever_check_the_"
                    "plan_words")
ORDER = REHEARSED + "::test_the_door_reads_the_card_after_the_start_check_wrote_on_it"
DELIVERS = (REHEARSED + "::test_the_rehearsal_is_told_where_a_card_that_delivers_documents_writes_"
                        "them")
DECLARED = (TEST + "::test_a_criterion_declared_a_reading_names_its_proof_and_a_bare_check_names_"
                   "none")
READING = "beeverforge/floor/reading.py"

MUTATIONS = [
    # ── 1. the card is a checkable contract ────────────────────────────────────────────────────
    ("a comment is read like any other reference", CONTRACT,
     '    if ref.scheme == "comment":\n',
     '    if False:\n'),

    # RE-PINNED 2026-12-11 (measured, and corrected): a file is looked for in `_a_file`
    ("a document cited at a commit is never looked for at that commit", CONTRACT,
     '    if ref.scheme == "context" and ref.at and reach.context_at is not None:\n',
     "    if False:\n"),

    # RETIRED 2026-12-11: "the tree a run is lent is not asked: every document resolves" — the
    # code repository and the product's documents are asked in ONE loop now (`_a_file`), which the
    # next row cuts for both
    ("a file resolves whether or not any tree holds it", CONTRACT,
     "        if holds(path):\n            return Resolved(True, (where,))",
     "        if True:\n            return Resolved(True, (where,))"),

    # RE-PINNED 2026-12-11: a section is held to the text for a WRITER (`locators`)
    ("a section the requirement lacks resolves for its writer", CONTRACT,
     "        if locators and ref.target and not _section_in(reach.requirement, ref.target):",
     "        if False:"),

    ("another card's delivery needs no decision", CONTRACT,
     '        if getattr(card, "waits_decided", None) is None:',
     "        if False:"),

    # RETIRED 2026-12-11: "a declared test with no folder to go in is executable" and "a document
    # whose folder does not exist has a place" — the rule they cut is gone: it refused the card
    # that creates the module (measured). What a test and a document need is a PLACE A RUN MAY
    # WRITE, cut by the two rows below
    ("a test at a path no run may write is executable", CONTRACT,
     '            return not no_place(found.group("path"))',
     "            return True"),

    ("a document outside the repository has a place", CONTRACT,
     "    if not why:\n        return None",
     "    if True:\n        return None"),

    ("a path outside the repository reads as one inside it", CONTRACT,
     '    while text.startswith("./"):\n        text = text[2:]',
     '    text = text.lstrip("./")'),

    ("a capability the deployment lacks is the card's content", CONTRACT,
     "        who=OPERATORS, cause=refinement.PLATFORM_CAPABILITY, kind=NEED_OUT_OF_REACH,",
     "        who=OPERATORS, cause=refinement.CARD_CONTENT, kind=NEED_OUT_OF_REACH,"),

    ("the floor of a written card does not refuse what the contract finds missing", CARDS,
     "            if missing.kind in readiness.ORDER:\n                continue",
     "            if True:\n                continue"),

    ("the door's start check does not ask the contract", ACTIVITIES,
     "        verdict = contract.validate(ticket, reach)\n",
     "        verdict = contract.Contract()\n"),

    ("the parser forgets what each criterion needs", PARSE,
     "                                needs=needs[i])",
     "                                needs=None)"),

    ("the writer leaves the needs off the card", AUTHORING,
     "    if declared:\n        keys.append(",
     "    if False:\n        keys.append("),

    ("a remark in the thread is taken for material", CONTRACT,
     "        if not kind or len(body.strip()) < PASTED_MIN_CHARS // 2:",
     "        if len(body.strip()) < 0:"),

    ("anybody's paste is filed as the requester's material", READY,
     "             if p.author.strip().lower() in whose]",
     "             if p.author]"),

    ("the pasted material is filed and never cited on the card", READY,
     "    def act():\n        tracker.update_body(ref, body)",
     "    def act():\n        return None"),

    # ── 2. the rehearsal: verified, recorded, handed to the builder; the door before the lane ───
    ("the platform trusts the plan's citations", REHEARSAL,
     "            if resolved.ok:\n                continue",
     "            if True:\n                continue", REHEARSED),

    # RE-PINNED 2026-12-11 (measured, and corrected): a place, not a folder; the plan's check
    ("a change to a file that is not there is trusted", REHEARSAL,
     "            elif contract.no_place(path) or not reach.code(path):",
     "            elif False:", REHEARSED),

    ("a file created where no run may write is trusted", REHEARSAL,
     "            if contract.no_place(path):\n                unverified(n, f\"`{path}`, which "
     "the plan creates",
     "            if False:\n                unverified(n, f\"`{path}`, which "
     "the plan creates", REHEARSED),

    ("a check nothing can run is trusted", REHEARSAL,
     "        elif ok is not True:\n            # THE PLAN'S CHECK DOES NOT HOLD",
     "        elif False:\n            # THE PLAN'S CHECK DOES NOT HOLD", REHEARSED),

    ("a criterion the plan says nothing of passes", REHEARSAL,
     "        if n not in planned:",
     "        if False:", REHEARSED),

    ("the door starts a card it did not verify", READY,
     "    return Ready(ok=False, card=card, said=str(v.reasons or v.verdict)[:1200], "
     "kind=v.verdict)",
     "    return Ready(ok=True, card=card, said=str(v.reasons or v.verdict)[:1200], "
     "kind=v.verdict)", REHEARSED),

    # RE-PINNED 2026-12-11: at a GATE; in shadow the same door holds nothing (claim 5)
    ("a check that could not run starts the card", READY,
     "                else _could_not_run(project, card, v.degraded))",
     "                else Ready(ok=True, card=card))", REHEARSED),

    ("the operators are never told the check keeps failing", READY,
     "    if tries == TRIES:",
     "    if False:", REHEARSED),

    # RE-PINNED 2026-12-11 (merged): a verdict holds for what was said on the card too
    ("a verdict for the same text and commits is judged again", ACTIVITIES,
     "    if had is not None and had.valid_for(digest, reach.code_commit, reach.context_commit, "
     "spoken):",
     "    if False:", REHEARSED),

    ("moved commits leave a verdict standing", READY,
     "                and bool(self.code_commit) and self.code_commit == code_commit",
     "                and bool(self.code_commit)", REHEARSED),

    ("a changed text leaves a verdict standing", READY,
     "        return (bool(self.digest) and self.digest == digest",
     "        return (bool(self.digest)", REHEARSED),

    ("a card born ready is rehearsed anyway", ACTIVITIES,
     '    if found["contract"].complete:',
     "    if False:", REHEARSED),

    ("a refusal fixed elsewhere holds the card though its commits moved", ENDINGS,
     "    if _the_commits_moved(endings, commits_now):\n        return None",
     "    if False:\n        return None", REHEARSED),

    ("the verified plan never reaches the builder", MACHINE,
     "            ctx.plan = self._rehearsed_plan(ticket)",
     '            ctx.plan = ""', REHEARSED),

    ("the card's content goes to the product owner with no proposed wording", ACTIVITIES,
     "            proposed=contract.proposed_wording(missing, ticket, lang), commits=commits,",
     '            proposed="", commits=commits,', REHEARSED),

    ("a capability is put to the product owner, and nobody else is told", ACTIVITIES,
     "            if cause == refinement.PLATFORM_CAPABILITY else None)\n        done = "
     "endings.route(\n            project, ticket.id, cause=cause or refinement.CARD_CONTENT,",
     "            if cause == refinement.PLATFORM_CAPABILITY else None)\n        done = "
     "endings.route(\n            project, ticket.id, cause=refinement.CARD_CONTENT,", REHEARSED),

    ("a true wait is decided as nothing", ACTIVITIES,
     "            _decide_the_waits(project, tracker, ticket, [(c, because) for c in cards], "
     "cards,",
     "            _decide_the_waits(project, tracker, ticket, [(c, because) for c in cards], [],",
     REHEARSED),

    ("an unclear sizing is not routed to the product owner", ACTIVITIES,
     # (re-pinned 2026-12-11, merged: the refusal is recorded with what was said)
     "        out = _not_ready_before_the_lane(project, tracker, ticket, missing, reach, digest,\n"
     "                                         kind=ready.REHEARSED, lang=_lang, events=events,\n"
     "                                         spoken=spoken)\n"
     "        return out.model_copy(",
     "        out = PreflightVerdict(verdict=\"unclear\")\n"
     "        return out.model_copy(", REHEARSED),

    ("the manual scan starts a card its door did not verify", CATALOG,
     "            if not answer.ok:\n                skipped.append(issue)\n"
     "                not_ready.append(issue)\n                continue",
     "            if False:\n                skipped.append(issue)\n"
     "                not_ready.append(issue)\n                continue", REHEARSED),

    ("a start by name of a card not verified is never refused", CATALOG,
     "    answer = await asyncio.to_thread(_ready.before_the_lane, found, issue, by=str(by))\n"
     "    if answer.ok:",
     "    answer = await asyncio.to_thread(_ready.before_the_lane, found, issue, by=str(by))\n"
     "    if True:", REHEARSED),

    ("the ask to queue queues a card its door did not verify", CATALOG,
     "            return techlead_asks.unchecked(card, self.language)\n"
     "        if answer.ok:\n",
     "            return techlead_asks.unchecked(card, self.language)\n"
     "        if True:\n", REHEARSED),

    ("the attended run does not ask the door", CLI,
     "    _verified_before_the_lane(project, issue, force=force)\n",
     "", REHEARSED),

    ("the poller starts what it scanned, verified or not", POLLER,
     "            if workflow.patched(READY_BEFORE_THE_LANE):",
     "            if False:", REHEARSED),

    ("a card the job finds unverified runs anyway", WORKFLOW,
     '        if v.verdict == "unverified":',
     '        if v.verdict == "never":', WORKFLOW_TEST),

    ("the job's pre-flight passes a card whose text changed since its door", READY,
     "    if verdict is not None and verdict.ready and verdict.digest == now:",
     "    if verdict is not None and verdict.ready:", REHEARSED),

    ("the one pre-flight call takes the executor's budget", "beeverforge/adapters/agent/"
     "claude_code.py",
     '                               else min(REHEARSAL_MAX_TURNS, self.max_turns) if phase == '
     '"size"\n',
     '                               else self.max_turns if phase == "size"\n', REHEARSED),

    ("the proposed wording never seeds the product owner's conversation",
     "beeverforge/product/action_sessions.py",
     '    if about["proposed"]:\n', "    if False:\n", REHEARSED),

    ("a plain yes to the proposed wording writes the word yes on the card",
     "beeverforge/product/action_sessions.py",
     "    if proposal and (not text or _a_plain_yes(text)):",
     "    if False:", REHEARSED),

    ("the gather's question routes its card as the operators'", ACTIVITIES,
     "            project, ticket.id, cause=refinement.CARD_CONTENT,\n"
     '            reason=tl_voice.say(tl_voice.NARRATION, "gather.refinement", lang,',
     "            project, ticket.id, cause=refinement.PLATFORM_CAPABILITY,\n"
     '            reason=tl_voice.say(tl_voice.NARRATION, "gather.refinement", lang,',
     "tests/test_the_factory_asks_before_it_starts.py"),

    ("the gather's question parks nothing and routes nothing", ACTIVITIES,
     "        if not done.awaiting:\n            return proceed(\"the card's door did not take it "
     "back to the backlog — the questions \"",
     "        if True:\n            return proceed(\"the card's door did not take it "
     "back to the backlog — the questions \"",
     "tests/test_the_factory_asks_before_it_starts.py"),

    # ── 3. measured like a classifier ───────────────────────────────────────────────────────────
    ("the replay counts a stopped card refused as missed", TOOL,
     "    caught = sum(1 for r in results if r.expected == REFUSE and r.verdict == REFUSE)",
     "    caught = 0", MEASURED),

    # RE-PINNED 2026-12-11: the replay routes as the door does (`Verified.routed`)
    ("the replay starts what the platform could not verify", TOOL,
     "    if not checked.ok:\n        # as the door routes it",
     "    if False:\n        # as the door routes it", MEASURED),

    ("a run that escaped the door is not counted", ACTIVITIES,
     "        ready.escaped(project, inp.issue, cause=done.cause, reason=inp.note or \"\",",
     "        (lambda *a, **k: None)(project, inp.issue, cause=done.cause, "
     "reason=inp.note or \"\",", MEASURED),

    ("a capability a run lacked is never told nor counted", ACTIVITIES,
     "        _a_capability_escaped(inp, tracker)\n        return author",
     "        return author", MEASURED),

    ("a false hold is never counted", ACTIVITIES,
     "        await asyncio.to_thread(ready.delivered, project, inp.issue)",
     "        pass", MEASURED),

    ("a false hold is counted on every delivery", READY,
     "    return count(project, card, FALSE_HOLD, once=had.digest[:16] or _now(), facts={",
     "    return count(project, card, FALSE_HOLD, once=_now(), facts={", MEASURED),

    ("the costs read does not show the counters", METRICS_VIEW,
     '    payload["readiness"] = readiness_block(records, chosen, failed=failed)',
     '    payload["readiness"] = {}', MEASURED),

    ("the operators' view does not show the counters", LADDER,
     '        if isinstance(p.get("readiness"), dict):',
     "        if False:", MEASURED),
    # ── 4. measured, and corrected ──────────────────────────────────────────────────────────────
    ("a passage of the card is held against it at a start door", CONTRACT,
     "        if not locators or not ref.target or _norm(ref.target) in _norm(body):",
     "        if not ref.target or _norm(ref.target) in _norm(body):",
     TEST + "::test_a_passage_of_the_card_is_a_locator_and_a_writer_is_still_told"),

    ("a section of the requirement is held against a card at a start door", CONTRACT,
     "            resolved = resolve(written, card, reach, criterion=index, locators=writing)",
     "            resolved = resolve(written, card, reach, criterion=index, locators=True)",
     TEST + "::test_the_requirement_and_a_section_it_has_resolve_and_one_it_lacks_does_not"),

    ("a section named with a note of where in it is another section", CONTRACT,
     '    named = _norm(_ANNOTATION.sub("", str(section or ""))).strip("# ") or wanted',
     "    named = wanted",
     TEST + "::test_a_section_named_with_a_note_of_where_in_it_is_the_section"),

    ("a file is looked for only in the tree its word names", CONTRACT,
     "    for holds, where in trees:",
     "    for holds, where in trees[:1]:",
     TEST + "::test_a_file_resolves_in_whichever_tree_holds_it_whatever_word_it_was_cited_with"),

    ("a passage is looked for in the card's own front matter", CONTRACT,
     "        _fence, _, rest = raw[3:].partition(\"\\n---\")\n        return rest",
     "        _fence, _, rest = raw[3:].partition(\"\\n---\")\n        return raw",
     TEST + "::test_a_passage_of_the_card_is_a_locator_and_a_writer_is_still_told"),

    ("a requirement the run would not be handed starts the card", CONTRACT,
     "    unhanded = None if writing else _the_requirement_is_not_handed(card, reach)",
     "    unhanded = None",
     TEST + "::test_a_card_that_executes_a_requirement_the_run_would_not_be_handed_is_missing_it"),

    ("a test the card adds must already be in the tree", CONTRACT,
     '        if re.match(r"^(?:a\\s+)?new\\s+test", low):\n            made.add(path)',
     '        if False:\n            made.add(path)',
     TEST + "::test_a_test_the_card_adds_needs_a_place_and_its_folder_is_the_cards_work"),

    ("a test that is not there refuses a card at the door", CONTRACT,
     "            if ok is False and (writing or _names_no_place(check)):",
     "            if ok is False:",
     TEST + "::test_a_test_the_card_adds_needs_a_place_and_its_folder_is_the_cards_work"),

    ("a reading is no check", CONTRACT,
     "    reading = _READ_CHECK.match(text)\n    if reading:",
     "    reading = None\n    if reading:",
     TEST + "::test_a_criterion_about_a_document_is_proven_by_reading_it"),

    # RE-PINNED 2026-12-12: a declared kind is read after a named reading
    ("a reading of a file nobody writes proves the criterion", CONTRACT,
     "        return bool(reach.code(path))\n    if low == criteria.CHECK:",
     "        return True\n    if low == criteria.CHECK:",
     TEST + "::test_a_criterion_about_a_document_is_proven_by_reading_it"),

    ("what follows a check's path makes it nothing the project can run", CONTRACT,
     '_WHERE_IN_IT = r"(?:\\s*$|::.*$|\\s*[(,;—–#§].*$|\\s+-\\s.*$|\\s+\\S.*$)"',
     '_WHERE_IN_IT = r"(?:\\s*$)"',
     TEST + "::test_a_check_names_its_file_and_what_follows_the_path_says_where_in_it"),

    ("a reading's file is read with the word it was cited with", CONTRACT,
     '        named = read_reference(file.group("path") if file else what)',
     "        named = read_reference(what)",
     TEST + "::test_a_check_names_its_file_and_what_follows_the_path_says_where_in_it"),

    # RE-PINNED 2026-12-12 (merged): what proves a criterion is the core's (`contracts/criteria.py`)
    # RE-PINNED 2026-12-13 (proof at the source): a person's verification is read by its form
    ("a path that says manual is a person's verification", "beeverforge/contracts/criteria.py",
     "    proof = parse(proves_with)\n    return proof is not None and proof.kind == MANUAL_VERIFY",
     "    return \"manual\" in str(proves_with or \"\").lower()",
     TEST + "::test_a_criterion_about_a_document_is_proven_by_reading_it"),

    # RE-PINNED 2026-12-13 (proof at the source): the screen word marks its test a suspicion
    ("a screen word refuses a card at the door", READINESS,
     "                out[\"no_check\"].append((label, True))",
     "                out[\"no_check\"].append((label, False))",
     STARTS + "::test_a_layout_card_that_names_no_check_is_a_suspicion_and_goes_on_to_the_"
              "rehearsal"),

    ("what a pattern suspects refuses a card at the door", CONTRACT,
     "    problems = tuple(p for p in blocks if writing or readiness.stops_the_start(p))",
     "    problems = tuple(blocks)",
     REHEARSED + "::test_what_a_pattern_suspects_of_a_hand_written_card_is_put_to_the_rehearsal"),

    ("a phrase that reads like a pointer to material is the card's declaration", READINESS,
     '            f"documents that holds it.", cited, inferred=True))',
     '            f"documents that holds it.", cited))',
     REHEARSED + "::test_what_a_pattern_suspects_of_a_hand_written_card_is_put_to_the_rehearsal"),

    ("the Tech Lead's view calls a suspicion stopped", SIGHT,
     '                        if p.kind in blocking_kinds and not getattr(p, "inferred", False)]',
     "                        if p.kind in blocking_kinds]",
     STARTS + "::test_the_tech_leads_view_of_the_queue_calls_stopped_only_what_stops_the_start"),

    ("a label of the plan is held against the card", REHEARSAL,
     "            if contract.read_reference(cited).scheme in contract.LOCATORS:",
     "            if False:",
     REHEARSED + "::test_a_label_inside_what_the_builder_is_handed_whole_is_never_missing"),

    ("a file only the plan named refuses the card", REHEARSAL,
     "            if not _the_card_names(cited, card, reach):\n                # ONLY THE PLAN",
     "            if False:\n                # ONLY THE PLAN",
     REHEARSED + "::test_a_file_only_the_plan_named_and_no_tree_holds_is_the_plans_slip_not_the_"
                 "cards_need"),

    ("a file the card names that no tree holds is dropped as a slip", REHEARSAL,
     '    return path.lower() in said or ("." in name and name.lower() in said)',
     "    return False",
     REHEARSED + "::test_a_plan_that_cites_a_file_the_card_names_and_no_tree_holds_is_not_"
                 "verified"),

    ("the plan handed to the builder keeps the file that is nowhere", REHEARSAL,
     # (re-pinned 2026-12-12: the step handed on also says the card's kind)
     "                                reads=tuple(r for r in step.reads if r not in slips)))",
     "                                reads=step.reads))",
     REHEARSED + "::test_a_file_only_the_plan_named_and_no_tree_holds_is_the_plans_slip_not_the_"
                 "cards_need"),

    ("a file one step creates is not there for the step that changes it", REHEARSAL,
     "            if path in created and not contract.no_place(path):\n                continue",
     "            if False:\n                continue",
     REHEARSED + "::test_a_file_only_the_plan_named_and_no_tree_holds_is_the_plans_slip_not_the_"
                 "cards_need"),

    ("the rehearsal's own failure is the card's content, and the product owner's", REHEARSAL,
     "        cause, who = (refinement.CARD_CONTENT, contract.TECH_LEAD) if theirs else ITS_OWN",
     "        cause, who = (refinement.CARD_CONTENT, contract.TECH_LEAD)",
     REHEARSED + "::test_what_only_the_plan_named_is_the_rehearsals_own_failure_and_never_the_"
                 "product_owners"),

    ("a path the card names is the factory's to explain", REHEARSAL,
     "        theirs = bool(named) and _the_card_names(named, card, reach)",
     "        theirs = False",
     REHEARSED + "::test_what_only_the_plan_named_is_the_rehearsals_own_failure_and_never_the_"
                 "product_owners"),

    ("a person reads the plan's own failure beside what the card needs", REHEARSAL,
     "        return needs or self.missing",
     "        return self.missing",
     REHEARSED + "::test_what_only_the_plan_named_is_the_rehearsals_own_failure_and_never_the_"
                 "product_owners"),

    ("the door routes a card by the plan's own failure, whatever the card needs", ACTIVITIES,
     # (re-pinned 2026-12-12: what the contract would have held rides in front of it)
     "        lacking = [*would_hold, *(() if checked.ok else checked.routed)]",
     "        lacking = [*would_hold, *(() if checked.ok else checked.missing)]",
     REHEARSED + "::test_what_only_the_plan_named_is_the_rehearsals_own_failure_and_never_the_"
                 "product_owners"),

    ("a person's verification is said as nothing the project can run", REHEARSAL,
     "        if ok is not True and contract.is_manual(step.check):",
     "        if False:",
     REHEARSED + "::test_a_criterion_only_a_person_can_verify_asks_that_person_in_its_own_words"),

    ("what the rehearsal noticed never reaches the builder", REHEARSAL,
     "        if step.notes:",
     "        if False:",
     REHEARSED + "::test_what_the_rehearsal_notices_below_the_bar_rides_with_the_plan_as_a_note"),

    ("the rehearsal is shown the criteria as bullets", REHEARSAL,
     "    ctx.number_the_criteria = True",
     "    ctx.number_the_criteria = False",
     REHEARSED + "::test_the_criteria_are_numbered_for_the_rehearsal_as_the_platform_counts_them"),

    ("the one brief every native harness renders never numbers the criteria", BASE,
     "    if t.acceptance_criteria and context.number_the_criteria:\n        parts += [\"\", "
     "\"### Acceptance criteria (numbered",
     "    if False:\n        parts += [\"\", "
     "\"### Acceptance criteria (numbered",
     REHEARSED + "::test_the_criteria_are_numbered_for_the_rehearsal_as_the_platform_counts_them"),

    ("the generic harness never numbers the criteria", TECHLEAD,
     "    if t.acceptance_criteria and context.number_the_criteria:\n        # NUMBERED",
     "    if False:\n        # NUMBERED",
     REHEARSED + "::test_the_criteria_are_numbered_for_the_rehearsal_as_the_platform_counts_them"),

    ("a replay given answers asks the model for the card it has none for", TOOL,
     "            if answers is not None and record is None:",
     "            if False:",
     MEASURED + "::test_recorded_answers_and_nowhere_to_record_never_ask_the_model"),

    ("a live run keeps its answers for its end", TOOL,
     "                if keep is not None:\n                    keep()",
     "                if False:\n                    keep()",
     MEASURED + "::test_a_live_run_records_after_every_card_and_is_never_paid_for_twice"),

    ("a run started again pays for the cards it already asked", TOOL,
     "        known = {**(record or {}), **(answers or {})}",
     "        known = {**(answers or {})}",
     MEASURED + "::test_a_live_run_records_after_every_card_and_is_never_paid_for_twice"),

    ("a card made deliverable is counted as one delivered without a stop", TOOL,
     "    return (REFUSE if ref in stopped else START if ref in clean else START_NOW if ref in "
     "freed",
     "    return (REFUSE if ref in stopped else START if ref in clean else START if ref in "
     "freed",
     MEASURED + "::test_the_replay_counts_what_it_caught_missed_and_wrongly_refused"),

    ("a wrong refusal is never said by its cause", TOOL,
     '        by_cause[r.cause or "card-content"] = by_cause.get(r.cause or "card-content", 0) + 1',
     '        by_cause["card-content"] = by_cause.get("card-content", 0) + 1',
     MEASURED + "::test_the_replay_counts_what_it_caught_missed_and_wrongly_refused"),

    # ── 5. a new gate starts as a witness ───────────────────────────────────────────────────────
    ("a project that says nothing meets a gate", READY,
     "DEFAULT_DOOR = SHADOW",
     "DEFAULT_DOOR = GATE",
     WITNESS + "::test_a_project_that_says_nothing_stands_in_shadow"),

    ("any word is a door", PROJECT,
     "    if said not in (DOOR_SHADOW, DOOR_GATE):",
     "    if False:",
     WITNESS + "::test_any_other_word_is_refused_when_the_project_loads"),

    ("in shadow the door holds a card the rehearsal finds not ready", ACTIVITIES,
     # (re-pinned 2026-12-16: the details left to the builder ride with the verdict)
     "                                          holds=not shadow, spoken=spoken,\n"
     "                                          notes=checked.notes)",
     "                                          holds=True, spoken=spoken,\n"
     "                                          notes=checked.notes)",
     WITNESS + "::test_in_shadow_a_card_the_rehearsal_finds_not_ready_starts_and_nothing_is_said"),

    ("in shadow the card is told and routed all the same", ACTIVITIES,
     "    if not holds:\n        recorded(spoken)\n        if events is not None:",
     "    if False:\n        recorded(spoken)\n        if events is not None:",
     WITNESS + "::test_in_shadow_a_card_the_rehearsal_finds_not_ready_starts_and_nothing_is_said"),

    # RE-PINNED 2026-12-12: in shadow the card goes on to be sized, and what the contract found
    # is recorded at the end
    ("in shadow a reference that does not resolve holds the card", ACTIVITIES,
     "        would_hold = list(stops)\n",
     "        return _not_ready_before_the_lane(project, tracker, ticket, stops, reach, digest, "
     "kind=ready.CONTRACT, lang=_lang, events=events, spoken=spoken)\n",
     WITNESS + "::test_in_shadow_a_reference_the_contract_cannot_resolve_is_recorded_and_holds_"
               "nothing"),

    ("in shadow what the start check always stopped starts", ACTIVITIES,
     "        if not shadow or as_before:",
     "        if not shadow:",
     WITNESS + "::test_in_shadow_what_the_start_check_always_stopped_still_stops"),

    ("in shadow a door that could not run holds the card", READY,
     "        return (_unjudged_in_shadow(project, ref, v.degraded, by=by) if shadow",
     "        return (_unjudged_in_shadow(project, ref, v.degraded, by=by) if False",
     WITNESS + "::test_in_shadow_a_door_that_could_not_run_holds_nothing_either"),

    ("in shadow a door that could not run says on the card that it is not started", ACTIVITIES,
     "            if not shadow:\n                _say_on_the_card(",
     "            if True:\n                _say_on_the_card(",
     WITNESS + "::test_in_shadow_a_door_that_could_not_run_holds_nothing_either"),

    ("the job's pre-flight refuses a card its door let by in shadow", READY,
     "    if verdict is not None and verdict.shadow and verdict.digest == now:",
     "    if False:",
     WITNESS + "::test_in_shadow_a_card_the_rehearsal_finds_not_ready_starts_and_nothing_is_said"),

    ("what the door held, or would have, is never counted", ACTIVITIES,
     "    ready.held(project, str(ticket.id), digest=digest, cause=cause,",
     "    (lambda *a, **k: None)(project, str(ticket.id), digest=digest, cause=cause,",
     WITNESS + "::test_the_same_card_at_a_gate_is_held_and_counted_as_held"),

    ("what the door would have held is counted as held", READY,
     "    return count(project, card, WOULD_HOLD if shadow else HELD, once=digest[:16] or _now(),",
     "    return count(project, card, HELD, once=digest[:16] or _now(),",
     WITNESS + "::test_in_shadow_a_card_the_rehearsal_finds_not_ready_starts_and_nothing_is_said"),

    ("a card the door would have held, delivered, is no false hold", READY,
     "    if had is not None and had.shadow and not had.ready:\n        # IN SHADOW: the door "
     "would have held it, it ran, and it was delivered",
     "    if False:\n        # IN SHADOW: the door "
     "would have held it, it ran, and it was delivered",
     WITNESS + "::test_a_card_the_door_would_have_held_that_is_delivered_is_a_false_hold_forced_"
               "by_nobody"),

    ("a card the door would have held that ended without delivery escaped", READY,
     # (re-pinned 2026-12-16: an end with no reason is counted apart, before this)
     "               else CAUGHT if had is not None and had.shadow and not had.ready else ESCAPED)",
     "               else ESCAPED)",
     WITNESS + "::test_a_card_the_door_would_have_held_that_ends_without_delivery_was_caught"),

    ("a verdict taken in shadow lets the card by the day the door is a gate", ACTIVITIES,
     "        if shadow and had.shadow:",
     "        if had.shadow:",
     WITNESS + "::test_a_verdict_taken_in_shadow_is_not_taken_again_and_holds_the_day_the_door_"
               "is_a_gate"),

    ("the floor does not say how the door stands", READING,
     '        return None if counted is None else {**counted, "door": ready.mode_of(project)}',
     "        return counted",
     WITNESS + "::test_the_costs_read_and_the_operators_view_say_how_the_door_stands_and_what_"
               "it_counted"),

    ("the costs read calls a verdict taken in shadow a refusal", METRICS_VIEW,
     '        said = ("ready" if extra.get("ready") else "would-not" if extra.get("shadow") else '
     '"not")',
     '        said = ("ready" if extra.get("ready") else "not")',
     WITNESS + "::test_the_costs_read_and_the_operators_view_say_how_the_door_stands_and_what_"
               "it_counted"),
    # ── 6. the rehearsal reads everything the builder is handed ─────────────────────────────────
    ("the door does not read what a person said since the card last ended", ACTIVITIES,
     "    said = _said_since(project, inp.issue, tracker)\n    spoken = ready.spoken(said)",
     "    said = []\n    spoken = ready.spoken(said)", SAID),

    ("the rehearsal is not handed what was said", ACTIVITIES,
     " and checkout is not None,\n                            said_since=said)",
     " and checkout is not None)", SAID),

    ("the rehearsal's context drops what was said", REHEARSAL,
     "    ctx.said_since = [c if isinstance(c, CardComment) else CardComment.of(c)\n"
     "                      for c in said_since or () if isinstance(c, (dict, CardComment))]",
     "    ctx.said_since = []", SAID),

    ("the generic harness's brief does not carry what was said", TECHLEAD,
     '    parts += said_since_section(context.said_since, _brief_nonce(context, ""))',
     "    parts += []", SAID),

    ("a verdict taken before a person spoke is reused", READY,
     '                and self.instruction == (instruction or ""))',
     "                and True)",
     REHEARSED + "::test_a_verdict_holds_for_what_was_said_as_for_the_text_and_the_trees"),

    ("one more comment is the same instruction", READY,
     "    return hashlib.sha256(json.dumps(lines, ensure_ascii=False).encode()).hexdigest()[:16]",
     '    return "said"',
     REHEARSED + "::test_a_verdict_holds_for_what_was_said_as_for_the_text_and_the_trees"),

    ("a verdict that starts the card is recorded without what was said", ACTIVITIES,
     # (re-pinned 2026-12-16: the details left to the builder are recorded beside it)
     "        instruction=spoken, notes=tuple(n.as_dict() for n in checked.notes)))",
     "        notes=tuple(n.as_dict() for n in checked.notes)))",
     SAID),

    ("a held refusal is recorded with what was said before it", ACTIVITIES,
     "    recorded(ready.spoken(_said_since(project, str(ticket.id), tracker)))",
     "    recorded(spoken)",
     REHEARSED + "::test_a_card_still_not_ready_after_a_person_spoke_is_not_rehearsed_at_every_"
                 "door"),

    ("the door's rehearsal is recorded as a run that was lent the documents", ACTIVITIES,
     "    material = product_material.lend(project, ticket, for_a_run=False)",
     "    material = product_material.lend(project, ticket)",
     REHEARSED + "::test_a_rehearsal_is_lent_the_documents_and_is_not_recorded_as_a_run_that_was"),

    ("a replay's rehearsal is recorded as a run that was lent the documents", TOOL,
     "            material = product_material.lend(self.project, ticket, for_a_run=False)",
     "            material = product_material.lend(self.project, ticket)",
     MEASURED + "::test_the_replay_reads_a_deployment_and_records_what_its_model_answered"),

    ("a lending that is not a run's is recorded all the same",
     "beeverforge/runtime/product_material.py",
     "    if for_a_run:\n        record_lent(project, card, commit=commit, pinned=material.pinned,",
     "    if True:\n        record_lent(project, card, commit=commit, pinned=material.pinned,",
     REHEARSED + "::test_a_rehearsal_is_lent_the_documents_and_is_not_recorded_as_a_run_that_was"),

    ("the requirement lent at the pin is looked for in the documents' tree", CONTRACT,
     '        if scheme in ("code", "context") and _lent_at_the_pin(target):',
     "        if False:",
     REHEARSED + "::test_a_plan_that_read_the_requirement_where_it_is_lent_at_the_pin_is_verified"),

    ("the requirement lent at the pin, cited bare, is a file of the tree", CONTRACT,
     "        if _lent_at_the_pin(text):\n            return Reference(\"requirement\", \"\", "
     "written=text)",
     "        if False:\n            return Reference(\"requirement\", \"\", "
     "written=text)",
     TEST + "::test_the_requirement_lent_at_the_pin_is_the_requirement"),

    ("the role is told no comment is in the builder's reach", SIZER,
     # re-pinned 2026-12-13: the section's name says whose words are in it
     'this card since its last run, by people who may instruct it"**, that is in the builder\'s '
     'reach too',
     'this card"**, that is not in the builder\'s reach',
     REHEARSED + "::test_every_harness_that_words_the_rehearsals_brief_carries_what_was_said"),
    # ── 7. a criterion's kind is the card's; the door reads the card after the writes ───────────
    ("a declared reading is nothing this project can run", CONTRACT,
     "    if criteria.proof_is_reading(text) is True:\n        return True",
     "    if False:\n        return True", DECLARED),

    ("a bare `check` is refused as naming nothing the project can run", CONTRACT,
     "    if low == criteria.CHECK:\n        return None",
     "    if False:\n        return None", DECLARED),

    ("a criterion that is a reading is held to the check its plan worded", REHEARSAL,
     "        if n <= len(kinds) and kinds[n - 1] == criteria.READING:",
     "        if False:", KIND),

    ("the plan handed on keeps a check the card does not ask for", REHEARSAL,
     "            kept.append(replace(step, check=says,",
     "            kept.append(replace(step, check=step.check,", KIND),

    ("a kind nobody declared is not decided by the rule the start check writes by", REHEARSAL,
     "        kinds = contract.readiness.kinds_of(card, reach.docs_folders)\n"
     "        return [",
     "        return [criteria.kind_of(c, document=False) for c in card.acceptance_criteria]\n"
     "        kinds = []\n"
     "        return [",
     KIND),

    ("the verdict is recorded for the card before its kinds were written", ACTIVITIES,
     "        # text, or the job's own pre-flight would find a card that changed since its door\n"
     "        ticket, digest, said = _read_again(project, tracker, inp.issue, ticket, digest, "
     "said)",
     "        # text, or the job's own pre-flight would find a card that changed since its door\n"
     "        ticket, digest, said = ticket, digest, said", ORDER),

    ("the verdict is recorded for the card before what it delivers was written", ACTIVITIES,
     "    if unsaid and delivers in (\"documents\", \"both\"):",
     "    if False:",
     REHEARSED + "::test_a_card_born_ready_that_delivers_documents_is_verified_as_it_reads_after_"
                 "the_write"),

    ("a card changed while it was checked is verified against a text nobody judged", ACTIVITIES,
     "    if texts(again) != texts(ticket):",
     "    if False:",
     REHEARSED + "::test_a_card_somebody_changed_while_it_was_checked_keeps_the_verdict_of_the_"
                 "text_judged"),

    ("the verdict is recorded with what was said before the start check wrote", ACTIVITIES,
     "    return again, endings.digest(again), _said_since(project, issue, tracker)",
     "    return again, endings.digest(again), said",
     REHEARSED + "::test_a_verdict_is_recorded_with_what_the_run_is_handed_after_the_start_checks_"
                 "writes"),

    ("the rehearsal is not told where a card that delivers documents writes them", REHEARSAL,
     "    ctx.delivery = _delivery_for_the_brief(ticket, material)",
     "    ctx.delivery = None", DELIVERS),

    ("the generic harness's brief does not say where the documents are written", TECHLEAD,
     "    parts += delivery_section(context.delivery)",
     "    parts += []", DELIVERS),

    ("in shadow what the contract found is never recorded", ACTIVITIES,
     "    if would_hold or not checked.ok:",
     "    if not checked.ok:",
     WITNESS + "::test_in_shadow_a_reference_the_contract_cannot_resolve_is_recorded_and_holds_"
               "nothing"),
    # ── 8. in shadow a plan is measured, never handed; a test named by its runner id ─────────────
    ("in shadow the builder is handed the plan", READY,
     "    return plan if mode_of(project) == GATE else \"\"",
     "    return plan",
     WITNESS + "::test_in_shadow_a_real_run_is_handed_no_plan_and_its_change_is_compared_with_"
               "the_plan"),

    ("at a gate the plan is handed to nobody either", READY,
     "    return plan if mode_of(project) == GATE else \"\"",
     "    return \"\"",
     REHEARSED + "::test_a_real_run_hands_the_builder_the_plan_its_door_verified"),

    ("in shadow the door's answer carries the plan", READY,
     "        return Ready(ok=True, card=card, plan=handed(project, getattr(v, \"plan\", \"\") "
     "or \"\"),",
     "        return Ready(ok=True, card=card, plan=str(getattr(latest(project, card), \"plan\", "
     "\"\") or \"\"),",
     WITNESS + "::test_in_shadow_a_verified_card_starts_with_its_plan_recorded_and_handed_to_"
               "nobody"),

    ("the builder's plan is read in shadow as at a gate", READY,
     "        if not handed(project, \"asked\"):\n            return \"\"\n",
     "",
     WITNESS + "::test_in_shadow_a_verified_card_starts_with_its_plan_recorded_and_handed_to_"
               "nobody"),

    ("a recorded plan is not counted", READY,
     "    if stamped.ready and stamped.steps:",
     "    if False:",
     WITNESS + "::test_in_shadow_a_verified_card_starts_with_its_plan_recorded_and_handed_to_"
               "nobody"),

    ("the worker never compares the plan with the change", ACTIVITIES,
     "        ready.compared(ProjectRegistry().get(project_name), issue, result)\n",
     "        pass\n",
     WITNESS + "::test_in_shadow_a_real_run_is_handed_no_plan_and_its_change_is_compared_with_"
               "the_plan"),

    ("a comparison that breaks costs the job its result", ACTIVITIES,
     "    except Exception as exc:  # noqa: BLE001 — see the docstring\n"
     "        activity.logger.warning(\"BEEVERFORGE_PLAN_NOT_COMPARED",
     "    except ZeroDivisionError as exc:\n"
     "        activity.logger.warning(\"BEEVERFORGE_PLAN_NOT_COMPARED",
     WITNESS + "::test_a_comparison_that_breaks_never_costs_the_job_its_result"),

    ("a result does not say which files its change touched", "beeverforge/orchestrator/machine.py",
     # re-pinned 2026-12-13: the paths read once, for what it touched and whether it tests
     "        result.changed_paths, result.changed_count = changed_of(touched_paths)",
     "        result.changed_paths, result.changed_count = changed_of(None)",
     WITNESS + "::test_a_real_run_that_wrote_the_test_the_plan_named_matches_it"),

    ("the number of changed files is taken from the cut list", "beeverforge/contracts/run.py",
     "    return [p for p in every if len(p) <= CHANGED_PATH_MAX][:CHANGED_PATHS_MAX], len(every)",
     "    return [p for p in every][:CHANGED_PATHS_MAX], len(every[:CHANGED_PATHS_MAX])",
     WITNESS + "::test_a_result_carries_the_files_its_change_touched_bounded_with_the_true_"
               "number"),

    ("a proof not found in a change nobody read whole is absent", READY,
     "               \"present\": True if file in change else False if whole else None}",
     "               \"present\": file in change}",
     WITNESS + "::test_a_change_nobody_could_read_whole_is_neither_matched_nor_unmatched"),

    ("a cut list is read as the whole change", READY,
     "    whole = (counted is not None and counted == len(listed)) or (",
     "    whole = (counted is not None) or (",
     WITNESS + "::test_a_change_nobody_could_read_whole_is_neither_matched_nor_unmatched"),

    ("a file found in a cut list is not told", READY,
     "               \"present\": True if file in change else False if whole else None}",
     "               \"present\": (file in change) if whole else None}",
     WITNESS + "::test_a_file_found_in_a_cut_list_is_present_whatever_was_cut"),

    ("a run that ended with no change is compared", READY,
     "    if not getattr(result, \"pr_url\", None) and not documents:\n        return None",
     "    if False:\n        return None",
     WITNESS + "::test_a_run_that_ended_with_no_change_is_not_compared_and_the_one_that_made_"
               "it_is"),

    ("a plan is compared again with every later change", READY,
     "    count(project, card, PLAN_COMPARED, once=had.digest[:16] or had.at, facts={",
     "    count(project, card, PLAN_COMPARED, once=_now() + str(len(listed)), facts={",
     WITNESS + "::test_a_run_that_ended_with_no_change_is_not_compared_and_the_one_that_made_"
               "it_is"),

    ("the documents a run delivered are not looked at", READY,
     "    change = {*listed, *documents, *(f\"{OUTBOX}/{d}\" for d in documents)}",
     "    change = {*listed}",
     WITNESS + "::test_a_document_the_plan_named_is_looked_for_among_the_documents_the_run_"
               "delivered"),

    ("a documents delivery is not known whole", READY,
     "        getattr(result, \"delivers\", \"\") == DOCUMENTS and not getattr(result, \"pr_url\", "
     "None))",
     "        False)",
     WITNESS + "::test_a_document_card_that_delivered_another_document_did_not_match"),

    ("a card the door would have held is compared with its refusal", READY,
     "    if had is None or not had.ready or not had.steps:\n"
     "        return None         # no verified plan was recorded for this card",
     "    if had is None:\n"
     "        return None         # no verified plan was recorded for this card",
     WITNESS + "::test_a_card_with_no_recorded_plan_is_compared_with_nothing"),

    ("a step is compared by every file it creates, whatever its check names", READY,
     "        files = [named] if named else [contract.relative(str(c)) for c in "
     "step.get(\"creates\") or ()]",
     "        files = [named, *(contract.relative(str(c)) for c in step.get(\"changes\") or ())]",
     WITNESS + "::test_the_files_a_plan_is_compared_by_are_the_ones_its_checks_name"),

    ("a plan that could not be told counts as compared", READY,
     "            out[\"plans_compared\"] += matched is not None",
     "            out[\"plans_compared\"] += 1",
     WITNESS + "::test_a_change_nobody_could_read_whole_is_neither_matched_nor_unmatched"),

    ("a plan that did not match counts as matched", READY,
     "            out[\"plans_matched\"] += matched is True",
     "            out[\"plans_matched\"] += matched is not None",
     WITNESS + "::test_the_costs_read_and_the_operators_view_say_how_many_plans_were_recorded_"
               "and_matched"),

    ("the floor does not say how many plans matched", "beeverforge/floor/ladder.py",
     "                                      \"plans_matched\": said.get(\"plans_matched\", 0),",
     "                                      \"plans_matched\": 0,",
     WITNESS + "::test_the_costs_read_and_the_operators_view_say_how_many_plans_were_recorded_"
               "and_matched"),

    ("an unread store says no plan was recorded", "beeverforge/api/metrics_view.py",
     # (re-pinned 2026-12-16: an end with no reason has its own counter beside them)
     "                \"would_have_held\": None, \"caught\": None, \"ended_unsaid\": None,\n"
     "                \"plans_recorded\": None,",
     "                \"would_have_held\": None, \"caught\": None, \"ended_unsaid\": None,\n"
     "                \"plans_recorded\": 0,",
     WITNESS + "::test_the_costs_read_and_the_operators_view_say_how_many_plans_were_recorded_"
               "and_matched"),

    ("a test named as the runner names it loses its folder", CONTRACT,
     "    # A PATH ALONE FIRST (`_PATH_ALONE`): read as \"test, then a path\" it loses its folder\n"
     "    found = _PATH_ALONE.match(text) or _TEST_CHECK.match(text)",
     "    found = re.match(r\"^(?P<path>[\\w./\\-]+\\.\\w+)$\", text) or _TEST_CHECK.match(text)",
     TEST + "::test_a_test_named_by_its_path_keeps_its_folder_whatever_follows_the_path"),

    ("the file a check names is read without its folder", CONTRACT,
     "    found = _PATH_ALONE.match(text) or _TEST_CHECK.match(text)\n    if found is None:",
     "    found = _TEST_CHECK.match(text)\n    if found is None:",
     TEST + "::test_a_test_named_by_its_path_keeps_its_folder_whatever_follows_the_path"),
    # ── 9. what the pre-push review found ──────────────────────────────────────────────────────
    # RE-PINNED 2026-12-13 (proof at the source): the Portuguese verbs of a person's verification
    ("a verification by hand said in Portuguese is not one", "beeverforge/contracts/criteria.py",
     "                          r\"verifica\\w*\\s+(?:manual|[àa]\\s+m[ãa]o)|\"",
     "                          r\"(?!x)x|\"",
     TEST + "::test_a_criterion_about_a_document_is_proven_by_reading_it"),

    ("material pasted on a card is filed again at every door", READY,
     "            if not _already_cited(cited, _pasted_label(ref, n))]",
     "            ]",
     WITNESS + "::test_material_pasted_on_a_card_is_filed_once_and_the_card_is_still_routed"),

    ("a split that fails is tried again for ever", READY,
     "    if tries < TRIES:\n        return Ready(ok=False, card=card, could_not_run=f\"the split "
     "failed: {why}\"[:300])\n    _TRIED.pop((name, card), None)",
     "    if True:\n        return Ready(ok=False, card=card, could_not_run=f\"the split "
     "failed: {why}\"[:300])\n    _TRIED.pop((name, card), None)",
     REHEARSED + "::test_a_split_that_fails_is_tried_again_and_then_is_the_product_owners_to_"
                 "split_by_hand"),

    ("the tries of a failing split are forgotten at every door", READY,
     "            return _split_failed(project, ref, list(v.children), str(exc),\n",
     "            _TRIED.pop((name, card), None)\n"
     "            return _split_failed(project, ref, list(v.children), str(exc),\n",
     REHEARSED + "::test_a_split_that_fails_is_tried_again_and_then_is_the_product_owners_to_"
                 "split_by_hand"),

    ("a split nobody could make is not sent to the product owner", READY,
     "        said = by_hand(project, str(ref), children, why)",
     "        said = \"\"",
     REHEARSED + "::test_a_split_that_fails_is_tried_again_and_then_is_the_product_owners_to_"
                 "split_by_hand"),

    ("the door never runs the split", READY,
     "            note = acts._do_split(SplitInput(project=name, issue=str(ref).lstrip(\"#\"),\n"
     "                                             children=v.children, reasons=v.reasons))",
     "            note = \"\"",
     REHEARSED + "::test_a_card_too_large_is_split_at_the_door_by_the_real_split"),
    ("what the start check stops is said in English to every project", CONTRACT,
     # re-pinned 2026-12-13: the start check's sentence carries a project gap's cause too
     "            return readiness.said(readiness.Problem(kind=item.kind, text=item.needed,\n"
     "                                                    refs=tuple(item.looked),\n"
     "                                                    causes=tuple(item.causes)), language)",
     "            return item.needed",
     WITNESS + "::test_what_the_start_check_stops_is_said_in_the_projects_language"),

    ("an item the rehearsal built for a criterion loses its own words", CONTRACT,
     "        if item.criterion:\n",
     "        if False:\n",
     REHEARSED + "::test_a_criterion_only_a_person_can_verify_asks_that_person_in_its_own_words"),

    ("the ask to queue asks the door on the event loop", "beeverforge/product/techlead_asks.py",
     "    verdict = await asyncio.to_thread(world.verdict, ticket)",
     "    verdict = world.verdict(ticket)",
     "tests/test_the_product_owner_asks_the_tech_lead_what_to_queue.py::test_the_door_is_asked_"
     "off_the_loop_that_serves_everybody_else"),

    ("a card a gate held is still held once the door is back in shadow", ACTIVITIES,
     "    if (had is not None and shadow and not had.ready and not had.shadow\n",
     "    if (had is not None and False and not had.ready and not had.shadow\n",
     WITNESS + "::test_a_card_the_gate_held_is_let_by_the_day_the_door_goes_back_to_shadow"),

    ("a forced start is refused again by the next door", READY,
     "        if self.kind == FORCED:\n            return bool(self.digest) and self.digest == "
     "digest\n",
     "",
     REHEARSED + "::test_a_card_an_admin_started_as_it_is_is_not_refused_again_by_the_next_door"),

    ("a forced start holds for a changed text too", READY,
     "        if self.kind == FORCED:\n            return bool(self.digest) and self.digest == "
     "digest\n",
     "        if self.kind == FORCED:\n            return True\n",
     REHEARSED + "::test_a_card_an_admin_started_as_it_is_is_not_refused_again_by_the_next_door"),
    ("a start from the command line does not ask the door",
     "beeverforge/runtime/temporal/starter.py",
     "    if not answer.ok:\n        said = answer.said or answer.could_not_run",
     "    if False:\n        said = answer.said or answer.could_not_run",
     REHEARSED + "::test_a_start_from_the_command_line_asks_the_door_and_force_starts_it_as_it_"
                 "is"),

    # re-pinned 2026-12-14: a circle of waits is never forced either
    ("--force starts a card that was split at the door",
     "beeverforge/runtime/temporal/starter.py",
     '        never = answer.split or bool(answer.circle)\n'
     '        if never or not args.force:\n',
     '        never = bool(answer.circle)\n'
     '        if never or not args.force:\n',
     REHEARSED + "::test_a_card_split_from_the_command_line_is_not_started_even_when_forced"),

    ("a pre-flight that breaks reaches the door as an error", READY,
     "    except Exception as exc:  # noqa: BLE001 — a door that broke starts nothing, and says so",
     "    except ZeroDivisionError as exc:",
     WITNESS + "::test_a_pre_flight_that_breaks_never_reaches_the_door_as_an_error"),
    ("what a card needs from its product owner is said in English to every project", CONTRACT,
     '    template = _pick(_NEEDS, language).get(item.kind) if item.what else None\n',
     '    template = _NEEDS["en"].get(item.kind) if item.what else None\n',
     WITNESS + "::test_what_a_card_needs_from_its_product_owner_is_said_in_the_projects_"
               "language"),

    ("a card nobody could split is told so in English", ACTIVITIES,
     "    missing = [contract.needs_of_its_product_owner(contract.TOO_LARGE, lang, titles=titles,",
     "    missing = [contract.needs_of_its_product_owner(contract.TOO_LARGE, \"en\", "
     "titles=titles,",
     WITNESS + "::test_what_a_card_needs_from_its_product_owner_is_said_in_the_projects_"
               "language"),
    ("the attended driver never compares the plan with the change", "beeverforge/cli.py",
     "        ready.compared(view, issue, result)\n",
     "        pass\n",
     WITNESS + "::test_the_attended_driver_compares_the_plan_with_what_its_run_changed_too"),
]
