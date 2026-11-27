"""JSONL audit trace: every run leaves a complete, replayable receipt.

One file per run: traces/run-<UTC timestamp>-<run id>.jsonl
Every event is one JSON object per line with:
  run_id, ts (UTC ISO-8601), event, mode, and event-specific fields.
No secrets are ever written to a trace (tool arguments are redacted).
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone

SECRET_KEYS = ("api_key", "apikey", "token", "secret", "password",
               "keypair", "private_key", "mnemonic", "credential")


def _redact(obj):
    """Recursively replace values of secret-looking keys with '[REDACTED]'."""
    if isinstance(obj, dict):
        return {
            k: ("[REDACTED]" if any(s in k.lower() for s in SECRET_KEYS) else _redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_redact(v) for v in obj]
    return obj


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class Trace:
    """Append-only JSONL trace writer for one run."""

    def __init__(self, traces_dir: str, mode: str):
        self.run_id = uuid.uuid4().hex[:12]
        self.mode = mode
        self.started_at = utc_now_iso()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        os.makedirs(traces_dir, exist_ok=True)
        self.path = os.path.join(traces_dir, f"run-{stamp}-{self.run_id}.jsonl")
        self._events = 0

    def event(self, name: str, **fields) -> dict:
        record = {
            "run_id": self.run_id,
            "ts": utc_now_iso(),
            "event": name,
            "mode": self.mode,
            **_redact(fields),
        }
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._events += 1
        return record

    @property
    def event_count(self) -> int:
        return self._events
