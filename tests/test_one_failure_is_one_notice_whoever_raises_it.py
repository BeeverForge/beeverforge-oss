"""One failure of one card is ONE notice to the operators, whichever role raised it.

SEEN ON A LIVE CHECK: a deploy of one card failed for want of disk space. The Tech Lead raised a
notice with its cause, and the product owner, asked about the same card, raised another with the
same cause: two items for one failure.

THE RULE lives in the one place notices are raised (`ops.notice.notify`), not in each role: a
notice's identity is the card it is about, and a notice whose role gave no card, but whose own words
name exactly one card, is about that card. A second raiser's notice for the card and the cause
already open is not filed again: it is the same notice, said so in the log, and the person is told
it is already reported.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import logging
from datetime import UTC, datetime

import pytest

from beeverforge.memory import messages
from beeverforge.ops import notice
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)

CAUSE = "the deploy of #135 failed at the image build: no space left on device on the agent"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    from beeverforge.lifecycle import ports

    monkeypatch.setattr(ports.Ports, "comment", lambda self, card, text: "said")
    notice._reset_for_tests()
    yield
    notice._reset_for_tests()


def _open(project) -> list:
    return [m for m in messages.pending(project.name) if m.token.startswith(notice.TOKEN)]


def test_a_second_role_raising_the_same_failure_files_nothing_more(deployment):
    first = notice.notify(deployment, seen=CAUSE, card="135", by=notice.TECH_LEAD, now=NOW)
    second = notice.notify(deployment, seen=CAUSE + ", so nothing was delivered", card="",
                           conversation="thread-1", by=notice.PRODUCT, now=NOW)

    assert second.again and second.id == first.id
    assert len(_open(deployment)) == 1


def test_the_card_the_words_name_once_is_the_card_the_notice_is_about(deployment):
    one = notice.notify(deployment, seen=CAUSE, card="", conversation="c1", by=notice.PRODUCT,
                        now=NOW)

    assert one.card == "135"


def test_words_that_name_two_cards_are_about_none_of_them(deployment):
    one = notice.notify(deployment, seen="#4 waits for #5, and the pipeline is down",
                        conversation="c1", by=notice.PRODUCT, now=NOW)

    assert one.card == ""


def test_another_card_is_another_notice(deployment):
    notice.notify(deployment, seen=CAUSE, card="135", by=notice.TECH_LEAD, now=NOW)
    other = notice.notify(deployment, seen=CAUSE.replace("135", "136"), by=notice.PRODUCT, now=NOW)

    assert not other.again and len(_open(deployment)) == 2


def test_the_second_raiser_is_said_in_the_log(deployment, caplog):
    notice.notify(deployment, seen=CAUSE, card="135", by=notice.TECH_LEAD, now=NOW)
    with caplog.at_level(logging.WARNING, logger="beeverforge.ops.notice"):
        notice.notify(deployment, seen=CAUSE, by=notice.PRODUCT, now=NOW)

    assert "again=True" in caplog.text and "role=product" in caplog.text
