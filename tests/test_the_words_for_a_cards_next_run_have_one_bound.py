"""The words a card's next run is given have one bound at every door, the product role's wording of
them included, and they reach the run whole.

SEEN IN USE. A person asked the product role to send a card back with the conditions they check by.
Their wording was refused above 600 characters when the role wrote it, so the role cut it, and the
run worked from less than the person asked.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import pytest

from beeverforge.adapters.agent.base import AgentContext, ticket_brief
from beeverforge.adapters.tracker.jira import JiraTracker
from beeverforge.adapters.tracker.registry import build_tracker
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import shared_files
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401
from tests.test_a_long_request_for_one_more_pass_reaches_the_pass_whole import (
    _waits_for_their_merge,
)
from tests.test_an_act_that_spends_is_done_on_an_order_or_on_a_yes_to_what_was_shown import _cards
from tests.test_the_requester_asks_for_another_pass import PR, _act

_LINES = {"en": "- condition {n}: the export keeps row {n}, and a test shows it\n",
          "pt-BR": "- condição {n}: a exportação mantém a linha {n}, e um teste mostra\n"}
BOUND = 12_000


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _wording(chars: int, language: str = "en") -> str:
    """Exactly `chars` characters of conditions, one to a line, with a last word of their own."""
    lines = "".join(_LINES[language].format(n=n) for n in range(chars // 40 + 1))
    return lines[: chars - 4].rstrip().ljust(chars - 4, ".") + " END"


def _card_text(project, ref: str) -> str:
    return build_tracker(project).get_ticket(ref).raw


def _the_runs_brief(tracker, ref: str) -> str:
    return ticket_brief(AgentContext(ticket=tracker.get_ticket(ref)))


def _a_card(session) -> str:
    [card] = _cards(session, "Rates: read the published table")
    return card


# ── the role's wording of it ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language", ["en", "pt-BR"])
@pytest.mark.parametrize("size", [1500, BOUND])
def test_the_roles_own_wording_is_written_whole_and_read_whole_by_the_run(session, language,
                                                                        size):
    session.project = session.project.model_copy(update={"language": language})
    card, wording = _a_card(session), _wording(size, language)
    session.wrote("yes, send it with those conditions")

    text, refused = session.call(session.desk(), "send_card_on", number=card, instruction=wording)

    assert not refused, text
    assert wording in _card_text(session.project, card)
    assert wording in _the_runs_brief(build_tracker(session.project), card)


def test_the_roles_own_wording_reaches_a_change_they_tried_whole(session, monkeypatch):
    from beeverforge.product import adjust

    card, wording = _a_card(session), _wording(1500)
    _waits_for_their_merge(session, card)
    sent: list[str] = []
    monkeypatch.setattr(adjust, "pass_gate_of",
                        lambda *_a, **_k: adjust.Gate(card=card, pr_url=PR, passes=2, left=2))
    monkeypatch.setattr(adjust, "send_back",
                        lambda *_a, instruction, **_k: sent.append(instruction) or "")
    session.wrote("yes, send it back with those conditions")

    text, refused = session.call(session.desk(), "send_card_on", number=card, instruction=wording)

    assert not refused, text
    assert sent == [wording], text


# ── the same text, the same answer, at every door ───────────────────────────────────────────────

def _the_roles_wording(session, card: str, words: str) -> tuple[bool, str]:
    session.wrote("yes, send it")
    said, refused = session.call(session.desk(), "send_card_on", number=card, instruction=words)
    return not refused, said


def _their_own_message(session, card: str, words: str) -> tuple[bool, str]:
    session.wrote(words)
    said, refused = session.call(session.desk(), "send_card_on", number=card, instruction=words)
    return not refused, said


def _the_cards_page(session, card: str, words: str) -> tuple[bool, str]:
    out = _act("product_resume_parked", who=ADMIN, project="acme", number=card, instruction=words)
    return out.ok, out.message


def _the_command_line(session, card: str, words: str) -> tuple[bool, str]:
    from typer.testing import CliRunner

    from beeverforge.cli import app

    ran = CliRunner().invoke(app, ["act", "product_resume_parked", "-p", "acme",
                                   "--param", f"number={card}",
                                   "--param", f"instruction={words}"])
    return ran.exit_code == 0, ran.output


DOORS = [_the_roles_wording, _their_own_message, _the_cards_page, _the_command_line]


@pytest.mark.parametrize("door", DOORS, ids=lambda d: d.__name__.strip("_"))
def test_every_door_takes_the_bound_and_writes_it_whole(session, door):
    card, words = _a_card(session), _wording(BOUND)

    took, said = door(session, card, words)

    assert took, said
    assert words in _card_text(session.project, card)


@pytest.mark.parametrize("door", DOORS, ids=lambda d: d.__name__.strip("_"))
def test_every_door_refuses_one_character_more_with_both_sizes_and_writes_nothing(session, door):
    card = _a_card(session)
    before = _card_text(session.project, card)

    took, said = door(session, card, _wording(BOUND + 1))

    flat = " ".join(said.split()).replace(",", "")
    assert not took and str(BOUND + 1) in flat and str(BOUND) in flat.replace(str(BOUND + 1), ""), (
        said[:600])
    assert _card_text(session.project, card) == before


# ── a product of another shape: Jira, and people who speak Portuguese ───────────────────────────

class _Site(JiraTracker):
    """A Jira site with one issue: what is written to it is what it answers with."""

    def __init__(self) -> None:
        super().__init__(site="https://acme-team.atlassian.net", project_key="DAR",
                         email="alice@acme.ai", token="t", language="pt-BR")
        self.description = JiraTracker._adf("## Objective\n\nExportar o relatório.")
        self.said: list[dict] = []
        self.writes: list[str] = []

    def _call(self, method: str, path: str, payload: dict | None = None) -> dict:
        if path.startswith("search/jql"):        # the board's read: a search, never a write
            return {"issues": [self._call("GET", "issue/DAR-7")], "isLast": True}
        if method != "GET":
            self.writes.append(f"{method} {path}")
        if method == "PUT" and path == "issue/DAR-7":
            self.description = payload["fields"]["description"]
        elif method == "POST" and path == "issue/DAR-7/comment":
            self.said.append(payload["body"])
        elif path.startswith("issue/DAR-7/comment"):
            return {"comments": [], "total": 0}
        elif method == "GET" and path.startswith("issue/DAR-7"):
            return {"key": "DAR-7", "fields": {
                "summary": "Relatório", "description": self.description,
                "status": {"name": "Backlog", "statusCategory": {"key": "new"}}}}
        return {}


@pytest.fixture
def jira(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    site = _Site()
    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                        lambda _project, **_credential: site)
    project = Project(name="faturas", repo_path=str(tmp_path), language="pt-BR",
                      tracker=ProviderRef(kind="jira", repo="DAR", options={}))
    return project, site


def test_on_jira_the_words_are_written_whole_and_read_whole_by_the_run(jira):
    project, site = jira
    words = _wording(1500, "pt-BR")

    told = shared_files.instruct_card(project, "DAR-7", words, by=ADMIN, conversation="room")

    assert told.ok, told.why
    assert words in site.get_ticket("DAR-7").raw
    assert words in _the_runs_brief(site, "DAR-7")
    assert any(words in JiraTracker._text(body) for body in site.said)


def test_on_jira_one_character_past_the_bound_writes_nothing_and_says_both_sizes(jira):
    project, site = jira

    told = shared_files.instruct_card(project, "DAR-7", _wording(BOUND + 1, "pt-BR"), by=ADMIN)

    assert not told.ok and str(BOUND + 1) in told.why and str(BOUND) in told.why, told.why
    assert site.writes == []
