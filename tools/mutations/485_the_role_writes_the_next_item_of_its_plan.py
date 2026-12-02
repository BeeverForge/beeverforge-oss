"""The role writes the next requirement of the plan it laid out, and does not call an unfinished
plan complete (#485).

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/485_the_role_writes_the_next_item_of_its_plan.py

Rows 1-4 break the durable record: nothing written to disk, a restated plan resetting its items,
a state moving back, and the plan the role laid out never recorded from its marker. Rows 5-11 break
what the role is handed: the next item chosen regardless of its state, the plan never passed to the
module, the module not keeping it or not handing it to the role, the role's context dropping it,
the remaining count and the never-complete line gone. Rows 12-15 break the confirm executors: a
yes on the plan's draft not marking its item written, the agreement and either breakdown not
moving it. Row 16 links a draft to an item already written, row 17 stages a draft without the
item it writes, so the yes that reads it back marks nothing, and row 18 says the plan is done while
items remain. Row 19 leaves a forgotten project's plans behind (`beeverforge project forget`).
"""

TEST = "tests/test_the_role_writes_the_next_item_of_its_plan.py"
T = TEST + "::"

PLANS = "beeverforge/product/plans.py"
ROLE = "beeverforge/product/role.py"
MODULE = "beeverforge/product/module.py"
ENGINE = "beeverforge/product/engine.py"
CONFIRM = "beeverforge/product/confirm.py"
VOICE = "beeverforge/product/voice.py"
FORGET = "beeverforge/product/forget.py"
FORGET_TEST = "tests/test_a_project_is_forgotten_in_one_command.py::"

MUTATIONS = [
    # ── the durable record ──
    ("the plan is never written to disk", PLANS,
     "            replace_atomically(path, json.dumps(\n",
     "            (lambda *_a: None)(path, json.dumps(\n",
     T + "test_a_plan_survives_a_new_process"),

    ("a restated plan resets every item to write", PLANS,
     "                          state=kept[_same(title)].state if _same(title) in kept "
     "else TO_WRITE,\n",
     "                          state=TO_WRITE,\n",
     T + "test_restating_the_plan_keeps_its_states_and_states_only_advance"),

    ("a state moves back", PLANS,
     "    if state not in STATES or STATES.index(state) <= STATES.index(item.state):\n",
     "    if state not in STATES or state == item.state:\n",
     T + "test_restating_the_plan_keeps_its_states_and_states_only_advance"),

    ("the plan the role laid out is never recorded", ENGINE,
     "    _record_the_plan(project, thread, user, answer)\n",
     "",
     T + "test_the_plan_the_role_lays_out_is_recorded_from_its_marker"),

    # ── what the role is handed ──
    ("TODAY'S DEFECT: the next requirement is the plan's first item, whatever its state", PLANS,
     "    return next((i for i in (plan.items if plan else []) if i.state == TO_WRITE), None)\n",
     "    return next(iter(plan.items if plan else []), None)\n",
     T + "test_the_next_requirement_is_the_plans_next_unwritten_item"),

    ("the turn never hands the module the plan", ENGINE,
     "    _hand_the_plan(project, thread, module)\n",
     "",
     T + "test_the_next_requirement_is_the_plans_next_unwritten_item"),

    ("the module never keeps the plan it was handed", MODULE,
     '        self._plan_block = str(block or "")\n',
     '        self._plan_block = ""\n',
     T + "test_the_turn_hands_the_plan_to_the_role_the_module_builds"),

    ("the module never hands the role the plan", MODULE,
     '        role.plan = getattr(self, "_plan_block", "")\n',
     "",
     T + "test_the_turn_hands_the_plan_to_the_role_the_module_builds"),

    ("the role's context leaves the plan out", ROLE,
     '    return ["", plan] if plan else []\n',
     "    return []\n",
     T + "test_the_roles_context_says_how_many_remain_and_never_complete"),

    ("the context says nothing of how many items remain", PLANS,
     '              f"{left} of {total} items still to write.",\n',
     '              "",\n',
     T + "test_the_roles_context_says_how_many_remain_and_never_complete"),

    ("TODAY'S DEFECT: nothing tells the role not to call an unfinished plan complete", PLANS,
     '              "The plan is NOT complete: never say the plan is complete, finished or done '
     'while "\n              "any item is still to write."]\n',
     '              ""]\n',
     T + "test_the_roles_context_says_how_many_remain_and_never_complete"),

    # ── the confirm executors ──
    ("a yes on the plan's draft does not mark its item written", CONFIRM,
     "        plans.mark_written(project, conversation, int(position), int(number))\n",
     "        pass\n",
     T + "test_a_yes_on_the_plans_draft_marks_its_item_written_and_says_what_is_next"),

    ("the agreement does not move the item", CONFIRM,
     '    _requirement_moved(project, entry["number"], AGREED)\n',
     "    pass\n",
     T + "test_agreeing_and_breaking_down_advance_the_item"),

    ("a breakdown asked for does not move the item", CONFIRM,
     "    _requirement_moved(project, number, BROKEN_DOWN)\n"
     "    return breakdown_begun(",
     "    return breakdown_begun(",
     T + "test_agreeing_and_breaking_down_advance_the_item"),

    ("the acceptance's own breakdown does not move the item", CONFIRM,
     "    _requirement_moved(project, number, BROKEN_DOWN)\n"
     "    return head + ",
     "    return head + ",
     T + "test_agreeing_and_breaking_down_advance_the_item"),

    ("a draft is linked to an item already written", ENGINE,
     "    if not open_item:\n",
     "    if False:\n",
     T + "test_offer_draft_links_only_an_item_still_to_write"),

    ("the staged draft forgets the plan item it writes, so its yes marks nothing", ENGINE,
     '                                 "number": _next_number(module), **linked}, lang=lang,\n',
     '                                 "number": _next_number(module)}, lang=lang,\n',
     T + "test_the_yes_on_a_staged_plan_draft_writes_the_item_it_was_staged_for"),

    ("the plan is said to be done while items remain", VOICE,
     "    if remaining > 0:\n"
     "        return _pick(_PLAN_PROGRESS, language)",
     "    if remaining < 0:\n"
     "        return _pick(_PLAN_PROGRESS, language)",
     T + "test_plan_progress_says_done_only_when_nothing_remains"),

    # ── forgetting the project ──
    ("a forgotten project's plans are left behind", FORGET,
     '                                    "plans": plans.forget_project(t.project)})\n',
     '                                    "plans": 0})\n',
     FORGET_TEST + "test_the_plans_the_role_laid_out_go_with_the_intake_and_another_projects_stay"),
]
