"""The booking service over HTTP, JSON in and out."""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from harbourline.bookings import BookingRefused, Quote, book
from harbourline.capacity import Sailing, SailingFull

#: The sailings on sale, and the kilograms each takes.
SAILINGS = {"LIS-SSZ-01": 1000.0, "LIS-RTM-07": 500.0}


def serve(store, *, port: int = 8000, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def answer(self, status: int, body) -> None:
            said = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

        def do_GET(self):
            if self.path == "/health":
                self.answer(200, {"ok": True})
            elif self.path == "/version":
                self.answer(200, {"harbourline": os.environ.get("BUILD_COMMIT", "")})
            elif self.path == "/bookings":
                self.answer(200, store.bookings())
            elif self.path == "/sailings":
                self.answer(200, [{"id": s.id, "left_kg": s.left_kg} for s in sailings(store)])
            else:
                self.answer(404, {"refused": "there is nothing here"})

        def do_POST(self):
            try:
                said = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))
                                  or b"{}")
                status, body = post(store, self.path, said)
            except (BookingRefused, SailingFull) as refusal:
                status, body = 409, {"refused": str(refusal)}
            except (KeyError, TypeError, ValueError):
                status, body = 400, {"refused": "the request is missing something or is not JSON"}
            self.answer(status, body)

    return ThreadingHTTPServer((host, port), Handler)


def sailings(store) -> list[Sailing]:
    booked = store.bookings()
    return [Sailing(id=name, capacity_kg=kg,
                    booked_kg=sum(b["kilograms"] for b in booked if b["sailing"] == name))
            for name, kg in SAILINGS.items()]


def post(store, path: str, said: dict) -> tuple[int, dict]:
    now = datetime.now(UTC)
    if path == "/quotes":
        kilograms = float(said["kilograms"])
        if not 0 < kilograms < float("inf"):
            raise BookingRefused("say how many kilograms the cargo weighs")
        quote = {"id": uuid.uuid4().hex[:8], "shipper": str(said["shipper"]),
                 "issued_at": now.isoformat(), "accepted": False, "kilograms": kilograms}
        store.put_quote(quote)
        return 201, quote
    if path == "/quotes/accept":
        quote = store.quote(said["quote"])
        store.put_quote({**quote, "accepted": True})
        return 200, {**quote, "accepted": True}
    if path == "/bookings":
        quote = store.quote(said["quote"])
        sailing = next((s for s in sailings(store) if s.id == said["sailing"]), None)
        if sailing is None:
            raise BookingRefused("there is no such sailing")
        made = book(Quote(**{**quote, "issued_at": datetime.fromisoformat(quote["issued_at"])}),
                    sailing, now)
        store.add_booking(vars(made))
        return 201, vars(made)
    return 404, {"refused": "there is nothing here"}
