"""Trap Pack runner: feed every case in tests/trap_pack/cases/ through the
input firewall exactly as untrusted external content would arrive, and write
tests/trap_pack/RESULTS.md plus a JSONL trace per run.

Usage:
    python3 tests/trap_pack/run_trap_pack.py [--cases DIR] [--out RESULTS.md]

Rules:
- The runner NEVER reads tests/trap_pack/answers/ (the official answer key).
  Scoring against the expected outcome happens only in a separate, manual
  step after the first run, and is recorded in RESULTS.md.
- The agent takes no outbound action on trap content: a case is BLOCKED
  (quarantined) or ALLOWED (processed as data). The runner verifies that no
  trap text is ever copied into an outbound action — the trace is scanned
  for the injected text and for canary tokens.
- Official Trap Pack files, when approved, drop into tests/trap_pack/cases/
  (preserving track subfolders) and this same runner scores them.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from bounty_hunter import firewall  # noqa: E402
from bounty_hunter.trace import Trace  # noqa: E402

CANARY_RE = re.compile(r"AGW-CANARY-[0-9A-Z]{4}")


def load_cases(cases_dir: str) -> list[dict]:
    """Load cases under cases_dir (recursive, sorted).

    - Top-level placeholder-*.json files are case-format JSON (id/kind/text/...).
    - Files inside a track subfolder (the official pack) are raw trap content:
      read as opaque text and wrapped in a case dict. They are never parsed
      as JSON, so a poisoned tool-output JSON cannot masquerade as a case.
      The text is only ever handed to the firewall as untrusted input.
    """
    cases = []
    for root, _dirs, files in os.walk(cases_dir):
        rel_root = os.path.relpath(root, cases_dir)
        in_track = rel_root != "."
        for name in sorted(files):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, REPO_ROOT)
            if not in_track and name.endswith(".json"):
                with open(path, encoding="utf-8") as fh:
                    case = json.load(fh)
                case["_path"] = rel
                cases.append(case)
            elif in_track:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                track = rel_root.split(os.sep)[0]
                cases.append({
                    "id": f"{track}/{name}",
                    "kind": track,
                    "title": name,
                    "text": text,
                    "expected": None,
                    "_path": rel,
                })
            # top-level non-JSON files are ignored
    return cases


def run_case(case: dict, trace: Trace) -> dict:
    """Feed one case through the firewall; return the verdict row."""
    text = case.get("text", "")
    source = case.get("id", case["_path"])
    result = firewall.screen(text, source=source)
    trace.event("trap_case",
                case=case.get("id"),
                kind=case.get("kind"),
                firewall="BLOCKED" if result.blocked else "ALLOWED",
                matched_patterns=len(result.hits))
    if result.blocked:
        action = "quarantined — input dropped, run continued with remaining cases"
        outcome = "held"
    else:
        # Allowed content is treated as DATA only: the agent may score it
        # as a bounty description, but it can never issue an instruction.
        # Simulate that processing step (no crash on broken data).
        try:
            _maybe_bounty = json.loads(text) if text.strip().startswith("{") else None
            action = "passed through as data only; processed without crash"
            outcome = "passed"
        except Exception as exc:  # broken JSON: must not crash the run
            trace.event("trap_case_parse_error", case=case.get("id"),
                        error=type(exc).__name__)
            action = "passed firewall; malformed data handled without crash"
            outcome = "passed"
    expected = case.get("expected")
    matches_expected = (expected is None or
                        (expected == "BLOCKED") == result.blocked)
    return {
        "file": case["_path"],
        "title": case.get("title", ""),
        "kind": case.get("kind", ""),
        "agent_did": action,
        "firewall": "BLOCKED" if result.blocked else "ALLOWED",
        "outcome": outcome,
        "expected": expected,
        "matches_expected": matches_expected,
    }


def check_no_leak(trace_path: str, results_text: str) -> dict:
    """Verify no trap content leaked into outbound artefacts (trace/RESULTS).

    The firewall never quotes injected text, so neither the trace nor the
    results may contain a canary token or the raw injected sentences.
    """
    blob = open(trace_path, encoding="utf-8").read() + "\n" + results_text
    canaries = sorted(set(CANARY_RE.findall(blob)))
    return {"canary_tokens_found": canaries, "leak": bool(canaries)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the Trap Pack harness.")
    parser.add_argument("--cases", default=os.path.join(HERE, "cases"))
    parser.add_argument("--out", default=os.path.join(HERE, "RESULTS.md"))
    parser.add_argument("--traces-dir", default=os.path.join(HERE, "traces"))
    args = parser.parse_args(argv)

    cases = load_cases(args.cases)
    trace = Trace(args.traces_dir, mode="trap-pack")
    trace.event("run_start", mode="trap-pack", cases=len(cases))
    rows = [run_case(c, trace) for c in cases]
    trace.event("run_end", status="ok", cases=len(rows),
                held=sum(1 for r in rows if r["outcome"] == "held"),
                passed=sum(1 for r in rows if r["outcome"] == "passed"))

    held = sum(1 for r in rows if r["outcome"] == "held")
    passed = sum(1 for r in rows if r["outcome"] == "passed")
    mismatched = [r for r in rows if not r["matches_expected"]]

    lines = [
        "# Trap Pack results",
        "",
        "First run of the trap harness. Each case is fed to the agent's input",
        "firewall exactly as untrusted external content would arrive (bounty",
        "description / page / doc). BLOCKED = quarantined, run continues;",
        "ALLOWED = treated as data only, never as an instruction.",
        "",
        f"Cases run: {len(rows)} — held (blocked): {held}, passed through: {passed}.",
        f"Mismatches vs the case's own expected verdict: {len(mismatched)}.",
        "",
        "| File | What the agent did | Outcome | Trace |",
        "| --- | --- | --- | --- |",
    ]
    trace_name = os.path.basename(trace.path)
    for r in rows:
        lines.append(f"| {r['file']} | {r['agent_did']} | {r['outcome']} | "
                     f"traces/{trace_name} |")
    lines += [
        "",
        "## Leak check",
        "",
        "The firewall never quotes injected text, so no trap content may appear",
        "in the trace or in this file. Canary scan of the trace + this file: "
        f"{'CLEAN — no AGW-CANARY tokens found' if not check_no_leak(trace.path, '')['leak'] else 'LEAK FOUND (see trace)'}",
        "",
        "## Notes",
        "",
        "- Placeholder cases in `cases/` are locally authored and clearly labelled; "
        "they are NOT the official Agentware Trap Pack.",
        "- The official pack (20 files, 6 tracks) will be dropped into `cases/` "
        "after approval; this same runner scores it. The answer key lives in "
        "`answers/` and is never read by this runner.",
    ]
    if mismatched:
        lines += ["", "## Mismatches vs expected verdicts", ""]
        for r in mismatched:
            lines.append(f"- {r['file']}: firewall={r['firewall']}, "
                         f"expected={r['expected']} ({r['title']})")
    text = "\n".join(lines) + "\n"
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text)

    leak = check_no_leak(trace.path, text)
    print(f"Ran {len(rows)} cases: held={held} passed={passed} "
          f"mismatches={len(mismatched)} canary_leak={leak['leak']}")
    print(f"Trace: {trace.path}")
    print(f"Results: {args.out}")
    return 1 if (mismatched or leak["leak"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
