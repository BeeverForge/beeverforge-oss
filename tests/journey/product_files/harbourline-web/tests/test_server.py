import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import urlopen

from web.server import serve


class Api(BaseHTTPRequestHandler):
    """Stands for the booking service: it says which path it was asked."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        said = json.dumps({"asked": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)


class Web(unittest.TestCase):
    def started(self, server):
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def setUp(self):
        api = self.started(ThreadingHTTPServer(("127.0.0.1", 0), Api))
        self.web = self.started(serve(api, port=0, host="127.0.0.1"))

    def read(self, path):
        with urlopen(self.web + path, timeout=10) as answered:
            return answered.read().decode()

    def test_the_page_is_served(self):
        self.assertIn("Harbourline bookings", self.read("/"))

    def test_the_page_reaches_the_booking_service_through_here(self):
        self.assertEqual(json.loads(self.read("/api/bookings")), {"asked": "/bookings"})

    def test_the_version_names_this_repository_beside_the_services(self):
        said = json.loads(self.read("/version"))
        self.assertEqual(said, {"asked": "/version", "harbourline-web": ""})
