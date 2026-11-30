"""#692: a round whose schedule was never created is said as not created, with its command.

Each row undoes one part: the read telling "the engine has no such schedule" from "the engine could
not be read", the command it carries, and the ladder's sentence for it.
"""

TEST = "tests/test_a_schedule_never_created_is_not_a_schedule_nobody_could_read.py"
VIEW = "beeverforge/runtime/temporal/view.py"
LADDER = "beeverforge/floor/ladder.py"

MUTATIONS = [
    ("a 'workflow not found' answer is read as an unreadable engine", VIEW,
     '"workflow not found" not in str(exc).lower()',
     'True'),

    ("any failure of the read is called a schedule never created", VIEW,
     '    if not schedule_id.startswith(prefix) or "workflow not found" not in str(exc).lower():',
     '    if not schedule_id.startswith(prefix):'),

    ("the not-created state carries no command", VIEW,
     '"command": f"beeverforge act enable -p {project}", **unread}',
     '"command": "", **unread}'),

    ("the ladder reads a not-created schedule as unreadable", LADDER,
     '        elif w.get("state") == "not_created" and w.get("command"):',
     '        elif False:'),
]
