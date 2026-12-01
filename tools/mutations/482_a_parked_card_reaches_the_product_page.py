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
    diagnosis is asked for; the card view carries no thread and tells a product admin what is
    needed from them; the read-only drawer draws no thread; the role's board names the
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
VIEW = "beeverforge/runtime/temporal/view.py"
READING = "beeverforge/lifecycle/reading.py"

LIVE_ONLY = _node("test_only_a_live_on_hold_job_of_this_project_is_parked")
ADMIN_OR_CLIENT = _node("test_a_parked_card_read_as_a_client_or_admin_never_carries_the_triage")
ENGINEER_IN_PRIVATE = _node(
    "test_an_engineer_in_a_private_conversation_gets_the_diagnosis_and_nobody_else")

MUTATIONS = [
    # ── P: which cards are parked ─────────────────────────────────────────────────────────────
    ("P1 the parked read keeps a job whatever its state, not only on_hold", PARKED,
     '        if row.get("project") != project or row.get("state") != ON_HOLD:\n',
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
     '',
     _node("test_a_parked_card_is_an_item_of_the_pending_tab_that_opens_it")),
    ("A2 product_pending leaves the parked cards out", CATALOG,
     '    stopped = await asyncio.to_thread(_parked_rows, proj)\n',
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
    ("D2 the product page's card view carries the card's thread again", CATALOG,
     '                          "owed": _owed_line(proj, by, wanted, column=column or "", '
     'board=board),\n',
     '                          "owed": _owed_line(proj, by, wanted, column=column or "", '
     'board=board),\n'
     '                          "comments": [c.body for c in tracker.comments(wanted)],\n',
     ADMIN_OR_CLIENT),
    ("D3 the card view tells a product admin nothing of what is needed from them", CATALOG,
     '    if view.get("offered"):\n',
     '    if False:\n',
     ADMIN_OR_CLIENT),
    ("D4 the read-only drawer draws the card's thread", PANEL,
     '<div class="cm"><div class="md">${esc(c.body||"")||"<i>nothing written</i>"}</div></div>'
     '</div></div>`;\n',
     '<div class="cm"><div class="md">${esc(c.body||"")||"<i>nothing written</i>"}</div></div>'
     '</div>${(c.comments||[]).map(m=>esc(m.body)).join("")}</div>`;\n',
     _node("test_the_read_only_drawer_shows_what_the_stop_means_and_no_controls")),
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
     '        if bar and filed_by_the_product_role(body) not in _WHAT_WAS_ASKED:\n',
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
     '        after = _with_the_instruction(after, said) if said else after\n',
     '',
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
     '        return _PARKED_MARK.format(said) if said else _PARKED_PENDING\n',
     '        return ""\n',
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
     _node("test_one_turn_reads_each_parked_cards_thread_once_and_the_pages_read_none")),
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
]
