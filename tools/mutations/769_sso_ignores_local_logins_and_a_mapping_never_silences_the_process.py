"""#769: under single sign-on the readiness report counts no local login, and a mapping of its own
said first never silences this process's own warning about a withheld 0.7 login.

Each row takes one check away: the report deciding single sign-on before it hands a withheld login,
or a credential store's refusal, to the closed-to-everybody finding; and `warn` remembering a
mapping's said logins apart from this process's.
"""

FORMER_NAMES = "beeverforge/former_names.py"
READINESS = "beeverforge/onboarding/readiness.py"
ENVIRONMENT = "tests/test_an_openfactory_environment_is_read_under_its_new_names.py"
TEST = REPORT = "tests/test_three_commands_one_verdict.py"

MUTATIONS = [
    ("under SSO a withheld local login closes the panel in the report", READINESS,
     "    withheld = {} if sso else withheld_logins(held)\n",
     "    withheld = withheld_logins(held)\n", REPORT),

    ("under SSO a refused local login closes the panel in the report", READINESS,
     "    refused = {} if sso else {n: why for n in CLOSING_ENVS if (why := refusal(n))}\n",
     "    refused = {n: why for n in CLOSING_ENVS if (why := refusal(n))}\n", REPORT),

    ("a mapping's said login silences the process's own warning", FORMER_NAMES,
     "    return _REPORTED if done.own else _SAID_ASIDE\n",
     "    return _REPORTED\n", ENVIRONMENT),
]
