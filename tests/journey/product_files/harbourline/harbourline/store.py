"""Where quotes and bookings are kept: PostgreSQL where the deployment names one, memory otherwise.
Each row is one JSON document."""

from __future__ import annotations

import json
import time

from harbourline import pg


class MemoryStore:
    def __init__(self):
        self._quotes: dict[str, dict] = {}
        self._bookings: list[dict] = []

    def put_quote(self, quote: dict) -> None:
        self._quotes[quote["id"]] = quote

    def quote(self, ref: str) -> dict:
        return dict(self._quotes[ref])

    def add_booking(self, booking: dict) -> None:
        self._bookings.append(booking)

    def bookings(self) -> list[dict]:
        return list(self._bookings)


class PostgresStore:
    def __init__(self, url: str):
        self.url = url
        self._run("create table if not exists quotes (id text primary key, body text not null)")
        self._run("create table if not exists bookings (n serial primary key, body text not null)")

    def _run(self, sql: str, *given: str) -> list[list[str]]:
        return pg.query(self.url, sql, *given)

    def put_quote(self, quote: dict) -> None:
        self._run("insert into quotes (id, body) values ($1, $2) "
                  "on conflict (id) do update set body = excluded.body",
                  quote["id"], json.dumps(quote))

    def quote(self, ref: str) -> dict:
        rows = self._run("select body from quotes where id = $1", str(ref))
        if not rows:
            raise KeyError(ref)
        return json.loads(rows[0][0])

    def add_booking(self, booking: dict) -> None:
        self._run("insert into bookings (body) values ($1)", json.dumps(booking))

    def bookings(self) -> list[dict]:
        return [json.loads(r[0]) for r in self._run("select body from bookings order by n")]


def open_store(url: str, *, seconds: float = 30):
    """The store `url` names; a database that is still starting is waited for."""
    if not url:
        return MemoryStore()
    end = time.monotonic() + seconds
    while True:
        try:
            return PostgresStore(url)
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.5)
