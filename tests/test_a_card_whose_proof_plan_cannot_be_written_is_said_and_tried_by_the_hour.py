"""A card whose proof plan cannot be WRITTEN is not started — and is not forgotten (#1294, cause H,
delta reading 4 of 0b19ad254).

Refused at every poll for ever, with the reason only in the worker's log, it was eight paid
rehearsals in eight polls, no word on the card, no word to the operators, and in a lane of one the
good card behind it never started. Causes that last on a real board: an account that may comment
but not edit, an Azure rule (a required field left empty), text the card's door will not take.

THE RULE, at the real door and with the real `AzureBoardsTracker` (only its HTTP client stubbed):
  * the cause is said ONCE on the card, in the project's language, in words a person can act on;
  * the operators are told once, after the third try;
  * from then it is tried once an hour — no rehearsal is paid for in between — and the card behind
    it starts meanwhile;
  * when the cause is gone it starts by itself, and the note does not stand as still true;
  * a start BY NAME is refused with the same words to whoever asked, never silently.
Generic examples only.
"""

# ruff: noqa: F811 — `world` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import asyncio
import html

import pytest

from beeverforge.adapters.azure_devops import AzureDevOpsClient, AzureDevOpsError
from beeverforge.runtime import ready
from beeverforge.runtime.temporal import activities as acts
from beeverforge.testing.vendors import _tracker as build
from tests import test_a_card_is_rehearsed_before_the_lane as door
from tests.test_a_card_is_rehearsed_before_the_lane import git_bed, world  # noqa: F401

pytestmark = pytest.mark.the_door

RULE = "HTTP 400: TF401320: Rule Error for field Cost Center. Error code: Required, InvalidEmpty."
BODY = ("## Objective\n\nRound invoice totals to two decimals.\n\n## Acceptance criteria\n\n- "
        + door.ROUNDING + "\n" + door.SOURCE)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    from beeverforge.product import criterion_kinds

    for kept in (acts._WAITS_SAID, ready._TRIED, ready._SPENT, criterion_kinds.WHY_NOT,
                 criterion_kinds.HELD):
        kept.clear()
    monkeypatch.setattr(ready, "mode_of", lambda project: "gate")


class Ado:
    """What Azure Boards answers, as far as the card's own door and thread need it."""

    values = AzureDevOpsClient.values

    def __init__(self, refuse: str = "") -> None:
        self.refuse, self.said, self.patches = refuse, [], 0
        self.fields = {"System.Title": "Round invoice totals to two decimals",
                       "System.State": "New", "System.WorkItemType": "Product Backlog Item",
                       "System.Description": html.escape(BODY, quote=False),
                       "System.CreatedBy": {"uniqueName": "ana@acme.example"}}

    def call(self, method, path, *, body=None, params=None, project_scoped=True, content_type="",
             api_version=None):
        if path.endswith("/states"):
            return {"value": [{"name": "New", "category": "Proposed"},
                              {"name": "Done", "category": "Completed"}]}
        if path.lower().endswith("/comments"):
            if method == "POST":
                self.said.append(html.unescape(body["text"]))
                return {"id": len(self.said)}
            return {"totalCount": len(self.said), "comments": [
                {"id": i, "text": html.escape(t, quote=False), "format": "markdown",
                 "createdBy": {"uniqueName": "factory@acme"},
                 "createdDate": "2026-12-21T10:00:00.00Z"} for i, t in enumerate(self.said, 1)]}
        if path.startswith("wit/workitems/"):
            if method == "PATCH":
                self.patches += 1
                if self.refuse:
                    raise AzureDevOpsError(f"PATCH {path} failed: {self.refuse}", status=400)
                for op in body:
                    if op["path"] == "/fields/System.Description":
                        self.fields["System.Description"] = op["value"]
            return {"id": 1, "fields": dict(self.fields),
                    "multilineFieldsFormat": {"System.Description": "markdown"}, "relations": []}
        if path == "wit/wiql":
            return {"workItems": []}
        raise AssertionError(f"{method} {path}")


def _on_azure(world, monkeypatch, refuse: str = RULE, language: str = "en"):
    """A queued card whose board is Azure Boards, refusing its plan's write as the board says."""
    if language != "en":
        from beeverforge.registry import ProjectRegistry

        registry = ProjectRegistry()
        registry.set_language("acme", language)
        world.project = registry.get("acme")
    ref = door.queued(world)
    ado = Ado(refuse)
    tracker = build("azure_devops", "shop", organization="acme", project="shop")
    tracker.ado = ado
    monkeypatch.setattr(acts, "_tracker_for", lambda project: tracker)
    return ref, ado


def _poll(world, ref: str, times: int) -> list[ready.Ready]:
    return [ready.before_the_lane(world.project, ref) for _ in range(times)]


@pytest.mark.parametrize("language,words", [
    ("en", "could not write its proof plan"), ("pt-BR", "não conseguiu escrever o plano de provas")])
def test_the_cause_is_said_once_on_the_card_in_words_a_person_can_act_on(
        world, monkeypatch, language, words):
    ref, ado = _on_azure(world, monkeypatch, language=language)

    outs = _poll(world, ref, 8)

    assert [o.ok for o in outs] == [False] * 8
    [note] = [t for t in ado.said if "NOT" in t or "NÃO" in t]
    assert words in note and "Cost Center" in note, note
    assert "`---`" in note, "it names the causes a person can remove"


def test_a_text_the_plan_cannot_be_written_into_says_so_too(world, monkeypatch):
    """The cause is not always the board: text the factory cannot read is a cause as well, and it
    is said as the board's refusals are."""
    ref, ado = _on_azure(world, monkeypatch, refuse="")

    def broken(raw, proofs):
        raise ValueError("the front matter between two `---` lines does not read")

    monkeypatch.setattr("beeverforge.product.authoring.with_proves_with", broken)

    outs = _poll(world, ref, 3)

    assert [o.ok for o in outs] == [False] * 3
    [note] = [t for t in ado.said if "NOT" in t]
    assert "does not read" in note


def test_the_operators_are_told_once_after_the_third_try(world, monkeypatch):
    ref, _ = _on_azure(world, monkeypatch)

    _poll(world, ref, 2)
    assert world.told == []

    _poll(world, ref, 6)
    [word] = world.told
    assert "proof plan" in word and "Cost Center" in word


@pytest.mark.parametrize("mode", ["gate", "shadow"])
def test_no_rehearsal_is_paid_for_again_before_the_hourly_retry(world, monkeypatch, mode):
    """In shadow too — the default: a card whose plan cannot be written is no card the door lets
    start unjudged, since the plan is not a judgment the shadow may waive."""
    monkeypatch.setattr(ready, "mode_of", lambda project: mode)
    ref, ado = _on_azure(world, monkeypatch)

    _poll(world, ref, ready.TRIES)
    paid, tries = len(world.model.prompts), ado.patches
    outs = _poll(world, ref, 5)

    assert (len(world.model.prompts), ado.patches) == (paid, tries), "nothing is paid, or written"
    assert [o.ok for o in outs] == [False] * 5 and "proof plan" in outs[-1].could_not_run
    ready._SPENT[("acme", ready._canonical(ref))] = (0.0, "the hour has passed")
    _poll(world, ref, 1)
    assert ado.patches > tries, "an hour later it is tried once more"


def test_the_cause_gone_it_starts_by_itself_and_the_note_does_not_stand_as_true(
        world, monkeypatch):
    ref, ado = _on_azure(world, monkeypatch)
    _poll(world, ref, ready.TRIES + 2)
    ado.refuse = ""
    ready._SPENT[("acme", ready._canonical(ref))] = (0.0, "the hour has passed")

    out = ready.before_the_lane(world.project, ref)

    assert out.ok, (out.said, out.could_not_run)
    assert any("proof plan of this card could be written now" in t for t in ado.said), ado.said
    assert ready._TRIED.get(("acme", ready._canonical(ref))) is None, "the count starts over"


def test_the_card_behind_it_starts_while_it_waits_its_hour(world, monkeypatch):
    from beeverforge.runtime import lane_places
    from beeverforge.runtime.temporal.io import ReadyInput, ScanInput
    from tests.in_a_worker import run_in_a_worker

    first = door.queued(world)
    second = door.queued(world, "Show the totals by month")
    from beeverforge.adapters.tracker.local import LocalTracker

    real = LocalTracker.update_body_over

    def refusing(self, ref, body, **over):
        if str(ref).lstrip("#") == first:
            raise RuntimeError(RULE)
        return real(self, ref, body, **over)

    monkeypatch.setattr(LocalTracker, "update_body_over", refusing)
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **k: None)

    async def floor(*a, **k):
        return lane_places.Floor(jobs=(), proofs=0)

    async def free():
        return 3

    monkeypatch.setattr(lane_places, "floor", floor)
    monkeypatch.setattr(acts, "engine_client", lambda: None)
    monkeypatch.setattr(acts, "_floor_free", free)

    trail = []
    for _ in range(ready.TRIES + 2):
        offered = run_in_a_worker(acts.scan_todo, ScanInput(
            project="acme", board_owner="", board_number="1"), client=None)
        kept = run_in_a_worker(acts.ready_to_start, ReadyInput(project="acme", issues=offered),
                               client=None)
        trail.append((offered, kept))

    assert first in trail[0][0], "the first poll offers it, and its door refuses it"
    assert second not in trail[0][1] or first not in trail[0][1]
    after = trail[-1]
    assert first not in after[0], "resting its hour, it is not offered, so it holds no lane"
    assert second in after[0] and second in after[1], "the card behind it starts"


@pytest.mark.parametrize("column", ["In progress", "In review"])
def test_a_start_by_name_is_refused_with_the_same_words_never_silently(
        world, monkeypatch, column):
    ref, _ = _on_azure(world, monkeypatch)
    door._board(world).set_column(issue="#" + ref, issue_url="", name=column)
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor

    asker = Actor(id="ana", display="Ana", via="panel", admin=True)

    out, _ = asyncio.run(catalog._not_verified_before_the_lane(
        world.project, ref, by=asker, force=False))

    assert out is not None and not out.ok
    assert "is not started" in out.message and "proof plan could not be written" in out.message
    assert "cannot be edited from there" in out.message, "the cause, as the card's door says it"


FORBIDDEN = ("HTTP 403: TF237111: The current user does not have permissions to save work items "
             "under the specified area path")


@pytest.mark.parametrize("language,words,never", [
    ("en", "the factory's own account", "Whoever can edit the card"),
    ("pt-BR", "a conta da própria fábrica", "Quem pode editar o cartão")])
def test_the_factorys_own_account_is_the_operators_to_mend_not_the_cards_people(
        world, monkeypatch, language, words, never):
    ref, ado = _on_azure(world, monkeypatch, refuse=FORBIDDEN, language=language)

    _poll(world, ref, 1)

    [note] = [t for t in ado.said if "NOT" in t or "NÃO" in t]
    assert words in note and never not in note, note
    assert "account that may not edit" not in note


def test_a_write_that_fails_once_and_goes_through_on_the_retry_is_not_told_it_was_held(
        world, monkeypatch):
    from beeverforge.adapters.tracker.local import LocalTracker

    real, failing = LocalTracker.update_body_over, [True]

    def once(self, ref, body, **over):
        if failing[0] and "proves_with" in body:
            failing[0] = False
            raise RuntimeError("HTTP 503")
        return real(self, ref, body, **over)

    monkeypatch.setattr(LocalTracker, "update_body_over", once)
    ref = door.queued(world)

    out = ready.before_the_lane(world.project, ref)

    assert out.ok, (out.said, out.could_not_run) and failing == [False]
    said = door.comments(world, ref)
    assert not any("no longer held" in t or "não está mais retido" in t for t in said), said


#: The answers the real clients give, as `written_on_the_card` keeps them for the card to say
#: (azure_devops.py, jira.py, local.py): True where the refusal is for who is writing.
_ANSWERS = [
    (FORBIDDEN, True),
    ("PATCH wit/workitems/1 failed: HTTP 403: Forbidden", True),
    ("PATCH wit/workitems/7 failed: HTTP 401: Unauthorized", True),
    ("PATCH wit/workitems/403 → 400: TF401320: Rule Error for field Cost Center. Required", False),
    ("PUT issue/SHOP-401 → 400: {'customfield_10010': 'Cost Center is required'}", False),
    ("PATCH wit/workitems/9 failed: HTTP 400: TF401320: Rule Error for field Permission Granted. "
     "Error code: Required, InvalidEmpty.", False),
    ("PATCH wit/workitems/9 failed: HTTP 400: TF401347: field is read-only in state Closed",
     False),
    ("#1 is being worked on by the factory — it cannot be edited from there. Nothing was "
     "changed.", False),
]


@pytest.mark.parametrize("answer,factorys", _ANSWERS)
def test_only_the_answers_own_status_and_words_make_the_account_the_factorys(answer, factorys):
    """Delta reading 6: a work item numbered 403, a Jira key `SHOP-401` or a field named
    "Permission Granted" are the CARD's, and its people mend it."""
    from beeverforge.product import criterion_kinds

    assert criterion_kinds.refused_for_the_factorys_account(answer) is factorys


@pytest.mark.parametrize("language", ["en", "pt-BR"])
@pytest.mark.parametrize("key", ["preflight.unwritten", "preflight.unwritten-account"])
def test_the_hold_note_says_what_is_so_of_who_is_told_and_when(language, key):
    """The operators hear at the third try, and the first three tries come at every pickup:
    neither "told" from the first failure nor "once an hour" from the first."""
    from beeverforge.techlead import voice as tl_voice

    said = tl_voice.say(tl_voice.NARRATION, key, language, why="x")

    told = "told at the third failed try" if language == "en" else "avisado na terceira tentativa"
    assert told in said, said
    assert ("each of the next pickups" if language == "en" else "cada uma das próximas coletas") \
        in said, said
