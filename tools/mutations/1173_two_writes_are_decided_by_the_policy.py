"""#1173 — the answer route and an upload are decided by the policy, audited, and refused in its words."""

TEST = "tests/test_two_writes_are_decided_by_the_policy.py"
APP = "beeverforge/api/app.py"
ACTIONS = "beeverforge/actions/__init__.py"
CONTRACT = "docs/reference/the-front-end-api.md"

MUTATIONS = [
    ("the answer route stops asking the policy", APP,
     '    got = actions.admit(spec, by=actor, project=project, on=on)\n',
     '    got = actions.Admission(True, role=spec.role)\n',
     TEST + "::test_an_allowed_answer_and_a_refused_one_are_both_audited_and_the_refusal_records_nothing"),
    ("the upload route stops asking the policy", APP,
     '    got = actions.admit(actions.CATALOG["product_say"], by=actor, project=proj.name,\n'
     '                        project_grants=proj, on={"conversation": key})\n',
     '    got = actions.Admission(True, role="requester")\n',
     TEST + "::test_an_allowed_upload_is_kept_and_a_refused_one_stores_no_file_and_is_audited"),
    ("the two routes leave no audit line", ACTIONS,
     '    label = str(getattr(by, "label", "") or "")\n'
     '    log.info("action=%s by=%s%s ok=%s code=%s params=%s", row, by,\n'
     '             f" label={label!r}" if label else "", outcome.ok, outcome.code or "-",\n'
     '             _loggable(row, {"project": project}, outcome))\n',
     '    label = str(getattr(by, "label", "") or "")\n'
     '    _ = (row, by, label, outcome, project, _loggable(row, {"project": project}, outcome))\n',
     TEST + "::test_an_allowed_answer_and_a_refused_one_are_both_audited_and_the_refusal_records_nothing"),
    ("a staged fact is admitted as another row", ACTIONS,
      '    "accept_change": "product_accept_change", "fact": "product_note_fact",',
 '    "accept_change": "product_accept_change", "fact": "product_accept",',
     TEST + "::test_an_allowed_answer_and_a_refused_one_are_both_audited_and_the_refusal_records_nothing"),
    ("an unreadable grant source is refused as a role denial instead of unavailable", ACTIONS,
     '    if decision.unavailable:\n'
     '        return Admission(False, UNAVAILABLE, decision.why, UNAVAILABLE, found.role)\n',
     '    if False and decision.unavailable:\n'
     '        return Admission(False, UNAVAILABLE, decision.why, UNAVAILABLE, found.role)\n',
     TEST + "::test_an_unreadable_grant_source_is_503_unavailable_and_says_so_in_the_line_then_retries"),
    ("a write route is left unnamed in the contract", CONTRACT,
     "| POST | `/api/product/{project}/attachments` | `product_say` |\n", "",
     TEST + "::test_every_write_route_is_named_with_the_row_whose_decision_it_takes"),
]
