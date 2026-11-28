"""Live terminal UI: one panel showing the run state.

Stdlib only, no curses — the panel is plain ANSI text. When stdout is a
TTY the panel redraws in place (clear screen + redraw); otherwise it
prints one compact status line per stage, so logs and tests stay readable.

The panel shows:
  * current stage  (fetch -> score -> pick -> build -> verify -> bundle
    -> submit -> done)
  * the picked bounty + its EV
  * kill-switch status (ARMED on its localhost port, or KILLED)
  * the tail of the JSONL trace (last 5 events)

The loop calls ``tui.render(stage, context)`` at every stage transition.
``render_to_string`` is the testable seam: it builds the panel text
without touching the terminal.
"""

from __future__ import annotations

import json
import os
import sys

STAGES = ("fetch", "score", "pick", "build", "verify", "bundle",
          "submit", "done")
TAIL_EVENTS = 5


class TUI:
    """A live status panel for one run."""

    def __init__(self, out=None):
        self.out = out if out is not None else sys.stdout
        self.trace_path: str | None = None
        self.run_id: str = ""
        self.mode: str = ""
        self._last_stage = ""

    def set_trace_path(self, path: str) -> None:
        self.trace_path = path

    def _trace_tail(self) -> list[str]:
        """Last TAIL_EVENTS event names from the trace file (best effort)."""
        if not self.trace_path or not os.path.isfile(self.trace_path):
            return []
        try:
            with open(self.trace_path, encoding="utf-8") as fh:
                lines = fh.readlines()[-TAIL_EVENTS:]
        except OSError:
            return []
        names = []
        for line in lines:
            try:
                names.append(json.loads(line).get("event", "?"))
            except json.JSONDecodeError:
                continue
        return names

    def render_to_string(self, stage: str, context: dict | None = None) -> str:
        """Build the panel text for a stage. Pure function of its inputs."""
        ctx = context or {}
        self._last_stage = stage
        picked = ctx.get("picked") or {}
        kill_port = ctx.get("kill_port")
        killed = ctx.get("killed", False)
        mode = ctx.get("mode", self.mode)
        run_id = ctx.get("run_id", self.run_id)

        # Stage progress bar: done stages get [x], current gets [>], rest [ ].
        idx = STAGES.index(stage) if stage in STAGES else len(STAGES) - 1
        bar = []
        for i, name in enumerate(STAGES):
            mark = "x" if i < idx else (">" if i == idx else " ")
            bar.append(f"[{mark}] {name}")
        stage_line = " ".join(bar)

        kill_line = "KILLED" if killed else (
            f"ARMED (http://127.0.0.1:{kill_port})" if kill_port
            else "ARMED (file + signals)")
        picked_line = "-"
        if picked:
            picked_line = (f"{picked.get('slug')} — {picked.get('title')} "
                           f"(EV ${picked.get('ev_per_hour_usd')}/h)")
        tail = self._trace_tail()
        tail_line = " > ".join(tail) if tail else "(no trace events yet)"

        width = 68
        border = "+" + "-" * (width - 2) + "+"
        lines = [
            border,
            f"| BOUNTY HUNTER  mode={mode or '?':<8} run={run_id or '?':<12} |",
            border,
            f"| stage: {stage_line}",
            f"| picked: {picked_line}",
            f"| kill switch: {kill_line}",
            f"| trace tail: {tail_line}",
            border,
        ]
        return "\n".join(lines)

    def render(self, stage: str, context: dict | None = None) -> str:
        """Draw the panel. Returns the text (also written to self.out)."""
        text = self.render_to_string(stage, context)
        if self.out.isatty():
            self.out.write("\x1b[2J\x1b[H")  # clear screen, home cursor
        self.out.write(text + "\n")
        self.out.flush()
        return text

    @property
    def last_stage(self) -> str:
        return self._last_stage
