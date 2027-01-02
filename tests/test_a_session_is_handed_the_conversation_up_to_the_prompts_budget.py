"""A session that opens on a long conversation is handed it whole, or up to the prompt's budget
with the line that says what was left out (ADR-0056); and what the person said in their other
conversations takes what the budget leaves, with its own left-out line and its 'could not be read'
line when the read fails.

The transcript store is a real sqlite file, and the messages are written through the door that
writes them (`transcript.record`); nothing of the record is stood in for.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beeverforge.memory import sealed, transcript
from beeverforge.orchestrator.context import ENV_VAR_PROMPT_BUDGET
from beeverforge.roles import recollection, session
from beeverforge.roles.running import Kept
from beeverforge.util.room import end_within, size

THREAD = "person:ana"
START = datetime(2027, 1, 1, 8, 0, tzinfo=UTC)


@pytest.fixture
def project(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setattr(sealed, "_HELD", {})
    monkeypatch.setattr(sealed, "_FAILED", {})
    return SimpleNamespace(name="acme", language="en", product=SimpleNamespace(
        conversation="session", agent_name="Nina", admins=["ana"], timezone="", docs_repo=""))


def _say(project, n: int, text: str, *, thread: str = THREAD, role: str = "person") -> str:
    at = (START + timedelta(minutes=n)).isoformat()
    return transcript.record(project, thread=thread, role=role, text=text,
                             actor="ana" if role == "person" else "", at=at, message_id=f"m{n}")


def _a_conversation(project, turns: int, each: int) -> None:
    for n in range(turns):
        _say(project, n, f"turn {n:03d} " + "w" * each,
             role="person" if n % 2 == 0 else "agent")


def _ex(project, *, text: str = "and now?", n: int = 9000):
    at = (START + timedelta(minutes=n)).isoformat()
    _say(project, n, text)
    return SimpleNamespace(project=project, thread=THREAD, channel="", user="ana", text=text,
                           module=SimpleNamespace(context=lambda: SimpleNamespace(name="Shop")),
                           message=SimpleNamespace(id=f"m{n}", context=None)), at


def _opens(project, **more) -> str:
    ex, at = _ex(project)
    return session.said_to_it(ex, Kept(session="s1"), opens=True, again=False, arrival_ts=at, **more)


def test_a_session_that_opens_on_100000_characters_is_handed_them_whole(project, monkeypatch):
    monkeypatch.delenv(ENV_VAR_PROMPT_BUDGET, raising=False)
    _a_conversation(project, turns=100, each=1_000)        # 100,000+ characters
    assert sum(len(t.text) for t in transcript.of_conversation(project, THREAD)) > 100_000

    said = _opens(project)

    assert "turn 000 " in said and "turn 099 " in said
    assert "left out" not in said.split("and now?")[0]
    assert said.count("w" * 1_000) == 100


def test_with_less_budget_it_is_handed_the_newest_up_to_it_and_the_line_that_says_so(
        project, monkeypatch):
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, "60000")
    _a_conversation(project, turns=100, each=1_000)

    said = _opens(project)

    assert "turn 099 " in said and "turn 000 " not in said
    assert "Kept " in said and "left out " in said and "earlier turn(s)" in said
    assert len(said.encode()) <= 60_000 - session.page_of(project).stat().st_size


@pytest.mark.parametrize("budget", ["off", "a lot"])
def test_with_no_budget_the_old_ceiling_stands_and_still_says_what_it_left_out(
        project, monkeypatch, caplog, budget):
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, budget)
    _a_conversation(project, turns=100, each=1_000)

    said = _opens(project)

    assert "turn 099 " in said and "turn 000 " not in said
    assert said.count("w" * 1_000) < 30 and "earlier turn(s)" in said
    assert ("BEEVERFORGE_ROOM_UNREAD" in caplog.text) is (budget == "a lot")


@pytest.mark.parametrize("budget", ["160000", "off"])
def test_a_conversation_that_cannot_be_read_is_said_to_the_session_that_opens(
        project, monkeypatch, caplog, budget):
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, budget)
    _a_conversation(project, turns=4, each=10)
    ex, at = _ex(project)

    def breaks(*_args, **_kwargs):
        raise OSError("the store is locked")

    monkeypatch.setattr(transcript, "_rows_of_conversation", breaks)
    monkeypatch.setattr(transcript, "rows", breaks)

    said = session._said_before(ex, at, None if budget == "off" else 100_000)

    assert said == "(the record could not be read just now: if it matters, ask them)"
    assert "BEEVERFORGE_ROLE_RECORD_UNREAD" in caplog.text
    # every other reader still gets an empty window, and its reply goes out
    assert transcript.recent_window(project, thread=THREAD, whole=True).turns == []
    assert transcript.recent_window(project, thread=THREAD).turns == []


def test_what_was_said_meanwhile_is_handed_whole_up_to_the_budget(project, monkeypatch):
    monkeypatch.delenv(ENV_VAR_PROMPT_BUDGET, raising=False)
    for n in range(40):
        _say(project, n, f"news {n:02d} " + "n" * 500, role="agent")
    ex, at = _ex(project)
    kept = Kept(session="s1", turn="prev", at=(START - timedelta(days=1)).isoformat())

    said = session.said_to_it(ex, kept, opens=False, again=False, arrival_ts=at)

    assert "news 00 " in said and "news 39 " in said and "left out" not in said.split("and now?")[0]

    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, str(session.page_of(project).stat().st_size + 5_000))
    short = session.said_to_it(ex, kept, opens=False, again=False, arrival_ts=at)
    assert "news 39 " in short and "news 00 " not in short
    assert recollection.LEFT_OUT in short


def _others(project, n: int, each: int) -> list[dict]:
    for k in range(n):
        _say(project, 100 + k, f"other {k:03d} " + "o" * each, thread="person:ana:2")
    return transcript.rows_of(project, "person:ana:2")


def test_the_other_conversations_take_what_the_budget_leaves_with_their_left_out_line(project):
    rows = _others(project, 60, 200)
    since = START - timedelta(days=1)

    whole, _ = recollection._said_since(rows, since, room=None)
    assert recollection.LEFT_OUT in whole and len(whole) <= recollection.ELSEWHERE + 40

    roomy, ids = recollection._said_since(rows, since, room=200_000)
    assert recollection.LEFT_OUT not in roomy and roomy.count("other ") == 60 and len(ids) == 60

    tight, _ = recollection._said_since(rows, since, room=3_000)
    assert tight.splitlines()[0] == recollection.LEFT_OUT
    assert len(tight.encode()) <= 3_000 and "other 059 " in tight and "other 000 " not in tight


def test_the_left_out_line_and_the_could_not_be_read_line_still_appear_when_a_read_fails(
        project, monkeypatch, tmp_path):
    rows = _others(project, 60, 200)
    monkeypatch.setattr(recollection, "_their_rows", lambda project, thread: rows)
    kept = dict(memory=SimpleNamespace(unread=False, block="", person_block="", product_block="",
                                       held_block="", bearing=None),
                thread=THREAD, session="s1", opens=True, last_here=START - timedelta(days=1))
    told = recollection.told(project, home=tmp_path, room=3_000, **kept)
    assert recollection.LEFT_OUT in told.text

    def fails(project, thread):
        raise OSError("the store is gone")

    monkeypatch.setattr(recollection, "_their_rows", fails)
    failed = recollection.told(project, home=tmp_path, room=3_000, **kept)
    assert recollection.UNREAD_ELSEWHERE in failed.text


def test_the_opening_record_is_not_cut_by_a_busy_product_around_it(project, monkeypatch):
    monkeypatch.delenv(ENV_VAR_PROMPT_BUDGET, raising=False)
    _a_conversation(project, turns=10, each=200)
    for n in range(400):                # 400 newer rows of other conversations: past SCAN_ROWS
        _say(project, 500 + n, f"elsewhere {n}", thread=f"person:bo{n % 7}")

    said = _opens(project)

    assert "turn 000 " in said and "turn 009 " in said and "left out" not in said.split("and now?")[0]


def test_a_long_message_said_meanwhile_keeps_its_end_when_it_alone_does_not_fit(
        project, monkeypatch):
    _say(project, 1, "start " + "m" * 20_000 + " the-end", role="agent")
    ex, at = _ex(project)
    kept = Kept(session="s1", turn="prev", at=(START - timedelta(days=1)).isoformat())
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, str(session.page_of(project).stat().st_size + 3_000))

    said = session.said_to_it(ex, kept, opens=False, again=False, arrival_ts=at)

    assert recollection.LEFT_OUT in said and "the-end" in said and "start " not in said
    assert "[2027-01-01 08:01 UTC] the platform: … m" in said


def test_the_others_take_at_most_half_of_what_the_budget_leaves_beside_the_page(
        project, monkeypatch):
    ex, _ = _ex(project)
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, "off")
    assert session._room_of_the_others(ex) is None
    page = session.page_of(project).stat().st_size
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, str(page + 10_000))
    assert session._room_of_the_others(ex) == 5_000


def test_a_real_turn_gives_the_other_conversations_their_room(tmp_path, monkeypatch):
    """`_answered` hands `recollection.told` the room of the others: without it they would be cut
    at their old 4,000 characters while the budget is set."""
    from test_a_conversation_is_one_session_that_goes_on import World

    world = World(tmp_path, monkeypatch)
    asked: list = []
    real = recollection.told

    def watching(project, **kw):
        asked.append(kw.get("room"))
        return real(project, **kw)

    monkeypatch.setattr(recollection, "told", watching)
    page = session.page_of(world.project).stat().st_size
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, str(page + 10_000))
    world.plans({"say": "Ok."})

    world.asks("hello")

    assert asked and asked[0] == 5_000


def test_a_real_turn_remembers_as_handed_what_was_told_when_the_page_took_the_room(
        tmp_path, monkeypatch):
    """`_answered` hands the message the means to tell the others again with less, and keeps the
    lines of that second telling as handed: those of the first were never read by the session."""
    from test_a_conversation_is_one_session_that_goes_on import World

    world = World(tmp_path, monkeypatch)
    told: list = []
    real = session.said_to_it

    def squeezed(ex, kept, **kw):
        first = kw["others"]
        assert first.text == kw["known"]
        less = recollection.Told(text="", handed=recollection.Handed(session=kept.session,
                                                                     said=["the second telling"]))
        object.__setattr__(first, "within", lambda most: told.append(most) or less)
        assert kw["tell_less"](700) is less
        return real(ex, kept, **{**kw, "others": less, "known": ""})

    monkeypatch.setattr(session, "said_to_it", squeezed)
    kept: list = []
    write = recollection.Handed.write
    monkeypatch.setattr(recollection.Handed, "write",
                        lambda self, home: kept.append(self.said) or write(self, home))
    world.plans({"say": "Ok."})

    world.asks("hello")

    assert told == [700] and kept == [["the second telling"]]


def test_a_news_turn_is_handed_the_past_and_the_others_up_to_the_budget(
        project, monkeypatch, tmp_path):
    from beeverforge.roles import news

    monkeypatch.delenv(ENV_VAR_PROMPT_BUDGET, raising=False)
    _a_conversation(project, turns=100, each=1_000)
    seen: list = []
    real = recollection.told

    def watching(project, **kw):
        seen.append(kw.get("room"))
        return real(project, **kw)

    monkeypatch.setattr(recollection, "told", watching)
    plan = SimpleNamespace(memory=SimpleNamespace(unread=False, block="", person_block="",
                                                  product_block="", held_block="", bearing=None),
                           told=None)
    words = news._words(project, SimpleNamespace(context=lambda: SimpleNamespace(name="Shop")),
                        THREAD, "ev1", news.Facts(asked="a card"), True, Kept(session="s1"),
                        tmp_path, plan)

    assert words.count("w" * 1_000) == 100 and "turn 000 " in words
    assert seen and seen[0] is not None


def test_an_opening_record_whose_newest_turn_alone_does_not_fit_keeps_its_end(
        project, monkeypatch):
    _say(project, 0, "old short turn", role="agent")
    _say(project, 1, "start " + "m" * 30_000 + " the-end", role="agent")
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, str(session.page_of(project).stat().st_size + 6_000))

    said = _opens(project)

    assert "the-end" in said and "start " not in said


def test_with_no_room_for_the_record_nothing_of_it_is_handed_and_the_line_says_so(
        project, monkeypatch):
    _say(project, 0, "start " + "m" * 30_000 + " the-end", role="agent")
    ex, at = _ex(project)

    for room in (0, 10):
        said = session._said_before(ex, at, room)
        assert "the-end" not in said and "mmm" not in said and "1 earlier turn(s)" in said


def test_a_turn_cut_to_its_end_says_so_and_what_was_cut_is_counted(project, monkeypatch):
    _say(project, 0, "start " + "m" * 30_000 + " the-end", role="agent")
    ex, at = _ex(project)

    said = session._said_before(ex, at, 2_000)

    record = said.splitlines()[-1]
    assert record.startswith("Nina: … ") and record.endswith(" the-end")      # and who said it
    assert len(said.encode()) <= 2_000
    counted = int(re.search(r"([\d,.]+) char", said).group(1).replace(",", "").replace(".", ""))
    assert counted >= 30_000 - 2_000


def test_a_news_turn_leaves_room_for_the_roles_own_page(project, monkeypatch, tmp_path):
    from beeverforge.roles import news

    _a_conversation(project, turns=100, each=1_000)
    page = session.page_of(project).stat().st_size
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, str(page + 30_000))
    plan = SimpleNamespace(memory=SimpleNamespace(unread=False, block="", person_block="",
                                                  product_block="", held_block="", bearing=None),
                           told=None)
    words = news._words(project, SimpleNamespace(context=lambda: SimpleNamespace(name="Shop")),
                        THREAD, "ev1", news.Facts(asked="a card"), True, Kept(session="s1"),
                        tmp_path, plan)

    assert "turn 099 " in words and "earlier turn(s)" in words
    assert len(words.encode()) <= 30_000


@pytest.mark.parametrize("newest", ["a short one", "start " + "m" * 30_000 + " the-end"])
def test_a_news_turn_of_a_session_that_goes_on_keeps_to_the_budget(
        project, monkeypatch, tmp_path, newest):
    """What was said since its last answer is cut with its mark and never takes the turn past the
    budget, the role's page counted; a newest line that alone does not fit keeps its end."""
    from beeverforge.roles import news

    _a_conversation(project, turns=40, each=1_000)
    _say(project, 50, newest)
    page = session.page_of(project).stat().st_size
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, str(page + 15_000))
    plan = SimpleNamespace(memory=SimpleNamespace(unread=False, block="", person_block="",
                                                  product_block="", held_block="", bearing=None),
                           told=None)
    kept = Kept(session="s1", turn="prev", at=(START - timedelta(days=1)).isoformat())
    words = news._words(project, SimpleNamespace(context=lambda: SimpleNamespace(name="Shop")),
                        THREAD, "ev1", news.Facts(asked="a card"), False, kept, tmp_path, plan)

    assert news._MEANWHILE in words and session.LEFT_OUT_MEANWHILE in words
    assert newest[-7:] in words and "turn 000 " not in words
    assert len(words.encode()) <= 15_000


def test_only_what_the_session_surely_has_counts_as_in_front_of_it(project, monkeypatch):
    from beeverforge.roles import said_on_this

    here = [{"id": f"r{n}", "text": "x" * 1_000} for n in range(60)]
    page = session.page_of(project).stat().st_size

    def front(beside: int | None, message: str = "") -> int:
        monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, "off" if beside is None else str(page + beside))
        return len(said_on_this._in_front(project, here, message))

    assert front(None) == front(130_000) == 21      # `PAST`, each line with its frame
    assert front(40_000) == 8                       # half of the half the others never take
    assert front(40_000, "m" * 10_000) == 4         # a long message leaves the record less
    assert front(40_000, "m" * 90_000) == 0         # no room is left: the newest may be cut too

    here[-1]["text"] = "x" * 30_000                 # a newest line the record keeps by its end alone
    assert front(None) == front(40_000) == 0


def test_every_line_taken_as_in_front_is_in_the_record_beside_a_page_that_fills_the_prompt(
        project, monkeypatch):
    """A conversation of short turns, where the speaker and the line's own frame weigh as much as
    the words, opened from a page whose comments take all the room they are given."""
    from beeverforge.roles import said_on_this

    page = session.page_of(project).stat().st_size
    budget = page + 140_000
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, str(budget))
    for n in range(1_500):
        _say(project, n, f"short {n:04d} words")
    here = [{"id": f"short {n:04d} words", "text": f"short {n:04d} words"} for n in range(1_500)]
    ex, at = _ex(project)

    said = session.said_to_it(ex, Kept(session="s1"), opens=True, again=False, arrival_ts=at,
                              looking=lambda beside: "p" * (budget - page - beside - 2))

    front = said_on_this._in_front(project, here, ex.text)
    assert "ppp" in said and "earlier turn(s)" in said and len(front) > 50
    assert [line for line in front if line not in said] == []


def test_every_line_of_their_other_conversations_it_was_handed_is_remembered_as_handed(
        project, tmp_path):
    """Hundreds of short lines fit in the room: each of them is known as handed afterwards, so
    none is said again as something from before."""
    for k in range(900):
        _say(project, 100 + k, f"other {k:03d} o", thread="person:ana~k3f9a2")
    rows = transcript.rows_of(project, "person:ana~k3f9a2")

    told = recollection.told(
        project, memory=SimpleNamespace(unread=False, block="", person_block="", product_block="",
                                        held_block="", bearing=None),
        thread=THREAD, home=tmp_path, session="s1", opens=True,
        last_here=START - timedelta(days=1), now=START + timedelta(days=2), room=70_000)
    told.keep(tmp_path)

    assert told.text.count("they: other ") == 900
    assert set(recollection.read(tmp_path).said) == {f"t:{r['ticket']}:{r['ts']}" for r in rows}


def _with_others(project, tmp_path, monkeypatch, *, room: int, comments: int, opens: bool = True):
    """A turn composed as `_answered` composes it, the person having said a lot elsewhere and
    writing from a page whose comments ask for `comments` bytes: the message, the room the page
    was given, the budget, and what the session is told."""
    own = session.page_of(project).stat().st_size
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, str(own + room))
    memory = SimpleNamespace(unread=False, block="", person_block="", product_block="",
                             held_block="", bearing=None)
    ex, at = _ex(project)
    kept = Kept(session="s1")
    told = [recollection.told(
        project, memory=memory, thread=THREAD, home=tmp_path, session="s1", opens=opens,
        last_here=START - timedelta(days=1), now=START + timedelta(days=9),
        room=session._room_of_the_others(ex))]
    given: list[int] = []

    def looking(around: int) -> str:
        given.append(room - around - 2)
        return "p" * min(comments, given[-1])

    def less(most: int):
        told.append(told[-1].within(most))
        return told[-1]

    said = session.said_to_it(ex, kept, opens=opens, again=False, arrival_ts=at, looking=looking,
                              known=told[0].text, others=told[0], tell_less=less)
    assert len(given) == 1                       # a card is read once
    assert size(said) + own <= own + room
    return said, given[0], told


@pytest.mark.parametrize("opens", [True, False])
def test_what_they_said_elsewhere_does_not_cost_the_page_the_room_it_had(
        project, monkeypatch, tmp_path, opens):
    _a_conversation(project, turns=4, each=500)
    for k in range(400):
        _say(project, 100 + k, f"other {k:03d} " + "o" * 200, thread="person:ana~k3f9a2")

    said, page, told = _with_others(project, tmp_path, monkeypatch, room=60_000,
                                    comments=100_000, opens=opens)

    # all that is not the page, with the others at the 4,000 characters they were held to
    assert page > 60_000 - 4_000 - 4_000
    assert said.count("p" * page) == 1
    assert "other 399 " in said and recollection.LEFT_OUT in said
    assert len(told) > 1 and told[-1].text in said and told[0].text not in said
    # the line cut to fill the room is not remembered as handed: it was not, whole
    handed = [ln for ln in said.splitlines() if ln.startswith("[") and "they: other " in ln]
    assert len(told[-1].handed.said) == len(handed) < len(told[0].handed.said)


@pytest.mark.parametrize("each", [37, 120, 200, 231])
@pytest.mark.parametrize("opens", [True, False])
def test_what_they_said_elsewhere_is_never_less_than_it_was_held_to(
        project, monkeypatch, tmp_path, opens, each):
    """A page that needs all the room it had leaves them exactly what they were handed before the
    budget bounded them, whatever the length of their lines: not one line less."""
    _a_conversation(project, turns=4, each=500)
    for k in range(400):
        _say(project, 100 + k, f"other {k:03d} " + "o" * each, thread="person:ana~k3f9a2")

    said, page, told = _with_others(project, tmp_path, monkeypatch, room=60_000,
                                    comments=100_000, opens=opens)

    before = recollection.told(
        project, memory=SimpleNamespace(unread=False, block="", person_block="", product_block="",
                                        held_block="", bearing=None),
        thread=THREAD, home=tmp_path, session="s1", opens=opens,
        last_here=START - timedelta(days=1), now=START + timedelta(days=9), room=None)
    assert before.others > recollection.ELSEWHERE and recollection.LEFT_OUT in before.text
    assert told[-1].others >= before.others and told[-1].text in said
    assert said.count("p" * page) == 1


def test_what_they_said_elsewhere_keeps_what_a_short_page_leaves(project, monkeypatch, tmp_path):
    _a_conversation(project, turns=4, each=500)
    for k in range(400):
        _say(project, 100 + k, f"other {k:03d} " + "o" * 200, thread="person:ana~k3f9a2")

    said, _, told = _with_others(project, tmp_path, monkeypatch, room=60_000, comments=1_000)
    assert len(told) == 1 and told[0].text in said and told[0].others > 29_000

    # a page in between takes only what it needs of them
    said, _, told = _with_others(project, tmp_path, monkeypatch, room=60_000, comments=40_000)
    assert "p" * 40_000 in said
    assert 12_000 < told[-1].others < told[0].others


def test_a_line_cut_to_its_end_keeps_its_lead_where_there_is_room_for_both():
    line, lead = "Ana: " + "w" * 50 + " end", "Ana: "
    assert end_within(line, 30, lead=lead).startswith("Ana: … w")
    assert end_within(line, 12, lead=lead) == "… wwww end"       # the words before who said them
    for room in range(40):
        cut = end_within(line, room, lead=lead)
        assert size(cut) <= room and (not cut or cut.endswith("d"))


NOTHING_KEPT = SimpleNamespace(unread=False, block="", person_block="", product_block="",
                               held_block="", bearing=None)


@pytest.mark.parametrize("turn", ["a person's", "the news"])
@pytest.mark.parametrize("opens", [True, False])
def test_without_a_page_this_conversation_has_its_old_ceiling_before_the_others_pass_theirs(
        project, monkeypatch, tmp_path, opens, turn):
    """A long conversation here and a lot said elsewhere, with room for both only at their old
    ceilings: what they said elsewhere gives way, and what is kept as handed is what was told."""
    from beeverforge.roles import news

    _a_conversation(project, turns=60, each=1_000)
    for k in range(400):
        _say(project, 100 + k, f"other {k:03d} " + "o" * 200, thread="person:ana~k3f9a2")
    ceiling = session.PAST if opens else session.MEANWHILE
    beside = ceiling + 7_000
    own = session.page_of(project).stat().st_size
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, str(own + beside))
    ex, at = _ex(project, n=90)
    kept = Kept(session="s1", turn="prev", at=(START - timedelta(days=1)).isoformat())
    last = START - timedelta(days=1)
    told = recollection.told(project, memory=NOTHING_KEPT, thread=THREAD, home=tmp_path,
                             session="s1", opens=opens, last_here=last,
                             room=session._room_of_the_others(ex))
    plan = SimpleNamespace(memory=NOTHING_KEPT, told=told)
    if turn == "the news":
        monkeypatch.setattr(session, "_last_spoke_here", lambda *_a: last)
        said = news._words(project, ex.module, THREAD, "ev1", news.Facts(asked="a card"), opens,
                           kept, tmp_path, plan)
    else:
        def less(most: int):
            plan.told = plan.told.within(most)
            return plan.told

        said = session.said_to_it(ex, kept, opens=opens, again=False, arrival_ts=at,
                                  known=told.text, others=told, tell_less=less)

    assert size(said) <= beside
    here = sum(len(line) for line in said.splitlines() if "w" * 1_000 in line)
    assert here > ceiling - 1_100                       # all but the turn that does not fit whole
    assert told.others > plan.told.others >= recollection.ELSEWHERE
    assert plan.told.text in said and "other 399 " in said


@pytest.mark.parametrize("budget", ["off", "a lot"])
def test_with_no_budget_what_was_said_meanwhile_and_elsewhere_keep_their_old_ceilings(
        project, monkeypatch, budget):
    monkeypatch.setenv(ENV_VAR_PROMPT_BUDGET, budget)
    for n in range(40):
        _say(project, n, f"news {n:02d} " + "n" * 500, role="agent")
    ex, at = _ex(project)
    kept = Kept(session="s1", turn="prev", at=(START - timedelta(days=1)).isoformat())

    turn = session.said_to_it(ex, kept, opens=False, again=False, arrival_ts=at)

    said = turn[turn.index(session.LEFT_OUT_MEANWHILE):turn.index("news 39 ")]
    assert session.MEANWHILE - 520 < len(said) < session.MEANWHILE + 100
    assert "news 00 " not in turn
    assert session._room_of_the_others(ex) is None      # so the others keep `ELSEWHERE`
