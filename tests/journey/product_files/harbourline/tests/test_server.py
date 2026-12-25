import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

from harbourline.server import serve
from harbourline.store import MemoryStore


class Server(unittest.TestCase):
    def setUp(self):
        self.server = serve(MemoryStore(), port=0, host="127.0.0.1")
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, body=None):
        url = f"http://127.0.0.1:{self.server.server_port}{path}"
        with urlopen(url, None if body is None else json.dumps(body).encode(), timeout=10) as r:
            return json.load(r)

    def test_a_shipper_quotes_accepts_and_books(self):
        quote = self.ask("/quotes", {"shipper": "ines", "kilograms": 100})
        self.ask("/quotes/accept", {"quote": quote["id"]})
        self.ask("/bookings", {"quote": quote["id"], "sailing": "LIS-SSZ-01"})
        self.assertEqual([b["shipper"] for b in self.ask("/bookings")], ["ines"])

    def test_a_booking_before_the_yes_is_refused_in_words(self):
        quote = self.ask("/quotes", {"shipper": "ines", "kilograms": 100})
        with self.assertRaises(HTTPError) as refused:
            self.ask("/bookings", {"quote": quote["id"], "sailing": "LIS-SSZ-01"})
        self.assertIn("accept the quote", json.load(refused.exception)["refused"])
