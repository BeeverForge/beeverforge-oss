"""A test on the real Docker daemon carries the `docker` group, which keeps those tests on one
worker, one after another. Only the run of the slow tests reads the group (`--dist loadgroup`), so
a grouped test that is not `slow` runs with the unit tests, on every worker at once. Seven such
tests shared one container's name and failed other pull requests' checks at random.

Collection refuses such a test (`tests/conftest.py`). These tests hold the refusal: what it names,
what it lets through, and that it is one of the hooks this very run was collected with."""

from __future__ import annotations

import conftest
import pytest

DOCKER = pytest.mark.xdist_group("docker")
SLOW = pytest.mark.slow
OWNS_ITS_ENGINE = getattr(pytest.mark, conftest.OWNS_ITS_ENGINE)


class _Collected:
    """As much of a collected test as the rule reads: its id and its marks."""

    def __init__(self, nodeid: str, *marks) -> None:
        self.nodeid = nodeid
        self._marks = [one.mark for one in marks]

    def iter_markers(self, name=None):
        return (mark for mark in self._marks if name is None or mark.name == name)

    def get_closest_marker(self, name):
        return next(self.iter_markers(name), None)


def _the_hooks(config, name: str) -> list:
    return [impl for impl in getattr(config.pluginmanager.hook, name).get_hookimpls()
            if impl.function is getattr(conftest, name)]


def test_a_test_in_the_docker_group_that_is_not_slow_is_named():
    loose = _Collected("tests/test_a.py::test_loose", DOCKER)
    assert conftest.on_the_daemon_and_not_slow([loose]) == ["tests/test_a.py::test_loose"]


def test_the_group_named_by_keyword_is_read_as_the_one_named_by_position():
    loose = _Collected("tests/test_a.py::test_loose", pytest.mark.xdist_group(name="docker"))
    assert conftest.on_the_daemon_and_not_slow([loose]) == ["tests/test_a.py::test_loose"]


@pytest.mark.parametrize("marks", [
    (DOCKER, SLOW),
    (DOCKER, OWNS_ITS_ENGINE),
    (pytest.mark.xdist_group("another"),),
    (SLOW,),
    (),
], ids=["slow", "owns-its-engine", "another-group", "slow-and-no-group", "no-mark"])
def test_a_test_that_runs_where_its_group_is_read_or_has_no_such_group_is_let_through(marks):
    assert conftest.on_the_daemon_and_not_slow([_Collected("tests/test_a.py::test_one", *marks)]) == []


def test_collection_stops_naming_the_test_and_the_mark_it_lacks():
    items = [_Collected("tests/test_a.py::test_fine", DOCKER, SLOW),
             _Collected("tests/test_a.py::test_loose", DOCKER)]
    with pytest.raises(pytest.UsageError) as refused:
        conftest.pytest_collection_modifyitems(None, items)
    said = str(refused.value)
    assert "tests/test_a.py::test_loose" in said and "test_fine" not in said
    assert "pytest.mark.slow" in said


def test_collection_goes_on_when_every_grouped_test_is_slow():
    conftest.pytest_collection_modifyitems(
        None, [_Collected("tests/test_a.py::test_fine", DOCKER, SLOW)])


def test_the_refusal_is_a_hook_of_this_run(request):
    assert len(_the_hooks(request.config, "pytest_collection_modifyitems")) == 1


def test_a_modules_trees_are_dropped_after_the_runner_released_its_fixtures(request):
    """The teardown hook that drops a module's cached trees runs LAST, after the runner's own
    teardown. It lost that place once, to a function written between it and its decorator."""
    (hook,) = _the_hooks(request.config, "pytest_runtest_teardown")
    assert hook.trylast
