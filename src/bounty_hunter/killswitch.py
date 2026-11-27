"""Kill switch v1: one action stops everything, immediately, mid-run.

Three independent triggers, any one of which kills the run:
  (a) File flag — a file named ``KILL`` appears in the run directory.
  (b) Signals — SIGINT / SIGTERM (Ctrl-C, `kill <pid>`).
  (c) HTTP endpoint — POST /kill to a localhost server on an ephemeral port
      (the port is printed at startup and written to the trace).

The switch CANCELS IN-FLIGHT work, it does not just stop the next action:
the core loop polls ``killed()`` between every step AND inside long steps
(max ~1s latency), and raises :class:`KilledError` the moment the flag is
set. The run then writes a ``killed`` trace event and exits non-zero.
"""

from __future__ import annotations

import os
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class KilledError(Exception):
    """Raised inside the loop when the kill switch fires."""


class KillSwitch:
    """Thread-safe kill flag with file, signal and HTTP triggers."""

    def __init__(self, run_dir: str, enable_http: bool = True):
        self.run_dir = run_dir
        self.kill_file = os.path.join(run_dir, "KILL")
        self._flag = threading.Event()
        self._http_server: ThreadingHTTPServer | None = None
        self._http_thread: threading.Thread | None = None
        self.http_port: int | None = None
        self._old_handlers: dict[int, object] = {}
        if enable_http:
            self._start_http()

    # -- triggers ---------------------------------------------------------
    def _start_http(self) -> None:
        switch = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - stdlib naming
                if self.path == "/kill":
                    switch.trigger("http")
                    body = b'{"status": "killed"}\n'
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_GET(self):  # noqa: N802 - stdlib naming
                if self.path == "/status":
                    state = b"killed" if switch.killed() else b"running"
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", str(len(state)))
                    self.end_headers()
                    self.wfile.write(state)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, *args):  # silence request logging
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http_port = server.server_address[1]
        self._http_server = server
        self._http_thread = threading.Thread(target=server.serve_forever,
                                             kwargs={"poll_interval": 0.1},
                                             daemon=True)
        self._http_thread.start()

    def install_signal_handlers(self) -> None:
        """Wire SIGINT/SIGTERM to the kill flag (main thread only)."""
        def handler(signum, _frame):
            self.trigger(f"signal:{signum}")

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                self._old_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, handler)
            except (ValueError, OSError):
                # Not the main thread (e.g. under test runners): file + HTTP
                # triggers still work.
                pass

    def restore_signal_handlers(self) -> None:
        for sig, old in self._old_handlers.items():
            try:
                signal.signal(sig, old)
            except (ValueError, OSError):
                pass
        self._old_handlers.clear()

    def trigger(self, source: str) -> None:
        self._flag.set()
        self.trigger_source = source

    trigger_source: str = ""

    # -- polling ----------------------------------------------------------
    def killed(self) -> bool:
        """True if any trigger fired. Cheap: call it in every loop iteration."""
        if self._flag.is_set():
            return True
        if os.path.exists(self.kill_file):
            self._flag.set()
            self.trigger_source = "file"
            return True
        return False

    def check(self) -> None:
        """Raise KilledError if the switch fired — call between steps and
        inside long steps (poll at most ~1s apart)."""
        if self.killed():
            raise KilledError(f"kill switch fired via {self.trigger_source or 'unknown'}")

    def shutdown(self) -> None:
        if self._http_server is not None:
            self._http_server.shutdown()
            self._http_server.server_close()
            self._http_server = None
