"""Prove the catalogue route describes the envelopes it actually sends."""

TEST = "tests/test_the_action_layer.py"
APP = "beeverforge/api/app.py"

MUTATIONS = [
    (
        "the success envelope is not described",
        APP,
        "    response_model=CatalogActionSuccess,\n",
        "",
        TEST + "::test_the_catalog_route_describes_its_actual_success_envelope",
    ),
    (
        "the action refusals are a fixed list instead of the status mapping",
        APP,
        "_ACTION_REFUSAL_STATUSES = frozenset(_STATUS[code] for code in actions.CODES "
        "if code != actions.OK)\n",
        "_ACTION_REFUSAL_STATUSES = frozenset({400, 404})\n",
        TEST + "::test_the_catalog_route_describes_its_actual_refusal_envelope",
    ),
    (
        "a scoped credential's refusal is not described",
        APP,
        "_ADMISSION_REFUSAL_STATUSES = frozenset({403, 503})\n",
        "_ADMISSION_REFUSAL_STATUSES = frozenset({503})\n",
        TEST + "::test_the_catalog_route_describes_its_actual_refusal_envelope",
    ),
    (
        "an unavailable identity provider's refusal is not described",
        APP,
        "_ADMISSION_REFUSAL_STATUSES = frozenset({403, 503})\n",
        "_ADMISSION_REFUSAL_STATUSES = frozenset({403})\n",
        TEST + "::test_the_catalog_route_describes_an_unavailable_identity_providers_refusal",
    ),
]
