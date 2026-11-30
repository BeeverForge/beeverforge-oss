"""A card dropped anywhere on a column moves to it, header included (#692)."""

TEST = "tests/test_a_drop_on_a_columns_header_moves_the_card.py"

MUTATIONS = [
    ("THE DROP HANDLER IS BACK ON THE COLUMN'S BODY: a drop on the header moves nothing",
     "beeverforge/api/panel.html",
     '  view.querySelectorAll(".col").forEach(list=>{\n',
     '  view.querySelectorAll(".list").forEach(list=>{\n'),
]
