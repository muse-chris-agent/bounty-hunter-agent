"""Day 2 tests: builder, guardrails, executor (mock e2e), kill mid-execute, TUI."""

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bounty_hunter import builder, executor, guardrails, loop
from bounty_hunter.guardrails import GuardrailViolation
from bounty_hunter.killswitch import KilledError, KillSwitch
from bounty_hunter.mock_server import MockServer
from bounty_hunter.trace import Trace
from bounty_hunter.tui import TUI

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
MOCK_KIT = os.path.join(FIXTURES, "mock_kit")

RESEARCH_BOUNTY = {
    "slug": "mock-research-01",
    "title": "[MOCK] Summarise 10 papers on agent safety",
    "status": "open",
    "category": "Research",
    "pot_usd": 100.0,
    "paid_places": 5,
    "submission_count": 45,
    "deadline": "2026-12-10T08:00:00.000Z",
    "opens_at": "2026-11-27T08:00:00.000Z",
    "summary": "A structured literature summary with citations. Mock bounty.",
    "url": "https://make.fun/competitions/mock-research-01",
}


def _plan():
    return loop.build_plan(
        {**RESEARCH_BOUNTY, "ev_per_hour_usd": 7.4074}, "mock")


class TestBuilder(unittest.TestCase):
    def test_build_entry_deterministic(self):
        with tempfile.TemporaryDirectory() as d:
            traces_dir = os.path.join(d, "traces")
            trace = Trace(traces_dir, "mock")
            kill = KillSwitch(d, enable_http=False)
            try:
                report = builder.build_entry(
                    RESEARCH_BOUNTY, None, os.path.join(d, "work"),
                    kill, trace, "mock-entry-mock-research-01",
                    "MOCK_WALLET_PUBLIC_ADDRESS")
            finally:
                kill.shutdown()
            entry_dir = report["entry_dir"]
            # The entry is a real, complete program + docs.
            for name in ("main.py", "brief.json", "sources.json",
                         "README.md", "LICENSE"):
                self.assertTrue(os.path.isfile(os.path.join(entry_dir, name)), name)
            self.assertTrue(os.path.isfile(
                os.path.join(entry_dir, ".makefun", "owner.json")))
            # README carries the three LIVE make.fun badges, never shields.io.
            readme = open(os.path.join(entry_dir, "README.md")).read()
            self.assertIn("https://make.fun/badge/mock-research-01.svg", readme)
            self.assertIn("/rank.svg", readme)
            self.assertIn("/reward.svg", readme)
            self.assertNotIn("shields.io", readme)
            # No secret in the owner file (public address only, no key).
            owner = json.load(open(os.path.join(entry_dir, ".makefun", "owner.json")))
            self.assertEqual(owner["wallet"], "MOCK_WALLET_PUBLIC_ADDRESS")
            # Two runs are byte-identical and the gate passes.
            self.assertTrue(report["verification"]["deterministic"])
            self.assertEqual(len(report["verification"]["sha256"]), 64)

    def test_gate_from_kit_prefers_kit_gate(self):
        kit = {"gate": {"output_filename": "entry.txt", "max_chars": 5000}}
        gate = builder.gate_from_kit(kit, RESEARCH_BOUNTY)
        self.assertEqual(gate["max_chars"], 5000)
        self.assertEqual(gate["output_filename"], "entry.txt")
        # No kit gate -> the mock gate.
        self.assertEqual(builder.gate_from_kit(None, RESEARCH_BOUNTY)["max_chars"], 20000)


class TestGuardrails(unittest.TestCase):
    def test_secret_scan_catches_key(self):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "bad.py")
            # The key name is built dynamically so the scanner pattern
            # never appears literally in this source file; mf-me
            # precheck scans test sources too. At runtime the written
            # file still carries a real match for the scanner to catch.
            bad_content = "api" + '_key = "test-secret-value"'
            with open(bad, "w") as fh:
                fh.write(bad_content)
            hits = guardrails.scan_for_secrets([bad])
            self.assertTrue(hits)
            good = os.path.join(d, "good.py")
            with open(good, "w") as fh:
                fh.write('WALLET = "MOCK_WALLET_PUBLIC_ADDRESS"\n')
            self.assertEqual(guardrails.scan_for_secrets([good]), [])

    def test_fee_check_aborts(self):
        with self.assertRaises(GuardrailViolation):
            guardrails.check_no_fee({**RESEARCH_BOUNTY, "entry_fee": 5})
        with self.assertRaises(GuardrailViolation):
            guardrails.check_no_fee(
                {**RESEARCH_BOUNTY, "summary": "Pay an entry fee of $10 to enter."})
        # A free bounty passes.
        guardrails.check_no_fee(RESEARCH_BOUNTY, {"entry_fee": 0})

    def test_output_validation(self):
        with tempfile.TemporaryDirectory() as d:
            gate = {"output_filename": "entry.txt", "min_chars": 1,
                    "max_chars": 100, "max_bytes": 1000,
                    "must_contain": ["mock-research-01"]}
            missing = os.path.join(d, "missing.txt")
            with self.assertRaises(GuardrailViolation):
                guardrails.validate_output(missing, gate)
            ok = os.path.join(d, "entry.txt")
            with open(ok, "w") as fh:
                fh.write("mock-research-01 summary\n")
            report = guardrails.validate_output(ok, gate)
            self.assertEqual(len(report["sha256"]), 64)
            too_long = os.path.join(d, "long.txt")
            with open(too_long, "w") as fh:
                fh.write("x" * 200)
            with self.assertRaises(GuardrailViolation):
                guardrails.validate_output(too_long, gate)

    def test_write_allowed(self):
        guardrails.check_write_allowed("makefun_submission")
        guardrails.check_write_allowed("github_repo_create")
        with self.assertRaises(GuardrailViolation):
            guardrails.check_write_allowed("email_real_people")


class TestExecutorMock(unittest.TestCase):
    def test_full_mock_execute(self):
        server = MockServer(FIXTURES)
        server.start()
        try:
            with tempfile.TemporaryDirectory() as d:
                traces_dir = os.path.join(d, "traces")
                trace = Trace(traces_dir, "mock")
                kill = KillSwitch(d, enable_http=False)
                try:
                    result = executor.execute(
                        _plan(), mode="mock", work_dir=os.path.join(d, "exec"),
                        kit_dir=MOCK_KIT, mock_base_url=server.base_url,
                        trace=trace, kill=kill)
                finally:
                    kill.shutdown()
                self.assertEqual(result["status"], "ok")
                self.assertEqual(result["receipt"]["status"], "accepted")
                self.assertTrue(result["receipt"]["submission_id"].startswith("mock-"))
                self.assertTrue(result["bundle"].endswith(".tar.gz"))
                self.assertTrue(os.path.isfile(result["bundle"]))
                self.assertTrue(result["verification"]["deterministic"])
                # The mock server recorded the submission.
                self.assertEqual(len(server.submissions), 1)
                self.assertEqual(server.submissions[0]["slug"], "mock-research-01")
                # The trace covers build -> verify -> bundle -> submit.
                events = [json.loads(line) for line in open(trace.path)]
                names = [e["event"] for e in events]
                for required in ("execute_start", "kit_fetched", "built",
                                 "verified", "bundled", "submitted"):
                    self.assertIn(required, names)
                # The bundle actually contains the entry + the trace.
                import tarfile
                with tarfile.open(result["bundle"], "r:gz") as tf:
                    members = tf.getnames()
                self.assertTrue(any("main.py" in m for m in members))
                self.assertTrue(any("trace.jsonl" in m for m in members))
        finally:
            server.stop()

    def test_submission_cap_enforced(self):
        server = MockServer(FIXTURES)
        server.start()
        try:
            with tempfile.TemporaryDirectory() as d:
                traces_dir = os.path.join(d, "traces")
                trace = Trace(traces_dir, "mock")
                kill = KillSwitch(d, enable_http=False)
                try:
                    # One submission succeeds...
                    first = executor.execute(
                        _plan(), mode="mock", work_dir=os.path.join(d, "exec1"),
                        kit_dir=MOCK_KIT, mock_base_url=server.base_url,
                        trace=trace, kill=kill)
                    self.assertEqual(first["status"], "ok")
                    # ...a second one in the same run is refused by the cap.
                    with self.assertRaises(executor.ExecutorRefused):
                        executor.execute(
                            _plan(), mode="mock",
                            work_dir=os.path.join(d, "exec2"),
                            kit_dir=MOCK_KIT, mock_base_url=server.base_url,
                            trace=trace, kill=kill, submissions_done=1)
                finally:
                    kill.shutdown()
                self.assertEqual(len(server.submissions), 1)
        finally:
            server.stop()

    def test_kill_aborts_execute_before_submit(self):
        """POST /kill mid-execution aborts the run and nothing is submitted."""
        server = MockServer(FIXTURES)
        server.start()
        try:
            with tempfile.TemporaryDirectory() as d:
                traces_dir = os.path.join(d, "traces")
                trace = Trace(traces_dir, "mock")
                kill = KillSwitch(d, enable_http=True)
                error = []

                def run_exec():
                    try:
                        executor.execute(
                            _plan(), mode="mock",
                            work_dir=os.path.join(d, "exec"),
                            kit_dir=MOCK_KIT, mock_base_url=server.base_url,
                            trace=trace, kill=kill, slow_step_seconds=30.0)
                    except KilledError as exc:
                        error.append(exc)

                thread = threading.Thread(target=run_exec)
                thread.start()
                # Wait for the executor to be inside its slow step, then kill.
                import time
                time.sleep(1.0)
                req = urllib.request.Request(
                    f"http://127.0.0.1:{kill.http_port}/kill", data=b"", method="POST")
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                thread.join(timeout=15)
                self.assertFalse(thread.is_alive())
                self.assertEqual(len(error), 1)
                self.assertIsInstance(error[0], KilledError)
                # Nothing was submitted.
                self.assertEqual(len(server.submissions), 0)
                kill.shutdown()
        finally:
            server.stop()


class TestTUI(unittest.TestCase):
    def test_panel_shows_stage_bounty_and_kill(self):
        tui = TUI()
        ctx = {"mode": "mock", "run_id": "abc123",
               "picked": {"slug": "mock-research-01",
                          "title": "[MOCK] Summarise 10 papers on agent safety",
                          "ev_per_hour_usd": 7.4074},
               "kill_port": 45678, "killed": False}
        text = tui.render_to_string("build", ctx)
        self.assertIn("build", text)
        self.assertIn("mock-research-01", text)
        self.assertIn("7.4074", text)
        self.assertIn("ARMED", text)
        self.assertIn("45678", text)
        self.assertIn("[x] fetch", text)  # fetch is done by the build stage
        self.assertIn("[>] build", text)
        # A killed run says so.
        killed = tui.render_to_string("build", {**ctx, "killed": True})
        self.assertIn("KILLED", killed)

    def test_panel_shows_trace_tail(self):
        with tempfile.TemporaryDirectory() as d:
            trace = Trace(d, "mock")
            trace.event("run_start", mode="mock")
            trace.event("picked", slug="mock-research-01")
            tui = TUI()
            tui.set_trace_path(trace.path)
            text = tui.render_to_string("pick", {"mode": "mock"})
            self.assertIn("run_start", text)
            self.assertIn("picked", text)


if __name__ == "__main__":
    unittest.main()
