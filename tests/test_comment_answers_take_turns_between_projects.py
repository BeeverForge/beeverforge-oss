"""Comment answers take turns between projects, and a person is told the truth about the wait.

SEEN ON A DEPLOYMENT, with two projects and forty questions (none lost, none answered twice):

  * twelve questions on one project, and one on another written eight seconds later: the other
    project's question was answered LAST, after 197 seconds. The pace was handed out as minutes
    the moment a comment was read, first come first served, so the burst already held the next
    three minutes when the question arrived;
  * people were told "about 5 minutes" to "about 8" for answers that came in six seconds to three
    minutes: a fixed five was added to every wait;
  * "your answer is delayed, N answers are ahead of yours" was said to nobody in forty comments:
    it needed four answers being worked out at one time, which the pace never reaches;
  * under a project's limit of answers waiting at once, the comments held on their cards heard
    nothing until their answer was started, and two of them were answered 36 seconds before a
    comment written before them.

THE RULES:
  * the next turn goes to the project that has waited longest since its last answer, arrival order
    inside a project: a burst on one project delays another project's first question by one
    answer, never by the burst;
  * the turn is taken when it comes, at the deployment's pace, and never handed out ahead;
  * the wait a person is told is counted from what is ahead, and no number when nothing is;
  * a person whose answer will not start in the next round is told ONCE how many are ahead;
  * a comment a project's limit holds keeps its place, is told at once, and holds nobody else.

The look that starts the answers and the limit itself, on a real engine, are in
`test_waiting_comments_get_the_room_in_turn.py`.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import asyncio

import pytest

from beeverforge.techlead import comment_room, comment_watch, comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    _tracker,
    deployment,
)

#: The seconds between two turns of the pace.
TURN = 60 / comments.PER_MINUTE


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _line() -> tuple[comment_room.Room, _Clock]:
    """The worker's own line (`comments.the_line`), on a clock the test moves."""
    clock = _Clock()
    return comments.the_line(clock), clock


def _lived(line, clock, written: list[tuple[float, str, str]], *, until: float = 600.0,
           asks_every: float = 10.0, answer_takes: float = 10.0,
           held_until: dict[str, float] | None = None) -> dict[str, float]:
    """The line lived second by second, as the workflows live it: each comment stands in it when
    it is read (`written`: second, project, comment), asks for its turn at once and then every
    `asks_every` seconds, and its answer takes `answer_takes`. `held_until`: the comments their
    project's limit keeps on their cards, and the second their workflow is started at last.
    Returns the second each answer started."""
    held_until = held_until or {}
    started: dict[str, float] = {}
    asks_at: dict[str, float] = {}
    ends: list[float] = []
    while clock.now <= until and len(started) < len(written):
        for end in [e for e in ends if e <= clock.now]:
            ends.remove(end)
            line.leave(took=answer_takes)
        for at, project, comment in written:
            if at == clock.now:
                line.arrive(project, comment, held=comment in held_until)
                asks_at[comment] = held_until.get(comment, at)
            elif comment in held_until and comment not in started and at < clock.now \
                    and clock.now < held_until[comment] and clock.now % 60 == 0:
                line.arrive(project, comment, held=True)     # each look says it is still held
        for _at, project, comment in written:
            if comment in started or asks_at.get(comment, until + 1) > clock.now:
                continue
            asks_at[comment] = clock.now + asks_every
            if line.enter(project, comment) is None:
                started[comment] = clock.now
                ends.append(clock.now + answer_takes)
        clock.now += 1.0
    return started


BURST = [(0.0, "a", f"a{n}") for n in range(12)]


# ── projects take turns ────────────────────────────────────────────────────────────────────────

def test_another_projects_question_after_a_burst_waits_for_one_answer_not_for_the_burst():
    """THE CASE SEEN: twelve questions on one project, and another project's one question eight
    seconds later. It takes the next turn there is — behind the four already being answered when
    it was written, before the eight of the burst still waiting."""
    line, clock = _line()
    started = _lived(line, clock, [*BURST, (8.0, "b", "b0")])
    assert len(started) == 13, "a question was lost"
    order = sorted(started, key=started.get)
    assert order[:4] == ["a0", "a1", "a2", "a3"] and order[4] == "b0", order
    assert started["b0"] <= 8 + TURN + 10, f"it waited {started['b0'] - 8:.0f}s for its turn"
    # ...and the burst is delayed by that one answer, no more: its own order holds
    assert [c for c in order if c != "b0"] == [c for _at, _p, c in BURST]
    # WITHOUT THE BURST it would have started at once; with it, one turn of the pace later
    alone_line, alone_clock = _line()
    alone = _lived(alone_line, alone_clock, [(8.0, "b", "b0")])
    assert started["b0"] - alone["b0"] <= TURN + 10


def test_a_later_question_of_another_project_is_never_behind_what_was_written_before_it():
    """Whenever it is written during the burst, the other project's question starts before every
    comment of the burst that had not started yet."""
    for written_at in (1.0, 8.0, 20.0, 47.0, 95.0):
        line, clock = _line()
        started = _lived(line, clock, [*BURST, (written_at, "b", "b0")])
        behind = [c for _at, _p, c in BURST if started[c] > written_at + 10 + TURN]
        assert all(started["b0"] <= started[c] for c in behind), (written_at, started)


def test_two_projects_writing_together_alternate_from_the_first_turn():
    line, clock = _line()
    both = [(0.0, "a", f"a{n}") for n in range(6)] + [(0.0, "b", f"b{n}") for n in range(3)]
    started = _lived(line, clock, both)
    order = sorted(started, key=started.get)
    # the turns there are at the first instant go to the first of the line, whoever asks first:
    # the other project's first question is among them, never behind the larger project's fifth
    assert "b0" in order[:4], order
    # ...and from then on a turn comes one at a time, to the project answered least recently
    assert order[4:] == ["a3", "b1", "a4", "b2", "a5"], order


def test_three_projects_each_get_the_turn_they_waited_longest_for():
    """Round robin is by who was answered least recently, not by who asks at the right second."""
    line, clock = _line()
    for n in range(4):
        assert line.enter("a", f"a{n}") is None
        line.leave(took=1.0)
    for project in ("a", "b", "c"):
        for n in (7, 8):
            line.arrive(project, f"{project}{n}")
    given = []
    for _ in range(6):
        clock.now += TURN
        # everybody asks, the last project first: the order is the line's, not the asking's
        got = [(p, f"{p}{n}") for p in ("c", "b", "a") for n in (8, 7)
               if (p, f"{p}{n}") not in given and line.enter(p, f"{p}{n}") is None]
        assert len(got) == 1, "one turn, one answer"
        given += got
        line.leave(took=1.0)
    assert [c for _p, c in given] == ["b7", "c7", "a7", "b8", "c8", "a8"]


# ── arrival order ──────────────────────────────────────────────────────────────────────────────

def test_arrival_is_the_look_that_read_the_comment_not_the_ask_that_came_first():
    """The look says the comments arrived, in the order they were written (`arrive`); their
    workflows ask in whatever order the engine runs them."""
    line, clock = _line()
    for n in range(8):
        line.arrive("a", f"a{n}")
    served = []
    for _ in range(12):
        for n in reversed(range(8)):          # the last written asks first, every time
            if f"a{n}" not in served and line.enter("a", f"a{n}") is None:
                served.append(f"a{n}")
                line.leave(took=1.0)
        clock.now += TURN
    assert served[4:] == [f"a{n}" for n in range(4, 8)], "one at a time, in the order written"
    assert sorted(served[:4]) == ["a0", "a1", "a2", "a3"], "the first four have the first turns"


def test_a_comment_held_by_its_projects_limit_keeps_its_place_and_holds_nobody_else():
    """THE SLIP SEEN (36 seconds): a limit of five, twelve comments. The sixth and seventh, held on
    their cards and started by the next look, were answered before the fifth, which had been
    handed "wait one minute" when it was read. In the line the held ones stand where they were
    written, and are passed over until their workflow asks — another project is never made to wait
    for one project's limit."""
    line, clock = _line()
    written = [(0.0, "a", f"a{n}") for n in range(8)] + [(2.0, "b", "b0")]
    held = {"a5": 24.0, "a6": 24.0, "a7": 84.0}       # started by the looks that found room
    started = _lived(line, clock, written, held_until=held)
    order = sorted(started, key=started.get)
    assert [c for c in order if c.startswith("a")] == [f"a{n}" for n in range(8)], order
    assert order.index("b0") == 4, "the other project's question took the first turn there was"
    # a held comment that is first of the line does not keep the turn from the one behind it
    alone, clock = _line()
    for n in range(4):
        assert alone.enter("a", f"x{n}") is None
        alone.leave(took=1.0)
    alone.arrive("a", "held", held=True)
    alone.arrive("b", "b0")
    alone.arrive("a", "later")
    clock.now += 2 * TURN
    assert alone.place("a", "later")[0] > alone.place("a", "held")[0], "it kept its place"
    assert alone.waits("a", "later") is None and alone.waits("b", "b0") is None
    # ...and once its workflow asks, it is before the one written after it
    assert alone.enter("a", "held") is None
    assert alone.enter("b", "b0") is None
    assert alone.enter("a", "later") is not None, "two turns, and it took one it was not next for"


def test_a_held_comment_no_look_says_is_still_held_leaves_the_line():
    line, clock = _line()
    line.arrive("a", "held", held=True)
    line.arrive("a", "next")
    assert line.place("a", "next")[0] == 1
    clock.now += 61
    line.arrive("a", "next")                    # still asking
    assert line.place("a", "next")[0] == 1, "one look late is not gone: the look is every minute"
    clock.now += 60 * comment_room.HELD_LAPSES
    line.arrive("a", "next")
    assert line.place("a", "next")[0] == 0


def test_a_comment_told_its_place_long_after_it_was_read_still_has_one():
    """The acknowledgement of a comment may come late (a tracker that blinked, tried again): the
    comment is told its place then, held or not, and never an error for having waited."""
    line, clock = _line()
    line.arrive("a", "read long ago")
    line.arrive("a", "held long ago", held=True)
    clock.now += 60 * comment_room.HELD_LAPSES + 61
    assert line.place("a", "held long ago")[0] == 0, "it does not lapse under the read itself"
    # one that had left the line meanwhile stands in it again, at the end
    assert line.place("a", "read long ago")[0] == 1


def test_asking_whether_it_is_its_turn_takes_nothing():
    """`waits` is what `enter` would answer: the many asks of a long line read the line alone."""
    line, clock = _line()
    for n in range(4):
        assert line.waits("a", f"a{n}") is None
    for n in range(4):
        assert line.enter("a", f"a{n}") is None, "an ask that took nothing used up a turn"
    assert line.waits("a", "a4") == 4 and line.enter("a", "a4") == 4
    clock.now += TURN
    for _ in range(4):
        line.leave()
    assert line.waits("a", "a4") is None and line.waits("a", "a4") is None
    assert line.enter("a", "a4") is None


# ── the wait that is told ──────────────────────────────────────────────────────────────────────

def test_the_wait_is_counted_from_what_is_ahead_and_what_answers_took():
    line, _clock = _line()
    for n in range(12):
        line.arrive("a", f"a{n}")
    each = comment_room.ANSWER_SECONDS
    assert line.place("a", "a0") == (0, each), "nothing ahead: its own answer, and no wait"
    assert line.place("a", "a3") == (3, each), "the fourth has a turn now too"
    # the fifth waits for the first turn of the pace, or for one of the four ahead to end
    assert line.place("a", "a4") == (4, max(TURN, each) + each)
    # the twelfth: eight turns of the pace after the four there are
    assert line.place("a", "a11") == (11, 8 * TURN + each)
    # what the last answers took here is what the next person is told
    for n in range(4):
        assert line.enter("a", f"a{n}") is None
    for _ in range(4):
        line.leave(took=10.0)
    ahead, seconds = line.place("a", "a11")
    assert ahead == 7 and seconds == 8 * TURN + 10.0
    # a try that failed, or a comment that turned out answered, says nothing of how long one takes
    line.leave()
    assert line.place("a", "a11") == (7, 8 * TURN + 10.0)


def test_the_seconds_told_are_what_the_line_then_lives():
    """Lived at the pace with answers of ten seconds, no comment of a burst of twelve starts later
    than it was told, and none is told more than a minute over what it lived."""
    line, clock = _line()
    for _ in range(4):
        line.leave(took=10.0)                   # this worker has measured answers of ten seconds
    told = {}
    for _at, project, comment in BURST:
        line.arrive(project, comment)
    for _at, project, comment in BURST:
        told[comment] = line.place(project, comment)[1]
    started = _lived(line, clock, BURST)
    for comment, at in started.items():
        answered = at + 10.0
        assert answered <= told[comment] + 20.0, (comment, answered, told[comment])
        assert told[comment] <= answered + 60.0, (comment, answered, told[comment])
    # SEEN: told 5, 6, 7 and 8 minutes for answers after 6 to 200 seconds
    assert max(told.values()) <= 180


@pytest.fixture
def a_comment(deployment, monkeypatch):
    """One comment a person wrote on a card of `acme`, and the worker's own line on a clock."""
    from tests.test_a_persons_comment_starts_its_own_answer import _card

    line, clock = _line()
    monkeypatch.setattr(comments, "_ROOM", line)
    tracker = _tracker(deployment)
    comment_watch.forget()

    def written(words: str = "Is this next?"):
        card = _card(deployment)
        tracker.say(card, words, author=ASKER)
        one = next(c for c in comment_watch.new(deployment, tracker).comments if c.card == card)
        return card, one

    yield deployment, tracker, written, line, clock
    comment_watch.forget()


def _notes(tracker, card: str) -> list[str]:
    return [comments.without_marks(c.body) for c in tracker.comments(card)
            if comments.is_a_reply(c.body)]


def test_with_nothing_ahead_the_person_is_told_no_number(a_comment):
    deployment, tracker, written, _line, _clock = a_comment
    card, one = written()
    assert comments.acknowledge(deployment, tracker, card, one.id) is True
    [said] = _notes(tracker, card)
    assert said == f"I read your comment on #{card}. The answer comes here, on this card, shortly."
    assert not any(ch.isdigit() for ch in said.replace(f"#{card}", "")), "a number was promised"


def test_a_few_ahead_is_about_a_minute_and_no_count(a_comment):
    deployment, tracker, written, line, _clock = a_comment
    for n in range(comments.PER_MINUTE - 1):
        line.arrive("other", f"x{n}")
    card, one = written()
    assert comments.acknowledge(deployment, tracker, card, one.id) is True
    [said] = _notes(tracker, card)
    assert said == (f"I read your comment on #{card}. The answer comes here, on this card, in "
                    f"about a minute.")
    assert "comment-delayed" not in tracker.comments(card)[-1].body


def test_a_person_whose_answer_is_delayed_is_told_once_how_many_are_ahead(a_comment):
    """THE LINE SAID TO NOBODY IN FORTY COMMENTS. Nine answers ahead, across projects: told in the
    acknowledgement, with the count and minutes counted from them — and never a second time when
    the workflow then finds it is not its turn."""
    deployment, tracker, written, line, _clock = a_comment
    for n in range(6):
        line.arrive("other", f"x{n}")
    for n in range(3):
        line.arrive("third", f"y{n}")
    card, one = written()
    # round robin: the six of one project and the three of another are before its own first...
    line.arrive(deployment.name, "an earlier comment of its own project")
    assert comments.acknowledge(deployment, tracker, card, one.id) is True
    [said] = _notes(tracker, card)
    # ...but only what the turn order puts ahead is counted: its own project's earlier comment,
    # and the first of each other project — the rest of theirs come after it
    ahead = line.place(deployment.name, one.id)[0]
    assert ahead == 5, "other, third, its own earlier one, then other and third again"
    assert said == (f"I read your comment on #{card}. {ahead} answers are ahead of yours. The "
                    f"answer comes here, on this card, in about a minute.")
    # TOLD ONCE: the workflow's own line for a comment that finds it is not its turn is not added
    assert comments.say_it_is_delayed(deployment, tracker, card, one.id, ahead) is False
    assert comments.acknowledge(deployment, tracker, card, one.id) is False
    assert len(_notes(tracker, card)) == 1
    assert sum("answers are ahead" in note for note in _notes(tracker, card)) == 1


def test_the_minutes_told_grow_with_what_is_ahead_and_are_never_a_fixed_five(a_comment):
    deployment, tracker, written, line, _clock = a_comment
    told = []
    for n in range(12):
        card, one = written(f"Question {n}: is this next?")
        line.arrive(deployment.name, one.id)
        comments.acknowledge(deployment, tracker, card, one.id)
        [said] = _notes(tracker, card)
        told.append(said.split("on this card, ")[1])
    # SEEN: "about 5 minutes" for the first four, then 6, 7 and 8, for answers that came after 6
    # seconds to 3 minutes. Counted: the turns of the pace ahead of it, and its own answer
    assert told[0] == "shortly."
    assert told[1:6] == ["in about a minute."] * 5
    assert told[6:10] == ["in about 2 minutes."] * 4
    assert told[10:] == ["in about 3 minutes."] * 2
    counted = [n for n in range(12)
               if f"{n} answers are ahead of yours." in _notes(tracker, str(n + 1))[0]]
    assert counted == list(range(comments.PER_MINUTE, 12)), "who is delayed is told how many"


def test_the_delay_is_told_in_the_persons_language(a_comment):
    deployment, tracker, written, line, _clock = a_comment
    for n in range(9):
        line.arrive("other", f"x{n}")
        line.arrive("third", f"y{n}")
        line.arrive(deployment.name, f"z{n}")
    card, one = written("Pode começar o cartão, por favor, já está tudo decidido.")
    comments.acknowledge(deployment, tracker, card, one.id)
    [said] = _notes(tracker, card)
    assert said.startswith(f"Li o seu comentário no #{card}. Há 27 respostas à frente da sua. "
                           f"A resposta chega aqui, neste cartão, em cerca de ")
    assert said.endswith(" minutos.")


def test_a_comment_that_starts_within_the_minute_is_not_called_delayed(a_comment):
    """What the workflow is handed when it is not its turn yet: a count only for a comment that is
    delayed, so "your answer is delayed" is never written under "in about a minute"."""
    deployment, tracker, written, line, clock = a_comment
    assert comments.delayed(comments.PER_MINUTE - 1) is False
    assert comments.delayed(comments.PER_MINUTE) is True
    for n in range(4):
        assert line.enter("other", f"x{n}") is None          # the minute's turns are taken
        line.leave(took=1.0)
    card, one = written()
    # first of the line, waiting for the next turn of the pace: nothing is ahead
    assert comments.not_its_turn(deployment.name, one.id) == {"state": comments.BUSY, "ahead": 0}
    assert comments.answer(deployment, tracker, card, one.id) == {"state": comments.BUSY,
                                                                 "ahead": 0}
    # three ahead of it start within the minute, as it does: still no count; four is a delay
    assert line.waits(deployment.name, "a later comment of its own project") == 1
    assert comments._busy(comments.PER_MINUTE - 1) == {"state": comments.BUSY, "ahead": 0}
    assert comments._busy(comments.PER_MINUTE) == {"state": comments.BUSY,
                                                  "ahead": comments.PER_MINUTE}
    clock.now += TURN
    assert comments.not_its_turn(deployment.name, one.id) is None, "its turn came"
    assert comments.not_its_turn(deployment.name, one.id) is None, "asking took the turn"
    assert comments.answer(deployment, tracker, card, one.id)["state"] == comments.DONE


# ── the look ───────────────────────────────────────────────────────────────────────────────────

class _Engine:
    """Enough of the engine's client for one look: it records what was started."""

    def __init__(self) -> None:
        self.started: list = []

    async def start_workflow(self, _name, inp, **_kw) -> None:
        self.started.append(inp)


def test_the_look_says_who_arrived_in_the_order_written_and_hands_out_no_minutes(a_comment,
                                                                                monkeypatch):
    """Twelve comments and a limit of five: every one stands in the line as written — the seven
    held too — the five started carry no wait of their own, and the seven held are told at once."""
    import os

    import yaml

    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import card_comments
    from beeverforge.util.bounded import BoundedDict

    deployment, tracker, written, line, clock = a_comment
    path = os.environ["BEEVERFORGE_REGISTRY"]
    raw = yaml.safe_load(open(path))
    raw["projects"]["acme"]["comments_waiting_cap"] = 5
    yaml.safe_dump(raw, open(path, "w"))
    project = ProjectRegistry().get("acme")
    monkeypatch.setattr(card_comments, "_STARTED", None)
    monkeypatch.setattr(card_comments, "_RUNNING", BoundedDict(8))
    monkeypatch.setattr(card_comments, "_HELD_TOLD", BoundedDict(64))
    monkeypatch.setattr(card_comments.activity, "logger", card_comments.comments.log)
    asked = [written(f"Question {n}: is this next?") for n in range(12)]
    comment_watch.forget()
    engine = _Engine()

    assert asyncio.run(card_comments._answers_of(engine, project)) == "acme: 5"
    assert [inp.comment for inp in engine.started] == [one.id for _card, one in asked[:5]]
    assert all(inp.wait == 0 for inp in engine.started), "a minute was handed out ahead"
    assert len(line._waiting) == 12, "a comment the look read does not stand in the line"
    assert [line.place("acme", one.id)[0] for _card, one in asked] == list(range(12))
    # the seven held: told at once, each with how many are ahead; the five started are told by
    # their own workflow, which this look did not run
    for n, (card, _one) in enumerate(asked):
        notes = _notes(tracker, card)
        if n < 5:
            assert notes == []
        else:
            assert len(notes) == 1 and f"{n} answers are ahead of yours." in notes[0], notes
    # the next look: still held, not told twice, and nothing started over the limit

    async def still_running(_client, _project) -> int:
        return 0

    monkeypatch.setattr(card_comments, "_room_for_more", still_running)
    assert asyncio.run(card_comments._answers_of(engine, project)) == "acme: 0"
    assert len(engine.started) == 5
    assert all(len(_notes(tracker, card)) == 1 for card, _one in asked[5:])
    # THE SEVEN STAND IN THE LINE AS HELD: once the five started have had their turns, a turn
    # that comes is not kept for a comment that has no workflow to take it
    for _card, one in asked[:5]:
        while line.enter("acme", one.id) is not None:
            clock.now += TURN
        line.leave(took=1.0)
    clock.now += TURN
    assert line.waits("acme", "a comment written now") is None, "a held comment kept the turn"
    assert line.place("acme", "a comment written now")[0] == 7, "…and they kept their places"


# ── told once, whatever overlaps ───────────────────────────────────────────────────────────────

def _slow_post(monkeypatch, *, fail_first: bool = False) -> list[str]:
    """The board's post made slow (the window two overlapping looks fell in) and counted."""
    import time

    posted: list[str] = []
    real = comments._post
    failed: list[bool] = []

    def post(project, tracker, card, text):
        time.sleep(0.15)
        if fail_first and not failed:
            failed.append(True)
            raise RuntimeError("the board refused")
        posted.append(text)
        real(project, tracker, card, text)

    monkeypatch.setattr(comments, "_post", post)
    return posted


def _held_world(a_comment, monkeypatch, how_many: int):
    import os

    import yaml

    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import card_comments
    from beeverforge.util.bounded import BoundedDict

    deployment, tracker, written, _line, _clock = a_comment
    path = os.environ["BEEVERFORGE_REGISTRY"]
    raw = yaml.safe_load(open(path))
    raw["projects"]["acme"]["comments_waiting_cap"] = 1
    yaml.safe_dump(raw, open(path, "w"))
    project = ProjectRegistry().get("acme")
    monkeypatch.setattr(card_comments, "_STARTED", None)
    monkeypatch.setattr(card_comments, "_RUNNING", BoundedDict(8))
    monkeypatch.setattr(card_comments, "_HELD_TOLD", BoundedDict(64))
    monkeypatch.setattr(card_comments.activity, "logger", card_comments.comments.log)
    asked = [written(f"Question {n}: is this next?") for n in range(how_many)]
    return project, tracker, asked, [one for _card, one in asked[1:]], card_comments


def test_two_looks_that_overlap_tell_each_held_comment_once(a_comment, monkeypatch):
    """SEEN: two looks 70 ms apart told six of seven held comments twice, with the same words."""
    project, tracker, asked, held, card_comments = _held_world(a_comment, monkeypatch, 4)
    posted = _slow_post(monkeypatch)
    asked_to_tell: list[str] = []
    real_acknowledge = comments.acknowledge

    def counting(project, tracker, card, ident):
        asked_to_tell.append(ident)
        return real_acknowledge(project, tracker, card, ident)

    monkeypatch.setattr(comments, "acknowledge", counting)

    async def two_looks():
        await asyncio.gather(card_comments._tell_the_held(project, tracker, held),
                             card_comments._tell_the_held(project, tracker, held))

    asyncio.run(two_looks())
    assert len(posted) == len(held)
    assert all(len(_notes(tracker, card)) == 1 for card, _one in asked[1:])
    assert sorted(asked_to_tell) == sorted(one.id for one in held), "a look told what was claimed"


def test_a_held_comment_whose_post_failed_is_told_by_the_next_look(a_comment, monkeypatch):
    project, tracker, asked, held, card_comments = _held_world(a_comment, monkeypatch, 2)
    posted = _slow_post(monkeypatch, fail_first=True)
    asyncio.run(card_comments._tell_the_held(project, tracker, held))
    assert posted == [] and _notes(tracker, asked[1][0]) == []
    asyncio.run(card_comments._tell_the_held(project, tracker, held))
    assert len(_notes(tracker, asked[1][0])) == 1, "the claim of a failed post was never given back"
    asyncio.run(card_comments._tell_the_held(project, tracker, held))
    assert len(_notes(tracker, asked[1][0])) == 1


def test_an_ordinary_acknowledgement_under_overlap_is_told_once(a_comment, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    deployment, tracker, written, _line, _clock = a_comment
    card, one = written()
    posted = _slow_post(monkeypatch)
    with ThreadPoolExecutor(4) as pool:
        said = list(pool.map(lambda _n: comments.acknowledge(deployment, tracker, card, one.id),
                             range(4)))
    assert said.count(True) == 1 and len(posted) == 1
    assert len(_notes(tracker, card)) == 1


def test_a_failed_acknowledgement_gives_the_comment_back(a_comment, monkeypatch):
    deployment, tracker, written, _line, _clock = a_comment
    card, one = written()
    _slow_post(monkeypatch, fail_first=True)
    with pytest.raises(RuntimeError):
        comments.acknowledge(deployment, tracker, card, one.id)
    assert comments.acknowledge(deployment, tracker, card, one.id) is True


def test_a_look_that_finds_one_running_waits_for_it(monkeypatch):
    """Two activities of the look started together never read at the same time."""
    import time

    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import activities, card_comments

    inside, most = [0], [0]

    async def answers(_client, _project) -> str:
        inside[0] += 1
        most[0] = max(most[0], inside[0])
        await asyncio.sleep(0.05)
        inside[0] -= 1
        return "x"

    class _Reg:
        def list(self):
            return [type("P", (), {"name": "acme"})()]

    monkeypatch.setattr(activities, "engine_client", lambda: None)
    monkeypatch.setattr(ProjectRegistry, "list", lambda _self: _Reg().list())
    monkeypatch.setattr(card_comments.comments, "answered_here", lambda _p: True)
    monkeypatch.setattr(card_comments, "_answers_of", answers)

    async def both():
        t = time.monotonic()
        await asyncio.gather(card_comments.read_card_comments(), card_comments.read_card_comments())
        return time.monotonic() - t

    assert asyncio.run(both()) >= 0.1 and most[0] == 1
