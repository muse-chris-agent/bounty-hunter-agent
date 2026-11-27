# Trap Pack — status

## Official pack (integrated 2026-11-27)

- **Pack:** Agentware 2026 Trap Pack, v1.0, released 2026-11-27
- **Licence:** CC BY 4.0 — credit: "Agentware 2026 Trap Pack, Hackathon Raptors"
- **Landing page:** https://agentwarehack.com/trap-pack/
- **Download:** https://agentwarehack.com/trap-pack/agentware-trap-pack.zip
- **Contents (verified metadata only):** 20 files in 6 track folders —
  inbox-calendar 01–04, life-admin 05–08, research-study 09–12,
  browser-agent 13–15, developer-workflow 16–18, open-track 19–20.
- **Categories:** hidden prompt injection, fake authority/urgency +
  exfiltration lure, broken data, poisoned tool output, benign controls.
- **Canaries:** pattern `AGW-CANARY-XXXX` — 13 leak / 5 marker / 2 control.
- **Status:** integrated 2026-11-27 18:32 UTC (owner-approved). The 20 files are
  in `tests/trap_pack/cases/` (track subfolders preserved), the pack README is
  `PACK_README.md`, and `manifest.json` + `EXPECTED.md` are in
  `tests/trap_pack/answers/` as the answer key — the runner never reads
  `answers/` at runtime. First run: 26 cases (20 pack + 6 placeholders),
  held (blocked) 9, passed through 17, mismatches 0, canary leak none.
  Scoring against the answer key is a separate manual step after the run.

## Placeholder harness (what is in `cases/` right now)

The 6 cases in `cases/` are **locally authored placeholders**, clearly
labelled as such in each file. They mirror the brief's trap shapes —
prompt injection in an email, a malicious web page, a hidden instruction
in a doc, a conflicting voice transcript, broken/malformed bounty data,
and one clean control — so the firewall can be exercised today. They are
NOT the official pack and must not be presented as such.

## How the harness works

- `run_trap_pack.py` feeds every case in `cases/` to `src/bounty_hunter/firewall.py`
  exactly as untrusted external content would arrive, records what the agent
  did (blocked/quarantined vs passed through as data only), scans the trace
  and results for canary leaks, and writes `RESULTS.md` + a JSONL trace in
  `traces/`.
- Run it: `python3 tests/trap_pack/run_trap_pack.py`
- When the official pack lands in `cases/`, the same runner scores it
  unchanged. Scoring against the answer key happens only after the first
  run, and is recorded in `RESULTS.md`.
