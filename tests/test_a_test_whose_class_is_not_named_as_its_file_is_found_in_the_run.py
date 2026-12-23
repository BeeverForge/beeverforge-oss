"""A runner that publishes a test by its class and not its file: the named test is found by its
own name when only one class has it, and is never taken as proven when more than one does."""

from __future__ import annotations

import pytest

from beeverforge.runtime import test_evidence as te

NAMED = "tests/AuthTests.cs::RevokesToken"


class _Forge:
    def __init__(self, *names):
        self.names = names

    def test_run(self, *, run, timeout):
        return {"id": run, "tests": [{"name": n, "result": "passed"} for n in self.names]}


def _came_to(named, *published):
    return te.read_run(_Forge(*published), "1", [named], written=frozenset({named})).tests[0][1]


def test_the_only_class_with_the_tests_name_is_the_test():
    assert _came_to(NAMED, "Ledger.TokenServiceTests.RevokesToken",
                    "Ledger.TokenServiceTests.Other") == te.PASSED


def test_a_class_published_with_its_namespace_is_a_class():
    assert _came_to("tests/Unit/SessionTest.php::testRevoke",
                    "Tests\\Unit\\TokenTests::testRevoke") == te.PASSED


def test_the_same_name_in_two_classes_proves_nothing():
    assert _came_to(NAMED, "Ledger.TokenServiceTests.RevokesToken",
                    "Ledger.SessionTests.RevokesToken") == te.AMBIGUOUS


@pytest.mark.parametrize("named, published", [
    # the file's own class ran and does not have it
    (NAMED, ("Ledger.AuthTests.Other", "Ledger.SessionTests.RevokesToken")),
    # a runner that publishes the module names another one
    ("tests/test_auth.py::test_revoke", ("tests.test_login.test_revoke",)),
])
def test_what_contradicts_the_file_is_not_the_test(named, published):
    assert _came_to(named, *published) == te.NOT_IN_IT


def test_a_test_nobody_wrote_is_not_proven_by_another_class_of_that_name():
    """Only what the job looked for in the code and found may be proven by its class."""
    from beeverforge.contracts.run import NamedTest

    def written(found):
        return te._found_in_the_code(
            {"named_tests": [NamedTest(criterion=1, test=NAMED, found=found).model_dump()]})

    ran = _Forge("Ledger.TokenServiceTests.RevokesToken")
    assert written(True) == {NAMED}
    for found in (False, None):
        assert te.read_run(ran, "1", [NAMED], written=written(found)).tests[0][1] == te.NOT_IN_IT
