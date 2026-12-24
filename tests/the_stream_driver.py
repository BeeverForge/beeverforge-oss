"""One GET of a server-sent stream over ASGI, read a chunk at a time, for the event stream's tests."""

from __future__ import annotations

import asyncio
import contextlib


class Stream:
    """One GET over ASGI, read a chunk at a time. The whole stack runs: CORS, the gate, the route.

    `send` blocks on a ONE-SLOT queue, so the generator is never more than a frame or two ahead
    of the reader — what makes "the clock moved, then a frame was made" a statement about order
    and not about timing."""

    END = object()

    def __init__(self, app, path: str, *, cookie: str = "", query: str = "") -> None:
        headers = [(b"host", b"panel.test")]
        if cookie:
            headers.append((b"cookie", f"beeverforge_token={cookie}".encode()))
        self.scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                      "method": "GET", "scheme": "http", "path": path,
                      "raw_path": path.encode(), "query_string": query.encode(),
                      "root_path": "", "headers": headers, "client": ("127.0.0.1", 50208),
                      "server": ("panel.test", 80)}
        self._app = app
        self._chunks: asyncio.Queue = asyncio.Queue(maxsize=1)
        self._hung_up = asyncio.Event()
        self._asked = False
        self.status = 0
        self.content_type = ""
        self._task: asyncio.Task | None = None

    async def _receive(self):
        if not self._asked:
            self._asked = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await self._hung_up.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
            self.content_type = dict(message["headers"]).get(b"content-type", b"").decode()
            return
        if message.get("body"):
            await self._chunks.put(message["body"].decode())
        if not message.get("more_body"):
            await self._chunks.put(self.END)

    async def __aenter__(self) -> Stream:
        self._task = asyncio.create_task(self._app(self.scope, self._receive, self._send))
        return self

    async def __aexit__(self, *_exc) -> None:
        self._hung_up.set()
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.wait_for(self._task, 5)

    async def chunk(self):
        """The next chunk, or `END`. Five seconds is for ever here: nothing in a case sleeps."""
        return await asyncio.wait_for(self._chunks.get(), 5)

    async def read(self, n: int) -> list[str]:
        """Up to `n` chunks, stopping at the end of the response (`END` is kept as the last)."""
        got: list = []
        for _ in range(n):
            got.append(await self.chunk())
            if got[-1] is self.END:
                break
        return got
