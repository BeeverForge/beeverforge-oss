"""Prove the legacy temporal action's success and refusal descriptions are checked."""

TEST = "tests/test_the_action_layer.py"
APP = "beeverforge/api/app.py"

MUTATIONS = [
    (
        "the success body is not described",
        APP,
        "    response_model=TemporalActResult,\n",
        "",
        TEST + "::test_the_legacy_act_route_describes_its_actual_success_body",
    ),
    (
        "the mapped refusal statuses are not described",
        APP,
        "            {400, *(_STATUS[code] for code in actions.CODES if code != actions.OK)})\n",
        "            {400})\n",
        TEST + "::test_the_legacy_act_route_describes_a_real_refusal",
    ),
    (
        "a future success field is silently removed",
        APP,
        '    model_config = ConfigDict(extra="allow")\n\n    ok: Literal[True]\n    action:',
        '    model_config = ConfigDict(extra="ignore")\n\n    ok: Literal[True]\n    action:',
        TEST + "::test_the_legacy_act_route_describes_its_actual_success_body",
    ),
    (
        "an unknown action is not refused before it reaches the catalogue",
        APP,
        "        raise HTTPException(status_code=400, "
        "detail=\"action must be 'resume' or 'skip'\")\n",
        "        pass\n",
        TEST + "::test_the_legacy_act_route_refuses_an_unknown_action_in_its_described_shape",
    ),
]
