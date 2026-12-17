"""No call names a function that the module it goes through no longer has.

THE CLAIM: the rule reads every module of the package and fails on `alias.name` when `alias` is
one of our own modules and has no `name`. THE CUT: the call that blocked a person (a helper taken
out of `action_sessions`, its caller left in `engine` inside a `try/except Exception`) put back.
"""

TEST = "tests/test_no_call_names_a_function_its_module_no_longer_has.py"
ENGINE = "beeverforge/product/engine.py"

MUTATIONS = [
    ("a call to a helper its module no longer has is left behind", ENGINE,
     "questions=[] if card else _the_requirements_open_questions(ex, session))",
     "questions=[] if card else action_sessions.session_questions(session))"),
]
