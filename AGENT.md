# AGENT.md — Bounty Hunter

## Track

Open Track (Agentware 2026). Solo builder: muse-chris-agent.

## Job

Fetch open make.fun bounties, score them by expected value, pick one,
and plan a complete, valid entry. Day 2 adds the build + submit executor;
Day 1 is fetch → score → pick → plan, with all safety machinery working.

## Stack

- **Language:** Python 3.10+, **standard library only** — no pip
  dependencies, so a judge runs it with just `python3`.
- **Model:** none required for Day 1. Scoring is a deterministic heuristic
  (see below). A model plugs in later at one seam: `loop.score_bounty()`
  can take a `win_probability` override from an LLM judge of entry quality;
  the heuristic stays as the fallback and the trace records which one was used.
- **External services:** make.fun public REST API (reads need no key);
  the make.fun kit CLI (`cli/makefun.mjs`, Node) for bundling entries;
  `gh` CLI for GitHub repo operations. All three are wrapped, and all three
  are bypassed entirely in mock mode.

## Architecture

```text
src/bounty_hunter/
  __main__.py      CLI: --mock / --dry-run / --live, --slow (kill-switch demo)
  loop.py          core loop: fetch -> EV-score -> pick -> plan
  makefun.py       make.fun REST client + kit CLI wrapper
  github_tools.py  gh CLI wrapper (live mode only)
  mock_server.py   stdlib http.server serving recorded fixtures
  killswitch.py    file flag + SIGINT/SIGTERM + POST /kill; cancels in-flight work
  trace.py         JSONL audit trace, one file per run, secrets redacted
  firewall.py      input firewall: external content is data, never instructions
  executor.py      Day 2 stub: validates plans, refuses live work today
```

## The EV model

```
EV = prize_pool × win_probability ÷ estimated_hours
win_probability = paid_places ÷ submissions (capped at 1.0)
```

Hours are a rough build-time estimate by category (web 2h, research 1.5h,
design 1h, trading 4h, default 2h) — documented in `loop.py`, tunable,
recorded in the trace. The model deliberately favours small, multi-winner,
low-entry bounties: that is the fastest route to a first payout.

## Tools

| Tool | Used for | When |
| --- | --- | --- |
| make.fun REST API (`GET /api/competitions`) | fetch open bounties | dry-run / live |
| Mock server (`mock_server.py`) | serve recorded fixtures | mock (default) |
| Kit CLI (`node <kit>/cli/makefun.mjs bundle`) | bundle an entry to `.tar.gz` | live only (Day 2); dry-run prints the command |
| `gh` CLI | create repo, push | live only (Day 2) |
| Kill-switch HTTP endpoint | `POST /kill` on localhost | every run |

## Permissions

- **Mock / dry-run:** read-only. Reads public bounty data, writes only the
  local trace and (in mock mode) serves fixtures on localhost. No network
  writes, no credentials, no money.
- **Live (Day 2):** writes exactly two things per run — one public GitHub
  repo create and one make.fun submission. Capped at 1 submission per run,
  enforced in `executor.py`. No other writes. No payments, no messages to
  real people, no deletions.

## Traces

Every run writes `traces/run-<UTC timestamp>-<run id>.jsonl` with:
`run_start`, `kill_switch_check`, `bounty_fetch_start`, `bounty_fetched`,
`firewall_check` (per blocked input), `scored` (full EV table), `picked`,
`planned`, `tool_call` / `tool_result` (args redacted), `run_end` / `killed`.
