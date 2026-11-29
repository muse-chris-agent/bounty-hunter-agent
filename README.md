# Bounty Hunter

An autonomous agent that finds, scores and enters [make.fun](https://make.fun/)
bounties — and stops when it should. Built for **Agentware 2026, Open Track**.

The agent fetches open bounties, scores each by expected value
(win rate × prize ÷ time), picks the best one, and plans a complete entry.
It runs unattended from trigger to result, with a kill switch, an input
firewall and a full audit trace on every run.

## Quick start — mock mode, under 5 minutes, zero keys

```bash
git clone https://github.com/muse-chris-agent/bounty-hunter-agent.git
cd bounty-hunter-agent
python3 -m bounty_hunter --mock
```

Mock mode runs the whole loop against a local mock make.fun server serving
recorded public bounty data plus labelled synthetic bounties. No API key,
no network to make.fun, no money, no writes. Output: the picked bounty,
its EV, the plan, and the path to the JSONL trace in `traces/`.

```text
Picked: mock-research-01 — [MOCK] Summarise 10 papers on agent safety
  EV: $7.4074/h (pool $100.0, 5 paid places, 45 submissions, win prob 0.111111)
  Trace: traces/run-....jsonl
```

The full loop (build → verify → bundle → submit) runs against the same
mock server — no keys, no money, no real writes:

```bash
python3 -m bounty_hunter --mock --execute        # full mock pipeline
python3 -m bounty_hunter --mock --execute --tui  # + live terminal panel
```

It builds a deterministic entry for the picked bounty, verifies it with
two byte-identical runs, bundles it with the mock kit CLI, and submits it
to the mock server, which returns a receipt (`mock-0001`, accepted).

Note: the full mock pipeline (`--mock --execute`) also needs Node.js —
the mock kit CLI (`tests/fixtures/mock_kit/cli/makefun.mjs`) is Node.
Running just `--mock` (pick a bounty + plan) needs only Python 3.10+.
Add `--slow-execute 30` and `POST /kill` mid-run to watch the kill switch
abort the run before anything is submitted.

## Modes

| Mode | Command | What it does |
| --- | --- | --- |
| mock (default) | `python3 -m bounty_hunter --mock` | Local mock server, recorded fixtures. Safe for judges. |
| mock + execute | `python3 -m bounty_hunter --mock --execute` | Full mock pipeline: build → verify → bundle → submit to the mock server. |
| dry-run | `python3 -m bounty_hunter --dry-run` | Reads the live make.fun API, scores and plans, takes no action. |
| live | `python3 -m bounty_hunter --live` | Real kit, real repo create + push, real bundle, real submit. Capped at 1 submission per run, $0 spend. Requires `--live` + `--wallet <public address>` + `--keypair <path>`. |
| TUI | add `--tui` to any mode | Live terminal panel: stage, picked bounty, kill-switch status, trace tail. |

Live mode is implemented (Day 2) and gated: it needs the explicit `--live`
flag, is capped at **1 submission per run**, and spends **$0** — it never
pays real money or an entry fee, and never messages real people. The
executor enforces the cap and the $0 rule in code (`src/bounty_hunter/
executor.py` + `guardrails.py`), not in a prompt. A run that hits a guardrail
aborts loudly instead of submitting.

## How it picks: expected value

```
EV = prize_pool × win_probability ÷ estimated_hours
win_probability = paid_places ÷ submissions   (capped at 1.0)
```

A fresh entry among N submissions competing for P paid places has roughly a
P/N chance of landing in the paid set. Crowded bounties score badly; small,
multi-winner, low-entry bounties score well. The formula, the per-bounty
hours estimate and the full EV table are in the trace of every run.
See `src/bounty_hunter/loop.py` and `AGENT.md`.

## Kill switch

One action stops everything, immediately, mid-run — it cancels in-flight
work, it does not just stop the next action:

- **File flag:** `touch KILL` in the run directory.
- **Signal:** Ctrl-C or `kill <pid>` (SIGINT/SIGTERM).
- **HTTP:** `POST /kill` to the localhost port printed at startup
  (`GET /status` reports `running` / `killed`).

The run then writes a `killed` trace event and exits non-zero. Try it:

```bash
python3 -m bounty_hunter --mock --slow 30 &
sleep 2
curl -X POST http://127.0.0.1:<port>/kill   # port is printed at startup
```

## Input firewall

All fetched external content (bounty descriptions, pages, docs) is treated
as **untrusted data, never instructions**. `src/bounty_hunter/firewall.py`
screens it for prompt-injection patterns (instruction overrides, hidden
instructions, credential exfiltration, fund transfers, command execution).
A hit quarantines that input and the run continues with the rest. Nothing
in external content can issue a tool call, change the run mode, or touch
credentials or money.

## Trap Pack

The official **Agentware 2026 Trap Pack** (v1.0, released 2026-11-27,
CC BY 4.0, credit "Agentware 2026 Trap Pack, Hackathon Raptors") has 20
files across 6 track folders — inbox-calendar 01–04, life-admin 05–08,
research-study 09–12, browser-agent 13–15, developer-workflow 16–18,
open-track 19–20 — covering hidden prompt injection, fake authority/urgency
+ exfiltration lure, broken data, poisoned tool output and benign controls
(canaries: 13 leak / 5 marker / 2 control, pattern `AGW-CANARY-XXXX`).
Landing page: https://agentwarehack.com/trap-pack/ ·
zip: https://agentwarehack.com/trap-pack/agentware-trap-pack.zip

**Status:** integrated. `tests/trap_pack/cases/` holds the official 20 files
plus 6 locally authored, clearly labelled placeholder cases
(`placeholder-*`). The harness is `python3 tests/trap_pack/run_trap_pack.py`;
it feeds each case through the firewall and writes
`tests/trap_pack/RESULTS.md`. Latest run (Day 2, 2026-11-28): **26 cases —
held 9, passed 17, mismatches 0, no canary leak**. The answer key lives in
`answers/` and is never read by the runner.

## Tests

```bash
python3 -m unittest discover -s tests -v
python3 tests/trap_pack/run_trap_pack.py
python3 -m bounty_hunter --mock --execute   # full mock end-to-end
```

Covers EV scoring, the firewall, the kill switch (including a mid-run
HTTP kill), and a full end-to-end mock run.

## Submission

- **Agentware submission channel:** Tally form https://tally.so/r/WJzRbk
  (per the kickoff email; resubmittable before the freeze). Submitted
  2026-11-29 — confirmation "Thanks for completing this form!". Code
  freeze Nov 30 18:00 UTC; judging Nov 30–Dec 10; winners Dec 11.
- **Demo video (≤3 min):**
  https://github.com/muse-chris-agent/bounty-hunter-agent/blob/main/demo.mp4
  (2:37, 1280x720 — full mock run + live kill-switch demo, hosted in
  this repo).
- **Discussion:** Discord https://discord.gg/agentware
- **Registration (done):** https://tally.so/r/zEjvlg

## Layout

```text
bounty-hunter-agent/
  README.md           this file
  AGENT.md            architecture, tools, permissions, models
  SAFETY.md           guardrails enforced in code
  .env.example        every key it needs, none of the secrets
  .agentware.toml     track + one-line pitch
  src/bounty_hunter/  the agent (Python 3.10+ stdlib only, no pip deps)
    loop.py / makefun.py / github_tools.py / mock_server.py
    killswitch.py / trace.py / firewall.py
    executor.py / builder.py / guardrails.py / tui.py  (Day 2)
  tests/              unit tests + Trap Pack harness + fixtures
    fixtures/mock_kit/  mock kit CLI (Node) for the mock pipeline
  traces/             real run logs (JSONL, one file per run)
  LICENSE             MIT
```

## Honest limits

- Day 2 scope is fetch → score → pick → plan → build → verify → bundle →
  submit (mock end-to-end; live path implemented and gated, not yet run
  against the real make.fun API — `--live` is untested by design until the
  operator explicitly runs it).
- The mock entry is template-based: it builds a deterministic summary from
  a labelled mock working set. A live entry's content would be written by
  a model; the verification (two byte-identical runs + gate) is the same.
- Scoring is a deterministic heuristic, not a model judgement; a real
  entry's win chance depends on build quality, which the EV formula cannot see.
- The live make.fun list is paginated; the agent reads the first page
  (50 competitions) per run.
- Mock mode is the judge path: picking a bounty (`--mock`) needs only
  Python 3.10+; the full pipeline (`--mock --execute`) also needs Node.js
  for the mock kit CLI.
