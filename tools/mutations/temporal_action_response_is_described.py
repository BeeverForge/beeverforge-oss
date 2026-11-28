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
        "        for status in (400, 403, 404, 409, 500, 501, 503)\n",
        "        for status in (400, 403, 404, 500, 501, 503)\n",
        TEST + "::test_the_legacy_act_route_describes_a_real_refusal",
    ),
]
