"""CLI: python -m bounty_hunter [--mock | --dry-run | --live] [--slow N]

Modes:
  --mock     (DEFAULT) Run against the local mock make.fun server. No keys,
             no network to make.fun. This is what judges run.
  --dry-run  Read the live make.fun API, score and plan, but take no action.
  --live     Day 2 executor (today: refuses; validates the plan only).

Kill switch: touch a file named KILL in the run directory, press Ctrl-C,
or POST /kill to the localhost port printed at startup.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__, executor, loop
from .killswitch import KilledError

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
DEFAULT_TRACES = os.path.join(REPO_ROOT, "traces")
DEFAULT_FIXTURES = os.path.join(REPO_ROOT, "tests", "fixtures")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="bounty_hunter",
        description="Bounty Hunter: fetch, score and pick make.fun bounties.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--mock", action="store_true", help="mock mode (default)")
    group.add_argument("--dry-run", action="store_true", help="live reads, no writes")
    group.add_argument("--live", action="store_true",
                       help="live execution (Day 2; today refuses)")
    parser.add_argument("--slow", type=float, default=0.0,
                        help="artificial slow step in seconds (kill-switch demo/test)")
    parser.add_argument("--run-dir", default=".",
                        help="run directory (KILL file lives here)")
    parser.add_argument("--traces-dir", default=DEFAULT_TRACES)
    parser.add_argument("--fixtures-dir", default=DEFAULT_FIXTURES)
    args = parser.parse_args(argv)

    mode = "live" if args.live else ("dry-run" if args.dry_run else "mock")
    try:
        summary = loop.run(mode=mode, run_dir=args.run_dir,
                           traces_dir=args.traces_dir,
                           fixtures_dir=args.fixtures_dir,
                           slow_step_seconds=args.slow)
    except KilledError as exc:
        print(f"KILLED: {exc}", file=sys.stderr)
        return 130

    if summary.get("picked") is None:
        print("No open bounties found.")
        return 0

    picked = summary["picked"]
    print(f"Picked: {picked['slug']} — {picked['title']}")
    print(f"  EV: ${picked['ev_per_hour_usd']}/h "
          f"(pool ${picked.get('pot_usd')}, {picked.get('paid_places')} paid places, "
          f"{picked.get('submission_count')} submissions, "
          f"win prob {picked['win_probability']})")
    print(f"  Trace: {summary.get('trace_path')}")
    print("  Plan:")
    for step in summary["plan"]["steps"]:
        print(f"    {step}")

    if mode == "live":
        result = executor.execute(summary["plan"], live=True)
        print(f"  Executor: {result['status']} — {result.get('reason', '')}")
        return 0 if result["status"] == "ok" else 2
    # Mock / dry-run: show what the executor WOULD do, without doing it.
    result = executor.execute(summary["plan"], live=False)
    print(f"  Executor (dry): {result['status']} — {result.get('reason', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
