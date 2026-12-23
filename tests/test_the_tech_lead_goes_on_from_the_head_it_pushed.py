"""After a `hand_in` the change is taken again at the head that was pushed (a typo a check found),
and what the Tech Lead did on a card counts for the day it was done, not for the life of the card. Real git, from the git bed, as the bench tests."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

from datetime import timedelta

from beeverforge.roles import limits
from tests.a_techlead_session import floor, git_bed  # noqa: F401
from tests.test_the_tech_leads_tools_mend_a_change_on_a_bench_without_a_credential import (
    BRANCH,
    _bench_dir,
    bench,  # noqa: F401
    git,
)


def test_a_change_taken_again_after_a_hand_in_is_at_the_head_that_was_pushed(bench):
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "mine.py").write_text("MINE = 1\n")
    text, refused = bench.call("hand_in", bench.desk("h1"), number=bench.card,
                               what_you_did="added mine.py")
    assert not refused, text
    first = git(bench.bare, "rev-parse", BRANCH)

    text, refused = bench.call("take", bench.desk("t2"), number=bench.card)   # the typo a check found
    assert not refused, text
    assert first[:10] in text, "taken at the head the Tech Lead itself pushed"
    (_bench_dir(bench) / "mine.py").write_text("MINE = 2\n")
    text, refused = bench.call("hand_in", bench.desk("h2"), number=bench.card,
                               what_you_did="fixed the typo")

    assert not refused, text
    assert "moved since you took it" not in text
    assert git(bench.bare, "show", f"{BRANCH}:mine.py") == "MINE = 2"
    rows = [r for r in limits.rows(bench.desk("after"), bench.card) if r["act"] == "hand_in"]
    assert rows[1]["files"] == ["mine.py"]       # what the second changed, not the first's too


def test_the_same_act_is_counted_for_the_day_it_was_done(bench):
    desk = bench.desk("t0")
    # THE DAY BEFORE THE BED'S OWN: by the machine's clock this was the bed's today, one day a year
    yesterday = (bench.session.clock - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    path = limits._file(desk)
    path.parent.mkdir(parents=True, exist_ok=True)
    import json

    for _ in range(2):
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"at": yesterday, "card": bench.card, "act": "take",
                                  "why": "x", "result": "x", "attempt": False}) + "\n")
    assert limits.times_done(desk, bench.card, "take") == 0

    text, refused = bench.call("take", bench.desk("t1"), number=bench.card)
    assert not refused, text
    text, refused = bench.call("take", bench.desk("t2"), number=bench.card)
    assert not refused, text
    text, refused = bench.call("take", bench.desk("t3"), number=bench.card)
    assert refused and "2 times today" in text
