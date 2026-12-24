"""WHAT THE ROLE'S HARNESS WAS HANDED AND WHAT IT REPORTED, watched at the harness boundary (#17).

Two runs of the battery are only worth comparing when a reader can say what differed between them.
So the instructions are identified by what the session is ACTUALLY handed, never by what the
checkout says it should be: the page at `SessionTurn.instructions`, and the tools the platform's own
tool server lists when it is asked through the command the harness is given.

The watcher changes nothing of the turn: it passes every call on and only keeps a note.
"""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
import time
from dataclasses import dataclass

from pydantic import BaseModel

from beeverforge.adapters.agent.base import final_text

log = logging.getLogger("beeverforge.product.evaluation")

#: How long the tool server may take to say what it offers.
_LIST_SECONDS = 30


class Instructions(BaseModel):
    """What the role was instructed with in one session."""

    #: over the page and the NAMES of the tools: the identity two runs are compared by
    sha256: str
    page: str
    page_sha256: str
    tools: list[str]
    #: over what each tool says of itself and takes: a reworded tool is an instruction changed too,
    #: under the same name
    tool_texts_sha256: str


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def identity_of(page_name: str, page: bytes, tools: list[dict]) -> Instructions:
    ordered = sorted(tools, key=lambda t: str(t.get("name", "")))
    names = [str(t.get("name", "")) for t in ordered]
    return Instructions(
        sha256=_sha(json.dumps([_sha(page), names]).encode("utf-8")), page=page_name,
        page_sha256=_sha(page), tools=names,
        tool_texts_sha256=_sha(json.dumps(ordered, sort_keys=True).encode("utf-8")))


def _tools_offered(command: tuple[str, ...]) -> list[dict]:
    asked = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}) + "\n"
    proc = subprocess.run(list(command), input=asked, capture_output=True, text=True,
                          timeout=_LIST_SECONDS, check=False)
    return json.loads(proc.stdout.splitlines()[0])["result"]["tools"]


@dataclass
class _Run:
    session: str
    answered: bool = False
    #: it worked and said nothing: what the person reads then is the platform's own sentence
    silent: bool = False
    #: the session's running total as the harness reported it, or None
    cost: float | None = None
    why: str = ""
    instructions: Instructions | None = None


class Watched:
    """The product role's harness for ONE question, with what each run of it was handed."""

    def __init__(self, agent) -> None:
        self._agent = agent
        self.runs: list[_Run] = []
        #: spent on listing the tools, which is the watcher's time and not the role's
        self.listing = 0.0

    def silent(self) -> bool:
        """Whether the role, for all its runs, gave the person no word of its own."""
        worked = [run for run in self.runs if run.answered]
        return bool(worked) and all(run.silent for run in worked)

    def __getattr__(self, name):
        return getattr(self._agent, name)

    def converse(self, turn, **named):
        run = _Run(session=turn.session)
        self.runs.append(run)
        began = time.monotonic()
        try:
            run.instructions = identity_of(turn.instructions.name, turn.instructions.read_bytes(),
                                           _tools_offered(turn.tools))
        except Exception as exc:  # noqa: BLE001 — unknown is recorded as unknown, the turn goes on
            log.warning("could not read what the role was handed: %s", str(exc)[:200])
        self.listing += time.monotonic() - began
        try:
            res = self._agent.converse(turn, **named)
        except BaseException as exc:
            run.why = f"{type(exc).__name__}: {str(exc)[:200]}"
            raise
        # READ NOW: the platform rewrites `cost_usd` into the turn's difference afterwards
        run.cost = res.cost_usd
        # A RUN THAT WORKED AND SAID NOTHING IS THE ROLE'S OWN ANSWER, and is scored as one: read as
        # an outage, a change that silenced the role would compare as inconclusive, never as worse
        run.answered = bool(res.ok)
        run.silent = run.answered and not (final_text(res) or "").strip()
        run.why = "" if run.answered else " ".join(str(res.summary or "no answer").split())[:200]
        return res

    def failure(self) -> str:
        """Why no run of the role worked, or "" when one did, whatever it said."""
        if any(r.answered for r in self.runs):
            return ""
        return (self.runs[-1].why or "no answer") if self.runs else "the role was never asked"

    def instructions(self) -> Instructions | None:
        return next((r.instructions for r in reversed(self.runs) if r.instructions), None)

    def cost(self) -> float | None:
        """What this question's sessions cost, or None when any run of them did not say."""
        if not self.runs or any(r.cost is None for r in self.runs):
            return None
        return round(sum({r.session: r.cost for r in self.runs}.values()), 6)
