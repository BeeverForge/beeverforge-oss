"""`records move` says "will fail until adapted" only of a test whose code READS a moved record.

WHAT HAPPENED. The dry run of a real move said `tests/test_pipeline.py` "opens docs/adr/0002-…" and
would fail. The test never opened it: its docstring and one comment named the record, and the file
it read was the pipeline's. The detector looked for the path between two quote characters on one
line, and a docstring's opening `\"\"\"` with an apostrophe further on is such a pair. The card then
told the builder that test would fail. The same list held `docs/spec/README.md`, a document, as a
test.

THE RULE.
  1. A test OPENS a record when its code holds the path in a string used as a path — alone in the
     string, joined from its parts, or as a glob of the records' folder. Comments, docstrings,
     sentences and web addresses that name one are mentions.
  2. A mention is listed apart from the tests that will fail.
  3. A document is never in a list of tests, whatever folder it is in; nor is a data file said to
     open anything.
"""
# ruff: noqa: F811 — `product` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.onboarding import move_records as mv
from tests import the_git_bed
from tests.test_beeverforge_records_move_takes_the_design_records_to_the_context import (  # noqa: F401,E501
    CITING,
    OPENS_ONE,
    SECOND,
    _move,
    product,
)

git_bed = the_git_bed.git_bed
FOLDER = "docs/adr"
NAME = "0002-sso-entra.md"
PATH = f"{FOLDER}/{NAME}"
MOVES = [mv.Move(source=PATH, dest=f"design-records/{NAME}", number=2, title="SSO")]

#: What Python's own tokenizer refuses, so the file is read character by character instead.
BAD_INDENT = "if 1:\n        x = 1\n    y = 2\n"


def _opened(text: str, path: str = "tests/test_pipeline.py") -> list[str]:
    return mv.opened_by(text, MOVES, FOLDER, path=path)


# ── 1. what opens, and what only mentions ──────────────────────────────────────────────────────

MENTIONS = {
    "the docstring that was read as an open": (
        "tests/test_pipeline.py",
        f'"""The pipeline carries EVA\'s sign-on (see {PATH}), and the app\'s own."""\n\n'
        'from pathlib import Path\n\nPIPELINE = Path("azure-pipelines.yml")\n\n\n'
        f'def test_it():\n    # as {PATH} decides, "entra" is the provider\n'
        '    assert "entra" in PIPELINE.read_text()\n'),
    "a quoted path in a comment": (
        "tests/test_x.py", f'def test_x():\n    assert 1  # see "{PATH}"\n'),
    "a quoted path in a function's docstring": (
        "tests/test_x.py", f'def test_x():\n    """As "{PATH}" says."""\n    assert 1\n'),
    "a sentence an assertion says": (
        "tests/test_x.py", f'def test_x():\n    assert 1, "see {PATH} for why"\n'),
    "a sentence that ends on the path": (
        "tests/test_x.py", f'def test_x():\n    assert 1, "decided in {PATH}"\n'),
    "a web address": (
        "tests/test_x.py", f'LINK = "https://forge/acme/api/blob/main/{PATH}"\n'),
    "the folder in a comment": ("tests/test_x.py", f'# the records: "{FOLDER}"\nX = 1\n'),
    "a line comment of a script": ("web/app.test.ts", f'// see "{PATH}"\ntest("x", () => {{}});\n'),
    "a block comment of a script": (
        "web/app.test.ts", f'/*\n * "{PATH}"\n */\ntest("x", () => {{}});\n'),
    "a comment of a ruby test": ("spec/app_spec.rb", f"# see '{PATH}'\nit 'works' do\nend\n"),
    "a python test the tokenizer refuses": (
        "tests/test_old.py", f'"""It\'s "{PATH}"."""\n{BAD_INDENT}# "{PATH}"\n'),
}


@pytest.mark.parametrize("path, text", MENTIONS.values(), ids=MENTIONS)
def test_a_mention_opens_nothing(path, text):
    assert _opened(text, path) == []


OPENS = {
    "the path in one string": ("tests/test_x.py", f'R = ROOT / "{PATH}"\n', [PATH]),
    "the path from the repository above": (
        "tests/test_x.py", f"R = open('../{PATH}').read()\n", [PATH]),
    "the path at the end of a formatted string": (
        "tests/test_x.py", f'R = open(f"{{ROOT}}/{PATH}").read()\n', [PATH]),
    "the file name joined to its folder": (
        "tests/test_x.py", f'R = ROOT / "docs" / "adr" / "{NAME}"\n', [PATH]),
    "the folder": ("tests/test_x.py", 'R = ROOT / "docs" / "adr"\n', [f"{FOLDER}/"]),
    "the folder in one string": ("tests/test_x.py", 'R = os.listdir("docs/adr/")\n',
                                 [f"{FOLDER}/"]),
    "a glob of the folder": ("tests/test_x.py", 'R = ROOT.glob("docs/adr/0*.md")\n',
                             [f"{FOLDER}/"]),
    "a script": ("web/app.test.ts", f'const r = fs.readFileSync("{PATH}", "utf8"); // it\'s read\n',
                 [PATH]),
    "a script after an address in a string": (
        "web/app.test.ts", f'const u = "https://x.example"; const r = read("{PATH}");\n', [PATH]),
    "a ruby test": ("spec/app_spec.rb", f"File.read('{PATH}') # the record\n", [PATH]),
    "a python test the tokenizer refuses": (
        "tests/test_old.py", f'R = open("{PATH}").read()\n{BAD_INDENT}', [PATH]),
    "a docstring beside the code that reads it": (
        "tests/test_x.py", f'"""It\'s {PATH}."""\nR = open("{PATH}")\n', [PATH]),
}


@pytest.mark.parametrize("path, text, opened", OPENS.values(), ids=OPENS)
def test_code_that_reads_the_path_opens_it(path, text, opened):
    assert _opened(text, path) == opened


# ── 3. what kind of file it is ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path, kind", [
    ("docs/spec/README.md", mv.DOCUMENTS), ("tests/README.md", mv.DOCUMENTS),
    ("specs/notes.rst", mv.DOCUMENTS), ("tests/test_x.py", mv.TESTS),
    ("spec/app_spec.rb", mv.TESTS), ("tests/data/records.json", mv.TESTS),
    ("docs/spec/openapi.yaml", mv.CONFIGURATION)])
def test_a_document_is_never_a_test_whatever_folder_it_is_in(path, kind):
    assert mv.kind_of_file(path) == kind


def test_a_data_file_of_a_test_opens_nothing():
    assert _opened(f'{{"record": "{PATH}"}}\n', "tests/data/records.json") == []


# ── 2. the dry run, and the card ───────────────────────────────────────────────────────────────

MENTIONS_ONE = "tests/test_pipeline.py"
A_DOCUMENT = "docs/spec/README.md"


def _a_product_that_mentions(product):
    return product(code={
        **CITING,
        MENTIONS_ONE: f'"""The pipeline\'s sign-on, as {SECOND} says, and the app\'s own."""\n\n\n'
                      "def test_it():\n    assert 1\n",
        A_DOCUMENT: f"`{SECOND}` is the record behind this page.\n"})


def test_the_dry_run_lists_a_mention_apart_from_the_tests_that_will_fail(product):
    _a_product_that_mentions(product)

    out = _move()

    assert out.exit_code == 0, out.output
    said = out.output[out.output.index("What cites them in"):]
    failing, _, rest = said.partition("  tests that only mention one")
    assert "these will fail until adapted (2):" in failing and OPENS_ONE in failing, out.output
    assert MENTIONS_ONE not in failing and MENTIONS_ONE in rest.splitlines()[0], out.output
    [documents] = [x for x in out.output.splitlines() if x.strip().startswith("documents (")]
    assert A_DOCUMENT in documents and A_DOCUMENT not in rest.splitlines()[0], out.output


@pytest.mark.parametrize("language, said", [("en", "only mention"), ("pt-BR", "só mencionam")])
def test_the_card_says_which_tests_fail_and_which_only_mention(product, language, said):
    from beeverforge.onboarding import records_card

    found = mv.Plan(project="p", code_repo="acme/api", context_repo="acme/docs")
    found.citing = mv.Citing(opens=[(OPENS_ONE, [SECOND])], tests=[MENTIONS_ONE])

    lines = records_card._citing(found, records_card._said(language))  # noqa: SLF001

    [head] = [i for i, line in enumerate(lines) if said in line]
    assert MENTIONS_ONE in lines[head + 1], lines
    assert all(MENTIONS_ONE not in line for line in lines[:head]), lines
