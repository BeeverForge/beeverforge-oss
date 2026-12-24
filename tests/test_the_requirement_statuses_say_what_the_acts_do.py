"""What each requirement status allows is said once, and the acts agree with it (#1335).

WHAT WAS MISSING. `GET /api/v1/vocabulary` carried nothing about requirements: the table of what
each status means and allows lived in `panel.html` alone, so a front end other than that page either
copied it or offered every act on every row and let the server refuse.

THE RULE THIS FILE HOLDS, for every status the corpus knows:
  1. the vocabulary carries the table (`requirement_statuses`), in the order a list is read, each
     status with what it means, what it allows in words and the acts it allows by catalogue name;
  2. an act the table allows TAKES EFFECT on a requirement in that status, and one it does not allow
     does not: it is refused, or it is the no-op of "already agreed" / "already dropped". The three
     acts are driven where they decide it — `authoring._set_status_accepted` and
     `_set_status_dropped` (the writers `product_accept` and `product_drop` end in),
     `roles.breakdown` (what `product_break_down` asks) — and `_can_accept`, the read the
     Accept button waits on;
  3. the page reads the table from the vocabulary and keeps no copy of it.

WHERE THE ACTS DISAGREED WITH THE PAGE'S OLD TABLE: `product_drop` takes an `accepted` requirement
back ("any live state can be abandoned, including accepted"), and the page offered Drop on
proposed and observed rows only. The table follows the acts.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.product import corpus
from beeverforge.product.authoring import _set_status_accepted, _set_status_dropped

ROOT = Path(__file__).resolve().parents[1]
STATUSES = [rule.status for rule in corpus.STATUS_RULES]
ACTS = {corpus.ACT_ACCEPT, corpus.ACT_DROP, corpus.ACT_BREAK_DOWN}


def _file(status: str) -> str:
    return f"# REQ-0007 — Pacote\n\n- **Status:** {status}\n- **Asked by:** Ana\n- **Date:** 2026-12-01\n"


def _requirement(status: str):
    return corpus.Requirement(number=7, slug="pacote", path="0007-pacote.md", status=status)


def _accept_takes_effect(status: str) -> bool:
    return _set_status_accepted(_file(status), accepted_by="ana", day="2026-12-19")[1] == "flipped"


def _drop_takes_effect(status: str) -> bool:
    return _set_status_dropped(_file(status), dropped_by="ana", day="2026-12-19")[1] == "flipped"


def _break_down_takes_effect(status: str) -> bool:
    from beeverforge.roles.breakdown import _nothing_to_write

    requirement = _requirement(status)
    module = SimpleNamespace(context=lambda: SimpleNamespace(
        available=True, corpus=SimpleNamespace(by_number=lambda _n: requirement)))
    project = SimpleNamespace(name="acme", language="en",
                              product=SimpleNamespace(admins=["ana"], docs_repo="acme/docs"))
    found, _refused = _nothing_to_write(project, module, 7, actor="ana", asked_for=True)
    return found is not None


def _can_accept(status: str) -> bool:
    from beeverforge.actions.catalog import _can_accept as read

    return read(SimpleNamespace(language="en", name="acme"), _requirement(status))["can_accept"]


# ── 1. the vocabulary carries the table ─────────────────────────────────────────────────────────

def test_the_vocabulary_carries_the_requirement_statuses_in_the_order_a_list_is_read():
    from beeverforge.api.app import server_words

    said = server_words()["requirement_statuses"]

    assert [row["status"] for row in said] == [
        "proposed", "observed", "accepted", "superseded", "dropped"]
    for row in said:
        assert row["meaning"] and row["allows"], row
        assert set(row["acts"]) <= ACTS, row
    assert {row["status"]: row["acts"] for row in said} == {
        "proposed": ["product_accept", "product_drop"],
        "observed": ["product_accept", "product_drop"],
        "accepted": ["product_break_down", "product_drop"],
        "superseded": [], "dropped": []}


def test_the_table_names_every_status_the_corpus_knows():
    """A status added to the corpus without a row is a failure here, never a runtime one."""
    assert set(STATUSES) == corpus._KNOWN_STATUS  # noqa: SLF001
    assert len(STATUSES) == len(set(STATUSES))


def test_the_acts_the_table_names_are_catalogue_actions():
    from beeverforge.actions.catalog import CATALOG

    assert ACTS <= set(CATALOG), ACTS - set(CATALOG)


# ── 2. the table and the acts agree ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("status", STATUSES)
def test_each_act_the_table_allows_takes_effect_and_each_it_does_not_does_not(status):
    allowed = set(next(r for r in corpus.STATUS_RULES if r.status == status).acts)

    takes_effect = {
        corpus.ACT_ACCEPT: _accept_takes_effect(status),
        corpus.ACT_DROP: _drop_takes_effect(status),
        corpus.ACT_BREAK_DOWN: _break_down_takes_effect(status),
    }

    assert {act for act, effect in takes_effect.items() if effect} == allowed, (status, takes_effect)


@pytest.mark.parametrize("status", STATUSES)
def test_the_accept_button_waits_on_the_same_answer(status):
    """`_can_accept` is what the page asks before the click; it must say yes exactly where the table
    lists the act (a requirement with no open questions, as here)."""
    allowed = corpus.ACT_ACCEPT in next(r for r in corpus.STATUS_RULES if r.status == status).acts

    assert _can_accept(status) is allowed


# ── 3. the page keeps no copy ───────────────────────────────────────────────────────────────────

def test_the_page_reads_the_table_from_the_vocabulary_and_keeps_none():
    page = (ROOT / "beeverforge" / "api" / "panel.html").read_text(encoding="utf-8")

    assert "VOCAB.requirement_statuses" in page
    for sentence in (rule.meaning for rule in corpus.STATUS_RULES):
        assert sentence not in page, f"the page still carries its own copy of: {sentence}"


def test_the_page_is_handed_the_table_when_it_renders():
    from beeverforge.frontend import _panel_vocabulary

    assert _panel_vocabulary()["requirement_statuses"] == corpus.status_words()
