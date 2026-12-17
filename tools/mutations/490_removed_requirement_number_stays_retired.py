"""A removed requirement's number stays retired, loops and cards keep the requirement they were
filed from, and a removed requirement with delivered cards is a corpus finding (#490), proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/490_removed_requirement_number_stays_retired.py

The claims, each a row:

  1. the next number counts every retired one: the `retired` term, the module's gathering through
     the chat's reading of it, and each of the three sources — the cards, the ledger, the history
     (its template left out, and only a requirement's own loop counted — never a defect's, a
     card's, or a question, remedy or finding about a card, whose subject is the card's number);
  2. the promise records the path and commit it was filed from, the acceptance carries them, and
     every reader resolves by them: the loop resolver, a card's citation, the breakdown's, its
     re-read's, its reuse check's and the held card's readers, the "did not work" defect, the
     acceptance judge, and what the person is told — the announcement and which one a yes settled;
  3. a requirement no longer at the path delivered cards cite is a finding, only for DELIVERED
     cards, and the role reads it, over one board read per module even when the board is empty;
     the panel's requirements list shows it to a person; a read that raises costs the panel that
     warning only, and the announcement its filed-as sentence only.
"""

TEST = "tests/test_a_removed_requirements_number_stays_retired.py"
LOOPS = "tests/test_a_loop_keeps_the_requirement_it_was_filed_from.py"
FINDING = "tests/test_a_removed_requirement_with_delivered_cards_is_a_finding.py"

AUTHORING = "beeverforge/product/authoring.py"
RETIRED = "beeverforge/product/retired.py"
MODULE = "beeverforge/product/module.py"
ENGINE = "beeverforge/product/engine.py"
FOLLOWUP = "beeverforge/product/followup.py"
CORPUS = "beeverforge/product/corpus.py"
IMPORTING = "beeverforge/product/importing.py"
LOOPS_DOOR = "beeverforge/lifecycle/loops.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # ── 1. a number stays retired ───────────────────────────────────────────────────────────────
    ("TODAY'S DEFECT: the next number is one past the corpus alone", AUTHORING,
     "    return max((*(r.number for r in corpus.requirements), *retired), default=0) + 1\n",
     "    return max((r.number for r in corpus.requirements), default=0) + 1\n",
     f"{TEST}::test_removing_req_0001_with_a_card_citing_it_makes_the_next_number_two"),
    ("the chat reads the next number off the corpus, not the module's gathering", ENGINE,
     "    if callable(gathered):\n        return gathered()\n",
     "",
     f"{TEST}::test_removing_req_0001_with_a_card_citing_it_makes_the_next_number_two"),
    ("a card citing a removed requirement retires nothing", MODULE,
     '        cited = {n for n in (_cited_requirement(getattr(t, "body", "") or "")\n'
     "                             for t in cards or []) if n is not None}\n",
     "        cited = set()\n",
     f"{TEST}::test_a_card_citing_a_removed_requirement_alone_retires_its_number"),
    ("the ledger's loops retire nothing", MODULE,
     "            cited, retired.numbers_in_ledger(loop_store.read(self.project.name)), "
     "history))\n",
     "            cited, set(), history))\n",
     f"{TEST}::test_a_ledger_loop_alone_retires_its_requirements_number"),
    ("the context repository's history retires nothing", MODULE,
     "        history = retired.numbers_in_history(ctx.docs_path, ctx.requirements_dir)\n",
     "        history = None\n",
     f"{TEST}::test_the_context_repositorys_history_alone_retires_a_removed_number"),
    ("the template's 0000 is read as a requirement's number", RETIRED,
     "        if number is not None and number != TEMPLATE_NUMBER:\n",
     "        if number is not None:\n",
     f"{TEST}::test_the_recorded_git_log_is_read_as_the_requirements_ever_added"),
    ("the ledger counts every digit subject, a requirement's loop or not", RETIRED,
     "        if a_requirements_loop(loop):\n",
     "        if str(loop.subject).isdigit():\n",
     f"{TEST}::test_the_ledger_retires_the_requirement_numbers_its_loops_hold"),
    ("a defect's or a card's delivery is read as a requirement's loop", FOLLOWUP,
     '            and not marks.get("defect") and not marks.get("ticket"))\n',
     "            )\n",
     f"{TEST}::test_the_ledger_retires_the_requirement_numbers_its_loops_hold"),
    ("a question about card 812 is read as a requirement's loop, and mints REQ-0813", FOLLOWUP,
     '    if loop is None or getattr(loop, "kind", "") not in (DELIVERY, ACCEPTANCE):\n',
     "    if loop is None:\n",
     f"{TEST}::test_a_question_about_a_high_card_does_not_move_the_next_number"),
    ("a loop another role owns is read as the product's requirement loop", FOLLOWUP,
     '    return (getattr(loop, "owner", "") == OWNER and str(loop.subject or "").isdigit()\n',
     '    return (str(loop.subject or "").isdigit()\n',
     f"{TEST}::test_a_loop_about_a_card_retires_no_requirement_number"),
    ("any loop's `requirement` mark is read as a release's", RETIRED,
     "        if loop.kind == ACCEPTANCE and loop.owner == OWNER and released.isdigit():\n",
     "        if released.isdigit():\n",
     f"{TEST}::test_a_loop_about_a_card_retires_no_requirement_number"),

    ("TODAY'S DEFECT: the import plans from its checkout alone, and mints a removed number",
     MODULE,
     "                first=importing.first_number(root, ctx.requirements_dir, branches,\n"
     "                                             self.next_requirement_number()),\n",
     "                first=importing.first_number(root, ctx.requirements_dir, branches),\n",
     f"{TEST}::test_an_import_plans_its_first_requirement_past_a_removed_number"),
    ("the import's first number ignores the floor it is handed", IMPORTING,
     "    return first_free(max(_next_in(root, requirements_dir), int(floor)), "
     "[n for n, _ in branches])\n",
     "    return first_free(_next_in(root, requirements_dir), [n for n, _ in branches])\n",
     f"{TEST}::test_an_import_plans_its_first_requirement_past_a_removed_number"),
    ("the landing re-plans from its fresh clone alone", IMPORTING,
     "                        first=first_number(tmp, requirements_dir, branches, floor), "
     "ident=ident,\n",
     "                        first=first_number(tmp, requirements_dir, branches), ident=ident,\n",
     f"{TEST}::test_an_import_lands_its_first_requirement_past_a_removed_number"),
    ("the module hands the landing no floor", MODULE,
     "                    agreed=importing.Agreed(token=token, floor=self.next_requirement_number()),\n",
     "                    agreed=importing.Agreed(token=token),\n",
     f"{TEST}::test_an_import_lands_its_first_requirement_past_a_removed_number"),

    # ── 2. the identity a loop or card was filed from ───────────────────────────────────────────
    ("the promise forgets the requirement it was filed from", MODULE,
     "                                           conversation=conversation, requester=requester,\n"
     "                                           **_filed_as(self, requirement))\n",
     "                                           conversation=conversation, requester=requester)\n",
     f"{LOOPS}::test_the_delivery_promise_records_the_requirements_path_and_commit"),
    ("the acceptance drops the identity its delivery recorded", FOLLOWUP,
     "                              **filed_marks(*filed_from(loop))})\n",
     "                              })\n",
     f"{LOOPS}::test_the_delivery_promise_records_the_requirements_path_and_commit"),
    ("TODAY'S DEFECT: a loop resolves by its number, whatever file it was filed from", FOLLOWUP,
     "    if found is None or (path and file_name(path) != file_name(found.path)):\n",
     "    if found is None:\n",
     f"{LOOPS}::test_a_loop_filed_from_the_old_requirement_does_not_resolve_to_a_new_one_under_"
     f"its_number"),
    ("a card's citation reads no path", MODULE,
     "    m = _FILED_AT_RE.search(source, at) if at >= 0 else None\n",
     "    m = None\n",
     f"{LOOPS}::test_a_card_filed_from_the_old_requirement_is_not_one_of_the_new_requirements_"
     f"cards"),
    ("a card filed from another file under the number is one of the requirement's", MODULE,
     "        if cited is None or not cited.path or file_name(cited.path) == file_name(path):\n",
     "        if True:\n",
     f"{LOOPS}::test_a_card_filed_from_the_old_requirement_is_not_one_of_the_new_requirements_"
     f"cards"),
    ("the held card's reader lists the old requirement's cards under the new one", MODULE,
     "        tickets = _cards_filed_from_the_file(tickets, self._live_path(number))\n",
     "",
     f"{LOOPS}::test_a_card_filed_from_the_old_requirement_is_not_one_of_the_new_requirements_"
     f"cards"),
    ("the breakdown is handed the cards of a removed requirement under its number", MODULE,
     "        carrying = None if shown is None else _executing(shown, requirement.number,\n"
     "                                                         "
     'path=getattr(requirement, "path", ""))\n',
     "        carrying = None if shown is None else _executing(shown, requirement.number)\n",
     f"{LOOPS}::test_a_breakdown_is_not_handed_the_cards_of_a_removed_requirement_under_its_"
     f"number"),
    ("TODAY'S DEFECT: a \"did not work\" breaks the new requirement under the old one's number",
     ENGINE,
     "    if violates is not None and _filed_from_a_removed_requirement(loop, module):\n",
     "    if False:\n",
     f"{LOOPS}::test_did_not_work_on_the_old_requirements_delivery_does_not_cite_the_new_"
     f"requirement"),
    ("TODAY'S DEFECT: the judge is asked about \"requirement 1\", another text now", MODULE,
     "    if followup.gone_from(loop, corpus):\n",
     "    if False:\n",
     f"{LOOPS}::test_the_acceptance_judge_is_not_asked_about_the_new_requirement"),

    ("the breakdown's re-read holds its front on a removed requirement's card", MODULE,
     "        arrived = [t for t in _executing(tickets, self.number, path=self.path)\n",
     "        arrived = [t for t in _executing(tickets, self.number)\n",
     f"{LOOPS}::test_a_breakdown_files_its_front_beside_a_removed_requirements_card"),
    ("the breakdown's fence is handed no file", MODULE,
     "        fence = _Fence(self, requirement.number, carrying, "
     'getattr(requirement, "path", ""))\n',
     "        fence = _Fence(self, requirement.number, carrying)\n",
     f"{LOOPS}::test_a_breakdown_files_its_front_beside_a_removed_requirements_card"),
    ("TODAY'S DEFECT: the reuse check takes the old file's card for one of the new requirement",
     MODULE,
     "                getattr(self, \"_board_tickets\", None) or [], requirement.number,\n"
     "                path=getattr(requirement, \"path\", \"\"))}:\n",
     "                getattr(self, \"_board_tickets\", None) or [], requirement.number)}:\n",
     f"{LOOPS}::test_a_removed_requirements_card_is_not_reused_as_one_executing_the_new_one"),
    ("TODAY'S DEFECT: the person is told \"requirement 1\", another text now", FOLLOWUP,
     # re-pinned 2026-12-11 (K8): the sentence also names a delivered document
     "    return (_named_as_filed(loop, corpus, language, _DELIVERED_FILED, _DELIVERED_REQ, "
     "sig=sig)\n",
     "    return (_named_as_filed(loop, None, language, _DELIVERED_FILED, _DELIVERED_REQ, "
     "sig=sig)\n",
     f"{LOOPS}::test_the_person_is_told_the_requirement_as_it_was_filed_not_the_new_one"),
    ("the announcement reads no corpus", LOOPS_DOOR,
     "    corpus = _corpus_if_filed(project, delivered)\n",
     "    corpus = None\n",
     f"{LOOPS}::test_the_person_is_told_the_requirement_as_it_was_filed_not_the_new_one"),
    ("the announcement reads the corpus only for a delivery that recorded nothing", LOOPS_DOOR,
     "        if not any(followup.filed_from(x)[0] for x in open_now\n",
     "        if any(followup.filed_from(x)[0] for x in open_now\n",
     f"{LOOPS}::test_the_person_is_told_the_requirement_as_it_was_filed_not_the_new_one"),
    ("a requirement gone from its path is still named by its number", FOLLOWUP,
     "    if gone:\n        return _say(filed, language).format(path=gone, **fields)\n",
     "",
     f"{LOOPS}::test_the_person_is_told_the_requirement_as_it_was_filed_not_the_new_one"),
    ("a requirement is named as filed when it is still at its path", FOLLOWUP,
     "    return filed_from(loop)[0] if corpus is not None and gone_from(loop, corpus) else \"\"\n",
     "    return filed_from(loop)[0] if corpus is not None else \"\"\n",
     f"{LOOPS}::test_a_requirement_still_at_its_path_is_announced_by_its_number_as_before"),
    ("which delivery a yes settled is named \"requirement 1\", another text now", FOLLOWUP,
     "    return _named_as_filed(loop, corpus, language, _WHICH_FILED, _WHICH_REQUIREMENT)\n",
     "    return _named_as_filed(loop, None, language, _WHICH_FILED, _WHICH_REQUIREMENT)\n",
     f"{LOOPS}::test_which_delivery_was_settled_names_the_requirement_as_it_was_filed"),
    ("the chat's reply to a yes is handed no corpus", ENGINE,
     "                               corpus=_named_against(module, ambiguous)), waiting)\n",
     "                               corpus=None), waiting)\n",
     f"{LOOPS}::test_a_yes_settling_one_of_two_deliveries_names_the_old_requirement_as_filed"),

    # ── 3. the finding ──────────────────────────────────────────────────────────────────────────
    ("a citation of a file no longer in the corpus is no finding", CORPUS,
     "        if not cards or (live is not None and file_name(live.path) == file_name(path)):\n",
     "        if True:\n",
     f"{FINDING}::test_a_removed_requirement_with_a_delivered_card_is_a_finding_naming_the_card"),
    ("a card closed as not planned counts as delivered", MODULE,
     '            if filed is not None and filed.path and getattr(card, "delivered", False):\n',
     "            if filed is not None and filed.path:\n",
     f"{FINDING}::test_a_card_closed_as_not_planned_raises_no_removed_requirement_finding"),
    ("an empty board is read again by every ask of one module", MODULE,
     "        self._board_read_empty = not tickets\n",
     "",
     f"{FINDING}::test_the_role_reads_an_empty_board_once_for_the_note_and_its_cards"),
    ("TODAY'S DEFECT: the role reads the corpus's own errors alone", MODULE,
     "        errors = _errors_in(self.corpus_findings())\n",
     "        errors = self.context().corpus.errors\n",
     f"{FINDING}::test_the_role_is_told_the_requirement_its_delivered_cards_cite_was_removed"),
    ("TODAY'S DEFECT: the panel shows the corpus's own findings alone", CATALOG,
     "        return list(module.corpus_findings())\n",
     "        return list(corpus.findings)\n",
     f"{FINDING}::test_the_panel_shows_the_removed_requirement_finding_to_a_person"),
    ("the panel reads the findings and shows the corpus's", CATALOG,
     "                          for f in findings],\n",
     "                          for f in corpus.findings],\n",
     f"{FINDING}::test_the_panel_shows_the_removed_requirement_finding_to_a_person"),
    ("a board that cannot be read takes the panel's requirements list down", CATALOG,
     "    except Exception:  # the list stands without this warning, and the log says why\n",
     "    except ImportError:  # the list stands without this warning, and the log says why\n",
     f"{FINDING}::test_a_board_that_cannot_be_read_costs_the_panel_that_warning_only"),
    ("the panel's fallback says nothing in the log", CATALOG,
     "        log.warning(\"the removed requirements of %s could not be read\", name, "
     "exc_info=True)\n",
     "",
     f"{FINDING}::test_a_board_that_cannot_be_read_costs_the_panel_that_warning_only"),
    ("a corpus that cannot be read takes the announcement down", LOOPS_DOOR,
     "    except Exception as exc:  # the announcement goes out as it always did\n",
     "    except ImportError as exc:  # the announcement goes out as it always did\n",
     f"{LOOPS}::test_a_corpus_that_cannot_be_read_leaves_the_announcement_as_it_always_was"),
]
