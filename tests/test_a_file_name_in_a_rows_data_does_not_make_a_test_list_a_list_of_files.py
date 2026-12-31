"""A project's own list of its tests says whether the file of a named test is listed only when it
is a list that names files. A runner that lists tests by their names lists a test run once per row
of data with that row after its name, and a file's name in there made the whole list "a list of
files": every other test of that kind was "not listed", and "no gate that passed runs it" was said
of tests that had just run and passed."""

from __future__ import annotations

import pytest

from beeverforge.contracts.run import NamedTest
from beeverforge.orchestrator.machine import _listed_in
from beeverforge.review.plan import NAMED_NOT_RUN, the_named_test

NAMED = "tests/Ledger.Tests/OtherTests.cs::Other_Works"
BY_NAME = ("Ledger.Tests.OtherTests.Other_Works", "Ledger.Tests.SheetTests.Sheet_KeepsEveryRow")
#: how a runner lists a test that is run once per row of data: the row after the test's name
ROWS = (
    'Ledger.Tests.SheetTests.Sheet_NamesTheFile(card: "91", file: "CompletenessTests.cs", criteria: "AC7")',
    'Ledger.Tests.SheetTests.Sheet_NamesTheFile(card: "93", file: "RunTests.cs", criteria: "AC8")',
    # the whole path of a file of the repository, in a row's data
    'Ledger.Tests.SheetTests.Sheet_PointsAtTheCheck(where: "`tests/Ledger.Tests/KnownAtTests.cs#Reads`")',
)
GATES = ["test: bash scripts/box-db.sh >/dev/null && dotnet test --nologo",
         "web: npm --prefix frontend run verify"]


def _proof(inventory, named=NAMED):
    """`(why it is not proven, what proved it)` of the criterion `named` is named for."""
    one = NamedTest(criterion=1, test=named, found=True, collected=_listed_in(inventory, named))
    return the_named_test([one], 0, GATES)


def test_a_list_of_tests_by_their_names_says_nothing_of_a_file():
    assert _listed_in(BY_NAME, NAMED) is None
    assert _proof(BY_NAME) == ("", f"{NAMED} (gate:test)")


def test_a_file_name_in_the_data_of_a_row_does_not_make_it_a_list_of_files():
    assert _listed_in(BY_NAME + ROWS, NAMED) is None
    assert _proof(BY_NAME + ROWS) == ("", f"{NAMED} (gate:test)")


def test_the_file_a_row_is_handed_is_not_listed_by_that_row_either():
    """The list still names no file: it says nothing of the file in the data, in either way."""
    assert _listed_in(BY_NAME + ROWS, "tests/Ledger.Tests/KnownAtTests.cs::Reads") is None
    assert _listed_in(BY_NAME + ROWS, "tests/Ledger.Tests/CompletenessTests.cs") is None


@pytest.mark.parametrize("named, line", [
    # the title a test is shown under
    (NAMED, "Reads Program.cs"),
    (NAMED, "The sheet reads Program.cs and Other.cs"),
    # other runners' rows of data
    (NAMED, 'Ledger.Tests.SheetTests.Reads("Program.cs")'),
    (NAMED, "Sheet_Reads (Program.cs,3)"),
    ("tests/Unit/OtherTest.php::testWorks",
     "- Tests\\Unit\\SheetTest::testReads with data set #0 ('Other.php')"),
    ("tests/test_other.py::test_works", "tests.test_sheet.test_reads[other.py]"),
    # a file's name inside a title, after other words
    ("src/other.test.ts", "sheet › reads a.test.ts and b.test.ts"),
    # a list as a tree, which names no path
    ("tests/test_other.py::test_works", "<Module test_sheet.py>"),
    # a dotted name with a part spelled as the extension
    ("src/test/java/com/acme/OtherTest.java", "com.acme.java.SheetTest"),
    (NAMED, "Acme.cs.Tests.SheetTests.Reads"),
])
def test_a_file_name_that_is_not_where_a_list_names_one_says_nothing(named, line):
    assert _listed_in((line,), named) is None


@pytest.mark.parametrize("lines, there, not_there", [
    (("tests/test_a.py::test_b", "tests/test_a.py::TestC::test_d[other.py]"),
     "tests/test_a.py::test_b", "tests/test_other.py::test_works"),
    (("/workspace/src/a.test.ts", "/workspace/src/b.test.ts"),
     "src/a.test.ts", "src/other.test.ts"),
    (("src/a.test.ts > sheet > renders (Other.tsx)",),
     "src/a.test.ts", "src/other.test.ts"),
    (("./spec/a_spec.rb[1:1]", "./spec/a_spec.rb[1:2]"),
     "spec/a_spec.rb", "spec/other_spec.rb"),
    (("[chromium] › tests/a.spec.ts:3:5 › has a title",),
     "tests/a.spec.ts", "tests/other.spec.ts"),
    (("[unit] src/a.test.ts > renders",),
     "src/a.test.ts", "src/other.test.ts"),
    # folders whose names open with a bracket
    (("app/(shop)/page.test.tsx > renders", "pages/[id].test.tsx", "[slug].test.tsx"),
     "app/(shop)/page.test.tsx", "pages/other.test.tsx"),
    (("app/(shop)/page.test.tsx > renders", "pages/[id].test.tsx", "[slug].test.tsx"),
     "pages/[id].test.tsx", "app/(other)/page.test.tsx"),
    (("app/(shop)/page.test.tsx > renders", "pages/[id].test.tsx", "[slug].test.tsx"),
     "[slug].test.tsx", "[other].test.tsx"),
])
def test_a_list_that_names_files_still_says_which_it_lists(lines, there, not_there):
    assert _listed_in(lines, there) is True
    assert _listed_in(lines, not_there) is False


def test_a_test_whose_file_a_list_of_files_does_not_list_is_still_not_run():
    lines = ("tests/Ledger.Tests/SheetTests.cs::Sheet_KeepsEveryRow",)
    assert _listed_in(lines, NAMED) is False
    assert _proof(lines) == (NAMED_NOT_RUN, "")


def test_a_list_of_two_stacks_answers_each_by_its_own_lines():
    """One stack listed by its files, the other by its names with a row that holds a file's."""
    lines = ("tests/test_a.py::test_b", *BY_NAME, *ROWS)
    assert _listed_in(lines, "tests/test_a.py::test_b") is True
    assert _listed_in(lines, "tests/test_other.py::test_works") is False
    assert _listed_in(lines, NAMED) is None


@pytest.mark.parametrize("inventory", [None, (), BY_NAME])
def test_a_project_with_no_list_of_files_says_nothing(inventory):
    assert _listed_in(inventory, NAMED) is None
    assert _listed_in(inventory, "Makefile") is None


def test_a_name_with_no_extension_is_never_looked_for_in_a_list():
    assert _listed_in(("tests/test_a.py::test_b", "Makefile"), "Makefile") is None
