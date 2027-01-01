"""What a pass did about each review thread it was given (#1273), as data.

A pass that pushes is asked, in its last message, what became of every thread it was handed
(`review/threads.py::ANSWER_EACH`). This module reads that block, and decides what the factory may
do about each thread: leave a reply, resolve it, or nothing.

WHAT THE AGENT SAYS IS A CLAIM ABOUT ITS OWN WORK, AND NOTHING MORE. It cannot name a thread it was
not given, it does not write the commit (the platform does, from the branch it pushed), and whether
a thread may be resolved is the project's switch, never the agent's word.

PURE: text in, answers out.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Literal

from pydantic import BaseModel, ConfigDict

from beeverforge.contracts.decision import fenced_blocks

#: The key the block is written under: the one word that tells it from any other json in a message.
REVIEW_THREADS = "review_threads"
#: How long a reason may be: it is one line on a pull request.
REASON_MAX = 300


class ResolveReviewThreads(BaseModel):
    """Whose review threads the factory resolves once a pass has answered them. A person's thread
    is theirs to close unless the project says otherwise, and then only when the pass fixed it."""

    model_config = ConfigDict(extra="forbid")

    bots: bool = True
    people: bool = False


class GivenThread(BaseModel):
    """One open thread a pass was handed. `bot`: every comment in it is a bot's. `seen`: what it
    said then, so that a comment written since is noticed before the thread is answered."""

    id: str
    bot: bool = False
    seen: str = ""


class ThreadAnswer(BaseModel):
    """What became of one given thread, and what the factory does about it: `reply` is the line to
    leave ("" for a thread still open, which is left alone), `resolve` whether it may be closed."""

    id: str
    outcome: Literal["fixed", "not_applicable", "open"] = "open"
    seen: str = ""
    reply: str = ""
    resolve: bool = False


def _claims(texts: Iterable[str]) -> dict[str, object]:
    """The last block carrying `review_threads`, in the first text that has one."""
    for text in texts:
        for raw in reversed([body for _start, _end, body in fenced_blocks(text or "")]):
            try:
                said = json.loads(raw).get(REVIEW_THREADS)
            except (ValueError, AttributeError):
                continue
            if isinstance(said, dict):
                return said
    return {}


def _reason(claim: object, clean: Callable[[str], str]) -> str:
    """One line, with no credential and no `@` that would call somebody to the pull request."""
    said = clean(" ".join(str(claim or "").split())).replace("@", "@\u200b")
    return said if len(said) <= REASON_MAX else said[:REASON_MAX - 1].rstrip() + "…"


def answers(given: Iterable[GivenThread], texts: Iterable[str], *, commit: str,
            switch: ResolveReviewThreads, clean: Callable[[str], str] = str) -> list[ThreadAnswer]:
    """One answer per given thread, in order. A thread the pass did not name, or named in words
    this does not know, or called not applicable with no reason, is still open."""
    said = _claims(texts)
    out: list[ThreadAnswer] = []
    for t in given:
        claim = said.get(t.id)
        claim = claim if isinstance(claim, dict) else {}
        why = _reason(claim.get("not_applicable"), clean)
        if claim.get("fixed") and commit:
            out.append(ThreadAnswer(id=t.id, seen=t.seen, outcome="fixed",
                                    reply=f"Fixed in {commit}.",
                                    resolve=switch.bots if t.bot else switch.people))
        elif why:
            out.append(ThreadAnswer(id=t.id, seen=t.seen, outcome="not_applicable",
                                    reply=f"Not changed: {why}",
                                    resolve=switch.bots and t.bot))
        else:
            out.append(ThreadAnswer(id=t.id, seen=t.seen))
    return out
