"""End-to-end mock-mode test: full loop with no keys and no network to make.fun."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bounty_hunter import loop, executor

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


class TestMockMode(unittest.TestCase):
    def test_full_mock_run(self):
        with tempfile.TemporaryDirectory() as d:
            run_dir = os.path.join(d, "run")
            traces_dir = os.path.join(d, "traces")
            os.makedirs(run_dir)
            summary = loop.run(mode="mock", run_dir=run_dir,
                               traces_dir=traces_dir, fixtures_dir=FIXTURES)
            self.assertFalse(summary["killed"])
            self.assertIsNotNone(summary["picked"])
            # Best EV of the fixture set: mock-research-01
            # ($100 x 5/45 / 1.5h = $7.41/h) beats mock-small-site-01 ($2.08/h).
            self.assertEqual(summary["picked"]["slug"], "mock-research-01")
            self.assertIn("plan", summary)
            self.assertTrue(summary["plan"]["steps"])
            # A trace file was written with the required event sequence.
            traces = [f for f in os.listdir(traces_dir) if f.endswith(".jsonl")]
            self.assertEqual(len(traces), 1)
            events = [json.loads(line) for line in
                      open(os.path.join(traces_dir, traces[0]))]
            names = [e["event"] for e in events]
            for required in ("run_start", "bounty_fetched", "scored",
                             "picked", "planned", "run_end"):
                self.assertIn(required, names)
            # No secrets in the trace.
            blob = open(os.path.join(traces_dir, traces[0])).read()
            self.assertNotIn("api_key", blob.lower().replace("[redacted]", ""))
            # EV table is in the trace.
            scored = [e for e in events if e["event"] == "scored"][0]
            self.assertTrue(scored["ev_table"])

    def test_mock_server_serves_fixture(self):
        from bounty_hunter.mock_server import MockServer
        server = MockServer(FIXTURES)
        server.start()
        try:
            import urllib.request
            with urllib.request.urlopen(server.base_url + "/api/competitions",
                                        timeout=5) as resp:
                data = json.load(resp)
            slugs = {c["slug"] for c in data["items"]}
            self.assertIn("token-radar-01", slugs)       # real recorded bounty
            self.assertIn("mock-small-site-01", slugs)   # labelled mock bounty
        finally:
            server.stop()

    def test_executor_refuses_live_work_on_day1(self):
        plan = loop.build_plan(
            {"slug": "s", "title": "t", "pot_usd": 50.0, "paid_places": 10,
             "deadline": "2026-12-05T08:00:00Z", "ev_per_hour_usd": 2.08}, "mock")
        result = executor.execute(plan, live=False)
        self.assertEqual(result["status"], "refused")
        # Even with live=True the Day 1 stub refuses (executor not built yet).
        result = executor.execute(plan, live=True)
        self.assertEqual(result["status"], "refused")
        with self.assertRaises(executor.ExecutorRefused):
            executor.execute(plan, live=True, submissions_done=1)


if __name__ == "__main__":
    unittest.main()
