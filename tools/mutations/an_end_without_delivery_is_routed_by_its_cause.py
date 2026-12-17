"""An end without delivery is classified once, keeps the builder's finding word for word, and goes
to its owner by its cause — proven by breaking it.

Two changes built side by side met at the run's end: one ends a run that found its card needs
refinement instead of parking it, the other gives the builder the product's documents and a
"missing material" finding. THE CLAIMS OF THEIR ONE DESIGN, each held by
`tests/test_an_end_without_delivery_is_routed_by_its_cause.py` unless a row names another target:

  1. **The cause is decided in one place**, from facts: the card's content, a capability the
     deployment lacks, a broken environment, a builder that gave no reason — each with one owner.
  2. **A run that was not lent the product's documents never blames the card**: it parks as an
     impediment about the run, its cause declared, the builder's finding beside it — and what was
     lent is opened from inside the box before any pass is told it is there.
  3. **The finding is what is recorded and what is asked**: the record keeps it part by part, the
     product owner's question, the door's comment, the turn-away sentence and the board are built
     from the parts; a builder that gave no reason is said as that; the finding and the agent's
     last words never both speak.
  4. **One function routes by cause**: the operators' end is never recorded as a refinement nor
     asked of the product owner — in the route, at the card's door, at the workflow, and by the
     operator command.
  5. **Every start door asks how the card last ended first**.
  6. **"Unchanged" counts the requirement** as the next run would be handed it.
  7. **The builder's reach is the tree the run is lent**, and the harness may open it.

The start check's refusal going to the backlog is cut in `a_card_starts_only_when_it_is_ready.py`
and `waits_are_decisions.py`; the reach of a card that pins an older commit in
`the_builder_has_the_product.py`.
"""

TEST = "tests/test_an_end_without_delivery_is_routed_by_its_cause.py"
WORKFLOW_TEST = "tests/test_the_finding_reaches_the_product_owner_from_the_workflow.py"
SENTENCE = ("tests/test_a_card_starts_only_when_it_is_ready.py::"
            "test_the_builders_finding_and_its_last_words_never_both_speak")
HARNESS = ("tests/test_the_builder_has_the_products_material.py::"
           "test_the_claude_harness_may_read_a_folder_outside_its_working_directory")

REFINEMENT = "beeverforge/contracts/refinement.py"
MACHINE = "beeverforge/orchestrator/machine.py"
ENDINGS = "beeverforge/runtime/endings.py"
HANDED_BACK = "beeverforge/lifecycle/handed_back.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CATALOG = "beeverforge/actions/catalog.py"
MATERIAL = "beeverforge/runtime/product_material.py"
BOARD = "beeverforge/product/board_view.py"
CLAUDE = "beeverforge/adapters/agent/claude_code.py"
BRIEF = "beeverforge/adapters/agent/base.py"

MUTATIONS = [
    # ── 1. the cause, in one place, and whose it is ─────────────────────────────────────────────
    ("a run that was not lent the documents is classified as the card's", REFINEMENT,
     "    if changed_nothing and (product_unread or box_cannot_lend):\n",
     "    if False:\n"),

    ("a box that cannot lend is called a broken environment", REFINEMENT,
     "        return PLATFORM_CAPABILITY if box_cannot_lend else ENVIRONMENT\n",
     "        return ENVIRONMENT\n"),

    ("a builder that gave no reason is the card's content", REFINEMENT,
     "    if changed_nothing and finding is None:\n        return NO_REASON\n",
     "    if False:\n        return NO_REASON\n"),

    # re-pinned 2026-12-11 (ready-before-the-lane): a wait found before the lane is the Tech Lead's
    ("a broken environment is the product owner's", REFINEMENT,
     "          PLATFORM_CAPABILITY: OPERATORS, ENVIRONMENT: OPERATORS, WAIT: TECH_LEAD}\n",
     "          PLATFORM_CAPABILITY: OPERATORS, ENVIRONMENT: PRODUCT_OWNER, WAIT: TECH_LEAD}\n"),

    ("a capability the deployment lacks is the product owner's", REFINEMENT,
     "          PLATFORM_CAPABILITY: OPERATORS, ENVIRONMENT: OPERATORS, WAIT: TECH_LEAD}\n",
     "          PLATFORM_CAPABILITY: PRODUCT_OWNER, ENVIRONMENT: OPERATORS, WAIT: TECH_LEAD}\n"),

    ("an end that declares no cause is nobody's", REFINEMENT,
     '    return CARD_CONTENT if getattr(result, "state", None) == JobState.NEEDS_REFINEMENT '
     'else ""\n',
     '    return ""\n'),

    ("an end ends the job whatever its cause", REFINEMENT,
     "            and owner_of(cause_of(result)) == PRODUCT_OWNER)\n",
     "            and True)\n"),

    ("an end ends the job whatever its cause, on the workflow", REFINEMENT,
     "            and owner_of(cause_of(result)) == PRODUCT_OWNER)\n",
     "            and True)\n",
     WORKFLOW_TEST),

    ("a finding's parts are kept past the bounds of the block", REFINEMENT,
     "    needed = _clip(found.get(\"needed\"), NEEDED_MAX, str)\n    if not needed:\n"
     "        return None\n    said = found.get(\"looked\")",
     "    needed = \" \".join(str(found.get(\"needed\") or \"\").split())\n    if not needed:\n"
     "        return None\n    said = found.get(\"looked\")"),

    # ── 2. a run without the documents never blames the card ───────────────────────────────────
    ("a run that was not lent the documents ends as the card's refinement", MACHINE,
     "        if refinement.owner_of(cause) == refinement.PRODUCT_OWNER:\n",
     "        if True:\n"),

    ("the park of such a run leaves its cause to be read from the note", MACHINE,
     "            JobState.ON_HOLD, branch=branch, refinement_finding=finding, "
     "refinement_cause=cause,\n            hold_cause=ENVIRONMENT)",
     "            JobState.ON_HOLD, branch=branch, refinement_finding=finding, "
     "refinement_cause=cause)"),

    ("the park of such a run drops what the builder said it lacked", MACHINE,
     "            JobState.ON_HOLD, branch=branch, refinement_finding=finding, "
     "refinement_cause=cause,\n            hold_cause=ENVIRONMENT)",
     "            JobState.ON_HOLD, branch=branch, refinement_cause=cause,\n"
     "            hold_cause=ENVIRONMENT)"),

    ("the park of such a run does not say why the documents could not be read", MACHINE,
     "            f\"this run ({why}), so nobody can tell whether the card lacks anything. {remedy}\",",
     "            f\"this run, so nobody can tell whether the card lacks anything. {remedy}\","),

    ("the brief names a folder nobody checked the box can open", MACHINE,
     "        if rc == 0:\n            return\n        said = \" \".join(_without_credentials(",
     "        if True:\n            return\n        said = \" \".join(_without_credentials("),

    ("a box that cannot open what it was lent is said nowhere in the journal", MACHINE,
     "        self._emit(ticket, \"warning\", f\"the product's documents could not be read this "
     "run: \"\n                   f\"{material.unread}\")",
     "        pass"),

    ("a box that cannot open what it was lent is said nowhere in the log", MACHINE,
     "        log.warning(\"BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s card=%s — %s; the "
     "builder \"\n                    \"runs without the product's documents, and its brief says "
     "so\",\n                    getattr(self.project, \"name\", \"?\"), ticket.id, "
     "material.unread)",
     "        pass"),

    ("the file the box is asked to open is never the requirement", MATERIAL,
     "    if material.requirement_found and material.requirement_path:\n"
     "        return material.requirement_path\n",
     "    if False:\n        return material.requirement_path\n"),

    ("a box that cannot open the documents loses the requirement the platform read", BRIEF,
     "        kept = bool(product.requirement_text)\n",
     "        kept = False\n"),

    ("a box that cannot lend is not told apart from a repository that cannot be read", MACHINE,
     "                material.cannot_lend = True\n",
     "                pass\n"),

    ("a spec the gate refuses declares no cause", MACHINE,
     '            extra.setdefault("refinement_cause", refinement.classify())\n',
     "            pass\n"),

    ("the builder's finding and the agent's last words both speak", MACHINE,
     '                f"no change delivered: {finding.text}")',
     '                f"no change delivered: {finding.text} Its last words: “{account}”")',
     SENTENCE),

    # ── 3. the finding is what is recorded and what is asked ───────────────────────────────────
    ("the record keeps no finding", ENDINGS,
     '    if parts:\n        said["finding"] = parts\n',
     '    if False:\n        said["finding"] = parts\n'),

    ("the record forgets the cause", ENDINGS,
     '    if cause in refinement.CAUSES:\n        said["cause"] = cause\n',
     '    if False:\n        said["cause"] = cause\n'),

    ("the record forgets who found it", ENDINGS,
     '    if found_by:\n        said["found_by"] = str(found_by)\n',
     '    if False:\n        said["found_by"] = str(found_by)\n'),

    ("a record read back loses its finding", ENDINGS,
     '                              finding=refinement.parts_of(said.get("finding")),\n',
     "                              finding=None,\n"),

    ("the question is built from the note's prose again", ENDINGS,
     '    if parts:\n        return words["question_material"].format(',
     '    if False:\n        return words["question_material"].format('),

    ("a builder that gave no reason is asked about as any other end", ENDINGS,
     "    if cause == refinement.NO_REASON:\n",
     "    if False:\n"),

    ("the question cuts what was found to the record's length", ENDINGS,
     '    said = _norm(reason)[:SAID_LIMIT] or words["no_reason"]\n',
     '    said = _norm(reason)[:REASON_LIMIT] or words["no_reason"]\n'),

    ("the question says the start check's refusal was a run's", ENDINGS,
     '    who = words["by_start_check" if found_by == START_CHECK else "by_run"]\n',
     '    who = words["by_run"]\n'),

    ("the admins are asked from the cut note", ENDINGS,
     "            card=_shown(card), found=_found(parts, reason, words, limit=SAID_LIMIT))",
     "            card=_shown(card), found=_found(None, reason, words))"),

    ("the door's own comment cuts the finding to a reason's length", ENDINGS,
     '        said = (_found(ended["finding"], reason, _words(language)) if ended.get("finding")\n'
     "                else _norm(reason)[:SAID_LIMIT])\n",
     "        said = _norm(reason)[:280]\n"),

    ("the turn-away sentence quotes the cut reason beside a finding", ENDINGS,
     "                                             found=_found(quoted.finding, quoted.reason, "
     "words)))",
     "                                             found=_found(None, quoted.reason, words)))"),

    ("the turn-away sentence says the start check's refusal was a run's", ENDINGS,
     '        who = words["by_start_check" if quoted.found_by == START_CHECK else "by_run"]\n',
     '        who = words["by_run"]\n'),

    ("the board and the roles are told the cut reason", ENDINGS,
     "    if ending.finding:\n        found = words[\"found_material\"]",
     "    if False:\n        found = words[\"found_material\"]"),

    ("a place the builder looked is left out of what is said", ENDINGS,
     '    looked = ", ".join(f"`{place}`" for place in parts.get("looked") or [])\n',
     '    looked = ", ".join(f"`{place}`" for place in (parts.get("looked") or [])[:1])\n'),

    ("what would unblock it is left out of what is said", ENDINGS,
     '    unblocks = (words["parts_unblocks"].format(unblocks=parts["unblocks"])\n'
     '                if parts.get("unblocks") else "")\n',
     '    unblocks = ""\n'),

    ("the board hands the page no parts", BOARD,
     '            "found_by": found.found_by or "run", "parts": found.finding,\n',
     '            "found_by": found.found_by or "run", "parts": None,\n'),

    # ── 4. one function routes by cause ─────────────────────────────────────────────────────────
    ("the operators' end is recorded as a refinement and put to the product owner", ENDINGS,
     "    if owner != refinement.PRODUCT_OWNER:\n        log.warning(\"%s %s %s — its end is",
     "    if False:\n        log.warning(\"%s %s %s — its end is"),

    ("the operators' end is routed without a word in the log", ENDINGS,
     '        log.warning("%s %s %s — its end is the %s\' (%s), not a refinement: nothing is '
     'recorded on "',
     '        log.debug("%s %s %s — its end is the %s\' (%s), not a refinement: nothing is '
     'recorded on "'),

    ("the route drops the finding on its way to the record", ENDINGS,
     "    done = refinement_end(project, card, reason=reason, finding=finding, cause=cause,\n",
     "    done = refinement_end(project, card, reason=reason, finding=None, cause=cause,\n"),

    ("the route drops the finding on its way to the question", ENDINGS,
     "            project, tracker, done.ticket, reason, finding=finding, cause=cause,\n",
     "            project, tracker, done.ticket, reason, finding=None, cause=cause,\n"),

    ("the box's refusal is recorded without the builder's finding", HANDED_BACK,
     '                finding=getattr(result, "refinement_finding", None),\n',
     "                finding=None,\n"),

    ("a refusal the operators own is recorded on the card as a refinement", HANDED_BACK,
     "        if event is CardEvent.REFUSED and not _the_product_owners(result):\n",
     "        if False:\n"),

    ("the finding does not travel from the workflow to the end's activity", WORKFLOW,
     "                              finding=finding.parts() if finding is not None else None,\n",
     "                              finding=None,\n",
     WORKFLOW_TEST),

    ("the cause does not travel from the workflow to the end's activity", WORKFLOW,
     # re-pinned 2026-12-11 (ready-before-the-lane): the run's cost travels beside it
     "                              cause=cause, cost_usd=result.total_cost_usd),\n",
     '                              cause="", cost_usd=result.total_cost_usd),\n',
     WORKFLOW_TEST),

    ("the job that ended for refinement forgets the finding it ended with", WORKFLOW,
     "                         refinement_finding=finding, refinement_cause=cause)\n",
     "                         refinement_cause=cause)\n",
     WORKFLOW_TEST),

    ("a park does not say the cause its run declared", WORKFLOW,
     '                        "refinement_cause": str(getattr(result, "refinement_cause", "") '
     'or ""),\n',
     '                        "refinement_cause": "",\n',
     WORKFLOW_TEST),

    # re-pinned 2026-12-11 (ready-before-the-lane): a capability's park routes the same way, so the
    # anchor carries the end's own event id
    ("the end's activity routes the note and not the finding it was handed", ACTIVITIES,
     '            project, inp.issue, cause=inp.cause, reason=inp.note or "", '
     "finding=inp.finding,\n"
     '            tracker=tracker, event_id=inp.event_id or _this_activitys_event("refused"),\n',
     '            project, inp.issue, cause=inp.cause, reason=inp.note or "", finding=None,\n'
     '            tracker=tracker, event_id=inp.event_id or _this_activitys_event("refused"),\n'),

    ("the end's activity routes every end as the card's content", ACTIVITIES,
     '            project, inp.issue, cause=inp.cause, reason=inp.note or "", '
     "finding=inp.finding,\n"
     '            tracker=tracker, event_id=inp.event_id or _this_activitys_event("refused"),\n',
     '            project, inp.issue, cause="", reason=inp.note or "", finding=inp.finding,\n'
     '            tracker=tracker, event_id=inp.event_id or _this_activitys_event("refused"),\n'),

    ("the operators' command ends a park whose cause is theirs to repair", CATALOG,
     '        if refinement.owner_of(str(parked.get("refinement_cause") or "")) != (\n'
     "                refinement.PRODUCT_OWNER):\n",
     "        if False:\n"),

    ("the operators' command forgets the park's own finding", CATALOG,
     '        finding = refinement.parts_of(parked.get("refinement_finding"))\n',
     "        finding = None\n"),

    # ── 5. every start door asks how the card last ended first ─────────────────────────────────
    ("the pickup asks what a card waits for before how it last ended", ACTIVITIES,
     "    admitted = await not_unchanged_since_it_ended(project, admitted, read, tracker=tracker,\n"
     "                                                  board=board)\n"
     "    admitted = await _not_while_a_prerequisite_is_open(inp.project, open_refs, admitted, "
     "read,\n                                                       tracker=tracker)\n",
     "    admitted = await _not_while_a_prerequisite_is_open(inp.project, open_refs, admitted, "
     "read,\n                                                       tracker=tracker)\n"
     "    admitted = await not_unchanged_since_it_ended(project, admitted, read, tracker=tracker,\n"
     "                                                  board=board)\n"),

    ("the button does not ask how a card that waits last ended", CATALOG,
     "    asked = [ref for ref in open_refs if ref not in already]\n",
     "    asked = [ref for ref in open_refs if ref not in already\n"
     '             and not getattr(cards.get(ref), "depends_on", None)]\n'),

    ("a scan on a full lane says nothing of the cards it turned away", CATALOG,
     "            running=running, turned_away=turned_away,\n        )\n",
     "            running=running, turned_away=[],\n        )\n"),

    # ── 6. "unchanged" counts the requirement the next run would be handed ─────────────────────
    ("a card whose requirement was revised is still unchanged", ENDINGS,
     "    if requirement and any(e.requirement and e.requirement != requirement for e in "
     "endings):\n        return None\n",
     "    if False:\n        return None\n"),

    ("a requirement that cannot be read just now is a change", ENDINGS,
     "    if requirement and any(e.requirement and e.requirement != requirement for e in "
     "endings):\n",
     "    if any(e.requirement and e.requirement != requirement for e in endings):\n"),

    ("an ending recorded with no requirement is a change", ENDINGS,
     "    if requirement and any(e.requirement and e.requirement != requirement for e in "
     "endings):\n",
     "    if requirement and any(e.requirement != requirement for e in endings):\n"),

    ("an ending is stamped without the requirement its card executed", ENDINGS,
     "        the_digest = digest(ticket)\n        requirement = requirement_now(project, ticket)\n"
     "    except Exception as exc:  # noqa: BLE001 — see the docstring",
     "        the_digest = digest(ticket)\n"
     "    except Exception as exc:  # noqa: BLE001 — see the docstring"),

    ("the door reads the context repository for every held card", ENDINGS,
     "    requirement = (requirement_now(project, ticket) if any(e.requirement for e in endings)\n"
     '                   else "")\n',
     "    requirement = requirement_now(project, ticket)\n"),

    # re-pinned 2026-12-11 (K5): the requirement is read at the pin, apart from the tree lent
    ("the requirement is digested at the head whatever the card pins", MATERIAL,
     "    commit, _at_the_pin = _requirement_commit(served, _pinned_here(source, docs))\n"
     "    if not commit:\n        return \"\"\n",
     "    commit, _at_the_pin = _requirement_commit(served, \"\")\n"
     "    if not commit:\n        return \"\"\n"),

    ("a card that cites no requirement is digested all the same", MATERIAL,
     "    if not docs or source is None:\n        return \"\"\n    name, card =",
     "    if not docs:\n        return \"\"\n    name, card ="),

    ("a requirement that is not there is digested as an empty one", MATERIAL,
     "    if text is None:\n        log.info(\"BEEVERFORGE_PRODUCT_REQUIREMENT_ABSENT project=%s card=%s — the "
     "requirement it \"\n                 \"executes is not in the context repository at %s\", name, card, "
     "commit[:12])\n        return \"\"\n",
     "    if text is None:\n        text = \"\"\n"),

    # ── 7. the builder's reach is the tree the run is lent, and the harness may open it ────────
    # re-pinned 2026-12-11 (K5): the run is lent the head, and so is what the start check asks
    ("the commit a start check asks is not the one the run is lent", MATERIAL,
     "    return _tree_to_lend(served)\n",
     "    return _requirement_commit(served, _pinned_here(card_source(getattr(ticket, \"raw\", "
     "\"\") or \"\"), docs))[0]\n"),

    # re-pinned 2026-12-11 (K5): every card is answered from the head's one listing
    ("every card asked is another read of the context repository", MATERIAL,
     "    def of(ticket) -> Callable[[str], bool]:\n        # THE TREE THE RUN IS LENT",
     "    def of(ticket) -> Callable[[str], bool]:\n        _served(project, cache)\n"
     "        # THE TREE THE RUN IS LENT"),

    ("the harness is not allowed to read outside its working directory", CLAUDE,
     '            cmd += ["--allowedTools", shlex.quote(",".join(tools))]\n',
     '            cmd += ["--allowedTools", shlex.quote(",".join(\n'
     '                t for t in tools if t not in ("Read", "Grep", "Glob")))]\n',
     HARNESS),

    ("the lent folder is made a directory the harness loads from", CLAUDE,
     '            "--permission-mode", "acceptEdits",\n            # THE TEXT AS IT IS WRITTEN',
     '            "--permission-mode", "acceptEdits", "--add-dir", "/opt/beeverforge-product",\n'
     "            # THE TEXT AS IT IS WRITTEN",
     HARNESS),

    # RETIRED WITH THE CODE IT CUT: "a material question that reached nobody is put to the
    # product owner again" cut the line of the job's own pre-flight that decided whether the
    # refusal asked a second time (`put = asked.outcome != _asks.NOBODY`). Before the lane the
    # rehearsal finds the material and the refusal's one routing is what asks: there is no second
    # ask to cut. The behaviour is still pinned, on the door's flow, by
    # `test_a_material_question_that_reached_nobody_is_not_put_to_the_product_owner_again`.

    ("the operators' command records every park as a card-content one", CATALOG,
     "            endings.route, found, issue, cause=str(parked.get(\"refinement_cause\") or \"\"),\n",
     "            endings.route, found, issue, cause=refinement.CARD_CONTENT,\n"),

    ("a park about the run is labelled a refinement on the card's record", HANDED_BACK,
     "            facts[\"job_state\"] = JobState.ON_HOLD.value\n",
     "            pass\n"),

    ("a box that cannot lend is told to resume", MACHINE,
     "                  if cause == refinement.PLATFORM_CAPABILITY else\n",
     "                  if False else\n"),
]
