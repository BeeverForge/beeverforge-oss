"""Where the Tech Lead is a session, a technical notice is its work before it is any person's
(#1294): kept, told to it, answered with what it did, or passed on with what it tried; and one about
something that is no longer stopped is taken back.

Seen in use: thirty-four notices raised in ten days, seventeen still open, the oldest four days:
each said something only somebody technical could mend, to people who could not, and some were about
cards that had moved on their own.
"""
# ruff: noqa: F811 — the fixtures are imported by name
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import tech_lead as authority
from beeverforge.memory import messages
from beeverforge.ops import notice
from beeverforge.roles import handed_over, places, what_stopped
from tests.a_product_session import ROOM, git_bed, session  # noqa: F401
from tests.a_techlead_session import Floor, floor  # noqa: F401

SEEN = "the deploy of #4 fails on a download"


@pytest.fixture(autouse=True)
def _no_notice_filed_by_another_test():
    notice._reset_for_tests()
    yield
    notice._reset_for_tests()


@pytest.fixture()
def said(monkeypatch):
    """Every line told in a conversation, and every comment on a card, in order."""
    heard: list[tuple[str, str]] = []
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.product import door

    monkeypatch.setattr(door, "announce_now", lambda project, *, id, conversation, text:
                        heard.append((conversation, text)) or True)
    monkeypatch.setattr(Ports, "comment", lambda self, card, text: heard.append((card, text)))
    return heard


def _is_a_session(made) -> object:
    made.session.project.tech_lead = authority.TechLeadAuthority(mode="session")
    return made.session.project


def _raise(project, **more):
    return notice.notify(project, **{"seen": SEEN, "words": "why does it not move?", "card": "4",
                                     "conversation": ROOM, "by": notice.PRODUCT, "who": "ana",
                                     **more})


def _inbox(project) -> list:
    return [p for p in messages.pending(project.name) if p.token.startswith(notice.TOKEN)]


def test_while_the_projects_pickup_is_off_it_goes_to_people_for_no_session_would_read_it(
        floor, said):
    project = _is_a_session(floor)
    project.enabled = False
    assert _raise(project).inbox and len(_inbox(project)) == 1


def test_it_is_kept_for_the_session_and_told_to_no_person(floor, said):
    project = _is_a_session(floor)
    raised = _raise(project)
    assert _inbox(project) == [] and said == [], "no inbox, no channel, nothing on the card"
    assert raised.id in raised.said and "Tech Lead" in raised.said and not raised.inbox
    [one] = notice.for_the_tech_lead(project)
    assert one["kind"] == notice.TECHNICAL and one["first"] is True
    [wake] = what_stopped.open_notices(project)
    assert wake.key == f"notice:{raised.id}" and wake.card == "4"
    assert SEEN in wake.text and "No person was told" in wake.text
    again = _raise(project, words="and it is the third time")
    assert again.id == raised.id and len(notice.for_the_tech_lead(project)) == 1
    assert again.added is True, "what they say more goes under it, whoever has it"


@pytest.mark.parametrize("kind", [notice.INFORMATION, notice.OUTSIDE, notice.DEFECT])
def test_what_no_hand_of_it_mends_goes_where_it_always_went(floor, said, kind):
    project = _is_a_session(floor)
    _raise(project, kind=kind)
    assert len(_inbox(project)) == 1 and notice.for_the_tech_lead(project) == []


def test_what_the_session_raises_itself_goes_to_people_at_once(floor, said):
    project = _is_a_session(floor)
    _raise(project, by=notice.SESSION_LEAD, kind=notice.TECHNICAL)
    assert len(_inbox(project)) == 1 and notice.for_the_tech_lead(project) == []


def test_every_other_project_raises_one_as_before_and_it_has_a_kind(floor, said):
    project = floor.session.project
    raised = _raise(project)
    [ask] = _inbox(project)
    assert raised.inbox and '"kind": "technical"' in ask.payload
    assert said[0][0] == "#4", "and the card is told"
    assert messages.held(project.name) == []


def test_it_is_settled_with_what_was_done_and_whoever_raised_it_hears(floor, said):
    project = _is_a_session(floor)
    raised = _raise(project)
    text, refused = floor.call("answer_notice", notice_id=raised.id,
                               what_you_did="I ran the deploy again", evidence="run 78 is green")
    assert not refused and raised.id in text
    assert notice.for_the_tech_lead(project) == [] and _inbox(project) == []
    [(where, line)] = said
    assert where == ROOM and "I ran the deploy again (run 78 is green)" in line
    [one] = notice.raised(project, raised.id)
    assert one["open"] is False, "and nobody is told that it still waits"
    _text, refused = floor.call("answer_notice", notice_id=raised.id, what_you_did="x",
                                evidence="y")
    assert refused


def test_a_notice_is_not_settled_by_having_been_read(floor, said):
    project = _is_a_session(floor)
    raised = _raise(project)
    text, refused = floor.call("answer_notice", notice_id=raised.id, what_you_did="I read it",
                               evidence=" ")
    assert refused and "not settled by having been read" in text
    assert len(notice.for_the_tech_lead(project)) == 1


def test_one_only_somebody_else_can_settle_becomes_theirs_with_what_was_tried(floor, said):
    project = _is_a_session(floor)
    raised = _raise(project)
    text, refused = floor.call("pass_on_notice", notice_id=raised.id,
                               why="The registry refuses the account.",
                               what_they_must_do="Renew its password.")
    assert not refused, text
    [ask] = _inbox(project)
    assert SEEN in ask.text and "refuses the account" in ask.text and "Renew" in ask.text
    assert [card for card, _line in said] == ["#4"], "the card is told now, once"
    assert notice.for_the_tech_lead(project)[0]["first"] is False
    assert len(messages.pending(project.name)) == 1


def test_one_it_never_answered_is_the_peoples_whole(floor, said):
    project = _is_a_session(floor)
    _raise(project)
    [wake] = what_stopped.open_notices(project)
    assert handed_over.to_people(project, wake, "") == "its own notice"
    [ask] = _inbox(project)
    assert SEEN in ask.text
    assert handed_over.to_people(project, wake, "") == "its own notice"
    assert len(_inbox(project)) == 1, "once"


# ── a card that cannot be built as it is written ─────────────────────────────────────────────────

WHY = "criterion 2 needs a file that is nowhere: src/rates/table.py"


@pytest.fixture()
def asked(monkeypatch):
    """What the product owner is asked about a card, and `twice` for the card's own record."""
    from beeverforge.runtime import endings

    made = SimpleNamespace(of_people=[], twice=False)
    monkeypatch.setattr(endings, "ask_the_product_owner", lambda project, tracker, ticket, reason,
                        **how: made.of_people.append(reason) or "asked")
    monkeypatch.setattr(endings, "refinement_end", lambda project, card, **how: endings.Refined(
        moved=SimpleNamespace(refused=""), ticket=None, twice=made.twice))
    return made


def _is_refused(project, *, finding=None):
    from beeverforge.contracts import refinement
    from beeverforge.runtime import endings

    return endings.route(project, "4", cause=refinement.CARD_CONTENT, reason=WHY, finding=finding,
                         tracker=SimpleNamespace(), event_id="e1", box_said=False,
                         asking=endings.Asking(comment=None, now=str, event_id=str))


def test_a_card_that_cannot_be_built_as_written_is_told_to_who_wrote_it(floor, said, asked):
    project = _is_a_session(floor)
    done = _is_refused(project)
    assert done.awaiting and asked.of_people == [] and _inbox(project) == [] and said == []
    [wake] = what_stopped.open_notices(project)
    assert wake.card == "4" and WHY in wake.text and "Correct the card" in wake.text


def test_the_builders_finding_reaches_it_whole(floor, said, asked):
    project = _is_a_session(floor)
    _is_refused(project, finding={"needed": "the rate of rule R3 " + "x" * 300, "looked": ["a.md"],
                                  "unblocks": "the rate is named"})
    [wake] = what_stopped.open_notices(project)
    assert "x" * 300 in wake.text and "a.md" in wake.text


def test_what_it_leaves_of_such_a_card_is_asked_of_who_asked_and_never_of_the_operators(
        floor, said, asked, monkeypatch):
    from beeverforge.product.module import ProductModule

    project = _is_a_session(floor)
    _is_refused(project)
    monkeypatch.setattr(ProductModule, "_tracker", lambda self: SimpleNamespace(
        get_ticket=lambda card: SimpleNamespace(id=card), comment=lambda *a: None))
    [wake] = what_stopped.open_notices(project)
    assert handed_over.to_people(project, wake, "Which table is meant is not written anywhere.")
    [reason] = asked.of_people
    assert WHY in reason and "is not written anywhere" in reason
    assert _inbox(project) == [] and notice.for_the_tech_lead(project) == []
    _is_refused(project)
    assert len(asked.of_people) == 2, "one it had and closed today goes to the people at once"


@pytest.fixture()
def readable(monkeypatch):
    """A tracker whose cards can be read, or not."""
    from beeverforge.product.module import ProductModule

    cards = SimpleNamespace(down=False)

    def get_ticket(card):
        if cards.down:
            raise RuntimeError("the tracker did not answer")
        return SimpleNamespace(id=card)

    monkeypatch.setattr(ProductModule, "_tracker", lambda self: SimpleNamespace(
        get_ticket=get_ticket, comment=lambda *a: None))
    return cards


def test_the_product_owner_is_not_told_what_the_tech_lead_was_told_to_do(
        floor, said, asked, readable):
    project = _is_a_session(floor)
    _is_refused(project)
    [wake] = what_stopped.open_notices(project)
    handed_over.to_people(project, wake, "Which table is meant is not written anywhere.")
    assert asked.of_people == [f"{WHY} Which table is meant is not written anywhere."]


@pytest.mark.parametrize("answer", ["not asked: x", "did-not-ask: ledger: x", "the tracker"])
def test_one_nobody_could_be_asked_about_stays_with_the_session_and_reaches_no_operator(
        floor, said, asked, readable, monkeypatch, tmp_path, answer):
    from beeverforge.roles import techlead_session
    from beeverforge.runtime import endings

    project = _is_a_session(floor)
    _is_refused(project)
    [wake] = what_stopped.open_notices(project)
    readable.down = answer == "the tracker"
    with monkeypatch.context() as patch:
        if not readable.down:
            patch.setattr(endings, "ask_the_product_owner", lambda *a, **k: answer)
        assert not techlead_session._hand_over(project, tmp_path, wake, {})
    assert _inbox(project) == [] and len(notice.for_the_tech_lead(project)) == 1
    readable.down = False
    assert techlead_session._hand_over(project, tmp_path, wake, {})
    assert len(asked.of_people) == 1 and notice.for_the_tech_lead(project) == []


def test_the_session_is_told_who_a_notice_it_passed_on_is_with(floor, said, asked, readable):
    project = _is_a_session(floor)
    _is_refused(project)
    assert _did_not_finish(project)
    told = {}
    for one in notice.for_the_tech_lead(project):
        text, refused = floor.call("pass_on_notice", notice_id=one["id"], why="I looked.",
                                   what_they_must_do="Say which table is meant.")
        assert not refused and "run the factory are told" not in text
        told[bool(one["card"])] = text
    assert "product owner and whoever asked for the card" in told[True]
    assert "Whoever asked for the work" in told[False] and _inbox(project) == []


def _reported(floor) -> str:
    """The session tells the operators, as `report_outside` does; the id of what they have."""
    sent = notice.notify(floor.session.project, seen="The builds have no credential for the feed.",
                         card="#4", by=notice.SESSION_LEAD, kind=notice.OUTSIDE,
                         matter="no credential", whole=True)
    assert sent.inbox
    return sent.id


def _passed_on(floor, project) -> str:
    [one] = notice.for_the_tech_lead(project)
    text, refused = floor.call("pass_on_notice", notice_id=one["id"], why="Reported.",
                               what_they_must_do="Give the builds the credential.")
    assert not refused, text
    return text


def test_a_card_whose_cause_the_operators_have_is_asked_of_nobody_else(
        floor, said, asked, readable):
    project = _is_a_session(floor)
    _is_refused(project)
    theirs = _reported(floor)

    text = _passed_on(floor, project)

    assert asked.of_people == [], "whoever asked for the card cannot give a credential"
    assert theirs in text and "whoever asked for the card" not in text
    assert notice.for_the_tech_lead(project) == [] and len(_inbox(project)) == 1


def test_what_the_operators_have_from_before_or_of_another_card_changes_nothing(
        floor, said, asked, readable):
    project = _is_a_session(floor)
    _reported(floor)                                  # …before the card was refused
    _is_refused(project)

    assert "whoever asked for the card" in _passed_on(floor, project)
    assert len(asked.of_people) == 1


def test_an_operators_answer_is_told_to_the_session_once(floor, said):
    from datetime import UTC, datetime, timedelta

    from beeverforge.roles.wakes import due, worn_out

    project, now = _is_a_session(floor), datetime.now(UTC)
    ident = _reported(floor)
    assert what_stopped.answered_notices(project, now) == [], "nobody answered yet"
    [ask] = _inbox(project)
    messages.answer(project.name, token=ask.token, answer=notice.RESOLVED, by="roberto")

    [wake] = what_stopped.answered_notices(project, now)

    assert ident in wake.text and "mended" in wake.text and "no credential" in wake.text
    assert wake.card == "4" and due([wake], {}, now=now) == (wake, 0)
    told = {wake.key: {"times": 1, "at": now.isoformat()}}
    later = now + timedelta(hours=6)
    assert due([wake], told, now=later) is None, "once"
    assert not [w for w in worn_out([wake], told) if not w.quiet], "and no person hears of it"
    assert what_stopped.answered_notices(project, now + timedelta(days=3)) == []


def test_the_look_tells_it_of_an_open_card_and_not_of_one_that_closed(floor, said, monkeypatch):
    from beeverforge.roles import techlead_session

    project = _is_a_session(floor)
    _reported(floor)
    [ask] = _inbox(project)
    messages.answer(project.name, token=ask.token, answer=notice.NOT_OURS, by="roberto")

    def told(state: str) -> list:
        card = SimpleNamespace(number="4", state=state)
        found, unread = techlead_session._beside_the_floor(project, [], [card], board=True)
        assert "answer:" not in unread
        return [wake for wake in found if wake.key.startswith("answer:")]

    [wake] = told("open")
    assert "not theirs to mend" in wake.text
    assert told("closed") == []


def test_one_that_cannot_be_given_back_does_not_hold_the_others(floor, said, asked, readable):
    project = _is_a_session(floor)
    _is_refused(project)
    assert _did_not_finish(project)
    readable.down = True
    assert notice.back_to_people(project) == 1
    [left] = notice.for_the_tech_lead(project)
    assert left["card"] == "4" and _inbox(project) == []


def test_work_that_did_not_finish_is_kept_for_the_session_and_not_said_to_be_when_it_is_not(
        floor, said, monkeypatch):
    from beeverforge.memory import messages
    from beeverforge.roles import prepared

    project = _is_a_session(floor)

    def told(what):
        return prepared.tell_the_tech_lead(project, what=what, conversation="c1", language="en",
                                           who="p1")

    assert told("the work of REQ-0001 did not finish")
    [kept] = notice.for_the_tech_lead(project)
    assert "REQ-0001" in kept["seen"] and _inbox(project) == []
    monkeypatch.setattr(messages, "hold", lambda *a, **k: False)
    assert not told("the work of REQ-0002 did not finish")
    assert _inbox(project) == [], "the factory's own work reaches no inbox, kept or not"


def test_a_refused_card_that_cannot_be_kept_for_the_session_is_asked_of_the_product_owner(
        floor, said, asked, monkeypatch):
    from beeverforge.memory import messages

    monkeypatch.setattr(messages, "hold", lambda *a, **k: False)
    project = _is_a_session(floor)
    _is_refused(project)
    assert len(asked.of_people) == 1 and _inbox(project) == []


def test_refused_twice_or_where_no_session_looks_the_product_owner_is_asked(floor, said, asked):
    project = _is_a_session(floor)
    asked.twice = True
    _is_refused(project)
    asked.twice, project.enabled = False, False
    _is_refused(project)
    assert len(asked.of_people) == 2 and _inbox(project) == []


def test_the_ones_people_had_before_are_its_work_too(floor, said):
    project = floor.session.project
    raised = _raise(project)
    _is_a_session(floor)
    [wake] = what_stopped.open_notices(project)
    assert wake.key.endswith(raised.id) and "nobody answered" in wake.text
    _text, refused = floor.call("answer_notice", notice_id=raised.id, what_you_did="I mended it",
                                evidence="run 78")
    assert not refused and _inbox(project) == []


def _job(**more) -> dict:
    return {"issue": "4", "status": "running", "state": "running", "action": None,
            "start_time": "2020-01-01T00:00:00", **more}


def test_one_about_something_no_longer_stopped_is_taken_back(floor, said):
    project = _is_a_session(floor)
    _raise(project)
    open_card = SimpleNamespace(number="4", state="open")
    park = _job(action={"kind": "impediment"}, state="on_hold")
    for jobs in ([], [_job()], [park]):
        assert notice.withdraw_what_is_over(project, jobs, [open_card]) == [], jobs
    began = _job(start_time="2099-01-01T00:00:00")
    [gone] = notice.withdraw_what_is_over(project, [began], [open_card])
    assert notice.for_the_tech_lead(project) == [] and gone in said[-1][1]
    assert "worked on again" in said[-1][1], said


def test_one_about_a_closed_card_is_taken_back_from_the_people_too(floor, said):
    project = floor.session.project
    raised = _raise(project)
    _is_a_session(floor)
    closed = SimpleNamespace(number="4", state="closed")
    assert notice.withdraw_what_is_over(project, [], [closed]) == [raised.id]
    assert _inbox(project) == []


def test_one_raised_while_the_card_was_parked_is_over_when_its_job_goes_on():
    record = {"card": "4", "state": "parked", "at": "2026-12-18T12:00"}
    assert notice.over(record, closed=False, job=_job())
    parked = _job(action={"kind": "impediment"}, state="on_hold")
    assert notice.over(record, closed=False, job=parked) is False
    assert notice.over(record, closed=False, job=_job(action={"kind": "merge_wait",
                                                              "working": True}))
    assert notice.over({**record, "state": "running"}, closed=False, job=_job()) is False
    assert notice.over({**record, "card": ""}, closed=True, job=_job()) is False


def test_a_project_whose_tech_lead_is_a_session_no_more_gives_them_back(floor, said):
    project = _is_a_session(floor)
    _raise(project)
    project.tech_lead = authority.TechLeadAuthority(mode="off")
    assert notice.back_to_people(project) == 1 and len(_inbox(project)) == 1
    assert notice.back_to_people(project) == 0


def test_one_that_could_not_be_kept_is_not_lost(floor, said, monkeypatch):
    project = _is_a_session(floor)
    monkeypatch.setattr(messages, "hold", lambda *a, **k: False)
    assert _raise(project).inbox and len(_inbox(project)) == 1


# ── the hands it has for a red deploy, and for what is outside ──────────────────────────────────

SHA = "m" * 40


def _ran(n, status, sha=SHA):
    return {"id": str(n), "sha": sha, "status": status, "url": f"https://ci/{n}", "at": f"t{n}"}


def _did_not_finish(project) -> bool:
    from beeverforge.roles import prepared

    return prepared.tell_the_tech_lead(project, what="the breakdown of REQ-0003 did not finish",
                                       conversation=ROOM, language=None, who="ana")


def test_work_of_a_role_that_did_not_finish_is_kept_for_the_session_as_the_factorys_own(
        floor, said):
    project = _is_a_session(floor)
    assert _did_not_finish(project)
    [kept] = notice.for_the_tech_lead(project)
    assert kept["by"] == notice.FACTORY and "did not finish" in kept["seen"]
    assert _inbox(project) == [] and said == []


def test_what_the_session_leaves_of_that_work_is_told_to_who_asked_and_never_to_the_operators(
        floor, said):
    project = _is_a_session(floor)
    _did_not_finish(project)
    [wake] = what_stopped.open_notices(project)
    assert handed_over.to_people(project, wake, "The model's key was refused twice.")
    assert _inbox(project) == [] and notice.for_the_tech_lead(project) == []
    [(where, text)] = said
    assert where == ROOM and "could not settle it: The model's key was refused twice" in text
    assert "Ask me again" in text and "run the factory" not in text


@pytest.fixture()
def merged(floor: Floor, monkeypatch):
    """A card whose change is merged, no job on it, and the runs of its deploy."""
    from beeverforge.contracts.manifest import PostMergeDeploy

    floor.card = floor.a_card()
    floor.jobs[:] = []
    floor.manifest = floor.manifest.model_copy(update={
        "base_branch": "main", "post_merge_deploy": PostMergeDeploy(workflow="deploy.yml")})
    floor.runs, floor.again, floor.holds = [_ran(77, "failure")], [], {}
    forge = floor.forge
    forge.found = "https://forge.example/acme/app/pull/7"
    forge.merge_commit_sha = lambda *, pr: SHA
    forge.deploy_runs = lambda *, workflow, branch, limit=20: list(floor.runs)
    forge.runs_on = lambda *, branch, limit=40: [{**r, "name": "ci"} for r in floor.runs]
    forge.contains = lambda *, sha, commit: floor.holds.get(commit)

    def run_again(*, run):
        floor.again.append(run)
        floor.runs = [{**r, "status": "pending"} if r["id"] == run else r for r in floor.runs]

    forge.run_again = run_again
    shelf = floor.session.desk().shelf
    monkeypatch.setattr(places, "shelf", lambda project: shelf)
    return floor


def _again(floor, turn: str = "t1", **more):
    return floor.call("run_deploy_again", desk=floor.desk(turn=turn),
                      why="the registry answers again",
                      **({"number": floor.card} if not more else more))


def test_the_failed_run_of_the_merge_commit_is_run_again_and_watched(merged):
    text, refused = _again(merged)
    assert not refused, text
    assert merged.again == ["77"] and "It is watched" in text
    assert merged.acts("recheck") == [("recheck", {"issue": merged.card})]


def test_nothing_is_run_over_a_later_run(merged):
    merged.runs = [_ran(78, "pending", "n" * 40), _ran(77, "failure")]
    text, refused = _again(merged)
    assert refused and "A later run is under way" in text and merged.again == []
    merged.runs = [_ran(78, "success", "n" * 40), _ran(77, "failure")]
    merged.holds["n" * 40] = True
    text, refused = _again(merged)
    assert refused and "went green with it" in text and merged.again == []
    merged.holds.clear()
    text, refused = _again(merged)
    assert refused and "could not say" in text and merged.again == []


def test_a_later_run_under_way_is_not_read_as_a_turn_that_did_nothing(merged):
    """#1294: the refusal says the real cause — a later run already carries the change — so the
    turn is `unchanged`, never idle; a session reading this is not told it did nothing."""
    merged.runs = [_ran(78, "pending", "n" * 40), _ran(77, "failure")]
    desk = merged.desk(turn="t2")
    text, refused = merged.call("run_deploy_again", desk=desk, why="x", number=merged.card)
    assert refused and "A later run is under way" in text
    [act] = [a for a in desk.acts() if a.act == "run_deploy_again"]
    assert act.unchanged and not act.written


def test_a_later_failed_run_that_holds_the_change_is_the_one_run_again(merged):
    merged.runs = [_ran(78, "failure", "n" * 40), _ran(77, "failure")]
    merged.holds["n" * 40] = True
    text, refused = _again(merged)
    assert not refused and merged.again == ["78"] and "delivered by itself" in text
    assert merged.acts("recheck") == [], "a watch on its own merge commit would read the old red"


@pytest.mark.parametrize("broken, words", [
    ({"run_again": None}, "cannot run a run again"), ({"deploy_runs": None}, "did not list"),
    ({"merge_commit_sha": lambda *, pr: ""}, "is not merged")])
def test_a_run_that_cannot_be_repeated_says_so_and_nothing_ran(merged, broken, words):
    for name, answer in broken.items():
        setattr(merged.forge, name, answer)
    text, refused = _again(merged)
    assert refused and words in text and merged.again == []


def test_a_forge_that_refused_is_said_in_its_words(merged):
    def refuses(*, run):
        raise RuntimeError("HTTP 403: not allowed")

    merged.forge.run_again = refuses
    text, refused = _again(merged)
    assert refused and "403" in text and merged.acts("recheck") == []


def test_a_job_on_the_card_or_a_third_try_in_a_day_is_refused(merged):
    merged.worked_on(merged.card)
    assert _again(merged)[1]
    merged.jobs[:] = []
    for turn in ("t2", "t3"):
        merged.runs = [_ran(77, "failure")]
        assert not _again(merged, turn)[1]
    merged.runs = [_ran(77, "failure")]
    text, refused = _again(merged, "t4")
    assert refused and "already made 2 times" in text and len(merged.again) == 2


def test_a_pipeline_red_on_the_main_line_is_run_again_by_its_name(merged):
    text, refused = _again(merged, pipeline="ci")
    assert not refused and merged.again == ["77"] and merged.acts("recheck") == []
    assert _again(merged, pipeline="another")[1]
    text, refused = _again(merged, pipeline="ci", number=merged.card)
    assert refused and "one of them" in text


def _outside(floor, **more):
    return floor.call("report_outside", what="The disk of the build machine is full.",
                      evidence="No space left on device, run 77", what_must_be_done="Free it.",
                      **more)


def test_a_cause_outside_at_a_stop_is_said_by_the_job_that_holds_it(merged, monkeypatch):
    heard: list = []
    monkeypatch.setattr(handed_over, "say_to_the_job", lambda project, card, word, *, about, said:
                        heard.append((card, word, about, said)) or "has_it")
    merged.parked(merged.card)
    merged.jobs[0]["action"].update(lead="has_it", lead_since="t1")
    text, refused = _outside(merged, number=merged.card)
    assert not refused and "theirs from here" in text
    [(card, word, about, said)] = heard
    assert (card, word, about) == (merged.card, "gives_up", "t1")
    assert "No space left on device" in said and "Free it." in said
    assert _inbox(merged.session.project) == [], "its job tells them, once"


def test_report_outside_is_refused_while_the_job_waits_its_own_retry(merged):
    """#1294 (5158013, I): the TL reported a card to the operators before its own rate-limit
    retry, already registered on the job, was due — nothing about a card goes to the operators
    while a timer it set for itself still runs."""
    from datetime import UTC, datetime, timedelta

    soon = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    merged.parked(merged.card)
    merged.jobs[0]["action"].update(kind="rate_limit", wakes_at=soon)
    text, refused = _outside(merged, number=merged.card)
    assert refused and soon in text and "Nothing was reported" in text


def test_a_cause_outside_with_no_job_is_told_to_whoever_runs_the_factory(merged, said):
    _is_a_session(merged)
    text, refused = _outside(merged)
    assert not refused
    [ask] = _inbox(merged.session.project)
    assert "No space left on device" in ask.text and '"kind": "outside"' in ask.payload
    assert merged.call("report_outside", what="x", evidence="", what_must_be_done="y")[1]
