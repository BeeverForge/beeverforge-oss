"""The package bounds opentelemetry-api below the release that made every request a 500 (#925).

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/the_panel_answers_with_fastapis_log_telemetry_on.py

Row 1 is the defect as it shipped: no bound, so a fresh install resolves 1.46.0. Row 2 is a bound
one release too high. Row 3 is a bound one release too low, which refuses the release that works
and the one installed here. The request test is proven against the release itself, not a cut: in a
venv with opentelemetry-api 1.46.0 it raises fastapi's `TypeError`, and with 1.45.3 it answers 200.
"""

TEST = "tests/test_the_panel_answers_with_fastapis_log_telemetry_on.py"

PYPROJECT = "pyproject.toml"

MUTATIONS = [
    ("TODAY'S DEFECT: nothing bounds opentelemetry-api", PYPROJECT,
     '    "opentelemetry-api<1.46",\n',
     '    "opentelemetry-api",\n'),

    ("the bound admits the release that broke every request", PYPROJECT,
     '    "opentelemetry-api<1.46",\n',
     '    "opentelemetry-api<1.47",\n'),

    ("the bound refuses the release that works", PYPROJECT,
     '    "opentelemetry-api<1.46",\n',
     '    "opentelemetry-api<1.45",\n'),
]
