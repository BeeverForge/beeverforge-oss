"""#748: a runner that sets git configuration through its environment is not read as the platform
adding it.

`test_git_runs_as_the_repositorys_owner.py::test_no_changed_call_passes_safe_directory` failed 4 of
its 16 cases on a runner whose environment marked directories safe with `GIT_CONFIG_COUNT` and
`GIT_CONFIG_KEY_<n>=safe.directory`. The platform's own (unswitched) git inherits the deployment's
environment-set configuration on purpose; the suite's isolation set `GIT_CONFIG_COUNT=0` and left
the keys, the values and `GIT_CONFIG_PARAMETERS` behind. Each isolation is applied here directly to
an environment that carries all of them, and none may be left.
"""

from __future__ import annotations

import os

PLANTED = {
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "/workspace",
    "GIT_CONFIG_KEY_1": "safe.directory", "GIT_CONFIG_VALUE_1": "/other",
    "GIT_CONFIG_PARAMETERS": "'safe.directory'='/workspace'",
}


def _plant(monkeypatch) -> None:
    for name, value in PLANTED.items():
        monkeypatch.setenv(name, value)


def _left() -> list[str]:
    return sorted(name for name in os.environ
                  if name in PLANTED or name.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")))


def test_the_suites_git_isolation_leaves_none_of_the_runners_git_config(monkeypatch):
    from tests.conftest import forget_the_runners_git_config

    _plant(monkeypatch)
    forget_the_runners_git_config(monkeypatch)

    assert _left() == [], _left()


def test_the_owner_tests_own_environment_leaves_none_of_the_runners_git_config(monkeypatch):
    from tests.test_git_runs_as_the_repositorys_owner import _only_this_environment

    _plant(monkeypatch)
    _only_this_environment(monkeypatch)

    assert _left() == [], _left()


def test_the_session_isolation_itself_leaves_none_of_the_runners_git_config(monkeypatch):
    """The isolation every git test runs under is the session fixture, not the helper alone (the
    review of #831): driven here as `test_a_test_leaves_the_environment_as_it_found_it` drives its
    fixture, so removing the helper's call from it turns this red."""
    from tests import conftest

    _plant(monkeypatch)
    fixture = conftest._git_asks_this_suite_who_it_is.__wrapped__()
    next(fixture)
    try:
        assert _left() == [], _left()
    finally:
        for _ in fixture:
            pass
