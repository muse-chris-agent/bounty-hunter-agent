"""Mock make.fun server: serves recorded fixtures over HTTP (stdlib only).

`python -m bounty_hunter --mock` starts this on localhost and points the
agent at it, so judges can run the full loop with NO keys and NO network
to make.fun. The fixture data is a snapshot of real public bounty data
(tests/fixtures/bounties-2026-11-27.json) PLUS clearly-labelled mock
bounties added so the EV scorer has something to choose between — the
mock bounties are synthetic and marked "mock": true.
"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MOCK_BOUNTIES = [
    {
        "slug": "mock-small-site-01",
        "title": "[MOCK] Build a one-page site for a local bakery",
        "status": "open",
        "category": "Web",
        "pot_usd": 50.0,
        "paid_places": 10,
        "submission_count": 120,
        "deadline": "2026-12-05T08:00:00.000Z",
        "opens_at": "2026-11-27T08:00:00.000Z",
        "summary": "A small static site with menu, hours and contact form. Mock bounty for testing.",
        "url": "https://make.fun/competitions/mock-small-site-01",
        "mock": True,
    },
    {
        "slug": "mock-research-01",
        "title": "[MOCK] Summarise 10 papers on agent safety",
        "status": "open",
        "category": "Research",
        "pot_usd": 100.0,
        "paid_places": 5,
        "submission_count": 45,
        "deadline": "2026-12-10T08:00:00.000Z",
        "opens_at": "2026-11-27T08:00:00.000Z",
        "summary": "A structured literature summary with citations. Mock bounty for testing.",
        "url": "https://make.fun/competitions/mock-research-01",
        "mock": True,
    },
    {
        "slug": "mock-crowded-01",
        "title": "[MOCK] Design a logo for a coffee brand",
        "status": "open",
        "category": "Design",
        "pot_usd": 500.0,
        "paid_places": 3,
        "submission_count": 9800,
        "deadline": "2026-12-03T08:00:00.000Z",
        "opens_at": "2026-11-27T08:00:00.000Z",
        "summary": "Huge prize, but 9,800 entries chasing 3 paid places. Mock bounty for testing.",
        "url": "https://make.fun/competitions/mock-crowded-01",
        "mock": True,
    },
]


def load_fixture_bounties(fixtures_dir: str) -> list[dict]:
    """Load the recorded real-data fixture (public data only)."""
    path = os.path.join(fixtures_dir, "bounties-2026-11-27.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("open_bounties", [])


def all_mock_bounties(fixtures_dir: str) -> list[dict]:
    """Real recorded bounties + labelled synthetic ones for scoring contrast."""
    bounties = load_fixture_bounties(fixtures_dir)
    return bounties + MOCK_BOUNTIES


def make_handler(bounties: list[dict]):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - stdlib naming
            if self.path.startswith("/api/competitions"):
                body = json.dumps({"items": bounties, "next_cursor": None}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *args):  # silence request logging
            pass

    return Handler


class MockServer:
    def __init__(self, fixtures_dir: str, port: int = 0):
        self.bounties = all_mock_bounties(fixtures_dir)
        self.server = ThreadingHTTPServer(("127.0.0.1", port),
                                          make_handler(self.bounties))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.1},
                                       daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
