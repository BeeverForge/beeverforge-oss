"""A card's comments reach the product role whole, or with a line saying what was left out."""
from types import SimpleNamespace as NS

from beeverforge.product import page


class _Tracker:
    def __init__(self, thread):
        self._thread = thread

    def get_ticket(self, ref):
        return NS(title="T", state="open", labels=[])

    def comments(self, ref):
        return self._thread


def _card(monkeypatch, thread, around=0):
    import beeverforge.adapters.tracker.registry as reg
    import beeverforge.credentials as cr
    monkeypatch.setattr(reg, "build_tracker", lambda project, token=None: _Tracker(thread))
    monkeypatch.setattr(cr, "tracker_token_for", lambda p: "x")
    return page._the_card(NS(name="p"), "7", around=around)


def test_a_3000_character_comment_is_whole(monkeypatch):
    out = _card(monkeypatch, [NS(author="a", body="x" * 3000)])
    assert "x" * 3000 in out and "left out" not in out


def test_a_comment_longer_than_the_room_the_budget_leaves_says_how_much_and_where(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "51000")
    out = _card(monkeypatch, [NS(author="a", body="y" * 3500)], around=48_000)
    assert "more characters left out" in out and "card #7" in out
    assert "y" * 3500 not in out


def test_a_fifth_and_older_comment_is_counted(monkeypatch):
    out = _card(monkeypatch, [NS(author="a", body=f"c{i}") for i in range(6)])
    assert "2 older comments left out" in out and "card #7" in out
    assert "c0" not in out and "c5" in out


def test_the_total_stays_inside_the_prompt_budget(monkeypatch):
    out = _card(monkeypatch, [NS(author="a", body="z" * 9000) for _ in range(9)])
    # the four newest whole, and what is said around them
    assert out.count("z" * 9000) == page.COMMENTS and "left out here" in out
    assert len(out.encode()) < page.COMMENTS * 9000 + 1000


def test_the_total_stays_inside_a_smaller_prompt_budget(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "66000")
    out = _card(monkeypatch, [NS(author="a", body="z" * 9000) for _ in range(9)], around=48_000)
    assert len(out.encode()) < 66000 - 48_000
