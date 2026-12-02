"""Prove the panel's remaining write routes describe the bodies they actually send (#764)."""

TEST = "tests/test_the_action_layer.py"
APP = "beeverforge/api/app.py"

MUTATIONS = [
    (
        "the scan body is not described",
        APP,
        'dependencies=_AUTH, response_model=ScanResult,\n',
        'dependencies=_AUTH,\n',
        TEST + "::test_the_scan_route_describes_its_actual_body",
    ),
    (
        "the production approval body is not described",
        APP,
        "          response_model=ProdApprovalResult, responses=_detail_refusals())\n",
        "          responses=_detail_refusals())\n",
        TEST + "::test_the_production_approval_route_describes_its_actual_body",
    ),
    (
        "an answer's absent outcome and message are sent as null",
        APP,
        "          response_model=ChannelAnswerResult, response_model_exclude_unset=True,\n",
        "          response_model=ChannelAnswerResult,\n",
        TEST + "::test_the_answer_route_describes_a_plain_answer_and_leaves_out_what_it_left_out",
    ),
    (
        "the suggestion body is not described",
        APP,
        "    response_model=SuggestionResult,\n",
        "",
        TEST + "::test_the_suggestion_route_describes_its_actual_bodies",
    ),
    (
        "a preview row's body is not described",
        APP,
        '    "response_model": PreviewActionResult,\n',
        "",
        TEST + "::test_a_preview_row_route_describes_its_actual_bodies",
    ),
    (
        "the {detail} refusals stop following the outcome mapping",
        APP,
        "            for status in sorted(_ACTION_REFUSAL_STATUSES | set(also))}\n",
        "            for status in sorted(set(also))}\n",
        TEST + "::test_the_scan_route_describes_its_actual_body",
    ),
    (
        "the scan body drops a key it does not name",
        APP,
        '    model_config = ConfigDict(extra="allow")\n\n    started: list[str]\n',
        '    model_config = ConfigDict(extra="ignore")\n\n    started: list[str]\n',
        TEST + "::test_a_key_a_write_route_adds_later_reaches_the_client",
    ),
]
