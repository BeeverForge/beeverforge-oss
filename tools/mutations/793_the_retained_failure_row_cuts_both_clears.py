"""A recovered engine provably lets the pool's retained failure go — issue #793.

Plan 134 read 10/11 red: its row "the failure the pool retained is never let go" cut only the
`entry.error = None` just before `return entry.client` in `view.connect()`, and it survived. That
clear is redundant: `connect()` already clears `entry.error` before every new attempt, so after a
failed connect followed by a successful one the entry is clean whichever single clear is cut. No
test could kill that row as written.

The guard, `test_the_retained_failure_is_RELEASED_once_the_engine_ANSWERS`, already asserts
`entry.error is None` after a failure and then a success, and fails once BOTH clears are gone. The
code keeps both lines; this plan proves the one cut that removes them together is seen by that
one test.
"""

TEST = "tests/test_the_panel_holds_one_engine_client.py"

VIEW = "beeverforge/runtime/temporal/view.py"

GUARD = TEST + "::test_the_retained_failure_is_RELEASED_once_the_engine_ANSWERS"

# `connect()` from the clear before the attempt to the clear after success, copied verbatim.
_ONE_CLEAR = "            entry.error = None\n"
_BOTH_CLEARS = (
    _ONE_CLEAR
    + "            try:\n"
    "                # BOUNDED LIKE EVERY READ (#159). A connect to an unreachable\n"
    "                # address \"was STILL HANGING AFTER 40 s\" — the docstring above\n"
    "                # says so and no caller put a bound around it.\n"
    "                entry.client = await _within(\"a connection\", _connect(),\n"
    "                                             seconds=read_deadline() + CONNECT_BACKSTOP_S)\n"
    "            except Exception as exc:\n"
    "                # `CancelledError` IS NOT AN `Exception` and deliberately does not land here: a\n"
    "                # holder whose request was cancelled proves nothing about the engine, so it counts\n"
    "                # as no attempt at all and the next waiter tries for itself.\n"
    "                entry.error, entry.failures = exc, entry.failures + 1\n"
    "                raise\n"
    "            # AND RELEASED THE MOMENT THE ENGINE ANSWERS. `entry.error` holds the last failure and\n"
    "            # its traceback, and a recovered engine has no use for either: measured by #145's\n"
    "            # reviewer on 2026-09-15, one failed connect followed by a successful one left the\n"
    "            # entry still holding the exception and its 3 traceback frames until the process\n"
    "            # restarted. One object, so not a leak — but a retained one nothing can read, since\n"
    "            # the branch above is reachable only while `client is None`.\n"
    + _ONE_CLEAR
    + "        return entry.client\n"
)

MUTATIONS = [
    ("neither the clear before an attempt nor the clear after success runs, so a recovered engine "
     "leaves the last failure and its traceback frames held for the life of the process",
     VIEW,
     _BOTH_CLEARS,
     _BOTH_CLEARS.replace(_ONE_CLEAR, ""),
     GUARD),
]
