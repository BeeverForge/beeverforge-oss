"""A turn cut at five different points and run again does no act twice and loses none, and a
conversation whose session folder was deleted goes on from the record. The harness is the tests'
program in the place of the command line: what a real model does with it is not proven here."""
from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta

import pytest
from test_a_conversation_is_one_session_that_goes_on import TOOLS, World

from beeverforge.roles import session
from beeverforge.roles.tool import Done, Tool, arguments

A, B = ("write", {"what": "the first"}), ("write", {"what": "the second"})
ASKED = ("propose", {"title": "Reports keep the filter"})


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = World(tmp_path, monkeypatch)
    book = tmp_path / "written.txt"      # the platform's own record, outside the session's folder

    def write(desk, what: str):
        with book.open("a") as out:
            out.write(what + "\n")
        return Done(text=f"written: {what}", acts=TOOLS[0].run(desk, what).acts)

    monkeypatch.setattr(session, "_tools", lambda: (
        Tool("write", "", arguments({"what": {"type": "string"}}, ["what"]), write, writes=True),
        TOOLS[1]))
    made.written = lambda: book.read_text().split("\n")[:-1] if book.exists() else []
    return made


@pytest.mark.parametrize(("before", "after"), [
    ([], [A, B]),                        # cut before anything was done
    ([A], [A, B]),                       # …after the first write
    ([A, B], [A, B]),                    # …after the last write, before the answer
    ([ASKED], [ASKED, A, B]),            # …right after a proposal was prepared
    ([A, ASKED], [A, ASKED, B]),         # …between a proposal and the next write
], ids=["nothing", "one write", "all writes", "a proposal", "write and proposal"])
def test_a_turn_cut_and_run_again_does_every_act_once(world, before, after):
    at = datetime.now(UTC) - timedelta(minutes=1)
    world.plans({"calls": before, "dies": True})
    world.asks("write both down", at=at)
    assert len(world.written()) == len([x for x in before if x[0] == "write"]), "the cut was late"
    world.plans({"calls": after, "say": "Done."})

    reply, _ = world.asks("write both down", at=at, again=True)

    assert "Done." in (reply if isinstance(reply, str) else reply.text)
    assert world.written() == ["the first", "the second"]


def test_a_session_folder_deleted_in_the_middle_goes_on_from_the_record(world):
    world.plans({"calls": [A], "say": "The first is written."})
    world.asks("write the first down", ident="m1", at=datetime.now(UTC) - timedelta(minutes=2))
    shutil.rmtree(world.home)
    world.plans({"say": "It is."})

    reply, _ = world.asks("is it there?", ident="m2")

    again = world.runs()[-1]
    assert "--session-id" in again["argv"], "a session was opened again, not resumed"
    assert "write the first down" in again["message"]
    assert "The first is written." in again["message"]
    assert "It is." in (reply if isinstance(reply, str) else reply.text)
    assert world.written() == ["the first"]


@pytest.mark.parametrize(("set_by_the_deployment", "held"), [(None, "1"), ("0", "0")])
def test_a_conversation_asks_for_the_longer_cache_unless_the_deployment_says_no(
        world, monkeypatch, set_by_the_deployment, held):
    if set_by_the_deployment is None:
        monkeypatch.delenv("ENABLE_PROMPT_CACHING_1H", raising=False)
    else:
        monkeypatch.setenv("ENABLE_PROMPT_CACHING_1H", set_by_the_deployment)
    world.plans({"say": "Hello."})

    world.asks("hello")

    assert world.runs()[-1]["env"]["ENABLE_PROMPT_CACHING_1H"] == held
