"""A login an operator named is said by that name, and two logins of one person are one name.

THE CHECK: `as_people` takes the names an operator gave (`people_name`) before the registered ones;
the last name given wins; a name needs a login, a display and who gave it; a name is its own
permanent kind of row; the row is the administrator's alone and records who gave it.
"""

TEST = "tests/test_a_login_is_said_by_the_name_an_operator_gave_it.py"
PEOPLE = "beeverforge/identity/people.py"

MUTATIONS = [
    ("the names an operator gave are not read", PEOPLE,
     "            shown.update(named_by_an_operator())\n", "            pass\n"),
    ("a registration's name beats the operator's", PEOPLE,
     "            shown.update(named_by_an_operator())\n",
     "            shown = {**named_by_an_operator(), **shown}\n"),
    ("the first name given wins", PEOPLE,
     "            if login and display:\n                out[login.casefold()] = display\n",
     "            if login and display:\n                out.setdefault(login.casefold(), display)\n"),
    ("a name is given by nobody", PEOPLE,
     "        if not str(by or \"\").strip():\n            return \"a name records who gave it",
     "        if False:\n            return \"a name records who gave it"),
    ("a name expires with the invitations", PEOPLE,
     "        }, kind=NAME_KIND)\n", "        }, kind=NAME_KIND, expires_at=1)\n"),
    ("a name that was not kept is said to be kept", PEOPLE,
     "        if not landed:\n            return \"the name was not recorded",
     "        if False:\n            return \"the name was not recorded"),
    ("names that cannot be read are read as none, in silence", PEOPLE,
     "            log.warning(\"BEEVERFORGE_PEOPLE_NAMES_UNREAD",
     "            log.debug(\"BEEVERFORGE_PEOPLE_NAMES_UNREAD"),
    ("a name is a row of the accounts' kind", PEOPLE,
     "        }, kind=NAME_KIND)\n", "        })\n"),
]
