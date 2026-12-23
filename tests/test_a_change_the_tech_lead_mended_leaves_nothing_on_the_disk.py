"""What the Tech Lead takes to mend a change is a checkout and a history per card under the
product's state, which the daily backup archives. The history is fetched shallow (deepened only
when the change and its base do not meet in it), both go once the change is pushed, and a change
taken and never handed in goes after two days. Real git, from the git bed."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import os
import time

from beeverforge.roles import techlead_tools
from tests.a_techlead_session import floor, git_bed  # noqa: F401
from tests.test_the_tech_leads_tools_mend_a_change_on_a_bench_without_a_credential import (
    _bench_dir,
    _conflict,
    bench,  # noqa: F401
    commit,
)


def _files(root) -> int:
    return sum(1 for p in root.rglob("*") if p.is_file()) if root.exists() else 0


def _kept(bench):
    desk = bench.desk("after")
    return desk.shelf / "techlead-changes" / desk.home.name / bench.card


def test_a_change_that_was_handed_in_leaves_neither_the_bench_nor_the_platforms_copy(bench):
    _conflict(bench)
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    assert _files(_bench_dir(bench)) and _files(_kept(bench))
    (_bench_dir(bench) / "work.py").write_text("WORK = 'main'\n")

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="kept the main line's")

    assert not refused, text
    assert _files(_bench_dir(bench)) == 0 and _files(_kept(bench)) == 0


def _fetches(monkeypatch) -> list[tuple[str, ...]]:
    """What the platform runs to fetch, read off the command it makes (the address left out)."""
    ran: list[tuple[str, ...]] = []
    real = techlead_tools._git

    def spy(work, *args, secret=""):
        if "fetch" in args:
            ran.append(tuple(a for a in args if a.startswith("--") or a == "fetch"))
        return real(work, *args, secret=secret)

    monkeypatch.setattr(techlead_tools, "_git", spy)
    return ran


def test_the_first_fetch_is_shallow_and_is_not_deepened_when_the_change_meets_its_base(
        bench, monkeypatch):
    ran = _fetches(monkeypatch)

    text, refused = bench.call("take", number=bench.card)

    assert not refused, text
    assert len(ran) == 1 and f"--depth={techlead_tools.FETCH_DEPTH}" in ran[0]


def test_a_base_that_moved_past_the_depth_is_deepened_until_the_change_meets_it(bench, monkeypatch):
    monkeypatch.setattr(techlead_tools, "FETCH_DEPTH", 2)
    ran = _fetches(monkeypatch)
    for n in range(5):
        commit(bench.seed, "main", {f"m{n}.txt": f"{n}\n"}, f"main {n}")
    commit(bench.seed, "main", {"work.py": "WORK = 'main'\n"}, "the main line takes work.py")

    text, refused = bench.call("take", number=bench.card)

    assert not refused, text
    assert "Both sides changed the same lines in" in text and "work.py" in text
    assert len(ran) == 2 and "--unshallow" in ran[1]


def test_a_change_taken_and_never_handed_in_goes_after_two_days(bench):
    desk = bench.desk("t0")
    old = desk.home / "bench" / "77"
    old.mkdir(parents=True)
    (old / "x.txt").write_text("x")
    when = time.time() - 3 * 86400
    os.utime(old, (when, when))
    fresh = desk.home / "bench" / "78"
    fresh.mkdir()

    text, refused = bench.call("take", bench.desk("t1"), number=bench.card)

    assert not refused, text
    assert not old.exists() and fresh.exists()
