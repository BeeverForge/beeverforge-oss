"""A card dropped anywhere on a column moves to it, header included (#692)."""

TEST = "tests/test_a_drop_on_a_columns_header_moves_the_card.py"
PANEL = "beeverforge/api/panel.html"

MUTATIONS = [
    ("THE DROP HANDLER IS BACK ON THE COLUMN'S BODY: a drop on the header moves nothing", PANEL,
     '  view.querySelectorAll(".col").forEach(list=>{\n',
     '  view.querySelectorAll(".list").forEach(list=>{\n'),

    ("the painted column does not carry the name its drop moves to", PANEL,
     '    return `<section class="col${meta.pickup?" pickup":""}" data-col="${esc(name)}">',
     '    return `<section class="col${meta.pickup?" pickup":""}">',
     "tests/test_a_drop_on_a_columns_header_moves_the_card.py::"
     "test_each_column_the_board_paints_carries_the_name_its_drop_moves_to"),
]
