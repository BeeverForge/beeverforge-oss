"""#692: a card whose job waits on a person offers its answers in its drawer, the inbox's own.

Each row undoes one part: the drawer rendering the card's inbox item through the inbox's own
`inboxOptions`, finding the item by the card's own project and number, and offering nothing when
no item is there (never deciding from the column).
"""

TEST = "tests/test_a_parked_card_is_resumed_from_its_drawer.py"
PANEL = "beeverforge/api/panel.html"

MUTATIONS = [
    ("the drawer renders no answer", PANEL,
     '    ? `<div style="margin-top:9px;display:flex;gap:8px;flex-wrap:wrap">${inboxOptions(mine)}</div>` : "";',
     '    ? "" : "";'),

    ("the drawer offers a fixed Resume, whatever the job waits for", PANEL,
     '${inboxOptions(mine)}</div>` : "";',
     '<button class="btn" data-act="actJob" data-k="resume">▶ Resume</button></div>` : "";'),

    ("the drawer takes another project's job of the same number", PANEL,
     '    it.project === _bd.project && String(it.issue)',
     '    String(it.issue)'),

    ("the drawer decides from the column when nothing waits", PANEL,
     '  const parked = mine\n',
     '  const parked = (mine || (c.column === "Needs Action" && (mine = {project:_bd.project,'
     ' issue:c.ref, options:[{key:"resume",label:"Retry from the top"}]})))\n'),

    ("the drawer's answers are drawn but nothing handles a press of them", PANEL,
     '${inboxOptions(mine)}</div>` : "";',
     '${inboxOptions(mine).replace(/data-act=/g, "data-was=")}</div>` : "";',
     "tests/test_a_parked_card_is_resumed_from_its_drawer.py::"
     "test_pressing_the_drawers_first_answer_reaches_the_action_the_inbox_calls"),
]
