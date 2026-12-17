"""#482: a parked card reaches the product page, its read-only board and its role, and a product
admin can act on it — every new check turns its guard red.

`tests/test_a_parked_card_reaches_the_product_page.py` holds the parked read, the Pending tab,
"what is waiting on me", the card view's line and acts, the row `product_resume_parked`, the
panel's read-only drawer and parked block, and the role's board section. The read-only click itself
is held by `tests/test_the_address_decides_the_surface.py`. One cut per check, each aimed at the
test node that holds it, so a softened check makes exactly its own cut survive:

  - P1-P3. The parked read: the state filter, the live filter, and the recommendation read from the
    tech-lead's triage.
  - A1-A3. The Pending tab lists a parked card, saying what the stop means; "what is waiting on
    me" carries its row.
  - D1-D8. ADR-0052 D10, as the maintainer decided on 2026-12-01: the triage is read only when the
    diagnosis is asked for; the card view tells a product admin what is needed from them, and the
    comments it carries (people's, C1-C9) never include the triage; the role's board names the
    recommendation to an engineer in a private conversation alone — the register, the module's
    reading of it, and the read it asks for.
  - B1-B3. The read-only board opens a card in place; its drawer draws the parked line; the
    Pending item opens the side pane where it is a closed drawer.
  - R1-R6. `resume_parked`: who may, a card that is not parked, a decision park, a card a person
    wrote narrowed, nothing given, an instruction too long, the instruction written on the card
    with its headings flattened, the resume sent, and the product page's block drawn only where
    offered.
  - O1-O4. The role's board section: the parked mark, the line when it could not be read, and the
    module handing the role its parked cards; the terminal's `product pending` under a parked
    card.
  - V1-V9. The maintainers' review of PR #837: the role reads a parked card with the briefing on
    (the default mode), or that it could not be read; the card view and the read-only drawer say
    what the viewer may do and link to the card on the product page; the parked read is tied to the
    engine's own job rows; one turn reads the engine and each thread once; a park sent back to work
    is no step of the requester's loop; `product pending` prints a parked card's ref once.
  - V10-V11. The review's polish: the parked read lists the running jobs alone, so a card parked
    behind a page of newer closed jobs stays parked, and a read that reached its limit says so.
  - S1-S13. The second round of the review of PR #837, scoped by the maintainer's comment on #482:
    the product side shows a card's latest comments by people again, the triage and every
    diagnosis marker left out (S1-S5); the role tells how a decision park is answered (S6-S8); the
    parked read and the briefing read the same parked states (S9); "needs you" / "waiting on you"
    are said to a product admin alone (S10-S13, retired by N1).
  - N1, W1-W2, C1-C9, U1-U4, O5. The final change pass on PR #837, from the maintainer's
    decisions on #482: a parked card is in a product admin's Pending alone (N1), and on the card
    a person who cannot act on it reads that it waits on a product admin, unless it asks a
    question of its own (W1-W2); the card's comments are people's — every comment the platform
    wrote is left out, by its identity or its marks, and a person's comment that mentions a
    diagnosis is not one (C1-C9); an engine that could not be read is said in Pending and in "what
    is waiting on me", never "nothing parked" (U1-U4); the role offers narrowing only where a card
    may be narrowed (O5).
  - W3-W4, C10-C12. The polish of that pass: a non-admin's card names whom it waits on once, its
    line, while a decision park keeps the note that says who may (W3-W4); the door's notes are
    known by their catalogued forms, so a person's comment that opens with emphasis is shown
    (C10-C12).
"""

TEST = "tests/test_a_parked_card_reaches_the_product_page.py"


def _node(name: str) -> str:
    return f"{TEST}::{name}"


PARKED = "beeverforge/product/parked.py"
CATALOG = "beeverforge/actions/catalog.py"
MODULE = "beeverforge/product/module.py"
ROLE = "beeverforge/product/role.py"
PANEL = "beeverforge/api/panel.html"
AGENDA = "beeverforge/product/agenda.py"
CLI = "beeverforge/cli.py"
VOICE = "beeverforge/product/voice.py"
BOARD = "beeverforge/product/board.py"
VIEW = "beeverforge/runtime/temporal/view.py"
READING = "beeverforge/lifecycle/reading.py"

LIVE_ONLY = _node("test_only_a_live_on_hold_job_of_this_project_is_parked")
ADMIN_OR_CLIENT = _node("test_a_parked_card_read_as_a_client_or_admin_never_carries_the_triage")
DECISION_ROLE = _node("test_the_role_tells_how_a_decision_park_is_answered")
ADMIN_ALONE = _node("test_a_parked_card_waits_in_the_pending_of_a_product_admin_alone")
PLATFORM_WROTE = _node(
    "test_a_comment_the_platform_wrote_is_left_out_by_its_identity_or_its_marker")
NOT_A_DIAGNOSIS = _node("test_a_persons_comment_that_mentions_a_diagnosis_is_not_a_diagnosis")
UNREAD = _node("test_pending_says_the_parked_cards_could_not_be_read_never_nothing_parked")
EMPHASIS = _node("test_a_persons_comment_that_opens_with_emphasis_is_a_persons")
ENGINEER_IN_PRIVATE = _node(
    "test_an_engineer_in_a_private_conversation_gets_the_diagnosis_and_nobody_else")

MUTATIONS = [
    # ── P: which cards are parked ─────────────────────────────────────────────────────────────
    # re-pinned 2026-12-15: the parked read asks the one definition of a held job
    ("P1 the parked read keeps a job whatever its state, not only a parked one", PARKED,
     '        if row.get("project") != project or held_at(row) not in ANSWERED_BY_A_RESUME:\n',
     '        if row.get("project") != project:\n',
     LIVE_ONLY),
    ("P2 the parked read keeps a closed run that ended on hold", PARKED,
     '        if row.get("status") != LIVE:\n            continue\n',
     '        if False:\n            continue\n',
     LIVE_ONLY),
    ("P3 the recommendation is not read from the triage's Recommendation paragraph", PARKED,
     '    found = _RECOMMENDATION.search(body or "")\n',
     '    found = None\n',
     _node("test_the_recommendation_is_read_from_the_triage")),

    # ── A: the Pending tab, and "what is waiting on me" ───────────────────────────────────────
    ("A1 the agenda leaves the parked cards out", CATALOG,
     '    found += agenda.from_the_parked(stopped, viewer, language=language)\n',
     '    found += []\n',
     _node("test_a_parked_card_is_an_item_of_the_pending_tab_that_opens_it")),
    ("A2 product_pending leaves the parked cards out", CATALOG,
     '    stopped = await asyncio.to_thread(_parked_rows, proj, by)\n',
     '    stopped = []\n',
     _node("test_product_pending_lists_a_parked_card_with_what_the_stop_means")),
    ("A3 the Pending item shows the tech-lead's recommendation instead of what the stop means",
     AGENDA,
     '                        what=parked_said("means", ref=found.ref, language=language)'
     '[:_WHAT_CHARS],\n',
     '                        what=found.recommendation,\n',
     _node("test_a_parked_card_is_an_item_of_the_pending_tab_that_opens_it")),

    # ── D: the raw diagnosis is an engineer's, in private (ADR-0052 D10) ──────────────────────
    ("D1 the parked read reads the card's triage when nobody asked for the diagnosis", PARKED,
     '    return parked_of(rows, name, _thread_reader(project, tracker) if diagnosed else None)\n',
     '    return parked_of(rows, name, _thread_reader(project, tracker))\n',
     _node("test_the_triage_is_read_only_when_the_diagnosis_is_asked_for")),
    # D2 RETIRED (the final change pass on PR #837): the triage is one of the comments the
    # platform wrote, left out by its identity (C1-C3) or its shape (C4) — those rows hold it.
    ("D3 the card view tells a product admin nothing of what is needed from them", CATALOG,
     '    if view.get("offered"):\n',
     '    if False:\n',
     ADMIN_OR_CLIENT),
    # D4 RETIRED (the maintainer's scope on #482): the read-only drawer draws the people's
    # comments the server sends, which leave the triage out — S3 holds that it draws them.
    ("D5 the role's board names the recommendation in every register", ROLE,
     '        if self.parked_register != ENGINEER_REGISTER:\n',
     '        if False:\n',
     _node("test_the_roles_board_names_a_parked_card_as_parked_in_the_turns_register")),
    ("D6 an engineer in a room reads the diagnosis too", PARKED,
     '    if raw_for(person, private=private):\n',
     '    if raw_for(person, private=True):\n',
     ENGINEER_IN_PRIVATE),
    ("D7 the module never tells the role the turn's register", MODULE,
     '        self._parked_register = register_of(speaker, private=private)\n',
     '        self._parked_register = ""\n',
     ENGINEER_IN_PRIVATE),
    ("D8 the role's read never asks for the diagnosis, even an engineer's in private", MODULE,
     '    diagnosed = role.parked_register == ENGINEER\n',
     '    diagnosed = False\n',
     ENGINEER_IN_PRIVATE),

    # ── B: the panel ──────────────────────────────────────────────────────────────────────────
    ("B1 the read-only board sends a clicked card to the product page again", PANEL,
     '      const open=()=>boardReadCard(k.dataset.ref);\n',
     '      const open=()=>{location.href=`/p/${encodeURIComponent(_bd.project)}/card/'
     '${encodeURIComponent(k.dataset.ref)}`};\n',
     "tests/test_the_address_decides_the_surface.py::"
     "test_a_card_on_the_read_only_board_opens_in_place_not_on_the_product_page"),
    ("B2 the read-only drawer drops the parked line, what the stop means", PANEL,
     '  const parked=c.parked&&c.parked.line?',
     '  const parked=false?',
     _node("test_the_read_only_drawer_shows_what_the_stop_means_and_no_controls")),
    ("B3 the Pending item no longer opens the side pane on a narrow screen", PANEL,
     '  if(typeof window!=="undefined"&&window.innerWidth<=1180)pvToggle("sideopen",true);\n',
     '',
     _node("test_the_pending_item_opens_the_side_pane_where_it_is_a_closed_drawer")),

    # ── R: a product admin acts on a parked card ──────────────────────────────────────────────
    ("R1 resume_parked asks nobody who may", MODULE,
     '        if not self.may_resume_parked(actor, vouched=vouched):\n'
     '            return WriteResult(',
     '        if False:\n'
     '            return WriteResult(',
     _node("test_a_non_admin_is_told_who_may_resume_a_parked_card")),
    ("R2 resume_parked writes on a card that is not parked", MODULE,
     '        if number not in found:\n',
     '        if False:\n',
     _node("test_a_card_that_is_not_parked_is_refused")),
    ("R3 resume_parked sends a bare resume to a park that asks a question", MODULE,
     '        if found[number].asks:\n',
     '        if False:\n',
     _node("test_a_decision_park_is_refused_naming_its_options")),
    ("R3b resume_parked narrows a card a person wrote", MODULE,
     '        if bar and not may_narrow(body):\n',
     '        if False:\n',
     _node("test_a_card_a_person_wrote_is_not_narrowed_from_here")),
    ("R3c resume_parked resumes with nothing given", MODULE,
     '        if not said and not bar:\n',
     '        if False:\n',
     _node("test_an_empty_answer_is_refused")),
    ("R3d resume_parked takes an instruction of any length", MODULE,
     '        if len(said) > limit:\n',
     '        if False:\n',
     _node("test_an_instruction_longer_than_the_limit_is_refused")),
    ("R4 the instruction never reaches the card", MODULE,
     '        after = _with_the_bar(body, bar)[0] if bar else body\n'
     '        after = _with_the_instruction(after, said) if said else after\n',
     '        after = _with_the_bar(body, bar)[0] if bar else body\n',
     _node("test_a_product_admin_sends_a_parked_card_back_with_an_instruction")),
    ("R4b a heading inside the instruction opens a section of its own", MODULE,
     '    said = "\\n".join(re.sub(r"^\\s*#+\\s*", "", line) '
     'for line in (text or "").strip().splitlines())\n',
     '    said = (text or "").strip()\n',
     _node("test_a_heading_in_the_instruction_opens_no_section_of_its_own")),
    ("R5 the job is never resumed", MODULE,
     '        why = parked.resume(self.project, number, by=actor)\n',
     '        why = ""\n',
     _node("test_a_product_admin_sends_a_parked_card_back_with_an_instruction")),
    ("R6 the product page draws the parked acts for a person the server did not offer them", PANEL,
     '  if(!p.offered)return line+',
     '  if(false)return line+',
     _node("test_the_product_cards_parked_block_posts_product_resume_parked")),

    # ── O: the role ───────────────────────────────────────────────────────────────────────────
    ("O1 the role's board section stops marking a parked card", ROLE,
     '        mark = _PARKED_MARK.format(said) if said else _PARKED_PENDING\n',
     '        mark = ""\n',
     _node("test_the_roles_board_names_a_parked_card_as_parked_in_the_turns_register")),
    ("O2 the role's board section says nothing when the parked cards could not be read", ROLE,
     '        return [_PARKED_UNREAD] if self.parked is None else []\n',
     '        return []\n',
     _node("test_the_roles_board_says_when_parked_could_not_be_read")),
    ("O3 the module builds the role without the parked cards", MODULE,
     '    role.parked = read[diagnosed]\n',
     '',
     _node("test_the_module_hands_the_role_its_parked_cards")),
    ("O4 `beeverforge product pending` prints an empty token under a parked card", CLI,
     '    under = row.get("token") or row.get("means") or ""\n',
     '    under = row.get("token") or " "\n',
     _node("test_product_pending_in_a_terminal_prints_what_the_stop_means_not_an_empty_token")),

    # ── V: the maintainers' review of PR #837 ─────────────────────────────────────────────────
    ("V1 with the briefing on, the role's prompt drops the parked cards", ROLE,
     '            briefing += self._parked_briefed()\n',
     '            pass\n',
     _node("test_with_the_briefing_on_the_role_reads_a_parked_card_as_parked")),
    ("V2 with the briefing on, the role is not told the parked cards could not be read", ROLE,
     '            return ["", *self._parked_unread()] if self.parked is None else []\n',
     '            return []\n',
     _node("test_with_the_briefing_on_the_role_says_when_parked_could_not_be_read")),
    ("V3 the card view tells a product admin nothing of where they act on a parked card", MODULE,
     '                "may": parked_said("may_here", ref=number, language=lang),\n',
     '',
     _node("test_the_card_view_says_what_each_viewer_may_do_about_a_parked_card")),
    ("V4 the read-only drawer drops what the viewer may do", PANEL,
     '  return `${p.may?`<p data-parked-may>',
     '  return `${false?`<p data-parked-may>',
     _node("test_the_read_only_drawer_says_what_the_viewer_may_do_and_links_to_the_card")),
    ("V5 the read-only drawer links nowhere", PANEL,
     '<a data-parked-open href="${href}">',
     '<a data-parked-open href="#">',
     _node("test_the_read_only_drawer_says_what_the_viewer_may_do_and_links_to_the_card")),
    ("V6 the engine's job row renames the card's field the parked read reads", VIEW,
     '        "issue": issue,\n',
     '        "card": issue,\n',
     _node("test_the_parked_read_reads_the_engines_own_job_rows")),
    ("V7 every build of the role in one turn reads the engine and the threads again", MODULE,
     '    if diagnosed not in read:\n',
     '    if True:\n',
     _node("test_one_turn_reads_each_parked_cards_thread_once_and_the_lists_read_none")),
    ("V8 a park sent back to work reads as the requester's \"adjusting\"", READING,
     '    if event == "resumed" and facts.get("gate") == "park":\n',
     '    if False:\n',
     _node("test_a_parks_resume_goes_through_the_doors_rows_and_is_no_step_of_the_requesters_loop")),
    ("V9 `beeverforge product pending` prints a parked card's ref twice", CLI,
     '    if ref and text.startswith(ref) and text[len(ref):len(ref) + 1] in (" ", ":"):\n',
     '    if False:\n',
     _node("test_product_pending_in_a_terminal_prints_the_cards_ref_once")),
    # ── V10-V11: the review's polish — a park behind a page of newer closed jobs ──────────────
    ("V10 the parked read lists the newest jobs, running or not", PARKED,
     "        return await tv.list_jobs(await client(), namespace(), limit=RUNNING_LIMIT,\n"
     "                                  query=RUNNING_ONLY)\n",
     "        return await tv.list_jobs(await client(), namespace())\n",
     _node("test_a_card_parked_behind_many_newer_closed_jobs_is_still_parked")),
    ("V11 a parked read that reached its limit says nothing", PARKED,
     "    if len(rows) >= RUNNING_LIMIT:\n",
     "    if False:\n",
     _node("test_a_parked_read_that_reached_its_limit_says_the_list_was_cut")),

    # ── S: the second round of the review of PR #837, the maintainer's scope on #482 ──────────
    ("S1 the card view carries no comments by people", CATALOG,
     '                          "comments": _people_comments(tracker, wanted, thread=(\n'
     '                              kept.setdefault("thread", _the_thread(tracker, wanted)))),\n',
     '',
     ADMIN_OR_CLIENT),
    ("S2 a comment the tech-lead signs is shown, with the marker in its author", BOARD,
     '    if any(m in who for m in _DIAGNOSIS_MARKERS):\n',
     '    if False:\n',
     _node("test_a_comment_whose_author_carries_a_diagnosis_marker_is_left_out")),
    ("S3 the read-only drawer drops the people's comments", PANEL,
     '</div></div></div>${cardPeopleSaid(c)}</div>`;\n',
     '</div></div></div></div>`;\n',
     _node("test_the_read_only_drawer_shows_what_the_stop_means_and_no_controls")),
    ("S4 the product page's card drops the people's comments", PANEL,
     '      ${c.comments!==undefined?cardPeopleSaid(c):""}\n',
     '',
     _node("test_the_product_card_shows_its_latest_comments_by_people")),
    ("S5 the card view carries a card's whole thread, not its latest comments", BOARD,
     # re-pinned 2026-12-12: the person's instruction the platform wrote is read as theirs
     '    return kept[-limit:] if limit > 0 else []\n',
     '    return kept if limit > 0 else []\n',
     _node("test_a_comment_whose_author_carries_a_diagnosis_marker_is_left_out")),
    ("S6 the module drops the park's asks from the role's map", MODULE,
     '    return None if found is None else dict(found)\n',
     '    return None if found is None else {ref: p.recommendation for ref, p in found.items()}\n',
     DECISION_ROLE + "[admin]"),
    ("S7 the role tells a product admin to send a decision park back with an instruction", ROLE,
     '            if asks:\n                return _PARKED_DECISION_ADMIN.format(asks)\n',
     '            if False:\n                return _PARKED_DECISION_ADMIN.format(asks)\n',
     DECISION_ROLE + "[admin]"),
    ("S8 the role tells an engineer nothing of a decision park's options", ROLE,
     '        return mark + (_PARKED_DECISION.format(asks) if asks else "")\n',
     '        return mark\n',
     DECISION_ROLE + "[engineer]"),
    # re-pinned 2026-12-15: the briefing's parked states are read through `held_at`
    ("S9 the parked read keeps on_hold alone, not the briefing's other parked state",
     "beeverforge/product/briefing.py",
     '    if not (waits_on_a_person(row) or str(row.get("state") or "") in (*PARKED, '
     '*AT_A_GATE)):\n',
     '    if not (waits_on_a_person(row) or str(row.get("state") or "") in ("on_hold", '
     '*AT_A_GATE)):\n',
     _node("test_a_card_parked_for_refinement_in_the_briefing_is_parked_on_the_product_page")),
    # S10-S13 RETIRED (the final change pass on PR #837): the maintainer decided a parked card is
    # in a product admin's Pending alone, so nobody else is told anything there — N1 holds it.

    # ── the final change pass on PR #837, the maintainer's decisions on #482 ──────────────────
    ("N1 a parked card is in Pending and \"what is waiting on me\" of a person who cannot act on "
     "it", CATALOG,
     '    return parked.read(proj) if _answers_parks(proj, by) else {}\n',
     '    return parked.read(proj)\n',
     ADMIN_ALONE),
    ("W1 a person who cannot act on a parked card is not told on it whom it waits on", CATALOG,
     '    if not admin and not asks:\n',
     '    if False:\n',
     _node("test_a_non_admin_reads_on_the_card_why_it_stopped_and_that_it_waits_on_a_product_admin")),
    ("W2 a decision park sends a client to a product admin", CATALOG,
     '    if not admin and not asks:\n',
     '    if not admin:\n',
     _node("test_a_decision_park_read_by_a_non_admin_does_not_say_it_waits_on_a_product_admin")),
    ("C1 an app's `[bot]` comment is shown as a person's", BOARD,
     '    if who.endswith("[bot]") or who in _platform_authors():\n',
     '    if who in _platform_authors():\n',
     PLATFORM_WROTE),
    ("C2 the platform's own posting identities are shown as people", BOARD,
     '    if who.endswith("[bot]") or who in _platform_authors():\n',
     '    if who.endswith("[bot]"):\n',
     PLATFORM_WROTE),
    ("C3 the bot login the deployment names is not the platform's", BOARD,
     '    return {a.strip().lower() for a in (BOT_AUTHOR, bot_identity().login or "") '
     'if a.strip()}\n',
     '    return {a.strip().lower() for a in (BOT_AUTHOR,) if a.strip()}\n',
     PLATFORM_WROTE),
    ("C4 the tech-lead's triage, under a person's token, is shown", BOARD,
     '    return (is_diagnosis(first) or bool(_platform_opening().match(first))\n',
     '    return (False or bool(_platform_opening().match(first))\n',
     PLATFORM_WROTE),
    ("C5 the door's note and the gather's question are shown", BOARD,
     '    return (is_diagnosis(first) or bool(_platform_opening().match(first))\n',
     '    return (is_diagnosis(first) or False\n',
     PLATFORM_WROTE),
    ("C6 the job's hold comment, with its raw reason, is shown", BOARD,
     '            or bool(_hold_frame().match(first)))\n',
     '            or False)\n',
     PLATFORM_WROTE),
    ("C6b the product role's signed note is shown", BOARD,
     '            or bool(_signature_opening().match(first))\n',
     '            or False\n',
     PLATFORM_WROTE),
    ("C7 a comment nobody is known to have written is shown as a person's", BOARD,
     # re-pinned 2026-12-12: the comments are read one by one, the person's instruction kept
     "        elif not author.strip() or by_the_platform(author, body):\n",
     "        elif by_the_platform(author, body):\n",
     PLATFORM_WROTE),
    ("C8 a person's comment that mentions a diagnosis is read as the tech-lead's", BOARD,
     '    return first.startswith("#") and any(m in first.lower() for m in _DIAGNOSIS_MARKERS)\n',
     '    return any(m in (body or "").lower() for m in _DIAGNOSIS_MARKERS)\n',
     NOT_A_DIAGNOSIS),
    ("C9 a legacy-marked diagnosis is not read as one", BOARD,
     '    if first.startswith(_DIAGNOSIS_MARKERS[0]):\n',
     '    if False:\n',
     NOT_A_DIAGNOSIS),
    ("U1 \"what is waiting on me\" says nothing when the parked cards could not be read", CATALOG,
     '    unread = parked_unread(language) if stopped is None else ""\n',
     '    unread = ""\n',
     UNREAD),
    ("U2 the Pending tab says nothing when the parked cards could not be read", CATALOG,
     '    unread = _parked_unread(stopped, language=language)\n',
     '    unread = ""\n',
     UNREAD),
    ("U3 the Pending tab says \"nothing is waiting\" beside the parked cards it could not read",
     CATALOG,
     '    if unread and not found:\n        return unread\n',
     '',
     UNREAD),
    ("U4 the page's Pending tab says \"nothing is waiting\" when the parked cards were not read",
     PANEL,
     '    el.innerHTML=unread||`',
     '    el.innerHTML=`',
     _node("test_the_pending_tab_says_the_parked_cards_could_not_be_read")),
    ("O5 the role offers a product admin to narrow a card a person wrote", ROLE,
     '            return _PARKED_ADMIN if self._may_narrow(ref) else _PARKED_ADMIN_INSTRUCTION\n',
     '            return _PARKED_ADMIN\n',
     _node("test_the_role_offers_a_product_admin_narrowing_only_where_it_is_allowed")),

    # ── the polish of the final change pass on PR #837 ────────────────────────────────────────
    ("W3 a non-admin's card names whom it waits on twice, with the `not_yours` note", CATALOG,
     '    if not admin and not found.asks:\n',
     '    if False:\n',
     _node("test_a_non_admin_reads_whom_a_parked_card_waits_on_once")),
    ("W4 a decision park loses the note that says who may", CATALOG,
     '    if not admin and not found.asks:\n',
     '    if not admin:\n',
     _node("test_a_decision_park_keeps_its_note_for_a_non_admin")),
    ("C10 any italic opening is read as the door's note", BOARD,
     '    return re.compile("^(?:" + "|".join(forms) + ")")\n',
     '    return re.compile(r"^(?:_[^_\\n]+_|\\[beeverforge:[a-z-]+\\])")\n',
     EMPHASIS),
    ("C11 a catalogued note's placeholder is matched as its literal name", BOARD,
     '    return r"[^\\n]+?".join(re.escape(part) for part in _PLACEHOLDER.split(form))\n',
     '    return re.escape(form)\n',
     EMPHASIS),
    ("C12 a door note's italic sentence ends inside its `{by_who}` placeholder", BOARD,
     '_ITALIC_OPENING = re.compile(r"_(?:\\{[a-z_]+\\}|[^_{])+_")\n',
     '_ITALIC_OPENING = re.compile(r"_[^_]+_")\n',
     EMPHASIS),

    ("an unread engine with nothing staged opens with 'nothing waiting'", "beeverforge/actions/catalog.py",
     "    if unread and not staged:\n",
     "    if False:\n",
     "tests/test_a_parked_card_reaches_the_product_page.py::"
     "test_pending_says_the_parked_cards_could_not_be_read_never_nothing_parked"),
]
