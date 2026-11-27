"""Kill-switch tests: the switch must cancel IN-FLIGHT work, not just the next step.

Test 1: POST /kill during a slow step aborts the run promptly and the trace
        contains a `killed` event.
Test 2: dropping a KILL file in the run dir aborts the run.
Test 3: a run with no kill trigger completes normally.
"""

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bounty_hunter import loop
from bounty_hunter.killswitch import KilledError, KillSwitch

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


class TestKillSwitch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = os.path.join(self.tmp.name, "run")
        self.traces_dir = os.path.join(self.tmp.name, "traces")
        os.makedirs(self.run_dir, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _post_kill_after(self, delay, port_holder):
        """Fire POST /kill once the HTTP server is up (port discovered via trace)."""
        import time
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            traces = [f for f in os.listdir(self.traces_dir)
                      if f.endswith(".jsonl")] if os.path.isdir(self.traces_dir) else []
            for name in traces:
                with open(os.path.join(self.traces_dir, name)) as fh:
                    for line in fh:
                        ev = json.loads(line)
                        if ev["event"] == "kill_switch_check" and ev.get("http_port"):
                            port = ev["http_port"]
                            req = urllib.request.Request(
                                f"http://127.0.0.1:{port}/kill", data=b"", method="POST")
                            with urllib.request.urlopen(req, timeout=5) as resp:
                                self.assertEqual(resp.status, 200)
                            return
            time.sleep(0.05)
        self.fail("kill-switch HTTP port never appeared in the trace")

    def test_http_kill_aborts_in_flight_step(self):
        killer = threading.Thread(target=self._post_kill_after, args=(0.2, None))
        killer.start()
        with self.assertRaises(KilledError):
            loop.run(mode="mock", run_dir=self.run_dir,
                     traces_dir=self.traces_dir, fixtures_dir=FIXTURES,
                     slow_step_seconds=30.0)
        killer.join(timeout=15)
        # The trace must record the kill.
        traces = [f for f in os.listdir(self.traces_dir) if f.endswith(".jsonl")]
        self.assertEqual(len(traces), 1)
        events = [json.loads(line) for line in
                  open(os.path.join(self.traces_dir, traces[0]))]
        self.assertEqual(events[-1]["event"], "killed")
        self.assertNotIn("run_end", [e["event"] for e in events])

    def test_kill_file_aborts_run(self):
        open(os.path.join(self.run_dir, "KILL"), "w").close()
        with self.assertRaises(KilledError):
            loop.run(mode="mock", run_dir=self.run_dir,
                     traces_dir=self.traces_dir, fixtures_dir=FIXTURES)
        traces = [f for f in os.listdir(self.traces_dir) if f.endswith(".jsonl")]
        events = [json.loads(line) for line in
                  open(os.path.join(self.traces_dir, traces[0]))]
        self.assertEqual(events[-1]["event"], "killed")

    def test_no_kill_completes(self):
        summary = loop.run(mode="mock", run_dir=self.run_dir,
                           traces_dir=self.traces_dir, fixtures_dir=FIXTURES)
        self.assertFalse(summary["killed"])
        self.assertIsNotNone(summary["picked"])
        traces = [f for f in os.listdir(self.traces_dir) if f.endswith(".jsonl")]
        events = [json.loads(line) for line in
                  open(os.path.join(self.traces_dir, traces[0]))]
        self.assertEqual(events[-1]["event"], "run_end")


class TestKillSwitchUnit(unittest.TestCase):
    def test_file_flag_detected(self):
        with tempfile.TemporaryDirectory() as d:
            ks = KillSwitch(d, enable_http=False)
            self.assertFalse(ks.killed())
            open(os.path.join(d, "KILL"), "w").close()
            self.assertTrue(ks.killed())
            with self.assertRaises(KilledError):
                ks.check()
            ks.shutdown()

    def test_http_status_endpoint(self):
        with tempfile.TemporaryDirectory() as d:
            ks = KillSwitch(d, enable_http=True)
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{ks.http_port}/status", timeout=5) as resp:
                    self.assertEqual(resp.read(), b"running")
                req = urllib.request.Request(
                    f"http://127.0.0.1:{ks.http_port}/kill", data=b"", method="POST")
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                self.assertTrue(ks.killed())
            finally:
                ks.shutdown()


if __name__ == "__main__":
    unittest.main()
