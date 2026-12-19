"""The role's memory of its people and product keeps up with a conversation that grows faster than
one pass reads (a conversation of 2.5 million characters in 18 days left the memory ten days
behind, with 1.55 million characters unread).

  1. a conversation of 1.5 million characters is read span after span, oldest first, in a bounded
     number of passes, and the marks are the end of each span read - nothing twice, nothing lost;
  2. a conversation in use is read up to the quiet time, never skipped whole;
  3. a reading that fails in the middle leaves the later spans of that conversation unread, and the
     next pass goes on from the last mark;
  4. a model that is paused or out of usage ends the pass quietly, and says no further pass would
     read;
  5. the pass says whether a further one would read (what the tick asks), and keeps how far behind
     the memory stands for the health answer - in numbers.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta

import pytest

from beeverforge.memory import people, recall

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
ROOM = "acme"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("BEEVERFORGE_CONVERSATION_RETENTION_DAYS", raising=False)
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)
    return tmp_path


@pytest.fixture
def project(home):
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef

    return Project(name="acme", repo_path="/t", language="en",
                   tracker=ProviderRef(kind="github", repo="a/b"),
                   forge=ProviderRef(kind="github", repo="a/b"),
                   product=ProductConfig(docs_repo="acme/docs", agent_name="Clara",
                                         admins=["boss"], engineers=["eva"]))


def _conversation(*, lines: int, chars: int, newest_minutes_ago: float, where: str = ROOM,
                  step_minutes: float = 10.0):
    """`lines` lines of `chars` characters each, alternating a person and the role, the newest said
    `newest_minutes_ago` ago and each one `step_minutes` before the next."""
    out = []
    for n in range(lines):
        ago = newest_minutes_ago + (lines - 1 - n) * step_minutes
        out.append(recall.Said(
            id=f"{where}:{n:05d}", ts=(NOW - timedelta(minutes=ago)).isoformat(),
            store=recall.CONVERSATION, where=where, role="person" if n % 2 == 0 else "agent",
            actor="ana" if n % 2 == 0 else "", text=(f"line {n} " + "x" * chars)[:chars]))
    return out


class _Reads:
    """A rememberer that nothing is learned from, and that says what it was handed. `fail_at` makes
    its Nth reading (from 1) answer `error`."""

    def __init__(self, *, fail_at: int = 0, error: str = "the model did not answer"):
        self.spans: list = []
        self.fail_at, self.error = fail_at, error

    def remember(self, span):
        from beeverforge.product.remember import Remembered

        self.spans.append(span)
        if len(self.spans) == self.fail_at:
            return Remembered(error=self.error)
        return Remembered(nothing=True, by="stub/model")


def _marks(project) -> dict[str, str]:
    return dict(people.state(project).spans)


def _digest(where: str) -> str:
    from beeverforge.product.index.items import conversation_digest

    return conversation_digest(where)


def test_a_conversation_of_one_and_a_half_million_characters_is_read_in_a_bounded_number_of_passes(
        home, project):
    from beeverforge.product import remember

    # 750 lines of 2,000 characters: 1.5 million, all of it older than the quiet time
    said = _conversation(lines=750, chars=2000, newest_minutes_ago=120)
    model = _Reads()
    passes = 0
    while True:
        passes += 1
        report = remember.run(project, said=said, rememberer=model, now=NOW)
        if not report.more:
            break
        assert passes < 20, "the memory does not catch up"

    # each span is at most 40,000 characters: 1.5 million take 38 readings, five to a pass
    assert len(model.spans) == 38 and passes == 8
    heard = [line.ts for span in model.spans for line in span.lines]
    assert heard == sorted(heard) and len(heard) == len(set(heard)) == 750, (
        "oldest first, nothing twice, nothing lost")
    for before, after in zip(model.spans, model.spans[1:], strict=False):
        assert before.until < after.since
    assert _marks(project)[_digest(ROOM)] == said[-1].ts
    assert remember.run(project, said=said, rememberer=model, now=NOW).read == 0


def test_a_single_line_over_the_size_of_a_span_is_read_and_does_not_block_its_conversation(
        home, project):
    from beeverforge.product import remember

    said = _conversation(lines=4, chars=500, newest_minutes_ago=120)
    said[0] = dataclasses.replace(said[0], text="y" * 50_000)
    model = _Reads()

    report = remember.run(project, said=said, rememberer=model, now=NOW)

    assert report.read >= 1, "a line past the size of a span blocked its conversation"
    assert _marks(project)[_digest(ROOM)] == said[-1].ts


def test_a_conversation_in_use_is_read_up_to_the_quiet_time_and_never_skipped_whole(home, project):
    from beeverforge.product import remember

    # the newest line was said five minutes ago, and the lines before it are hours old
    said = _conversation(lines=40, chars=400, newest_minutes_ago=5, step_minutes=15)
    model = _Reads()

    report = remember.run(project, said=said, rememberer=model, now=NOW)

    assert report.read >= 1, "a busy conversation was skipped whole"
    read_to = _marks(project)[_digest(ROOM)]
    assert read_to < (NOW - timedelta(minutes=30)).isoformat()
    newest_old_enough = max(s.ts for s in said
                            if s.ts < (NOW - timedelta(minutes=30)).isoformat())
    assert read_to == newest_old_enough, "read up to the quiet time, not short of it"
    assert all(line.ts <= newest_old_enough for span in model.spans for line in span.lines)
    again = remember.run(project, said=said, rememberer=model, now=NOW)
    assert again.read == 0 and not again.more


def test_a_reading_that_fails_in_the_middle_loses_nothing_and_the_next_pass_goes_on(home, project):
    from beeverforge.product import remember

    said = _conversation(lines=100, chars=2000, newest_minutes_ago=120)
    model = _Reads(fail_at=2)

    first = remember.run(project, said=said, rememberer=model, now=NOW, limit=5)

    assert first.read == 1 and len(first.unread) == 1
    assert len(model.spans) == 2, "a span after the one that failed was read past it"
    mark = _marks(project)[_digest(ROOM)]
    assert mark == model.spans[0].until
    assert not first.more or first.read > 0

    later = _Reads()
    remember.run(project, said=said, rememberer=later, now=NOW, limit=50)

    assert later.spans[0].since > mark and later.spans[0].after == mark
    heard = [line.ts for span in [*model.spans[:1], *later.spans] for line in span.lines]
    assert len(heard) == len(set(heard)) == 100, "the failed span was read again, once, and no more"


def test_a_model_that_is_paused_or_out_of_usage_ends_the_pass_quietly(home, project, caplog):
    from beeverforge.product import remember

    said = _conversation(lines=100, chars=2000, newest_minutes_ago=120)
    model = _Reads(fail_at=2, error="the model did not answer (You've hit your session limit)")

    report = remember.run(project, said=said, rememberer=model, now=NOW, limit=5)

    assert report.paused and not report.more
    assert len(model.spans) == 2, "the pass went on asking a model that is out of usage"
    assert "the model is paused" in report.sentence()
    assert _marks(project)[_digest(ROOM)] == model.spans[0].until

    # the next tick goes on from the last mark, once the model answers
    later = _Reads()
    assert remember.run(project, said=said, rememberer=later, now=NOW, limit=50).read > 0
    assert _marks(project)[_digest(ROOM)] == said[-1].ts


def test_a_conversation_that_cannot_be_read_does_not_keep_the_tick_busy(home, project):
    from beeverforge.product import remember

    said = _conversation(lines=20, chars=2000, newest_minutes_ago=120)
    report = remember.run(project, said=said, rememberer=_Reads(fail_at=1), now=NOW)

    assert report.read == 0 and report.behind_lines == 20 and not report.more


def test_the_pass_keeps_how_far_behind_the_memory_stands_in_numbers(home, project):
    from beeverforge.product import remember

    said = _conversation(lines=100, chars=2000, newest_minutes_ago=120)
    remember.run(project, said=said, rememberer=_Reads(), now=NOW, limit=2)

    held = remember.read_lag(project)
    assert held["lines"] > 0 and held["chars"] == held["lines"] * 2000
    assert held["conversations"] == 1 and held["oldest"] > said[0].ts
    assert set(held) == {"shape", "at", "lines", "chars", "conversations", "oldest", "told"}, (
        "numbers and times: never a line of what was said")
    assert "line 1" not in json.dumps(held)

    remember.run(project, said=said, rememberer=_Reads(), now=NOW, limit=50)
    done = remember.read_lag(project)
    assert done["lines"] == 0 and done["oldest"] == ""


def test_the_helpers_take_the_prefix_before_the_cutoff_and_the_oldest_lines_that_fit():
    from beeverforge.product import distil

    said = _conversation(lines=6, chars=100, newest_minutes_ago=0, step_minutes=10)
    cutoff = NOW - timedelta(minutes=25)
    older = distil._older_than(said, cutoff)
    assert [s.id for s in older] == [s.id for s in said[:3]], "the lines said before the cutoff"

    big = _conversation(lines=3, chars=distil.MAX_CHARS + 1, newest_minutes_ago=0)
    assert distil._chunk(big) == big[:2], "a line over the size is read with the one beside it"
    assert distil._chunk([said[0], *big]) == [said[0], big[0]], (
        "a question is never read without the long answer it got")
    assert distil._chunk(big[:1]) == big[:1], "never empty: a pass always goes on"
    assert distil._chunk(said) == said, "lines that fit are taken whole"


def _two_conversations(first_line_chars: int):
    """The first conversation (older) begins with a line of `first_line_chars` characters; the
    second is an ordinary exchange. Both are quiet."""
    first = _conversation(lines=4, chars=500, newest_minutes_ago=300, where="room-a",
                          step_minutes=1)
    first[0] = dataclasses.replace(first[0], text="y" * first_line_chars)
    second = _conversation(lines=4, chars=500, newest_minutes_ago=200, where="room-b",
                           step_minutes=1)
    return first + second


def test_a_quiet_conversation_whose_next_line_is_over_a_span_is_read_and_so_is_the_next_one(
        home, project):
    from beeverforge.product import distil

    said = _two_conversations(distil.MAX_CHARS + 1)

    found = distil.spans(project, said, distilled={}, now=NOW, quiet_hours=0.5)

    assert [s.conversation for s in found] == ["room-a", "room-b"], (
        "one long line stops neither its own conversation nor the product's others")
    assert found[0].since == said[0].ts and found[0].until == said[1].ts, (
        "the long line is read with the one beside it")


def test_lines_that_are_no_exchange_do_not_hold_their_conversation_for_ever(home, project):
    """The pass that asks for one span of a conversation: lines only the role said fill the first
    chunk, and the exchange after them is the span."""
    from beeverforge.product import distil

    said = _conversation(lines=16, chars=5000, newest_minutes_ago=300, step_minutes=1)
    for n in range(8):
        said[n] = dataclasses.replace(said[n], role="agent", actor="")

    found = distil.spans(project, said, distilled={}, now=NOW, quiet_hours=0.5)

    assert [(s.since, s.until) for s in found] == [(said[8].ts, said[15].ts)]


def test_the_same_line_is_read_by_the_memory_pass_too(home, project):
    from beeverforge.product import distil, remember

    said = _two_conversations(distil.MAX_CHARS + 1)

    found = distil.spans(project, said, distilled={}, now=NOW, quiet_hours=0.5, catch_up=5)

    assert {s.conversation for s in found} == {"room-a", "room-b"}
    room_a = [s for s in found if s.conversation == "room-a"]
    assert [(s.since, s.until) for s in room_a] == [
        (said[0].ts, said[1].ts), (said[2].ts, said[3].ts)], "the long line and then the rest"
    assert len(room_a[0].lines[0].text) > distil.MAX_CHARS, "and its words reach the model whole"
    report = remember.run(project, said=said, rememberer=_Reads(), now=NOW)
    assert _marks(project)[_digest("room-a")] == said[3].ts and report.read == 3


def test_a_chunk_in_the_middle_that_is_not_an_exchange_is_passed_over_and_the_next_is_read(
        home, project):
    from beeverforge.product import distil, remember

    # 10 lines of 5,000 characters make a span each of eight lines; the chunk in the middle holds
    # only the role's lines, so it is no exchange - and the span after it is still read
    said = _conversation(lines=24, chars=5000, newest_minutes_ago=120, step_minutes=1)
    for n in range(8, 16):
        said[n] = dataclasses.replace(said[n], role="agent", actor="")
    model = _Reads()

    found = distil.spans(project, said, distilled={}, now=NOW, quiet_hours=0.5, catch_up=5)
    assert len(found) == 2 and found[0].until < found[1].since

    report = remember.run(project, said=said, rememberer=model, now=NOW)

    assert report.read == 2 and _marks(project)[_digest(ROOM)] == said[-1].ts, (
        "the mark covers the chunk that was no exchange")
