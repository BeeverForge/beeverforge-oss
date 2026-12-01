"""#482: a parked card reaches the product page, its read-only board and its role, and a product
admin can act on it — every new check turns its guard red.

`tests/test_a_parked_card_reaches_the_product_page.py` holds the parked read, the Pending tab,
"what is waiting on me", the card view's comments and acts, the row `product_resume_parked`, the
panel's read-only drawer and parked block, and the role's board section. The read-only click itself
is held by `tests/test_the_address_decides_the_surface.py`. One cut per check, each aimed at the
test node that holds it, so a softened check makes exactly its own cut survive:

  - P1-P3. The parked read: the state filter, the live filter, and the recommendation read from the
    tech-lead's triage.
  - A1-A2. The Pending tab lists a parked card; "what is waiting on me" carries its row.
  - C1. The card view's comments put the triage first.
  - B1-B3. The read-only board opens a card in place; its drawer draws the parked line; the
    Pending item opens the side pane where it is a closed drawer.
  - R1-R6. `resume_parked`: who may, a card that is not parked, a decision park, a card a person
    wrote narrowed, nothing given, an instruction too long, the instruction written on the card
    with its headings flattened, the resume sent, and the product page's block drawn only where
    offered.
  - O1-O4. The role's board section: the parked mark, the line when it could not be read, and the
    module handing the role its parked cards; the terminal's `product pending` under a parked
    card.
"""

TEST = "tests/test_a_parked_card_reaches_the_product_page.py"


def _node(name: str) -> str:
    return f"{TEST}::{name}"


PARKED = "beeverforge/product/parked.py"
CATALOG = "beeverforge/actions/catalog.py"
MODULE = "beeverforge/product/module.py"
ROLE = "beeverforge/product/role.py"
PANEL = "beeverforge/api/panel.html"
CLI = "beeverforge/cli.py"

LIVE_ONLY = _node("test_only_a_live_on_hold_job_of_this_project_is_parked")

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
     _node("test_product_pending_lists_a_parked_card_with_the_recommendation")),

    # ── C: the card view's comments ───────────────────────────────────────────────────────────
    ("C1 the card view's comments no longer put the triage first", PARKED,
     '    triage = next((c for c in newest if _is_triage(c["body"])), None)\n',
     '    triage = None\n',
     _node("test_the_card_view_carries_its_comments_the_triage_first")),

    # ── B: the panel ──────────────────────────────────────────────────────────────────────────
    ("B1 the read-only board sends a clicked card to the product page again", PANEL,
     '      const open=()=>boardReadCard(k.dataset.ref);\n',
     '      const open=()=>{location.href=`/p/${encodeURIComponent(_bd.project)}/card/'
     '${encodeURIComponent(k.dataset.ref)}`};\n',
     "tests/test_the_address_decides_the_surface.py::"
     "test_a_card_on_the_read_only_board_opens_in_place_not_on_the_product_page"),
    ("B2 the read-only drawer drops the parked line and its recommendation", PANEL,
     '  const parked=c.parked&&c.parked.line?',
     '  const parked=false?',
     _node("test_the_read_only_drawer_shows_the_triage_first_and_no_controls")),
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
     _node("test_the_roles_board_names_a_parked_card_as_parked_with_the_recommendation")),
    ("O2 the role's board section says nothing when the parked cards could not be read", ROLE,
     '        return [_PARKED_UNREAD] if self.parked is None else []\n',
     '        return []\n',
     _node("test_the_roles_board_says_when_parked_could_not_be_read")),
    ("O3 the module builds the role without the parked cards", MODULE,
     '        role.parked = _parked_for_the_role(self.project)\n',
     '',
     _node("test_the_module_hands_the_role_its_parked_cards")),
    ("O4 `beeverforge product pending` prints an empty token under a parked card", CLI,
     '    under = row.get("token") or row.get("recommendation") or ""\n',
     '    under = row.get("token") or " "\n',
     _node("test_product_pending_in_a_terminal_prints_the_recommendation_not_an_empty_token")),
]
