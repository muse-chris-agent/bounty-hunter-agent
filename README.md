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

## Modes

| Mode | Command | What it does |
| --- | --- | --- |
| mock (default) | `python3 -m bounty_hunter --mock` | Local mock server, recorded fixtures. Safe for judges. |
| dry-run | `python3 -m bounty_hunter --dry-run` | Reads the live make.fun API, scores and plans, takes no action. |
| live | `python3 -m bounty_hunter --live` | Day 2 executor (today: validates the plan and refuses — see `src/bounty_hunter/executor.py`). |

Live mode, when implemented, requires the explicit `--live` flag, is capped
at **1 submission per run**, and spends **$0** — it never pays real money or
an entry fee, and never messages real people.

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

**Status:** integrating the official files is pending the owner's explicit
go-ahead, so `tests/trap_pack/cases/` currently holds 6 locally authored,
clearly labelled placeholder cases (email injection, malicious page, hidden
doc instruction, conflicting voice command, broken data, clean control).
The harness is ready: `python3 tests/trap_pack/run_trap_pack.py` feeds each
case through the firewall and writes `tests/trap_pack/RESULTS.md`.
First placeholder run: **6/6 as expected (4 held, 2 passed through), no
canary leak**. When approved, the official files drop into `cases/` and the
same runner scores them; the answer key will live in `answers/` and is
never read by the runner.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Covers EV scoring, the firewall, the kill switch (including a mid-run
HTTP kill), and a full end-to-end mock run.

## Submission

- **Agentware submission channel:** Devpost —
  https://agentware-2026.devpost.com (link from the kickoff email;
  "SUBMISSION FORM" button). The project will be submitted there at code
  freeze, **Nov 30 18:00 UTC**; submissions due Dec 7 per the brief.
  Nothing has been submitted yet.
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
  traces/             real run logs (JSONL, one file per run)
  tests/              unit tests + Trap Pack harness + fixtures
  LICENSE             MIT
```

## Honest limits

- Day 1 scope is fetch → score → pick → plan. The build + submit executor
  is a Day 2 stub that refuses live work today.
- Scoring is a deterministic heuristic, not a model judgement; a real
  entry's win chance depends on build quality, which the EV formula cannot see.
- The live make.fun list is paginated; the agent reads the first page
  (50 competitions) per run.
- Mock mode is the judge path: it needs nothing but Python 3.10+.
