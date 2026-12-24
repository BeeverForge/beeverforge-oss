"""THE TOOL PROTOCOL (MCP), one line in and one line out (#1276, ADR-0061).

NO TRANSPORT AND NO LIBRARY. A harness speaks JSON-RPC, one message per line; a role needs four of
its methods: `initialize`, `tools/list`, `tools/call` and `ping`. `Protocol.reply_to` takes a line
and gives the line to send back, or None for a message nobody waits an answer to. So it is tested
with no process, and carried by anything (`hands.py` carries it over the relay's socket).

WHAT GOES WRONG IS SAID TO WHOEVER CAN ACT ON IT. A line that is not a message is the harness's
trouble and gets a protocol error. A tool that does not exist, an argument that does not fit, a tool
that refuses: those are the ROLE's, and come back as the tool's own answer marked as an error, which
the model reads and mends in the same turn.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable

from beeverforge.roles.tool import Tool, fit

#: What this speaks when the harness does not say. A harness that names a version is answered with
#: the one it named: the four methods used here are the same in every version published so far.
VERSION = "2025-06-18"

NAME = "factory"

_NOT_JSON, _NOT_A_REQUEST, _NO_SUCH_METHOD = -32700, -32600, -32601


class Protocol:
    """The protocol over a set of tools. `call` runs one that exists, with arguments that fit, and
    answers the text the role reads and whether it is an error (`hands.Hands.call`)."""

    def __init__(self, tools: Iterable[Tool],
                 call: Callable[[Tool, dict], tuple[str, bool]]) -> None:
        self.tools = {tool.name: tool for tool in tools}
        self._call = call

    def reply_to(self, line: str) -> str | None:
        """The line to send back for `line`, or None when nothing is owed."""
        try:
            message = json.loads(line)
        except ValueError:
            return _error(None, _NOT_JSON, "that line is not JSON")
        if not isinstance(message, dict) or not isinstance(message.get("method"), str):
            if isinstance(message, dict) and "method" not in message and (
                    "result" in message or "error" in message):
                return None     # an answer to something nobody asked here
            asked = message.get("id") if isinstance(message, dict) else None
            return _error(asked, _NOT_A_REQUEST, "a message is one object with a method")
        if "id" not in message:
            return None         # a notification: nobody waits an answer
        asked, method = message["id"], message["method"]
        given = message.get("params")
        params = given if isinstance(given, dict) else {}
        if method == "initialize":
            return _result(asked, {"protocolVersion": str(params.get("protocolVersion") or VERSION),
                                   "capabilities": {"tools": {}},
                                   "serverInfo": {"name": NAME, "version": "1"}})
        if method == "ping":
            return _result(asked, {})
        if method == "tools/list":
            return _result(asked, {"tools": [{"name": t.name, "description": t.does,
                                              "inputSchema": t.takes}
                                             for t in self.tools.values()]})
        if method == "tools/call":
            text, refused = self._answered(str(params.get("name") or ""), params.get("arguments"))
            return _result(asked, {"content": [{"type": "text", "text": text}],
                                   "isError": refused})
        return _error(asked, _NO_SUCH_METHOD, f"there is no method {method}")

    def _answered(self, name: str, given: object) -> tuple[str, bool]:
        tool = self.tools.get(name)
        if tool is None:
            return (f"There is no tool `{name}`. Nothing was done. The tools are: "
                    f"{', '.join(self.tools)}."), True
        if tool.parts:
            do = given.get("do") if isinstance(given, dict) else None
            if do not in tool.parts:
                return (f"Nothing was done: `do` is one of {', '.join(tool.parts)}. Call `{name}` "
                        f"again with one of them."), True
            given = {k: v for k, v in given.items() if k != "do"}
            tool = tool.parts[do]
        fitted = fit(tool, given)
        if fitted.problems:
            return (f"Nothing was done: {'; '.join(fitted.problems)}. Call `{name}` again with "
                    f"that put right."), True
        return self._call(tool, fitted.values)


def _result(asked: object, result: dict) -> str:
    return _line({"jsonrpc": "2.0", "id": asked, "result": result})


def _error(asked: object, code: int, message: str) -> str:
    return _line({"jsonrpc": "2.0", "id": asked, "error": {"code": code, "message": message}})


def _line(message: dict) -> str:
    """One message on ONE line: a newline inside a text is escaped by JSON, never written."""
    return json.dumps(message, ensure_ascii=False, default=str)
