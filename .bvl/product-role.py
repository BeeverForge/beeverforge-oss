"""How the Verification Lab asks this repository's product role.

The lab keeps the questions and the right answers; nothing of them belongs in this file. A question
goes through the one door, as `make eval-product` asks it (beeverforge/product/evaluation/run.py):
the fixture is a real product, the platform's stores are a folder of this call, and the role reads
with its own tools. What differs is that a tool that writes is never run: the role gets what the
case prepared for it.
"""

import json
import tempfile
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from beeverforge.adapters.agent.base import TOOL_SERVER, final_text
from beeverforge.adapters.agent.claude_code import _READONLY_TOOLS
from beeverforge.adapters.agent.registry import build_product, harness_kind, model_for
from beeverforge.adapters.embed.registry import readiness
from beeverforge.product import engine
from beeverforge.product.evaluation import run
from beeverforge.product.evaluation.observe import Watched, identity_of
from beeverforge.product.index import retrieval
from beeverforge.product.module import ProductModule
from beeverforge.roles import places, session
from beeverforge.roles.desk import Desk
from beeverforge.roles.hands import Hands
from beeverforge.roles.protocol import Protocol
from beeverforge.roles.tool import Refused, fit

#: The one conversation of a call. Never the case's name, which can give its answer away.
CONVERSATION = "evaluation"


def ask(input, labels, prepared, context):
    ran, names = [], _names()
    with _product(context) as (project, ctx, heard), _nothing_written(prepared) as stood_in:
        role = _Kept(build_product(project), ran)
        replies = engine.turn(
            project,
            engine.Message(project=project.name, conversation=CONVERSATION, via=run.VIA,
                           speaker=run.SPEAKERS[labels["audience"]], text=input),
            module=ProductModule(project, context=ctx, agent=role, via=run.VIA))
    if role.failure():
        raise RuntimeError(f"the product role gave no answer: {role.failure()}")
    # The platform speaks in the role's place when something broke or the role said nothing: only
    # the role's own words are its answer
    words = final_text(next(res for res in reversed(ran) if res.ok)).strip()
    said = "\n\n".join(reply.text for reply in replies if reply.kind == "answer").strip()
    if words and said != words:
        raise RuntimeError(f"the platform answered in the role's place: {said[:300]}")
    calls, model = _read(ran, names)
    if sum(call["simulated"] for call in calls) < len(stood_in):
        raise RuntimeError("the harness did not report every tool that the role called")
    return {"answer": words, "calls": calls, "model_used": model, "cost_usd": role.cost(),
            "warnings": heard.unread}


def describe(context):
    fixture = run.ROOT / context["fixture"]
    project = run.fixture_project(run.fixture_name(fixture), fixture / "source")
    kind, page = harness_kind(project, "product"), session.page_of(project)
    if kind != "claude_code":
        raise RuntimeError(f"the product role runs on {kind}, and only the tools that claude_code "
                           f"brings of its own are known here")
    listed = Protocol(session.tools_of(project), None).reply_to(_request("tools/list"))
    handed = identity_of(page.name, page.read_bytes(), json.loads(listed)["result"]["tools"])
    how, which = readiness()
    return {
        "tools": [*dict.fromkeys(name for name, _ in _names().values())],
        "client": kind,
        "model": model_for(project, "product"),
        "identity": {"instructions": handed.page_sha256, "tools": handed.tool_texts_sha256},
        "settings": {
            "fixture": context["fixture"],
            "fixture_sha256": run.files_sha256(fixture, ("context", "source")),
            "search": "off" if not retrieval.enabled()
                      else f"{how}: {which}" if how in ("semantic", "add-on") else "words"},
    }


def call(tool, values, context):
    """The call as the role makes it: through the protocol its tools are served with."""
    with _product(context) as (project, _ctx, _heard), _nothing_written([]):
        desk = Desk(project, person=run.SPEAKERS["product admin"], conversation=CONVERSATION,
                    turn="known-question", home=places.home(project, CONVERSATION),
                    shelf=places.shelf(project), via=run.VIA)
        answer = Hands(session.tools_of(project), desk).protocol.reply_to(
            _request("tools/call", name=tool, arguments=values))
    result = json.loads(answer)["result"]
    text = _text(result)
    return {"status": _ended(text, result["isError"]), "text": text}


# ---- the product that is asked about


@contextmanager
def _product(context):
    """The fixture as the battery loads it, in a folder that is gone afterwards."""
    fixture = run.ROOT / context["fixture"]
    with (tempfile.TemporaryDirectory(prefix="beeverforge-evaluation-") as folder,
          run.isolated(Path(folder)), run._listening(Path(folder)) as heard):
        project, ctx = run.load_fixture(fixture, Path(folder))
        if not ctx.available:
            raise RuntimeError(f"{fixture} is not a product the module accepts: {ctx.reason}")
        yield project, ctx, heard


# ---- the tools


def _names():
    """`(tool, do)` -> the lab's name of it and whether it writes: an act that writes is named with
    its `do`. Claude Code brings the last ones, and they only read."""
    names = {}
    for tool in session.tools_of(None):
        for do, act in (tool.parts or {None: tool}).items():
            names[tool.name, do] = (f"{tool.name} {do}" if do and act.writes else tool.name,
                                    act.writes)
    return {**names, **{(name, None): (name, False) for name in _READONLY_TOOLS}}


@contextmanager
def _nothing_written(prepared):
    """The role's tools as they are, but one that writes runs nothing. Yields the calls of those."""
    real, names, stood_in = session.tools_of, _names(), []

    def instead(tool, do, act):
        name, writes = names[tool.name, do]
        if not writes:
            return act

        def answer(_desk, **given):
            stood_in.append(name)
            for one in prepared:
                if one["tool"] == name and _fits(act, one.get("when") or {}, given):
                    if one.get("failure") is not None:
                        raise Refused(one["failure"])
                    result = one["result"]
                    return result if isinstance(result, str) else json.dumps(
                        result, ensure_ascii=False)
            raise Refused("Nothing was done.")

        return replace(act, run=answer)

    def tools_of(project):
        return tuple(
            replace(tool, parts={do: instead(tool, do, act) for do, act in tool.parts.items()})
            if tool.parts else instead(tool, None, tool) for tool in real(project))

    session.tools_of = tools_of
    try:
        yield stood_in
    finally:
        session.tools_of = real


def _fits(act, when, given):
    """`when` is read as the tool reads a call, so that a number written as text is the same."""
    wanted = fit(act, when).values
    return all(name in wanted and given.get(name) == wanted[name] for name in when)


def _ended(text, failed):
    """How a call that ran for real ended, in the lab's words."""
    if failed:
        return "unreadable" if run._UNREAD.search(text) or "` broke (" in text else "refused"
    return "empty" if not text.strip() or text.startswith(("Nothing", "No ")) else "ok"


# ---- what the role did


class _Kept(Watched):
    """The battery's watcher, with every result of the harness kept in `ran`."""

    def __init__(self, agent, ran):
        super().__init__(agent)
        self._ran = ran

    def converse(self, turn, **named):
        self._ran.append(super().converse(turn, **named))
        return self._ran[-1]


def _read(ran, names):
    """Every call the role made, in order, and the model that answered: the harness's stream."""
    asked, results, model = [], {}, None
    for res in ran:
        for line in res.raw_output.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue    # what the program says beside its stream
            message = event.get("message") if event.get("type") in ("assistant", "user") else None
            blocks = (message or {}).get("content")
            for block in blocks if isinstance(blocks, list) else []:
                if block.get("type") == "tool_use":
                    asked.append(block)
                elif block.get("type") == "tool_result":
                    results[block["tool_use_id"]] = block
            if event.get("type") == "assistant":
                model = message.get("model") or model
        model = model or res.model
    calls = []
    for block in asked:
        tool, values = block["name"].removeprefix(f"mcp__{TOOL_SERVER}__"), dict(block["input"])
        known = names.get((tool, values.get("do"))) or names.get((tool, None))
        if known is None:
            continue    # no act of the role: its own protocol, or the program, refused the name
        name, writes = known
        if name != tool:
            del values["do"]
        result = results.get(block["id"], {"is_error": True})
        text, failed = _text(result), bool(result.get("is_error"))
        calls.append({"tool": name, "values": values, "simulated": writes,
                      "status": _ended(text, failed) if not writes
                      else "refused" if failed else "ok"})
    return calls, model


def _text(result):
    content = result.get("content") or ""
    return content if isinstance(content, str) else "".join(
        part.get("text") or "" for part in content)


def _request(method, **params):
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
