"""#748, proven by breaking it: the suite's git isolation removes every git config entry a runner's
environment sets, in the session isolation every git test runs under and in the owner tests' own
environment.
"""

TEST = "tests/test_a_runners_git_config_is_not_read_as_the_platforms.py"
CONFTEST = "tests/conftest.py"
OWNER = "tests/test_git_runs_as_the_repositorys_owner.py"

MUTATIONS = [
    ("the session isolation leaves the runner's git config", CONFTEST,
     '    patch.setenv("GIT_CONFIG_SYSTEM", os.devnull)\n'
     '    forget_the_runners_git_config(patch)\n',
     '    patch.setenv("GIT_CONFIG_SYSTEM", os.devnull)\n',
     "tests/test_a_runners_git_config_is_not_read_as_the_platforms.py::"
     "test_the_session_isolation_itself_leaves_none_of_the_runners_git_config"),

    ("the owner tests set the count to 0 and leave the keys, as before", OWNER,
     "    forget_the_runners_git_config(monkeypatch)\n",
     '    monkeypatch.setenv("GIT_CONFIG_COUNT", "0")\n',
     "tests/test_a_runners_git_config_is_not_read_as_the_platforms.py::"
     "test_the_owner_tests_own_environment_leaves_none_of_the_runners_git_config"),

    ("the helper keeps GIT_CONFIG_PARAMETERS", CONFTEST,
     '        if name in ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS") or name.startswith(\n',
     '        if name in ("GIT_CONFIG_COUNT",) or name.startswith(\n'),

    ("the helper keeps the values", CONFTEST,
     '                ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")):\n',
     '                ("GIT_CONFIG_KEY_",)):\n'),
]
