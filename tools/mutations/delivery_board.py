"""Use the historical tools/mutate.py from 3fa4c123^."""

TEST = ("tests/test_delivered_means_the_last_declared_stage.py"
        "::test_delivery_news_reads_one_board_for_titles_and_split_cards")
MUTATIONS = [
    (
        "Look up each title on a fresh board",
        "beeverforge/lifecycle/loops.py",
        "titles.get(ref, '')",
        "events._title_of(project, ref)",
    ),
    (
        "Use titles even when the board is partial",
        "beeverforge/lifecycle/loops.py",
        "return ({} if error else titles), built",
        "return titles, built",
    ),
    (
        "Replace the first title with the last on duplicate refs",
        "beeverforge/product/triage.py",
        "titles.setdefault(ref, t.title)",
        "titles[ref] = t.title",
    ),
]
