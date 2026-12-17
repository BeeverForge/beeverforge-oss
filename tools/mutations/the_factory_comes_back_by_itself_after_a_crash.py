"""The factory comes back by itself after a crash or a reboot, proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/the_factory_comes_back_by_itself_after_a_crash.py

A worker died of SIGBUS and stayed down, because no service had a restart policy. The claims:

  1. each long-running service is `restart: unless-stopped` (one row each);
  2. none is `always`, which would undo a person's `docker stop` at the next daemon start;
  3. a build-only service stays `"no"`.
"""

TEST = "tests/test_the_factory_comes_back_by_itself_after_a_crash.py"

COMPOSE = "docker-compose.yml"

_SHORT = ("    # Comes back by itself after a crash or a reboot, and stays stopped when a person "
          "stops it.\n    restart: unless-stopped\n")


def _drop(anchor: str, label: str) -> tuple:
    return (label, COMPOSE, anchor + _SHORT, anchor, TEST)


MUTATIONS = [
    _drop("  temporal-db:\n    image: postgres:16\n",
          "the engine's database has no restart policy"),
    _drop("  temporal:\n    image: temporalio/auto-setup:1.25.2\n",
          "the engine has no restart policy"),
    _drop("  temporal-ui:\n    image: temporalio/ui:2.59.0\n",
          "the engine's page has no restart policy"),
    _drop("    # An init as PID 1, as on the worker (#532): the panel's git work orphans the same "
          "children.\n    init: true\n", "the core has no restart policy"),
    _drop("    # An init as PID 1, as on every service that runs one of our images (#532).\n"
          "    init: true\n", "the panel has no restart policy"),

    ("the worker has no restart policy: THE DEFECT ITSELF", COMPOSE,
     "    # `tests/test_the_factory_comes_back_by_itself_after_a_crash.py` holds it.\n"
     "    restart: unless-stopped\n",
     "    # `tests/test_the_factory_comes_back_by_itself_after_a_crash.py` holds it.\n", TEST),

    ("the core is `always` restarted: a person's stop does not hold", COMPOSE,
     "    # An init as PID 1, as on the worker (#532): the panel's git work orphans the same "
     "children.\n    init: true\n" + _SHORT,
     "    # An init as PID 1, as on the worker (#532): the panel's git work orphans the same "
     "children.\n    init: true\n" + _SHORT.replace("unless-stopped", "always"), TEST),

    ("a build-only service is restarted", COMPOSE,
     '    restart: "no"\n\n  sandbox-image:\n',
     '    restart: unless-stopped\n\n  sandbox-image:\n', TEST),
]
