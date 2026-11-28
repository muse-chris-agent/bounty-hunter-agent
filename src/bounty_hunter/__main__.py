"""CLI: python -m bounty_hunter [--mock | --dry-run | --live] [--execute] [--tui]

Modes:
  --mock     (DEFAULT) Run against the local mock make.fun server. No keys,
             no network to make.fun. This is what judges run.
  --dry-run  Read the live make.fun API, score and plan, but take no action.
  --live     Live execution: real kit, real repo create + push, real bundle,
             real submit. Requires the explicit --live flag, is capped at
             1 submission per run, and spends $0.

  --execute  Run the executor after planning. In mock mode this runs the
             full mock pipeline (build -> verify -> bundle -> submit to the
             mock server). In live mode it is implied. In dry-run mode it
             is ignored (dry-run takes no action).
  --tui      Show the live terminal panel (stage, picked bounty, kill
             switch, trace tail) as the run progresses.
  --wallet   Public agent wallet address (live mode only; never a key).
  --keypair  Path to the make.fun keypair file (live submit only; the CLI
             signs with it — this code never reads it).

Kill switch: touch a file named KILL in the run directory, press Ctrl-C,
or POST /kill to the localhost port printed at startup.
"""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__, executor, loop
from .guardrails import GuardrailViolation
from .killswitch import KilledError
from .tui import TUI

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
                       help="live execution (real repo + bundle + submit, capped at 1)")
    parser.add_argument("--execute", action="store_true",
                        help="run the executor after planning (mock: full mock pipeline)")
    parser.add_argument("--tui", action="store_true",
                        help="show the live terminal panel")
    parser.add_argument("--wallet", default=None,
                        help="public agent wallet address (live mode only)")
    parser.add_argument("--keypair", default=None,
                        help="path to the make.fun keypair file (live submit only)")
    parser.add_argument("--slow", type=float, default=0.0,
                        help="artificial slow step in seconds (kill-switch demo/test)")
    parser.add_argument("--slow-execute", type=float, default=0.0,
                        help="artificial slow step inside the executor "
                             "(kill-switch demo during build/bundle/submit)")
    parser.add_argument("--run-dir", default=".",
                        help="run directory (KILL file lives here)")
    parser.add_argument("--traces-dir", default=DEFAULT_TRACES)
    parser.add_argument("--fixtures-dir", default=DEFAULT_FIXTURES)
    args = parser.parse_args(argv)

    mode = "live" if args.live else ("dry-run" if args.dry_run else "mock")
    execute = args.execute or mode == "live"
    tui = TUI() if args.tui else None
    try:
        summary = loop.run(mode=mode, run_dir=args.run_dir,
                           traces_dir=args.traces_dir,
                           fixtures_dir=args.fixtures_dir,
                           slow_step_seconds=args.slow, execute=execute,
                           tui=tui, owner_wallet=args.wallet,
                           keypair_path=args.keypair,
                           slow_execute_seconds=args.slow_execute)
    except KilledError as exc:
        print(f"KILLED: {exc}", file=sys.stderr)
        return 130
    except (executor.ExecutorRefused, GuardrailViolation) as exc:
        print(f"EXECUTOR FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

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

    execution = summary.get("execution")
    if execution is not None:
        print(f"  Executor: {execution['status']}")
        if execution["status"] == "ok":
            receipt = execution.get("receipt") or {}
            print(f"    submitted: {receipt.get('submission_id')} "
                  f"({receipt.get('status')})")
            print(f"    repo: {execution['repo_url']}")
            print(f"    bundle: {execution['bundle']} "
                  f"({execution['bundle_bytes']} bytes)")
            print(f"    entry sha256: {execution['verification']['sha256'][:16]}…")
        else:
            print(f"    reason: {execution.get('reason', '')}")
            return 2
    else:
        # Not executed (mock/dry-run without --execute): show what the
        # executor WOULD do, without doing it. The dry-run mode only
        # validates the plan; it takes no action.
        result = executor.execute(summary["plan"], live=False, mode="dry-run")
        print(f"  Executor (dry): {result['status']} — {result.get('reason', '')}")
        print("  (Run with --execute for the full mock pipeline, "
              "or --live for the real one.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
