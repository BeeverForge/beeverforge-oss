"""#692: a card whose job waits on a person offers, in its drawer, exactly what the home page's
"Needs you" and the project page offer for that job — and nothing when nothing waits.

The answers were only on the project page and the home page, so a person who opened the card on the
board had to leave it to act on it. They are NEVER decided from the card's column (the review of
#819): a card in Needs Action may hold a parked job, one at the merge gate, one asking a decision,
or one that ended, and each takes different answers or none. The drawer renders the card's own item
of the inbox with the inbox's own `inboxOptions`, and the item is built here by the server's own
words for a job (`floor.ladder.need_kind` and `answers_offered`), so the drawer and the inbox
cannot disagree. The page's functions run under node; no Docker, no engine.
"""

from __future__ import annotations

import json
import re

import pytest

from beeverforge.floor.ladder import answers_offered, need_kind
from tests.test_a_refusal_is_not_an_answer import run

WORDS = {"close": "Close card", "remove": "Remove from the board", "note": ""}


def _card(**more) -> dict:
    return {"ref": "7", "readable": True, "title": "t", "body": "b", "state": "open",
            "column": "Needs Action", "opened_by_product": "", "started": True, "removes": True,
            "words": WORDS, **more}


def _item(job: dict, project: str = "acme") -> dict:
    """An inbox item for `job`, in the server's own words for it."""
    return {"project": project, "issue": job.get("issue", "7"), "state": job.get("state", ""),
            "kind": need_kind(job), "options": answers_offered(job),
            **({"decision": job["action"]["decision"]} if job.get("action", {}).get("decision")
               else {})}


def _drawer(card: dict, inbox: list | None) -> dict:
    """The drawer's controls for `card` with `inbox` as the page holds it: each answer button's
    action and key (`data-act`, `data-k`), and the inbox's own rendering of the same item."""
    stubs = (f"let _bd={{project:'acme',card:'7',ask:null,data:{{}}}};let _pv={{ask:null}};"
             f"let inbox={json.dumps(inbox)};const CARD={json.dumps(card)};")
    return run("const html=_bcontrols(CARD,'board');"
               "const acts=[...html.matchAll(/data-act=\"([^\"]+)\"[^>]*data-k=\"([^\"]*)\"/g)]"
               ".map(m=>[m[1],m[2]]);"
               "const mine=(inbox||[]).find(it=>it.project==='acme'&&String(it.issue)==='7');"
               "return {acts, same: mine ? html.includes(inboxOptions(mine)) : null}",
               "_bcontrols", "inboxOptions", stubs=stubs)


PARKED = {"issue": "7", "state": "failed", "action": {}}
MERGE = {"issue": "7", "state": "awaiting_your_merge", "action": {"options": None}}
DECISION = {"issue": "7", "state": "awaiting_decision",
            "action": {"decision": {"question": "which?", "options": [
                {"key": "a", "label": "the first"}, {"key": "b", "label": "the second"}]}}}


def test_a_parked_jobs_card_offers_the_inboxs_own_answers_for_it():
    got = _drawer(_card(), [_item(PARKED)])

    assert got["same"] is True, got
    assert ["actJob", "resume"] in got["acts"] and ["actJob", "skip"] in got["acts"], got


def test_a_card_at_the_merge_gate_offers_the_merge_answers_not_a_resume():
    got = _drawer(_card(), [_item(MERGE)])

    assert got["same"] is True, got
    assert ["mergeGate", "merge"] in got["acts"], got
    assert ["actJob", "resume"] not in got["acts"], got


def test_a_card_asking_a_decision_offers_its_options():
    got = _drawer(_card(), [_item(DECISION)])

    assert [a for a in got["acts"] if a[0] == "decide"] == [["decide", "a"], ["decide", "b"]], got


def test_a_card_in_needs_action_whose_job_waits_on_nobody_offers_nothing():
    """The column is not the job: no inbox item, no answer — the engine would refuse one."""
    got = _drawer(_card(), [])

    assert got["acts"] == [], got


def test_another_projects_job_of_the_same_number_is_not_offered():
    got = _drawer(_card(), [_item(PARKED, project="other")])

    assert got["acts"] == [], got


def test_an_inbox_nobody_could_read_offers_nothing():
    assert _drawer(_card(), None)["acts"] == []


def test_the_answers_are_the_ladders_for_each_job():
    """The items above are what `answers_offered` says for each job, so the drawer's buttons are
    the server's, not a list kept on the page."""
    assert [o["key"] for o in answers_offered(PARKED)] == ["resume", "skip"]
    assert "merge" in [o["key"] for o in answers_offered(MERGE)]
    assert re.search("decision", need_kind(DECISION))


def _page_source() -> str:
    from pathlib import Path

    return Path(__file__).resolve().parents[1].joinpath("beeverforge/api/panel.html").read_text()


def _the_pages_click_handling() -> str:
    """The page's own delegated click handling, verbatim: the `ACTS` table and the `document`
    listener that dispatches every `data-act` button. Not a function, so it is cut from the page
    by its first and last lines; a page that moved them fails here, not silently."""
    page = _page_source()
    start = page.index("const ACTS={")
    end = page.index("  run(el.dataset,el);\n});", start) + len("  run(el.dataset,el);\n});")
    return page[start:end]


@pytest.mark.parametrize(("job", "want"), [
    (PARKED, ["actJob", "acme", "7", "resume"]),
    (MERGE, ["mergeGate", "acme", "7", "merge"]),
])
def test_pressing_the_drawers_first_answer_reaches_the_action_the_inbox_calls(job, want):
    """A click on the drawer's first answer goes through the page's own `document` listener and
    `ACTS`, as a click in Needs you does, and reaches the action with the card's project, number
    and key: the buttons carry them themselves, so the drawer's wrapper needs none."""
    stubs = (f"let _bd={{project:'acme',card:'7',ask:null,data:{{}}}};let _pv={{ask:null}};"
             f"let inbox={json.dumps([_item(job)])};const CARD={json.dumps(_card())};"
             "const pressed=[];let listener=null;"
             "document.addEventListener=(n,f)=>{if(n==='click')listener=f};"
             "async function actJob(p,i,a){pressed.push(['actJob',p,i,a])}"
             "async function mergeGate(p,i,k){pressed.push(['mergeGate',p,i,k])}"
             + "".join(f"function {f}(){{}}" for f in (
                 "decide", "dismissJob", "answerQuestion", "openPromote", "submitPromote",
                 "scanNow", "go", "acceptRequirement", "breakDownRequirement", "pvPendingTalk",
                 "pvCardBack", "pvSuggest", "boardOpenCandidate"))
             + _the_pages_click_handling())
    got = run("const html=_bcontrols(CARD,'board');"
              "const b=html.match(/<button[^>]*data-act=[^>]*>/)[0];"
              "const dataset={};for(const m of b.matchAll(/data-([a-z]+)=\"([^\"]*)\"/g))"
              "dataset[m[1]]=m[2].replace(/&quot;/g,'\"').replace(/&amp;/g,'&');"
              "const button={dataset};"
              "listener({target:{closest:s=>s==='[data-act]'?button:null}});"
              "await new Promise(r=>setTimeout(r,0));"
              "return {pressed}",
              "_bcontrols", "inboxOptions", stubs=stubs)

    assert got["pressed"] == [want], got
