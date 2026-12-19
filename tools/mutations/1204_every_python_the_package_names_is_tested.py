"""Every Python the package says it supports runs the whole suite before a release (#1204), proven
by breaking it.

Run:  python tools/mutate.py tools/mutations/1204_every_python_the_package_names_is_tested.py

The claims:

  1. a push to `main`, whose run the nightly release waits for, runs the three parts of the suite on
     each version the classifiers list;
  2. a pull request runs the unit tests on each of them, and everything on 3.12;
  3. a version that fails, or that no runner has, is red and named;
  4. the proof that every test ran once reads one Python's ids.
"""

TEST = "tests/test_every_python_the_package_names_is_tested.py"
CI = ".github/workflows/ci.yml"
ONCE = "tests/test_ci_runs_every_test_exactly_once.py"
UPLOADS = f"{ONCE}::test_every_upload_names_its_attempt_and_the_proof_reads_the_newest"

UNIT = '''        python: ["3.12", "3.13"]
        shard: [1, 2, 3, 4]
'''
PUSHED = """github.event_name == 'push' && '["3.12", "3.13"]' || '["3.12"]'"""
LISTED = '    "Programming Language :: Python :: 3.13",\n'
SETUP = '''          python-version: ${{ matrix.python }}
          cache: pip
      - run: make install
'''

MUTATIONS = [
    # 1. what the night waits for
    ("#1204'S DEFECT: A LISTED PYTHON RUNS NO UNIT TEST", CI,
     UNIT, UNIT.replace(', "3.13"', "")),
    ("a listed Python's engine and Docker tests run on no push", CI,
     PUSHED, PUSHED.replace('"3.12", "3.13"', '"3.12"')),
    ("main runs less than a pull request", CI, PUSHED, PUSHED.replace("== 'push'", "!= 'push'")),
    ("the classifiers gain a version CI does not run", "pyproject.toml",
     LISTED, LISTED + LISTED.replace("3.13", "3.14")),
    ("the matrix names a Python and the job installs another", CI,
     SETUP + "      - run: make test-unit\n",
     SETUP.replace("${{ matrix.python }}", '"3.12"') + "      - run: make test-unit\n"),
    ("one slice of one version is left out", CI,
     UNIT, UNIT + '        exclude: [{python: "3.13", shard: 4}]\n'),
    ("the night starts whatever main's CI says", ".github/workflows/nightly-release.yml",
     'python3 scripts/nightly_release.py ci "$SHA"', "true"),
    # 2. what a pull request runs
    ("a pull request's engine and Docker tests run on 3.13 and not on 3.12", CI,
     PUSHED, PUSHED.replace("""|| '["3.12"]'""", """|| '["3.13"]'""")),
    # 3. red, and named
    ("a version that fails is forgiven", CI,
     "  integration:\n    runs-on: ubuntu-latest\n",
     "  integration:\n    runs-on: ubuntu-latest\n    continue-on-error: true\n"),
    ("a version's failure cancels the others, and the red one is not the one that failed", CI,
     "      fail-fast: false\n      matrix:\n        python:",
     "      fail-fast: true\n      matrix:\n        python:"),
    ("the check's name hides the version", CI,
     "  unit:\n    runs-on:", "  unit:\n    name: unit\n    runs-on:"),
    # 4. the proof
    ("the second Python's ids are read as doubled", CI,
     "        if: always() && matrix.python == '3.12'\n"
     "        with:\n          name: test-ids-unit",
     "        if: always()\n        with:\n          name: test-ids-unit", UPLOADS),
    ("a red job uploads no ids", CI,
     "        if: always() && matrix.python == '3.12'\n"
     "        with:\n          name: test-ids-integration",
     "        if: matrix.python == '3.12'\n        with:\n          name: test-ids-integration",
     UPLOADS),
]
