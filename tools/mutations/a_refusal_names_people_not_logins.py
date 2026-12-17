"""A sentence that names the approvers or the operators names people, never logins.

THE CHECK: each login is its person's display name, two logins of one person are one name, an
unknown login is kept, and the sentences are built from it.
"""

TEST = "tests/test_a_refusal_names_people_not_logins.py"
PEOPLE = "beeverforge/identity/people.py"
MODULE = "beeverforge/product/module.py"
COMMENTS = "beeverforge/techlead/comments.py"

MUTATIONS = [
    ("a login is said as it is", PEOPLE,
     "        name = shown.get(login.casefold(), login)\n",
     "        name = login\n"),
    ("two logins of one person are two names", PEOPLE,
     "        named.setdefault(name.casefold(), name)\n",
     "        named.setdefault(login.casefold(), name)\n"),
    ("a login nobody registered is dropped", PEOPLE,
     "        name = shown.get(login.casefold(), login)\n",
     "        name = shown.get(login.casefold(), \"\")\n"),
    ("a store that cannot be read is silent", PEOPLE,
     "        log.warning(\"BEEVERFORGE_PEOPLE_UNREAD the people store could not be read for names",
     "        log.debug(\"BEEVERFORGE_PEOPLE_UNREAD the people store could not be read for names"),
    ("the approvers are the logins", MODULE,
     "    return as_people(approver_logins(project))\n",
     "    return approver_logins(project)\n"),
    ("the operators are the logins", COMMENTS,
     "    names = as_people(getattr(project, \"admins\", None) or [])\n",
     "    names = [str(a) for a in getattr(project, \"admins\", None) or []]\n"),
]
