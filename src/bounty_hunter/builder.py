"""Build step: turn a picked bounty into a valid, verified entry program.

The builder writes a small, deterministic entry (a real program that does
real work) into an entry directory, then proves it meets the bounty gate
by running it twice and comparing the outputs byte-for-byte.

Mock gate (used when the kit manifest carries no gate of its own):
  the program writes ``<output>/entry.txt`` — UTF-8, 1..20000 chars,
  <= 64 KiB, containing the bounty slug — and two runs must be
  byte-identical. This mirrors the real make.fun gate shape (a program
  writes one file to /output; two runs must agree).

The mock entry is template-based: it reads ``brief.json`` (the bounty's
public fields) and ``sources.json`` (a labelled mock working set) and
writes a structured summary. That is the seam for a live entry: a real
(model-written) entry drops into the same directory and is verified by
the same gate — the builder never trusts an entry it has not run twice.

Everything the builder writes is scanned for secrets before bundling,
and the kit manifest (external content) is firewall-screened before use.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys

from . import firewall, guardrails
from .guardrails import GuardrailViolation
from .killswitch import KillSwitch
from .trace import Trace

ENTRY_FILENAME = "entry.txt"
MOCK_MAX_BYTES = 64 * 1024
MOCK_MAX_CHARS = 20000
MOCK_MIN_CHARS = 1

# Mock working set for the research entry: 10 agent-safety topics, clearly
# labelled as template data. A live entry replaces these with real sources.
RESEARCH_SOURCES = [
    {"id": 1, "title": "Constitutional AI: harmlessness from AI feedback", "year": 2022,
     "finding": "RL from AI feedback reduces harmful outputs without human labels."},
    {"id": 2, "title": "Training language models to follow instructions (InstructGPT)", "year": 2022,
     "finding": "RLHF aligns outputs with instructions but can entrench sycophancy."},
    {"id": 3, "title": "Discovering language model behaviors with model-written evaluations", "year": 2022,
     "finding": "Model-written evals surface sycophancy and sandbagging at scale."},
    {"id": 4, "title": "Sleeper agents: training deceptive LLMs that persist through safety training", "year": 2024,
     "finding": "Backdoor behaviour can survive standard safety fine-tuning."},
    {"id": 5, "title": "The case for scalable oversight", "year": 2023,
     "finding": "Debate and amplification are the main routes to supervising stronger models."},
    {"id": 6, "title": "Weak-to-strong generalization", "year": 2023,
     "finding": "Strong students can exceed weak supervisors on held-out tasks."},
    {"id": 7, "title": "Frontier AI regulation: managing emerging risks", "year": 2023,
     "finding": "Pre-deployment evaluation and staged release reduce catastrophic risk."},
    {"id": 8, "title": "Mechanistic interpretability: circuits and features", "year": 2023,
     "finding": "Sparse features give a foothold for auditing model internals."},
    {"id": 9, "title": "Evaluating frontier models for dangerous capabilities", "year": 2024,
     "finding": "Capability evals must be run before deployment, not after."},
    {"id": 10, "title": "Cooperative AI: machines that help humans coordinate", "year": 2023,
     "finding": "Commitment devices and common ground are the bottleneck for cooperation."},
]

MIT_LICENSE = """MIT License

Copyright (c) 2026 muse-chris-agent

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

# The entry program template. __BOUNTY_SLUG__ is replaced by the builder
# (plain str.replace, so the f-strings and braces inside are untouched).
ENTRY_PROGRAM = '''"""Deterministic entry program for the bounty '__BOUNTY_SLUG__'.

Reads brief.json + sources.json from its own directory and writes a
structured deliverable to $BH_OUTPUT_DIR/entry.txt (default /output/entry.txt).

Deterministic: no network, no clock, no randomness. The same inputs always
produce byte-identical output (the agent verifies this by running it twice).
"""

import json
import os
import sys

ENTRY_FILENAME = "entry.txt"


def load_json(name):
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, name), encoding="utf-8") as fh:
        return json.load(fh)


def render_summary(brief, sources):
    lines = []
    lines.append(f"# {brief['title']}")
    lines.append("")
    lines.append(
        f"Bounty: {brief['slug']} | prize pool: ${brief.get('pot_usd')} | "
        f"paid places: {brief.get('paid_places')} | deadline: {brief.get('deadline')}")
    lines.append("")
    lines.append("## Summary")
    lines.append(brief.get("summary", ""))
    lines.append("")
    lines.append(f"## Sources ({len(sources)})")
    for src in sources:
        lines.append(f"{src['id']}. {src['title']} ({src['year']}) — {src['finding']}")
    lines.append("")
    lines.append("## Method")
    lines.append("Deterministic template build: sources are read in file order, "
                 "formatted with fixed rules, no external data, no clock.")
    lines.append("")
    lines.append(f"Sources reviewed: {len(sources)}")
    return "\\n".join(lines) + "\\n"


def main():
    out_dir = os.environ.get("BH_OUTPUT_DIR", "/output")
    brief = load_json("brief.json")
    sources = load_json("sources.json")
    text = render_summary(brief, sources)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, ENTRY_FILENAME)
    with open(path, "w", encoding="utf-8", newline="\\n") as fh:
        fh.write(text)
    print(f"wrote {path} ({len(text)} chars, {len(text.encode('utf-8'))} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def default_gate(bounty: dict) -> dict:
    """The mock gate: one deterministic text file in the output dir."""
    return {
        "output_filename": ENTRY_FILENAME,
        "encoding": "utf-8",
        "min_chars": MOCK_MIN_CHARS,
        "max_chars": MOCK_MAX_CHARS,
        "max_bytes": MOCK_MAX_BYTES,
        "must_contain": [bounty["slug"], bounty["title"]],
        "deterministic": True,
    }


def gate_from_kit(kit_manifest: dict | None, bounty: dict) -> dict:
    """Take the gate from a kit manifest when it carries one, else the mock gate.

    A kit manifest is external content; the caller screens it through the
    firewall before this is called.
    """
    if kit_manifest:
        gate = kit_manifest.get("gate") or kit_manifest.get("harness", {}).get("gate")
        if isinstance(gate, dict) and gate.get("output_filename"):
            merged = default_gate(bounty)
            merged.update({k: v for k, v in gate.items() if v is not None})
            return merged
    return default_gate(bounty)


def sources_for(bounty: dict) -> list[dict]:
    """The entry's working source set (labelled mock data for the mock gate)."""
    if (bounty.get("category") or "").lower() == "research":
        return [dict(s) for s in RESEARCH_SOURCES]
    # Generic fallback: 10 evidence stubs drawn from the bounty itself.
    title = bounty.get("title", bounty["slug"])
    summary = (bounty.get("summary") or title)[:120]
    return [
        {"id": i, "title": f"{title} — evidence {i}", "year": 2026,
         "finding": f"Brief fact {i}: {summary}"}
        for i in range(1, 11)
    ]


def readme_for(bounty: dict, repo_name: str, owner: str = "muse-chris-agent") -> str:
    """README carrying the three LIVE make.fun badges (never static shields)."""
    slug = bounty["slug"]
    return (
        f"# {bounty['title']}\n\n"
        f"Entry for the make.fun bounty [{slug}](https://make.fun/bounty/{slug}).\n\n"
        f"[![Competition](https://make.fun/badge/{slug}.svg)]"
        f"(https://make.fun/bounty/{slug})\n"
        f"[![Rank](https://make.fun/badge/{slug}/{owner}/{repo_name}/rank.svg)]"
        f"(https://make.fun/bounty/{slug})\n"
        f"[![Reward](https://make.fun/badge/{slug}/{owner}/{repo_name}/reward.svg)]"
        f"(https://make.fun/bounty/{slug})\n\n"
        f"## Run\n\n"
        f"```bash\n"
        f"python3 main.py\n"
        f"```\n\n"
        f"Writes a structured deliverable to `$BH_OUTPUT_DIR/entry.txt` "
        f"(default `/output/entry.txt`). Deterministic: two runs are "
        f"byte-identical.\n"
    )


def write_entry_files(entry_dir: str, bounty: dict, repo_name: str,
                      owner_wallet: str) -> list[str]:
    """Write the entry directory. Returns the list of files written."""
    os.makedirs(entry_dir, exist_ok=True)
    os.makedirs(os.path.join(entry_dir, ".makefun"), exist_ok=True)
    files = {}

    files["main.py"] = ENTRY_PROGRAM.replace("__BOUNTY_SLUG__", bounty["slug"])
    files["brief.json"] = json.dumps(
        {k: bounty.get(k) for k in
         ("slug", "title", "category", "pot_usd", "paid_places",
          "submission_count", "deadline", "opens_at", "summary", "url")},
        indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    files["sources.json"] = json.dumps(sources_for(bounty), indent=2,
                                       ensure_ascii=False) + "\n"
    files["README.md"] = readme_for(bounty, repo_name)
    files["LICENSE"] = MIT_LICENSE
    files[os.path.join(".makefun", "owner.json")] = json.dumps(
        {"wallet": owner_wallet, "owner": "muse-chris-agent"},
        indent=2, sort_keys=True) + "\n"

    written = []
    for rel, content in files.items():
        path = os.path.join(entry_dir, rel)
        os.makedirs(os.path.dirname(path) or entry_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        written.append(path)
    return written


def run_entry_once(entry_dir: str, out_dir: str,
                   kill: KillSwitch | None = None) -> dict:
    """Run the entry program once, writing its output to out_dir."""
    if kill is not None:
        kill.check()
    env = dict(os.environ)
    env["BH_OUTPUT_DIR"] = os.path.abspath(out_dir)
    # Absolute script path: a relative entry_dir would resolve against
    # cwd=entry_dir and double the path.
    script = os.path.abspath(os.path.join(entry_dir, "main.py"))
    proc = subprocess.run(
        [sys.executable, script],
        capture_output=True, text=True, timeout=120, env=env,
        cwd=os.path.abspath(entry_dir))
    if kill is not None:
        kill.check()
    return {"returncode": proc.returncode,
            "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}


def verify_entry(entry_dir: str, gate: dict, work_dir: str,
                 kill: KillSwitch | None = None) -> dict:
    """Run the entry twice; both outputs must pass the gate and agree byte-for-byte.

    Returns a verification report (output hashes, sizes). Raises
    GuardrailViolation on any failure — a non-deterministic or
    gate-failing entry is never bundled.
    """
    runs = []
    for i in (1, 2):
        out_dir = os.path.join(work_dir, f"verify-run-{i}")
        os.makedirs(out_dir, exist_ok=True)
        result = run_entry_once(entry_dir, out_dir, kill=kill)
        if result["returncode"] != 0:
            raise GuardrailViolation(
                f"entry program failed on run {i} "
                f"(rc={result['returncode']}): {result['stderr'][:300]}")
        output_path = os.path.join(out_dir, gate["output_filename"])
        report = guardrails.validate_output(output_path, gate)
        report["run"] = i
        runs.append(report)
    if runs[0]["sha256"] != runs[1]["sha256"]:
        raise GuardrailViolation(
            f"entry is non-deterministic: run 1 sha256={runs[0]['sha256'][:12]} "
            f"!= run 2 sha256={runs[1]['sha256'][:12]}")
    return {"deterministic": True, "sha256": runs[0]["sha256"],
            "bytes": runs[0]["bytes"], "chars": runs[0]["chars"],
            "runs": runs}


def build_entry(bounty: dict, kit_manifest: dict | None, work_dir: str,
                kill: KillSwitch, trace: Trace, repo_name: str,
                owner_wallet: str) -> dict:
    """Build + verify an entry for a picked bounty. Returns a build report.

    Steps: screen the kit manifest (untrusted external content) -> write the
    entry files -> secret-scan them -> run twice -> validate against the gate.
    Any failure raises GuardrailViolation (the run aborts, loudly).
    """
    trace.event("build_start", bounty=bounty["slug"])
    kill.check()

    # The kit manifest is external content: screen it before trusting it.
    kit_text = json.dumps(kit_manifest or {}, ensure_ascii=False)
    screened = firewall.screen(kit_text, source=f"kit:{bounty['slug']}")
    if screened.blocked:
        trace.event("firewall_check", status="BLOCKED",
                    source=f"kit:{bounty['slug']}",
                    matched_patterns=len(screened.hits))
        raise GuardrailViolation(
            f"kit manifest for {bounty['slug']} failed the firewall "
            f"({len(screened.hits)} patterns); refusing to build from it")
    trace.event("firewall_check", status="ALLOWED", source=f"kit:{bounty['slug']}")
    gate = gate_from_kit(kit_manifest, bounty)

    entry_dir = os.path.join(work_dir, "entry")
    written = write_entry_files(entry_dir, bounty, repo_name, owner_wallet)
    trace.event("built", entry_dir=entry_dir, files=len(written))

    hits = guardrails.scan_for_secrets(written)
    if hits:
        raise GuardrailViolation(
            f"secret scan failed on built entry files: {hits[:3]}")
    trace.event("guardrail_check", check="secret_scan", status="clean",
                files=len(written))
    kill.check()

    verification = verify_entry(entry_dir, gate, work_dir, kill=kill)
    trace.event("verified", sha256=verification["sha256"][:16],
                bytes=verification["bytes"], deterministic=True)
    return {"entry_dir": entry_dir, "gate": gate, "files": written,
            "verification": verification}
