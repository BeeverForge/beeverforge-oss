"""Run with tools/mutate.py from 3fa4c123^."""

TEST = ("tests/test_a_closed_card_gets_no_answer.py"
        "::test_one_look_separates_late_comments_without_searching_the_backlog")
WATCH = "beeverforge/techlead/comment_watch.py"
MUTATIONS = [
    ("Search the backlog for each comment again", WATCH,
     "comments=tuple(waiting)", "comments=tuple(p for p in said if p not in late)"),
    ("Treat the exact cutoff as late", WATCH, "at < cutoff", "at <= cutoff"),
    ("Treat an unreadable date as late", WATCH, "at is not None and at < cutoff",
     "at is None or at < cutoff"),
    ("Lose oldest-first order", WATCH, "said.sort(key=lambda p: p.at)", "said.reverse()"),
]
