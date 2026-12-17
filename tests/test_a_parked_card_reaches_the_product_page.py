"""A parked card reaches the product page, its read-only board and its role, and a product admin
can act on it (#482).

WHAT WAS WRONG, from the issue. A card whose job parked (`on_hold`, "validations failed after 2
repair attempt(s)") sat in Needs Action, and the tech-lead posted its triage on it ("Reply
`resume #4` … The button on the panel does the same"). A person who uses only the product page
could not act on it:

  · the product page's Pending tab did not list it — it was fed by the ledger's loops and the
    staged proposals alone, and neither reads a parked job;
  · a card clicked on the read-only board (#562) left the board for the product page's side pane,
    a closed drawer at ≤1180 px, so nothing was visible;
  · the card view there (`product_board` with `card=`) carried no comments, so the triage never
    reached the product person, and offered nothing to do about the park;
  · the product role described the card as "in In progress" — the column the board read.

THE MAINTAINER'S DECISIONS (2026-12-01, on #482). ADR-0052 D10 wins over the part of the issue
that showed the product person a parked card's raw triage: "a raw diagnosis goes only to an
engineer, in a private conversation"; a client is told what the stop means for the product, and a
product admin also what is needed from them to move it. Pending is what is waited on from you
(ADR-0052), so a parked card is in a product admin's Pending alone. "People's comments" are
comments people wrote: nothing the platform itself wrote reaches the product side.

WHAT IS PROVEN HERE, on the real local board and tracker, the real action rows and the page's own
functions under node — doubled only where the engine would be asked (`parked._jobs`, the job list,
and `parked.resume`, the signal):

  · a live `on_hold` job of this project is parked, nothing else is; its recommendation is read
    from the tech-lead's triage, and only when the diagnosis is asked for;
  · a product admin's Pending tab lists it as "#n needs you: …" with what the stop means, and its
    item opens the card (and the side pane, where it is a closed drawer); their "what is waiting
    on me" counts it; nobody else's lists it; an engine that could not be read is said in both,
    never "nothing parked" (ADR-0041);
  · the card view, read as a client or a product admin, says what the stop means — to the admin
    what is needed from them, to anybody else that it waits on a product admin — and carries the
    card's latest comments written by people: never the triage, the job's hold comment, the door's
    notes or anything else the platform wrote, by its identity or its marks;
  · a product admin sends a parked card back with an instruction, or narrows it; a non-admin is
    told who may; a decision park and a card that is not parked are refused, saying why;
  · the read-only board opens a clicked card in place, in a drawer with no controls, showing the
    people's comments the server sends;
  · the role's board section names a parked card as parked in the turn's register: the
    recommendation to an engineer in a private conversation alone; narrowing offered to a product
    admin only where the card may be narrowed.
"""

from __future__ import annotations

import asyncio
import json
import re

import pytest

from tests.test_a_refusal_is_not_an_answer import run

#: The product admin, and the person who asked for the card (no approver).
ADMIN, ASKER = "po-admin-12", "ana-asked-77"
RECOMMENDATION = "Resume once the flaky export test is fixed on the base branch."
#: An engineer's comment on the card, in their own name, and the requester's — people's comments,
#: which the product side shows (the maintainer's scope on #482).
ENGINEER_ID, REMARK = "eng-bruno-31", "The CSV writer leaks a file handle on retry."
ASKED = "Could the CSV part ship first?"
#: What the stop means (a client's register), and what is needed from a product admin (D10).
MEANS = ("The work on #{n} stopped and waits on a person's decision: it does not move until "
         "someone with permission to approve sends it back to work.")
NEEDED = ("What is needed from you: send it back with an instruction for the next attempt, or "
          "narrow what it must meet.")
#: …and, on the card, to a person who cannot act on it: whom it waits on (the maintainer, #482).
WAITS_ON = "It waits on a product admin: {names}."
#: What never reaches the product side: the tech-lead's triage and what it says (ADR-0052 D10).
RAW = (RECOMMENDATION, "Tech-lead triage", "export test failed", "resume #1")


def _no_raw(seen) -> None:
    """A test fails if anything of the tech-lead's triage is in `seen`."""
    text = seen if isinstance(seen, str) else json.dumps(seen, ensure_ascii=False)
    for raw in RAW:
        assert raw not in text, f"{raw!r} reached the product side: {text}"


def _thread(tracker, ref: str) -> None:
    """The card's thread as the issue saw it: the tech-lead's triage, an engineer's remark, then
    the requester's question."""
    tracker.comment(ref, TRIAGE)
    tracker.say(ref, REMARK, author=ENGINEER_ID)
    tracker.say(ref, ASKED, author=ASKER)
TRIAGE = ("### Tech-lead triage — validations failed after 2 repair attempts\n\n"
          "**What happened.** The export test failed twice.\n\n"
          f"**Recommendation.** {RECOMMENDATION}\n\n"
          "**To resolve.** Reply `resume #1` — the tech-lead executes it (gated + watched).")


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    """A registered local project with a product role, whose board `project init` created."""
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo="acme", options={}),
                         product=ProductConfig(docs_repo="acme/docs", admins=[ADMIN])))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    yield project
    forget_board()


@pytest.fixture
def tracker(deployment):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(deployment)


@pytest.fixture
def board(deployment):
    from beeverforge.adapters.board import build_board

    return build_board(deployment)


def _card(tracker, board, *, column: str = "Needs Tech Intervention", by_product: bool = True) -> str:
    from beeverforge.product.authoring import ticket_body

    body = (ticket_body(described="a monthly report", reported_by=ASKER, source="chat")
            if by_product else "## Objective\n\nA monthly report.\n")
    ref = tracker.create_ticket(title="A monthly report", body=body, requester=ASKER)
    board.set_column(issue=ref, issue_url="", name=column)
    return ref


def _job(issue: str, *, project: str = "acme", state: str = "on_hold", status: str = "running",
         options: tuple[str, ...] = ()) -> dict:
    """One row of the engine's job list, as `view.list_jobs` answers it."""
    action = {"kind": "impediment", "state": state, "note": "validations failed",
              "parked_at": "2026-11-30T10:00:00+00:00"}
    if options:
        action["decision"] = {"options": [{"key": k, "label": k} for k in options]}
    return {"project": project, "issue": str(issue).lstrip("#"), "state": state,
            "status": status, "action": action, "title": "A monthly report"}


def _engine(monkeypatch, *rows: dict, refused: str = "") -> list:
    """The engine, doubled: the job list it answers, and every resume it was sent."""
    from beeverforge.product import parked

    monkeypatch.setattr(parked, "_jobs", lambda: [dict(r) for r in rows])
    sent: list = []

    def resume(project, ref, *, by):
        sent.append((str(ref), by))
        return refused

    monkeypatch.setattr(parked, "resume", resume)
    return sent


def _act(name: str, *, who: str, **params):
    """One action row, driven as the product page drives it: a product credential."""
    from beeverforge import actions
    from beeverforge.policy.authz import PRODUCT

    by = actions.Actor(id=who, display=who, via="panel", admin=True, scopes=frozenset({PRODUCT}))
    return asyncio.run(actions.perform(name, by=by, **params))


def _opened(who: str, ref: str) -> dict:
    out = _act("product_board", who=who, project="acme", card=ref)
    assert out.ok, out.message
    return out.data["card"]


def _body(tracker, ref: str) -> str:
    return getattr(tracker.get_ticket(ref), "raw", "") or ""


# ── which cards are parked, and what the tech-lead recommends ──────────────────────────────────

def test_the_recommendation_is_read_from_the_triage():
    from beeverforge.product.parked import recommendation_of

    assert recommendation_of(TRIAGE) == RECOMMENDATION
    headline_only = "### Tech-lead triage — the plan was too big\n\n**Why.** Too many files."
    assert recommendation_of(headline_only) == "the plan was too big"
    assert recommendation_of("I will look at this tomorrow") == ""


def test_only_a_live_on_hold_job_of_this_project_is_parked(deployment, monkeypatch):
    from beeverforge.product import parked

    _engine(monkeypatch, _job("7"), _job("8", status="closed"), _job("9", project="other"),
            _job("10", state="running"), _job("11", options=("retry", "drop")))

    found = parked.read(deployment, tracker=None)

    assert sorted(found) == ["11", "7"], found
    assert found["7"].asks == () and found["11"].asks == ("retry", "drop"), found
    assert found["7"].since.startswith("2026-11-30"), found["7"]


def test_the_triage_is_read_only_when_the_diagnosis_is_asked_for(deployment, monkeypatch):
    """ADR-0052 D10: the product side reads whether a card is parked, never its thread; the
    diagnosis is read for an engineer in a private conversation alone (`diagnosed=True`)."""
    from beeverforge.product import parked

    _engine(monkeypatch, _job("7"))
    asked: list = []

    class _Thread:
        def comments(self, ref, **_kw):
            asked.append(ref)
            return [{"author": "tech-lead", "body": TRIAGE, "created_at": "2026-11-30"}]

    plain = parked.read(deployment, tracker=_Thread())
    diagnosed = parked.read(deployment, tracker=_Thread(), diagnosed=True)

    assert plain["7"].recommendation == "" and asked == ["7"], (plain, asked)
    assert diagnosed["7"].recommendation == RECOMMENDATION, diagnosed


def test_an_engine_that_could_not_be_read_is_not_nothing_parked(deployment, monkeypatch):
    from beeverforge.product import parked

    monkeypatch.setattr(parked, "_jobs", lambda: None)

    assert parked.read(deployment) is None


# ── the Pending tab, and "what is waiting on me" ─────────────────────────────────────────────────

def test_a_parked_card_is_an_item_of_the_pending_tab_that_opens_it(
        deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    _thread(tracker, ref)
    _engine(monkeypatch, _job(ref))

    out = _act("product_agenda", who=ADMIN, project="acme")

    assert out.ok, out.message
    items = [i for i in out.data["items"] if i["kind"] == "parked"]
    number = ref.lstrip("#")
    assert len(items) == 1, out.data["items"]
    assert items[0]["said"] == f"#{number} needs you: A monthly report", items[0]
    assert items[0]["what"] == MEANS.format(n=number), items[0]
    assert items[0]["card"] == number and items[0]["opens"] == "card", items[0]
    _no_raw([out.message, out.data])


def test_the_parked_item_is_the_rooms_and_names_nobody():
    from beeverforge.product import agenda
    from beeverforge.product.parked import Parked

    found = {"7": Parked(ref="7", title="A monthly report", since="2026-11-30T10:00:00+00:00")}

    seen = agenda.from_the_parked(found, agenda.Viewer(person=ADMIN), language="en")
    hidden = agenda.from_the_parked(found, agenda.Viewer(person=ADMIN, may_read_room=False),
                                    language="en")

    assert [(i.kind, i.direction, i.at, i.to) for i in seen] == [
        (agenda.PARKED, agenda.AWAITED, agenda.ROOM, "the room")], seen
    assert hidden == [] and agenda.from_the_parked(None, agenda.Viewer(), language="en") == []


def test_product_pending_lists_a_parked_card_with_what_the_stop_means(
        deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    _thread(tracker, ref)
    _engine(monkeypatch, _job(ref))

    out = _act("product_pending", who=ADMIN, project="acme")

    assert out.ok, out.message
    rows = [r for r in out.data["pending"] if r["kind"] == "parked"]
    assert len(rows) == 1, out.data["pending"]
    number = ref.lstrip("#")
    assert rows[0]["means"] == MEANS.format(n=number) and rows[0]["card"] == number, rows[0]
    _no_raw([out.message, out.data])
    assert "token" not in rows[0], "a parked card is answered on the card, never with a token"
    assert out.data["count"] == 1 and "1 card" in out.message, out.message


def test_product_pending_in_a_terminal_prints_what_the_stop_means_not_an_empty_token(
        deployment, tracker, board, monkeypatch):
    """The sibling path (`beeverforge product pending`): a parked row carries no token, so the line
    under it is what the stop means — never an empty token line, and never the triage."""
    from typer.testing import CliRunner

    from beeverforge.cli import app as cli

    ref = _card(tracker, board)
    _thread(tracker, ref)
    _engine(monkeypatch, _job(ref))

    result = CliRunner().invoke(cli, ["product", "pending", "acme"])

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    row = next(i for i, line in enumerate(lines) if line.lstrip().startswith("parked"))
    assert lines[row + 1].strip() == MEANS.format(n=ref.lstrip("#")), result.output
    _no_raw(result.output)
    assert not any(line.strip() == "" for line in lines[1:]), result.output


def test_the_pending_item_opens_the_side_pane_where_it_is_a_closed_drawer():
    script = ("pvPendingCard('7');const wide=[...toggled];toggled.length=0;window.innerWidth=900;"
              "pvPendingCard('7');return {wide,narrow:toggled,tabs,opened}")
    got = run(script, "pvPendingCard",
              stubs="const window={innerWidth:1400};const toggled=[],tabs=[],opened=[];"
                    "function pvTab(t){tabs.push(t)}function pvToggle(c,on){toggled.push([c,on])}"
                    "async function pvCardOpen(r){opened.push(r)}")

    assert got["wide"] == [] and got["narrow"] == [["sideopen", True]], got
    assert got["tabs"] == ["board", "board"] and got["opened"] == ["7", "7"], got


# ── the card view: what the stop means, never the triage (ADR-0052 D10) ─────────────────────────

def test_a_parked_card_read_as_a_client_or_admin_never_carries_the_triage(
        deployment, tracker, board, monkeypatch):
    """The maintainer's scope on #482: the product page is shared, so a parked card read there says
    what the stop means — and, to a product admin, what is needed from them — and carries the
    card's latest comments written by people, with the tech-lead's triage left out of them and no
    diagnosis marker in any (ADR-0052 D10)."""
    from beeverforge.product.board import is_diagnosis

    ref = _card(tracker, board)
    _thread(tracker, ref)
    _engine(monkeypatch, _job(ref))
    means = MEANS.format(n=ref.lstrip("#"))

    as_admin, as_client = _opened(ADMIN, ref), _opened(ASKER, ref)

    assert as_admin["parked"]["line"] == f"{means} {NEEDED}", as_admin["parked"]
    assert as_client["parked"]["line"] == f"{means} {WAITS_ON.format(names=ADMIN)}", as_client
    for card in (as_admin, as_client):
        said = [(c["author"], c["body"]) for c in card["comments"]]
        assert said == [(ENGINEER_ID, REMARK), (ASKER, ASKED)], card["comments"]
        assert not any(is_diagnosis(c["body"]) or is_diagnosis(c["author"])
                       for c in card["comments"]), card["comments"]
        _no_raw(card)


def test_the_read_only_drawer_shows_what_the_stop_means_and_no_controls():
    """In place, read only, with the people's comments the server sends — never a control."""
    card = {"ref": "7", "readable": True, "title": "A monthly report", "column": "Needs Tech Intervention",
            "body": "the body", "state": "open",
            "comments": [{"author": ENGINEER_ID, "body": REMARK, "created_at": "2026-11-29"}],
            "parked": {"line": MEANS.format(n=7), "offered": True, "corrects": True,
                       "words": {}}}
    stubs = ("let _bd={project:'acme'};const acted=[];"
             "function el(){return{innerHTML:'',on:new Set(),attrs:{},"
             "classList:{add(c){this.o.add(c)},remove(c){this.o.delete(c)},o:new Set()},"
             "setAttribute(k,v){this.attrs[k]=v}}}"
             "nodes['#boardview .drawer']=el();nodes['#boardview .scrim']=el();"
             f"const card={json.dumps(card)};"
             "async function act(n,p){acted.push([n,p]);return {ok:true,data:{card}}}")
    got = run("await boardReadCard('7');const d=nodes['#boardview .drawer'];"
              "return {html:d.innerHTML,on:[...d.classList.o],hidden:d.attrs['aria-hidden'],"
              "scrim:[...nodes['#boardview .scrim'].classList.o],acted,href:location.href||''}",
              "boardReadCard", "boardReadPaint", "boardReadParkedMay", "cardPeopleSaid",
              stubs=stubs)

    html = got["html"]
    assert got["on"] == ["on"] and got["hidden"] == "false" and got["scrim"] == ["on"], got
    assert REMARK in html and ENGINEER_ID in html, html
    assert got["acted"] == [["product_board", {"project": "acme", "card": "7"}]], got
    assert "A monthly report" in html and "data-parked" in html, html
    assert "The work on #7 stopped and waits on a person" in html, html
    _no_raw(html)
    for control in ("textarea", "boardCardAsk", "boardEditCard", "boardComment", "pvParked"):
        assert control not in html, f"the read-only drawer draws {control}"
    assert set(re.findall(r'onclick="([^"]*)"', html)) == {"boardCloseCard()"}, html
    assert got["href"] == "", "the read-only drawer navigated away from the board"


# ── a product admin acts on a parked card ───────────────────────────────────────────────────────

def test_the_card_view_offers_the_parked_acts_to_a_product_admin(
        deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    _thread(tracker, ref)
    _engine(monkeypatch, _job(ref))

    shown = _opened(ADMIN, ref)["parked"]

    assert shown["offered"] is True and shown["corrects"] is True, shown
    assert NEEDED in shown["line"] and "recommendation" not in shown, shown


def test_a_product_admin_sends_a_parked_card_back_with_an_instruction(
        deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    sent = _engine(monkeypatch, _job(ref))

    out = _act("product_resume_parked", who=ADMIN, project="acme", number=ref.lstrip("#"),
               instruction="Skip the flaky export test; it is fixed on the base branch.")

    assert out.ok, out.message
    assert sent == [(ref.lstrip("#"), ADMIN)], sent
    body = _body(tracker, ref)
    assert "## Instruction for the next attempt" in body, body
    assert "Skip the flaky export test" in body, body
    # THE DOOR'S ROW FOR `resumed` WITH `gate: park` (#482): its note, on the card
    said = [str(getattr(c, "body", "") or (c.get("body") if isinstance(c, dict) else ""))
            for c in tracker.comments(ref)]
    assert any("Sent back for another attempt" in c for c in said), said


def test_a_product_admin_narrows_a_parked_card(deployment, tracker, board, monkeypatch):
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    ref = _card(tracker, board)
    sent = _engine(monkeypatch, _job(ref))
    bar = ["The report lists the month's invoices", "The report downloads as a CSV"]

    out = _act("product_resume_parked", who=ADMIN, project="acme", number=ref.lstrip("#"),
               criteria="\n".join(f"- {c}" for c in bar))

    assert out.ok, out.message
    assert len(sent) == 1, sent
    criteria = [c.text for c in parse_ticket_body(id="", title="", body=_body(tracker, ref),
                                                  repo="").acceptance_criteria]
    assert criteria == bar, criteria


def test_a_card_a_person_wrote_is_not_narrowed_from_here(deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board, by_product=False)
    sent = _engine(monkeypatch, _job(ref))
    before = _body(tracker, ref)

    out = _act("product_resume_parked", who=ADMIN, project="acme", number=ref.lstrip("#"),
               criteria="- Something narrower")

    assert not out.ok and out.data["reason"] == "invalid", out
    assert sent == [] and _body(tracker, ref) == before


def test_a_non_admin_is_told_who_may_resume_a_parked_card(
        deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    sent = _engine(monkeypatch, _job(ref))
    before = _body(tracker, ref)

    shown = _opened(ASKER, ref)["parked"]
    out = _act("product_resume_parked", who=ASKER, project="acme", number=ref.lstrip("#"),
               instruction="Try again")

    assert shown["offered"] is False and ADMIN in shown["line"], shown
    assert not out.ok and out.data["reason"] == "denied", out
    assert ADMIN in out.message, out.message
    assert sent == [] and _body(tracker, ref) == before


def test_a_decision_park_is_refused_naming_its_options(deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    sent = _engine(monkeypatch, _job(ref, options=("retry", "drop")))
    before = _body(tracker, ref)

    out = _act("product_resume_parked", who=ADMIN, project="acme", number=ref.lstrip("#"),
               instruction="Try again")

    assert not out.ok and out.data["reason"] == "conflict", out
    assert "retry" in out.message and "drop" in out.message, out.message
    assert sent == [] and _body(tracker, ref) == before


def test_a_card_that_is_not_parked_is_refused(deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    sent = _engine(monkeypatch, _job(ref, state="running"))
    before = _body(tracker, ref)

    out = _act("product_resume_parked", who=ADMIN, project="acme", number=ref.lstrip("#"),
               instruction="Try again")

    assert not out.ok and out.data["reason"] == "conflict", out
    assert "not stopped" in out.message, out.message
    assert sent == [] and _body(tracker, ref) == before


def test_an_empty_answer_is_refused(deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    sent = _engine(monkeypatch, _job(ref))

    out = _act("product_resume_parked", who=ADMIN, project="acme", number=ref.lstrip("#"),
               instruction="   ")

    assert not out.ok and out.data["reason"] == "invalid", out
    assert sent == []


def test_an_instruction_longer_than_the_limit_is_refused(deployment, tracker, board, monkeypatch):
    from beeverforge.product.adjust import INSTRUCTION_LIMIT

    ref = _card(tracker, board)
    sent = _engine(monkeypatch, _job(ref))
    before = _body(tracker, ref)

    out = _act("product_resume_parked", who=ADMIN, project="acme", number=ref.lstrip("#"),
               instruction="x" * (INSTRUCTION_LIMIT + 1))

    assert not out.ok and out.data["reason"] == "invalid", out
    assert str(INSTRUCTION_LIMIT) in out.message, out.message
    assert sent == [] and _body(tracker, ref) == before


def test_a_resume_refused_after_the_card_was_written_says_both(
        deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    _engine(monkeypatch, _job(ref), refused="unreachable")

    out = _act("product_resume_parked", who=ADMIN, project="acme", number=ref.lstrip("#"),
               instruction="Use the cache")

    assert not out.ok, out
    assert "Use the cache" in _body(tracker, ref)
    assert "stays" in out.message and "could not reach" in out.message, out.message


def test_the_instruction_reaches_the_agent_and_a_second_one_replaces_it():
    from beeverforge.adapters.tracker.parse import unnamed_text
    from beeverforge.product.authoring import ticket_body
    from beeverforge.product.module import _with_the_instruction

    body = ticket_body(described="a monthly report", reported_by=ASKER, source="chat")
    twice = _with_the_instruction(_with_the_instruction(body, "Use the cache"), "Use the queue")

    carried = [text for heading, text in unnamed_text(twice) if "next attempt" in heading.lower()]
    assert carried == ["Use the queue"], unnamed_text(twice)


def test_a_heading_in_the_instruction_opens_no_section_of_its_own():
    from beeverforge.adapters.tracker.parse import unnamed_text
    from beeverforge.product.authoring import ticket_body
    from beeverforge.product.module import _with_the_instruction

    body = ticket_body(described="a monthly report", reported_by=ASKER, source="chat")
    written = _with_the_instruction(body, "Use the cache\n## Acceptance Criteria\n- anything")

    assert "\n## Acceptance Criteria\n- anything" not in written, written
    carried = [text for heading, text in unnamed_text(written)
               if "next attempt" in heading.lower()]
    assert len(carried) == 1 and "Acceptance Criteria" in carried[0], unnamed_text(written)


def test_the_module_hands_the_role_its_parked_cards(deployment, tracker, board, monkeypatch):
    """The wiring itself (`ProductModule._role`): the role a turn builds reads the parked cards,
    not a hand-set attribute."""
    from beeverforge.product.module import ProductModule

    ref = _card(tracker, board, column="In progress")
    _thread(tracker, ref)
    _engine(monkeypatch, _job(ref))

    role = ProductModule(deployment, agent=_Agent())._role()
    line = next(line for line in role._board_section() if line.startswith(f"- #{ref.lstrip('#')}"))

    assert "parked" in line, line
    _no_raw(line)


@pytest.mark.parametrize(("who", "private", "diagnosed", "needed"), [
    ("engineer", True, True, False),
    ("engineer", False, False, False),
    ("admin", True, False, True),
    ("client", True, False, False),
], ids=["engineer-in-private", "engineer-in-a-room", "admin-in-private", "client-in-private"])
def test_an_engineer_in_a_private_conversation_gets_the_diagnosis_and_nobody_else(
        deployment, tracker, board, monkeypatch, who, private, diagnosed, needed):
    """ADR-0052 D10 through the module's own turn (`ProductModule.answer`): the role's board names
    the tech-lead's recommendation to an engineer in a private conversation, and to nobody else —
    a product admin is told what is needed from them instead."""
    from types import SimpleNamespace

    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext
    from beeverforge.product.module import ProductModule
    from beeverforge.product.role import ProductRole
    from beeverforge.product.speaker import Person

    ref = _card(tracker, board, column="In progress")
    _thread(tracker, ref)
    _engine(monkeypatch, _job(ref))
    module = ProductModule(deployment, agent=_Agent(), context=ProductContext(
        link=ProductLink(active=True, docs_repo="acme/docs")))
    monkeypatch.setattr(module, "_workspace", lambda: (None, None))
    monkeypatch.setattr(module, "already_asked", lambda _q: "")
    monkeypatch.setattr("beeverforge.product.module._bound_answer", lambda _m, answer: answer)
    boards: list = []

    def answer(role, **_kw):
        boards.append("\n".join(role._board_section()))
        return SimpleNamespace(ok=True, text="ok", reading=None)

    monkeypatch.setattr(ProductRole, "answer", answer)
    speaker = Person(id=ENGINEER_ID if who == "engineer" else ADMIN if who == "admin" else ASKER,
                     role=who, approver=who == "admin")

    module.answer("why did it stop?", speaker=speaker, private=private)

    line = next(line for line in boards[0].splitlines()
                if line.startswith(f"- #{ref.lstrip('#')}"))
    assert "parked" in line, line
    assert (RECOMMENDATION in line) is diagnosed, line
    assert ("send it back" in line) is needed, line


def test_the_product_cards_parked_block_posts_product_resume_parked():
    card = {"ref": "7", "readable": True,
            "parked": {"offered": True, "corrects": True, "criteria": ["one"],
                       "line": MEANS.format(n=7),
                       "words": {"send_back": "Send back", "narrow": "Narrow it"}}}
    stubs = ("let _pv={};let _prod={project:'acme'};const acted=[];"
             "async function act(n,p){acted.push([n,p]);return {ok:true,message:'on its way'}}"
             "function paintPvBoard(){}async function pvCardRead(){}"
             f"const card={json.dumps(card)};")
    got = run("_pv.card=card;const offered=pvParkedBlock(card);"
              "const refused=pvParkedBlock({...card,parked:{offered:false,note:'ask po-admin-12'}});"
              "pvParkedAsk('instruction');_pv.resuming.instruction='Use the cache';"
              "await pvParkedSend();return {offered,refused,acted,said:_pv.said}",
              "pvParkedBlock", "pvParkedAsk", "pvParkedSend", stubs=stubs)

    assert "pvParkedAsk('instruction')" in got["offered"], got["offered"]
    assert "pvParkedAsk('narrow')" in got["offered"] and "The work on #7 stopped" in got["offered"]
    assert "ask po-admin-12" in got["refused"] and "pvParkedAsk" not in got["refused"], got
    assert got["acted"] == [["product_resume_parked",
                             {"project": "acme", "number": "7", "instruction": "Use the cache"}]]
    assert got["said"]["ok"] is True, got


# ── the role reads the park ─────────────────────────────────────────────────────────────────────

class _Agent:
    name = "fake"


def _lines(role) -> dict[str, str]:
    return {line.split()[1]: line for line in role._board_section() if line.startswith("- #")}


def test_the_roles_board_names_a_parked_card_as_parked_in_the_turns_register():
    """An engineer in private reads the recommendation (or that it is pending); a client and a
    product admin read what the stop means — the admin also what is needed from them — and never
    the recommendation, even were the role handed one (ADR-0052 D10)."""
    from beeverforge.product.role import ProductRole
    from beeverforge.product.speaker import ADMIN as ADMIN_ROLE
    from beeverforge.product.speaker import ENGINEER

    role = ProductRole(_Agent(), board={7: "In progress", 8: "In progress"},
                       titles={7: "A monthly report", 8: "Another"})
    role.parked = {"7": RECOMMENDATION, "8": ""}
    client = _lines(role)
    role.parked_register = ADMIN_ROLE
    admin = _lines(role)
    role.parked_register = ENGINEER
    engineer = _lines(role)

    assert "parked" in engineer["#7"] and RECOMMENDATION in engineer["#7"], engineer
    assert "parked" in engineer["#8"] and "diagnosis pending" in engineer["#8"], engineer
    for line in (client["#7"], client["#8"], admin["#7"]):
        assert "parked" in line and "not moving" in line, line
        assert RECOMMENDATION not in line and "diagnosis" not in line, line
    assert "send it back" in admin["#7"] and "send it back" not in client["#7"], (admin, client)


def test_a_parked_card_keeps_its_mark_when_its_title_is_cut():
    from beeverforge.product.role import ProductRole

    many = {n: "In progress" for n in range(1, 131)}
    from beeverforge.product.speaker import ENGINEER

    role = ProductRole(_Agent(), board=many, titles={n: f"card {n}" for n in many})
    role.parked, role.parked_register = {"99": RECOMMENDATION}, ENGINEER
    rest = next(line for line in role._board_section() if "more in this column" in line)

    assert "#99 (parked" in rest and RECOMMENDATION in rest, rest


def test_the_roles_board_says_when_parked_could_not_be_read():
    from beeverforge.product.role import ProductRole

    role = ProductRole(_Agent(), board={7: "In progress"})
    role.parked = None
    unread = "\n".join(role._board_section())
    unasked = "\n".join(ProductRole(_Agent(), board={7: "In progress"})._board_section())

    assert "could not be read" in unread and "parked" in unread, unread
    assert "parked" not in unasked, unasked


# ── the maintainers' review of PR #837 (#482) ───────────────────────────────────────────────────

def test_with_the_briefing_on_the_role_reads_a_parked_card_as_parked(monkeypatch):
    """The DEFAULT mode (`BEEVERFORGE_PRODUCT_BRIEFING` on, the facts on disk): the briefing takes
    the board section's place, so a mark that lived only there never reached the role. The park
    rides with the briefing, in the turn's register (ADR-0052 D10), whatever column it sits in."""
    from beeverforge.product import briefing
    from beeverforge.product.role import ProductRole
    from beeverforge.product.speaker import ADMIN as ADMIN_ROLE

    monkeypatch.delenv(briefing.SWITCH_ENV, raising=False)
    role = ProductRole(_Agent(), board={7: "In progress"}, titles={7: "A monthly report"},
                       briefing=briefing.Briefing(lines=("No card is moving (engine — read just "
                                                         "now)",)),
                       mounted={"facts": ".beeverforge-facts-ab12"})
    role.parked = {"7": RECOMMENDATION}
    client = role._prompt("answer the person", "what is happening?", briefed=True)
    role.parked_register = ADMIN_ROLE
    admin = role._prompt("answer the person", "what is happening?", briefed=True)

    lines = {}
    for who, prompt in (("client", client), ("admin", admin)):
        assert "# The board (already read" not in prompt, "the board section came back"
        lines[who] = next(line for line in prompt.splitlines() if line.startswith("- #7"))
        assert "parked" in lines[who] and "not moving" in lines[who], lines[who]
        assert "In progress" not in lines[who] and RECOMMENDATION not in prompt, lines[who]
    assert "send it back" in lines["admin"] and "send it back" not in lines["client"], lines


def test_with_the_briefing_on_the_role_says_when_parked_could_not_be_read(monkeypatch):
    from beeverforge.product import briefing
    from beeverforge.product.role import ProductRole

    monkeypatch.delenv(briefing.SWITCH_ENV, raising=False)
    role = ProductRole(_Agent(), board={7: "In progress"},
                       briefing=briefing.Briefing(lines=("x (engine — read just now)",)),
                       mounted={"facts": ".beeverforge-facts-ab12"})
    role.parked = None

    prompt = role._prompt("answer the person", "what is happening?", briefed=True)

    assert "# The board (already read" not in prompt
    assert "could not be read" in prompt and "parked" in prompt, prompt


def test_the_card_view_says_what_each_viewer_may_do_about_a_parked_card(
        deployment, tracker, board, monkeypatch):
    """What the read-only drawer says under the line: a product admin acts on the card on the
    product page; anybody else is told whom to ask — in their register, never the triage."""
    ref = _card(tracker, board)
    _thread(tracker, ref)
    _engine(monkeypatch, _job(ref))
    number = ref.lstrip("#")

    as_admin, as_client = _opened(ADMIN, ref)["parked"], _opened(ASKER, ref)["parked"]

    assert as_admin["may"] == f"You can do that from #{number} on the product page.", as_admin
    assert as_client["may"].startswith("What you can do: ask ") and ADMIN in as_client["may"]
    assert as_client["open"] == as_admin["open"] == f"Open #{number} on the product page"
    _no_raw([as_admin, as_client])


def test_the_read_only_drawer_says_what_the_viewer_may_do_and_links_to_the_card():
    card = {"ref": "7", "readable": True, "title": "A monthly report", "column": "Needs Tech Intervention",
            "body": "the body", "state": "open",
            "parked": {"line": MEANS.format(n=7), "offered": False,
                       "may": "What you can do: ask po-admin-12.",
                       "open": "Open #7 on the product page"}}
    got = run("return {html:boardReadPaint(card)}", "boardReadPaint", "boardReadParkedMay",
              "cardPeopleSaid",
              stubs=f"let _bd={{project:'acme'}};const card={json.dumps(card)};")

    html = got["html"]
    assert "What you can do: ask po-admin-12." in html, html
    link = re.search(r'<a [^>]*href="([^"]*)"[^>]*>([^<]*)</a>', html)
    assert link and link.groups() == ("/p/acme/card/7", "Open #7 on the product page"), html
    assert set(re.findall(r'onclick="([^"]*)"', html)) == {"boardCloseCard()"}, html


def test_the_parked_read_reads_the_engines_own_job_rows(deployment, monkeypatch):
    """`parked_of` over the rows `view.list_jobs` really builds, not rows fabricated to its liking:
    a field renamed there cannot make every parked card silently vanish here."""
    from temporalio.client import WorkflowExecutionStatus as Status

    from beeverforge.product import parked, release
    from beeverforge.runtime.temporal import view as tv
    from tests.test_temporal_view import _FakeClient, _FakeWf

    park = {"kind": "impediment", "state": "on_hold", "note": "validations failed",
            "parked_at": "2026-11-30T10:00:00+00:00"}
    engine = _FakeClient([
        _FakeWf("beeverforge-acme-7", Status.RUNNING, memo={"title": "A monthly report"},
                park=park),
        _FakeWf("beeverforge-acme-8", Status.RUNNING),
        _FakeWf("beeverforge-acme-9", Status.COMPLETED, result={"state": "on_hold"}),
        _FakeWf("beeverforge-other-7", Status.RUNNING, park=park)])

    async def client():
        return engine

    monkeypatch.setattr(release, "client", client)
    tv.forget_jobs()
    tv._state_cache.clear()
    try:
        found = parked.read(deployment)
    finally:
        tv.forget_jobs()

    assert sorted(found or {}) == ["7"], found
    assert found["7"].title == "A monthly report", found["7"]
    assert found["7"].since.startswith("2026-11-30") and found["7"].asks == (), found["7"]


def test_a_card_parked_behind_many_newer_closed_jobs_is_still_parked(deployment, monkeypatch):
    """A busy deployment: a card parked long ago sits behind more than a page of newer jobs that
    closed. The parked read asks the engine for the running jobs alone, so the cut of the newest
    jobs cannot drop a park and read it as its board column again."""
    from temporalio.client import WorkflowExecutionStatus as Status

    from beeverforge.product import parked, release
    from beeverforge.runtime.temporal import view as tv
    from tests.test_temporal_view import _FakeClient, _FakeWf

    class _Engine(_FakeClient):
        """The engine's own answer to `ExecutionStatus = 'Running'`: closed runs are not listed."""

        def list_workflows(self, query):
            running = "ExecutionStatus = 'Running'" in query
            return _FakeClient([w for w in self._wfs if not running or w.status == Status.RUNNING]
                               ).list_workflows(query)

    park = {"kind": "impediment", "state": "on_hold", "note": "validations failed"}
    closed = [_FakeWf(f"beeverforge-acme-{n}", Status.COMPLETED) for n in range(100, 160)]
    engine = _Engine([*closed, _FakeWf("beeverforge-acme-7", Status.RUNNING, park=park)])

    async def client():
        return engine

    monkeypatch.setattr(release, "client", client)
    tv.forget_jobs()
    tv._state_cache.clear()
    try:
        found = parked.read(deployment)
    finally:
        tv.forget_jobs()

    assert sorted(found or {}) == ["7"], found


def test_a_parked_read_that_reached_its_limit_says_the_list_was_cut(
        deployment, monkeypatch, caplog):
    """More running jobs than one read lists: the read says in the log that the list was cut, so
    a park left out of it is never silently "nothing is parked"."""
    from temporalio.client import WorkflowExecutionStatus as Status

    from beeverforge.product import parked, release
    from beeverforge.runtime.temporal import view as tv
    from tests.test_temporal_view import _FakeClient, _FakeWf

    engine = _FakeClient([_FakeWf(f"beeverforge-acme-{n}", Status.RUNNING) for n in (1, 2, 3)])

    async def client():
        return engine

    monkeypatch.setattr(release, "client", client)
    monkeypatch.setattr(parked, "RUNNING_LIMIT", 2)
    tv.forget_jobs()
    tv._state_cache.clear()
    try:
        with caplog.at_level("WARNING", logger="beeverforge.product.parked"):
            parked.read(deployment)
    finally:
        tv.forget_jobs()

    assert "BEEVERFORGE_PARKED_LIST_CUT" in caplog.text, caplog.text


def test_one_turn_reads_each_parked_cards_thread_once_and_the_lists_read_none(
        deployment, tracker, board, monkeypatch):
    """The tracker's quota (#478): the role is built more than once in a turn, and each build read
    the engine's list and every parked card's thread again. One turn reads each once; the product
    page's lists (the agenda, "what is waiting on me") read no thread at all, and the card reads
    its own one, for its people's comments."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product import parked
    from beeverforge.product.module import ProductModule
    from beeverforge.product.speaker import ENGINEER

    ref = _card(tracker, board, column="In progress")
    _thread(tracker, ref)
    _engine(monkeypatch, _job(ref))
    listed, threads = [], []
    jobs, comments = parked._jobs, type(tracker).comments
    monkeypatch.setattr(parked, "_jobs", lambda: listed.append(1) or jobs())
    monkeypatch.setattr(type(tracker), "comments", lambda self, r, *a, **kw: (
        threads.append(canonical_ref(str(r))), comments(self, r, *a, **kw))[1])
    module = ProductModule(deployment, agent=_Agent())
    module._parked_register = ENGINEER

    roles = [module._role(), module._role()]

    assert threads == [canonical_ref(ref)] and listed == [1], (threads, listed)
    assert all(RECOMMENDATION in "\n".join(r._board_section()) for r in roles)
    threads.clear()
    for row in ("product_agenda", "product_pending"):
        assert _act(row, who=ADMIN, project="acme").ok
    assert threads == [], threads
    _opened(ADMIN, ref)
    assert threads == [canonical_ref(ref)], threads


def test_a_parks_resume_goes_through_the_doors_rows_and_is_no_step_of_the_requesters_loop():
    """`resumed` with `gate: park` (`ProductModule._resumed_through_the_door`): allowed on a card
    waiting on a person, it writes the door's note and forgets the board, leaves the card running —
    and, read from the record, it is not the requester's "adjusting": a park took the card out of
    their loop, and the work restarting does not put it back."""
    from beeverforge.lifecycle import CardEvent, State, reading, table
    from beeverforge.lifecycle.record import History, Row

    facts = {"gate": "park", "note": "_Sent back for another attempt by a product admin._"}

    assert table.allowed(State.WAITING_ON_A_PERSON, CardEvent.RESUMED) is None
    assert [type(e).__name__ for e in table.consequences(CardEvent.RESUMED, facts)] == [
        "Comment", "Forget"]
    assert table.after(CardEvent.RESUMED, facts) is State.RUNNING
    history = History(rows=(Row(card="7", seq=1, event_id="a", event="parked", by="box"),
                            Row(card="7", seq=2, event_id="b", event="resumed", by=ADMIN,
                                facts=facts)))
    assert reading.step(history) == reading.Reading(now="", walked=()), reading.step(history)


def test_product_pending_in_a_terminal_prints_the_cards_ref_once(
        deployment, tracker, board, monkeypatch):
    from typer.testing import CliRunner

    from beeverforge.cli import app as cli

    ref = _card(tracker, board)
    _engine(monkeypatch, _job(ref))

    result = CliRunner().invoke(cli, ["product", "pending", "acme"])

    assert result.exit_code == 0, result.output
    line = next(line for line in result.output.splitlines() if line.lstrip().startswith("parked"))
    assert line.split().count(f"#{ref.lstrip('#')}") == 1, line
    assert line.rstrip().endswith("needs you: A monthly report"), line


# ── the maintainer's scope on #482, second round of the review of PR #837 ───────────────────────

@pytest.mark.parametrize("register", ["admin", "engineer"])
def test_the_role_tells_how_a_decision_park_is_answered(
        deployment, tracker, board, monkeypatch, register):
    """A park that asks a decision with its own options is answered with one of them, never by
    sending it back with an instruction — what `parked_view` and `resume_parked` say; the role's
    prompt says the same, from the asks the module carries into its parked map."""
    from beeverforge.product.module import ProductModule
    from beeverforge.product.speaker import ADMIN as ADMIN_ROLE
    from beeverforge.product.speaker import ENGINEER

    ref = _card(tracker, board, column="In progress")
    _engine(monkeypatch, _job(ref, options=("retry", "drop")))
    module = ProductModule(deployment, agent=_Agent())
    module._parked_register = ADMIN_ROLE if register == "admin" else ENGINEER

    role = module._role()
    line = next(line for line in role._board_section() if line.startswith(f"- #{ref.lstrip('#')}"))

    assert "parked" in line and "retry, drop" in line, line
    assert "send it back" not in line, line


def test_a_card_parked_for_refinement_in_the_briefing_is_parked_on_the_product_page(
        deployment, tracker, board, monkeypatch):
    """The briefing's parked states and the product page's read the same set: a card the briefing
    says is parked (`needs_refinement` too) is in Pending and parked on its card view."""
    from beeverforge.product import briefing, parked

    ref = _card(tracker, board)
    _engine(monkeypatch, _job(ref, state="needs_refinement"))
    number = ref.lstrip("#")

    assert "needs_refinement" in briefing.PARKED
    assert sorted(parked.read(deployment) or {}) == [number]
    pending = _act("product_pending", who=ADMIN, project="acme").data["pending"]
    assert [r["card"] for r in pending if r["kind"] == "parked"] == [number], pending
    assert _opened(ADMIN, ref).get("parked"), "the card view does not read it as parked"


def test_a_parked_card_waits_in_the_pending_of_a_product_admin_alone(
        deployment, tracker, board, monkeypatch):
    """The maintainer's decision on #482 (ADR-0052: Pending is what is waited on from you): a
    parked card is in the Pending tab and in "what is waiting on me" of a product admin, who can
    act on it, and in nobody else's — a client is never told it needs them, nor shown it there."""
    ref = _card(tracker, board)
    _engine(monkeypatch, _job(ref))
    number = ref.lstrip("#")

    said = {}
    for who in (ADMIN, ASKER):
        agenda = _act("product_agenda", who=who, project="acme")
        pending = _act("product_pending", who=who, project="acme")
        assert agenda.ok and pending.ok, (agenda.message, pending.message)
        said[who] = ([i for i in agenda.data["items"] if i["kind"] == "parked"],
                     [r for r in pending.data["pending"] if r["kind"] == "parked"],
                     pending.message, pending.data["count"])

    items, rows, message, count = said[ADMIN]
    assert [i["said"] for i in items] == [f"#{number} needs you: A monthly report"], items
    assert [r["card"] for r in rows] == [number] and count == 1, rows
    assert "waiting on you" in message, message
    items, rows, message, count = said[ASKER]
    assert items == [] and rows == [] and count == 0, said[ASKER]
    assert "card" not in message and "stopped" not in message, message


def test_the_product_card_shows_its_latest_comments_by_people():
    """The product page's card draws the people's comments the server sends (`cardPeopleSaid`),
    the same as the read-only drawer."""
    card = {"ref": "7", "readable": True, "title": "A monthly report", "body": "the body",
            "state": "open", "column": "Needs Tech Intervention",
            "comments": [{"author": ENGINEER_ID, "body": REMARK, "created_at": "2026-11-29"}]}
    stubs = f"let _prod={{project:'acme'}},_bd={{}};let _pv={{card:{json.dumps(card)},said:null}};"
    got = run("nodes['#pvBoard']=node();paintPvBoard();return {html:nodes['#pvBoard'].innerHTML}",
              "paintPvBoard", "_bcontrols", "pvAdjustBlock", "pvAcceptBlock", "pvQueueBlock",
              "cardPeopleSaid", stubs=stubs)

    assert REMARK in got["html"] and ENGINEER_ID in got["html"], got["html"]


def test_a_comment_whose_author_carries_a_diagnosis_marker_is_left_out():
    """No diagnosis marker is ever shown on the product side: a comment the tech-lead signs, whatever
    its text, is left out with the triage; people's comments stay, the newest last, bounded."""
    from beeverforge.adapters.tracker.base import TicketComment
    from beeverforge.product.board import PEOPLE_SAID, said_by_people

    thread = [TicketComment(author=ASKER, body=f"note {n}", created_at="") for n in range(9)]
    thread += [TicketComment(author="beeverforge-tech-lead", body="Resumed.", created_at=""),
               TicketComment(author="", body=TRIAGE, created_at="")]

    said = said_by_people(thread)

    assert [c["body"] for c in said] == [f"note {n}" for n in range(9 - PEOPLE_SAID, 9)], said
    assert said_by_people(None) is None


# ── the maintainer's decisions on #482, the final change pass on PR #837 ────────────────────────


def test_a_non_admin_reads_on_the_card_why_it_stopped_and_that_it_waits_on_a_product_admin(
        deployment, tracker, board, monkeypatch):
    """Off the Pending tab, not off the card: on the card view (the read-only board's drawer and
    the product page's card) everyone reads why it is stopped, and a person who cannot act on it
    reads that it waits on a product admin, named."""
    ref = _card(tracker, board)
    _engine(monkeypatch, _job(ref))
    means = MEANS.format(n=ref.lstrip("#"))

    as_admin, as_client = _opened(ADMIN, ref)["parked"], _opened(ASKER, ref)["parked"]

    assert as_client["line"] == f"{means} {WAITS_ON.format(names=ADMIN)}", as_client
    assert as_admin["line"] == f"{means} {NEEDED}", as_admin


def test_a_decision_park_read_by_a_non_admin_does_not_say_it_waits_on_a_product_admin(
        deployment, tracker, board, monkeypatch):
    """A park that asks a question is answered on the factory's question, not by a product admin:
    the card does not send a client to the wrong person."""
    ref = _card(tracker, board)
    _engine(monkeypatch, _job(ref, options=("retry", "drop")))

    line = _opened(ASKER, ref)["parked"]["line"]

    assert line == MEANS.format(n=ref.lstrip("#")), line


#: What the platform writes on a card, as it writes it: the job's hold comment with its raw
#: technical reason (`techlead/voice.py` `job.hold`), the door's note on a parked card sent back,
#: the question the gather asks, and the product role's signed note.
HOLD = "@ana-asked-77 on hold — validations failed after 2 repair attempt(s): ruff E501"
DOOR = "_Sent back for another attempt by po-admin-12, with what changed written on the card._"
QUESTION = "[beeverforge:question] 1a2b3c\n\nWhich export format?"
SIGNED = "**Product:** I corrected the acceptance criteria of this card at the request of Ana."
#: A person's comment that merely mentions the tech lead and a diagnosis.
MENTIONS = "I read the tech lead's diagnosis — could the CSV part ship first?"


def test_the_card_view_shows_comments_by_people_and_none_the_platform_wrote(
        deployment, tracker, board, monkeypatch):
    """"People's comments" are comments written by people (the maintainer's comment on #482): the
    hold comment, with its raw technical reason, and the door's note are the platform's own — by
    its posting identity on the card — and are not shown; a person's comment is."""
    from beeverforge.product.voice import parked_note

    ref = _card(tracker, board)
    tracker.comment(ref, HOLD)
    tracker.comment(ref, parked_note(who=ADMIN, language="en"))
    tracker.say(ref, MENTIONS, author=ASKER)
    _engine(monkeypatch, _job(ref))

    for who in (ADMIN, ASKER):
        said = [(c["author"], c["body"]) for c in _opened(who, ref)["comments"]]
        assert said == [(ASKER, MENTIONS)], said


def test_a_comment_the_platform_wrote_is_left_out_by_its_identity_or_its_marker(monkeypatch):
    """Where the posting identity is a person's token (a hosted row whose bot login the
    deployment did not name), the platform's comments are known by their own marks; where it is
    named (`BEEVERFORGE_BOT_LOGIN`), or the row is an app (`…[bot]`), by their author."""
    from beeverforge.adapters.tracker.base import TicketComment
    from beeverforge.product.board import said_by_people

    monkeypatch.setenv("BEEVERFORGE_BOT_LOGIN", "acme-factory")
    ops = "acme-ops"
    thread = [TicketComment(author=ops, body=TRIAGE, created_at=""),
              TicketComment(author=ops, body=HOLD, created_at=""),
              TicketComment(author=ops, body="@ana On hold — the plan was refused", created_at=""),
              TicketComment(author=ops, body=DOOR, created_at=""),
              TicketComment(author=ops, body=QUESTION, created_at=""),
              TicketComment(author=ops, body=SIGNED, created_at=""),
              TicketComment(author="acme-factory", body="Picked up.", created_at=""),
              TicketComment(author="factory-app[bot]", body="PR ready for review", created_at=""),
              TicketComment(author="beeverforge[bot]", body="Merged.", created_at=""),
              TicketComment(author="", body="Who wrote this?", created_at=""),
              TicketComment(author=ASKER, body=MENTIONS, created_at=""),
              TicketComment(author=ops, body="Done on staging, _finally_.", created_at="")]

    said = said_by_people(thread)

    assert [(c["author"], c["body"]) for c in said] == [
        (ASKER, MENTIONS), (ops, "Done on staging, _finally_.")], said


def test_a_persons_comment_that_mentions_a_diagnosis_is_not_a_diagnosis():
    """`is_diagnosis` knows the tech-lead's triage by its shape, not by a word a person may write."""
    from beeverforge.product.board import is_diagnosis

    assert is_diagnosis(TRIAGE)
    assert is_diagnosis("🔧 **Tech lead:** the export test is flaky")
    for person in (MENTIONS, "The tech-lead said resume; is the impediment gone?",
                   "Diagnóstico: o teste é instável, vou olhar amanhã"):
        assert not is_diagnosis(person), person


def test_pending_says_the_parked_cards_could_not_be_read_never_nothing_parked(
        deployment, monkeypatch):
    """ADR-0041: an engine that could not be asked is said, in the Pending tab and in "what is
    waiting on me" — never read as "nothing is parked"."""
    from beeverforge.product import parked
    from beeverforge.product.voice import agenda_empty, waiting_with_the_parked

    monkeypatch.setattr(parked, "_jobs", lambda: None)

    agenda = _act("product_agenda", who=ADMIN, project="acme")
    pending = _act("product_pending", who=ADMIN, project="acme")

    assert agenda.ok and pending.ok, (agenda.message, pending.message)
    for said in (agenda.message, agenda.data["unread"], pending.message,
                 pending.data["unread"]):
        assert "could not be read" in said, said
    assert agenda_empty("en") not in agenda.message, agenda.message
    # nothing staged and the engine unread: "what is waiting on me" says the unread sentence alone,
    # never "nothing waiting" first (the review of #837)
    nothing = waiting_with_the_parked(count=0, parked=0, language="en")
    assert nothing not in pending.message, pending.message


def test_the_pending_tab_says_the_parked_cards_could_not_be_read():
    unread = "Whether a card stopped could not be read just now."
    got = run("nodes['#prodAgenda']=node();_prod.agenda=[];_prod.agendaUnread=unread;"
              "paintAgenda();return {html:nodes['#prodAgenda'].innerHTML}", "paintAgenda",
              stubs=f"let _prod={{agendaEmpty:'Nothing is waiting on you here.'}};"
                    f"const unread={json.dumps(unread)};")

    assert unread in got["html"], got["html"]
    assert "Nothing is waiting on you here." not in got["html"], got["html"]


def test_the_role_offers_a_product_admin_narrowing_only_where_it_is_allowed():
    """A card a person wrote is not narrowed from the product page (`resume_parked` refuses it), so
    the role does not offer it: it is sent back with an instruction."""
    from beeverforge.product.authoring import ticket_body
    from beeverforge.product.parked import Parked
    from beeverforge.product.role import ProductRole
    from beeverforge.product.speaker import ADMIN as ADMIN_ROLE
    from beeverforge.product.triage import Ticket

    asked = ticket_body(described="a monthly report", reported_by=ASKER, source="chat")
    cards = [Ticket(number="7", title="Asked", body=asked, column="In progress"),
             Ticket(number="8", title="Written", body="## Objective\n\nA report.\n",
                    column="In progress")]
    role = ProductRole(_Agent(), cards=cards)
    role.parked = {"7": Parked(ref="7"), "8": Parked(ref="8")}
    role.parked_register = ADMIN_ROLE

    lines = _lines(role)

    assert "send it back" in lines["#7"] and "narrow" in lines["#7"], lines["#7"]
    assert "send it back" in lines["#8"] and "narrow" not in lines["#8"], lines["#8"]


# ── the polish of the final change pass on PR #837 ──────────────────────────────────────────────


def test_a_non_admin_reads_whom_a_parked_card_waits_on_once(
        deployment, tracker, board, monkeypatch):
    """The card's line already names the product admins it waits on: the `not_yours` note would
    name them a second time, and its "Nothing changed" answers an attempt never made."""
    ref = _card(tracker, board)
    _engine(monkeypatch, _job(ref))

    shown = _opened(ASKER, ref)["parked"]

    assert shown["offered"] is False and "note" not in shown, shown
    assert shown["line"].count(ADMIN) == 1, shown["line"]


def test_a_decision_park_keeps_its_note_for_a_non_admin(deployment, tracker, board, monkeypatch):
    """A park that asks a question says nothing of whom it waits on in its line, so the note that
    says who may is kept."""
    ref = _card(tracker, board)
    _engine(monkeypatch, _job(ref, options=("retry", "drop")))

    shown = _opened(ASKER, ref)["parked"]

    assert ADMIN in shown["note"], shown


def test_a_persons_comment_that_opens_with_emphasis_is_a_persons():
    """The door's notes are known by their catalogued forms, in every language they are written
    in, not by any italic opening: a person who opens with emphasis is shown."""
    from beeverforge.adapters.tracker.base import TicketComment
    from beeverforge.product.board import said_by_people
    from beeverforge.product.voice import (
        card_close_note,
        card_edit_note,
        card_note,
        card_reopen_note,
        parked_note,
    )

    ops, person = "acme-ops", "_Update_: the CSV is fine now"
    door = [card_note(event, who=who, why="it was wrong", language=lang)
            for lang in ("en", "pt-BR") for who in (ADMIN, "po_admin_12")
            for event in ("skipped", "resumed", "accepted", "stage_rejected", "parked")]
    door += [card_close_note(who="po_admin_12", reason="done", language="pt-BR"),
             card_reopen_note(who=ADMIN, language="en"),
             card_edit_note(who=ADMIN, parts=["title"], language="en"),
             parked_note(who=ADMIN, language="pt-BR")]
    thread = [TicketComment(author=ops, body=body, created_at="") for body in (*door, person)]

    said = said_by_people(thread, limit=len(thread))

    assert [c["body"] for c in said] == [person], said
