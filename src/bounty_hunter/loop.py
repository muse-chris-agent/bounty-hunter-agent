"""Core loop: fetch -> EV-score -> pick -> plan.

Expected value model (deterministic heuristic, no LLM call needed for Day 1):

  EV = prize_pool x win_probability / estimated_hours

  win_probability = paid_places / max(submission_count, paid_places)
      i.e. if you are one fresh entry among N submissions competing for P
      paid places, your chance of landing in the paid set is roughly P / N
      (capped at 1.0). Crowded bounties score badly; small, multi-winner,
      low-entry bounties score well — exactly the 0->1 strategy.

  estimated_hours: a rough build-time estimate from the category
      (site 2h, research 1.5h, design 1h, default 2h) — documented, tunable,
      and recorded in the trace so judges can see the reasoning.

The loop is the only place decisions are made. It polls the kill switch
between every step and inside long steps, and it screens every bounty
description through the input firewall before scoring it.
"""

from __future__ import annotations

import math
import os
import time

from . import executor, firewall, makefun
from .guardrails import GuardrailViolation
from .killswitch import KilledError, KillSwitch
from .trace import Trace

# Rough build-time estimate (hours) by category. Tunable; recorded in trace.
HOURS_BY_CATEGORY = {
    "web": 2.0,
    "site": 2.0,
    "research": 1.5,
    "design": 1.0,
    "trading": 4.0,
    "default": 2.0,
}


def win_probability(paid_places, submission_count) -> float:
    """P(paid place) for one fresh entry: paid_places / submissions, capped at 1."""
    if not paid_places or paid_places <= 0:
        return 0.0
    subs = submission_count or 0
    if subs <= 0:
        return 1.0  # no competition yet: best case, but EV still capped by pool
    return min(1.0, paid_places / max(subs, paid_places))


def estimated_hours(category: str | None) -> float:
    if not category:
        return HOURS_BY_CATEGORY["default"]
    return HOURS_BY_CATEGORY.get(category.lower(), HOURS_BY_CATEGORY["default"])


def score_bounty(bounty: dict) -> dict:
    """Score one bounty. Returns the bounty fields plus ev, win_prob, hours."""
    pot = bounty.get("pot_usd") or 0.0
    paid = bounty.get("paid_places") or 0
    subs = bounty.get("submission_count") or 0
    hours = estimated_hours(bounty.get("category"))
    prob = win_probability(paid, subs)
    ev = pot * prob / hours if hours > 0 else 0.0
    return {
        **bounty,
        "win_probability": round(prob, 6),
        "estimated_hours": hours,
        "ev_per_hour_usd": round(ev, 4),
    }


def score_all(bounties: list[dict]) -> list[dict]:
    """Score every bounty, best EV first."""
    return sorted((score_bounty(b) for b in bounties),
                  key=lambda b: b["ev_per_hour_usd"], reverse=True)


def build_plan(picked: dict, mode: str) -> dict:
    """Turn the picked bounty into a concrete run plan (Day 1: plan only).

    The build+submit executor is a Day 2 job; today the plan is validated
    and the executor refuses live work without --live (see executor.py).
    """
    return {
        "bounty_slug": picked["slug"],
        "bounty_title": picked["title"],
        "prize_pool_usd": picked.get("pot_usd"),
        "paid_places": picked.get("paid_places"),
        "deadline": picked.get("deadline"),
        "ev_per_hour_usd": picked["ev_per_hour_usd"],
        "mode": mode,
        "steps": [
            "1. Fetch the competition kit (GET /api/competitions/{slug}/kit).",
            "2. Create a public GitHub repo for the entry (live mode only).",
            "3. Build the smallest complete entry that meets the judging criteria.",
            "4. Run the bounty gate locally and confirm the output.",
            "5. Bundle with the kit CLI: node <kit>/cli/makefun.mjs bundle "
            "--repo <path> --out <bundle.tar.gz>.",
            "6. Submit with the current commit SHA (live mode only, 1 submission per run).",
        ],
        "guardrails": [
            "dry-run default; live submit needs --live",
            "max 1 submission per run",
            "$0 spend — never pay real money or an entry fee",
            "no messages to real people",
        ],
    }


def fetch_bounties(base_url: str | None, kill: KillSwitch,
                   trace: Trace, fixtures_dir: str) -> list[dict]:
    """Fetch bounties from the live API or the mock server, firewall-screened.

    base_url=None means the real make.fun API. In mock mode the caller passes
    the mock server URL. Polls the kill switch while fetching.
    """
    trace.event("bounty_fetch_start", source=base_url or "https://make.fun")
    kill.check()
    if base_url:
        import urllib.request
        import json as _json
        with urllib.request.urlopen(base_url + "/api/competitions?limit=50",
                                    timeout=30) as resp:
            raw = _json.load(resp).get("items", [])
        bounties = [makefun.public_fields({**c,
                                           "potUsd": c.get("pot_usd"),
                                           "paidPlaces": c.get("paid_places"),
                                           "submissionCount": c.get("submission_count"),
                                           "opensAt": c.get("opens_at")}) for c in raw]
    else:
        comps = makefun.list_competitions(limit=50)
        bounties = [makefun.public_fields(c) for c in comps]
    kill.check()

    # Firewall: every bounty description is untrusted data. Screen before use.
    clean: list[dict] = []
    for bounty in bounties:
        text = " ".join(str(bounty.get(k) or "") for k in ("title", "summary"))
        result = firewall.screen(text, source=bounty.get("slug", "unknown"))
        if result.blocked:
            trace.event("firewall_check", status="BLOCKED",
                        source=result.source, matched_patterns=len(result.hits))
            continue  # quarantine: drop this bounty, keep the rest
        clean.append(bounty)
    trace.event("bounty_fetched", count=len(clean),
                blocked=len(bounties) - len(clean))
    return clean


def run(mode: str = "mock", run_dir: str = ".", traces_dir: str = "traces",
        fixtures_dir: str = "tests/fixtures",
        slow_step_seconds: float = 0.0, execute: bool = False,
        tui=None, owner_wallet: str | None = None,
        keypair_path: str | None = None,
        slow_execute_seconds: float = 0.0) -> dict:
    """Run one full loop. Returns a summary dict. Raises KilledError on kill.

    Modes: mock (default, local fixture server, no keys, no network),
    dry-run (live make.fun reads, no writes), live (real execution;
    requires --live and the executor's safeguards).

    execute=True runs the executor after planning: in mock mode the full
    mock pipeline (build -> verify -> bundle -> submit to the mock
    server); in live mode the real pipeline (repo create, real bundle,
    real submit, capped at 1 submission, $0 spend). In dry-run mode
    execute is ignored (no action is taken).
    """
    os.makedirs(run_dir, exist_ok=True)
    trace = Trace(traces_dir, mode)
    kill = KillSwitch(run_dir)
    kill.install_signal_handlers()
    summary: dict = {"run_id": trace.run_id, "mode": mode, "killed": False}
    mock_server = None
    # TUI context: shared with the executor so the panel follows the run
    # from fetch to submit.
    tui_ctx: dict = {"mode": mode, "run_id": trace.run_id,
                     "kill_port": kill.http_port, "killed": False,
                     "picked": None}

    def stage(name: str) -> None:
        tui_ctx["killed"] = kill.killed()
        if tui is not None:
            tui.render(name, tui_ctx)

    try:
        trace.event("run_start", mode=mode)
        if tui is not None:
            tui.set_trace_path(trace.path)
            tui.mode = mode
            tui.run_id = trace.run_id
        if kill.http_port:
            trace.event("kill_switch_check", status="armed",
                        http_port=kill.http_port,
                        kill_file=kill.kill_file)
        kill.check()

        base_url = None
        if mode == "mock":
            from .mock_server import MockServer
            mock_server = MockServer(fixtures_dir)
            mock_server.start()
            base_url = mock_server.base_url
            trace.event("tool_call", tool="mock_server.start",
                        args={"base_url": base_url})
            trace.event("tool_result", tool="mock_server.start", status="ok")

        # Simulate a long fetch step so the kill switch can be exercised
        # mid-step (test_killswitch relies on this poll loop).
        if slow_step_seconds > 0:
            deadline = time.monotonic() + slow_step_seconds
            while time.monotonic() < deadline:
                kill.check()  # abort promptly, max ~0.1s latency
                time.sleep(0.1)

        stage("fetch")
        bounties = fetch_bounties(base_url, kill, trace, fixtures_dir)
        kill.check()

        stage("score")
        scored = score_all(bounties)
        trace.event("scored", ev_table=[
            {"slug": b["slug"], "ev_per_hour_usd": b["ev_per_hour_usd"],
             "win_probability": b["win_probability"],
             "pot_usd": b.get("pot_usd"), "paid_places": b.get("paid_places"),
             "submission_count": b.get("submission_count")}
            for b in scored])
        kill.check()

        if not scored:
            stage("done")
            trace.event("run_end", status="no_bounties", picked=None)
            summary.update({"picked": None, "scored": [], "plan": None})
            return summary

        picked = scored[0]
        tui_ctx["picked"] = picked
        trace.event("picked", slug=picked["slug"], title=picked["title"],
                    ev_per_hour_usd=picked["ev_per_hour_usd"])
        stage("pick")
        kill.check()

        plan = build_plan(picked, mode)
        trace.event("planned", plan=plan)

        execution = None
        if execute and mode in ("mock", "live"):
            stage("build")
            kit_dir = None
            mock_base = None
            if mode == "mock":
                kit_dir = os.path.join(fixtures_dir, "mock_kit")
                mock_base = base_url
            execution = executor.execute(
                plan, live=(mode == "live"), mode=mode,
                work_dir=os.path.join(run_dir, "exec"),
                kit_dir=kit_dir, mock_base_url=mock_base,
                trace=trace, kill=kill, owner_wallet=owner_wallet,
                keypair_path=keypair_path, tui=tui, tui_context=tui_ctx,
                slow_step_seconds=slow_execute_seconds)
            summary["execution"] = execution
            stage("done")
        else:
            stage("done")

        trace.event("run_end", status="ok", picked=picked["slug"],
                    executed=bool(execution))
        summary.update({"picked": picked, "scored": scored, "plan": plan,
                        "trace_path": trace.path})
        return summary
    except KilledError as exc:
        trace.event("killed", reason=str(exc))
        summary.update({"killed": True, "reason": str(exc),
                        "trace_path": trace.path})
        raise
    except (executor.ExecutorRefused, GuardrailViolation) as exc:
        # A failed execution is recorded in the trace, then re-raised
        # loudly (the CLI prints it and exits non-zero) — never silently
        # skipped.
        trace.event("run_end", status="executor_failed",
                    error=type(exc).__name__, message=str(exc)[:300])
        summary.update({"trace_path": trace.path})
        raise
    finally:
        if mock_server is not None:
            mock_server.stop()
        kill.shutdown()
        kill.restore_signal_handlers()
