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

WHAT IS PROVEN HERE, on the real local board and tracker, the real action rows and the page's own
functions under node — doubled only where the engine would be asked (`parked._jobs`, the job list,
and `parked.resume`, the signal):

  · a live `on_hold` job of this project is parked, nothing else is, and its recommendation is
    read from the tech-lead's triage;
  · the Pending tab lists it as "#n needs you: …" with the recommendation, and its item opens the
    card (and the side pane, where it is a closed drawer); "what is waiting on me" counts it;
  · the card view carries its comments, the triage first, credentials withheld;
  · a product admin sends a parked card back with an instruction, or narrows it; a non-admin is
    told who may; a decision park and a card that is not parked are refused, saying why;
  · the read-only board opens a clicked card in place, in a drawer with no controls;
  · the role's board section names a parked card as parked, with the recommendation.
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


def _card(tracker, board, *, column: str = "Needs Action", by_product: bool = True) -> str:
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


def test_an_engine_that_could_not_be_read_is_not_nothing_parked(deployment, monkeypatch):
    from beeverforge.product import parked

    monkeypatch.setattr(parked, "_jobs", lambda: None)

    assert parked.read(deployment) is None


# ── the Pending tab, and "what is waiting on me" ─────────────────────────────────────────────────

def test_a_parked_card_is_an_item_of_the_pending_tab_that_opens_it(
        deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    tracker.comment(ref, TRIAGE)
    _engine(monkeypatch, _job(ref))

    out = _act("product_agenda", who=ADMIN, project="acme")

    assert out.ok, out.message
    items = [i for i in out.data["items"] if i["kind"] == "parked"]
    number = ref.lstrip("#")
    assert len(items) == 1, out.data["items"]
    assert items[0]["said"] == f"#{number} needs you: A monthly report", items[0]
    assert items[0]["what"] == RECOMMENDATION, items[0]
    assert items[0]["card"] == number and items[0]["opens"] == "card", items[0]


def test_the_parked_item_is_the_rooms_and_names_nobody():
    from beeverforge.product import agenda
    from beeverforge.product.parked import Parked

    found = {"7": Parked(ref="7", title="A monthly report", recommendation=RECOMMENDATION,
                         since="2026-11-30T10:00:00+00:00")}

    seen = agenda.from_the_parked(found, agenda.Viewer(person=ASKER), language="en")
    hidden = agenda.from_the_parked(found, agenda.Viewer(person=ASKER, may_read_room=False),
                                    language="en")

    assert [(i.kind, i.direction, i.at, i.to) for i in seen] == [
        (agenda.PARKED, agenda.AWAITED, agenda.ROOM, "the room")], seen
    assert hidden == [] and agenda.from_the_parked(None, agenda.Viewer(), language="en") == []


def test_product_pending_lists_a_parked_card_with_the_recommendation(
        deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    tracker.comment(ref, TRIAGE)
    _engine(monkeypatch, _job(ref))

    out = _act("product_pending", who=ADMIN, project="acme")

    assert out.ok, out.message
    rows = [r for r in out.data["pending"] if r["kind"] == "parked"]
    assert len(rows) == 1, out.data["pending"]
    assert rows[0]["recommendation"] == RECOMMENDATION and rows[0]["card"] == ref.lstrip("#")
    assert "token" not in rows[0], "a parked card is answered on the card, never with a token"
    assert out.data["count"] == 1 and "1 card" in out.message, out.message


def test_product_pending_in_a_terminal_prints_the_recommendation_not_an_empty_token(
        deployment, tracker, board, monkeypatch):
    """The sibling path (`beeverforge product pending`): a parked row carries no token, so the line
    under it is the recommendation — never an empty token line."""
    from typer.testing import CliRunner

    from beeverforge.cli import app as cli

    ref = _card(tracker, board)
    tracker.comment(ref, TRIAGE)
    _engine(monkeypatch, _job(ref))

    result = CliRunner().invoke(cli, ["product", "pending", "acme"])

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    row = next(i for i, line in enumerate(lines) if line.lstrip().startswith("parked"))
    assert lines[row + 1].strip() == RECOMMENDATION, result.output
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


# ── the card view: its comments, the triage first ───────────────────────────────────────────────

def test_the_card_view_carries_its_comments_the_triage_first(
        deployment, tracker, board, monkeypatch):
    _engine(monkeypatch)
    ref = _card(tracker, board)
    tracker.comment(ref, "first plain remark")
    tracker.comment(ref, TRIAGE)
    tracker.comment(ref, "newest plain remark, with ghp_abcdefghijklmnopqrstuvwxyz0123456789AB")

    comments = _opened(ADMIN, ref)["comments"]

    assert comments[0]["triage"] is True and comments[0]["body"] == TRIAGE, comments
    assert [c["body"][:12] for c in comments[1:]] == ["newest plain", "first plain "], comments
    assert not any(c["triage"] for c in comments[1:]), comments
    assert "ghp_" not in json.dumps(comments), "a credential reached the product page"


def test_the_read_only_drawer_shows_the_triage_first_and_no_controls():
    card = {"ref": "7", "readable": True, "title": "A monthly report", "column": "Needs Action",
            "body": "the body", "state": "open",
            "comments": [{"author": "tech-lead", "body": TRIAGE, "created_at": "2026-11-30",
                          "triage": True},
                         {"author": "ana", "body": "plain remark", "created_at": "2026-11-29",
                          "triage": False}],
            "parked": {"line": f"Stopped. The tech-lead recommends: {RECOMMENDATION}",
                       "offered": True, "corrects": True, "words": {}}}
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
              "boardReadCard", "boardReadPaint", "cardComments", stubs=stubs)

    html = got["html"]
    assert got["on"] == ["on"] and got["hidden"] == "false" and got["scrim"] == ["on"], got
    assert got["acted"] == [["product_board", {"project": "acme", "card": "7"}]], got
    assert "A monthly report" in html and "data-parked" in html, html
    assert f"Stopped. The tech-lead recommends: {RECOMMENDATION}" in html, html
    assert "data-triage" in html and html.index("Tech-lead triage") < html.index("plain remark")
    for control in ("textarea", "boardCardAsk", "boardEditCard", "boardComment", "pvParked"):
        assert control not in html, f"the read-only drawer draws {control}"
    assert set(re.findall(r'onclick="([^"]*)"', html)) == {"boardCloseCard()"}, html
    assert got["href"] == "", "the read-only drawer navigated away from the board"


# ── a product admin acts on a parked card ───────────────────────────────────────────────────────

def test_the_card_view_offers_the_parked_acts_to_a_product_admin(
        deployment, tracker, board, monkeypatch):
    ref = _card(tracker, board)
    tracker.comment(ref, TRIAGE)
    _engine(monkeypatch, _job(ref))

    shown = _opened(ADMIN, ref)["parked"]

    assert shown["offered"] is True and shown["corrects"] is True, shown
    assert shown["recommendation"] == RECOMMENDATION and RECOMMENDATION in shown["line"], shown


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

    assert shown["offered"] is False and ADMIN in shown["note"], shown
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
    tracker.comment(ref, TRIAGE)
    _engine(monkeypatch, _job(ref))

    role = ProductModule(deployment, agent=_Agent())._role()
    line = next(line for line in role._board_section() if line.startswith(f"- #{ref.lstrip('#')}"))

    assert "parked" in line and RECOMMENDATION in line, line


def test_the_product_cards_parked_block_posts_product_resume_parked():
    card = {"ref": "7", "readable": True,
            "parked": {"offered": True, "corrects": True, "criteria": ["one"],
                       "line": f"Stopped. {RECOMMENDATION}",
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
    assert "pvParkedAsk('narrow')" in got["offered"] and RECOMMENDATION in got["offered"]
    assert "ask po-admin-12" in got["refused"] and "pvParkedAsk" not in got["refused"], got
    assert got["acted"] == [["product_resume_parked",
                             {"project": "acme", "number": "7", "instruction": "Use the cache"}]]
    assert got["said"]["ok"] is True, got


# ── the role reads the park ─────────────────────────────────────────────────────────────────────

class _Agent:
    name = "fake"


def test_the_roles_board_names_a_parked_card_as_parked_with_the_recommendation():
    from beeverforge.product.role import ProductRole

    role = ProductRole(_Agent(), board={7: "In progress", 8: "In progress"},
                       titles={7: "A monthly report", 8: "Another"})
    role.parked = {"7": RECOMMENDATION, "8": ""}
    section = "\n".join(role._board_section())

    seven = next(line for line in section.splitlines() if line.startswith("- #7"))
    eight = next(line for line in section.splitlines() if line.startswith("- #8"))
    assert "parked" in seven and RECOMMENDATION in seven, seven
    assert "parked" in eight and "diagnosis pending" in eight, eight


def test_a_parked_card_keeps_its_mark_when_its_title_is_cut():
    from beeverforge.product.role import ProductRole

    many = {n: "In progress" for n in range(1, 131)}
    role = ProductRole(_Agent(), board=many, titles={n: f"card {n}" for n in many})
    role.parked = {"99": RECOMMENDATION}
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
