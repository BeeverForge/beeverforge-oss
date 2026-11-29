"""Prove the versioned preview's model and credential gate."""

TEST = "tests/test_a_preview_is_started_on_demand.py"
APP = "beeverforge/api/app.py"
MODELS = "beeverforge/api/read_models.py"

MUTATIONS = [
    (
        "the preview read is not versioned",
        APP,
        '_read("/api/preview/{project}/{unit}", read_models.PreviewRead)(preview_link)\n',
        "",
        TEST + "::test_preview_read_has_a_versioned_model_without_changing_the_answer",
    ),
    (
        "starting is described as a boolean instead of a sentence",
        MODELS,
        "    starting: str | None = None\n",
        "    starting: bool | None = None\n",
        TEST + "::test_preview_read_has_a_versioned_model_without_changing_the_answer",
    ),
    (
        "a timestamp is declared as a float, which changes how it is sent",
        MODELS,
        "    started_at: int | None = None\n    ended_at: int | None = None\n    link:",
        "    started_at: float | None = None\n    ended_at: int | None = None\n    link:",
        TEST + "::test_preview_read_has_a_versioned_model_without_changing_the_answer",
    ),
    (
        "the versioned preview does not inherit its alias's credential area",
        APP,
        '        return "/api" + path.removeprefix(API_V1)\n',
        "        return path\n",
        "tests/test_the_api_is_versioned.py::test_versioned_preview_has_the_same_credential_gate_as_its_alias",
    ),
]
