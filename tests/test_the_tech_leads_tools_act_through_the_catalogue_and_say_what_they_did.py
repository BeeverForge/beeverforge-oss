"""Every act of the Tech Lead's tools goes through the action catalogue (or the module the product
role writes with), says on the card what was done and why, and where the platform cannot do it the
refusal says so and what to do instead.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.forge.base import Reran, RerunRefused
from beeverforge.roles import techlead_tools
from tests.a_techlead_session import Floor, floor, git_bed  # noqa: F401


def _said_on(floor: Floor, card: str) -> list[str]:
    return [c.body for c in floor.session.desk().module()._tracker().comments(card, limit=30)]


def test_carry_on_resumes_the_job_and_writes_why_on_the_card(floor):
    card = floor.a_card()
    floor.parked(card)
    text, refused = floor.call("carry_on", number=card, why="the registry answers again",
                               choice="retry")
    assert not refused, text
    assert floor.acts("resume") == [("resume", {"issue": card, "choice": "retry"})]
    assert any("I let the stopped work go on. the registry answers again" in b
               for b in _said_on(floor, card))


def test_carry_on_with_no_job_says_to_start_the_card_instead(floor):
    card = floor.a_card()
    text, refused = floor.call("carry_on", number=card, why="x")
    assert refused and "`start`" in text and not floor.performed


def test_give_back_from_a_stop_at_the_merge_sends_the_same_change_back(floor):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    text, refused = floor.call("give_back", number=card, instruction="round half up in total()",
                               why="the sum is off by one")
    assert not refused, text
    assert floor.acts("adjust") == [("adjust", {"issue": card,
                                                "instruction": "round half up in total()"})]


def test_give_back_from_a_park_writes_the_instruction_and_resumes(floor):
    card = floor.a_card()
    floor.parked(card)
    text, refused = floor.call("give_back", number=card, instruction="add the empty case",
                               why="a criterion is not met")
    assert not refused, text
    assert floor.acts("product_resume_parked")[0][1] == {"number": card,
                                                         "instruction": "add the empty case"}


def test_give_back_while_a_builder_is_working_is_refused_with_what_to_do(floor):
    card = floor.a_card()
    floor.worked_on(card)
    text, refused = floor.call("give_back", number=card, instruction="fix it", why="x")
    assert refused and "A builder is working" in text and "platform_fault" in text
    assert not floor.performed


def test_give_back_the_platform_cannot_do_says_so_and_what_to_do_instead(floor):
    card = floor.a_card()
    floor.parked(card)
    floor.refuses["product_resume_parked"] = "the card is not parked on a person"
    text, refused = floor.call("give_back", number=card, instruction="fix it", why="x")
    assert refused and "the card is not parked on a person" in text
    assert "`take`" in text and "`put_aside`" in text and "Nothing was changed" in text


def test_give_back_needs_words_for_the_builder(floor):
    card = floor.a_card()
    floor.parked(card)
    text, refused = floor.call("give_back", number=card, instruction="  ", why="x")
    assert refused and "`instruction` is empty" in text and not floor.performed


def test_run_checks_again_goes_through_the_forges_rerun_and_names_what_ran(floor):
    card = floor.a_card()
    floor.parked(card)
    floor.forge.rerun = Reran(["build", "unit"], left=["lint"])
    text, refused = floor.call("run_checks_again", number=card, why="a test that fails by chance")
    assert not refused, text
    assert "Ran again: build, unit" in text and "lint" in text
    assert "rerun_failed" in floor.forge.calls


def test_run_checks_again_the_forge_refused_is_said_in_its_words(floor):
    card = floor.a_card()
    floor.parked(card)
    floor.forge.rerun = RerunRefused("the build is still running")
    text, refused = floor.call("run_checks_again", number=card, why="x")
    assert refused and "the build is still running" in text and "Nothing was done" in text


def test_run_checks_again_where_nothing_is_red_is_refused(floor):
    card = floor.a_card()
    floor.parked(card)
    floor.forge.rerun = Reran([])
    text, refused = floor.call("run_checks_again", number=card, why="x")
    assert refused and "No blocking check" in text


def test_a_forge_that_cannot_rerun_says_what_to_do_instead(floor):
    card = floor.a_card()
    floor.parked(card)
    floor.forge.rerun_failed = None
    text, refused = floor.call("run_checks_again", number=card, why="x")
    assert refused and "cannot run checks again" in text and "give_back" in text


def test_wait_for_checks_reads_the_end_of_the_checks(floor):
    card = floor.a_card()
    floor.parked(card)
    states = iter(["pending", "pending", "success"])
    floor.forge.pr_ci_status = lambda *, pr: next(states)
    text, refused = floor.call("wait_for_checks", number=card, minutes=3)
    assert not refused and "came to an end: success" in text


def test_wait_for_checks_still_pending_is_not_read_as_nothing_it_can_do(floor):
    """#1294 (5158013): a turn that gives the checks back still running registered a wait
    (`stop_waiting.awaiting`) but came back as a plain string, so the platform read it as a turn
    with no act at all — two such answers gave the stop up though it was correctly held."""
    card = floor.a_card()
    floor.parked(card)
    floor.forge.pr_ci_status = lambda *, pr: "pending"
    desk = floor.desk()

    text, refused = floor.call("wait_for_checks", desk=desk, number=card, minutes=1)

    assert not refused and "still running" in text
    [act] = [a for a in desk.acts() if a.act == "wait_for_checks"]
    assert act.unchanged and not act.written


def test_put_aside_skips_the_job_and_says_what_the_card_needs(floor):
    card = floor.a_card()
    floor.parked(card)
    text, refused = floor.call("put_aside", number=card, why="it needs a rule nobody wrote",
                               what_is_needed="a decision on rounding")
    assert not refused, text
    assert floor.acts("skip") == [("skip", {"issue": card})]
    assert any("What it needs to start again: a decision on rounding" in b
               for b in _said_on(floor, card))


def test_put_aside_with_nothing_said_about_what_is_needed_is_refused(floor):
    card = floor.a_card()
    text, refused = floor.call("put_aside", number=card, why="x", what_is_needed=" ")
    assert refused and "what the card needs" in text and not floor.performed


def test_ask_person_with_no_answer_of_its_own_is_refused(floor):
    card = floor.a_card()
    text, refused = floor.call("ask_person", number=card, question="Round up?", you_would_pick="")
    assert refused and "`you_would_pick` is empty" in text
    assert not any("I would pick" in b for b in _said_on(floor, card))


def test_ask_person_is_refused_while_the_job_waits_its_own_retry(floor):
    """#1294 (5158013, I): asking a person must not jump ahead of the card's own rate-limit or
    self-heal retry, already due to wake the job without anybody."""
    from datetime import UTC, datetime, timedelta

    soon = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    card = floor.a_card()
    floor.jobs[:] = [{"issue": card, "status": "running", "state": "on_hold", "attention": True,
                      "action": {"kind": "rate_limit", "wakes_at": soon}}]
    text, refused = floor.call("ask_person", number=card, question="Round up?",
                               you_would_pick="Half up")
    assert refused and soon in text and "Nothing was asked" in text


def test_ask_person_is_not_refused_once_its_own_retrys_time_has_passed(floor, people):
    """#1294 (delta 2, 8d0c87332, I): a moment long past is no retry that is coming — such a job
    escalates by itself in time (`wakes._PASSES_BY_ITSELF`), and asking about it meanwhile is not
    held up by a clock that has already run out."""
    from datetime import UTC, datetime, timedelta

    past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    card = floor.a_card()
    floor.jobs[:] = [{"issue": card, "status": "running", "state": "on_hold", "attention": True,
                      "action": {"kind": "rate_limit", "wakes_at": past}}]
    text, refused = floor.call("ask_person", number=card, question="Round up?",
                               you_would_pick="Half up")
    assert not refused, text


@pytest.fixture()
def people(monkeypatch):
    """The platform's way to put a question to a person, as it answers."""
    from beeverforge.runtime.temporal import asks

    put = SimpleNamespace(asked=[], answers=[asks.ASKED])

    def ask_first(project, tracker, ticket, questions, **how):
        put.asked.append((str(ticket.id).lstrip("#"), questions, how))
        return asks.Asked(put.answers.pop(0) if len(put.answers) > 1 else put.answers[0],
                          note="as it was told")

    monkeypatch.setattr(asks, "ask_first", ask_first)
    return put


def test_ask_person_frees_the_place_and_puts_the_question_where_the_person_looks(floor, people):
    card = floor.a_card()
    floor.parked(card)
    text, refused = floor.call("ask_person", number=card, question="Should totals round up?",
                               you_would_pick="Round half up, as the invoices do")
    assert not refused, text
    assert floor.performed == [("skip", {"issue": card, "quiet": True})], (
        "an answer may take days, and the skip for it is quiet: the question is the one message")
    [(about, [words], how)] = people.asked
    assert about == card and "Should totals round up?" in words and "Round half up" in words
    assert how["park"] is False, "nothing is parked for the answer"
    assert "was asked" in text


def test_a_question_the_record_answers_is_put_to_nobody(floor, people):
    from beeverforge.runtime.temporal import asks

    people.answers = [asks.ANSWERED]
    text, refused = floor.call("ask_person", number=floor.a_card(), question="Round up?",
                               you_would_pick="Half up")
    assert not refused and "Nobody was asked" in text and "record answers it" in text


def test_a_card_that_names_nobody_asks_the_admins_and_then_says_it_reached_nobody(floor, people):
    from beeverforge.runtime.temporal import asks

    card = floor.a_card()
    people.answers = [asks.NOBODY, asks.ASKED]
    text, refused = floor.call("ask_person", number=card, question="Round up?",
                               you_would_pick="Half up")
    assert not refused, text
    assert [how["asked_of"] for _, _, how in people.asked] == [
        (), tuple(floor.session.project.product.admins)]

    people.answers = [asks.DID_NOT_ASK]
    text, refused = floor.call("ask_person", floor.desk("t2"), number=card, question="And now?",
                               you_would_pick="Half up")
    assert refused and "reached nobody" in text and "platform_fault" in text


def test_the_change_of_a_card_no_job_holds_is_the_one_on_its_own_branch(floor):
    card = floor.a_card()
    floor.session.desk().module()._tracker().comment(
        card, "see https://forge.example/acme/app/pull/99 for the idea")
    floor.forge.found = "https://forge.example/acme/app/pull/7"
    text, refused = floor.call("look", number=card)
    assert not refused and "pull/7" in text
    assert floor.forge.asked_for == [f"beeverforge/{card}"], "never one a comment names"

    floor.forge.found = None
    text, refused = floor.call("look", floor.desk("t2"), number=card)
    assert refused and "could not say which change" in text


def test_look_names_why_pickup_is_held_when_no_job_holds_the_card(floor, monkeypatch):
    """#1294: the session must never read a silent `no job holds this card` as "the dispatcher
    skips my cards" when a held pickup is the real, nameable cause."""
    from beeverforge.roles import pickup_held

    card = floor.a_card()
    monkeypatch.setattr(pickup_held, "of", lambda project: pickup_held.Held(
        "its box is not proved: the box has never been proven", "`beeverforge box prove acme`"))
    text, refused = floor.call("look", number=card)
    assert not refused and "Pickup is HELD" in text and "box has never been proven" in text


def test_start_names_why_pickup_is_held_on_a_fresh_card(floor, monkeypatch):
    from beeverforge.roles import pickup_held

    card = floor.a_card()
    monkeypatch.setattr(pickup_held, "of", lambda project: pickup_held.Held(
        "the poller is paused (rolling)", "`beeverforge poller resume`"))
    text, refused = floor.call("start", cards=[card], why="it is ready")
    assert not refused and "Pickup is HELD" in text and "poller is paused" in text


def test_look_and_start_name_what_holds_the_cards_own_repository(floor, monkeypatch):
    """#1620: a card of another repository of the product is held by that one's box."""
    from beeverforge import box_prove
    from beeverforge.roles import pickup_held
    from beeverforge.runtime import card_repo

    card, api, why = floor.a_card(), "acme/books-api", "its own checks failed on untouched main"
    home, own = card_repo._ref_repo, card_repo._is_default_repo
    monkeypatch.setattr(card_repo, "_ref_repo", lambda project, ref: (
        (api, ref) if str(ref) == str(card) else home(project, ref)))
    monkeypatch.setattr(card_repo, "_is_default_repo",
                        lambda project, repo: repo != api and own(project, repo))
    monkeypatch.setattr(box_prove, "gate_reason",
                        lambda project, *, repo="", **_: why if repo == api else None)
    monkeypatch.setattr(pickup_held, "_the_poller_is_paused", lambda: "")

    for tool, given in (("look", {"number": card}), ("start", {"cards": [card], "why": "ready"})):
        text, refused = floor.call(tool, **given)
        assert not refused and api in text and why in text, tool


def test_what_it_writes_on_a_card_is_marked_as_its_own(floor):
    """An unmarked comment is a person's, and the platform answers a person."""
    from beeverforge.techlead.comments import is_a_reply

    card = floor.a_card()
    floor.parked(card)
    floor.call("carry_on", number=card, why="the cause is gone")
    said = [c.body for c in floor.session.desk().module()._tracker().comments(card, limit=30)]
    mine = [b for b in said if "the cause is gone" in b]
    assert mine and all(is_a_reply(b) for b in mine)


def test_the_log_it_reads_has_no_credential_in_it(floor, monkeypatch):
    card = floor.a_card()
    floor.parked(card)
    monkeypatch.setattr(type(floor.forge), "failed_ci_logs", lambda self, *, pr: (
        "fatal: could not read from https://build:hunter2hunter2@forge.example/acme/app.git"))
    text, refused = floor.call("read_log", number=card)
    assert not refused and "could not read" in text and "hunter2hunter2" not in text


def test_platform_fault_raises_an_operator_notice_with_the_evidence(floor, monkeypatch):
    seen = {}

    class Told:
        id = "n-1"

    def notify(project, **kw):
        seen.update(kw)
        return Told()

    monkeypatch.setattr("beeverforge.ops.notice.notify", notify)
    card = floor.a_card()
    text, refused = floor.call("platform_fault", number=card, what="a pass was given and no builder "
                               "started", evidence="job back at the same stop in 2 s",
                               way_around="set the card aside")
    assert not refused and "n-1" in text
    assert "job back at the same stop in 2 s" in seen["seen"] and seen["kind"] == "defect"
    assert seen["card"] == card


def test_platform_fault_without_evidence_is_refused(floor):
    text, refused = floor.call("platform_fault", what="it broke", evidence=" ", way_around="none")
    assert refused and "no evidence" in text


def test_start_queues_and_puts_a_repair_card_first(floor, monkeypatch):
    card = floor.a_card()
    other = floor.a_card("Closing pack: write the CSV")
    rows = [SimpleNamespace(number=other, column="Para fazer", state="open"),
            SimpleNamespace(number=card, column="Acervo", state="open")]
    monkeypatch.setattr("beeverforge.roles.techlead_tools.product._board", lambda desk: rows)
    # the board names its columns as its deployment does: what is the queue is the board's to say
    monkeypatch.setattr("beeverforge.product.module.ProductModule._stages",
                        lambda self, tickets: {"Para fazer": "todo", "Acervo": "backlog"})
    text, refused = floor.call("start", cards=[card], why="repairs the red main line", first=True)
    assert not refused, text
    assert [n for n, _ in floor.performed] == ["product_ask_queue", "product_ask_reorder"]
    assert floor.performed[1][1] == {"card": card, "before": other}


def test_a_card_put_first_goes_before_the_one_that_starts_next_not_the_newest(floor, monkeypatch):
    """Seen in use: the board read gives the newest card first, so a repair of the main line was
    put before the LAST card of the queue, and five cards that could not pass started ahead."""
    from beeverforge.techlead import sight

    repair = floor.a_card()
    next_up, later, newest = (floor.a_card(f"Closing pack: part {n}") for n in (1, 2, 3))
    rows = [SimpleNamespace(number=n, column="Para fazer", state="open")
            for n in (newest, later, next_up)]
    rows.append(SimpleNamespace(number=repair, column="Acervo", state="open"))
    monkeypatch.setattr("beeverforge.roles.techlead_tools.product._board", lambda desk: rows)
    monkeypatch.setattr("beeverforge.product.module.ProductModule._stages",
                        lambda self, tickets: {"Para fazer": "todo", "Acervo": "backlog"})
    starts = [str(n) for n in (next_up, later, newest)]
    monkeypatch.setattr(sight, "queue", lambda project, **kwargs: sight.Queue(
        cards=[SimpleNamespace(id=n) for n in starts],
        places={n: SimpleNamespace(position=at) for at, n in enumerate(starts, 1)}))

    text, refused = floor.call("start", cards=[repair], why="repairs the red main line", first=True)

    assert not refused, text
    assert floor.performed[1] == ("product_ask_reorder", {"card": repair, "before": next_up})


def test_cards_put_first_together_keep_the_order_they_were_given(floor, monkeypatch):
    first, second, next_up = (floor.a_card(f"Closing pack: part {n}") for n in (1, 2, 3))
    queue = [next_up]
    rows = [SimpleNamespace(number=n, column="To do", state="open")
            for n in (first, second, next_up)]
    monkeypatch.setattr("beeverforge.roles.techlead_tools.product._board", lambda desk: rows)
    monkeypatch.setattr("beeverforge.roles.techlead_tools._the_queue", lambda desk: list(queue))
    act = techlead_tools._act

    def moved(desk, name, *args, **said):
        if name == "product_ask_reorder":
            queue.insert(queue.index(said["before"]), said["card"])
        return act(desk, name, *args, **said)

    monkeypatch.setattr(techlead_tools, "_act", moved)

    text, refused = floor.call("start", cards=[first, second], why="the two repairs", first=True)

    assert not refused, text
    assert queue == [first, second, next_up]


def test_write_cards_files_a_repair_card_through_the_product_roles_own_function(floor):
    text, refused = floor.call("write_cards", cards=[{
        "title": "Make the totals test stable",
        "objective": "The totals test no longer fails by chance.",
        "criteria": [{"must": "the totals row of the March pack equals the sum of its lines",
                      "proof": "test"}]}], fault=True, requirement_number=1)
    assert not refused, text
    assert any("totals test" in t.title for t in floor.session.board())


def test_a_card_the_tech_lead_cannot_tell_is_said_to_the_role(floor, monkeypatch):
    card = floor.a_card()
    floor.parked(card)

    def broken(self, ref, text):
        raise RuntimeError("tracker down")

    monkeypatch.setattr(type(floor.session.desk().module()._tracker()), "comment", broken)
    text, refused = floor.call("carry_on", number=card, why="x")
    assert not refused and "card could NOT be written on" in text


def test_the_card_is_told_in_the_projects_language(floor):
    card = floor.a_card()
    floor.parked(card)
    floor.session.project.language = "pt-BR"
    floor.call("carry_on", number=card, why="o serviço voltou")
    assert any("Deixei o trabalho parado continuar. o serviço voltou" in b
               for b in _said_on(floor, card))


def test_give_back_from_a_merge_armed_to_go_by_itself_sends_the_change_back_too(floor):
    card = floor.a_card()
    floor.merging_by_itself(card)
    text, refused = floor.call("give_back", number=card, instruction="round half up",
                               why="the sum is off by one")
    assert not refused, text
    assert [name for name, _ in floor.acts()] == ["adjust"]


def test_give_back_while_a_builder_already_mends_the_change_at_the_gate_is_refused(floor):
    card = floor.a_card()
    floor.mended_by_a_builder(card)
    text, refused = floor.call("give_back", number=card, instruction="fix it", why="x")
    assert refused and "builder is working" in text
    assert floor.acts() == []
