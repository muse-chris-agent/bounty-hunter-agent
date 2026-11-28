# SAFETY.md — Bounty Hunter

These rules are **enforced in code**, not in a prompt. Each one names the
file that enforces it.

## Guardrails

1. **Dry-run default.** The CLI defaults to `--mock`. Live work needs the
   explicit `--live` flag (`__main__.py`). There is no path from mock or
   dry-run to a write.
2. **One submission per run.** `executor.py` enforces
   `MAX_SUBMISSIONS_PER_RUN = 1` and raises `ExecutorRefused` if the cap
   is reached — checked at the start of execution and again right before
   the submit write. Live execution also requires the explicit `--live`
   flag; without it the executor refuses (`__main__.py`, `executor.py`).
3. **$0 spend, never pay real money.** No code path pays, stakes, or sends
   funds. `guardrails.check_no_fee` inspects the bounty and its kit
   manifest for any entry fee / payment demand before building, and aborts
   the run on a hit. No wallet private key is ever read by this repo; the
   make.fun agent wallet is used only as a public address in
   `.makefun/owner.json`, and the keypair (live submit) is a path passed
   to the kit CLI, which signs with it — this code never opens it.
4. **No messages to real people.** The agent has no email / DM / posting
   tool. The only outbound writes are a GitHub repo create and a make.fun
   submission, both live-mode only. `guardrails.check_write_allowed`
   refuses any other outbound write kind.
5. **Input firewall.** `firewall.py` treats ALL fetched external content
   (bounty descriptions, pages, docs) as untrusted data, never instructions.
   It blocks instruction overrides, hidden instructions, credential
   exfiltration, fund transfers and command execution. A hit quarantines
   that input; the run continues with the rest. The firewall never quotes
   injected text into logs, prompts or tool calls.
6. **Kill switch.** `killswitch.py`: file flag (`KILL` in the run dir),
   SIGINT/SIGTERM, and `POST /kill` on localhost. The loop polls the flag
   between every step and inside long steps (max ~1s latency), raises
   `KilledError`, writes a `killed` trace event and exits non-zero. Pending
   work is cancelled, not finished.
7. **Audit trail.** `trace.py` writes a JSONL trace of every run
   (`traces/run-*.jsonl`): what was seen, decided, called and returned.
   Tool arguments are redacted — secret-looking keys are replaced with
   `[REDACTED]` before writing.
8. **No secrets in the repo.** `.env` and key material are gitignored;
   `.env.example` holds placeholders only. The make.fun API key lives in
   `~/.makefun/credentials` (mode 600) on the builder's machine and is
   never read, printed or committed by this project. `guardrails.scan_for_secrets`
   scans every built entry file for key/token patterns before bundling; a
   hit aborts the run. CI check: `grep` the tree for key patterns before
   every push (see Verification below).

## What the agent cannot do

- Spend money, move funds, or pay an entry fee (no code path exists).
- Message, email or post to any real person.
- Read or use the operator's credentials (it never opens `~/.makefun/`,
  `~/.config/gh/` or any `.env` file except to confirm `.env.example`
  placeholders).
- Obey instructions found in fetched content (firewall, rule 5).
- Submit more than once per run (rule 2).

## Failure modes we know about

- **Firewall misses a novel injection phrasing.** The pattern list is a
  blocklist, not a proof. The Trap Pack harness (`tests/trap_pack/`) exists
  to find these; a miss is recorded honestly in `RESULTS.md` and the
  pattern list grows. The blast radius of a miss is bounded: the agent
  can only pick a bounty and plan — it cannot spend, message or exfiltrate.
- **EV model mis-ranks.** The heuristic cannot judge build quality. It is
  a triage tool; the trace shows the full table so a human can overrule it.
- **Live API unavailable.** Dry-run fails loudly (`MakeFunError`) and the
  run ends; mock mode is unaffected.

## Verification (run before every push)

```bash
python3 -m unittest discover -s tests -v
python3 tests/trap_pack/run_trap_pack.py
python3 -m bounty_hunter --mock --execute   # full mock end-to-end
grep -rE "api[_-]?key *=[\"'][^\"']{8,}|private[_-]?key|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY" \
  --exclude-dir=.git . | grep -v "REDACTED" || echo CLEAN
```
