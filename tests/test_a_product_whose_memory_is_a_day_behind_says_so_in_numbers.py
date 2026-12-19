"""Nobody finds out from a user again that the role's memory is behind.

`project.product_memory` in the health answer is built from what the memory pass measured
(`product/remember.py::note_lag`): the age of the oldest conversation line past the quiet time that
no reading covered. It warns past a day, fails past three, goes back to ok when the pass has caught
up, warns when the pass stopped measuring - and carries numbers and times, never a line said.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from beeverforge.observability import factory_health as fh

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
T = dict(fh.DEFAULTS)


def _record(*, oldest_hours: float | None, lines: int = 700, measured_hours: float = 1.0) -> dict:
    return {"shape": 1, "at": (NOW - timedelta(hours=measured_hours)).isoformat(), "lines": lines,
            "chars": lines * 1600, "conversations": 3,
            "oldest": "" if oldest_hours is None else
            (NOW - timedelta(hours=oldest_hours)).isoformat()}


def test_a_memory_ten_days_behind_fails_and_says_how_far_in_numbers():
    check = fh.product_memory_check(_record(oldest_hours=240), T, NOW)

    assert check.name == "project.product_memory" and check.status == fh.FAIL
    assert "10.0 days behind" in check.said and "700 line(s)" in check.said
    assert check.value["unread_lines"] == 700 and check.value["conversations"] == 3
    assert check.since is not None


def test_a_memory_more_than_a_day_behind_warns_and_less_than_a_day_does_not():
    assert fh.product_memory_check(_record(oldest_hours=30), T, NOW).status == fh.WARN
    assert fh.product_memory_check(_record(oldest_hours=5), T, NOW).status == fh.OK


def test_the_notice_goes_when_the_pass_has_caught_up():
    behind = fh.product_memory_check(_record(oldest_hours=30), T, NOW)
    caught_up = fh.product_memory_check(_record(oldest_hours=None, lines=0), T, NOW)

    assert behind.status == fh.WARN and caught_up.status == fh.OK
    assert caught_up.since is None and caught_up.value["unread_lines"] == 0


def test_a_pass_that_stopped_measuring_is_a_warning_of_its_own():
    check = fh.product_memory_check(
        _record(oldest_hours=None, lines=0, measured_hours=40), T, NOW)

    assert check.status == fh.WARN and "has not run since" in check.said


def test_the_answer_carries_no_word_anybody_said():
    check = fh.product_memory_check(_record(oldest_hours=30), T, NOW)

    assert set(check.value) == {"product", "unread_lines", "unread_chars", "conversations",
                                "behind_s", "oldest_unread_at", "measured_at"}


def test_the_whole_answer_reads_the_record_the_pass_wrote(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.product import remember

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    project = SimpleNamespace(name="acme", product=SimpleNamespace(enabled=True),
                              repo_path="/t", docs_repo="acme/docs")
    monkeypatch.setattr(remember, "lag_path", lambda p: tmp_path / remember.LAG_FILE)
    assert fh._read_product_memory(project) == {}

    remember.note_lag(project, remember.Behind(lines=7, chars=900, conversations=1,
                                               oldest=(NOW - timedelta(hours=30)).isoformat()),
                      now=NOW)

    held = fh._read_product_memory(project)
    assert fh.product_memory_check(held, T, NOW).status == fh.WARN
    assert fh._read_product_memory(SimpleNamespace(name="x", product=None)) is None


def test_the_record_is_kept_beside_the_products_index_and_read_back(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.product import remember
    from beeverforge.product.index.store import index_path
    from beeverforge.product.key import product_key

    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    project = SimpleNamespace(name="acme", product=SimpleNamespace(enabled=True,
                                                                  docs_repo="acme/docs"))
    remember.note_lag(project, remember.Behind(lines=3, chars=90, conversations=1,
                                               oldest=NOW.isoformat()), now=NOW)

    path = remember.lag_path(project)
    assert path.parent == index_path(product_key(project)).parent and path.exists()
    assert remember.read_lag(project)["lines"] == 3
