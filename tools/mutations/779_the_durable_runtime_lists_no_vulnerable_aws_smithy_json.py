"""#779 — the worker cannot resolve a `temporalio` whose wheel lists the vulnerable aws-smithy-json.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/779_the_durable_runtime_lists_no_vulnerable_aws_smithy_json.py

The first two cuts put back a floor an older release satisfies, one extra at a time. The others cut
the guard: the installed release is below the floor, the wheel's lists of crates are never
read, and the fixed version is set so low that the crate the old wheel names passes.
"""

TEST = "tests/test_the_durable_runtime_lists_no_vulnerable_aws_smithy_json.py"

MUTATIONS = [
    ("the worker's extra admits a release that lists the vulnerable crate",
     "pyproject.toml",
     '    "temporalio>=1.38.0",\n]',
     '    "temporalio>=1.29",\n]'),

    ("the suite runs on a release the worker may not install",
     "pyproject.toml",
     '    "temporalio>=1.38.0",\n    "pytest-randomly>=3.15",',
     '    "temporalio>=1.29",\n    "pytest-randomly>=3.15",'),

    ("the installed release is below the floor",
     TEST,
     'FLOOR = Version("1.38.0")',
     'FLOOR = Version("99.0")'),

    ("the wheel's lists are never found, so the check reads nothing",
     TEST,
     'if f.name == "Cargo.lock" or f.name.endswith(".cyclonedx.json")}',
     'if f.name == "Cargo.toml.orig"}'),

    ("the fixed version is set below the crate the old wheel names",
     TEST,
     'CRATE_FIXED_IN = Version("0.62.7")',
     'CRATE_FIXED_IN = Version("0.62.3")'),
]
