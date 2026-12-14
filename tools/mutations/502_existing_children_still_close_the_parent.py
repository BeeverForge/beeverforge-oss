"""A reused split closes its open parent without closing it twice."""

TEST = "tests/test_preflight.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("an open parent is left in the pickup column", ACTIVITIES,
     '        if (getattr(parent, "state", None) or "open") == "open":',
     '        if False:'),
    ("an already closed parent is closed and commented on twice", ACTIVITIES,
     '        if (getattr(parent, "state", None) or "open") == "open":',
     '        if True:'),
    ("a split parent is recorded as delivered", ACTIVITIES,
     '        facts={"delivered": False, "split_into": links,',
     '        facts={"delivered": True, "split_into": links,'),
    ("a refused close is reported as a successful split", ACTIVITIES,
     '    if closed.refused or closed.outcome("close").startswith("failed"):',
     '    if False:'),
]
