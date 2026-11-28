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
        "the conflict refusal is not described",
        APP,
        "        for status in sorted({400, *(_STATUS[code] for code in actions.CODES "
        "if code != actions.OK)})\n",
        "        for status in {400}\n",
        TEST + "::test_the_legacy_act_route_describes_a_real_refusal",
    ),
    (
        "a future success field is silently removed",
        APP,
        '    model_config = ConfigDict(extra="allow")\n',
        '    model_config = ConfigDict(extra="ignore")\n',
        TEST + "::test_the_legacy_act_route_describes_its_actual_success_body",
    ),
]
