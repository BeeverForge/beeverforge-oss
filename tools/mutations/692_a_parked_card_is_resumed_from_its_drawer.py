"""#692: a card in Needs Action offers Resume and Retry from the top in its drawer.

Each row undoes one part: the read saying a card is parked, the drawer offering the two answers,
their being kept off a card that is not parked, and their going through the project page's own
`actJob` with the card's own project and number.
"""

TEST = "tests/test_a_parked_card_is_resumed_from_its_drawer.py"
PANEL = "beeverforge/api/panel.html"

MUTATIONS = [
    ("the read never says a card is parked", "beeverforge/actions/catalog.py",
     '"parked": key == "needs_action",',
     '"parked": False,'),

    ("the read says every card is parked", "beeverforge/actions/catalog.py",
     '"parked": key == "needs_action",',
     '"parked": True,'),

    ("the drawer offers no Resume", PANEL,
     'title="you fixed the ticket — re-run it from the top">Resume</button>',
     'title="you fixed the ticket — re-run it from the top" hidden></button>'),

    ("the drawer offers no Retry from the top", PANEL,
     're-run it from the top">Retry from the top</button>',
     're-run it from the top" hidden></button>'),

    ("the drawer offers them on a card that is not parked", PANEL,
     'const parked = where === "board" && c.parked\n',
     'const parked = where === "board"\n'),

    ("the drawer acts through a path of its own, not actJob", PANEL,
     '  await actJob(_bd.project, _bd.card, "resume");\n',
     '  await act("card_move", {project:_bd.project, issue:_bd.card, column:"TO-DO"});\n'),
]
