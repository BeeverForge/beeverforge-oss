"""#692: a round whose schedule was never created is said as not created, with its command.

Each row undoes one part: the read telling "the engine has no such schedule" from "the engine could
not be read", the command it carries, and the ladder's sentence for it.
"""

TEST = "tests/test_a_schedule_never_created_is_not_a_schedule_nobody_could_read.py"
VIEW = "beeverforge/runtime/temporal/view.py"
LADDER = "beeverforge/floor/ladder.py"

MUTATIONS = [
    ("the engine's NOT_FOUND is read as an unreadable engine", VIEW,
     '            or exc.status != RPCStatusCode.NOT_FOUND):',
     '            or True):'),

    ("any engine error is called a schedule never created", VIEW,
     '            or exc.status != RPCStatusCode.NOT_FOUND):',
     '            or False):'),

    ("the words 'not found' decide instead of the status code", VIEW,
     '            or exc.status != RPCStatusCode.NOT_FOUND):',
     '            and "not found" not in str(exc).lower()):'),

    ("the not-created state carries no command", VIEW,
     '"command": f"beeverforge act enable -p {project}", **unread}',
     '"command": "", **unread}'),

    ("the ladder reads a not-created schedule as unreadable", LADDER,
     '        elif w.get("state") == "not_created" and w.get("command"):',
     '        elif False:'),

    ("a NOT_FOUND about the namespace is called a schedule never created", VIEW,
     '    if any(d.Is(NamespaceNotFoundFailure.DESCRIPTOR) for d in exc.grpc_status.details):\n'
     '        return ""',
     '    if False:\n        return ""'),
]
