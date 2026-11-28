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


def make_handler(bounties: list[dict], store: dict):
    """HTTP handler. `store` holds state the executor can inspect
    (submissions received) — it lives on the MockServer, not the handler."""
    by_slug = {b["slug"]: b for b in bounties}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - stdlib naming
            if self.path.startswith("/api/competitions/") and self.path.endswith("/kit"):
                slug = self.path.split("/")[3]
                bounty = by_slug.get(slug)
                if bounty is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                # Kit manifest for a mock bounty: the gate the builder must meet.
                manifest = {
                    "format": "agent-fun/kit/v1",
                    "slug": slug,
                    "entry_fee": 0,
                    "gate": {
                        "output_filename": "entry.txt",
                        "encoding": "utf-8",
                        "min_chars": 1,
                        "max_chars": 20000,
                        "max_bytes": 65536,
                        "must_contain": [slug, bounty.get("title", "")],
                        "deterministic": True,
                    },
                }
                body = json.dumps(manifest).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/api/competitions/"):
                # Single competition: /api/competitions/<slug>
                slug = self.path.split("/")[3].split("?")[0]
                bounty = by_slug.get(slug)
                if bounty is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = json.dumps(bounty).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/api/competitions"):
                body = json.dumps({"items": bounties, "next_cursor": None}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):  # noqa: N802 - stdlib naming
            if self.path == "/api/submissions":
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    payload = json.loads(self.rfile.read(length) or b"{}")
                except json.JSONDecodeError:
                    self.send_response(400)
                    self.end_headers()
                    return
                missing = [k for k in ("slug", "repo_url", "commit_sha",
                                       "title", "bundle")
                           if not payload.get(k)]
                if missing:
                    body = json.dumps({"error": "missing fields",
                                       "missing": missing}).encode()
                    self.send_response(422)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                receipt = {
                    "submission_id": f"mock-{len(store['submissions']) + 1:04d}",
                    "status": "accepted",
                    "slug": payload["slug"],
                    "checks": ["repo_public", "commit_present",
                               "bundle_tar_gz", "title_present"],
                    "received_at": payload.get("commit_sha", "")[:12],
                }
                store["submissions"].append({**payload, **receipt})
                body = json.dumps(receipt).encode()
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
        self.store = {"submissions": []}
        self.server = ThreadingHTTPServer(("127.0.0.1", port),
                                          make_handler(self.bounties, self.store))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.1},
                                       daemon=True)

    @property
    def submissions(self) -> list[dict]:
        """Submissions the mock server has accepted (executor verification)."""
        return self.store["submissions"]

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
