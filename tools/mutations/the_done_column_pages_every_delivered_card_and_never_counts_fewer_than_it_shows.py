"""The Done column pages every delivered card and never counts fewer than it shows — proven by
breaking it.

THE CLAIMS, each held by
`tests/test_the_done_column_pages_every_delivered_card_and_never_counts_fewer_than_it_shows.py`.
"""

TEST = ("tests/test_the_done_column_pages_every_delivered_card_and_never_counts_fewer_than_it_"
        "shows.py")

DELIVERED = "beeverforge/floor/delivered.py"

MUTATIONS = [
    ("a page short of delivered cards is taken for the last one", DELIVERED,
     "        if (not everything or len(found) >= wanted or len(closed) < limit\n",
     "        if (True or len(found) >= wanted or len(closed) < limit\n"),

    ("a total below what the board shows is said as it is", DELIVERED,
     "    floor = total is not None and total < seen\n",
     "    floor = False\n"),
]
