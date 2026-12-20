"""#1174 — what a caller may do on one card: the requester, the vouched subject, a conversation."""

TEST = "tests/test_what_a_caller_may_do_on_a_card.py"
APP = "beeverforge/api/app.py"
AUTHZ = "beeverforge/policy/authz.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("a product card ref is no longer digits only", APP,
     '        if (not raw or not raw.isdigit() or len(raw) > actions._ISSUE_MAX):\n',
     '        if False and (not raw or not raw.isdigit() or len(raw) > actions._ISSUE_MAX):\n',
     TEST + "::test_an_unknown_a_malformed_and_an_over_long_card_ref_are_refused_as_the_issue_says"),
    ("a requester card row answers for any card", AUTHZ,
     '            if name in _REQUESTER_CARD_ROWS:\n'
     '                if owner or vouched or mine:\n'
     '                    return Decision(True)\n',
     '            if name in _REQUESTER_CARD_ROWS:\n'
     '                if True:\n'
     '                    return Decision(True)\n',
     TEST + "::test_the_read_and_perform_agree_on_every_per_card_row_for_own_other_and_vouched"),
    ("a room conversation needs only the requester role", AUTHZ,
     '                if is_room(conversation):\n'
     '                    if owner:\n'
     '                        return Decision(True)\n',
     '                if False and is_room(conversation):\n'
     '                    if owner:\n'
     '                        return Decision(True)\n',
     TEST + "::test_a_parameter_dependent_row_answers_for_its_conversation_and_says_per_param"),
    ("the read costs two reads of the card", APP,
     '        found, refusal = await _may_card(proj, ref)\n',
     '        found, refusal = await _may_card(proj, ref)\n'
     '        found, refusal = await _may_card(proj, ref)\n',
     TEST + "::test_a_card_read_costs_one_read_of_that_card"),
    ("the card view's controls stop being filtered by the admission", CATALOG,
     '        if shown["queue"].get("offered") and not _admitted_on_card(\n',
     '        if False and shown["queue"].get("offered") and not _admitted_on_card(\n',
     TEST + "::test_a_control_a_broader_view_offers_is_still_the_admissions_answer"),
    ("the version read stops listing may_card", APP,
     '    return {**health.version(), "reads": ["may", "may_card"]}\n',
     '    return {**health.version(), "reads": ["may"]}\n',
     TEST + "::test_the_version_read_lists_may_card"),
    ("a production row stops saying it needs step-up", APP,
     '        if spec.step_up and got.allowed and _may_step_up_on():\n',
     '        if False and spec.step_up and got.allowed and _may_step_up_on():\n',
     TEST + "::test_step_up_marks_the_production_rows_only_while_it_is_on"),
]
