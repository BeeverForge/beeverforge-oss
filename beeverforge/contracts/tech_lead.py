"""What a project lets its Tech Lead DO by itself about a technical stop: the authority switch.

WHY A SWITCH OF ITS OWN. The factory's rule is that a business person talks to the product owner
and never has to act on something technical: a technical stop is the Tech Lead's to read, to try
to resolve with a play from a closed list, and to explain when it cannot. That is a power, and a
power is granted by whoever runs the deployment, in the registry entry, never in the manifest the
agent edits: a change must not be able to grant the agent the right to act on itself.

IT IS NOT THE PRODUCT OWNER'S AUTONOMY. The product owner's standing approval of business
decisions is another switch, on another surface, and stays off. This one is technical authority
only; the two never read each other.

THREE WORDS, AS THE DOOR BEFORE THE LANE HAS TWO, and for the same reason a new gate starts as a
witness: a power nobody has watched at work is not handed over on the day it is deployed.

    off      the loop does not run. Everything stops and is told exactly as before this existed.
             THE UPSTREAM DEFAULT: a deployment that says nothing changes nothing.
    shadow   the loop runs on every stop and records on the card what it WOULD do: the kind it
             gave, the diagnosis, the play it would choose and why. It acts on nothing, routes
             nothing differently and tells nobody anything new. What people then did is the
             measure the plays are turned on by.
    on       the loop routes: a technical stop goes to the Tech Lead, not to a person; a stop
             outside the factory's limits reaches a person WITH the report; a defect of the
             factory goes to who maintains it. A play acts only where the project turned that
             play on too (`plays`); every other play stays in shadow.

PLAY BY PLAY. `plays` maps a play's name to one of the same three words. The project's word bounds
every play's: a play said `on` in a project in shadow is in shadow. A play the project does not
name is in the project's mode when that is shadow, and in shadow when that is on, so turning the
loop on never turns a play on by itself.

THE CEILING IS IN TRIES: at most `tries_per_card_per_day` plays on one card in
one day, 3 when the project says nothing. A try may spend at most what one build of that card
spends. Past the ceiling the card goes to a person with the diagnosis already written. The ceiling
is the project's: every play reads it, and none may raise it for itself.

A WORD THIS DOES NOT KNOW IS REFUSED when the project loads, with the reason, like the door's: a
typing mistake must become neither a power nobody granted nor a shadow somebody believes acts.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field, field_validator

from beeverforge.contracts.unknown_word import UnknownWord

log = logging.getLogger("beeverforge.contracts.tech_lead")

#: The three words of the switch, the project's and each play's.
OFF, SHADOW, ON = "off", "shadow", "on"
MODES = (OFF, SHADOW, ON)
#: …and a fourth, the project's alone (ADR-0061): its tech lead is a continuing session that is told
#: of every stop and acts with tools (`roles/techlead_session.py`). The loop of plays stands down
#: there: a project has one tech lead.
SESSION = "session"
#: Every word the project's own switch takes, in the order a person reads them.
PROJECT_MODES = (*MODES, SESSION)

#: THE CLOSED LIST OF PLAYS, by the name the registry writes. The Tech
#: Lead chooses among these and cannot invent another; `techlead/plays.py` holds what each one
#: does, and a guard holds that the two lists are the same list. Named here, in the contract,
#: because the registry entry is read before anything of the Tech Lead's is imported, and a
#: misspelt play must be refused at that moment.
CHECK_DELIVERY = "check_delivery"
READ_AGAIN = "read_again"
RUN_PIPELINE_AGAIN = "run_pipeline_again"
CORRECT_CHANGE = "correct_change"
SETTLE_WAIT = "settle_wait"
FILE_PART = "file_part"
FREE_BRANCH = "free_branch"
REBASE = "rebase"
MERGE = "merge"
RESTART_JOB = "restart_job"
REVERT_MERGE = "revert_merge"
NAME_REPEATING_CAUSE = "name_repeating_cause"
PLAYS = (CHECK_DELIVERY, READ_AGAIN, RUN_PIPELINE_AGAIN, CORRECT_CHANGE, SETTLE_WAIT, FILE_PART,
         FREE_BRANCH, REBASE, MERGE, RESTART_JOB, REVERT_MERGE, NAME_REPEATING_CAUSE)

#: Tries per card per day when the project says nothing.
TRIES_PER_CARD_PER_DAY = 3
#: The most a registry may ask for. A try is a play acting on a card, and a mistyped `300` must not
#: become a budget nobody chose: clamped here and said in the log, as `adjust_passes` is.
TRIES_CEILING = 24


def _a_mode(value, *, what: str) -> str:
    """`value` as one of the three words, or a refusal that says which three. `None` and an empty
    word are `off`: a section that says nothing grants nothing."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return OFF
    if isinstance(value, bool):
        # YAML 1.1 reads a bare `on` and `off` as booleans; both spellings mean what they say
        return ON if value else OFF
    said = str(value).strip().lower()
    if said == SESSION and what == "tech_lead.mode":
        return SESSION
    if said not in MODES:
        session = ", or `session` (one continuing session)" if what == "tech_lead.mode" else ""
        raise UnknownWord(what, value, (
            f"{what} must be `{OFF}` (the Tech Lead's loop does not run), `{SHADOW}` (it records "
            f"what it would do and acts on nothing) or `{ON}` (it acts where the play is on)"
            f"{session} — got {value!r}"))
    return said


class TechLeadAuthority(BaseModel):
    """The registry entry's `tech_lead:` section. Absent is every default: off, no play, 3 tries."""

    #: the loop's own switch: `off`, `shadow` or `on`
    mode: str = OFF
    #: play name -> `off` | `shadow` | `on`, bounded by `mode`
    plays: dict[str, str] = Field(default_factory=dict)
    #: the ceiling: plays on one card in one day
    tries_per_card_per_day: int = TRIES_PER_CARD_PER_DAY

    @field_validator("mode", mode="before")
    @classmethod
    def _mode_is_one_of_three(cls, value):
        return _a_mode(value, what="tech_lead.mode")

    @field_validator("plays", mode="before")
    @classmethod
    def _plays_are_named_and_switched(cls, value):
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError(f"tech_lead.plays maps a play's name to `{OFF}`, `{SHADOW}` or `{ON}` "
                             f"— got {value!r}")
        kept: dict[str, str] = {}
        for name, mode in value.items():
            play = str(name or "").strip().lower()
            if play not in PLAYS:
                raise UnknownWord("tech_lead.plays", name, (
                    f"tech_lead.plays names {name!r}, which is not a play — the plays are: "
                    f"{', '.join(PLAYS)}"))
            kept[play] = _a_mode(mode, what=f"tech_lead.plays.{play}")
        return kept

    @field_validator("tries_per_card_per_day", mode="before")
    @classmethod
    def _tries_are_a_whole_number(cls, value):
        """A whole number of tries, one or more. ZERO IS REFUSED, never read as "unlimited" and
        never as "off": a project that wants no try says `mode: off` or the play's `off`, which is
        a sentence a reader understands; a ceiling of nothing is a trap that looks like a budget."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return TRIES_PER_CARD_PER_DAY
        if isinstance(value, bool):
            raise ValueError(f"tech_lead.tries_per_card_per_day is a number of tries, not "
                             f"{value!r}")
        try:
            wanted = int(value)
        except (TypeError, ValueError):
            raise ValueError(f"tech_lead.tries_per_card_per_day is a whole number of tries, one "
                             f"or more — got {value!r}") from None
        if wanted < 1:
            raise ValueError(f"tech_lead.tries_per_card_per_day must be 1 or more (got {wanted}): "
                             f"to grant no try, say `mode: {OFF}`")
        if wanted > TRIES_CEILING:
            log.warning("BEEVERFORGE_TECH_LEAD_TRIES_CLAMPED %d is above %d — %d is used",
                        wanted, TRIES_CEILING, TRIES_CEILING)
            return TRIES_CEILING
        return wanted


def authority_of(project) -> TechLeadAuthority:
    """THE TECH LEAD'S AUTHORITY ON `project`, as its registry entry says it — every default for a
    project that says nothing, and for anything that is not a registry entry (a double, a reading
    of something else): what is not granted in the registry is never granted."""
    found = getattr(project, "tech_lead", None)
    return found if isinstance(found, TechLeadAuthority) else TechLeadAuthority()


def mode_of(project) -> str:
    """The project's word for its tech lead: `off`, `shadow`, `on` or `session`."""
    return authority_of(project).mode


def loop_mode(project) -> str:
    """The loop of plays' own switch: `off` under a session, which takes its place."""
    mode = mode_of(project)
    return OFF if mode == SESSION else mode


def play_mode(project, play: str) -> str:
    """HOW ONE PLAY STANDS ON `project`: the project's word bounds the play's.

        project off      every play off
        project shadow   every play in shadow, whatever the play's own word
        project on       the play's own word; a play the project does not name is in shadow

    A name that is not a play is off: nothing acts under a name the closed list does not hold."""
    authority = authority_of(project)
    if play not in PLAYS or authority.mode in (OFF, SESSION):
        return OFF
    own = authority.plays.get(play)
    if authority.mode == SHADOW:
        return OFF if own == OFF else SHADOW
    return own if own is not None else SHADOW


def tries_per_day(project) -> int:
    """The project's ceiling of tries per card per day."""
    return authority_of(project).tries_per_card_per_day


#: HOW THE TECH LEAD SIGNS WHAT IT DOES BY ITSELF, at a gate: `str` of the actor its tools and its
#: loop act as. What a person asks of it goes in that person's name, and is not this.
ITSELF = "the Tech Lead (via techlead)"


def answers_for_itself(by: str) -> bool:
    """Whether `by`, the name an answer of a gate carries, is the Tech Lead's own."""
    return by == ITSELF


def is_a_session(project) -> bool:
    """Whether the Tech Lead of `project` is one continuing session (`mode: session`)."""
    return mode_of(project) == SESSION


def a_session_looks(project) -> bool:
    """Whether such a session looks at the stops of `project` NOW: it has one, and its pickup is on.
    Where none does, a stop goes to its people at once, for nobody would read it before them."""
    return is_a_session(project) and bool(getattr(project, "enabled", True))


def deadline_skips(project) -> bool:
    """WHETHER A STOPPED JOB OF `project` ENDS AT THE PROJECT'S `stopped_days`
    (`JobParams.deadline_skips`): yes, unless its Tech Lead's loop is ON or it has a session — then
    the Tech Lead tries the stop by its kind and escalates it with its report, and the job waits for
    as long as a job may live. NO DEADLINE SKIPS A CARD, whatever this says (ADR-0065): its job
    ends with words, and the card stays with the people."""
    return authority_of(project).mode not in (ON, SESSION)


__all__ = ["CHECK_DELIVERY", "CORRECT_CHANGE", "FILE_PART", "FREE_BRANCH", "ITSELF", "MERGE",
           "MODES", "NAME_REPEATING_CAUSE", "OFF", "ON", "PLAYS", "PROJECT_MODES", "READ_AGAIN",
           "REBASE", "RESTART_JOB", "REVERT_MERGE", "RUN_PIPELINE_AGAIN", "SESSION", "SETTLE_WAIT",
           "SHADOW", "TRIES_CEILING", "TRIES_PER_CARD_PER_DAY", "TechLeadAuthority",
           "a_session_looks", "answers_for_itself", "authority_of", "deadline_skips",
           "is_a_session", "loop_mode", "mode_of", "play_mode", "tries_per_day"]
