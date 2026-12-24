"""What a reply says is with the factory's operators is in their notice, or the reply does not say it.

SEEN IN REHEARSAL, twice. A person answered about a notice the role had raised that day: their
approval, and two questions for the operators. The role's reply said it would add them, and two
messages later that "your approval and your two questions are with the operators under notice N-…".
The notice was as it had been raised. A matter already notified that day was answered "already
reported", the person's words went to a line of the log, and the person read that they need tell
nobody.

THE RULES PINNED HERE:
  1. what a person says about a matter already notified goes UNDER that notice (`notice.add_to`),
     whichever role raised it, once;
  2. a notice named by its id is the one added to, whatever day it was raised;
     …and whoever adds is told the operators' answer where they asked, as the line promises;
  3. the reply says it was added only when the operators' inbox holds it, and otherwise says
     plainly that it was not;
  4. a sentence that says something was passed on to the operators NOW is held against their notices
     (`known.against_the_record`): the role writes the reply again with the record in front of it,
     and one that says it again has that sentence replaced by the platform's;
  5. A TRUE SENTENCE IS NOT CUT. Every notice the claim can be about is read, whoever raised it and
     wherever: "the operators were told about #71 this morning", true of a notice the Tech Lead had
     raised, was cut and answered with "none of this reached them";
  6. THAT THEY WERE TOLD BEFORE STANDS ON A NOTICE THAT HOLDS WHAT IT SAYS, not on any notice: "it
     was passed on to the operators this afternoon", of a thing nobody had passed on, stood because
     another notice was on the record. What no notice holds is the judge's to read, and without a
     `true` the person reads that it could not be confirmed.
"""
# ruff: noqa: F811 — `sink` and `commented` are fixtures, imported by name

from __future__ import annotations

from beeverforge.memory import messages
from beeverforge.ops import notice
from beeverforge.product.voice import (
    operators_not_added,
)
from tests.test_a_role_tells_the_operators_and_never_sends_the_person import (  # noqa: F401
    ADMIN,
    KEY,
    _Module,
    _Project,
    commented,
    sink,
)

SEEN = "#71 still says it waits for #57, which was split into its parts"
ADDS = ("the person approves that #71 no longer waits on #57, and asks whether the engine resolves "
        "a split card by itself")


def _raised(project=None, **kw) -> notice.Notice:
    given = {"seen": SEEN, "words": "why does #71 not move?", "card": "#71", "conversation": KEY}
    return notice.notify(project or _Project(), **{**given, **kw})


def _notices() -> list:
    return [m for m, _closed in messages.asked("books") if m.token.startswith("notice:")]


# ── 1. what they say of it goes under it ───────────────────────────────────────────────────────


def test_a_machine_that_raises_it_again_with_nobodys_words_adds_nothing():
    _raised()
    before = _notices()[0].text
    again = _raised(words="", seen=SEEN + ", and so does #72")
    assert again.again and again.added is None and _notices()[0].text == before


def test_a_notice_takes_a_bounded_number_of_additions_and_the_one_past_it_is_said():
    raised = _raised()
    for n in range(notice.ADDITIONS):
        assert _raised(words=f"one more thing, number {n}").added
    past = _raised(words="the one past the bound")
    assert past.added is False and "past the bound" not in _notices()[0].text
    assert past.said == operators_not_added(raised.id, language="en")


# ── 2. a notice named by its id ────────────────────────────────────────────────────────────────


# ── 3. said only when it is so ─────────────────────────────────────────────────────────────────


# ── 4. a sentence about the operators is held against their notices ────────────────────────────


# ── 5. denied only when the records deny it ─────────────────────────────────────────────────────
