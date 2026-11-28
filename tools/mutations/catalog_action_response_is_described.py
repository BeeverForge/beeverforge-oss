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
        "a conflict has no response schema",
        APP,
        "            for status in (400, 404, 409, 500, 501)\n",
        "            for status in (400, 404, 500, 501)\n",
        TEST + "::test_the_catalog_route_describes_its_actual_refusal_envelope",
    ),
    (
        "a scoped credential's refusal is not described",
        APP,
        '"model": CatalogActionRefusal | CatalogAdmissionRefusal,',
        '"model": CatalogActionRefusal,',
        TEST + "::test_the_catalog_route_describes_its_actual_refusal_envelope",
    ),
]
